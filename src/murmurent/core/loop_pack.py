"""
Purpose: The end of a cycle of a lab-in-the-loop project. ``build_pack``
         gathers what an analysis needs into one numbered folder, the
         context pack. ``analysis_problems`` says which required parts the
         cycle's ``analysis.md`` still lacks. ``decide_cycle`` records and
         signs the decision that ends the cycle, and opens the next one.
Author: Timothy Wu (with Claude Code)
Date: 2026-12-25
Input: A :class:`~murmurent.core.loop_records.Loop` whose current cycle has
       a signed design and memos that have all reached a final state.
Output: ``<data root>/append_only/<project>/<experiment>/context_pack_<k>/``
        (never overwritten; ``pack.json`` is written last);
        ``cycle_NN/decision.md``, a pointer under ``decisions/``, and the
        next cycle's folders in the repository. Every refusal is a
        ``LoopError`` with a plain sentence.

Neither function starts an agent or a model. The first pack leaves out the
second part of each researcher's report, their reading of the result, so
that the analysis is written without sight of it; ``with_reading`` builds a
second pack that adds it, once the primary analysis is written. Plan:
``docs/lab_loop_plan.md``, "The context pack".
"""

from __future__ import annotations

import json
import os
import re
import socket
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import filing as _filing
from . import loop_memo as _memo
from . import loop_ops as _ops
from . import loop_records as _lr
from . import loop_return as _ret
from .loop_records import Loop, LoopError, Record, Sign

PACK_DIR_RE = re.compile(r"^context_pack_(\d+)$")
PACK_MANIFEST = "pack.json"
COMPARISON = "Comparison with the researcher's reading"
#: The parts every analysis has. ``COMPARISON`` joins them after the second pack.
ANALYSIS_SECTIONS = ("Counts", "Deviations from the design", "Primary analysis")
PRIMARY_PARTS = ("With flagged rows kept", "Under the exclusion rules")

CHOICES = ("next", "repeat", "stop")
#: What a decision may say of the cycle: the values of the notebook's ``status``
#: that end an experiment.
OUTCOMES = ("complete", "failed", "inconclusive")
DECISION_FIELDS = ("id", "title", "date", "status", "approach", "decided_by", "origin",
                   "supersedes", "superseded_by", "affects", "evidence", "runbook", "loop",
                   "cycle", "decision", "outcome", "deviations", "at_terminal")
#: The header the manuscript gives a decision record.
MANUSCRIPT_HEADER = ("id", "title", "date", "status", "decided_by", "origin", "supersedes",
                     "affects", "evidence")
DECISION_ID_RE = re.compile(r"^D(\d{4,})$")


# --------------------------------------------------------------------------
# The cycle's memos and where its data live
# --------------------------------------------------------------------------

def cycle_data_rel(loop: Loop, cycle: int) -> str:
    return "/".join(("append_only", loop.project.name, _ret.experiment_name(loop, cycle)))


def memo_states(loop: Loop, cycle: int) -> list[_memo.MemoState]:
    return [_memo.memo_state(m) for m in _memo.memos_of(loop, cycle) if not m.record.error]


def open_memos(loop: Loop, cycle: int) -> list[str]:
    """The memos that have not reached a final state, as ``C01-T1 (sent)``."""
    unreadable = [f"{m.id} (unreadable)" for m in _memo.memos_of(loop, cycle) if m.record.error]
    return unreadable + [f"{s.id} ({s.label})" for s in memo_states(loop, cycle) if not s.final]


def analysis_record(loop: Loop, cycle: int) -> Record:
    return _lr.read_record(loop.cycle_dir(cycle) / _lr.ANALYSIS_FILE)


def decision_record(loop: Loop, cycle: int) -> Record:
    return _lr.read_record(loop.cycle_dir(cycle) / _lr.DECISION_FILE)


def packs_on_record(loop: Loop, cycle: int) -> list[dict]:
    """The packs built for the cycle, as ``analysis.md`` records them."""
    listed = analysis_record(loop, cycle).meta.get("packs")
    return [p for p in listed if isinstance(p, dict)] if isinstance(listed, list) else []


# --------------------------------------------------------------------------
# analysis.md against its required parts
# --------------------------------------------------------------------------

def _subsections(text: str) -> dict[str, str]:
    marks = list(re.finditer(r"^###[ \t]+(.+?)[ \t]*$", text, re.M))
    return {m.group(1).strip().casefold():
            text[m.end():(marks[i + 1].start() if i + 1 < len(marks) else len(text))].strip()
            for i, m in enumerate(marks)}


