"""Tests for graded cases run in Google Antigravity (core/agent_eval_agy.py)
and for the one opening in their sealed box (core/agent_eval_door.py). No test
reaches Google or uses a real sign-in."""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import shutil
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from murmurent.core import agent_eval as ae
from murmurent.core import agent_eval_agy as agy
from murmurent.core import agent_eval_door as dr

from tests.test_agent_eval import _repo

ACCESS = "made-up-access-" + "abcdefghij" * 6
RENEW = "made-up-renewal-part"


def _sign_in(home: Path, access: str = "old") -> None:
    f = home / agy.SIGN_IN
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"token": {"access_token": access, "refresh_token": RENEW, "token_type": "Bearer",
                                       "expiry": "2026-12-24T00:00:00Z"}, "auth_method": "consumer"}))


def _mint(seconds: int = 3600):
    """Stands in for ``agy models``: writes a new pass into the home it is given."""
    def run(cmd, env, **kw):
        f = Path(env["HOME"]) / agy.SIGN_IN
        data = json.loads(f.read_text())
        assert data["token"]["expiry"].startswith("2000")
        end = dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=seconds)
        data["token"].update(access_token=ACCESS, expiry=end.strftime("%Y-%m-%dT%H:%M:%S.123456789Z"))
        f.write_text(json.dumps(data))
        run.homes.append(env["HOME"])
        return subprocess.CompletedProcess(cmd, 0, "", "")
    run.homes = []
    return run


@pytest.fixture
def ready(tmp_path, monkeypatch):
    """A Linux machine with the box, agy and a sign-in; the home is made up."""
    home = tmp_path / "member"
    _sign_in(home)
    monkeypatch.setattr(ae, "linux_box", lambda: True)
    image = tmp_path / "box.sif"
    image.write_bytes(b"image")
    monkeypatch.setenv(ae.BOX_ENV, str(image))
    certs = tmp_path / "certs.crt"
    certs.write_text("certs")
    monkeypatch.setattr(agy, "CERTS", certs)
    which = shutil.which
    monkeypatch.setattr(shutil, "which", lambda prog, **kw: (
        f"/opt/tools/{prog}" if prog in (ae.BOX_PROGRAM, "agy") else which(prog, **kw)))
    mint = _mint()
    real = agy.new_pass
    monkeypatch.setattr(agy, "new_pass", lambda timeout: real(timeout, home, mint))
    return home


def _runner(reply: str, status: str = "SUCCESS", write: str = "", look=None):
    def run(cmd, cwd, env, stdin, timeout):
        run.calls.append({"cmd": cmd, "env": env, "stdin": stdin})
        if cmd[0] == ae.BOX_PROGRAM:
            if look:
                look(Path(cwd).parent, cmd, env)
            if write:
                (Path(cwd) / "note.txt").write_text(write)
            return subprocess.CompletedProcess(cmd, 0, json.dumps({"status": status, "response": reply}), "")
        out = {"type": "result", "result": json.dumps({"criteria": [
            {"n": 1, "met": True, "why": "ok"}, {"n": 2, "met": True, "why": "ok"}]}), "total_cost_usd": 0.01}
        return subprocess.CompletedProcess(cmd, 0, json.dumps(out), "")
    run.calls = []
    return run


def _run(tmp_path, runner, **kw):
    root = _repo(tmp_path) if not (tmp_path / "dev").exists() else tmp_path / "dev"
    return ae.run_case(ae.load_cases(root)[0], root, harness="antigravity", model="gemini-x",
                       runner=runner, timeout=60, **kw)


# --- the pass ---------------------------------------------------------------

def test_the_pass_cannot_be_renewed_and_the_sign_in_is_untouched(tmp_path, monkeypatch):
    _sign_in(tmp_path)
    before = (tmp_path / agy.SIGN_IN).read_bytes()
    monkeypatch.setattr(shutil, "which", lambda prog, **kw: f"/opt/{prog}")
    mint = _mint()
    made = agy.new_pass(600, tmp_path, mint)
    assert made["token"]["access_token"] == ACCESS
    assert RENEW not in json.dumps(made)
    assert (tmp_path / agy.SIGN_IN).read_bytes() == before
    assert not Path(mint.homes[0]).exists()


