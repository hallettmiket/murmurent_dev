"""The lookout's setting, its three jobs, the sensitivity gate and the research profile."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner

from murmurent.core import lookout as lk


def _research_repo(tmp_path: Path, marker: dict | None = None) -> Path:
    repo = tmp_path / "liver_sc"
    repo.mkdir()
    (repo / ".murmurent.yaml").write_text(
        yaml.safe_dump({"murmurent": 1, "lab": "x", "agents": [], **(marker or {})}),
        encoding="utf-8")
    return repo


def _dev_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "murmurent_dev"
    (repo / "agents").mkdir(parents=True)
    (repo / "docs").mkdir()
    (repo / "agents" / "lookout.md").write_text("x")
    (repo / "docs" / "watch.md").write_text("x")
    return repo


def _decide(repo: Path, marker: dict, machine=None, sensitivity="standard"):
    return lk.decide(repo, marker=marker, machine=machine, sensitivity=sensitivity)


# --- the setting ---

@pytest.mark.parametrize("raw,expected", [
    (None, None), ("off", False), ("on", True), (False, False), (True, True),
    ({"enabled": "off"}, False), ({"mode": "research"}, None),
])
def test_parse_setting_enabled(raw, expected):
    assert lk.parse_setting(raw)[0] is expected


def test_parse_setting_reports_nonsense():
    _, mode, _, problems = lk.parse_setting({"mode": "spy", "colour": "red"})
    assert mode == ""
    assert any("spy" in p for p in problems) and any("colour" in p for p in problems)


def test_dev_repo_is_on_by_default(tmp_path):
    d = _decide(_dev_repo(tmp_path), {"lookout": {"mode": "dev"}})
    assert d.run and d.mode == "dev"


def test_release_copy_is_never_dev(tmp_path):
    """The release ships agents/ and docs/watch.md but not the marker."""
    d = _decide(_dev_repo(tmp_path), {})
    assert d.mode == "release" and not d.run


def test_this_repository_declares_dev():
    repo = Path(__file__).resolve().parents[1]
    d = _decide(repo, yaml.safe_load((repo / ".murmurent.yaml").read_text()))
    assert d.mode == "dev" and d.run


def test_research_repo_is_off_by_default(tmp_path):
    d = _decide(_research_repo(tmp_path), {})
    assert not d.run and d.mode == "research"
    assert "off by default" in d.reasons[-1]


def test_research_repo_runs_when_turned_on(tmp_path):
    d = _decide(_research_repo(tmp_path), {"lookout": "on"})
    assert d.run and d.mode == "research"


def test_repo_off_stops_even_the_dev_repo(tmp_path):
    assert not _decide(_dev_repo(tmp_path), {"lookout": {"mode": "dev", "enabled": "off"}}).run


def test_machine_off_wins_over_repo_on(tmp_path):
    d = _decide(_research_repo(tmp_path), {"lookout": "on"}, machine=False)
    assert not d.run and "this machine" in d.reasons[-1]


def test_marker_mode_overrides_detection(tmp_path):
    d = _decide(_dev_repo(tmp_path), {"lookout": {"mode": "research", "enabled": "on"}})
    assert d.mode == "research" and d.run


@pytest.mark.parametrize("tier", ["restricted", "protected"])
def test_sensitive_project_needs_the_pi(tmp_path, tier):
    repo = _research_repo(tmp_path)
    assert not _decide(repo, {"lookout": "on"}, sensitivity=tier).run
    d = _decide(repo, {"lookout": {"enabled": "on", "sensitive_ok_by": "@pi"}}, sensitivity=tier)
    assert d.run and any("@pi" in r for r in d.reasons)


def test_machine_setting_round_trip(tmp_path):
    f = tmp_path / "machine.yaml"
    f.write_text("project_layout: flat\n")
    assert lk.machine_setting(f) is None
    lk.set_machine_setting(False, f)
    assert lk.machine_setting(f) is False
    assert yaml.safe_load(f.read_text())["project_layout"] == "flat"


# --- the profile ---

def _profile(repo: Path, goals, approved_by="", approved=""):
    body = {"approved_by": approved_by, "approved": approved, "goals": goals}
    (repo / lk.PROFILE_FILENAME).write_text(
        "---\n# keep this comment\n" + yaml.safe_dump(body) + "---\n\nnotes\n", encoding="utf-8")


GOAL = {"goal": "T-cell exhaustion in liver tumours",
        "searches": ["scRNA-seq hepatocellular carcinoma T cell exhaustion"]}


def test_no_profile_is_none(tmp_path):
    assert lk.read_profile(_research_repo(tmp_path)) is None


def test_unapproved_profile_is_not_ok(tmp_path):
    repo = _research_repo(tmp_path)
    _profile(repo, [GOAL])
    prof = lk.read_profile(repo, private_words=set())
    assert not prof.ok and any("not approved" in p for p in prof.problems)


def test_approved_profile_is_ok(tmp_path):
    repo = _research_repo(tmp_path)
    _profile(repo, [GOAL], "@pi", dt.date.today().isoformat())
    prof = lk.read_profile(repo, private_words=set())
    assert prof.ok and prof.goals[0].searches == GOAL["searches"]


def test_too_many_goals_and_searches(tmp_path):
    repo = _research_repo(tmp_path)
    many = {"goal": "g", "searches": [f"s {i}" for i in range(lk.MAX_SEARCHES_PER_GOAL + 1)]}
    _profile(repo, [GOAL] * lk.MAX_GOALS + [many], "@pi", dt.date.today().isoformat())
    problems = " ".join(lk.read_profile(repo, private_words=set()).problems)
    assert "at most 5" in problems and f"at most {lk.MAX_SEARCHES_PER_GOAL}" in problems


@pytest.mark.parametrize("search", ["liver_sc tumour cells", "cells in ~/data/x", "see qc_3.py"])
def test_search_naming_the_project_or_a_file_is_refused(tmp_path, search):
    repo = _research_repo(tmp_path)
    _profile(repo, [{"goal": "g", "searches": [search]}], "@pi", dt.date.today().isoformat())
    prof = lk.read_profile(repo, private_words={"liver_sc"})
    assert not prof.ok


def test_stale_profile_warns(tmp_path):
    repo = _research_repo(tmp_path)
    old = (dt.date.today() - dt.timedelta(days=lk.PROFILE_STALE_DAYS + 5)).isoformat()
    _profile(repo, [GOAL], "@pi", old)
    prof = lk.read_profile(repo, private_words=set())
    assert prof.ok and prof.warnings


def test_approve_stamps_and_keeps_comments(tmp_path, monkeypatch):
    repo = _research_repo(tmp_path)
    _profile(repo, [GOAL])
    monkeypatch.setattr(lk, "_private_words", lambda _r: set())
    lk.approve_profile(repo, "pi", today=dt.date(2026, 11, 30))
    text = (repo / lk.PROFILE_FILENAME).read_text()
    assert "# keep this comment" in text and "notes" in text
    prof = lk.read_profile(repo, private_words=set(), today=dt.date(2026, 11, 30))
    assert prof.ok and prof.approved_by == "@pi" and prof.approved == "2026-11-30"


def test_approve_refuses_a_broken_profile(tmp_path, monkeypatch):
    repo = _research_repo(tmp_path)
    _profile(repo, [{"goal": "g", "searches": []}])
    monkeypatch.setattr(lk, "_private_words", lambda _r: set())
    with pytest.raises(ValueError):
        lk.approve_profile(repo, "pi")


def test_template_parses_and_is_not_ready(tmp_path):
    repo = _research_repo(tmp_path)
    (repo / lk.PROFILE_FILENAME).write_text(lk.PROFILE_TEMPLATE)
    prof = lk.read_profile(repo, private_words=set())
    assert prof is not None and not prof.ok


# --- the command ---

def test_status_and_on_off_commands(tmp_path, monkeypatch):
    from murmurent.commands.lookout_cmd import lookout_group
    repo = _research_repo(tmp_path)
    monkeypatch.setattr(lk, "machine_setting", lambda path=None: None)
    monkeypatch.setattr(lk, "repo_sensitivity", lambda r, m=None: "standard")
    runner = CliRunner()
    r = runner.invoke(lookout_group, ["status", str(repo)])
    assert r.exit_code == 1 and r.output.startswith("STOP research")
    r = runner.invoke(lookout_group, ["on", str(repo)])
    assert r.exit_code == 0, r.output
    assert yaml.safe_load((repo / ".murmurent.yaml").read_text())["lookout"] == "on"
    r = runner.invoke(lookout_group, ["status", str(repo)])
    assert r.exit_code == 0 and r.output.startswith("RUN research")
    assert "no lookout_profile.md yet" in r.output
    runner.invoke(lookout_group, ["off", str(repo)])
    assert runner.invoke(lookout_group, ["status", str(repo)]).exit_code == 1


def test_off_keeps_a_block_setting(tmp_path, monkeypatch):
    from murmurent.commands.lookout_cmd import lookout_group
    repo = _research_repo(tmp_path, {"lookout": {"enabled": "on", "sensitive_ok_by": "@pi"}})
    monkeypatch.setattr(lk, "machine_setting", lambda path=None: None)
    CliRunner().invoke(lookout_group, ["off", str(repo)])
    block = yaml.safe_load((repo / ".murmurent.yaml").read_text())["lookout"]
    assert block == {"enabled": "off", "sensitive_ok_by": "@pi"}
