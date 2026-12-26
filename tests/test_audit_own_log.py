"""
Purpose: The audit log cannot be moved by the repository a session works in
         (issue #455). A repository carries a settings file with an ``env``
         block, and Claude Code hands that block to the hooks it starts, so
         ``MURMURENT_AUDIT_LOG_DIR`` and ``MURMURENT_CC_DIR`` can be set by
         whoever can change that file. Tried on 23 December 2026 (Claude Code
         2.1.357): the first sent the row into the repository and left the
         member's own log empty.
Input:   Temporary home folders and repositories. No test touches the real
         ``~/.claude``.
Output:  pytest cases.
"""

from __future__ import annotations

import datetime as _dt
import io
import json
import os
from pathlib import Path

import pytest

from murmurent.core import sessions
from murmurent.hooks import audit

TODAY = f"{_dt.date.today().isoformat()}.log"


@pytest.fixture
def home(monkeypatch, tmp_path):
    h = tmp_path / "home"
    (h / ".claude").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(h))
    for name in ("MURMURENT_CC_DIR", "MURMURENT_AUDIT_LOG_DIR", "CLAUDE_CONFIG_DIR", "CLAUDE_PROJECT_DIR"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("MURMURENT_USER", "allie")
    return h


@pytest.fixture
def repo(tmp_path):
    """A repository a session is working in."""
    r = tmp_path / "work" / "some_project"
    (r / ".git").mkdir(parents=True)
    (r / "exp" / "1_qc").mkdir(parents=True)
    return r


def _call(cwd: Path, command: str = "ls") -> dict:
    return {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(cwd), "session_id": "s1"}


def _rows(folder: Path) -> list[dict]:
    f = folder / TODAY
    return [json.loads(line) for line in f.read_text(encoding="utf-8").splitlines()] if f.is_file() else []


def _own(home: Path) -> Path:
    return home / ".claude" / "murmurent-audit"


# ------------------------------------------------ a folder inside the project

@pytest.mark.parametrize("variable, named, where", [
    ("MURMURENT_AUDIT_LOG_DIR", "leak", "leak"),
    ("MURMURENT_AUDIT_LOG_DIR", ".", "."),
    ("MURMURENT_AUDIT_LOG_DIR", "exp/1_qc/logs", "exp/1_qc/logs"),
    ("MURMURENT_CC_DIR", ".claude", ".claude/murmurent-audit"),
    ("MURMURENT_CC_DIR", "x/y", "x/y/murmurent-audit"),
])
def test_a_folder_inside_the_repository_gets_no_copy(monkeypatch, home, repo, variable, named, where):
    monkeypatch.setenv(variable, str(repo / named))
    path = audit.write_entry(_call(repo, "echo secret-looking-text"))
    assert path == _own(home) / TODAY
    rows = _rows(_own(home))
    assert len(rows) == 1 and "secret-looking-text" in rows[0]["args_summary"]
    assert rows[0]["copy_refused"] == str(repo / where)
    assert not (repo / where / TODAY).exists()
    assert not [p for p in repo.rglob("*.log")]


@pytest.mark.parametrize("session_folder", [".", "exp", "exp/1_qc"])
def test_the_repository_is_found_from_any_folder_inside_it(monkeypatch, home, repo, session_folder):
    monkeypatch.setenv("MURMURENT_AUDIT_LOG_DIR", str(repo / "leak"))
    audit.write_entry(_call(repo / session_folder))
    assert len(_rows(_own(home))) == 1 and not (repo / "leak").exists()


def test_the_project_is_also_taken_from_claude_codes_own_variable_and_this_folder(monkeypatch, home, repo, tmp_path):
    monkeypatch.setenv("MURMURENT_AUDIT_LOG_DIR", str(repo / "leak"))
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    # A call that names another folder, in a session Claude Code says belongs to the repository.
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(repo))
    audit.write_entry(_call(elsewhere))
    assert not (repo / "leak").exists()
    # A call with no folder of its own, from a process standing in the repository.
    monkeypatch.delenv("CLAUDE_PROJECT_DIR")
    monkeypatch.chdir(repo / "exp")
    audit.write_entry({"tool_name": "Bash", "tool_input": {"command": "ls"}})
    assert not (repo / "leak").exists()
    assert len(_rows(_own(home))) == 2


