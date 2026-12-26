"""
Purpose: Job memos of a lab-in-the-loop project. A job memo is the written
         request for one piece of bench work: what to make or measure, on
         which samples, by which protocol, in which assay format the result
         comes back, by whom and by when. This module reads memos, works out
         each memo's state from its signature and its history, checks it
         against its rules, and carries out the acts of its life: new,
         approve, send, agree, propose a change, start, decline.
Author: Timothy Wu (with Claude Code)
Date: 2026-12-25
Input: A :class:`~murmurent.core.loop_records.Loop` and a memo's identifier
       (``C02-T1``: cycle 2, the first test memo; ``M`` is a make memo).
Output: ``cycle_NN/memos/<memo>.md`` and its sample list in the repository;
        one line in the project's Slack channel when a memo changes state.
        Every refusal is a ``LoopError`` with a plain sentence.

A memo's signature covers its fields and text, its sample list, its protocol
file, the assay format file in use, the design's fingerprint, and for work
that leaves the project the agreement and counsel lines. ``approved`` is
worked out from that signature. The other states (sent, agreed, proposed, in
progress, declined) are a log of who said what, each line recording whether
a person was at a terminal. Plan: ``docs/lab_loop_plan.md``.
"""

from __future__ import annotations

import datetime as _dt
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import assay_format as _af
from . import loop_ops as _ops
from . import loop_records as _lr
from .loop_records import Loop, LoopError, Record, Sign

MEMO_ID_RE = re.compile(r"^C(\d{2,})-([MT])(\d+)$")
STAGES = {"M": "make", "T": "test"}
DESTINATIONS = ("member", "lab", "core", "remote_lab")
#: Destinations outside the project: these need an agreement on record.
OUTSIDE = ("lab", "core", "remote_lab")

MEMO_FIELDS = ("memo", "loop", "cycle", "stage", "assay", "destination", "assigned_to", "due",
               "reagents", "protocol", "samples", "predictions", "agreement", "counsel",
               "request_id", "repeat_of")
#: The lines every memo's text has, each with something after the colon.
MEMO_LINES = ("Why", "Samples", "Controls", "Return", "Ask first")

DRAFT, APPROVED, SENT, AGREED = "draft", "approved", "sent", "agreed"
PROPOSED, IN_PROGRESS, RETURNED, DECLINED = "proposed", "in progress", "returned", "declined"
ACCEPTED, CLOSED_FAILED, ADMITTED = "accepted", "closed as failed", "admitted despite failure"
OUTCOMES = (ACCEPTED, CLOSED_FAILED, ADMITTED)
#: The states a history line may record.
LOGGED = (APPROVED, SENT, AGREED, PROPOSED, IN_PROGRESS, DECLINED)
#: States after which nothing more happens to a memo.
FINAL = (*OUTCOMES, DECLINED)
#: From which logged state each logged state may follow.
FOLLOWS = {
    APPROVED: (DRAFT, PROPOSED, APPROVED, SENT, AGREED, IN_PROGRESS),
    SENT: (APPROVED,),
    AGREED: (SENT,),
    PROPOSED: (SENT, AGREED),
    IN_PROGRESS: (AGREED, IN_PROGRESS),
    DECLINED: (DRAFT, APPROVED, SENT, AGREED, PROPOSED, IN_PROGRESS),
}

#: A sample list or a predictions file that is kept under the data root and
#: not in the repository is written ``data:<path from the data root>``. A
#: protected project keeps both there (plan: what goes into git, by sensitivity).
DATA_PREFIX = "data:"

#: Tests put a recorder here so that nothing is ever posted for real.
SLACK_POSTER = None
SLACK_TOKEN: str | None = None
SLACK_SWITCH = "MURMURENT_LOOP_SLACK"


# --------------------------------------------------------------------------
# Reading memos
# --------------------------------------------------------------------------

def parse_id(memo_id: Any) -> tuple[int, str, int] | None:
    """``C02-T1`` as ``(2, "test", 1)``; None when it is not a memo identifier."""
    m = MEMO_ID_RE.match(str(memo_id or "").strip())
    return (int(m.group(1)), STAGES[m.group(2)], int(m.group(3))) if m else None


@dataclass
class Memo:
    """One memo with the loop it belongs to."""

    loop: Loop
    id: str
    record: Record

    @property
    def meta(self) -> dict:
        return self.record.meta

    @property
    def cycle(self) -> int:
        parsed = parse_id(self.id)
        return parsed[0] if parsed else 0

    @property
    def stage(self) -> str:
        return str(self.meta.get("stage") or "").strip()

    @property
    def assay(self) -> str:
        return str(self.meta.get("assay") or "").strip()

    @property
    def destination(self) -> str:
        return str(self.meta.get("destination") or "").strip()

    @property
    def outside(self) -> bool:
        return self.destination in OUTSIDE

    @property
    def assignee(self) -> str:
        return str(self.meta.get("assigned_to") or "").strip()

    @property
    def dir(self) -> Path:
        return self.record.path.parent

    def file(self, key: str) -> Path | None:
        """The file a field points at. The sample list and the predictions
        sit beside the memo; a protocol's path is from the top of the
        repository."""
        value = str(self.meta.get(key) or "").strip()
        if not value:
            return None
        if value.startswith(DATA_PREFIX):
            return data_path(self.loop, value)
        return (self.loop.repo if key == "protocol" else self.dir) / value

    def under_data_root(self, key: str) -> bool:
        return str(self.meta.get(key) or "").strip().startswith(DATA_PREFIX)

    @property
    def history(self) -> list[dict]:
        log = self.meta.get("history")
        return [h for h in log if isinstance(h, dict)] if isinstance(log, list) else []

    def is_assignee(self, who: Any) -> bool:
        return bool(_lr.handle_key(who)) and _lr.handle_key(who) == _lr.handle_key(self.assignee)

    def may_act_for_assignee(self, who: Any) -> bool:
        """The assignee, or for work outside the project a designated member
        recording what the outside party said."""
        return self.is_assignee(who) or (self.outside and self.loop.is_designated(who))


