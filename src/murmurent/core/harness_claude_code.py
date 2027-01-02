"""
Purpose: The Claude Code profile: what ``murmurent install --hooks`` has
         always done (hook and MCP entries merged into ``~/.claude/settings.json``
         and ``~/.claude.json``), behind the :class:`~.harness_policy.Profile`
         interface. Moved here from ``commands/install_cmd.py`` in phase 0 of
         ``docs/harnesses_plan.md`` with no change in effect: a test renders
         the install and compares it byte for byte with what ``main`` wrote.
Author:  Mike Hallett (with Claude Code)
Date:    2026-05-07 (the registrations); 2026-11-16 (the profile)
Input:   An existing ``settings.json`` and ``~/.claude.json``, or none.
Output:  The two files with murmurent's entries merged in; whether anything changed.
         Since 2026-12-23 also permission rules in ``settings.json``: Claude
         Code's file tools are refused murmurent's own secrets, and a person is
         asked before the memory server pushes a draft off the machine (see
         ``permission_rules``).
         Also since then, all of it goes into the folder Claude Code really
         reads, which is not ``~/.claude`` when ``CLAUDE_CONFIG_DIR`` says
         otherwise (see ``config_folder``).
"""

from __future__ import annotations

import copy
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, NamedTuple

from .harness_policy import SAFE_ENV, SAFE_PYTHON, Event, Harness, InstallPaths, Installed, Profile, ToolEvent, TranscriptStore

# Where Claude Code keeps its settings unless told otherwise. Kept for code
# that imports the name; to find the file in use, call
# ``default_settings_path()``, which follows ``CLAUDE_CONFIG_DIR``.
DEFAULT_SETTINGS_PATH = Path("~/.claude/settings.json").expanduser()

# The variable that moves Claude Code to another settings folder. When it is
# set, in the shell or in the ``env`` block of a settings file, Claude Code
# reads nothing under ``~/.claude``: no rules, agents, skills, hooks or
# permission rules (tried on 2.1.357, 23 December 2026). Murmurent therefore
# installs into the folder Claude Code reads, or its guards are not in force.
CONFIG_DIR_VARIABLE = "CLAUDE_CONFIG_DIR"
# Tests, and an install redirected by hand, name the folder with this instead.
CONFIG_DIR_OVERRIDE = "MURMURENT_CC_DIR"
# ``claude auth status`` is asked for the folder only where Claude Code is
# known to be at least this version. An older one may not have the command,
# and could take the two words for a prompt.
ASK_FOLDER_FROM = (2, 1, 347)

# The hook point for a shell command that a skill or a slash command runs as
# it loads (``!`command``` in the skill's file). ``PreToolUse`` does not fire
# for those, so the guards are registered here as well. It exists from Claude
# Code 2.1.332. An older Claude Code opens a warning at every start when its
# settings name a hook point it does not know, so a registration that carries
# ``min_version`` is written only where the version is known to be that or
# later, and taken out again where it is not (Discussion #413, item 1).
SKILL_COMMAND_EVENT = "PreSkillShellCommand"
SKILL_COMMANDS_FROM = (2, 1, 332)


HOOK_REGISTRATIONS: list[dict[str, Any]] = [
    {
        # murmurent agent reporter — writes coloured one-line events for
        # PreToolUse(Agent) and SubagentStop to ~/.murmurent/agents.log,
        # which the VSCode BR pane tails. Uses ``command`` rather than
        # ``module`` because the hook is a bash script, not a Python
        # entrypoint.
        "event": "PreToolUse",
        "matcher": "Agent",
        "command": "bash -p <MURMURENT_COMMONS>/scripts/murmurent_log_agent_event.sh",
        "env": {},
        "label": "murmurent-agent-report-pre",
    },
    {
        "event": "SubagentStop",
        "matcher": None,
        "command": "bash -p <MURMURENT_COMMONS>/scripts/murmurent_log_agent_event.sh",
        "env": {},
        "label": "murmurent-agent-report-stop",
    },
    {
        # Tells each subagent, before its first prompt, which language to
        # write its spoken "Aloud:" line in when the machine has chosen one
        # (`murmurent config speak-language`, #279). Prints nothing for
        # English, so a machine with no choice is unchanged.
        "event": "SubagentStart",
        "matcher": None,
        "command": "bash -p <MURMURENT_COMMONS>/scripts/murmurent_log_agent_event.sh",
        "env": {},
        "label": "murmurent-agent-report-start",
    },
    # The three data-root guards fail closed: ``on_failure: "block"`` becomes
    # ``"onFailure": "block"`` on the written entry, so a guard that cannot
    # start, crashes or times out refuses the tool call instead of letting
    # it through (Claude Code 2.1.295 or later; lookout issue #354, item 2).
    # The logging, context and verdict hooks stay on the default, so a
    # failure in one of them never stops a member's work.
    {
        "event": "PreToolUse",
        "matcher": "Write|Edit|Bash|NotebookEdit",
        "module": "murmurent.hooks.raw_guard",
        "env": {},
        "on_failure": "block",
        "label": "murmurent-raw-guard",
    },
    {
        # Refined data + Obsidian notebook are write-once: new files OK,
        # overwriting / deleting existing files denied (lab versioning
        # convention: write file_2.csv, never overwrite file.csv).
        "event": "PreToolUse",
        "matcher": "Write|Edit|Bash|NotebookEdit",
        "module": "murmurent.hooks.protected_paths",
        "env": {},
        "on_failure": "block",
        "label": "murmurent-protected-paths",
    },
    {
        # The rest of the data root: modifiable/ is free, mothballed/ takes
        # new files only, and everywhere else a new file is fine, an
        # overwrite is refused and a delete asks the member first.
        "event": "PreToolUse",
        "matcher": "Write|Edit|Bash|NotebookEdit",
        "module": "murmurent.hooks.data_root_guard",
        "env": {},
        "on_failure": "block",
        "label": "murmurent-data-root-guard",
    },
    {
        # A watch profile's approval lines (bookworm_watch.md, lookout_watch.md)
        # are written only by a person in a terminal. Fails closed like the
        # data guards: it is what stops an agent approving its own outbound
        # searches.
        "event": "PreToolUse",
        "matcher": "Write|Edit|MultiEdit|Bash|NotebookEdit",
        "module": "murmurent.hooks.watch_approval_guard",
        "env": {},
        "on_failure": "block",
        "label": "murmurent-watch-approval-guard",
    },
    {
        "event": "PreToolUse",
        # Every MCP tool, not only Slack's: Claude Code 2.1.354 can hand a
        # local file to any connector (lookout report #460, item 4). The hook
        # itself leaves murmurent's own four servers alone.
        # The four tools that write a file are here for one thing: in a
        # protected project the hook refuses a write of the text it puts in
        # place of an identifier in what a tool returned (lookout report
        # #506, item 1), which would replace the real number in the file.
        "matcher": "Bash|WebFetch|WebSearch|Write|Edit|MultiEdit|NotebookEdit|mcp__.*",
        # What this hook's matcher was in earlier releases. An install moves
        # the hook out from under one of these, so that it is not left
        # running twice, once for each matcher.
        "former_matchers": ("Bash|WebFetch|WebSearch|mcp__slack__.*|mcp__claude_ai_Slack__.*",
                            "Bash|WebFetch|WebSearch|mcp__.*"),
        "module": "murmurent.hooks.phi_check",
        "env": {"MURMURENT_PHI_HOOK_MODE": "pre"},
        "label": "murmurent-phi-pre",
    },
    {
        # Looks a Python package up on PyPI and in OSV before an agent
        # installs it (``pip install``, ``uv add`` and the like): refuses a
        # name that is not on PyPI or is listed as malicious, asks the member
        # about a version with known advisories. On the default for a failed
        # hook, unlike the data guards: a check that cannot run must not stop
        # every install (docs/install_guard.md).
        "event": "PreToolUse",
        "matcher": "Bash",
        "module": "murmurent.hooks.install_guard",
        "env": {},
        "label": "murmurent-install-guard",
    },
    # The same six, for a shell command a skill runs as it loads. The four
    # guards fail closed here too. Claude Code hands them the command as it
    # does for a Bash tool call, so each judges it the same way; it cannot
    # put a question to the member at this point, so where the third guard
    # would ask, it refuses and says to run the command by hand.
    {
        "event": SKILL_COMMAND_EVENT,
        "matcher": "Bash",
        "module": "murmurent.hooks.raw_guard",
        "env": {},
        "on_failure": "block",
        "min_version": SKILL_COMMANDS_FROM,
        "label": "murmurent-raw-guard-skill",
    },
    {
        "event": SKILL_COMMAND_EVENT,
        "matcher": "Bash",
        "module": "murmurent.hooks.protected_paths",
        "env": {},
        "on_failure": "block",
        "min_version": SKILL_COMMANDS_FROM,
        "label": "murmurent-protected-paths-skill",
    },
    {
        "event": SKILL_COMMAND_EVENT,
        "matcher": "Bash",
        "module": "murmurent.hooks.data_root_guard",
        "env": {},
        "on_failure": "block",
        "min_version": SKILL_COMMANDS_FROM,
        "label": "murmurent-data-root-guard-skill",
    },
    {
        "event": SKILL_COMMAND_EVENT,
        "matcher": "Bash",
        "module": "murmurent.hooks.watch_approval_guard",
        "env": {},
        "on_failure": "block",
        "min_version": SKILL_COMMANDS_FROM,
        "label": "murmurent-watch-approval-guard-skill",
    },
    {
        "event": SKILL_COMMAND_EVENT,
        "matcher": "Bash",
        "module": "murmurent.hooks.phi_check",
        "env": {"MURMURENT_PHI_HOOK_MODE": "pre"},
        "min_version": SKILL_COMMANDS_FROM,
        "label": "murmurent-phi-pre-skill",
    },
    {
        "event": SKILL_COMMAND_EVENT,
        "matcher": "Bash",
        "module": "murmurent.hooks.install_guard",
        "env": {},
        "min_version": SKILL_COMMANDS_FROM,
        "label": "murmurent-install-guard-skill",
    },
    {
        "event": "PostToolUse",
        "matcher": ".*",
        "module": "murmurent.hooks.phi_check",
        "env": {"MURMURENT_PHI_HOOK_MODE": "post"},
        "label": "murmurent-phi-post",
    },
    {
        # In a protected project, refuses a prompt with an attached document,
        # or an attached image that holds a patient identifier or cannot be
        # read (Claude Code 2.1.348 or later lists a prompt's attachments;
        # lookout discussion #426, item 9). An older Claude Code sends no
        # list and the hook does nothing. Like the other two patient-data
        # entries it stays on the default for a failed hook: a hook that
        # cannot start would otherwise stop every prompt in every project.
        "event": "UserPromptSubmit",
        "matcher": ".*",
        "module": "murmurent.hooks.phi_check",
        "env": {"MURMURENT_PHI_HOOK_MODE": "prompt"},
        "label": "murmurent-phi-prompt",
    },
    {
        "event": "UserPromptSubmit",
        "matcher": ".*",
        "module": "murmurent.hooks.context_inject",
        "env": {},
        "label": "murmurent-context-inject",
    },
    {
        # Records each prompt in the personal vault's sessions/<date>/ stream
        # with the time, project, repository and commit (#292), so nobody
        # pastes prompts into the lab notebook. Withholds a prompt that
        # matches a PHI or secret pattern and says so. Never blocks.
        "event": "UserPromptSubmit",
        "matcher": ".*",
        "module": "murmurent.hooks.session_log",
        "env": {},
        "label": "murmurent-session-log",
    },
    {
        "event": "PostToolUse",
        "matcher": ".*",
        "module": "murmurent.hooks.audit",
        "env": {},
        "label": "murmurent-audit",
    },
    {
        # Harvests the "## Gap register" table out of conscience reports under
        # outputs/conscience/ into ~/.murmurent/edid_gaps/ (append-only, per member) and
        # regenerates a local ranked register, so the EDID pool learns what
        # it is missing from reviews that needed something rather than from
        # someone remembering. Never writes docs/edid_resources.md — only the
        # bookworm, with a person's approval, changes what may be cited.
        "event": "PostToolUse",
        "matcher": "Write|Edit|NotebookEdit",
        "module": "murmurent.hooks.conscience_gaps",
        "env": {},
        "label": "murmurent-conscience-gaps",
    },
    {
        # When agents/<x>.md is edited, remind the session once that the agent's
        # training movie was checked against an older version of the file and
        # name the command that re-renders it (#288). A prompt, never a block.
        "event": "PostToolUse",
        "matcher": "Write|Edit|MultiEdit|NotebookEdit",
        "module": "murmurent.hooks.agent_movie",
        "env": {},
        "label": "murmurent-agent-movie",
    },
    # The personal vault follows you between machines without a button:
    # brought in when a session starts, sent as soon as a session writes a
    # note in it, and checked at the end of each reply. Notes marked protected
    # or restricted are never sent. See murmurent.hooks.vault_sync.
    {
        "event": "SessionStart",
        "matcher": None,
        "module": "murmurent.hooks.vault_sync",
        "env": {},
        "label": "murmurent-vault-sync-start",
    },
    {
        "event": "PostToolUse",
        "matcher": "Write|Edit|MultiEdit|NotebookEdit|mcp__murmurent-oracle__.*",
        "module": "murmurent.hooks.vault_sync",
        "env": {},
        "label": "murmurent-vault-sync-write",
    },
    {
        "event": "Stop",
        "matcher": None,
        "module": "murmurent.hooks.vault_sync",
        "env": {},
        "label": "murmurent-vault-sync-stop",
    },
]

