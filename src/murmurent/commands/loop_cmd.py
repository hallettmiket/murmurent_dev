"""
Purpose: ``murmurent loop``: the commands of a lab-in-the-loop project. A
         loop is a project's question worked in repeated cycles of design,
         make, test and analyze. These commands record what state the loop
         is in and check it. They never start an agent or a model.
Author: Timothy Wu (with Claude Code)
Date: 2026-12-25
Input: A repository (the current folder by default, or ``--repo``) and the
       project's record in the lab records repository.
Output: Records under ``loops/<loop>/`` in the repository; text on stdout,
        or JSON with ``--json``. ``check`` exits 1 when a record is not in
        order. The commands that sign (``approve``, ``memo accept``,
        ``decide``) ask a person and refuse when nobody is at a terminal.
        Guide: docs/lab_loop.md.
"""

from __future__ import annotations

import json
from pathlib import Path

import click

from ..core import loop_ops as _ops
from ..core import loop_records as _lr
from ..core import loop_status as _status
from .assay_cmd import repo_from, repo_option


def _loop(repo_path: str | None, name: str | None) -> _lr.Loop:
    return _lr.open_loop(repo_from(repo_path), name)


def _safe(text: object) -> str:
    """``text`` with nothing in it that could rewrite a terminal."""
    from ..core.assay_format import printable
    return printable(text, lines=True)


def refusal(exc: Exception) -> click.ClickException:
    # A refusal may quote a file's name or a line of a record; neither may
    # carry an escape sequence to the terminal.
    return click.ClickException(_safe(str(exc)))


def _echo(text: object = "") -> None:
    """Print a line. Every line these commands print goes through here: a
    line may quote a cell of a table, a file's name, a record or a report,
    and none of them may send an escape sequence to the terminal."""
    click.echo(_safe(text))


def _confirm(question: str) -> None:
    if not click.confirm(_safe(question), default=False):
        raise click.ClickException("not signed")


@click.group("loop", help="Lab-in-the-loop projects: a question worked in cycles of design, "
                          "make, test and analyze, with written job memos for the bench work "
                          "and a named person's signature at each stage. "
                          "Guide: docs/lab_loop.md.")
def loop_group() -> None:
    pass


@loop_group.command("new", help="Start a loop in this project's code repository: "
                                "loops/<loop>/loop.md, an empty reference set, and cycle 1 "
                                "with its experiment folder. Needs the data root.")
@click.argument("name")
@click.option("--project", metavar="P", help="The project the loop belongs to; default: the "
                                             "project whose record lists this repository.")
@click.option("--kind", type=click.Choice(_lr.KINDS), default="hypothesis", show_default=True,
              help="hypothesis: test a question. selection: choose candidates to make and test.")
@click.option("--question", default="", help="The question, in one sentence.")
@click.option("--designated", "designated", multiple=True, metavar="@HANDLE",
              help="A member who may sign designs, memos, returns and decisions. Repeat for "
                   "more. Default: the project's lead.")
@click.option("--involvement", default="people_led", show_default=True,
              help="people_led: members interpret. shared: a statistical model named in the "
                   "design interprets and members review.")
@repo_option
def loop_new(name: str, project: str | None, kind: str, question: str,
             designated: tuple[str, ...], involvement: str, repo_path: str | None) -> None:
    try:
        loop = _ops.new_loop(repo_from(repo_path), name, project=project, kind=kind,
                             question=question, designated=list(designated),
                             involvement=involvement)
    except _lr.LoopError as exc:
        raise refusal(exc) from exc
    _echo(f"Made {loop.rel(loop.record.path)} for project {loop.project.name} "
               f"({loop.project.sensitivity}).")
    _echo(f"Made cycle 1: {loop.rel(loop.cycle_dir(1))} and "
               f"{loop.rel(loop.experiment_dir(1))}")
    _echo("Next:")
    _echo(f"  1. Fill in {loop.rel(loop.record.path)} (budget, stopping rule) and "
               f"{loop.rel(loop.dir / 'reference_set.csv')}.")
    _echo(f"  2. The lead ({loop.project.lead}) signs it in a terminal: "
               f"murmurent loop approve {name}")
    _echo(f"  3. murmurent loop design {name}")


