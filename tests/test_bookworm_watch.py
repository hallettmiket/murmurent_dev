"""The bookworm's literature watch: its setting, its profile and its commands.

These checks were the lookout's research job until 2026-12; they moved with
the job, and what they assert did not change.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner

from murmurent.core import bookworm_watch as bw
from murmurent.core import watch as w


def _repo(tmp_path: Path, marker: dict | None = None) -> Path:
    repo = tmp_path / "liver_sc"
    repo.mkdir()
    (repo / ".murmurent.yaml").write_text(
        yaml.safe_dump({"murmurent": 1, "lab": "x", "agents": [], **(marker or {})}),
        encoding="utf-8")
    return repo


def _decide(repo: Path, marker: dict, machine=None, sensitivity="standard"):
    return bw.decide(repo, marker=marker, machine=machine, sensitivity=sensitivity)


def _profile(repo: Path, goals, approved_by="", approved="", stamp=True,
             name: str = w.PROFILE_FILENAME):
    body = {"approved_by": approved_by, "approved": approved, "goals": goals}
    if approved_by and stamp:
        body["approved_hash"] = w.searches_hash(
            [w.Goal(g.get("goal", ""), [s for s in g.get("searches", []) if s]) for g in goals])
    (repo / name).write_text(
        "---\n# keep this comment\n" + yaml.safe_dump(body) + "---\n\nnotes\n", encoding="utf-8")


GOAL = {"goal": "T-cell exhaustion in liver tumours",
        "searches": ["scRNA-seq hepatocellular carcinoma T cell exhaustion"]}
TODAY = dt.date.today().isoformat()


# --- the setting ---

def test_on_by_default_and_waiting(tmp_path):
    """On in every repository, and it searches nothing until a person has
    approved a profile."""
    d = _decide(_repo(tmp_path), {})
    assert not d.run and d.waiting and d.headline().startswith("WAIT watch")
    assert "no bookworm_watch.md yet" in d.reasons[-1]


def test_runs_once_a_person_approved(tmp_path):
    repo = _repo(tmp_path)
    _profile(repo, [GOAL])
    d = _decide(repo, {})
    assert d.waiting and not d.run and "not approved" in d.reasons[-1]
    _profile(repo, [GOAL], "@pi", TODAY)
    for marker in ({}, {"bookworm_watch": "on"}):
        d = _decide(repo, marker)
        assert d.run and not d.waiting and d.headline() == "RUN watch"


def test_off_is_stop_not_wait(tmp_path):
    repo = _repo(tmp_path)
    d = _decide(repo, {"bookworm_watch": "off"})
    assert not d.run and not d.waiting and d.headline().startswith("STOP watch")


def test_the_lookouts_setting_does_not_turn_it_on(tmp_path):
    assert not _decide(_repo(tmp_path), {"lookout": "on"}).run


def test_repo_off_stops(tmp_path):
    assert not _decide(_repo(tmp_path), {"bookworm_watch": {"enabled": "off"}}).run


def test_machine_off_wins_over_repo_on(tmp_path):
    d = _decide(_repo(tmp_path), {"bookworm_watch": "on"}, machine=False)
    assert not d.run and "this machine" in d.reasons[-1]


@pytest.mark.parametrize("tier", ["restricted", "protected", "unknown"])
def test_sensitive_project_needs_the_pi(tmp_path, tier):
    repo = _repo(tmp_path)
    _profile(repo, [GOAL], "@pi", TODAY)
    d = _decide(repo, {}, sensitivity=tier)
    assert not d.run and not d.waiting and d.headline().startswith("STOP")
    d = _decide(repo, {"bookworm_watch": {"enabled": "on", "sensitive_ok_by": "@pi"}},
                sensitivity=tier)
    assert d.run and any("@pi" in r for r in d.reasons)


def test_nonsense_setting_is_reported_and_stays_off(tmp_path):
    d = _decide(_repo(tmp_path), {"bookworm_watch": {"enabled": "maybe", "extra": 1}})
    assert not d.run and len(d.problems) == 2


def test_machine_setting_round_trip_keeps_the_lookouts(tmp_path):
    f = tmp_path / "machine.yaml"
    f.write_text("lookout: 'off'\n")
    assert bw.machine_setting(f) is None
    bw.set_machine_setting(False, f)
    assert bw.machine_setting(f) is False
    assert yaml.safe_load(f.read_text())["lookout"] == "off"


def test_unreadable_machine_file_counts_as_off(tmp_path):
    f = tmp_path / "machine.yaml"
    f.write_text("bookworm_watch: [unclosed\n")
    assert bw.machine_setting(f) is False


# --- the profile ---

def test_no_profile_is_none(tmp_path):
    assert w.read_profile(_repo(tmp_path)) is None


def test_unapproved_profile_is_not_ok(tmp_path):
    repo = _repo(tmp_path)
    _profile(repo, [GOAL])
    prof = w.read_profile(repo, private_words=set())
    assert not prof.ok and any("not approved" in p for p in prof.problems)
    assert any("murmurent bookworm watch approve" in p for p in prof.problems)


def test_approved_profile_is_ok(tmp_path):
    repo = _repo(tmp_path)
    _profile(repo, [GOAL], "@pi", TODAY)
    prof = w.read_profile(repo, private_words=set())
    assert prof.ok and prof.goals[0].searches == GOAL["searches"]


def test_the_older_file_name_is_still_read(tmp_path):
    repo = _repo(tmp_path)
    _profile(repo, [GOAL], "@pi", TODAY, name="lookout_profile.md")
    prof = w.read_profile(repo, private_words=set())
    assert prof.ok and prof.path.name == "lookout_profile.md"


def test_the_new_file_name_wins_over_the_older(tmp_path):
    repo = _repo(tmp_path)
    _profile(repo, [GOAL], "@pi", TODAY, name="lookout_profile.md")
    _profile(repo, [GOAL])
    prof = w.read_profile(repo, private_words=set())
    assert prof.path.name == w.PROFILE_FILENAME and not prof.ok


def test_too_many_goals_and_searches(tmp_path):
    repo = _repo(tmp_path)
    many = {"goal": "g", "searches": [f"s {i}" for i in range(w.MAX_SEARCHES_PER_GOAL + 1)]}
    _profile(repo, [GOAL] * w.MAX_GOALS + [many], "@pi", TODAY)
    problems = " ".join(w.read_profile(repo, private_words=set()).problems)
    assert "at most 5" in problems and f"at most {w.MAX_SEARCHES_PER_GOAL}" in problems


@pytest.mark.parametrize("search", [
    "liver_sc tumour cells", "liver sc tumour cells", "cells in ~/data/x", "see qc_3.py",
    "https://example.org", "patient P00123", "GSE123456 reanalysis", "x" * 200])
def test_search_naming_the_project_or_a_file_is_refused(tmp_path, search):
    repo = _repo(tmp_path)
    _profile(repo, [{"goal": "g", "searches": [search]}], "@pi", TODAY)
    prof = w.read_profile(repo, private_words={w._norm("liver_sc")})
    assert not prof.ok


@pytest.mark.parametrize("search", [
    "responders / non-responders hepatocellular carcinoma", "CD4+ T cells in HCC",
    "PD-L1 blockade scRNA-seq", "CA125 ovarian", "single-cell T/NK cells", "COVID-19 liver"])
def test_ordinary_searches_pass(search):
    assert w.search_problems(search, {w._norm("liver_sc")}) == []


def test_stale_profile_warns(tmp_path):
    repo = _repo(tmp_path)
    old = (dt.date.today() - dt.timedelta(days=w.PROFILE_STALE_DAYS + 5)).isoformat()
    _profile(repo, [GOAL], "@pi", old)
    prof = w.read_profile(repo, private_words=set())
    assert prof.ok and prof.warnings


def test_approve_stamps_and_keeps_comments(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    _profile(repo, [GOAL])
    monkeypatch.setattr(w, "_private_words", lambda _r: set())
    w.approve_profile(repo, "pi", today=dt.date(2026, 11, 30))
    text = (repo / w.PROFILE_FILENAME).read_text()
    assert "# keep this comment" in text and "notes" in text
    prof = w.read_profile(repo, private_words=set(), today=dt.date(2026, 11, 30))
    assert prof.ok and prof.approved_by == "@pi" and prof.approved == "2026-11-30"


def test_approve_refuses_a_broken_profile(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    _profile(repo, [{"goal": "g", "searches": []}])
    monkeypatch.setattr(w, "_private_words", lambda _r: set())
    with pytest.raises(ValueError):
        w.approve_profile(repo, "pi")


def test_template_parses_and_is_not_ready(tmp_path):
    repo = _repo(tmp_path)
    (repo / w.PROFILE_FILENAME).write_text(w.PROFILE_TEMPLATE)
    prof = w.read_profile(repo, private_words=set())
    assert prof is not None and not prof.ok


def test_editing_a_search_after_approval_undoes_it(tmp_path):
    repo = _repo(tmp_path)
    _profile(repo, [GOAL], "@pi", TODAY)
    f = repo / w.PROFILE_FILENAME
    f.write_text(f.read_text().replace("exhaustion", "exhaustion OR anything"))
    prof = w.read_profile(repo, private_words=set())
    assert not prof.ok and any("changed after approval" in p for p in prof.problems)


def test_hand_written_approval_is_not_enough(tmp_path):
    repo = _repo(tmp_path)
    _profile(repo, [GOAL], "@pi", TODAY, stamp=False)
    assert not w.read_profile(repo, private_words=set()).ok


# --- the commands ---

@pytest.fixture
def quiet(monkeypatch):
    """Keep the commands off this machine's own files and lab records."""
    monkeypatch.setattr(bw, "machine_setting", lambda path=None: None)
    monkeypatch.setattr(bw, "repo_sensitivity", lambda r, m=None, p=None: "standard")
    monkeypatch.setattr(w, "_private_words", lambda r: set())


