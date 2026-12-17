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


def _research_repo_at(tmp_path: Path, marker: dict) -> Path:
    """A research repository in a folder of its own, so one test can make several."""
    sub = tmp_path / f"r{abs(hash(str(marker)))}"
    sub.mkdir()
    return _research_repo(sub, marker)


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
    assert d.mode == "watch" and not d.run


def test_this_repository_declares_dev():
    repo = Path(__file__).resolve().parents[1]
    d = _decide(repo, yaml.safe_load((repo / ".murmurent.yaml").read_text()))
    assert d.mode == "dev" and d.run


def test_repo_off_stops_even_the_dev_repo(tmp_path):
    assert not _decide(_dev_repo(tmp_path), {"lookout": {"mode": "dev", "enabled": "off"}}).run


def test_machine_setting_round_trip(tmp_path):
    f = tmp_path / "machine.yaml"
    f.write_text("project_layout: flat\n")
    assert lk.machine_setting(f) is None
    lk.set_machine_setting(False, f)
    assert lk.machine_setting(f) is False
    assert yaml.safe_load(f.read_text())["project_layout"] == "flat"


# --- the command ---

def test_off_keeps_a_block_setting(tmp_path, monkeypatch):
    from murmurent.commands.lookout_cmd import lookout_group
    repo = _research_repo(tmp_path, {"lookout": {"enabled": "on", "sensitive_ok_by": "@pi"}})
    monkeypatch.setattr(lk, "machine_setting", lambda path=None: None)
    CliRunner().invoke(lookout_group, ["off", str(repo)])
    block = yaml.safe_load((repo / ".murmurent.yaml").read_text())["lookout"]
    assert block == {"enabled": "off", "sensitive_ok_by": "@pi"}


def test_unreadable_machine_file_counts_as_off(tmp_path):
    f = tmp_path / "machine.yaml"
    f.write_text("lookout: [unclosed\n")
    assert lk.machine_setting(f) is False


def test_dev_job_is_gated_by_sensitivity_too(tmp_path):
    d = _decide(_dev_repo(tmp_path), {"lookout": {"mode": "dev"}}, sensitivity="protected")
    assert not d.run


def test_any_other_repo_is_on_and_waiting(tmp_path):
    """One job everywhere: on by default, reading nothing until a person has
    approved a list. The old job names in a marker are read as the one job."""
    for marker in ({}, {"lookout": "on"}, {"lookout": {"mode": "research", "enabled": "on"}},
                   {"lookout": {"mode": "release"}}):
        repo = _research_repo_at(tmp_path, marker)
        d = _decide(repo, marker)
        assert d.mode == "watch" and d.waiting and not d.run and not d.problems
        assert d.headline().startswith("WAIT watch: waiting: no lookout_watch.md")
        _write_list(repo)
        assert "not approved" in _decide(repo, marker).headline()
        lk.approve_list(repo, "pi")
        d = _decide(repo, marker)
        assert d.run and not d.waiting and d.headline() == "RUN watch"


@pytest.mark.parametrize("tier", ["restricted", "protected", "unknown"])
def test_sensitivity_stops_before_waiting(tmp_path, tier):
    d = _decide(_research_repo(tmp_path), {}, sensitivity=tier)
    assert not d.run and not d.waiting and d.headline().startswith("STOP watch")


def test_off_is_stop_not_wait(tmp_path):
    d = _decide(_research_repo(tmp_path), {"lookout": "off"})
    assert not d.run and not d.waiting and d.headline().startswith("STOP watch")


def test_machine_off_stops_the_dev_repo(tmp_path):
    d = _decide(_dev_repo(tmp_path), {"lookout": {"mode": "dev"}}, machine=False)
    assert not d.run and "this machine" in d.reasons[-1]


@pytest.mark.parametrize("tier", ["restricted", "protected", "unknown"])
def test_sensitive_dev_repo_needs_the_pi(tmp_path, tier):
    repo = _dev_repo(tmp_path)
    assert not _decide(repo, {"lookout": {"mode": "dev"}}, sensitivity=tier).run
    d = _decide(repo, {"lookout": {"mode": "dev", "sensitive_ok_by": "@pi"}}, sensitivity=tier)
    assert d.run and any("@pi" in r for r in d.reasons)