def primary_analysis_problems(loop: Loop, cycle: int) -> list[str]:
    """What the primary analysis still lacks. The comparison with the
    researchers' reading is not looked at here."""
    record = analysis_record(loop, cycle)
    if record.error:
        return [f"analysis.md: {record.error}"]
    out: list[str] = []
    parts = _lr.sections(record.body)
    for title in ANALYSIS_SECTIONS:
        if not parts.get(title.casefold(), "").strip():
            out.append(f"the section \"{title}\" is missing or empty")
    counts = parts.get("counts", "")
    if counts and not any(line.lstrip().startswith("|") for line in counts.splitlines()):
        out.append("the section \"Counts\" has no table (requested, returned, excluded, with "
                   "the reason for each exclusion)")
    primary = _subsections(parts.get("primary analysis", ""))
    for title in PRIMARY_PARTS:
        if not primary.get(title.casefold(), ""):
            out.append(f"the primary analysis has nothing under \"{title}\": it is reported "
                       "with flagged rows kept as well as under the exclusion rules")
    deviations = parts.get("deviations from the design", "")
    design = _lr.design_of(loop, cycle)
    for amendment in (design.meta.get("amendments") or []) if design.ok else []:
        date = str(amendment.get("date") or "") if isinstance(amendment, dict) else ""
        if date and date not in deviations:
            out.append(f"the design was amended after data on {date}; \"Deviations from the "
                       "design\" must list that amendment, with its date")
    for state in memo_states(loop, cycle):
        if state.state == _memo.ADMITTED and state.id not in deviations:
            out.append(f"memo {state.id} was admitted despite a failed run; \"Deviations from "
                       "the design\" must name it, and the primary analysis is reported with "
                       "and without it")
    exclusions = str(record.meta.get("exclusions") or "").strip()
    if not exclusions:
        out.append("`exclusions` is empty: name the file of excluded rows under the data root "
                   "(row, rule, who), or write `none`")
    elif exclusions.casefold() != "none":
        root = _ret.data_root_or_none(loop)
        rel = exclusions.removeprefix(_memo.DATA_PREFIX).strip().lstrip("/")
        if not rel.startswith("append_only/") or ".." in Path(rel).parts:
            out.append("`exclusions` names a file under append_only/, written from the data root")
        elif root is not None and not (root / rel).is_file():
            out.append(f"the exclusions file {rel} is not under the data root on this computer")
    return out


def analysis_problems(loop: Loop, cycle: int) -> list[str]:
    """Every required part ``analysis.md`` still lacks."""
    out = primary_analysis_problems(loop, cycle)
    if any(p.get("with_reading") for p in packs_on_record(loop, cycle)):
        parts = _lr.sections(analysis_record(loop, cycle).body)
        if not parts.get(COMPARISON.casefold(), "").strip():
            out.append(f"a pack with the researchers' reading was built, so the analysis "
                       f"needs the section \"{COMPARISON}\"")
    return out


# --------------------------------------------------------------------------
# The context pack
# --------------------------------------------------------------------------

@dataclass
class Pack:
    """What ``build_pack`` made."""

    k: int
    rel: str                    # from the data root
    with_reading: bool
    files: int
    design_says: dict[str, str]
    notes: list[str] = field(default_factory=list)


def _require_open_cycle(loop: Loop, cycle: int, act: str) -> None:
    if decision_sign(loop, cycle).valid:
        raise LoopError(f"cycle {cycle} of {loop.name} is decided; {act} belongs to an open cycle")
    sign = _lr.design_sign(loop, _lr.design_of(loop, cycle))
    if not sign.valid:
        raise LoopError(f"the design of cycle {cycle} is {sign.why}. Nothing is returned, "
                        "analysed or decided while the design's signature is broken: "
                        f"`murmurent loop approve {loop.name} --design`")
    # First, because a return that cannot be relied on also makes its memo
    # read as open, and this is the reason a person can act on.
    wrong = _ret.returns_not_in_order(loop, cycle)
    if wrong:
        raise LoopError(f"the returns of cycle {cycle} cannot be relied on as they stand, so "
                        f"there is no {act.split(' ', 1)[-1]} yet:\n  " + "\n  ".join(wrong))
    changed = [why for m in _memo.memos_of(loop, cycle)
               if not m.record.error and (why := _memo.not_as_signed(m))]
    if changed:
        raise LoopError(f"a memo of cycle {cycle} is not the memo that was signed, so there is "
                        f"no {act.split(' ', 1)[-1]} yet:\n  " + "\n  ".join(changed))
    still = open_memos(loop, cycle)
    if still:
        raise LoopError(f"cycle {cycle} still has open memos: {', '.join(still)}. Each is "
                        "accepted, closed or declined first, so that the record of the cycle "
                        "is whole")
    if not memo_states(loop, cycle):
        raise LoopError(f"cycle {cycle} has no memo, so there is nothing to {act}")


def _take_pack_number(base: Path) -> tuple[int, Path]:
    base.mkdir(parents=True, exist_ok=True)
    k = max((int(m.group(1)) for p in base.iterdir() if (m := PACK_DIR_RE.match(p.name))),
            default=0) + 1
    while True:
        try:
            os.mkdir(base / f"context_pack_{k}")
            return k, base / f"context_pack_{k}"
        except FileExistsError:
            k += 1