def test_status_and_on_off_commands(tmp_path, quiet):
    from murmurent.commands.bookworm_cmd import watch_group
    repo = _repo(tmp_path)
    runner = CliRunner()
    r = runner.invoke(watch_group, ["status", str(repo)])
    assert r.exit_code == 3 and r.output.startswith("WAIT watch")
    assert "no bookworm_watch.md yet" in r.output
    _profile(repo, [GOAL], "@pi", TODAY)
    r = runner.invoke(watch_group, ["status", str(repo)])
    assert r.exit_code == 0 and r.output.startswith("RUN watch")
    r = runner.invoke(watch_group, ["off", str(repo)])
    assert r.exit_code == 0, r.output
    assert yaml.safe_load((repo / ".murmurent.yaml").read_text())["bookworm_watch"] == "off"
    r = runner.invoke(watch_group, ["status", str(repo)])
    assert r.exit_code == 1 and r.output.startswith("STOP watch")
    runner.invoke(watch_group, ["on", str(repo)])
    assert runner.invoke(watch_group, ["status", str(repo)]).exit_code == 0


def test_off_keeps_a_block_setting(tmp_path, quiet):
    from murmurent.commands.bookworm_cmd import watch_group
    repo = _repo(tmp_path, {"bookworm_watch": {"enabled": "on", "sensitive_ok_by": "@pi"}})
    CliRunner().invoke(watch_group, ["off", str(repo)])
    block = yaml.safe_load((repo / ".murmurent.yaml").read_text())["bookworm_watch"]
    assert block == {"enabled": "off", "sensitive_ok_by": "@pi"}


