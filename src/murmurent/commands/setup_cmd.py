"""
Purpose: wire the murmurent commons into ~/.claude/ (agents, rules, skills,
         output styles, CLAUDE.md) from a clone OR from the installed package,
         and into the folder CLAUDE_CONFIG_DIR names when that is set.
Author: Mike Hallett (with Claude Code)
Date: 2026-09-01
Input: the commons (see core.commons.commons_root)
Output: symlinks under ~/.claude/; a per-item report

This is the Python half of ``scripts/setup.sh``. The shell script still exists
and is what a clone-based install runs; this exists so that
``uv tool install murmurent`` is a COMPLETE install, with no clone and no
``curl | bash``.

Both write the same symlinks with the same rules, and both are idempotent:

* an existing symlink is re-pointed (so an upgrade moves it to the new source);
* a REGULAR FILE is never touched. A member who wrote their own
  ``~/.claude/agents/oracle.md`` keeps it, and is told it was preserved. Silently
  overwriting someone's own agent would be the worst thing this command could do.

Symlinks rather than copies, so an edit in the clone takes effect immediately
and an upgrade of the package does not leave stale copies behind.
"""

from __future__ import annotations

from pathlib import Path

import click

from ..core.commons import commons_root, commons_source


def _cc_dir() -> Path:
    import os

    override = os.environ.get("MURMURENT_CC_DIR")
    return Path(override).expanduser() if override else Path.home() / ".claude"


def _cc_dirs() -> list[Path]:
    """Every folder the commons is wired into: ``~/.claude``, and the folder
    ``CLAUDE_CONFIG_DIR`` names when it is set.

    From Claude Code 2.1.347 a session started with that variable loads no
    rule from ``~/.claude``, so links there alone would leave it without the
    data-storage rule and say nothing. ``MURMURENT_CC_DIR`` (a test, or an
    install redirected elsewhere) names the one folder to use and nothing else.
    Raises ``ConfigDirUnusable`` when the variable is not a full path.
    """
    import os

    if os.environ.get("MURMURENT_CC_DIR"):
        return [_cc_dir()]
    from ..core.harness_claude_code import claude_folders

    return claude_folders()


def _agents_dir() -> Path | None:
    """The shared ``~/.agents`` folder Antigravity also reads skills from.

    ``MURMURENT_AGENTS_DIR`` overrides it. When only ``MURMURENT_CC_DIR`` is set
    (a test, or an install redirected elsewhere), the real home folder is left
    alone and None is returned.
    """
    import os

    override = os.environ.get("MURMURENT_AGENTS_DIR")
    if override:
        return Path(override).expanduser()
    if os.environ.get("MURMURENT_CC_DIR"):
        return None
    return Path.home() / ".agents"


def _antigravity_present(agents: Path) -> bool:
    """Antigravity keeps its own settings in ``~/.gemini``; a member who already
    has ``~/.agents/skills`` uses the shared folder anyway."""
    return (agents.parent / ".gemini").is_dir() or (agents / "skills").is_dir()