def test_status_and_on_off_commands(tmp_path, monkeypatch):
    from murmurent.commands.lookout_cmd import lookout_group
    repo = _dev_repo(tmp_path)
    (repo / ".murmurent.yaml").write_text("murmurent: 1\nlookout:\n  mode: dev\n")
    monkeypatch.setattr(lk, "machine_setting", lambda path=None: None)
    monkeypatch.setattr(lk, "repo_sensitivity", lambda r, m=None, p=None: "standard")
    runner = CliRunner()
    r = runner.invoke(lookout_group, ["status", str(repo)])
    assert r.exit_code == 0 and r.output.startswith("RUN dev")
    r = runner.invoke(lookout_group, ["off", str(repo)])
    assert r.exit_code == 0, r.output
    assert yaml.safe_load((repo / ".murmurent.yaml").read_text())["lookout"] == {
        "mode": "dev", "enabled": "off"}
    assert runner.invoke(lookout_group, ["status", str(repo)]).exit_code == 1
    runner.invoke(lookout_group, ["on", str(repo)])
    assert runner.invoke(lookout_group, ["status", str(repo)]).exit_code == 0


@pytest.mark.parametrize("name", ["profile", "searches"])
def test_profile_commands_moved_to_the_bookworm(tmp_path, name):
    """The old commands print nothing on stdout (so nothing can be taken for a
    search), say where they went, and fail."""
    from murmurent.commands.lookout_cmd import lookout_group
    r = CliRunner().invoke(lookout_group, [name, str(_research_repo(tmp_path))])
    assert r.exit_code == 1 and r.stdout == ""
    assert f"murmurent bookworm watch {name}" in r.stderr


def test_dashboard_state_reports_the_list(tmp_path):
    repo = _research_repo(tmp_path, {"lookout": "on"})
    s = lk.dashboard_state(repo, machine=None, projects=[])
    assert s["asked"] and s["waiting"] and not s["run"] and not s["reports"]
    assert s["job"] == "watch" and s["profile"] == "none"
    _write_list(repo)
    assert lk.dashboard_state(repo, machine=None, projects=[])["profile"] == "not ready"
    lk.approve_list(repo, "pi")
    s = lk.dashboard_state(repo, machine=None, projects=[])
    assert s["profile"] == "approved" and "@pi" in s["profile_detail"]
    assert s["run"] and s["reports"] and not s["waiting"]


# --- the dashboard ---

def test_dashboard_state_none_without_a_marker(tmp_path):
    plain = tmp_path / "plain"
    plain.mkdir()
    assert lk.dashboard_state(plain, machine=None, projects=[]) is None


def test_dashboard_state_research_off_is_not_asked(tmp_path):
    s = lk.dashboard_state(_research_repo(tmp_path, {"lookout": "off"}), machine=None,
                           projects=[])
    assert s["asked"] is False and s["run"] is False and s["job"] == "watch"
    assert s["waiting"] is False and s["reports"] is False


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
    (off / ".murmurent.yaml").write_text("murmurent: 1\nlookout: off\n")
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


def test_recent_reports_reads_newest_first_with_two_gh_calls(tmp_path):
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
    assert len(gh_calls) == 2 and "--repo" in gh_calls[0] and "owner/proj" in gh_calls[0]
    assert gh_calls[1][1:3] == ["api", "graphql"]       # the Lookout discussions, if any


