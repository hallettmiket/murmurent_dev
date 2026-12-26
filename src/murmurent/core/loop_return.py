"""
Purpose: Returning a result to a job memo, and accepting it. ``file_return``
         files what came back from the bench: the original files under
         ``immutable/``, the result table exactly as returned and a manifest
         under ``append_only/``, and a record of the return in the
         repository. ``accept`` signs that record with one of three outcomes.
Author: Timothy Wu (with Claude Code)
Date: 2026-12-25
Input: A memo, the returned table (a CSV in the memo's assay format), any
       original files or folders, and the researcher's report.
Output: ``<data root>/immutable/<project>/<experiment>/<memo>/return_<k>/``
        (originals, names unchanged), the same path under ``append_only/``
        (the table, the report's two parts, the sample list as signed,
        ``manifest.json``), and ``cycle_NN/returns/<memo>_r<k>.md``.
        Every refusal is a ``LoopError`` with a plain sentence.

Nothing already filed is ever replaced: a return takes its number by creating
its folder, which only one process can do, and every file in it is created
with ``core.filing.file_new``. A return folder with no manifest is an
interrupted return, which nothing reuses. Plan: ``docs/lab_loop_plan.md``,
"Returning a result".
"""

from __future__ import annotations

import json
import os
import re
import socket
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import assay_format as _af
from . import filing as _filing
from . import loop_memo as _memo
from . import loop_ops as _ops
from . import loop_records as _lr
from .loop_memo import ACCEPTED, ADMITTED, CLOSED_FAILED, RETURNED, Memo
from .loop_records import Loop, LoopError, Record, Sign

RETURN_FILE_RE = re.compile(r"^(C\d{2,}-[MT]\d+)_r(\d+)\.md$")
RETURN_DIR_RE = re.compile(r"^return_(\d+)$")
MANIFEST = "manifest.json"
REPORT_DEVIATIONS = "report_deviations.md"
REPORT_READING = "report_reading.md"
SAMPLES_AS_SIGNED = "samples_as_signed.csv"
#: Names murmurent writes in a return folder; a returned table may not use one.
RESERVED = (MANIFEST, REPORT_DEVIATIONS, REPORT_READING, SAMPLES_AS_SIGNED)

#: The verdict of a return to a memo that names no assay format and so has no table.
NO_TABLE = "NO TABLE"
NOT_ACCEPTED, FAILED_RUN = "NOT ACCEPTED", "FAILED RUN"
VERDICTS = ("OK", "OK WITH FLAGS", FAILED_RUN, NOT_ACCEPTED, NO_TABLE)
#: Which outcome each verdict may be given.
MAY_BE = {
    ACCEPTED: ("OK", "OK WITH FLAGS", NO_TABLE),
    CLOSED_FAILED: (FAILED_RUN, NO_TABLE),
    ADMITTED: (FAILED_RUN,),
}
#: A count under this may not leave a protected project's data root.
SMALL_COUNT = 6
#: What a protected project's record says in place of its counts.
WITHHELD = "withheld (protected project): the counts are in the manifest under the data root"

DEVIATIONS_HEADING = "Deviations and observations"
READING_HEADING = "Reading"
BREAKS_FILE = "how_this_project_breaks.md"


# --------------------------------------------------------------------------
# Where a return lives
# --------------------------------------------------------------------------

def experiment_name(loop: Loop, cycle: int) -> str:
    exp = loop.experiment_dir(cycle)
    if exp is None:
        raise LoopError(f"cycle {cycle} of {loop.name} has no experiment folder under exp/ "
                        "(or two folders claim to be it)")
    return exp.name


def memo_data_rel(memo: Memo, tree: str) -> str:
    """``<tree>/<project>/<experiment>/<memo>``, from the data root."""
    return "/".join((tree, memo.loop.project.name, experiment_name(memo.loop, memo.cycle), memo.id))


def data_root_or_none(loop: Loop) -> Path | None:
    try:
        return _lr.data_root_set(loop.env)
    except LoopError:
        return None


@dataclass
class Return:
    """One record ``returns/<memo>_r<k>.md``."""

    memo: Memo
    k: int
    record: Record
    _facts: Any = field(default=None, repr=False, compare=False)

    @property
    def meta(self) -> dict:
        return self.record.meta

    @property
    def facts(self) -> dict | None:
        """The manifest this record names, when it is under the data root on
        this computer and is the one the record's fingerprint names. What a
        return *is* (its verdict, its counts, what it replaces, who filed it)
        is read from here. The record in the repository holds a copy for
        people to read, and a copy can be typed over."""
        if self._facts is None:
            found: Any = False
            if manifest_state(self) == "ok":
                try:
                    found = read_manifest(self)
                except LoopError:
                    found = False
            self._facts = found if isinstance(found, dict) else False
        return self._facts or None

    def fact(self, key: str) -> Any:
        """One fact of the return: from its manifest where that can be read
        here, else the record's copy (on a computer with no data root)."""
        facts = self.facts
        return (facts if facts is not None else self.meta).get(key)

    @property
    def verdict(self) -> str:
        return str(self.fact("verdict") or "")

    @property
    def said_verdict(self) -> str:
        """The verdict as the record in the repository words it."""
        return str(self.meta.get("verdict") or "")

    @property
    def counted(self) -> bool:
        """Whether this return counts as a result: every verdict but NOT ACCEPTED."""
        return self.verdict in VERDICTS and self.verdict != NOT_ACCEPTED

    @property
    def supersedes(self) -> int | None:
        value = self.fact("supersedes")
        return value if isinstance(value, int) and not isinstance(value, bool) else None

    @property
    def outcome(self) -> str:
        return str(self.meta.get("outcome") or "")

    @property
    def returned_by(self) -> str:
        return str(self.fact("returned_by") or "")

    @property
    def manifest_sha(self) -> str:
        return str(self.meta.get("manifest_sha256") or "")

    def folder(self, tree: str) -> Path | None:
        """The return's folder under ``immutable`` or ``append_only`` on this
        computer; None when no data root is set here."""
        root = data_root_or_none(self.memo.loop)
        if root is None:
            return None
        return root / memo_data_rel(self.memo, tree) / f"return_{self.k}"


def returns_dir(loop: Loop, cycle: int) -> Path:
    return loop.cycle_dir(cycle) / "returns"


def returns_of(memo: Memo) -> list[Return]:
    """The memo's return records, in order of their number."""
    found = []
    folder = returns_dir(memo.loop, memo.cycle)
    for path in sorted(folder.glob(f"{memo.id}_r*.md")) if folder.is_dir() else []:
        m = RETURN_FILE_RE.match(path.name)
        if m and m.group(1) == memo.id:
            found.append(Return(memo, int(m.group(2)), _lr.read_record(path)))
    return sorted(found, key=lambda r: r.k)


def standing_returns(memo: Memo) -> list[Return]:
    """The returns that count and that no later counted return replaces. One,
    unless two were filed without either naming the other."""
    counted = [r for r in returns_of(memo) if not r.record.error and r.counted]
    replaced = {r.supersedes for r in counted}
    return [r for r in counted if r.k not in replaced]


