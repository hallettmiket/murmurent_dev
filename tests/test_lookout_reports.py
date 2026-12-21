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


# --- a machine that is refused GitHub's GraphQL interface (a Claude Code cloud session)

REFUSAL = ("gh: GitHub GraphQL is not available from Claude Code sessions; use the REST API "
           "(gh api repos/{owner}/{repo}/...).")


class RefusedGh:
    """gh on a machine where GraphQL is refused and REST works."""

    def __init__(self):
        self.calls = []

    def __call__(self, cmd, **kw):
        self.calls.append(cmd)
        args = cmd[1:]
        if args[:2] == ["api", "graphql"]:
            return SimpleNamespace(returncode=1, stdout="", stderr=REFUSAL + "\n")
        path, out = args[1], "null"
        if path.startswith("repos/o/n/discussions?"):
            out = json.dumps([
                {"number": 5, "title": "Lookout: 2026-12-17: a", "html_url": "https://github.com/o/n/discussions/5",
                 "created_at": "2026-12-17T14:00:00Z", "category": {"name": "Lookout"}},
                {"number": 6, "title": "Welcome", "html_url": "https://github.com/o/n/discussions/6",
                 "created_at": "2026-12-18T00:00:00Z", "category": {"name": "Announcements"}}])
        elif path == "repos/o/n/discussions/5":
            out = json.dumps({"title": "Lookout: 2026-12-17: a", "html_url": "https://github.com/o/n/discussions/5",
                              "created_at": "2026-12-17T14:00:00Z", "body": "the report"})
        elif path.startswith("repos/o/n/discussions/5/comments"):
            out = json.dumps([{"created_at": "2026-12-18T09:00:00Z", "body": "the videos"}])
        elif path.startswith("repos/o/n/issues?"):
            out = json.dumps([
                {"number": 3, "title": "Lookout: 2026-12-14: b", "html_url": "https://github.com/o/n/issues/3",
                 "created_at": "2026-12-14T12:00:00Z"},
                {"number": 4, "title": "a pull request", "html_url": "https://github.com/o/n/pull/4",
                 "created_at": "2026-12-20T12:00:00Z", "pull_request": {}}])
        elif path == "repos/o/n/issues":
            out = json.dumps({"html_url": "https://github.com/o/n/issues/9"})
        return SimpleNamespace(returncode=0, stdout=out, stderr="")


def test_refused_graphql_files_the_report_as_an_issue_and_says_so(capsys):
    m, gh = _mod(), RefusedGh()
    url = m.post("o", "n", "Lookout: 2026-12-21: x", "body text", runner=gh)
    assert url == "https://github.com/o/n/issues/9"
    made = [c for c in gh.calls if c[1:3] == ["api", "repos/o/n/issues"]][0]
    assert "title=Lookout: 2026-12-21: x" in made and "body=body text" in made and "labels[]=lookout" in made
    said = capsys.readouterr().err
    assert "filed as an issue" in said and "move-issues" in said


def test_refused_graphql_still_reads_both_kinds_of_report():
    m, gh = _mod(), RefusedGh()
    rows = m.list_reports("o", "n", limit=10, runner=gh)
    assert [(r["kind"], r["number"]) for r in rows] == [("discussion", 5), ("issue", 3)]   # newest first; no pull request, no other category
    text = m.view("o", "n", "https://github.com/o/n/discussions/5", runner=gh)
    assert "the report" in text and "the videos" in text


def test_refused_graphql_cannot_comment_on_a_discussion_and_says_why():
    m, gh = _mod(), RefusedGh()
    try:
        m.comment("o", "n", "https://github.com/o/n/discussions/5", "x", runner=gh)
    except m.ReportError as exc:
        assert "your own computer" in str(exc)
    else:
        raise AssertionError("expected a refusal")


def test_another_graphql_failure_is_not_mistaken_for_a_refusal():
    m = _mod()

    def gh(cmd, **kw):
        return SimpleNamespace(returncode=1, stdout="", stderr="gh: HTTP 502 Bad Gateway\n")
    try:
        m.post("o", "n", "t", "b", runner=gh)
    except m.GraphqlRefused:
        raise AssertionError("a passing fault must not file an issue")
    except m.ReportError:
        pass
