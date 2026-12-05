"""
Purpose: ``murmurent lookout``: whether the lookout runs in a repository,
         turning it on or off, and the repository's own watch list
         (``lookout_watch.md``): checking it, printing what a run may read,
         and approving it.
Author: Mike Hallett (with Claude Code)
Date: 2026-11-30
Input: A repository (the current folder by default), its ``.murmurent.yaml``
       and ``lookout_watch.md``; this machine's ``~/.murmurent/machine.yaml``.
Output: Text on stdout. ``status`` exits 0 when the lookout should run and 1
        when it should not, so a scheduled prompt can stop on it. ``sources``
        prints what a run may fetch and search for, and nothing when the list
        is not approved.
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


@click.group("lookout", help="The lookout: whether it runs here, and this repository's watch list.")
def lookout_group() -> None:
    pass


@lookout_group.command("status", help="Say whether the lookout runs in this repository, "
                                      "which job it does, and why: RUN, STOP, or WAIT when it is on but its "
                                      "list is not approved yet. Exits 0, 1 and 3.")
@click.argument("path", required=False)
def status_cmd(path: str | None) -> None:
    repo = _repo(path)
    d = _lk.decide(repo)
    click.echo(d.headline())
    for r in d.reasons:
        click.echo(f"  {r}")
    for p in d.problems:
        click.echo(f"  note: {p}")
    raise SystemExit(0 if d.run else 3 if d.waiting else 1)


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


@lookout_group.command("list", help="Check this repository's watch list and show what a "
                                    "run may read. --template prints a blank one.")
@click.argument("path", required=False)
@click.option("--template", is_flag=True, help=f"Print a blank {_lk.LIST_FILENAME}.")
def list_cmd(path: str | None, template: bool) -> None:
    if template:
        click.echo(_lk.LIST_TEMPLATE, nl=False)
        return
    repo = _repo(path)
    if _lk.decide(repo).mode == "dev":
        click.echo("This repository's list is docs/watch.md, kept by the bookworm.")
        return
    wl = _lk.read_list(repo)
    if wl is None:
        raise click.ClickException(
            f"no {_lk.LIST_FILENAME} in {repo}. Ask the lookout to draft one "
            f"('lookout, draft the watch list'), or start from "
            f"murmurent lookout list --template > {_lk.LIST_FILENAME}")
    if not wl.ok:
        click.echo("NOT READY: a run reads none of this until the problems below "
                   "are fixed and the list is approved.")
    _show(wl)
    if wl.approved_by:
        click.echo(f"approved by {wl.approved_by} on {wl.approved}")
    for w in wl.warnings:
        click.echo(f"warning: {w}")
    for p in wl.problems:
        click.echo(f"problem: {p}")
    raise SystemExit(0 if wl.ok else 1)


def _show(wl) -> None:
    if wl.about:
        click.echo(f"  about:   {wl.about}")
    for s in wl.sources:
        click.echo(f"  page:    {s.name}: {s.page}" + (f"  ({s.read})" if s.read else ""))
    for v in wl.videos:
        click.echo(f"  channel: {v.channel} ({v.id})")
    for s in wl.searches:
        click.echo(f"  search:  {s}")


@lookout_group.command("sources", help="Print what a run may read, one per line: "
                                       "about<TAB>what the repository is for, "
                                       "page<TAB>name<TAB>address<TAB>what to read, "
                                       "video<TAB>channel<TAB>id, search<TAB>words. Only "
                                       "from a ready, approved list; prints nothing and "
                                       "exits 1 otherwise. The lookout reads this output "
                                       "and nothing else. --videos prints the channels "
                                       "in the form scripts/lookout_videos.py reads.")
@click.argument("path", required=False)
@click.option("--videos", is_flag=True,
              help="Only the video channels, as the section lookout_videos.py reads.")
def sources_cmd(path: str | None, videos: bool) -> None:
    repo = _repo(path)
    d = _lk.decide(repo)
    if d.run and d.mode == "dev":
        click.echo("this repository's list is docs/watch.md", err=True)
        raise SystemExit(1)
    wl = _lk.read_list(repo)
    if not d.run or wl is None or not wl.ok:
        why = (d.headline() if not d.run
               else f"no {_lk.LIST_FILENAME}" if wl is None
               else f"the list is not ready ({len(wl.problems)} problem(s); "
                    "murmurent lookout list shows them)")
        click.echo(f"nothing to read: {why}", err=True)
        raise SystemExit(1)
    if videos:
        click.echo("## Video: the channels\n\n| Channel | Feed |\n|---|---|")
        for v in wl.videos:
            click.echo(f"| {v.channel.replace('|', ' ')} | "
                       f"https://www.youtube.com/feeds/videos.xml?channel_id={v.id} |")
        return
    if wl.about:
        click.echo(f"about\t{wl.about}")
    for s in wl.sources:
        click.echo("\t".join(("page", s.name, s.page, s.read)))
    for v in wl.videos:
        click.echo("\t".join(("video", v.channel, v.id)))
    for s in wl.searches:
        click.echo(f"search\t{s}")


@lookout_group.command("approve", help="Approve this repository's watch list: shows every "
                                       "page, channel and search and asks. Run it in a "
                                       "terminal; it refuses when nobody is there to answer.")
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
    wl = _lk.read_list(repo)
    if wl is None:
        raise click.ClickException(f"no {_lk.LIST_FILENAME} in {repo}")
    click.echo("A run will fetch these pages and channels, and send these searches, "
               "word for word, to a web search service:")
    _show(wl)
    if not click.confirm(f"Approve them as @{handle}?", default=False):
        raise click.ClickException("not approved")
    try:
        written = _lk.approve_list(repo, handle)
    except FileNotFoundError as exc:
        raise click.ClickException(str(exc)) from exc
    except ValueError as exc:
        raise click.ClickException(f"not approved: {exc}") from exc
    click.echo(f"Approved {written.name} as @{handle}. Editing the list afterwards "
               "undoes the approval. Commit it so every run uses it.")


def _moved(name: str):
    """A command that went to the bookworm with the literature watch."""
    @lookout_group.command(name, hidden=True,
                           help=f"Moved: murmurent bookworm watch {name}.")
    @click.argument("path", required=False)
    @click.option("--template", is_flag=True, hidden=True)
    def _cmd(path: str | None, template: bool) -> None:
        # Prints nothing on stdout, so a caller that reads searches gets none.
        click.echo(f"Watching a project's literature is the bookworm's job now: "
                   f"murmurent bookworm watch {name}", err=True)
        raise SystemExit(1)
    return _cmd


for _name in ("profile", "searches"):
    _moved(_name)