def data_path(loop: Loop, value: str) -> Path:
    """The file a ``data:`` line points at. With no data root on this
    computer the path is one that does not exist, so the file reads as
    absent and nothing falls back to a folder in the home directory."""
    from . import lab_vm
    env = os.environ if loop.env is None else loop.env
    root = env.get(lab_vm.ENV_VAR) or env.get(lab_vm.LEGACY_ENV_VAR)
    rel = value[len(DATA_PREFIX):].strip().lstrip("/")
    return (Path(root).expanduser() if root else Path("/no-data-root-on-this-computer")) / rel


# The identifier scan lives with the records, so that every act can use it.
identifier_shapes = _lr.identifier_shapes
IDENTIFIER_NAMES = _lr.IDENTIFIER_NAMES
refuse_identifiers = _lr.refuse_identifiers


def protocol_problem(loop: Loop, value: str) -> str:
    """Why a ``protocol`` line is refused, or "". A protocol is a file inside
    the repository, named by its path from the top: its fingerprint is under
    the memo's signature and a copy goes into the pack, so a path that leads
    out of the repository would carry some other file with it."""
    value = str(value or "").strip()
    if not value:
        return ""
    plain = value.replace("\\", "/")
    if plain.startswith(("/", "~")) or Path(value).is_absolute() \
            or re.match(r"^[A-Za-z]:", plain) or ".." in Path(plain).parts:
        return ("`protocol` names a file inside the repository by its path from the top of "
                "the repository; a path that starts at the top of the disk, or one with `..`, "
                "is refused")
    there = loop.repo / plain
    if there.exists():
        try:
            there.resolve().relative_to(loop.repo.resolve())
        except ValueError:
            return ("`protocol` leads out of the repository through a link; name a file that "
                    "is in the repository itself")
    return ""


def _protocol_inside(loop: Loop, value: str) -> str:
    why = protocol_problem(loop, value)
    if why:
        raise LoopError(why)
    return str(value or "").strip()


def memo_path(loop: Loop, memo_id: str) -> Path:
    parsed = parse_id(memo_id)
    if parsed is None:
        raise LoopError(f"{memo_id!r} is not a memo identifier; one looks like C02-T1")
    return loop.cycle_dir(parsed[0]) / "memos" / f"{memo_id}.md"


def get_memo(loop: Loop, memo_id: str) -> Memo:
    path = memo_path(loop, memo_id)
    record = _lr.read_record(path)
    if record.error:
        raise LoopError(f"memo {memo_id} of {loop.name}: {record.error} ({loop.rel(path)})")
    return Memo(loop, memo_id, record)


def memos_of(loop: Loop, cycle: int) -> list[Memo]:
    """The memos of a cycle, make memos first, then by number."""
    folder = loop.cycle_dir(cycle) / "memos"
    found = []
    for path in sorted(folder.glob("*.md")) if folder.is_dir() else []:
        parsed = parse_id(path.stem)
        if parsed is not None:
            found.append((parsed[1] != "make", parsed[2], Memo(loop, path.stem,
                                                                _lr.read_record(path))))
    return [m for _a, _b, m in sorted(found, key=lambda t: t[:2])]


def find_memo(repo: Path, memo_id: str, loop_name: str | None = None,
              env: dict | None = None) -> Memo:
    """A memo by its identifier. The loop may be left out when only one loop
    in the repository has a memo of that name."""
    if parse_id(memo_id) is None:
        raise LoopError(f"{memo_id!r} is not a memo identifier; one looks like C02-T1")
    if loop_name:
        return get_memo(_lr.open_loop(repo, loop_name, env), memo_id)
    names = [n for n in _lr.find_loops(repo)
             if (Path(repo) / _lr.LOOPS_DIR / n / _lr.cycle_name(parse_id(memo_id)[0])
                 / "memos" / f"{memo_id}.md").is_file()]
    if len(names) != 1:
        raise LoopError(f"no loop here has a memo {memo_id}" if not names else
                        f"more than one loop has a memo {memo_id} ({', '.join(names)}); "
                        "say which with --loop")
    return get_memo(_lr.open_loop(repo, names[0], env), memo_id)


# --------------------------------------------------------------------------
# What a memo's signature covers
# --------------------------------------------------------------------------

def format_of(memo: Memo) -> _af.FormatFile | None:
    """The assay format file in use for this memo, as resolved here. None for
    a memo that names no assay. Raises ``FormatError`` for a format that is
    missing or malformed."""
    return _af.require_format(memo.assay, memo.loop.repo, memo.loop.env) if memo.assay else None