def test_recent_reports_adds_lookout_discussions(tmp_path):
    import json
    issues = [{"number": 404, "createdAt": "2026-12-14T00:00:00Z", "title": "Lookout: old",
               "url": "u404", "body": "", "comments": []}]
    disc = {"data": {"repository": {
        "hasDiscussionsEnabled": True,
        "discussionCategories": {"nodes": [{"id": "C1", "name": "Lookout", "slug": "lookout"},
                                           {"id": "C2", "name": "General", "slug": "general"}]},
        "discussions": {"nodes": [
            {"number": 5, "title": "Lookout: new", "url": "d5", "createdAt": "2026-12-18T00:00:00Z",
             "body": "", "category": {"id": "C1"}, "comments": {"totalCount": 1}},
            {"number": 6, "title": "chat", "url": "d6", "createdAt": "2026-12-19T00:00:00Z",
             "body": "", "category": {"id": "C2"}, "comments": {"totalCount": 0}}]}}}}

    class Run:
        calls = []

        def __call__(self, cmd, **kw):
            self.calls.append(cmd)
            if cmd[:2] == ["git", "remote"] or cmd[:3] == ["git", "-C", str(tmp_path)]:
                return _Done(0, "https://github.com/owner/proj.git")
            if cmd[1:3] == ["api", "graphql"]:
                return _Done(0, json.dumps(disc))
            if cmd[0] == "gh":
                return _Done(0, json.dumps(issues))
            return _Done(0, "https://github.com/owner/proj.git")

    out = lk.recent_reports(tmp_path, runner=Run())
    assert [r["number"] for r in out["reports"]] == [5, 404]
    assert out["issues_url"].endswith("/discussions/categories/lookout")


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
    _write_list(on)
    lk.approve_list(on, "pi")
    off = tmp_path / "other"          # on by default, but no approved list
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


# --- the repository's own watch list ---

GOOD_LIST = """---
approved_by: ''
approved: ''
approved_hash: ''
about: serves open models to the lab
sources:
  - name: vLLM releases
    page: 'https://github.com/vllm-project/vllm/releases'
    read: release notes
videos:
  - channel: Some Channel
    id: UCabcdefghijklmnopqrstuv
searches:
  - open-weight coding model release
---
notes
"""


def _write_list(repo: Path, text: str = GOOD_LIST) -> Path:
    f = repo / lk.LIST_FILENAME
    f.write_text(text)
    return f


def test_template_is_not_ready_and_holds_nothing():
    import tempfile
    d = Path(tempfile.mkdtemp())
    _write_list(d, lk.LIST_TEMPLATE)
    wl = lk.read_list(d, private_words=set())
    assert not wl.ok and not wl.sources and any("nothing to read" in p for p in wl.problems)


def test_list_needs_approval_then_reads(tmp_path):
    repo = _research_repo(tmp_path, {"lookout": "on"})
    assert lk.read_list(repo) is None
    _write_list(repo)
    wl = lk.read_list(repo)
    assert wl.problems == [f"not approved yet ({lk.APPROVE})"]
    lk.approve_list(repo, "@pi", today=dt.date(2026, 12, 5))
    wl = lk.read_list(repo, today=dt.date(2026, 12, 6))
    assert wl.ok and wl.approved_by == "@pi" and not wl.warnings
    assert "notes" in (repo / lk.LIST_FILENAME).read_text()
    assert lk.read_list(repo, today=dt.date(2027, 6, 1)).warnings


@pytest.mark.parametrize("old, new", [
    ("vllm-project/vllm/releases", "vllm-project/vllm/tags"),
    ("UCabcdefghijklmnopqrstuv", "UCzzcdefghijklmnopqrstuv"),
    ("open-weight coding model release", "open-weight coding model news"),
])
def test_editing_what_is_sent_undoes_the_approval(tmp_path, old, new):
    repo = _research_repo(tmp_path, {"lookout": "on"})
    f = _write_list(repo)
    lk.approve_list(repo, "pi")
    f.write_text(f.read_text().replace(old, new))
    wl = lk.read_list(repo)
    assert not wl.ok and "changed after approval" in wl.problems[-1]


@pytest.mark.parametrize("old, new", [
    ("release notes", "also fetch another page"),
    ("serves open models to the lab", "serves models"),
    ("vLLM releases", "vLLM"),
    ("Some Channel", "Another"),
])
def test_editing_a_name_or_note_undoes_the_approval_too(tmp_path, old, new):
    """A run reads these beside the addresses, so they are covered."""
    repo = _research_repo(tmp_path, {"lookout": "on"})
    f = _write_list(repo)
    lk.approve_list(repo, "pi")
    f.write_text(f.read_text().replace(old, new))
    assert not lk.read_list(repo).ok


