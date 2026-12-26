"""
Purpose: Read the records of a lab-in-the-loop project and say what state
         they are in. A loop is a project's question worked in repeated
         cycles of design, make, test and analyze; its records are markdown
         files with YAML front matter under ``loops/<loop>/`` in the
         project's code repository. This module finds them, works out the
         fingerprint each signature covers, tells a valid signature from a
         broken one, and checks the loop record and each cycle's design.
         Memos, returns and decisions are read by ``loop_memo``,
         ``loop_return`` and ``loop_pack``, which build on this one.
Author: Timothy Wu (with Claude Code)
Date: 2026-12-25
Input: A repository folder, a loop's name, and the project's record in the
       lab records repository.
Output: :class:`Loop` (a loop with its project), fingerprints,
        :class:`Sign` (the state of one signature), and lists of
        :class:`Finding` from the checks. Nothing here writes a file.

A signature is the three stamp lines murmurent already uses (``approved_by``,
``approved``, ``approved_hash``). The hash is the SHA-256 of the record's
named fields as parsed, its text, and the fingerprint of every file it points
at, so re-saving a file does not break it and changing what was signed does.
A record's own ``status`` word is never read. Plan: ``docs/lab_loop_plan.md``.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import assay_format as _af
from . import sensitivity as _sens

LOOPS_DIR = "loops"
LOOP_FILE = "loop.md"
DESIGN_FILE = "design.md"
ANALYSIS_FILE = "analysis.md"
DECISION_FILE = "decision.md"
PLAN = "docs/lab_loop_plan.md"

KINDS = ("hypothesis", "selection")
INVOLVEMENT = ("people_led", "shared")
#: Described in the plan and not built. A record may not claim it.
INVOLVEMENT_NOT_BUILT = ("model_driven",)
AUDIT_VERDICTS = ("Pass", "Questions", "Reject")

NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")
CYCLE_DIR_RE = re.compile(r"^cycle_(\d{2,})$")

#: The fields of ``loop.md`` the lead's signature covers.
LOOP_FIELDS = ("loop", "project", "kind", "question", "designated_members", "involvement",
               "self_accept", "max_cycles", "max_repeats", "budget", "stopping_rule",
               "reference_set")
#: The fields of ``design.md`` that are part of the design's text.
DESIGN_FIELDS = ("loop", "cycle", "assays", "primary_measurement", "comparisons")

#: The sections every design has, in order: a key and the heading's words.
DESIGN_SECTIONS: tuple[tuple[str, str], ...] = (
    ("goal", "Hypothesis or selection goal"),
    ("changes", "Changes since the last cycle"),
    ("sampling", "Sampling"),
    ("measurement", "Measurement"),
    ("controls", "Controls and the reference set"),
    ("layout", "Layout and randomisation"),
    ("blinding", "Blinding"),
    ("exclusions", "Exclusion rules"),
    ("analysis", "Model and analysis"),
    ("decision_rule", "Decision rule"),
    ("confirmation", "Confirmation"),
    ("requested", "What is requested"),
)
#: Two more for a loop whose involvement is ``shared``.
SHARED_SECTIONS: tuple[tuple[str, str], ...] = (
    ("baseline", "Baseline arm"),
    ("training", "Training data"),
)


class LoopError(Exception):
    """A refusal, as a plain sentence for the person at the keyboard."""


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------

def handle_key(value: Any) -> str:
    """A handle in the one spelling used to compare people: no ``@``, lower case."""
    return str(value or "").strip().lstrip("@").casefold()


def at(value: Any) -> str:
    """A handle as written in a record: ``@name``."""
    name = str(value or "").strip().lstrip("@")
    return f"@{name}" if name else ""


def canonical(value: Any) -> str:
    """A parsed value as text that does not depend on how the file spelled it:
    keys sorted, dates as text."""
    return json.dumps(value, sort_keys=True, ensure_ascii=False, default=str,
                      separators=(",", ":"))


def sha_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha_file(path: Path) -> str:
    """The SHA-256 of a file, or the word ``absent`` when it is not there."""
    h = hashlib.sha256()
    try:
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
    except OSError:
        return "absent"
    return h.hexdigest()


def norm_text(text: str) -> str:
    """A record's text with line ends and trailing spaces evened out, so that
    saving the file from another editor does not change its fingerprint."""
    lines = [line.rstrip() for line in str(text or "").replace("\r\n", "\n").split("\n")]
    return "\n".join(lines).strip("\n")


def fields_of(meta: dict, names: tuple[str, ...]) -> dict[str, Any]:
    return {k: meta.get(k) for k in names}


def is_date(value: Any) -> bool:
    try:
        _dt.date.fromisoformat(str(value))
    except (TypeError, ValueError):
        return False
    return True


IDENTIFIER_NAMES = {"OHIP": "a health card number", "MRN": "a medical record number",
                    "SIN": "a social insurance number"}


def identifier_shapes(text: Any) -> list[str]:
    """Which of the three identifier shapes murmurent knows (health card,
    medical record and social insurance numbers) appear in ``text``. Three
    patterns, not a test for patient information. Never the matched text.

    The patterns are the shared ones of ``hooks/phi_check``, where a number
    must stand as a word of its own. There an underscore counts as part of a
    word, so a number joined to a name by one (``export_999-888-777_plate``)
    is not seen. File names and identifiers are joined that way, so the text
    is searched twice: as it is, and with each underscore turned into a
    space."""
    from ..hooks.phi_check import PHI_PATTERNS
    text = str(text or "")
    spaced = text.replace("_", " ")
    return [label for label, pattern in PHI_PATTERNS
            if pattern.search(text) or pattern.search(spaced)]


def refuse_identifiers(text: Any, what: str) -> None:
    """Refuse a line a person typed that will be kept in the repository when
    it holds one of the identifier shapes."""
    found = identifier_shapes(text)
    if found:
        raise LoopError(f"{what} holds what looks like "
                        f"{' and '.join(IDENTIFIER_NAMES.get(f, f) for f in found)}. It would be "
                        "kept in the repository, so it is not recorded; write it without the "
                        "identifier")


def cycle_name(n: int) -> str:
    return f"cycle_{int(n):02d}"


# --------------------------------------------------------------------------
# Records
# --------------------------------------------------------------------------

@dataclass
class Record:
    """One markdown record: its front matter and its text."""

    path: Path
    meta: dict = field(default_factory=dict)
    body: str = ""
    error: str = ""             # why it could not be read; "" when it was

    @property
    def exists(self) -> bool:
        return self.path.is_file()

    @property
    def ok(self) -> bool:
        return self.exists and not self.error


def error_kind(exc: BaseException, first_line: int = 1) -> str:
    """How an error from reading a file is named in a message: the kind of
    error, and the line and column when the error gives them. **Never the
    error's own text.** A YAML or JSON error quotes the lines around the
    fault, and those lines are the file's: a typed reason, a count, an
    audit's line. A message reaches the terminal, ``loop check``, ``loop
    status`` and anything that reads those, so nothing of the file goes in
    it. For the operating system's errors the text is its own word for the
    failure (``Permission denied``), without the path.

    ``first_line``: the line of the file on which the parsed text begins
    (2 for the top part of a record, which follows the ``---`` line)."""
    kind = exc.__class__.__name__
    if isinstance(exc, OSError):
        said = exc.strerror if isinstance(exc.strerror, str) else ""
        return f"{kind}: {said}" if said else kind
    mark = getattr(exc, "problem_mark", None) or getattr(exc, "context_mark", None)
    line, column = getattr(mark, "line", None), getattr(mark, "column", None)
    if not isinstance(line, int) or isinstance(line, bool):
        line, column = getattr(exc, "lineno", None), getattr(exc, "colno", None)   # JSON
        line = line - 1 if isinstance(line, int) and not isinstance(line, bool) else None
        column = column - 1 if isinstance(column, int) and not isinstance(column, bool) else None
    if line is None:
        return kind
    where = f"line {line + first_line}"
    if isinstance(column, int) and not isinstance(column, bool):
        where += f", column {column + 1}"
    return f"{kind} at {where}"


def read_record(path: Path) -> Record:
    """Read a record. Never raises: a file that is absent or cannot be parsed
    comes back with ``error`` set."""
    from .frontmatter import parse_text
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return Record(path, error="the file is not there")
    except (OSError, UnicodeDecodeError) as exc:
        return Record(path, error=f"the file could not be read ({exc.__class__.__name__})")
    try:
        parsed = parse_text(text, source=path)
    except Exception as exc:  # noqa: BLE001 - any parse failure is one sentence
        # The error's own text quotes the record: only its kind and place.
        return Record(path, error="its front matter could not be read "
                                  f"({error_kind(exc, first_line=2)})")
    meta = parsed.meta if isinstance(parsed.meta, dict) else {}
    if not meta:
        return Record(path, body=parsed.body, error="it has no front matter")
    return Record(path, meta=meta, body=parsed.body)


@dataclass(frozen=True)
class Finding:
    """One line from a check. ``level`` is ``problem`` (the loop is not in
    order) or ``note`` (worth knowing, nothing to fix)."""

    level: str
    where: str
    message: str

    def __str__(self) -> str:
        return f"{self.where}: {self.message}"


def problem(where: str, message: str) -> Finding:
    return Finding("problem", where, message)


def note(where: str, message: str) -> Finding:
    return Finding("note", where, message)


# --------------------------------------------------------------------------
# The project behind a loop
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class Project:
    """What a loop needs from the project's record."""

    name: str
    lead: str                       # '@handle'
    members: tuple[str, ...]        # '@handle', the lead included
    sensitivity: str                # standard | restricted | protected
    lab: str = ""
    reb_number: str = ""
    reb_expires: str = ""

    def is_member(self, who: Any) -> bool:
        return handle_key(who) in {handle_key(m) for m in self.members}

    @property
    def protected(self) -> bool:
        return self.sensitivity == _sens.PROTECTED


