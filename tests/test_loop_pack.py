"""
Purpose: Tests of the end of a cycle of a lab-in-the-loop project: the context
         pack (what it holds, that the researcher's reading is held back from
         the first one, that a pack is never overwritten), the required parts
         of analysis.md, and the decision that ends the cycle and opens the
         next.
Author: Timothy Wu (with Claude Code)
Date: 2026-12-25
Input: The ``world`` fixture. Its data root is a temporary folder.
Output: None; assertions only.
"""

from __future__ import annotations

import json
import os

import pytest

from murmurent.core import filing
from murmurent.core import loop_memo as lm
from murmurent.core import loop_pack as lp
from murmurent.core import loop_records as lr
from murmurent.core import loop_return as ret

from .loop_fixtures import (LOOP, analysed, analysis_file, audit, closed_memo, fill_design,
                            memo_to, new_memo, returned, signed_design, table_for, world,  # noqa: F401
                            write_analysis)

READING = "looks active"
DEVIATION = "20 minutes late"


def pack_dir(w, k=1):
    return w.data / "append_only" / "project_a" / w.loop().experiment_dir(1).name / f"context_pack_{k}"


def pack_files(w, k=1):
    return sorted(p.relative_to(pack_dir(w, k)).as_posix() for p in pack_dir(w, k).rglob("*")
                  if p.is_file())


def all_text(w, k=1):
    return "\n".join(p.read_text(errors="replace") for p in pack_dir(w, k).rglob("*") if p.is_file())


def problems(w):
    return [f.message for f in lr.check_loop(w.loop()) if f.level == "problem"]


def notes(w):
    return [f.message for f in lr.check_loop(w.loop()) if f.level == "note"]


# ---- the first pack --------------------------------------------------------------------------

def test_the_first_pack_holds_the_cycle_and_leaves_the_reading_out(world):
    signed_design(world)
    memo_id = closed_memo(world)
    out = world.ok("analyze", LOOP, user="member")
    assert "Context pack 1 is built" in out.output and "started no agent and no model" in out.output
    assert "Decision rule:" in out.output and "SYNTHETIC content for this section." in out.output
    assert pack_files(world) == [
        "README.md", "audit.md", "design.md", "loop.md",
        f"memos/{memo_id}.md", f"memos/{memo_id}_samples.csv", "pack.json",
        "protocols/protocols/SYNTHETIC_viability.md", "reference_set.csv",
        f"reports/{memo_id}_deviations.md", f"returns/{memo_id}_r1.md",
        f"tables/{memo_id}/SYNTHETIC_result.csv"]
    text = all_text(world)
    assert DEVIATION in text and READING not in text
    manifest = json.loads((pack_dir(world) / "pack.json").read_text())
    assert manifest["pack"] == 1 and manifest["with_reading"] is False
    assert manifest["question"].startswith("Does SYNTHETIC")
    assert manifest["memos"] == [{
        "memo": memo_id, "stage": "test", "assay": "plate_viability", "assigned_to": "@bench",
        "state": "accepted", "returns": [{
            "return": 1, "verdict": "OK", "outcome": "accepted", "standing": True,
            "supersedes": None, "manifest_sha256": ret.live_return(
                lm.get_memo(world.loop(), memo_id)).manifest_sha,
            "immutable": manifest["memos"][0]["returns"][0]["immutable"],
            "append_only": manifest["memos"][0]["returns"][0]["append_only"]}]}]
    listed = {f["path"]: f["sha256"] for f in manifest["files"]}
    assert sorted([*listed, "pack.json"]) == pack_files(world)
    for name, digest in listed.items():
        assert filing.sha256_of(pack_dir(world) / name) == digest
    on_record = lp.packs_on_record(world.loop(), 1)
    assert on_record[0]["pack"] == 1 and on_record[0]["with_reading"] is False
    assert on_record[0]["sha256"] == filing.sha256_of(pack_dir(world) / "pack.json")
    assert str(world.data) not in analysis_file(world).read_text()
    assert problems(world) == []


def test_every_memo_and_return_is_listed_with_its_final_state(world):
    signed_design(world)
    first = returned(world, "bad")                       # not accepted, then corrected
    world.ok("return", first, str(table_for(world, first)), user="bench")
    world.ok("return", first, str(table_for(world, first, "flags")), "--supersedes", "2",
             "--reason", "SYNTHETIC: wrong export", user="bench")
    world.ok("memo", "accept", first, user="member")
    failed = closed_memo(world, "failed", ("--close-failed",))
    declined = memo_to(world, "sent")
    world.ok("memo", "decline", declined, "--reason", "SYNTHETIC: reader out of service", user="bench")
    world.ok("analyze", LOOP, user="lead")
    manifest = json.loads((pack_dir(world) / "pack.json").read_text())
    by_memo = {m["memo"]: m for m in manifest["memos"]}
    assert {k: v["state"] for k, v in by_memo.items()} == {
        first: "accepted", failed: "closed as failed", declined: "declined"}
    assert [(r["return"], r["verdict"], r["standing"]) for r in by_memo[first]["returns"]] == [
        (1, "NOT ACCEPTED", False), (2, "OK", False), (3, "OK WITH FLAGS", True)]
    files = pack_files(world)
    assert f"tables/{first}/SYNTHETIC_result.csv" in files
    assert f"failed_runs/{failed}/SYNTHETIC_result.csv" in files
    assert not [f for f in files if f.startswith(f"tables/{failed}")]
    assert {f"returns/{first}_r1.md", f"returns/{first}_r2.md", f"returns/{first}_r3.md"} <= set(files)
    readme = (pack_dir(world) / "README.md").read_text()
    assert f"| {failed} | test | closed as failed |" in readme and "(does not stand)" in readme