def build_pack(loop: Loop, *, by: str, with_reading: bool = False) -> Pack:
    """Build the next context pack of the current cycle."""
    cycle = loop.current_cycle
    _require_open_cycle(loop, cycle, "an analysis")
    if not loop.project.is_member(by):
        raise LoopError(f"a pack is built by a member of project '{loop.project.name}'; "
                        f"you are {_lr.at(by)}")
    root = _lr.data_root_set(loop.env)
    _ret._residency(loop, root)
    earlier = packs_on_record(loop, cycle)
    if with_reading:
        if not earlier:
            raise LoopError("the first pack comes first: `murmurent loop analyze` without "
                            "--with-reading, then the primary analysis, then this")
        lacking = primary_analysis_problems(loop, cycle)
        if lacking:
            raise LoopError("the researchers' reading is added only once the primary analysis "
                            "is written, so that each is written without sight of the other. "
                            "analysis.md still lacks:\n  " + "\n  ".join(lacking))

    # Every recorded fingerprint is checked on this computer before anything is gathered.
    design = _lr.design_of(loop, cycle)
    memos = _memo.memos_of(loop, cycle)
    wrong: list[str] = []
    for memo in memos:
        for ret in _ret.returns_of(memo):
            state = _ret.manifest_state(ret)
            if state != "ok":
                wrong.append(f"return {ret.k} of {memo.id}: its manifest is {state}")
            else:
                wrong += _ret.files_problems(ret)
    if wrong:
        raise LoopError("the pack was not built. Every file a return recorded is checked "
                        "against its fingerprint first, and:\n  " + "\n  ".join(wrong))

    k, folder = _take_pack_number(root / cycle_data_rel(loop, cycle))
    files: list[dict[str, Any]] = []

    def take(src: Path, name: str, what: str) -> None:
        digest = _filing.file_new(src, folder / name, read_only=True)
        files.append({"path": name, "what": what, "sha256": digest})

    notes: list[str] = []
    listing: list[dict[str, Any]] = []
    try:
        take(loop.dir / _lr.LOOP_FILE, "loop.md", "the question and the limits, signed by the lead")
        take(design.path, "design.md", "the signed design")
        if (loop.dir / "reference_set.csv").is_file():
            take(loop.dir / "reference_set.csv", "reference_set.csv", "the reference set")
        audit = design.meta.get("audit") if isinstance(design.meta.get("audit"), dict) else {}
        report = loop.repo / str(audit.get("report") or "")
        if audit.get("report") and report.is_file():
            take(report, f"audit{report.suffix}", "the adversary's audit of the design")
        for n in loop.cycles():
            if n < cycle and (loop.cycle_dir(n) / _lr.DECISION_FILE).is_file():
                take(loop.cycle_dir(n) / _lr.DECISION_FILE,
                     f"earlier_decisions/{_lr.cycle_name(n)}_decision.md",
                     f"the decision of cycle {n}")
        changes: list[str] = []
        for memo in memos:
            state = _memo.memo_state(memo)
            take(memo.record.path, f"memos/{memo.id}.md", f"memo {memo.id}")
            protocol = memo.file("protocol")
            if protocol is not None and protocol.is_file():
                inside = Path(str(memo.meta.get("protocol")))
                name = inside.as_posix() if not inside.is_absolute() \
                    and ".." not in inside.parts else protocol.name
                if not (folder / "protocols" / name).exists():
                    take(protocol, f"protocols/{name}", "a protocol")
            for change in _memo.proposals(memo):
                changes.append(f"- {memo.id}, {change.get('date')}, {change.get('by')}: "
                               f"{change.get('change')} (reason: {change.get('reason')})")
            standing = _ret.live_return(memo)
            entry: dict[str, Any] = {
                "memo": memo.id, "stage": memo.stage, "assay": memo.assay,
                "assigned_to": memo.assignee, "state": state.state, "returns": []}
            for ret in _ret.returns_of(memo):
                is_standing = standing is not None and ret.k == standing.k
                entry["returns"].append({
                    "return": ret.k, "verdict": ret.verdict, "outcome": ret.outcome,
                    "standing": is_standing, "supersedes": ret.supersedes,
                    "manifest_sha256": ret.manifest_sha,
                    "immutable": ret.fact("immutable"),
                    "append_only": ret.fact("append_only")})
                take(ret.record.path, f"returns/{ret.record.path.name}",
                     f"the record of return {ret.k} of {memo.id}")
                if not is_standing:
                    continue
                manifest = _ret.read_manifest(ret)
                into = {_memo.ACCEPTED: "tables", _memo.ADMITTED: "tables",
                        _memo.CLOSED_FAILED: "failed_runs"}.get(state.state)
                for item in manifest.get("files") or []:
                    src, role = root / str(item.get("path")), str(item.get("role"))
                    if role == "table" and into:
                        take(src, f"{into}/{memo.id}/{src.name}",
                             f"the table returned for {memo.id}"
                             + (" (a failed run: out of the primary analysis)"
                                if into == "failed_runs" else "")
                             + (" (admitted despite a failed run: a recorded deviation)"
                                if state.state == _memo.ADMITTED else ""))
                    elif role == "sample list":
                        take(src, f"memos/{memo.id}_samples.csv",
                             f"the sample list of {memo.id}, as signed")
                    elif role == "report: deviations and observations":
                        take(src, f"reports/{memo.id}_deviations.md",
                             f"deviations and observations reported for {memo.id}")
                    elif role == "report: reading" and with_reading:
                        take(src, f"reports/{memo.id}_reading.md",
                             f"the researcher's reading of the result of {memo.id}")
            listing.append(entry)
        if changes:
            (folder / "protocol_changes.md").write_text(
                "# Changes to a protocol proposed in this cycle\n\n" + "\n".join(changes) + "\n",
                encoding="utf-8")
            files.append({"path": "protocol_changes.md", "what": "the protocol changes proposed",
                          "sha256": _filing.sha256_of(folder / "protocol_changes.md")})
        sign = _lr.design_sign(loop, design)
        manifest_out = {
            "loop": loop.name, "project": loop.project.name, "cycle": cycle, "pack": k,
            "with_reading": with_reading, "built_by": _lr.at(by), "date": _ops.today(),
            "at_terminal": _ops.at_terminal(), "machine": socket.gethostname(),
            "question": str(loop.meta.get("question") or ""),
            "design": {"fingerprint": _lr.design_fingerprint(loop, design),
                       "signed_by": sign.by, "signed_on": sign.date,
                       "audit": str(audit.get("line") or ""),
                       "amendments_after_data": design.meta.get("amendments") or []},
            "analysis_sha256_when_built": _lr.sha_file(loop.cycle_dir(cycle) / _lr.ANALYSIS_FILE),
            "memos": listing, "files": files,
        }
        (folder / "README.md").write_text(_readme(loop, cycle, k, with_reading, listing, files),
                                          encoding="utf-8")
        files.append({"path": "README.md", "what": "what this pack is",
                      "sha256": _filing.sha256_of(folder / "README.md")})
        with (folder / PACK_MANIFEST).open("x", encoding="utf-8") as handle:
            handle.write(json.dumps(manifest_out, indent=1, ensure_ascii=False) + "\n")
    except (_filing.AlreadyFiled, OSError) as exc:
        why = _lr.error_kind(exc) if isinstance(exc, OSError) \
            else f"{exc.__class__.__name__}: {exc}"
        raise LoopError(f"the pack was interrupted ({why}). The "
                        f"folder context_pack_{k} has no {PACK_MANIFEST}, so it is not a pack; "
                        "it is left as it is, and running the command again takes the next "
                        "number.") from exc
    rel = folder.relative_to(root).as_posix()

    def change(meta: dict) -> None:
        old = meta.get("packs")
        meta["packs"] = [*(old if isinstance(old, list) else []),
                         {"pack": k, "with_reading": with_reading, "path": rel,
                          "sha256": _filing.sha256_of(folder / PACK_MANIFEST),
                          "date": _ops.today(), "by": _lr.at(by)}]
    try:
        _ops.rewrite(loop.cycle_dir(cycle) / _lr.ANALYSIS_FILE, change)
    except (LoopError, StopIteration) as exc:
        notes.append(f"analysis.md could not be updated with the pack ({exc}); the pack is "
                     "built, and `loop decide` will not see it until analysis.md lists it")
    says = {title: _lr.section_text(design, title)
            for title in ("Exclusion rules", "Model and analysis", "Decision rule")}
    return Pack(k, rel, with_reading, len(files), says, notes)