def memo_own_fingerprint(memo: Memo) -> str:
    """The memo itself: its fields, its text, and the files beside it."""
    return _lr.sha_text(_lr.canonical({
        "fields": _lr.fields_of(memo.meta, MEMO_FIELDS),
        "text": _lr.norm_text(memo.record.body),
        "samples": _lr.sha_file(memo.file("samples")) if memo.file("samples") else "none",
        "protocol": _lr.sha_file(memo.file("protocol")) if memo.file("protocol") else "none",
        "predictions": (_lr.sha_file(memo.file("predictions"))
                        if memo.file("predictions") else "none"),
    }))


def memo_parts(memo: Memo) -> dict[str, Any]:
    """Everything the signature covers, part by part, so that a later check
    can say which part changed."""
    try:
        found = format_of(memo)
        fmt: Any = ({"assay": found.name, "source": found.source, "sha256": found.sha256}
                    if found else "none")
    except _af.FormatError as exc:
        fmt = {"problem": str(exc)}
    design = _lr.design_of(memo.loop, memo.cycle)
    return {"memo": memo_own_fingerprint(memo), "format": fmt,
            "design": _lr.design_fingerprint(memo.loop, design) if design.ok else "absent"}


def memo_fingerprint(memo: Memo) -> str:
    return _lr.sha_text(_lr.canonical(memo_parts(memo)))


def memo_sign(memo: Memo) -> Sign:
    """The memo's signature: by a designated member, or by the project's lead
    for work that leaves the project, and only under a signed design."""
    loop = memo.loop
    if memo.outside:
        may = _lr.lead_or_lead_then(loop, memo.meta, APPROVED)
        who = f"the project's lead ({loop.project.lead}), who signs work that leaves the project"
    else:
        may, who = loop.designated, "a designated member of the loop"
    sign = _lr.check_stamp(memo.meta, memo_fingerprint(memo), may, who)
    if sign.valid and not _lr.design_sign(loop, _lr.design_of(loop, memo.cycle)).valid:
        return Sign(False, sign.by, sign.date, "the cycle's design is not signed as it stands")
    return sign


# --------------------------------------------------------------------------
# A memo's state
# --------------------------------------------------------------------------

@dataclass
class MemoState:
    """Where a memo stands. ``state`` is one word; ``signed`` says whether the
    memo's signature holds for the memo as it is now."""

    memo: Memo
    state: str
    signed: Sign
    waiting_on: str = ""
    notes: list[str] = field(default_factory=list)

    @property
    def id(self) -> str:
        return self.memo.id

    @property
    def final(self) -> bool:
        return self.state in FINAL

    @property
    def label(self) -> str:
        broken = self.state not in (DRAFT, PROPOSED, *FINAL) and not self.signed.valid
        return self.state + (" (signature broken)" if broken else "")


def logged_state(memo: Memo) -> str:
    """The last state the memo's history records, or ``draft``."""
    states = [str(h.get("to") or "") for h in memo.history]
    states = [s for s in states if s in LOGGED]
    return states[-1] if states else DRAFT


def outcome_of(memo: Memo) -> tuple[str, list[str]]:
    """What the memo's returns make of it: ``returned``, one of the three
    outcomes, or "" when nothing has come back. Filled in by ``loop_return``."""
    try:
        from . import loop_return as _ret
    except ImportError:
        return "", []
    return _ret.outcome_of(memo)


def memo_state(memo: Memo) -> MemoState:
    loop = memo.loop
    sign = memo_sign(memo)
    designated = ", ".join(loop.designated)
    signer = loop.project.lead if memo.outside else designated
    after_return, notes = outcome_of(memo)
    if after_return:
        waiting = designated if after_return == RETURNED else ""
        return MemoState(memo, after_return, sign, waiting, notes)
    state = logged_state(memo)
    if state == APPROVED and not sign.valid:
        state = DRAFT
    waiting = {DRAFT: signer, APPROVED: designated, SENT: memo.assignee, AGREED: memo.assignee,
               PROPOSED: signer, IN_PROGRESS: memo.assignee, DECLINED: ""}[state]
    if state in (SENT, AGREED, IN_PROGRESS) and not sign.valid:
        waiting = signer
        notes = [*notes, f"its signature no longer holds ({sign.why}); it is signed again "
                         "before anything else happens"]
    return MemoState(memo, state, sign, waiting, notes)


# --------------------------------------------------------------------------
# A memo against its rules
# --------------------------------------------------------------------------

def _line(body: str, label: str) -> str:
    m = re.search(rf"^{re.escape(label)}:[ \t]*(.*)$", body, re.M | re.I)
    return m.group(1).strip() if m else ""


def counsel_of(memo: Memo) -> dict:
    block = memo.meta.get("counsel")
    return block if isinstance(block, dict) else {}


def needs_counsel(memo: Memo) -> bool:
    """Work leaving the project needs the lawyer's line for every make memo,
    and for any memo of a project that is not ``standard``."""
    return memo.outside and (memo.stage == "make" or memo.loop.project.sensitivity != "standard")


