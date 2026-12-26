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

from ..core import assay_format as _af
from ..core import loop_memo as _memo
from ..core import loop_ops as _ops
from ..core import loop_pack as _pack
from ..core import loop_records as _lr
from ..core import loop_return as _ret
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
@click.option("--memo", "memo_id", metavar="ID", help="Sign a job memo, such as C01-T1. A "
              "designated member signs; for work that leaves the project, the lead.")
@click.option("--reason", default="", help="Needed to sign a design again after its first "
                                           "return: the amendment is recorded with this reason.")
@repo_option
def loop_approve(name: str | None, design: bool, memo_id: str | None, reason: str,
                 repo_path: str | None) -> None:
    try:
        _ops.require_terminal("murmurent loop approve")
        me = _ops.who_am_i()
        if design and memo_id:
            raise _lr.LoopError("sign one record at a time: --design or --memo")
        if memo_id:
            _approve_memo(_memo.find_memo(repo_from(repo_path), memo_id, name), me)
            return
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
    _echo(f"You ({me}) are signing the design of cycle {cycle}, {loop.rel(record.path)}.")
    if audit.verdict == "Questions":
        _echo("The audit left questions. Read them before you sign:")
        _show_report(loop, audit)
    else:
        _echo(f"The audit's verdict: {audit.line}")
    if after:
        _echo(f"This cycle already has {after} return(s). Signing now is an amendment "
                   "made after data; it is recorded with your reason, and the analysis "
                   "must list it.")
    _confirm("Sign the design?")
    _ops.approve_design(loop, cycle, me, reason=reason)
    _echo("Signed." if not after else "Signed, and recorded as an amendment after data.")


def _approve_memo(memo: _memo.Memo, me: str) -> None:
    before = _memo.memo_to_sign(memo, me)
    loop = memo.loop
    _echo(f"You ({me}) are signing memo {memo.id}, {loop.rel(memo.record.path)}:")
    for key in ("stage", "assay", "destination", "assigned_to", "due", "protocol", "samples"):
        _echo(f"  {key}: {memo.meta.get(key)}")
    if memo.outside:
        _echo(f"  agreement: {memo.meta.get('agreement')}")
        if _memo.needs_counsel(memo):
            _echo(f"  counsel: {_memo.counsel_of(memo).get('verdict')}")
        _echo("This work leaves the project. Your signature records that the agreement "
                   "above exists; murmurent has not read it.")
    for change in _memo.proposals(memo) if before.state == _memo.PROPOSED else []:
        _echo(f"  proposed by {change.get('by')}: {change.get('change')} "
                   f"(reason: {change.get('reason')})")
    if before.state not in (_memo.DRAFT, _memo.APPROVED):
        _echo(f"The memo was {before.state}. Signing it again sets it back to approved: "
                   "it is sent and agreed again, because what was agreed was the earlier text.")
    _confirm(f"Sign memo {memo.id}?")
    _echo(_memo.approve_memo(memo, me))
    _echo(f"Signed. Next: murmurent loop memo send {memo.id}")


# ---- job memos -------------------------------------------------------------------------------

loop_option = click.option("--loop", "loop_name", metavar="LOOP",
                           help="The loop; needed only when two loops have a memo of this name.")


@loop_group.group("memo", help="Job memos: the written requests for bench work. new, list, "
                               "show, counsel, send, agree, propose, start, decline, accept.")
def memo_group() -> None:
    pass


def _find(repo_path: str | None, memo_id: str, loop_name: str | None) -> _memo.Memo:
    return _memo.find_memo(repo_from(repo_path), memo_id, loop_name)


@memo_group.command("new", help="Write a draft memo and its sample list for the current "
                                "cycle, which needs a signed design. Then fill in its lines "
                                "and its sample list, and have it signed. A repeat of bench "
                                "work is always a new memo: --repeat-of names the one repeated.")
@click.argument("name", required=False)
@click.option("--stage", type=click.Choice(["make", "test"]), help="make or test.")
@click.option("--assay", default="", help="The assay format the result returns in.")
@click.option("--assign", "assigned_to", default="", metavar="WHO",
              help="Who does the work: a member's handle, or the lab, core or remote "
                   "laboratory by name.")