def _link_skills(skills_src: Path, dest_dir: Path, label: str, totals: list[int]) -> None:
    """Link each skill directory under ``skills_src`` into ``dest_dir``."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    for src in sorted(d for d in skills_src.iterdir() if d.is_dir()):
        dest = dest_dir / src.name
        if dest.is_symlink():
            dest.unlink()
            dest.symlink_to(src)
            totals[1] += 1
        elif dest.exists():
            click.echo(f"  ! preserved your own {label}/{src.name} (not a symlink)")
            totals[2] += 1
        else:
            dest.symlink_to(src)
            click.echo(f"  + {label}/{src.name}")
            totals[0] += 1


def _link_dir(src_dir: Path, dest_dir: Path, pattern: str, kind: str) -> tuple[int, int, int]:
    """Link every ``pattern`` under ``src_dir`` into ``dest_dir``.

    Returns (created, repointed, preserved).
    """
    created = repointed = preserved = 0
    if not src_dir.is_dir():
        return (0, 0, 0)
    dest_dir.mkdir(parents=True, exist_ok=True)
    for src in sorted(src_dir.glob(pattern)):
        dest = dest_dir / src.name
        if dest.is_symlink():
            dest.unlink()
            dest.symlink_to(src)
            repointed += 1
        elif dest.exists():
            click.echo(f"  ! preserved your own {kind}/{src.name} (not a symlink)")
            preserved += 1
        else:
            dest.symlink_to(src)
            click.echo(f"  + {kind}/{src.name}")
            created += 1
    return (created, repointed, preserved)


def _symlink_refusal(cc: Path) -> str | None:
    """Why this account cannot create symlinks under ``cc``, or None if it can.

    Windows refuses symlinks to an ordinary account unless Developer Mode is on
    (WinError 1314, "A required privilege is not held by the client"), and the
    commons is wired with symlinks. Found out with one probe link so that the
    answer is a sentence instead of a traceback half-way through (#281).
    """
    cc.mkdir(parents=True, exist_ok=True)
    probe = cc / ".murmurent_symlink_probe"
    try:
        if probe.is_symlink() or probe.exists():
            probe.unlink()
        probe.symlink_to(cc)
        probe.unlink()
    except OSError as exc:
        return (
            f"this account cannot create symlinks ({exc.strerror or exc}).\n"
            "    murmurent is supported on Windows through WSL: install it and run "
            "the Linux steps in docs/setup.md there.\n"
            "    To try the native route anyway, turn on Developer Mode "
            "(Settings, System, For developers) and run this again."
        )
    return None


def _prune_dangling(dest_dir: Path, root: Path, kind: str) -> int:
    """Remove symlinks in ``dest_dir`` that point INTO the commons at a file
    that is gone: an agent retired from the commons, a rule renamed.

    Only links into the commons are candidates. A link into someone's personal
    vault, or anywhere else, is theirs and stays whatever it points at. Returns
    the number removed.
    """
    removed = 0
    if not dest_dir.is_dir():
        return 0
    root_s = str(root)
    for p in sorted(dest_dir.iterdir()):
        if not p.is_symlink() or p.exists():
            continue
        import os

        target = os.readlink(p)
        if target.startswith(root_s):
            p.unlink()
            click.echo(f"  - removed dangling {kind}/{p.name} (it left the commons)")
            removed += 1
    return removed


def _wire(root: Path, cc: Path, totals: list[int]) -> int:
    """Link the commons under ``root`` into the Claude Code folder ``cc``,
    adding to ``totals`` (created, re-pointed, preserved). Returns the number
    of dangling links removed."""
    for sub, pattern, kind in (
        ("agents", "*.md", "agents"),
        ("rules", "*.md", "rules"),
        # Output styles. The source folder is output_styles/ and Claude Code
        # reads output-styles/ (hyphen): the names differ on purpose. Linking
        # them is what makes the style selectable in /config (#159).
        ("output_styles", "*.md", "output-styles"),
        # Deployment-specific rules, when the commons came from a clone that
        # has them. A package install has no rules/local by construction.
        ("rules/local", "*.md", "rules"),
    ):
        counts = _link_dir(root / sub, cc / kind, pattern, kind)
        for i, n in enumerate(counts):
            totals[i] += n

    # Skills are directories, not files.
    if (root / "skills").is_dir():
        _link_skills(root / "skills", cc / "skills", "skills", totals)

    # CLAUDE.md sits beside the commons in a clone, and one level up from the
    # packaged commons dir; ship it from wherever it actually is.
    for candidate in (root / "CLAUDE.md", root.parent / "CLAUDE.md"):
        if candidate.is_file():
            dest = cc / "CLAUDE.md"
            if dest.is_symlink() or not dest.exists():
                if dest.is_symlink():
                    dest.unlink()
                dest.symlink_to(candidate)
                click.echo("  + CLAUDE.md")
            else:
                click.echo("  ! preserved your own CLAUDE.md (not a symlink)")
            break

    return sum(
        _prune_dangling(cc / sub, root, sub)
        for sub in ("agents", "rules", "skills", "output-styles")
    )


def cmd_setup(*, force: bool = False, show_next_step: bool = True) -> int:
    """Wire agents, rules, skills and CLAUDE.md into ~/.claude/, and into the
    folder ``CLAUDE_CONFIG_DIR`` names when that variable is set.

    ``show_next_step`` is False when called from ``murmurent install``, which
    registers the hooks itself a moment later. Telling someone to run a command
    that has already run is how a working install gets reported as broken.
    """
    from ..core.harness_claude_code import CONFIG_DIR_VAR, ConfigDirUnusable

    root = commons_root()
    source = commons_source()
    try:
        folders = _cc_dirs()
    except ConfigDirUnusable as exc:
        click.echo(f"  x {exc}", err=True)
        return 1
    cc = folders[0]

    click.echo(f"Wiring the murmurent commons from the {source}:")
    click.echo(f"  {root}")
    click.echo(f"into {cc}\n")

    if not (root / "agents").is_dir():
        click.echo(
            "  x no commons found.\n"
            "    Either reinstall the package, or set MURMURENT_REPO_ROOT to your "
            "murmurent clone.",
            err=True,
        )
        return 1

    totals = [0, 0, 0]
    pruned = 0
    for i, folder in enumerate(folders):
        if i:
            click.echo(
                f"\n{CONFIG_DIR_VAR} is set. A Claude Code session started with it reads its rules, "
                f"agents and skills from that folder and not from {cc}, so the commons is wired into\n"
                f"  {folder}\ntoo:\n"
            )
        refusal = _symlink_refusal(folder)
        if refusal:
            click.echo(f"  x {refusal}", err=True)
            return 1
        pruned += _wire(root, folder, totals)

    # Antigravity (2.36.0 and later) also finds skills in ~/.agents/skills.
    # Linking them there lets a member on Antigravity use the same commands,
    # such as /murmurent-push, instead of the system's own. Only when
    # Antigravity is on this machine; see docs/harnesses.md.
    skills_src = root / "skills"
    agents_home = _agents_dir()
    if agents_home is not None:
        if skills_src.is_dir() and _antigravity_present(agents_home):
            _link_skills(skills_src, agents_home / "skills", "~/.agents/skills", totals)
        pruned += _prune_dangling(agents_home / "skills", root, "~/.agents/skills")

    created, repointed, preserved = totals
    click.echo(
        f"\n{created} created, {repointed} re-pointed, {pruned} dangling removed, "
        f"{preserved} of your own files left alone."
    )
    if show_next_step:
        click.echo("\nNext: murmurent install --hooks   (registers hooks + MCP servers)")
    return 0
