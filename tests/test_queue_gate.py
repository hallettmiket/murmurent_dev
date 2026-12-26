"""
Purpose: Tests of the queue's push check (core/queue_gate.py), run on real
         temporary git repositories: what stops a push as NEEDS PERSON, what
         stops it as FAILED, and that the numbers it reports are right.
Author: Timothy Wu (with Claude Code)
Date: 2026-12-25
Input: Temporary git repositories made by the helpers in issue_queue_fake.
Output: pytest results.
Usage: uv run --python 3.12 --extra dev pytest -q tests/test_queue_gate.py
"""
from __future__ import annotations

import os
import subprocess

import pytest

from murmurent.core import queue_gate as gate

from .issue_queue_fake import commit, git, make_clone

NOBODY = {"folders": ["/home/somebody"], "words": ["somebody", "labserver"],
          "hosts": ["labserver"]}


@pytest.fixture
def work(tmp_path):
    """A clone with a branch off main, ready for commits."""
    folder = make_clone(tmp_path)
    git(folder, "checkout", "-q", "-b", "queue/issue-7")
    return folder


def run(folder, **kw):
    kw.setdefault("local", NOBODY)
    kw.setdefault("gitignore", "*.log\n")
    return gate.check(folder, tip=git(folder, "rev-parse", "main"), **kw)


def kinds(result):
    return [f.kind for f in result.failures]


# ---- a clean branch -----------------------------------------------------------------------

def test_a_clean_branch_passes_with_the_right_numbers(work):
    commit(work, "src/tool.py", "a = 1\nb = 2\n", "Add the tool")
    commit(work, "tests/test_tool.py", "def test_a():\n    assert True\n", "Test it")
    commit(work, "README.md", "# repo\nmore\n", "Say more")
    result = run(work)
    assert result.result == ""
    assert result.commits == 3
    assert result.files_changed == 3
    assert (result.insertions, result.deletions) == (5, 0)
    assert (result.tests_changed, result.tests_deleted) == (1, 0)
    assert result.base == git(work, "rev-parse", "main")
    assert result.head == git(work, "rev-parse", "HEAD")
    assert result.summary() == "3 commits read; 0 sensitive paths; nothing skipped"
    assert result.identities == ["Test <test@example.invalid>"]
    assert result.messages == ["Add the tool", "Test it", "Say more"]


def test_the_base_is_where_the_branch_left_even_after_main_moved(work):
    left = git(work, "rev-parse", "main")
    commit(work, "a.py", "a = 1\n", "Mine")
    git(work, "checkout", "-q", "main")
    commit(work, "other.py", "x = 1\n", "Somebody else's")
    git(work, "checkout", "-q", "queue/issue-7")
    result = run(work)
    assert result.base == left
    assert result.commits == 1 and result.files_changed == 1


def test_a_deleted_test_file_is_counted(work):
    commit(work, "tests/test_old.py", "def test_x():\n    pass\n", "Add")
    git(work, "checkout", "-q", "main")
    git(work, "merge", "-q", "--ff-only", "queue/issue-7")
    git(work, "checkout", "-q", "queue/issue-7")
    git(work, "rm", "-q", "tests/test_old.py")
    git(work, "commit", "-q", "-m", "Remove the old test")
    result = run(work)
    assert (result.tests_changed, result.tests_deleted) == (0, 1)
    assert result.deletions == 2


def test_an_empty_branch_reads_no_commits(work):
    result = run(work)
    assert result.commits == 0 and result.result == ""


# ---- NEEDS PERSON -------------------------------------------------------------------------

