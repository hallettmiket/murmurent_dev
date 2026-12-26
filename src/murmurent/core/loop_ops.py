"""
Purpose: The acts that start a lab-in-the-loop project and sign its first
         records: make a loop, open a cycle, start a design from the
         template, record the adversary's audit of it, and sign the loop
         record (the project's lead) and the design (a designated member).
         Also the helpers every later act uses: who is at the keyboard,
         whether a person is at a terminal, a history line, a stamp.
Author: Timothy Wu (with Claude Code)
Date: 2026-12-25
Input: A :class:`~murmurent.core.loop_records.Loop`, or a repository and a
       name for a new one.
Output: Files under ``loops/<loop>/`` in the repository, and for each cycle
        an experiment folder (``exp/<n>_<loop>_c<nn>/``) with its folders
        under the data root. Every refusal is a
        :class:`~murmurent.core.loop_records.LoopError` with a plain sentence.

Nothing here starts an agent. Signing is a person's act: the commands that
sign refuse when nobody is at the terminal, and the approval guard hook
refuses a session that runs them. Plan: ``docs/lab_loop_plan.md``.
"""

from __future__ import annotations

import contextlib
import copy
import datetime as _dt
import json
import os
import re
import socket
import sys
import time
from pathlib import Path
from typing import Any, Callable, Iterator

from . import loop_records as _lr
from .loop_records import Loop, LoopError

STAMP_KEYS = ("approved_by", "approved", "approved_hash")
_MISSING = object()
EMPTY_STAMP = "approved_by: ''\napproved: ''\napproved_hash: ''\n"


# --------------------------------------------------------------------------
# Who, where, when
# --------------------------------------------------------------------------

def who_am_i() -> str:
    """The handle of the person using this computer, as ``@name``."""
    from .project_unit import local_handle
    handle = local_handle()
    if not handle:
        raise LoopError("murmurent does not know who you are on this computer "
                        "(set MURMURENT_USER or ~/.murmurent/user)")
    return _lr.at(handle)


def at_terminal() -> bool:
    """True when a person is at a terminal, as ``murmurent lookout approve`` asks."""
    return bool(sys.stdin.isatty())


def require_terminal(act: str) -> None:
    if not at_terminal():
        raise LoopError(f"{act} is a person's signature; run it in a terminal. It refuses "
                        "when nobody is there to answer the question it asks.")


def today() -> str:
    return _dt.date.today().isoformat()


def history_line(by: str, to: str, **more: Any) -> dict[str, Any]:
    """One line of a record's history: who said what, when, and whether a
    person was at a terminal."""
    line: dict[str, Any] = {"date": today(), "by": _lr.at(by), "to": to,
                            "at_terminal": at_terminal()}
    line.update({k: v for k, v in more.items() if v not in (None, "", [], {})})
    return line


_TOP_KEY = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*):")


def _render(key: str, value: Any) -> list[str]:
    """One top-level setting as YAML lines. A list of entries is written one
    entry to a line; JSON is YAML, so nothing needs quoting by hand."""
    def one(v: Any) -> str:
        return json.dumps(v, ensure_ascii=False, default=str)
    if isinstance(value, list) and value and all(isinstance(v, dict) for v in value):
        return [f"{key}:", *(f"  - {one(v)}" for v in value)]
    return [f"{key}: {one(value)}"]


def rewrite(path: Path, change: Callable[[dict], None]) -> None:
    """Change settings in a record's front matter and write it back. Only the
    settings that changed are rewritten: every other line, comments included,
    stays as the person wrote it. A signature covers the fields as parsed, so
    this never breaks one that does not cover the changed setting."""
    with locked(Path(path)):
        _rewrite(Path(path), change)


