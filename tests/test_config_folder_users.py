"""
Purpose: Pin that the parts of murmurent which keep or look for something in
         Claude Code's settings folder follow that folder when
         ``CLAUDE_CONFIG_DIR`` moves it, as the install has done since
         ``tests/test_config_folder.py``:

         - the audit hook's log (``murmurent-audit``), and the commands that
           read it;
         - the commands that fork, relink or list agents (``agents``);
         - the notes ``murmurent project gather`` gives about session history
           and rules that name the old folder;
         - the dashboard's two views of the oracle's memory;
         - the folders an agent trial closes to a case's shell.

         The audit hook runs after every tool call, so it must find the
         folder without starting a program; that is pinned too.
Author:  Eliseos Mucaki (with Claude Code)
Date:    2026-12-23
Input:   temporary home folders; no network, and the real Claude Code is
         never asked.
Output:  pytest cases.
"""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from murmurent.core import agent_eval, agent_forks, project_gather, sessions
from murmurent.core import harness_claude_code as _cc
from murmurent.dashboard import snapshot, workspace_file
from murmurent.hooks import audit


@pytest.fixture
def home(monkeypatch, tmp_path):
    """A home folder of the test's own, with nothing naming another folder."""
    h = tmp_path / "home"
    (h / ".claude").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(h))
    for name in ("MURMURENT_CC_DIR", "MURMURENT_AUDIT_LOG_DIR", "MURMURENT_CC_AGENTS_DIR", "CLAUDE_CONFIG_DIR"):
        monkeypatch.delenv(name, raising=False)
    _cc._ASKED.clear()
    return h


@pytest.fixture
def moved(monkeypatch, home, tmp_path):
    """The settings folder moved by the variable, as a member would."""
    folder = tmp_path / "elsewhere" / "claude_work"
    folder.mkdir(parents=True)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(folder))
    return folder


# ------------------------------------------------------------ the audit hook


def test_the_audit_log_is_in_the_usual_folder_when_nothing_moves_it(home):
    assert audit._log_dir() == home / ".claude" / "murmurent-audit"


def test_the_audit_log_follows_the_variable(home, moved):
    assert audit._log_dir() == moved / "murmurent-audit"


def test_the_audit_log_follows_the_variable_set_in_the_settings_file(home, tmp_path):
    (home / ".claude" / "settings.json").write_text(
        json.dumps({"env": {"CLAUDE_CONFIG_DIR": str(tmp_path / "from_file")}}), encoding="utf-8")
    assert audit._log_dir() == tmp_path / "from_file" / "murmurent-audit"


def test_the_variable_in_the_environment_wins_over_the_settings_file(home, moved, tmp_path):
    (home / ".claude" / "settings.json").write_text(
        json.dumps({"env": {"CLAUDE_CONFIG_DIR": str(tmp_path / "from_file")}}), encoding="utf-8")
    assert audit._log_dir() == moved / "murmurent-audit"


def test_its_own_setting_still_wins(monkeypatch, home, moved, tmp_path):
    monkeypatch.setenv("MURMURENT_AUDIT_LOG_DIR", str(tmp_path / "logs"))
    assert audit._log_dir() == tmp_path / "logs"


def test_the_override_for_the_folder_is_followed(monkeypatch, home, moved, tmp_path):
    monkeypatch.setenv("MURMURENT_CC_DIR", str(tmp_path / "pinned"))
    assert audit._log_dir() == tmp_path / "pinned" / "murmurent-audit"
    assert audit._log_dir() == _cc.config_dir() / "murmurent-audit"


@pytest.mark.parametrize("value", ["", "   ", "relative/folder", "~/claude_work", "./here", "a\x00b"])
def test_a_value_that_names_no_one_folder_leaves_the_usual_folder(monkeypatch, home, value):
    """Claude Code takes a partial path as it stands, so it names a different
    folder from each folder a session is started in. The install refuses such
    a value; the hook, which must never stop a tool call, keeps to
    ``~/.claude``. (A NUL cannot be put in the environment, so that one is
    tried through the settings file.)"""
    if "\x00" in value:
        (home / ".claude" / "settings.json").write_text(
            json.dumps({"env": {"CLAUDE_CONFIG_DIR": value}}), encoding="utf-8")
    else:
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", value)
    assert audit._log_dir() == home / ".claude" / "murmurent-audit"


@pytest.mark.parametrize("held", ["not json {", "[]", "null", '{"env": []}', '{"env": {"CLAUDE_CONFIG_DIR": 7}}',
                                  '{"env": {"CLAUDE_CONFIG_DIR": ["/x"]}}', '{"env": {"CLAUDE_CONFIG_DIR": null}}',
                                  "[" * 100_000])
