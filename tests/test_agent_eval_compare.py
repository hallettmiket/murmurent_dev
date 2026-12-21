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
