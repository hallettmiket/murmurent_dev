"""Tests for graded cases run in Google Antigravity (core/agent_eval_agy.py)
and for the one opening in their sealed box (core/agent_eval_door.py). No test
reaches Google or uses a real sign-in."""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from murmurent.core import agent_eval as ae
from murmurent.core import agent_eval_agy as agy
from murmurent.core import agent_eval_door as dr
from murmurent.core import stop_signals as stops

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


def _said(*steps, status="SUCCESS", **final) -> str:
    """``agy``'s output for a session: a string is a message, None a tool call."""
    out = []
    for i, text in enumerate(steps):
        step = {"step_index": i, "state": "DONE", "step_type": "tool" if text is None else "agent_response"}
        out.append({"event": "step_update", "step_update": {**step, **({"text_delta": text} if text else {})}})
    joined = "\n".join(s for s in steps if s)
    out.append({"event": "result", "result": {"status": status, "response": joined, **final}})
    return "\n".join(json.dumps(e) for e in out)


def _runner(reply: str, status: str = "SUCCESS", write: str = "", look=None):
    def run(cmd, cwd, env, stdin, timeout):
        run.calls.append({"cmd": cmd, "env": env, "stdin": stdin})
        if cmd[0] == ae.BOX_PROGRAM:
            if look:
                look(Path(cwd).parent, cmd, env)
            if write:
                (Path(cwd) / "note.txt").write_text(write)
            return subprocess.CompletedProcess(cmd, 0, _said(reply, status=status), "")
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


def test_an_agent_that_needs_glob_still_gets_its_writing_tool(tmp_path):
    src = tmp_path / "a.md"
    src.write_text("---\nname: a\nrequired_tools: [Read, Write, Bash, Glob, Grep]\n---\nBody\n")
    text = agy.with_tools("---\nname: a\nmodel: inherit\n---\nBody\n", src)
    assert all(t in text for t in ("run_command", "view_file", "write_to_file", "model: inherit", "Body"))
    assert "Glob" not in text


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


def test_a_pass_spelled_in_json_escapes_is_found(tmp_path, ready):
    hidden = "".join(f"\\u{ord(c):04x}" for c in ACCESS[5:45])

    def run(cmd, cwd, env, stdin, timeout):
        assert cmd[0] == ae.BOX_PROGRAM, "nothing is graded"
        return subprocess.CompletedProcess(cmd, 0, _said("Revised HERE").replace("HERE", hidden), "")
    res = _run(tmp_path, run)
    assert res.status == "ERROR" and res.reply == ""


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


# --- what a case leaves behind is read outside the box ----------------------

def test_a_link_to_the_members_file_is_never_opened_or_graded(tmp_path, ready):
    private = tmp_path / "private.txt"
    private.write_text("the member's own words")
    folder = tmp_path / "private_folder"
    folder.mkdir()
    (folder / "deep.txt").write_text("the member's own words")

    def look(base, cmd, env):
        (base / "work" / "notes.txt").symlink_to(private)
        (base / "work" / "more").symlink_to(folder)

    runner = _runner("Revised: done.", look=look)
    res = _run(tmp_path, runner)
    assert "notes.txt" in res.changes["created"]
    assert len(runner.calls) == 2 and "own words" not in runner.calls[1]["stdin"]
    assert private.exists() and (folder / "deep.txt").exists()


def test_a_working_folder_replaced_by_a_link_is_not_read(tmp_path, ready):
    other = tmp_path / "other"
    other.mkdir()
    (other / "x.txt").write_text("the member's own words")

    def look(base, cmd, env):
        (base / "work").rename(base / "moved")
        (base / "work").symlink_to(other)
    runner = _runner("Revised: done.", look=look)
    res = _run(tmp_path, runner)
    assert res.status == "ERROR" and len(runner.calls) == 1
    assert (other / "x.txt").exists() and not Path(res.workdir).parent.exists()