@click.option("--to", "destination", type=click.Choice(_memo.DESTINATIONS), default="member",
              show_default=True, help="Where the work goes. lab, core and remote_lab leave "
                                      "the project and need an agreement on record.")
@click.option("--due", default="", metavar="YYYY-MM-DD")
@click.option("--protocol", default="", metavar="PATH",
              help="The protocol file, from the top of the repository.")
@click.option("--reagent", "reagents", multiple=True, help="A reagent by name; repeat for more.")
@click.option("--title", default="")
@click.option("--agreement", default="", help="For work leaving the project: the reference "
              "of the transfer, sharing or service agreement, or \"none needed\" and who said so.")
@click.option("--request-id", default="", help="For a core: the booking this memo points at.")
@click.option("--predictions", default="", help="In a shared loop: the file of the model's "
              "predictions for the batch, beside the memo.")
@click.option("--repeat-of", default="", metavar="ID", help="The memo this one repeats.")
@repo_option
def memo_new(name: str | None, stage: str | None, assay: str, assigned_to: str, destination: str,
             due: str, protocol: str, reagents: tuple[str, ...], title: str, agreement: str,
             request_id: str, predictions: str, repeat_of: str, repo_path: str | None) -> None:
    try:
        loop = _loop(repo_path, name)
        memo = _memo.new_memo(
            loop, stage=stage or "", assigned_to=assigned_to, due=due, assay=assay,
            destination=destination, protocol=protocol, reagents=list(reagents), title=title,
            agreement=agreement, request_id=request_id, predictions=predictions,
            repeat_of=repeat_of)
    except _lr.LoopError as exc:
        raise refusal(exc) from exc
    _echo(f"Made {loop.rel(memo.record.path)} and {loop.rel(memo.file('samples'))}.")
    for p in _memo.memo_problems(memo) + _memo.outside_problems(memo):
        _echo(f"  to do: {p}")
    signer = "the lead" if memo.outside else "a designated member"
    _echo(f"Then {signer} signs it in a terminal: "
               f"murmurent loop approve {loop.name} --memo {memo.id}")


@memo_group.command("list", help="The memos of the current cycle (or of --cycle) and the "
                                 "state of each.")
@click.argument("name", required=False)
@click.option("--cycle", type=int, default=None)
@repo_option
@click.option("--json", "as_json", is_flag=True)
def memo_list(name: str | None, cycle: int | None, repo_path: str | None, as_json: bool) -> None:
    try:
        loop = _loop(repo_path, name)
    except _lr.LoopError as exc:
        raise refusal(exc) from exc
    rows = _status.memo_states(loop, cycle or loop.current_cycle)
    if as_json:
        _echo(json.dumps(rows, indent=1, default=str))
        return
    if not rows:
        _echo("No memos in this cycle.")
    for m in rows:
        _echo(f"{m['memo']:<8} {m['state']:<28} {m.get('assigned_to', ''):<14} "
                   f"due {m.get('due', '')}"
                   + (f"  waiting on {m['waiting_on']}" if m["waiting_on"] else ""))


@memo_group.command("show", help="One memo: what it asks, its state, its signature, its "
                                 "history, and the first line of the table to send back.")
