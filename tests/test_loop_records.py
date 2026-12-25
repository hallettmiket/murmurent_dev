"""A loop's first records: the loop record, the design, the audit, and the
signatures on them. Everything runs in a temporary project with a temporary
data root; the terminal check is stubbed (no person has run these at a real
terminal from this test)."""

from __future__ import annotations

import json

import pytest

from murmurent.core import loop_ops, loop_records as lr

from .loop_fixtures import LOOP, audit, fill_design, new_loop, signed_design, world  # noqa: F401


# ---- loop new --------------------------------------------------------------------------------

def test_new_makes_the_loop_record_cycle_one_and_its_experiment_folder(world):
    new_loop(world)
    assert (world.loop_dir / "loop.md").is_file()
    assert (world.loop_dir / "cycle_01" / "analysis.md").is_file()
    exp = world.repo / "exp" / f"1_{LOOP}_c01"
    assert (exp / "notebook.md").is_file()
    assert "output_tier: append_only" in (exp / "notebook.md").read_text(encoding="utf-8")
    assert (world.data / "append_only" / "project_a" / exp.name).is_dir()
    assert (world.data / "immutable" / "project_a" / exp.name).is_dir()
    loop = world.loop()
    assert loop.project.name == "project_a" and loop.designated == ["@lead", "@member"]
    assert loop.experiment_dir(1) == exp


def test_a_cycle_is_pinned_to_append_only_whatever_the_repository_says(world):
    (world.repo / ".murmurent.yaml").write_text("lab: synthetic\noutput_tier: modifiable\n",
                                                encoding="utf-8")
    new_loop(world)
    assert "output_tier: append_only" in (
        world.repo / "exp" / f"1_{LOOP}_c01" / "notebook.md").read_text(encoding="utf-8")
    assert not (world.data / "modifiable").exists()


def test_new_refuses_model_driven_and_points_at_the_plan(world):
    out = world.run("new", LOOP, "--involvement", "model_driven")
    assert out.exit_code != 0
    assert "not built" in out.output and "docs/lab_loop_plan.md" in out.output
    assert not world.loop_dir.exists()


@pytest.mark.parametrize("change, said", [
    ({"sensitivity": None}, "does not say how sensitive"),
    ({"sensitivity": "secret"}, "says 'secret'"),
    ({"lead": "''"}, "names no lead"),
])
def test_new_refuses_a_project_record_it_cannot_rely_on(world, change, said):
    world.project(**change)
    out = world.run("new", LOOP)
    assert out.exit_code != 0 and said in out.output
    assert not world.loop_dir.exists()


def test_a_legacy_clinical_record_reads_as_protected(world):
    world.project(sensitivity="clinical")
    assert lr.read_project("project_a").sensitivity == "protected"


def test_new_refuses_without_a_data_root(world):
    world.monkeypatch.delenv("MURMURENT_DATA_ROOT")
    out = world.run("new", LOOP)
    assert out.exit_code != 0 and "data root is not set" in out.output
    assert "home directory" in out.output and not world.loop_dir.exists()
    world.monkeypatch.setenv("MURMURENT_DATA_ROOT", str(world.tmp / "nowhere"))
    assert "is not a folder" in world.run("new", LOOP).output


def test_new_refuses_a_project_that_is_not_there_a_stranger_and_a_second_time(world):
    assert "no record of a project" in world.run("new", LOOP, "--project", "ghost").output
    assert "not a member" in world.run("new", LOOP, "--designated", "@stranger").output
    new_loop(world)
    again = world.run("new", LOOP)
    assert again.exit_code != 0 and "already exists" in again.output
    assert world.run("new", "Bad-Name").exit_code != 0


# ---- the lead signs the loop record ----------------------------------------------------------

def test_only_the_lead_signs_the_loop_record(world):
    new_loop(world)
    out = world.run("approve", LOOP, user="member")
    assert out.exit_code != 0 and "signed by the project's lead, @lead" in out.output
    world.ok("approve", LOOP, user="lead")
    loop = world.loop()
    assert lr.loop_sign(loop).valid and lr.loop_sign(loop).by == "@lead"
    assert loop.meta["history"][-1]["to"] == "signed"
    assert loop.meta["history"][-1]["at_terminal"] is True