MCP_REGISTRATIONS: dict[str, dict[str, Any]] = {
    "murmurent-inventory": {
        "command": sys.executable,
        "args": [*SAFE_PYTHON, "-m", "murmurent.mcp.inventory_server"],
        "env": dict(SAFE_ENV),
    },
    # Personal + Lab Oracle search/get/list/publish. Uses the same
    # python so the server has access to murmurent.core.* (vault
    # resolution, frontmatter parsing, publish flow).
    "murmurent-oracle": {
        "command": sys.executable,
        "args": [*SAFE_PYTHON, "-m", "murmurent.mcp.oracle_server"],
        "env": dict(SAFE_ENV),
    },
    # Per-job deliverable reader for core services. Members of a
    # requesting lab pull their job files through this MCP from any
    # CC session connected to the lab server (Phases 5d + 7).
    "murmurent-core-data": {
        "command": sys.executable,
        "args": [*SAFE_PYTHON, "-m", "murmurent.mcp.core_data_server"],
        "env": dict(SAFE_ENV),
    },
    # Arbitrary reference files (PDFs, spreadsheets, protocols, images,
    # text) under a vault's murmurent_data/ folder — list + read on
    # demand. Distinct from the Oracle (schema-validated markdown facts).
    "murmurent-data": {
        "command": sys.executable,
        "args": [*SAFE_PYTHON, "-m", "murmurent.mcp.data_server"],
        "env": dict(SAFE_ENV),
    },
}

#: Environment settings murmurent sets in ``settings.json`` for every member,
#: unless the member has already chosen a value. The feedback survey interrupts
#: a working session to ask for a rating; the lab asked for it off (#154).
DEFAULT_ENV: dict[str, str] = {
    "CLAUDE_CODE_DISABLE_FEEDBACK_SURVEY": "1",
}

#: The hook whose presence says the commons are installed (the first guard).
INSTALLED_MARKER = "murmurent-raw-guard"

#: The memory server's tool that can push a member's draft to GitHub.
PUBLISH_TOOL = "mcp__murmurent-oracle__oracle_publish_draft"
#: The same tool, only when it is asked to push. Claude Code reads a rule on
#: one parameter of a server's tool from this version on.
PUBLISH_PUSH_RULE = f"{PUBLISH_TOOL}(push:true)"
PARAMETER_RULES_FROM = (2, 1, 352)
#: Where murmurent remembers which permission rules it added, per settings
#: file, so that it never takes out a rule a member wrote. Under the
#: murmurent folder of this machine.
RULES_STATE_FILE = "permission_rules_state.json"


def _expand_placeholders(text: str) -> str:
    """Replace ``<MURMURENT_COMMONS>`` with this machine's commons root.

    Resolved through :func:`commons_root` rather than the clone path, because a
    ``uv tool install`` has no clone: the hook used to point at
    ``~/repos/murmurent/scripts/``, which did not exist there (#159).
    """
    if "<MURMURENT_COMMONS>" not in text:
        return text
    from .commons import commons_root
    return text.replace("<MURMURENT_COMMONS>", str(commons_root()))


def _resolve_command(reg: dict[str, Any]) -> str:
    """Render the shell command for a hook registration.

    Two registration shapes are supported:
      - ``module``: a Python module entrypoint — gets ``$PYTHON -E -P -m
        <module>`` with optional env-var prefixes (the historic shape; covers
        raw_guard, phi_check, audit, etc.). The two options are
        ``SAFE_PYTHON`` and the command starts with ``SAFE_ENV``: the hook
        runs the installed murmurent whatever the project folder holds.
      - ``command``: a literal shell command — typically a path to a
        bash script. Use ``<MURMURENT_COMMONS>`` as a placeholder for the
        commons root (a clone, or the copy inside the installed package);
        it's expanded at install time so the resulting absolute path is
        correct on this machine.
    """
    env = reg.get("env") or {}
    if "command" in reg:
        cmd = _expand_placeholders(str(reg["command"]))
        parts = [f"{k}={v}" for k, v in env.items()] + [cmd]
        return " ".join(parts)
    parts = [f"{k}={v}" for k, v in {**env, **SAFE_ENV}.items()]
    parts.extend([sys.executable, *SAFE_PYTHON, "-m", reg["module"]])
    return " ".join(parts)


def _reg_body(reg: dict[str, Any]) -> str:
    """What identifies ``reg`` inside a command line: the Python module name
    (``module`` registrations) or the script's path (``command`` ones)."""
    body = _expand_placeholders(reg.get("module") or reg.get("command") or "")
    if "command" in reg and body:
        # The script's path, not how it is started: ``bash -p <script>`` has
        # to find the entry an earlier release wrote as ``bash <script>``.
        body = body.split()[-1]
    return body


def _hook_matches(h: Any, reg: dict[str, Any], body: str) -> bool:
    """Is the one hook ``h`` the hook of ``reg``, whatever release wrote it."""
    if not isinstance(h, dict):
        return False
    # The label is written as the hook's ``name``. Matching on it lets a
    # re-install replace an entry whose path has since moved (a clone path
    # on a machine that now runs from the package) instead of leaving the
    # broken one in place beside the new one.
    if reg.get("label") and h.get("name") == reg["label"]:
        return True
    cmd = h.get("command", "")
    if isinstance(cmd, list):
        cmd = " ".join(str(word) for word in cmd)
    if not isinstance(cmd, str):
        return False
    if body and body in cmd:
        return True
    return bool(reg.get("label") and reg["label"] in cmd)


def _is_second_copy(h: Any, reg: dict[str, Any], body: str) -> bool:
    """Is ``h`` certainly a copy of ``reg``'s hook: it carries the name, or it
    starts that very module or script. Stricter than ``_hook_matches``, which
    also takes a command that merely mentions the label; that is enough to
    find the one entry to rewrite, and not enough to delete a hook, which may
    be the member's own (one that reads the audit log, say)."""
    if not isinstance(h, dict):
        return False
    if reg.get("label") and h.get("name") == reg["label"]:
        return True
    cmd = h.get("command", "")
    words = [str(w) for w in cmd] if isinstance(cmd, list) else (cmd.split() if isinstance(cmd, str) else [])
    if "module" in reg:
        return any(a == "-m" and b == body for a, b in zip(words, words[1:]))
    return bool(body) and body in words


def _matches_existing(entry: dict[str, Any], reg: dict[str, Any]) -> bool:
    """Decide whether ``entry`` corresponds to ``reg`` (so we can replace it).

    Identity carries through the ``label`` (always present) and the
    body of the command — either the Python module name (``module``
    registrations) or the script path (``command`` registrations).
    """
    # Matcher equality: both ``None`` and missing-key mean "no matcher"
    # for our purposes; treat them as equivalent so we don't fail to
    # match an existing entry just because the old shape stored
    # ``matcher: null`` and the new shape omits the key.
    if not isinstance(entry, dict):
        return False
    if (entry.get("matcher") or None) != (reg.get("matcher") or None):
        return False
    body = _reg_body(reg)
    return any(_hook_matches(h, reg, body) for h in _inner_hooks(entry))