@loop_group.command("design", help="Start the current cycle's design.md from the template, "
                                   "and print which agent to ask for what.")
@click.argument("name", required=False)
@repo_option
def loop_design(name: str | None, repo_path: str | None) -> None:
    try:
        loop = _loop(repo_path, name)
        path = _ops.new_design(loop)
    except _lr.LoopError as exc:
        raise refusal(exc) from exc
    _echo(f"Made {loop.rel(path)}: {len(_lr.required_sections(loop, loop.current_cycle))} "
               "sections, each of which must have content.")
    _echo(_ops.WHO_TO_ASK.format(loop=loop.name))


@loop_group.command("audited", help="Record the adversary's audit against the design as it "
                                    "stands: its verdict line, a copy of its report, and the "
                                    "fingerprint of the design that was audited. A design "
                                    "cannot be signed without one, and a change to the design "
                                    "afterwards calls for a new audit.")
@click.argument("name", required=False)
@click.option("--verdict", required=True, metavar="LINE",
              help="The first line of the adversary's reply, beginning Pass, Questions or Reject.")
@click.option("--report", required=True, type=click.Path(dir_okay=False),
              help="The adversary's report file. A copy is kept with the cycle.")
@repo_option
def loop_audited(name: str | None, verdict: str, report: str, repo_path: str | None) -> None:
    try:
        loop = _loop(repo_path, name)
        block = _ops.record_audit(loop, verdict, Path(report))
    except _lr.LoopError as exc:
        raise refusal(exc) from exc
    _echo(f"Recorded the audit of cycle {loop.current_cycle}'s design: {block['verdict']}.")
    _echo(f"  report kept as {block['report']}")
    if block["verdict"] == "Reject":
        _echo("  A rejected design cannot be signed. Revise it and have it audited again.")
    else:
        _echo(f"  A designated member signs it in a terminal: "
                   f"murmurent loop approve {loop.name} --design")


def _show_report(loop: _lr.Loop, audit: _lr.Audit) -> None:
    _echo(f"The audit's verdict: {audit.line}")
    path = loop.repo / audit.report
    if path.suffix.lower() in (".md", ".txt", ""):
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        for line in lines[:200]:
            _echo(f"  | {line}")
        if len(lines) > 200:
            _echo(f"  | ... {len(lines) - 200} more lines in {audit.report}")
    else:
        _echo(f"The report is in {audit.report}; read it before you sign.")


@loop_group.command("approve", help="Sign a record. With no option the project's lead signs "
                                    "the loop record; with --design a designated member signs "
                                    "the current cycle's design. Run it in a terminal: it "
                                    "shows what is being signed and asks, and refuses when "
                                    "nobody is there to answer.")
@click.argument("name", required=False)
@click.option("--design", "design", is_flag=True, help="Sign the current cycle's design.")
@click.option("--reason", default="", help="Needed to sign a design again after its first "
                                           "return: the amendment is recorded with this reason.")
@repo_option
def loop_approve(name: str | None, design: bool, reason: str, repo_path: str | None) -> None:
    try:
        _ops.require_terminal("murmurent loop approve")
        me = _ops.who_am_i()
        loop = _loop(repo_path, name)
        if design:
            _approve_design(loop, me, reason)
        else:
            fingerprint = _ops.loop_to_sign(loop, me)
            _echo(f"You ({me}) are signing the loop record {loop.rel(loop.record.path)}:")
            for key in _lr.LOOP_FIELDS:
                _echo(f"  {key}: {loop.meta.get(key)}")
            _echo(f"  fingerprint: {fingerprint[:16]}")
            _echo("A later change to any of these, to the record's text or to the "
                       "reference set undoes this signature and every one that rests on it.")
            _confirm("Sign the loop record?")
            _ops.approve_loop(loop, me)
            _echo(f"Signed. Next: murmurent loop design {loop.name}")
    except _lr.LoopError as exc:
        raise refusal(exc) from exc