def test_signing_refuses_when_nobody_is_at_the_terminal(world):
    new_loop(world)
    world.terminal(False)
    out = world.run("approve", LOOP, user="lead")
    assert out.exit_code != 0 and "run it in a terminal" in out.output
    assert not lr.loop_sign(world.loop()).valid


def test_answering_no_signs_nothing(world):
    new_loop(world)
    out = world.run("approve", LOOP, user="lead", answer="n\n")
    assert out.exit_code != 0 and not lr.loop_sign(world.loop()).valid


def test_an_unfinished_loop_record_is_not_signed(world):
    world.ok("new", LOOP)
    out = world.run("approve", LOOP, user="lead")
    assert out.exit_code != 0
    for said in ("`question` is empty", "`budget` is empty", "lists no sample"):
        assert said in out.output


def test_signing_keeps_the_persons_own_lines_and_comments(world):
    new_loop(world)
    before = (world.loop_dir / "loop.md").read_text(encoding="utf-8")
    world.ok("approve", LOOP, user="lead")
    after = (world.loop_dir / "loop.md").read_text(encoding="utf-8")
    assert "# hypothesis, or selection" in after
    assert before.split("approved_by")[0] == after.split("approved_by")[0]


@pytest.mark.parametrize("old, new", [
    ("max_cycles: 3", "max_cycles: 9"),
    ("designated_members: ['@lead', '@member']", "designated_members: ['@lead', '@bench']"),
    ("viability at 10 uM?", "viability at 1 uM?"),
    ("self_accept: false", "self_accept: true"),
    ("budget: 4000 CAD", "budget: 40000 CAD"),
])
def test_a_change_to_what_the_lead_signed_undoes_the_signature(world, old, new):
    new_loop(world)
    world.ok("approve", LOOP, user="lead")
    world.edit(world.loop_dir / "loop.md", old, new)
    sign = lr.loop_sign(world.loop())
    assert not sign.valid and "changed since @lead signed it" in sign.why


def test_a_change_to_the_reference_set_undoes_the_signature(world):
    new_loop(world)
    world.ok("approve", LOOP, user="lead")
    with (world.loop_dir / "reference_set.csv").open("a", encoding="utf-8") as fh:
        fh.write("SYNTHETIC_ref_02,another\n")
    assert not lr.loop_sign(world.loop()).valid


def test_saving_the_file_again_does_not_undo_the_signature(world):
    new_loop(world)
    world.ok("approve", LOOP, user="lead")
    path = world.loop_dir / "loop.md"
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace("max_cycles: 3", "max_cycles:    3   # as agreed")
                    .replace("\n", "\r\n"), encoding="utf-8")
    assert lr.loop_sign(world.loop()).valid


def test_the_status_word_is_never_read(world):
    new_loop(world)
    world.edit(world.loop_dir / "loop.md", "loop: ", "status: approved\nloop: ")
    assert not lr.loop_sign(world.loop()).valid
    assert "not signed" in world.ok("status", LOOP).output


def test_a_stamp_by_someone_who_is_not_the_lead_is_not_a_signature(world):
    new_loop(world)
    loop = world.loop()
    loop_ops.stamp(loop.record.path, "@member", lr.loop_fingerprint(loop))
    sign = lr.loop_sign(world.loop())
    assert not sign.valid and "who is not the project's lead" in sign.why


# ---- the design ------------------------------------------------------------------------------

def _ready_for_design(world):
    new_loop(world)
    world.ok("approve", LOOP, user="lead")
    out = world.ok("design", LOOP)
    assert "adversary" in out.output and "murmurent starts no agent" in out.output