def test_searches_command_prints_only_an_approved_profile(tmp_path, quiet):
    from murmurent.commands.bookworm_cmd import watch_group
    repo = _repo(tmp_path, {"bookworm_watch": "on"})
    runner = CliRunner()
    _profile(repo, [GOAL])
    r = runner.invoke(watch_group, ["searches", str(repo)])
    assert r.exit_code == 1 and r.stdout == ""
    # Not on stderr either: a captured error must not carry a search.
    assert GOAL["searches"][0] not in r.stderr
    _profile(repo, [GOAL], "@pi", TODAY)
    r = runner.invoke(watch_group, ["searches", str(repo)])
    assert r.exit_code == 0 and r.stdout == f"1\t{GOAL['searches'][0]}\n"


def test_searches_command_prints_nothing_when_the_watch_is_off(tmp_path, quiet):
    from murmurent.commands.bookworm_cmd import watch_group
    repo = _repo(tmp_path, {"bookworm_watch": "off"})
    _profile(repo, [GOAL], "@pi", TODAY)
    r = CliRunner().invoke(watch_group, ["searches", str(repo)])
    assert r.exit_code == 1 and r.stdout == ""


def test_approve_refuses_without_a_terminal(tmp_path):
    from murmurent.commands.bookworm_cmd import watch_group
    repo = _repo(tmp_path)
    _profile(repo, [GOAL])
    r = CliRunner().invoke(watch_group, ["approve", str(repo)], input="y\n")
    assert r.exit_code != 0 and "terminal" in r.output
    assert "approved_hash" not in (repo / w.PROFILE_FILENAME).read_text()


def test_the_command_is_registered():
    from murmurent.cli import cli
    r = CliRunner().invoke(cli, ["bookworm", "watch", "--help"])
    assert r.exit_code == 0 and "approve" in r.output


def test_guard_installed_reads_the_settings_file(tmp_path):
    f = tmp_path / "settings.json"
    assert bw.guard_installed(f) is False
    f.write_text('{"hooks": {"PreToolUse": [{"hooks": [{"command": '
                 '"python -m murmurent.hooks.watch_approval_guard"}]}]}}')
    assert bw.guard_installed(f) is True


def test_status_says_when_the_guard_is_missing(tmp_path, quiet, monkeypatch):
    from murmurent.commands.bookworm_cmd import watch_group
    repo = _repo(tmp_path, {"bookworm_watch": "on"})
    monkeypatch.setattr(bw, "guard_installed", lambda settings_path=None: False)
    assert "murmurent install --hooks" in CliRunner().invoke(watch_group, ["status", str(repo)]).output
    monkeypatch.setattr(bw, "guard_installed", lambda settings_path=None: True)
    assert "install --hooks" not in CliRunner().invoke(watch_group, ["status", str(repo)]).output


def test_an_old_lookout_profile_waits_unless_the_watch_was_turned_on(tmp_path):
    repo = _repo(tmp_path)
    _profile(repo, [GOAL], "@pi", TODAY, name="lookout_profile.md")
    d = _decide(repo, {})
    assert d.waiting and not d.run and "rename it" in d.reasons[-1]
    assert _decide(repo, {"bookworm_watch": "on"}).run


def test_a_folder_with_no_marker_stops(tmp_path, monkeypatch):
    plain = tmp_path / "plain"
    plain.mkdir()
    _profile(plain, [GOAL], "@pi", TODAY)
    monkeypatch.setattr(bw, "machine_setting", lambda path=None: None)
    d = bw.decide(plain, sensitivity="standard")
    assert not d.run and not d.waiting and "murmurent-ready" in d.reasons[-1]