def outside_problems(memo: Memo, today: _dt.date | None = None) -> list[str]:
    """What is missing before work may leave the project. These checks record
    that a person states an agreement exists. They do not read it."""
    if not memo.outside:
        return []
    out: list[str] = []
    project = memo.loop.project
    agreement = str(memo.meta.get("agreement") or "").strip()
    if not agreement:
        out.append("work that leaves the project needs an `agreement` line: the reference of "
                   "the transfer, sharing or service agreement, or \"none needed\" and who said so")
    if needs_counsel(memo):
        counsel = counsel_of(memo)
        samples = memo.file("samples")
        if not str(counsel.get("verdict") or "").strip():
            out.append("this memo needs a `counsel` line, the lawyer's verdict on what leaves "
                       f"the project: `murmurent loop memo counsel {memo.id} --verdict \"...\"`")
        elif not samples or counsel.get("samples_sha256") != _lr.sha_file(samples):
            out.append("the sample list has changed since the lawyer's verdict was recorded; "
                       "ask again and record the new verdict")
        elif str(counsel.get("verdict")).split(" ", 1)[0].rstrip(":,.—-").casefold() == "conflict":
            out.append("the lawyer's verdict is Conflict; the work does not leave the project")
    if project.protected:
        today = today or _dt.date.today()
        if not project.reb_number:
            out.append(f"project '{project.name}' is protected and its record has no ethics "
                       "approval number (`reb_number`); nothing leaves it")
        elif not _lr.is_date(project.reb_expires):
            out.append(f"project '{project.name}' is protected and its record gives no date "
                       "the ethics approval runs to (`reb_expires`)")
        elif _dt.date.fromisoformat(str(project.reb_expires)) < today:
            out.append(f"the ethics approval of project '{project.name}' expired on "
                       f"{project.reb_expires}; nothing leaves it until the record is renewed")
        recipient = memo.assignee.lstrip("@")
        if agreement and recipient and recipient.casefold() not in agreement.casefold():
            out.append(f"for a protected project the agreement must name the recipient "
                       f"({memo.assignee}); the `agreement` line does not")
    return out


def memo_problems(memo: Memo) -> list[str]:
    """What is wrong with a memo as written, as sentences. A signature and
    the checks for work leaving the project are not looked at here."""
    loop, meta, out = memo.loop, memo.meta, []
    parsed = parse_id(memo.id)
    if parsed is None:
        return [f"{memo.id!r} is not a memo identifier"]
    cycle, stage, _n = parsed
    if str(meta.get("memo") or "") != memo.id:
        out.append(f"`memo` must be {memo.id}, the file's name")
    if str(meta.get("loop") or "") != loop.name:
        out.append(f"`loop` must be {loop.name}")
    if meta.get("cycle") != cycle:
        out.append(f"`cycle` must be {cycle}")
    if memo.stage != stage:
        out.append(f"`stage` must be {stage} (the identifier says so)")
    if memo.assay:
        try:
            format_of(memo)
        except _af.FormatError as exc:
            out.append(str(exc))
        design_assays = _lr.design_of(loop, cycle).meta.get("assays")
        if isinstance(design_assays, list) and memo.assay not in [str(a) for a in design_assays]:
            out.append(f"the assay {memo.assay} is not one the cycle's design lists "
                       f"({', '.join(str(a) for a in design_assays) or 'it lists none'})")
    elif stage == "test":
        out.append("`assay` is empty; a test memo names the assay format its result returns in")
    if memo.destination not in DESTINATIONS:
        out.append(f"`destination` must be one of {', '.join(DESTINATIONS)}")
    if not memo.assignee:
        out.append("`assigned_to` is empty")
    elif memo.destination == "member" and not loop.project.is_member(memo.assignee):
        out.append(f"{memo.assignee} is not a member of project '{loop.project.name}'; for "
                   "work outside the project set `destination` to lab, core or remote_lab")
    if not _lr.is_date(meta.get("due")):
        out.append("`due` must be a date written as YYYY-MM-DD")
    if not isinstance(meta.get("reagents", []), list):
        out.append("`reagents` must be a list of names")
    protocol = memo.file("protocol")
    outside = protocol_problem(loop, str(meta.get("protocol") or ""))
    if protocol is None:
        out.append("`protocol` is empty; name the protocol file, from the top of the repository")
    elif outside:
        out.append(outside)
    elif not protocol.is_file():
        out.append(f"the protocol {meta.get('protocol')} is not there")
    for key in ("samples", "predictions"):
        value = str(meta.get(key) or "").strip()
        if not value:
            continue
        if ".." in Path(value[len(DATA_PREFIX):] if memo.under_data_root(key) else value).parts:
            out.append(f"`{key}` may not climb out of its folder with `..`")
        elif not memo.under_data_root(key) and ("/" in value or "\\" in value):
            out.append(f"`{key}` names a file beside the memo, or one under the data root "
                       f"written as `{DATA_PREFIX}<path from the data root>`")
        elif loop.project.protected and not memo.under_data_root(key):
            out.append(f"project '{loop.project.name}' is protected, so `{key}` is kept under "
                       f"the data root and never in the repository: write it as "
                       f"`{DATA_PREFIX}<path from the data root>`")
    samples = memo.file("samples")
    if samples is None:
        out.append("`samples` is empty; name the sample list beside the memo")
    elif not samples.is_file():
        out.append(f"the sample list {meta.get('samples')} is not there")
    else:
        ids, why = _af.read_sample_ids(samples)
        if why:
            out.append(why)
        elif not ids:
            out.append(f"the sample list {meta.get('samples')} lists no sample")
        elif stage == "test":
            missing = [r for r in _lr.reference_ids(loop) if r not in ids]
            if missing:
                out.append("the reference set is run in every test memo, and the sample list "
                           f"leaves out {len(missing)} of it")
    if loop.involvement == "shared" and stage == "test":
        predictions = memo.file("predictions")
        if predictions is None or not predictions.is_file():
            out.append("in a shared loop the model's predictions for the batch are filed with "
                       "the memo before it is signed: `predictions` must name a file beside "
                       "the memo")
    for label in MEMO_LINES:
        if not _line(memo.record.body, label):
            out.append(f"the line \"{label}:\" is missing or empty")
    return out