@click.argument("memo_id")
@loop_option
@repo_option
def memo_show(memo_id: str, loop_name: str | None, repo_path: str | None) -> None:
    try:
        memo = _find(repo_path, memo_id, loop_name)
    except _lr.LoopError as exc:
        raise refusal(exc) from exc
    loop, state = memo.loop, _memo.memo_state(memo)
    _echo(f"{memo.id} of {loop.name}: {state.label}")
    for key in ("stage", "assay", "destination", "assigned_to", "due", "reagents", "protocol",
                "samples", "predictions", "agreement", "request_id", "repeat_of"):
        if memo.meta.get(key) not in (None, "", []):
            _echo(f"  {key}: {memo.meta.get(key)}")
    if _memo.counsel_of(memo):
        _echo(f"  counsel: {_memo.counsel_of(memo).get('verdict')}")
    _echo("  signature: " + (f"{state.signed.by} on {state.signed.date}"
                                  if state.signed.valid else state.signed.why))
    samples = memo.file("samples")
    if samples is not None and samples.is_file():
        _echo(f"  sample list fingerprint: {_lr.sha_file(samples)[:16]}")
    booking = _status.core_booking(memo)
    if booking:
        _echo(f"  {booking}")
    for text in state.notes:
        _echo(f"  note: {text}")
    if state.waiting_on:
        _echo(f"  waiting on: {state.waiting_on}")
    for h in memo.history:
        extra = "; ".join(f"{k}: {v}" for k, v in h.items()
                          if k in ("change", "reason", "on_behalf_of", "note"))
        _echo(f"  {h.get('date')}  {h.get('by')} -> {h.get('to')}"
                   f"{'' if h.get('at_terminal') else '  (not at a terminal)'}"
                   + (f"  [{extra}]" if extra else ""))
    _echo("")
    _echo(memo.record.body.strip())
    if memo.assay:
        try:
            fmt = _memo.format_of(memo)
            _echo(f"\nThe result returns as a CSV table in the format {fmt.format.ref} "
                       f"(`murmurent assay show {memo.assay}`). Its first line:")
            _echo(",".join(fmt.format.header))
        except Exception as exc:  # noqa: BLE001 - shown, not fatal, in a read-only command
            _echo(f"\nThe assay format cannot be used: {exc}")


@memo_group.command("counsel", help="Record the lawyer's verdict on what a memo sends out of "
                                    "the project, with the fingerprint of the sample list it "
                                    "covered. Needed for every make memo that leaves the "
                                    "project, and for any memo of a restricted or protected "
                                    "project that does.")
@click.argument("memo_id")
@click.option("--verdict", required=True, metavar="LINE",
              help="The first line of the lawyer's reply.")
@loop_option
@repo_option
def memo_counsel(memo_id: str, verdict: str, loop_name: str | None, repo_path: str | None) -> None:
    try:
        memo = _find(repo_path, memo_id, loop_name)
        block = _memo.record_counsel(memo, verdict, _ops.who_am_i())
    except _lr.LoopError as exc:
        raise refusal(exc) from exc
    _echo(f"Recorded for {memo.id}: {block['verdict']}")
    _echo("A change to the sample list after this calls for a new verdict.")


def _act(memo_id: str, loop_name: str | None, repo_path: str | None, act) -> None:
    try:
        memo = _find(repo_path, memo_id, loop_name)
        _echo(act(memo, _ops.who_am_i()))
    except _lr.LoopError as exc:
        raise refusal(exc) from exc


@memo_group.command("send", help="Send a signed memo: approved to sent. The memo's reagents "
                                 "are compared with the lab's stock, by name. Work that "
                                 "leaves the project needs its agreement and counsel lines "
                                 "and the lead's signature first.")
@click.argument("memo_id")
@loop_option
@repo_option
def memo_send(memo_id: str, loop_name: str | None, repo_path: str | None) -> None:
    def act(memo: _memo.Memo, me: str) -> str:
        line, stock = _memo.send(memo, me)
        if not stock["compared"]:
            _echo(f"Stock: not compared ({stock['why']}).")
        else:
            _echo("Stock: " + ("every reagent is in stock" if not stock["gaps"]
                                    else "not in stock: " + ", ".join(stock["gaps"]))
                       + (f"; expiring soon: {', '.join(stock['expiring'])}"
                          if stock["expiring"] else ""))
        _echo(f"Sent {memo.id} to {memo.assignee}. They answer with "
                   f"`murmurent loop memo agree {memo.id}` or `... memo propose {memo.id}`.")
        return line
    _act(memo_id, loop_name, repo_path, act)


@memo_group.command("agree", help="The person the memo is for agrees to do it as written: "
                                  "sent to agreed.")
@click.argument("memo_id")
@loop_option
@repo_option
def memo_agree(memo_id: str, loop_name: str | None, repo_path: str | None) -> None:
    _act(memo_id, loop_name, repo_path, _memo.agree)


