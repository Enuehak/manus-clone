import os
import shutil
import tempfile
from pathlib import Path

from ..config import settings


def workspace_root() -> Path:
    return Path(tempfile.gettempdir()) / f"mc-workspaces-{os.getuid()}"


def new_workspace() -> str:
    root = workspace_root()
    root.mkdir(mode=0o700, exist_ok=True)
    if root.is_symlink() or root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o077:
        raise PermissionError("unsafe local sandbox root")
    return tempfile.mkdtemp(prefix="mc-", dir=root)


def reap_directories(active: set[str], cutoff: float) -> None:
    from ..sandbox.base import kill_workspace_processes

    root = workspace_root()
    if not root.is_dir() or root.is_symlink() or root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o077:
        return
    for path in root.glob("mc-*"):
        try:
            if (str(path) in active or path.is_symlink() or not path.is_dir()
                    or path.stat().st_mtime >= cutoff):
                continue
            kill_workspace_processes(str(path), wait=0, match_command=False)
            shutil.rmtree(path)
        except FileNotFoundError:
            continue


def reap_pods() -> None:
    from kubernetes import client, config

    config.load_incluster_config()
    api = client.CoreV1Api()
    ns = settings.sandbox_namespace or Path("/var/run/secrets/kubernetes.io/serviceaccount/namespace").read_text().strip()
    pods = api.list_namespaced_pod(ns, label_selector="app=manus-sandbox", _request_timeout=5)
    for pod in pods.items:
        if pod.status.phase in ("Succeeded", "Failed") and not pod.metadata.deletion_timestamp:
            try:
                # Pod-owned preview Services and Routes are collected by Kubernetes.
                api.delete_namespaced_pod(pod.metadata.name, ns, _request_timeout=5,
                                          preconditions=client.V1Preconditions(uid=pod.metadata.uid))
            except client.ApiException as exc:
                if exc.status not in (404, 409):
                    raise
