import os
import threading
from pathlib import Path

from ..config import settings

_lock = threading.Lock()


def append(filename: str, record: str) -> None:
    path = Path(filename)
    data = (record + "\n").encode("utf-8")
    limit = settings.ops_log_bytes
    with _lock:
        if path.exists() and path.stat().st_size + len(data) > limit:
            for n in range(settings.ops_log_keep, 0, -1):
                src = path.with_name(f"{path.name}.{n - 1}") if n > 1 else path
                if src.exists():
                    src.replace(path.with_name(f"{path.name}.{n}"))
        if len(data) <= limit:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(fd, "ab") as fh:
                fh.write(data)
