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

def _profile(repo: Path, goals, approved_by="", approved="", stamp=True):
    body = {"approved_by": approved_by, "approved": approved, "goals": goals}
    if approved_by and stamp:
        body["approved_hash"] = lk.searches_hash(
            [lk.Goal(g.get("goal", ""), [s for s in g.get("searches", []) if s]) for g in goals])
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


@pytest.mark.parametrize("search", [
    "liver_sc tumour cells", "liver sc tumour cells", "cells in ~/data/x", "see qc_3.py",
    "https://example.org", "patient P00123", "GSE123456 reanalysis", "x" * 200])
def test_search_naming_the_project_or_a_file_is_refused(tmp_path, search):
    repo = _research_repo(tmp_path)
    _profile(repo, [{"goal": "g", "searches": [search]}], "@pi", dt.date.today().isoformat())
    prof = lk.read_profile(repo, private_words={lk._norm("liver_sc")})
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
    monkeypatch.setattr(lk, "repo_sensitivity", lambda r, m=None, p=None: "standard")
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


@pytest.mark.parametrize("search", [
    "responders / non-responders hepatocellular carcinoma", "CD4+ T cells in HCC",
    "PD-L1 blockade scRNA-seq", "CA125 ovarian", "single-cell T/NK cells", "COVID-19 liver"])
def test_ordinary_searches_pass(search):
    assert lk.search_problems(search, {lk._norm("liver_sc")}) == []


def test_editing_a_search_after_approval_undoes_it(tmp_path):
    repo = _research_repo(tmp_path)
    _profile(repo, [GOAL], "@pi", dt.date.today().isoformat())
    f = repo / lk.PROFILE_FILENAME
    f.write_text(f.read_text().replace("exhaustion", "exhaustion OR anything"))
    prof = lk.read_profile(repo, private_words=set())
    assert not prof.ok and any("changed after approval" in p for p in prof.problems)


def test_hand_written_approval_is_not_enough(tmp_path):
    repo = _research_repo(tmp_path)
    _profile(repo, [GOAL], "@pi", dt.date.today().isoformat(), stamp=False)
    assert not lk.read_profile(repo, private_words=set()).ok


def test_unreadable_machine_file_counts_as_off(tmp_path):
    f = tmp_path / "machine.yaml"
    f.write_text("lookout: [unclosed\n")
    assert lk.machine_setting(f) is False


def test_unknown_sensitivity_stops(tmp_path):
    d = _decide(_research_repo(tmp_path), {"lookout": "on"}, sensitivity="unknown")
    assert not d.run and "could not be read" in d.reasons[-1]


def test_dev_job_is_gated_by_sensitivity_too(tmp_path):
    d = _decide(_dev_repo(tmp_path), {"lookout": {"mode": "dev"}}, sensitivity="protected")
    assert not d.run


def test_searches_command_prints_only_an_approved_profile(tmp_path, monkeypatch):
    from murmurent.commands.lookout_cmd import lookout_group
    repo = _research_repo(tmp_path, {"lookout": "on"})
    monkeypatch.setattr(lk, "machine_setting", lambda path=None: None)
    monkeypatch.setattr(lk, "repo_sensitivity", lambda r, m=None, p=None: "standard")
    monkeypatch.setattr(lk, "_private_words", lambda r: set())
    runner = CliRunner()
    _profile(repo, [GOAL])
    r = runner.invoke(lookout_group, ["searches", str(repo)])
    assert r.exit_code == 1 and GOAL["searches"][0] not in r.stdout
    _profile(repo, [GOAL], "@pi", dt.date.today().isoformat())
    r = runner.invoke(lookout_group, ["searches", str(repo)])
    assert r.exit_code == 0 and r.stdout == f"1\t{GOAL['searches'][0]}\n"


def test_approve_refuses_without_a_terminal(tmp_path, monkeypatch):
    from murmurent.commands.lookout_cmd import lookout_group
    repo = _research_repo(tmp_path)
    _profile(repo, [GOAL])
    r = CliRunner().invoke(lookout_group, ["approve", str(repo)], input="y\n")
    assert r.exit_code != 0 and "terminal" in r.output
    assert "approved_hash" not in (repo / lk.PROFILE_FILENAME).read_text()


# --- the dashboard ---

def test_dashboard_state_none_without_a_marker(tmp_path):
    plain = tmp_path / "plain"
    plain.mkdir()
    assert lk.dashboard_state(plain, machine=None, projects=[]) is None


def test_dashboard_state_research_off_is_not_asked(tmp_path):
    s = lk.dashboard_state(_research_repo(tmp_path), machine=None, projects=[])
    assert s["asked"] is False and s["run"] is False and s["job"] == "research"


def test_dashboard_state_research_on_needs_a_profile(tmp_path):
    repo = _research_repo(tmp_path, {"lookout": "on"})
    s = lk.dashboard_state(repo, machine=None, projects=[])
    assert s["asked"] and s["run"] and s["profile"] == "none"


