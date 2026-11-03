"""Lockfile implementation mindful of OS specifics."""

import sys
from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from threading import Lock
from time import sleep
from typing import IO

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl


@contextmanager
def open_locked(
    lockfile_path: Path,
    timeout: timedelta | None = None,
    delete: bool | None = False,
) -> Generator[IO[str] | None, None, None]:
    """Open a file, locking it."""
    with open_locked.lock:  # type: ignore
        try:
            _ = open_locked.locks  # type: ignore
        except AttributeError:
            open_locked.locks = {}  # type: ignore

        # create one lock object per file
        if lockfile_path not in open_locked.locks:  # type: ignore
            open_locked.locks[lockfile_path] = Lock()  # type: ignore
        lock = open_locked.locks[lockfile_path]  # type: ignore

    start = datetime.now()

    lockfile_path.parent.mkdir(exist_ok=True, parents=True)
    if timeout:
        r = lock.acquire(timeout=timeout.total_seconds())
    else:
        r = lock.acquire()
    if not r:
        yield None
    else:
        while True:
            if timeout and datetime.now() - start >= timeout:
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


open_locked.lock = Lock()
