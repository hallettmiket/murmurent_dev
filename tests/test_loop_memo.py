"""
Purpose: Tests of a job memo's life in a lab-in-the-loop project: writing one,
         what its signature covers, who may sign, send, agree, challenge, start
         and decline, what work leaving the project needs first, and the one
         line each change sends to Slack (to a recorder; nothing is posted).
Author: Timothy Wu (with Claude Code)
Date: 2026-12-25
Input: The ``world`` fixture: a temporary project, data root and repository.
Output: None; assertions only.
"""

from __future__ import annotations

import json

import pytest

from murmurent.core import loop_memo as lm
from murmurent.core import loop_records as lr

from .loop_fixtures import (LOOP, PROTOCOL, fill_memo, memo_file, memo_to, new_loop, new_memo,
                            samples_file, signed_design, world)  # noqa: F401


def memo(w, memo_id):
    return lm.get_memo(w.loop(), memo_id)


def state(w, memo_id):
    return lm.memo_state(memo(w, memo_id))


# ---- writing a memo ------------------------------------------------------------------------

def test_memo_identifier():
    assert lm.parse_id("C02-T1") == (2, "test", 1)
    assert lm.parse_id("C10-M3") == (10, "make", 3)
    for bad in ("", "C2-T1", "c02-t1", "C02-X1", "C02-T", "notes"):
        assert lm.parse_id(bad) is None


def test_a_memo_needs_a_signed_design(world):
    new_loop(world)
    out = world.run("memo", "new", LOOP, "--stage", "test", "--assign", "@bench",
                    "--due", "2027-01-15")
    assert out.exit_code != 0
    assert "not signed by the lead" in out.output
    world.ok("approve", LOOP, user="lead")
    world.ok("design", LOOP)
    out = world.run("memo", "new", LOOP, "--stage", "test", "--assign", "@bench",
                    "--due", "2027-01-15")
    assert out.exit_code != 0
    assert "design of cycle 1" in out.output
    assert not (world.loop_dir / "cycle_01" / "memos").exists()


def test_new_memo_is_a_draft_with_the_reference_set_listed(world):
    signed_design(world)
    memo_id = new_memo(world, fill=False)
    assert memo_id == "C01-T1"
    m = memo(world, memo_id)
    assert m.stage == "test" and m.assay == "plate_viability" and m.assignee == "@bench"
    assert "SYNTHETIC_ref_01" in m.file("samples").read_text()
    st = state(world, memo_id)
    assert st.state == lm.DRAFT and not st.signed.valid
    assert st.waiting_on == "@lead, @member"
    problems = lm.memo_problems(m)
    assert any('"Why:"' in p for p in problems)
    assert new_memo(world, fill=False) == "C01-T2"
    assert new_memo(world, stage="make", assay=None, fill=False) == "C01-M1"


@pytest.mark.parametrize("args, said", [
    (("--stage", "test", "--assign", "@bench", "--due", "soon"), "YYYY-MM-DD"),
    (("--stage", "test", "--due", "2027-01-15"), "--assign"),
    (("--assign", "@bench", "--due", "2027-01-15"), "make or test"),
])
def test_new_memo_refusals(world, args, said):
    signed_design(world)
    out = world.run("memo", "new", LOOP, *args)
    assert out.exit_code != 0 and said in out.output


@pytest.mark.parametrize("old, new, said", [
    ("assay: plate_viability", "assay: no_such_format", "no assay format called"),
    ("assay: plate_viability", "assay: qpcr", "not one the cycle's design lists"),
    ("assay: plate_viability", "assay: ''", "a test memo names the assay format"),
    ('assigned_to: "@bench"', 'assigned_to: "@stranger"', "is not a member of project"),
    ("due: 2027-01-15", "due: next week", "`due` must be a date"),
    ("destination: member", "destination: mars", "`destination` must be one of"),
    (f'protocol: "{PROTOCOL}"', 'protocol: "protocols/missing.md"', "is not there"),
    (f'protocol: "{PROTOCOL}"', "protocol: ''", "`protocol` is empty"),
    ('samples: "C01-T1_samples.csv"', "samples: elsewhere.csv", "is not there"),
    ('samples: "C01-T1_samples.csv"', "samples: ../C01-T1_samples.csv", "climb out"),
    ('samples: "C01-T1_samples.csv"', "samples: sub/list.csv", "beside the memo"),
    ("stage: test", "stage: make", "`stage` must be test"),
    ("cycle: 1", "cycle: 2", "`cycle` must be 1"),
    ("Controls: SYNTHETIC", "Controls:\nNot: SYNTHETIC", '"Controls:" is missing or empty'),
])
def test_what_is_wrong_with_a_memo(world, old, new, said):
    signed_design(world)
    memo_id = new_memo(world)
    world.edit(memo_file(world, memo_id), old, new)
    problems = lm.memo_problems(memo(world, memo_id))
    assert any(said in p for p in problems), problems
    out = world.run("approve", LOOP, "--memo", memo_id, user="member")
    assert out.exit_code != 0 and "not ready to sign" in out.output
    assert state(world, memo_id).state == lm.DRAFT