def _rewrite(path: Path, change: Callable[[dict], None]) -> None:
    record = _lr.read_record(path)
    if record.error:
        raise LoopError(f"{path}: {record.error}")
    before = copy.deepcopy(record.meta)
    change(record.meta)
    changed = [k for k, v in record.meta.items() if before.get(k, _MISSING) != v]
    if not changed:
        return
    text = Path(path).read_text(encoding="utf-8-sig")
    lines = text.split("\n")
    end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    head = lines[1:end]
    for key in changed:
        start = next((i for i, line in enumerate(head)
                      if (m := _TOP_KEY.match(line)) and m.group(1) == key), None)
        if start is not None:
            stop = start + 1
            while stop < len(head) and head[stop][:1] in (" ", "\t", "-"):
                stop += 1
            head[start:stop] = _render(key, record.meta[key])
        else:
            head += _render(key, record.meta[key])
    # Written whole under another name and then given the record's name, so
    # that a record is never left half written.
    working = path.with_name(f".{path.name}.writing-{os.getpid()}")
    try:
        working.write_text("\n".join([lines[0], *head, *lines[end:]]), encoding="utf-8")
        os.replace(working, path)
    finally:
        working.unlink(missing_ok=True)


#: How long one command waits for another that is changing the same record.
LOCK_WAIT_SECONDS = 30.0


@contextlib.contextmanager
def locked(path: Path, what: str = "") -> Iterator[None]:
    """Hold ``path`` for one command at a time. The lock is a file created
    beside it, which only one process can create; it names the computer and
    the process, so a lock left by a command that died is taken over. Two
    commands that change one record at the same moment therefore run one
    after the other, and neither loses the other's line. The lock is within
    one copy of the repository: two computers do not see each other's."""
    lock = path.with_name(f".{path.name}{'.' + what if what else ''}.lock")
    me = f"{socket.gethostname()} {os.getpid()}"
    waited = 0.0
    while True:
        try:
            lock.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(me + "\n")
            break
        except FileExistsError:
            try:
                host, pid = lock.read_text(encoding="utf-8").split()
                gone = host == socket.gethostname() and not _alive(int(pid))
            except (OSError, ValueError):
                gone = False            # being written this moment, or not ours to read
            if gone:
                with contextlib.suppress(OSError):
                    lock.unlink()
                continue
            if waited >= LOCK_WAIT_SECONDS:
                raise LoopError(
                    f"another command has been changing {path.name} for more than "
                    f"{int(LOCK_WAIT_SECONDS)} seconds (it holds {lock}). If none is running, "
                    "a person deletes that file and runs this again.") from None
            time.sleep(0.05)
            waited += 0.05
    try:
        yield
    finally:
        with contextlib.suppress(OSError):
            lock.unlink()


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def add_history(path: Path, line: dict[str, Any]) -> None:
    def change(meta: dict) -> None:
        log = meta.get("history")
        meta["history"] = [*(log if isinstance(log, list) else []), line]
    rewrite(path, change)


def stamp(path: Path, handle: str, fingerprint: str) -> None:
    """Write the three stamp lines, as every approval in murmurent does."""
    from .watch import stamp_approval
    stamp_approval(path, handle, fingerprint)


def write_new(path: Path, text: str) -> None:
    """Write a new record. An existing file is never replaced."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("x", encoding="utf-8") as handle:
            handle.write(text)
    except FileExistsError:
        raise LoopError(f"{path} already exists; it is not replaced") from None


# --------------------------------------------------------------------------
# A new loop and its cycles
# --------------------------------------------------------------------------

LOOP_TEMPLATE = """\
---
loop: {loop}
project: {project}
kind: {kind}                  # hypothesis, or selection (choosing candidates to make and test)
question: {question}
designated_members: [{designated}]
involvement: {involvement}        # people_led, or shared (a statistical model named in the design interprets)
self_accept: false            # true only when one researcher does the bench work and accepts it
max_cycles: 3
max_repeats: 1                # repeats of a cycle in a row before one is a recorded deviation
budget: ''
stopping_rule: ''
reference_set: reference_set.csv
approved_by: ''
approved: ''
approved_hash: ''
---

# {loop}

<!-- Say here, in a paragraph, what the loop is for and what would count as
an answer. The project's lead signs this record with
`murmurent loop approve {loop}`; a change to any line above, to this text or
to the reference set undoes that signature and every one that rests on it. -->
"""

REFERENCE_SET_TEMPLATE = "sample_id,what_it_is\n"

ANALYSIS_TEMPLATE = """\
---
loop: {loop}
cycle: {cycle}
exclusions: ''      # the file of excluded rows (row, rule, who) under append_only/, from the data root; or none
packs: []
---