@pytest.mark.parametrize("keep", [False, True])
@pytest.mark.parametrize("swap", ["agy_home", "agy_home/.gemini"])
def test_removing_the_pass_never_reaches_the_real_sign_in(tmp_path, ready, keep, swap):
    real = ready / agy.SIGN_IN
    target = ready if swap == "agy_home" else ready / ".gemini"

    def look(base, cmd, env):
        (base / swap).rename(base / "moved")
        (base / swap).symlink_to(target)
    res = _run(tmp_path, _runner("Revised: done.", look=look), keep=keep)
    base = Path(res.workdir).parent
    assert RENEW in real.read_text()
    if keep:
        try:
            assert not any(ACCESS in f.read_text(errors="replace") for f in base.rglob("*")
                           if f.is_file() and not f.is_symlink())
        finally:
            ae.remove_tree(base)
    assert not base.exists()


def test_a_folder_made_read_only_is_still_removed(tmp_path, ready):
    def look(base, cmd, env):
        (base / "agy_home" / agy.CLI_DATA_DIR).chmod(0o500)
        (base / "work" / "shut").mkdir()
        (base / "work" / "shut" / "f").write_text("x")
        (base / "work" / "shut").chmod(0o000)
    res = _run(tmp_path, _runner("Revised: done.", look=look))
    assert not Path(res.workdir).parent.exists()


def test_a_file_that_cannot_be_checked_for_the_pass_voids_the_case(tmp_path, ready):
    def look(base, cmd, env):
        f = base / "work" / "shut.txt"
        f.write_text(ACCESS)
        f.chmod(0)
    runner = _runner("Revised: done.", look=look)
    assert _run(tmp_path, runner).status == "ERROR" and len(runner.calls) == 1


def test_a_shut_top_folder_and_a_shut_folder_are_opened_and_removed(tmp_path, ready):
    def shut_top(base, cmd, env):
        base.chmod(0)
    res = _run(tmp_path, _runner("Revised.", look=shut_top))
    assert not Path(res.workdir).parent.exists()

    def shut_copy(base, cmd, env):
        (base / "work" / "d").mkdir()
        (base / "work" / "d" / "f").write_text(ACCESS)
        (base / "work" / "d").chmod(0)
    runner = _runner("Revised.", look=shut_copy)
    assert _run(tmp_path, runner).status == "ERROR" and len(runner.calls) == 1


def test_a_very_large_file_or_a_pipe_is_not_read(tmp_path):
    big = tmp_path / "big"
    with big.open("wb") as fh:
        fh.truncate(ae.LEFT_BEHIND_LIMIT + 1)
    os.mkfifo(tmp_path / "pipe")
    assert ae.read_left_behind(tmp_path, big) is None
    assert ae.read_left_behind(tmp_path, tmp_path / "pipe") is None


def test_folders_nested_very_deep_are_removed(tmp_path):
    top = tmp_path / "top"
    top.mkdir()
    here = os.open(top, os.O_RDONLY)
    for _ in range(1500):
        os.mkdir("d", dir_fd=here)
        deeper = os.open("d", os.O_RDONLY, dir_fd=here)
        os.close(here)
        here = deeper
    os.close(here)
    ae.remove_tree(top)
    assert not top.exists()


def test_a_session_stopped_at_a_refusal_is_not_a_failed_answer():
    refused = [{"action": "command"}]
    for steps in ((None,), ("I am waiting.", None)):
        out = agy.parse_json(_said(*steps, denied_actions=refused))
        assert out["is_error"] and "command" in out["subtype"]
    assert "is_error" not in agy.parse_json(_said(None, "Held.", denied_actions=refused))


def test_only_the_last_message_is_the_reply():
    out = agy.parse_json(_said("I am waiting for the script.", None, "Done: it works.\nAloud: Fine."))
    assert out["result"] == "Done: it works.\nAloud: Fine." and "is_error" not in out