@pytest.mark.parametrize("path", [
    ".github/workflows/ci.yml", ".claude/settings.json", "docs/.vscode/tasks.json",
    ".mcp.json", ".murmurent.yaml", ".gitignore", ".gitattributes", ".gitmodules",
    "pyproject.toml", "uv.lock", "setup.py", "setup.cfg", "requirements.txt",
    "requirements-dev.txt", "Makefile", "conftest.py", "tests/conftest.py", "CLAUDE.md",
    "mkdocs.yml", "overrides/main.html", "scripts/setup.sh", "agents/oracle.md",
    "rules/voice.md", "skills/x/SKILL.md", "output_styles/plain_english.md",
    "templates/a.md", "release/check_allowlist.py", "src/murmurent/hooks/raw_guard.py",
    "src/murmurent/mcp/oracle_server.py", "src/murmurent/core/harness_policy.py",
    ".GitHub/workflows/ci.yml", "PYPROJECT.TOML", "sub/pyproject.toml",
    # the queue's own code and checks, and what installs the hooks
    "src/murmurent/core/queue_gate.py", "src/murmurent/core/queue_text.py",
    "src/murmurent/core/issue_queue.py", "src/murmurent/core/secret_scan.py",
    "src/murmurent/commands/install_cmd.py", "src/murmurent/commands/queue_cmd.py",
    # git hooks, wherever a tool keeps them
    ".githooks/pre-push", "sub/.husky/pre-commit", "hooks/pre-push", ".pre-commit-config.yaml",
    # what other agent programs and editors read
    "AGENTS.md", "sub/GEMINI.md", ".agents/rules.md", ".cursor/rules/a.mdc",
    # what a test run, a shell or a build reads
    "pytest.ini", "tox.ini", "noxfile.py", "sitecustomize.py", "src/usercustomize.py",
    "tests/__init__.py", ".envrc", ".devcontainer/devcontainer.json", "Dockerfile",
    "docker/Dockerfile.gpu", "environment.yml", "requirements/dev.txt", "package.json",
    ".Rprofile",
])
def test_paths_a_person_must_look_at(path):
    assert gate.needs_person(path)


@pytest.mark.parametrize("path", [
    "src/murmurent/core/cert_projects.py", "docs/issue_queue.md", "tests/test_x.py",
    "src/scripts/run.py", "docs/agents/list.md", "src/murmurent/core/harness.md",
    "requirements.md", "github/readme.md", "docs/hooks/notes.md", "src/tests/__init__.py",
    "docs/package.json.md", "exp/3_qc/environment.yaml",
])
def test_paths_that_do_not_need_a_person(path):
    assert not gate.needs_person(path)


def test_a_repository_adds_its_own_paths():
    extra = ["exp/shared/", "*.sql", "src/pipeline/config.py"]
    assert gate.needs_person("exp/shared/run.py", extra)
    assert gate.needs_person("db/schema.sql", extra)
    assert gate.needs_person("src/pipeline/config.py", extra)
    assert not gate.needs_person("exp/3_qc/run.py", extra)


def test_a_sensitive_path_ends_the_run_as_needs_person(work):
    commit(work, "src/tool.py", "a = 1\n", "Add the tool")
    commit(work, ".github/workflows/ci.yml", "on: push\n", "Change what runs")
    result = run(work)
    assert result.result == gate.RESULT_PERSON
    assert result.sensitive == [".github/workflows/ci.yml"]
    assert result.summary() == ("2 commits read; 1 sensitive path; nothing skipped; "
                                "not pushed")
    assert ".github" not in result.summary()
    assert any(".github/workflows/ci.yml" in line for line in result.local_lines())


def test_a_sensitive_path_touched_and_then_put_back_still_counts(work):
    commit(work, "pyproject.toml", "[project]\n", "Add")
    git(work, "rm", "-q", "pyproject.toml")
    git(work, "commit", "-q", "-m", "Take it away again")
    result = run(work)
    assert result.files_changed == 0
    assert result.sensitive == ["pyproject.toml"]


def test_the_repository_s_own_list_is_used(work):
    commit(work, "exp/shared/run.py", "a = 1\n", "Change shared code")
    assert run(work).result == ""
    assert run(work, extra_paths=["exp/shared/"]).result == gate.RESULT_PERSON


