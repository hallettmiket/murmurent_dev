"""
Purpose: Pin that murmurent installs into the folder Claude Code really
         reads.

         ``CLAUDE_CONFIG_DIR`` moves Claude Code to another settings folder,
         and from then on it reads nothing under ``~/.claude``: no rules, no
         agents, no skills, no hooks, no permission rules (tried on Claude
         Code 2.1.357, 23 December 2026). Murmurent used to write only to
         ``~/.claude``, so such a member worked with no data guards and
         nothing said so. These cases pin:

         - ``config_folder``: the order it decides in, and what it makes of a
           value that is not a full path;
         - ``claude_code_folder``: how Claude Code is asked, and that only
           the one field of its answer is ever returned;
         - the install, setup, the doctor and two security checks all follow
           the folder, and leave ``~/.claude`` alone when it is not the one.
Author:  Eliseos Mucaki (with Claude Code)
Date:    2026-12-23
Input:   temporary home folders and a stand-in ``claude`` script; no network,
         and the real Claude Code is never asked.
Output:  pytest cases.
"""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import pytest

from murmurent.commands import doctor_cmd, setup_cmd
from murmurent.core import bookworm_watch, security_agent_review
from murmurent.core import harness_claude_code as _cc

# The real function: ``conftest`` replaces it for every test, so that no test
# asks the Claude Code on the machine it runs on.
REAL_ASK = _cc.claude_code_folder
REAL_RISK = _cc._folder_risk
REAL_OWN_GROUP = _cc._group_is_the_members_own
NEW = (2, 1, 357)


@pytest.fixture
def home(monkeypatch, tmp_path):
    """A home folder of the test's own, with no override in the way."""
    h = tmp_path / "home"
    h.mkdir(mode=0o700)
    monkeypatch.setenv("HOME", str(h))
    monkeypatch.delenv("MURMURENT_CC_DIR", raising=False)
    monkeypatch.delenv("MURMURENT_REPO_ROOT", raising=False)
    _cc._ASKED.clear()
    return h


def _says(monkeypatch, folder):
    monkeypatch.setattr(_cc, "claude_code_folder", lambda: folder)


def _keeps_modes(folder: Path) -> bool:
    """Does the disk under ``folder`` keep the permissions it is given? Some
    shared disks make every folder writable by its group whatever is asked,
    and the cases about permissions can only be run where it does."""
    probe = folder / "mode_probe"
    probe.mkdir(mode=0o700, exist_ok=True)
    probe.chmod(0o700)
    return (probe.stat().st_mode & 0o777) == 0o700


@pytest.fixture
def private_disk(monkeypatch, tmp_path):
    """For a case about who may write to the folder. The shared setup
    silences that finding; this puts the real check back, and skips the case
    where permissions cannot be set at all."""
    if not hasattr(os, "getuid"):
        pytest.skip("permissions are kept another way on Windows")
    if not _keeps_modes(tmp_path):
        pytest.skip("this disk does not keep the permissions it is given")
    monkeypatch.setattr(_cc, "_folder_risk", REAL_RISK)
    # Whether this machine gives each account a group of its own is the
    # machine's business; here the group is taken to be a shared one.
    monkeypatch.setattr(_cc, "_group_is_the_members_own", lambda gid: False)


# --- config_folder -----------------------------------------------------------


def test_with_nothing_set_it_is_the_default(home):
    folder = _cc.config_folder()
    assert folder == _cc.ConfigFolder(home / ".claude", "default") and not folder.moved and not folder.problem
    assert _cc.config_dir() == home / ".claude"
    assert _cc.default_settings_path() == home / ".claude" / "settings.json"
    assert _cc.folder_note(folder) == ""


def test_the_variable_moves_it(home, monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cfg"))
    folder = _cc.config_folder()
    assert folder == _cc.ConfigFolder(tmp_path / "cfg", "variable") and folder.moved
    note = _cc.folder_note(folder)
    assert str(tmp_path / "cfg") in note and "not ~/.claude (CLAUDE_CONFIG_DIR is set; Claude Code could not" in note
    assert not folder.confirmed


def test_what_claude_code_says_wins_over_the_variable(home, monkeypatch, tmp_path):
    """Claude Code sees the same variable, and also a settings file's."""
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "from_variable"))
    _says(monkeypatch, str(tmp_path / "from_claude"))
    assert _cc.config_folder() == _cc.ConfigFolder(tmp_path / "from_claude", "claude")


