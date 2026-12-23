"""Tests for ``CLAUDE_CONFIG_DIR`` (Discussion #426, item 2).

From Claude Code 2.1.347 a session started with ``CLAUDE_CONFIG_DIR`` set loads
no rule from ``~/.claude`` and keeps its settings in the folder the variable
names. ``murmurent setup``, ``scripts/setup.sh`` and ``murmurent install
--hooks`` must therefore put the commons and the hooks in that folder too, or
stop and say why they cannot. Every test here works in ``tmp_path``: the home
folder and the variable both point there.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import click
import pytest
from click.testing import CliRunner

from murmurent.cli import cli
from murmurent.commands import doctor_cmd, install_cmd, setup_cmd
from murmurent.core import harness_claude_code as _cc

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture
def home(tmp_path, monkeypatch) -> Path:
    """A home folder in ``tmp_path`` with an empty ``~/.claude``."""
    folder = tmp_path / "home"
    (folder / ".claude").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(folder))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: folder))
    monkeypatch.delenv("MURMURENT_CC_DIR", raising=False)
    monkeypatch.delenv("MURMURENT_AGENTS_DIR", raising=False)
    return folder


@pytest.fixture
def commons(tmp_path, monkeypatch) -> Path:
    root = tmp_path / "commons"
    for sub in ("agents", "rules", "skills", "output_styles"):
        (root / sub).mkdir(parents=True)
    (root / "agents" / "oracle.md").write_text("# oracle\n", encoding="utf-8")
    (root / "rules" / "data-storage.md").write_text("# rule\n", encoding="utf-8")
    (root / "output_styles" / "plain_english.md").write_text("# style\n", encoding="utf-8")
    (root / "skills" / "murmurent-push").mkdir()
    (root / "skills" / "murmurent-push" / "SKILL.md").write_text("# skill\n", encoding="utf-8")
    (root / "CLAUDE.md").write_text("# claude\n", encoding="utf-8")
    monkeypatch.setenv("MURMURENT_COMMONS_ROOT", str(root))
    return root


WIRED = ("rules/data-storage.md", "agents/oracle.md", "skills/murmurent-push",
         "output-styles/plain_english.md", "CLAUDE.md")


# --- which folders ------------------------------------------------------------


def test_only_the_home_folder_when_the_variable_is_not_set(home):
    assert _cc.config_dir_override() is None
    assert _cc.claude_folders() == [home / ".claude"]
    assert _cc.settings_targets() == [(home / ".claude" / "settings.json", home / ".claude.json")]


def test_the_variable_adds_its_folder(home, tmp_path, monkeypatch):
    other = tmp_path / "claude_work"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(other))
    assert _cc.claude_folders() == [home / ".claude", other]
    assert _cc.settings_targets()[1] == (other / "settings.json", other / ".claude.json")


def test_the_variable_naming_the_home_folder_adds_nothing(home, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(home / ".claude") + "/")
    assert _cc.claude_folders() == [home / ".claude"]


def test_the_variable_is_also_read_from_the_settings_file(home, tmp_path):
    """A member may set it in the ``env`` table of ``~/.claude/settings.json``
    and never in the shell that runs the install."""
    other = tmp_path / "claude_work"
    (home / ".claude" / "settings.json").write_text(
        json.dumps({"env": {"CLAUDE_CONFIG_DIR": str(other)}}), encoding="utf-8")
    assert _cc.config_dir_override() == other


@pytest.mark.parametrize("value", ["~/.claude-work", "claude-work", "./cfg"])
def test_a_value_that_is_not_a_full_path_is_refused(home, monkeypatch, value):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", value)
    with pytest.raises(_cc.ConfigDirUnusable) as said:
        _cc.config_dir_override()
    assert "full path" in str(said.value)


# --- murmurent setup ----------------------------------------------------------


def test_setup_links_the_commons_into_both_folders(home, commons, tmp_path, monkeypatch, capsys):
    other = tmp_path / "claude_work"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(other))
    assert setup_cmd.cmd_setup(show_next_step=False) == 0
    for folder in (home / ".claude", other):
        for item in WIRED:
            link = folder / item
            assert link.is_symlink(), f"{link} is not linked"
            assert str(link.resolve()).startswith(str(commons.resolve()))
    said = capsys.readouterr().out
    assert "CLAUDE_CONFIG_DIR is set" in said and str(other) in said


def test_setup_without_the_variable_touches_one_folder(home, commons, tmp_path, capsys):
    assert setup_cmd.cmd_setup(show_next_step=False) == 0
    assert (home / ".claude" / "rules" / "data-storage.md").is_symlink()
    assert "CLAUDE_CONFIG_DIR" not in capsys.readouterr().out


def test_setup_keeps_a_members_own_file_in_the_second_folder(home, commons, tmp_path, monkeypatch):
    other = tmp_path / "claude_work"
    (other / "rules").mkdir(parents=True)
    (other / "rules" / "data-storage.md").write_text("# mine\n", encoding="utf-8")
    (other / "CLAUDE.md").write_text("# my own\n", encoding="utf-8")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(other))
    assert setup_cmd.cmd_setup(show_next_step=False) == 0
    assert (other / "rules" / "data-storage.md").read_text(encoding="utf-8") == "# mine\n"
    assert not (other / "CLAUDE.md").is_symlink()
    assert (other / "agents" / "oracle.md").is_symlink()


def test_setup_removes_a_dangling_link_in_the_second_folder(home, commons, tmp_path, monkeypatch):
    other = tmp_path / "claude_work"
    (other / "rules").mkdir(parents=True)
    (other / "rules" / "retired.md").symlink_to(commons / "rules" / "retired.md")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(other))
    assert setup_cmd.cmd_setup(show_next_step=False) == 0
    assert not (other / "rules" / "retired.md").is_symlink()


def test_setup_stops_when_the_variable_is_not_a_full_path(home, commons, monkeypatch, capsys):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "~/.claude-work")
    assert setup_cmd.cmd_setup(show_next_step=False) == 1
    assert "full path" in capsys.readouterr().err
    assert not (home / ".claude" / "rules").exists()      # stopped before linking anything


def test_a_redirected_setup_ignores_the_variable(home, commons, tmp_path, monkeypatch):
    """``MURMURENT_CC_DIR`` names the one folder to use: nothing else is written."""
    other = tmp_path / "claude_work"
    monkeypatch.setenv("MURMURENT_CC_DIR", str(tmp_path / "cc"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(other))
    assert setup_cmd.cmd_setup(show_next_step=False) == 0
    assert (tmp_path / "cc" / "rules" / "data-storage.md").is_symlink()
    assert not other.exists()


# --- murmurent install --hooks ------------------------------------------------


def _has_the_guards(settings_file: Path) -> bool:
    settings = json.loads(settings_file.read_text(encoding="utf-8"))
    names = {h.get("name") for entries in settings["hooks"].values() for e in entries
             for h in e.get("hooks", [])}
    return _cc.INSTALLED_MARKER in names


def test_install_writes_the_hooks_into_both_settings_files(home, tmp_path, monkeypatch, capsys):
    other = tmp_path / "claude_work"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(other))
    first = install_cmd.cmd_install(hooks=True, backup=False)
    assert first == home / ".claude" / "settings.json"
    assert _has_the_guards(home / ".claude" / "settings.json")
    assert _has_the_guards(other / "settings.json")
    for mcp_file in (home / ".claude.json", other / ".claude.json"):
        assert "murmurent-oracle" in json.loads(mcp_file.read_text(encoding="utf-8"))["mcpServers"]
    said = capsys.readouterr().out
    assert "CLAUDE_CONFIG_DIR is set" in said
    assert str(other / "settings.json") in said


def test_install_without_the_variable_writes_one_settings_file(home, tmp_path, capsys):
    install_cmd.cmd_install(hooks=True, backup=False)
    assert _has_the_guards(home / ".claude" / "settings.json")
    assert "CLAUDE_CONFIG_DIR" not in capsys.readouterr().out


def test_install_into_a_named_file_ignores_the_variable(home, tmp_path, monkeypatch):
    other = tmp_path / "claude_work"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(other))
    target = tmp_path / "elsewhere" / "settings.json"
    assert install_cmd.cmd_install(hooks=True, settings_path=target, backup=False) == target
    assert not other.exists()
    assert not (home / ".claude" / "settings.json").exists()


def test_install_stops_when_the_variable_is_not_a_full_path(home, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "claude-work")
    with pytest.raises(click.ClickException) as said:
        install_cmd.cmd_install(hooks=True, backup=False)
    assert "full path" in said.value.message
    assert not (home / ".claude" / "settings.json").exists()


def test_install_keeps_what_is_already_in_the_second_settings_file(home, tmp_path, monkeypatch):
    other = tmp_path / "claude_work"
    other.mkdir()
    (other / "settings.json").write_text(json.dumps({"theme": "dark"}), encoding="utf-8")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(other))
    install_cmd.cmd_install(hooks=True, backup=True)
    assert json.loads((other / "settings.json").read_text(encoding="utf-8"))["theme"] == "dark"
    assert json.loads((other / "settings.json.bak").read_text(encoding="utf-8")) == {"theme": "dark"}


# --- the version docs/setup.md asks for ---------------------------------------


def test_an_old_claude_code_is_named_in_a_note(tmp_path, monkeypatch):
    monkeypatch.setattr(_cc, "claude_code_version", lambda: (2, 1, 348))
    notes: list[str] = []
    _cc.install(tmp_path / "settings.json", backup=False, notes=notes)
    assert any("older than 2.1.349" in note for note in notes)


@pytest.mark.parametrize("version", [(2, 1, 349), (2, 2, 0), None])
def test_no_version_note_when_new_enough_or_unknown(tmp_path, monkeypatch, version):
    monkeypatch.setattr(_cc, "claude_code_version", lambda: version)
    notes: list[str] = []
    _cc.install(tmp_path / "settings.json", backup=False, notes=notes)
    assert not any("older than 2.1.349" in note for note in notes)


# --- murmurent doctor ---------------------------------------------------------


@pytest.fixture
def quiet_doctor(monkeypatch):
    monkeypatch.setattr(doctor_cmd, "check_path_tools",
                        lambda: doctor_cmd.Check("path", doctor_cmd.OK, "pinned for tests"))


def test_doctor_says_nothing_without_the_variable(home, commons):
    assert doctor_cmd.check_config_dir() is None


def test_doctor_fails_a_second_folder_murmurent_is_not_in(home, commons, tmp_path, monkeypatch, quiet_doctor):
    """The case the report describes: installed first, variable set later."""
    setup_cmd.cmd_setup(show_next_step=False)
    install_cmd.cmd_install(hooks=True, backup=False)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude_work"))
    check = doctor_cmd.check_config_dir()
    assert check is not None and check.status == doctor_cmd.FAIL
    assert "no murmurent rules" in check.detail and "no murmurent hooks" in check.detail
    assert check.fix == "run: murmurent install"
    result = CliRunner().invoke(cli, ["doctor"])
    assert result.exit_code == 1
    assert "config folder" in result.output


def test_doctor_passes_once_both_folders_are_wired(home, commons, tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude_work"))
    setup_cmd.cmd_setup(show_next_step=False)
    install_cmd.cmd_install(hooks=True, backup=False)
    check = doctor_cmd.check_config_dir()
    assert check is not None and check.status == doctor_cmd.OK


def test_doctor_reports_a_value_that_is_not_a_full_path(home, commons, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "~/.claude-work")
    check = doctor_cmd.check_config_dir()
    assert check is not None and check.status == doctor_cmd.FAIL
    assert "full path" in check.detail


# --- scripts/setup.sh ---------------------------------------------------------


def _run_setup_sh(home: Path, tmp_path: Path, config_dir: str | None,
                  hooks_into: Path | None = None) -> subprocess.CompletedProcess:
    """Run the real script with the home folder in ``tmp_path``. The
    ``murmurent`` it calls is a stand-in that only records how it was called,
    so the script's own linking is what is tested."""
    stand_in = tmp_path / "bin"
    stand_in.mkdir(exist_ok=True)
    tool = stand_in / "murmurent"
    writes = (f'[ "$1" = install ] && mkdir -p "{hooks_into}" && '
              f'echo murmurent.hooks > "{hooks_into}/settings.json"\n') if hooks_into else ""
    tool.write_text(f'#!/bin/sh\necho "$@" >> "{tmp_path}/murmurent_calls"\n{writes}exit 0\n',
                    encoding="utf-8")
    tool.chmod(0o755)
    env = {"HOME": str(home), "PATH": f"{stand_in}:/usr/bin:/bin"}
    if config_dir is not None:
        env["CLAUDE_CONFIG_DIR"] = config_dir
    return subprocess.run(["bash", str(REPO / "scripts" / "setup.sh")], env=env,
                          capture_output=True, text=True, timeout=120)