def _readme(loop: Loop, cycle: int, k: int, with_reading: bool, listing: list[dict],
            files: list[dict]) -> str:
    lines = [
        f"# Context pack {k} for cycle {cycle} of loop {loop.name}", "",
        "Everything the analysis of this cycle rests on, gathered in one folder. Nothing here "
        "is ever changed: a later pack is a new folder with the next number. `pack.json` "
        "lists every file with its fingerprint (SHA-256).", "",
        "The researchers' reading of the results is "
        + ("included, under `reports/`. The analysis now gains the section "
           f"\"{COMPARISON}\"." if with_reading else
           "left out of this pack on purpose, so that the primary analysis is written without "
           "sight of it. `murmurent loop analyze --with-reading` adds it once the primary "
           "analysis is written."), "",
        "## Every memo of the cycle, with its final state", "",
        "| Memo | Stage | State | Returns (verdict, outcome) |", "|---|---|---|---|",
    ]
    for entry in listing:
        returns = "; ".join(
            f"{r['return']}: {r['verdict']}" + (f", {r['outcome']}" if r["outcome"] else "")
            + ("" if r["standing"] else " (does not stand)") for r in entry["returns"]) or "none"
        lines.append(f"| {entry['memo']} | {entry['stage']} | {entry['state']} | {returns} |")
    lines += ["", "Tables under `tables/` enter the analysis. Tables under `failed_runs/` are "
              "kept and counted, and stay out of the primary analysis.", "",
              "## Files", ""]
    lines += [f"- `{f['path']}`: {f['what']}" for f in files]
    lines += ["", "## What the analysis must contain", "",
              "A count table (requested, returned, excluded, with reasons); \"Deviations from "
              "the design\", answering each point in the reports under `reports/`; the primary "
              "analysis with flagged rows kept as well as under the exclusion rules. Excluded "
              "rows are written as a separate file under `append_only/` (row, rule, who), "
              "named in the `exclusions` line of `analysis.md`.", ""]
    return "\n".join(lines)


# --------------------------------------------------------------------------
# The decision that ends a cycle
# --------------------------------------------------------------------------

def decision_fingerprint(loop: Loop, record: Record, cycle: int) -> str:
    """What a designated member signs on a decision: the decision, its
    evidence list, and the fingerprint of the analysis."""
    return _lr.sha_text(_lr.canonical({
        "fields": _lr.fields_of(record.meta, DECISION_FIELDS),
        "text": _lr.norm_text(record.body),
        "analysis": _lr.sha_file(loop.cycle_dir(cycle) / _lr.ANALYSIS_FILE),
    }))