def test_the_reference_set_is_run_in_every_test_memo(world):
    signed_design(world)
    memo_id = new_memo(world)
    listing = memo_file(world, memo_id).with_name(f"{memo_id}_samples.csv")
    listing.write_text("sample_id,what_it_is\nSYNTHETIC_cmpd_01,SYNTHETIC compound\n")
    assert any("reference set" in p for p in lm.memo_problems(memo(world, memo_id)))
    listing.write_text("sample_id,what_it_is\n")
    assert any("lists no sample" in p for p in lm.memo_problems(memo(world, memo_id)))


def test_a_make_memo_may_name_no_assay(world):
    signed_design(world)
    memo_id = new_memo(world, stage="make", assay=None)
    assert lm.memo_problems(memo(world, memo_id)) == []
    assert lm.memo_parts(memo(world, memo_id))["format"] == "none"


def test_a_shared_loop_files_predictions_before_a_test_memo_is_signed(world):
    new_loop(world, "--involvement", "shared")
    world.ok("approve", LOOP, user="lead")
    world.ok("design", LOOP)
    from .loop_fixtures import audit, fill_design
    fill_design(world)
    audit(world)
    world.ok("approve", LOOP, "--design", user="member")
    memo_id = new_memo(world)
    assert any("predictions" in p for p in lm.memo_problems(memo(world, memo_id)))
    path = memo_file(world, memo_id)
    path.with_name("C01-T1_predictions.csv").write_text("sample_id,predicted\nSYNTHETIC_cmpd_01,0.4\n")
    world.edit(path, "approved_by:", "predictions: C01-T1_predictions.csv\napproved_by:")
    assert lm.memo_problems(memo(world, memo_id)) == []
    world.ok("approve", LOOP, "--memo", memo_id, user="member")
    path.with_name("C01-T1_predictions.csv").write_text("sample_id,predicted\nSYNTHETIC_cmpd_01,0.9\n")
    assert "edited since" in state(world, memo_id).signed.why or not state(world, memo_id).signed.valid


# ---- the signature -------------------------------------------------------------------------

def test_signing_a_memo(world):
    signed_design(world)
    memo_id = new_memo(world)
    out = world.run("approve", LOOP, "--memo", memo_id, user="bench")
    assert out.exit_code != 0 and "designated member" in out.output
    out = world.ok("approve", LOOP, "--memo", memo_id, user="member")
    assert "Signed" in out.output
    st = state(world, memo_id)
    assert st.state == lm.APPROVED and st.signed.valid and st.signed.by == "@member"
    line = memo(world, memo_id).history[-1]
    assert line["to"] == "approved" and line["by"] == "@member" and line["at_terminal"] is True
    out = world.run("approve", LOOP, "--memo", memo_id, user="lead")
    assert out.exit_code != 0 and "already signed" in out.output


def test_signing_is_refused_away_from_a_terminal(world):
    signed_design(world)
    memo_id = new_memo(world)
    world.terminal(False)
    out = world.run("approve", LOOP, "--memo", memo_id, user="member")
    assert out.exit_code != 0 and "terminal" in out.output
    assert state(world, memo_id).state == lm.DRAFT


def test_declining_the_confirmation_signs_nothing(world):
    signed_design(world)
    memo_id = new_memo(world)
    out = world.run("approve", LOOP, "--memo", memo_id, user="member", answer="n\n")
    assert out.exit_code != 0
    assert state(world, memo_id).state == lm.DRAFT
    assert memo(world, memo_id).history == []


def _change_text(w, memo_id):
    w.edit(memo_file(w, memo_id), "Why: SYNTHETIC", "Why: a different SYNTHETIC")


def _change_field(w, memo_id):
    w.edit(memo_file(w, memo_id), "due: 2027-01-15", "due: 2027-02-15")


def _change_samples(w, memo_id):
    with samples_file(w, memo_id).open("a") as handle:
        handle.write("SYNTHETIC_cmpd_02,SYNTHETIC compound\n")


def _change_protocol(w, memo_id):
    (w.repo / PROTOCOL).write_text("SYNTHETIC protocol: read at 48 h instead.\n")


def _change_format(w, memo_id):
    from murmurent.core import assay_format as af
    from murmurent.core.commons import commons_root
    text = (commons_root() / af.SHIPPED_FORMAT_DIR / "plate_viability.yaml").read_text()
    target = w.repo / af.PROJECT_FORMAT_DIR / "plate_viability.yaml"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text + "\n# SYNTHETIC local copy\n")


def _change_design(w, memo_id):
    w.edit(w.loop_dir / "cycle_01" / "design.md", "SYNTHETIC content for this section.",
           "Different SYNTHETIC content.")


def _change_status_only(w, memo_id):
    w.edit(memo_file(w, memo_id), "approved_by:", "status: accepted\napproved_by:")