pytestmark_sh = pytest.mark.skipif(sys.platform == "win32", reason="setup.sh is a Unix script")


@pytestmark_sh
def test_setup_sh_links_into_both_folders(home, tmp_path):
    other = tmp_path / "claude_work"
    done = _run_setup_sh(home, tmp_path, str(other), hooks_into=other)
    assert done.returncode == 0, done.stdout + done.stderr
    for folder in (home / ".claude", other):
        assert (folder / "rules" / "data-storage.md").resolve() == REPO / "rules" / "data-storage.md"
        assert (folder / "agents" / "oracle.md").is_symlink()
        assert (folder / "skills" / "murmurent-push").is_symlink()
        assert (folder / "output-styles" / "plain_english.md").is_symlink()
        assert (folder / "CLAUDE.md").resolve() == REPO / "CLAUDE.md"
    assert "CLAUDE_CONFIG_DIR is set" in done.stdout
    assert "install --hooks" in (tmp_path / "murmurent_calls").read_text(encoding="utf-8")


@pytestmark_sh
def test_setup_sh_reads_the_variable_from_the_settings_file(home, tmp_path):
    other = tmp_path / "claude_work"
    (home / ".claude" / "settings.json").write_text(
        json.dumps({"env": {"CLAUDE_CONFIG_DIR": str(other)}}), encoding="utf-8")
    done = _run_setup_sh(home, tmp_path, None, hooks_into=other)
    assert done.returncode == 0, done.stdout + done.stderr
    assert (other / "rules" / "data-storage.md").is_symlink()