def test_a_settings_file_that_cannot_be_used_leaves_the_usual_folder(home, held):
    (home / ".claude" / "settings.json").write_text(held, encoding="utf-8")
    assert audit._log_dir() == home / ".claude" / "murmurent-audit"


def test_a_partial_override_is_passed_over(monkeypatch, home, moved):
    monkeypatch.setenv("MURMURENT_CC_DIR", "not/a/full/path")
    assert audit._log_dir() == moved / "murmurent-audit"


def test_the_hook_never_asks_claude_code(monkeypatch, home, moved):
    """It runs after every tool call: it reads the variable and starts no
    program."""
    def never(*a, **k):
        raise AssertionError("the audit hook started a program")
    monkeypatch.setattr(_cc, "claude_code_folder", never)
    monkeypatch.setattr("subprocess.run", never)
    monkeypatch.setattr("subprocess.Popen", never)
    assert audit._log_dir() == moved / "murmurent-audit"


def _call(tool="Read"):
    return json.dumps({"hook_event_name": "PostToolUse", "tool_name": tool,
                       "tool_input": {"file_path": "/tmp/x"}, "session_id": "s1"})


def test_a_tool_call_is_written_under_the_moved_folder_and_read_back(home, moved):
    assert audit.main(stdin=io.StringIO(_call()), stdout=io.StringIO()) == 0
    logs = list((moved / "murmurent-audit").glob("*.log"))
    assert len(logs) == 1 and json.loads(logs[0].read_text().splitlines()[0])["tool"] == "Read"
    assert not (home / ".claude" / "murmurent-audit").exists()       # nothing in the folder Claude Code left
    assert [r["tool"] for r in sessions.audit_rows()] == ["Read"]    # the reader looks where the hook wrote


def test_with_nothing_moved_the_row_goes_where_it_always_went(home):
    audit.main(stdin=io.StringIO(_call("Bash")), stdout=io.StringIO())
    assert len(list((home / ".claude" / "murmurent-audit").glob("*.log"))) == 1
    assert [r["tool"] for r in sessions.audit_rows()] == ["Bash"]


def test_a_moved_folder_that_cannot_be_written_does_not_lose_the_row(monkeypatch, home, tmp_path):
    """The row goes to ``~/.claude`` instead, and the reader finds it."""
    blocker = tmp_path / "a_file"
    blocker.write_text("x")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(blocker / "under_a_file"))
    out = io.StringIO()
    assert audit.main(stdin=io.StringIO(_call()), stdout=out) == 0 and out.getvalue() == ""
    assert len(list((home / ".claude" / "murmurent-audit").glob("*.log"))) == 1
    assert [r["tool"] for r in sessions.audit_rows()] == ["Read"]


def test_the_hook_does_not_fail_when_no_folder_can_be_written(monkeypatch, home, tmp_path):
    blocker = tmp_path / "a_file"
    blocker.write_text("x")
    monkeypatch.setenv("MURMURENT_AUDIT_LOG_DIR", str(blocker / "under_a_file"))
    out = io.StringIO()
    assert audit.main(stdin=io.StringIO(_call()), stdout=out) == 0 and out.getvalue() == ""


def test_rows_from_before_the_move_are_still_listed(home, moved):
    old = home / ".claude" / "murmurent-audit"
    old.mkdir()
    (old / "2026-01-05.log").write_text(json.dumps({"tool": "Old", "ts": "2026-01-05T10:00:00+00:00"}) + "\n")
    audit.main(stdin=io.StringIO(_call("New")), stdout=io.StringIO())
    assert [r["tool"] for r in sessions.audit_rows()] == ["Old", "New"]
    assert audit.log_dirs() == [moved / "murmurent-audit", old]


@pytest.mark.parametrize("spelling", ["link", "dots", "trailing"])
def test_the_usual_folder_under_another_spelling_is_one_folder(monkeypatch, home, tmp_path, spelling):
    """Listed twice, every row would be read twice."""
    usual = home / ".claude"
    if spelling == "link":
        named = tmp_path / "link_to_claude"
        named.symlink_to(usual)
    elif spelling == "dots":
        named = home / ".claude" / ".." / ".claude"
    else:
        named = Path(str(usual) + "/")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(named))
    assert len(audit.log_dirs()) == 1
    audit.main(stdin=io.StringIO(_call()), stdout=io.StringIO())
    assert [r["tool"] for r in sessions.audit_rows()] == ["Read"]