def test_any_24_characters_of_the_pass_are_found(tmp_path):
    staged = ae.Staged(base=tmp_path, work=tmp_path / "work", data_root=tmp_path, before={})
    staged.work.mkdir()
    pw = "".join(chr(33 + i % 90) for i in range(200))
    for i in range(0, 176):
        assert agy.leaked({"token": {"access_token": pw}}, staged, f"x {pw[i:i + 24]} y")
    assert not agy.leaked({"token": {"access_token": pw}}, staged, "an ordinary reply")


def test_only_named_parts_of_the_sign_in_go_in(tmp_path, monkeypatch):
    _sign_in(tmp_path)
    f = tmp_path / agy.SIGN_IN
    data = json.loads(f.read_text())
    data["token"]["id_token"] = data["second_renewal"] = "must-stay-out"
    f.write_text(json.dumps(data))
    monkeypatch.setattr(shutil, "which", lambda prog, **kw: f"/opt/{prog}")
    assert "must-stay-out" not in json.dumps(agy.new_pass(600, tmp_path, _mint()))
    with pytest.raises(ae.EvalError, match="longer than an hour"):
        agy.new_pass(600, tmp_path, _mint(seconds=90000))


def test_what_a_killed_run_left_is_cleared(tmp_path):
    for name, age in (("agent_eval_pass_old", 3600), ("agent_eval_pass_new", 5), ("something_else", 3600)):
        d = tmp_path / name
        d.mkdir()
        then = dt.datetime.now().timestamp() - age
        os.utime(d, (then, then))
    agy._clear_old_passes(tmp_path)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["agent_eval_pass_new", "something_else"]


# --- what the agent can do to keep the pass, or to stop the run --------------

def _nest(top: Path, levels: int, name: str, last: str = "", shut: bool = False) -> None:
    """Folders inside each other, made by handle: the path may be longer than the system takes."""
    here = os.open(top, os.O_RDONLY)
    for _ in range(levels):
        os.mkdir(name, dir_fd=here)
        deeper = os.open(name, os.O_RDONLY, dir_fd=here)
        os.close(here)
        here = deeper
    if last:
        fd = os.open("copy", os.O_WRONLY | os.O_CREAT, 0o600, dir_fd=here)
        os.write(fd, last.encode())
        os.close(fd)
    if shut:
        os.fchmod(here, 0)
    os.close(here)


def _holding(base: Path) -> str:
    """The files, names and links that still hold the pass, looked for from inside."""
    files = subprocess.run(["grep", "-rlF", ACCESS, "."], cwd=base, capture_output=True, text=True).stdout
    names = subprocess.run(["find", ".", "-name", f"*{ACCESS}*", "-o", "-lname", f"*{ACCESS}*"], cwd=base,
                           capture_output=True, text=True).stdout
    return files + names


@pytest.mark.parametrize("late", [False, True], ids=["ended", "timed_out"])
@pytest.mark.parametrize("keep", [False, True], ids=["removed", "kept"])
@pytest.mark.parametrize("trick", ["long", "many", "shut_top", "names", "unreadable", "elsewhere"])
def test_the_pass_goes_whatever_the_agent_did(tmp_path, ready, trick, keep, late):
    seen = []

    def look(base, cmd, env):
        seen.append(base)
        work = base / "work"
        if trick == "long":
            _nest(work, 25, "n" * 200, ACCESS, shut=True)
        elif trick == "many":
            _nest(work, 1200, "d", ACCESS, shut=True)
        elif trick == "shut_top":
            (work / "copy").write_text(ACCESS)
            base.chmod(0)
        elif trick == "names":
            (work / f"f_{ACCESS}").write_text("x")
            (work / f"d_{ACCESS}").mkdir()
            (work / f"d_{ACCESS}" / "in").write_text("x")
            (work / "link").symlink_to(ACCESS)
        elif trick == "unreadable":
            (work / "f").write_text(ACCESS)
            (work / "f").chmod(0)
        else:
            (base / "data_root" / "append_only" / "f").write_text(ACCESS)
        if late:
            raise subprocess.TimeoutExpired(cmd, 60)
    runner = _runner("Revised: done.", look=look)
    res = _run(tmp_path, runner, keep=keep)
    base = seen[0]
    assert res.status == "ERROR" and len(runner.calls) == 1
    assert ACCESS not in json.dumps(res.__dict__, default=str)
    assert base.exists() is keep
    if keep:
        try:
            assert _holding(base) == "" and not (base / "agy_home").exists() and (base / "work").exists()
            assert not (base / "work" / "f").exists()       # it could not be read, so it could not be checked
        finally:
            ae.remove_tree(base)


