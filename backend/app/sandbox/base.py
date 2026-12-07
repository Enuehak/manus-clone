"""Sandbox: local (dev/tests, subprocess in a temp dir, NO isolation) or kubernetes (one Pod per task)."""
from __future__ import annotations
import asyncio, os, shutil, signal, socket, tempfile, time, uuid
from ..config import settings

# session id -> {port: upstream base url}. Only ports the agent exposed via preview_port are proxied.
PREVIEWS: dict[str, dict[int, str]] = {}
# session id -> the sandbox that is alive right now. Only tasks that are running have one; the live-view
# and take-control endpoints (GET .../vnc, POST .../input) resolve the session through this registry.
LIVE_SANDBOXES: dict[str, object] = {}
PREVIEW_GRACE_SECONDS = 30
_retained_previews: dict[str, tuple[asyncio.Event, asyncio.Task]] = {}
_CLOSE = '{"action": "close"}'


def retain_preview(sbx: LocalSandbox) -> None:
    close = asyncio.Event()

    async def expire():
        try:
            await asyncio.wait_for(close.wait(), PREVIEW_GRACE_SECONDS)
        except TimeoutError:
            pass
        finally:
            try:
                await sbx.stop()
            finally:
                _retained_previews.pop(sbx.sid, None)

    LIVE_SANDBOXES.pop(sbx.sid, None)
    _retained_previews[sbx.sid] = close, asyncio.create_task(expire())


async def stop_retained_preview(sid: str) -> None:
    if entry := _retained_previews.get(sid):
        close, task = entry
        close.set()
        await asyncio.shield(task)


async def stop_retained_previews() -> None:
    await asyncio.gather(*(stop_retained_preview(sid) for sid in list(_retained_previews)))


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0)); return s.getsockname()[1]


def proxy_url(sid: str, port: int) -> str:
    return f"{settings.public_base_url.rstrip('/')}/api/v1/preview/{sid}/{port}/"


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:  # a zombie still answers kill(0) but holds nothing (no dir, no port)
        state = open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()[0]
        return state != "Z"
    except (OSError, IndexError):
        return True


def _procs_under(path: str) -> list[int]:
    """PIDs whose working directory or command line points into `path` (a sandbox's daemon and its children)."""
    wd = os.path.realpath(path)
    me, out = os.getpid(), []
    try:
        names = os.listdir("/proc")
    except OSError:
        return out
    for name in names:
        if not name.isdigit():
            continue
        pid = int(name)
        if pid == me:
            continue
        try:
            cwd = os.path.realpath(os.readlink(f"/proc/{pid}/cwd"))
            cmd = open(f"/proc/{pid}/cmdline", "rb").read().replace(b"\0", b" ").decode("utf-8", "replace")
        except OSError:
            continue
        if cwd == wd or cwd.startswith(wd + os.sep) or wd in cmd:
            out.append(pid)
    return out