def decision_sign(loop: Loop, cycle: int) -> Sign:
    record = decision_record(loop, cycle)
    if not record.ok:
        return Sign(False, why=record.error or "not written")
    return _lr.check_stamp(record.meta, decision_fingerprint(loop, record, cycle),
                           loop.designated, "a designated member of the loop")


def decision_draft(loop: Loop, cycle: int) -> Record | None:
    """The cycle's decision record when it was written and never signed: a
    record that can be read and whose three signature lines are all empty.
    That is what a command leaves when it stops between writing the record
    and signing it. It is a draft, in the repository and not under the data
    root, and the same command run again replaces it."""
    record = decision_record(loop, cycle)
    if record.ok and not any(str(record.meta.get(k) or "").strip() for k in _ops.STAMP_KEYS):
        return record
    return None


def decisions_so_far(loop: Loop) -> list[dict]:
    """Each decided cycle's decision fields, in order."""
    out = []
    for n in loop.cycles():
        record = decision_record(loop, n)
        if record.ok:
            out.append(record.meta)
    return out


def repeats_before(loop: Loop, cycle: int) -> int:
    """How many times in a row the cycles just before this one ended in ``repeat``."""
    count = 0
    for n in range(cycle - 1, 0, -1):
        if decision_record(loop, n).meta.get("decision") != "repeat":
            break
        count += 1
    return count


def next_decision_id(loop: Loop) -> str:
    """The next identifier in the repository's sequence of decisions (D0001, D0002, ...)."""
    numbers = []
    paths = list((loop.repo / "decisions").glob("*.md")) \
        + list((loop.repo / _lr.LOOPS_DIR).glob(f"*/cycle_*/{_lr.DECISION_FILE}"))
    for path in paths:
        m = DECISION_ID_RE.match(str(_lr.read_record(path).meta.get("id") or ""))
        if m:
            numbers.append(int(m.group(1)))
    return f"D{max(numbers, default=0) + 1:04d}"


@dataclass
class Plan:
    """What ``decide_cycle`` is about to record, for the person to read first."""

    cycle: int
    choice: str
    outcome: str
    reason: str
    deviations: list[str]
    evidence: list[dict]
    memos: list[str]


def to_decide(loop: Loop, by: str, choice: str, reason: str, outcome: str = "complete") -> Plan:
    """Check that ``by`` may end the current cycle with ``choice``."""
    cycle = loop.current_cycle
    if choice not in CHOICES:
        raise LoopError("choose one of --next, --repeat or --stop")
    if outcome not in OUTCOMES:
        raise LoopError(f"--outcome must be one of {', '.join(OUTCOMES)}")
    reason = " ".join(str(reason or "").split())
    if not reason:
        raise LoopError("a decision needs its reason (--reason): what the analysis showed and "
                        "why this follows from the design's decision rule")
    _memo.refuse_identifiers(reason, "the reason")
    if not loop.is_designated(by):
        raise LoopError(f"a cycle is decided by a designated member of the loop who is a "
                        f"member of the project today ({', '.join(loop.signers) or 'none is'}); "
                        f"{loop.you_are(by)}")
    _require_open_cycle(loop, cycle, "a decision")
    if (loop.cycle_dir(cycle) / _lr.DECISION_FILE).exists() \
            and decision_draft(loop, cycle) is None:
        raise LoopError(f"{loop.rel(loop.cycle_dir(cycle) / _lr.DECISION_FILE)} already exists "
                        "and is not validly signed; a record is never replaced, so look at it "
                        "first (`murmurent loop check`)")
    packs = packs_on_record(loop, cycle)
    if not packs:
        raise LoopError("no context pack has been built for this cycle: "
                        f"`murmurent loop analyze {loop.name}`")
    states = memo_states(loop, cycle)
    has_reading = any(
        (ret := _ret.live_return(s.memo)) is not None
        and isinstance(ret.fact("report"), dict) and ret.fact("report").get("reading_sha256")
        for s in states)
    if has_reading and not any(p.get("with_reading") for p in packs):
        raise LoopError("a researcher's reading of the result is on file and has not been "
                        "compared with the analysis: `murmurent loop analyze "
                        f"{loop.name} --with-reading`, then the section \"{COMPARISON}\"")
    lacking = analysis_problems(loop, cycle)
    if lacking:
        raise LoopError("analysis.md is not complete:\n  " + "\n  ".join(lacking))
    limit = loop.meta.get("max_cycles")
    if choice in ("next", "repeat") and isinstance(limit, int) and cycle >= limit:
        raise LoopError(f"cycle {cycle} is the last the loop record allows (`max_cycles: "
                        f"{limit}`, signed by the lead). Stop here with --stop, or the lead "
                        "raises the limit and signs the loop record again")
    if choice in ("next", "repeat"):
        # The next cycle is opened right after the decision is signed, so
        # whatever would stop that is found now, before anything is written.
        _ops.can_open_cycle(loop, cycle + 1)
    pointer = pointer_path(loop, cycle)
    if pointer.exists():
        raise LoopError(f"{loop.rel(pointer)} already exists; it is not replaced")
    deviations: list[str] = []
    if choice == "repeat":
        allowed = loop.meta.get("max_repeats")
        done = repeats_before(loop, cycle)
        if isinstance(allowed, int) and done >= allowed:
            deviations.append(f"a repeat beyond `max_repeats: {allowed}` ({done} already made); "
                              "all runs are analysed together")
        failed = [s.id for s in states if (ret := _ret.live_return(s.memo)) is not None
                  and ret.verdict == _ret.FAILED_RUN]
        if not failed:
            deviations.append("a repeat after a cycle with no failed run; all runs are "
                              "analysed together")
    evidence = [{"file": loop.rel(loop.cycle_dir(cycle) / _lr.ANALYSIS_FILE),
                 "sha256": _lr.sha_file(loop.cycle_dir(cycle) / _lr.ANALYSIS_FILE)}]
    evidence += [{"file": f"{p.get('path')}/{PACK_MANIFEST}", "sha256": p.get("sha256"),
                  "under": "the data root"} for p in packs]
    for s in states:
        ret = _ret.live_return(s.memo)
        if ret is not None:
            evidence.append({"file": loop.rel(ret.record.path), "manifest_sha256": ret.manifest_sha,
                             "state": s.state})
    return Plan(cycle, choice, outcome, reason, deviations, evidence,
                [f"{s.id}: {s.state}" for s in states])