def live_return(memo: Memo) -> Return | None:
    """The return that stands for the memo: the one that counts and that no
    later counted return replaces. Where two stand with neither replacing
    the other (two filed at one moment from two computers), the lower number
    stands and ``loop check`` reports the other."""
    live = standing_returns(memo)
    return live[0] if live else None


#: What a return's record copies from its manifest, word for word.
COPIED = ("supersedes", "reason", "returned_by", "on_behalf_of", "date", "at_terminal", "machine",
          "verdict", "immutable", "append_only", "signed_parts", "report")


def disagreements(ret: Return) -> list[str]:
    """The lines of a return's record that say something other than its
    manifest does. Empty when they agree, and when the manifest cannot be
    read on this computer (``manifest_state`` says why)."""
    facts = ret.facts
    if facts is None:
        return []
    out = [key for key in COPIED if ret.meta.get(key) != facts.get(key)]
    if ret.meta.get("counts") != record_counts(ret.memo.loop, facts.get("counts") or {}):
        out.append("counts")
    if facts.get("memo") != ret.memo.id or facts.get("return") != ret.k \
            or facts.get("loop") != ret.memo.loop.name:
        out.append("the manifest is another return's")
    return out


def misnamed(ret: Return) -> list[str]:
    """The lines of a return's record that say which return it is (``memo``,
    ``loop``, ``cycle``, ``return``) and do not match the file's name and the
    folder it is in. Needs no data root."""
    memo = ret.memo
    said = (("memo", memo.id), ("loop", memo.loop.name), ("cycle", memo.cycle), ("return", ret.k))
    return [key for key, is_ in said
            if ret.meta.get(key) != is_ or isinstance(ret.meta.get(key), bool)]


def disagreement_sentence(ret: Return) -> str:
    """Why a return whose record was changed by hand is not acted on, or ""."""
    named = misnamed(ret)
    if named:
        return (f"the record of return {ret.k} of {ret.memo.id} says it is another return: "
                f"its line(s) {', '.join(named)} do not match the file's name "
                f"({ret.record.path.name}) and the loop and cycle whose folder it is in. A "
                "return's record is not edited by hand; put the line back as it was")
    wrong = disagreements(ret)
    if not wrong:
        return ""
    verdicts = (f" (the record says {ret.said_verdict or 'nothing'}, the manifest says "
                f"{ret.verdict})" if "verdict" in wrong else "")
    return (f"the record of return {ret.k} of {ret.memo.id} does not say what its manifest "
            f"under the data root says: {', '.join(wrong)}{verdicts}. A return's record is a "
            "copy of its manifest and is not edited by hand; put the line back as it was")


def unreadable_sentence(ret: Return) -> str:
    """Why a return whose manifest cannot be read here is not acted on, or ""."""
    state = manifest_state(ret)
    if state == "ok":
        return ""
    return (f"return {ret.k} of {ret.memo.id}: " + {
        "not here": "its manifest cannot be read, because the data root is not set on this "
                    "computer; a return is accepted, analysed and decided where its files are",
        "missing": "its manifest is not under the data root on this computer",
        "changed": "its manifest under the data root is not the one its record names (the "
                   "fingerprints differ)"}[state])


def two_standing_sentence(memo: Memo, both: list[Return]) -> str:
    numbers = " and ".join(str(r.k) for r in both)
    return (f"memo {memo.id} has returns {numbers} standing at once, and neither says it "
            f"replaces the other. Return {both[0].k}, the lower number, stands. A second "
            "return on a memo is only a corrected file and names the one it replaces "
            "(--supersedes); a person decides what becomes of the other")


FILED_AS = (RETURNED, "return not accepted")


def filed_line(ret: Return) -> dict | None:
    """The line ``murmurent loop return`` wrote in the memo's history when it
    filed this return, or None."""
    for line in ret.memo.history:
        if isinstance(line, dict) and line.get("to") in FILED_AS \
                and line.get("return") == ret.k and not isinstance(line.get("return"), bool):
            return line
    return None


def format_then_and_now(ret: Return, facts: dict) -> tuple[Any, Any, str]:
    """The assay format the return was checked against when it was filed
    (its fingerprint, from the manifest), the format the memo resolves to
    now, and a sentence when that cannot be read."""
    then = (facts.get("assay") or {}).get("sha256") if isinstance(facts.get("assay"), dict) \
        else None
    try:
        return then, _memo.format_of(ret.memo), ""
    except _af.FormatError as exc:
        return then, None, str(exc)


def recheck(ret: Return) -> list[str]:
    """Check the filed table again, against the memo's assay format and
    sample list, and compare with what the manifest says. A recorded verdict
    is a copy; this is the verdict. Empty when they agree, and when the
    manifest cannot be read on this computer (``manifest_state`` says why).

    Not covered: someone who edits the filed table itself before anyone
    signs, in a plain shell outside any session, and rewrites the manifest,
    the record and the memo's history line to match. Only the signature and
    the file permissions on the server stand against that."""
    facts = ret.facts
    if facts is None:
        return []
    memo, what = ret.memo, f"return {ret.k} of {ret.memo.id}"
    then, fmt, why = format_then_and_now(ret, facts)
    if why:
        return [f"{what}: its table cannot be checked again, because the memo's assay format "
                f"cannot be read ({why})"]
    tables = [f for f in facts.get("files") or []
              if isinstance(f, dict) and f.get("role") == "table"]
    if fmt is None:
        if tables or facts.get("verdict") != NO_TABLE:
            return [f"{what}: memo {memo.id} names no assay format, so a return of it has no "
                    f"table and the verdict {NO_TABLE}; its manifest says "
                    f"{facts.get('verdict') or 'nothing'}"]
        return []
    if fmt.sha256 != then:
        if ret.outcome and acceptance_sign(ret).valid:
            # Signed while the format was the one it was checked against. A
            # format that changes later is said beside the memo, as a note.
            return []
        return [f"{what}: the assay format {memo.assay} is not the file this return was checked "
                "against when it was filed, so its table cannot be checked again here. Put the "
                "format back as it was; or, while nobody has signed the return, file the table "
                f"again as a correction (--supersedes {ret.k} --reason ...) to have it checked "
                "against the format as it is"]
    if len(tables) != 1:
        return [f"{what}: its manifest lists {len(tables)} tables; a return files one"]
    name = Path(str(tables[0].get("path") or "")).name
    folder = ret.folder("append_only")
    own = f"{memo_data_rel(memo, 'append_only')}/return_{ret.k}/{name}"
    if tables[0].get("path") != own or folder is None or name in RESERVED:
        return [f"{what}: its manifest names a table that is not in the return's own folder"]
    table = folder / name
    if not table.is_file() or table.is_symlink():
        return [f"{what}: its table is missing under the data root"]
    if _filing.sha256_of(table) != tables[0].get("sha256"):
        return [f"{what}: its table is not the file that was returned (its fingerprint differs)"]
    samples = memo.file("samples")
    requested, _why = _af.read_sample_ids(samples) if samples else ([], "")
    try:
        check = _af.check_table(fmt.format, table, memo=memo.id, requested=requested)
    except Exception as exc:  # noqa: BLE001 - a table that cannot be checked is not relied on
        return [f"{what}: its table could not be checked again ({exc.__class__.__name__})"]
    differs = [word for word, now, said in (
        ("verdict", check.verdict, facts.get("verdict")),
        ("counts", check.counts(), facts.get("counts"))) if now != said]
    if not differs:
        return []
    verdicts = (f" (checked again it is {check.verdict}; the manifest says "
                f"{facts.get('verdict') or 'nothing'})" if "verdict" in differs else "")
    return [f"{what}: its table, checked again against the assay format and the memo's sample "
            f"list, does not give what its manifest records: {', '.join(differs)}{verdicts}. "
            "The manifest, the table or the sample list was changed after the return was "
            "filed. A verdict is what the check gives, never what a file says it was"]


