import threading
import time
from pathlib import Path

from eumdac.download_app import (
    DownloadApp,
    _check_chunks,
    _divide_into_chunks,
    _reassemble_from_chunks,
)
from eumdac.futures import EumdacFutureFunc
from eumdac.order import Order
from tests.base import FakeProduct


def test_divide_into_chunks():
    output = _divide_into_chunks("basedir", 2948, 1000)
    expected = {
        Path("basedir") / "chunk.0": (0, 1000),
        Path("basedir") / "chunk.1": (1000, 2000),
        Path("basedir") / "chunk.2": (2000, 2948),
    }
    assert output == expected


def test_divide_into_chunks_bigger_chunk():
    output = _divide_into_chunks("basedir", 2948, 3000)
    expected = {
        Path("basedir") / "chunk.0": (0, 2948),
    }
    assert output == expected


def test_divide_into_chunks_exact_division():
    output = _divide_into_chunks("basedir", 2000, 1000)
    expected = {
        Path("basedir") / "chunk.0": (0, 1000),
        Path("basedir") / "chunk.1": (1000, 2000),
    }
    assert output == expected


def _create_binary_file(file_name, num_bytes, bvalue=b"\0"):
    with open(file_name, "wb") as file:
        file.write(bvalue * num_bytes)


def test_check_chunks(tmp_path):
    (tmp_path / Path("testprodname")).mkdir()
    _create_binary_file(tmp_path / Path("testprodname") / "chunk.0", 1000)
    _create_binary_file(tmp_path / Path("testprodname") / "chunk.1", 1000)
    _create_binary_file(tmp_path / Path("testprodname") / "chunk.2", 948)
    output = _check_chunks(
        {
            tmp_path / Path("testprodname") / "chunk.0": (0, 1000),
            tmp_path / Path("testprodname") / "chunk.1": (1000, 2000),
            tmp_path / Path("testprodname") / "chunk.2": (2000, 2948),
        }
    )
    assert output


def test_check_chunks_invalid_size(tmp_path):
    (tmp_path / Path("testprodname")).mkdir()
    _create_binary_file(tmp_path / Path("testprodname") / "chunk.0", 999)
    _create_binary_file(tmp_path / Path("testprodname") / "chunk.1", 1000)
    _create_binary_file(tmp_path / Path("testprodname") / "chunk.2", 948)
    output = _check_chunks(
        {
            tmp_path / Path("testprodname") / "chunk.0": (0, 1000),
            tmp_path / Path("testprodname") / "chunk.1": (1000, 2000),
            tmp_path / Path("testprodname") / "chunk.2": (2000, 2948),
        }
    )
    assert output is False


def test_check_chunks_chunk_missing(tmp_path):
    (tmp_path / Path("testprodname")).mkdir()
    _create_binary_file(tmp_path / Path("testprodname") / "chunk.0", 999)
    _create_binary_file(tmp_path / Path("testprodname") / "chunk.2", 948)
    output = _check_chunks(
        {
            tmp_path / Path("testprodname") / "chunk.0": (0, 1000),
            tmp_path / Path("testprodname") / "chunk.1": (1000, 2000),
            tmp_path / Path("testprodname") / "chunk.2": (2000, 2948),
        }
    )
    assert output is False


def test_reassemble_from_chunks(tmp_path):
    (tmp_path / Path("testprodname")).mkdir()
    _create_binary_file(tmp_path / Path("testprodname") / "chunk.0", 1000, b"\0")
    _create_binary_file(tmp_path / Path("testprodname") / "chunk.1", 1000, b"\1")
    _create_binary_file(tmp_path / Path("testprodname") / "chunk.2", 948, b"\2")
    output = _reassemble_from_chunks(
        {
            tmp_path / Path("testprodname") / "chunk.0": (0, 1000),
            tmp_path / Path("testprodname") / "chunk.1": (1000, 2000),
            tmp_path / Path("testprodname") / "chunk.2": (2000, 2948),
        },
        tmp_path / "output",
    )
    assert output.stat().st_size == 2948
    with output.open("rb") as outf:
        bindata = outf.read()
        assert bindata[0] == 0
        assert bindata[1000] == 1
        assert bindata[2000] == 2


def _make_download_order(tmp_path):
    order = Order(order_file=tmp_path / "order.yml")
    order.initialize(
        chain=None,
        products=[FakeProduct()],
        output_dir=tmp_path / "output",
        file_pattern=None,
        query=None,
    )
    return order


class _OrderLockProbe(EumdacFutureFunc):
    """Pool worker that needs the order lock, like ReassembleChunkFunc does
    when it calls order.update()."""

    def __init__(self, order, gate, started, result):
        super().__init__()
        self.order = order
        self.gate = gate
        self.started = started
        self.result = result

    def __call__(self):
        self.started.set()
        self.gate.wait(timeout=10)
        if self.order._lock.acquire(timeout=5):
            self.order._lock.release()
            self.result["acquired"] = True


def test_shutdown_drains_pools_without_holding_order_lock(tmp_path):
    """Regression: shutdown must not hold order._lock while draining the pools.

    Workers (e.g. ReassembleChunkFunc calling order.update()) need that lock;
    holding it while waiting for them deadlocks and makes Ctrl+C unkillable.
    """
    order = _make_download_order(tmp_path)
    app = DownloadApp(order=order, datastore=None)
    gate = threading.Event()
    started = threading.Event()
    result = {"acquired": False}
    app.reassembling_executor.pool_submit(_OrderLockProbe(order, gate, started, result))
    assert started.wait(10), "pool worker did not start"

    shutdown_thread = threading.Thread(target=app.shutdown, daemon=True)
    shutdown_thread.start()
    # Give a lock-holding shutdown the time to take order._lock before the worker runs
    time.sleep(0.5)
    gate.set()
    shutdown_thread.join(timeout=15)

    assert not shutdown_thread.is_alive(), "DownloadApp.shutdown() deadlocked on order._lock"
    assert result["acquired"], "pool worker could not get order._lock while the pool was draining"


def test_shutdown_waits_for_inflight_order_writes(tmp_path):
    """shutdown must still take the order lock before returning (issue #159)."""
    order = _make_download_order(tmp_path)
    app = DownloadApp(order=order, datastore=None)

    assert order._lock.acquire(blocking=False)
    done = threading.Event()

    def run_shutdown():
        app.shutdown()
        done.set()

    shutdown_thread = threading.Thread(target=run_shutdown, daemon=True)
    shutdown_thread.start()
    try:
        assert not done.wait(0.5), "shutdown returned while an order write was in flight"
    finally:
        order._lock.release()

    assert done.wait(10), "shutdown did not complete after the order lock was released"