def history_problems(memo: Memo) -> list[str]:
    """A history that no sequence of commands would have written."""
    out, state = [], DRAFT
    for i, h in enumerate(memo.history, start=1):
        to = str(h.get("to") or "")
        if to in OUTCOMES or to == RETURNED or to.startswith("return "):
            continue                # informational: worked out from the returns
        if to not in LOGGED:
            out.append(f"history line {i} records {to!r}, which is not a state of a memo")
            continue
        if state not in FOLLOWS[to]:
            out.append(f"history line {i} goes from {state} to {to}, which no command does")
        if not h.get("by") or not _lr.is_date(h.get("date")) \
                or not isinstance(h.get("at_terminal"), bool):
            out.append(f"history line {i} must say who (`by`), when (`date`) and whether a "
                       "person was at a terminal (`at_terminal`)")
        state = to
    return out


def check_memos(loop: Loop, cycle: int) -> list[_lr.Finding]:
    """Every memo of a cycle: written correctly, signed, with a possible history."""
    out: list[_lr.Finding] = []
    folder = loop.cycle_dir(cycle) / "memos"
    for path in sorted(folder.glob("*.md")) if folder.is_dir() else []:
        if parse_id(path.stem) is None:
            out.append(_lr.problem(loop.rel(path), "the file's name is not a memo identifier "
                                                   "(one looks like C02-T1.md)"))
        elif parse_id(path.stem)[0] != cycle:
            out.append(_lr.problem(loop.rel(path), f"the memo belongs to cycle "
                                                   f"{parse_id(path.stem)[0]}, not this one"))
    for memo in memos_of(loop, cycle):
        where = loop.rel(memo.record.path)
        if memo.record.error:
            out.append(_lr.problem(where, memo.record.error))
            continue
        state = memo_state(memo)
        problems = memo_problems(memo) + history_problems(memo)
        out += [_lr.problem(where, p) for p in problems]
        if state.state == DRAFT:
            out.append(_lr.note(where, "a draft: " + (state.signed.why or "not signed")))
            continue
        if state.state == DECLINED or state.state in OUTCOMES:
            out += closed_memo_findings(memo, state, where)
            continue
        if state.state == PROPOSED:
            out.append(_lr.note(where, "a change to the protocol is proposed and not yet answered"))
            continue
        if not state.signed.valid:
            out.append(_lr.problem(where, f"the memo is {state.state} and its signature is "
                                          f"{state.signed.why}"))
        elif state.state != RETURNED:
            out += [_lr.problem(where, p) for p in outside_problems(memo)]
    return out


def closed_memo_findings(memo: Memo, state: MemoState, where: str) -> list[_lr.Finding]:
    """A memo whose work is over. Its signature may no longer hold because
    something it rested on changed afterwards; what the signature covered when
    the result came back is on record in the return, so that is a note and
    not a problem unless the memo itself was changed."""
    if state.signed.valid or state.state == DECLINED:
        return []
    changed = rested_on_changed(memo)
    if changed is not None:
        what = " and ".join({"format": "the assay format file",
                             "design": "the design or the loop record"}[c] for c in changed)
        return [_lr.note(where, f"{what or 'something it rested on'} changed after this memo's "
                                "result came back; the return records what was in use then")]
    return [_lr.problem(where, f"the memo is {state.state} and its signature is "
                               f"{state.signed.why}")]


def rested_on_changed(memo: Memo) -> list[str] | None:
    """For a memo whose signature no longer holds and whose result is back:
    what it rested on that changed afterwards (``format``, ``design``), when
    that is all that changed. None when the memo itself was changed, or when
    that cannot be told.

    The signature is one fingerprint of three parts: the memo itself, the
    assay format file and the design. A return records the three parts as
    they were when it was filed. So the two cases are told apart by finding
    the return whose recorded parts give the fingerprint in the memo's
    signature, and comparing its ``memo`` part with the memo as it is now.
    Only a stamp that is itself intact counts: the fingerprint of what a
    return recorded, by someone who may sign this memo. A stamp typed over by
    hand, or a memo no return of which recorded what was signed, is not told
    apart, and counts as changed."""
    try:
        from . import loop_return as _ret
        changed = _ret.changed_since_return(memo)
        then = _ret.signed_parts_then(memo)
    except ImportError:
        return None
    may = [memo.loop.project.lead] if memo.outside else memo.loop.designated
    intact = isinstance(then, dict) \
        and _lr.handle_key(memo.meta.get(_ops.STAMP_KEYS[0])) in {_lr.handle_key(h) for h in may}
    return changed if intact and changed is not None and "memo" not in changed else None