def replaced_returns(memo: Memo) -> dict[int, int]:
    """The returns of a memo that a later counted return replaces: the number
    of each, and the number of the return that replaced it."""
    return {r.supersedes: r.k for r in returns_of(memo)
            if not r.record.error and r.counted and r.supersedes is not None}


def not_as_filed(ret: Return, standing: bool | None = None) -> list[str]:
    """Why a return whose record and manifest agree still cannot be relied
    on: nobody filed it with ``murmurent loop return`` (the memo's history
    has no line for it, or the line names another verdict or another
    manifest), or its table checked again does not give what its manifest
    says. Empty when the manifest cannot be read here.

    Only a return that stands for its memo has its table checked again
    (``standing``; worked out when not given). A return that a correction
    replaced, or one that was not accepted as a table, is kept as it was
    filed and nothing rests on it: its table is not read, so a format that
    changed since cannot hold up the correction that followed."""
    facts = ret.facts
    if facts is None:
        return []
    what = f"return {ret.k} of {ret.memo.id}"
    out: list[str] = []
    line = filed_line(ret)
    if line is None:
        out.append(f"{what} has no line in the memo's history. `murmurent loop return` writes "
                   "that line when it files a return, so this one was not filed by it: a "
                   "folder and a record made by hand are not a return")
    else:
        differs = [word for word, said, is_ in (
            ("the verdict", line.get("verdict"), facts.get("verdict")),
            ("the manifest's fingerprint", line.get("manifest_sha256"), ret.manifest_sha))
            if said != is_]
        if differs:
            out.append(f"{what} is not the return the memo's history says was filed: the "
                       f"history's line and the manifest differ on {' and '.join(differs)}")
    if standing is None:
        standing = any(r.k == ret.k for r in standing_returns(ret.memo))
    return out + (recheck(ret) if standing else [])


def returns_not_in_order(loop: Loop, cycle: int) -> list[str]:
    """Every reason the returns of a cycle cannot be relied on here: a
    manifest that cannot be read, a record that disagrees with its manifest
    or with its own file's name, a return nobody filed, a table that checked
    again does not give the recorded verdict, two returns standing for one
    memo. Acceptance, the pack and the decision all refuse while this is not
    empty."""
    out: list[str] = []
    for memo in _memo.memos_of(loop, cycle):
        if memo.record.error:
            continue
        both = standing_returns(memo)
        stands = {r.k for r in both}
        for ret in returns_of(memo):
            if ret.record.error:
                out.append(f"return {ret.k} of {memo.id}: {ret.record.error}")
                continue
            said = [s for s in (unreadable_sentence(ret), disagreement_sentence(ret)) if s]
            out += said or not_as_filed(ret, ret.k in stands)
        if len(both) > 1:
            out.append(two_standing_sentence(memo, both))
    return out


def manifest_state(ret: Return) -> str:
    """``ok``, ``missing``, ``changed``, or ``not here`` when this computer
    has no data root to look in."""
    folder = ret.folder("append_only")
    if folder is None:
        return "not here"
    manifest = folder / MANIFEST
    if not manifest.is_file():
        return "missing"
    return "ok" if _filing.sha256_of(manifest) == ret.manifest_sha else "changed"