@memo_group.command("propose", help="The person the memo is for proposes a change to the "
                                    "protocol, with the reason. A designated member answers "
                                    "by changing the memo and signing it again, or by "
                                    "declining.")
@click.argument("memo_id")
@click.option("--change", required=True, help="What should be different.")
@click.option("--reason", required=True, help="Why.")
@loop_option
@repo_option
def memo_propose(memo_id: str, change: str, reason: str, loop_name: str | None,
                 repo_path: str | None) -> None:
    _act(memo_id, loop_name, repo_path, lambda memo, me: _memo.propose(memo, me, change, reason))


@memo_group.command("start", help="The person the memo is for starts the work: agreed to "
                                  "in progress.")
@click.argument("memo_id")
@loop_option
@repo_option
def memo_start(memo_id: str, loop_name: str | None, repo_path: str | None) -> None:
    _act(memo_id, loop_name, repo_path, _memo.start)


@memo_group.command("decline", help="Decline a memo that is still open, with a reason. The "
                                    "person it is for, or a designated member.")
@click.argument("memo_id")
@click.option("--reason", required=True)
@loop_option
@repo_option
def memo_decline(memo_id: str, reason: str, loop_name: str | None, repo_path: str | None) -> None:
    _act(memo_id, loop_name, repo_path, lambda memo, me: _memo.decline(memo, me, reason))


@memo_group.command("accept", help="Sign a memo's return, in a terminal. With no option: "
                                   "accepted, for a table that is OK or OK WITH FLAGS. For a "
                                   "FAILED RUN, --close-failed keeps it out of the primary "
                                   "analysis, and --admit-despite-failure lets it in as a "
                                   "recorded deviation, signed by a second designated member "
                                   "with a written reason.")
@click.argument("memo_id")
@click.option("--close-failed", "close_failed", is_flag=True)
@click.option("--admit-despite-failure", "admit", is_flag=True)
@click.option("--reason", default="")
@loop_option
@repo_option
def memo_accept(memo_id: str, close_failed: bool, admit: bool, reason: str,
                loop_name: str | None, repo_path: str | None) -> None:
    try:
        _ops.require_terminal("murmurent loop memo accept")
        me = _ops.who_am_i()
        if close_failed and admit:
            raise _lr.LoopError("choose one: --close-failed or --admit-despite-failure")
        outcome = _memo.CLOSED_FAILED if close_failed else _memo.ADMITTED if admit \
            else _memo.ACCEPTED
        memo = _find(repo_path, memo_id, loop_name)
        ret = _ret.to_accept(memo, me, outcome, reason)
        _echo(f"You ({me}) are signing return {ret.k} of memo {memo.id} as: {outcome}")
        _echo(f"  verdict: {ret.verdict}")
        _echo(f"  returned by: {ret.returned_by} on {ret.meta.get('date')}"
                   + (f", for {ret.meta.get('on_behalf_of')}" if ret.meta.get("on_behalf_of")
                      else ""))
        _echo(f"  counts: {json.dumps(ret.meta.get('counts'))}")
        _echo(f"  its files under the data root: {_ret.manifest_state(ret)}")
        if reason:
            _echo(f"  reason: {reason}")
        if outcome == _memo.ADMITTED:
            _echo("A failed run admitted to the analysis is a recorded deviation: the "
                       "primary analysis is reported with and without it.")
        _confirm(f"Sign return {ret.k} of {memo.id} as {outcome}?")
        _fresh, slack = _ret.accept(memo, me, outcome, reason)
    except _lr.LoopError as exc:
        raise refusal(exc) from exc
    _echo(f"Signed: {memo.id} is {outcome}.")
    if outcome == _memo.CLOSED_FAILED:
        _echo(f"A row was added to {_ret.BREAKS_FILE}; fill in what changed.")
    _echo(slack)