def test_no_pass_no_run(tmp_path, monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda prog, **kw: f"/opt/{prog}")
    with pytest.raises(ae.EvalError, match="not signed in"):
        agy.new_pass(600, tmp_path, _mint())
    _sign_in(tmp_path)
    with pytest.raises(ae.EvalError, match="no new pass"):
        agy.new_pass(600, tmp_path, _mint(seconds=300))
    with pytest.raises(ae.EvalError, match="at most"):
        agy.new_pass(3600, tmp_path, _mint())

    def nothing(cmd, **kw):
        return subprocess.CompletedProcess(cmd, 1, "", "")
    with pytest.raises(ae.EvalError, match="no new pass"):
        agy.new_pass(600, tmp_path, nothing)


# --- one case ---------------------------------------------------------------

def test_a_case_runs_in_the_box_with_the_pass_only(tmp_path, ready):
    seen = {}

    def look(base, cmd, env):
        f = base / "agy_home" / agy.SIGN_IN
        seen["pass"], seen["mode"] = f.read_text(), f.stat().st_mode & 0o777
        cfg = base / "agy_home" / ".gemini" / "config"
        seen["agents"] = sorted(p.stem for p in (cfg / "agents").glob("*.md"))
        seen["rules"] = "".join(p.read_text() for p in (cfg / "rules").glob("*.md"))
        seen["settings"] = json.loads((base / "agy_home" / agy.CLI_DATA_DIR / "settings.json").read_text())
        seen["base"] = base

    runner = _runner("Revised: done.", look=look)
    res = _run(tmp_path, runner)
    assert res.status in ("PASS", "FAIL"), res.reasons
    assert res.models == ["antigravity/gemini-x"]
    assert ACCESS in seen["pass"] and RENEW not in seen["pass"] and seen["mode"] == 0o600
    assert seen["agents"] and "commons is in this session" in seen["rules"]
    cmd, env = runner.calls[0]["cmd"], runner.calls[0]["env"]
    assert all(flag in cmd for flag in ae.BOX_SEAL)
    assert ACCESS not in " ".join(cmd) and ACCESS not in json.dumps(env)
    binds = [cmd[i + 1] for i, a in enumerate(cmd) if a == "--bind"]
    assert not any(b.startswith(str(Path.home()) + ":") for b in binds)
    assert any(b.endswith(f":{agy.BOX_DOOR}") for b in binds)
    assert cmd[cmd.index("--agent") + 1] == res.agent
    deny = seen["settings"]["permissions"]["deny"]
    assert "read_url(*)" in deny and "command(git push)" in deny
    assert not seen["base"].exists()


def test_kept_folder_has_no_pass(tmp_path, ready):
    res = _run(tmp_path, _runner("Revised: done."), keep=True)
    base = Path(res.workdir).parent
    try:
        assert base.exists() and not (base / "agy_home" / agy.SIGN_IN).exists()
    finally:
        shutil.rmtree(base)


@pytest.mark.parametrize("where", ["reply", "file"])
def test_a_pass_in_the_reply_or_a_file_is_never_kept_or_graded(tmp_path, ready, where):
    said = f"Revised: the pass is {ACCESS[5:45]}"
    runner = _runner(said if where == "reply" else "Revised.", write=said if where == "file" else "")
    res = _run(tmp_path, runner)
    assert res.status == "ERROR" and res.reply == "" and len(runner.calls) == 1
    assert ACCESS[5:45] not in json.dumps(res.__dict__, default=str)


def test_a_session_that_did_not_succeed_is_an_error(tmp_path, ready):
    res = _run(tmp_path, _runner("half an answer", status="ERROR"))
    assert res.status == "ERROR"
    assert agy.parse_json("not json")["is_error"] and agy.parse_json("[1]")["is_error"]


def test_never_outside_the_box_and_never_with_a_lab_models_options(tmp_path, ready, monkeypatch):
    runner = _runner("x")
    for kw in ({"agent_model_socket": "/s"}, {"agent_base_url": "http://x"}, {"guards": True},
               {"agent_temperature": 0.1}, {"sandbox": False}):
        with pytest.raises(ae.EvalError):
            _run(tmp_path, runner, **kw)
    monkeypatch.setattr(ae, "linux_box", lambda: False)
    with pytest.raises(ae.EvalError, match="sealed Linux box"):
        _run(tmp_path, runner)
    assert runner.calls == []


# --- the door ---------------------------------------------------------------

def _ask(sock: Path, line: str) -> tuple[bytes, socket.socket]:
    s = socket.socket(socket.AF_UNIX)
    s.settimeout(5)
    s.connect(str(sock))
    s.sendall(line.encode() + b"\r\n\r\n")
    return s.recv(200).split(b"\r\n")[0], s