def test_design_makes_the_twelve_sections_less_the_two_that_do_not_apply(world):
    _ready_for_design(world)
    text = (world.loop_dir / "cycle_01" / "design.md").read_text(encoding="utf-8")
    assert text.count("\n## ") == 10                    # no "Changes", no "Confirmation"
    assert "unit of analysis" in text
    again = world.run("design", LOOP)
    assert again.exit_code != 0 and "already exists" in again.output


def test_a_selection_loop_must_say_how_it_confirms(world):
    world.ok("new", LOOP, "--kind", "selection")
    loop = world.loop()
    titles = [t for _k, t in lr.required_sections(loop, 1)]
    assert "Confirmation" in titles and "Changes since the last cycle" not in titles
    assert "Changes since the last cycle" in [t for _k, t in lr.required_sections(loop, 2)]


def test_a_shared_loop_needs_a_baseline_arm_and_its_training_data(world):
    world.ok("new", LOOP, "--involvement", "shared")
    titles = [t for _k, t in lr.required_sections(world.loop(), 1)]
    assert titles[-2:] == ["Baseline arm", "Training data"]


def test_an_empty_section_is_reported_and_none_because_is_content(world):
    _ready_for_design(world)
    path = fill_design(world)
    loop = world.loop()
    assert lr.design_problems(loop, 1, lr.design_of(loop, 1)) == []
    world.edit(path, "The quality criteria, stated before the run. -->\n\n"
                     "SYNTHETIC content for this section.\n",
               "The quality criteria, stated before the run. -->\n\n<!-- nothing yet -->\n")
    problems = lr.design_problems(loop, 1, lr.design_of(loop, 1))
    assert problems == ['the section "Blinding" is empty ("None, because ..." is content; '
                        'an empty section is not)']
    world.edit(path, "<!-- nothing yet -->\n", "None, because the readout is a plate reader.\n")
    assert lr.design_problems(loop, 1, lr.design_of(loop, 1)) == []


def test_a_design_names_formats_that_can_be_read(world):
    _ready_for_design(world)
    fill_design(world, assays="[plate_viability, no_such_assay]")
    loop = world.loop()
    assert any("no assay format called 'no_such_assay'" in p
               for p in lr.design_problems(loop, 1, lr.design_of(loop, 1)))


def test_a_design_is_not_signed_without_an_audit(world):
    _ready_for_design(world)
    fill_design(world)
    out = world.run("approve", LOOP, "--design", user="member")
    assert out.exit_code != 0 and "has not been audited" in out.output


def test_a_design_changed_after_its_audit_needs_a_new_one(world):
    _ready_for_design(world)
    path = fill_design(world)
    audit(world)
    world.edit(path, "primary_measurement: viability at 10 uM",
               "primary_measurement: viability at 1 uM")
    out = world.run("approve", LOOP, "--design", user="member")
    assert out.exit_code != 0 and "changed since it was audited" in out.output


def test_a_rejected_design_is_not_signed(world):
    _ready_for_design(world)
    fill_design(world)
    audit(world, "Reject: SYNTHETIC, the well is treated as the unit of analysis")
    out = world.run("approve", LOOP, "--design", user="member")
    assert out.exit_code != 0 and "verdict is Reject" in out.output


def test_questions_are_shown_before_the_signature_is_asked_for(world):
    _ready_for_design(world)
    fill_design(world)
    audit(world, "Questions: SYNTHETIC, how are plates randomised?")
    out = world.ok("approve", LOOP, "--design", user="member")
    assert "The audit left questions" in out.output
    assert "| Questions: SYNTHETIC, how are plates randomised?" in out.output
    assert out.output.index("left questions") < out.output.index("Sign the design?")