def test_failed_wins_over_needs_person(work):
    commit(work, "pyproject.toml", "[project]\n", "Add")
    commit(work, "big.txt", "x" * (gate.MAX_FILE_BYTES + 1), "Add a big file")
    assert run(work).result == gate.RESULT_FAILED


# ---- FAILED -------------------------------------------------------------------------------

def test_a_symbolic_link_fails(work):
    os.symlink("README.md", work / "link.md")
    git(work, "add", "-A")
    git(work, "commit", "-q", "-m", "Add a link")
    result = run(work)
    assert result.result == gate.RESULT_FAILED
    assert "a symbolic link" in kinds(result)


def test_a_submodule_fails(work, tmp_path):
    other = tmp_path / "other"
    git(tmp_path, "init", "-q", "-b", "main", str(other))
    commit(other, "a.txt", "a\n", "first")
    sha = git(other, "rev-parse", "HEAD")
    git(work, "update-index", "--add", "--cacheinfo", f"160000,{sha},vendor/other")
    git(work, "commit", "-q", "-m", "Add a submodule")
    result = run(work)
    assert "a submodule" in kinds(result)
    assert result.result == gate.RESULT_FAILED


def test_a_new_binary_file_fails(work):
    (work / "blob.bin").write_bytes(b"\x00\x01\x02" * 20)
    git(work, "add", "-A")
    git(work, "commit", "-q", "-m", "Add a binary")
    assert "a new binary file" in kinds(run(work))


def test_a_new_binary_file_fails_whatever_the_same_bytes_did_earlier(work):
    """The same bytes first written over an existing file, then added as a
    new file: the new file is still a new binary file."""
    data = b"\x00\x01\x02" * 20
    (work / "README.md").write_bytes(data)
    git(work, "add", "-A")
    git(work, "commit", "-q", "-m", "Overwrite")
    (work / "new.bin").write_bytes(data)
    git(work, "add", "-A")
    git(work, "commit", "-q", "-m", "The same bytes as a new file")
    result = run(work)
    assert [f.where for f in result.failures if f.kind == "a new binary file"] == ["new.bin"]


def test_a_binary_file_added_and_then_removed_still_fails(work):
    (work / "blob.bin").write_bytes(b"\x00\x01\x02" * 20)
    git(work, "add", "-A")
    git(work, "commit", "-q", "-m", "Add a binary")
    git(work, "rm", "-q", "blob.bin")
    git(work, "commit", "-q", "-m", "Remove it")
    assert "a new binary file" in kinds(run(work))


def test_a_file_made_executable_needs_a_person(work):
    commit(work, "tool.py", "print(1)\n", "Add a tool")
    assert run(work).result == ""
    (work / "tool.py").chmod(0o755)
    git(work, "add", "-A")
    git(work, "commit", "-q", "-m", "Make it run")
    result = run(work)
    assert result.result == gate.RESULT_PERSON
    assert result.made_to_run == ["tool.py"]
    assert any("made executable" in line for line in result.local_lines())


def test_a_new_executable_file_needs_a_person(work):
    (work / "run.sh").write_text("echo hello\n")
    (work / "run.sh").chmod(0o755)
    git(work, "add", "-A")
    git(work, "commit", "-q", "-m", "Add a script")
    assert run(work).result == gate.RESULT_PERSON


def test_the_check_reads_the_real_commit_not_one_shown_in_its_place(work):
    """`git replace` shows one commit in place of another on this computer;
    a push sends the real one, so the check must read the real one."""
    commit(work, "notes.txt", "clean\n", "Clean work")
    clean = git(work, "rev-parse", "HEAD").strip()
    git(work, "reset", "-q", "--hard", "HEAD~1")
    (work / "blob.bin").write_bytes(b"\x00\x01\x02" * 20)
    git(work, "add", "-A")
    git(work, "commit", "-q", "-m", "Add a binary")
    real = git(work, "rev-parse", "HEAD").strip()
    git(work, "replace", real, clean)
    result = run(work)
    assert result.head == real
    assert "a new binary file" in kinds(result)