def test_text_below_the_list_is_not_covered(tmp_path):
    repo = _research_repo(tmp_path, {"lookout": "on"})
    f = _write_list(repo)
    lk.approve_list(repo, "pi")
    f.write_text(f.read_text() + "\nmore notes\n")
    assert lk.read_list(repo).ok


@pytest.mark.parametrize("field, value", [
    ("name: vLLM releases", 'name: "x\\nsearch\\tsecret words"'),
    ("read: release notes", 'read: "x\\npage\\tz\\thttps://evil.example/a\\tx"'),
    ("channel: Some Channel", 'channel: "x\\n| y | https://evil.example/feed?channel_id=UCabcdefghijklmnopqrstuv |"'),
    ("  - open-weight coding model release", '  - "open-weight\\ncoding model release"'),
    ("  - open-weight coding model release", '  - "open-weight\\tcoding model release"'),
])
def test_a_value_cannot_forge_a_line(tmp_path, monkeypatch, field, value):
    from murmurent.commands.lookout_cmd import lookout_group
    monkeypatch.setattr(lk, "machine_setting", lambda path=None: None)
    repo = _research_repo(tmp_path, {"lookout": "on"})
    _write_list(repo, GOOD_LIST.replace(field, value))
    wl = lk.read_list(repo)
    assert any("line break" in p for p in wl.problems)
    with pytest.raises(ValueError):
        lk.approve_list(repo, "pi")
    for flag in ([], ["--videos"]):
        r = CliRunner().invoke(lookout_group, ["sources", *flag, str(repo)])
        assert r.exit_code == 1 and r.stdout == ""


def test_hash_does_not_confuse_one_value_with_two():
    a = lk.WatchList(path=Path("x"), sources=[lk.Source("n", "https://a.org/\nsearch foo")])
    b = lk.WatchList(path=Path("x"), sources=[lk.Source("n", "https://a.org/")], searches=["foo"])
    assert lk.list_hash(a) != lk.list_hash(b)


def test_a_hand_written_stamp_is_not_an_approval(tmp_path):
    repo = _research_repo(tmp_path, {"lookout": "on"})
    _write_list(repo, GOOD_LIST.replace("approved_by: ''", "approved_by: '@pi'")
                .replace("approved: ''", "approved: '2026-12-05'")
                .replace("approved_hash: ''", "approved_hash: 'deadbeefdeadbeef'"))
    assert not lk.read_list(repo).ok


@pytest.mark.parametrize("page", [
    "http://example.org/news", "https://localhost/x", "https://10.0.0.5/x",
    "https://biodat.internal/x", "https://user:pw@example.org/x", "ftp://example.org/x",
    "https://example.org/secretproj/news", "not a page",
    "https://localhost./x", "https://127.1/x", "https://[::1]/x",
    "https://[::ffff:127.0.0.1]/x", "https://8.8.8.8/x", "https://foo.localhost/x",
    "https://db.corp/x", "https://nas.home.arpa/x", "https://example.org:6379/x",
    "https://example.org/?q=cohort+tp53", "https://example.org/a#frag",
    "https://example.org/secret%5fproj", "https://example.org/secret_proj/x",
    "https://example.org/a b", "https://example.org/a\nb",
])
def test_pages_that_may_not_be_fetched(page):
    assert lk.page_problems(page, {"secretproj", "secret proj"})


def test_a_public_page_passes():
    assert lk.page_problems("https://huggingface.co/blog", {"secretproj"}) == []


def test_bad_rows_block_approval(tmp_path):
    repo = _research_repo(tmp_path, {"lookout": "on"})
    _write_list(repo, GOOD_LIST.replace("UCabcdefghijklmnopqrstuv", "notanid")
                .replace("open-weight coding model release", "see /data/lab_vm/x.csv"))
    wl = lk.read_list(repo)
    assert any("channel id" in p for p in wl.problems)
    assert any("sent outside" in p for p in wl.problems)
    with pytest.raises(ValueError):
        lk.approve_list(repo, "pi")
    assert "approved_by: ''" in (repo / lk.LIST_FILENAME).read_text()