def read_project(name: str, env: dict | None = None) -> Project:
    """The project's record, read for a loop. A project with no record, no
    lead, or a sensitivity that is missing or unknown is a refusal: murmurent
    elsewhere reads a missing sensitivity as ``standard``, and a loop does
    not."""
    from . import cert_projects as _cp
    from .frontmatter import parse_file
    name = str(name or "").strip()
    if not name:
        raise LoopError("the loop names no project")
    try:
        path = _cp.project_path(name, env)
        record = _cp.get(name, env)
    except Exception as exc:  # noqa: BLE001
        raise LoopError(f"the record of project '{name}' could not be read "
                        f"({error_kind(exc, first_line=2)})") from exc
    if record is None:
        raise LoopError(
            f"there is no record of a project called '{name}' in the lab records "
            f"({path}). A loop belongs to a project; make the project first "
            "(`murmurent project new`).")
    try:
        raw = (parse_file(path).meta or {}).get("sensitivity")
    except Exception as exc:  # noqa: BLE001 - any parse failure is one sentence
        raise LoopError(f"the record of project '{name}' could not be read "
                        f"({error_kind(exc, first_line=2)})") from exc
    tier = _sens.normalize(raw)
    if tier not in _sens.TIERS:
        said = f"says {str(raw)!r}" if str(raw or "").strip() else "does not say"
        raise LoopError(
            f"the record of project '{name}' {said} how sensitive its data are. A loop "
            "refuses to guess: set `sensitivity` to standard, restricted or protected in "
            f"{path}.")
    lead = at(record.lead)
    if not lead:
        raise LoopError(f"the record of project '{name}' names no lead, and the lead signs "
                        f"a loop. Set `lead` in {path}.")
    members = tuple(dict.fromkeys([lead, *(at(m) for m in record.members if at(m))]))
    return Project(name=record.name, lead=lead, members=members, sensitivity=tier,
                   lab=str(record.lab or ""), reb_number=str(record.reb_number or "").strip(),
                   reb_expires=str(record.reb_expires or "").strip())