def test_a_variable_set_only_in_a_settings_file_is_found_by_asking(home, monkeypatch, tmp_path):
    _says(monkeypatch, str(tmp_path / "cfg"))
    folder = _cc.config_folder()
    assert folder.path == tmp_path / "cfg" and folder.moved and folder.source == "claude" and folder.confirmed
    assert "Claude Code says so" in _cc.folder_note(folder)


def test_when_claude_code_cannot_be_asked_the_home_settings_file_is_read(home, tmp_path):
    """Claude Code obeys ``CLAUDE_CONFIG_DIR`` in the ``env`` block of
    ``~/.claude/settings.json``. With no ``claude`` to ask, murmurent reads
    that entry itself, or it would install where Claude Code does not read."""
    (home / ".claude").mkdir()
    (home / ".claude" / "settings.json").write_text(
        json.dumps({"env": {"CLAUDE_CONFIG_DIR": str(tmp_path / "cfg")}}), encoding="utf-8")
    folder = _cc.config_folder()
    assert folder == _cc.ConfigFolder(tmp_path / "cfg", "settings_file") and folder.moved and not folder.confirmed
    assert "set in ~/.claude/settings.json" in _cc.folder_note(folder) and "assumed" in _cc.folder_note(folder)
    assert _cc.connector_file(folder) == tmp_path / "cfg" / ".claude.json"
    target, _ = _cc.install(backup=False)
    assert target == tmp_path / "cfg" / "settings.json"
    check = doctor_cmd.check_settings_folder()
    assert "assumed: Claude Code could not be asked" in check.detail


@pytest.mark.parametrize("content", [b"", b"not json", b"\xff\xfe", b"[]", b"7", b'{"env": 7}', b'{"env": []}',
                                     b'{"env": {"CLAUDE_CONFIG_DIR": 7}}', b'{"env": {"CLAUDE_CONFIG_DIR": null}}',
                                     b'{"env": {"CLAUDE_CONFIG_DIR": ""}}', b"[" * 100_000])
def test_a_home_settings_file_that_says_nothing_readable_is_the_default(home, content):
    (home / ".claude").mkdir()
    (home / ".claude" / "settings.json").write_bytes(content)
    assert _cc.config_folder().path == home / ".claude" and _cc.config_folder().source == "default"


def test_claude_code_naming_the_default_is_not_a_move(home, monkeypatch):
    _says(monkeypatch, str(home / ".claude"))
    folder = _cc.config_folder()
    assert not folder.moved and _cc.folder_note(folder) == ""
    assert _cc.connector_file(folder) == home / ".claude.json"


def test_the_override_wins_over_everything(home, monkeypatch, tmp_path):
    monkeypatch.setenv("MURMURENT_CC_DIR", str(tmp_path / "override"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "from_variable"))
    _says(monkeypatch, str(tmp_path / "from_claude"))
    folder = _cc.config_folder()
    assert (folder.path, folder.source) == (tmp_path / "override", "override")
    assert _cc.connector_file(folder) == home / ".claude.json"
    # ... and says that Claude Code reads another folder, here and in the doctor.
    assert "MURMURENT_CC_DIR is set" in folder.problem and str(tmp_path / "from_claude") in folder.problem
    assert folder.problem in _cc.folder_note(folder)
    check = doctor_cmd.check_settings_folder()
    assert check.status == doctor_cmd.WARN and check.detail == folder.problem and "unset MURMURENT_CC_DIR" in check.fix


def test_an_override_that_names_the_folder_claude_code_reads_is_fine(home, monkeypatch, tmp_path):
    monkeypatch.setenv("MURMURENT_CC_DIR", str(tmp_path / "same"))
    _says(monkeypatch, str(tmp_path / "same"))
    folder = _cc.config_folder()
    assert folder == _cc.ConfigFolder(tmp_path / "same", "override") and _cc.folder_note(folder) == ""
    assert doctor_cmd.check_settings_folder().status == doctor_cmd.OK


@pytest.mark.parametrize("value", ["", "   "])
def test_an_empty_variable_is_no_variable(home, monkeypatch, value):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", value)
    assert _cc.config_folder() == _cc.ConfigFolder(home / ".claude", "default")
    assert _cc.connector_file(_cc.config_folder()) == home / ".claude.json"