# Analysis of cycle {cycle}

<!-- Written after `murmurent loop analyze {loop}` has built the context pack.
Every section below must have content; "None, because ..." is content. -->

## Counts

<!-- A table: requested, returned, excluded, with the reason for each exclusion. -->

## Deviations from the design

<!-- Each deviation and observation in the researchers' reports, answered.
Each amendment of the design made after data. Each repeat beyond the limit. -->

## Primary analysis

### With flagged rows kept

### Under the exclusion rules
"""

_DESIGN_HELP = {
    "goal": "The hypothesis, or what is being selected and for what, and the papers and "
            "data behind it.",
    "changes": "What is different from the last cycle's design, and why.",
    "sampling": "What is measured, how many, why that number, and the unit of analysis "
                "(a well is not an independent sample).",
    "measurement": "The assays, the format each returns in, and the primary measurement.",
    "controls": "The controls on every plate, and the reference set run in every test memo.",
    "layout": "How samples are placed across plates and runs, so that batch is not "
              "confounded with what is being compared.",
    "blinding": "Coded identifiers and who holds the key, or why not. The quality criteria, "
                "stated before the run.",
    "exclusions": "What removes a row or a run, decided now.",
    "analysis": "The tests. How many primary tests, the family they belong to and the "
                "correction (also in `comparisons` above). Any model that will take the "
                "results, its script and version.",
    "decision_rule": "Three outcomes (supports, contradicts, inconclusive) and what each "
                     "looks like. How repeated looks at the data are accounted for.",
    "confirmation": "Effect sizes are reported only from an independent re-test of what "
                    "was selected. Say how that re-test is done.",
    "requested": "The memos this design will produce: what is made, what is measured, by whom.",
    "baseline": "The random or fixed-baseline arm of this cycle. The model is judged on "
                "this arm alone.",
    "training": "The data the model is trained on, per cycle, failures included.",
}


def design_template(loop: Loop, cycle: int) -> str:
    parts = [
        "---", f"loop: {loop.name}", f"cycle: {cycle}",
        "assays: []                    # the assay formats the results return in",
        "primary_measurement: ''",
        "comparisons: {primary_tests: 0, family: '', correction: ''}",
        EMPTY_STAMP.rstrip("\n"), "---", "",
        f"# Design of cycle {cycle}", "",
        "<!-- Every section must have content. \"None, because ...\" is content; an",
        "empty section is not. Text inside comments like this one does not count. -->", "",
    ]
    for i, (key, title) in enumerate(_lr.required_sections(loop, cycle), start=1):
        parts += [f"## {i}. {title}", "", f"<!-- {_DESIGN_HELP[key]} -->", ""]
    return "\n".join(parts)


WHO_TO_ASK = """\
Who to ask for what, in your own session (murmurent starts no agent):
  bookworm    the papers and data behind the hypothesis, each citation checked
  blacksmith  the sampling, the measurement, the model and the decision rule;
              the number of samples and why
  adversary   an audit of the finished design, before anyone signs it. Then
              record it: murmurent loop audited {loop} --verdict "<its first line>" --report <its report>
  lawyer      when something is made, or the project is restricted
  conscience  when the samples come from people"""


def _claimed_experiment_dirs(loop: Loop, cycle: int) -> list[Path]:
    """Everything under ``exp/`` whose name claims to be the cycle's folder."""
    exp = loop.repo / "exp"
    return sorted(p for p in (exp.iterdir() if exp.is_dir() else [])
                  if re.fullmatch(rf"\d+_{re.escape(loop.name)}_c{int(cycle):02d}", p.name))