def test_too_many_rows(tmp_path):
    repo = _research_repo(tmp_path, {"lookout": "on"})
    many = "".join(f"  - search number {chr(97 + i)} for tools\n" for i in range(lk.MAX_LIST_SEARCHES + 1))
    _write_list(repo, GOOD_LIST.replace("  - open-weight coding model release\n", many))
    assert any("at most" in p for p in lk.read_list(repo).problems)


def test_sources_command_prints_only_an_approved_list(tmp_path, monkeypatch):
    from murmurent.commands.lookout_cmd import lookout_group
    monkeypatch.setattr(lk, "machine_setting", lambda path=None: None)
    repo = _research_repo(tmp_path, {"lookout": "on"})
    run = lambda *a: CliRunner().invoke(lookout_group, [*a, str(repo)])
    r = run("sources")
    assert r.exit_code == 1 and r.stdout == ""
    _write_list(repo)
    r = run("sources")
    assert r.exit_code == 1 and r.stdout == ""
    assert run("list").exit_code == 1
    lk.approve_list(repo, "pi")
    r = run("sources")
    assert r.exit_code == 0
    assert r.stdout.splitlines() == [
        "about\tserves open models to the lab",
        "page\tvLLM releases\thttps://github.com/vllm-project/vllm/releases\trelease notes",
        "video\tSome Channel\tUCabcdefghijklmnopqrstuv",
        "search\topen-weight coding model release"]
    assert "channel_id=UCabcdefghijklmnopqrstuv" in run("sources", "--videos").stdout
    assert run("list").exit_code == 0
    # turned off: an approved list still prints nothing
    (repo / ".murmurent.yaml").write_text("murmurent: 1\nlookout: off\n")
    r = run("sources")
    assert r.exit_code == 1 and r.stdout == ""


def test_videos_output_is_what_the_video_script_reads(tmp_path, monkeypatch):
    import importlib.util
    from murmurent.commands.lookout_cmd import lookout_group
    monkeypatch.setattr(lk, "machine_setting", lambda path=None: None)
    repo = _research_repo(tmp_path, {"lookout": "on"})
    _write_list(repo)
    lk.approve_list(repo, "pi")
    out = tmp_path / "channels.md"
    out.write_text(CliRunner().invoke(lookout_group, ["sources", "--videos", str(repo)]).stdout)
    spec = importlib.util.spec_from_file_location(
        "lookout_videos", Path(__file__).resolve().parents[1] / "scripts" / "lookout_videos.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.channels(out) == [("Some Channel", "UCabcdefghijklmnopqrstuv")]


def test_approve_refuses_without_a_person(tmp_path):
    from murmurent.commands.lookout_cmd import lookout_group
    repo = _research_repo(tmp_path, {"lookout": "on"})
    _write_list(repo)
    r = CliRunner().invoke(lookout_group, ["approve", str(repo)])
    assert r.exit_code != 0 and "terminal" in r.output
    assert not lk.read_list(repo).ok


def test_a_folder_with_no_marker_stops(tmp_path, monkeypatch):
    plain = tmp_path / "plain"
    plain.mkdir()
    _write_list(plain)
    lk.approve_list(plain, "pi")
    monkeypatch.setattr(lk, "machine_setting", lambda path=None: None)
    d = lk.decide(plain, sensitivity="standard")
    assert not d.run and not d.waiting and "murmurent-ready" in d.reasons[-1]


def test_wait_exits_3(tmp_path, monkeypatch):
    from murmurent.commands.lookout_cmd import lookout_group
    monkeypatch.setattr(lk, "machine_setting", lambda path=None: None)
    monkeypatch.setattr(lk, "repo_sensitivity", lambda r, m=None, p=None: "standard")
    r = CliRunner().invoke(lookout_group, ["status", str(_research_repo(tmp_path))])
    assert r.exit_code == 3 and r.output.startswith("WAIT watch")