@pytest.mark.parametrize("value", ["cfg", "./cfg", "~/cfg", "a/b", ".", "..", "~"])
@pytest.mark.parametrize("by", ["variable", "claude", "settings_file"])
def test_a_value_that_is_not_a_full_path_is_refused(home, monkeypatch, tmp_path, value, by):
    """Claude Code takes such a value as it stands: a different folder from
    each folder it is started in, and a ~ that is a folder's name. There is
    no one folder to install into, so nothing is written anywhere."""
    monkeypatch.chdir(tmp_path)
    if by == "variable":
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", value)
    elif by == "claude":
        _says(monkeypatch, value)
    else:
        (home / ".claude").mkdir()
        (home / ".claude" / "settings.json").write_text(json.dumps({"env": {"CLAUDE_CONFIG_DIR": value}}))
    before = sorted(str(p) for p in tmp_path.rglob("*"))
    folder = _cc.config_folder()
    assert folder.source == by and folder.path == home / ".claude"
    assert f'"{value}"' in folder.refused and "not a full path" in folder.refused
    assert folder.refused in _cc.folder_note(folder)
    with pytest.raises(_cc.SettingsUnreadable, match="nothing was installed"):
        _cc.install(backup=False)
    assert setup_cmd.cmd_setup(show_next_step=False) == 1
    assert sorted(str(p) for p in tmp_path.rglob("*")) == before        # nothing written, here or at home
    check = doctor_cmd.check_settings_folder()
    assert check.status == doctor_cmd.WARN and "not a full path" in check.detail and "full path" in check.fix


def test_a_removed_current_folder_stops_nothing(home, monkeypatch, tmp_path):
    """A shell left in a folder that was then removed: the install, setup's
    folder and the doctor's lines must all still answer."""
    gone = tmp_path / "gone"
    gone.mkdir()
    monkeypatch.chdir(gone)
    gone.rmdir()
    for value in (None, str(tmp_path / "cfg"), "cfg"):
        if value is None:
            monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
        else:
            monkeypatch.setenv("CLAUDE_CONFIG_DIR", value)
        folder = _cc.config_folder()
        assert folder.path.is_absolute()
        assert doctor_cmd.check_settings_folder().status in (doctor_cmd.OK, doctor_cmd.WARN)
        assert doctor_cmd._cc_dir().is_absolute() and setup_cmd._cc_dir().is_absolute()
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cfg"))
    target, _ = _cc.install(backup=False)
    assert target == tmp_path / "cfg" / "settings.json"


def test_a_link_to_the_default_folder_is_not_a_move(home, monkeypatch, tmp_path):
    (home / ".claude").mkdir()
    (tmp_path / "link").symlink_to(home / ".claude")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "link"))
    folder = _cc.config_folder()
    assert not folder.moved and "not ~/.claude" not in _cc.folder_note(folder)
    assert _cc.connector_file(folder) == tmp_path / "link" / ".claude.json"
    profile = _cc.ClaudeCodeProfile()                   # ... and a link to the home is the home
    (tmp_path / "home_link").symlink_to(home)
    assert profile.install_paths(tmp_path / "home_link").settings == tmp_path / "link" / "settings.json"


# --- who may write to the folder ---------------------------------------------------


@pytest.mark.usefixtures("private_disk")
@pytest.mark.parametrize("mode, moved_says, default_says", [
    (0o700, "", ""), (0o750, "", ""), (0o755, "", ""),
    (0o770, "its group can write", ""),                 # usual for a default folder, a risk under a shared area
    (0o777, "anyone on this computer can write", "anyone on this computer can write"),
    (0o707, "anyone on this computer can write", "anyone on this computer can write"),
])
def test_a_folder_others_can_write_to_is_said(home, monkeypatch, tmp_path, mode, moved_says, default_says):
    for folder, moved, says in ((tmp_path / "cfg", True, moved_says), (home / ".claude", False, default_says)):
        folder.mkdir(exist_ok=True)
        folder.chmod(mode)
        if moved:
            monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(folder))
        else:
            monkeypatch.delenv("CLAUDE_CONFIG_DIR")
        found = _cc.config_folder()
        assert found.path == folder and (says in found.problem if says else found.problem == "")
        check = doctor_cmd.check_settings_folder()
        if says:
            assert f"chmod go-w {folder}" in found.problem and found.problem in _cc.folder_note(found)
            assert check.status == doctor_cmd.WARN and found.problem in check.detail
        folder.chmod(0o700)


@pytest.mark.usefixtures("private_disk")
def test_a_settings_file_others_can_write_to_is_said_and_one_of_another_account(home, monkeypatch, tmp_path):
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    cfg.chmod(0o755)                                    # others may enter, and so reach the file
    (cfg / "settings.json").write_text("{}", encoding="utf-8")
    (cfg / "settings.json").chmod(0o666)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(cfg))
    assert f"anyone on this computer can write to {cfg / 'settings.json'}" in _cc.config_folder().problem
    (cfg / "settings.json").chmod(0o600)
    assert _cc.config_folder().problem == ""
    monkeypatch.setattr(os, "getuid", lambda: os.stat(cfg).st_uid + 1)
    problem = _cc.config_folder().problem
    assert f"{cfg} belongs to another account" in problem
    assert "chmod" not in problem and "a folder that is yours alone" in problem      # no command for another's folder
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "/")
    assert "chmod" not in _cc.config_folder().problem
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(cfg))
    notes: list[str] = []
    _cc.install(backup=False, notes=notes)              # it still installs, and says so
    assert any("belongs to another account" in note for note in notes)


