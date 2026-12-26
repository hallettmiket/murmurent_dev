"""Tests for three small points of the install (Discussions #426 item 3, #420 item 1).

* ``murmurent install --hooks`` says when Claude Code is older than 2.1.349.
* A ``.claude.json`` that cannot be read is left as it is.
* ``scripts/setup.sh`` removes a link that points at a rule murmurent no
  longer ships, and leaves a member's own broken link alone.

Everything here works in ``tmp_path``.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from murmurent.commands import install_cmd
from murmurent.core import harness_claude_code as _cc

REPO = Path(__file__).resolve().parents[1]


# --- the version docs/setup.md asks for ---------------------------------------


def test_an_old_claude_code_is_named_in_a_note(tmp_path, monkeypatch):
    monkeypatch.setattr(_cc, "claude_code_version", lambda: (2, 1, 348))
    notes: list[str] = []
    _cc.install(tmp_path / "settings.json", backup=False, mcp_path=tmp_path / "mcp.json", notes=notes)
    assert any("older than 2.1.349" in note for note in notes)


@pytest.mark.parametrize("version", [(2, 1, 349), (2, 2, 0), None])
def test_no_version_note_when_new_enough_or_unknown(tmp_path, monkeypatch, version):
    monkeypatch.setattr(_cc, "claude_code_version", lambda: version)
    notes: list[str] = []
    _cc.install(tmp_path / "settings.json", backup=False, mcp_path=tmp_path / "mcp.json", notes=notes)
    assert not any("older than 2.1.349" in note for note in notes)


# --- a damaged .claude.json ---------------------------------------------------


@pytest.mark.parametrize("damaged", ['{"oauthAccount": {"half": ', "[]", '{"mcpServers": []}'])
def test_a_damaged_mcp_file_is_left_as_it_is(tmp_path, damaged):
    """``.claude.json`` also holds the login. One that cannot be read used to
    be replaced by a file with the MCP servers alone."""
    mcp_file = tmp_path / ".claude.json"
    mcp_file.write_text(damaged, encoding="utf-8")
    notes: list[str] = []
    target, _ = _cc.install(tmp_path / "settings.json", backup=False, mcp_path=mcp_file, notes=notes)
    assert mcp_file.read_text(encoding="utf-8") == damaged
    assert "hooks" in json.loads(target.read_text(encoding="utf-8"))      # the guards are still written
    assert any("The MCP servers were not written" in note for note in notes)


def test_a_readable_mcp_file_keeps_everything_else(tmp_path):
    mcp_file = tmp_path / ".claude.json"
    mcp_file.write_text(json.dumps({"oauthAccount": {"x": 1}, "mcpServers": {"slack": {"command": "npx"}}}),
                        encoding="utf-8")
    _cc.install(tmp_path / "settings.json", backup=False, mcp_path=mcp_file)
    data = json.loads(mcp_file.read_text(encoding="utf-8"))
    assert data["oauthAccount"] == {"x": 1}
    assert "slack" in data["mcpServers"] and "murmurent-oracle" in data["mcpServers"]
    assert not list(tmp_path.glob("*murmurent_tmp"))


@pytest.mark.skipif(sys.platform == "win32", reason="Unix file permissions and links")
def test_the_mcp_file_keeps_its_permissions_and_its_link(tmp_path):
    """The file holds the login, so one only its owner may read stays that
    way, and a file that is a link is written where the link points."""
    kept = tmp_path / "dotfiles" / "claude.json"
    kept.parent.mkdir()
    kept.write_text("{}", encoding="utf-8")
    kept.chmod(0o600)
    mcp_file = tmp_path / ".claude.json"
    mcp_file.symlink_to(kept)
    _cc.install(tmp_path / "settings.json", backup=False, mcp_path=mcp_file)
    assert mcp_file.is_symlink()
    assert "murmurent-oracle" in json.loads(kept.read_text(encoding="utf-8"))["mcpServers"]
    assert kept.stat().st_mode & 0o777 == 0o600
    new = tmp_path / "new" / ".claude.json"                    # none there yet: owner-only
    _cc.install(tmp_path / "settings2.json", backup=False, mcp_path=new)
    assert new.stat().st_mode & 0o777 == 0o600


def test_the_tests_do_not_write_the_real_mcp_file(tmp_path):
    """The fixture in conftest.py: an install into a temporary settings file
    must not reach ``~/.claude.json``."""
    assert _cc.default_mcp_path() == tmp_path / "_claude.json"
    install_cmd.cmd_install(hooks=True, settings_path=tmp_path / "settings.json", backup=False)
    assert (tmp_path / "_claude.json").is_file()


# --- scripts/setup.sh: links that point at nothing -----------------------------


@pytest.mark.skipif(sys.platform == "win32", reason="setup.sh is a Unix script")
def test_setup_sh_removes_a_dangling_commons_link(tmp_path):
    """Discussion #420 item 1: a rule murmurent stopped shipping left a link in
    ``~/.claude/rules`` that pointed at nothing, and Claude Code before 2.1.345
    then ignored every rule in the folder. The ``murmurent`` the script calls
    is a stand-in, so the script's own work is what is tested."""
    home = tmp_path / "home"
    rules = home / ".claude" / "rules"
    rules.mkdir(parents=True)
    (rules / "retired.md").symlink_to(REPO / "rules" / "local" / "retired.md")
    (rules / "mine.md").symlink_to(tmp_path / "gone.md")       # a member's own broken link stays
    stand_in = tmp_path / "bin"
    stand_in.mkdir()
    (stand_in / "murmurent").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    (stand_in / "murmurent").chmod(0o755)
    done = subprocess.run(["bash", str(REPO / "scripts" / "setup.sh")],
                          env={"HOME": str(home), "PATH": f"{stand_in}:/usr/bin:/bin"},
                          capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stdout + done.stderr
    assert not (rules / "retired.md").is_symlink()
    assert (rules / "mine.md").is_symlink()
    assert "removed dangling" in done.stdout
    assert (rules / "data-storage.md").resolve() == REPO / "rules" / "data-storage.md"