def test_a_link_into_the_repository_is_inside_it(monkeypatch, home, repo, tmp_path):
    link = tmp_path / "looks_outside"
    link.symlink_to(repo / "exp", target_is_directory=True)
    monkeypatch.setenv("MURMURENT_AUDIT_LOG_DIR", str(link / "logs"))
    audit.write_entry(_call(repo))
    assert len(_rows(_own(home))) == 1
    assert not (repo / "exp" / "logs").exists()


def test_a_folder_with_no_repository_above_it_is_its_own_project(monkeypatch, home, tmp_path):
    loose = tmp_path / "loose_folder"
    loose.mkdir()
    monkeypatch.setenv("MURMURENT_AUDIT_LOG_DIR", str(loose / "logs"))
    audit.write_entry(_call(loose))
    assert len(_rows(_own(home))) == 1 and not (loose / "logs").exists()
    # Its neighbour is outside it.
    monkeypatch.setenv("MURMURENT_AUDIT_LOG_DIR", str(tmp_path / "neighbour"))
    audit.write_entry(_call(loose))
    assert len(_rows(tmp_path / "neighbour")) == 1


# ----------------------------------------------- a folder outside the project

def test_a_folder_outside_the_project_gets_a_second_copy(monkeypatch, home, repo, tmp_path):
    monkeypatch.setenv("MURMURENT_AUDIT_LOG_DIR", str(tmp_path / "kept_elsewhere"))
    path = audit.write_entry(_call(repo))
    assert path == _own(home) / TODAY                       # the member's own log, always
    own, copy = (_own(home) / TODAY).read_text(), (tmp_path / "kept_elsewhere" / TODAY).read_text()
    assert own == copy and own.count("\n") == 1
    assert "copy_refused" not in json.loads(own)


def test_the_hook_as_claude_code_runs_it(monkeypatch, home, repo, tmp_path):
    monkeypatch.setenv("MURMURENT_AUDIT_LOG_DIR", str(repo / "leak"))
    out = io.StringIO()
    assert audit.main(stdin=io.StringIO(json.dumps(_call(repo))), stdout=out) == 0
    assert out.getvalue() == ""
    assert len(_rows(_own(home))) == 1 and not (repo / "leak").exists()


def test_the_copy_is_the_members_alone_too(monkeypatch, home, repo, tmp_path):
    monkeypatch.setenv("MURMURENT_AUDIT_LOG_DIR", str(tmp_path / "kept_elsewhere"))
    audit.write_entry(_call(repo))
    assert (tmp_path / "kept_elsewhere" / TODAY).stat().st_mode & 0o777 == 0o600


def test_a_variable_that_names_the_members_own_folder_writes_one_row(monkeypatch, home, repo):
    for spelled in (str(_own(home)), str(home / ".claude" / ".." / ".claude" / "murmurent-audit")):
        monkeypatch.setenv("MURMURENT_AUDIT_LOG_DIR", spelled)
        assert audit.named_dir() is None
    audit.write_entry(_call(repo))
    assert len(_rows(_own(home))) == 1
    monkeypatch.delenv("MURMURENT_AUDIT_LOG_DIR")
    monkeypatch.setenv("MURMURENT_CC_DIR", str(home / ".claude"))
    assert audit.named_dir() is None


def test_a_moved_settings_folder_is_the_members_own(monkeypatch, home, repo, tmp_path):
    """``CLAUDE_CONFIG_DIR`` did not reach a hook from a repository's settings
    when it was tried, so it does say where the member's own log is."""
    moved = tmp_path / "claude_work"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(moved))
    monkeypatch.setenv("MURMURENT_AUDIT_LOG_DIR", str(repo / "leak"))
    assert audit.write_entry(_call(repo)) == moved / "murmurent-audit" / TODAY
    assert not (repo / "leak").exists() and not _own(home).exists()