# --------------------------------------------------------------------------
# A loop
# --------------------------------------------------------------------------

@dataclass
class Loop:
    """A loop, where it lives, and the project it belongs to."""

    repo: Path
    name: str
    record: Record
    project: Project
    env: dict | None = None

    @property
    def dir(self) -> Path:
        return self.repo / LOOPS_DIR / self.name

    @property
    def meta(self) -> dict:
        return self.record.meta

    @property
    def designated(self) -> list[str]:
        raw = self.meta.get("designated_members")
        return [at(h) for h in raw if at(h)] if isinstance(raw, list) else []

    @property
    def signers(self) -> list[str]:
        """The designated members who are members of the project's record as
        it is now. Only they act for the loop today; a signature made by
        someone who has since left still stands."""
        return [h for h in self.designated if self.project.is_member(h)]

    def is_designated(self, who: Any) -> bool:
        """Whether ``who`` may act as a designated member today: named in the
        loop record and a member of the project's record as it is now."""
        return handle_key(who) in {handle_key(h) for h in self.signers}

    def you_are(self, who: Any) -> str:
        """The end of a refusal: who is asking, and why that is not enough."""
        left = handle_key(who) in {handle_key(h) for h in self.designated} \
            and not self.project.is_member(who)
        return f"you are {at(who)}" + (
            f", who is named in the loop record and is no longer a member of project "
            f"'{self.project.name}'" if left else "")

    def is_lead(self, who: Any) -> bool:
        return bool(handle_key(who)) and handle_key(who) == handle_key(self.project.lead)

    @property
    def involvement(self) -> str:
        return str(self.meta.get("involvement") or "people_led").strip()

    @property
    def kind(self) -> str:
        return str(self.meta.get("kind") or "").strip()

    @property
    def self_accept(self) -> bool:
        return self.meta.get("self_accept") is True

    def cycles(self) -> list[int]:
        return cycle_numbers(self.dir)

    def cycle_dir(self, n: int) -> Path:
        return self.dir / cycle_name(n)

    @property
    def current_cycle(self) -> int:
        nums = self.cycles()
        return nums[-1] if nums else 0

    def rel(self, path: Path) -> str:
        """A path as written in a message: from the top of the repository."""
        try:
            return str(Path(path).relative_to(self.repo))
        except ValueError:
            return str(path)

    def experiment_dir(self, n: int) -> Path | None:
        """The cycle's experiment folder, ``exp/<k>_<loop>_c<nn>/``; None when
        it is not there, or when two folders claim to be it."""
        found = sorted((self.repo / "exp").glob(f"[0-9]*_{self.name}_c{int(n):02d}"))
        found = [p for p in found if p.is_dir()
                 and re.fullmatch(rf"\d+_{re.escape(self.name)}_c{int(n):02d}", p.name)]
        return found[0] if len(found) == 1 else None