def test_a_failed_run_that_was_admitted_is_among_the_tables_and_must_be_named(world):
    signed_design(world)
    memo_id = returned(world, "failed")
    world.ok("memo", "accept", memo_id, "--admit-despite-failure", "--reason",
             "SYNTHETIC: weak control lot", user="member")
    world.ok("analyze", LOOP, user="member")
    assert f"tables/{memo_id}/SYNTHETIC_result.csv" in pack_files(world)
    write_analysis(world)
    assert any("admitted despite a failed run" in p for p in lp.analysis_problems(world.loop(), 1))
    write_analysis(world, deviations=f"Memo {memo_id} was admitted despite failing its controls.")
    assert lp.primary_analysis_problems(world.loop(), 1) == []


def test_protocol_changes_proposed_in_the_cycle_are_in_the_pack(world):
    signed_design(world)
    memo_id = memo_to(world, "sent")
    world.ok("memo", "propose", memo_id, "--change", "read at 48 h", "--reason",
             "SYNTHETIC: cells overgrow", user="bench")
    world.ok("approve", LOOP, "--memo", memo_id, user="member")
    for act, who in (("send", "member"), ("agree", "bench")):
        world.ok("memo", act, memo_id, user=who)
    world.ok("return", memo_id, str(table_for(world, memo_id)), user="bench")
    world.ok("memo", "accept", memo_id, user="member")
    world.ok("analyze", LOOP, user="member")
    assert "read at 48 h" in (pack_dir(world) / "protocol_changes.md").read_text()


# ---- refusals --------------------------------------------------------------------------------

def test_a_pack_waits_for_every_memo_to_reach_its_end(world):
    signed_design(world)
    out = world.run("analyze", LOOP, user="member")
    assert out.exit_code != 0 and "has no memo" in out.output
    memo_id = returned(world)
    out = world.run("analyze", LOOP, user="member")
    assert out.exit_code != 0 and f"{memo_id} (returned)" in out.output
    draft = new_memo(world)
    world.ok("memo", "accept", memo_id, user="member")
    out = world.run("analyze", LOOP, user="member")
    assert out.exit_code != 0 and f"{draft} (draft)" in out.output
    assert not pack_dir(world).exists()


def test_a_pack_is_refused_while_the_design_is_unsigned_or_by_a_stranger(world):
    signed_design(world)
    closed_memo(world)
    world.project(members="['@lead', '@member', '@bench']")
    out = world.run("analyze", LOOP, user="stranger")
    assert out.exit_code != 0 and "member of project" in out.output
    world.edit(world.loop_dir / "cycle_01" / "design.md", "SYNTHETIC content for this section.",
               "Changed SYNTHETIC content.")
    out = world.run("analyze", LOOP, user="member")
    assert out.exit_code != 0 and "design's signature is broken" in out.output
    assert not pack_dir(world).exists()


def test_a_pack_needs_the_data_root(world):
    signed_design(world)
    closed_memo(world)
    world.monkeypatch.delenv("MURMURENT_DATA_ROOT")
    out = world.run("analyze", LOOP, user="member")
    assert out.exit_code != 0 and "data root is not set" in out.output


@pytest.mark.parametrize("damage, said", [
    ("change", "not the file that was returned"), ("remove", "is missing under the data root"),
    ("manifest", "its manifest is missing"),
])  # the table's own case is now said first, with the returns that cannot be relied on
def test_every_fingerprint_is_checked_before_a_pack_is_built(world, damage, said):
    signed_design(world)
    memo_id = closed_memo(world)
    folder = ret.live_return(lm.get_memo(world.loop(), memo_id)).folder("append_only")
    target = folder / ("manifest.json" if damage == "manifest" else "SYNTHETIC_result.csv")
    os.chmod(target, 0o644)
    if damage == "change":
        target.write_bytes(target.read_bytes() + b"x")       # a person outside any session
    else:
        target.rename(world.tmp / "moved_away")
    out = world.run("analyze", LOOP, user="member")
    assert out.exit_code != 0, out.output
    if damage == "manifest":
        # Said by name: the return's manifest is not where its record says.
        assert "its manifest is not under the data root on this computer" in out.output
    else:
        assert "was not built" in out.output or "cannot be relied on" in out.output, out.output
    assert not pack_dir(world).exists()
    assert said in out.output or damage == "manifest"