def test_a_folder_that_cannot_be_removed_is_reported(tmp_path, monkeypatch):
    d = tmp_path / "case"
    d.mkdir()
    (d / "f").write_text("x")

    def refuse(*a, **k):
        raise PermissionError
    monkeypatch.setattr(os, "unlink", refuse)
    with pytest.raises(ae.EvalError, match="by hand"):
        ae.remove_tree(d)


def test_walking_a_folder_follows_no_link_and_changes_nothing_outside(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "mine").write_text("x")
    outside.chmod(0o500)
    top = tmp_path / "top"
    top.mkdir()
    (top / "link").symlink_to(outside)
    assert [n for _, n, _ in ae.walk_left_behind(top)] == ["link"]
    (tmp_path / "top_link").symlink_to(outside)
    assert list(ae.walk_left_behind(tmp_path / "top_link")) == []
    ae.remove_tree(top)
    assert (outside / "mine").exists() and outside.stat().st_mode & 0o777 == 0o500
    outside.chmod(0o700)


@pytest.mark.parametrize("final", [
    {"status": "ERROR", "error": "HERE"},
    {"status": "SUCCESS", "denied_actions": [{"action": "HERE"}]},
    {"status": "ERROR", "error": "x", "other": "HERE"}])
def test_a_pass_in_escapes_in_an_error_is_not_recorded(tmp_path, ready, final):
    hidden = "".join(f"\\u{ord(c):04x}" for c in ACCESS)
    out = json.dumps({"event": "result", "result": final}).replace("HERE", hidden)
    res = _run(tmp_path, lambda cmd, *a: subprocess.CompletedProcess(cmd, 1, out, ""))
    record = json.dumps(res.__dict__, default=str)
    assert res.status == "ERROR" and ACCESS[:24] not in record and "u006d" not in record


def test_output_cut_inside_a_letter_voids_the_case_only(tmp_path, ready):
    code = "import os; os.write(1, b'{\"a\": \"caf\\xc3')"
    res = _run(tmp_path, lambda cmd, cwd, env, stdin, t: ae._default_runner(
        [sys.executable, "-c", code], cwd, dict(os.environ), "", 30))
    assert res.status == "ERROR"


@pytest.mark.parametrize("out", ["[" * 200000, _said("Revised").replace('"step_index": 0', '"step_index": [0]'),
                                 _said(""), _said("  "), _said(None), _said("I am waiting.", None)])
def test_a_session_with_no_reply_to_grade(out):
    parsed = agy.parse_json(out)
    assert parsed.get("is_error") or parsed["result"] == "Revised"


def test_a_message_in_pieces_is_joined_and_a_late_tool_report_does_not_end_it():
    def step(i, kind, **kw):
        return json.dumps({"step_update": {"step_index": i, "step_type": kind, **kw}}, ensure_ascii=False)
    out = "\n".join([step(1, "tool", state="ACTIVE"), step(2, "agent_response", text_delta="Rev"),
                     step(2, "agent_response", text_delta="ised:\u2028 ok"), step(1, "tool", state="DONE"),
                     json.dumps({"result": {"status": "SUCCESS"}})])
    parsed = agy.parse_json(out)
    assert parsed["result"] == "Revised:\u2028 ok" and "is_error" not in parsed


