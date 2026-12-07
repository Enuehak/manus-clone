import logging
import os
import shutil
import sqlite3
import tempfile
import time
from contextlib import closing
from pathlib import Path

from ..config import settings

log = logging.getLogger(__name__)


def connect(path: str, mode: str, timeout: float = 1) -> sqlite3.Connection:
    return sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode={mode}", uri=True, timeout=timeout)


def writable(path: str) -> bool:
    try:
        with closing(connect(path, "rw")) as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("PRAGMA user_version=0")
            conn.rollback()
    except (OSError, sqlite3.Error):
        return False
    return True


def disk_ok(path: str, data_dir: str) -> bool:
    try:
        return all(shutil.disk_usage(p).free >= settings.ops_min_free_bytes
                   for p in (Path(path).resolve().parent, data_dir, tempfile.gettempdir()))
    except OSError:
        return False


def backup_dir(path: str) -> Path:
    return Path(settings.ops_backup_dir) if settings.ops_backup_dir else Path(path).resolve().parent / "backups"


def snapshots(directory: Path) -> list[Path]:
    return sorted((p for p in directory.glob("manus-*.sqlite3") if not p.is_symlink() and p.is_file()),
                  key=lambda p: (p.stat().st_mtime_ns, p.name), reverse=True)


def create_backup(path: str, directory: Path, now: float, *, interval: int = 0) -> Path | None:
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    existing = snapshots(directory)
    for old in existing[settings.ops_backup_keep:]:
        old.unlink(missing_ok=True)
    existing = existing[:settings.ops_backup_keep]
    if interval and existing and now - existing[0].stat().st_mtime < interval:
        return None
    source_path = Path(path).resolve()
    wal_path = source_path.with_name(f"{source_path.name}-wal")
    try:
        wal_size = wal_path.stat().st_size
    except FileNotFoundError:
        wal_size = 0
    reserve = settings.ops_min_free_bytes
    required = source_path.stat().st_size + wal_size + reserve
    free = shutil.disk_usage(directory).free
    if free < required:
        evictable = existing[:0:-1]
        if free + sum(old.stat().st_size for old in evictable) >= required:
            for old in evictable:
                old.unlink(missing_ok=True)
                free = shutil.disk_usage(directory).free
                if free >= required:
                    break
    if free < required:
        raise OSError("insufficient free space for SQLite backup")
    fd, tmp = tempfile.mkstemp(prefix=".manus-backup-", dir=directory)
    os.close(fd)
    deadline = time.monotonic() + 60

    def progress(_status, _remaining, _total):
        if time.monotonic() > deadline:
            raise TimeoutError("SQLite backup timed out")
        if reserve and shutil.disk_usage(directory).free < reserve:
            raise OSError("insufficient free space for SQLite backup")

    try:
        with closing(connect(path, "ro")) as source, closing(sqlite3.connect(tmp)) as target:
            source.backup(target, pages=128, progress=progress, sleep=0.05)
            verify(target)
        with open(tmp, "rb") as fh:
            os.fsync(fh.fileno())
        os.utime(tmp, (now, now))
        snapshot = directory / f"manus-{int(now)}-{Path(tmp).name.rsplit('-', 1)[-1]}.sqlite3"
        os.replace(tmp, snapshot)
        for old in snapshots(directory)[settings.ops_backup_keep:]:
            old.unlink(missing_ok=True)
        return snapshot
    finally:
        Path(tmp).unlink(missing_ok=True)


def verify(conn: sqlite3.Connection) -> None:
    if conn.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
        raise sqlite3.DatabaseError("SQLite quick_check failed")


def integrity(path: str) -> None:
    with closing(connect(path, "ro")) as conn:
        verify(conn)


def vacuum_if_due(path: str, now: float) -> None:
    marker = Path(path).resolve().with_name(".manus-vacuum")
    try:
        if now - marker.stat().st_mtime < settings.ops_vacuum_seconds:
            return
    except FileNotFoundError:
        pass
    with closing(connect(path, "rw")) as conn:
        verify(conn)
        pages = conn.execute("PRAGMA freelist_count").fetchone()[0]
        page_size = conn.execute("PRAGMA page_size").fetchone()[0]
        size = Path(path).stat().st_size
        if pages * page_size >= max(4 * 1024**2, size // 5):
            if shutil.disk_usage(marker.parent).free < 2 * size + settings.ops_min_free_bytes:
                return
            conn.execute("VACUUM")
    marker.touch(mode=0o600)
    os.utime(marker, (now, now))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    result = create_backup(settings.db_path, backup_dir(settings.db_path), time.time())
    log.info("SQLite backup created: %s", result.name)