def test_dashboard_state_research_on_with_profile(tmp_path, monkeypatch):
    repo = _research_repo(tmp_path, {"lookout": "on"})
    monkeypatch.setattr(lk, "_private_words", lambda r: set())
    _profile(repo, [GOAL], "@pi", dt.date.today().isoformat())
    s = lk.dashboard_state(repo, machine=None, projects=[])
    assert s["profile"] == "approved" and "@pi" in s["profile_detail"]


def test_dashboard_state_stopped_by_this_computer(tmp_path):
    s = lk.dashboard_state(_research_repo(tmp_path, {"lookout": "on"}), machine=False, projects=[])
    assert s["asked"] and not s["run"] and "this machine" in s["why"]


def test_dashboard_state_dev_is_asked_by_default(tmp_path):
    repo = _dev_repo(tmp_path)
    (repo / ".murmurent.yaml").write_text("murmurent: 1\nlookout:\n  mode: dev\n")
    s = lk.dashboard_state(repo, machine=None, projects=[])
    assert s["asked"] and s["run"] and s["job"] == "dev"


def test_inventory_endpoint_carries_lookout_state(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from murmurent.core import repo_inventory as inv
    from murmurent.dashboard.server import create_app

    monkeypatch.setenv("MURMURENT_LAB_MGMT_REPO", str(tmp_path / "lab-mgmt"))
    monkeypatch.setenv("MURMURENT_HOSTS_FILE", str(tmp_path / "hosts.yaml"))
    monkeypatch.setattr(lk, "machine_setting", lambda path=None: None)
    on = _research_repo(tmp_path, {"lookout": "on"})
    off = tmp_path / "other"
    off.mkdir()
    (off / ".murmurent.yaml").write_text("murmurent: 1\n")
    report = tmp_path / "report.yaml"
    clone = lambda p, ready: {"host": "local", "path": str(p), "is_murmurent_ready": ready}
    report.write_text(yaml.safe_dump({"rows": [
        {"name": "liver_sc", "clones": [clone(on, True)]},
        {"name": "other", "clones": [clone(off, True)]},
        {"name": "plain", "clones": [clone(tmp_path, False)]},
    ]}))
    monkeypatch.setattr(inv, "latest_report_path", lambda: report)
    body = TestClient(create_app()).get("/api/inventory/repos").json()
    by_name = {r["name"]: r["clones"][0] for r in body["rows"]}
    assert by_name["liver_sc"]["lookout"]["asked"] is True
    assert by_name["other"]["lookout"]["asked"] is False
    assert "lookout" not in by_name["plain"]


# --- recent reports, for the dashboard's "What the lookout found" panel -----

_DEV_BODY = """**Found 2 worth a look.** Best: a cheap way to read curves (`agents/blacksmith.md`).

Scheduled run.

| # | Item | Label | Effort | Source |
|---|---|---|---|---|
| 1 | A **low-cost** method to read curves | consider | small | arXiv |
| 2 | Memory repair | WATCH | medium | arXiv |

### 1. A low-cost method
| not | an | index |
"""

_VIDEO_COMMENT = """**Video channels, read 2026-11-30**

| # | Item | Label | Effort | Source |
|---|---|---|---|---|
| V1 | A stop-and-say rule | CONSIDER | small | YouTube: someone |

Videos read: abc
"""


def test_summarise_report_reads_headline_table_and_video_comment():
    s = lk.summarise_report({
        "number": 373, "url": "https://github.com/o/r/issues/373",
        "createdAt": "2026-11-30T12:11:48Z",
        "title": "Lookout: 2026-11-30: Found 2 worth a look, best: x",
        "body": _DEV_BODY, "comments": [{"body": "thanks"}, {"body": _VIDEO_COMMENT}],
    })
    assert s["date"] == "2026-11-30" and s["number"] == 373
    assert s["headline"].startswith("Found 2 worth a look. Best: a cheap way")
    assert "`" not in s["headline"] and "**" not in s["headline"]
    assert [i["n"] for i in s["items"]] == ["1", "2", "V1"]
    assert s["items"][0] == {"n": "1", "name": "A low-cost method to read curves",
                             "label": "CONSIDER", "extra": "small"}
    assert s["comments"] == 2 and s["more_items"] == 0


def test_summarise_report_falls_back_to_the_title():
    # A research issue's title carries counts only; a body without the
    # usual shape still gives a line, and no items.
    s = lk.summarise_report({"number": 4, "title": "Lookout: 2026-11-30: 3 papers for 2 goals",
                             "body": "something else entirely", "comments": []})
    assert s["headline"] == "3 papers for 2 goals"
    assert s["items"] == []


def test_summarise_report_caps_the_items():
    rows = "\n".join(f"| {n} | item {n} | WATCH | small | arXiv |" for n in range(1, 13))
    body = "| # | Item | Label | Effort | Source |\n|---|---|---|---|---|\n" + rows
    s = lk.summarise_report({"number": 1, "title": "t", "body": body})
    assert len(s["items"]) == lk.ITEMS_SHOWN and s["more_items"] == 2


class _Done:
    def __init__(self, returncode=0, stdout="", stderr=""):
        self.returncode, self.stdout, self.stderr = returncode, stdout, stderr


def _runner(remote="git@github.com:owner/proj.git", gh=None, gh_raises=None):
    calls = []

    def run(cmd, **kw):
        calls.append(cmd)
        if cmd[0] == "git":
            return _Done(0, remote + "\n") if remote else _Done(2, "", "no such remote")
        if gh_raises:
            raise gh_raises
        return gh if gh is not None else _Done(0, "[]")
    run.calls = calls
    return run


def test_recent_reports_reads_newest_first_with_one_gh_call(tmp_path):
    import json
    issues = [
        {"number": 1, "createdAt": "2026-11-20T00:00:00Z", "title": "Lookout: 2026-11-20: old",
         "url": "u1", "body": "", "comments": []},
        {"number": 2, "createdAt": "2026-11-30T00:00:00Z", "title": "t", "url": "u2",
         "body": _DEV_BODY, "comments": []},
    ]
    run = _runner(gh=_Done(0, json.dumps(issues)))
    out = lk.recent_reports(tmp_path, runner=run)
    assert out["slug"] == "owner/proj" and out["error"] == ""
    assert "label%3Alookout" in out["issues_url"]
    assert [r["number"] for r in out["reports"]] == [2, 1]
    gh_calls = [c for c in run.calls if c[0] == "gh"]
    assert len(gh_calls) == 1 and "--repo" in gh_calls[0] and "owner/proj" in gh_calls[0]


@pytest.mark.parametrize("remote, slug", [
    ("https://github.com/owner/proj.git", "owner/proj"),
    ("https://github.com/owner/proj", "owner/proj"),
    ("ssh://git@github.com/owner/proj.git", "owner/proj"),
    ("git@gitlab.com:owner/proj.git", None),
])
def test_github_slug(tmp_path, remote, slug):
    assert lk.github_slug(tmp_path, runner=_runner(remote=remote)) == slug


def test_recent_reports_never_raises(tmp_path):
    out = lk.recent_reports(tmp_path, runner=_runner(remote=None))
    assert out["reports"] == [] and "no GitHub remote" in out["error"]
    out = lk.recent_reports(tmp_path, runner=_runner(gh_raises=FileNotFoundError()))
    assert "not installed" in out["error"] and out["issues_url"]
    out = lk.recent_reports(tmp_path, runner=_runner(gh=_Done(1, "", "HTTP 401: bad credentials")))
    assert out["error"].endswith("HTTP 401: bad credentials")
    out = lk.recent_reports(tmp_path, runner=_runner(gh=_Done(0, "not json")))
    assert out["reports"] == [] and out["error"]


def test_reports_endpoint_reads_repos_where_the_lookout_is_asked(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from murmurent.core import repo_inventory as inv
    from murmurent.dashboard.server import create_app

    monkeypatch.setenv("MURMURENT_LAB_MGMT_REPO", str(tmp_path / "lab-mgmt"))
    monkeypatch.setenv("MURMURENT_HOSTS_FILE", str(tmp_path / "hosts.yaml"))
    # This computer's switch is off: the repository still asks, so its
    # reports (filed from the cloud) are still shown.
    monkeypatch.setattr(lk, "machine_setting", lambda path=None: False)
    on = _research_repo(tmp_path, {"lookout": "on"})
    off = tmp_path / "other"
    off.mkdir()
    (off / ".murmurent.yaml").write_text("murmurent: 1\n")
    report = tmp_path / "report.yaml"
    clone = lambda p: {"host": "local", "path": str(p), "is_murmurent_ready": True}
    report.write_text(yaml.safe_dump({"rows": [
        {"name": "liver_sc", "clones": [clone(on)]},
        {"name": "other", "clones": [clone(off)]},
    ]}))
    monkeypatch.setattr(inv, "latest_report_path", lambda: report)
    seen = []
    monkeypatch.setattr(lk, "recent_reports",
                        lambda p, **kw: seen.append(Path(p)) or
                        {"repo": Path(p).name, "path": str(p), "slug": "", "issues_url": "",
                         "reports": [], "error": "no GitHub remote"})
    client = TestClient(create_app())
    body = client.get("/api/lookout/reports").json()
    assert [r["path"] for r in body["repos"]] == [str(on)]
    assert body["from_cache"] is False
    assert client.get("/api/lookout/reports").json()["from_cache"] is True
    assert client.get("/api/lookout/reports?refresh=true").json()["from_cache"] is False
    assert seen == [on, on]