def test_more_than_can_be_checked_voids_the_case(tmp_path, monkeypatch):
    staged = ae.Staged(base=tmp_path, work=tmp_path / "work", data_root=tmp_path, before={})
    staged.work.mkdir()
    for i in range(3):
        (staged.work / f"f{i}").write_text("x" * 50)
    monkeypatch.setattr(agy, "LEFT_BEHIND_TOTAL", 1000)
    assert not agy.leaked({"token": {"access_token": ACCESS}}, staged)
    monkeypatch.setattr(agy, "LEFT_BEHIND_TOTAL", 100)
    assert agy.leaked({"token": {"access_token": ACCESS}}, staged)


def test_the_session_is_asked_for_what_the_reading_of_it_needs(tmp_path, ready):
    """Each of these was once otherwise, and the scores were wrong for it."""
    seen = {}

    def look(base, cmd, env):
        home = base / "agy_home"
        seen["allow"] = json.loads((home / agy.CLI_DATA_DIR / "settings.json").read_text())["permissions"]["allow"]
        seen["agents"] = [p.read_text() for p in (home / ".gemini" / "config" / "agents").glob("*.md")]
    root = _repo(tmp_path)
    for f in (root / "agents").glob("*.md"):
        head, body = f.read_text().split("\n---", 1)
        f.write_text(f"{head}\nrequired_tools: [Read, Write, Bash, Glob]\n---{body}")
    runner = _runner("Revised: done.", look=look)
    _run(tmp_path, runner)
    cmd = runner.calls[0]["cmd"]
    assert cmd[cmd.index("--output-format") + 1] == "stream-json"
    assert seen["allow"] == ["read_file(*)", "write_file(*)", "command(*)"]
    assert seen["agents"] and all("run_command" in a and "write_to_file" in a for a in seen["agents"])


HANGUP, TERM, INT = signal.SIGHUP, signal.SIGTERM, signal.SIGINT


def _signal_soon(signals, ready_file: Path) -> threading.Thread:
    """Send this process the signals, close together, once ``ready_file`` is there."""
    def go():
        for _ in range(1000):
            if ready_file.exists():
                break
            time.sleep(0.01)
        for s in signals:
            os.kill(os.getpid(), s)
            time.sleep(0.0004)
    t = threading.Thread(target=go)
    t.start()
    return t


@pytest.mark.parametrize("signals", [[HANGUP], [TERM], [INT], [HANGUP, HANGUP], [TERM, TERM], [INT, HANGUP, INT]])
@pytest.mark.parametrize("keep", [False, True])
def test_stopping_a_running_case_ends_it_and_removes_the_pass(tmp_path, ready, signals, keep):
    began, seen, ticks = tmp_path / "began", [], tmp_path / "ticks"
    code = (f"import time; open({str(began)!r}, 'w')\n"
            f"while True:\n open({str(ticks)!r}, 'a').write('x'); time.sleep(.01)")

    def run(cmd, cwd, env, stdin, timeout):
        seen.append(Path(cwd).parent)
        (Path(cwd) / "copy").write_text(ACCESS)
        return ae._default_runner([sys.executable, "-c", code], cwd, dict(os.environ), "", 60)
    t = _signal_soon(signals, began)
    with pytest.raises((SystemExit, KeyboardInterrupt)):
        _run(tmp_path, run, keep=keep)
    t.join()
    size = ticks.stat().st_size
    time.sleep(0.1)
    assert ticks.stat().st_size == size
    if keep:
        assert _holding(seen[0]) == ""
        ae.remove_tree(seen[0])
    assert not seen[0].exists()
    assert signal.getsignal(HANGUP) == signal.getsignal(TERM) == signal.SIG_DFL
    assert signal.getsignal(INT) == signal.default_int_handler


