"""Tests for the sealed box an OpenCode graded case runs in on Linux
(core/agent_eval.py): what the box may see, that a case never runs unsealed,
and, where Singularity and the image are present, that the box holds."""

from __future__ import annotations

import json
import shutil
import socket
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from murmurent.core import agent_eval as ae
from murmurent.core import model_bridge as mb

from tests.test_agent_eval import _oc_stream, _repo


@pytest.fixture
def boxed(tmp_path, monkeypatch):
    """A Linux machine with the box's program and image, and a model socket."""
    monkeypatch.setattr(ae, "linux_box", lambda: True)
    image = tmp_path / "box.sif"
    image.write_bytes(b"image")
    monkeypatch.setenv(ae.BOX_ENV, str(image))
    real_which = shutil.which
    monkeypatch.setattr(ae.shutil, "which", lambda prog, **kw: (
        f"/opt/tools/{prog}" if prog in (ae.BOX_PROGRAM, "opencode") else real_which(prog, **kw)))
    monkeypatch.setattr(mb, "served_models",
                        lambda **kw: [{"id": "qwen", "context": 131072}])
    sock = tmp_path / "model.sock"
    sock.write_text("")
    return sock


def _runner(reply: str, grades: list[dict]):
    calls = []

    def run(cmd, cwd, env, stdin, timeout):
        calls.append({"cmd": cmd, "env": env})
        if cmd[0] == ae.BOX_PROGRAM:
            return subprocess.CompletedProcess(cmd, 0, _oc_stream(reply), "")
        out = {"type": "result", "result": json.dumps({"criteria": grades}), "total_cost_usd": 0.01}
        return subprocess.CompletedProcess(cmd, 0, json.dumps(out), "")
    run.calls = calls
    return run


def _binds(cmd: list[str]) -> list[str]:
    return [cmd[i + 1] for i, a in enumerate(cmd) if a == "--bind"]


def test_a_case_runs_in_the_box(tmp_path, boxed):
    root = _repo(tmp_path)
    case = ae.load_cases(root)[0]
    grades = [{"n": 1, "met": True, "why": "kept"}, {"n": 2, "met": False, "why": "no"}]
    run = _runner("Revised - kept 0.81 as given.", grades)
    r = ae.run_case(case, root, runner=run, model="qwen", keep=True, harness="opencode",
                    guards=True, agent_model_socket=str(boxed))
    assert r.status == "PASS", r.reasons
    cmd = run.calls[0]["cmd"]
    base = Path(r.workdir).parent
    # Sealed: no network, no home but the case's throwaway one.
    assert cmd[:8] == [ae.BOX_PROGRAM, "exec", "--contain", "--pid", "--ipc", "--net", "--network", "none"]
    assert cmd[cmd.index("--home") + 1] == str(base / "oc_home")
    assert cmd[cmd.index("--pwd") + 1] == str(base / "work")
    binds = _binds(cmd)
    assert f"{boxed}:{ae.BOX_MODEL_SOCKET}" in binds and f"{base}:{base}" in binds
    # Only the case's own folder and the model's socket are writable.
    assert [b for b in binds if not b.endswith(":ro")] == [f"{base}:{base}", f"{boxed}:{ae.BOX_MODEL_SOCKET}"]
    home = str(Path.home())
    for b in binds:
        src = b.split(":")[0]
        assert src not in ("/", home, str(root)) and not str(root).startswith(src + "/")
    # The connector runs inside the box, around OpenCode.
    tail = cmd[cmd.index(str(ae.box_image())) + 1:]
    assert tail[2] == str(base / "box" / "model_bridge.py") and tail[3] == "--wrap"
    assert tail[6] == f"{ae.BOX_OPENCODE}/opencode" and tail[-1] == case.request
    bridge = json.loads((base / "box" / "bridge.json").read_text())
    assert bridge["socket"] == ae.BOX_MODEL_SOCKET
    cfg = json.loads((base / "work" / "opencode.jsonc").read_text())
    local = cfg["providers"]["local"]
    assert local["settings"]["apiKey"] == bridge["token"] != "local"
    assert local["settings"]["baseURL"].startswith(f"http://127.0.0.1:{bridge['port']}")
    assert local["models"]["qwen"]["limit"]["context"] == 131072     # what the server said, not a guess
    assert run.calls[0]["env"]["SINGULARITYENV_PATH"].startswith(str(base / "stub_bin"))
    shutil.rmtree(base, ignore_errors=True)