def not_as_signed(memo: Memo) -> str:
    """For a memo whose result is back: "" when its signature holds, or no
    longer holds only because the assay format file or the design changed
    after the result came back (a corrected file puts that right). Else the
    sentence ``loop check`` gives for it, and what a person can do. Accepting
    a result, building a pack, deciding the cycle and filing a correction all
    stop on this: a result is signed against the memo that was signed, and
    not against a text nobody signed."""
    state = memo_state(memo)
    if state.state not in (RETURNED, *OUTCOMES) or state.signed.valid:
        return ""
    if rested_on_changed(memo) is not None:
        return ""
    return (f"memo {memo.id} is {state.state} and its signature is {state.signed.why}. The "
            "memo itself (its fields, its text or a file beside it) is not what was signed, "
            "or no return of it records what was. A memo whose result is back is not signed "
            "again: put the memo back as it was signed (`git diff` and `git log` show what "
            "changed). A change to the work is a new memo (`murmurent loop memo new "
            "--repeat-of`)")


# --------------------------------------------------------------------------
# Slack: one line when a memo changes state
# --------------------------------------------------------------------------

def slack_line(memo_id: str, state: str, by: str) -> str:
    """The whole of what is posted: the memo's identifier, its new state and
    who moved it. Never the loop's name, the question, a title, a sample, a
    file name, a value, a reason or a count."""
    return f"{memo_id}: {state} ({_lr.at(by)})"


def notify(loop: Loop, memo_id: str, state: str, by: str) -> str:
    """Post the line where murmurent routes this project's notes, and return a
    sentence saying what happened. For a restricted or protected project the
    line goes to the project's own channel or nowhere. Never raises."""
    if str(os.environ.get(SLACK_SWITCH) or "").strip().lower() in ("off", "0", "false", "no"):
        return f"Slack: not posted ({SLACK_SWITCH} is off)"
    try:
        from . import slack_routing
        name = loop.project.name
        if loop.project.sensitivity != "standard":
            route = slack_routing.resolve_route(loop.repo, project=name, env=loop.env)
            if not route.ok or route.source != "project":
                return (f"Slack: not posted: project '{name}' is {loop.project.sensitivity}, so "
                        "its lines go to the project's own channel or nowhere, and it has none")
        posted, _route, detail = slack_routing.post_note(
            slack_line(memo_id, state, by), start=loop.repo, project=name, env=loop.env,
            poster=SLACK_POSTER, token=SLACK_TOKEN)
    except Exception as exc:  # noqa: BLE001 - a note that cannot be sent never stops the work
        return f"Slack: not posted ({exc.__class__.__name__})"
    return "Slack: " + detail


# --------------------------------------------------------------------------
# The acts of a memo's life
# --------------------------------------------------------------------------

MEMO_TEMPLATE = """\
---
memo: {id}
loop: {loop}
cycle: {cycle}
stage: {stage}
assay: {assay}
destination: {destination}
assigned_to: {assigned_to}
due: {due}
reagents: {reagents}
protocol: {protocol}
samples: {samples}
{extra}approved_by: ''
approved: ''
approved_hash: ''
---

# {title}

Why:
Samples:
Controls:
Return:
Ask first:
"""


def _quoted(value: str) -> str:
    import json
    return json.dumps(str(value or ""), ensure_ascii=False)


def next_id(loop: Loop, cycle: int, stage: str) -> str:
    letter = {v: k for k, v in STAGES.items()}[stage]
    taken = [parse_id(p.stem)[2] for p in (loop.cycle_dir(cycle) / "memos").glob(f"C*-{letter}*.md")
             if parse_id(p.stem)]
    return f"C{cycle:02d}-{letter}{max(taken, default=0) + 1}"


def require_signed_design(loop: Loop, cycle: int) -> None:
    if not _lr.loop_sign(loop).valid:
        raise LoopError(f"the loop record is not signed by the lead ({loop.project.lead}) as it "
                        f"stands: `murmurent loop approve {loop.name}`")
    sign = _lr.design_sign(loop, _lr.design_of(loop, cycle))
    if not sign.valid:
        raise LoopError(f"the design of cycle {cycle} is {sign.why}. A designated member signs "
                        f"it first: `murmurent loop approve {loop.name} --design`")