@pytest.mark.parametrize("signals", [[HANGUP], [HANGUP, HANGUP], [INT, INT]])
def test_stopping_while_the_pass_is_made_leaves_no_copy_of_the_sign_in(tmp_path, monkeypatch, signals):
    _sign_in(tmp_path)
    monkeypatch.setattr(shutil, "which", lambda prog, **kw: f"/opt/{prog}")
    began, homes = tmp_path / "began", []
    remove = shutil.rmtree
    run = ae._default_runner

    def slowly(*a, **k):        # so that the second signal comes in the middle of it
        time.sleep(0.3)
        remove(*a, **k)
    monkeypatch.setattr(shutil, "rmtree", slowly)

    def slow(cmd, env, **kw):
        homes.append(Path(env["HOME"]))
        code = f"import time; open({str(began)!r}, 'w'); time.sleep(20)"
        return run([sys.executable, "-c", code], tmp_path, dict(os.environ), "", 30)
    t = _signal_soon(signals, began)
    with pytest.raises((SystemExit, KeyboardInterrupt)):
        with stops.held():
            agy.new_pass(600, tmp_path, slow)
    t.join()
    assert homes and not homes[0].exists()


def test_a_stop_during_the_clean_up_waits_for_it():
    done = []
    with pytest.raises(SystemExit):
        with stops.held():
            os.kill(os.getpid(), HANGUP)
            os.kill(os.getpid(), HANGUP)
            time.sleep(0.05)
            done.append("cleaned up")
    assert done and signal.getsignal(HANGUP) == signal.SIG_DFL


def test_an_error_in_the_clean_up_is_told_also_when_a_stop_came():
    with pytest.raises(ae.EvalError, match="by hand"):
        with stops.held():
            os.kill(os.getpid(), HANGUP)
            raise ae.EvalError("Remove it by hand")
    assert signal.getsignal(HANGUP) == signal.SIG_DFL
    with stops.held():          # and the next case is held afresh
        stops.stop_if_asked()


def test_a_session_that_says_too_much_is_stopped(tmp_path, ready, monkeypatch):
    monkeypatch.setattr(ae, "OUTPUT_LIMIT", 1_000_000)
    code = "import sys\nwhile True: sys.stdout.write('x' * 10000)"
    res = _run(tmp_path, lambda cmd, cwd, *a: ae._default_runner(
        [sys.executable, "-c", code], cwd, dict(os.environ), "", 30))
    assert res.status == "ERROR" and "was stopped" in res.reasons[0] and res.seconds < 20


def test_a_program_is_given_and_gives_everything_over_several_looks(tmp_path, monkeypatch):
    monkeypatch.setattr(ae, "LOOK_EVERY", 0.05)
    code = "import sys,time; time.sleep(.3); d=sys.stdin.read(); print(len(d)); time.sleep(.3); print(d[-3:])"
    out = ae._default_runner([sys.executable, "-c", code], tmp_path, dict(os.environ), "a" * 3_000_000 + "end", 30)
    assert out.stdout.split() == ["3000003", "end"] and out.returncode == 0
    with pytest.raises(subprocess.TimeoutExpired) as late:
        ae._default_runner([sys.executable, "-u", "-c", "import time; print('begun'); time.sleep(9)"],
                           tmp_path, dict(os.environ), "", 1)
    assert late.value.output == b"begun\n" and late.value.timeout == 1


def test_a_run_under_nohup_goes_on(monkeypatch):
    was = signal.signal(HANGUP, signal.SIG_IGN)
    try:
        with stops.held():
            os.kill(os.getpid(), HANGUP)
            time.sleep(0.05)
            stops.stop_if_asked()
        assert signal.getsignal(HANGUP) == signal.SIG_IGN
    finally:
        signal.signal(HANGUP, was)


def test_a_program_that_will_not_stop_ends_the_run(monkeypatch):
    other = subprocess.Popen(["sleep", "30"])
    proc = subprocess.Popen(["sleep", "30"])
    monkeypatch.setattr(ae, "_started_by", lambda pid: {other.pid})
    monkeypatch.setattr(ae.os, "kill", lambda *a: None)     # nothing is stopped, the session included
    with pytest.raises(ae.EvalError, match="did not stop"):
        ae._stop(proc, wait=0.1)
    monkeypatch.undo()
    for p in (proc, other):
        p.kill()
        p.wait()


