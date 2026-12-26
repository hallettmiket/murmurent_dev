"""
Purpose: Comparing the graded-case records of two sets of runs, labelling
         runs, and running the cases several times.
Author:  Mike Hallett
Date:    2026-12-21
Input:   Throwaway run folders.
Output:  Pass or fail.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner

from murmurent.core import agent_eval as ae
from murmurent.core import agent_eval_compare as cmp


@pytest.fixture()
def records(tmp_path, monkeypatch):
    base = tmp_path / "agent_eval"
    monkeypatch.setenv("MURMURENT_AGENT_EVAL_DIR", str(base))

    def make(name: str, statuses: dict[str, str], **settings) -> Path:
        d = base / name
        d.mkdir(parents=True)
        for cid, status in statuses.items():
            (d / f"{cid}.json").write_text(json.dumps(
                {"id": cid, "agent": "scribe", "title": f"case {cid}", "status": status}))
        if settings:
            cmp.write_run(d, settings)
        return d

    return make


def test_a_label_names_every_run_that_carries_it(records):
    records("2026-12-20-100000", {"a": "PASS"}, label="old")
    records("2026-12-20-110000", {"a": "FAIL"}, label="old")
    records("2026-12-21-100000", {"a": "PASS"}, label="new")
    records("2026-12-21-110000", {"a": "PASS"})
    assert [d.name for d in cmp.pick("old")] == ["2026-12-20-100000", "2026-12-20-110000"]
    assert [d.name for d in cmp.pick("2026-12-21-110000,new")] == ["2026-12-21-110000", "2026-12-21-100000"]
    with pytest.raises(cmp.CompareError, match="Labels in use: new, old"):
        cmp.pick("nothing")


def test_each_case_is_counted_over_the_runs_and_errors_are_not_passes(records):
    records("2026-12-20-100000", {"a": "PASS", "b": "FAIL", "c": "ERROR"}, label="old", model="m1")
    records("2026-12-20-110000", {"a": "PASS", "b": "PASS", "c": "FAIL"}, label="old", model="m1")
    records("2026-12-21-100000", {"a": "PASS", "b": "PASS", "d": "PASS"}, label="new", model="m2")
    c = cmp.compare("old", "new")
    assert c["cases"]["c"]["base"] == {"agent": "scribe", "title": "case c", "PASS": 0, "FAIL": 1, "ERROR": 1}
    assert c["cases"]["c"]["new"] is None and c["cases"]["d"]["base"] is None
    assert c["shared"] == ["a", "b"]                       # totals only over what both sides ran
    assert c["totals"]["base"] == {"PASS": 3, "FAIL": 1, "ERROR": 0, "n": 4}
    assert c["totals"]["new"] == {"PASS": 2, "FAIL": 0, "ERROR": 0, "n": 2}
    text = cmp.compare_text("old", "new")
    assert "| `c` | scribe | 0 of 2 (1 not graded) | not run |" in text
    assert "**3 of 4 (75%)**" in text and "**2 of 2 (100%)**" in text
    assert "only one side ran them: c, d" in text and "fewer than three runs" in text
    assert "model m1" in text and "model m2" in text


def test_the_same_run_on_both_sides_is_refused(records):
    records("2026-12-20-100000", {"a": "PASS"}, label="x")
    with pytest.raises(cmp.CompareError, match="both sides"):
        cmp.compare("x", "2026-12-20-100000")


def test_nothing_in_common_is_said_plainly(records):
    records("2026-12-20-100000", {"a": "PASS"}, label="x")
    records("2026-12-21-100000", {"b": "PASS"}, label="y")
    assert "no case in common" in cmp.compare_text("x", "y")


def test_chance_matches_known_values():
    assert cmp.chance(5, 10, 5, 10) == pytest.approx(1.0)
    assert cmp.chance(0, 10, 10, 10) == pytest.approx(2 / 184756, rel=1e-6)
    assert cmp.chance(11, 24, 19, 32) == pytest.approx(0.4196, abs=0.02)   # the short-rules trial
    assert cmp.chance(1, 3, 4, 4) == pytest.approx(3 / 21)      # by hand: 3/21, 12/21, 6/21
    assert cmp.chance(0, 0, 3, 4) == 1.0
    assert cmp.chance(3, 8, 6, 8) == cmp.chance(6, 8, 3, 8)


def test_a_clear_difference_and_an_unclear_one_are_worded_differently(records):
    for i in range(3):
        records(f"2026-12-20-10000{i}", {c: "FAIL" for c in "abcdefgh"}, label="weak")
        records(f"2026-12-21-10000{i}", {c: "PASS" for c in "abcdefgh"}, label="strong")
        records(f"2026-12-22-10000{i}", {c: ("PASS" if c in "abcd" else "FAIL") for c in "abcdefgh"}, label="mid")
        records(f"2026-12-23-10000{i}", {c: ("PASS" if c in "abcde" else "FAIL") for c in "abcdefgh"}, label="mid2")
    assert "seldom enough to take the difference seriously" in cmp.compare_text("weak", "strong")
    text = cmp.compare_text("mid", "mid2")
    assert "too often to call one better" in text and "fewer than three" not in text


def test_labelling_earlier_runs_touches_only_the_label(records):
    d = records("2026-12-20-100000", {"a": "PASS"}, model="m1")
    before = (d / "a.json").read_text()
    cmp.label_runs("qwen3.8", ["2026-12-20-100000"])
    assert cmp.read_run(d)["label"] == "qwen3.8" and cmp.read_run(d)["model"] == "m1"
    assert (d / "a.json").read_text() == before
    with pytest.raises(cmp.CompareError, match="no such run"):
        cmp.label_runs("x", ["2026-01-01-000000"])


@pytest.mark.parametrize("bad", ["", "a b", "a,b", "../x", "2026-12-20-100000", "x" * 65, "-x", "a/b"])
def test_a_label_that_could_be_mistaken_or_misused_is_refused(bad):
    with pytest.raises(cmp.CompareError):
        cmp.check_label(bad)


def test_a_run_record_that_does_not_read_is_skipped_not_fatal(records):
    d = records("2026-12-20-100000", {"a": "PASS"}, label="x")
    (d / "broken.json").write_text("{not json")
    (d / "state.json").write_text(json.dumps({"scribe": {}}))
    (d / cmp.RUN_FILE).write_text("[1]")
    assert [r["id"] for r in cmp.case_records(d)] == ["a"] and cmp.read_run(d) == {}


def test_the_commands(records):
    from murmurent.cli import cli

    records("2026-12-20-100000", {"a": "PASS", "b": "FAIL"}, model="m1", temperature=0.2, short_rules=True)
    records("2026-12-21-100000", {"a": "PASS", "b": "PASS"}, label="new")
    run = CliRunner()
    out = run.invoke(cli, ["agent", "eval-runs"]).output
    assert "2026-12-20-100000  1 of 2 passed  m1, temperature 0.2, short rules" in out
    assert run.invoke(cli, ["agent", "eval-runs", "--label", "old", "2026-12-20-100000"]).exit_code == 0
    res = run.invoke(cli, ["agent", "eval-compare", "old", "new"])
    assert res.exit_code == 0 and "**1 of 2 (50%)**" in res.output
    assert json.loads(run.invoke(cli, ["agent", "eval-compare", "old", "new", "--json"]).output)["shared"] == ["a", "b"]
    res = run.invoke(cli, ["agent", "eval-compare", "old", "nobody"])
    assert res.exit_code == 2 and "no run is named or labelled" in res.output
    assert run.invoke(cli, ["agent", "eval-runs", "--label", "bad label", "2026-12-20-100000"]).exit_code == 2
    assert run.invoke(cli, ["agent", "eval-runs", "2026-12-20-100000"]).exit_code == 2


def test_repeat_makes_one_labelled_run_folder_for_each_run(records, tmp_path, monkeypatch):
    import itertools
    import shutil

    from murmurent.cli import cli

    root = Path(__file__).resolve().parents[1]
    stamps = (f"2026-12-22-10000{i}" for i in itertools.count())

    def new_run_dir() -> Path:
        d = ae.state_dir() / next(stamps)
        d.mkdir(parents=True)
        return d

    seen = []

    def fake_run_case(case, _root, **kw):
        seen.append(kw)
        return ae.CaseResult(id=case.id, agent=case.agent, title=case.title, kind=case.kind,
                             passed=len(seen) % 2 == 0, status="PASS" if len(seen) % 2 == 0 else "FAIL")

    monkeypatch.setattr(ae, "new_run_dir", new_run_dir)
    monkeypatch.setattr(ae, "run_case", fake_run_case)
    monkeypatch.setattr(ae, "billing", lambda _k: "a test")
    monkeypatch.setattr(shutil, "which", lambda _p: "/bin/true")
    res = CliRunner().invoke(cli, ["agent", "eval", "--root", str(root), "--case", "sc01", "--case", "sc03",
                                   "--repeat", "3", "--label", "trial", "--agent-short-rules"])
    assert len(seen) == 6 and all(k["agent_short_rules"] for k in seen)
    runs = cmp.pick("trial")
    assert len(runs) == 3
    assert [cmp.read_run(d)["run"] for d in runs] == [1, 2, 3] and cmp.read_run(runs[0])["short_rules"] is True
    assert all((d / "summary.md").is_file() and len(cmp.case_records(d)) == 2 for d in runs)
    assert "All 3 runs: 3 of 6 passed" in res.output and res.exit_code == 1


def test_a_bad_label_stops_the_run_before_anything_is_staged(records):
    from murmurent.cli import cli

    res = CliRunner().invoke(cli, ["agent", "eval", "--case", "sc01", "--label", "two words"])
    assert res.exit_code == 2 and "--label" in res.output


# ------------------------------------------------- which model really ran
# (lookout report #460, item 3)

def _say(run_dir: Path, **fields) -> Path:
    """Add fields to every case record of a run, as a real run would write them."""
    for f in run_dir.glob("*.json"):
        if f.name != cmp.RUN_FILE:
            f.write_text(json.dumps({**json.loads(f.read_text()), **fields}))
    return run_dir


def _record(run_dir: Path, case: str, **fields) -> None:
    (run_dir / f"{case}.json").write_text(json.dumps(
        {"id": case, "agent": "scribe", "title": f"case {case}", "status": "PASS", **fields}))


def test_a_changed_default_model_is_named_when_nobody_asked_for_one(records):
    _say(records("2026-12-18-100000", {"a": "PASS"}, label="before", model=None), models=["claude-opus-5-5"])
    _say(records("2026-12-22-100000", {"a": "FAIL"}, label="after", model=None), models=["claude-opus-5-6"])
    c = cmp.compare("before", "after")
    assert c["base"]["ran"]["models"] == ["claude-opus-5-5"] and c["base"]["ran"]["asked"] == []
    assert c["base"]["ran"]["asked_none"] is True and c["base"]["ran"]["asked_unknown"] is False
    assert c["notes"] == ["Neither side named a model, yet the sessions did not run on the same models in case a: "
                          "before on claude-opus-5-5; after on claude-opus-5-6. A difference between the two sides "
                          "may come from the model and not from what you changed."]
    text = cmp.compare_text("before", "after")
    assert "no model named; ran on claude-opus-5-5" in text and "may come from the model" in text
    # Below the table and above the sentence about chance.
    assert text.index("| **Passed**") < text.index("Neither side named") < text.index("would arise by chance")


def test_the_same_short_name_that_reached_two_models_is_named(records):
    _say(records("2026-12-18-100000", {"a": "PASS"}, label="before", model="opus"), models=["claude-opus-5-5"])
    _say(records("2026-12-22-100000", {"a": "PASS"}, label="after", model="opus"), models=["claude-opus-5-6"])
    notes = cmp.compare("before", "after")["notes"]
    assert len(notes) == 1 and notes[0].startswith("Both sides were asked for opus, yet")


def test_two_models_compared_on_purpose_get_no_note_about_the_model(records):
    _say(records("2026-12-20-100000", {"a": "PASS"}, label="old", model="m1"), models=["m1"])
    _say(records("2026-12-21-100000", {"a": "PASS"}, label="new", model="m2"), models=["m2"])
    assert cmp.compare("old", "new")["notes"] == []
    assert "may come from the model" not in cmp.compare_text("old", "new")
    # The same when one side named none on purpose: the program's default against a named model.
    _say(records("2026-12-22-100000", {"a": "PASS"}, label="default", model=None), models=["m0"])
    assert cmp.compare("default", "new")["notes"] == []


def test_the_same_models_on_both_sides_get_no_note(records):
    for name, label in (("2026-12-20-100000", "old"), ("2026-12-21-100000", "new")):
        _say(records(name, {"a": "PASS"}, label=label, model=None), models=["m1", "small"], grader_models=["g1"],
             effort="high", claude_code_version="2.1.358")
    assert cmp.compare("old", "new")["notes"] == []


def test_three_runs_against_five_on_the_same_model_is_the_same_mix(records):
    for i in range(3):
        _say(records(f"2026-12-20-10000{i}", {"a": "PASS"}, label="old", model=None), models=["m1"])
    for i in range(5):
        _say(records(f"2026-12-21-10000{i}", {"a": "PASS"}, label="new", model=None), models=["m1"])
    assert cmp.compare("old", "new")["notes"] == []


def test_a_model_not_recorded_as_asked_for_is_never_read_as_none_asked(records):
    """A run made before run.json existed, labelled afterwards, holds a label
    and nothing about the model: the records are silent, which is not "none"."""
    _say(records("2026-12-12-100000", {"a": "PASS"}), models=["claude-opus-5-5"])     # was run with --model opus
    cmp.label_runs("before", ["2026-12-12-100000"])
    _say(records("2026-12-22-100000", {"a": "FAIL"}, label="after", model="opus"), models=["claude-opus-5-6"])
    c = cmp.compare("before", "after")
    assert c["base"]["ran"]["asked_unknown"] is True and c["base"]["ran"]["asked_none"] is False
    assert c["notes"] == ["The sessions did not run on the same models in case a: before on claude-opus-5-5; "
                          "after on claude-opus-5-6. The records of before do not say which model was asked for, "
                          "so it cannot be told whether that was meant."]
    assert "ran on claude-opus-5-5; the model asked for is not recorded" in c["base"]["what"]
    # Both sides silent: still said, and never "Neither side named a model".
    _say(records("2026-12-13-100000", {"a": "PASS"}), models=["m2"])
    cmp.label_runs("also_old", ["2026-12-13-100000"])
    (note,) = cmp.compare("before", "also_old")["notes"]
    assert "The records of before and of also_old do not say" in note and "Neither side" not in note


def test_a_side_whose_runs_were_asked_two_ways_is_named(records):
    _say(records("2026-12-20-100000", {"a": "PASS"}, label="old", model="opus"), models=["claude-opus-5-6"])
    _say(records("2026-12-20-110000", {"a": "PASS"}, label="old", model=None), models=["claude-sonnet-5-6"])
    _say(records("2026-12-21-100000", {"a": "PASS"}, label="new", model="opus"), models=["claude-opus-5-6"])
    c = cmp.compare("old", "new")
    (note,) = c["notes"]
    assert not note.startswith("Both sides")
    assert "old on claude-opus-5-6 in 1 of 2 sessions, claude-sonnet-5-6 in 1 of 2; new on claude-opus-5-6." in note
    assert "The runs of old (opus; no model named) were not all asked for the same model" in note
    assert c["base"]["what"].endswith("model opus; no model named in some runs")
    # Asked the same two ways on both sides, and still not the same models.
    _say(records("2026-12-22-100000", {"a": "PASS"}, label="again", model="opus"), models=["claude-opus-5-6"])
    _say(records("2026-12-22-110000", {"a": "PASS"}, label="again", model=None), models=["claude-opus-5-6"])
    (note,) = cmp.compare("old", "again")["notes"]
    assert note.startswith("Both sides were asked the same way (opus; no model named), yet")


def test_the_same_models_on_different_cases_or_in_a_different_mix_are_named(records):
    d = records("2026-12-20-100000", {}, label="old", model=None)
    _record(d, "a", models=["claude-opus-5-5"])
    _record(d, "b", models=["claude-opus-5-6"])
    d = records("2026-12-21-100000", {}, label="new", model=None)
    _record(d, "a", models=["claude-opus-5-6"])
    _record(d, "b", models=["claude-opus-5-5"])
    (note,) = cmp.compare("old", "new")["notes"]
    assert "in cases a, b:" in note and "Each side used the same ones overall, but not for the same cases." in note
    for i in range(6):
        _say(records(f"2026-12-22-10000{i}", {"a": "PASS"}, label="mostly_old", model=None),
             models=["claude-opus-5-5" if i < 5 else "claude-opus-5-6"])
        _say(records(f"2026-12-23-10000{i}", {"a": "PASS"}, label="mostly_new", model=None),
             models=["claude-opus-5-6" if i < 5 else "claude-opus-5-5"])
    (note,) = cmp.compare("mostly_old", "mostly_new")["notes"]
    assert ("mostly_old on claude-opus-5-5 in 5 of 6 sessions, claude-opus-5-6 in 1 of 6; "
            "mostly_new on claude-opus-5-6 in 5 of 6 sessions, claude-opus-5-5 in 1 of 6.") in note


def test_a_case_only_one_side_ran_is_not_a_difference(records):
    d = records("2026-12-20-100000", {}, label="old", model=None)
    _record(d, "a", models=["m1"])
    _record(d, "only_old", models=["m9"])
    d = records("2026-12-21-100000", {}, label="new", model=None)
    _record(d, "a", models=["m1"])
    assert cmp.compare("old", "new")["notes"] == []


def test_a_different_grader_effort_or_program_version_is_named(records):
    _say(records("2026-12-20-100000", {"a": "PASS"}, label="old", model=None), models=["m1"], grader_models=["g1"],
         effort="", claude_code_version="2.1.350")
    _say(records("2026-12-21-100000", {"a": "PASS"}, label="new", model=None), models=["m1"], grader_models=["g2"],
         effort="high", claude_code_version="2.1.358")
    notes = cmp.compare("old", "new")["notes"]
    assert len(notes) == 3
    assert "old on g1; new on g2." in notes[0] and "may not have been marked by the same grader" in notes[0]
    assert "not handed the same effort in case a: old on the program's default; new on high." in notes[1]
    assert "Claude Code was not the same version in case a: old on 2.1.350; new on 2.1.358." in notes[2]
    # Swapping the sides swaps the names.
    assert "new on g2; old on g1." in cmp.compare("new", "old")["notes"][0]


def test_runs_made_before_a_thing_was_recorded_are_named_not_taken_as_the_same(records):
    _say(records("2026-12-18-100000", {"a": "PASS"}, label="before", model=None), models=["m1"])
    _say(records("2026-12-22-100000", {"a": "PASS"}, label="after", model=None), models=["m1"], grader_models=["g1"],
         effort="", claude_code_version="2.1.358")
    assert cmp.compare("before", "after")["notes"] == [
        "The records of before do not say the grader's model, the effort, the Claude Code version, "
        "so that could not be compared."]
    assert "The records of before do not say" in cmp.compare("after", "before")["notes"][0]
    # Neither side saying it is nothing to report: there is nothing to set beside anything.
    _say(records("2026-12-23-100000", {"a": "PASS"}, label="also_old", model=None), models=["m1"])
    assert cmp.compare("before", "also_old")["notes"] == []


def test_a_side_whose_records_hold_no_models_is_named_and_an_empty_side_is_not(records):
    records("2026-12-01-100000", {"a": "PASS"}, label="oldest", model=None)          # before models were recorded
    _say(records("2026-12-22-100000", {"a": "PASS"}, label="after", model=None), models=["m1"])
    assert cmp.compare("oldest", "after")["notes"] == [
        "The records of oldest do not say which models ran, so that could not be compared."]
    records("2026-12-23-100000", {}, label="stopped", model=None)
    assert cmp.compare("stopped", "after")["notes"] == []     # a run that graded nothing is silent about nothing


def test_a_side_run_in_another_program_is_not_said_to_lack_an_effort_or_a_version(records):
    _say(records("2026-12-24-100000", {"a": "PASS"}, label="lab", model="qwen", harness="opencode"),
         models=["local/qwen"], grader_models=["g1"], effort="")
    _say(records("2026-12-24-110000", {"a": "PASS"}, label="cloud", model="opus", harness="claude"),
         models=["claude-opus-5-6"], grader_models=["g1"], effort="high", claude_code_version="2.1.358")
    c = cmp.compare("lab", "cloud")
    assert c["notes"] == []                                 # the model differs on purpose; nothing else can be set beside
    assert c["base"]["ran"]["by_claude_code"] is False and c["base"]["ran"]["effort"] == []


def test_a_case_with_no_grading_session_is_recorded_and_not_a_difference(records):
    _say(records("2026-12-20-100000", {"a": "PASS"}, label="old", model=None), models=["m1"], grader_models=[])
    _say(records("2026-12-21-100000", {"a": "PASS"}, label="new", model=None), models=["m1"], grader_models=["g1"])
    assert cmp.compare("old", "new")["notes"] == []


@pytest.mark.parametrize("odd", [None, 0, 1.5, True, "", "text", [], [None], [["x"]], [1, 2], {}, {"a": {"b": [1]}}])
@pytest.mark.parametrize("key", ["models", "grader_models", "effort", "claude_code_version", "agent", "title"])
def test_a_record_edited_by_hand_does_not_stop_the_comparison(records, key, odd):
    _say(records("2026-12-20-100000", {"a": "PASS"}, label="old", model=None), **{"models": ["m1"], key: odd})
    _say(records("2026-12-21-100000", {"a": "PASS"}, label="new", model=None), models=["m2"], effort="high",
         grader_models=["g"], claude_code_version="2.1.358")
    c = cmp.compare("old", "new")
    assert isinstance(c["notes"], list) and all(isinstance(n, str) for n in c["notes"])
    assert json.loads(json.dumps(c, allow_nan=False))       # prints as JSON a strict reader accepts
    assert "| `a` |" in cmp.compare_text("old", "new")


def test_a_record_or_a_run_file_nested_too_deep_is_skipped(records):
    d = _say(records("2026-12-20-100000", {"a": "PASS"}, label="old", model=None), models=["m1"])
    (d / "deep.json").write_text("[" * 200_000)
    d = _say(records("2026-12-21-100000", {"a": "PASS"}, model=None), models=["m1"])
    (d / cmp.RUN_FILE).write_text("[" * 200_000)
    assert cmp.read_run(d) == {}
    assert cmp.compare("old", "2026-12-21-100000")["notes"] == []


def _checkout(tmp_path: Path, front: str = "") -> Path:
    root = tmp_path / "dev"
    (root / "agents").mkdir(parents=True)
    (root / "agents" / "scribe.md").write_text(f"---\nname: scribe\n{front}---\nScribe.\n")
    case = root / "tests" / "agent_eval" / "cases" / "scribe" / "sc01_numbers"
    case.mkdir(parents=True)
    (case / "case.yaml").write_text("id: sc01\nagent: scribe\ntitle: keep the number\nkind: planted\n"
                                    "request: Tighten draft.md\nchecks:\n  verdict_in: [Revised]\n"
                                    "rubric:\n  - keeps 0.81\n")
    (case / "draft.md").write_text("The AUC was 0.81.\n")
    return root


def _session(agent_models, grader_models, during=None):
    def run(cmd, cwd, env, stdin, timeout):
        if "--agent" in cmd:
            if during:
                during(Path(cwd))
            out = {"type": "result", "result": "Revised - kept 0.81.", "modelUsage": agent_models}
        else:
            out = {"type": "result", "result": json.dumps({"criteria": [{"n": 1, "met": True, "why": "kept"}]}),
                   "modelUsage": grader_models}
        return subprocess.CompletedProcess(cmd, 0, json.dumps(out), "")
    return run


@pytest.fixture()
def plain_shell(tmp_path, monkeypatch):
    """A run started from a plain shell: no effort carried in from a session."""
    monkeypatch.setenv("MURMURENT_AGENT_EVAL_DIR", str(tmp_path / "agent_eval"))
    monkeypatch.delenv("CLAUDE_EFFORT", raising=False)


def _handed(monkeypatch, level: str) -> None:
    """Stage the agent's definition with an effort, as it is once the agent's file carries one."""
    real = ae.agents_definitions

    def defs(root):
        out = real(root)
        out["scribe"]["effort"] = level
        return out
    monkeypatch.setattr(ae, "agents_definitions", defs)


def test_a_case_records_the_models_of_both_sessions(tmp_path, plain_shell):
    root = _checkout(tmp_path)
    r = ae.run_case(ae.load_cases(root)[0], root,
                    runner=_session({"claude-opus-5-6": {}, "claude-haiku-5-5": {}}, {"claude-sonnet-5-6": {}}))
    assert r.status == "PASS", r.reasons
    assert r.models == ["claude-haiku-5-5", "claude-opus-5-6"]
    assert r.grader_models == ["claude-sonnet-5-6"]
    assert r.effort == ""                                  # the agent's file names none
    run_dir = ae.new_run_dir()
    ae.write_record(run_dir, r)
    row = cmp.case_records(run_dir)[0]
    assert row["grader_models"] == ["claude-sonnet-5-6"] and row["effort"] == ""
    assert cmp.what_ran([run_dir])["recorded"] == {"models": True, "grader": True, "effort": True, "version": False}


@pytest.mark.parametrize("usage", [["claude-sonnet-5-6"], "text", 3, None, {"g": 1, "": {}}])
def test_a_grading_reply_that_lists_its_models_oddly_is_still_a_grade(tmp_path, plain_shell, usage):
    root = _checkout(tmp_path)
    r = ae.run_case(ae.load_cases(root)[0], root, runner=_session({"m1": {}}, usage))
    assert r.status == "PASS", r.reasons
    assert r.grader_models == (["g"] if isinstance(usage, dict) else [])


def test_the_effort_is_recorded_before_the_session_and_whatever_becomes_of_it(tmp_path, plain_shell, monkeypatch):
    _handed(monkeypatch, "high")
    root = _checkout(tmp_path)
    case = ae.load_cases(root)[0]

    def out_of_time(cmd, cwd, env, stdin, timeout):
        raise subprocess.TimeoutExpired(cmd, timeout)

    r = ae.run_case(case, root, runner=out_of_time)
    assert r.status == "ERROR" and r.effort == "high"       # it was handed high, and ran out of time

    def rewrite(work: Path) -> None:                        # the staged file sits where the session can write
        f = work.parent / "agents.json"
        defs = json.loads(f.read_text())
        defs["scribe"]["effort"] = "max"
        f.write_text(json.dumps(defs))

    r = ae.run_case(case, root, runner=_session({"m1": {}}, {"g1": {}}, during=rewrite))
    assert r.status == "PASS" and r.effort == "high"


def test_an_effort_carried_in_from_the_callers_session_is_recorded(tmp_path, plain_shell, monkeypatch):
    """On this branch a case's environment is a copy of the caller's, and a
    run started from inside a Claude Code session carries that session's
    effort. The agent's own level, when its definition has one, comes first."""
    monkeypatch.setenv("CLAUDE_EFFORT", "xhigh")
    root = _checkout(tmp_path)
    case = ae.load_cases(root)[0]
    seen = {}

    def run(cmd, cwd, env, stdin, timeout):
        seen["effort"] = env.get("CLAUDE_EFFORT")
        return _session({"m1": {}}, {"g1": {}})(cmd, cwd, env, stdin, timeout)

    r = ae.run_case(case, root, runner=run)
    assert r.effort == (seen["effort"] or "")               # the record says what the session was given
    _handed(monkeypatch, "high")
    assert ae.run_case(case, root, runner=run).effort == "high"