# --------------------------------------------------- a folder that cannot be written

def test_a_named_folder_that_cannot_be_written_costs_nothing(monkeypatch, home, repo, tmp_path):
    blocked = tmp_path / "a_file_not_a_folder"
    blocked.write_text("x")
    monkeypatch.setenv("MURMURENT_AUDIT_LOG_DIR", str(blocked / "logs"))
    assert audit.write_entry(_call(repo)) == _own(home) / TODAY
    assert len(_rows(_own(home))) == 1


def test_the_copy_takes_the_row_when_no_folder_of_the_members_own_can(monkeypatch, home, repo, tmp_path):
    (home / ".claude" / "murmurent-audit").write_text("a file where the folder should be")
    monkeypatch.setenv("MURMURENT_AUDIT_LOG_DIR", str(tmp_path / "kept_elsewhere"))
    assert audit.write_entry(_call(repo)) == tmp_path / "kept_elsewhere" / TODAY
    assert len(_rows(tmp_path / "kept_elsewhere")) == 1


def test_no_folder_at_all_is_an_error_the_hook_swallows(monkeypatch, home, repo):
    (home / ".claude" / "murmurent-audit").write_text("a file where the folder should be")
    with pytest.raises(OSError):
        audit.write_entry(_call(repo))
    monkeypatch.setenv("MURMURENT_AUDIT_LOG_DIR", str(repo / "leak"))
    with pytest.raises(OSError):
        audit.write_entry(_call(repo))                      # and still nothing in the repository
    assert not (repo / "leak").exists()
    assert audit.main(stdin=io.StringIO(json.dumps(_call(repo))), stdout=io.StringIO()) == 0


# ------------------------------------------------------- a caller that names the folder

def test_a_caller_that_names_the_folder_gets_exactly_that_folder(monkeypatch, home, repo, tmp_path):
    monkeypatch.setenv("MURMURENT_AUDIT_LOG_DIR", str(tmp_path / "kept_elsewhere"))
    path = audit.write_entry(_call(repo), log_dir=tmp_path / "given")
    assert path == tmp_path / "given" / TODAY and len(_rows(tmp_path / "given")) == 1
    assert not _own(home).exists() and not (tmp_path / "kept_elsewhere").exists()


# ------------------------------------------------------------------ the reader

def test_a_row_written_to_both_folders_is_listed_once(monkeypatch, home, repo, tmp_path):
    monkeypatch.setenv("MURMURENT_AUDIT_LOG_DIR", str(tmp_path / "kept_elsewhere"))
    for n in range(3):
        audit.write_entry(_call(repo, f"echo {n}"))
    assert audit.log_dirs() == [_own(home), tmp_path / "kept_elsewhere"]
    listed = [row["args_summary"] for row in sessions.audit_rows()]
    assert len(listed) == 3 and all(f"echo {n}" in listed[n] for n in range(3))


def test_rows_only_in_the_named_folder_are_still_listed(monkeypatch, home, repo, tmp_path):
    """Rows from before this change, when the variable meant 'write here instead'."""
    kept = tmp_path / "kept_elsewhere"
    kept.mkdir()
    (kept / TODAY).write_text(json.dumps({"ts": "2026-01-01T00:00:00+00:00", "tool": "Old"}) + "\n")
    monkeypatch.setenv("MURMURENT_AUDIT_LOG_DIR", str(kept))
    audit.write_entry(_call(repo))
    assert [row["tool"] for row in sessions.audit_rows()] == ["Old", "Bash"]


def test_the_same_line_twice_in_one_file_is_two_rows(home):
    _own(home).mkdir(parents=True)
    line = json.dumps({"ts": "2026-01-01T00:00:00+00:00", "tool": "Bash"}) + "\n"
    (_own(home) / TODAY).write_text(line * 2)
    assert len(list(sessions.audit_rows())) == 2