def read_manifest(ret: Return) -> dict:
    folder = ret.folder("append_only")
    if folder is None:
        raise LoopError("the data root is not set on this computer, so the return's files "
                        "cannot be read here")
    try:
        return json.loads((folder / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise LoopError(f"the manifest of return {ret.k} of {ret.memo.id} could not be read "
                        f"({_lr.error_kind(exc)})") from exc


def interrupted_returns(memo: Memo) -> list[str]:
    """Return folders with no manifest: interrupted returns. Nothing reuses
    one. Paths are from the data root."""
    root = data_root_or_none(memo.loop)
    if root is None:
        return []
    numbers: set[int] = set()
    for tree in ("immutable", "append_only"):
        base = root / memo_data_rel(memo, tree)
        for path in base.iterdir() if base.is_dir() else []:
            m = RETURN_DIR_RE.match(path.name)
            if m and path.is_dir():
                numbers.add(int(m.group(1)))
    append = root / memo_data_rel(memo, "append_only")
    return [f"{memo_data_rel(memo, 'append_only')}/return_{k}" for k in sorted(numbers)
            if not (append / f"return_{k}" / MANIFEST).is_file()]


# --------------------------------------------------------------------------
# Acceptance: the signature on a return
# --------------------------------------------------------------------------

def acceptance_fingerprint(ret: Return) -> str:
    """What the signature on a return covers: its manifest, its verdict and
    the outcome chosen (with the reason given for it)."""
    return _lr.sha_text(_lr.canonical({
        "memo": ret.memo.id, "return": ret.k, "manifest_sha256": ret.manifest_sha,
        "verdict": ret.verdict, "outcome": ret.outcome,
        "outcome_reason": _lr.norm_text(str(ret.meta.get("outcome_reason") or "")),
    }))


def may_sign(ret: Return, outcome: str, *, today: bool = False) -> tuple[list[str], str]:
    """Who may sign ``outcome`` on this return, and the words for them. With
    ``today``, only those who are members of the project's record as it is
    now: asked at the moment of signing. A signature already made by someone
    who has since left the project still stands."""
    loop, memo = ret.memo.loop, ret.memo
    members = list(loop.signers if today else loop.designated)
    if outcome == ADMITTED:
        barred = {_lr.handle_key(memo.assignee), _lr.handle_key(ret.returned_by)}
        return ([m for m in members if _lr.handle_key(m) not in barred],
                "a second designated member: one who neither did the work nor filed the return")
    if loop.self_accept:
        return members, "a designated member of the loop"
    return ([m for m in members if not memo.is_assignee(m)],
            "a designated member who is not the person the memo was for")


def acceptance_sign(ret: Return) -> Sign:
    if ret.outcome not in MAY_BE:
        return Sign(False, why="no outcome chosen")
    if misnamed(ret) or disagreements(ret):
        # A record typed over after it was signed: what was signed is no
        # longer what the record says, whichever line was changed.
        return Sign(False, why="not a signature that holds: " + disagreement_sentence(ret))
    if ret.verdict not in MAY_BE[ret.outcome]:
        return Sign(False, why=f"a return with the verdict {ret.verdict} cannot be {ret.outcome}")
    may, who = may_sign(ret, ret.outcome)
    return _lr.check_stamp(ret.meta, acceptance_fingerprint(ret), may, who)


def outcome_of(memo: Memo) -> tuple[str, list[str]]:
    """What the memo's returns make of it: ``returned``, one of the three
    outcomes, or "" when nothing that counts has come back. Worked out from
    the return records and their signatures, never from a status word."""
    ret = live_return(memo)
    if ret is None:
        return "", []
    notes = []
    if ret.supersedes:
        notes.append(f"return {ret.k} replaces return {ret.supersedes}: "
                     f"{ret.meta.get('reason') or 'no reason recorded'}")
    here = manifest_state(ret)
    if here in ("missing", "changed"):
        notes.append(f"the manifest of return {ret.k} is {here} under the data root on this "
                     "computer; the return does not stand until that is explained")
        return "", notes
    if ret.outcome:
        sign = acceptance_sign(ret)
        if sign.valid:
            return ret.outcome, notes
        notes.append(f"return {ret.k} says {ret.outcome}, and that is {sign.why}")
    return RETURNED, notes


def signed_parts_then(memo: Memo) -> dict | None:
    """What the memo's signature covered when a result came back: the parts
    (``memo``, ``format``, ``design``) that a return of the memo recorded and
    whose fingerprint is the one in the memo's signature. A correction filed
    after the assay format changed records the parts as they were by then,
    which are no longer the ones signed, so every return is looked at and not
    only the standing one. None when no return recorded the parts signed."""
    signed = str(memo.meta.get(_ops.STAMP_KEYS[2]) or "")
    for ret in returns_of(memo):
        then = None if ret.record.error else ret.fact("signed_parts")
        if signed and isinstance(then, dict) and _lr.sha_text(_lr.canonical(then)) == signed:
            return then
    return None


def changed_since_return(memo: Memo) -> list[str] | None:
    """Which of the parts a memo's signature covers (``memo``, ``format``,
    ``design``) differ now from what was recorded as signed when a result
    came back. None when no return recorded what the signature covers."""
    then = signed_parts_then(memo)
    if then is None:
        return None
    now = _memo.memo_parts(memo)
    return [key for key in ("memo", "format", "design") if now.get(key) != then.get(key)]


# --------------------------------------------------------------------------
# The identifier scan and the report
# --------------------------------------------------------------------------

def scan_identifiers(table: Path | None, names: list[str], report_text: str,
                     samples: Path | None) -> list[str]:
    """Where one of the three identifier shapes appears: every text cell of
    the table, the file names, the report and the sample list. Each finding
    says what kind and where. It never repeats the text that matched."""
    found: list[str] = []

    def look(text: str, where: str) -> None:
        for label in _memo.identifier_shapes(text):
            found.append(f"{_memo.IDENTIFIER_NAMES.get(label, label)} in {where}")

    for name in names:
        look(name, "a file name")
    for what, path in (("the table", table), ("the sample list", samples)):
        if path is None or not Path(path).is_file():
            continue
        header, rows, why = _af.read_table(Path(path))
        if why:
            look(Path(path).read_bytes().decode("utf-8", errors="replace"), what)
            continue
        for i, cell in enumerate(header):
            look(cell, f"{what}, line 1, column {i + 1}")
        for line, cells in rows:
            for i, cell in enumerate(cells):
                if cell:
                    column = header[i] if i < len(header) and header[i] else str(i + 1)
                    look(cell, f"{what}, line {line}, column {column}")
    for n, line in enumerate(report_text.splitlines(), start=1):
        look(line, f"the report, line {n}")
    return found


_HEADING = re.compile(r"^#{1,6}[ \t]+(.+?)[ \t#]*$", re.M)


def split_report(text: str) -> tuple[str, str]:
    """The report's two parts: "Deviations and observations" and "Reading".
    Both headings are required, in that order, so that the second can be held
    back from the first context pack."""
    marks = [(m.start(), m.end(), m.group(1).strip().casefold()) for m in _HEADING.finditer(text)]
    first = next((m for m in marks if m[2] == DEVIATIONS_HEADING.casefold()), None)
    second = next((m for m in marks if m[2] == READING_HEADING.casefold()), None)
    if first is None or second is None or second[0] < first[0]:
        raise LoopError(
            f"the report needs two sections, in this order: a heading \"{DEVIATIONS_HEADING}\" "
            "(what differed from the agreed protocol, what was seen at the bench) and a "
            f"heading \"{READING_HEADING}\" (what you think the result shows and how far you "
            "trust it). The second is kept apart until the analysis is written.")
    deviations = text[first[1]:second[0]].strip()
    reading = text[second[1]:].strip()
    if not deviations:
        raise LoopError(f"the report's section \"{DEVIATIONS_HEADING}\" is empty; write "
                        "\"none\" if nothing differed")
    if not reading:
        raise LoopError(f"the report's section \"{READING_HEADING}\" is empty")
    return deviations + "\n", reading + "\n"


def gather_originals(originals: list[Path],
                     left_out: list[str] | None = None) -> list[tuple[Path, str]]:
    """Every file to file under ``immutable``, with the name it keeps there.
    A folder is taken whole, its sub-folders kept, apart from any working
    file an interrupted copy left in it (``filing.is_working_name``); each
    one left out is added to ``left_out``, by its place in the folder. A
    link, to a file or to a folder, anywhere in what was named is a refusal:
    what is behind it would be left out or filed from somewhere else."""
    out: list[tuple[Path, str]] = []
    for given in originals:
        given = Path(given)
        if given.is_symlink():
            raise LoopError(f"{given} is a link; name the file or folder itself")
        if given.is_file():
            if _filing.is_working_name(given.name):
                raise LoopError(f"{given.name} is the working name of a copy that was never "
                                "finished, not a file that was filed; it is not an original")
            out.append((given, given.name))
        elif given.is_dir():
            inside: list[Path] = []
            # os.walk does not go through a linked folder; it lists it, and it is refused.
            for folder, folders, files in os.walk(given):
                for name in sorted(folders + files):
                    path = Path(folder) / name
                    if path.is_symlink():
                        raise LoopError(
                            f"{given} holds a link ({path.relative_to(given).as_posix()}); "
                            "originals are files and folders, not links. Nothing was filed")
                    if name in files:
                        # A working file left behind by an interrupted copy is never data.
                        if _filing.is_working_name(name):
                            if left_out is not None:
                                left_out.append(f"{given.name}/"
                                                f"{path.relative_to(given).as_posix()}")
                        else:
                            inside.append(path)
            inside.sort()
            if not inside:
                raise LoopError(f"the folder {given} is empty")
            out += [(p, f"{given.resolve().name}/{p.relative_to(given).as_posix()}")
                    for p in inside]
        else:
            raise LoopError(f"the original {given} is not there")
    names = [name for _src, name in out]
    twice = sorted({n for n in names if names.count(n) > 1})
    if twice:
        raise LoopError("two originals would be filed under one name "
                        f"({len(twice)} such name{'s' if len(twice) != 1 else ''}); nothing in a "
                        "return is ever replaced, so give them different names or folders")
    return out


# --------------------------------------------------------------------------
# Filing a return
# --------------------------------------------------------------------------

@dataclass
class Filed:
    """What ``file_return`` did."""

    memo: Memo
    k: int
    verdict: str
    check: _af.TableCheck | None
    record: Path
    immutable_rel: str
    append_rel: str
    state: str
    slack: str
    notes: list[str] = field(default_factory=list)


_residency = _lr.residency


def _take_number(root: Path, memo: Memo) -> tuple[int, Path, Path]:
    """Take the next return number by creating ``return_<k>/`` in both
    trees. Creating a folder succeeds for one process only, so two returns
    filed at once get different numbers."""
    bases = [root / memo_data_rel(memo, tree) for tree in ("immutable", "append_only")]
    for base in bases:
        base.mkdir(parents=True, exist_ok=True)
    taken = [int(m.group(1)) for base in bases for p in base.iterdir()
             if (m := RETURN_DIR_RE.match(p.name))]
    taken += [r.k for r in returns_of(memo)]
    k = max(taken, default=0) + 1
    while True:
        try:
            os.mkdir(bases[0] / f"return_{k}")
        except FileExistsError:
            k += 1
            continue
        try:
            os.mkdir(bases[1] / f"return_{k}")
        except FileExistsError:
            k += 1          # the folder made above stays: an interrupted return
            continue
        return k, bases[0] / f"return_{k}", bases[1] / f"return_{k}"


def _filed_meanwhile(root: Path, memo: Memo, k: int, supersedes: int | None) -> int | None:
    """The number of a return below ``k`` that stands under the data root
    (it has a manifest, it counts, nothing replaced it) and that the return
    being filed does not replace. None when there is none."""
    base = root / memo_data_rel(memo, "append_only")
    standing: dict[int, dict] = {}
    for path in base.iterdir() if base.is_dir() else []:
        m = RETURN_DIR_RE.match(path.name)
        if not m or int(m.group(1)) >= k or not (path / MANIFEST).is_file():
            continue
        try:
            found = json.loads((path / MANIFEST).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(found, dict) and found.get("verdict") in VERDICTS \
                and found.get("verdict") != NOT_ACCEPTED:
            standing[int(m.group(1))] = found
    replaced = {f.get("supersedes") for f in standing.values()} | {supersedes}
    live = sorted(n for n in standing if n not in replaced)
    return live[0] if live else None


def _file(src: Path, dest: Path, root: Path, role: str) -> dict[str, Any]:
    """Create ``dest`` as a checked copy of ``src``. Asks for the copy to be
    read-only, which some network filesystems ignore; the rule that nothing
    is replaced does not depend on it."""
    digest = _filing.file_new(src, dest, read_only=True)
    return {"role": role, "path": dest.relative_to(root).as_posix(), "sha256": digest,
            "bytes": dest.stat().st_size}


def _file_text(text: str, dest: Path, root: Path, role: str) -> dict[str, Any]:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("x", encoding="utf-8") as handle:
        handle.write(text)
    try:
        dest.chmod(0o444)
    except OSError:
        pass        # read-only is a courtesy; see _file
    return {"role": role, "path": dest.relative_to(root).as_posix(),
            "sha256": _filing.sha256_of(dest), "bytes": dest.stat().st_size}


def record_counts(loop: Loop, counts: dict[str, int]) -> Any:
    """The counts a return's record may hold in the repository. For a
    protected project none: a count under six may not be written out, and
    withholding only the small ones leaves them to be worked out from the
    totals beside them (requested less returned, say). So the record of a
    protected project holds the verdict and no count; the counts are in the
    manifest under the data root."""
    return WITHHELD if loop.project.protected else dict(counts)


def _yaml(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def _record_text(memo: Memo, k: int, manifest: dict, manifest_sha: str, deviations: str) -> str:
    loop = memo.loop
    standard = loop.project.sensitivity == "standard"
    lines = [
        "---", f"memo: {memo.id}", f"loop: {loop.name}", f"cycle: {memo.cycle}", f"return: {k}",
        f"supersedes: {_yaml(manifest['supersedes'])}", f"reason: {_yaml(manifest['reason'])}",
        f"returned_by: {_yaml(manifest['returned_by'])}",
        f"on_behalf_of: {_yaml(manifest['on_behalf_of'])}",
        f"date: {_yaml(manifest['date'])}", f"at_terminal: {_yaml(manifest['at_terminal'])}",
        f"machine: {_yaml(manifest['machine'])}",
        f"verdict: {manifest['verdict']}",
        f"counts: {_yaml(record_counts(loop, manifest['counts']))}",
        f"immutable: {manifest['immutable']}", f"append_only: {manifest['append_only']}",
        f"manifest_sha256: {manifest_sha}",
        f"signed_parts: {_yaml(manifest['signed_parts'])}",
        f"report: {_yaml(manifest['report'])}",
        "outcome: ''", "outcome_reason: ''", _ops.EMPTY_STAMP.rstrip("\n"), "---", "",
        f"# Return {k} of memo {memo.id}: {manifest['verdict']}", "",
    ]
    if standard:
        lines += ["Files, by their fingerprint (SHA-256). Paths are from the data root.", ""]
        lines += [f"- `{f['path']}` ({f['role']}): `{f['sha256']}`" for f in manifest["files"]]
        lines += ["", f"## {DEVIATIONS_HEADING}", "",
                  deviations.strip() or "No report was returned.", ""]
        if manifest["report"].get("reading_sha256"):
            lines += [f"## {READING_HEADING}", "",
                      "Kept under the data root and out of the first context pack, so that the "
                      "analysis is written without sight of it. Its fingerprint is in the "
                      "`report` line above.", ""]
    else:
        lines += [f"Project '{loop.project.name}' is {loop.project.sensitivity}: this record "
                  "holds the return's fingerprint, verdict and counts. The files, their names "
                  "and the report's text stay under the data root.", ""]
    return "\n".join(lines)


def file_return(memo: Memo, table: Path | None, *, by: str, originals: list[Path] | None = None,
                report: Path | None = None, supersedes: int | None = None,
                reason: str = "") -> Filed:
    """File what came back for ``memo``. The steps are the plan's, in order.
    One return at a time for a memo in this copy of the repository: a second
    command waits for the first, and then sees its return."""
    with _ops.locked(memo.record.path, "return"):
        fresh = _memo.get_memo(memo.loop, memo.id)
        return _file_return(fresh, table, by=by, originals=originals, report=report,
                            supersedes=supersedes, reason=reason)


def _file_return(memo: Memo, table: Path | None, *, by: str, originals: list[Path] | None,
                 report: Path | None, supersedes: int | None, reason: str) -> Filed:
    loop = memo.loop
    reason = " ".join(str(reason or "").split())

    # 1. The memo's state, before anything is read or copied.
    state = _memo.memo_state(memo)
    design_sign = _lr.design_sign(loop, _lr.design_of(loop, memo.cycle))
    if not design_sign.valid:
        raise LoopError(f"the design of cycle {memo.cycle} is {design_sign.why}. Nothing is "
                        "returned, analysed or decided while the design's signature is broken: "
                        f"`murmurent loop approve {loop.name} --design`")
    standing = live_return(memo)
    if supersedes is not None:
        if state.state != RETURNED or standing is None or standing.k != supersedes:
            raise LoopError(
                f"--supersedes {supersedes}: a return is replaced only while it is the memo's "
                f"standing return and nobody has signed it. Memo {memo.id} is {state.label}"
                + (f" and its standing return is {standing.k}" if standing else ""))
        if not reason:
            raise LoopError("a corrected file says why it replaces the earlier one (--reason)")
        _memo.refuse_identifiers(reason, "the reason")
        # A correction is filed while the memo's signature does not hold only
        # when what changed is the assay format or the design. A correction
        # does not stand in for signing a memo that was itself changed.
        changed = _memo.not_as_signed(memo)
        if changed:
            raise LoopError(f"nothing was filed. {changed}")
    elif state.state == RETURNED or (standing is not None and not state.final):
        raise LoopError(
            f"memo {memo.id} already has a return standing (return {standing.k if standing else '?'}"
            "). A second return on "
            "the same memo is only a corrected file: say which return it replaces and why "
            "(--supersedes <k> --reason ...). A repeat of the bench work is a new memo "
            "(`murmurent loop memo new --repeat-of`).")
    elif state.state not in (_memo.AGREED, _memo.IN_PROGRESS):
        raise LoopError(f"memo {memo.id} is {state.label}; a result is returned to a memo that "
                        "is agreed or in progress")
    if not state.signed.valid and supersedes is None:
        raise LoopError(f"memo {memo.id} is {state.state} and its signature no longer holds "
                        f"({state.signed.why}); it is signed again before a result is returned")

    # 2. The project (read with the loop: no record or no sensitivity is a
    #    refusal there), the data root, and where protected data may be filed.
    root = _lr.data_root_set(loop.env)
    _residency(loop, root)

    # 3. Who is returning it.
    if not (memo.is_assignee(by) or loop.is_designated(by)):
        raise LoopError(f"a result is returned by the person the memo was for ({memo.assignee}) "
                        f"or by a designated member for them; you are {_lr.at(by)}")

    # What was handed over. Nothing of it is printed before the scan below.
    fmt = _memo.format_of(memo)
    if fmt is not None and table is None:
        raise LoopError(f"memo {memo.id} returns a table in the format {memo.assay}; give the "
                        "table's file")
    if fmt is None and table is not None:
        raise LoopError(f"memo {memo.id} names no assay format, so a table cannot be checked; "
                        "return its files with --original and leave the table out")
    if table is not None:
        table = Path(table)
        if not table.is_file() or table.is_symlink():
            raise LoopError("the table is not a file that is there")
        if table.name in RESERVED:
            raise LoopError(f"a returned table may not be called {table.name}; rename it")
        why = _af.not_text(table)
        if why:
            raise LoopError(
                f"nothing was filed. The table {why}. Its cells cannot be read, so they cannot "
                "be checked against the format or looked through for personal identifiers. In "
                "a spreadsheet choose \"CSV UTF-8\" when saving, and return that file.")
    left_out: list[str] = []
    to_file = gather_originals([Path(p) for p in (originals or [])], left_out)
    if fmt is None and not to_file:
        raise LoopError(f"memo {memo.id} has no table to return, so it returns at least one "
                        "original file (--original)")
    deviations = reading = report_text = ""
    if report is not None:
        try:
            report_text = Path(report).read_text(encoding="utf-8-sig")
        except (OSError, UnicodeDecodeError) as exc:
            raise LoopError(f"the report could not be read ({exc.__class__.__name__})") from exc
    samples = memo.file("samples")

    # 4. The identifier scan, before any of it is printed.
    names = [name for _src, name in to_file] + ([table.name] if table else []) \
        + ([Path(report).name] if report else [])
    shapes = scan_identifiers(table, names, report_text, samples)
    if shapes and not loop.project.protected:
        listed = "\n  ".join(shapes[:20])
        more = f"\n  and {len(shapes) - 20} more" if len(shapes) > 20 else ""
        raise LoopError(
            f"nothing was filed. Project '{loop.project.name}' is {loop.project.sensitivity}, "
            "not protected, and what was handed over holds what looks like a personal "
            f"identifier:\n  {listed}{more}\nThis is a check for three shapes of number, not "
            "a test for patient information. Remove them, or if the project does hold such "
            "data its record must say `sensitivity: protected`.")
    if report is not None:
        deviations, reading = split_report(report_text)

    # 5. The table against its format. This never refuses: it gives a verdict.
    check = None
    if fmt is not None:
        requested, _why = _af.read_sample_ids(samples) if samples else ([], "")
        check = _af.check_table(fmt.format, table, memo=memo.id, requested=requested)
    verdict = check.verdict if check else NO_TABLE
    counts = check.counts() if check else {"originals": len(to_file)}

    # 6. Take the next number by creating its folder in both trees, then
    #    create every file in it. Nothing is ever replaced.
    k, immutable_dir, append_dir = _take_number(root, memo)
    # Another computer may have filed a return for this memo since this copy
    # of the repository last heard of one. The data root is what both share,
    # so it decides: the lower number stands, and this one stops here. Its
    # folder has no manifest, which is what "nothing uses it" means.
    other = _filed_meanwhile(root, memo, k, supersedes)
    if other:
        raise LoopError(
            f"nothing was filed. Return {other} of memo {memo.id} is under the data root and "
            "this copy of the repository has no record of it: it was filed from another "
            "computer, or its record has not been pulled here. The lower number stands. Get "
            f"its record (`git pull`), then file this one as a correction of it "
            f"(--supersedes {other} --reason ...) if that is what it is. The folder return_{k} "
            "made for this attempt holds nothing and has no manifest, so nothing uses it.")
    files: list[dict[str, Any]] = []
    try:
        for src, name in to_file:
            files.append(_file(src, immutable_dir / name, root, "original"))
        if table is not None:
            files.append(_file(table, append_dir / table.name, root, "table"))
        if samples is not None and samples.is_file():
            files.append(_file(samples, append_dir / SAMPLES_AS_SIGNED, root, "sample list"))
        if report is not None:
            files.append(_file_text(deviations, append_dir / REPORT_DEVIATIONS, root,
                                    "report: deviations and observations"))
            files.append(_file_text(reading, append_dir / REPORT_READING, root,
                                    "report: reading"))
        on_behalf = "" if memo.is_assignee(by) else memo.assignee
        by_role = {f["role"]: f["sha256"] for f in files}
        manifest: dict[str, Any] = {
            "memo": memo.id, "loop": loop.name, "project": loop.project.name,
            "cycle": memo.cycle, "return": k, "supersedes": supersedes, "reason": reason,
            "returned_by": _lr.at(by), "on_behalf_of": on_behalf, "date": _ops.today(),
            "at_terminal": _ops.at_terminal(), "machine": socket.gethostname(),
            "verdict": verdict, "counts": counts,
            "immutable": immutable_dir.relative_to(root).as_posix(),
            "append_only": append_dir.relative_to(root).as_posix(),
            "assay": ({"name": fmt.name, "source": fmt.source, "sha256": fmt.sha256}
                      if fmt else None),
            "signed_parts": _memo.memo_parts(memo),
            "memo_signed": {"by": state.signed.by, "on": state.signed.date,
                            "holds": state.signed.valid},
            "report": {"deviations_sha256": by_role.get("report: deviations and observations", ""),
                       "reading_sha256": by_role.get("report: reading", "")},
            "check": check.to_dict(show_values=not loop.project.protected) if check else None,
            "identifier_shapes": len(shapes),
            "files": files,
        }
        # 7. The manifest, last. A return folder without one is an interrupted return.
        _file_text(json.dumps(manifest, indent=1, ensure_ascii=False) + "\n",
                   append_dir / MANIFEST, root, "manifest")
    except (_filing.AlreadyFiled, OSError) as exc:
        why = _lr.error_kind(exc) if isinstance(exc, OSError) \
            else f"{exc.__class__.__name__}: {exc}"
        raise LoopError(
            f"the return was interrupted ({why}). The folder "
            f"return_{k} has no manifest, so nothing uses it; it is left as it is. Running the "
            "command again takes the next number.") from exc
    manifest_sha = _filing.sha256_of(append_dir / MANIFEST)

    # 8. The record in the repository, the notebook, the history, Slack.
    notes: list[str] = []
    if left_out:
        notes.append(f"{len(left_out)} file(s) inside a folder of originals were left out: each "
                     "has the working name of a copy that was never finished, which is not a "
                     "file that was ever filed"
                     + ("" if loop.project.sensitivity != "standard"
                        else " (" + ", ".join(_af.printable(n) for n in left_out[:10])
                        + (", ..." if len(left_out) > 10 else "") + ")"))
    record = returns_dir(loop, memo.cycle) / f"{memo.id}_r{k}.md"
    _ops.write_new(record, _record_text(memo, k, manifest, manifest_sha, deviations))
    notes += _note_in_notebook(loop, memo.cycle)
    before = state.state
    if before == _memo.AGREED:
        _ops.add_history(memo.record.path, _ops.history_line(
            by, _memo.IN_PROGRESS, note="started by its return", on_behalf_of=on_behalf))
    _ops.add_history(memo.record.path, _ops.history_line(
        by, RETURNED if verdict != NOT_ACCEPTED else "return not accepted",
        verdict=verdict, on_behalf_of=on_behalf, supersedes=supersedes,
        manifest_sha256=manifest_sha, **{"return": k}))
    after = RETURNED if verdict != NOT_ACCEPTED else (
        RETURNED if supersedes is not None else _memo.IN_PROGRESS)
    slack = (_memo.notify(loop, memo.id, after, by) if after != before
             else "Slack: nothing posted (the memo's state did not change)")
    return Filed(memo, k, verdict, check, record, manifest["immutable"], manifest["append_only"],
                 after, slack, notes)


def _note_in_notebook(loop: Loop, cycle: int) -> list[str]:
    """A cycle whose first result has come back is running, not planned."""
    exp = loop.experiment_dir(cycle)
    notebook = exp / "notebook.md" if exp else None
    if notebook is None or not notebook.is_file():
        return ["the cycle's notebook.md was not found, so its status was not updated"]

    def change(meta: dict) -> None:
        if meta.get("status") in (None, "", "planned"):
            meta["status"] = "running"
    try:
        _ops.rewrite(notebook, change)
    except (LoopError, OSError, StopIteration) as exc:
        return [f"the cycle's notebook.md could not be updated ({exc.__class__.__name__})"]
    return []


# --------------------------------------------------------------------------
# Accepting a return
# --------------------------------------------------------------------------

def to_accept(memo: Memo, by: str, outcome: str = ACCEPTED, reason: str = "") -> Return:
    """Check that ``by`` may sign ``outcome`` on the memo's standing return."""
    loop = memo.loop
    if outcome not in MAY_BE:
        raise LoopError(f"the outcome must be one of {', '.join(MAY_BE)}")
    design_sign = _lr.design_sign(loop, _lr.design_of(loop, memo.cycle))
    if not design_sign.valid:
        raise LoopError(f"the design of cycle {memo.cycle} is {design_sign.why}; a return is "
                        "not accepted while the design's signature is broken")
    state, notes = outcome_of(memo)
    ret = live_return(memo)
    if ret is None or not state:
        raise LoopError(f"memo {memo.id} has no return to accept"
                        + (": " + "; ".join(notes) if notes else ""))
    if state != RETURNED:
        raise LoopError(f"memo {memo.id} is already {state}")
    # What is signed is the manifest. It must be readable here, the record
    # must say what it says, and only one return may stand.
    for why in (unreadable_sentence(ret), disagreement_sentence(ret), *not_as_filed(ret)):
        if why:
            raise LoopError(f"not signed: {why}")
    both = standing_returns(memo)
    if len(both) > 1:
        raise LoopError("not signed: " + two_standing_sentence(memo, both))
    changed = _memo.not_as_signed(memo)
    if changed:
        raise LoopError(f"not signed: {changed}")
    if ret.verdict not in MAY_BE[outcome]:
        can = [o for o, verdicts in MAY_BE.items() if ret.verdict in verdicts]
        raise LoopError(f"return {ret.k} of {memo.id} has the verdict {ret.verdict}; it can be "
                        f"{' or '.join(can)}, not {outcome}")
    reason = " ".join(str(reason or "").split())
    if outcome == ADMITTED and not reason:
        raise LoopError("admitting a failed run needs a written reason (--reason)")
    if outcome == CLOSED_FAILED and ret.verdict == NO_TABLE and not reason:
        raise LoopError("closing work with no table as failed needs a written reason (--reason)")
    _memo.refuse_identifiers(reason, "the reason")
    may, who = may_sign(ret, outcome, today=True)
    if _lr.handle_key(by) not in {_lr.handle_key(m) for m in may}:
        extra = ("" if outcome == ADMITTED or loop.self_accept else
                 " (a loop for one researcher sets `self_accept: true`, which the lead signs)")
        raise LoopError(f"this is signed by {who}, and a member of the project today; "
                        f"{loop.you_are(by)}{extra}")
    return ret


def accept(memo: Memo, by: str, outcome: str = ACCEPTED, reason: str = "") -> tuple[Return, str]:
    """Sign the memo's standing return with ``outcome``."""
    ret = to_accept(memo, by, outcome, reason)
    reason = " ".join(str(reason or "").split())

    def change(meta: dict) -> None:
        meta["outcome"] = outcome
        meta["outcome_reason"] = reason
    _ops.rewrite(ret.record.path, change)
    fresh = Return(memo, ret.k, _lr.read_record(ret.record.path))
    _ops.stamp(fresh.record.path, by, acceptance_fingerprint(fresh))
    _ops.add_history(memo.record.path, _ops.history_line(by, outcome, **{"return": ret.k}))
    if outcome == CLOSED_FAILED:
        add_to_breaks(memo, ret, by, reason)
    return fresh, _memo.notify(memo.loop, memo.id, outcome, by)


def add_to_breaks(memo: Memo, ret: Return, by: str, reason: str) -> Path:
    """Add a row to the project's record of defects. Lines are only ever
    added to that file."""
    from .project_starter import FAILURES
    path = memo.loop.repo / BREAKS_FILE
    cell = (reason or "to be filled in").replace("|", "/")
    row = (f"| {_ops.today()} | The run for memo {memo.id} of loop {memo.loop.name} failed "
           f"(return {ret.k}) | `murmurent loop return` gave FAILED RUN against the assay "
           f"format {memo.assay or 'none'}; closed as failed by {_lr.at(by)} | {cell} |\n")
    if not path.exists():
        path.write_text(FAILURES, encoding="utf-8")
    text = path.read_text(encoding="utf-8")
    with path.open("a", encoding="utf-8") as handle:
        handle.write(("" if text.endswith("\n") else "\n") + row)
    return path


# --------------------------------------------------------------------------
# The returns of a cycle against their rules
# --------------------------------------------------------------------------

RETURN_FIELDS = ("memo", "return", "verdict", "manifest_sha256", "returned_by", "date",
                 "immutable", "append_only")


def check_returns(loop: Loop, cycle: int) -> list[_lr.Finding]:
    out: list[_lr.Finding] = []
    folder = returns_dir(loop, cycle)
    memos = {m.id: m for m in _memo.memos_of(loop, cycle)}
    for path in sorted(folder.iterdir()) if folder.is_dir() else []:
        where = loop.rel(path)
        m = RETURN_FILE_RE.match(path.name)
        if not m:
            out.append(_lr.problem(where, "the file's name is not a return's "
                                          "(one looks like C02-T1_r1.md)"))
            continue
        if m.group(1) not in memos:
            out.append(_lr.problem(where, f"there is no memo {m.group(1)} in this cycle"))
    for memo in memos.values():
        if memo.record.error:
            continue
        returns = returns_of(memo)
        both = standing_returns(memo)
        stands = {r.k for r in both}
        for ret in returns:
            out += _check_return(loop, ret, ret.k in stands)
        for was, now in sorted(replaced_returns(memo).items()):
            out.append(_lr.note(loop.rel(memo.record.path),
                                f"return {was} was replaced by return {now}, a correction. It "
                                "is kept as it was filed and nothing rests on it; its table is "
                                "not checked again"))
        if len(both) > 1:
            out.append(_lr.problem(loop.rel(both[-1].record.path),
                                   two_standing_sentence(memo, both)))
        try:
            for rel in interrupted_returns(memo):
                out.append(_lr.note(loop.rel(memo.record.path),
                                    f"{rel} has no manifest: an interrupted return. Nothing "
                                    "uses it, and the next return takes the next number"))
        except LoopError:
            pass
    return out


def _check_return(loop: Loop, ret: Return, standing: bool | None = None) -> list[_lr.Finding]:
    where = loop.rel(ret.record.path)
    if ret.record.error:
        return [_lr.problem(where, ret.record.error)]
    out: list[_lr.Finding] = []
    meta = ret.meta
    missing = [k for k in RETURN_FIELDS if meta.get(k) in (None, "")]
    if missing:
        out.append(_lr.problem(where, "missing: " + ", ".join(missing)))
    if ret.said_verdict not in VERDICTS:
        out.append(_lr.problem(where, f"`verdict` must be one of {', '.join(VERDICTS)}"))
    state = manifest_state(ret)
    if state == "missing":
        out.append(_lr.problem(where, "its manifest is not under the data root on this computer "
                                      f"({meta.get('append_only')}/{MANIFEST})"))
    elif state == "changed":
        out.append(_lr.problem(where, "its manifest under the data root is not the one this "
                                      "record names (the fingerprints differ)"))
    elif state == "not here":
        out.append(_lr.note(where, "its files were not checked: no data root on this computer"))
    else:
        out += [_lr.problem(where, p) for p in files_problems(ret)]
    if loop.project.sensitivity != "standard":
        text = "\n".join(line for line in ret.record.body.splitlines()
                         if line.strip() and not line.startswith("# "))
        if f"## {DEVIATIONS_HEADING}".casefold() in text.casefold() or "sha256" in text.casefold() \
                or "`" in text:
            out.append(_lr.problem(where, f"project '{loop.project.name}' is "
                                          f"{loop.project.sensitivity}: a return's record holds "
                                          "its fingerprint, verdict and counts, and no file "
                                          "names or report text"))
    if loop.project.protected and meta.get("counts") != WITHHELD:
        out.append(_lr.problem(where, "a protected project's record holds the verdict and no "
                                      "counts (a small count could be worked out from the "
                                      "totals); its `counts` line must read: " + WITHHELD))
    wrong = disagreement_sentence(ret)
    if wrong:
        out.append(_lr.problem(where, wrong))
    elif state == "ok":
        out += [_lr.problem(where, p) for p in not_as_filed(ret, standing)]
    if ret.outcome:
        sign = acceptance_sign(ret)
        if not sign.valid:
            out.append(_lr.problem(where, f"it says {ret.outcome}, and that is {sign.why}"))
    elif any(str(meta.get(k) or "").strip() for k in _ops.STAMP_KEYS):
        out.append(_lr.problem(where, "it carries a signature and no outcome"))
    return out


def files_problems(ret: Return) -> list[str]:
    """Every file the manifest lists, against its fingerprint, on this
    computer. Sentences name a file by its role and number, not by its name
    or content."""
    try:
        manifest = read_manifest(ret)
    except LoopError as exc:
        return [str(exc)]
    root = data_root_or_none(ret.memo.loop)
    out = []
    for i, entry in enumerate(manifest.get("files") or [], start=1):
        path = root / str(entry.get("path") or "")
        what = f"file {i} of return {ret.k} ({entry.get('role')})"
        if not path.is_file():
            out.append(f"{what} is missing under the data root")
        elif _filing.sha256_of(path) != entry.get("sha256"):
            out.append(f"{what} is not the file that was returned (its fingerprint differs)")
    return out


__all__ = ["Return", "Filed", "file_return", "accept", "to_accept", "outcome_of",
           "changed_since_return", "check_returns", "live_return", "returns_of",
           "interrupted_returns", "read_manifest", "files_problems", "split_report"]