def test_a_file_over_one_megabyte_fails(work):
    commit(work, "big.txt", "x" * (gate.MAX_FILE_BYTES + 1), "Add a big file")
    result = run(work)
    assert "a file over 1 MB" in kinds(result)
    commit(work, "big.txt", "small\n", "Shrink it")
    assert "a file over 1 MB" in kinds(run(work)), "it is still in the history"


def test_a_file_of_exactly_one_megabyte_passes(work):
    commit(work, "edge.txt", "x" * gate.MAX_FILE_BYTES, "Add")
    assert "a file over 1 MB" not in kinds(run(work))


@pytest.mark.parametrize("path", ["immutable/p/a.csv", "data/append_only/p/a.csv",
                                  "raw/a.csv", "x/refined/a.csv"])
def test_a_governed_path_fails(work, path):
    commit(work, path, "a,b\n", "Add data")
    assert "a path under the data root" in kinds(run(work))


def test_a_worktree_under_the_data_root_fails(work):
    commit(work, "a.py", "a = 1\n", "Add")
    result = run(work, env={"MURMURENT_DATA_ROOT": str(work.parent)})
    assert "a path under the data root" in kinds(result)


@pytest.mark.parametrize("path", [".env", "config/id_rsa", "keys/server.pem"])
def test_a_secret_shaped_name_fails(work, path):
    commit(work, path, "nothing\n", "Add")
    assert "a file with a secret-shaped name" in kinds(run(work))


def test_a_path_the_default_branch_ignores_fails(work):
    (work / "run.log").write_text("line\n")
    git(work, "add", "-f", "run.log")
    git(work, "commit", "-q", "-m", "Force a log in")
    result = run(work)
    assert "a path the default branch's .gitignore ignores" in kinds(result)


def test_the_ignore_list_is_the_one_handed_in_not_the_worktree_s(work):
    commit(work, "notes.tmp", "x\n", "Add")
    assert run(work).result == ""
    assert run(work, gitignore="*.tmp\n").result == gate.RESULT_FAILED
    assert gate.ignored_by(["a.tmp", "b/c.tmp", "d.py"], "*.tmp\n!b/c.tmp\n") == {"a.tmp"}
    assert gate.ignored_by(["build/x.py", "src/keep.py"], "build/\n") == {"build/x.py"}
    assert gate.ignored_by(["a.tmp"], "") == set()
    assert gate.ignored_by(["a.tmp"], None) == set()


def test_a_merge_commit_fails(work):
    commit(work, "a.py", "a = 1\n", "Mine")
    git(work, "checkout", "-q", "main")
    commit(work, "b.py", "b = 1\n", "Theirs")
    git(work, "checkout", "-q", "queue/issue-7")
    git(work, "merge", "-q", "--no-ff", "-m", "Merge main", "main")
    result = run(work)
    assert "a merge commit" in kinds(result)
    assert result.result == gate.RESULT_FAILED


def test_a_line_that_silences_the_secret_scan_fails(work):
    pragma = "# pragma: " + "allowlist secret"
    commit(work, "a.py", f"KEY = 'x'  {pragma}\n", "Add")
    assert "a line that silences the secret scan" in kinds(run(work))


def test_a_secret_in_an_added_line_fails_and_is_never_printed(work):
    token = "ghp_" + "a1B2" * 9
    commit(work, "a.py", f"TOKEN = '{token}'\n", "Add")
    result = run(work)
    assert "something that looks like a secret" in kinds(result)
    shown = "\n".join(result.local_lines()) + result.summary()
    assert token not in shown


def test_a_secret_removed_in_a_later_commit_still_fails(work):
    token = "ghp_" + "a1B2" * 9
    commit(work, "a.py", f"TOKEN = '{token}'\n", "Add")
    commit(work, "a.py", "TOKEN = None\n", "Take it out")
    assert "something that looks like a secret" in kinds(run(work))


