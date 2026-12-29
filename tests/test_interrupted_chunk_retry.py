"""Regression coverage for interrupted streaming range downloads."""

from contextlib import contextmanager
from io import BytesIO

import pytest
from urllib3.exceptions import ProtocolError, ReadTimeoutError

from eumdac import download_app
from eumdac.download_app import DownloadChunkFunc


class InterruptedStream(BytesIO):
    def __init__(self, data, error):
        super().__init__(data)
        self.error = error
        self.first = True

    def read(self, size=-1):
        if self.first:
            self.first = False
            return super().read(3)
        raise self.error


class ProductWithInterruptedAttempts:
    def __init__(self, failures, error):
        self.calls = 0
        self.failures = failures
        self.error = error

    @contextmanager
    def open(self, *, entry, chunk, custom_headers):
        self.calls += 1
        stream = (
            InterruptedStream(b"abcdefghij", self.error)
            if self.calls <= self.failures
            else BytesIO(b"abcdefghij")
        )
        with stream:
            yield stream


@pytest.mark.parametrize(
    "error",
    [ProtocolError("connection interrupted"), ReadTimeoutError(None, None, "read timed out")],
)
def test_interrupted_stream_retries_and_replaces_partial_chunk(tmp_path, error):
    product = ProductWithInterruptedAttempts(1, error)
    output = tmp_path / "chunk.0"

    DownloadChunkFunc()((1, "test"), product, None, output, (0, 10))

    assert product.calls == 2
    assert output.read_bytes() == b"abcdefghij"


def test_persistent_stream_errors_stop_at_existing_retry_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(
        download_app,
        "config",
        download_app.config.with_overrides(download_app_max_chunk_download_attempts="2"),
    )
    product = ProductWithInterruptedAttempts(100, ProtocolError("connection interrupted"))
    output = tmp_path / "chunk.0"

    DownloadChunkFunc()((1, "test"), product, None, output, (0, 10))

    # Existing behavior permits the initial request plus two retries.
    assert product.calls == 3
    assert output.read_bytes() == b"abc"
    assert not download_app._check_chunks({output: (0, 10)})
