"""
Purpose: Inspector's tests for src/murmurent/core/lookout_reports.py on a machine that is
         refused GitHub's GraphQL interface (commit d5b4e7c). gh is always a fake; nothing
         here reaches GitHub. A test that fails shows a defect; its docstring says which.
Author: the inspector (Claude Code)
Date: 2026-12-21
Input: none (inputs are generated in each test).
Output: pytest results.
"""
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

#: `true` is /bin/true on Linux and /usr/bin/true on macOS.
TRUE = shutil.which("true") or "/bin/true"

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "src" / "murmurent" / "core" / "lookout_reports.py"

ONE_LINE = ("gh: GitHub GraphQL is not available from Claude Code sessions; use the REST API "
            "(gh api repos/{owner}/{repo}/...). To open a pull request, use the pull request tool.")


@pytest.fixture()
def m():
    spec = importlib.util.spec_from_file_location("lookout_reports_inspected", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["lookout_reports_inspected"] = mod
    spec.loader.exec_module(mod)
    return mod


def ok(out):
    return SimpleNamespace(returncode=0, stdout=out if isinstance(out, str) else json.dumps(out),
                           stderr="")


def bad(err):
    return SimpleNamespace(returncode=1, stdout="", stderr=err)


def disc(n, cat="Lookout", day="2026-12-17"):
    return {"number": n, "title": f"d{n}", "html_url": f"https://github.com/o/n/discussions/{n}",
            "created_at": f"{day}T00:00:00Z", "category": {"name": cat}}


def issue(n, day="2026-12-14", **extra):
    return {"number": n, "title": f"i{n}", "html_url": f"https://github.com/o/n/issues/{n}",
            "created_at": f"{day}T00:00:00Z", **extra}


class Gh:
    """gh where GraphQL is refused. Each REST answer can be replaced."""

    def __init__(self, refusal=ONE_LINE + "\n", discussions=None, issues=None, made=None,
                 one=None, notes=None, gh_issue=None):
        self.calls = []
        self.refusal = refusal
        self.discussions = [disc(5)] if discussions is None else discussions
        self.issues = [issue(3)] if issues is None else issues
        self.made = {"html_url": "https://github.com/o/n/issues/9"} if made is None else made
        self.one, self.notes, self.gh_issue = one, notes, gh_issue

    def writes(self):
        return [c for c in self.calls
                if c[1:3] == ["api", "repos/o/n/issues"] or c[1:3] in (["issue", "create"],
                                                                         ["issue", "comment"],
                                                                         ["issue", "close"])]

    def __call__(self, cmd, **kw):
        self.calls.append(cmd)
        a = cmd[1:]
        if a[:2] == ["api", "graphql"]:
            return bad(self.refusal)
        if a[0] == "issue":                       # gh issue view/comment/list/close
            return self.gh_issue(a) if self.gh_issue else bad(self.refusal)
        path = a[1]
        if path.startswith("repos/o/n/discussions?"):
            return self.discussions if isinstance(self.discussions, SimpleNamespace) else ok(self.discussions)
        if re.fullmatch(r"repos/o/n/discussions/\d+", path):
            return self.one if isinstance(self.one, SimpleNamespace) else ok(self.one)
        if "/comments" in path:
            return ok(self.notes)
        if path.startswith("repos/o/n/issues?"):
            return self.issues if isinstance(self.issues, SimpleNamespace) else ok(self.issues)
        if path == "repos/o/n/issues":
            return self.made if isinstance(self.made, SimpleNamespace) else ok(self.made)
        return ok("null")


def field(call, key):
    """The value gh would get for `key`, and the flag it came with."""
    for flag, kv in zip(call, call[1:]):
        if kv.startswith(key + "="):
            return flag, kv[len(key) + 1:]
    raise AssertionError(f"no {key}= in {call}")


# ---------------------------------------------------------------- the refusal is recognised

@pytest.mark.parametrize("stderr", [
    ONE_LINE + "\n",
    ONE_LINE.upper() + "\n",
    "gh: github graphql is not available here\n",
    "warning: a newer gh exists\n" + ONE_LINE + "\n",          # phrase on the last line
])
def test_refusal_recognised_one_line_any_case(m, stderr):
    gh = Gh(refusal=stderr)
    assert m.post("o", "n", "t", "b", runner=gh) == "https://github.com/o/n/issues/9"


@pytest.mark.parametrize("stderr", [
    ONE_LINE + "\nTo open a pull request, use the pull request tool instead.\n",
    ONE_LINE + "\n\nSee the session's documentation.\n",
    "gh: GitHub GraphQL is not available from Claude Code sessions;\n  use the REST API.\n",
])
def test_refusal_followed_by_another_line_still_files_the_report(m, stderr):
    """DEFECT 1. _gh keeps only the last line of stderr, so when the refusal is followed by
    any further line the phrase is lost, post raises a plain ReportError and nothing is filed."""
    gh = Gh(refusal=stderr)
    assert m.post("o", "n", "t", "b", runner=gh) == "https://github.com/o/n/issues/9"


def test_refusal_followed_by_another_line_still_lists(m):
    """DEFECT 1, reading side."""
    gh = Gh(refusal=ONE_LINE + "\nTo open a pull request, use the pull request tool.\n")
    assert [r["number"] for r in m.list_reports("o", "n", runner=gh)] == [5, 3]


@pytest.mark.parametrize("stderr", ["gh: HTTP 502 Bad Gateway\n", "", "gh: HTTP 401: Bad credentials\n",
                                     "gh: GraphQL: Could not resolve to a Repository\n"])
def test_other_failures_file_nothing(m, stderr):
    gh = Gh(refusal=stderr)
    with pytest.raises(m.ReportError) as e:
        m.post("o", "n", "t", "b", runner=gh)
    assert not isinstance(e.value, m.GraphqlRefused) and gh.writes() == []


# ---------------------------------------------------------------- awkward titles and bodies

BIG = ("| item | label | effort |\n|---|---|---|\n" + "| a=b \"q\" 'q' `c` $HOME {owner} | ADOPT | 1 day |\n" * 400)

@pytest.mark.parametrize("body", ["@/etc/passwd", "@-", "-f title=evil", "--method=DELETE", "a=b=c",
                                  "he said \"hi\" and 'bye'", "line1\nline2\r\n\n", "", " ", "true", "null",
                                  "123", BIG, "é" * 10, "{owner}/{repo}"])
def test_body_and_title_reach_gh_unchanged_as_raw_strings(m, body):
    gh = Gh()
    m.post("o", "n", body or "t", body, runner=gh)
    call = gh.writes()[0]
    assert field(call, "body") == ("-f", body)         # -f is gh's raw string flag: no @file, no true/null/number
    assert field(call, "title") == ("-f", body or "t")
    assert field(call, "labels[]") == ("-f", "lookout")
    assert "-F" not in call and "--field" not in call
    assert all(x.startswith(("title=", "body=", "labels[]=")) for x in call[4::2])   # no value is its own argument
    assert len(BIG) > 18000


def test_an_18000_character_body_is_a_legal_argument_on_this_system(m):
    """The body travels as one command-line argument. Run a real program with it."""
    def runner(cmd, **kw):
        if cmd[1:3] == ["api", "graphql"]:
            return bad(ONE_LINE)
        r = subprocess.run([TRUE, *cmd[1:]], capture_output=True, text=True, timeout=10)
        return SimpleNamespace(returncode=r.returncode, stdout='{"html_url": "u"}', stderr="")
    assert m.post("o", "n", "t", BIG, runner=runner) == "u"
    assert m.post("o", "n", "t", "x" * 65536, runner=runner) == "u"       # GitHub's own ceiling for a body


def test_a_body_too_long_for_one_argument_is_a_plain_error(m):
    """DEFECT 5 (was there before this commit for `gh issue create --body` too). Linux allows
    131,072 bytes per argument; past that subprocess raises OSError, which is not caught.
    macOS has no per-argument limit, only the total (ARG_MAX, about 1 MB), so the body is
    made longer than that total, which is too long on both systems."""
    def runner(cmd, **kw):
        if cmd[1:3] == ["api", "graphql"]:
            return bad(ONE_LINE)
        subprocess.run([TRUE, *cmd[1:]], capture_output=True, text=True, timeout=10)
        return ok({"html_url": "u"})
    with pytest.raises(m.ReportError):
        m.post("o", "n", "t", "x" * max(140000, os.sysconf("SC_ARG_MAX") + 1), runner=runner)


def test_empty_title_refused_by_github_is_a_plain_error(m):
    gh = Gh(made=bad('{"message":"Validation Failed"}\ngh: Validation Failed (HTTP 422)\n'))
    with pytest.raises(m.ReportError, match="422"):
        m.post("o", "n", "", "b", runner=gh)


def test_note_is_on_stderr_and_only_the_url_on_stdout(m, capsys):
    m.post("o", "n", "t", "b", runner=Gh())
    cap = capsys.readouterr()
    assert cap.out == "" and "filed as an issue" in cap.err


def test_note_does_not_say_filed_when_the_filing_failed(m, capsys):
    """DEFECT 6 (cosmetic). The note 'the report is filed as an issue' is printed before the
    request; when the request then fails, stderr says both 'is filed' and 'gh failed'."""
    with pytest.raises(m.ReportError):
        m.post("o", "n", "t", "b", runner=Gh(made=bad("gh: HTTP 502\n")))
    assert "is filed as an issue" not in capsys.readouterr().err


# ---------------------------------------------------------------- odd answers from REST

@pytest.mark.parametrize("made", ["null", {}, {"html_url": ""}, {"html_url": None}, {"message": "Not Found"}])
def test_post_answer_without_an_address_is_a_plain_error(m, made):
    with pytest.raises(m.ReportError):
        m.post("o", "n", "t", "b", runner=Gh(made=ok(made)))


@pytest.mark.parametrize("made", [[], [{"html_url": "u"}], "not json", "\"text\""])
def test_post_answer_of_the_wrong_shape_is_a_plain_error(m, made):
    """DEFECT 4. A list or text where an object was expected gives AttributeError or a JSON
    error, not ReportError, so main() shows a Python traceback. The issue may already exist."""
    with pytest.raises(m.ReportError):
        m.post("o", "n", "t", "b", runner=Gh(made=ok(made)))


@pytest.mark.parametrize("discussions,issues,want", [
    (ok("null"), ok("null"), []),
    (ok([]), ok([]), []),
    (ok(""), ok(""), []),
    (bad("gh: Not Found (HTTP 404)\n"), ok([issue(3)]), [3]),
    (bad("gh: Discussions are disabled for this repo (HTTP 410)\n"), ok([issue(3)]), [3]),
    (ok([disc(5)]), ok([]), [5]),
    (ok([{**disc(5), "category": None}, {**disc(6), "category": {}}, {**disc(7), "category": {"name": None}},
         {**disc(8), "category": {"name": " lookout "}}]), ok([]), [8]),
])
def test_list_survives_empty_and_missing(m, discussions, issues, want):
    gh = Gh(discussions=discussions, issues=issues)
    assert [r["number"] for r in m.list_reports("o", "n", runner=gh)] == want


def test_list_issue_failure_is_a_plain_error(m):
    with pytest.raises(m.ReportError):
        m.list_reports("o", "n", runner=Gh(issues=bad("gh: HTTP 502\n")))


@pytest.mark.parametrize("discussions,issues", [
    (ok({"message": "Not Found"}), ok([])),                    # a dict where a list was expected
    (ok([]), ok({"message": "Not Found"})),
    (ok([{"number": 5, "category": {"name": "Lookout"}}]), ok([])),       # fields missing
    (ok([]), ok([{"number": 3}])),
    (ok(["text"]), ok([])),
    (ok("<html>502</html>"), ok([])),
])
def test_list_answer_of_the_wrong_shape_is_a_plain_error_or_skipped(m, discussions, issues):
    """DEFECT 4. These give AttributeError, TypeError, KeyError or a JSON error instead of
    ReportError (or a skipped row), so main() shows a traceback instead of one plain line."""
    try:
        m.list_reports("o", "n", runner=Gh(discussions=discussions, issues=issues))
    except m.ReportError:
        pass


def test_pull_requests_are_left_out_and_order_is_newest_first(m):
    gh = Gh(discussions=[disc(5, day="2026-12-17"), disc(6, "Announcements", "2026-12-20")],
            issues=[issue(4, "2026-12-19", pull_request={}), issue(3, "2026-12-18"), issue(2, "2026-12-10")])
    rows = m.list_reports("o", "n", runner=gh)
    assert [(r["kind"], r["number"]) for r in rows] == [("issue", 3), ("discussion", 5), ("issue", 2)]
    assert set(rows[0]) == {"number", "title", "url", "createdAt", "kind"}


# ---------------------------------------------------------------- limits and pages

class PagedGh(Gh):
    """REST as GitHub serves it (read on 2026-12-21 from a public repository): the discussions
    list is oldest first, ignores sort and direction, 100 a page at most, further pages only on
    request (page=N, or gh's --paginate which joins the pages into one list)."""

    def __init__(self, all_discussions, all_issues):
        super().__init__()
        self.all_d, self.all_i = all_discussions, all_issues

    def __call__(self, cmd, **kw):
        a = cmd[1:]
        if a[0] == "api" and a[1].startswith(("repos/o/n/discussions?", "repos/o/n/issues?")):
            self.calls.append(cmd)
            q = dict(p.split("=") for p in a[1].split("?")[1].split("&"))
            per = int(q.get("per_page", 30))
            per = 30 if per <= 0 else min(per, 100)
            rows = self.all_d if "/discussions?" in a[1] else self.all_i
            if "--paginate" in a:
                return ok(rows)
            page = int(q.get("page", 1))
            return ok(rows[(page - 1) * per: page * per])
        return super().__call__(cmd, **kw)


def test_newest_lookout_discussion_found_in_a_repository_with_over_100_discussions(m):
    """DEFECT 2. Only the first page of discussions is read and GitHub serves the OLDEST first,
    so once a repository has more than 100 discussions of any category, every newer Lookout
    report is silently missing from the list. No error."""
    old = [disc(n, "General", "2025-01-01") for n in range(1, 101)]
    new = [disc(200, "Lookout", "2026-12-17"), disc(201, "Lookout", "2026-12-20")]
    gh = PagedGh(old + new, [])
    assert [r["number"] for r in m.list_reports("o", "n", limit=5, runner=gh)] == [201, 200]


def test_over_100_lookout_discussions_the_newest_are_the_ones_returned(m):
    """DEFECT 2 again: 130 Lookout reports, the list returns the 10 newest of the OLDEST 100."""
    rows = [disc(n, "Lookout", f"2026-{1 + n // 28:02d}-{1 + n % 28:02d}") for n in range(130)]
    gh = PagedGh(rows, [])
    got = [r["number"] for r in m.list_reports("o", "n", limit=10, runner=gh)]
    assert got == list(range(129, 119, -1))


@pytest.mark.parametrize("limit,want_n", [(1, 1), (10, 10), (100, 100), (150, 150)])
def test_limit_is_respected(m, limit, want_n):
    """limit over 100: the issues read stops at one page of 100 (DEFECT 3 for 150)."""
    issues = [issue(n, f"2026-{1 + n // 28:02d}-{1 + n % 28:02d}") for n in range(199, -1, -1)]   # newest first
    gh = PagedGh([], issues)
    rows = m.list_reports("o", "n", limit=limit, runner=gh)
    assert len(rows) == want_n and rows[0]["number"] == 199


def test_limit_1_returns_the_newest_of_both_kinds(m):
    gh = PagedGh([disc(5, "Lookout", "2026-12-17")], [issue(3, "2026-12-14")])
    assert [r["number"] for r in m.list_reports("o", "n", limit=1, runner=gh)] == [5]


def test_limit_0_returns_nothing(m):
    assert m.list_reports("o", "n", limit=0, runner=PagedGh([disc(5)], [issue(3)])) == []


def test_negative_limit_returns_nothing_or_is_refused(m):
    """DEFECT 7 (minor). limit=-1 returns all but the oldest report instead of none or an error."""
    try:
        rows = m.list_reports("o", "n", limit=-1, runner=PagedGh([disc(5)], [issue(3), issue(2, "2026-12-01")]))
    except m.ReportError:
        return
    assert rows == []


# ---------------------------------------------------------------- view and comment

def test_view_discussion_through_rest(m):
    gh = Gh(one={"title": "T", "html_url": "U", "created_at": "2026-12-17T00:00:00Z", "body": None},
            notes=[{"created_at": "2026-12-18T00:00:00Z", "body": None}, {"created_at": "c2", "body": "x"}])
    text = m.view("o", "n", "https://github.com/o/n/discussions/5", runner=gh)
    assert text.startswith("title: T\nurl: U\ncreated: 2026-12-17T00:00:00Z\n") and text.count("--- comment") == 2


@pytest.mark.parametrize("one,notes", [("null", "null"), ({}, [])])
def test_view_missing_discussion_is_a_plain_error(m, one, notes):
    with pytest.raises(m.ReportError, match="no discussion"):
        m.view("o", "n", "https://github.com/o/n/discussions/5", runner=Gh(one=ok(one), notes=notes))


def test_view_discussion_not_found_is_a_plain_error(m):
    with pytest.raises(m.ReportError):
        m.view("o", "n", "https://github.com/o/n/discussions/5", runner=Gh(one=bad("gh: Not Found (HTTP 404)\n")))


def test_view_discussion_with_fields_missing_is_a_plain_error(m):
    """DEFECT 4: KeyError, not ReportError."""
    with pytest.raises(m.ReportError):
        m.view("o", "n", "https://github.com/o/n/discussions/5", runner=Gh(one={"body": "x"}, notes=[]))


def test_view_of_an_issue_report_works_on_a_refused_machine(m):
    """DEFECT 8 (the refusal of `gh issue view` itself is INFERRED, not observed: gh's issue
    commands talk to GitHub through GraphQL). After this commit the cloud run's own reports ARE
    issues, and view of an issue still goes through `gh issue view` with no REST route."""
    gh = Gh(gh_issue=lambda a: bad(ONE_LINE + "\n"))
    gh.one = None
    def rest(cmd, **kw):
        a = cmd[1:]
        if a[0] == "api" and a[1] == "repos/o/n/issues/9":
            return ok({"title": "T", "html_url": "https://github.com/o/n/issues/9",
                       "created_at": "2026-12-21T00:00:00Z", "body": "the report"})
        if a[0] == "api" and a[1].startswith("repos/o/n/issues/9/comments"):
            return ok([])
        return gh(cmd, **kw)
    assert "the report" in m.view("o", "n", "https://github.com/o/n/issues/9", runner=rest)


def test_comment_on_an_issue_report_works_on_a_refused_machine(m):
    """DEFECT 8, writing side (same INFERRED refusal of `gh issue comment`)."""
    gh = Gh(gh_issue=lambda a: bad(ONE_LINE + "\n"))
    def rest(cmd, **kw):
        a = cmd[1:]
        if a[0] == "api" and a[1] == "repos/o/n/issues/9/comments":
            return ok({"html_url": "https://github.com/o/n/issues/9#issuecomment-1"})
        return gh(cmd, **kw)
    assert "issuecomment" in m.comment("o", "n", "https://github.com/o/n/issues/9", "x", runner=rest)


def test_view_and_comment_of_an_issue_refused_are_at_least_plain_errors(m):
    gh = Gh(gh_issue=lambda a: bad(ONE_LINE + "\n"))
    with pytest.raises(m.ReportError):
        m.view("o", "n", "https://github.com/o/n/issues/9", runner=gh)
    with pytest.raises(m.ReportError):
        m.comment("o", "n", "https://github.com/o/n/issues/9", "x", runner=gh)


def test_comment_on_a_discussion_is_refused_with_a_reason_and_writes_nothing(m):
    gh = Gh()
    with pytest.raises(m.ReportError, match="your own computer") as e:
        m.comment("o", "n", "https://github.com/o/n/discussions/5", "@x", runner=gh)
    assert "gh failed" not in str(e.value) and len(gh.calls) == 1


def test_move_issues_on_a_refused_machine_changes_nothing(m):
    gh = Gh()
    for dry in (True, False):
        with pytest.raises(m.ReportError):
            m.move_issues("o", "n", dry_run=dry, runner=gh)
    assert gh.writes() == [] and all(c[1:3] == ["api", "graphql"] for c in gh.calls)


def test_move_issues_refused_says_why_in_plain_words(m):
    """DEFECT 9 (wrong message). The member sees gh's raw line about REST and pull requests,
    not that move-issues has to be run from their own computer."""
    with pytest.raises(m.ReportError) as e:
        m.move_issues("o", "n", runner=Gh())
    assert "your own computer" in str(e.value)


# ---------------------------------------------------------------- main()

def run_main(m, monkeypatch, capsys, argv, gh):
    monkeypatch.setattr(m.subprocess, "run", gh)
    code = m.main(["--repo", "o/n", *argv])
    cap = capsys.readouterr()
    return code, cap.out, cap.err


def test_main_where(m, monkeypatch, capsys):
    code, out, err = run_main(m, monkeypatch, capsys, ["where"], Gh())
    assert code == 0 and out == "issue https://github.com/o/n/issues?q=label%3Alookout\n" and "issues" in err


def test_main_list_and_json(m, monkeypatch, capsys):
    code, out, err = run_main(m, monkeypatch, capsys, ["list", "--limit", "5"], Gh())
    assert code == 0 and out.splitlines()[0].startswith("2026-12-17  discussion #5") and len(out.splitlines()) == 2
    code, out, err = run_main(m, monkeypatch, capsys, ["list", "--json"], Gh())
    assert code == 0 and [r["number"] for r in json.loads(out)] == [5, 3]
    code, out, err = run_main(m, monkeypatch, capsys, ["list"], Gh(discussions=[], issues=[]))
    assert code == 0 and out == ""


def test_main_post(m, monkeypatch, capsys, tmp_path):
    f = tmp_path / "r.md"
    f.write_text("@start\n" + BIG)
    gh = Gh()
    code, out, err = run_main(m, monkeypatch, capsys, ["post", "--title", "Lookout: 2026-12-21: a=b \"q\"", "--body-file", str(f)], gh)
    assert code == 0 and out == "https://github.com/o/n/issues/9\n" and "filed as an issue" in err
    assert field(gh.writes()[0], "body") == ("-f", "@start\n" + BIG) and len(gh.writes()) == 1


def test_main_post_empty_body_file(m, monkeypatch, capsys, tmp_path):
    f = tmp_path / "r.md"
    f.write_text("")
    gh = Gh()
    code, out, err = run_main(m, monkeypatch, capsys, ["post", "--title", "t", "--body-file", str(f)], gh)
    assert code == 0 and field(gh.writes()[0], "body") == ("-f", "")


def test_main_post_missing_body_file_is_a_plain_error(m, monkeypatch, capsys, tmp_path):
    """DEFECT 10 (was there before this commit). A missing --body-file gives a traceback."""
    gh = Gh()
    try:
        code, out, err = run_main(m, monkeypatch, capsys, ["post", "--title", "t", "--body-file",
                                                         str(tmp_path / "none.md")], gh)
    except FileNotFoundError:
        pytest.fail("FileNotFoundError escaped main()")
    assert code == 1 and gh.writes() == []


def test_main_view_discussion_comment_discussion_move_issues(m, monkeypatch, capsys, tmp_path):
    f = tmp_path / "c.md"
    f.write_text("x")
    gh = Gh(one={"title": "T", "html_url": "U", "created_at": "C", "body": "B"}, notes=[])
    code, out, err = run_main(m, monkeypatch, capsys, ["view", "https://github.com/o/n/discussions/5"], gh)
    assert code == 0 and "title: T" in out
    code, out, err = run_main(m, monkeypatch, capsys, ["comment", "https://github.com/o/n/discussions/5",
                                                     "--body-file", str(f)], gh)
    assert code == 1 and out == "" and "your own computer" in err
    code, out, err = run_main(m, monkeypatch, capsys, ["move-issues"], gh)
    assert code == 1 and out == "" and err.startswith("lookout_reports: ")
    assert gh.writes() == []


def test_main_other_failure_exits_1_and_files_nothing(m, monkeypatch, capsys, tmp_path):
    f = tmp_path / "r.md"
    f.write_text("b")
    gh = Gh(refusal="gh: HTTP 502 Bad Gateway\n")
    code, out, err = run_main(m, monkeypatch, capsys, ["post", "--title", "t", "--body-file", str(f)], gh)
    assert code == 1 and out == "" and "502" in err and gh.writes() == []


def test_a_gh_that_hangs_is_a_plain_error(m):
    """DEFECT 11 (was there before this commit). subprocess.TimeoutExpired is not caught."""
    def runner(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd, 60)
    with pytest.raises(m.ReportError):
        m.list_reports("o", "n", runner=runner)