def test_the_audit_verdict_must_be_one_of_three_and_the_report_is_kept(world):
    _ready_for_design(world)
    fill_design(world)
    report = world.tmp / "r.html"
    report.write_text("<p>SYNTHETIC</p>", encoding="utf-8")
    bad = world.run("audited", LOOP, "--verdict", "Looks fine", "--report", str(report))
    assert bad.exit_code != 0 and "Pass, Questions, Reject" in bad.output
    world.ok("audited", LOOP, "--verdict", "pass - sound", "--report", str(report))
    world.ok("audited", LOOP, "--verdict", "Pass: sound", "--report", str(report))
    kept = sorted(p.name for p in (world.loop_dir / "cycle_01").glob("audit_*"))
    assert kept == ["audit_1.html", "audit_2.html"]
    block = lr.design_of(world.loop(), 1).meta["audit"]
    assert block["verdict"] == "Pass" and block["report"].endswith("audit_2.html")
    assert block["recorded_by"] == "@lead"


def test_a_changed_audit_report_no_longer_supports_a_signature(world):
    _ready_for_design(world)
    fill_design(world)
    audit(world)
    (world.loop_dir / "cycle_01" / "audit_1.md").write_text("Pass: edited\n", encoding="utf-8")
    out = world.run("approve", LOOP, "--design", user="member")
    assert out.exit_code != 0 and "missing or has changed" in out.output


def test_only_a_designated_member_signs_a_design_and_only_under_a_signed_loop(world):
    _ready_for_design(world)
    fill_design(world)
    audit(world)
    out = world.run("approve", LOOP, "--design", user="bench")
    assert out.exit_code != 0 and "designated member" in out.output
    world.edit(world.loop_dir / "loop.md", "max_cycles: 3", "max_cycles: 4")
    out = world.run("approve", LOOP, "--design", user="member")
    assert out.exit_code != 0 and "loop record is not signed by the lead" in out.output


def test_a_signed_design_and_what_undoes_it(world):
    signed_design(world)
    loop = world.loop()
    assert lr.design_sign(loop, lr.design_of(loop, 1)).valid
    assert lr.check_loop(loop) == []
    # the design's own text
    path = world.loop_dir / "cycle_01" / "design.md"
    world.edit(path, "SYNTHETIC content for this section.", "Changed after signing.")
    assert "changed since @member signed it" in lr.design_sign(loop, lr.design_of(loop, 1)).why
    world.edit(path, "Changed after signing.", "SYNTHETIC content for this section.")
    assert lr.design_sign(loop, lr.design_of(loop, 1)).valid
    # the loop it rests on: the question
    world.edit(world.loop_dir / "loop.md", "at 10 uM?", "at 5 uM?")
    loop = world.loop()
    assert not lr.design_sign(loop, lr.design_of(loop, 1)).valid
    out = world.run("check", LOOP)
    assert out.exit_code == 1
    assert "loop.md: the loop record is changed since @lead signed it" in out.output
    assert "design.md: the design is changed since @member signed it" in out.output


def test_removing_a_signer_from_the_loop_undoes_their_design_signature(world):
    signed_design(world)
    world.edit(world.loop_dir / "loop.md", "['@lead', '@member']", "['@lead']")
    world.ok("approve", LOOP, user="lead")
    loop = world.loop()
    assert not lr.design_sign(loop, lr.design_of(loop, 1)).valid


def test_signing_a_design_again_after_a_return_is_an_amendment_after_data(world):
    signed_design(world)
    returns = world.loop_dir / "cycle_01" / "returns"
    returns.mkdir()
    (returns / "C01-T1_r1.md").write_text("---\nmemo: C01-T1\n---\n", encoding="utf-8")
    path = world.loop_dir / "cycle_01" / "design.md"
    world.edit(path, "SYNTHETIC content for this section.", "Changed after data came back.")
    audit(world, "Pass: SYNTHETIC second audit")
    out = world.run("approve", LOOP, "--design", user="member")
    assert out.exit_code != 0 and "amendment made after data" in out.output
    out = world.ok("approve", LOOP, "--design", "--reason", "SYNTHETIC: dose range widened",
                   user="member")
    assert "recorded as an amendment after data" in out.output
    loop = world.loop()
    design = lr.design_of(loop, 1)
    assert lr.design_sign(loop, design).valid
    assert design.meta["amendments"][0]["reason"] == "SYNTHETIC: dose range widened"
    assert design.meta["amendments"][0]["returns_already_filed"] == 1
    assert design.meta["history"][-1]["to"] == "amended after data"
    assert any("amended after data" in f.message for f in lr.check_loop(loop))
    # the amendment itself is under the signature
    world.edit(path, "dose range widened", "dose range narrowed")
    assert not lr.design_sign(world.loop(), lr.design_of(world.loop(), 1)).valid