def can_open_cycle(loop: Loop, cycle: int, *, adopt: bool = False) -> None:
    """Refuse, before anything is written or signed, when ``cycle`` could not
    be opened: its folder or its experiment folder is already there, or the
    data root is not set or cannot be written to. With ``adopt`` an
    experiment folder a half-finished attempt left (one folder, holding its
    notebook) is not a refusal."""
    from . import experiment_folder as _exp
    root = _lr.data_root_set(loop.env)
    _lr.residency(loop, root)
    cycle_dir = loop.cycle_dir(cycle)
    if cycle_dir.exists():
        raise LoopError(f"cycle {cycle} of {loop.name} cannot be opened: {loop.rel(cycle_dir)} "
                        "already exists")
    claimed = _claimed_experiment_dirs(loop, cycle)
    adoptable = adopt and len(claimed) == 1 and (claimed[0] / "notebook.md").is_file()
    if claimed and not adoptable:
        raise LoopError(
            f"cycle {cycle} of {loop.name} cannot be opened: "
            f"{', '.join(loop.rel(p) for p in claimed)} already exists, and murmurent did not "
            "make it for this cycle. Move it away or rename it first; nothing was written or "
            "signed")
    name = claimed[0].name if adoptable else \
        f"{_exp.next_experiment_index(loop.repo)}_{loop.name}_c{cycle:02d}"
    for tree in ("immutable", "append_only"):
        there = root / tree / loop.project.name / name
        if there.exists() and not there.is_dir():
            raise LoopError(f"cycle {cycle} of {loop.name} cannot be opened: {tree}/"
                            f"{loop.project.name}/{name} under the data root is not a folder")
        nearest = there
        while not nearest.exists() and nearest != nearest.parent:
            nearest = nearest.parent
        if not nearest.is_dir() or not os.access(nearest, os.W_OK | os.X_OK):
            raise LoopError(f"cycle {cycle} of {loop.name} cannot be opened: its folder under "
                            f"{tree}/ in the data root cannot be made on this computer "
                            "(the folder above it is missing or not writable)")


def open_cycle(loop: Loop, cycle: int, *, by: str, adopt: bool = False) -> Path:
    """Make ``cycle_NN/`` with an empty analysis record, and the cycle's
    experiment folder. The cycle's data always go under ``append_only``,
    whatever the repository's default output tier. ``adopt`` finishes an
    attempt that made the experiment folder and stopped."""
    from . import experiment_folder as _exp
    can_open_cycle(loop, cycle, adopt=adopt)
    cycle_dir = loop.cycle_dir(cycle)
    claimed = _claimed_experiment_dirs(loop, cycle)
    if claimed:
        exp_dir = claimed[0]
        try:
            from . import lab_vm
            lab_vm.ensure_experiment_dirs(loop.project.name, exp_dir.name, loop.env)
        except OSError as exc:
            raise LoopError(f"the cycle's folders under the data root could not be made "
                            f"({_lr.error_kind(exc)})") from exc
    else:
        try:
            exp_dir = _exp.create_experiment(
                loop.repo, loop.project.name, f"{loop.name}_c{cycle:02d}",
                performer=[_lr.at(by)], tier="append_only", env=loop.env).exp_dir
        except OSError as exc:
            raise LoopError("the cycle's experiment folder could not be made "
                            f"({_lr.error_kind(exc)})") from exc
        except _exp.ExperimentError as exc:
            raise LoopError(f"the cycle's experiment folder could not be made ({exc})") from exc
    write_new(cycle_dir / _lr.ANALYSIS_FILE,
              ANALYSIS_TEMPLATE.format(loop=loop.name, cycle=cycle))
    return exp_dir