def _approve_design(loop: _lr.Loop, me: str, reason: str) -> None:
    cycle = loop.current_cycle
    record, audit, after = _ops.design_to_sign(loop, cycle, me)
    click.echo(f"You ({me}) are signing the design of cycle {cycle}, {loop.rel(record.path)}.")
    if audit.verdict == "Questions":
        click.echo("The audit left questions. Read them before you sign:")
        _show_report(loop, audit)
    else:
        click.echo(f"The audit's verdict: {audit.line}")
    if after:
        click.echo(f"This cycle already has {after} return(s). Signing now is an amendment "
                   "made after data; it is recorded with your reason, and the analysis "
                   "must list it.")
    _confirm("Sign the design?")
    _ops.approve_design(loop, cycle, me, reason=reason)
    click.echo("Signed." if not after else "Signed, and recorded as an amendment after data.")


@loop_group.command("status", help="Where each loop stands: the cycle, the stage, what is "
                                   "signed and who it is waiting on. Worked out from the "
                                   "records and their signatures each time.")
@click.argument("name", required=False)
@repo_option
@click.option("--json", "as_json", is_flag=True)
def loop_status(name: str | None, repo_path: str | None, as_json: bool) -> None:
    repo = repo_from(repo_path)
    names = [name] if name else _lr.find_loops(repo)
    if not names:
        raise click.ClickException(f"there is no loop in {repo / _lr.LOOPS_DIR} "
                                   "(`murmurent loop new` makes one)")
    states = []
    for one in names:
        try:
            states.append(_status.loop_state(_lr.open_loop(repo, one)))
        except _lr.LoopError as exc:
            if name:
                raise refusal(exc) from exc
            states.append({"loop": one, "error": str(exc)})
    if as_json:
        _echo(json.dumps(states, indent=1, default=str))
        return
    for i, state in enumerate(states):
        if i:
            _echo("")
        if "error" in state:
            _echo(f"{state['loop']}: {state['error']}")
        else:
            _echo("\n".join(_status.format_state(state)))


@loop_group.command("check", help="Check every record of a loop against its rules: what is "
                                  "missing, what is not signed, and which signature a later "
                                  "change has undone. Exits 1 when something is not in order. "
                                  "Changes nothing.")
@click.argument("name", required=False)
@repo_option
@click.option("--json", "as_json", is_flag=True)
def loop_check(name: str | None, repo_path: str | None, as_json: bool) -> None:
    repo = repo_from(repo_path)
    names = [name] if name else _lr.find_loops(repo)
    if not names:
        raise click.ClickException(f"there is no loop in {repo / _lr.LOOPS_DIR}")
    findings: list[tuple[str, _lr.Finding]] = []
    for one in names:
        try:
            findings += [(one, f) for f in _lr.check_loop(_lr.open_loop(repo, one))]
        except _lr.LoopError as exc:
            findings.append((one, _lr.problem(f"{_lr.LOOPS_DIR}/{one}", str(exc))))
    problems = [f for _n, f in findings if f.level == "problem"]
    if as_json:
        _echo(json.dumps([{"loop": n, "level": f.level, "where": f.where,
                                "message": f.message} for n, f in findings], indent=1))
    else:
        for one in names:
            mine = [f for n, f in findings if n == one]
            bad = [f for f in mine if f.level == "problem"]
            _echo(f"{one}: " + ("every record is in order" if not bad else
                                     f"{len(bad)} problem{'s' if len(bad) != 1 else ''}"))
            for f in mine:
                _echo(f"  {f.level}: {f}")
    raise SystemExit(1 if problems else 0)