def test_one_day_in_both_folders_is_read_in_the_order_it_was_written(home, moved):
    import datetime
    today = datetime.date.today().isoformat()
    for folder, rows in ((moved / "murmurent-audit", [("B", "10:00"), ("D", "16:00")]),
                         (home / ".claude" / "murmurent-audit", [("A", "09:00"), ("C", "12:00")])):
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{today}.log").write_text("".join(
            json.dumps({"tool": tool, "ts": f"{today}T{at}:00+00:00"}) + "\n" for tool, at in rows))
    assert [r["tool"] for r in sessions.audit_rows()] == ["A", "B", "C", "D"]


def test_a_damaged_day_file_does_not_stop_the_reader(home):
    folder = home / ".claude" / "murmurent-audit"
    folder.mkdir()
    (folder / "2026-01-05.log").write_bytes(b'{"tool": "Good"}\n\xff\xfe not text\n' + b"[" * 100_000 + b"\n")
    assert [r["tool"] for r in sessions.audit_rows()] == ["Good"]


@pytest.mark.parametrize("raw", ["[" * 100_000, '{"a":' * 50_000, "not json", "", "   ", "[]", "7", "null"])
def test_the_hook_stays_silent_on_input_it_cannot_read(home, raw):
    out = io.StringIO()
    assert audit.main(stdin=io.StringIO(raw), stdout=out) == 0 and out.getvalue() == ""


def test_the_hook_stays_silent_on_input_that_is_not_text(home):
    """Bytes that are not UTF-8 fail as they are read, before any JSON."""
    import io as _io
    stdin = _io.TextIOWrapper(_io.BytesIO(b"\xff\xfe not utf-8"), encoding="utf-8")
    out = io.StringIO()
    assert audit.main(stdin=stdin, stdout=out) == 0 and out.getvalue() == ""


