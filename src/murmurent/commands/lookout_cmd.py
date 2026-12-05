"""
Purpose: ``murmurent lookout``: whether the lookout runs in a repository and
         which job it does there, and turning it on or off. The profile
         commands moved to ``murmurent bookworm watch`` with the literature
         watch (2026-12).
Author: Mike Hallett (with Claude Code)
Date: 2026-11-30
Input: A repository (the current folder by default), its ``.murmurent.yaml``
       ; this machine's ``~/.murmurent/machine.yaml``.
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


@click.group("lookout", help="The lookout: whether it runs here and which job it does.")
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


def _moved(name: str):
    """A command that used to belong to the lookout's research job."""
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


for _name in ("profile", "searches", "approve"):
    _moved(_name)