def cycle_numbers(loop_dir: Path) -> list[int]:
    try:
        names = [p.name for p in Path(loop_dir).iterdir() if p.is_dir()]
    except OSError:
        return []
    return sorted(int(m.group(1)) for m in map(CYCLE_DIR_RE.match, names) if m)


def find_loops(repo: Path) -> list[str]:
    """The names of the loops in a repository."""
    root = Path(repo) / LOOPS_DIR
    try:
        return sorted(p.name for p in root.iterdir()
                      if p.is_dir() and (p / LOOP_FILE).is_file())
    except OSError:
        return []


def open_loop(repo: Path, name: str | None = None, env: dict | None = None) -> Loop:
    """Find a loop and its project. ``name`` may be left out when the
    repository has exactly one loop. Raises :class:`LoopError`."""
    repo = Path(repo)
    names = find_loops(repo)
    if not name:
        if len(names) != 1:
            raise LoopError("say which loop: " + (", ".join(names) if names else
                            f"there is none in {repo / LOOPS_DIR} (`murmurent loop new` makes one)"))
        name = names[0]
    if name not in names:
        raise LoopError(f"there is no loop called '{name}' in {repo / LOOPS_DIR}"
                        + (f" (there: {', '.join(names)})" if names else ""))
    record = read_record(repo / LOOPS_DIR / name / LOOP_FILE)
    if record.error:
        raise LoopError(f"{record.path}: {record.error}")
    project = read_project(str(record.meta.get("project") or ""), env)
    return Loop(repo=repo, name=name, record=record, project=project, env=env)


# --------------------------------------------------------------------------
# Fingerprints: what each signature covers
# --------------------------------------------------------------------------

