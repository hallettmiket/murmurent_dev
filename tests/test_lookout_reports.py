"""Where the lookout's reports live (scripts/lookout_reports.py): a discussion in the
Lookout category when the repository has one, an issue labelled lookout otherwise, and both
read back as the lookout's memory. No network: gh is a fake here."""
import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "src" / "murmurent" / "core" / "lookout_reports.py"
WRAPPER = ROOT / "scripts" / "lookout_reports.py"


def _mod():
    spec = importlib.util.spec_from_file_location("lookout_reports", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    sys.modules["lookout_reports"] = m
    spec.loader.exec_module(m)
    return m


def _repo(category=True, enabled=True):
    cats = [{"id": "C1", "name": "Lookout", "slug": "lookout"}] if category else []
    return {"data": {"repository": {"id": "R1", "url": "https://github.com/o/n",
                                    "hasDiscussionsEnabled": enabled,
                                    "discussionCategories": {"nodes": cats}}}}


class FakeGh:
    def __init__(self, category=True, enabled=True, issues=None, discussions=None):
        self.calls = []
        self.category, self.enabled = category, enabled
        self.issues = issues or []
        self.discussions = discussions or []

    def __call__(self, cmd, **kw):
        self.calls.append(cmd)
        args = cmd[1:]
        out = ""
        if args[:2] == ["api", "graphql"]:
            q = args[3]
            if "discussionCategories" in q:
                out = json.dumps(_repo(self.category, self.enabled))
            elif "createDiscussion" in q:
                out = json.dumps({"data": {"createDiscussion": {"discussion": {
                    "url": "https://github.com/o/n/discussions/7"}}}})
            elif "discussions(" in q:
                out = json.dumps({"data": {"repository": {"discussions": {
                    "nodes": self.discussions}}}})
        elif args[:2] == ["issue", "list"]:
            out = json.dumps(self.issues)
        elif args[:2] == ["issue", "create"]:
            out = "https://github.com/o/n/issues/9\n"
        return SimpleNamespace(returncode=0, stdout=out, stderr="")


def test_post_files_a_discussion_in_the_lookout_category():
    m, gh = _mod(), FakeGh()
    url = m.post("o", "n", "Lookout: 2026-12-18: x", "body", runner=gh)
    assert url.endswith("/discussions/7")
    create = [c for c in gh.calls if "createDiscussion" in " ".join(c)]
    assert create and "c=C1" in create[0] and "r=R1" in create[0]
    assert not any(c[1:3] == ["issue", "create"] for c in gh.calls)


def test_post_falls_back_to_a_labelled_issue_without_the_category():
    for gh in (FakeGh(category=False), FakeGh(enabled=False)):
        m = _mod()
        url = m.post("o", "n", "Lookout: t", "body", runner=gh)
        assert url.endswith("/issues/9")
        create = [c for c in gh.calls if c[1:3] == ["issue", "create"]][0]
        assert create[create.index("--label") + 1] == "lookout"


def test_list_merges_discussions_and_old_issues_newest_first():
    gh = FakeGh(
        discussions=[{"number": 3, "title": "new", "url": "u3", "createdAt": "2026-12-18T07:07:00Z"}],
        issues=[{"number": 404, "title": "old", "url": "u404", "createdAt": "2026-12-14T07:07:00Z"},
                {"number": 999, "title": "newest issue", "url": "u999",
                 "createdAt": "2026-12-19T00:00:00Z"}])
    rows = _mod().list_reports("o", "n", limit=5, runner=gh)
    assert [r["number"] for r in rows] == [999, 3, 404]
    assert [r["kind"] for r in rows] == ["issue", "discussion", "issue"]


def test_move_issues_needs_the_category():
    m = _mod()
    try:
        m.move_issues("o", "n", runner=FakeGh(category=False))
    except m.ReportError as exc:
        assert "Lookout" in str(exc)
    else:
        raise AssertionError("moved without a category")


def test_move_issues_copies_body_and_comments_then_closes_with_a_link():
    gh = FakeGh(issues=[{"number": 364, "title": "Lookout: 2026-11-26: x",
                         "url": "https://github.com/o/n/issues/364",
                         "createdAt": "2026-11-26T07:07:00Z", "body": "the report",
                         "comments": [{"createdAt": "2026-11-27T00:00:00Z",
                                       "body": "videos added"}]}])
    m = _mod()
    done = m.move_issues("o", "n", runner=gh)
    assert done == ["moved #364 to https://github.com/o/n/discussions/7"]
    create = [c for c in gh.calls if "createDiscussion" in " ".join(c)][0]
    body = [a for a in create if a.startswith("b=")][0]
    assert "issues/364" in body and "the report" in body and "videos added" in body
    note = [c for c in gh.calls if c[1:3] == ["issue", "comment"]][0]
    assert "discussions/7" in note[-1]
    assert any(c[1:3] == ["issue", "close"] for c in gh.calls)


def test_move_issues_dry_run_changes_nothing():
    gh = FakeGh(issues=[{"number": 1, "title": "t", "url": "u", "createdAt": "", "body": "",
                         "comments": []}])
    out = _mod().move_issues("o", "n", dry_run=True, runner=gh)
    assert out == ["would move #1: t"]
    assert not any("createDiscussion" in " ".join(c) for c in gh.calls)
    assert not any(c[1:3] in (["issue", "comment"], ["issue", "close"]) for c in gh.calls)


def test_the_script_wrapper_loads_the_package_code():
    spec = importlib.util.spec_from_file_location("lookout_reports_wrapper", WRAPPER)
    w = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(w)
    assert hasattr(w._mod, "post") and hasattr(w._mod, "move_issues")


def test_cli_report_where_and_list(monkeypatch):
    from click.testing import CliRunner
    from murmurent.cli import cli
    from murmurent.core import lookout_reports as lr
    gh = FakeGh(discussions=[{"number": 3, "title": "Lookout: x", "url": "u3",
                              "createdAt": "2026-12-18T00:00:00Z"}])
    real = lr.subprocess.run
    monkeypatch.setattr(lr.subprocess, "run",
                        lambda cmd, **kw: gh(cmd, **kw) if cmd[0] == "gh" else real(cmd, **kw))
    r = CliRunner().invoke(cli, ["lookout", "report", "--repo", "o/n", "where"])
    assert r.exit_code == 0 and "discussions/categories/lookout" in r.output
    r = CliRunner().invoke(cli, ["lookout", "report", "--repo", "o/n", "list"])
    assert r.exit_code == 0 and "discussion" in r.output and "#3" in r.output
    r = CliRunner().invoke(cli, ["lookout", "report", "--repo", "bad", "list"])
    assert r.exit_code != 0 and "owner/name" in r.output
