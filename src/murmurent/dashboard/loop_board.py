"""
Purpose: The dashboard's board for lab-in-the-loop projects. Two routes that
         only read: ``GET /api/loop/board`` (every loop in the murmurent-ready
         repositories on this computer: the cycle, the four stages, each memo,
         what is signed, who each step waits on) and ``GET /api/loop/check``
         (what ``murmurent loop check`` reports for one loop, on request).
         Everything is worked out with the functions the commands use
         (``core/loop_status.py`` and the modules it reads); this file holds
         no second copy of their rules. It decides one thing of its own: what
         may be shown for a project of each sensitivity (``may_show``).
Author: Timothy Wu (with Claude Code)
Date: 2026-12-25
Input: The repositories the dashboard's inventory lists as murmurent-ready
       clones on this computer, their ``loops/`` folders, the projects'
       records, and, where a data root is set, the manifests under it. No
       network call and no GitHub call.
Output: JSON for the page ``docs/designer_dashboard/hifi-loop.jsx``. Nothing
        is written, signed, sent or filed. Guide: docs/lab_loop.md, "On the
        dashboard"; design: docs/lab_loop_plan.md, "Step 3".
"""

from __future__ import annotations

import datetime as _dt
import re
import time
from pathlib import Path
from typing import Any, Callable

from fastapi import FastAPI, HTTPException, Query, Request

from ..core import assay_format as _af
from ..core import loop_memo as _memo
from ..core import loop_pack as _pack
from ..core import loop_records as _lr
from ..core import loop_return as _ret
from ..core import loop_status as _status
from ..core import sensitivity as _sens

#: The longest line of text sent from a record, in characters.
LINE = 300
#: The longest sentence sent from ``loop check``.
CHECK_LINE = 600
#: The most findings one check answers with.
MAX_FINDINGS = 200
#: The most history lines sent for one record.
MAX_HISTORY = 30

STANDARD, RESTRICTED, PROTECTED = "standard", "restricted", _sens.PROTECTED

#: What a tier may be shown. Anything not named here is shown to no tier.
_SHOWN: dict[str, tuple[str, ...]] = {
    "question": (STANDARD, RESTRICTED),
    "people": (STANDARD, RESTRICTED),
    "dates": (STANDARD, RESTRICTED),
    "design": (STANDARD, RESTRICTED),
    "next": (STANDARD, RESTRICTED),
    "returns": (STANDARD, RESTRICTED),
    "analysis": (STANDARD, RESTRICTED),
    "check": (STANDARD, RESTRICTED),
    "titles": (STANDARD,),
    "history": (STANDARD,),
}


def tier_of(sensitivity: Any) -> str:
    """The tier a sensitivity is treated as. Anything that is not one of the
    three known tiers, a missing one included, is treated as protected."""
    tier = _sens.normalize(sensitivity)
    return tier if tier in (STANDARD, RESTRICTED, PROTECTED) else PROTECTED


_ORDER = (STANDARD, RESTRICTED, PROTECTED)


def repo_tier(repo: Path, own: Any) -> str:
    """The tier the board uses for a loop: the most sensitive of the project
    its ``loop.md`` names (``own``) and every project whose record lists the
    repository by its folder's name. A loop record can name a standard
    project while the repository also belongs to a protected one; the
    repository's work is then treated as protected. Records that cannot be
    read count as protected."""
    tiers = [tier_of(own)]
    try:
        from ..core import cert_projects as _cp
        folder = Path(repo).name.casefold()
        for project in _cp.iter_projects():
            for ref in getattr(project, "repos", ()) or ():
                if str(getattr(ref, "name", "") or "").strip().casefold() == folder:
                    tiers.append(tier_of(getattr(project, "sensitivity", None)))
                    break
    except Exception:  # noqa: BLE001 - unreadable records: the cautious tier
        tiers.append(PROTECTED)
    return max(tiers, key=_ORDER.index)


def inside(repo: Path, name: str) -> bool:
    """Whether a loop's folder really sits in the repository. A folder under
    ``loops/`` that is a link to somewhere else is not read: the board shows
    a repository's own loops and nothing a link points at."""
    try:
        root = Path(repo).resolve()
        return (Path(repo) / _lr.LOOPS_DIR / name).resolve().is_relative_to(root / _lr.LOOPS_DIR)
    except (OSError, ValueError):
        return False