def loop_fingerprint(loop: Loop) -> str:
    """What the lead signs: the named fields of ``loop.md``, its text, and
    the reference set file."""
    ref = str(loop.meta.get("reference_set") or "").strip()
    return sha_text(canonical({
        "fields": fields_of(loop.meta, LOOP_FIELDS),
        "text": norm_text(loop.record.body),
        "reference_set": sha_file(loop.dir / ref) if ref else "none",
    }))


def design_text_fingerprint(design: Record) -> str:
    """The design as written: its fields and every section. This is what an
    audit is an audit of."""
    return sha_text(canonical({"fields": fields_of(design.meta, DESIGN_FIELDS),
                               "text": norm_text(design.body)}))


def design_fingerprint(loop: Loop, design: Record) -> str:
    """What a designated member signs on a design: the design as written, the
    loop's fingerprint, the audit block, and any amendments made after data."""
    return sha_text(canonical({
        "design": design_text_fingerprint(design),
        "loop": loop_fingerprint(loop),
        "audit": design.meta.get("audit") or {},
        "amendments": design.meta.get("amendments") or [],
    }))


# --------------------------------------------------------------------------
# Signatures
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class Sign:
    """The state of one signature."""

    valid: bool
    by: str = ""
    date: str = ""
    why: str = ""               # for a signature that is not valid, why

    def __bool__(self) -> bool:
        return self.valid


def check_stamp(meta: dict, fingerprint: str, may_sign: list[str], who: str) -> Sign:
    """Whether the stamp in ``meta`` is a valid signature of ``fingerprint``
    by one of ``may_sign``. ``who`` says who that is, for the sentence."""
    by, date = at(meta.get("approved_by")), str(meta.get("approved") or "").strip()
    stamped = str(meta.get("approved_hash") or "").strip()
    if not stamped or not by:
        return Sign(False, by, date, "not signed")
    if stamped != fingerprint:
        return Sign(False, by, date,
                    f"changed since {by} signed it on {date or 'an unknown date'}; "
                    "what it rests on, or the record itself, is no longer what was signed")
    if handle_key(by) not in {handle_key(h) for h in may_sign}:
        return Sign(False, by, date, f"signed by {by}, who is not {who}")
    return Sign(True, by, date)


def lead_or_lead_then(loop: Loop, meta: dict, signed_as: str) -> list[str]:
    """Who may be the signer of a record the lead signs: the project's lead
    as the record of the project names them now, and a lead of the time.
    The signing command checks that the signer is the lead and writes a
    line in the record's history (``signed_as`` is that line's word) before
    it writes the signature, so a signer with such a line was the lead when
    they signed. A later change of lead does not undo what they signed, as
    a member who leaves does not undo what they signed."""
    by = meta.get("approved_by")
    log = meta.get("history")
    then = {handle_key(line.get("by")) for line in (log if isinstance(log, list) else [])
            if isinstance(line, dict) and line.get("to") == signed_as}
    return [loop.project.lead] + ([at(by)] if handle_key(by) and handle_key(by) in then else [])


def loop_sign(loop: Loop) -> Sign:
    return check_stamp(loop.meta, loop_fingerprint(loop),
                       lead_or_lead_then(loop, loop.meta, "signed"),
                       f"the project's lead ({loop.project.lead})")


def lead_since_changed(loop: Loop) -> str:
    """The signer of the loop record, when its signature holds and the
    project's lead is now someone else; else ""."""
    sign = loop_sign(loop)
    return sign.by if sign.valid and not loop.is_lead(sign.by) else ""


def design_sign(loop: Loop, design: Record) -> Sign:
    """The design's signature. It also needs the loop's own signature: a
    design signed under a loop record the lead has not signed is not signed."""
    if not design.ok:
        return Sign(False, why=design.error or "not written")
    sign = check_stamp(design.meta, design_fingerprint(loop, design), loop.designated,
                       "a designated member of the loop")
    if sign.valid and not loop_sign(loop).valid:
        return Sign(False, sign.by, sign.date,
                    "under a loop record the lead has not signed as it stands")
    return sign


def design_of(loop: Loop, cycle: int) -> Record:
    return read_record(loop.cycle_dir(cycle) / DESIGN_FILE)


