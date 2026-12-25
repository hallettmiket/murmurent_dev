"""
Purpose: Let a run that is asked to stop clean up first. While a run holds a
         credential, Control-C, a closed terminal and a polite request to stop
         take effect only at a point where stopping is safe, once, and nothing
         that comes after disturbs the clean-up. A closed terminal sends its
         signal twice, a fraction of a millisecond apart, so one that merely
         raised an exception would break the clean-up the first had begun.
Author:  Mike Hallett (with Claude Code)
Date:    2026-12-24
Input:   None.
Output:  Two contexts, ``held`` and ``may_stop``.
"""

from __future__ import annotations

import signal
import threading
from contextlib import contextmanager
from typing import Any, Iterator

_before: dict[int, Any] = {}    # the signals held, and what each did before
_may_stop = False
_waiting = 0                    # a signal that came while stopping was not safe


def _stop(number: int) -> None:
    global _waiting
    _waiting = 0
    for s in _before:
        signal.signal(s, signal.SIG_IGN)
    raise KeyboardInterrupt if number == signal.SIGINT else SystemExit(128 + number)


def _arrived(number: int, _frame: Any) -> None:
    global _waiting
    if _may_stop:
        _stop(number)
    _waiting = _waiting or number


@contextmanager
def held() -> Iterator[None]:
    """Hold the stop signals, except inside ``may_stop``. One that came and
    was not acted on takes effect at the end. A run told to go on without its
    terminal (``nohup``) still does."""
    global _may_stop, _waiting
    if _before or threading.current_thread() is not threading.main_thread():
        yield
        return
    usual = (signal.SIG_DFL, signal.default_int_handler)
    _before.update({s: signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
                    if signal.getsignal(s) in usual})
    try:
        for s in _before:
            signal.signal(s, _arrived)
        yield
    finally:
        _may_stop, came, _waiting = False, _waiting, 0
        for s, was in _before.items():
            signal.signal(s, was)
        _before.clear()
        if came:
            raise KeyboardInterrupt if came == signal.SIGINT else SystemExit(128 + came)


@contextmanager
def may_stop() -> Iterator[None]:
    """A long wait during which a stop signal takes effect at once, as an
    exception. Outside ``held`` this changes nothing."""
    global _may_stop
    if not _before or threading.current_thread() is not threading.main_thread():
        yield
        return
    try:
        _may_stop = True
        if _waiting:
            _stop(_waiting)
        yield
    finally:
        _may_stop = False