# ---- never overwritten; the reading ----------------------------------------------------------

def test_a_second_pack_takes_the_next_number_and_the_first_is_untouched(world):
    signed_design(world)
    closed_memo(world)
    world.ok("analyze", LOOP, user="member")
    first = {name: (pack_dir(world) / name).read_bytes() for name in pack_files(world)}
    out = world.ok("analyze", LOOP, user="member")
    assert "Context pack 2 is built" in out.output
    assert {name: (pack_dir(world) / name).read_bytes() for name in pack_files(world)} == first
    assert [p["pack"] for p in lp.packs_on_record(world.loop(), 1)] == [1, 2]


def test_a_folder_already_there_is_never_reused(world):
    signed_design(world)
    closed_memo(world)
    pack_dir(world).mkdir(parents=True)
    (pack_dir(world) / "SYNTHETIC_left.txt").write_text("SYNTHETIC\n")
    out = world.ok("analyze", LOOP, user="member")
    assert "Context pack 2 is built" in out.output
    assert pack_files(world) == ["SYNTHETIC_left.txt"]
    assert any("an interrupted pack" in n for n in notes(world))


def test_the_reading_is_added_only_after_the_primary_analysis_is_written(world):
    signed_design(world)
    memo_id = closed_memo(world)
    out = world.run("analyze", LOOP, "--with-reading", user="member")
    assert out.exit_code != 0 and "first pack comes first" in out.output
    world.ok("analyze", LOOP, user="member")
    out = world.run("analyze", LOOP, "--with-reading", user="member")
    assert out.exit_code != 0 and "without sight of the other" in out.output
    assert not pack_dir(world, 2).exists()
    write_analysis(world)
    written = filing.sha256_of(analysis_file(world))
    out = world.ok("analyze", LOOP, "--with-reading", user="member")
    assert "Comparison with the researcher's reading" in out.output
    assert f"reports/{memo_id}_reading.md" in pack_files(world, 2)
    assert READING in all_text(world, 2) and READING not in all_text(world, 1)
    manifest = json.loads((pack_dir(world, 2) / "pack.json").read_text())
    # The second pack records the analysis as it stood before the reading was seen.
    assert manifest["with_reading"] is True and manifest["analysis_sha256_when_built"] == written
    assert any("Comparison with the researcher's reading" in p
               for p in lp.analysis_problems(world.loop(), 1))
    write_analysis(world, comparison=True)
    assert lp.analysis_problems(world.loop(), 1) == []


# ---- analysis.md ------------------------------------------------------------------------------

def test_a_new_analysis_lacks_every_required_part(world):
    signed_design(world)
    lacking = lp.primary_analysis_problems(world.loop(), 1)
    for said in ('"Counts" is missing or empty', '"Deviations from the design" is missing',
                 '"With flagged rows kept"', '"Under the exclusion rules"', "`exclusions` is empty"):
        assert any(said in p for p in lacking), said
    assert problems(world) == [] and not any("analysis" in n for n in notes(world))


@pytest.mark.parametrize("old, new, said", [
    ("| Requested | Returned | Excluded | Reason |\n|---|---|---|---|\n| 2 | 2 | 0 | SYNTHETIC: none excluded |",
     "SYNTHETIC: two requested, two returned.", "has no table"),
    ("SYNTHETIC: the same; nothing was excluded.", "", '"Under the exclusion rules"'),
    ("SYNTHETIC: viability 0.55 at 10 uM.", "<!-- to do -->", '"With flagged rows kept"'),
    ("exclusions: none", "exclusions: ''", "`exclusions` is empty"),
    ("exclusions: none", "exclusions: /tmp/somewhere.csv", "under append_only/"),
    ("exclusions: none", "exclusions: append_only/project_a/x/SYNTHETIC_excluded.csv",
     "is not under the data root"),
])
def test_what_an_analysis_lacks(world, old, new, said):
    signed_design(world)
    write_analysis(world)
    assert lp.primary_analysis_problems(world.loop(), 1) == []
    world.edit(analysis_file(world), old, new)
    assert any(said in p for p in lp.primary_analysis_problems(world.loop(), 1))


def test_an_exclusions_file_under_append_only_is_accepted(world):
    signed_design(world)
    write_analysis(world)
    target = world.data / "append_only" / "project_a" / "x" / "SYNTHETIC_excluded.csv"
    target.parent.mkdir(parents=True)
    target.write_text("row,rule,who\n")
    world.edit(analysis_file(world), "exclusions: none",
               "exclusions: append_only/project_a/x/SYNTHETIC_excluded.csv")
    assert lp.primary_analysis_problems(world.loop(), 1) == []


