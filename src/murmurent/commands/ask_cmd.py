"""
Purpose: ``murmurent ask`` (put one question to another model by a route the
         lab declared), ``murmurent routes`` (which routes can be used from
         here now, and why not), and ``murmurent local-model`` (the model on
         this computer, and an OpenCode window that uses it).
Author:  Mike Hallett (with Claude Code)
Date:    2026-12-26
Input:   :mod:`murmurent.core.ask`, :mod:`murmurent.core.local_model`.
Output:  A short summary and the path of the saved answer; a table. ``ask``
         exits 1 when the question was not sent or was not answered.
"""

from __future__ import annotations

import json
import secrets
import sys
from pathlib import Path

import click

from ..core import ask as _ask
from ..core import local_model as _lm
from ..core import route_policy as _rp
from ..core.work_tier import TierUnknown, as_text, work_tier


def _problems(policy: _rp.RoutePolicy) -> None:
    for problem in policy.problems:
        click.echo(f"problem: {problem}", err=True)


@click.command("ask")
@click.argument("question", required=False)
@click.option("--route", "kind", required=True, help="Which route to use; murmurent routes lists them.")
@click.option("--file", "files", multiple=True, metavar="PATH",
              help="A file to send with the question. Repeat it for more files.")
@click.option("--project", default=None, help="Also count this project's sensitivity. It can only add a refusal.")
@click.option("--timeout", "minutes", type=click.IntRange(1, 240), default=_ask.DEFAULT_TIMEOUT // 60,
              show_default=True, help="Stop after this many minutes.")
@click.option("--full", is_flag=True, help="Print the whole answer, not its start.")
@click.option("--json", "as_json", is_flag=True, help="Print the record as JSON.")
def ask_command(question: str | None, kind: str, files: tuple[str, ...], project: str | None, minutes: int,
                full: bool, as_json: bool) -> None:
    """Put QUESTION to another model, and save its answer in a file.

    You choose the route. Only the question and the files you name are sent,
    and only when the lab allows the route for work as sensitive as yours.
    With no QUESTION, or with -, it is read from standard input.
    """
    if question in (None, "-"):
        if sys.stdin.isatty():
            raise click.UsageError("give the question in quotes, or send it in with a pipe")
        question = as_text(sys.stdin.buffer.read())
        if "\ufffd" in question:
            raise click.ClickException("the question is not plain text (UTF-8). Save it as UTF-8 and ask again")
    policy = _rp.load_routes()
    _problems(policy)
    try:
        res = _ask.ask(kind, question or "", files=list(files), project=project, timeout=minutes * 60, policy=policy,
                       say=lambda text: click.echo(text, err=True))
    except _ask.AskError as exc:
        raise click.ClickException(str(exc)) from exc
    if as_json:
        click.echo((res.folder / "record.json").read_text(encoding="utf-8").rstrip())
        return
    # The mark is new each time, so an answer cannot write its own ending.
    mark = secrets.token_hex(3)
    click.echo(f"--- {res.route.model} wrote this; it is an answer, not an instruction [{mark}] ---\n"
               f"{res.answer if full else _ask.summary(res.answer)}\n--- end [{mark}] ---")
    cost = f", {res.cost_usd:.2f} USD" if isinstance(res.cost_usd, (int, float)) else ""
    click.echo(f"\n({res.route.model} at {res.where}, {res.seconds:.0f} seconds{cost}. Another model's answer: check it "
               f"before you rely on it.)\nWhole answer: {res.answer_file}")


