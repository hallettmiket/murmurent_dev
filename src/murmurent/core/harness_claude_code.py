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
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from .harness_policy import Event, Harness, InstallPaths, Installed, Profile, ToolEvent, TranscriptStore

DEFAULT_SETTINGS_PATH = Path("~/.claude/settings.json").expanduser()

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
        "command": "bash <MURMURENT_COMMONS>/scripts/murmurent_log_agent_event.sh",
        "env": {},
        "label": "murmurent-agent-report-pre",
    },
    {
        "event": "SubagentStop",
        "matcher": None,
        "command": "bash <MURMURENT_COMMONS>/scripts/murmurent_log_agent_event.sh",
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
        "command": "bash <MURMURENT_COMMONS>/scripts/murmurent_log_agent_event.sh",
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
        "matcher": "Bash|WebFetch|WebSearch|mcp__slack__.*|mcp__claude_ai_Slack__.*",
        "module": "murmurent.hooks.phi_check",
        "env": {"MURMURENT_PHI_HOOK_MODE": "pre"},
        "label": "murmurent-phi-pre",
    },
    # The same five, for a shell command a skill runs as it loads. The four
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
        "event": "PostToolUse",
        "matcher": ".*",
        "module": "murmurent.hooks.phi_check",
        "env": {"MURMURENT_PHI_HOOK_MODE": "post"},
        "label": "murmurent-phi-post",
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
        "args": ["-m", "murmurent.mcp.inventory_server"],
        "env": {},
    },
    # Personal + Lab Oracle search/get/list/publish. Uses the same
    # python so the server has access to murmurent.core.* (vault
    # resolution, frontmatter parsing, publish flow).
    "murmurent-oracle": {
        "command": sys.executable,
        "args": ["-m", "murmurent.mcp.oracle_server"],
        "env": {},
    },
    # Per-job deliverable reader for core services. Members of a
    # requesting lab pull their job files through this MCP from any
    # CC session connected to the lab server (Phases 5d + 7).
    "murmurent-core-data": {
        "command": sys.executable,
        "args": ["-m", "murmurent.mcp.core_data_server"],
        "env": {},
    },
    # Arbitrary reference files (PDFs, spreadsheets, protocols, images,
    # text) under a vault's murmurent_data/ folder — list + read on
    # demand. Distinct from the Oracle (schema-validated markdown facts).
    "murmurent-data": {
        "command": sys.executable,
        "args": ["-m", "murmurent.mcp.data_server"],
        "env": {},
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
      - ``module``: a Python module entrypoint — gets ``$PYTHON -m <module>``
        with optional env-var prefixes (the historic shape; covers
        raw_guard, phi_check, audit, etc.).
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
    parts = [f"{k}={v}" for k, v in env.items()]
    parts.extend([sys.executable, "-m", reg["module"]])
    return " ".join(parts)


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
    if (entry.get("matcher") or None) != (reg.get("matcher") or None):
        return False
    body = _expand_placeholders(reg.get("module") or reg.get("command") or "")
    hooks = entry.get("hooks") or []
    for h in hooks:
        # The label is written as the hook's ``name``. Matching on it lets a
        # re-install replace an entry whose path has since moved (a clone path
        # on a machine that now runs from the package) instead of leaving the
        # broken one in place beside the new one.
        if reg.get("label") and h.get("name") == reg["label"]:
            return True
        cmd = h.get("command", "")
        if isinstance(cmd, list):
            cmd = " ".join(cmd)
        if body and body in cmd:
            return True
        if reg.get("label") and reg["label"] in cmd:
            return True
    return False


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
    for i, entry in enumerate(bucket):
        if _matches_existing(entry, reg):
            if entry == new_entry:
                return False
            bucket[i] = new_entry
            return True
    bucket.append(new_entry)
    return True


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
        except (OSError, ValueError) as exc:
            raise McpFileUnreadable(target, str(exc)) from exc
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
        target.parent.mkdir(parents=True, exist_ok=True)
        beside = target.with_name(target.name + ".murmurent_tmp")
        beside.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        beside.replace(target)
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


#: The variable that points Claude Code at another settings folder.
CONFIG_DIR_VAR = "CLAUDE_CONFIG_DIR"

#: From this version a subagent no longer mixes up facts between web pages it
#: fetched at the same time, the mistake the bookworm, the clerk and the
#: prospector exist to prevent. ``docs/setup.md`` asks for it or later.
WEB_PAGES_KEPT_APART_FROM = (2, 1, 349)


class ConfigDirUnusable(Exception):
    """``CLAUDE_CONFIG_DIR`` names a folder murmurent cannot find; the message
    says what to change."""


def config_dir_override(home: Path | None = None) -> Path | None:
    """The folder ``CLAUDE_CONFIG_DIR`` points Claude Code at, or None when the
    variable is not set or names ``~/.claude`` itself.

    From Claude Code 2.1.347, a session started with the variable set no longer
    loads the instructions in ``~/.claude``, and its documentation says the
    settings, and so the hooks, are kept in that folder too. Whatever murmurent
    puts in ``~/.claude`` therefore has to go into this folder as well.

    The variable is read from the environment and then from the ``env`` table
    of ``~/.claude/settings.json``, the two places a member can set it. A
    settings file an organisation manages is not read.

    Raises :class:`ConfigDirUnusable` when the value is not a full path:
    Claude Code does not expand ``~`` in it, and reads a relative path against
    whatever folder it was started in, so there is no one folder to link into.
    """
    import os

    home = home or Path.home()
    value = os.environ.get(CONFIG_DIR_VAR, "").strip()
    where = "your environment"
    if not value:
        settings_file = home / ".claude" / "settings.json"
        try:
            env = json.loads(settings_file.read_text(encoding="utf-8") or "{}").get("env")
        except (OSError, ValueError, AttributeError):
            env = None
        found = env.get(CONFIG_DIR_VAR) if isinstance(env, dict) else None
        value = found.strip() if isinstance(found, str) else ""
        where = f"the \"env\" table of {settings_file}"
    if not value:
        return None
    folder = Path(value)
    if not folder.is_absolute():
        raise ConfigDirUnusable(
            f"{CONFIG_DIR_VAR} is set to {value!r} in {where}, which is not a full path. Claude Code "
            "does not expand \"~\" in it and reads a relative path against the folder it was started in, "
            "so murmurent cannot tell which folder to put its rules and hooks in. Set it to a full path "
            "(one that starts with \"/\"), then run this again.")
    real, usual = os.path.realpath(folder), os.path.realpath(home / ".claude")
    if real == usual:
        return None
    if usual.startswith(real.rstrip(os.sep) + os.sep):
        # The top of the disk, the home folder, or another folder ~/.claude
        # sits inside: rules/, agents/ and settings.json would land among the
        # member's own files.
        raise ConfigDirUnusable(
            f"{CONFIG_DIR_VAR} is set to {value!r} in {where}, a folder that holds {home / '.claude'} itself. "
            "Murmurent does not put its rules and hooks straight into such a folder. Point the setting at a "
            "folder of its own, then run this again.")
    return folder


def claude_folders(home: Path | None = None) -> list[Path]:
    """Every folder Claude Code may read a member's own files from:
    ``~/.claude`` always, then the folder ``CLAUDE_CONFIG_DIR`` names when it
    is set. Both are kept wired, because the variable is often set for one
    account or one terminal only and the member still works without it."""
    home = home or Path.home()
    extra = config_dir_override(home)
    return [home / ".claude"] + ([extra] if extra else [])


def default_mcp_path() -> Path:
    """``~/.claude.json``, where Claude Code reads a member's MCP servers when
    ``CLAUDE_CONFIG_DIR`` is not set."""
    return Path.home() / ".claude.json"


def settings_targets(home: Path | None = None) -> list[tuple[Path, Path]]:
    """The files the hooks and the MCP servers are written to, as pairs of
    (settings file, MCP file): ``~/.claude/settings.json`` with
    ``~/.claude.json``, then, when ``CLAUDE_CONFIG_DIR`` is set, the
    ``settings.json`` and ``.claude.json`` inside that folder."""
    home = home or Path.home()
    extra = config_dir_override(home)
    pairs = [(home / ".claude" / "settings.json", default_mcp_path())]
    if extra:
        pairs.append((extra / "settings.json", extra / ".claude.json"))
    return pairs


def _old_version_note(version: tuple[int, ...] | None) -> str:
    """What to tell a member whose Claude Code is older than the version
    ``docs/setup.md`` asks for; empty when it is new enough or not known."""
    if version is None or version >= WEB_PAGES_KEPT_APART_FROM:
        return ""
    least = ".".join(map(str, WEB_PAGES_KEPT_APART_FROM))
    return (f"Claude Code {'.'.join(map(str, version))} is older than {least}. Before {least} an agent that "
            "read several web pages at once could report a fact from one page as coming from another, "
            "so a citation or a deadline could carry the wrong source. Update Claude Code (claude update).")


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
    """An existing settings file that is not JSON; the caller says what to do."""


def install(settings_path: Path | None = None, *, backup: bool = True,
            mcp_path: Path | None = None, rules_state: Path | None = None,
            notes: list[str] | None = None) -> tuple[Path, bool]:
    """Merge murmurent's hooks, environment, permission rules and MCP servers
    into Claude Code's files. Returns the settings path and whether anything
    changed. Something the member should be told (the rules could not be
    written, the note of them could not be kept) is added to ``notes``."""
    import os

    notes = notes if notes is not None else []
    target = settings_path or DEFAULT_SETTINGS_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    settings: dict[str, Any] = {}
    if target.is_file():
        try:
            settings = json.loads(target.read_text(encoding="utf-8") or "{}")
        except json.JSONDecodeError as exc:
            raise SettingsUnreadable(f"could not parse existing {target}: {exc}; back it up and retry.")

    if backup and target.is_file():
        shutil.copy2(target, target.with_suffix(target.suffix + ".bak"))

    changed = False
    version = claude_code_version()
    removed = False
    for reg in HOOK_REGISTRATIONS:
        least = reg.get("min_version")
        if least is None:
            if _ensure_hook(settings, reg):
                changed = True
        elif version is None:
            pass        # it may be old or new: neither write nor remove, and say so below
        elif version >= tuple(least):
            if _ensure_named_hook(settings, reg):
                changed = True
        elif _remove_hook(settings, reg):
            changed = removed = True
    said = _skill_guards_note(version, removed, settings)
    if said:
        notes.append(said)
    said = _old_version_note(version)
    if said and said not in notes:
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
        models=("claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5", "claude-fable-5-2"),
        hooks_can_deny=True,
        headless="claude -p",
    )

    def install_paths(self, home: Path) -> InstallPaths:
        claude = home / ".claude"
        return InstallPaths(
            settings=claude / "settings.json",
            mcp=home / ".claude.json",
            rules=claude / "rules",
            skills=claude / "skills",
            agents=claude / "agents",
            output_styles=claude / "output-styles",
        )

    def present(self, home: Path) -> bool:
        return shutil.which("claude") is not None or (home / ".claude").is_dir()

    def installed(self, home: Path) -> Installed:
        paths = self.install_paths(home)
        assert paths.settings is not None and paths.mcp is not None
        missing: list[str] = []
        try:
            settings = json.loads(paths.settings.read_text(encoding="utf-8") or "{}")
        except (OSError, json.JSONDecodeError):
            settings = {}
        names = {
            h.get("name")
            for bucket in (settings.get("hooks") or {}).values()
            for entry in bucket
            for h in (entry.get("hooks") or [])
        }
        if INSTALLED_MARKER not in names:
            missing.append(f"hooks not in {paths.settings}")
        try:
            data = json.loads(paths.mcp.read_text(encoding="utf-8") or "{}")
        except (OSError, json.JSONDecodeError):
            data = {}
        if not set(MCP_REGISTRATIONS) <= set(data.get("mcpServers") or {}):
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
        return [TranscriptStore(harness=self.facts.name, root=home / ".claude" / "projects",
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