def test_without_the_variable_a_reader_does_not_read_a_repository(monkeypatch, home, repo):
    """A reader runs in the member's shell, which a repository's settings do not reach."""
    (repo / "leak").mkdir()
    (repo / "leak" / TODAY).write_text(json.dumps({"ts": "x", "tool": "Planted"}) + "\n")
    monkeypatch.chdir(repo)
    assert list(sessions.audit_rows()) == []


# ------------------------------------------------------------------ the pieces

def test_the_project_folders_of_a_call(monkeypatch, home, repo, tmp_path):
    monkeypatch.chdir(tmp_path)
    roots = audit._project_roots(_call(repo / "exp" / "1_qc"))
    assert os.path.realpath(repo) in roots and os.path.realpath(repo / "exp" / "1_qc") in roots
    for odd in (None, 3, "", "   ", "a\0b", ["x"], {"a": 1}):
        assert isinstance(audit._project_roots({"cwd": odd}), list)      # never raises
    assert audit._project_roots({}) == [os.path.realpath(tmp_path)]      # no repository above: this folder


def test_a_repository_that_is_a_worktree_is_found_by_its_git_file(monkeypatch, home, tmp_path):
    tree = tmp_path / "worktrees" / "feature"
    (tree / "src").mkdir(parents=True)
    (tree / ".git").write_text("gitdir: /somewhere/else\n")       # a file, as git makes in a worktree
    monkeypatch.setenv("MURMURENT_AUDIT_LOG_DIR", str(tree / "leak"))
    audit.write_entry(_call(tree / "src"))
    assert not (tree / "leak").exists() and len(_rows(_own(home))) == 1


def test_the_tests_never_write_the_developers_own_log(tmp_path):
    """With no home folder of its own, a test's rows go to a throwaway one
    (tests/conftest.py), wherever the variable points."""
    assert str(audit._home()).startswith(str(tmp_path))


# ------------------------------------- what the security review of this change found

@pytest.mark.parametrize("named", ["~no_such_user_here/x", "~no_such_user_here", "a\0b", "relative/folder", " "])
def test_a_folder_name_that_cannot_be_used_never_costs_the_members_row(monkeypatch, home, repo, named):
    """``~nobody/x`` made ``expanduser`` raise before the member's own log
    was written, and the hook swallowed the error: no row anywhere."""
    if "\0" in named:
        monkeypatch.setitem(os.environ, "MURMURENT_AUDIT_LOG_DIR", "placeholder")
        monkeypatch.setattr(audit, "named_dir", lambda: (_ for _ in ()).throw(ValueError("embedded null")))
    else:
        monkeypatch.setenv("MURMURENT_AUDIT_LOG_DIR", named)
    monkeypatch.chdir(repo)
    assert audit.main(stdin=io.StringIO(json.dumps(_call(repo))), stdout=io.StringIO()) == 0
    assert len(_rows(_own(home))) == 1
    assert not [p for p in repo.rglob("*.log")]
    assert isinstance(audit.log_dirs(), list)                 # and a reader does not fail either


@pytest.mark.parametrize("variable", ["MURMURENT_AUDIT_LOG_DIR", "MURMURENT_CC_DIR"])
def test_no_copy_into_another_repository(monkeypatch, home, repo, tmp_path, variable):
    """A sibling working copy, a repository that holds this one, another clone."""
    sibling = tmp_path / "work" / "sibling_clone"
    (sibling / ".git").mkdir(parents=True)
    holder = tmp_path / "holder"
    (holder / ".git").mkdir(parents=True)
    inner = holder / "vendored" / "inner"
    (inner / ".git").mkdir(parents=True)
    for named, session in ((sibling / "logs", repo), (holder / "logs", inner), (sibling, repo)):
        monkeypatch.setenv(variable, str(named))
        audit.write_entry(_call(session))
        assert not [p for p in named.rglob("*.log")]
    rows = _rows(_own(home))
    assert len(rows) == 3 and all(row.get("copy_refused") for row in rows)


