"""Lockfile implementation mindful of OS specifics."""

import sys
from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Lock
from time import sleep
from typing import IO

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl

_open_lock = Lock()
_open_locks: dict[Path, Lock] = {}


@contextmanager
def try_open_locked(lockfile_path: Path) -> Generator[bool, None, None]:
    """Try to hold an advisory lock without waiting for another writer.

    The lock file is retained so that all contenders lock the same inode.
    """
    with _open_lock:
        lock = _open_locks.setdefault(lockfile_path, Lock())
    if not lock.acquire(blocking=False):
        yield False
        return

    try:
        with lockfile_path.open("a+") as lockfile:
            try:
                if sys.platform == "win32":
                    lockfile.seek(0)
                    msvcrt.locking(lockfile.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    fcntl.flock(lockfile, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                yield False
                return

            try:
                yield True
            finally:
                if sys.platform == "win32":
                    lockfile.seek(0)
                    msvcrt.locking(lockfile.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(lockfile, fcntl.LOCK_UN)
    finally:
        lock.release()


@contextmanager
def open_locked(
    lockfile_path: Path,
    timeout: timedelta | None = None,
    delete: bool | None = False,
) -> Generator[IO[str] | None, None, None]:
    """Open a file, locking it."""
    with _open_lock:
        # create one lock object per file
        if lockfile_path not in _open_locks:
            _open_locks[lockfile_path] = Lock()
        lock = _open_locks[lockfile_path]

    start = datetime.now(tz=UTC)

    lockfile_path.parent.mkdir(exist_ok=True, parents=True)
    if timeout:
        r = lock.acquire(timeout=timeout.total_seconds())
    else:
        r = lock.acquire()
    if not r:
        yield None
    else:
        while True:
            if timeout and datetime.now(tz=UTC) - start >= timeout:
                lockfile = None
                break

            lockfile = open(lockfile_path, "w")  # noqa: SIM115

            try:
                if sys.platform == "win32":
                    msvcrt.locking(lockfile.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    fcntl.flock(lockfile, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                lockfile.close()  # close before retrying, handle leaked otherwise
                sleep(0.1)
                continue

        yield lockfile

        if lockfile:
            if sys.platform == "win32":
                msvcrt.locking(lockfile.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(lockfile, fcntl.LOCK_UN)
            lockfile.close()

            if delete:
                lockfile_path.unlink(missing_ok=False)
        lock.release()
