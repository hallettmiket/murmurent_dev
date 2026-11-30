"""
Purpose: ``murmurent lookout``: whether the lookout runs in a repository and
         which job it does there, turning it on or off, and the research
         profile a research run may search with.
Author: Mike Hallett (with Claude Code)
Date: 2026-11-30
Input: A repository (the current folder by default), its ``.murmurent.yaml``
       and ``lookout_profile.md``; this machine's ``~/.murmurent/machine.yaml``.
Output: Text on stdout. ``status`` exits 0 when the lookout should run and 1
        when it should not, so a scheduled prompt can stop on it.
"""

from __future__ import annotations

from pathlib import Path

import click

from ..core import lookout as _lk


def _repo(path: str | None) -> Path:
    from ..core.repo import find_project_repo
    start = Path(path or ".").expanduser()
    found = find_project_repo(start)
    return found.path if found is not None else start.resolve()


@click.group("lookout", help="The lookout: whether it runs here, which job, and the "
                             "research profile it searches with.")
def lookout_group() -> None:
    pass


@lookout_group.command("status", help="Say whether the lookout runs in this repository, "
                                      "which job it does, and why. Exits 1 when it should not run.")
@click.argument("path", required=False)
def status_cmd(path: str | None) -> None:
    repo = _repo(path)
    d = _lk.decide(repo)
    click.echo(d.headline())
    for r in d.reasons:
        click.echo(f"  {r}")
    for p in d.problems:
        click.echo(f"  note: {p}")
    if d.run and d.mode == "research":
        prof = _lk.read_profile(repo)
        if prof is None:
            click.echo(f"  no {_lk.PROFILE_FILENAME} yet: the run drafts one for a person to "
                       "approve and searches nothing")
        elif not prof.ok:
            click.echo(f"  {_lk.PROFILE_FILENAME} is not ready ({'; '.join(prof.problems)}): "
                       "the run searches nothing")
        else:
            n = sum(len(g.searches) for g in prof.goals)
            click.echo(f"  profile: {len(prof.goals)} goals, {n} searches, approved by "
                       f"{prof.approved_by} on {prof.approved}")
    raise SystemExit(0 if d.run else 1)


def _set_repo(path: str | None, on: bool) -> None:
    from ..core.repo_ready import read_marker, update_marker
    repo = _repo(path)
    marker = read_marker(repo)
    if marker is None:
        raise click.ClickException(
            f"{repo} has no .murmurent.yaml; make it murmurent-ready first "
            "(murmurent repo adopt)")
    current = marker.get("lookout")
    if isinstance(current, dict):
        value = dict(current)
        value["enabled"] = "on" if on else "off"
    else:
        value = "on" if on else "off"
    update_marker(repo, {"lookout": value})
    d = _lk.decide(repo)
    click.echo(f"Lookout turned {'on' if on else 'off'} in {repo.name} "
               "(.murmurent.yaml; commit it so the scheduled run sees it).")
    click.echo(f"  now: {d.headline()}")


@lookout_group.command("on", help="Turn the lookout on for this repository "
                                  "(writes lookout: on in its .murmurent.yaml).")
@click.argument("path", required=False)
def on_cmd(path: str | None) -> None:
    _set_repo(path, True)


@lookout_group.command("off", help="Turn the lookout off for this repository "
                                   "(writes lookout: off in its .murmurent.yaml).")
@click.argument("path", required=False)
def off_cmd(path: str | None) -> None:
    _set_repo(path, False)


@lookout_group.command("profile", help="Check this repository's research profile and "
                                       "list the searches a run may send. --template "
                                       "prints a blank one.")
@click.argument("path", required=False)
@click.option("--template", is_flag=True, help="Print a blank lookout_profile.md.")
def profile_cmd(path: str | None, template: bool) -> None:
    if template:
        click.echo(_lk.PROFILE_TEMPLATE, nl=False)
        return
    repo = _repo(path)
    prof = _lk.read_profile(repo)
    if prof is None:
        raise click.ClickException(
            f"no {_lk.PROFILE_FILENAME} in {repo}. Ask the lookout to draft one "
            f"('lookout, draft the research profile'), or start from "
            f"murmurent lookout profile --template > {_lk.PROFILE_FILENAME}")
    if not prof.ok:
        click.echo("NOT READY: a run sends none of these searches until the problems "
                   "below are fixed and it is approved.")
    for i, g in enumerate(prof.goals, 1):
        click.echo(f"{i}. {g.goal}")
        for s in g.searches:
            click.echo(f"     search: {s}")
    if prof.approved_by:
        click.echo(f"approved by {prof.approved_by} on {prof.approved}")
    for w in prof.warnings:
        click.echo(f"warning: {w}")
    for p in prof.problems:
        click.echo(f"problem: {p}")
    raise SystemExit(0 if prof.ok else 1)


@lookout_group.command("searches", help="Print the searches a run may send, one per line, "
                                        "as goal<TAB>search. Only from a ready, approved "
                                        "profile; prints nothing and exits 1 otherwise. "
                                        "The lookout searches with this output and nothing else.")
@click.argument("path", required=False)
def searches_cmd(path: str | None) -> None:
    repo = _repo(path)
    d = _lk.decide(repo)
    prof = _lk.read_profile(repo)
    if not d.run or d.mode != "research" or prof is None or not prof.ok:
        why = (d.headline() if not d.run or d.mode != "research"
               else f"no {_lk.PROFILE_FILENAME}" if prof is None
               else "; ".join(prof.problems))
        click.echo(f"no searches: {why}", err=True)
        raise SystemExit(1)
    for i, g in enumerate(prof.goals, 1):
        for s in g.searches:
            click.echo(f"{i}\t{s}")


@lookout_group.command("approve", help="Approve this repository's research profile: shows "
                                       "every search and asks. Run it in a terminal; it "
                                       "refuses when nobody is there to answer.")
@click.argument("path", required=False)
def approve_cmd(path: str | None) -> None:
    import sys
    from ..core.project_unit import local_handle
    if not sys.stdin.isatty():
        raise click.ClickException("approve asks a person; run it in a terminal")
    handle = local_handle()
    if not handle:
        raise click.ClickException("no handle on this machine (set MURMURENT_USER or "
                                   "~/.murmurent/user)")
    repo = _repo(path)
    prof = _lk.read_profile(repo)
    if prof is None:
        raise click.ClickException(f"no {_lk.PROFILE_FILENAME} in {repo}")
    click.echo("These searches will be sent, word for word, to Europe PMC, PubMed and arXiv:")
    for i, g in enumerate(prof.goals, 1):
        click.echo(f"{i}. {g.goal}")
        for s in g.searches:
            click.echo(f"     {s}")
    if not click.confirm(f"Approve them as @{handle}?", default=False):
        raise click.ClickException("not approved")
    try:
        written = _lk.approve_profile(repo, handle)
    except FileNotFoundError as exc:
        raise click.ClickException(str(exc)) from exc
    except ValueError as exc:
        raise click.ClickException(f"not approved: {exc}") from exc
    click.echo(f"Approved {written.name} as @{handle}. Editing a search undoes the approval. "
               "Commit it so the scheduled run uses it.")