def _inner_hooks(entry: Any) -> list[Any]:
    """The hooks of one group, where the group is shaped as Claude Code writes
    it: a table whose ``hooks`` is a list. Any other shape holds no hook the
    install could tell apart, so it is read as empty and left where it is."""
    inner = entry.get("hooks") if isinstance(entry, dict) else None
    return inner if isinstance(inner, list) else []


def _new_entry(reg: dict[str, Any]) -> dict[str, Any]:
    """The group Claude Code's settings hold for ``reg``: its matcher, if it
    has one, and its one hook."""
    hook: dict[str, Any] = {
        "type": "command",
        "command": _resolve_command(reg),
        "name": reg["label"],
    }
    # ``on_failure`` is written as Claude Code's ``onFailure`` field, which
    # sits on the hook itself (beside ``command``), not on the matcher group.
    # ``"block"`` makes a failed hook refuse the action; an entry without the
    # field lets the action go ahead, which is Claude Code's default.
    if reg.get("on_failure"):
        hook["onFailure"] = reg["on_failure"]
    new_entry: dict[str, Any] = {"hooks": [hook]}
    matcher = reg.get("matcher")
    if matcher is not None:
        new_entry["matcher"] = matcher
    # Preserve insertion order for diff stability: when an entry has
    # both matcher and hooks, put matcher first to match the existing
    # on-disk shape.
    if "matcher" in new_entry:
        new_entry = {"matcher": new_entry["matcher"], "hooks": new_entry["hooks"]}
    return new_entry


def _ensure_hook(settings: dict[str, Any], reg: dict[str, Any]) -> bool:
    """Ensure ``reg`` is present under ``settings.hooks[reg.event]``.

    Returns True if anything changed.

    The ``matcher`` key is only emitted when the registration carries
    a non-None value. CC's settings parser rejects ``matcher: null``
    (``Expected strings, but received null``), and events like
    ``SubagentStop`` and ``Stop`` don't conceptually have a matcher —
    they fire on every occurrence. Omitting the key is the right
    encoding for matcher-less hooks.
    """
    hooks = settings.setdefault("hooks", {})
    bucket = hooks.setdefault(reg["event"], [])
    new_entry = _new_entry(reg)
    body = _reg_body(reg)

    def copies(entry: Any) -> list[Any]:
        """The hooks in ``entry`` that certainly are this registration's."""
        if not _matches_existing(entry, reg):
            return []
        return [h for h in _inner_hooks(entry) if _is_second_copy(h, reg, body)]

    # The entry to rewrite: one that certainly is this hook where there is
    # one, else the first that looks like it (a command that names the label,
    # which is how an entry from a much older release is found).
    target = next((i for i, entry in enumerate(bucket) if copies(entry)), None)
    if target is None:
        target = next((i for i, entry in enumerate(bucket) if _matches_existing(entry, reg)), None)
    if target is None:
        bucket.append(new_entry)
        return True
    changed = False
    kept: list[Any] = []
    for i, entry in enumerate(bucket):
        mine = copies(entry)
        if i == target:
            # Only this hook is rewritten. A hook of the member's own that
            # shares the group stays where it is, in the same order.
            if not mine:
                mine = [h for h in _inner_hooks(entry) if _hook_matches(h, reg, body)]
            inner: list[Any] = []
            for h in _inner_hooks(entry):
                if not any(h is m for m in mine):
                    inner.append(h)
                elif not any(x is new_entry["hooks"][0] for x in inner):
                    inner.append(new_entry["hooks"][0])
            rewritten = new_entry if len(inner) == 1 else {
                **{k: v for k, v in entry.items() if not (k == "matcher" and v is None)}, "hooks": inner}
            changed = changed or rewritten != entry
            kept.append(rewritten)
            continue
        if not mine:
            kept.append(entry)
            continue
        # A second copy of the same hook, which earlier releases could leave
        # behind when the way a command was written changed. It would go on
        # running the old command beside the new one, so it is taken out.
        # Only a hook that certainly is a copy goes: any other hook sharing
        # its group stays, and so does one that only mentions the label.
        changed = True
        others = [h for h in _inner_hooks(entry) if not any(h is m for m in mine)]
        if others:
            kept.append({**entry, "hooks": others})
    if changed:
        bucket[:] = kept
    return changed


def _is_ours(hook: Any, reg: dict[str, Any]) -> bool:
    """Is ``hook`` the one murmurent wrote for ``reg``? Its ``name`` says so
    and nothing else does: a member's hook that happens to run the same
    module is theirs."""
    return isinstance(hook, dict) and hook.get("name") == reg["label"]


def skill_hooks_readable(settings: dict[str, Any]) -> bool:
    """Is the entry for the skill hook point one murmurent can add to: absent,
    or a list. Any other shape is left exactly as it is."""
    hooks = settings.get("hooks", {})
    return isinstance(hooks, dict) and isinstance(hooks.get(SKILL_COMMAND_EVENT, []), list)


def _ensure_named_hook(settings: dict[str, Any], reg: dict[str, Any]) -> bool:
    """Ensure ``reg`` is under ``settings.hooks[reg.event]``, touching nothing
    there that is not murmurent's own. Returns True if anything changed.

    Used for the skill hook point, where a member may well keep hooks of
    their own. ``_ensure_hook`` replaces a whole group; this replaces one
    hook, found by its name, and leaves the group's other hooks, every other
    group and anything of an unexpected shape where they are. A second copy
    of murmurent's hook, or one under another matcher, is taken out, so the
    guard runs once. An entry for the hook point that is not a list is left
    alone and nothing is written."""
    hooks = settings.get("hooks")
    if not isinstance(hooks, dict) or not isinstance(hooks.get(reg["event"], []), list):
        return False
    bucket = hooks.get(reg["event"], [])
    entry = _new_entry(reg)
    hook = entry["hooks"][0]
    changed = placed = False
    groups: list[Any] = []
    for group in bucket:
        inner = group.get("hooks") if isinstance(group, dict) else None
        if not isinstance(inner, list) or not any(_is_ours(h, reg) for h in inner):
            groups.append(group)
            continue
        fits = (group.get("matcher") or None) == (reg.get("matcher") or None)
        kept: list[Any] = []
        for h in inner:
            if not _is_ours(h, reg):
                kept.append(h)
            elif placed or not fits:
                changed = True                  # a second copy, or one under another matcher
            else:
                placed = True
                changed = changed or h != hook
                kept.append(hook)
        if kept:
            groups.append({**group, "hooks": kept})
    if not placed:
        groups.append(entry)
        changed = True
    if changed:
        hooks[reg["event"]] = groups
    return changed


def _under_former_matcher(settings: dict[str, Any], reg: dict[str, Any]) -> list[tuple[int, list[Any]]]:
    """Where ``reg``'s hook still sits under a matcher an earlier release
    gave it: (position of the group, the hooks in it that certainly are
    ``reg``'s). Empty for a registration whose matcher never changed, and
    for settings of a shape murmurent does not know."""
    former = tuple(reg.get("former_matchers") or ())
    hooks = settings.get("hooks")
    bucket = hooks.get(reg["event"]) if former and isinstance(hooks, dict) else None
    if not isinstance(bucket, list):
        return []
    body = _reg_body(reg)
    found: list[tuple[int, list[Any]]] = []
    for i, group in enumerate(bucket):
        inner = group.get("hooks") if isinstance(group, dict) else None
        # ``in`` on a tuple compares with ==, so a matcher that is not a
        # string (a list, say) is simply not one of them.
        if not isinstance(inner, list) or group.get("matcher") not in former:
            continue
        mine = [h for h in inner if _is_second_copy(h, reg, body)]
        if mine:
            found.append((i, mine))
    return found


def hooks_under_a_former_matcher(settings: dict[str, Any]) -> list[str]:
    """The names of murmurent's hooks that still watch what an earlier
    release had them watch. ``murmurent install --hooks`` moves each one;
    the doctor says so until it has."""
    return [reg["label"] for reg in HOOK_REGISTRATIONS if _under_former_matcher(settings, reg)]


def _leave_former_matcher(settings: dict[str, Any], reg: dict[str, Any]) -> bool:
    """Move ``reg``'s hook out from under a matcher an earlier release gave
    it. Returns True if anything changed.

    A group that holds nothing but the hook takes the new matcher where it
    stands, and ``_ensure_hook`` then rewrites it there. From a group a
    member shares with it, only the hook is taken out: the member's hooks
    keep the matcher they were written for, and ``_ensure_hook`` writes
    murmurent's under the new one. Only a hook that certainly is this one
    is touched (``_is_second_copy``)."""
    found = _under_former_matcher(settings, reg)
    if not found:
        return False
    bucket = settings["hooks"][reg["event"]]
    for i, mine in reversed(found):
        group = bucket[i]
        others = [h for h in group["hooks"] if not any(h is m for m in mine)]
        if others:
            bucket[i] = {**group, "hooks": others}
        else:
            bucket[i] = {**group, "matcher": reg["matcher"]}
    return True


def _has_named_hook(settings: dict[str, Any], reg: dict[str, Any]) -> bool:
    """Is a hook carrying ``reg``'s own name already under its hook point."""
    hooks = settings.get("hooks")
    bucket = hooks.get(reg["event"]) if isinstance(hooks, dict) else None
    for group in bucket if isinstance(bucket, list) else ():
        inner = group.get("hooks") if isinstance(group, dict) else None
        if isinstance(inner, list) and any(_is_ours(h, reg) for h in inner):
            return True
    return False


def ensure_hooks(settings: dict[str, Any], version: tuple[int, ...] | None) -> tuple[bool, bool]:
    """Write every hook registration into ``settings``, as an install does on
    a Claude Code of ``version``. Returns (anything changed, a hook was taken
    out because this Claude Code is too old for it). The doctor runs the same
    pass on a copy, to say what an install would and would not rewrite."""
    changed = removed = False
    for reg in HOOK_REGISTRATIONS:
        if _leave_former_matcher(settings, reg):
            changed = True
        least = reg.get("min_version")
        if least is None:
            if _ensure_hook(settings, reg):
                changed = True
        elif version is None:
            # It may be old or new: neither add nor remove, and the install
            # says so. A hook of ours that is already there is still
            # rewritten, so its command is never left the old way.
            if _has_named_hook(settings, reg) and _ensure_named_hook(settings, reg):
                changed = True
        elif version >= tuple(least):
            if _ensure_named_hook(settings, reg):
                changed = True
        elif _remove_hook(settings, reg):
            changed = removed = True
    return changed, removed