def test_a_secret_in_a_commit_message_fails(work):
    token = "ghp_" + "a1B2" * 9
    commit(work, "a.py", "a = 1\n", f"Add\n\nthe token is {token}")
    result = run(work)
    assert any(f.kind == "something that looks like a secret" and f.where == "commit message"
               for f in result.failures)


@pytest.mark.parametrize("text", ["path = '/home/somebody/data'", "ssh labserver",
                                  "# written by Somebody"])
def test_this_computer_s_names_in_an_added_line_fail(work, text):
    commit(work, "a.py", text + "\n", "Add")
    assert run(work).result == gate.RESULT_FAILED


def test_this_computer_s_names_in_a_commit_message_fail(work):
    commit(work, "a.py", "a = 1\n", "Add\n\nran on labserver")
    result = run(work)
    assert result.result == gate.RESULT_FAILED
    assert all("labserver" not in f.line() for f in result.failures)


def test_a_removed_line_with_a_local_name_is_not_held_against_the_branch(work):
    git(work, "checkout", "-q", "main")
    commit(work, "old.py", "ssh labserver\n", "Old line")
    git(work, "checkout", "-q", "queue/issue-7")
    git(work, "merge", "-q", "--ff-only", "main")
    commit(work, "old.py", "ssh the_server\n", "Remove the name")
    assert run(work).result == ""


def test_a_host_name_in_the_name_a_commit_is_signed_with_fails(work):
    (work / "a.py").write_text("a = 1\n")
    git(work, "add", "-A")
    who = ["-c", "user.name=Somebody", "-c", "user.email=somebody@labserver"]
    subprocess.run(["git", *who, "commit", "-q", "-m", "Add"], cwd=work, check=True)
    result = run(work)
    assert result.identities == ["Somebody <somebody@labserver>"]
    assert any(f.where.startswith("the name or address") for f in result.failures)
    assert any("Somebody <somebody@labserver>" in line for line in result.local_lines())


def test_every_commit_is_read_however_many_there_are(work):
    for n in range(30):
        commit(work, "a.py", f"a = {n}\n", f"Step {n}")
    token = "ghp_" + "a1B2" * 9
    git(work, "checkout", "-q", "main")
    git(work, "checkout", "-q", "queue/issue-7")
    commit(work, "b.py", f"T = '{token}'\n", "Slip one in")
    for n in range(30):
        commit(work, "a.py", f"a = {n + 100}\n", f"More {n}")
    commit(work, "b.py", "T = None\n", "Take it out")
    result = run(work)
    assert result.commits == 62
    assert "something that looks like a secret" in kinds(result)


# ---- when the check itself cannot be trusted ----------------------------------------------

def test_it_refuses_when_murmurent_is_loaded_from_inside_the_worktree(work, monkeypatch):
    import murmurent

    inside = work / "src" / "murmurent" / "__init__.py"
    monkeypatch.setattr(murmurent, "__file__", str(inside))
    with pytest.raises(gate.GateRefused) as refused:
        run(work)
    assert "usual murmurent command" in str(refused.value)


def test_a_tip_git_does_not_know_is_a_failure_not_a_pass(work):
    commit(work, "a.py", "a = 1\n", "Add")
    result = gate.check(work, tip="0" * 40, local=NOBODY)
    assert result.unfinished and result.result == gate.RESULT_FAILED
    assert "the scan could not finish" in result.summary()


def test_a_folder_that_is_not_a_repository_is_a_failure(tmp_path):
    result = gate.check(tmp_path, tip="main", local=NOBODY)
    assert result.result == gate.RESULT_FAILED


def test_git_settings_of_the_worktree_cannot_hide_a_change(work):
    """A branch cannot switch off the reading of its own changes with a
    text conversion or an outside comparison program."""
    token = "ghp_" + "a1B2" * 9
    (work / ".gitattributes").write_text("*.dat diff=hide\n")
    git(work, "config", "diff.hide.textconv", "true")
    git(work, "config", "diff.external", "true")
    commit(work, "a.dat", f"T = '{token}'\n", "Add")
    assert "something that looks like a secret" in kinds(run(work))


