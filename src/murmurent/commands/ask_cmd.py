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

import contextlib
import json
import os
import secrets
import shutil
import sys
from pathlib import Path

import click

from ..core import ask as _ask
from ..core import local_model as _lm
from ..core import route_policy as _rp
from ..core.work_tier import TierUnknown, as_text, work_tier


#: Seconds. An NVIDIA card's first start prepares the program for that card.
FIRST_START = 900.0


def _problems(policy: _rp.RoutePolicy) -> None:
    for problem in policy.problems:
        click.echo(f"problem: {problem}", err=True)


@click.command("ask")
@click.argument("question", required=False)
@click.option("--route", "kind", required=True, help="Which route to use; murmurent routes lists them.")
@click.option("--file", "files", multiple=True, metavar="PATH",
              help="A file to send with the question. Repeat it for more files.")
@click.option("--project", default=None, help="Also count this project's sensitivity. It can only add a refusal.")
@click.option("--timeout", "minutes", type=click.IntRange(1, 240), default=None,
              help="Stop after this many minutes. Without it: 30, or 120 for a model on this PC with no graphics "
                   "card it can use.")
@click.option("--full", is_flag=True, help="Print the whole answer, not its start.")
@click.option("--json", "as_json", is_flag=True, help="Print the record as JSON.")
def ask_command(question: str | None, kind: str, files: tuple[str, ...], project: str | None, minutes: int | None,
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
        res = _ask.ask(kind, question or "", files=list(files), project=project, timeout=minutes * 60 if minutes else None, policy=policy,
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
@click.option("--file", "file", default="", metavar="PATH",
              help="A model file you already have, ending in .gguf. Without it, Inkling 2 Mini is downloaded.")
@click.option("--name", "alias", default="", help="What to call the model. Default: from the file's name.")
@click.option("--port", type=click.IntRange(1024, 65535), default=None,
              help=f"Default: {_lm.DEFAULT_PORT}, or the one this model was set up with.")
@click.option("--context", type=click.IntRange(2048), default=None,
              help="How much text the model can hold at once, in tokens (about three quarters of a word). "
                   f"Default: {_lm.DEFAULT_CONTEXT}, or what this model was set up with.")
@click.option("--inkling", is_flag=True, help="Use Inkling 2 Mini, in place of another model set up here.")
@click.option("--server", "program", default="", help="The server program. Default: llama-server.")
@click.option("--no-icon", is_flag=True, help="Do not make the icon.")
@click.option("--yes", "-y", is_flag=True, help="Do not ask before installing and downloading.")
def setup_command(file: str, alias: str, port: int | None, context: int | None, inkling: bool, program: str,
                  no_icon: bool, yes: bool) -> None:
    """Put a model on this computer, and make the icon that opens it.

    With no options this does everything for Inkling 2 Mini: it checks the
    computer, installs the two programs the model needs, downloads the model
    (11.4 GB), starts it once to see that it runs, and makes the icon. It says
    what it will do and asks first. If it stops, run it again: it carries on.
    """
    from ..core import launcher as _launcher
    from ..core.model_install import FORMER, GB, INKLING, use_own_copies

    use_own_copies()
    if file and inkling:
        raise click.UsageError("give --file or --inkling, not both")
    before = _lm.load()
    try:
        fetched = not file
        if fetched and not inkling and before and Path(before.file).name != INKLING.file:
            if not Path(before.file).is_file():
                raise _lm.LocalModelError(f"{before.alias} is set up here, but its file is not at {before.file}. Connect "
                                          f"its disk, name its new place with --file, or use {INKLING.title} instead "
                                          "with --inkling")
            if Path(before.file).name in FORMER:
                click.echo(f"Keeping {before.alias}. A lighter file of the same model is out, which needs about 6 GB "
                           f"less memory: to download it ({INKLING.size / GB:.1f} GB), add --inkling.")
            else:
                click.echo(f"Keeping {before.alias}, the model set up here. For {INKLING.title} instead, add --inkling.")
            file, fetched = before.file, False
        if fetched:
            _lm.check_settings(alias, program)
            file = _fetch_inkling(yes, program)
        args: list[str] = []
        if before and _same_model(before.file, file):
            alias, port, context = alias or before.alias, port or before.port, context or before.context
            program, args = program or _earlier_server(before.program, fetched), before.args
        model = _lm.set_up(file, alias=alias, port=port or _lm.DEFAULT_PORT, context=context or _lm.DEFAULT_CONTEXT,
                           program=program, args=args)
        click.echo(f"Set up {model.alias} ({model.file}), on port {model.port}.")
        if not model.opencode:
            click.echo("OpenCode was not found. Install it (https://opencode.ai), then run this again.")
        if fetched:
            click.echo("Starting the model once, to see that it runs.")
            try:
                with _lm.stopping_cleanly(ctrl_c=True), _lm.in_use(model, say=click.echo, wait=FIRST_START):
                    click.echo("It runs." if _lm.started(model) else "It answers. The file itself was not tried.")
            except BaseException:        # Ctrl+C and a closed window too
                if before and before.file != model.file and Path(before.file).is_file():
                    _lm.save(before)
                    with contextlib.suppress(OSError):      # the window may be gone
                        click.echo(f"The first start did not finish, so the earlier setup is back: {before.file}")
                raise
    except _lm.LocalModelError as exc:
        raise click.ClickException(str(exc)) from exc
    except OSError as exc:
        raise click.ClickException(f"{exc.filename or 'a file'}: {exc.strerror or exc}") from exc
    if no_icon:
        return
    res = _launcher.create_local_model()
    click.echo(_launcher.where_to_find_local_model(res))


def _same_model(before: str, now: str) -> bool:
    """One file, however it is named; or Inkling, perhaps in a new place. Other
    models can share a file name (ggml-model-Q4_K_M.gguf) and differ."""
    from ..core.model_install import FORMER, INKLING

    old, new = Path(before).expanduser(), Path(now).expanduser()
    return old.resolve() == new.resolve() or {old.name, new.name} <= {INKLING.file, *FORMER}


def _earlier_server(program: str, for_inkling: bool) -> str:
    """The server program of the earlier setup, to be used again. Not when the
    model is Inkling and murmurent's own copy, looked for afresh, is better:
    the program was such a copy itself, or is too old for the file."""
    from ..core import model_install as _mi

    if not shutil.which(program):
        return ""
    if for_inkling and (Path(program).is_relative_to(_mi.programs_folder()) or _mi.too_old(program, _mi.INKLING)):
        return ""
    return program


def _fetch_inkling(yes: bool, server: str = "") -> str:
    """The path of Inkling's file, after installing and downloading what is
    missing. Says what it will do, and asks, before it changes anything."""
    from ..core import model_install as _mi

    known = _mi.INKLING
    notes = _mi.check_computer()
    target = _mi.models_folder(known) / known.file
    before = _lm.load()
    if before and Path(before.file).name == known.file and Path(before.file).is_file():
        target = Path(before.file)     # kept somewhere else by hand
    if os.path.lexists(target):
        click.echo(f"Found {target}. Checking that it is complete.")
        if not _mi.is_whole(target, known):
            raise _lm.LocalModelError(f"{target} is not the complete model file. Move it away or delete it, then run "
                                      "this again; or, if it is a file you chose, name it with --file")
        have = True
    else:
        have = False
        _mi.check_disk(target, known)
    server = server or (_earlier_server(before.program, True) if before and _same_model(before.file, str(target)) else "")
    missing = _mi.missing_programs(server, known)
    made = [m for m in map(_mi.ready_made, missing) if m]
    if _lm.PROGRAM not in missing or not any(m.program == _lm.PROGRAM for m in made):
        _mi.check_build(server, known)
    _mi.check_libraries(made)
    _mi.check_programs_disk(made)
    _lm.check_free(str(target.resolve()))
    steps = [f"download {m.title} ({m.size / _mi.GB:.2f} GB, {m.licence} licence) from github.com into "
             f"{m.place}" for m in made]
    brewed = [p for p in missing if p not in {m.program for m in made}]
    if brewed:
        steps.append(f"install {' and '.join(_mi.PROGRAMS[p] for p in brewed)} with Homebrew")
    if any(m.program == _lm.PROGRAM for m in made) and (why := _mi.why_no_card()):
        notes.append(f"The model will run on the processor, because {why}. That is slow: the first answer "
                     "in a window can take an hour or more.")
    if not have:
        steps.append(f"download {known.title} ({_mi.still_to_fetch(target, known) / _mi.GB:.1f} GB, {known.licence} "
                     f"licence) from huggingface.co into {target.parent}")
    if before and Path(before.file).name in _mi.FORMER:
        steps.append(f"use {target.name} in place of {Path(before.file).name}"
                     + (f", which stays at {before.file}; delete it if you like" if Path(before.file).is_file() else ""))
    elif before and Path(before.file).name != known.file:
        steps.append(f"use {known.title} in place of {before.alias}, the model set up here now")
    for note in notes:
        click.echo(note)
    if steps:
        click.echo("This will:\n" + "\n".join(f"  - {s}" for s in steps))
        if not yes and not click.confirm("Go ahead?", default=True):
            raise click.Abort()
    if missing:
        _mi.install_programs(missing, server, click.echo)
    if not have:
        _mi.download(known, target, click.echo)
    return str(target)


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
        click.echo("No model is set up on this computer. Set one up with: murmurent local-model setup")
        return
    now = _lm.serving_now(model)
    state = ("running" if now and model.alias in now else
             f"not running (port {model.port} serves {', '.join(now)})" if now else
             "starting, not ready yet" if _lm.started(model) else "not running")
    click.echo(f"{model.alias}: {state}\n  file: {model.file}\n  port: {model.port}")
    running = _lm.started(model)
    if running and running.get("file") != model.file:
        click.echo("  The one running now was started from an earlier setup"
                   + (f", with {_lm.plain(str(running['file']))}" if running.get("file") else "")
                   + ". Close its window to change to this file.")


@local_model_group.command("stop")
def stop_command() -> None:
    """Stop a model murmurent left running, after a crash for example."""
    try:
        click.echo(_lm.stop())
    except _lm.LocalModelError as exc:
        raise click.ClickException(str(exc)) from exc