def test_an_amendment_after_data_must_be_listed_in_the_analysis(world):
    signed_design(world)
    memo_id = returned(world)
    design = world.loop_dir / "cycle_01" / "design.md"
    world.edit(design, "SYNTHETIC content for this section.", "Amended SYNTHETIC content.")
    audit(world)
    out = world.run("approve", LOOP, "--design", user="member")
    assert out.exit_code != 0 and "amendment made after data" in out.output
    world.ok("approve", LOOP, "--design", "--reason", "SYNTHETIC: clarified a rule", user="member")
    date = lr.design_of(world.loop(), 1).meta["amendments"][0]["date"]
    write_analysis(world)
    assert any("amended after data" in p for p in lp.primary_analysis_problems(world.loop(), 1))
    write_analysis(world, deviations=f"The design was amended on {date}: a rule was clarified.")
    assert lp.primary_analysis_problems(world.loop(), 1) == []
    assert memo_id


def test_check_says_an_open_cycles_analysis_is_not_yet_complete(world):
    signed_design(world)
    closed_memo(world)
    assert any("not yet complete" in n for n in notes(world)) and problems(world) == []


# ---- the decision ----------------------------------------------------------------------------

def test_deciding_next_signs_the_decision_and_opens_the_next_cycle(world):
    world.project(slack_channel_id="C0SYNTHETIC1")
    signed_design(world)
    memo_id = analysed(world)
    world.posted.clear()
    out = world.ok("decide", LOOP, "--next", "--reason",
                   "SYNTHETIC: the rule's first outcome was met", user="member")
    assert "Signed: decision D0001" in out.output and "Cycle 2 is open" in out.output
    decision = lp.decision_record(world.loop(), 1)
    meta = decision.meta
    for key in ("id", "title", "date", "status", "approach", "decided_by", "origin", "supersedes",
                "superseded_by", "affects", "evidence", "runbook"):
        assert key in meta, key
    assert meta["id"] == "D0001" and meta["status"] == "accepted" and meta["origin"] == "user"
    assert meta["decided_by"] == "@member" and meta["decision"] == "next"
    assert meta["outcome"] == "complete" and meta["deviations"] == []
    assert meta["approach"] == "SYNTHETIC: the rule's first outcome was met"
    assert meta["affects"] == [f"loops/{LOOP}/cycle_02"]
    files = [e["file"] for e in meta["evidence"]]
    assert files[0] == f"loops/{LOOP}/cycle_01/analysis.md"
    assert meta["evidence"][0]["sha256"] == filing.sha256_of(analysis_file(world))
    assert sum("context_pack_" in f for f in files) == 2
    assert f"loops/{LOOP}/cycle_01/returns/{memo_id}_r1.md" in files
    assert str(world.data) not in decision.path.read_text()
    assert lp.decision_sign(world.loop(), 1).valid
    pointer = list((world.repo / "decisions").glob(f"*_{LOOP}_c01.md"))
    assert len(pointer) == 1 and f"loops/{LOOP}/cycle_01/decision.md" in pointer[0].read_text()
    assert lr.read_record(pointer[0]).meta["id"] == "D0001"
    notebook = lr.read_record(world.loop().experiment_dir(1) / "notebook.md").meta
    assert notebook["status"] == "complete" and notebook["analysis_status"] == "concluded"
    loop = world.loop()
    assert loop.current_cycle == 2 and loop.experiment_dir(2) is not None
    assert (world.data / "append_only" / "project_a" / loop.experiment_dir(2).name).is_dir() \
        or loop.experiment_dir(2).is_dir()
    assert world.posted == [("C0SYNTHETIC1", "C01: decided, next (@member)")]
    assert problems(world) == []
    status = world.ok("status", LOOP).output
    assert "cycle 1 decided:  next (D0001, complete)" in status and "cycle:        2" in status


@pytest.mark.parametrize("args, user, said", [
    (("--next",), "member", "needs its reason"),
    (("--next", "--stop", "--reason", "x"), "member", "choose one"),
    (("--reason", "x"), "member", "choose one"),
    (("--next", "--reason", "x"), "bench", "designated member"),
    (("--next", "--reason", "sample MRN-11223344 decided it"), "member", "medical record number"),
])
def test_decide_refusals(world, args, user, said):
    signed_design(world)
    analysed(world)
    out = world.run("decide", LOOP, *args, user=user)
    assert out.exit_code != 0 and said in out.output
    assert "11223344" not in out.output
    assert not (world.loop_dir / "cycle_01" / "decision.md").exists()
    assert world.loop().current_cycle == 1


def test_decide_is_refused_away_from_a_terminal_and_when_declined(world):
    signed_design(world)
    analysed(world)
    world.terminal(False)
    out = world.run("decide", LOOP, "--stop", "--reason", "x", user="member")
    assert out.exit_code != 0 and "terminal" in out.output
    world.terminal(True)
    out = world.run("decide", LOOP, "--stop", "--reason", "x", user="member", answer="n\n")
    assert out.exit_code != 0
    assert not (world.loop_dir / "cycle_01" / "decision.md").exists()