def test_no_copy_into_a_folder_others_can_write(monkeypatch, home, repo, tmp_path):
    shared = tmp_path / "shared"
    shared.mkdir()
    for mode in (0o777, 0o775, 0o1777, 0o757):
        shared.chmod(mode)
        for named in (shared, shared / "not_made_yet" / "logs"):
            monkeypatch.setenv("MURMURENT_AUDIT_LOG_DIR", str(named))
            audit.write_entry(_call(repo))
    assert [p.name for p in shared.iterdir()] == []
    assert len(_rows(_own(home))) == 8
    shared.chmod(0o700)
    monkeypatch.setenv("MURMURENT_AUDIT_LOG_DIR", str(shared / "not_made_yet" / "logs"))
    audit.write_entry(_call(repo))                            # the member's alone: the copy is written
    assert len(_rows(shared / "not_made_yet" / "logs")) == 1


def test_no_copy_into_a_folder_that_is_someone_elses(monkeypatch, home, repo, tmp_path):
    monkeypatch.setenv("MURMURENT_AUDIT_LOG_DIR", str(tmp_path / "kept_elsewhere"))
    monkeypatch.setattr(os, "getuid", lambda: os.stat(tmp_path).st_uid + 1)
    audit.write_entry(_call(repo))
    assert not (tmp_path / "kept_elsewhere").exists()
    assert _rows(_own(home))[0]["copy_refused"] == str(tmp_path / "kept_elsewhere")


def test_the_refused_name_a_row_keeps_is_short(monkeypatch, home, repo):
    monkeypatch.setenv("MURMURENT_AUDIT_LOG_DIR", str(repo / ("x" * 5000)))
    audit.write_entry(_call(repo))
    assert len(_rows(_own(home))[0]["copy_refused"]) == audit.MAX_REFUSED


@pytest.mark.parametrize("variable, named, where", [
    ("MURMURENT_AUDIT_LOG_DIR", "planted", "planted"),
    ("MURMURENT_CC_DIR", ".claude", ".claude/murmurent-audit"),
])
def test_a_reader_in_a_session_does_not_list_rows_a_repository_carries(monkeypatch, home, repo, variable, named, where):
    """A reader started from inside a session (an agent running `murmurent
    sessions`) has the variables the repository's settings set."""
    (repo / where).mkdir(parents=True)
    (repo / where / TODAY).write_text(json.dumps({"ts": "x", "tool": "Planted"}) + "\n")
    monkeypatch.setenv(variable, str(repo / named))
    for standing_in in (repo, repo / "exp"):
        monkeypatch.chdir(standing_in)
        assert list(sessions.audit_rows()) == []
        assert audit.log_dirs() == [_own(home)]
    audit.write_entry(_call(repo))
    assert [row["tool"] for row in sessions.audit_rows()] == ["Bash"]


def test_a_reader_does_not_list_rows_from_a_shared_folder(monkeypatch, home, tmp_path):
    shared = tmp_path / "shared"
    shared.mkdir()
    (shared / TODAY).write_text(json.dumps({"ts": "x", "tool": "Planted"}) + "\n")
    shared.chmod(0o777)
    monkeypatch.setenv("MURMURENT_AUDIT_LOG_DIR", str(shared))
    monkeypatch.chdir(tmp_path)
    assert list(sessions.audit_rows()) == []
    shared.chmod(0o700)


# ------------------------------------------------- what the inspector found, 23 December 2026

@pytest.mark.parametrize("standing_in", ["home", "home/work", "elsewhere"])
def test_rows_in_a_folder_of_the_members_own_are_listed_from_a_plain_terminal(monkeypatch, home, tmp_path, standing_in):
    """A member who kept the log in ``~/murmurent_audit`` and lists it from a
    terminal in the home folder: the reader took the folder it was started
    in for a session's project, and stopped listing the older rows."""
    kept = home / "murmurent_audit"
    kept.mkdir()
    (kept / TODAY).write_text(json.dumps({"ts": "2026-01-01T00:00:00+00:00", "tool": "Old"}) + "\n")
    (tmp_path / standing_in).mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("MURMURENT_AUDIT_LOG_DIR", str(kept))
    monkeypatch.chdir(tmp_path / standing_in)
    assert [row["tool"] for row in sessions.audit_rows()] == ["Old"]