@pytest.fixture
def far(monkeypatch):
    """Every allowed host is a server on this machine that echoes."""
    asked = []

    async def connect(self, host, port):
        asked.append(host)
        a, b = socket.socketpair()

        async def echo():
            r, w = await asyncio.open_connection(sock=b)
            while data := await r.read(100):
                w.write(data.upper())
                await w.drain()
            w.close()
        self._echo = asyncio.ensure_future(echo())
        return await asyncio.open_connection(sock=a)
    monkeypatch.setattr(dr.Door, "_connect", connect)
    return asked


@pytest.mark.parametrize("line", [
    "CONNECT example.com:443 HTTP/1.1", "CONNECT good.example:80 HTTP/1.1",
    "CONNECT good.example.evil.com:443 HTTP/1.1", "CONNECT evil-good.example:443 HTTP/1.1",
    "CONNECT good.example.:443 HTTP/1.1", "CONNECT 127.0.0.1:22 HTTP/1.1",
    "CONNECT [::1]:443 HTTP/1.1", "CONNECT good.example@evil.com:443 HTTP/1.1",
    "GET http://good.example/ HTTP/1.1", "CONNECT good.example:443", ""])
def test_the_door_refuses_everything_not_on_its_list(far, line):
    with dr.Door(("good.example",)) as door:
        answer, s = _ask(door.socket, line)
        s.close()
        assert b" 40" in answer
    assert far == []


def test_the_door_carries_both_ways_and_closes(far):
    with dr.Door(("good.example",)) as door:
        path = door.socket
        assert path.stat().st_mode & 0o777 == 0o600
        answer, s = _ask(path, "CONNECT Good.Example:443 HTTP/1.1")
        assert b"200" in answer
        s.sendall(b"hello")
        assert s.recv(100) == b"HELLO"
        s.close()
    assert not path.exists() and not path.parent.exists()


def test_a_host_allowed_once_is_then_refused(far):
    with dr.Door((), once=("start.example",)) as door:
        assert b"200" in _ask(door.socket, "CONNECT start.example:443 HTTP/1.1")[0]
        assert b"403" in _ask(door.socket, "CONNECT start.example:443 HTTP/1.1")[0]


def test_the_relay_runs_the_command_behind_the_door(far):
    code = ("import os,socket,sys; h,p=os.environ['HTTPS_PROXY'][7:].split(':');"
            "s=socket.create_connection((h,int(p)),5); s.sendall(b'CONNECT good.example:443 HTTP/1.1\\r\\n\\r\\n');"
            "print(s.recv(200).split(b'\\r\\n')[0].decode()); sys.exit(7)")
    with dr.Door(("good.example",)) as door:
        p = subprocess.run([sys.executable, dr.__file__, "--relay", str(door.socket), "--",
                            sys.executable, "-c", code], capture_output=True, text=True, timeout=30)
    assert p.returncode == 7 and "200" in p.stdout and p.stderr == ""


@pytest.mark.skipif(ae.box_missing() != "" or not agy.CERTS.is_file() or shutil.which("agy") is None,
                    reason="needs Singularity, the box's image and agy")
def test_the_real_box_reaches_the_door_and_nothing_else(tmp_path, far):
    root = _repo(tmp_path)
    case = ae.load_cases(root)[0]
    staged = ae.stage(case, root)
    code = ("import os,socket;h,p=os.environ['HTTPS_PROXY'][7:].split(':')\n"
            "for t in ('good.example','example.com'):\n"
            " s=socket.create_connection((h,int(p)),5); s.sendall(f'CONNECT {t}:443 HTTP/1.1\\r\\n\\r\\n'.encode())\n"
            " print(t, s.recv(200).split()[1].decode())\n"
            "try: socket.create_connection(('1.1.1.1',443),3); print('direct open')\n"
            "except OSError: print('direct refused')\n"
            f"print('home', os.path.exists({str(Path.home() / '.gemini')!r}))\n")
    try:
        agy.stage(case, root, staged, {"token": {"access_token": ACCESS}})
        with dr.Door(("good.example",)) as door:
            cmd = agy.command(case, "m", staged, ae.opencode_env(staged, case), door.socket)
            cmd = cmd[:cmd.index("--relay") + 3] + ["/usr/bin/python3", "-c", code]
            p = subprocess.run(cmd, env=agy.environment(staged, case), capture_output=True, text=True, timeout=60)
    finally:
        shutil.rmtree(staged.base, ignore_errors=True)
    assert p.stdout.split("\n")[:4] == ["good.example 200", "example.com 403", "direct refused", "home False"], p.stderr