@pytest.mark.usefixtures("private_disk")
def test_a_group_of_ones_own_opens_the_folder_to_nobody(home, monkeypatch, tmp_path):
    """Many machines give each account a private group and make new folders
    writable by it. That is not a folder others can write to."""
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    cfg.chmod(0o775)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(cfg))
    assert "its group can write to" in _cc.config_folder().problem
    monkeypatch.setattr(_cc, "_group_is_the_members_own", lambda gid: gid == cfg.stat().st_gid)
    assert _cc.config_folder().problem == ""
    cfg.chmod(0o777)                                    # anyone at all is still said
    assert "anyone on this computer" in _cc.config_folder().problem
    cfg.chmod(0o700)


def test_which_group_is_ones_own_never_raises(monkeypatch):
    real = REAL_OWN_GROUP
    assert real(-1) is False and real(2**31 - 2) is False and isinstance(real(os.getgid()), bool)
    assert real(4294967296) is False and real(-2) is False          # numbers no file can have
    import pwd
    monkeypatch.setattr(pwd, "getpwuid", lambda uid: (_ for _ in ()).throw(KeyError(uid)))
    assert real(os.getgid()) is False


@pytest.mark.usefixtures("private_disk")
def test_asking_claude_code_makes_nothing_others_can_write_to(home, monkeypatch, tmp_path):
    """Asked where its folder is, Claude Code makes the folder. What it makes
    then is the member's alone, whatever the umask."""
    made = tmp_path / "made_by_claude"
    _stand_in(tmp_path, monkeypatch, f'mkdir -p "{made}"; echo \'{{"configDirectory": "{made}"}}\'')
    old = os.umask(0o002)
    try:
        assert _cc.config_folder().path == made
    finally:
        os.umask(old)
    assert (made.stat().st_mode & 0o777) == 0o700 and _cc.config_folder().problem == ""


def test_a_folder_that_does_not_exist_yet_has_nothing_to_say(home, monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "not_made_yet"))
    assert _cc.config_folder().problem == ""


@pytest.mark.usefixtures("private_disk")
def test_the_cure_names_the_other_way_out_for_a_disk_that_will_not_take_it(home, monkeypatch, tmp_path):
    """On some shared disks the command succeeds and changes nothing."""
    cfg = tmp_path / "with space" / "cfg"
    cfg.mkdir(parents=True)
    cfg.chmod(0o770)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(cfg))
    problem = _cc.config_folder().problem
    assert f"chmod go-w '{cfg}' (if that changes nothing" in problem     # quoted, not recursive, nothing after it
    assert "the disk does not allow it" in problem and "under your home folder" in problem


@pytest.mark.usefixtures("private_disk")
def test_a_settings_file_nobody_else_can_reach_is_not_reported(home, monkeypatch, tmp_path):
    """A file open to its group inside a folder the group cannot enter."""
    cfg = tmp_path / "cfg"
    cfg.mkdir(mode=0o700)
    cfg.chmod(0o700)
    (cfg / "settings.json").write_text("{}", encoding="utf-8")
    (cfg / "settings.json").chmod(0o666)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(cfg))
    assert _cc.config_folder().problem == ""
    cfg.chmod(0o710)                                    # the group may enter: now it can
    assert "its group can write to" in _cc.config_folder().problem
    cfg.chmod(0o711)
    assert "anyone on this computer can write to" in _cc.config_folder().problem
    cfg.chmod(0o700)


@pytest.mark.usefixtures("private_disk")
@pytest.mark.parametrize("how", ["install", "setup"])
def test_a_folder_murmurent_makes_is_the_members_alone_whatever_the_umask(home, monkeypatch, tmp_path, how):
    cfg = tmp_path / "cfg"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(cfg))
    old = os.umask(0o002)
    try:
        if how == "install":
            _cc.install(backup=False)
        else:
            root = tmp_path / "commons"
            (root / "agents").mkdir(parents=True)
            monkeypatch.setattr(setup_cmd, "commons_root", lambda: root)
            monkeypatch.setattr(setup_cmd, "commons_source", lambda: "test")
            monkeypatch.setenv("MURMURENT_AGENTS_DIR", str(tmp_path / "no_antigravity"))
            assert setup_cmd.cmd_setup(show_next_step=False) == 0
    finally:
        os.umask(old)
    assert (cfg.stat().st_mode & 0o777) == 0o700 and _cc.config_folder().problem == ""