@loop_group.command("return", help="File what came back for a memo: the table (a CSV in the "
                                   "memo's assay format), the original files, and the "
                                   "researcher's report. Run it where the data root is. The "
                                   "originals go under immutable/, the table and a manifest "
                                   "under append_only/, and nothing already filed is ever "
                                   "replaced. The table is checked and given a verdict; the "
                                   "exit code is 0 for OK and OK WITH FLAGS, 3 for FAILED RUN "
                                   "and 1 for NOT ACCEPTED, and the files are filed whatever "
                                   "the verdict.")
@click.argument("memo_id")
@click.argument("table", required=False, type=click.Path(dir_okay=False))
@click.option("--original", "originals", multiple=True, type=click.Path(),
              help="An original file, or a folder of them (sub-folders kept). Repeat for more.")
@click.option("--report", type=click.Path(dir_okay=False),
              help="The researcher's report: a text file with the two headings "
                   "\"Deviations and observations\" and \"Reading\".")
@click.option("--supersedes", type=int, default=None, metavar="K",
              help="This return is a corrected file that replaces return K.")
@click.option("--reason", default="", help="With --supersedes: why.")
@loop_option
@repo_option
def loop_return(memo_id: str, table: str | None, originals: tuple[str, ...], report: str | None,
                supersedes: int | None, reason: str, loop_name: str | None,
                repo_path: str | None) -> None:
    from .assay_cmd import print_check
    try:
        memo = _find(repo_path, memo_id, loop_name)
        done = _ret.file_return(
            memo, Path(table) if table else None, by=_ops.who_am_i(),
            originals=[Path(o) for o in originals], report=Path(report) if report else None,
            supersedes=supersedes, reason=reason)
    except _af.FormatError as exc:
        raise refusal(exc) from exc
    except _lr.LoopError as exc:
        raise refusal(exc) from exc
    loop = memo.loop
    _echo(f"Return {done.k} of memo {memo.id} is filed, on {_ret.socket.gethostname()}. "
               "Paths are from the data root.")
    _echo(f"  originals: {done.immutable_rel}/")
    _echo(f"  table, report and manifest: {done.append_rel}/")
    _echo(f"  record: {loop.rel(done.record)}")
    if done.check is not None:
        print_check(done.check, show_values=not loop.project.protected)
    else:
        _echo(f"{_ret.NO_TABLE}: memo {memo.id} names no assay format, so there was no "
                   "table to check")
    for text in done.notes:
        _echo(_af.printable(f"  note: {text}"))
    _echo({
        _ret.NOT_ACCEPTED: f"The table was not accepted, so memo {memo.id} stays in progress. "
                           "Correct the table and return it again; the files above are kept.",
        _ret.FAILED_RUN: "The run failed the format's rules. A designated member closes it as "
                         f"failed or admits it: `murmurent loop memo accept {memo.id} "
                         "--close-failed` or `--admit-despite-failure --reason ...`.",
    }.get(done.verdict, f"A designated member accepts it in a terminal: "
                        f"`murmurent loop memo accept {memo.id}`."))
    _echo(done.slack)
    code = _af.EXIT_CODES.get(done.verdict, 0)
    if code:
        raise SystemExit(code)


@loop_group.command("analyze", help="Build the next context pack of the current cycle: one "
                                    "numbered folder under append_only/, never overwritten, "
                                    "with the question, the signed design, every memo and "
                                    "return of the cycle with its final state, each admitted "
                                    "table and the first part of each researcher's report. "
                                    "Every recorded fingerprint is checked first. It then "
                                    "prints where the pack is and what the design says to do "
                                    "with it. It starts no agent and no model. "
                                    "--with-reading builds a second pack that adds the "
                                    "researchers' reading, once the primary analysis is "
                                    "written.")
