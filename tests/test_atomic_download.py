import subprocess
import sys
from concurrent.futures import Future
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from eumdac.download_app import ReassembleChunkFunc, get_download_funcs
from eumdac.lockfile import try_open_locked


def test_failed_checksum_preserves_existing_file(tmp_path):
    output = tmp_path / "product.zip"
    output.write_bytes(b"old")
    tempdir = tmp_path / ".download"
    tempdir.mkdir()
    chunk = tempdir / "chunk.0"
    chunk.write_bytes(b"new")
    product = SimpleNamespace(_id="product", md5="incorrect")

    result = ReassembleChunkFunc()([], {chunk: (0, 3)}, product, output, True, (1, ""), Mock())

    assert result is False
    assert output.read_bytes() == b"old"
    assert not tempdir.exists()


def test_final_path_is_not_visible_until_validation_succeeds(tmp_path, monkeypatch):
    output = tmp_path / "product.zip"
    tempdir = tmp_path / ".download"
    tempdir.mkdir()
    chunk = tempdir / "chunk.0"
    chunk.write_bytes(b"new")
    product = SimpleNamespace(_id="product", md5="expected")

    def validate(path, expected):
        assert not output.exists()
        assert path.read_bytes() == b"new"
        return True

    monkeypatch.setattr("eumdac.download_app._md5_check", validate)
    result = ReassembleChunkFunc()([], {chunk: (0, 3)}, product, output, True, (1, ""), Mock())

    assert result is True
    assert output.read_bytes() == b"new"


def test_output_lock_rejects_a_concurrent_writer(tmp_path):
    lock_path = tmp_path / ".output.lock"
    with try_open_locked(lock_path) as first:
        assert first
        with try_open_locked(lock_path) as second:
            assert not second
    with try_open_locked(lock_path) as after_release:
        assert after_release


def test_output_lock_rejects_writer_from_another_process(tmp_path):
    lock_path = tmp_path / ".output.lock"
    script = (
        "from pathlib import Path; import sys; from eumdac.lockfile import try_open_locked; "
        "guard = try_open_locked(Path(sys.argv[1])); "
        "print(guard.__enter__()); guard.__exit__(None, None, None)"
    )
    with try_open_locked(lock_path) as first:
        assert first
        result = subprocess.run(
            [sys.executable, "-c", script, str(lock_path)],
            capture_output=True,
            text=True,
            check=True,
        )
    assert result.stdout.strip() == "False"


def test_unknown_content_length_fails_without_creating_output(tmp_path):
    output = tmp_path / "product.zip"
    with pytest.raises(ValueError, match="known content length"):
        get_download_funcs(Mock(), None, output, None, (1, ""), 1, None)
    assert not output.exists()


def test_failed_chunk_future_cannot_publish_a_complete_sized_chunk(tmp_path):
    output = tmp_path / "product.zip"
    tempdir = tmp_path / ".download"
    tempdir.mkdir()
    chunk = tempdir / "chunk.0"
    chunk.write_bytes(b"new")
    failed = Future()
    failed.set_exception(RuntimeError("network failure"))
    product = SimpleNamespace(_id="product", md5=None)

    assert not ReassembleChunkFunc()(
        [failed], {chunk: (0, 3)}, product, output, False, (1, ""), Mock()
    )
    assert not output.exists()
    assert not tempdir.exists()
