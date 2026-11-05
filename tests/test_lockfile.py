import os
from datetime import timedelta

import pytest

from eumdac.lockfile import open_locked


@pytest.fixture(scope="function")
def lockfile_path(tmp_path):
    lockfile = tmp_path / "lockfile"
    yield lockfile
    if os.path.exists(lockfile):
        os.remove(lockfile)


def test_open_lock(lockfile_path):
    with open_locked(lockfile_path):
        assert os.path.exists(lockfile_path)


def test_multiple_lock(lockfile_path):
    # a short timeout is enough to prove the contended acquire gives up
    with (
        open_locked(lockfile_path),
        open_locked(lockfile_path, timeout=timedelta(milliseconds=100)) as lf2,
    ):
        assert lf2 is None