@click.argument("name", required=False)
@click.option("--with-reading", "with_reading", is_flag=True)
@repo_option
def loop_analyze(name: str | None, with_reading: bool, repo_path: str | None) -> None:
    try:
        loop = _loop(repo_path, name)
        pack = _pack.build_pack(loop, by=_ops.who_am_i(), with_reading=with_reading)
    except _lr.LoopError as exc:
        raise refusal(exc) from exc
    _echo(f"Context pack {pack.k} is built: {pack.rel}/ under the data root "
               f"({pack.files} files; pack.json lists each with its fingerprint).")
    for text in pack.notes:
        _echo(f"  note: {text}")
    analysis = loop.rel(loop.cycle_dir(loop.current_cycle) / _lr.ANALYSIS_FILE)
    if with_reading:
        _echo("It adds each researcher's reading of the result, under reports/. Now add "
                   f"the section \"{_pack.COMPARISON}\" to {analysis}.")
    else:
        _echo("It leaves out each researcher's reading of the result, so that the primary "
                   "analysis is written without sight of it.")
        _echo(f"Write the analysis in {analysis}. What the signed design says to do:")
        for title, text in pack.design_says.items():
            _echo(f"\n  {title}:")
            for line in (text or "(the design has no such section)").splitlines():
                _echo(f"    {line}")
        _echo(f"\nThen: murmurent loop analyze {loop.name} --with-reading")
    _echo("murmurent started no agent and no model.")


@loop_group.command("decide", help="End the current cycle, in a terminal: --next goes on to "
                                   "the next cycle, --repeat repeats this one as the next, "
                                   "--stop ends the loop. Writes and signs decision.md, writes "
                                   "a pointer under decisions/, sets the notebook's status, "
                                   "and opens the next cycle. A repeat beyond max_repeats, or "
                                   "after a cycle with no failed run, is recorded as a "
                                   "deviation.")
@click.argument("name", required=False)
@click.option("--next", "go_next", is_flag=True)
@click.option("--repeat", "repeat", is_flag=True)
@click.option("--stop", "stop", is_flag=True)
@click.option("--reason", default="", help="What the analysis showed and why this follows "
                                           "from the design's decision rule.")
@click.option("--outcome", type=click.Choice(_pack.OUTCOMES), default="complete",
              show_default=True, help="What the cycle is recorded as in its notebook.")
@repo_option
def loop_decide(name: str | None, go_next: bool, repeat: bool, stop: bool, reason: str,
                outcome: str, repo_path: str | None) -> None:
    try:
        _ops.require_terminal("murmurent loop decide")
        me = _ops.who_am_i()
        chosen = [c for c, on in (("next", go_next), ("repeat", repeat), ("stop", stop)) if on]
        if len(chosen) != 1:
            raise _lr.LoopError("choose one of --next, --repeat or --stop")
        loop = _loop(repo_path, name)
        waiting = _pack.half_done(loop)
        if waiting is not None:
            # Signed earlier, and the next cycle was never opened: finish it.
            done = _pack.finish_decision(loop, me, chosen[0])
            _echo(f"Decision {done.decision_id} for cycle {loop.current_cycle - 1} was "
                       "already signed; nothing is signed again.")
            for text in done.notes:
                _echo(f"  note: {text}")
            _echo(f"Cycle {done.next_cycle} is open.")
            return
        plan = _pack.to_decide(loop, me, chosen[0], reason, outcome)
        _echo(f"You ({me}) are ending cycle {plan.cycle} of {loop.name}: {plan.choice}, "
                   f"recorded as {plan.outcome}.")
        _echo(f"  reason: {plan.reason}")
        for line in plan.memos:
            _echo(f"  memo {line}")
        for item in plan.evidence:
            _echo(f"  evidence: {item['file']}")
        for text in plan.deviations:
            _echo(f"  DEVIATION, recorded with the decision: {text}")
        _confirm(f"Sign the decision for cycle {plan.cycle}?")
        done = _pack.decide_cycle(loop, me, chosen[0], reason, outcome)
    except _lr.LoopError as exc:
        raise refusal(exc) from exc
    _echo(f"Signed: decision {done.decision_id}, {loop.rel(done.record)} "
               f"(pointer: {loop.rel(done.pointer)}).")
    for text in done.notes:
        _echo(f"  note: {text}")
    if done.next_cycle:
        _echo(f"Cycle {done.next_cycle} is open. Next: "
                   + (f"its design starts from this cycle's; revise, audit and sign it"
                      if chosen[0] == "repeat" else f"murmurent loop design {loop.name}"))
    else:
        _echo("The loop is stopped.")
    _echo(done.slack)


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