def _remove_hook(settings: dict[str, Any], reg: dict[str, Any]) -> bool:
    """Take ``reg`` out of ``settings.hooks[reg.event]``, where murmurent
    wrote it on a newer Claude Code than the one here now. Only a hook that
    carries ``reg``'s own name goes; a hook a member wrote for the same hook
    point stays, and so does anything of an unexpected shape. A group or a
    hook point left empty is removed with it. Returns True if anything
    changed."""
    hooks = settings.get("hooks")
    bucket = hooks.get(reg["event"]) if isinstance(hooks, dict) else None
    if not isinstance(bucket, list):
        return False
    changed = False
    kept_groups: list[Any] = []
    for group in bucket:
        inner = group.get("hooks") if isinstance(group, dict) else None
        if not isinstance(inner, list):
            kept_groups.append(group)
            continue
        kept = [h for h in inner if not _is_ours(h, reg)]
        if len(kept) == len(inner):
            kept_groups.append(group)
            continue
        changed = True
        if kept:
            kept_groups.append({**group, "hooks": kept})
    if changed:
        if kept_groups:
            hooks[reg["event"]] = kept_groups
        else:
            del hooks[reg["event"]]
    return changed


def _fires_on_bash(matcher: Any) -> bool:
    """Does a group with this matcher fire for a shell command? No matcher,
    ``*`` and ``.*`` fire for everything; else ``Bash`` has to be one of the
    names between the bars."""
    if matcher is None or matcher == "":
        return True
    return isinstance(matcher, str) and (matcher in ("*", ".*") or "Bash" in matcher.split("|"))


def missing_skill_command_guards(settings: dict[str, Any]) -> list[str]:
    """The labels of the guards that ``settings`` does not register for a
    command a skill runs as it loads, under a matcher that fires for a shell
    command. Empty when all are there. Reads any shape without raising."""
    hooks = settings.get("hooks") if isinstance(settings, dict) else None
    bucket = hooks.get(SKILL_COMMAND_EVENT) if isinstance(hooks, dict) else None
    named: set[str] = set()
    for group in bucket if isinstance(bucket, list) else []:
        inner = group.get("hooks") if isinstance(group, dict) else None
        if not isinstance(inner, list) or not _fires_on_bash(group.get("matcher")):
            continue
        named.update(h["name"] for h in inner if isinstance(h, dict) and isinstance(h.get("name"), str))
    return [reg["label"] for reg in HOOK_REGISTRATIONS
            if reg["event"] == SKILL_COMMAND_EVENT and reg["label"] not in named]


def _skill_guards_note(version: tuple[int, ...] | None, removed: bool, settings: dict[str, Any]) -> str:
    """What to tell the member about the guards on a skill's commands, or
    ``""`` when they are in place and there is nothing to tell."""
    first = ".".join(map(str, SKILL_COMMANDS_FROM))
    asked = shutil.which("claude")
    asked = f"the `claude` at {asked}" if asked else "no `claude` was found on the path"
    if version is None:
        state = ("were left as they are" if not missing_skill_command_guards(settings)
                 else "were not put on")
        return (f"The guards on commands a skill runs as it loads {state}: they need Claude Code {first} or "
                f"later, and the version here could not be read ({asked}). Make sure `claude --version` "
                "works in this shell, then run this again.")
    if version < SKILL_COMMANDS_FROM:
        here = ".".join(map(str, version))
        if removed:
            return (f"The guards on commands a skill runs as it loads were removed: {asked} is version {here}, "
                    f"which is older than {first} and warns at every start about entries it does not know. "
                    "If you work in a newer Claude Code that reads the same settings, put its `claude` first "
                    "on the path and run this again.")
        return (f"The guards were not put on commands a skill runs as it loads: that needs Claude Code {first} "
                f"or later, and {asked} is version {here}. Update Claude Code, then run this again.")
    if not skill_hooks_readable(settings):
        return (f"The guards were not put on commands a skill runs as it loads: \"{SKILL_COMMAND_EVENT}\" under "
                "\"hooks\" in the settings file is not a list, so murmurent leaves it alone. Correct it by hand, "
                "then run this again.")
    return ""


def _ensure_env(settings: dict[str, Any]) -> bool:
    """Add each ``DEFAULT_ENV`` entry to ``settings.env`` if it is not there.

    A value the member already set is left alone, even if it differs: this is
    a default, not a policy. Returns True if anything changed.
    """
    env = settings.setdefault("env", {})
    changed = False
    for key, value in DEFAULT_ENV.items():
        if key not in env:
            env[key] = value
            changed = True
    return changed


def _ensure_mcp(settings: dict[str, Any]) -> bool:
    """Ensure each entry in ``MCP_REGISTRATIONS`` is in ``settings.mcpServers``.

    Kept for back-compat: prior murmurent releases wrote MCPs to
    ``~/.claude/settings.json``. Claude Code actually reads them from
    ``~/.claude.json`` (see :func:`_ensure_mcp_claude_json`), so this
    function's writes are effectively no-ops for runtime — but other
    tooling may still inspect ~/.claude/settings.json, so we keep
    populating it.
    """
    changed = False
    servers = settings.setdefault("mcpServers", {})
    for name, spec in MCP_REGISTRATIONS.items():
        if servers.get(name) != spec:
            servers[name] = spec
            changed = True
    return changed


class McpFileUnreadable(Exception):
    """``.claude.json`` exists and cannot be read as Claude Code writes it.
    The file also holds the member's login and project history, so it is
    left exactly as it is; it used to be replaced by an empty one."""

    def __init__(self, path: Path, why: str) -> None:
        super().__init__(f"{path}: {why}")
        self.path = path


def _ensure_mcp_claude_json(target: Path | None = None) -> bool:
    """Write MCP entries to ``~/.claude.json`` so Claude Code actually
    picks them up. Without this, ``claude mcp list`` doesn't see our
    servers and members can't reach the murmurent MCPs.

    Idempotent. Preserves any entries the user added by hand (e.g.
    slack). Writes at user scope (top-level ``mcpServers`` key).
    """
    target = target or default_mcp_path()
    data: Any = {}
    if target.is_file():
        try:
            data = json.loads(target.read_text(encoding="utf-8") or "{}")
        except RecursionError:
            raise McpFileUnreadable(target, "it is nested too deeply to read") from None
        except (OSError, ValueError) as exc:
            raise McpFileUnreadable(target, str(exc)) from exc
        try:
            json.dumps(data, indent=2, allow_nan=False)     # as it is written below
        except RecursionError:
            raise McpFileUnreadable(target, "it is nested too deeply to write back") from None
        except ValueError:
            raise McpFileUnreadable(target, "it holds a number too large to write back as JSON") from None
    if not isinstance(data, dict) or not isinstance(data.get("mcpServers", {}), dict):
        raise McpFileUnreadable(target, "it is not shaped as Claude Code writes it")
    servers = data.setdefault("mcpServers", {})
    changed = False
    for name, spec in MCP_REGISTRATIONS.items():
        if servers.get(name) != spec:
            servers[name] = spec
            changed = True
    if changed:
        # Written beside the file and moved into place, so that a stop half
        # way never leaves a cut-off file: it also holds the member's login.
        # A linked file is written where the link points, and the new file
        # keeps the old one's permissions (owner-only when there was none).
        real = target.resolve()
        real.parent.mkdir(parents=True, exist_ok=True)
        handle, name = tempfile.mkstemp(dir=real.parent, prefix=real.name + ".", suffix=".murmurent_tmp")
        beside = Path(name)
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as out:
                out.write(json.dumps(data, indent=2) + "\n")
            if real.exists():
                shutil.copymode(real, beside)
            beside.replace(real)
        except BaseException:
            beside.unlink(missing_ok=True)
            raise
    return changed


def _rule_path(folder: Path) -> str:
    """``folder`` as a permission rule names it: ``~/...`` under the home
    folder, else ``//...`` from the top of the disk. In a rule a single
    leading ``/`` does not mean that; it means the folder of the settings
    file. A character that a rule reads as a wildcard is escaped, so a folder
    whose own name holds a ``*`` or a ``[`` is named and nothing else is.

    A relative folder is taken against the folder this runs in, as the rest
    of murmurent takes a relative ``MURMURENT_HOME``. A ``~`` is not expanded,
    because murmurent does not expand one in that setting either: the rule
    has to name the folder the secret is really kept in."""
    import os

    full = Path(os.path.abspath(str(folder)))
    home = Path(os.path.abspath(str(Path.home())))
    try:
        parts, lead = full.relative_to(home).parts, "~"
    except ValueError:
        parts, lead = full.parts[1:], "/"
    return "/".join([lead, *(re.sub(r"([\\*?\[\]])", r"\\\1", part) for part in parts)])


def _runs_folder() -> Path:
    """The folder ``run_cards.runs_dir`` keeps job cards in, worked out as it
    does but without creating it."""
    import os

    from . import run_cards

    home = Path(os.environ.get("MURMURENT_HOME") or (Path.home() / ".murmurent")).expanduser()
    return home.resolve() / run_cards.RUNS_SUBDIR