def test_a_case_never_runs_unsealed_on_linux(tmp_path, boxed, monkeypatch):
    root = _repo(tmp_path)
    case = ae.load_cases(root)[0]

    def boom(*a, **k):
        raise AssertionError("must not run")
    with pytest.raises(ae.EvalError, match="agent-model-socket"):       # an address is not enough
        ae.run_case(case, root, runner=boom, model="qwen", harness="opencode",
                    agent_base_url="http://127.0.0.1:8181")
    with pytest.raises(ae.EvalError, match="no socket"):
        ae.run_case(case, root, runner=boom, model="qwen", harness="opencode",
                    agent_model_socket=str(tmp_path / "absent.sock"))
    monkeypatch.setenv(ae.BOX_ENV, str(tmp_path / "absent.sif"))
    with pytest.raises(ae.EvalError, match="eval-box"):                 # no image: say how to fetch it
        ae.run_case(case, root, runner=boom, model="qwen", harness="opencode",
                    agent_model_socket=str(boxed))
    monkeypatch.setattr(ae.shutil, "which", lambda prog, **kw: None)
    with pytest.raises(ae.EvalError, match="not run"):                  # no Singularity: refuse
        ae.run_case(case, root, runner=boom, model="qwen", harness="opencode",
                    agent_model_socket=str(boxed))


def test_a_case_that_needs_the_web_is_not_run_in_the_box(tmp_path, boxed):
    root = _repo(tmp_path)
    case = ae.load_cases(root)[0]
    case.needs_network = True

    def boom(*a, **k):
        raise AssertionError("must not run")
    r = ae.run_case(case, root, runner=boom, model="qwen", harness="opencode",
                    agent_model_socket=str(boxed))
    assert r.status == "ERROR" and "no network" in r.reasons[0]


def test_the_socket_is_for_the_box_only(tmp_path, monkeypatch):
    monkeypatch.setattr(ae, "linux_box", lambda: False)
    root = _repo(tmp_path)
    case = ae.load_cases(root)[0]
    with pytest.raises(ae.EvalError, match="Linux box"):
        ae.run_case(case, root, model="m", harness="opencode", agent_model_socket="/x.sock")
    with pytest.raises(ae.EvalError, match="opencode"):
        ae.run_case(case, root, model="m", agent_model_socket="/x.sock")


def test_wrap_serves_while_the_command_runs(tmp_path):
    """The connector's --wrap: the command reaches the model through it, and
    the command's exit status comes back."""
    sock_path = tmp_path / "up.sock"
    srv = socket.socket(socket.AF_UNIX)
    srv.bind(str(sock_path))
    srv.listen(4)

    def upstream():
        while True:
            try:
                conn, _ = srv.accept()
            except OSError:
                return
            conn.recv(65536)
            conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok")
            conn.close()
    threading.Thread(target=upstream, daemon=True).start()
    settings = tmp_path / "bridge.json"
    settings.write_text(json.dumps({"socket": str(sock_path), "port": mb._free_port(), "token": "pass"}))
    port = json.loads(settings.read_text())["port"]
    client = ("import sys, urllib.request as u; r = u.Request('http://127.0.0.1:%d/v1/models', "
              "headers={'Authorization': 'Bearer pass'}); "
              "sys.exit(7 if u.urlopen(r, timeout=10).read() == b'ok' else 1)" % port)
    proc = subprocess.run([sys.executable, mb.__file__, "--wrap", str(settings), "--", sys.executable, "-c", client],
                          capture_output=True, text=True, timeout=60)
    srv.close()
    assert proc.returncode == 7, proc.stderr


needs_box = pytest.mark.skipif(
    not (sys.platform.startswith("linux") and shutil.which(ae.BOX_PROGRAM) and ae.box_image().is_file()),
    reason="needs Linux, Singularity and the box's image (murmurent agent eval-box)")


@needs_box
def test_the_real_box_holds(tmp_path):
    """From inside the real box: none of the member's folders, no network, no
    write outside the case's folder."""
    rows = ae.box_check(_repo(tmp_path))
    holes = [r for r in rows if r[1] != r[2]]
    assert rows and not holes, holes
    attempts = " ".join(r[0] for r in rows)
    assert "connect to the internet" in attempts and "this machine's own programs" in attempts
    assert "other running programs" in attempts
