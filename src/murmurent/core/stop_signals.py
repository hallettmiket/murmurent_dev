"""
Purpose: Let a run that is asked to stop clean up first. While a run holds a
         credential, Control-C, a closed terminal and a polite request to stop
         are only noted. The run asks, at points where stopping is safe,
         whether one came. An exception raised by the signal itself could land
         anywhere: in the middle of the clean-up (a closed terminal sends its
         signal twice), or inside Python's own handling of a program, where it
         can be lost or freeze the run.
Author:  Mike Hallett (with Claude Code)
Date:    2026-12-24
Input:   None.
Output:  ``held``, a context, and ``stop_if_asked``.
"""

from __future__ import annotations

import signal
import sys
import threading
from contextlib import contextmanager
from typing import Any, Iterator

_before: dict[int, Any] = {}    # the signals held, and what each did before
_came = 0                       # the first one that came
_acted_on = False


def _arrived(number: int, _frame: Any) -> None:
    global _came
    _came = _came or number


def stop_if_asked() -> None:
    """Raise once if a stop signal came while signals are held."""
    global _acted_on
    if _before and _came and not _acted_on:
        _acted_on = True
        raise KeyboardInterrupt if _came == signal.SIGINT else SystemExit(128 + _came)


@contextmanager
def held() -> Iterator[None]:
    """Note the stop signals and leave it to ``stop_if_asked`` to act on them.
    One that was not acted on takes effect at the end. A run told to go on
    without its terminal (``nohup``) still does."""
    global _came, _acted_on
    if _before or threading.current_thread() is not threading.main_thread():
        yield
        return
    usual = (signal.SIG_DFL, signal.default_int_handler)
    _came, _acted_on = 0, False
    _before.update({s: signal.getsignal(s) for s in (signal.SIGHUP, signal.SIGTERM, signal.SIGINT)
                    if signal.getsignal(s) in usual})
    try:
        for s in _before:
            signal.signal(s, _arrived)
        yield
    finally:
        try:
            # Control-C last: once it is back it may raise at any line.
            for s, was in _before.items():
                signal.signal(s, was)
            # Looked at only now, so that one that came until the last moment counts.
            # An error already on its way says more, and ends the run as well.
            if sys.exc_info()[0] is None:
                stop_if_asked()
        finally:
            _before.clear()
