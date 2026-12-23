"""
Purpose: ``murmurent install --hooks``: merge murmurent's hooks and MCP servers
         into Claude Code's files. The registrations and the merge logic live
         in :mod:`murmurent.core.harness_claude_code`, the Claude Code
         profile, since phase 0 of ``docs/harnesses_plan.md``; this module
         keeps the command's name, output and effect, and re-exports the
         names other modules import from here.
Author: Mike Hallett (with Claude Code)
Date: 2026-05-07
Input: CLI flags from :mod:`murmurent.cli`.
Output: Updated ``~/.claude/settings.json`` and ``~/.claude.json``, and the same
        two files in the folder ``CLAUDE_CONFIG_DIR`` names when it is set;
        returns the first settings path that was edited.
"""

from __future__ import annotations

from pathlib import Path

import click

from ..core import harness_claude_code as _cc
from ..core.harness_claude_code import (  # noqa: F401 - re-exported for callers and tests
    DEFAULT_ENV,
    DEFAULT_SETTINGS_PATH,
    HOOK_REGISTRATIONS,
    MCP_REGISTRATIONS,
    _ensure_env,
    _ensure_hook,
    _ensure_mcp,
    _ensure_mcp_claude_json,
    _expand_placeholders,
    _matches_existing,
    _resolve_command,
)


def cmd_install(
    *,
    hooks: bool = False,
    settings_path: Path | None = None,
    backup: bool = True,
) -> Path:
    """Install hooks + MCP servers into the CC settings file."""
    if not hooks:
        raise click.ClickException("phase 4 supports --hooks only (full install lands in phase 5).")
    # With no file named, the hooks go into every settings file Claude Code
    # may read: the one in ~/.claude, and the one in the folder
    # CLAUDE_CONFIG_DIR names when it is set. A session started with that
    # variable reads only the second, so writing the first alone would leave
    # it without the data guards and say nothing.
    if settings_path is not None:
        targets: list[tuple[Path, Path | None]] = [(settings_path, None)]
    else:
        try:
            targets = list(_cc.settings_targets())
        except _cc.ConfigDirUnusable as exc:
            raise click.ClickException(str(exc))
        if len(targets) > 1:
            click.echo(f"{_cc.CONFIG_DIR_VAR} is set: Claude Code reads its settings from "
                       f"{targets[1][0].parent} when it is, so the hooks and MCP servers go there too.")
    notes: list[str] = []
    first: Path | None = None
    for wanted, mcp_path in targets:
        try:
            target, changed = _cc.install(wanted, backup=backup, mcp_path=mcp_path, notes=notes)
        except _cc.SettingsUnreadable as exc:
            raise click.ClickException(str(exc))
        if changed:
            click.echo(f"Installed murmurent hooks + MCP into {target}")
        else:
            click.echo(f"{target}: no changes (already installed).")
        first = first or target
    for note in dict.fromkeys(notes):      # the same note for both files is said once
        click.echo(f"Note: {note}")
    assert first is not None
    return first