@pytest.mark.parametrize("change", [_change_text, _change_field, _change_samples,
                                    _change_protocol, _change_format, _change_design])
def test_anything_the_signature_covers_breaks_it(world, change):
    signed_design(world)
    memo_id = memo_to(world, "sent")
    change(world, memo_id)
    st = state(world, memo_id)
    assert not st.signed.valid
    assert st.label == "sent (signature broken)"
    assert st.waiting_on == "@lead, @member"
    out = world.run("memo", "agree", memo_id, user="bench")
    assert out.exit_code != 0 and "signed again first" in out.output
    assert any(f.level == "problem" and memo_id in f.where for f in lr.check_loop(world.loop()))


def test_a_status_line_is_never_trusted(world):
    signed_design(world)
    memo_id = new_memo(world)
    _change_status_only(world, memo_id)
    assert state(world, memo_id).state == lm.DRAFT
    out = world.run("memo", "send", memo_id, user="member")
    assert out.exit_code != 0 and "draft" in out.output


def test_a_hand_written_stamp_does_not_sign(world):
    signed_design(world)
    memo_id = new_memo(world)
    path = memo_file(world, memo_id)
    text = path.read_text()
    for key, value in (("approved_by", "'@member'"), ("approved", "2026-12-25"),
                       ("approved_hash", "0" * 64)):
        text = text.replace(f"{key}: ''", f"{key}: {value}")
    path.write_text(text)
    st = state(world, memo_id)
    assert st.state == lm.DRAFT and not st.signed.valid
    assert world.run("memo", "send", memo_id, user="member").exit_code != 0


def test_signing_again_after_it_went_out_sets_it_back_to_approved(world):
    signed_design(world)
    memo_id = memo_to(world, "agreed")
    _change_field(world, memo_id)
    out = world.ok("approve", LOOP, "--memo", memo_id, user="lead")
    assert "sent and agreed again" in out.output
    st = state(world, memo_id)
    assert st.state == lm.APPROVED and st.signed.valid
    assert memo(world, memo_id).history[-1]["after"] == "agreed"
    assert world.run("memo", "start", memo_id, user="bench").exit_code != 0


# ---- send, agree, challenge, start, decline ----------------------------------------------

def test_the_whole_life_of_a_memo(world):
    signed_design(world)
    memo_id = memo_to(world, "in progress")
    assert [h["to"] for h in memo(world, memo_id).history] == \
        ["approved", "sent", "agreed", "in progress"]
    assert [h["by"] for h in memo(world, memo_id).history] == \
        ["@member", "@member", "@bench", "@bench"]
    assert all(h["at_terminal"] is True and lr.is_date(h["date"])
               for h in memo(world, memo_id).history)
    st = state(world, memo_id)
    assert st.state == lm.IN_PROGRESS and st.waiting_on == "@bench"
    assert lm.history_problems(memo(world, memo_id)) == []
    assert not [f for f in lr.check_loop(world.loop()) if f.level == "problem"]


def test_a_line_records_when_no_person_was_at_a_terminal(world):
    signed_design(world)
    memo_id = memo_to(world, "approved")
    world.terminal(False)
    world.ok("memo", "send", memo_id, user="member")
    assert memo(world, memo_id).history[-1]["at_terminal"] is False
    assert "(not at a terminal)" in world.ok("memo", "show", memo_id).output


@pytest.mark.parametrize("reach, act, who, said", [
    (None, "send", "member", "draft"),
    ("approved", "send", "bench", "designated member or the lead"),
    ("approved", "agree", "bench", "only when it is sent"),
    ("sent", "agree", "member", "agreed by the person it is for"),
    ("sent", "start", "bench", "only when it is agreed"),
    ("agreed", "start", "lead", "started by the person it is for"),
    ("agreed", "send", "member", "only when it is approved"),
    ("in progress", "agree", "bench", "only when it is sent"),
])
def test_out_of_order_and_wrong_person(world, reach, act, who, said):
    signed_design(world)
    memo_id = memo_to(world, reach) if reach else new_memo(world)
    before = memo(world, memo_id).history
    out = world.run("memo", act, memo_id, user=who)
    assert out.exit_code != 0 and said in out.output, out.output
    assert memo(world, memo_id).history == before


def test_a_challenge_to_the_protocol_and_its_answer(world):
    signed_design(world)
    memo_id = memo_to(world, "sent")
    out = world.run("memo", "propose", memo_id, "--change", "read at 48 h", "--reason",
                    "cells overgrow by 72 h", user="member")
    assert out.exit_code != 0
    world.ok("memo", "propose", memo_id, "--change", "read at 48 h", "--reason",
             "cells overgrow by 72 h", user="bench")
    st = state(world, memo_id)
    assert st.state == lm.PROPOSED and st.waiting_on == "@lead, @member"
    assert lm.proposals(memo(world, memo_id))[0]["reason"] == "cells overgrow by 72 h"
    assert world.run("memo", "start", memo_id, user="bench").exit_code != 0
    # The answer: a designated member changes the memo and signs it again.
    _change_protocol(world, memo_id)
    out = world.ok("approve", LOOP, "--memo", memo_id, user="member")
    assert "read at 48 h" in out.output
    assert state(world, memo_id).state == lm.APPROVED
    world.ok("memo", "send", memo_id, user="member")
    world.ok("memo", "agree", memo_id, user="bench")
    assert lm.history_problems(memo(world, memo_id)) == []