def test_one_folder_when_nothing_is_moved_and_the_named_folder_comes_last(monkeypatch, home, tmp_path):
    assert audit.log_dirs() == [home / ".claude" / "murmurent-audit"]
    monkeypatch.setenv("MURMURENT_AUDIT_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "moved"))
    # The member's own folders first, then the one the variable names
    # (tests/test_audit_own_log.py: it holds a second copy at most).
    assert audit.log_dirs() == [tmp_path / "moved" / "murmurent-audit",
                                home / ".claude" / "murmurent-audit", tmp_path / "logs"]


def test_a_new_log_is_the_members_alone(home, moved):
    """The rows hold the text of commands. (The folder's mode is asked for
    and not checked here: some disks force a folder open to its group.)"""
    import os
    import stat
    before = os.umask(0o002)
    try:
        path = audit.write_entry(json.loads(_call()))
    finally:
        os.umask(before)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_a_link_standing_where_the_log_should_be_is_not_followed(home, moved, tmp_path):
    import datetime
    target = tmp_path / "someone_elses_file"
    target.write_text("untouched\n")
    (moved / "murmurent-audit").mkdir()
    (moved / "murmurent-audit" / f"{datetime.date.today().isoformat()}.log").symlink_to(target)
    assert audit.main(stdin=io.StringIO(_call()), stdout=io.StringIO()) == 0
    assert target.read_text() == "untouched\n"
    assert len(list((home / ".claude" / "murmurent-audit").glob("*.log"))) == 1     # the usual folder took it


# ----------------------------------------------------------------- the agents


def test_the_agents_folder_follows_the_settings_folder(home, moved):
    assert agent_forks.installed_agents_dir() == moved / "agents"


def test_the_agents_folder_is_the_usual_one_when_nothing_moves_it(home):
    assert agent_forks.installed_agents_dir() == home / ".claude" / "agents"


def test_the_agents_folder_is_the_one_claude_code_reports(monkeypatch, home, tmp_path):
    """A command may ask Claude Code, which also finds a folder that no
    variable in this shell names."""
    monkeypatch.setattr(_cc, "claude_code_folder", lambda: str(tmp_path / "reported"))
    assert agent_forks.installed_agents_dir() == tmp_path / "reported" / "agents"


def test_the_agents_override_still_wins(monkeypatch, home, moved, tmp_path):
    monkeypatch.setenv("MURMURENT_CC_AGENTS_DIR", str(tmp_path / "my_agents"))
    assert agent_forks.installed_agents_dir() == tmp_path / "my_agents"


# -------------------------------------------------- moving a project's folder


def _gather_notes(tmp_path):
    old = tmp_path / "repos" / "some_project"
    old.mkdir(parents=True)
    return old, lambda: project_gather._things_naming(old)


def test_gather_finds_session_history_under_the_moved_folder(home, moved, tmp_path):
    old, notes = _gather_notes(tmp_path)
    history = moved / "projects" / str(old).replace("/", "-").replace("_", "-")
    history.mkdir(parents=True)
    assert any(str(history) in n for n in notes())


def test_gather_finds_a_rule_that_names_the_folder_under_the_moved_folder(home, moved, tmp_path):
    old, notes = _gather_notes(tmp_path)
    (moved / "rules").mkdir()
    (moved / "rules" / "paths.md").write_text(f"work in {old}\n", encoding="utf-8")
    assert any("paths.md" in n for n in notes())


def test_gather_does_not_report_the_folder_claude_code_no_longer_reads(home, moved, tmp_path):
    old, notes = _gather_notes(tmp_path)
    stale = home / ".claude" / "projects" / str(old).replace("/", "-").replace("_", "-")
    stale.mkdir(parents=True)
    (home / ".claude" / "rules").mkdir()
    (home / ".claude" / "rules" / "paths.md").write_text(f"work in {old}\n", encoding="utf-8")
    assert not any("session history" in n or "paths.md" in n for n in notes())


def test_gather_reads_the_usual_folder_when_nothing_moves_it(home, tmp_path):
    old, notes = _gather_notes(tmp_path)
    history = home / ".claude" / "projects" / str(old).replace("/", "-").replace("_", "-")
    history.mkdir(parents=True)
    assert any(str(history) in n for n in notes())


# -------------------------------------------------------------- the dashboard


def test_the_dashboard_reads_the_oracle_memory_under_the_moved_folder(home, moved):
    assert snapshot._personal_oracle_dir() == moved / "agent-memory" / "oracle"
    assert workspace_file._personal_oracle_fallback() == moved / "agent-memory" / "oracle"


def test_the_dashboard_falls_back_to_the_usual_folder_when_the_memory_is_only_there(home, moved):
    """Whether a subagent's memory moves with the settings folder is not
    documented, so a memory found only in ``~/.claude`` is still shown."""
    usual = home / ".claude" / "agent-memory" / "oracle"
    usual.mkdir(parents=True)
    assert snapshot._personal_oracle_dir() == usual
    assert workspace_file._personal_oracle_fallback() == usual
    (moved / "agent-memory" / "oracle").mkdir(parents=True)          # once it exists in the moved folder, that wins
    assert snapshot._personal_oracle_dir() == moved / "agent-memory" / "oracle"
    assert workspace_file._personal_oracle_fallback() == moved / "agent-memory" / "oracle"


def test_the_dashboard_reads_the_usual_folder_when_nothing_moves_it(home):
    assert snapshot._personal_oracle_dir() == home / ".claude" / "agent-memory" / "oracle"
    assert workspace_file._personal_oracle_fallback() == home / ".claude" / "agent-memory" / "oracle"


def test_a_pinned_folder_wins(monkeypatch, home, moved, tmp_path):
    monkeypatch.setattr(snapshot, "PERSONAL_ORACLE_DIR", tmp_path / "pinned")
    monkeypatch.setattr(workspace_file, "PERSONAL_ORACLE_FALLBACK", tmp_path / "pinned")
    assert snapshot._personal_oracle_dir() == tmp_path / "pinned"
    assert workspace_file._personal_oracle_fallback() == tmp_path / "pinned"


def test_the_oracle_panel_lists_entries_under_the_moved_folder(home, moved):
    folder = moved / "agent-memory" / "oracle"
    folder.mkdir(parents=True)
    (folder / "2026-12-01_a_finding.md").write_text("---\ntitle: A finding\n---\nbody\n", encoding="utf-8")
    block = snapshot._personal_oracle()
    assert block.folder == "agent-memory/oracle/"
    assert "2026-12-01_a_finding" in json.dumps(block.model_dump() if hasattr(block, "model_dump") else block.__dict__,
                                                default=str)


def test_importing_the_dashboard_decides_nothing(home, moved):
    """The two folders are found when they are asked for, not when the module
    is loaded: a dashboard started before the variable was set would
    otherwise keep the old answer for good."""
    assert snapshot.PERSONAL_ORACLE_DIR is None and workspace_file.PERSONAL_ORACLE_FALLBACK is None


# ------------------------------------------------------------ the agent trial


def test_a_case_s_shell_may_not_read_the_moved_folder(home, moved, tmp_path):
    closed = agent_eval.denied_paths(tmp_path)
    assert moved in closed and home / ".claude" in closed


def test_the_folder_claude_code_reads_is_closed_even_when_murmurent_is_told_another(monkeypatch, home, moved,
                                                                                    tmp_path):
    pinned = tmp_path / "pinned"
    pinned.mkdir()
    monkeypatch.setenv("MURMURENT_CC_DIR", str(pinned))
    closed = agent_eval.denied_paths(tmp_path)
    assert pinned in closed and moved in closed and home / ".claude" in closed


def test_the_closed_folders_are_as_before_when_nothing_moves_it(home, tmp_path):
    closed = agent_eval.denied_paths(tmp_path)
    assert closed.count(home / ".claude") == 1