@pytestmark_sh
def test_setup_sh_without_the_variable_touches_one_folder(home, tmp_path):
    done = _run_setup_sh(home, tmp_path, None)
    assert done.returncode == 0, done.stdout + done.stderr
    assert (home / ".claude" / "rules" / "data-storage.md").is_symlink()
    assert "CLAUDE_CONFIG_DIR" not in done.stdout


@pytestmark_sh
def test_setup_sh_removes_a_dangling_link_in_the_second_folder(home, tmp_path):
    other = tmp_path / "claude_work"
    (other / "rules").mkdir(parents=True)
    (other / "rules" / "retired.md").symlink_to(REPO / "rules" / "retired.md")
    (other / "rules" / "mine.md").symlink_to(tmp_path / "gone.md")     # a member's own broken link stays
    # The same in ~/.claude/rules: the case of Discussion #420 item 1, where a
    # rule murmurent stopped shipping left a link that pointed at nothing.
    (home / ".claude" / "rules").mkdir()
    (home / ".claude" / "rules" / "retired.md").symlink_to(REPO / "rules" / "local" / "retired.md")
    done = _run_setup_sh(home, tmp_path, str(other), hooks_into=other)
    assert done.returncode == 0, done.stdout + done.stderr
    assert not (home / ".claude" / "rules" / "retired.md").is_symlink()
    assert "removed dangling" in done.stdout
    assert not (other / "rules" / "retired.md").is_symlink()
    assert (other / "rules" / "mine.md").is_symlink()


