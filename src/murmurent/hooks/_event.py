"""Which of Claude Code's hook points a guard was called from.

The guards are registered on two hook points. ``PreToolUse`` fires before a
tool call. ``PreSkillShellCommand`` (Claude Code 2.1.332 or later) fires
before a shell command that a skill or a slash command runs as it loads,
written ``!`command``` in the skill's file; ``PreToolUse`` does not fire for
those. Both hand a guard the same ``tool_name`` and ``tool_input``, so a
guard judges both the same way. Two things differ, and they are here:

* the answer names the hook point it answers (:func:`event_name`);
* at the second hook point Claude Code cannot put a question to the member,
  and treats an "ask" as a refusal. A guard that would ask refuses there
  itself, with a reason that says what to do (:func:`cannot_ask`).
"""
from __future__ import annotations

from typing import Any

TOOL_CALL = "PreToolUse"
SKILL_COMMAND = "PreSkillShellCommand"


def event_name(call: Any) -> str:
    """The hook point ``call`` came from, to name in the answer.

    Anything but the skill hook point is answered as a tool call, which is
    what every guard answered before there were two. So an input with no
    name, or a name this code does not know, changes nothing.
    """
    name = call.get("hook_event_name") if isinstance(call, dict) else None
    return SKILL_COMMAND if name == SKILL_COMMAND else TOOL_CALL


def cannot_ask(call: Any) -> bool:
    """Is ``call`` from a hook point where the member cannot be asked?"""
    return event_name(call) == SKILL_COMMAND


FINAL = ("A refusal is final: stop and tell the member what was refused and why. "
         "Do not make the same change another way (rules/data-storage.md).")


def final(reason: str) -> str:
    """``reason`` followed by the sentence every refusal of a data guard ends
    with. An agent that is told no often looks for another route to the same
    end, and the guards read a command's text and cannot follow every one;
    the rule that a refusal is final is what keeps an agent off them, so it
    is said where the agent reads it: in the refusal itself."""
    reason = reason.strip()
    if not reason:
        return FINAL
    return f"{reason}{'' if reason.endswith(('.', '!', '?')) else '.'} {FINAL}"


def refusal_for_ask(reason: str) -> str:
    """The reason given when a question becomes a refusal."""
    return ("this needs a person's say-so, and Claude Code cannot ask while a skill loads, "
            f"so the command was not run: a person can run it by hand. {reason}").strip()