def new_loop(repo: Path, name: str, *, project: str | None = None, kind: str = "hypothesis",
             question: str = "", designated: list[str] | None = None,
             involvement: str = "people_led", env: dict | None = None) -> Loop:
    """Make ``loops/<name>/`` with ``loop.md``, an empty reference set, and
    cycle 1."""
    repo = Path(repo)
    if not _lr.NAME_RE.match(name or ""):
        raise LoopError("a loop's name is lower case letters, digits and underscores, "
                        "starting with a letter")
    # The name becomes a folder, a line of every record and part of file names.
    _lr.refuse_identifiers(name, "the loop's name")
    if involvement in _lr.INVOLVEMENT_NOT_BUILT:
        raise LoopError(
            f"`{involvement}` is not built, and a loop may not claim it yet: a model that "
            "starts bench work is a controller, and murmurent has none. It needs a decision "
            f"by a person and its own design (see \"How much is left to people\" in "
            f"{_lr.PLAN}). Use people_led or shared.")
    if involvement not in _lr.INVOLVEMENT:
        raise LoopError(f"involvement must be one of {', '.join(_lr.INVOLVEMENT)}")
    if kind not in _lr.KINDS:
        raise LoopError(f"kind must be one of {', '.join(_lr.KINDS)}")
    if not project:
        from . import cert_projects as _cp
        from .repo import repo_name
        owner = _cp.owning_project(repo_name(repo), env=env)
        if owner is None:
            raise LoopError(f"no project's record lists the repository '{repo_name(repo)}'. "
                            "Name the project with --project, or add the repository to it.")
        project = owner.name
    info = _lr.read_project(project, env)
    me = who_am_i()
    _lr.refuse_identifiers(question, "the question")
    members = [_lr.at(h) for h in (designated or [info.lead])]
    for h in members:
        if not info.is_member(h):
            raise LoopError(f"{h} is not a member of project '{info.name}' "
                            f"(its record lists {', '.join(info.members)})")
    # Everything that can refuse is asked before the loop's record is written.
    _lr.residency(info, _lr.data_root_set(env))
    loop_dir = repo / _lr.LOOPS_DIR / name
    if loop_dir.exists():
        raise LoopError(f"{loop_dir} already exists")
    text = LOOP_TEMPLATE.format(
        loop=name, project=info.name, kind=kind, involvement=involvement,
        question=json.dumps(question or "", ensure_ascii=False),
        designated=", ".join(f"'{h}'" for h in members))
    write_new(loop_dir / _lr.LOOP_FILE, text)
    write_new(loop_dir / "reference_set.csv", REFERENCE_SET_TEMPLATE)
    loop = _lr.open_loop(repo, name, env)
    open_cycle(loop, 1, by=me)
    return loop


def new_design(loop: Loop, cycle: int | None = None) -> Path:
    """Start the cycle's ``design.md`` from the template."""
    cycle = cycle or loop.current_cycle
    if cycle not in loop.cycles():
        raise LoopError(f"{loop.name} has no cycle {cycle}")
    path = loop.cycle_dir(cycle) / _lr.DESIGN_FILE
    write_new(path, design_template(loop, cycle))
    return path


# --------------------------------------------------------------------------
# The audit
# --------------------------------------------------------------------------

def record_audit(loop: Loop, verdict_line: str, report: Path, cycle: int | None = None) -> dict:
    """Record the adversary's audit against the design as it stands: its
    verdict line, a copy of its report with a fingerprint, and the
    fingerprint of the design text that was audited."""
    cycle = cycle or loop.current_cycle
    design = _lr.design_of(loop, cycle)
    if not design.ok:
        raise LoopError(f"cycle {cycle} has no design to audit ({design.error}); "
                        f"`murmurent loop design {loop.name}` starts one")
    line = " ".join(str(verdict_line or "").split())
    word = line.split(" ", 1)[0].rstrip(":,.").capitalize() if line else ""
    if word not in _lr.AUDIT_VERDICTS:
        raise LoopError("--verdict takes the first line of the adversary's reply, which "
                        f"begins with one of {', '.join(_lr.AUDIT_VERDICTS)}")
    _lr.refuse_identifiers(line, "the verdict line")
    report = Path(report)
    if not report.is_file() or report.is_symlink():
        raise LoopError(f"the audit report {report} is not a file that is there")
    try:
        report_text = report.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise LoopError("the audit report is copied into the repository, so it must be a text "
                        f"file, UTF-8 ({exc.__class__.__name__})") from exc
    _lr.refuse_identifiers(report.name, "the name of the audit report")
    _lr.refuse_identifiers(report_text, "the audit report")
    cycle_dir = loop.cycle_dir(cycle)
    k = 1
    while any(cycle_dir.glob(f"audit_{k}.*")) or (cycle_dir / f"audit_{k}").exists():
        k += 1
    kept = cycle_dir / f"audit_{k}{report.suffix or '.md'}"
    try:
        with kept.open("xb") as out:
            out.write(report.read_bytes())
    except OSError as exc:
        raise LoopError(f"the audit report could not be copied to {kept} "
                        f"({_lr.error_kind(exc)})") from exc
    block = {
        "verdict": word, "line": line, "report": loop.rel(kept),
        "report_sha256": _lr.sha_file(kept),
        "design_sha256": _lr.design_text_fingerprint(design),
        "recorded_by": who_am_i(), "date": today(), "at_terminal": at_terminal(),
    }
    rewrite(design.path, lambda meta: meta.__setitem__("audit", block))
    return block