def _yaml(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def _decision_text(loop: Loop, plan: Plan, by: str, decision_id: str) -> str:
    cycle, date = plan.cycle, _ops.today()
    affects = [loop.rel(loop.dir)] if plan.choice == "stop" \
        else [loop.rel(loop.cycle_dir(cycle + 1))]
    what = {"next": f"go on to cycle {cycle + 1}", "repeat": f"repeat it as cycle {cycle + 1}",
            "stop": "stop the loop"}[plan.choice]
    lines = [
        "---", f"id: {decision_id}",
        f"title: {_yaml(f'Cycle {cycle} of {loop.name}: {what}')}",
        f"date: {_yaml(date)}", "status: accepted", f"approach: {_yaml(plan.reason)}",
        f"decided_by: {_yaml(_lr.at(by))}", "origin: user", "supersedes: []",
        "superseded_by: null", f"affects: {_yaml(affects)}",
        f"evidence: {_yaml(plan.evidence)}", "runbook: null",
        f"loop: {loop.name}", f"cycle: {cycle}", f"decision: {plan.choice}",
        f"outcome: {plan.outcome}", f"deviations: {_yaml(plan.deviations)}",
        f"at_terminal: {_yaml(_ops.at_terminal())}", _ops.EMPTY_STAMP.rstrip("\n"), "---", "",
        f"# Decision {decision_id}: cycle {cycle} of {loop.name}", "",
        f"**Decided:** {what}. The cycle is recorded as {plan.outcome}.", "",
        "## Reason", "", plan.reason, "",
        "## The memos of the cycle", "", *[f"- {m}" for m in plan.memos], "",
        "## Evidence", "",
        "Each file is named with its fingerprint (SHA-256) in the `evidence` line above. The "
        "context packs are under the data root.", "",
    ]
    if plan.deviations:
        lines += ["## Deviations", "", *[f"- {d}" for d in plan.deviations], ""]
    return "\n".join(lines)


def _pointer_text(loop: Loop, plan: Plan, by: str, decision_id: str, target: str) -> str:
    return "\n".join([
        "---", f"id: {decision_id}",
        f"title: {_yaml(f'Cycle {plan.cycle} of loop {loop.name}: {plan.choice}')}",
        f"date: {_yaml(_ops.today())}", "status: accepted",
        f"decided_by: {_yaml(_lr.at(by))}", f"pointer_to: {target}", "---", "",
        f"# {decision_id}: cycle {plan.cycle} of loop {loop.name}", "",
        f"The decision that ended cycle {plan.cycle} of the loop `{loop.name}` ({plan.choice}) "
        f"is recorded and signed in [`{target}`](../{target}). This file only points at it.", ""])


def repeat_design(loop: Loop, cycle: int, note: str) -> Path:
    """Start the design of a repeat from the design it repeats. It is a draft:
    it is audited and signed like any other."""
    earlier = _lr.design_of(loop, cycle - 1)
    path = _ops.new_design(loop, cycle)
    text = path.read_text(encoding="utf-8")
    old = _lr.sections(earlier.body)

    def fill(match: re.Match) -> str:
        key = re.sub(r"^\d+\.\s*", "", match.group(1).strip()).casefold()
        content = note if key == "changes since the last cycle" else old.get(key, "")
        return match.group(0) + (f"\n{content}\n" if content else "")

    text = re.sub(r"^## ([^\n]+)\n\n<!--.*?-->\n", fill, text, flags=re.S | re.M)
    path.write_text(text, encoding="utf-8")

    def change(meta: dict) -> None:
        for key in ("assays", "primary_measurement", "comparisons"):
            if key in earlier.meta:
                meta[key] = earlier.meta[key]
    _ops.rewrite(path, change)
    return path


@dataclass
class Decided:
    decision_id: str
    record: Path
    pointer: Path
    next_cycle: int | None
    slack: str
    notes: list[str] = field(default_factory=list)


def pointer_path(loop: Loop, cycle: int) -> Path:
    return loop.repo / "decisions" / f"{_ops.today()}_{loop.name}_c{cycle:02d}.md"


def half_done(loop: Loop) -> Record | None:
    """The signed decision of the current cycle, when it says to go on and
    the next cycle was never opened: a `loop decide` that signed and then
    stopped. Running the same command again finishes it."""
    cycle = loop.current_cycle
    record = decision_record(loop, cycle)
    if record.ok and decision_sign(loop, cycle).valid \
            and record.meta.get("decision") in ("next", "repeat"):
        return record
    return None


def finish_decision(loop: Loop, by: str, choice: str) -> Decided:
    """Finish a decision that was signed and whose next cycle was not opened.
    Nothing is signed again: the decision stands as it was signed. What was
    left undone is done: the pointer, the notebook's status, the next cycle."""
    record = half_done(loop)
    if record is None:
        raise LoopError(f"{loop.name} has no signed decision waiting for its next cycle")
    cycle, signed = loop.current_cycle, str(record.meta.get("decision"))
    if choice != signed:
        raise LoopError(
            f"cycle {cycle} of {loop.name} is already decided: {signed}, signed by "
            f"{record.meta.get(_ops.STAMP_KEYS[0])}. The next cycle was not opened. Run "
            f"`murmurent loop {'de' + 'cide'} {loop.name} --{signed}` to finish it; a signed "
            "decision is not changed")
    if not loop.is_designated(by):
        raise LoopError(f"a cycle is opened by a designated member of the loop who is a member "
                        f"of the project today; {loop.you_are(by)}")
    _ops.can_open_cycle(loop, cycle + 1, adopt=True)
    decision_id = str(record.meta.get("id") or "")
    plan = Plan(cycle, signed, str(record.meta.get("outcome") or "complete"),
                str(record.meta.get("approach") or ""),
                [str(d) for d in (record.meta.get("deviations") or [])], [], [])
    notes = [f"finished decision {decision_id}, signed on {record.meta.get('date')}: nothing "
             "was signed again"]
    pointers = list((loop.repo / "decisions").glob(f"*_{loop.name}_c{cycle:02d}.md"))
    pointer = pointers[0] if pointers else pointer_path(loop, cycle)
    if not pointers:
        _ops.write_new(pointer, _pointer_text(loop, plan, str(record.meta.get("decided_by") or by),
                                              decision_id, loop.rel(record.path)))
    notes += _close_notebook(loop, cycle, plan.outcome)
    opened = _open_next(loop, plan, by, decision_id, adopt=True)
    return Decided(decision_id, record.path, pointer, opened,
                   "Slack: nothing posted (the decision was posted when it was signed)", notes)


def _close_notebook(loop: Loop, cycle: int, outcome: str) -> list[str]:
    exp = loop.experiment_dir(cycle)
    notebook = exp / "notebook.md" if exp else None
    if notebook is None or not notebook.is_file():
        return ["the cycle's notebook.md was not found, so its status was not updated"]

    def change(meta: dict) -> None:
        meta["status"] = outcome
        meta["analysis_status"] = "concluded"
    try:
        _ops.rewrite(notebook, change)
    except (LoopError, StopIteration) as exc:
        return [f"the cycle's notebook.md could not be updated ({exc})"]
    return []


def _open_next(loop: Loop, plan: Plan, by: str, decision_id: str, *, adopt: bool = False) -> int:
    opened = plan.cycle + 1
    _ops.open_cycle(loop, opened, by=by, adopt=adopt)
    if plan.choice == "repeat":
        repeat_design(loop, opened, f"A repeat of cycle {plan.cycle} (decision {decision_id}). "
                      + " ".join(d.capitalize() + "." for d in plan.deviations))
    return opened


def decide_cycle(loop: Loop, by: str, choice: str, reason: str,
                 outcome: str = "complete") -> Decided:
    """Record and sign the decision that ends the current cycle. Everything
    that can refuse is asked in ``to_decide``, before anything is written."""
    plan = to_decide(loop, by, choice, reason, outcome)
    cycle = plan.cycle
    record = loop.cycle_dir(cycle) / _lr.DECISION_FILE
    pointer = pointer_path(loop, cycle)
    decision_id = ""
    draft = decision_draft(loop, cycle)
    if draft is not None:
        # Written by a command that stopped before it signed. Nobody signed
        # it, so it is written afresh, under the number it had taken.
        was = str(draft.meta.get("id") or "")
        decision_id = was if DECISION_ID_RE.match(was) else ""
        record.unlink()
    decision_id = decision_id or next_decision_id(loop)
    _ops.write_new(record, _decision_text(loop, plan, by, decision_id))
    _ops.stamp(record, by, decision_fingerprint(loop, _lr.read_record(record), cycle))
    _ops.write_new(pointer, _pointer_text(loop, plan, by, decision_id, loop.rel(record)))
    notes: list[str] = _close_notebook(loop, cycle, plan.outcome)
    opened = None
    if choice != "stop":
        try:
            opened = _open_next(loop, plan, by, decision_id)
        except LoopError as exc:
            raise LoopError(
                f"decision {decision_id} is signed and recorded, and cycle {cycle + 1} could "
                f"not be opened: {exc}. Put that right and run the same command again: it "
                "opens the cycle and signs nothing a second time") from exc
    slack = _memo.notify(loop, f"C{cycle:02d}", f"decided, {choice}", by)
    return Decided(decision_id, record, pointer, opened, slack, notes)


# --------------------------------------------------------------------------
# The end of each cycle against its rules
# --------------------------------------------------------------------------

def check_cycle_end(loop: Loop, cycle: int) -> list[_lr.Finding]:
    """The analysis, the packs and the decision of one cycle."""
    out: list[_lr.Finding] = []
    cycle_dir = loop.cycle_dir(cycle)
    analysis_where = loop.rel(cycle_dir / _lr.ANALYSIS_FILE)
    decision = decision_record(loop, cycle)
    decided = decision.exists
    later = any(n > cycle for n in loop.cycles())
    lacking = analysis_problems(loop, cycle)
    if decided:
        out += [_lr.problem(analysis_where, p) for p in lacking]
    elif lacking and (packs_on_record(loop, cycle)
                      or any(s.final for s in memo_states(loop, cycle))):
        out.append(_lr.note(analysis_where, f"not yet complete ({len(lacking)} required "
                                            "part(s) to write before the cycle is decided)"))
    root = _ret.data_root_or_none(loop)
    for pack in packs_on_record(loop, cycle):
        rel = str(pack.get("path") or "")
        if root is None:
            out.append(_lr.note(analysis_where, f"pack {pack.get('pack')} was not checked: no "
                                                "data root on this computer"))
        elif not (root / rel / PACK_MANIFEST).is_file():
            out.append(_lr.problem(analysis_where, f"pack {pack.get('pack')} ({rel}) is not "
                                                   "under the data root on this computer"))
        elif _filing.sha256_of(root / rel / PACK_MANIFEST) != pack.get("sha256"):
            out.append(_lr.problem(analysis_where, f"pack {pack.get('pack')} is not the one "
                                                   "this record names (the fingerprints differ)"))
    if root is not None and loop.experiment_dir(cycle) is not None:
        base = root / cycle_data_rel(loop, cycle)
        for path in sorted(base.iterdir()) if base.is_dir() else []:
            if PACK_DIR_RE.match(path.name) and not (path / PACK_MANIFEST).is_file():
                out.append(_lr.note(analysis_where, f"{path.name} has no {PACK_MANIFEST}: an "
                                                    "interrupted pack. Nothing uses it"))
    where = loop.rel(cycle_dir / _lr.DECISION_FILE)
    if not decided:
        if later:
            out.append(_lr.problem(loop.rel(cycle_dir), f"cycle {cycle} has no decision, and a "
                                                        "later cycle exists"))
        return out
    if decision.error:
        return [*out, _lr.problem(where, decision.error)]
    meta = decision.meta
    missing = [k for k in MANUSCRIPT_HEADER if k not in meta or meta.get(k) in (None, "")]
    if missing:
        out.append(_lr.problem(where, "the decision's header is missing: " + ", ".join(missing)))
    if meta.get("decision") not in CHOICES:
        out.append(_lr.problem(where, f"`decision` must be one of {', '.join(CHOICES)}"))
    if meta.get("outcome") not in OUTCOMES:
        out.append(_lr.problem(where, f"`outcome` must be one of {', '.join(OUTCOMES)}"))
    if meta.get("loop") != loop.name or meta.get("cycle") != cycle:
        out.append(_lr.problem(where, "`loop` and `cycle` must match where the file is"))
    sign = decision_sign(loop, cycle)
    if not sign.valid and decision_draft(loop, cycle) is not None:
        choice = meta.get("decision") if meta.get("decision") in CHOICES else "next|repeat|stop"
        out.append(_lr.problem(where, "the decision is written and not signed: its signature "
                                      "lines are empty, as a command that stopped before "
                                      "signing leaves them. A designated member runs "
                                      f"`murmurent loop decide {loop.name} --{choice} --reason "
                                      "...` again in a terminal; it writes this record afresh "
                                      "and signs it"))
    elif not sign.valid:
        out.append(_lr.problem(where, f"the decision is {sign.why}"))
    still = open_memos(loop, cycle)
    if still:
        out.append(_lr.problem(where, "the cycle is decided and still has open memos: "
                                      + ", ".join(still)))
    pointers = [p for p in (loop.repo / "decisions").glob(f"*_{loop.name}_c{cycle:02d}.md")]
    if not pointers:
        out.append(_lr.problem(where, "there is no pointer to this decision under decisions/"))
    if meta.get("decision") == "stop" and later:
        out.append(_lr.problem(where, "the decision was to stop, and a later cycle exists"))
    if meta.get("decision") in ("next", "repeat") and not later:
        out.append(_lr.problem(where, f"the decision was {meta.get('decision')}, and the next "
                                      "cycle has not been opened. A designated member runs "
                                      f"the same command again to open it, with "
                                      f"--{meta.get('decision')}; nothing is signed twice"))
    for text in meta.get("deviations") or []:
        out.append(_lr.note(where, f"a recorded deviation: {text}"))
    return out


__all__ = ["Pack", "Plan", "Decided", "build_pack", "analysis_problems", "to_decide",
           "decide_cycle", "decision_sign", "check_cycle_end", "packs_on_record",
           "repeats_before", "decisions_so_far"]