def test_decide_needs_the_pack_the_comparison_and_a_whole_analysis(world):
    signed_design(world)
    closed_memo(world)
    reason = ("--stop", "--reason", "SYNTHETIC")
    out = world.run("decide", LOOP, *reason, user="member")
    assert out.exit_code != 0 and "no context pack" in out.output
    world.ok("analyze", LOOP, user="member")
    write_analysis(world)
    out = world.run("decide", LOOP, *reason, user="member")
    assert out.exit_code != 0 and "--with-reading" in out.output
    assert "analyze compound_viability --with-reading" in world.ok("status", LOOP).output
    world.ok("analyze", LOOP, "--with-reading", user="member")
    out = world.run("decide", LOOP, *reason, user="member")
    assert out.exit_code != 0 and "analysis.md is not complete" in out.output
    write_analysis(world, comparison=True)
    assert "murmurent loop decide" in world.ok("status", LOOP).output
    world.ok("decide", LOOP, *reason, user="member")


def test_a_cycle_with_no_reading_on_file_needs_no_second_pack(world):
    signed_design(world)
    memo_id = returned(world, report=False)
    world.ok("memo", "accept", memo_id, user="member")
    world.ok("analyze", LOOP, user="member")
    write_analysis(world)
    world.ok("decide", LOOP, "--stop", "--reason", "SYNTHETIC", user="member")


def test_decide_is_refused_with_an_open_memo_or_an_unsigned_design(world):
    signed_design(world)
    analysed(world)
    draft = new_memo(world)
    out = world.run("decide", LOOP, "--stop", "--reason", "x", user="member")
    assert out.exit_code != 0 and f"{draft} (draft)" in out.output
    world.ok("memo", "decline", draft, "--reason", "SYNTHETIC: not needed", user="member")
    world.edit(world.loop_dir / "cycle_01" / "design.md", "SYNTHETIC content for this section.",
               "Changed SYNTHETIC content.")
    out = world.run("decide", LOOP, "--stop", "--reason", "x", user="member")
    assert out.exit_code != 0 and "design's signature is broken" in out.output


def test_stopping_ends_the_loop(world):
    signed_design(world)
    analysed(world)
    out = world.ok("decide", LOOP, "--stop", "--outcome", "inconclusive", "--reason",
                   "SYNTHETIC: neither outcome of the rule was met", user="lead")
    assert "The loop is stopped" in out.output
    assert world.loop().current_cycle == 1
    notebook = lr.read_record(world.loop().experiment_dir(1) / "notebook.md").meta
    assert notebook["status"] == "inconclusive" and notebook["analysis_status"] == "concluded"
    assert "stage:        STOPPED" in world.ok("status", LOOP).output
    out = world.run("memo", "new", LOOP, "--stage", "test", "--assign", "@bench",
                    "--due", "2027-01-15")
    assert out.exit_code != 0 and "has its decision" in out.output
    for act in (("analyze", LOOP), ("decide", LOOP, "--next", "--reason", "x")):
        out = world.run(*act, user="member")
        assert out.exit_code != 0 and "is decided" in out.output
    assert problems(world) == []


def test_the_decision_signature_covers_the_analysis_and_the_decision(world):
    signed_design(world)
    analysed(world)
    world.ok("decide", LOOP, "--stop", "--reason", "SYNTHETIC", user="member")
    kept = analysis_file(world).read_text()
    analysis_file(world).write_text(kept.replace("viability 0.55", "viability 0.95"))
    assert not lp.decision_sign(world.loop(), 1).valid
    assert any("the decision is changed since" in p for p in problems(world))
    analysis_file(world).write_text(kept)
    assert lp.decision_sign(world.loop(), 1).valid
    world.edit(world.loop_dir / "cycle_01" / "decision.md", "decision: stop", "decision: next")
    assert not lp.decision_sign(world.loop(), 1).valid


def test_a_decision_written_by_hand_does_not_close_the_cycle(world):
    signed_design(world)
    analysed(world)
    (world.loop_dir / "cycle_01" / "decision.md").write_text(
        "---\nid: D0001\nloop: compound_viability\ncycle: 1\ndecision: stop\noutcome: complete\n"
        "approved_by: '@member'\napproved: '2026-12-25'\napproved_hash: " + "a" * 64 + "\n---\n")
    assert not lp.decision_sign(world.loop(), 1).valid
    found = problems(world)
    assert any("the decision's header is missing" in p for p in found)
    assert any("the decision is changed since" in p for p in found)
    out = world.run("decide", LOOP, "--stop", "--reason", "x", user="member")
    assert out.exit_code != 0 and "never replaced" in out.output
    assert "STOPPED" not in world.ok("status", LOOP).output