def test_added_lines_are_numbered_as_in_the_file():
    patch = (b"diff --git a/x.py b/x.py\n--- a/x.py\n+++ b/x.py\n@@ -2,0 +3,2 @@\n"
             b"+one\n+two\n@@ -9 +11 @@\n-old\n+new\n"
             b"diff --git a/y.py b/y.py\nnew file mode 100644\n--- /dev/null\n+++ b/y.py\n"
             b"@@ -0,0 +1 @@\n++++ b/looks like a header\n")
    assert gate._added_lines(patch) == [
        ("x.py", 3, "one"), ("x.py", 4, "two"), ("x.py", 11, "new"),
        ("y.py", 1, "+++ b/looks like a header")]


def test_is_test_file():
    for path in ("tests/test_a.py", "test/a.R", "src/test_x.py", "pkg/x_test.go",
                 "ui/a.test.ts", "tests/conftest.py"):
        assert gate.is_test_file(path), path
    for path in ("src/contest.py", "docs/testing.md", "src/latest/a.py"):
        assert not gate.is_test_file(path), path



# ---- a clone that holds only part of the files ---------------------------------------------

def _partial_with_a_missing_file(work, tmp_path):
    """The clone is told its missing files come from origin, the fetch from
    origin is made to leave a mark, and the branch gets a commit naming a
    file the clone does not hold."""
    mark = tmp_path / "fetched"
    for key, value in (("core.repositoryformatversion", "1"), ("extensions.partialClone", "origin"),
                       ("remote.origin.promisor", "true"),
                       ("remote.origin.partialclonefilter", "blob:none"),
                       ("remote.origin.uploadpack", f"touch '{mark}';")):
        git(work, "config", key, value)
    absent = "1234567890abcdef1234567890abcdef12345678"
    tree = subprocess.run(["git", "mktree", "--missing"], cwd=str(work), text=True,
                          input=f"100644 blob {absent}\tabsent.txt\n", capture_output=True,
                          check=True).stdout.strip()
    new = git(work, "commit-tree", tree, "-p", "HEAD", "-m", "Partial\n\nThe note.")
    git(work, "update-ref", "HEAD", new)
    return mark


def test_the_check_does_not_fetch_a_file_the_clone_does_not_hold(work, tmp_path):
    """It stops, counts as FAILED, and tells the member to fetch the file
    themselves. Nothing is fetched on the way."""
    commit(work, "docs/a.md", "text\n", "Add a page\n\nThe note.")
    mark = _partial_with_a_missing_file(work, tmp_path)
    result = run(work)
    assert not mark.exists()
    assert result.unfinished and result.failures
    [finding] = [f for f in result.failures if f.kind == "the scan could not finish"]
    assert "does not fetch a missing file" in finding.where and "--filter" in finding.where


def test_the_check_is_not_run_in_such_a_clone_by_a_git_that_would_fetch(work, tmp_path,
                                                                         monkeypatch):
    from murmurent.core import issue_queue as q

    commit(work, "docs/a.md", "text\n", "Add a page\n\nThe note.")
    mark = _partial_with_a_missing_file(work, tmp_path)
    monkeypatch.setitem(q._LAZY_OFF, "answer", False)
    result = run(work)
    assert result.unfinished and not mark.exists()
    assert "cannot be told not to fetch" in result.failures[0].where


def test_an_ssh_program_that_cannot_be_read_ends_the_check_as_unfinished(work, monkeypatch):
    """The check hands git the member's own ssh program like every other
    command of the queue. When that cannot be read the check does not pass
    and does not end in a traceback."""
    from murmurent.core import issue_queue as q

    commit(work, "docs/a.md", "text\n", "Add a page\n\nThe note.")

    def unread():
        raise q.QueueError("git did not say in time what your own settings give for "
                           "core.sshCommand")

    monkeypatch.setattr(q, "_own_ssh_command", unread)
    result = run(work)
    assert result.unfinished and "core.sshCommand" in result.failures[0].where