@pytestmark_sh
def test_setup_sh_stops_when_the_variable_is_not_a_full_path(home, tmp_path):
    done = _run_setup_sh(home, tmp_path, "claude-work")
    assert done.returncode == 1
    assert "full path" in done.stdout
    assert not (home / ".claude" / "rules").exists()


@pytestmark_sh
def test_setup_sh_stops_when_an_older_murmurent_left_the_second_folder_without_hooks(home, tmp_path):
    """The ``murmurent`` on the path may predate this change and write
    ``~/.claude/settings.json`` only. The script must not then say all is well."""
    other = tmp_path / "claude_work"
    done = _run_setup_sh(home, tmp_path, str(other))        # the stand-in writes no hooks
    assert done.returncode == 3
    assert "the hooks are not in" in done.stdout


@pytestmark_sh
@pytest.mark.parametrize("which", ["home", "top"])
def test_setup_sh_refuses_a_folder_that_holds_the_usual_one(home, tmp_path, which):
    done = _run_setup_sh(home, tmp_path, str(home) if which == "home" else "/")
    assert done.returncode == 1
    assert "holds ~/.claude itself" in done.stdout
    assert not (home / "rules").exists()


@pytest.mark.parametrize("which", ["home", "top", "home/"])
def test_a_folder_that_holds_the_usual_one_is_refused(home, monkeypatch, which):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", {"home": str(home), "top": "/", "home/": f"{home}/"}[which])
    with pytest.raises(_cc.ConfigDirUnusable) as said:
        _cc.config_dir_override()
    assert "holds" in str(said.value)


# --- a damaged .claude.json ---------------------------------------------------


@pytest.mark.parametrize("damaged", ['{"oauthAccount": {"half": ', "[]", '{"mcpServers": []}'])
def test_a_damaged_mcp_file_is_left_as_it_is(home, tmp_path, monkeypatch, capsys, damaged):
    """``.claude.json`` also holds the login. One that cannot be read used to
    be replaced by a file with the MCP servers alone."""
    other = tmp_path / "claude_work"
    other.mkdir()
    (other / ".claude.json").write_text(damaged, encoding="utf-8")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(other))
    install_cmd.cmd_install(hooks=True, backup=False)
    assert (other / ".claude.json").read_text(encoding="utf-8") == damaged
    assert _has_the_guards(other / "settings.json")         # the guards are still written
    assert "The MCP servers were not written" in capsys.readouterr().out


def test_doctor_names_a_missing_data_storage_rule(home, commons, tmp_path, monkeypatch):
    other = tmp_path / "claude_work"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(other))
    setup_cmd.cmd_setup(show_next_step=False)
    install_cmd.cmd_install(hooks=True, backup=False)
    (commons / "rules" / "voice.md").write_text("# voice\n", encoding="utf-8")
    (other / "rules" / "voice.md").symlink_to(commons / "rules" / "voice.md")
    (other / "rules" / "data-storage.md").unlink()
    check = doctor_cmd.check_config_dir()
    assert check is not None and check.status == doctor_cmd.FAIL
    assert "no rules/data-storage.md" in check.detail