def test_declining(world):
    signed_design(world)
    memo_id = memo_to(world, "sent")
    assert world.run("memo", "decline", memo_id, user="bench").exit_code != 0   # no reason
    world.ok("memo", "decline", memo_id, "--reason", "reader is out of service", user="bench")
    st = state(world, memo_id)
    assert st.state == lm.DECLINED and st.final and st.waiting_on == ""
    for act, who in (("agree", "bench"), ("start", "bench"), ("send", "member")):
        assert world.run("memo", act, memo_id, user=who).exit_code != 0
    out = world.run("approve", LOOP, "--memo", memo_id, user="member")
    assert out.exit_code != 0 and "new memo" in out.output
    out = world.run("memo", "decline", memo_id, "--reason", "again", user="member")
    assert out.exit_code != 0 and "no longer open" in out.output


def test_a_stranger_may_not_decline(world):
    signed_design(world)
    world.project(members="['@lead', '@member', '@bench', '@other']")
    memo_id = memo_to(world, "sent")
    out = world.run("memo", "decline", memo_id, "--reason", "no", user="other")
    assert out.exit_code != 0


def test_a_repeat_is_a_new_memo_that_starts_from_the_old(world):
    signed_design(world)
    first = memo_to(world, "sent")
    world.ok("memo", "decline", first, "--reason", "plate dropped", user="bench")
    out = world.ok("memo", "new", LOOP, "--repeat-of", first, "--due", "2027-02-01")
    assert "C01-T2" in out.output
    again = memo(world, "C01-T2")
    assert again.meta["repeat_of"] == first and again.assay == "plate_viability"
    assert again.assignee == "@bench"
    assert again.file("samples").read_text() == memo(world, first).file("samples").read_text()
    assert "Why: SYNTHETIC" in again.record.body
    assert state(world, "C01-T2").state == lm.DRAFT
    assert lm.memo_problems(again) == []


def test_a_history_no_command_would_write_is_a_problem(world):
    signed_design(world)
    memo_id = memo_to(world, "approved")
    path = memo_file(world, memo_id)
    from murmurent.core import loop_ops
    loop_ops.add_history(path, {"by": "@bench", "to": "in progress", "date": "2026-12-25",
                                "at_terminal": True})
    loop_ops.add_history(path, {"by": "@bench", "to": "finished"})
    problems = lm.history_problems(memo(world, memo_id))
    assert any("from approved to in progress" in p for p in problems)
    assert any("'finished'" in p for p in problems)


# ---- reading memos --------------------------------------------------------------------------

def test_find_a_memo_without_naming_the_loop(world):
    signed_design(world)
    memo_id = new_memo(world)
    assert lm.find_memo(world.repo, memo_id).loop.name == LOOP
    with pytest.raises(lr.LoopError, match="no loop here"):
        lm.find_memo(world.repo, "C01-T9")
    with pytest.raises(lr.LoopError, match="not a memo identifier"):
        lm.find_memo(world.repo, "T1")


def test_list_show_and_status(world):
    signed_design(world)
    first = memo_to(world, "sent")
    second = new_memo(world, stage="make", assay=None)
    rows = json.loads(world.ok("memo", "list", LOOP, "--json").output)
    assert [(r["memo"], r["state"]) for r in rows] == [(second, "draft"), (first, "sent")]
    assert rows[1]["waiting_on"] == "@bench"
    shown = world.ok("memo", "show", first).output
    assert "sent" in shown and "@member -> approved" in shown and "memo,sample_id,role" in shown
    status = world.ok("status", LOOP).output
    assert "MAKE" in status and f"memo {first}:  sent" in status
    state_json = json.loads(world.ok("status", LOOP, "--json").output)
    one = state_json[0] if isinstance(state_json, list) else state_json
    assert {m["memo"] for m in one["memos"]} == {first, second}


def test_check_reports_a_stray_file_and_an_unreadable_memo(world):
    signed_design(world)
    new_memo(world)
    memos = world.loop_dir / "cycle_01" / "memos"
    (memos / "notes.md").write_text("stray\n")
    (memos / "C02-T1.md").write_text("---\nmemo: C02-T1\n---\n")
    (memos / "C01-T7.md").write_text("no front matter\n")
    found = [f.message for f in lr.check_loop(world.loop()) if f.level == "problem"]
    assert any("not a memo identifier" in m for m in found)
    assert any("belongs to cycle 2" in m for m in found)
    assert world.run("check", LOOP).exit_code == 1


# ---- work that leaves the project ----------------------------------------------------------

