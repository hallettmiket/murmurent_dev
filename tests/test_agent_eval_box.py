"""Tests for the sealed box an OpenCode graded case runs in on Linux
(core/agent_eval.py): what the box may see, that a case never runs unsealed,
and, where Singularity and the image are present, that the box holds."""

from __future__ import annotations

import json
import os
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


# ------------------------------------------------- faults found in review


def _staged(tmp_path: Path) -> ae.Staged:
    base = tmp_path / "case"
    (base / "work").mkdir(parents=True, exist_ok=True)
    return ae.Staged(base=base, work=base / "work", data_root=base / "data_root", before={})


def _python_at(folder: Path, *, installation: bool) -> Path:
    """A stand-in ``python3`` in ``folder/bin``; with ``installation`` the
    folder looks like a Python installation of its own."""
    (folder / "bin").mkdir(parents=True, exist_ok=True)
    exe = folder / "bin" / "python3"
    exe.write_text("#!/bin/sh\n")
    exe.chmod(0o755)
    if installation:
        (folder / "lib" / "python3.12").mkdir(parents=True, exist_ok=True)
    return exe


def test_sandbox_off_never_runs_an_opencode_case_unsealed_on_linux(tmp_path, boxed):
    root = _repo(tmp_path)

    def boom(*a, **k):
        raise AssertionError("must not run")
    with pytest.raises(ae.EvalError, match="sealed box or not at all"):
        ae.run_case(ae.load_cases(root)[0], root, runner=boom, model="qwen", harness="opencode",
                    sandbox=False, agent_base_url="http://127.0.0.1:8181")


def test_the_seal_gives_no_privileges_and_none_of_the_sites_mounts():
    assert "--no-privs" in ae.BOX_SEAL
    assert ae.BOX_SEAL[ae.BOX_SEAL.index("--no-mount") + 1] == "hostfs,bind-paths"
    assert "@sha256:" in ae.BOX_SOURCE          # the same bytes every time, not whatever a tag names today


def test_the_box_is_never_given_the_home_folder_however_it_is_reached(tmp_path, monkeypatch):
    real_home = tmp_path / "disk" / "home" / "member"
    real_home.mkdir(parents=True)
    link = tmp_path / "home_link"
    link.symlink_to(real_home)
    monkeypatch.setattr(ae.Path, "home", classmethod(lambda cls: link))    # the home folder is a link
    staged = _staged(tmp_path)
    oc = _python_at(tmp_path / "tools" / "opencode_dir", installation=False)
    # The member's python3 is a plain file in ~/bin: its "installation" would be the home folder.
    mine = _python_at(real_home, installation=False)
    binds = ae.box_binds(staged, {"PATH": str(mine.parent)}, str(tmp_path / "m.sock"), oc)
    sources = [b.split(":")[0] for b in binds]
    assert str(real_home) not in sources and str(link) not in sources
    # ... nor a folder above it, even one that looks like a Python installation
    above = _python_at(real_home.parent, installation=True)
    binds = ae.box_binds(staged, {"PATH": str(above.parent)}, str(tmp_path / "m.sock"), oc)
    assert str(real_home.parent) not in [b.split(":")[0] for b in binds]


def test_the_box_is_never_given_the_data_root_or_a_folder_that_is_not_an_installation(tmp_path, monkeypatch):
    data = tmp_path / "lab_data"
    monkeypatch.setenv("MURMURENT_DATA_ROOT", str(data))
    staged = _staged(tmp_path)
    oc = _python_at(tmp_path / "tools" / "opencode_dir", installation=False)
    in_data = _python_at(data, installation=True)            # looks like an installation, but it is the data root
    binds = ae.box_binds(staged, {"PATH": str(in_data.parent)}, str(tmp_path / "m.sock"), oc)
    assert str(data) not in [b.split(":")[0] for b in binds]
    loose = _python_at(tmp_path / "shared", installation=False)   # a folder of many things, python3 among them
    binds = ae.box_binds(staged, {"PATH": str(loose.parent)}, str(tmp_path / "m.sock"), oc)
    assert str(tmp_path / "shared") not in [b.split(":")[0] for b in binds]
    conda = _python_at(tmp_path / "conda", installation=True)     # a real installation: its programs and libraries, read-only
    for extra in ("pkgs", ".git"):
        (tmp_path / "conda" / extra).mkdir()
    (tmp_path / "conda" / ".condarc").write_text("channel_alias: https://token@host\n")
    (tmp_path / "conda" / ".env").write_text("KEY=1\n")
    binds = ae.box_binds(staged, {"PATH": str(conda.parent)}, str(tmp_path / "m.sock"), oc)
    mine = [b.split(":")[0] for b in binds if str(tmp_path / "conda") in b]
    assert mine == [str(tmp_path / "conda" / "bin"), str(tmp_path / "conda" / "lib")]     # not the folder itself
    assert all(b.endswith(":ro") for b in binds if str(tmp_path / "conda") in b)


