"""
Purpose: ``murmurent bookworm watch``: whether the bookworm's literature watch
         runs in a repository, turning it on or off, and the profile a run
         may search with.
Author: Mike Hallett (with Claude Code)
Date: 2026-12-05
Input: A repository (the current folder by default), its ``.murmurent.yaml``
       and ``bookworm_watch.md`` (or the older ``lookout_profile.md``); this
       machine's ``~/.murmurent/machine.yaml``.
Output: Text on stdout. ``status`` exits 0 when the watch should run and 1
        when it should not, so a scheduled prompt can stop on it.
"""

from __future__ import annotations

from pathlib import Path

import click

from ..core import bookworm_watch as _bw

#: Where an approved search is sent. Shown before a person approves.
SERVICES = "Europe PMC (which covers PubMed, bioRxiv and medRxiv), PubMed and arXiv"


def _repo(path: str | None) -> Path:
    from ..core.repo import find_project_repo
    start = Path(path or ".").expanduser()
    found = find_project_repo(start)
    return found.path if found is not None else start.resolve()


@click.group("bookworm", help="The bookworm: its literature watch for a repository.")
def bookworm_group() -> None:
    pass


@bookworm_group.group("watch", help="The bookworm's literature watch: whether it runs "
                                    "here, and the profile it searches with.")
def watch_group() -> None:
    pass


@watch_group.command("status", help="Say whether the watch runs in this repository and "
                                    "why: RUN, STOP, or WAIT when it is on but its profile "
                                    "is not approved yet. Exits 0, 1 and 3.")
@click.argument("path", required=False)
def status_cmd(path: str | None) -> None:
    repo = _repo(path)
    d = _bw.decide(repo)
    click.echo(d.headline())
    for r in d.reasons:
        click.echo(f"  {r}")
    for p in d.problems:
        click.echo(f"  note: {p}")
    if not _bw.guard_installed():
        click.echo("  note: the hook that stops an agent writing a profile's approval is "
                   "not installed on this computer (murmurent install --hooks)")
    if d.run:
        prof = _bw.read_profile(repo)
        n = sum(len(g.searches) for g in prof.goals)
        click.echo(f"  profile: {len(prof.goals)} goals, {n} searches, approved by "
                   f"{prof.approved_by} on {prof.approved}")
    raise SystemExit(0 if d.run else 3 if d.waiting else 1)


def _set_repo(path: str | None, on: bool) -> None:
    from ..core.watch import set_repo_switch
    repo = _repo(path)
    try:
        set_repo_switch(repo, _bw.KEY, on)
    except FileNotFoundError as exc:
        raise click.ClickException(str(exc)) from exc
    d = _bw.decide(repo)
    click.echo(f"The bookworm's watch is turned {'on' if on else 'off'} in {repo.name} "
               "(.murmurent.yaml; commit it so the scheduled run sees it).")
    click.echo(f"  now: {d.headline()}")


@watch_group.command("on", help="Turn the watch on for this repository "
                                "(writes bookworm_watch: on in its .murmurent.yaml).")
@click.argument("path", required=False)
def on_cmd(path: str | None) -> None:
    _set_repo(path, True)


@watch_group.command("off", help="Turn the watch off for this repository "
                                 "(writes bookworm_watch: off in its .murmurent.yaml).")
@click.argument("path", required=False)
def off_cmd(path: str | None) -> None:
    _set_repo(path, False)


@watch_group.command("profile", help="Check this repository's watch profile and list the "
                                     "searches a run may send. --template prints a blank one.")
@click.argument("path", required=False)
@click.option("--template", is_flag=True, help="Print a blank bookworm_watch.md.")
def profile_cmd(path: str | None, template: bool) -> None:
    if template:
        click.echo(_bw.PROFILE_TEMPLATE, nl=False)
        return
    repo = _repo(path)
    prof = _bw.read_profile(repo)
    if prof is None:
        raise click.ClickException(
            f"no {_bw.PROFILE_FILENAME} in {repo}. Ask the bookworm to draft one "
            f"('bookworm, draft the watch profile'), or start from "
            f"murmurent bookworm watch profile --template > {_bw.PROFILE_FILENAME}")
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


@watch_group.command("searches", help="Print the searches a run may send, one per line, "
                                      "as goal<TAB>search. Only from a ready, approved "
                                      "profile; prints nothing and exits 1 otherwise. "
                                      "The bookworm searches with this output and nothing else.")
@click.argument("path", required=False)
def searches_cmd(path: str | None) -> None:
    repo = _repo(path)
    d = _bw.decide(repo)
    prof = _bw.read_profile(repo)
    if not d.run or prof is None or not prof.ok:
        why = (d.headline() if not d.run
               else f"no {_bw.PROFILE_FILENAME}" if prof is None
               else f"the profile is not ready ({len(prof.problems)} problem(s); "
                    "murmurent bookworm watch profile lists them)")
        click.echo(f"no searches: {why}", err=True)
        raise SystemExit(1)
    for i, g in enumerate(prof.goals, 1):
        for s in g.searches:
            click.echo(f"{i}\t{s}")


@watch_group.command("approve", help="Approve this repository's watch profile: shows "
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
    prof = _bw.read_profile(repo)
    if prof is None:
        raise click.ClickException(f"no {_bw.PROFILE_FILENAME} in {repo}")
    click.echo(f"These searches will be sent, word for word, to {SERVICES}:")
    for i, g in enumerate(prof.goals, 1):
        click.echo(f"{i}. {g.goal}")
        for s in g.searches:
            click.echo(f"     {s}")
    if not click.confirm(f"Approve them as @{handle}?", default=False):
        raise click.ClickException("not approved")
    try:
        written = _bw.approve_profile(repo, handle)
    except FileNotFoundError as exc:
        raise click.ClickException(str(exc)) from exc
    except ValueError as exc:
        raise click.ClickException(f"not approved: {exc}") from exc
    click.echo(f"Approved {written.name} as @{handle}. Editing a search undoes the approval. "
               "Commit it so the scheduled run uses it.")


@watch_group.command("save-report", help="Keep a watch report on this computer, where the "
                                         "dashboard reads it. For a run that must not file "
                                         "a GitHub issue (a public repository). Reads the "
                                         "report from --file, or from standard input.")
@click.argument("path", required=False)
@click.option("--file", "file_", type=click.Path(exists=True, dir_okay=False),
              help="The report, as a markdown file.")
def save_report_cmd(path: str | None, file_: str | None) -> None:
    import sys
    from pathlib import Path as _P
    from ..core.repo_ready import read_marker
    from ..core.watch import save_report
    repo = _repo(path)
    if read_marker(repo) is None:
        raise click.ClickException(f"{repo} has no .murmurent.yaml")
    text = _P(file_).read_text(encoding="utf-8") if file_ else sys.stdin.read()
    try:
        saved = save_report(repo, "bookworm", text)
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"kept on this computer: {saved} (the dashboard shows it)")