def _secret_places() -> list[tuple[Path, str]]:
    """Each place murmurent keeps a secret on this machine, as a folder and
    the pattern of the file under it. A ``*`` in a pattern is a wildcard.

    The keyring keeps the last value of whatever it unpacks beside it as
    ``<file>.bak``, so each key is listed with that copy. The public half of
    a key (``.pub``) is never listed."""
    from . import age_crypto, centre_root, idkeys, keyring, run_cards
    from .project_unit import murmurent_home

    home = Path.home()
    config = home / ".config" / "murmurent"
    places: list[tuple[Path, str]] = [
        (config, "slack-token*"),                   # the token, and its .bak
        (config, "groups/*/slack-token*"),          # each group's own
    ]
    for key in (keyring.identity_path(),            # this machine's key to the keyring
                idkeys.private_key_path(),          # the member's signing key
                centre_root.root_key_path(),        # the centre's root key, on the mayor's machine
                age_crypto.default_key_path()):     # the key that opens join requests
        places += [(key.parent, key.name), (key.parent, key.name + ".bak")]
    cores = murmurent_home() / "cores"
    places += [
        (cores, "*/google_calendar.json"),
        (cores, "*/google_oauth_client.json"),
        (home / ".murmurent", "dashboard_secret"),                      # signs the dashboard's sessions
        (murmurent_home() / "runs", f"*{run_cards.ENV_SUFFIX}"),         # a job's saved environment
        # ... and where the job code itself puts it, which reads the setting
        # its own way (a ~ expanded, links followed). Usually the same folder.
        (_runs_folder(), f"*{run_cards.ENV_SUFFIX}"),
        (home / ".murmurent_backups", "reset_*.tgz"),                   # a reset's copy of the whole folder
    ]
    return places


def secret_read_rules() -> list[str]:
    """One ``Read(...)`` rule for each place murmurent keeps a secret on this
    machine: the Slack tokens, the private keys, the calendar credentials,
    the dashboard's secret, saved job environments, the backups of a reset.

    A rule in ``permissions.deny`` holds in every permission mode and for
    subagents. It stops Claude Code's own file tools and the plain reads it
    recognises in a shell command (``cat``, ``head``). With the sandbox on it
    stops every program. Without the sandbox, a program an agent runs can
    still open the file, so this is a guardrail and not a perimeter."""
    rules: list[str] = []
    for folder, pattern in _secret_places():
        rule = f"Read({_rule_path(folder)}/{pattern})"
        if rule not in rules:
            rules.append(rule)
    return rules


def _murmurents_shape(rule: str) -> bool:
    """Is ``rule`` one murmurent could have written: the rule on the publish
    tool in either form, or a ``Read`` rule that ends as one of the secret
    places does, the name of its folder included (``keys/id_ed25519``, not
    any ``id_ed25519``), whatever comes before that (the murmurent folder may
    have moved since). Only such a rule is ever taken out again, whatever the
    note of murmurent's rules says."""
    if rule in (PUBLISH_TOOL, PUBLISH_PUSH_RULE):
        return True
    return rule.startswith("Read(") and any(
        rule.endswith(f"/{folder.name}/{pattern})") for folder, pattern in _secret_places())