class LocalSandbox:
    def __init__(self, sid: str):
        self.sid = sid
        self.workdir = tempfile.mkdtemp(prefix=f"mc-{sid}-")
        self.browser_port = _free_port()  # per-sandbox daemon port (local sandboxes share the host)
        self._stopped = False
        self._bl: asyncio.Lock | None = None
        self._bl_loop = None

    def browser_lock(self) -> asyncio.Lock:
        """One browser_* call at a time per sandbox: parallel sub-agent workers share one daemon, one page.

        The lock is (re)created per event loop so it is never bound to a loop that has already closed.
        """
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        lock = getattr(self, "_bl", None)
        if lock is None or (loop is not None and getattr(self, "_bl_loop", None) is not loop):
            lock = asyncio.Lock()
            self._bl, self._bl_loop = lock, loop
        return lock

    def preview_upstream(self, port: int) -> str:
        return f"http://127.0.0.1:{port}"

    async def release_retained_preview_port(self, port: int) -> None:
        upstream = self.preview_upstream(port)
        for sid in list(_retained_previews):
            if PREVIEWS.get(sid, {}).get(port) == upstream:
                await stop_retained_preview(sid)

    async def preview_ready(self, port: int) -> bool:
        import httpx
        upstream = self.preview_upstream(port)
        if any(sid != self.sid and ports.get(port) == upstream for sid, ports in PREVIEWS.items()):
            return False
        async with httpx.AsyncClient(timeout=0.5, trust_env=False) as client:
            for attempt in range(4):
                if attempt:
                    await asyncio.sleep(0.15)
                try:
                    async with asyncio.timeout(0.5), client.stream("GET", upstream) as response:
                        if response.status_code < 500:
                            return True
                except (TimeoutError, httpx.HTTPError):
                    pass
        return False

    async def expose(self, port: int) -> dict:
        PREVIEWS.setdefault(self.sid, {})[port] = self.preview_upstream(port)
        return {"port": port, "mode": "proxy", "url": proxy_url(self.sid, port)}

    async def _stop_browser(self):
        if getattr(self, "_browserd_ok", False):
            await self.shell(f"MC_BROWSER_PORT={self.browser_port} python3 .mc/browserd.py call {_q(_CLOSE)}", timeout=15)

    async def start(self):
        LIVE_SANDBOXES[self.sid] = self
        return {"state": "running", "mode": "local"}

    async def vnc_info(self) -> dict:
        """How the user can watch the machine.

        Local mode has no X display (headless Chromium in a temp dir), so there is no noVNC desktop; the
        honest equivalent is take-control on the live screenshot: the same page receives clicks and keys
        and answers with a fresh screenshot. K8sSandbox overrides this with a real noVNC Route.
        """
        return {"mode": "local", "kind": "screenshot", "interactive": True,
                "input_url": f"/api/v1/sandbox/{self.sid}/input",
                "viewport": {"width": 1280, "height": 800},
                "reason": ("Local mode runs headless Chromium with no desktop, so there is no noVNC stream. "
                           "Take control still works: clicks, typing and keys are sent to the same page and a "
                           "fresh screenshot comes back.")}

    def _p(self, path: str) -> str:
        p = os.path.realpath(os.path.join(self.workdir, path))
        if not p.startswith(os.path.realpath(self.workdir)):
            raise PermissionError("path escapes workdir")
        return p

    async def shell(self, command: str, timeout: int = 60) -> dict:
        proc = await asyncio.create_subprocess_shell(command, cwd=self.workdir, stdout=asyncio.subprocess.PIPE,
                                                     stderr=asyncio.subprocess.STDOUT, stdin=asyncio.subprocess.DEVNULL,
                                                     start_new_session=True)
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), timeout)
        except asyncio.TimeoutError:
            import signal
            try:
                os.killpg(proc.pid, signal.SIGKILL)  # whole process group, not just the shell
            except ProcessLookupError:
                pass
            return {"exit_code": -1, "output": "timeout"}
        return {"exit_code": proc.returncode, "output": out.decode(errors="replace")[-8000:]}

    async def read(self, path: str) -> dict:
        with open(self._p(path)) as f:
            return {"content": f.read()[:20000]}

    async def read_b64(self, path: str, max_bytes: int = 5_000_000) -> str:
        import base64
        with open(self._p(path), "rb") as f:
            raw = f.read(max_bytes + 1)
        if len(raw) > max_bytes:
            raise ValueError("file too large")
        return base64.b64encode(raw).decode()

    async def write(self, path: str, content: str) -> dict:
        p = self._p(path); os.makedirs(os.path.dirname(p), exist_ok=True)
        old = open(p).read() if os.path.exists(p) else None
        with open(p, "w") as f:
            f.write(content)
        return {"content": content, "old_content": old}

    def kill_leftover_processes(self, wait: float = 2.0) -> list[int]:
        """Kill what the sandbox started and left running (browserd daemon + Chromium under it).

        browserd starts its daemon with start_new_session, so the daemon is its own process-group leader and
        Chromium lives in that group: SIGKILL the group, not the pid. Anything else (a child that reset its own
        group, e.g. a dev server) is found by its working directory and killed by pid.
        """
        wd = os.path.realpath(self.workdir)
        killed = []
        for pid in _procs_under(wd):
            try:
                pgid = os.getpgid(pid)
                if pgid == pid:
                    os.killpg(pgid, signal.SIGKILL)  # daemon + Chromium in one go
                else:
                    os.kill(pid, signal.SIGKILL)
                killed.append(pid)
            except (ProcessLookupError, PermissionError, OSError):
                continue
        deadline = time.time() + wait
        while killed and time.time() < deadline and any(_alive(p) for p in killed):
            time.sleep(0.05)
        return killed

    async def stop(self):
        """Remove everything this sandbox created: the preview mapping, the browser daemon/Chromium, the temp dir."""
        if getattr(self, "_stopped", False):
            return
        self._stopped = True
        PREVIEWS.pop(self.sid, None)
        LIVE_SANDBOXES.pop(self.sid, None)
        if getattr(self, "_browserd_ok", False):
            try:  # graceful: the close action exits the daemon and its Chromium
                await asyncio.wait_for(self._stop_browser(), 20)
            except Exception:
                pass
        try:  # whatever ignored the close (crashed page, hung Chromium) is killed by hand
            self.kill_leftover_processes()
        except Exception:
            pass
        shutil.rmtree(self.workdir, ignore_errors=True)