def may_show(sensitivity: Any, what: str) -> bool:
    """Whether the board may show ``what`` for a project of this sensitivity.

    The dashboard can be opened from another computer through a tunnel, and
    a route that only reads asks for no session, so this rule is the
    protection. A sensitivity that is missing or unknown counts as protected.

    | ``what``   | What it covers                                        | standard | restricted | protected |
    |------------|-------------------------------------------------------|----------|------------|-----------|
    | (always)   | loop, project, how much is left to people, cycle,     | yes      | yes        | yes       |
    |            | stage; each memo's identifier, make or test, state,   |          |            |           |
    |            | signed or not                                         |          |            |           |
    | question   | the question, hypothesis or selection, the limits     | yes      | yes        | no        |
    | people     | lead, designated members, who a memo is for, who      | yes      | yes        | no        |
    |            | signed, who a step waits on                           |          |            |           |
    | dates      | due, signed on                                        | yes      | yes        | no        |
    | design     | the design's state, the audit's verdict word, whether | yes      | yes        | no        |
    |            | the loop record is signed                             |          |            |           |
    | next       | the next step and a memo's notes, as ``loop status``  | yes      | yes        | no        |
    |            | prints them                                           |          |            |           |
    | returns    | how many returns, the standing return's verdict and   | yes      | yes        | no        |
    |            | outcome                                               |          |            |           |
    | analysis   | the context packs; the decision's identifier, choice  | yes      | yes        | no        |
    |            | and outcome                                           |          |            |           |
    | check      | the sentences of ``loop check``                       | yes      | yes        | no        |
    | titles     | a memo's title, the audit's whole verdict line        | yes      | no         | no        |
    | history    | a record's history lines, with the reason typed       | yes      | no         | no        |
    | (never)    | a measured value, a row of a table, a sample's name,  | no       | no         | no        |
    |            | the text of a report, design, memo, analysis or       |          |            |           |
    |            | decision, a count of rows or samples                  |          |            |           |

    The restricted column is what ``loop status`` and ``loop memo list``
    print for such a project. The protected column is stricter than those
    commands: they print to the terminal of someone working in the
    repository, and this answers a browser. A ``what`` that is not in the
    table is shown to no tier."""
    return tier_of(sensitivity) in _SHOWN.get(what, ())


def cut(text: Any, limit: int = LINE) -> str:
    """Text from a record as one plain line: control characters replaced,
    runs of blanks closed up, and cut to ``limit`` characters."""
    line = " ".join(_af.printable("" if text is None else text).split())
    return line if len(line) <= limit else line[:limit - 1] + "…"


# --------------------------------------------------------------------------
# Fixed words the page shows. None of them comes from a record.
# --------------------------------------------------------------------------

_WHO_DOES_WHAT = {
    "people_led": ("people-led",
                   "Members interpret the results, with agents. A designated member signs "
                   "every design, memo, return and decision."),
    "shared": ("shared",
               "A statistical model named in the design interprets the results, run by a "
               "member. Members review, and a designated member still signs every design, "
               "memo, return and decision."),
    "model_driven": ("model-driven",
                     "Not available yet. A loop in which a model starts bench work on its own "
                     "is not built, and a loop record may not claim it."),
}


def spectrum() -> list[dict[str, Any]]:
    """The scale from "people do the work" to "a model does the work": each
    place the code knows, in order, and whether it is built."""
    out = []
    for key in (*_lr.INVOLVEMENT, *_lr.INVOLVEMENT_NOT_BUILT):
        label, who = _WHO_DOES_WHAT.get(key, (key.replace("_", "-"), ""))
        out.append({"key": key, "label": label, "who_signs": who,
                    "built": key in _lr.INVOLVEMENT})
    return out


#: Who signs each record and what the signature covers: the table "Who signs
#: what" of docs/lab_loop.md, word for word (a test compares the two).
SIGNS: dict[str, dict[str, str]] = {
    "loop": {
        "record": "the loop record, loop.md", "who": "the project's lead",
        "command": "murmurent loop approve <loop>",
        "covers": "the question, the kind, the designated members, the limits, the budget, "
                  "the stopping rule, and the reference set"},
    "design": {
        "record": "a cycle's design", "who": "a designated member",
        "command": "murmurent loop approve <loop> --design",
        "covers": "every section, the loop record, and the audit"},
    "memo": {
        "record": "a memo",
        "who": "a designated member; the lead for work that leaves the project",
        "command": "murmurent loop approve <loop> --memo <memo>",
        "covers": "the memo, its sample list, its protocol file, the assay format file in "
                  "use, and the design"},
    "return": {
        "record": "a return",
        "who": "a designated member who is not the person who did the work",
        "command": "murmurent loop memo accept <memo>",
        "covers": "the return's manifest, its verdict, and the outcome chosen"},
    "decision": {
        "record": "a cycle's decision", "who": "a designated member",
        "command": "murmurent loop decide <loop> ...",
        "covers": "the decision, its list of evidence, and the analysis"},
}

