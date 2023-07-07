import sys

from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from threading import Lock
from time import sleep
from typing import Generator, IO, Optional

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl


@contextmanager
def open_locked(
    lockfile_path: Path, timeout: Optional[timedelta] = None
) -> Generator[Optional[IO[str]], None, None]:
    try:
        open_locked.lock
    except AttributeError:
        open_locked.lock = Lock()

    start = datetime.now()

    lockfile_path.parent.mkdir(exist_ok=True, parents=True)

    with open_locked.lock:
        while True:
            if timeout and datetime.now() - start >= timeout:
                lockfile = None
                break

            lockfile = open(lockfile_path, "w")

            if sys.platform == "win32":
                try:
                    msvcrt.locking(lockfile, msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    sleep(0.1)
                    continue
            else:
                try:
                    fcntl.flock(lockfile, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except IOError:
                    sleep(0.1)
                    continue

        yield lockfile

        if lockfile:
            if sys.platform == "win32":
                msvcrt.locking(lockfile, msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(lockfile, fcntl.LOCK_UN)
            lockfile.close()