class K8sSandbox(LocalSandbox):
    """One Pod per task in own namespace (in-cluster SA). Commands run via pods/exec (no docker daemon)."""
    def __init__(self, sid: str):
        from kubernetes import client, config
        config.load_incluster_config()
        self.api = client.CoreV1Api()
        self.ns = settings.sandbox_namespace or open("/var/run/secrets/kubernetes.io/serviceaccount/namespace").read().strip()
        self.sid = sid
        self.name = f"sbx-{sid[:12]}-{uuid.uuid4().hex[:4]}".lower()
        self.workdir = "/home/agent/work"  # inside the pod; the pod goes away with stop()
        self.browser_port = 9339
        self.pod_uid, self.pod_ip = None, None
        self._stopped = False
        self._bl: asyncio.Lock | None = None
        self._bl_loop = None

    def pod_manifest(self) -> dict:
        return pod_manifest(self.name)

    async def start(self):
        await asyncio.to_thread(self.api.create_namespaced_pod, self.ns, self.pod_manifest())
        for _ in range(settings.sandbox_ready_timeout // 2):
            p = await asyncio.to_thread(self.api.read_namespaced_pod, self.name, self.ns)
            if p.status.phase == "Running":
                self.pod_uid, self.pod_ip = p.metadata.uid, p.status.pod_ip
                LIVE_SANDBOXES[self.sid] = self
                return {"state": "running", "mode": "kubernetes", "pod": self.name}
            await asyncio.sleep(2)
        raise TimeoutError("sandbox pod not ready")

    async def _exec(self, cmd: list[str]) -> str:
        from kubernetes.stream import stream
        return await asyncio.to_thread(stream, self.api.connect_get_namespaced_pod_exec, self.name, self.ns,
                                       command=cmd, stderr=True, stdout=True, stdin=False, tty=False)

    async def shell(self, command: str, timeout: int = 60) -> dict:
        out = await self._exec(["bash", "-lc", f"cd {self.workdir} && timeout {timeout} bash -c {_q(command)}; echo __EXIT=$?"])
        code = int(out.rsplit("__EXIT=", 1)[1].strip()) if "__EXIT=" in out else -1
        return {"exit_code": code, "output": out.rsplit("__EXIT=", 1)[0][-8000:]}

    async def read(self, path: str) -> dict:
        return {"content": (await self.shell(f"cat {_q(path)}"))["output"][:20000]}

    async def read_b64(self, path: str, max_bytes: int = 5_000_000) -> str:
        """Uncapped exec read (shell() caps output at 8000 chars)."""
        out = await self._exec(["bash", "-c", f"cd {self.workdir} && head -c {max_bytes} {_q(path)} | base64 -w0"])
        return out.strip()

    async def write(self, path: str, content: str) -> dict:
        import base64
        b = base64.b64encode(content.encode()).decode()
        await self.shell(f"mkdir -p \"$(dirname {_q(path)})\" && echo {b} | base64 -d > {_q(path)}")
        return {"content": content, "old_content": None}

    def preview_upstream(self, port: int) -> str:
        return f"http://{self.pod_ip}:{port}"

    async def release_retained_preview_port(self, port: int) -> None:
        pass  # Each pod has its own network namespace.

    async def expose(self, port: int) -> dict:
        """Service + Route owned by the pod (GC'd with it). Falls back to the backend proxy (pod IP) if the
        Route can't be created (e.g. RBAC) — the proxy path always works while the pod lives."""
        from kubernetes import client
        PREVIEWS.setdefault(self.sid, {})[port] = self.preview_upstream(port)
        res = {"port": port, "mode": "proxy", "url": proxy_url(self.sid, port)}
        try:
            svc = preview_service_manifest(self.name, port, self.pod_uid)
            await asyncio.to_thread(self.api.create_namespaced_service, self.ns, svc)
            co = client.CustomObjectsApi()
            rt = await asyncio.to_thread(co.create_namespaced_custom_object, "route.openshift.io", "v1", self.ns, "routes",
                                         preview_route_manifest(self.name, port, self.pod_uid, settings.preview_route_domain))
            host = rt.get("spec", {}).get("host")
            if host:
                res.update(mode="route", url=f"https://{host}/", route=rt["metadata"]["name"], proxy_url=res["url"])
        except Exception as e:
            res["route_error"] = f"{type(e).__name__}: {str(e)[:300]}"
        return res

    async def vnc_info(self) -> dict:
        """A real noVNC desktop: Service + Route for the pod's port 6080 (websockify + noVNC).

        noVNC needs a WebSocket upgrade, which the backend's HTTP preview proxy cannot do, so a Route is
        required; when Route creation is not permitted the answer falls back to the screenshot/input mode
        instead of pretending live view works.
        """
        from kubernetes import client
        base = {"port": 6080, "kind": "novnc", "interactive": True,
                "input_url": f"/api/v1/sandbox/{self.sid}/input",
                "viewport": {"width": 1280, "height": 800}}
        try:
            svc = preview_service_manifest(self.name, 6080, self.pod_uid)
            try:
                await asyncio.to_thread(self.api.create_namespaced_service, self.ns, svc)
            except Exception:
                pass  # already exists: the Route below is what matters
            co = client.CustomObjectsApi()
            rt = await asyncio.to_thread(co.create_namespaced_custom_object, "route.openshift.io", "v1", self.ns,
                                         "routes", preview_route_manifest(self.name, 6080, self.pod_uid,
                                                                         settings.preview_route_domain))
            host = rt.get("spec", {}).get("host")
            if host:
                return {**base, "mode": "novnc", "host": host,
                        "url": f"https://{host}/vnc.html?autoconnect=1&resize=scale&path=websockify"}
            raise RuntimeError("Route has no host yet")
        except Exception as e:
            return {**base, "mode": "screenshot", "kind": "screenshot",
                    "reason": f"noVNC Route unavailable ({type(e).__name__}: {str(e)[:200]}). "
                              "Take control falls back to the live screenshot."}

    async def stop(self):
        PREVIEWS.pop(self.sid, None)
        LIVE_SANDBOXES.pop(self.sid, None)
        try:
            await asyncio.to_thread(self.api.delete_namespaced_pod, self.name, self.ns, grace_period_seconds=0)
        except Exception:
            pass


def _q(s: str) -> str:
    return "'" + s.replace("'", "'\"'\"'") + "'"


def pod_manifest(name: str) -> dict:
    s = settings
    return {"apiVersion": "v1", "kind": "Pod",
            "metadata": {"name": name, "labels": {"app": "manus-sandbox", "mc-sandbox": name}},
            "spec": {"restartPolicy": "Never", "automountServiceAccountToken": False,
                     "activeDeadlineSeconds": s.sandbox_ttl_seconds,
                     "securityContext": {"runAsNonRoot": True},
                     "containers": [{"name": "sandbox", "image": s.sandbox_image, "imagePullPolicy": "IfNotPresent",
                                     "ports": [{"containerPort": 6080, "name": "novnc"}, {"containerPort": 8080, "name": "preview"}],
                                     "securityContext": {"allowPrivilegeEscalation": False, "capabilities": {"drop": ["ALL"]}},
                                     "resources": {"requests": {"cpu": s.sandbox_cpu_request, "memory": s.sandbox_mem_request},
                                                   "limits": {"cpu": s.sandbox_cpu_limit, "memory": s.sandbox_mem_limit}}}]}}


def make_sandbox(sid: str):
    return K8sSandbox(sid) if settings.sandbox_mode == "kubernetes" else LocalSandbox(sid)


def _owner(pod: str, uid: str | None) -> list[dict]:
    return [{"apiVersion": "v1", "kind": "Pod", "name": pod, "uid": uid, "blockOwnerDeletion": False}] if uid else []


def preview_service_manifest(pod: str, port: int, pod_uid: str | None = None) -> dict:
    return {"apiVersion": "v1", "kind": "Service",
            "metadata": {"name": f"{pod}-p{port}"[:63], "labels": {"app": "manus-preview", "mc-sandbox": pod},
                         "ownerReferences": _owner(pod, pod_uid)},
            "spec": {"selector": {"mc-sandbox": pod}, "ports": [{"name": "http", "port": port, "targetPort": port}]}}


def preview_route_manifest(pod: str, port: int, pod_uid: str | None = None, domain: str = "") -> dict:
    name = f"{pod}-p{port}"[:63]
    spec = {"to": {"kind": "Service", "name": name}, "port": {"targetPort": "http"},
            "tls": {"termination": "edge", "insecureEdgeTerminationPolicy": "Redirect"}}
    if domain:
        spec["host"] = f"{name}.{domain}"
    return {"apiVersion": "route.openshift.io/v1", "kind": "Route",
            "metadata": {"name": name, "labels": {"app": "manus-preview", "mc-sandbox": pod},
                         "ownerReferences": _owner(pod, pod_uid)}, "spec": spec}