def outside_memo(w, *args, stage="test", to="core", assign="imaging_core", **kwargs):
    return new_memo(w, "--to", to, *args, assign=assign, stage=stage, **kwargs)


def test_work_leaving_the_project_needs_an_agreement_and_the_lead(world):
    signed_design(world)
    memo_id = outside_memo(world)
    out = world.run("approve", LOOP, "--memo", memo_id, user="lead")
    assert out.exit_code != 0 and "`agreement` line" in out.output
    world.edit(memo_file(world, memo_id), "approved_by:",
               'agreement: "SYNTHETIC service agreement SA-001"\napproved_by:')
    out = world.run("approve", LOOP, "--memo", memo_id, user="member")
    assert out.exit_code != 0 and "lead" in out.output
    out = world.ok("approve", LOOP, "--memo", memo_id, user="lead")
    assert "murmurent has not read it" in out.output
    world.ok("memo", "send", memo_id, user="member")
    # A designated member records what the outside party said, and says so.
    world.ok("memo", "agree", memo_id, user="member")
    assert memo(world, memo_id).history[-1]["on_behalf_of"] == "imaging_core"
    # Changing the agreement line breaks the lead's signature.
    world.edit(memo_file(world, memo_id), "SA-001", "SA-002")
    assert not state(world, memo_id).signed.valid


def test_a_make_memo_leaving_the_project_needs_counsel(world):
    signed_design(world)
    memo_id = outside_memo(world, "--agreement", "SYNTHETIC transfer agreement MTA-7",
                           stage="make", assay=None, to="remote_lab", assign="remote_lab_b")
    out = world.run("approve", LOOP, "--memo", memo_id, user="lead")
    assert out.exit_code != 0 and "`counsel` line" in out.output
    world.ok("memo", "counsel", memo_id, "--verdict", "Clear: SYNTHETIC, nothing encumbered")
    block = lm.counsel_of(memo(world, memo_id))
    assert block["verdict"].startswith("Clear") and len(block["samples_sha256"]) == 64
    assert block["recorded_by"] == "@lead" and block["at_terminal"] is True
    world.ok("approve", LOOP, "--memo", memo_id, user="lead")
    # A change to the sample list calls for a new verdict, whoever signs.
    _change_samples(world, memo_id)
    out = world.run("approve", LOOP, "--memo", memo_id, user="lead")
    assert out.exit_code != 0 and "changed since the lawyer's verdict" in out.output


def test_a_conflict_verdict_keeps_the_work_in(world):
    signed_design(world)
    memo_id = outside_memo(world, "--agreement", "SYNTHETIC MTA-7", stage="make", assay=None,
                           to="lab", assign="lab_b")
    world.ok("memo", "counsel", memo_id, "--verdict", "Conflict: SYNTHETIC claim covers it")
    out = world.run("approve", LOOP, "--memo", memo_id, user="lead")
    assert out.exit_code != 0 and "does not leave the project" in out.output


def test_a_standard_test_memo_to_a_core_needs_no_counsel(world):
    signed_design(world)
    memo_id = outside_memo(world, "--agreement", "none needed, said @lead")
    assert not lm.needs_counsel(memo(world, memo_id))
    world.ok("approve", LOOP, "--memo", memo_id, user="lead")


@pytest.mark.parametrize("record, said", [
    ({}, "no ethics approval number"),
    ({"reb_number": "SYNTHETIC-123"}, "gives no date"),
    ({"reb_number": "SYNTHETIC-123", "reb_expires": "2020-01-01"}, "expired on 2020-01-01"),
])
def test_a_protected_project_needs_a_current_ethics_approval(world, record, said):
    signed_design(world)
    world.project(sensitivity="protected", **record)
    memo_id = outside_memo(world, "--agreement", "SYNTHETIC DSA-9 with imaging_core")
    world.ok("memo", "counsel", memo_id, "--verdict", "Clear: SYNTHETIC")
    out = world.run("approve", LOOP, "--memo", memo_id, user="lead")
    assert out.exit_code != 0 and said in out.output


def test_a_protected_project_names_the_recipient_in_the_agreement(world):
    signed_design(world)
    world.project(sensitivity="protected", reb_number="SYNTHETIC-123", reb_expires="2099-01-01")
    memo_id = outside_memo(world, "--agreement", "SYNTHETIC DSA-9")
    world.ok("memo", "counsel", memo_id, "--verdict", "Clear: SYNTHETIC")
    out = world.run("approve", LOOP, "--memo", memo_id, user="lead")
    assert out.exit_code != 0 and "must name the recipient" in out.output
    world.edit(memo_file(world, memo_id), "SYNTHETIC DSA-9", "SYNTHETIC DSA-9 with imaging_core")
    world.ok("approve", LOOP, "--memo", memo_id, user="lead")
    world.ok("memo", "send", memo_id, user="lead")