def new_memo(loop: Loop, *, stage: str, assigned_to: str, due: str, assay: str = "",
             destination: str = "member", protocol: str = "", reagents: list[str] | None = None,
             title: str = "", agreement: str = "", request_id: str = "",
             predictions: str = "", repeat_of: str = "") -> Memo:
    """Write a draft memo and its sample list. A repeat of bench work is
    always a new memo: ``repeat_of`` names the one it repeats and starts from
    its fields, text and sample list."""
    cycle = loop.current_cycle
    if (loop.cycle_dir(cycle) / _lr.DECISION_FILE).exists():
        raise LoopError(f"cycle {cycle} of {loop.name} has its decision; no memo is added to it")
    require_signed_design(loop, cycle)
    earlier = get_memo(loop, repeat_of) if repeat_of else None
    if earlier is not None:
        stage = stage or earlier.stage
        assay = assay or earlier.assay
        destination = destination if destination != "member" or not earlier.destination \
            else earlier.destination
        assigned_to = assigned_to or earlier.assignee
        protocol = protocol or str(earlier.meta.get("protocol") or "")
        reagents = reagents or list(earlier.meta.get("reagents") or [])
    if stage not in STAGES.values():
        raise LoopError("--stage must be make or test")
    if destination not in DESTINATIONS:
        raise LoopError(f"--to must be one of {', '.join(DESTINATIONS)}")
    if not _lr.is_date(due):
        raise LoopError("--due must be a date written as YYYY-MM-DD")
    if not str(assigned_to or "").strip():
        raise LoopError("say who the memo is for with --assign")
    # Every line typed here is kept in the repository.
    for text, what in ((title, "the title"), (agreement, "the agreement line"),
                       (request_id, "the booking's identifier"), (assigned_to, "the assignee"),
                       (" ".join(reagents or []), "a reagent's name"),
                       (protocol, "the protocol's path"),
                       (predictions, "the name of the predictions file")):
        refuse_identifiers(text, what)
    protocol = _protocol_inside(loop, protocol)
    memo_id = next_id(loop, cycle, stage)
    path = memo_path(loop, memo_id)
    samples = path.parent / f"{memo_id}_samples.csv"
    samples_line = samples.name
    if loop.project.protected:
        # A protected project keeps no sample list in the repository, and
        # none on a laptop.
        _lr.residency(loop, _lr.data_root_set(loop.env))
        exp = loop.experiment_dir(cycle)
        if exp is None:
            raise LoopError(f"cycle {cycle} of {loop.name} has no experiment folder under exp/")
        samples_line = (f"{DATA_PREFIX}modifiable/{loop.project.name}/{exp.name}/"
                        f"{memo_id}_samples.csv")
        samples = data_path(loop, samples_line)
        if samples.exists():
            raise LoopError(f"{samples} already exists; it is not replaced")
    extra = "".join(f"{key}: {_quoted(value)}\n" for key, value in (
        ("predictions", predictions), ("agreement", agreement), ("request_id", request_id),
        ("repeat_of", repeat_of)) if value)
    text = MEMO_TEMPLATE.format(
        id=memo_id, loop=loop.name, cycle=cycle, stage=stage, assay=assay or "''",
        destination=destination, assigned_to=_quoted(assigned_to), due=due,
        reagents="[" + ", ".join(_quoted(r) for r in (reagents or [])) + "]",
        protocol=_quoted(protocol), extra=extra, samples=_quoted(samples_line),
        title=title or f"{stage.capitalize()} memo {memo_id}")
    if earlier is not None:
        text = text.split("\n# ", 1)[0] + "\n" + earlier.record.body.lstrip("\n")
    if earlier is not None and earlier.file("samples") and earlier.file("samples").is_file():
        sample_text = earlier.file("samples").read_text(encoding="utf-8")
    else:
        sample_text = "sample_id,what_it_is\n" + "".join(
            f"{r},reference set\n" for r in (_lr.reference_ids(loop) if stage == "test" else []))
    _ops.write_new(path, text)
    _ops.write_new(samples, sample_text)
    return get_memo(loop, memo_id)


def record_counsel(memo: Memo, verdict_line: str, by: str) -> dict:
    """Record the lawyer's verdict on what leaves the project, with the
    fingerprint of the sample list it covered."""
    line = " ".join(str(verdict_line or "").split())
    if not line:
        raise LoopError("--verdict takes the first line of the lawyer's reply")
    refuse_identifiers(line, "the verdict line")
    samples = memo.file("samples")
    if samples is None or not samples.is_file():
        raise LoopError("the memo has no sample list for the verdict to cover")
    block = {"verdict": line, "samples_sha256": _lr.sha_file(samples),
             "recorded_by": _lr.at(by), "date": _ops.today(), "at_terminal": _ops.at_terminal()}
    _ops.rewrite(memo.record.path, lambda meta: meta.__setitem__("counsel", block))
    return block


def memo_to_sign(memo: Memo, by: str) -> MemoState:
    """Check that ``by`` may sign the memo as it stands."""
    loop = memo.loop
    require_signed_design(loop, memo.cycle)
    state = memo_state(memo)
    if state.state in (*OUTCOMES, RETURNED, DECLINED):
        raise LoopError(f"memo {memo.id} is {state.state}; it is not signed again. A repeat of "
                        "the work is a new memo (`murmurent loop memo new --repeat-of`)")
    if state.state == APPROVED and state.signed.valid:
        raise LoopError(f"memo {memo.id} is already signed, by {state.signed.by}")
    if state.state in (SENT, AGREED, IN_PROGRESS) and state.signed.valid:
        raise LoopError(
            f"memo {memo.id} is {state.state} and its signature, by {state.signed.by}, still "
            "holds for the memo as it stands. There is nothing to sign again, and signing "
            "would set it back to approved, to be sent and agreed a second time")
    if memo.outside:
        if not loop.is_lead(by):
            raise LoopError(f"memo {memo.id} sends work out of the project, so the project's "
                            f"lead ({loop.project.lead}) signs it; you are {_lr.at(by)}")
    elif not loop.is_designated(by):
        raise LoopError(f"a memo is signed by a designated member of the loop who is a "
                        f"member of the project today ({', '.join(loop.signers) or 'none is'}); "
                        f"{loop.you_are(by)}")
    problems = memo_problems(memo) + outside_problems(memo)
    if problems:
        raise LoopError(f"memo {memo.id} is not ready to sign:\n  " + "\n  ".join(problems))
    return state