def test_next_is_refused_at_the_last_cycle_the_lead_signed(world):
    from .loop_fixtures import new_loop
    new_loop(world)
    world.edit(world.loop_dir / "loop.md", "max_cycles: 3", "max_cycles: 1")
    world.ok("approve", LOOP, user="lead")
    world.ok("design", LOOP)
    fill_design(world)
    audit(world)
    world.ok("approve", LOOP, "--design", user="member")
    analysed(world)
    for choice in ("--next", "--repeat"):
        out = world.run("decide", LOOP, choice, "--reason", "SYNTHETIC", user="member")
        assert out.exit_code != 0 and "max_cycles: 1" in out.output
    world.ok("decide", LOOP, "--stop", "--reason", "SYNTHETIC", user="member")


def test_a_repeat_after_a_failed_run_starts_the_next_design_from_this_one(world):
    signed_design(world)
    closed_memo(world, "failed", ("--close-failed",))
    world.ok("analyze", LOOP, user="member")
    write_analysis(world)
    world.ok("analyze", LOOP, "--with-reading", user="member")
    write_analysis(world, comparison=True)
    out = world.ok("decide", LOOP, "--repeat", "--outcome", "failed", "--reason",
                   "SYNTHETIC: the kill control failed", user="member")
    assert "DEVIATION" not in out.output and "Cycle 2 is open" in out.output
    assert lp.decision_record(world.loop(), 1).meta["deviations"] == []
    design = lr.design_of(world.loop(), 2)
    assert design.meta["cycle"] == 2 and design.meta["assays"] == ["plate_viability"]
    assert design.meta["comparisons"]["primary_tests"] == 1
    assert "A repeat of cycle 1 (decision D0001)" in design.body
    assert "SYNTHETIC content for this section." in design.body
    assert not lr.design_sign(world.loop(), design).valid          # audited and signed afresh
    assert lr.design_problems(world.loop(), 2, design) == []
    assert lp.repeats_before(world.loop(), 2) == 1
    status = world.ok("status", LOOP).output
    assert "repeats in a row before this cycle: 1" in status
    assert "primary tests so far, all cycles: 2" in status
    assert problems(world) == []


def test_a_repeat_with_no_failed_run_is_a_recorded_deviation(world):
    signed_design(world)
    analysed(world)
    out = world.ok("decide", LOOP, "--repeat", "--reason", "SYNTHETIC: want more data",
                   user="member")
    assert "DEVIATION" in out.output
    meta = lp.decision_record(world.loop(), 1).meta
    assert meta["deviations"] == ["a repeat after a cycle with no failed run; all runs are "
                                  "analysed together"]
    assert "## Deviations" in lp.decision_record(world.loop(), 1).body
    assert "no failed run" in lr.design_of(world.loop(), 2).body
    assert any("a recorded deviation" in n for n in notes(world))


def test_a_repeat_beyond_the_limit_is_a_recorded_deviation(world):
    signed_design(world)                       # max_repeats is 1 in a new loop record
    assert world.loop().meta["max_repeats"] == 1

    def run_a_failed_cycle(cycle):
        memo_id = closed_memo(world, "failed", ("--close-failed",))
        world.ok("analyze", LOOP, user="member")
        write_analysis(world, cycle)
        world.ok("analyze", LOOP, "--with-reading", user="member")
        write_analysis(world, cycle, comparison=True)
        return memo_id

    run_a_failed_cycle(1)
    world.ok("decide", LOOP, "--repeat", "--outcome", "failed", "--reason", "SYNTHETIC",
             user="member")
    audit(world)
    world.ok("approve", LOOP, "--design", user="member")
    run_a_failed_cycle(2)
    out = world.ok("decide", LOOP, "--repeat", "--outcome", "failed", "--reason", "SYNTHETIC",
                   user="member")
    assert "DEVIATION" in out.output
    meta = lp.decision_record(world.loop(), 2).meta
    assert meta["id"] == "D0002"
    assert any("beyond `max_repeats: 1`" in d for d in meta["deviations"])
    assert "earlier_decisions/cycle_01_decision.md" in sorted(
        p.relative_to(world.data).as_posix().split("context_pack_1/")[-1]
        for p in (world.data / "append_only" / "project_a"
                  / world.loop().experiment_dir(2).name / "context_pack_1").rglob("*"))
    assert world.loop().current_cycle == 3 and problems(world) == []


def test_decision_ids_follow_the_repositorys_own_decisions(world):
    signed_design(world)
    analysed(world)
    (world.repo / "decisions").mkdir()
    (world.repo / "decisions" / "2026-01-01_other.md").write_text("---\nid: D0041\n---\n")
    world.ok("decide", LOOP, "--stop", "--reason", "SYNTHETIC", user="member")
    assert lp.decision_record(world.loop(), 1).meta["id"] == "D0042"