# ---- check and status ------------------------------------------------------------------------

def test_check_reports_model_driven_in_a_record(world):
    new_loop(world)
    world.edit(world.loop_dir / "loop.md", "involvement: people_led", "involvement: model_driven")
    out = world.run("check", LOOP)
    assert out.exit_code == 1 and "is not built" in out.output and "lab_loop_plan.md" in out.output


def test_check_reports_a_designated_member_who_left_the_project(world):
    signed_design(world)
    world.project(members="['@lead', '@bench']")
    out = world.run("check", LOOP)
    assert out.exit_code == 1 and "@member is a designated member and not a member" in out.output


def test_check_reports_a_missing_cycle_and_a_cycle_beyond_the_limit(world):
    signed_design(world)
    (world.loop_dir / "cycle_03").mkdir()
    out = world.run("check", LOOP, "--json")
    messages = [f["message"] for f in json.loads(out.output)]
    assert any("numbered from 1 with none missing" in m for m in messages)
    assert any("no experiment folder" in m for m in messages)
    (world.loop_dir / "cycle_02").mkdir()
    (world.loop_dir / "cycle_04").mkdir()
    assert "beyond `max_cycles: 3`" in world.run("check", LOOP).output


def test_check_notes_self_accept(world):
    new_loop(world)
    world.edit(world.loop_dir / "loop.md", "self_accept: false", "self_accept: true")
    assert "note: " in world.run("check", LOOP).output
    assert "may accept their own return" in world.run("check", LOOP).output


def test_status_follows_the_signatures(world):
    new_loop(world)
    out = world.ok("status", LOOP).output
    assert "stage:        DESIGN" in out and "waiting on:   @lead" in out
    world.ok("approve", LOOP, user="lead")
    assert "design:       not written" in world.ok("status", LOOP).output
    world.ok("design", LOOP)
    assert "design:       incomplete" in world.ok("status", LOOP).output
    fill_design(world)
    out = world.ok("status", LOOP).output
    assert "written, not audited" in out and "an audit by the adversary" in out
    audit(world, "Questions: SYNTHETIC")
    assert "audited (Questions), not signed" in world.ok("status", LOOP).output
    world.ok("approve", LOOP, "--design", user="member")
    out = world.ok("status", LOOP).output
    assert "design:       signed by @member" in out and "audit: Questions" in out
    assert "primary tests so far, all cycles: 1" in out
    state = json.loads(world.ok("status", LOOP, "--json").output)[0]
    assert state["design"]["state"] == "signed" and state["sensitivity"] == "standard"


def test_status_and_check_with_no_loop_say_so(world):
    assert "there is no loop" in world.run("status").output
    assert world.run("check").exit_code == 1


def test_rewrite_touches_only_the_setting_that_changed(tmp_path):
    path = tmp_path / "r.md"
    path.write_text("---\na: 1   # keep me\nhistory: []\nb: [x, y]\n---\n\n# Text\n", encoding="utf-8")
    loop_ops.add_history(path, {"date": "2026-12-25", "by": "@x", "to": "signed"})
    loop_ops.add_history(path, {"date": "2026-12-26", "by": "@y", "to": "sent"})
    text = path.read_text(encoding="utf-8")
    assert "a: 1   # keep me" in text and "b: [x, y]" in text and text.endswith("# Text\n")
    record = lr.read_record(path)
    assert [h["to"] for h in record.meta["history"]] == ["signed", "sent"]
    loop_ops.rewrite(path, lambda meta: meta.__setitem__("audit", {"verdict": "Pass"}))
    assert lr.read_record(path).meta["audit"] == {"verdict": "Pass"}
    assert len(lr.read_record(path).meta["history"]) == 2