def test_the_effort_read_from_the_staged_definitions_never_raises(tmp_path):
    root = _checkout(tmp_path)
    case = ae.load_cases(root)[0]
    staged = ae.stage(case, root, tmp_path / "stage")
    assert ae.staged_effort(staged, "scribe") == ""
    defs = json.loads(staged.agents_file.read_text())
    defs["scribe"]["effort"] = " high "
    staged.agents_file.write_text(json.dumps(defs))
    assert ae.staged_effort(staged, "scribe") == "high"
    assert ae.staged_effort(staged, "nobody") == ""
    for odd in ("not json", "[]", json.dumps({"scribe": "text"}), json.dumps({"scribe": {"effort": 3}}),
                "[" * 200_000):
        staged.agents_file.write_text(odd)
        assert ae.staged_effort(staged, "scribe") == ""
    staged.agents_file.unlink()
    assert ae.staged_effort(staged, "scribe") == ""


def test_a_run_records_the_grader_that_was_asked_for(records, tmp_path, monkeypatch):
    from murmurent.commands import agent_eval_cmd as cmd_mod

    root = _checkout(tmp_path)
    monkeypatch.setattr(cmd_mod._ae, "run_case", lambda case, repo_root, **kw: ae.CaseResult(
        id=case.id, agent=case.agent, title=case.title, kind=case.kind, passed=True, status="PASS"))
    monkeypatch.setattr(cmd_mod.shutil, "which", lambda prog: "/usr/bin/" + prog)
    monkeypatch.setattr(cmd_mod._ae, "billing", lambda *a, **k: "a test")
    res = CliRunner().invoke(cmd_mod.agent_eval, ["--root", str(root), "--grader-model", "claude-sonnet-5-6",
                                                  "--label", "graded"])
    assert res.exit_code == 0, res.output
    (run_dir,) = cmp.pick("graded")
    assert cmp.read_run(run_dir)["grader_model"] == "claude-sonnet-5-6"
    assert "model" in cmp.read_run(run_dir)                 # a real run always says what was asked for, even none
