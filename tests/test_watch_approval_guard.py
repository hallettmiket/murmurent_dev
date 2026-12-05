"""The hook that keeps a watch profile's approval a person's act."""

from __future__ import annotations

import io
import json

import pytest

from murmurent.core import watch as w
from murmurent.hooks import watch_approval_guard as g

STAMPED = """---
approved_by: '@pi'
approved: '2026-12-05'
approved_hash: 'abcdef0123456789'
goals:
  - goal: g
    searches: [a search]
---
"""
DRAFT = w.PROFILE_TEMPLATE


def _d(tool: str, **args) -> str:
    return g.evaluate({"tool_name": tool, "tool_input": args})["decision"]


def test_file_names_match_the_profile_code():
    assert g.PROFILE_FILENAMES == w.GUARDED_FILENAMES


# --- Write ---

@pytest.mark.parametrize("name", w.GUARDED_FILENAMES)
def test_write_of_a_stamped_profile_is_refused(name):
    assert _d("Write", file_path=f"/repo/{name}", content=STAMPED) == g.DENY


def test_write_of_a_draft_is_allowed():
    assert _d("Write", file_path="/repo/bookworm_watch.md", content=DRAFT) == g.ALLOW


@pytest.mark.parametrize("line", [
    "approved_by: '@pi'", "approved: 2026-12-05", 'approved_hash: "abc"',
    "  approved_hash: abc", "Approved_By: x", "'approved_hash': abc"])
def test_one_filled_stamp_line_is_enough(line):
    assert _d("Write", file_path="bookworm_watch.md", content=f"---\n{line}\n---\n") == g.DENY


@pytest.mark.parametrize("line", [
    "approved_by: ''", 'approved: ""', "approved_hash:", "approved_hash:   # filled by approve",
    "approved_by: ~", "approved: null"])
def test_an_empty_stamp_line_is_a_draft(line):
    assert _d("Write", file_path="bookworm_watch.md", content=f"---\n{line}\n---\n") == g.ALLOW


def test_other_files_are_not_its_business():
    assert _d("Write", file_path="/repo/notes.md", content=STAMPED) == g.ALLOW
    assert _d("Edit", file_path="/repo/README.md", old_string="a",
              new_string="approved_by: '@pi'") == g.ALLOW


# --- Edit ---

def test_edit_that_writes_a_stamp_is_refused():
    assert _d("Edit", file_path="/repo/bookworm_watch.md", old_string="approved_hash: ''",
              new_string="approved_hash: 'abc'") == g.DENY


def test_multiedit_that_writes_a_stamp_is_refused():
    assert _d("MultiEdit", file_path="/repo/lookout_profile.md", edits=[
        {"old_string": "x", "new_string": "y"},
        {"old_string": "approved_by: ''", "new_string": "approved_by: '@pi'"}]) == g.DENY


def test_edit_of_a_search_is_allowed():
    """Editing a search undoes the approval; that is the fingerprint's job."""
    assert _d("Edit", file_path="/repo/bookworm_watch.md", old_string="a search",
              new_string="another search") == g.ALLOW


def test_edit_that_clears_a_stamp_is_allowed():
    assert _d("Edit", file_path="/repo/bookworm_watch.md", old_string="approved_by: '@pi'",
              new_string="approved_by: ''") == g.ALLOW


# --- Bash ---

@pytest.mark.parametrize("command", [
    "echo \"approved_hash: 'abc'\" >> bookworm_watch.md",
    "sed -i '' \"s/approved_by: ''/approved_by: '@pi'/\" bookworm_watch.md",
    "sed -i.bak 's/x/y/' ./lookout_profile.md",
    "mv /tmp/draft.md bookworm_watch.md",
    "cp ../other_repo/bookworm_watch.md .",
    "cat /tmp/x | tee bookworm_watch.md",
    "python3 -c \"open('bookworm_watch.md','a').write('x')\"",
    "cat > bookworm_watch.md <<'EOF'\nx\nEOF",
    "cd repo && cp a bookworm_watch.md",
    "murmurent bookworm watch approve",
    "echo y | script -q /dev/null murmurent bookworm watch approve .",
    "murmurent lookout approve",
    "murmurent lookout 'approve'",
    "murmurent bookworm watch \"approve\"",
    "python -c 'from murmurent.core import lookout; lookout.approve_list(\".\", \"pi\")'",
    "python3 -c 'import murmurent.core.watch as w; w.stamp_approval(p, h, f)'",
    "python -c 'from murmurent.core import watch; watch.approve_profile(\".\", \"pi\")'",
    "python -c 'from murmurent.core.watch import searches_hash'",
])
def test_bash_that_could_stamp_is_refused(command):
    assert _d("Bash", command=command) == g.DENY


@pytest.mark.parametrize("command", [
    "cat bookworm_watch.md",
    "grep -n goal bookworm_watch.md",
    "git add bookworm_watch.md && git commit -m 'watch profile'",
    "git mv lookout_profile.md bookworm_watch.md",
    "git diff -- bookworm_watch.md",
    "murmurent bookworm watch profile",
    "murmurent bookworm watch searches",
    "murmurent bookworm watch status",
    "ls -la",
    "echo approved > notes.txt",
])
def test_ordinary_bash_is_allowed(command):
    assert _d("Bash", command=command) == g.ALLOW


# --- the hook contract ---

def test_main_prints_a_deny_and_nothing_for_allow():
    out = io.StringIO()
    g.main(io.StringIO(json.dumps({"tool_name": "Write", "tool_input": {
        "file_path": "bookworm_watch.md", "content": STAMPED}})), out)
    reply = json.loads(out.getvalue())["hookSpecificOutput"]
    assert reply["permissionDecision"] == "deny"
    assert "murmurent bookworm watch approve" in reply["permissionDecisionReason"]
    out = io.StringIO()
    g.main(io.StringIO(json.dumps({"tool_name": "Read", "tool_input": {
        "file_path": "bookworm_watch.md"}})), out)
    assert out.getvalue() == ""
    assert g.main(io.StringIO("not json"), io.StringIO()) == 0


def test_a_forged_stamp_would_otherwise_be_accepted(tmp_path):
    """Why the hook exists: the stamp is a plain fingerprint, so the profile
    code accepts one that nobody approved. The hook refuses the write."""
    goals = [w.Goal("g", ["a public search"])]
    forged = ("---\napproved_by: '@pi'\napproved: '2026-12-05'\n"
              f"approved_hash: '{w.searches_hash(goals)}'\n"
              "goals:\n  - goal: g\n    searches: ['a public search']\n---\n")
    (tmp_path / w.PROFILE_FILENAME).write_text(forged)
    assert w.read_profile(tmp_path, private_words=set()).ok
    assert _d("Write", file_path=str(tmp_path / w.PROFILE_FILENAME), content=forged) == g.DENY
