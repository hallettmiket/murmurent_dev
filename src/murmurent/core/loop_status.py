"""
Purpose: Say where a lab-in-the-loop project stands: which cycle, which of
         the four stages (design, make, test, analyze), what is signed, and
         who the loop is waiting on. Worked out from the records and their
         signatures each time; a record's own ``status`` word is never read.
Author: Timothy Wu (with Claude Code)
Date: 2026-12-25
Input: A :class:`~murmurent.core.loop_records.Loop`.
Output: A dictionary (for ``--json``) and the lines ``murmurent loop status``
        prints. Nothing is written.
"""

from __future__ import annotations

from typing import Any

from . import loop_records as _lr
from .loop_records import Loop

STAGE_DESIGN, STAGE_MAKE, STAGE_TEST, STAGE_ANALYZE = "DESIGN", "MAKE", "TEST", "ANALYZE"


def core_booking(memo: Any) -> str:
    """For a memo to a core that points at a booking: the state the core's
    own record gives it. The core's record stays the authority."""
    request_id = str(memo.meta.get("request_id") or "").strip()
    if memo.destination != "core" or not request_id:
        return ""
    try:
        from . import service_requests
        found = service_requests.get_request(memo.assignee.lstrip("@"), request_id,
                                             env=memo.loop.env)
    except Exception:  # noqa: BLE001
        return "booking could not be read"
    return f"booking {request_id}: {found.state}" if found else f"booking {request_id}: not found"


def memo_states(loop: Loop, cycle: int) -> list[dict[str, Any]]:
    from . import loop_memo as _memo
    out = []
    for memo in _memo.memos_of(loop, cycle):
        if memo.record.error:
            out.append({"memo": memo.id, "state": "unreadable", "final": False,
                        "waiting_on": "", "notes": [memo.record.error]})
            continue
        st = _memo.memo_state(memo)
        out.append({"memo": memo.id, "stage": memo.stage, "state": st.label, "final": st.final,
                    "assigned_to": memo.assignee, "destination": memo.destination,
                    "due": str(memo.meta.get("due") or ""), "waiting_on": st.waiting_on,
                    "notes": st.notes, "booking": core_booking(memo)})
    return out


def design_state(loop: Loop, cycle: int) -> dict[str, Any]:
    """The design of one cycle: not written, written, audited, signed."""
    design = _lr.design_of(loop, cycle)
    if not design.exists:
        return {"state": "not written", "next": f"murmurent loop design {loop.name}",
                "waiting_on": ", ".join(loop.designated) or "a designated member"}
    problems = _lr.design_problems(loop, cycle, design)
    sign = _lr.design_sign(loop, design)
    audit = _lr.audit_of(loop, design) if design.ok else _lr.Audit(False)
    out: dict[str, Any] = {"audit": audit.verdict if audit.present and audit.current else "",
                           "amendments": len(design.meta.get("amendments") or [])
                           if design.ok else 0}
    if sign.valid:
        return {**out, "state": "signed", "signed_by": sign.by, "signed_on": sign.date}
    if problems:
        return {**out, "state": "incomplete", "problems": problems,
                "waiting_on": ", ".join(loop.designated)}
    if audit.why_not:
        return {**out, "state": "written, not audited" if not audit.present or not audit.current
                else f"audited ({audit.verdict})", "why": audit.why_not,
                "waiting_on": "an audit by the adversary" if audit.verdict != "Reject"
                else ", ".join(loop.designated)}
    return {**out, "state": f"audited ({audit.verdict}), not signed", "why": sign.why,
            "next": f"murmurent loop approve {loop.name} --design",
            "waiting_on": ", ".join(loop.designated)}


def primary_tests(loop: Loop) -> int:
    """The running count of primary tests across the loop's cycles, from
    each design's ``comparisons``."""
    total = 0
    for n in loop.cycles():
        comparisons = _lr.design_of(loop, n).meta.get("comparisons")
        value = comparisons.get("primary_tests") if isinstance(comparisons, dict) else None
        if isinstance(value, int) and not isinstance(value, bool):
            total += value
    return total