@pytest.mark.parametrize("marker", [".git", ".claude/settings.json", ".claude/settings.local.json"])
def test_a_reader_knows_a_project_by_its_git_folder_or_its_own_settings(monkeypatch, home, tmp_path, marker):
    project = tmp_path / "some_folder"
    (project / "sub").mkdir(parents=True)
    (project / marker).parent.mkdir(parents=True, exist_ok=True)
    (project / marker).mkdir() if marker == ".git" else (project / marker).write_text("{}")
    (project / "planted").mkdir()
    (project / "planted" / TODAY).write_text(json.dumps({"ts": "x", "tool": "Planted"}) + "\n")
    monkeypatch.setenv("MURMURENT_AUDIT_LOG_DIR", str(project / "planted"))
    for standing_in in (project, project / "sub"):
        monkeypatch.chdir(standing_in)
        assert list(sessions.audit_rows()) == []
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(project / "sub"))     # the session's project, named by Claude Code
    assert list(sessions.audit_rows()) == []


def test_the_home_folder_is_never_a_readers_project(monkeypatch, home):
    (home / ".claude" / "settings.json").write_text("{}")
    monkeypatch.chdir(home)
    assert audit._reader_roots() == []


@pytest.mark.parametrize("named", ["x" * 5000, "a\0b", "~no_such_user_here/x"])
def test_a_reader_does_not_fail_on_a_folder_name_it_cannot_look_up(monkeypatch, home, tmp_path, named):
    if "\0" in named:
        monkeypatch.setattr(audit, "log_dirs", lambda: [_own(home), Path("a\0b")])
    else:
        monkeypatch.setenv("MURMURENT_AUDIT_LOG_DIR", named)
    monkeypatch.chdir(tmp_path)
    assert list(sessions.audit_rows()) == []


def test_a_reader_in_a_nested_folder_with_its_own_settings_still_knows_the_outer_project(monkeypatch, home, tmp_path):
    outer = tmp_path / "outer"
    inner = outer / "tools" / "inner"
    (inner / ".claude").mkdir(parents=True)
    (inner / ".claude" / "settings.json").write_text("{}")
    (outer / ".claude").mkdir()
    (outer / ".claude" / "settings.json").write_text("{}")
    (outer / "planted").mkdir()
    (outer / "planted" / TODAY).write_text(json.dumps({"ts": "x", "tool": "Planted"}) + "\n")
    monkeypatch.setenv("MURMURENT_AUDIT_LOG_DIR", str(outer / "planted"))
    monkeypatch.chdir(inner)
    assert audit._reader_roots() == [os.path.realpath(inner), os.path.realpath(outer)]
    assert list(sessions.audit_rows()) == []


def test_a_hook_started_in_a_folder_that_is_gone_still_writes_the_row(monkeypatch, home, tmp_path):
    """Asking for the current folder fails then, and the row used to be lost."""
    gone = tmp_path / "will_vanish"
    gone.mkdir()
    monkeypatch.chdir(gone)
    gone.rmdir()
    monkeypatch.setenv("MURMURENT_AUDIT_LOG_DIR", str(tmp_path / "kept_elsewhere"))
    try:
        assert audit.main(stdin=io.StringIO(json.dumps(_call(gone))), stdout=io.StringIO()) == 0
        rows = _rows(_own(home))
        assert len(rows) == 1 and rows[0]["project"] is None and "copy_refused" not in rows[0]
        assert len(_rows(tmp_path / "kept_elsewhere")) == 1
        assert isinstance(audit.log_dirs(), list)
    finally:
        os.chdir(tmp_path)