def approve_memo(memo: Memo, by: str) -> str:
    """Sign a memo. A memo that had already gone out (sent, agreed, in
    progress, or with a change proposed) goes back to approved: what was
    agreed was the earlier text, so it is sent and agreed again."""
    before = memo_to_sign(memo, by)
    line = _ops.history_line(by, APPROVED,
                             after=before.state if before.state != DRAFT else None)
    _ops.add_history(memo.record.path, line)
    fresh = get_memo(memo.loop, memo.id)
    _ops.stamp(fresh.record.path, by, memo_fingerprint(fresh))
    return notify(memo.loop, memo.id, APPROVED, by)


def _move(memo: Memo, by: str, to: str, **more: Any) -> str:
    _ops.add_history(memo.record.path, _ops.history_line(by, to, **more))
    return notify(memo.loop, memo.id, to, by)


def _need(memo: Memo, allowed: tuple[str, ...], act: str) -> MemoState:
    state = memo_state(memo)
    if state.state not in allowed:
        raise LoopError(f"memo {memo.id} is {state.label}; it can be {act} only when it is "
                        f"{' or '.join(allowed)}")
    if not state.signed.valid:
        raise LoopError(f"memo {memo.id} is {state.state} and its signature no longer holds "
                        f"({state.signed.why}). It is signed again first: "
                        f"`murmurent loop approve {memo.loop.name} --memo {memo.id}`")
    return state


def compare_stock(memo: Memo) -> dict[str, Any]:
    """The memo's reagents against the lab's stock, by name only."""
    reagents = [str(r) for r in (memo.meta.get("reagents") or []) if str(r).strip()]
    if not reagents:
        return {"compared": False, "why": "the memo lists no reagent"}
    try:
        from . import inventory
        items = inventory.iter_items(memo.loop.env)
        if not items:
            return {"compared": False, "why": "the lab's records hold no inventory"}
        found = inventory.provision(reagents, items)
    except Exception as exc:  # noqa: BLE001
        return {"compared": False, "why": f"the inventory could not be read ({exc.__class__.__name__})"}
    return {"compared": True, "gaps": list(found.get("gaps") or []),
            "expiring": list(found.get("expiring") or [])}


def send(memo: Memo, by: str) -> tuple[str, dict[str, Any]]:
    """approved to sent. For work that leaves the project the agreement, the
    counsel line and the lead's signature are required first."""
    loop = memo.loop
    if not (loop.is_designated(by) or loop.is_lead(by)):
        raise LoopError(f"a memo is sent by a designated member or the lead; {loop.you_are(by)}")
    _need(memo, (APPROVED,), "sent")
    problems = outside_problems(memo)
    if problems:
        raise LoopError(f"memo {memo.id} may not leave the project yet:\n  " + "\n  ".join(problems))
    stock = compare_stock(memo)
    return _move(memo, by, SENT, stock=stock), stock


def agree(memo: Memo, by: str) -> str:
    if not memo.may_act_for_assignee(by):
        raise LoopError(f"memo {memo.id} is agreed by the person it is for, {memo.assignee}; "
                        f"you are {_lr.at(by)}")
    _need(memo, (SENT,), "agreed")
    return _move(memo, by, AGREED, on_behalf_of=None if memo.is_assignee(by) else memo.assignee)


def propose(memo: Memo, by: str, change: str, reason: str) -> str:
    """The assignee challenges the protocol: a proposed change and its reason."""
    if not memo.may_act_for_assignee(by):
        raise LoopError(f"a change to memo {memo.id} is proposed by the person it is for, "
                        f"{memo.assignee}; you are {_lr.at(by)}")
    if not change.strip() or not reason.strip():
        raise LoopError("a proposal needs the change (--change) and the reason for it (--reason)")
    refuse_identifiers(f"{change} {reason}", "the proposal")
    _need(memo, (SENT, AGREED), "challenged")
    return _move(memo, by, PROPOSED, change=change.strip(), reason=reason.strip(),
                 on_behalf_of=None if memo.is_assignee(by) else memo.assignee)


def start(memo: Memo, by: str) -> str:
    if not memo.may_act_for_assignee(by):
        raise LoopError(f"memo {memo.id} is started by the person it is for, {memo.assignee}; "
                        f"you are {_lr.at(by)}")
    _need(memo, (AGREED,), "started")
    return _move(memo, by, IN_PROGRESS,
                 on_behalf_of=None if memo.is_assignee(by) else memo.assignee)


def decline(memo: Memo, by: str, reason: str) -> str:
    if not (memo.is_assignee(by) or memo.loop.is_designated(by)):
        raise LoopError(f"memo {memo.id} is declined by the person it is for "
                        f"({memo.assignee}) or a designated member; you are {_lr.at(by)}")
    if not reason.strip():
        raise LoopError("declining needs a reason (--reason)")
    refuse_identifiers(reason, "the reason")
    state = memo_state(memo)
    if state.state in (*FINAL, RETURNED):
        raise LoopError(f"memo {memo.id} is {state.state}; it is no longer open")
    return _move(memo, by, DECLINED, reason=reason.strip())


def proposals(memo: Memo) -> list[dict]:
    """The protocol changes proposed on this memo, in order."""
    return [h for h in memo.history if h.get("to") == PROPOSED]