@pytest.mark.usefixtures("private_disk")
def test_folders_made_on_the_way_are_the_members_alone_too(home, monkeypatch, tmp_path):
    """Whoever can write to a parent can move the folder aside."""
    there = tmp_path / "there"
    there.mkdir()
    there.chmod(0o755)
    cfg = there / "a" / "b" / "cfg"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(cfg))
    old = os.umask(0o002)
    try:
        _cc.install(backup=False)
    finally:
        os.umask(old)
    assert [(p.stat().st_mode & 0o777) for p in (cfg, cfg.parent, cfg.parent.parent)] == [0o700] * 3
    assert (there.stat().st_mode & 0o777) == 0o755                     # what was there is not changed


@pytest.mark.usefixtures("private_disk")
@pytest.mark.parametrize("file_mode, folder_mode, moved, says", [
    (0o666, 0o777, True, "anyone on this computer can write to"),
    (0o666, 0o777, False, "anyone on this computer can write to"),
    (0o660, 0o770, True, "its group can write to"),
    (0o660, 0o770, False, ""),                          # the default folder's group is not reported
    (0o666, 0o700, True, ""),                           # nobody else can get to it
])
def test_a_settings_file_that_is_a_link_is_judged_where_it_really_is(home, monkeypatch, tmp_path,
                                                                    file_mode, folder_mode, moved, says):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "real.json").write_text("{}", encoding="utf-8")
    (elsewhere / "real.json").chmod(file_mode)
    elsewhere.chmod(folder_mode)
    cfg = tmp_path / "cfg" if moved else home / ".claude"
    cfg.mkdir(mode=0o700)
    cfg.chmod(0o700)
    (cfg / "settings.json").symlink_to(elsewhere / "real.json")
    if moved:
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(cfg))
    problem = _cc.config_folder().problem
    assert (says in problem) if says else problem == ""
    elsewhere.chmod(0o700)


@pytest.mark.usefixtures("private_disk")
def test_an_override_that_names_the_default_folder_is_judged_as_the_default(home, monkeypatch):
    (home / ".claude").mkdir()
    (home / ".claude").chmod(0o770)
    monkeypatch.setenv("MURMURENT_CC_DIR", str(home / ".claude"))
    assert _cc.config_folder().problem == ""
    (home / ".claude").chmod(0o700)


@pytest.mark.usefixtures("private_disk")
def test_a_folder_that_is_already_there_keeps_its_permissions(home, monkeypatch, tmp_path):
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    cfg.chmod(0o750)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(cfg))
    _cc.install(backup=False)
    assert (cfg.stat().st_mode & 0o777) == 0o750


# --- the override ------------------------------------------------------------------


@pytest.mark.parametrize("value", ["rel_over", "./x", "a/b", "."])
def test_an_override_that_is_not_a_full_path_is_refused(home, monkeypatch, tmp_path, value):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MURMURENT_CC_DIR", value)
    before = sorted(str(p) for p in tmp_path.rglob("*"))
    folder = _cc.config_folder()
    assert folder.source == "override" and folder.path == home / ".claude"
    assert "MURMURENT_CC_DIR" in folder.refused and "not a full path" in folder.refused
    with pytest.raises(_cc.SettingsUnreadable, match="nothing was installed"):
        _cc.install(backup=False)
    assert setup_cmd.cmd_setup(show_next_step=False) == 1
    assert sorted(str(p) for p in tmp_path.rglob("*")) == before
    check = doctor_cmd.check_settings_folder()
    assert check.status == doctor_cmd.WARN and "set MURMURENT_CC_DIR to a full path" in check.fix


def test_an_override_from_a_removed_folder_stops_nothing(home, monkeypatch, tmp_path):
    gone = tmp_path / "gone"
    gone.mkdir()
    monkeypatch.chdir(gone)
    gone.rmdir()
    monkeypatch.setenv("MURMURENT_CC_DIR", "rel_over")
    assert _cc.config_folder().refused and doctor_cmd.check_settings_folder().status == doctor_cmd.WARN
    assert doctor_cmd._cc_dir().is_absolute()


def test_an_override_with_a_tilde_is_the_home_as_it_always_was(home, monkeypatch):
    monkeypatch.setenv("MURMURENT_CC_DIR", "~/elsewhere")
    assert _cc.config_folder().path == home / "elsewhere" and not _cc.config_folder().refused


