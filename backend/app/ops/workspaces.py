import os
import shutil
import stat
import tempfile
from pathlib import Path

from ..config import settings


def workspace_root() -> Path:
    getuid = getattr(os, "getuid", None)
    if getuid is None:
        return Path.home() / ".mc-workspaces"
    return Path(tempfile.gettempdir()) / f"mc-workspaces-{getuid()}"


def _safe_root(root: Path) -> bool:
    try:
        info = root.lstat()
    except FileNotFoundError:
        return False
    if not stat.S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        return False
    getuid = getattr(os, "getuid", None)
    return getuid is None or (info.st_uid == getuid() and not info.st_mode & 0o077)


def new_workspace() -> str:
    root = workspace_root()
    root.mkdir(mode=0o700, exist_ok=True)
    if not _safe_root(root):
        raise PermissionError("unsafe local sandbox root")
    return tempfile.mkdtemp(prefix="mc-", dir=root)


def reap_directories(active: set[str], cutoff: float) -> None:
    from ..sandbox.base import kill_workspace_processes

    root = workspace_root()
    if not _safe_root(root):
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