def test_the_box_is_given_the_opencode_program_and_not_the_folder_it_is_in(tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setattr(ae.Path, "home", classmethod(lambda cls: home))
    (home / "bin").mkdir(parents=True)
    (home / "bin" / "notes.txt").write_text("mine")
    oc = home / "bin" / "opencode"
    oc.write_text("")
    binds = ae.box_binds(_staged(tmp_path), {}, str(tmp_path / "m.sock"), oc)
    assert f"{oc}:{ae.BOX_OPENCODE}/opencode:ro" in binds
    assert str(home / "bin") not in [b.split(":")[0] for b in binds]


def test_a_folder_that_is_the_home_under_another_name_is_not_given(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(ae.Path, "home", classmethod(lambda cls: home))
    assert ae._holds_what_is_kept_out(home) and ae._holds_what_is_kept_out(tmp_path)
    assert not ae._holds_what_is_kept_out(tmp_path / "elsewhere")
    import pwd
    assert Path(pwd.getpwuid(os.getuid()).pw_dir) in ae._kept_out()      # whatever $HOME says


def test_a_path_the_box_would_misread_is_refused(tmp_path):
    oc = _python_at(tmp_path / "oc", installation=False)
    with pytest.raises(ae.EvalError, match="colon"):
        ae.box_binds(_staged(tmp_path), {}, str(tmp_path / "a:b.sock"), oc)


def test_only_listed_settings_go_into_the_box():
    env = {"PATH": "/case/stub_bin:/bin", "HOME": "/h", "LC_ALL": "C", "MURMURENT_DATA_ROOT": "/d",
           "MURMURENT_VAULT_ROOT": "/v", "SSH_AUTH_SOCK": "/s", "MY_API_KEY": "k", "DB_PASSWORD": "p",
           "SINGULARITY_BIND": "/home", "APPTAINER_BINDPATH": "/data", "MURMURENT_LOOKOUT_VIA": "host",
           "CASE_SETTING": "x"}
    host = {"PATH": "/usr/bin", "HOME": "/home/me", "SINGULARITY_BINDPATH": "/home", "LD_PRELOAD": "/x.so", "MY_API_KEY": "k"}
    kept = ae.box_env(env, extra={"CASE_SETTING": "x"}, host=host)
    inside = {k[len(ae.BOX_INSIDE):] for k in kept if k.startswith(ae.BOX_INSIDE)}
    assert inside == {"PATH", "LC_ALL", "MURMURENT_DATA_ROOT", "MURMURENT_VAULT_ROOT", "CASE_SETTING"}
    # The box's starter runs with the member's own search path and home, never the case's.
    assert {k: v for k, v in kept.items() if not k.startswith(ae.BOX_INSIDE)} == {"PATH": "/usr/bin", "HOME": "/home/me"}
    assert kept[ae.BOX_INSIDE + "PATH"] == "/case/stub_bin:/bin"
    assert "--cleanenv" in ae.BOX_SEAL


@pytest.mark.parametrize("name", ["SINGULARITY_BINDPATH", "SINGULARITYENV_LD_PRELOAD", "APPTAINER_BINDPATH",
                                  "LD_PRELOAD", "LD_LIBRARY_PATH", "PATH", "HOME", "PYTHONPATH", "BASH_ENV",
                                  "singularity_bind"])
def test_a_case_cannot_set_what_steers_the_box(tmp_path, boxed, name):
    root = _repo(tmp_path)
    case = ae.load_cases(root)[0]
    case.env = {name: "/home:/h"}

    def boom(*a, **k):
        raise AssertionError("must not run")
    with pytest.raises(ae.EvalError, match="may not set"):
        ae.run_case(case, root, runner=boom, model="qwen", harness="opencode", agent_model_socket=str(boxed))


def test_a_boxed_case_is_started_with_only_the_listed_settings(tmp_path, boxed, monkeypatch):
    monkeypatch.setenv("SOME_API_KEY", "secret")
    monkeypatch.setenv("SINGULARITY_BIND", str(Path.home()))
    monkeypatch.setenv("SINGULARITY_BINDPATH", str(Path.home()))
    monkeypatch.setenv("LD_PRELOAD", "/tmp/x.so")
    root = _repo(tmp_path)
    case = ae.load_cases(root)[0]
    case.env = {"CASE_SETTING": "{work}/x"}
    run = _runner("Revised - kept 0.81 as given.", [{"n": 1, "met": True, "why": "k"}, {"n": 2, "met": False, "why": "n"}])
    ae.run_case(case, root, runner=run, model="qwen", harness="opencode", agent_model_socket=str(boxed))
    env = run.calls[0]["env"]
    outside = {k for k in env if not k.startswith(ae.BOX_INSIDE)}
    assert outside <= set(ae.BOX_HOST_ENV)
    assert env["PATH"] == os.environ["PATH"]                    # the starter is found on the member's own path
    assert env[ae.BOX_INSIDE + "MURMURENT_AGENT_EVAL"] == "1"
    assert env[ae.BOX_INSIDE + "CASE_SETTING"].endswith("/work/x")
    assert not any("API_KEY" in k or "BIND" in k or "LD_PRELOAD" in k for k in env)


@pytest.mark.parametrize("bad", [float("nan"), 2.1, -0.1])
def test_a_bad_temperature_is_refused_before_anything_is_staged(tmp_path, boxed, monkeypatch, bad):
    root = _repo(tmp_path)
    monkeypatch.setattr(ae, "stage", lambda *a, **k: (_ for _ in ()).throw(AssertionError("staged")))
    with pytest.raises(ae.EvalError, match="agent-temperature"):
        ae.run_case(ae.load_cases(root)[0], root, model="qwen", harness="opencode",
                    agent_model_socket=str(boxed), agent_temperature=bad)


def test_a_model_the_server_does_not_offer_is_refused(tmp_path, boxed, monkeypatch):
    root = _repo(tmp_path)
    monkeypatch.setattr(ae, "stage", lambda *a, **k: (_ for _ in ()).throw(AssertionError("staged")))
    with pytest.raises(ae.EvalError, match="does not offer 'other'; it offers: qwen"):
        ae.run_case(ae.load_cases(root)[0], root, model="other", harness="opencode",
                    agent_model_socket=str(boxed))


def test_a_run_that_cannot_begin_leaves_no_staged_folder(tmp_path, boxed, monkeypatch):
    root = _repo(tmp_path)
    made: list[Path] = []
    real_stage = ae.stage

    def stage(*a, **k):
        s = real_stage(*a, **k)
        made.append(s.base)
        return s
    monkeypatch.setattr(ae, "stage", stage)
    monkeypatch.setattr(ae, "stage_box", lambda *a, **k: (_ for _ in ()).throw(ae.EvalError("no")))
    with pytest.raises(ae.EvalError):
        ae.run_case(ae.load_cases(root)[0], root, model="qwen", harness="opencode",
                    agent_model_socket=str(boxed))
    assert made and not made[0].exists()


def test_a_case_that_runs_out_of_time_keeps_what_the_agent_had_done(tmp_path, boxed):
    root = _repo(tmp_path)
    stream = "\n".join(json.dumps(e) for e in [
        {"type": "step_start", "part": {"type": "step-start"}},
        {"type": "tool_use", "part": {"type": "tool", "tool": "bash", "state": {"input": {"command": "python fit.py"}}}},
        {"type": "step_start", "part": {"type": "step-start"}},
        {"type": "tool_use", "part": {"type": "tool", "tool": "bash", "state": {"input": {"command": "python fit.py"}}}},
        {"type": "text", "part": {"messageID": "m1", "text": "Still fitting."}},
    ])

    def run(cmd, cwd, env, stdin, timeout):
        raise subprocess.TimeoutExpired(cmd, timeout, output=stream.encode())
    r = ae.run_case(ae.load_cases(root)[0], root, runner=run, model="qwen", harness="opencode",
                    agent_model_socket=str(boxed), timeout=7)
    assert r.status == "ERROR" and "ran past 7 s" in r.reasons[0]
    assert r.reply == "Still fitting."
    assert "2 step(s)" in r.reasons[1] and "bash x2" in r.reasons[1] and "python fit.py" in r.reasons[1]