def claude_code_version() -> tuple[int, ...] | None:
    """The version of the ``claude`` on this machine's path, or None when
    there is none or it does not say."""
    exe = shutil.which("claude")
    if not exe:
        return None
    try:
        done = subprocess.run([exe, "--version"], capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode != 0:
        return None         # a claude that cannot start may name another program's version
    found = re.match(r"\s*(\d+)\.(\d+)\.(\d+)", done.stdout.decode("utf-8", "replace"))
    return tuple(int(part) for part in found.groups()) if found else None


#: From this version a subagent no longer mixes up facts between web pages it
#: fetched at the same time, the mistake the bookworm, the clerk and the
#: prospector exist to prevent. ``docs/setup.md`` asks for it or later.
WEB_PAGES_KEPT_APART_FROM = (2, 1, 349)


def default_mcp_path() -> Path:
    """``~/.claude.json``, where Claude Code reads a member's MCP servers."""
    return Path.home() / ".claude.json"


def _old_version_note(version: tuple[int, ...] | None) -> str:
    """What to tell a member whose Claude Code is older than the version
    ``docs/setup.md`` asks for; empty when it is new enough or not known."""
    if version is None or version >= WEB_PAGES_KEPT_APART_FROM:
        return ""
    least = ".".join(map(str, WEB_PAGES_KEPT_APART_FROM))
    return (f"Claude Code {'.'.join(map(str, version))} is older than {least}. Before {least} an agent that "
            "read several web pages at once could report a fact from one page as coming from another, "
            "so a citation or a deadline could carry the wrong source. Update Claude Code (claude update).")


class ConfigFolder(NamedTuple):
    """The folder Claude Code reads its settings from, and how murmurent
    learnt it: ``override`` (``MURMURENT_CC_DIR``), ``claude`` (Claude Code
    said so), ``variable`` (``CLAUDE_CONFIG_DIR`` in this environment),
    ``settings_file`` (the same variable, read out of ``~/.claude/settings.json``
    because Claude Code could not be asked) or ``default``.

    ``problem`` is something the member should be told about the folder.
    ``refused`` is set when there is no one folder to write to: nothing is
    then installed, and ``path`` is ``~/.claude`` only so that a caller that
    reads has somewhere to look."""

    path: Path
    source: str
    problem: str = ""
    refused: str = ""

    @property
    def moved(self) -> bool:
        """Is this some folder other than ``~/.claude``? A link to it is not."""
        return not _same_folder(self.path, Path.home() / ".claude")

    @property
    def confirmed(self) -> bool:
        """Did Claude Code itself name the folder?"""
        return self.source == "claude"


def _same_folder(a: Path, b: Path) -> bool:
    import os

    try:
        return os.path.realpath(str(a)) == os.path.realpath(str(b))
    except (OSError, ValueError):
        return str(a) == str(b)


def claude_code_folder() -> str | None:
    """The settings folder the ``claude`` on this machine's path says it
    uses, exactly as it says it, or None when it cannot be asked.

    Claude Code is asked because it alone knows: the variable can be set in a
    settings file's ``env`` block, where this process never sees it.
    ``claude auth status`` answers without a login. Its answer also holds the
    account's details; only the one field is read, and nothing of it is kept
    or printed. It is asked from the home folder, so that the answer never
    depends on the folder this runs in, and once for each setting the answer
    could depend on: the doctor needs the folder for several of its lines."""
    import os

    exe = shutil.which("claude")
    if not exe:
        return None
    home = str(Path.home())
    key = (exe, os.environ.get(CONFIG_DIR_VARIABLE, ""), home)
    if key not in _ASKED:
        _ASKED[key] = _ask(exe, home)
    return _ASKED[key]


_ASKED: dict[tuple[str, ...], str | None] = {}


def _ask(exe: str, home: str) -> str | None:
    import os

    version = claude_code_version()
    if version is None or version < ASK_FOLDER_FROM:
        return None
    said: Any = None
    # Asked, Claude Code makes its folder if it is not there. Whatever it
    # makes for this question is made for the member alone, whatever the
    # umask: the folder will hold commands that run as them.
    private = {"umask": 0o077} if hasattr(os, "getuid") else {}
    try:
        done = subprocess.run([exe, "auth", "status"], capture_output=True, timeout=20,
                              stdin=subprocess.DEVNULL, cwd=home if os.path.isdir(home) else "/", **private)
        said = json.loads(done.stdout.decode("utf-8", "replace"))
    except (OSError, subprocess.SubprocessError, ValueError, RecursionError):
        pass
    folder = said.get("configDirectory") if isinstance(said, dict) else None
    if not isinstance(folder, str) or not folder.strip() or "\0" in folder:
        return None
    return folder


def _variable_in_settings_file() -> str:
    """``CLAUDE_CONFIG_DIR`` as the ``env`` block of ``~/.claude/settings.json``
    sets it, or ``""``. Claude Code obeys that entry, so it is read here when
    Claude Code itself cannot be asked. Reads any content without raising."""
    try:
        file = Path.home() / ".claude" / "settings.json"
        if not file.is_file():          # nothing there, or a named pipe, which would be waited on for ever
            return ""
        settings = json.loads(file.read_text(encoding="utf-8"))
        value = settings["env"][CONFIG_DIR_VARIABLE]
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return ""
    return value if isinstance(value, str) and "\0" not in value else ""


def _found_folder() -> ConfigFolder:
    """The folder Claude Code reads, leaving the override aside."""
    import os

    variable = os.environ.get(CONFIG_DIR_VARIABLE, "")
    said = claude_code_folder()
    if said:
        raw, source = said, "claude"
    elif variable.strip():
        raw, source = variable, "variable"
    else:
        raw, source = _variable_in_settings_file(), "settings_file"
    default = Path.home() / ".claude"
    if not raw.strip():
        return ConfigFolder(default, "default", _folder_risk(default, moved=False))
    if not os.path.isabs(raw):
        return ConfigFolder(default, source, refused=(
            f"{CONFIG_DIR_VARIABLE} is \"{raw}\", which is not a full path. Claude Code takes it as it stands "
            "(a ~ is not expanded), so it reads a different folder from each folder it is started in, and "
            f"there is no one folder to install into. Set {CONFIG_DIR_VARIABLE} to a full path."))
    folder = ConfigFolder(Path(raw), source)
    return folder._replace(problem=_folder_risk(folder.path, moved=folder.moved))


def _group_is_the_members_own(gid: int) -> bool:
    """Is ``gid`` the member's private group: their own first group, named
    after them, with nobody else listed in it? Many machines give each
    account such a group and make new folders writable by it, which opens
    them to nobody. Anything that cannot be read counts as no."""
    import os

    try:
        import grp
        import pwd

        me = pwd.getpwuid(os.getuid())
        group = grp.getgrgid(gid)
    except (ImportError, KeyError, OSError, ValueError, OverflowError):
        return False
    return gid == me.pw_gid and group.gr_name == me.pw_name and all(m == me.pw_name for m in group.gr_mem)


def _folder_risk(folder: Path, *, moved: bool) -> str:
    """What is unsafe about who may write to ``folder`` or its settings file,
    or ``""``. The settings file holds commands that run as the member, so
    whoever can write it can run a command as them. A folder anyone can write
    to, or that belongs to another account, is always said. A folder its
    group can write to is said only for a folder that was moved, and only
    when that group is not the member's own private one: the default folder
    is group-writable on many machines, and a moved one is often under a
    shared area."""
    import os

    if not hasattr(os, "getuid"):
        return ""               # Windows keeps permissions another way
    said: list[str] = []
    open_to: list[str] = []
    foreign = False
    enter = 0o011               # who may enter the folder, and so reach the file in it
    for place in (folder, folder / "settings.json"):
        try:
            found = os.stat(place)
        except (OSError, ValueError):
            continue
        if place == folder:
            enter = found.st_mode
        elif os.path.islink(place):
            # A link: the file is reached through the folder it is really in.
            try:
                enter = os.stat(os.path.dirname(os.path.realpath(place))).st_mode
            except (OSError, ValueError):
                enter = 0o011
        if found.st_uid != os.getuid():
            said.append(f"{place} belongs to another account")
            foreign = True
        elif found.st_mode & 0o002 and enter & 0o001:
            said.append(f"anyone on this computer can write to {place}")
            open_to.append(str(place))
        elif moved and found.st_mode & 0o020 and enter & 0o010 and not _group_is_the_members_own(found.st_gid):
            said.append(f"its group can write to {place}")
            open_to.append(str(place))
    if not said:
        return ""
    # A folder that is someone else's cannot be made safe by its permissions,
    # and no command is offered for it: the cure is a folder of one's own.
    # Some shared disks keep a folder writable by its group whatever is asked
    # of them (the command succeeds and changes nothing), so the cure names
    # the other way out as well.
    cure = (f"Use a folder that is yours alone: point {CONFIG_DIR_VARIABLE} at one, or unset it."
            if foreign else "Take that away with: chmod go-w " + " ".join(shlex.quote(p) for p in open_to)
            + f" (if that changes nothing, the disk does not allow it: point {CONFIG_DIR_VARIABLE} at a folder "
              "on a disk that does, such as one under your home folder)")
    return "Claude Code's settings hold commands that run as you, and " + "; ".join(said) + ". " + cure


def config_folder() -> ConfigFolder:
    """The folder Claude Code reads on this machine: where the rules, agents,
    skills, hooks and permission rules have to be for a session to have them.

    In order: the folder Claude Code itself reports; ``CLAUDE_CONFIG_DIR``
    from this environment, where Claude Code could not be asked; the same
    variable as ``~/.claude/settings.json`` sets it; else ``~/.claude``. A
    test, or a member who means it, names a folder with ``MURMURENT_CC_DIR``
    instead, and ``problem`` then says when that is not the folder Claude
    Code reads.

    Never raises, and never depends on the folder this runs in."""
    import os

    found = _found_folder()
    override = os.environ.get(CONFIG_DIR_OVERRIDE)
    if not override:
        return found
    try:
        path = Path(override).expanduser()
    except (RuntimeError, ValueError):          # a ~ with no home to stand for
        path = Path(override)
    if not path.is_absolute():
        return ConfigFolder(found.path, "override", refused=(
            f"{CONFIG_DIR_OVERRIDE} is \"{override}\", which is not a full path, so the folder it names "
            f"depends on the folder this runs in. Set it to a full path, or unset it."))
    said = [_folder_risk(path, moved=not _same_folder(path, Path.home() / ".claude"))]
    if not found.refused and not _same_folder(path, found.path):
        said.insert(0, f"{CONFIG_DIR_OVERRIDE} is set, so murmurent works in {path}, and Claude Code reads "
                       f"{found.path}. Murmurent's rules and guards are in force only in the folder Claude "
                       f"Code reads. Unset {CONFIG_DIR_OVERRIDE} unless you mean this.")
    return ConfigFolder(path, "override", " ".join(text for text in said if text))


def config_dir() -> Path:
    """``config_folder().path``, for a caller that only needs the folder."""
    return config_folder().path


def default_settings_path() -> Path:
    """The ``settings.json`` Claude Code reads on this machine."""
    return config_dir() / "settings.json"


def connector_file(folder: ConfigFolder) -> Path:
    """The file Claude Code keeps a member's own MCP servers in. It is
    ``~/.claude.json`` beside the default folder, and ``.claude.json`` inside
    the folder once the variable names one, also when the variable names
    ``~/.claude`` itself (tried on 2.1.357)."""
    import os

    if folder.source in ("override", "default") or folder.refused:
        return Path.home() / ".claude.json"
    named = os.environ.get(CONFIG_DIR_VARIABLE, "").strip() or _variable_in_settings_file().strip()
    return folder.path / ".claude.json" if folder.moved or named else Path.home() / ".claude.json"


def folder_note(folder: ConfigFolder) -> str:
    """What to tell the member about the folder, or ``""`` when Claude Code
    reads ``~/.claude`` and there is nothing to tell."""
    said: list[str] = []
    if folder.moved and folder.source != "override" and not folder.refused:
        how = {"claude": f"Claude Code says so: {CONFIG_DIR_VARIABLE} is set, in this shell or in one of its "
                         "settings files",
               "variable": f"{CONFIG_DIR_VARIABLE} is set; Claude Code could not be asked, so this is assumed",
               "settings_file": f"{CONFIG_DIR_VARIABLE} is set in ~/.claude/settings.json; Claude Code could "
                                "not be asked, so this is assumed"}[folder.source]
        said.append(f"Claude Code on this computer reads {folder.path}, not ~/.claude ({how}). Murmurent "
                    "works in that folder. Anything in ~/.claude is left as it is; Claude Code does not read it.")
    said += [text for text in (folder.problem, folder.refused) if text]
    return " ".join(said)


def make_private(folder: Path) -> None:
    """Create ``folder`` if it is not there, for its owner alone. Claude
    Code's settings hold commands that run as the member, so a folder
    murmurent makes for them is not left open to a group by the umask. A
    folder that already exists is not changed. Folders that have to be made
    on the way are made the same: whoever can write to a parent can move
    the folder aside and put another in its place."""
    missing: list[Path] = []
    here = folder
    while not here.exists() and here != here.parent:
        missing.append(here)
        here = here.parent
    for one in reversed(missing):
        one.mkdir(mode=0o700, exist_ok=True)
        try:
            one.chmod(0o700)        # mkdir's mode is cut by the umask, never widened; this is for a setgid parent
        except OSError:
            pass


def installed_in(folder: Path) -> bool:
    """Does ``folder`` hold murmurent's hooks and its rules? Reads any
    content without raising."""
    try:
        if not (folder / "settings.json").is_file():        # a named pipe would be waited on for ever
            return False
        text = (folder / "settings.json").read_text(encoding="utf-8", errors="replace")
        return f'"{INSTALLED_MARKER}"' in text and (folder / "rules").is_dir()
    except (OSError, ValueError):
        return False


def permission_rules(version: tuple[int, ...] | None = None) -> dict[str, list[str]]:
    """The permission rules murmurent writes, by list: ``deny`` and ``ask``.

    ``ask`` holds one rule, on the memory server's publish tool. Where Claude
    Code is new enough to read a rule on one parameter, a person is asked only
    when a draft is to be pushed to GitHub. Where it is older, or its version
    is not known, the rule is on the whole tool, a form every version reads:
    a rule an old version cannot read is not worth the risk to the rest of
    the file, which holds the data guards."""
    narrow = version is not None and version >= PARAMETER_RULES_FROM
    return {"deny": secret_read_rules(), "ask": [PUBLISH_PUSH_RULE if narrow else PUBLISH_TOOL]}


def _rules_state_path() -> Path:
    from .project_unit import murmurent_home
    return murmurent_home() / RULES_STATE_FILE


def _read_rules_state(path: Path) -> dict[str, dict[str, list[str]]]:
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return state if isinstance(state, dict) else {}


def permissions_readable(settings: dict[str, Any]) -> bool:
    """Is ``settings.permissions`` shaped as Claude Code writes it: absent, or
    a table whose ``deny`` and ``ask`` are lists of text. Murmurent changes no
    other shape, and neither the install nor the doctor can mend one."""
    perms = settings.get("permissions", {})
    if not isinstance(perms, dict):
        return False
    return all(isinstance(perms.get(kind, []), list) and all(isinstance(rule, str) for rule in perms.get(kind, []))
               for kind in ("deny", "ask"))


def _ensure_permissions(settings: dict[str, Any], wanted: dict[str, list[str]],
                        ours: dict[str, list[str]]) -> tuple[bool, dict[str, list[str]]]:
    """Put the rules in ``wanted`` into ``settings.permissions``.

    ``ours`` is what murmurent added to this file before. A rule in it that is
    no longer wanted is taken out; every other rule in the file is a member's
    and stays where it is. Returns whether the settings changed, and the rules
    that are murmurent's now: those it added, not those a member already had.
    A ``permissions`` entry that is not shaped as Claude Code writes it (not a
    table, a list that is no list, a rule that is no text) is left alone.

    The note in ``ours`` is not trusted further than it has to be: a rule is
    taken out only when it also has the shape of a rule murmurent writes, so
    a damaged note cannot cost a member a rule of their own."""
    if not permissions_readable(settings):
        return False, ours
    perms = settings.get("permissions", {})
    changed = False
    now: dict[str, list[str]] = {}
    for kind, rules in wanted.items():
        have = list(perms.get(kind, []))
        before = {rule for rule in ours.get(kind, []) if _murmurents_shape(rule)}
        kept = [rule for rule in have if rule not in before or rule in rules]
        new = kept + [rule for rule in rules if rule not in kept]
        now[kind] = [rule for rule in rules if rule in before or rule not in have]
        if new != have:
            changed = True
            if new:
                perms[kind] = new
            else:
                perms.pop(kind, None)
    if changed:
        settings["permissions"] = perms
    return changed, now


def missing_permission_rules(settings: dict[str, Any]) -> list[str]:
    """The rules of :func:`permission_rules` that ``settings`` lacks. Either
    form of the rule on the publish tool counts as present."""
    perms = settings.get("permissions")
    perms = perms if isinstance(perms, dict) else {}
    deny, ask = ([rule for rule in listed if isinstance(rule, str)] if isinstance(listed, list) else []
                 for listed in (perms.get("deny"), perms.get("ask")))
    missing = [rule for rule in secret_read_rules() if rule not in deny]
    if not {PUBLISH_TOOL, PUBLISH_PUSH_RULE} & set(ask + deny):
        missing.append(PUBLISH_PUSH_RULE)
    return missing


class SettingsUnreadable(Exception):
    """An existing settings file the install cannot write into: it is not
    JSON, or it is JSON of a shape Claude Code does not write. Nothing was
    changed; the message says what to correct."""


def unwritable_shape(settings: Any) -> tuple[str, str] | None:
    """The first part of a parsed settings file that an install has to write
    into and cannot, as (what it is called, the shape Claude Code writes), or
    None when there is none.

    The install adds to the file's top table, to ``hooks`` and the list under
    each hook point it uses, and to ``env`` and ``mcpServers``. Where one of
    those is some other kind of value (a list where a table belongs, a piece
    of text, ``null``), there is nothing murmurent can add to, and replacing
    it would throw away whatever a person or another tool put there. So the
    install stops before it changes anything and says which part to correct.

    The skill hook point is not looked at here: an entry there that is not a
    list is left alone and the rest is installed (:func:`skill_hooks_readable`).
    ``permissions`` likewise (:func:`permissions_readable`)."""
    if not isinstance(settings, dict):
        return "the file as a whole", "one table, in braces"
    hooks = settings.get("hooks", {})
    if not isinstance(hooks, dict):
        return '"hooks"', "a table with one entry for each hook point"
    for reg in HOOK_REGISTRATIONS:
        if reg.get("min_version") is None and not isinstance(hooks.get(reg["event"], []), list):
            return f'"{reg["event"]}" under "hooks"', "a list of groups"
    for key in ("env", "mcpServers"):
        if not isinstance(settings.get(key, {}), dict):
            return f'"{key}"', "a table"
    return None


def write_back_problem(settings: Any) -> str:
    """Why a parsed settings file cannot be written back as it would be at
    the end of an install, or an empty string. Two things stop it: nesting
    too deep for Python to write (indented, as the install writes it, which
    gives out sooner than reading does), and a number such as ``1e999``,
    which is read as infinity and would be written as a word that is not
    JSON, so that no other program could read the file."""
    try:
        copy.deepcopy(settings)         # the install works on a copy first, and copying gives out soonest
        json.dumps(settings, indent=2, allow_nan=False)
    except RecursionError:
        return "is nested too deeply for murmurent to read and write back"
    except ValueError:
        return "holds a number too large to write back as JSON"
    return ""


def unwritable_shape_message(settings: Any, path: Path) -> str:
    """The sentence for :func:`unwritable_shape`, or an empty string."""
    odd = unwritable_shape(settings)
    if odd is None:
        return ""
    what, wanted = odd
    where = f"{path}" if what == "the file as a whole" else f"{what} in {path}"
    return f"{where} is not shaped as Claude Code writes it ({wanted})"


#: The hook points where one entry Claude Code cannot read makes it ignore the
#: WHOLE settings file: every hook in it, the guards included, and every
#: permission rule. Seen on Claude Code 2.1.358 on 27 December 2026, by
#: starting it in a home folder of its own with one odd entry beside a hook
#: that leaves a mark: under these two the mark was never left; under every
#: other hook point tried (PostToolUse, PostToolUseFailure, Notification,
#: UserPromptSubmit, Stop, SubagentStart, SubagentStop, PreCompact,
#: SessionEnd and the two skill hook points) only the odd entry was passed
#: over. Its pages do not say which hook points behave this way.
WHOLE_FILE_POINTS = ("PreToolUse", "PermissionRequest")

#: The version of Claude Code that was seen to behave so.
LAST_SEEN = (2, 1, 358)

#: What an entry under one of those hook points has to look like, in words.
STRICT_SHAPE = ("each group a table with a list called \"hooks\" and, if it has one, a \"matcher\" that is "
                "text; each hook a table with a \"type\" that is text and, for the type \"command\", a "
                "\"command\" that is text")


def _strict_fault(groups: Any) -> bool:
    """Does the value under one of :data:`WHOLE_FILE_POINTS` hold an entry
    that Claude Code was seen to ignore the whole file for? Each of these
    did: a group that is no table, has no ``hooks``, or whose ``hooks`` is no
    list; a ``matcher`` that is there and is not text (``null`` too); a hook
    that is no table, has no ``type``, or is of type ``command`` with a
    ``command`` that is not text. An empty list of groups, an empty list of
    hooks and a key Claude Code does not know did not. A ``type`` murmurent
    does not know is not judged: the list of types grows with Claude Code."""
    if not isinstance(groups, list):
        return True
    for group in groups:
        if not isinstance(group, dict) or not isinstance(group.get("hooks"), list):
            return True
        if "matcher" in group and not isinstance(group["matcher"], str):
            return True
        for hook in group["hooks"]:
            if not isinstance(hook, dict) or not isinstance(hook.get("type"), str):
                return True
            if hook["type"] == "command" and not isinstance(hook.get("command"), str):
                return True
    return False


def whole_file_faults(settings: Any) -> list[str]:
    """The hook points of :data:`WHOLE_FILE_POINTS` that hold an entry for
    which Claude Code ignores the whole settings file. Empty when the file is
    not a table or has no ``hooks`` table; :func:`unwritable_shape` speaks for
    those."""
    hooks = settings.get("hooks") if isinstance(settings, dict) else None
    if not isinstance(hooks, dict):
        return []
    return [point for point in WHOLE_FILE_POINTS if point in hooks and _strict_fault(hooks[point])]


def whole_file_message(points: list[str], path: Path) -> str:
    """The sentence for :func:`whole_file_faults`."""
    names = " and ".join(f'"{point}"' for point in points)
    return (f"an entry under {names} in the \"hooks\" of {path} is not shaped as Claude Code writes it "
            f"({STRICT_SHAPE}). Claude Code ignores the whole file for such an entry, so no hook and no "
            "permission rule in it is in force")


def each_hook(settings: Any):
    """Every (hook point, hook) in a parsed settings file that is shaped as
    Claude Code writes it: ``hooks`` a table, a hook point a list, a group a
    table whose ``hooks`` is a list, a hook a table. Anything else is passed
    over without a word; :func:`odd_hook_entries` names it."""
    hooks = settings.get("hooks") if isinstance(settings, dict) else None
    for event, groups in (hooks.items() if isinstance(hooks, dict) else ()):
        for group in groups if isinstance(groups, list) else ():
            for hook in _inner_hooks(group):
                if isinstance(hook, dict):
                    yield event, hook


def odd_hook_entries(settings: Any) -> list[str]:
    """The hook points that hold something not shaped as Claude Code writes
    it: the hook point is no list, a group in it is no table, a group's
    ``hooks`` is there and is no list, or a hook is no table. The install
    leaves each such entry exactly as it is and says so. Under the hook
    points of :data:`WHOLE_FILE_POINTS` such an entry stops the install
    (:func:`whole_file_faults`); under the others Claude Code was seen to pass
    over the entry and read the rest of the file."""
    hooks = settings.get("hooks") if isinstance(settings, dict) else None
    if not isinstance(hooks, dict):
        return []
    odd: list[str] = []
    for event, groups in hooks.items():
        if not isinstance(groups, list):
            bad = True
        else:
            bad = any(
                not isinstance(group, dict)
                or ("hooks" in group and not isinstance(group["hooks"], list))
                or any(not isinstance(hook, dict) for hook in _inner_hooks(group))
                for group in groups)
        if bad:
            odd.append(str(event))
    return odd


def _link_to_a_file_to_be(path: Path) -> bool:
    """Is ``path`` a link to a file that does not exist yet, in a folder that
    does? A member who keeps their settings in another folder may link to
    the file before it is first written, and the install writes through the
    link. A link to itself, or into a folder that is not there, is not one."""
    if not path.is_symlink() or path.exists():
        return False
    try:
        return path.resolve(strict=False).parent.is_dir()
    except (OSError, RuntimeError):         # a link that leads back to itself
        return False


def install(settings_path: Path | None = None, *, backup: bool = True,
            mcp_path: Path | None = None, rules_state: Path | None = None,
            notes: list[str] | None = None) -> tuple[Path, bool]:
    """Merge murmurent's hooks, environment, permission rules and MCP servers
    into Claude Code's files. Returns the settings path and whether anything
    changed. Something the member should be told (the rules could not be
    written, the note of them could not be kept) is added to ``notes``."""
    import os

    notes = notes if notes is not None else []
    if settings_path is None:
        # No file was named: write where Claude Code reads, and its file of
        # MCP servers with it.
        folder = config_folder()
        if folder.refused:
            raise SettingsUnreadable(f"nothing was installed: {folder.refused}")
        make_private(folder.path)
        settings_path = folder.path / "settings.json"
        mcp_path = mcp_path or connector_file(folder)
        moved = folder_note(folder)
        if moved:
            notes.append(moved)
    target = settings_path
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:              # the folder's place is taken by a file, or cannot be made
        raise SettingsUnreadable(f"no settings were changed: the folder for {target} could not be made "
                                 f"({exc}).") from exc
    settings: dict[str, Any] = {}
    if (target.exists() or target.is_symlink()) and not target.is_file() and not _link_to_a_file_to_be(target):
        # A folder of that name, or a link that leads nowhere: there is
        # something at the path, and it is not a file murmurent could rewrite.
        raise SettingsUnreadable(f"no settings were changed: {target} is there and is not a file (a folder, "
                                 "or a link that leads nowhere). Move it aside, then run this again.")
    too_deep = (f"no settings were changed: {target} is nested too deeply for murmurent to read and write "
                "back. Correct it by hand, then run this again.")
    if target.is_file():
        try:
            settings = json.loads(target.read_text(encoding="utf-8") or "{}")
        except RecursionError:
            raise SettingsUnreadable(too_deep) from None
        except (OSError, ValueError) as exc:        # cannot be opened, not text, or not JSON
            raise SettingsUnreadable(f"could not parse existing {target}: {exc}; back it up and retry.")
        # What cannot be written back is refused here, before any change.
        problem = write_back_problem(settings)
        if problem:
            raise SettingsUnreadable(f"no settings were changed: {target} {problem}. "
                                     "Correct it by hand, then run this again.")
    # Can the file be written at all? Asked now, so that a refusal comes
    # before the backup and before the file of MCP servers is touched.
    if target.is_file() and not os.access(target, os.W_OK):
        raise SettingsUnreadable(f"no settings were changed: {target} may not be written by this account "
                                 "(its permissions). Change them, then run this again.")
    # A new file is made in the folder the path really leads to (a link is
    # written through); the backup is made beside the path itself.
    folders = [target.parent] if backup and target.is_file() else []
    if not target.is_file():
        folders.append(Path(os.path.realpath(target)).parent)
    for folder_needed in folders:
        if not os.access(folder_needed, os.W_OK):
            raise SettingsUnreadable(f"no settings were changed: the folder {folder_needed} may not be written "
                                     "by this account (its permissions). Change them, then run this again.")
    odd = unwritable_shape_message(settings, target)
    if odd:
        raise SettingsUnreadable(f"no settings were changed: {odd}. Correct it by hand, then run this again.")
    version = claude_code_version()
    # Would Claude Code read the file once this install had written it? The
    # install's own pass runs on a copy first, because it mends an entry of
    # murmurent's own (an old one with ``"matcher": null``, say) and leaves
    # every other entry as it is.
    try:
        trial = copy.deepcopy(settings)
    except RecursionError:
        raise SettingsUnreadable(too_deep) from None
    ensure_hooks(trial, version)
    ignored = whole_file_faults(trial)
    if ignored:
        raise SettingsUnreadable(f"no settings were changed: {whole_file_message(ignored, target)}. "
                                 "Correct it by hand, then run this again.")
    odd_points = odd_hook_entries(settings)
    if odd_points:
        points = ", ".join(f'"{point}"' for point in odd_points)
        notes.append(f"An entry under {points} in the \"hooks\" of {target} is not shaped as Claude Code "
                     "writes it (each hook point holds a list of groups, each group a table whose "
                     "\"hooks\" is a list of tables). Murmurent left it as it is. Claude Code "
                     f"{'.'.join(map(str, LAST_SEEN))} passes over such an entry there and reads the rest of "
                     "the file; correct it by hand all the same.")

    if backup and target.is_file():
        shutil.copy2(target, target.with_suffix(target.suffix + ".bak"))

    changed, removed = ensure_hooks(settings, version)
    said = _skill_guards_note(version, removed, settings)
    if said:
        notes.append(said)
    said = _old_version_note(version)
    if said:
        notes.append(said)
    if _ensure_env(settings):
        changed = True
    if _ensure_mcp(settings):
        changed = True
    # Permission rules, and the note of which of them are murmurent's.
    state_path = rules_state or _rules_state_path()
    state = _read_rules_state(state_path)
    # The note is kept under the file's full path, so that the same short
    # name typed in two folders is two files, and one file is one entry.
    key = os.path.realpath(target)
    before = state.get(key)
    before = {kind: [r for r in rules if isinstance(r, str)]
              for kind, rules in before.items() if isinstance(rules, list)} if isinstance(before, dict) else {}
    rules_changed, ours = _ensure_permissions(settings, permission_rules(version), before)
    if rules_changed:
        changed = True
    if not permissions_readable(settings):
        notes.append(f"The permission rules were not written: \"permissions\" in {target} is not shaped as "
                     "Claude Code writes it (a table whose \"deny\" and \"ask\" are lists of text). "
                     "Correct it by hand, then run this again.")
    # ALSO write MCP entries to ~/.claude.json — that's where Claude Code
    # actually reads from. (~/.claude/settings.json's mcpServers block
    # is a legacy murmurent convention that CC ignores at runtime.)
    try:
        if _ensure_mcp_claude_json(mcp_path):
            changed = True
    except McpFileUnreadable as exc:
        notes.append(f"The MCP servers were not written: {exc.path} could not be read ({exc}). Murmurent "
                     "left the file as it is, because it also holds your Claude Code login. Start Claude "
                     "Code once so that it repairs the file, then run this again.")

    target.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    if ours != before:      # nothing to note when nothing of murmurent's changed
        state[key] = ours
        try:
            state_path.parent.mkdir(parents=True, exist_ok=True)
            state_path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
        except OSError as exc:
            # The settings are written and the rules are in force. Without the
            # note murmurent will treat them as the member's and never take
            # them out, which is the safe way to be wrong.
            notes.append(f"The rules are written, but murmurent could not note which ones it added "
                         f"({state_path}: {exc.strerror or exc}). It will leave them in place from now on; "
                         "to let it manage them again, make that file writable and run this again.")
    return target, changed


class ClaudeCodeProfile(Profile):
    """Claude Code: Anthropic's harness, the one murmurent was built on."""

    facts = Harness(
        name="claude_code",
        description="Claude Code, Anthropic's terminal and desktop harness; the commons' home",
        place="anthropic_cloud",
        # this_computer: a local server that speaks Claude's API (llama-server
        # with Inkling, say). Not lab_server until Faraday accepts that API.
        places=("anthropic_cloud", "this_computer"),
        # Anthropic's current models. Not checked against the harness at
        # install time in phase 0; the routing table never trusts this list.
        # Opus 5.6 and Sonnet 5.6 joined on 21 December 2026 and became what
        # the short names ``opus`` and ``sonnet`` mean in Claude Code 2.1.354.
        # The 5.5 models stay: a lab may still name them, and Opus 5.6 keeps
        # conversations for 30 days unless the organization has zero data
        # retention for it (docs/harnesses.md, "Naming a Claude model").
        models=("claude-opus-5-6", "claude-sonnet-5-6", "claude-opus-5-5", "claude-sonnet-5-5",
                "claude-haiku-5-5", "claude-fable-5-2"),
        hooks_can_deny=True,
        headless="claude -p",
    )

    @staticmethod
    def _folders(home: Path) -> tuple[Path, Path]:
        """Claude Code's folder and its file of MCP servers, for ``home``.
        For this machine's own home that is the folder Claude Code reads
        (``config_folder``); for any other home, a test's say, the default."""
        if _same_folder(home, Path.home()):
            folder = config_folder()
            return folder.path, connector_file(folder)
        return home / ".claude", home / ".claude.json"

    def install_paths(self, home: Path) -> InstallPaths:
        claude, mcp = self._folders(home)
        return InstallPaths(
            settings=claude / "settings.json",
            mcp=mcp,
            rules=claude / "rules",
            skills=claude / "skills",
            agents=claude / "agents",
            output_styles=claude / "output-styles",
        )

    def present(self, home: Path) -> bool:
        return shutil.which("claude") is not None or self._folders(home)[0].is_dir()

    def installed(self, home: Path) -> Installed:
        paths = self.install_paths(home)
        assert paths.settings is not None and paths.mcp is not None
        missing: list[str] = []
        try:
            if not paths.settings.is_file():      # nothing there, or a named pipe
                raise FileNotFoundError(paths.settings)
            settings = json.loads(paths.settings.read_text(encoding="utf-8") or "{}")
        except (OSError, ValueError, RecursionError):
            settings = {}
        names = {h.get("name") for _event, h in each_hook(settings) if isinstance(h.get("name"), str)}
        if INSTALLED_MARKER not in names:
            missing.append(f"hooks not in {paths.settings}")
        try:
            if not paths.mcp.is_file():      # nothing there, or a named pipe
                raise FileNotFoundError(paths.mcp)
            data = json.loads(paths.mcp.read_text(encoding="utf-8") or "{}")
        except (OSError, ValueError, RecursionError):
            data = {}
        servers = data.get("mcpServers") if isinstance(data, dict) else None
        if not set(MCP_REGISTRATIONS) <= set(servers if isinstance(servers, dict) else {}):
            missing.append(f"MCP servers not in {paths.mcp}")
        if not (paths.agents and paths.agents.is_dir()):
            missing.append(f"no {paths.agents}")
        if missing:
            return Installed(False, "; ".join(missing) + " (run: murmurent install --hooks)")
        return Installed(True, "hooks, MCP servers and agents in place")

    def headless_command(self, prompt: str, model: str, cwd: Path) -> list[str] | None:
        cmd = ["claude", "-p", prompt]
        if model:
            cmd += ["--model", model]
        return cmd

    def transcript_stores(self, home: Path) -> list[TranscriptStore]:
        return [TranscriptStore(harness=self.facts.name, root=self._folders(home)[0] / "projects",
                                pattern="*/*.jsonl")]

    # --- the session record (phase 4) ------------------------------------------

    def read_events(self, path: Path):
        """Every tool call in one Claude Code session transcript, as an
        :class:`Event`. Transcripts are one JSON object per line; a tool
        call is a ``tool_use`` block inside an ``assistant`` line's message.
        Lines that are not JSON, or not that shape, are skipped."""
        from .harness_policy import project_for_cwd, summarise

        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError:
            return
        for line in lines:
            try:
                d = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(d, dict) or d.get("type") != "assistant":
                continue
            msg = d.get("message") or {}
            content = msg.get("content")
            if not isinstance(content, list):
                continue
            cwd = str(d.get("cwd") or "")
            for block in content:
                if not isinstance(block, dict) or block.get("type") != "tool_use":
                    continue
                yield Event(
                    t=str(d.get("timestamp") or ""),
                    harness=self.facts.name,
                    model=str(msg.get("model") or ""),
                    place=self.facts.place,
                    session=str(d.get("sessionId") or path.stem),
                    project=project_for_cwd(cwd),
                    repo=Path(cwd).name if cwd else "",
                    tool=str(block.get("name") or ""),
                    summary=summarise(block.get("input")),
                    decision="",
                )

    # --- the hook contract (phase 2) --------------------------------------------

    #: Claude Code's tool names and murmurent's kind for each.
    KINDS: dict[str, str] = {
        "Bash": "shell", "Write": "write", "Edit": "edit", "MultiEdit": "edit",
        "NotebookEdit": "notebook", "Read": "read", "Agent": "agent",
    }

    def to_event(self, payload: dict[str, Any]) -> ToolEvent:
        name = str(payload.get("tool_name") or payload.get("tool") or "")
        args = payload.get("tool_input") or payload.get("args") or {}
        if not isinstance(args, dict):
            args = {}
        kind = self.KINDS.get(name, "other")
        return ToolEvent(
            harness=self.facts.name,
            session=str(payload.get("session_id") or ""),
            cwd=str(payload.get("cwd") or ""),
            tool=kind,
            tool_name=name,
            command=str(args.get("command") or "") if kind == "shell" else "",
            path=str(args.get("file_path") or args.get("notebook_path") or ""),
            content=str(args.get("content") or args.get("new_string") or ""),
            raw=payload,
        )

    def from_decision(self, decision: dict[str, Any]) -> dict[str, Any]:
        """Claude Code's modern hook shape: nothing for allow, a
        ``hookSpecificOutput`` block for deny."""
        if decision.get("decision") != "deny":
            return {}
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": decision.get("reason", ""),
            },
        }