UNREADABLE = ("This loop could not be read ({why}). For the reason, run this in its "
              "repository: murmurent loop status")
LINKED = ("This loop's folder is a link to somewhere outside the repository's loops folder, "
          "so the board does not read it.")
ODD_NAME = ("This loop's folder has a name the loop commands do not take (lower-case letters, "
            "digits and underscores, starting with a letter), so it cannot be checked from here.")
WITHHELD = ("Withheld: the project is protected, or its sensitivity is not known. Read it "
            "in a terminal, in the repository: murmurent loop check")


def memo_next(loop: str, memo_id: str, state: str, verdict: str = "") -> str:
    """The command that moves a memo on from ``state``, as the guide's "One
    cycle, step by step" gives it. Words to copy, for a person at a
    terminal; nothing here runs. "" for a memo that has reached its end.
    The core has no function for this (each command prints its own next
    step when it finishes), so the list is kept here, beside the page."""
    if state.endswith("(signature broken)"):
        return f"murmurent loop approve {loop} --memo {memo_id}"
    return {
        _memo.DRAFT: f"murmurent loop approve {loop} --memo {memo_id}",
        _memo.APPROVED: f"murmurent loop memo send {memo_id}",
        _memo.SENT: f"murmurent loop memo agree {memo_id}",
        _memo.AGREED: f"murmurent loop memo start {memo_id}",
        _memo.IN_PROGRESS: f"murmurent loop return {memo_id} <table.csv> --original <file> "
                           "--report <report.md>",
        _memo.PROPOSED: f"murmurent loop memo show {memo_id}",
        _memo.RETURNED: (f"murmurent loop memo accept {memo_id} --close-failed"
                         if verdict == _ret.FAILED_RUN
                         else f"murmurent loop memo accept {memo_id}"),
    }.get(state, "")


# --------------------------------------------------------------------------
# One loop, as the board shows it
# --------------------------------------------------------------------------

def _history(log: Any) -> list[dict[str, Any]]:
    """A record's history lines as ``loop memo show`` prints them: who, when,
    what, whether a person was at a terminal, and the words typed."""
    lines = [h for h in log if isinstance(h, dict)] if isinstance(log, list) else []
    out = []
    for h in lines[-MAX_HISTORY:]:
        typed = "; ".join(f"{k}: {h[k]}" for k in ("change", "reason", "on_behalf_of", "note")
                          if h.get(k) not in (None, ""))
        out.append({"date": cut(h.get("date"), 20), "by": cut(h.get("by"), 60),
                    "to": cut(h.get("to"), 60), "at_terminal": h.get("at_terminal") is True,
                    "text": cut(typed)})
    return out


def _title(body: str) -> str:
    for line in str(body or "").splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return ""