# --------------------------------------------------------------------------
# The design's sections and its audit
# --------------------------------------------------------------------------

_COMMENT = re.compile(r"<!--.*?-->", re.S)
_HEADING = re.compile(r"^##[ \t]+(.+?)[ \t]*$", re.M)


def _title_key(title: str) -> str:
    return re.sub(r"^\d+\.\s*", "", title.strip()).casefold()


def sections(body: str) -> dict[str, str]:
    """The text under each ``##`` heading, by the heading's words (a leading
    number is ignored), with comments removed."""
    body = _COMMENT.sub("", str(body or ""))
    marks = list(_HEADING.finditer(body))
    out: dict[str, str] = {}
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(body)
        out[_title_key(m.group(1))] = body[m.end():end].strip()
    return out


def required_sections(loop: Loop, cycle: int) -> list[tuple[str, str]]:
    """The sections a design of this loop and cycle must have."""
    out = [(k, t) for k, t in DESIGN_SECTIONS
           if not (k == "changes" and cycle < 2)
           and not (k == "confirmation" and loop.kind != "selection")]
    if loop.involvement == "shared":
        out += list(SHARED_SECTIONS)
    return out


def section_text(record: Record, title: str) -> str:
    return sections(record.body).get(title.casefold(), "")


@dataclass(frozen=True)
class Audit:
    """The audit block of a design, and whether it still stands."""

    present: bool
    verdict: str = ""
    line: str = ""
    report: str = ""
    current: bool = False       # the design is still the text that was audited
    report_intact: bool = False

    @property
    def why_not(self) -> str:
        """Why the design may not be signed on this audit, or ""."""
        if not self.present:
            return ("the design has not been audited. Ask the adversary to audit it, then "
                    "record the audit with `murmurent loop audited`")
        if not self.current:
            return ("the design has changed since it was audited. Have the adversary audit "
                    "it as it stands, then record that with `murmurent loop audited`")
        if not self.report_intact:
            return f"the audit report ({self.report}) is missing or has changed since it was recorded"
        if self.verdict == "Reject":
            return "the audit's verdict is Reject. Revise the design and have it audited again"
        if self.verdict not in AUDIT_VERDICTS:
            return f"the audit's verdict is {self.verdict!r}, not one of {', '.join(AUDIT_VERDICTS)}"
        return ""


def audit_of(loop: Loop, design: Record) -> Audit:
    block = design.meta.get("audit")
    if not isinstance(block, dict) or not block.get("design_sha256"):
        return Audit(False)
    report = str(block.get("report") or "")
    return Audit(
        True, verdict=str(block.get("verdict") or ""), line=str(block.get("line") or ""),
        report=report,
        current=str(block.get("design_sha256")) == design_text_fingerprint(design),
        report_intact=bool(report) and sha_file(loop.repo / report) == str(block.get("report_sha256")))


# --------------------------------------------------------------------------
# Checks
# --------------------------------------------------------------------------