@pytest.mark.usefixtures("private_disk")
def test_an_override_also_says_when_others_can_write_to_its_folder(home, monkeypatch, tmp_path):
    over = tmp_path / "over"
    over.mkdir()
    over.chmod(0o777)
    monkeypatch.setenv("MURMURENT_CC_DIR", str(over))
    _says(monkeypatch, str(over))                       # the folder Claude Code reads: only the one finding
    problem = _cc.config_folder().problem
    assert problem.startswith("Claude Code's settings hold commands") and "anyone on this computer" in problem
    check = doctor_cmd.check_settings_folder()
    assert check.status == doctor_cmd.WARN and check.fix == ""
    _says(monkeypatch, None)                            # another folder: both are said
    both = _cc.config_folder().problem
    assert "MURMURENT_CC_DIR is set, so" in both and "anyone on this computer" in both


# --- the file of MCP servers --------------------------------------------------


def test_the_connector_file_moves_into_the_folder(home, monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cfg"))
    assert _cc.connector_file(_cc.config_folder()) == tmp_path / "cfg" / ".claude.json"


def test_the_connector_file_is_inside_even_when_the_variable_names_the_default(home, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(home / ".claude"))
    folder = _cc.config_folder()
    assert not folder.moved and _cc.connector_file(folder) == home / ".claude" / ".claude.json"


# --- asking Claude Code -------------------------------------------------------


def _stand_in(tmp_path, monkeypatch, body: str, version=NEW) -> Path:
    """A ``claude`` on the path that runs ``body``, and logs how it was called."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    log = tmp_path / "calls.log"
    exe = bin_dir / "claude"
    exe.write_text(f'#!/bin/sh\necho "$@ in $(pwd)" >> "{log}"\n{body}\n', encoding="utf-8")
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}/usr/bin{os.pathsep}/bin")
    monkeypatch.setattr(_cc, "claude_code_version", lambda: version)
    monkeypatch.setattr(_cc, "claude_code_folder", REAL_ASK)
    return log


ANSWER = {"loggedIn": True, "email": "someone@example.org", "orgName": "An Org",
          "configDirectory": "/somewhere/cfg", "projectsDirectory": "/somewhere/cfg/projects"}


def test_it_asks_auth_status_and_returns_the_one_field(home, monkeypatch, tmp_path):
    log = _stand_in(tmp_path, monkeypatch, f"cat <<'EOF'\n{json.dumps(ANSWER, indent=2)}\nEOF")
    assert _cc.claude_code_folder() == "/somewhere/cfg"
    assert log.read_text(encoding="utf-8").split("\n")[:1] == [f"auth status in {home}"]     # asked from the home folder
    folder = _cc.config_folder()
    assert folder == _cc.ConfigFolder(Path("/somewhere/cfg"), "claude")
    assert "example.org" not in repr(folder) + _cc.folder_note(folder)      # nothing else of the answer is kept


def test_an_answer_with_a_failing_exit_code_still_counts(home, monkeypatch, tmp_path):
    """Not logged in: Claude Code prints the folder and exits with 1."""
    _stand_in(tmp_path, monkeypatch, 'echo \'{"loggedIn": false, "configDirectory": "/somewhere/cfg"}\'; exit 1')
    assert _cc.claude_code_folder() == "/somewhere/cfg"


def test_it_asks_once_for_the_same_surroundings(home, monkeypatch, tmp_path):
    log = _stand_in(tmp_path, monkeypatch, 'echo \'{"configDirectory": "/somewhere/cfg"}\'')
    for _ in range(4):
        assert _cc.claude_code_folder() == "/somewhere/cfg"
    assert log.read_text(encoding="utf-8").count("auth status") == 1
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "/another")        # something it could depend on changed
    _cc.claude_code_folder()
    assert log.read_text(encoding="utf-8").count("auth status") == 2


@pytest.mark.parametrize("body", [
    "exit 3",                                           # says nothing
    "echo 'Not logged in'",                             # not JSON
    "printf '\\377\\376'",                              # not text
    "echo '[]'", "echo '7'", "echo 'null'",             # JSON, not a table
    "echo '{\"loggedIn\": true}'",                      # no such field
    "echo '{\"configDirectory\": 7}'", "echo '{\"configDirectory\": null}'",
    "echo '{\"configDirectory\": [\"/x\"]}'", "echo '{\"configDirectory\": \"  \"}'",
    "echo '{\"configDirectory\": \"/a\\u0000b\"}'",   # a name no system can hold
    "head -c 100000 /dev/zero | tr '\\0' '['",          # nested too deep to read
])
def test_an_answer_that_cannot_be_read_is_no_answer(home, monkeypatch, tmp_path, body):
    _stand_in(tmp_path, monkeypatch, body)
    assert _cc.claude_code_folder() is None
    assert _cc.config_folder() == _cc.ConfigFolder(home / ".claude", "default")


@pytest.mark.parametrize("version", [None, (2, 1, 346), (1, 0, 0)])
def test_an_old_or_unknown_claude_code_is_never_asked(home, monkeypatch, tmp_path, version):
    """It may not have the command, and could take the two words for a prompt."""
    log = _stand_in(tmp_path, monkeypatch, 'echo \'{"configDirectory": "/somewhere/cfg"}\'', version=version)
    assert _cc.claude_code_folder() is None and not log.exists()
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cfg"))      # the variable is still followed
    assert _cc.config_folder() == _cc.ConfigFolder(tmp_path / "cfg", "variable")


def test_with_no_claude_on_the_path_nothing_is_asked(home, monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    monkeypatch.setattr(_cc, "claude_code_version", lambda: NEW)
    monkeypatch.setattr(_cc, "claude_code_folder", REAL_ASK)
    assert _cc.claude_code_folder() is None


def test_a_claude_that_never_answers_is_given_up_on(home, monkeypatch, tmp_path):
    import subprocess

    _stand_in(tmp_path, monkeypatch, "sleep 30")
    real = subprocess.run
    monkeypatch.setattr(_cc.subprocess, "run", lambda *a, **k: real(*a, **{**k, "timeout": 0.5}))
    assert _cc.claude_code_folder() is None


# --- the install ---------------------------------------------------------------


def _hook_names(path: Path) -> set[str]:
    settings = json.loads(path.read_text(encoding="utf-8"))
    return {h.get("name") for groups in settings["hooks"].values() for g in groups for h in g["hooks"]}


def test_the_install_writes_where_claude_code_reads(home, monkeypatch, tmp_path):
    cfg = tmp_path / "cfg"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(cfg))
    notes: list[str] = []
    target, changed = _cc.install(backup=False, notes=notes)
    assert target == cfg / "settings.json" and changed
    assert _cc.INSTALLED_MARKER in _hook_names(target)
    assert set(_cc.MCP_REGISTRATIONS) <= set(json.loads((cfg / ".claude.json").read_text())["mcpServers"])
    assert not (home / ".claude").exists() and not (home / ".claude.json").exists()
    assert sum("not ~/.claude" in note for note in notes) == 1
    # The note of murmurent's own permission rules is kept under the file written.
    state = json.loads(_cc._rules_state_path().read_text(encoding="utf-8"))
    assert list(state) == [os.path.realpath(target)]


def test_the_install_leaves_an_earlier_one_in_the_default_folder_alone(home, monkeypatch, tmp_path):
    _cc.install(backup=False)
    before = {p: p.read_bytes() for p in (home / ".claude" / "settings.json", home / ".claude.json")}
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cfg"))
    _cc.install(backup=False)
    assert {p: p.read_bytes() for p in before} == before
    assert (tmp_path / "cfg" / "settings.json").is_file()


def test_by_default_the_install_is_where_it_always_was(home):
    notes: list[str] = []
    target, _ = _cc.install(backup=False, notes=notes)
    assert target == home / ".claude" / "settings.json" and (home / ".claude.json").is_file()
    assert not any("~/.claude" in note and "reads" in note for note in notes)


def test_a_settings_file_named_by_hand_is_used_as_named(home, monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cfg"))
    notes: list[str] = []
    named = tmp_path / "elsewhere" / "settings.json"
    target, _ = _cc.install(named, backup=False, notes=notes)
    assert target == named and named.is_file() and (home / ".claude.json").is_file()
    assert not (tmp_path / "cfg").exists() and not any("not ~/.claude" in note for note in notes)


# --- the profile, setup, the doctor and the two security checks ----------------


def test_the_profile_follows_the_folder_for_this_home_only(home, monkeypatch, tmp_path):
    cfg = tmp_path / "cfg"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(cfg))
    profile = _cc.ClaudeCodeProfile()
    mine = profile.install_paths(home)
    assert (mine.settings, mine.mcp, mine.rules, mine.agents) == (
        cfg / "settings.json", cfg / ".claude.json", cfg / "rules", cfg / "agents")
    assert profile.transcript_stores(home)[0].root == cfg / "projects"
    other = profile.install_paths(tmp_path / "another_home")
    assert other.settings == tmp_path / "another_home" / ".claude" / "settings.json"
    assert other.mcp == tmp_path / "another_home" / ".claude.json"
    assert not profile.installed(home).yes
    _cc.install(backup=False)
    (cfg / "agents").mkdir()
    assert profile.installed(home).yes


def test_setup_links_into_the_folder_and_says_so(home, monkeypatch, tmp_path, capsys):
    root = tmp_path / "commons"
    (root / "agents").mkdir(parents=True)
    (root / "rules").mkdir()
    (root / "agents" / "oracle.md").write_text("---\nname: oracle\n---\n", encoding="utf-8")
    (root / "rules" / "data-storage.md").write_text("# rule\n", encoding="utf-8")
    monkeypatch.setattr(setup_cmd, "commons_root", lambda: root)
    monkeypatch.setattr(setup_cmd, "commons_source", lambda: "test")
    cfg = tmp_path / "cfg"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(cfg))
    monkeypatch.setenv("MURMURENT_AGENTS_DIR", str(tmp_path / "no_antigravity"))
    assert setup_cmd._cc_dir() == cfg
    assert setup_cmd.cmd_setup(show_next_step=False) == 0
    assert (cfg / "agents" / "oracle.md").is_symlink() and (cfg / "rules" / "data-storage.md").is_symlink()
    assert not (home / ".claude").exists()
    assert "not ~/.claude (CLAUDE_CONFIG_DIR is set" in capsys.readouterr().out


def _installed(folder: Path) -> None:
    folder.mkdir(mode=0o700, exist_ok=True)             # a member's own folder, whatever the umask here
    _cc.install(folder / "settings.json", backup=False, mcp_path=folder / ".claude.json")
    (folder / "rules").mkdir(exist_ok=True)


def test_the_doctor_is_content_with_the_default(home):
    check = doctor_cmd.check_settings_folder()
    assert (check.name, check.status) == ("settings folder", doctor_cmd.OK)
    assert str(home / ".claude") in check.detail


def test_the_doctor_warns_when_murmurent_is_only_in_the_folder_claude_code_does_not_read(home, monkeypatch, tmp_path):
    _installed(home / ".claude")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cfg"))
    check = doctor_cmd.check_settings_folder()
    assert check.status == doctor_cmd.WARN and "only in ~/.claude" in check.detail
    assert "data guards are not in force" in check.detail and check.fix == "run: murmurent install"
    assert doctor_cmd._cc_dir() == tmp_path / "cfg"             # the other lines look where Claude Code reads
    assert doctor_cmd.check_hooks().status != doctor_cmd.OK


def test_the_doctor_warns_when_murmurent_is_in_neither(home, monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cfg"))
    check = doctor_cmd.check_settings_folder()
    assert check.status == doctor_cmd.WARN and "not installed there" in check.detail


def test_the_doctor_is_content_once_murmurent_is_in_the_folder(home, monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cfg"))
    _installed(tmp_path / "cfg")
    check = doctor_cmd.check_settings_folder()
    assert check.status == doctor_cmd.OK and "murmurent is installed there" in check.detail


@pytest.mark.parametrize("content", [None, b"", b"not json", b"\xff\xfe", b"[]", b'{"hooks": 7}'])
def test_the_doctor_reads_any_settings_file_without_failing(home, monkeypatch, tmp_path, content):
    cfg = tmp_path / "cfg"
    cfg.mkdir(mode=0o700)
    (cfg / "rules").mkdir()
    if content is not None:
        (cfg / "settings.json").write_bytes(content)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(cfg))
    assert doctor_cmd.check_settings_folder().status == doctor_cmd.WARN


def test_the_settings_folder_line_is_among_the_doctors_checks(home, monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("MURMURENT_HARNESSES", "claude_code")    # whether or not this machine has a claude
    names = [check.name for check in doctor_cmd.check_harnesses()]
    assert "settings folder" in names


def test_the_watch_looks_for_its_guard_in_the_folder_claude_code_reads(home, monkeypatch, tmp_path):
    _installed(home / ".claude")                                # there, and not read
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cfg"))
    assert bookworm_watch.guard_installed() is False
    _installed(tmp_path / "cfg")
    assert bookworm_watch.guard_installed() is True


def test_the_security_review_reads_the_settings_claude_code_reads(home, monkeypatch, tmp_path):
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    (cfg / "settings.json").write_text('{"marker": "cfg"}', encoding="utf-8")
    (home / ".claude").mkdir()
    (home / ".claude" / "settings.json").write_text('{"marker": "home"}', encoding="utf-8")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(cfg))
    machine, _project = security_agent_review._collect_cc_settings(tmp_path / "repo")
    assert machine == {"marker": "cfg"}
