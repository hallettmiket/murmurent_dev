"""The OpenCode profile: its install, and the guard judging what OpenCode
sends its plugin (payload shapes recorded from OpenCode 2.5.1, 2026-12-16)."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from murmurent.core import harness_policy as hp
from murmurent.core.harness_opencode import MARKER, OpenCodeProfile, absolute_command
from murmurent.hooks import adapter


@pytest.fixture()
def root(tmp_path, monkeypatch):
    r = tmp_path / "data"
    (r / "immutable" / "p").mkdir(parents=True)
    (r / "immutable" / "p" / "x.csv").write_text("a")
    (r / "append_only" / "p" / "e").mkdir(parents=True)
    (r / "append_only" / "p" / "e" / "out.csv").write_text("a")
    monkeypatch.setenv("MURMURENT_DATA_ROOT", str(r))
    monkeypatch.delenv("MURMURENT_LAB_VM_ROOT", raising=False)
    return r


def judge(payload: dict) -> str:
    out = io.StringIO()
    adapter.main(["--harness", "opencode", "--event", "PreToolUse"], io.StringIO(json.dumps(payload)), out)
    return json.loads(out.getvalue())["decision"]


def test_registered():
    assert "opencode" in hp.profiles()
    assert hp.profiles()["opencode"].facts.place in hp.PLACES


@pytest.mark.parametrize("make", [
    # the edit tool, before it runs and at the permission check
    lambda r: {"action": "edit", "input": {"path": "x.csv"}, "cwd": f"{r}/immutable/p"},
    lambda r: {"action": "edit", "resources": ["x.csv"], "cwd": f"{r}/immutable/p",
               "metadata": {"files": [{"file": "x.csv", "status": "modified"}]}},
    # the write tool arrives as action edit with status added
    lambda r: {"action": "edit", "resources": ["new.csv"], "cwd": f"{r}/immutable/p",
               "metadata": {"files": [{"file": "new.csv", "status": "added"}]}},
    # overwrite and delete in append_only
    lambda r: {"action": "edit", "resources": ["out.csv"], "cwd": f"{r}/append_only/p/e",
               "metadata": {"files": [{"file": "out.csv", "status": "modified"}]}},
    lambda r: {"action": "patch", "resources": ["out.csv"], "cwd": f"{r}/append_only/p/e",
               "metadata": {"files": [{"file": "ok.txt", "status": "added"}, {"file": "out.csv", "status": "deleted"}]}},
    # shell: the full line, relative paths and a change of folder
    lambda r: {"action": "shell", "input": {"command": f"cd {r}/immutable/p && rm x.csv"}, "cwd": "/tmp"},
    lambda r: {"action": "shell", "input": {"command": "rm out.csv"}, "cwd": f"{r}/append_only/p/e"},
    lambda r: {"action": "shell", "input": {"command": "echo data > out.csv"}, "cwd": f"{r}/append_only/p/e"},
    lambda r: {"action": "shell", "input": {"command": "cd ../../.. && rm -rf immutable"}, "cwd": f"{r}/append_only/p/e"},
    lambda r: {"action": "edit", "input": {"path": "../../../immutable/p/x.csv"}, "cwd": f"{r}/append_only/p/e"},
])
def test_refused(root, make):
    assert judge(make(root)) == "deny"


@pytest.mark.parametrize("make", [
    lambda r: {"action": "edit", "resources": ["new.csv"], "cwd": f"{r}/append_only/p/e",
               "metadata": {"files": [{"file": "new.csv", "status": "added"}]}},
    lambda r: {"action": "shell", "input": {"command": "echo hi > new.txt && ls -la"}, "cwd": f"{r}/append_only/p/e"},
    lambda r: {"action": "shell", "input": {"command": "echo hi"}, "cwd": "/tmp"},
    lambda r: {"action": "edit", "input": {"path": "notes.md"}, "cwd": "/tmp"},
])
def test_allowed(root, make):
    assert judge(make(root)) == "allow"


def test_absolute_command_follows_cd():
    assert absolute_command("cd sub && rm a.txt", "/w") == "cd /w/sub ; rm /w/sub/a.txt"
    assert absolute_command("echo x > out.csv", "/w") == "echo /w/x > /w/out.csv"
    assert absolute_command("ls -la $HOME", "/w") == "ls -la '$HOME'"


def test_install(tmp_path, root):
    commons = Path(__file__).resolve().parents[1]
    report = OpenCodeProfile().install(tmp_path, commons)
    cfg = tmp_path / ".config" / "opencode"
    assert MARKER in (cfg / "AGENTS.md").read_text()
    assert (cfg / "agents" / "blacksmith.md").read_text().startswith("---\ndescription:")
    plugin = (cfg / "plugins" / "murmurent-governance" / "index.js").read_text()
    assert str(root) in plugin and "__MURMURENT" not in plugin
    assert OpenCodeProfile().installed(tmp_path).yes
    assert report.written


def test_install_leaves_own_agents_md(tmp_path, root):
    cfg = tmp_path / ".config" / "opencode"
    cfg.mkdir(parents=True)
    (cfg / "AGENTS.md").write_text("mine")
    report = OpenCodeProfile().install(tmp_path, Path(__file__).resolve().parents[1])
    assert (cfg / "AGENTS.md").read_text() == "mine"
    assert any("your own" in s for s in report.skipped)


def test_install_writes_mcp_servers_and_keeps_the_rest(tmp_path, root):
    import json
    from murmurent.core.harness_claude_code import MCP_REGISTRATIONS
    cfg = tmp_path / ".config" / "opencode"
    cfg.mkdir(parents=True)
    (cfg / "opencode.json").write_text(json.dumps(
        {"model": "local/inkling", "mcp": {"servers": {"mine": {"type": "local", "command": ["x"]}}}}))
    OpenCodeProfile().install(tmp_path, Path(__file__).resolve().parents[1])
    data = json.loads((cfg / "opencode.json").read_text())
    assert data["model"] == "local/inkling"
    servers = data["mcp"]["servers"]
    assert servers["mine"] == {"type": "local", "command": ["x"]}
    for name, spec in MCP_REGISTRATIONS.items():
        assert servers[name]["type"] == "local"
        assert servers[name]["command"] == [spec["command"], *spec["args"]]
        assert "env" not in servers[name]


def test_install_leaves_jsonc_and_bad_json_alone(tmp_path, root):
    cfg = tmp_path / ".config" / "opencode"
    cfg.mkdir(parents=True)
    (cfg / "opencode.jsonc").write_text("// mine\n{}")
    report = OpenCodeProfile().install(tmp_path, Path(__file__).resolve().parents[1])
    assert not (cfg / "opencode.json").exists()
    assert any(s.startswith("mcp:") and "jsonc" in s for s in report.skipped)

    other = tmp_path / "b"
    (other / ".config" / "opencode").mkdir(parents=True)
    (other / ".config" / "opencode" / "opencode.json").write_text("{not json")
    report = OpenCodeProfile().install(other, Path(__file__).resolve().parents[1])
    assert (other / ".config" / "opencode" / "opencode.json").read_text() == "{not json"
    assert any("not valid JSON" in s for s in report.skipped)
    assert not OpenCodeProfile().installed(other).yes