def test_check_notices_a_pack_that_changed_or_went_missing(world):
    signed_design(world)
    closed_memo(world)
    world.ok("analyze", LOOP, user="member")
    manifest = pack_dir(world) / "pack.json"
    os.chmod(manifest, 0o644)
    manifest.write_text(manifest.read_text() + "\n")       # a person outside any session
    assert any("pack 1 is not the one this record names" in p for p in problems(world))
    manifest.rename(world.tmp / "moved_pack.json")
    assert any("pack 1" in p and "is not under the data root" in p for p in problems(world))
    world.monkeypatch.delenv("MURMURENT_DATA_ROOT")
    assert any("pack 1 was not checked" in n for n in notes(world))


# ---- what the inspector and the security guard found -----------------------------------------

def test_a_verdict_typed_over_after_acceptance_stops_the_pack_and_the_decision(world):
    """A failed run was closed as failed. Its record is then changed by hand to
    say OK, and its outcome to accepted. The manifest still says FAILED RUN,
    so the table never reaches the primary analysis."""
    signed_design(world)
    memo_id = closed_memo(world, "failed", ("--close-failed",))
    record = world.loop_dir / "cycle_01" / "returns" / f"{memo_id}_r1.md"
    world.edit(record, "verdict: FAILED RUN", "verdict: OK")
    text = record.read_text(encoding="utf-8")
    assert lr.read_record(record).meta["outcome"] == lm.CLOSED_FAILED
    record.write_text(text.replace(lm.CLOSED_FAILED, lm.ACCEPTED), encoding="utf-8")
    live = ret.live_return(lm.get_memo(world.loop(), memo_id))
    assert live.verdict == "FAILED RUN" and not ret.acceptance_sign(live).valid
    out = world.run("analyze", LOOP, user="member")
    assert out.exit_code != 0 and "does not say what its manifest" in out.output
    assert not pack_dir(world).exists()
    assert any("does not say what its manifest" in p for p in problems(world))


def test_a_record_changed_between_the_pack_and_the_decision_stops_the_decision(world):
    signed_design(world)
    memo_id = analysed(world)
    record = world.loop_dir / "cycle_01" / "returns" / f"{memo_id}_r1.md"
    world.edit(record, "verdict: OK", "verdict: OK WITH FLAGS")
    out = world.run("decide", LOOP, "--stop", "--reason", "SYNTHETIC", user="member")
    assert out.exit_code != 0 and "does not say what its manifest" in out.output
    assert not lp.decision_record(world.loop(), 1).ok
    world.edit(record, "verdict: OK WITH FLAGS", "verdict: OK")
    world.ok("decide", LOOP, "--stop", "--reason", "SYNTHETIC", user="member")


def test_a_pack_and_a_decision_need_the_manifests_to_be_here(world):
    signed_design(world)
    analysed(world)
    manifest = next(world.data.rglob("return_1/manifest.json"))
    manifest.rename(manifest.with_name("SYNTHETIC_moved.json"))
    for command in (("analyze", LOOP), ("decide", LOOP, "--stop", "--reason", "SYNTHETIC")):
        out = world.run(*command, user="member")
        assert out.exit_code != 0 and "manifest" in out.output, command
    assert not lp.decision_record(world.loop(), 1).ok


def test_someone_who_left_the_project_decides_nothing(world):
    signed_design(world)
    analysed(world)
    world.project(members="['@lead', '@bench']")
    out = world.run("decide", LOOP, "--stop", "--reason", "SYNTHETIC", user="member")
    assert out.exit_code != 0 and "no longer a member of project 'project_a'" in out.output
    assert not lp.decision_record(world.loop(), 1).ok
    assert not list((world.repo / "decisions").glob("*")) if (world.repo / "decisions").exists() \
        else True


def _nothing_decided(w):
    return (not lp.decision_record(w.loop(), 1).ok
            and not list((w.repo / "decisions").glob(f"*_{LOOP}_c01.md"))
            and not (w.loop_dir / "cycle_02").exists()
            and lr.read_record(w.loop().experiment_dir(1) / "notebook.md").meta["status"]
            != "complete")


@pytest.mark.parametrize("choice", ["--next", "--repeat"])
def test_what_would_stop_the_next_cycle_is_asked_before_anything_is_signed(world, choice):
    """A folder that is not murmurent's stands where the next cycle's
    experiment folder would go. The refusal comes before the question, and
    nothing is written: no decision, no pointer, no change to the notebook."""
    signed_design(world)
    analysed(world, "failed", ("--close-failed",)) if choice == "--repeat" else analysed(world)
    stray = world.repo / "exp" / f"7_{LOOP}_c02"
    stray.mkdir(parents=True)
    out = world.run("decide", LOOP, choice, "--reason", "SYNTHETIC", user="member", answer="")
    assert out.exit_code != 0 and "cannot be opened" in out.output
    assert "nothing was written or signed" in out.output and "[y/N]" not in out.output
    assert _nothing_decided(world)
    stray.rmdir()
    # The same for a data root that cannot take the cycle's folders.
    blocked = world.data / "append_only" / "project_a" / f"2_{LOOP}_c02"
    blocked.write_text("SYNTHETIC: a file where a folder would go\n", encoding="utf-8")
    out = world.run("decide", LOOP, choice, "--reason", "SYNTHETIC", user="member", answer="")
    assert out.exit_code != 0 and "is not a folder" in out.output and _nothing_decided(world)
    blocked.unlink()
    world.ok("decide", LOOP, choice, "--reason", "SYNTHETIC", user="member")
    assert (world.loop_dir / "cycle_02").is_dir()