def test_a_protected_project_keeps_its_sample_list_under_the_data_root(world):
    signed_design(world)
    world.project(sensitivity="protected", reb_number="SYNTHETIC-123", reb_expires="2099-01-01")
    memo_id = new_memo(world)
    m = memo(world, memo_id)
    assert m.meta["samples"].startswith("data:modifiable/project_a/")
    assert m.file("samples").is_file() and world.data in m.file("samples").parents
    assert not list((world.loop_dir / "cycle_01" / "memos").glob("*.csv"))
    assert lm.memo_problems(m) == []
    world.ok("approve", LOOP, "--memo", memo_id, user="member")
    # The signature covers the list where it is: a change there breaks it.
    _change_samples(world, memo_id)
    assert not state(world, memo_id).signed.valid
    # With no data root on this computer the list reads as absent, never as a home folder.
    world.monkeypatch.delenv("MURMURENT_DATA_ROOT")
    absent = memo(world, memo_id).file("samples")
    assert not absent.exists() and world.data not in absent.parents
    world.monkeypatch.setenv("MURMURENT_DATA_ROOT", str(world.data))
    # A list in the repository is a problem for a protected project.
    world.edit(memo_file(world, memo_id), m.meta["samples"], "C01-T1_samples.csv")
    assert any("never in the repository" in p for p in lm.memo_problems(memo(world, memo_id)))


def test_a_typed_reason_with_an_identifier_shape_is_not_recorded(world):
    signed_design(world)
    memo_id = memo_to(world, "sent")
    out = world.run("memo", "decline", memo_id, "--reason", "sample of MRN-123456 was lost",
                    user="bench")
    assert out.exit_code != 0 and "medical record number" in out.output
    assert "123456" not in out.output
    assert state(world, memo_id).state == lm.SENT
    out = world.run("memo", "propose", memo_id, "--change", "use card 1234 567 890",
                    "--reason", "none", user="bench")
    assert out.exit_code != 0 and "health card number" in out.output
    assert "1234 567 890" not in out.output


def test_send_looks_again_at_what_leaving_needs(world):
    """An approval that expired between signing and sending stops the send."""
    signed_design(world)
    world.project(sensitivity="protected", reb_number="SYNTHETIC-123", reb_expires="2099-01-01")
    memo_id = outside_memo(world, "--agreement", "SYNTHETIC DSA-9 with imaging_core")
    world.ok("memo", "counsel", memo_id, "--verdict", "Clear: SYNTHETIC")
    world.ok("approve", LOOP, "--memo", memo_id, user="lead")
    world.project(sensitivity="protected", reb_number="SYNTHETIC-123", reb_expires="2020-01-01")
    out = world.run("memo", "send", memo_id, user="lead")
    assert out.exit_code != 0 and "may not leave the project yet" in out.output
    assert state(world, memo_id).state == lm.APPROVED


def test_a_core_memo_shows_its_booking(world, monkeypatch):
    from types import SimpleNamespace

    from murmurent.core import loop_status, service_requests
    signed_design(world)
    memo_id = outside_memo(world, "--agreement", "none needed, said @lead",
                           "--request-id", "REQ-0007")
    seen = {}

    def fake(core, request_id, env=None):
        seen.update(core=core, request_id=request_id)
        return SimpleNamespace(state="scheduled")

    monkeypatch.setattr(service_requests, "get_request", fake)
    assert loop_status.core_booking(memo(world, memo_id)) == "booking REQ-0007: scheduled"
    assert seen == {"core": "imaging_core", "request_id": "REQ-0007"}
    assert "booking REQ-0007: scheduled" in world.ok("status", LOOP).output
    monkeypatch.setattr(service_requests, "get_request", lambda *a, **k: None)
    assert "not found" in loop_status.core_booking(memo(world, memo_id))


# ---- stock ----------------------------------------------------------------------------------

def test_send_compares_reagents_with_the_stock(world, monkeypatch):
    from murmurent.core import inventory
    signed_design(world)
    memo_id = new_memo(world, "--reagent", "SYNTHETIC dye", "--reagent", "SYNTHETIC medium")
    world.ok("approve", LOOP, "--memo", memo_id, user="member")
    monkeypatch.setattr(inventory, "iter_items", lambda env=None: ["an item"])
    monkeypatch.setattr(inventory, "provision",
                        lambda reagents, items: {"ok": ["SYNTHETIC medium"],
                                                 "gaps": ["SYNTHETIC dye"], "expiring": []})
    out = world.ok("memo", "send", memo_id, user="member")
    assert "not in stock: SYNTHETIC dye" in out.output
    assert memo(world, memo_id).history[-1]["stock"]["gaps"] == ["SYNTHETIC dye"]


def test_send_without_reagents_or_inventory_still_sends(world, monkeypatch):
    from murmurent.core import inventory
    signed_design(world)
    memo_id = memo_to(world, "approved")
    out = world.ok("memo", "send", memo_id, user="member")
    assert "Stock: not compared (the memo lists no reagent)" in out.output
    second = new_memo(world, "--reagent", "SYNTHETIC dye")
    world.ok("approve", LOOP, "--memo", second, user="member")

    def broken(env=None):
        raise OSError("no records")

    monkeypatch.setattr(inventory, "iter_items", broken)
    out = world.ok("memo", "send", second, user="member")
    assert "could not be read" in out.output
    assert state(world, second).state == lm.SENT