def _whole(value: Any, least: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= least


def check_loop_record(loop: Loop) -> list[Finding]:
    """``loop.md`` against its rules."""
    where = loop.rel(loop.record.path)
    meta, out = loop.meta, []
    if str(meta.get("loop") or "") != loop.name:
        out.append(problem(where, f"`loop` must be the folder's name, {loop.name}"))
    if loop.kind not in KINDS:
        out.append(problem(where, f"`kind` must be one of {', '.join(KINDS)}"))
    if not str(meta.get("question") or "").strip():
        out.append(problem(where, "`question` is empty"))
    involvement = loop.involvement
    if involvement in INVOLVEMENT_NOT_BUILT:
        out.append(problem(where, f"`involvement: {involvement}` is not built, and a record "
                                  f"may not claim it yet: a model that starts bench work needs "
                                  f"a decision by a person and its own design. See \"How much "
                                  f"is left to people\" in {PLAN}. Use people_led or shared"))
    elif involvement not in INVOLVEMENT:
        out.append(problem(where, f"`involvement` must be one of {', '.join(INVOLVEMENT)}"))
    designated = loop.designated
    if not designated:
        out.append(problem(where, "`designated_members` must name at least one person who signs"))
    for h in designated:
        if not loop.project.is_member(h):
            out.append(problem(where, f"{h} is a designated member and not a member of project "
                                      f"'{loop.project.name}' (its record lists "
                                      f"{', '.join(loop.project.members)})"))
    if not isinstance(meta.get("self_accept", False), bool):
        out.append(problem(where, "`self_accept` must be true or false"))
    elif loop.self_accept:
        out.append(note(where, "`self_accept: true`: the person who does the bench work may "
                               "accept their own return"))
    if not _whole(meta.get("max_cycles"), 1):
        out.append(problem(where, "`max_cycles` must be a whole number, 1 or more"))
    if not _whole(meta.get("max_repeats"), 0):
        out.append(problem(where, "`max_repeats` must be a whole number, 0 or more"))
    for key in ("budget", "stopping_rule"):
        if not str(meta.get(key) or "").strip():
            out.append(problem(where, f"`{key}` is empty"))
    ref = str(meta.get("reference_set") or "").strip()
    if not ref:
        out.append(problem(where, "`reference_set` must name the file of samples run in every "
                                  "test memo (reference_set.csv)"))
    else:
        ids, why = _af.read_sample_ids(loop.dir / ref) if (loop.dir / ref).is_file() \
            else ([], f"the reference set {ref} is not there")
        if why:
            out.append(problem(where, why))
        elif not ids:
            out.append(problem(where, f"the reference set {ref} lists no sample"))
    sign = loop_sign(loop)
    if not sign.valid:
        out.append(problem(where, f"the loop record is {sign.why}. The lead "
                                  f"({loop.project.lead}) signs it in a terminal: "
                                  f"`murmurent loop approve {loop.name}`"))
    elif lead_since_changed(loop):
        out.append(note(where, f"the loop record was signed by {sign.by}, the project's lead "
                               f"at the time. The lead is now {loop.project.lead}. The "
                               "signature stands, as does everything signed under it; the "
                               "new lead may sign the record again: "
                               f"`murmurent loop approve {loop.name}`"))
    return out


def reference_ids(loop: Loop) -> list[str]:
    ref = str(loop.meta.get("reference_set") or "").strip()
    if not ref or not (loop.dir / ref).is_file():
        return []
    return _af.read_sample_ids(loop.dir / ref)[0]


def design_problems(loop: Loop, cycle: int, design: Record) -> list[str]:
    """What is wrong with a design as written, as sentences. Empty when it
    is complete. A signature is not looked at here."""
    if not design.ok:
        return [design.error or "not written"]
    meta, out = design.meta, []
    if str(meta.get("loop") or "") != loop.name:
        out.append(f"`loop` must be {loop.name}")
    if meta.get("cycle") != cycle:
        out.append(f"`cycle` must be {cycle}")
    assays = meta.get("assays")
    if not isinstance(assays, list) or not assays:
        out.append("`assays` must list the assay formats the results will return in")
    else:
        for name in assays:
            try:
                _af.require_format(str(name), loop.repo, loop.env)
            except _af.FormatError as exc:
                out.append(str(exc))
    if not str(meta.get("primary_measurement") or "").strip():
        out.append("`primary_measurement` is empty")
    comparisons = meta.get("comparisons")
    if not isinstance(comparisons, dict) or not _whole(comparisons.get("primary_tests"), 0):
        out.append("`comparisons` must give `primary_tests` (how many primary tests this "
                   "cycle makes), `family` and `correction`")
    else:
        for key in ("family", "correction"):
            if not str(comparisons.get(key) or "").strip():
                out.append(f"`comparisons.{key}` is empty (\"none, because ...\" is an answer)")
    found = sections(design.body)
    for _key, title in required_sections(loop, cycle):
        if title.casefold() not in found:
            out.append(f"the section \"{title}\" is missing")
        elif not found[title.casefold()]:
            out.append(f"the section \"{title}\" is empty (\"None, because ...\" is content; "
                       "an empty section is not)")
    return out


def check_design(loop: Loop, cycle: int) -> list[Finding]:
    """A cycle's design: complete, audited, signed."""
    design = design_of(loop, cycle)
    where = loop.rel(design.path)
    # A design that nothing rests on yet is a draft: what it lacks is worth
    # knowing and is not a record out of order. Once a memo exists, it is.
    memos = loop.cycle_dir(cycle) / "memos"
    rests = memos.is_dir() and any(memos.glob("*.md"))
    draft = cycle == loop.current_cycle and not rests \
        and design.meta.get("approved_hash") in (None, "")
    level = note if draft else problem
    if not design.exists and draft:
        return [note(where, "the design is not written yet "
                            f"(`murmurent loop design {loop.name}`)")]
    out = [level(where, p) for p in design_problems(loop, cycle, design)]
    if not design.ok:
        return out
    sign = design_sign(loop, design)
    if sign.valid:
        if design.meta.get("amendments"):
            out.append(note(where, f"amended after data {len(design.meta['amendments'])} time(s); "
                                   "the analysis must list each amendment"))
        return out
    audit = audit_of(loop, design)
    out.append(level(where, ("a draft: " if draft else "the design is ") + sign.why
                     + (f"; {audit.why_not}" if audit.why_not else "")))
    return out


def check_layout(loop: Loop) -> list[Finding]:
    """The loop's folders: cycles numbered from 1 with none missing, each
    with its experiment folder, none beyond ``max_cycles``."""
    out: list[Finding] = []
    where = loop.rel(loop.dir)
    nums = loop.cycles()
    if not nums:
        return [problem(where, "the loop has no cycle (cycle_01/ is missing)")]
    if nums != list(range(1, len(nums) + 1)):
        out.append(problem(where, "the cycles must be numbered from 1 with none missing; "
                                  f"found {', '.join(cycle_name(n) for n in nums)}"))
    limit = loop.meta.get("max_cycles")
    if _whole(limit, 1) and nums[-1] > limit:
        out.append(problem(where, f"cycle {nums[-1]} is beyond `max_cycles: {limit}`, which the "
                                  "lead signed. The lead raises the limit and signs again, "
                                  "or the loop stops"))
    for n in nums:
        if loop.experiment_dir(n) is None:
            out.append(problem(loop.rel(loop.cycle_dir(n)),
                               f"the cycle has no experiment folder (exp/<n>_{loop.name}_c{n:02d}/), "
                               "or more than one"))
    return out


def check_loop(loop: Loop) -> list[Finding]:
    """Every record of a loop against its rules."""
    from . import loop_memo as _memo
    from . import loop_pack as _pack
    from . import loop_return as _ret
    out = check_loop_record(loop) + check_layout(loop)
    for n in loop.cycles():
        out += check_design(loop, n)
        out += _memo.check_memos(loop, n)
        out += _ret.check_returns(loop, n)
        out += _pack.check_cycle_end(loop, n)
    return out


def residency(loop: "Loop", root: Path) -> None:
    """Refuse to write a protected project's data under a data root on a
    laptop. Asked before anything is written under the data root: a cycle's
    folders, a sample list, a return, a pack. ``loop`` is a loop, or the
    project's record where the loop is not made yet."""
    from . import machine_registry, preflight
    project = getattr(loop, "project", loop)
    probe = preflight.probe_tier3_residency(
        sensitivity=project.sensitivity, role=machine_registry.machine_kind(),
        project=project.name, data_root=str(root))
    if probe.status == "fail":
        raise LoopError(
            f"{probe.detail} Murmurent treats a computer as a laptop unless its host name "
            "ends in \"server\" or MURMURENT_MACHINE_ROLE=host is set.")


def data_root_set(env: dict | None = None) -> Path:
    """The data root, which must be set and be a folder. Every loop command
    that touches data calls this first: none falls back to a folder in the
    home directory."""
    from . import lab_vm
    source = os.environ if env is None else env
    value = source.get(lab_vm.ENV_VAR) or source.get(lab_vm.LEGACY_ENV_VAR)
    if not value:
        raise LoopError(
            f"the data root is not set. A loop files data under ${lab_vm.ENV_VAR} and never "
            "falls back to a folder in your home directory. Set it to the lab's data root "
            "on this computer and run the command again.")
    root = Path(value).expanduser()
    if not root.is_dir():
        raise LoopError(f"the data root {root} (${lab_vm.ENV_VAR}) is not a folder on this computer")
    return root