def test_a_decision_that_signed_and_then_stopped_is_finished_by_running_it_again(world, monkeypatch):
    """The decision is signed, and the next cycle then fails to open (a full
    disk, a lost connection to the data root). Running the same command again
    opens the cycle and signs nothing a second time."""
    from murmurent.core import loop_ops
    signed_design(world)
    analysed(world)
    real = loop_ops.open_cycle

    def fails(*args, **kwargs):
        raise lr.LoopError("SYNTHETIC: the data root went away")
    monkeypatch.setattr(loop_ops, "open_cycle", fails)
    out = world.run("decide", LOOP, "--next", "--reason", "SYNTHETIC first reason", user="member")
    assert out.exit_code != 0 and "run the same command again" in out.output
    signed = lp.decision_record(world.loop(), 1)
    assert lp.decision_sign(world.loop(), 1).valid and not (world.loop_dir / "cycle_02").exists()
    assert lp.half_done(world.loop()) is not None
    before = signed.path.read_text(encoding="utf-8")
    # `loop check` says what is left to do; another choice is refused.
    assert any("the next cycle has not been opened" in p and "nothing is signed twice" in p
               for p in problems(world))
    out = world.run("decide", LOOP, "--stop", "--reason", "SYNTHETIC", user="member")
    assert out.exit_code != 0 and "already decided: next" in out.output
    monkeypatch.setattr(loop_ops, "open_cycle", real)
    out = world.ok("decide", LOOP, "--next", "--reason", "SYNTHETIC another reason", user="member")
    assert "nothing is signed again" in out.output and "Cycle 2 is open" in out.output
    assert signed.path.read_text(encoding="utf-8") == before
    assert world.loop().current_cycle == 2 and lp.half_done(world.loop()) is None
    assert len(list((world.repo / "decisions").glob(f"*_{LOOP}_c01.md"))) == 1
    assert lr.read_record(world.loop().experiment_dir(1) / "notebook.md").meta["status"] == "complete"
    assert problems(world) == []


# ---- a decision written and never signed (the inspector's second round) ------------------------

@pytest.mark.parametrize("choice", ["--next", "--stop"])
def test_a_decision_written_and_not_signed_is_a_draft_the_rerun_replaces(world, monkeypatch, choice):
    """The command stops between writing decision.md and signing it (a closed
    terminal). What is left has empty signature lines: a draft. The check
    names the command, and the same command writes it afresh and signs it."""
    from murmurent.core import loop_ops
    signed_design(world)
    analysed(world)
    real = loop_ops.stamp

    def dies(path, *args, **kwargs):
        if path.name == "decision.md":
            raise KeyboardInterrupt
        return real(path, *args, **kwargs)
    monkeypatch.setattr(loop_ops, "stamp", dies)
    world.run("decide", LOOP, choice, "--reason", "SYNTHETIC first words", user="member")
    monkeypatch.setattr(loop_ops, "stamp", real)
    draft = lp.decision_draft(world.loop(), 1)
    assert draft is not None and draft.meta["id"] == "D0001" and "first words" in draft.path.read_text()
    assert not lp.decision_sign(world.loop(), 1).valid
    said = [p for p in problems(world) if "written and not signed" in p]
    assert len(said) == 1 and f"murmurent loop decide {LOOP} {choice}" in said[0]
    out = world.ok("decide", LOOP, choice, "--reason", "SYNTHETIC second words", user="member")
    record = lp.decision_record(world.loop(), 1)
    assert lp.decision_sign(world.loop(), 1).valid and record.meta["id"] == "D0001"
    assert "second words" in record.path.read_text() and "first words" not in record.path.read_text()
    assert lp.decision_draft(world.loop(), 1) is None
    assert problems(world) == [], out.output


def test_a_decision_record_with_any_signature_line_filled_is_never_replaced(world):
    signed_design(world)
    analysed(world)
    world.ok("decide", LOOP, "--stop", "--reason", "SYNTHETIC reason", user="member")
    record = lp.decision_record(world.loop(), 1).path
    before = record.read_text(encoding="utf-8")
    world.edit(record, "decision: stop", "decision: next")          # the signature no longer holds
    assert lp.decision_draft(world.loop(), 1) is None
    out = world.run("decide", LOOP, "--stop", "--reason", "SYNTHETIC again", user="member")
    assert out.exit_code != 0 and "a record is never replaced" in out.output
    assert record.read_text(encoding="utf-8") == before.replace("decision: stop", "decision: next")