# --------------------------------------------------------------------------
# Signing the loop record and the design
# --------------------------------------------------------------------------

def loop_to_sign(loop: Loop, by: str) -> str:
    """Check that ``by`` may sign the loop record as it stands; return the
    fingerprint to stamp."""
    if not loop.is_lead(by):
        raise LoopError(f"the loop record is signed by the project's lead, "
                        f"{loop.project.lead}; you are {_lr.at(by)}")
    blocking = [f for f in _lr.check_loop_record(loop)
                if f.level == "problem" and "the loop record is" not in f.message]
    if blocking:
        raise LoopError("the loop record is not ready to sign:\n  "
                        + "\n  ".join(f.message for f in blocking))
    return _lr.loop_fingerprint(loop)


def approve_loop(loop: Loop, by: str) -> str:
    fingerprint = loop_to_sign(loop, by)
    path = loop.record.path
    add_history(path, history_line(by, "signed"))
    stamp(path, by, fingerprint)
    return fingerprint


def returns_filed(loop: Loop, cycle: int) -> int:
    """How many returns the cycle already has on record."""
    return len(list((loop.cycle_dir(cycle) / "returns").glob("*_r*.md")))


def design_to_sign(loop: Loop, cycle: int, by: str) -> tuple[_lr.Record, _lr.Audit, int]:
    """Check that ``by`` may sign the cycle's design as it stands. Returns the
    design, its audit, and the number of returns already filed (more than
    none makes this an amendment after data)."""
    if not _lr.loop_sign(loop).valid:
        raise LoopError(f"the loop record is not signed by the lead ({loop.project.lead}) as "
                        f"it stands; that comes first: `murmurent loop approve {loop.name}`")
    if not loop.is_designated(by):
        raise LoopError(f"a design is signed by a designated member of the loop who is a "
                        f"member of the project today ({', '.join(loop.signers) or 'none is'}); "
                        f"{loop.you_are(by)}")
    design = _lr.design_of(loop, cycle)
    problems = _lr.design_problems(loop, cycle, design)
    if problems:
        raise LoopError("the design is not ready to sign:\n  " + "\n  ".join(problems))
    audit = _lr.audit_of(loop, design)
    if audit.why_not:
        raise LoopError(audit.why_not + ".")
    return design, audit, returns_filed(loop, cycle)


def approve_design(loop: Loop, cycle: int, by: str, *, reason: str = "") -> str:
    """Sign the cycle's design. After the cycle's first return this is an
    amendment made after data: it needs a reason, and is recorded in the
    design for the analysis to list."""
    design, _audit, after = design_to_sign(loop, cycle, by)
    if after and not reason.strip():
        raise LoopError(f"cycle {cycle} already has {after} return(s), so signing its design "
                        "again is an amendment made after data. Give the reason with --reason; "
                        "it is recorded, and the analysis must list it.")
    _lr.refuse_identifiers(reason, "the reason")

    def change(meta: dict) -> None:
        log = meta.get("history")
        meta["history"] = [*(log if isinstance(log, list) else []),
                           history_line(by, "amended after data" if after else "signed")]
        if after:
            old = meta.get("amendments")
            meta["amendments"] = [*(old if isinstance(old, list) else []),
                                  {"date": today(), "by": _lr.at(by), "reason": reason.strip(),
                                   "returns_already_filed": after}]
    rewrite(design.path, change)
    fingerprint = _lr.design_fingerprint(loop, _lr.read_record(design.path))
    stamp(design.path, by, fingerprint)
    return fingerprint
