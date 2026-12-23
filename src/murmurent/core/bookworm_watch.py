"""
Purpose: The bookworm's literature watch, its deterministic half: whether it
         runs in a repository, and the profile that is the only source of
         what a run may search for.
Author: Mike Hallett (with Claude Code)
Date: 2026-12-05
Input: A repository's ``.murmurent.yaml`` (its ``bookworm_watch:`` setting and
       sensitivity), its project record, this machine's
       ``~/.murmurent/machine.yaml`` (``bookworm_watch: off``) and the
       repository's ``bookworm_watch.md`` (or the older ``lookout_profile.md``).
Output: A :class:`~murmurent.core.watch.Decision` and the profile's goals and
        searches; ``murmurent bookworm watch`` prints them.

The watch reads the literature (Europe PMC, which covers PubMed, bioRxiv and
medRxiv; PubMed; arXiv) for a project's own goals, in any repository,
murmurent's own included. It is on unless turned off, and waiting (it
searches nothing) until a person has approved the profile, because a search
leaves the machine and a project's aims are often unpublished. A
member may turn it off for every repository on their machine; that wins.

This was the lookout's research job until 2026-12. The checks are the same
ones, moved (``core/watch.py``); only the agent that runs them changed.
"""

from __future__ import annotations

from pathlib import Path

from .watch import (APPROVE, PROFILE_FILENAME, PROFILE_FILENAMES, PROFILE_TEMPLATE,  # noqa: F401
                    SENSITIVE_TIERS, Decision, Goal, Profile, approve_profile,
                    machine_switch, parse_switch, profile_path, read_profile,
                    repo_sensitivity, search_problems, searches_hash,
                    set_machine_switch)

#: The key in ``.murmurent.yaml`` and in ``machine.yaml``.
KEY = "bookworm_watch"
#: What :class:`Decision` calls the job, for ``RUN watch`` / ``STOP watch: ...``.
JOB = "watch"


def machine_setting(path: Path | None = None) -> bool | None:
    return machine_switch(KEY, path)


def set_machine_setting(on: bool, path: Path | None = None) -> Path:
    return set_machine_switch(KEY, on, path)


def guard_installed(settings_path: Path | None = None) -> bool:
    """Whether Claude Code's settings on this machine register the hook that
    keeps a profile's approval a person's act (``hooks/watch_approval_guard``).
    False when the settings cannot be read."""
    if settings_path is None:
        from .harness_claude_code import default_settings_path
        settings_path = default_settings_path()      # the folder Claude Code reads
    try:
        return "murmurent.hooks.watch_approval_guard" in Path(settings_path).read_text(
            encoding="utf-8")
    except OSError:
        return False


def decide(repo: Path, *, marker: dict | None = None, machine: bool | None = ...,
           sensitivity: str | None = None, projects: list | None = None) -> Decision:
    """Whether the bookworm's watch runs in ``repo``, and why.

    ``machine`` and ``sensitivity`` may be passed to keep a test off this
    machine's files and lab records; by default they are read.
    """
    repo = Path(repo).expanduser()
    if marker is None:
        from .repo_ready import read_marker
        marker = read_marker(repo)
        if marker is None:
            d = Decision(run=False, mode=JOB)
            d.reasons.append("not a murmurent-ready repository (no .murmurent.yaml; "
                             "murmurent repo adopt)")
            return d
    enabled, ok_by, problems = parse_switch(marker.get(KEY), KEY)
    source = "the repository's .murmurent.yaml"
    d = Decision(run=False, mode=JOB, problems=problems)

    if machine is ...:
        machine = machine_setting()
    if machine is False:
        d.reasons.append("turned off on this machine "
                         "(murmurent config bookworm-watch on to undo)")
        return d
    if enabled is False:
        d.reasons.append(f"turned off in {source} (murmurent bookworm watch on to undo)")
        return d

    tier = (sensitivity if sensitivity is not None
            else repo_sensitivity(repo, marker, projects))
    if tier in SENSITIVE_TIERS and not ok_by:
        what = ("its sensitivity could not be read from the lab records" if tier == "unknown"
                else f"the project is {tier}")
        d.reasons.append(
            f"{what}: a run could reveal unpublished aims; "
            f"the PI allows it with {KEY}.sensitive_ok_by in .murmurent.yaml")
        return d
    if tier in SENSITIVE_TIERS:
        d.reasons.append(f"sensitivity {tier}; allowed by {ok_by}")

    d.reasons.append("on" + (" (the default)" if enabled is None else ""))
    prof = read_profile(repo)
    if prof is None:
        d.waiting = True
        d.reasons.append(f"waiting: no {PROFILE_FILENAME} yet; ask the bookworm to draft "
                         f"one, then {APPROVE}")
        return d
    if prof.path.name != PROFILE_FILENAME and enabled is not True:
        # Approved for the lookout's old job, in a repository nobody has
        # turned this watch on in: a person looks again before it runs.
        d.waiting = True
        d.reasons.append(f"waiting: {prof.path.name} was approved before the watch moved "
                         f"to the bookworm; rename it to {PROFILE_FILENAME} and run {APPROVE}, "
                         "or murmurent bookworm watch on to keep it as it is")
        return d
    if not prof.ok:
        d.waiting = True
        d.reasons.append(f"waiting: {prof.path.name} is not approved "
                         f"({'; '.join(prof.problems)})")
        return d
    d.run = True
    return d


def dashboard_state(repo: Path, *, machine: bool | None = ...,
                    projects: list | None = None) -> dict | None:
    """What the dashboard shows about the watch for one clone; the same keys
    as ``core.lookout.dashboard_state``. ``None`` for a repository with no
    ``.murmurent.yaml`` or one that cannot be read. Never raises."""
    try:
        from .repo_ready import read_marker
        repo = Path(repo).expanduser()
        marker = read_marker(repo)
        if marker is None:
            return None
        enabled, _, _ = parse_switch(marker.get(KEY), KEY)
        if machine is ...:
            machine = machine_setting()
        d = decide(repo, marker=marker, machine=machine, projects=projects)
        asked = enabled is not False
        state = {"asked": asked, "run": d.run, "waiting": d.waiting, "job": JOB,
                 "reports": False, "why": d.reasons[-1] if d.reasons else "",
                 "profile": "", "profile_detail": "", "draft": [],
                 "file": PROFILE_FILENAME, "approve": APPROVE,
                 "machine_off": machine is False}
        if asked:
            prof = read_profile(repo)
            if prof is None:
                state["profile"] = "none"
                state["profile_detail"] = (f"no {PROFILE_FILENAME} yet: ask the bookworm to "
                                           "draft one; it searches nothing until then")
            elif not prof.ok or d.waiting:
                state["profile"] = "not ready"
                state["profile_detail"] = "; ".join(prof.problems) or state["why"]
                state["draft"] = [f"search: {s}" for g in prof.goals for s in g.searches][:40]
            else:
                n = sum(len(g.searches) for g in prof.goals)
                state["profile"] = "approved"
                state["reports"] = True
                state["profile_detail"] = (
                    f"{len(prof.goals)} goals, {n} searches, approved by {prof.approved_by} "
                    f"on {prof.approved}" + (f"; {prof.warnings[0]}" if prof.warnings else ""))
        return state
    except Exception:  # noqa: BLE001 - the panel must load whatever one repo holds
        return None