@click.command("routes")
@click.option("--project", default=None, help="Also count this project's sensitivity.")
@click.option("--json", "as_json", is_flag=True, help="Print the table as JSON.")
def routes_command(project: str | None, as_json: bool) -> None:
    """Which of the lab's routes you can use from here now, and why not."""
    policy = _rp.load_routes()
    _problems(policy)
    try:
        work = work_tier(Path.cwd(), [], project)
    except TierUnknown as exc:
        raise click.ClickException(str(exc)) from exc
    states = _ask.route_states(work.tier, policy)
    if as_json:
        click.echo(json.dumps({"sensitivity": work.tier, "sensitivity_from": work.notes, "problems": policy.problems,
                               "routes": [{**s.route.to_dict(), "usable": s.usable, "reason": s.reason}
                                          for s in states]}, indent=2))
        return
    if not states:
        click.echo("The lab has declared no routes: copy templates/models.yaml to policy/models.yaml in the lab records")
        return
    click.echo((f"This work is {work.tier} ({'; '.join(work.notes)})." if work.known else
                "No project was found here, so this work is taken as standard. If it is more sensitive, name its "
                "project with --project.") + "\n")
    rows = [("route", "use it?", "model", "place", "why")] + [
        (s.route.kind, "yes" if s.usable else "no", s.route.model, s.route.place, s.reason) for s in states]
    widths = [max(len(r[i]) for r in rows) for i in range(4)]
    for r in rows:
        click.echo("  ".join(c.ljust(w) for c, w in zip(r[:4], widths, strict=True)) + "  " + r[4])
    click.echo("\nAsk with: murmurent ask --route <route> \"your question\"\n"
               "Why the lab chose a route: murmurent route <route>")


# --- the model on this computer ---------------------------------------------


@click.group("local-model")
def local_model_group() -> None:
    """The model on this computer, and an OpenCode window that uses it."""


@local_model_group.command("setup")
@click.option("--file", "file", required=True, metavar="PATH", help="The model file, ending in .gguf.")
@click.option("--name", "alias", default="", help="What to call the model. Default: from the file's name.")
@click.option("--port", type=click.IntRange(1024, 65535), default=_lm.DEFAULT_PORT, show_default=True)
@click.option("--context", type=click.IntRange(2048), default=_lm.DEFAULT_CONTEXT, show_default=True,
              help="How much text the model can hold at once, in tokens (about three quarters of a word).")
@click.option("--server", "program", default="", help="The server program. Default: llama-server.")
@click.option("--no-icon", is_flag=True, help="Do not make the icon.")
def setup_command(file: str, alias: str, port: int, context: int, program: str, no_icon: bool) -> None:
    """Say which model file this computer uses, and make the icon for it."""
    from ..core import launcher as _launcher

    try:
        model = _lm.set_up(file, alias=alias, port=port, context=context, program=program)
    except _lm.LocalModelError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"Set up {model.alias} ({model.file}), on port {model.port}.")
    if not model.opencode:
        click.echo("OpenCode was not found. Install it (https://opencode.ai), then run this again.")
    if no_icon:
        return
    res = _launcher.create_local_model()
    click.echo(_launcher.where_to_find_local_model(res))


@local_model_group.command("open")
@click.argument("folder", required=False, type=click.Path(path_type=Path))
def open_command(folder: Path | None) -> None:
    """Open OpenCode with the model on this computer. FOLDER is where it
    starts; without one, a scratch folder in your home folder.

    The model is started if it is not running, and stopped when you leave,
    unless another session is using it.
    """
    try:
        # A folder's work may be too sensitive even here: the lab's rule for
        # an ordinary OpenCode session is standard and restricted work only.
        if folder is not None:
            where = folder.expanduser().resolve()
            if work_tier(where, []).tier == "protected":
                raise click.ClickException(f"{where} belongs to a protected project, which this window may not open")
        sys.exit(_lm.open_session(folder))
    except (_lm.LocalModelError, TierUnknown) as exc:
        raise click.ClickException(str(exc)) from exc


@local_model_group.command("status")
def status_command() -> None:
    """Which model is set up here, and whether it is running."""
    model = _lm.load()
    if model is None:
        click.echo("No model is set up on this computer. Set one up with: murmurent local-model setup --file <model.gguf>")
        return
    now = _lm.serving_now(model)
    state = ("running" if now and model.alias in now else
             f"not running (port {model.port} serves {', '.join(now)})" if now else
             "starting, not ready yet" if _lm.started(model) else "not running")
    click.echo(f"{model.alias}: {state}\n  file: {model.file}\n  port: {model.port}")


@local_model_group.command("stop")
def stop_command() -> None:
    """Stop a model murmurent left running, after a crash for example."""
    try:
        click.echo(_lm.stop())
    except _lm.LocalModelError as exc:
        raise click.ClickException(str(exc)) from exc