# ---- Slack ---------------------------------------------------------------------------------

def test_the_slack_line_carries_nothing_but_the_memo_the_state_and_who():
    assert lm.slack_line("C01-T1", "sent", "member") == "C01-T1: sent (@member)"


def test_each_change_posts_one_line_to_the_projects_channel(world):
    world.project(slack_channel_id="C0SYNTHETIC1")
    signed_design(world)
    memo_id = memo_to(world, "in progress")
    assert world.posted == [("C0SYNTHETIC1", f"{memo_id}: approved (@member)"),
                            ("C0SYNTHETIC1", f"{memo_id}: sent (@member)"),
                            ("C0SYNTHETIC1", f"{memo_id}: agreed (@bench)"),
                            ("C0SYNTHETIC1", f"{memo_id}: in progress (@bench)")]
    for _channel, text in world.posted:
        assert "SYNTHETIC" not in text and LOOP not in text


def test_a_restricted_project_never_falls_back_to_the_labs_channel(world, monkeypatch):
    from murmurent.core import slack_routing
    signed_design(world)
    world.project(sensitivity="restricted")
    monkeypatch.setattr(slack_routing, "_lab_channel", lambda lab, env=None: "C0SYNTHETICLAB")
    memo_id = new_memo(world)
    out = world.ok("approve", LOOP, "--memo", memo_id, user="member")
    assert "Slack: not posted" in out.output and "own channel or nowhere" in out.output
    assert world.posted == []
    # A standard project does fall back to the lab's channel, as murmurent does everywhere.
    world.project(sensitivity="standard")
    world.ok("memo", "send", memo_id, user="member")
    assert world.posted == [("C0SYNTHETICLAB", f"{memo_id}: sent (@member)")]


def test_the_switch_turns_the_lines_off(world):
    world.project(slack_channel_id="C0SYNTHETIC1")
    signed_design(world)
    world.monkeypatch.setenv("MURMURENT_LOOP_SLACK", "off")
    memo_id = new_memo(world)
    out = world.ok("approve", LOOP, "--memo", memo_id, user="member")
    assert "Slack: not posted (MURMURENT_LOOP_SLACK is off)" in out.output
    assert world.posted == []


def test_a_slack_failure_never_stops_the_work(world, monkeypatch):
    world.project(slack_channel_id="C0SYNTHETIC1")
    signed_design(world)

    def boom(channel_id, text, token=None):
        raise RuntimeError("SYNTHETIC outage")

    monkeypatch.setattr(lm, "SLACK_POSTER", boom)
    memo_id = new_memo(world)
    out = world.ok("approve", LOOP, "--memo", memo_id, user="member")
    assert "not posted" in out.output
    assert state(world, memo_id).state == lm.APPROVED


# ---- what the inspector and the security guard found -----------------------------------------

def test_a_memo_that_went_out_and_is_still_signed_is_not_signed_again(world):
    """Signing a sent memo again would set it back to approved, to be sent and
    agreed a second time. While its signature holds there is nothing to sign."""
    signed_design(world)
    for reach in ("sent", "agreed", "in progress"):
        memo_id = memo_to(world, reach)
        before = memo_file(world, memo_id).read_text(encoding="utf-8")
        out = world.run("approve", LOOP, "--memo", memo_id, user="member")
        assert out.exit_code != 0 and "nothing to sign again" in out.output, reach
        assert memo_file(world, memo_id).read_text(encoding="utf-8") == before
        assert state(world, memo_id).state == reach


def test_someone_who_left_the_project_signs_no_memo(world):
    signed_design(world)
    memo_id = new_memo(world)
    world.project(members="['@lead', '@bench']")
    out = world.run("approve", LOOP, "--memo", memo_id, user="member")
    assert out.exit_code != 0 and "no longer a member of project 'project_a'" in out.output
    assert not state(world, memo_id).signed.valid
    world.project()
    world.ok("approve", LOOP, "--memo", memo_id, user="member")


@pytest.mark.parametrize("path, said", [
    ("/etc/hostname", "by its path from the top"),
    ("../outside/SYNTHETIC_protocol.md", "by its path from the top"),
    ("protocols/../../outside.md", "by its path from the top"),
    ("~/SYNTHETIC_protocol.md", "by its path from the top"),
])
def test_a_protocol_is_a_file_inside_the_repository(world, path, said):
    signed_design(world)
    out = world.run("memo", "new", LOOP, "--stage", "test", "--assay", "plate_viability",
                    "--assign", "@bench", "--due", "2027-01-15", "--protocol", path)
    assert out.exit_code != 0 and said in out.output
    assert not list((world.loop_dir / "cycle_01" / "memos").glob("*.md"))
    # Typed into a memo afterwards, it is a problem and the memo is not signed.
    memo_id = new_memo(world)
    world.edit(memo_file(world, memo_id), f'protocol: "{PROTOCOL}"', f'protocol: "{path}"')
    assert any(said in p for p in lm.memo_problems(memo(world, memo_id)))
    assert world.run("approve", LOOP, "--memo", memo_id, user="member").exit_code != 0