def loop_state(loop: Loop) -> dict[str, Any]:
    """Where the loop stands, as a dictionary."""
    sign = _lr.loop_sign(loop)
    cycle = loop.current_cycle
    state: dict[str, Any] = {
        "loop": loop.name, "project": loop.project.name,
        "sensitivity": loop.project.sensitivity, "involvement": loop.involvement,
        "kind": loop.kind, "question": str(loop.meta.get("question") or ""),
        "lead": loop.project.lead, "designated_members": loop.designated,
        "loop_record": {"signed": sign.valid, "by": sign.by, "on": sign.date, "why": sign.why},
        "cycle": cycle, "max_cycles": loop.meta.get("max_cycles"),
        "primary_tests_so_far": primary_tests(loop),
    }
    if not sign.valid:
        state.update(stage=STAGE_DESIGN, waiting_on=loop.project.lead,
                     next=f"murmurent loop approve {loop.name}")
    if cycle:
        design = design_state(loop, cycle)
        state["design"] = design
        if design["state"] != "signed" and sign.valid:
            state.update(stage=STAGE_DESIGN, waiting_on=design.get("waiting_on", ""),
                         next=design.get("next", ""))
        memos = memo_states(loop, cycle)
        state["memos"] = memos
        if "stage" not in state:
            still_open = [m for m in memos if not m["final"]]
            if not memos:
                state.update(stage=STAGE_TEST, waiting_on=", ".join(loop.designated),
                             next=f"murmurent loop memo new {loop.name} --stage test ...")
            elif still_open:
                make = any(m.get("stage") == "make" for m in still_open)
                state.update(stage=STAGE_MAKE if make else STAGE_TEST,
                             waiting_on="; ".join(dict.fromkeys(
                                 f"{m['waiting_on']} ({m['memo']})" for m in still_open
                                 if m["waiting_on"])))
            else:
                state.update(stage=STAGE_ANALYZE, waiting_on=", ".join(loop.designated),
                             next=f"murmurent loop analyze {loop.name}")
    state.setdefault("stage", STAGE_DESIGN)
    return state


def format_state(state: dict[str, Any]) -> list[str]:
    """The lines ``murmurent loop status`` prints for one loop."""
    record = state["loop_record"]
    lines = [
        f"{state['loop']}  (project {state['project']}, {state['sensitivity']}, "
        f"{state['involvement']})",
        f"  question:     {state['question'] or '(none written)'}",
        "  loop record:  " + (f"signed by {record['by']} on {record['on']}" if record["signed"]
                              else record["why"]),
        f"  cycle:        {state['cycle']} of at most {state['max_cycles']}",
        f"  stage:        {state['stage']}",
    ]
    design = state.get("design")
    if design:
        text = design["state"]
        if design["state"] == "signed":
            text = f"signed by {design['signed_by']} on {design['signed_on']}"
            if design.get("audit"):
                text += f"; audit: {design['audit']}"
            if design.get("amendments"):
                text += f"; amended after data {design['amendments']} time(s)"
        lines.append(f"  design:       {text}")
        for p in design.get("problems", [])[:12]:
            lines.append(f"                - {p}")
        if design.get("why") and design["state"] != "signed":
            lines.append(f"                {design['why']}")
    for m in state.get("memos", []):
        lines.append(f"  memo {m['memo']}:  {m['state']}"
                     + (f", for {m['assigned_to']}" if m.get("assigned_to") else "")
                     + (f", due {m['due']}" if m.get("due") and not m["final"] else "")
                     + (f"; {m['booking']}" if m.get("booking") else ""))
        for text in m.get("notes", []):
            lines.append(f"                {text}")
    lines.append(f"  primary tests so far, all cycles: {state['primary_tests_so_far']}")
    if state.get("waiting_on"):
        lines.append(f"  waiting on:   {state['waiting_on']}")
    if state.get("next"):
        lines.append(f"  next:         {state['next']}")
    return lines
