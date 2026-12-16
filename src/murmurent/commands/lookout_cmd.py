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
    from ..core.watch import set_repo_switch
    repo = _repo(path)
    try:
        set_repo_switch(repo, "lookout", on)
    except FileNotFoundError as exc:
        raise click.ClickException(str(exc)) from exc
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


# ---- reports: where the lookout files and reads them ----------------------------------------

@lookout_group.group("report", help="The lookout's reports on GitHub: a discussion in the "
                                    "repository's Lookout category when it has one, else an "
                                    "issue labelled lookout. Both are read back as its memory.")
@click.option("--repo", "slug", help="owner/name; default: this folder's GitHub remote.")
@click.pass_context
def report_group(ctx: click.Context, slug: str | None) -> None:
    ctx.obj = {"slug": slug}


def _report_call(ctx: click.Context, fn, *args):
    from ..core import lookout_reports as _lr
    try:
        owner, name = _lr.repo_slug((ctx.obj or {}).get("slug"))
        return fn(owner, name, *args)
    except _lr.ReportError as exc:
        raise click.ClickException(str(exc))


@report_group.command("where", help="Say whether the next report will be a discussion or an "
                                    "issue, with the address.")
@click.pass_context
def report_where(ctx: click.Context) -> None:
    from ..core import lookout_reports as _lr
    w = _report_call(ctx, _lr.where)
    click.echo(f"discussion {w['url']}/discussions/categories/{w['category']['slug']}"
               if w["category"] else f"issue {w['url']}/issues?q=label%3A{_lr.LABEL}")


@report_group.command("list", help="The newest reports first: discussions and older issues.")
@click.option("--limit", default=10, show_default=True)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def report_list(ctx: click.Context, limit: int, as_json: bool) -> None:
    import json as _json
    from ..core import lookout_reports as _lr
    rows = _report_call(ctx, _lr.list_reports, limit)
    if as_json:
        click.echo(_json.dumps(rows, indent=1))
        return
    for r in rows:
        click.echo(f"{(r.get('createdAt') or '')[:10]}  {r['kind']:<10} #{r['number']:<5} "
                   f"{r['title']}  {r['url']}")


@report_group.command("view", help="Print one report with its comments.")
@click.argument("url")
@click.pass_context
def report_view(ctx: click.Context, url: str) -> None:
    from ..core import lookout_reports as _lr
    click.echo(_report_call(ctx, _lr.view, url), nl=False)


@report_group.command("post", help="File a report; prints its address.")
@click.option("--title", required=True)
@click.option("--body-file", required=True, type=click.Path(exists=True, dir_okay=False))
@click.pass_context
def report_post(ctx: click.Context, title: str, body_file: str) -> None:
    from ..core import lookout_reports as _lr
    click.echo(_report_call(ctx, _lr.post, title, Path(body_file).read_text()))


@report_group.command("comment", help="Add a comment to a report; prints its address.")
@click.argument("url")
@click.option("--body-file", required=True, type=click.Path(exists=True, dir_okay=False))
@click.pass_context
def report_comment(ctx: click.Context, url: str, body_file: str) -> None:
    from ..core import lookout_reports as _lr
    click.echo(_report_call(ctx, _lr.comment, url, Path(body_file).read_text()))


@report_group.command("move-issues", help="Copy each open issue labelled lookout into a "
                                          "discussion in the Lookout category, then close it "
                                          "with the new address. --dry-run first.")
@click.option("--dry-run", is_flag=True)
@click.pass_context
def report_move(ctx: click.Context, dry_run: bool) -> None:
    from ..core import lookout_reports as _lr
    for line in _report_call(ctx, _lr.move_issues, dry_run):
        click.echo(line)