def _memo_entries(loop: _lr.Loop, cycle: int, tier: str,
                  rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The memos of a cycle. ``rows`` is what ``loop memo list`` works from
    (``loop_status.memo_states``); the signature and the returns are added
    with the functions ``loop memo show`` uses."""
    by_id = {m.id: m for m in _memo.memos_of(loop, cycle)}
    out = []
    for row in rows:
        memo_id = str(row.get("memo") or "")
        memo = by_id.get(memo_id)
        readable = memo is not None and not memo.record.error
        parsed = _memo.parse_id(memo_id)
        state, final = str(row.get("state") or ""), bool(row.get("final"))
        entry: dict[str, Any] = {
            "memo": cut(memo_id, 40), "stage": parsed[1] if parsed else "",
            "state": cut(state, 80), "final": final,
            "signed": bool(readable and _memo.memo_sign(memo).valid),
        }
        live = _ret.live_return(memo) if readable else None
        if may_show(tier, "people"):
            entry.update(assigned_to=cut(row.get("assigned_to"), 80),
                         destination=cut(row.get("destination"), 40),
                         waiting_on=cut(row.get("waiting_on")))
        if may_show(tier, "dates"):
            entry["due"] = cut(row.get("due"), 20)
        if may_show(tier, "next"):
            entry["notes"] = [cut(n) for n in (row.get("notes") or [])[:6]]
            entry["booking"] = cut(row.get("booking"))
            entry["next"] = "" if final or not parsed else memo_next(
                loop.name, memo_id, state, live.verdict if live else "")
        if may_show(tier, "returns") and readable:
            entry["returns"] = len(_ret.returns_of(memo))
            entry["verdict"] = cut(live.verdict, 40) if live else ""
            entry["outcome"] = state if state in _memo.OUTCOMES else ""
            if live is not None and entry["outcome"]:
                sign = _ret.acceptance_sign(live)
                if may_show(tier, "people"):
                    entry["accepted_by"] = cut(sign.by, 60)
                if may_show(tier, "dates"):
                    entry["accepted_on"] = cut(sign.date, 20)
        if may_show(tier, "titles") and readable:
            entry["title"] = cut(_title(memo.record.body), 160)
        if may_show(tier, "history") and readable:
            entry["history"] = _history(memo.history)
        out.append(entry)
    return out


def _design_entry(loop: _lr.Loop, cycle: int, tier: str,
                  design: dict[str, Any]) -> dict[str, Any]:
    """The design of a cycle. ``design`` is ``loop_status.design_state``."""
    entry: dict[str, Any] = {
        "state": cut(design.get("state"), 80), "signed": design.get("state") == "signed",
        "audit": cut(design.get("audit"), 20), "amendments": int(design.get("amendments") or 0),
        "why": cut(design.get("why")), "next": cut(design.get("next")),
        "problems": [cut(p) for p in (design.get("problems") or [])[:12]],
    }
    if may_show(tier, "people"):
        entry.update(signed_by=cut(design.get("signed_by"), 60),
                     waiting_on=cut(design.get("waiting_on")))
    if may_show(tier, "dates"):
        entry["signed_on"] = cut(design.get("signed_on"), 20)
    if may_show(tier, "titles") or may_show(tier, "history"):
        record = _lr.design_of(loop, cycle)
        if record.ok and may_show(tier, "titles") and entry["audit"]:
            entry["audit_line"] = cut(_lr.audit_of(loop, record).line)
        if record.ok and may_show(tier, "history"):
            entry["history"] = _history(record.meta.get("history"))
    return entry


def _decision_entry(loop: _lr.Loop, cycle: int, tier: str) -> dict[str, Any] | None:
    record = _pack.decision_record(loop, cycle)
    if not record.exists:
        return None
    sign = _pack.decision_sign(loop, cycle)
    entry: dict[str, Any] = {
        "id": cut(record.meta.get("id"), 20), "decision": cut(record.meta.get("decision"), 20),
        "outcome": cut(record.meta.get("outcome"), 20), "signed": bool(sign.valid),
        "draft": _pack.decision_draft(loop, cycle) is not None,
        "why": "" if sign.valid else cut(sign.why),
    }
    if may_show(tier, "people"):
        entry["signed_by"] = cut(sign.by, 60)
    if may_show(tier, "dates"):
        entry["signed_on"] = cut(sign.date, 20)
    return entry


def _cycle_entry(loop: _lr.Loop, cycle: int, tier: str,
                 state: dict[str, Any]) -> dict[str, Any]:
    """One cycle. For the current cycle ``state`` (``loop_status.loop_state``)
    already holds the design and the memos; an earlier cycle is read with
    the same two functions."""
    current = cycle == loop.current_cycle
    if current:
        stage = str(state.get("stage") or "")
    else:
        stage = "DECIDED" if _pack.decision_sign(loop, cycle).valid else "NOT DECIDED"
    rows = state.get("memos") if current else None
    entry: dict[str, Any] = {
        "cycle": cycle, "current": current, "stage": stage,
        "memos": _memo_entries(loop, cycle, tier,
                               rows if rows is not None else _status.memo_states(loop, cycle)),
    }
    if may_show(tier, "design"):
        design = state.get("design") if current else None
        entry["design"] = _design_entry(
            loop, cycle, tier, design if design is not None else _status.design_state(loop, cycle))
    if may_show(tier, "analysis"):
        entry["packs"] = [{"pack": cut(p.get("pack"), 10), "with_reading": bool(p.get("with_reading")),
                           "path": cut(p.get("path"))}
                          for p in _pack.packs_on_record(loop, cycle)]
        entry["decision"] = _decision_entry(loop, cycle, tier)
    if current and may_show(tier, "next"):
        entry["next"] = cut(state.get("next"))
    if current and may_show(tier, "people"):
        entry["waiting_on"] = cut(state.get("waiting_on"))
    return entry


def _commands(name: str) -> dict[str, str]:
    """The two commands that read a loop, when its name is one a command
    takes; a folder with another kind of name gets none."""
    if not _lr.NAME_RE.match(name):
        return {"status_command": "", "check_command": ""}
    return {"status_command": f"murmurent loop status {name}",
            "check_command": f"murmurent loop check {name}"}


def loop_entry(repo: Path, name: str) -> dict[str, Any]:
    """One loop as the board shows it. Never raises: a loop that cannot be
    read answers with an ``error`` line. The line says no more than that,
    because a loop whose project cannot be read has no known sensitivity,
    and the reason may quote the record."""
    usable = bool(_lr.NAME_RE.match(name))
    base: dict[str, Any] = {"loop": cut(name, 80), "checkable": usable,
                            "name_note": "" if usable else ODD_NAME, **_commands(name)}
    if not inside(repo, name):
        return {**base, "checkable": False, "sensitivity": "unknown", "withheld": True,
                "cycles": [], "error": LINKED}
    try:
        loop = _lr.open_loop(repo, name)
        state = _status.loop_state(loop)
        tier = repo_tier(repo, loop.project.sensitivity)
        entry: dict[str, Any] = {
            **base, "project": cut(loop.project.name, 120), "sensitivity": tier,
            "withheld": tier == PROTECTED, "involvement": cut(loop.involvement, 40),
            "cycle": loop.current_cycle, "stage": cut(state.get("stage"), 20), "error": "",
        }
        if may_show(tier, "question"):
            entry.update(question=cut(state.get("question")), kind=cut(loop.kind, 40),
                         max_cycles=cut(state.get("max_cycles"), 10),
                         primary_tests_so_far=cut(state.get("primary_tests_so_far"), 10))
        if may_show(tier, "people"):
            entry.update(lead=cut(state.get("lead"), 60),
                         designated_members=[cut(h, 60) for h in loop.designated[:30]])
        if may_show(tier, "design"):
            record = state.get("loop_record") or {}
            signed = {"signed": bool(record.get("signed")),
                      "why": "" if record.get("signed") else cut(record.get("why"))}
            if may_show(tier, "people"):
                signed["by"] = cut(record.get("by"), 60)
            if may_show(tier, "dates"):
                signed["on"] = cut(record.get("on"), 20)
            if may_show(tier, "history"):
                signed["history"] = _history(loop.meta.get("history"))
            entry["loop_record"] = signed
        entry["cycles"] = [_cycle_entry(loop, n, tier, state) for n in loop.cycles()]
        return entry
    except Exception as exc:  # noqa: BLE001 - one loop never fails the whole answer
        return {**base, "sensitivity": "unknown", "withheld": True, "cycles": [],
                "error": UNREADABLE.format(why=exc.__class__.__name__)}


def board(clones: list[tuple[str, str]]) -> dict[str, Any]:
    """The whole board: each listed repository that has a loop, and its loops."""
    repos = []
    for name, path in clones:
        repo = Path(path)
        loops = [loop_entry(repo, one) for one in _lr.find_loops(repo)]
        if loops:
            repos.append({"repo": cut(name, 120), "path": path, "loops": loops})
    repos.sort(key=lambda r: r["repo"])
    return {
        "repos": repos, "loops": sum(len(r["loops"]) for r in repos),
        "spectrum": spectrum(), "signs": SIGNS,
        "stages": [_status.STAGE_DESIGN, _status.STAGE_MAKE, _status.STAGE_TEST,
                   _status.STAGE_ANALYZE],
        "read_only": True,
        "read_at": _dt.datetime.now().astimezone().isoformat(timespec="seconds"),
    }


_RECORD_PATH = re.compile(
    r"^loops/[a-z][a-z0-9_]*(?:/loop\.md|/cycle_\d{2,}(?:/(?:design|analysis|decision)\.md"
    r"|/(?:memos|returns)/C\d{2,}-[MT]\d+(?:_r\d+)?\.md)?)?$")


def check(repo: Path, name: str) -> dict[str, Any]:
    """What ``murmurent loop check`` reports for one loop, with the time it
    took. Changes nothing. For a protected project, and one whose
    sensitivity is not known, each finding keeps its level and the path of
    its record, and its sentence is withheld."""
    started = time.monotonic()
    tier = PROTECTED
    try:
        loop = _lr.open_loop(repo, name)
        tier = repo_tier(repo, loop.project.sensitivity)
        found = _lr.check_loop(loop)
    except Exception as exc:  # noqa: BLE001 - reported as the command reports it
        found = [_lr.problem(f"{_lr.LOOPS_DIR}/{name}" if _lr.NAME_RE.match(name) else "",
                             UNREADABLE.format(why=exc.__class__.__name__))]
        tier = "unreadable"
    rows = []
    for f in found[:MAX_FINDINGS]:
        if tier == "unreadable" or may_show(tier, "check"):
            rows.append({"level": f.level, "where": cut(f.where), "message": cut(f.message, CHECK_LINE)})
        else:
            rows.append({"level": f.level, "message": WITHHELD,
                         "where": f.where if _RECORD_PATH.match(str(f.where)) else ""})
    problems = sum(1 for f in found if f.level == "problem")
    return {
        "loop": cut(name, 80), "ok": problems == 0, "problems": problems,
        "notes": sum(1 for f in found if f.level == "note"),
        "findings": rows, "more": max(0, len(found) - MAX_FINDINGS),
        "withheld": tier not in (STANDARD, RESTRICTED, "unreadable"),
        "seconds": round(time.monotonic() - started, 2),
        "checked_at": _dt.datetime.now().astimezone().isoformat(timespec="seconds"),
    }


# --------------------------------------------------------------------------
# The routes
# --------------------------------------------------------------------------

def register(app: FastAPI, ready_clones: Callable[[], list]) -> None:
    """Add the board's two routes to ``app``. ``ready_clones`` is the
    dashboard's own list of murmurent-ready clones on this computer, from
    its cached inventory: ``[(repository name, {"path": ...}), ...]``."""

    def listed() -> list[tuple[str, str]]:
        """(repository name, path) for each listed clone that has a loop."""
        out = []
        for name, clone in ready_clones() or []:
            path = clone.get("path") if isinstance(clone, dict) else None
            if isinstance(path, str) and path and _lr.find_loops(Path(path)):
                out.append((str(name), path))
        return out

    @app.get("/api/loop/board")
    def get_loop_board() -> dict:
        """Every loop in the murmurent-ready repositories on this computer.

        Worked out on every request from files on this computer: no network
        call, no GitHub call. What is shown depends on each project's
        sensitivity (``may_show``). A loop that cannot be read carries an
        ``error`` line; the request never fails for it. Read-only.
        """
        return board(listed())

    @app.get("/api/loop/check")
    def get_loop_check(
        request: Request,
        path: str = Query(..., description="A repository the board lists, exactly as it lists it."),
        loop: str = Query(..., description="A loop of that repository, as the board lists it."),
    ) -> dict:
        """What ``murmurent loop check`` reports for one loop: problems and notes.

        On request only: the check reads the filed result tables again and
        may take time. ``path`` and ``loop`` must be a repository and a loop
        the board itself lists; anything else is a 404. The path that is
        opened is the inventory's own, never the request's. Read-only.
        """
        # The check reads filed tables again and can take seconds. A page on
        # another site, open in the same browser, must not be able to make
        # this computer do that over and over. Browsers say where a request
        # came from; a program that is not a browser sends no such header.
        site = (request.headers.get("sec-fetch-site") or "same-origin").strip().lower()
        if site not in ("same-origin", "none"):
            raise HTTPException(status_code=403, detail="not asked by the dashboard's own page")
        known = {p: (name, p) for name, p in listed()}
        if path not in known:
            raise HTTPException(status_code=404, detail="not a repository the loop board lists")
        repo_name, repo_path = known[path]
        names = [n for n in _lr.find_loops(Path(repo_path))
                 if _lr.NAME_RE.match(n) and inside(Path(repo_path), n)]
        if loop not in names:
            raise HTTPException(status_code=404, detail="not a loop the board lists, or one "
                                                        "whose folder cannot be checked from here")
        return {"repo": cut(repo_name, 120), **check(Path(repo_path), names[names.index(loop)])}


__all__ = ["register", "board", "check", "loop_entry", "may_show", "tier_of", "repo_tier",
           "inside", "cut",
           "spectrum", "memo_next", "SIGNS", "LINE", "CHECK_LINE"]
