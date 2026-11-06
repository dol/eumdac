"""Tests for the signal handler registry.

Regression tests for the Ctrl+C hang: the first signal must run the registered
handlers exactly once, and a repeated signal must force an immediate exit
instead of being silently ignored.
"""

import os
import signal

import pytest

from eumdac.signals import _SignalHandlerRegistry


class FakeExit(BaseException):
    """Simulates os._exit() terminating the process (raises instead)."""

    def __init__(self, code: int) -> None:
        super().__init__(code)
        self.code = code


@pytest.fixture
def registry():
    """Provide a fresh registry, shielding the real process signal handlers."""
    watched_signals = (signal.SIGINT, signal.SIGTERM)
    original_handlers = {sig: signal.getsignal(sig) for sig in watched_signals}
    original_handled = set(_SignalHandlerRegistry.handled_signals)
    _SignalHandlerRegistry.handled_signals.clear()

    yield _SignalHandlerRegistry()

    _SignalHandlerRegistry.handled_signals.clear()
    _SignalHandlerRegistry.handled_signals.update(original_handled)
    for sig, handler in original_handlers.items():
        signal.signal(sig, handler)


@pytest.fixture
def fake_exit(monkeypatch):
    """Replace os._exit with a raiser so tests can observe the exit code."""
    codes: list[int] = []

    def _exit(code: int) -> None:
        codes.append(code)
        raise FakeExit(code)

    monkeypatch.setattr(os, "_exit", _exit)
    return codes


def test_first_signal_runs_all_handlers_then_exits(registry):
    calls: list[str] = []
    registry.register(signal.SIGINT, lambda: calls.append("first"))
    registry.register(signal.SIGINT, lambda: calls.append("second"))

    with pytest.raises(SystemExit) as exc_info:
        registry.handler(signal.SIGINT, None)

    assert exc_info.value.code == 1
    assert calls == ["first", "second"]


def test_repeated_signal_forces_exit(registry, fake_exit):
    calls: list[str] = []
    registry.register(signal.SIGINT, lambda: calls.append("handler"))

    with pytest.raises(SystemExit):
        registry.handler(signal.SIGINT, None)
    assert calls == ["handler"]

    # The second delivery must hard-exit instead of being silently ignored
    with pytest.raises(FakeExit) as exc_info:
        registry.handler(signal.SIGINT, None)

    assert exc_info.value.code == 128 + signal.SIGINT
    assert fake_exit == [128 + signal.SIGINT]
    # The registered handlers must not run a second time
    assert calls == ["handler"]


def test_signal_during_handling_forces_exit(registry, fake_exit):
    """A Ctrl+C arriving while the first handler is still running (e.g. a hung
    shutdown) must force-exit rather than being swallowed."""
    calls: list[str] = []

    def reentrant_handler() -> None:
        calls.append("entered")
        registry.handler(signal.SIGINT, None)  # second Ctrl+C mid-shutdown
        calls.append("resumed")

    registry.register(signal.SIGINT, reentrant_handler)

    with pytest.raises(FakeExit) as exc_info:
        registry.handler(signal.SIGINT, None)

    assert exc_info.value.code == 128 + signal.SIGINT
    # Handlers ran exactly once: the nested delivery did not re-run them
    assert calls.count("entered") == 1


def test_force_exit_uses_signal_specific_exit_code(registry, fake_exit):
    registry.register(signal.SIGTERM, lambda: None)

    with pytest.raises(SystemExit):
        registry.handler(signal.SIGTERM, None)
    with pytest.raises(FakeExit):
        registry.handler(signal.SIGTERM, None)

    assert fake_exit == [128 + signal.SIGTERM]