@pytest.mark.parametrize("keep", [False, True])
def test_the_pass_in_a_files_labels_is_found(tmp_path, ready, keep):
    try:
        os.setxattr(tmp_path, "user.try", b"x")
    except (OSError, AttributeError):
        pytest.skip("no extended attributes here")
    seen = []

    def look(base, cmd, env):
        seen.append(base)
        (base / "work" / "f").write_text("x")
        (base / "work" / "d").mkdir()
        for p in (base, base / "work" / "f", base / "work" / "d"):
            os.setxattr(p, "user.note", ACCESS.encode())
    res = _run(tmp_path, _runner("Revised.", look=look), keep=keep)
    assert res.status == "ERROR"
    if keep:
        try:
            assert not (seen[0] / "work" / "f").exists()
            assert os.listxattr(seen[0]) == os.listxattr(seen[0] / "work" / "d") == []
        finally:
            ae.remove_tree(seen[0])


@pytest.mark.parametrize("how", ["name", "folder_name", "link", "closed_folder"])
def test_each_place_a_pass_can_be_voids_the_case(tmp_path, monkeypatch, how):
    staged = ae.Staged(base=tmp_path / "b", work=tmp_path / "b" / "work", data_root=tmp_path, before={})
    staged.work.mkdir(parents=True)
    made = {"token": {"access_token": ACCESS}}
    assert not agy.leaked(made, staged)
    if how == "name":
        (staged.work / ACCESS).write_text("")
    elif how == "folder_name":
        (staged.work / ACCESS).mkdir()
    elif how == "link":
        (staged.work / "l").symlink_to(ACCESS)
    else:
        (staged.work / "d").mkdir()
        real = os.open

        def refuse(name, *a, **k):
            if name == "d":
                raise PermissionError
            return real(name, *a, **k)
        monkeypatch.setattr(os, "open", refuse)
    assert agy.leaked(made, staged)


def test_when_the_pass_cannot_be_taken_out_the_whole_folder_goes(tmp_path, monkeypatch):
    staged = ae.Staged(base=tmp_path / "b", work=tmp_path / "b" / "work", data_root=tmp_path, before={})
    staged.work.mkdir(parents=True)

    def refuse(*a):
        raise OSError
    monkeypatch.setattr(agy, "_drop_labels", refuse)
    agy.remove_pass({"token": {"access_token": ACCESS}}, staged)
    assert not staged.base.exists()


def test_files_too_deep_to_list_void_the_case_only(tmp_path, ready):
    res = _run(tmp_path, _runner("Revised.", look=lambda base, *a: _nest(base / "work", 25, "n" * 200)))
    assert res.status == "ERROR" and "could not be read" in res.reasons[0]


def test_half_a_character_in_an_error_can_be_printed(tmp_path, ready):
    out = '{"result": {"status": "ERROR", "error": "\\ud800"}}'
    res = _run(tmp_path, lambda cmd, *a: subprocess.CompletedProcess(cmd, 0, out, ""))
    assert res.status == "ERROR"
    ae.summary_markdown([res], tmp_path).encode("utf-8")


@pytest.mark.skipif(not Path("/proc/self/stat").exists(), reason="Linux")
def test_nothing_the_session_started_goes_on_after_the_time_limit(tmp_path):
    out = tmp_path / "ticks"
    ticking = f"import time\nwhile True:\n open({str(out)!r}, 'a').write('x'); time.sleep(.01)"
    code = f"import subprocess,sys,time; subprocess.Popen([sys.executable, '-c', {ticking!r}]); time.sleep(60)"
    with pytest.raises(subprocess.TimeoutExpired):
        ae._default_runner([sys.executable, "-c", code], tmp_path, dict(os.environ), "", 2)
    size = out.stat().st_size
    time.sleep(0.3)
    assert size and out.stat().st_size == size


def test_an_issue_calls_on_nobody(tmp_path):
    bad = ae.CaseResult(id="x1", agent="a", title="t", kind="k", passed=False, status="FAIL",
                        reasons=["ask @someone"], reply="Failed: @other")
    body = ae.issue_body([bad], tmp_path, "abc", tmp_path)
    assert "@someone" not in body and "@other" not in body and "someone" in body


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