def test_a_protocol_that_is_a_link_out_of_the_repository_is_refused(world):
    signed_design(world)
    outside = world.tmp / "SYNTHETIC_elsewhere.md"
    outside.write_text("SYNTHETIC\n", encoding="utf-8")
    (world.repo / "protocols").mkdir(exist_ok=True)
    (world.repo / "protocols" / "SYNTHETIC_linked.md").symlink_to(outside)
    out = world.run("memo", "new", LOOP, "--stage", "test", "--assay", "plate_viability",
                    "--assign", "@bench", "--due", "2027-01-15", "--protocol", "protocols/SYNTHETIC_linked.md")
    assert out.exit_code != 0 and "through a link" in out.output


@pytest.mark.parametrize("option", ["--title", "--agreement", "--request-id", "--reagent"])
def test_a_typed_line_of_a_new_memo_with_an_identifier_shape_is_not_recorded(world, option):
    signed_design(world)
    out = world.run("memo", "new", LOOP, "--stage", "test", "--assay", "plate_viability",
                    "--assign", "@bench", "--due", "2027-01-15", option, "SYNTHETIC for card 9999-888-777")
    assert out.exit_code != 0 and "not recorded" in out.output and "888" not in out.output
    assert not list((world.loop_dir / "cycle_01" / "memos").glob("*"))


def test_a_counsel_verdict_with_an_identifier_shape_is_not_recorded(world):
    signed_design(world)
    memo_id = outside_memo(world, "--agreement", "SYNTHETIC transfer agreement MTA-7",
                           stage="make", assay=None, to="remote_lab", assign="remote_lab_b")
    out = world.run("memo", "counsel", memo_id, "--verdict",
                    "Clear: SYNTHETIC, see file MRN-99887766")
    assert out.exit_code != 0 and "not recorded" in out.output and "99887766" not in out.output
    assert not lm.counsel_of(memo(world, memo_id))


def test_a_protected_sample_list_is_not_written_on_a_laptop(world):
    """`memo new` writes a protected project's sample list under the data
    root, so it asks where it is running before it writes."""
    signed_design(world)
    world.project(sensitivity="protected", reb_number="SYNTHETIC-123", reb_expires="2099-01-01")
    world.monkeypatch.setenv("MURMURENT_MACHINE_ROLE", "laptop")
    before = sorted(p for p in world.data.rglob("*") if p.is_file())
    out = world.run("memo", "new", LOOP, "--stage", "test", "--assay", "plate_viability",
                    "--assign", "@bench", "--due", "2027-01-15")
    assert out.exit_code != 0 and "must stay on a server" in out.output
    assert sorted(p for p in world.data.rglob("*") if p.is_file()) == before
    assert not list((world.loop_dir / "cycle_01" / "memos").glob("*"))


# ---- the inspector's second round --------------------------------------------------------------

@pytest.mark.parametrize("change", [
    {"lead": "'@member'"}, {"lead": "'@member'", "members": "['@member', '@bench']"}])
def test_outside_work_a_lead_signed_stays_signed_under_another_lead(world, change):
    """The lead signed the memo that leaves the project while they were the
    lead. Someone who has left sends nothing; the memo stays approved."""
    signed_design(world)
    memo_id = outside_memo(world, "--agreement", "SYNTHETIC agreement 12", assign="SYNTHETIC core")
    world.ok("memo", "counsel", memo_id, "--verdict", "Clear: SYNTHETIC", user="lead")
    world.ok("approve", LOOP, "--memo", memo_id, user="lead")
    world.project(**change)
    assert state(world, memo_id).state == lm.APPROVED and state(world, memo_id).signed.valid
    out = world.run("approve", LOOP, "--memo", memo_id, user="lead")
    assert out.exit_code != 0
    if "members" in change:
        out = world.run("memo", "send", memo_id, user="lead")
        assert out.exit_code != 0 and state(world, memo_id).state == lm.APPROVED
    world.ok("memo", "send", memo_id, user="member")


@pytest.mark.parametrize("name", ["SYNTHETIC MRN-0000SYN here.csv", "p_9999_888_777.csv"])
def test_the_name_of_a_predictions_file_is_scanned(world, name):
    signed_design(world)
    out = world.run("memo", "new", LOOP, "--stage", "test", "--assay", "plate_viability",
                    "--assign", "@bench", "--due", "2027-01-15", "--predictions", name,
                    user="member")
    assert out.exit_code != 0 and "the name of the predictions file holds" in out.output
    assert not list((world.loop_dir / "cycle_01" / "memos").glob("*.md"))
