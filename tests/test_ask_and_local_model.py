"""
Purpose: Guard ``murmurent ask``, ``murmurent routes`` and ``murmurent
         local-model`` (issue #407): what is sent, where, and what is refused.
Author:  Mike Hallett (with Claude Code)
Date:    2026-12-26
Input:   Stand-in programs for OpenCode and llama-server, a temporary home.
Output:  pytest assertions
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from click.testing import CliRunner

from murmurent.cli import cli
from murmurent.core import ask as A
from murmurent.core import launcher as L
from murmurent.core import local_model as M
from murmurent.core import repo as R
from murmurent.core import route_policy as P
from murmurent.core.harness_opencode import SUBAGENT_DEPTH, OpenCodeProfile, with_depth
from murmurent.core.harness_policy import Installed

SERVER = '''#!{py}
import http.server, json, os, sys, time
a = sys.argv
port, alias = int(a[a.index("--port") + 1]), a[a.index("--alias") + 1]
if "--die" in a:
    print("cannot load the model"); sys.exit(3)
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *x): pass
    def do_GET(self):
        body = json.dumps({{"data": [{{"id": alias}}]}}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
time.sleep(0.3)
http.server.ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
'''

# Records how it was started, and answers as `opencode run --format json` does.
OPENCODE = '''#!{py}
import json, os, sys, time, pathlib
seen = {{"argv": sys.argv[1:], "stdin": "" if sys.stdin.isatty() else sys.stdin.read(), "cwd": os.getcwd(),
        "files": sorted(str(p.relative_to(".")) for p in pathlib.Path(".").rglob("*") if p.is_file()),
        "config": json.loads(os.environ.get("OPENCODE_CONFIG_CONTENT", "{{}}")),
        "env": sorted(os.environ)}}
pathlib.Path({seen!r}).write_text(json.dumps(seen))
mode = pathlib.Path({mode!r}).read_text() if pathlib.Path({mode!r}).exists() else ""
if mode == "hang": time.sleep(60)
if mode == "fail": sys.exit("no such agent")
print(json.dumps({{"type": "text", "part": {{"messageID": "m1", "text": "Found it: \\x1b[31mred\\x1b[0m answer."}}}}))
'''


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def here(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    home, bin_, work = tmp_path / "home", tmp_path / "bin", tmp_path / "work"
    for d in (home, bin_, work):
        d.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(Path, "home", lambda: home)
    monkeypatch.setattr(R, "MACHINE_SETTINGS_FILE", home / ".murmurent" / "machine.yaml")
    monkeypatch.setenv("MURMURENT_DATA_ROOT", str(tmp_path / "data"))
    monkeypatch.setenv("MURMURENT_LAB_MGMT_REPO", str(tmp_path / "lab"))
    (tmp_path / "lab" / "cert_projects").mkdir(parents=True)
    monkeypatch.delenv(A.INSIDE, raising=False)
    monkeypatch.setenv("PATH", f"{bin_}:{os.environ['PATH']}")
    seen, mode = tmp_path / "seen.json", tmp_path / "mode"
    for name, text in (("llama-server", SERVER), ("opencode", OPENCODE)):
        (bin_ / name).write_text(text.format(py=sys.executable, seen=str(seen), mode=str(mode)))
        (bin_ / name).chmod(0o755)
    monkeypatch.setattr(OpenCodeProfile, "installed", lambda self, home: Installed(True, "in place"))
    monkeypatch.chdir(work)
    (tmp_path / "Inkling-2-Mini-Q4_K_M.gguf").write_text("weights")
    return SimpleNamespace(tmp=tmp_path, home=home, work=work, port=_free_port(), mode=mode, bin=bin_,
                           seen=lambda: json.loads(seen.read_text()), seen_file=seen)


def _model(here: SimpleNamespace, **kw) -> M.LocalModel:
    return M.set_up(str(here.tmp / "Inkling-2-Mini-Q4_K_M.gguf"), port=here.port, **kw)


def _policy(**kw) -> P.RoutePolicy:
    route = {"kind": "laptop", "harness": "opencode", "model": "inkling-2-mini", "place": "this_computer",
             "data": ("standard", "restricted"), "agent": "oracle", **kw}
    return P.RoutePolicy(routes={route["kind"]: P.Route(**route)})


def _project(here: SimpleNamespace, name: str, tier: str, monkeypatch) -> Path:
    from murmurent.core import cert_projects as cp

    old = cp.get
    monkeypatch.setattr(cp, "get", lambda n, env=None: SimpleNamespace(name=n, sensitivity=tier) if n == name else old(n, env))
    repo = here.tmp / "repos" / name
    repo.mkdir(parents=True)
    (repo / ".murmurent.yaml").write_text(f"project: {name}\n")
    return repo


# --- the model on this computer ---------------------------------------------


@pytest.mark.parametrize("file,name", [
    ("Inkling-2-Mini-Q4_K_M.gguf", "inkling-2-mini"), ("My Model.F16.gguf", "my-model"), ("plain.gguf", "plain"),
    ("Qwen3.8-9B-UD-Q5_K_S.gguf", "qwen3.8-9b")])
def test_a_model_is_named_after_its_file(file: str, name: str) -> None:
    assert M.alias_for(file) == name


def test_setup_keeps_every_other_setting(here) -> None:
    f = here.home / ".murmurent" / "machine.yaml"
    f.parent.mkdir()
    f.write_text("machine_name: mac\nharnesses: [claude_code]\n")
    m = _model(here)
    assert M.load() == m and m.alias == "inkling-2-mini"
    assert "machine_name: mac" in f.read_text() and R.MACHINE_SETTINGS_FILE == f


def test_setup_leaves_a_broken_settings_file_alone(here) -> None:
    f = here.home / ".murmurent" / "machine.yaml"
    f.parent.mkdir()
    f.write_text("a: [1\n")
    with pytest.raises(M.LocalModelError, match="not changed"):
        _model(here)
    assert f.read_text() == "a: [1\n"


def test_the_server_starts_for_the_first_user_and_stops_after_the_last(here) -> None:
    m = _model(here)
    with M.in_use(m) as key:
        assert len(key) > 20 and M.serving(m) == ["inkling-2-mini"]
        with M.in_use(m) as again:
            assert again == key
        assert M.serving(m) == ["inkling-2-mini"]      # one user is left
        with pytest.raises(M.LocalModelError, match="session"):
            M.stop()
    assert M.serving(m) is None
    assert (here.home / ".murmurent/local_model/state.json").stat().st_mode & 0o077 == 0


def test_a_server_a_person_started_is_left_running(here) -> None:
    m = _model(here)
    p = subprocess.Popen(m.command())
    try:
        while M.serving(m) is None:
            time.sleep(0.05)
        with M.in_use(m) as key:
            assert key == "local"
        assert M.serving(m) == ["inkling-2-mini"] and p.poll() is None
    finally:
        p.kill()
        p.wait()


def test_a_port_with_another_model_or_program_is_not_used(here) -> None:
    m = _model(here)
    p = subprocess.Popen([m.program, "--port", str(m.port), "--alias", "other"])
    try:
        while M.serving(m) is None:
            time.sleep(0.05)
        with pytest.raises(M.LocalModelError, match="already serves another model"), M.in_use(m):
            pass
        assert p.poll() is None
    finally:
        p.kill()
        p.wait()


def test_a_server_that_dies_says_why(here) -> None:
    m = _model(here)
    bad = M.LocalModel(**{**m.__dict__, "args": ["--die"]})
    with pytest.raises(M.LocalModelError, match="cannot load the model"), M.in_use(bad):
        pass
    assert M.stop().startswith("murmurent has no model server")


def test_a_server_left_by_a_crash_is_taken_over_and_stopped(here) -> None:
    m = _model(here)
    code = ("import os,sys\nfrom pathlib import Path\nfrom murmurent.core import local_model as M\n"
            "c = M.in_use(M.load()); c.__enter__(); os._exit(9)")
    env = {**os.environ, "PYTHONPATH": str(Path(M.__file__).parents[2])}
    subprocess.run([sys.executable, "-c", code], env=env, check=False)
    assert M.serving(m) == ["inkling-2-mini"]
    with M.in_use(m):
        pass
    assert M.serving(m) is None


def test_open_uses_only_this_computer_and_stops_the_server(here) -> None:
    m = _model(here)
    assert M.open_session(say=lambda _t: None) == 0
    seen = here.seen()
    assert seen["cwd"] == str(here.home / M.SCRATCH) and seen["argv"] == ["--standalone"]
    c = seen["config"]
    assert c["model"] == "this_computer/inkling-2-mini" and list(c["providers"]) == ["this_computer"]
    assert c["policies"][0] == {"action": "provider.use", "resource": "*", "effect": "deny"}
    assert "OPENCODE_CONFIG_PROJECT_DISABLE" in seen["env"] and M.serving(m) is None


def test_open_refuses_without_the_guard_and_in_a_protected_project(here, monkeypatch) -> None:
    _model(here)
    repo = _project(here, "ward", "protected", monkeypatch)
    r = CliRunner().invoke(cli, ["local-model", "open", str(repo)])
    assert r.exit_code == 1 and "protected" in r.output
    monkeypatch.setattr(OpenCodeProfile, "installed", lambda self, home: Installed(False, "no governance plugin"))
    with pytest.raises(M.LocalModelError, match="no governance plugin"):
        M.open_session()
    assert not here.seen_file.exists()


# --- asking -----------------------------------------------------------------


def test_ask_sends_only_the_question_and_the_named_files(here) -> None:
    _model(here)
    (here.work / "a.csv").write_text("x,y\n1,2\n")
    (here.work / "not_named.txt").write_text("private")
    res = A.ask("laptop", "What is in a.csv?", files=["a.csv"], policy=_policy())
    seen = here.seen()
    assert seen["files"] == ["files/01_a.csv"] and seen["cwd"] != str(here.work)
    assert "What is in a.csv?" in seen["stdin"] and not any("a.csv" in a for a in seen["argv"])
    assert seen["argv"][-2:] == ["--agent", "oracle"] and "MURMURENT_ASK" in seen["env"]
    allowed = {p["action"] for p in seen["config"]["permissions"] if p["effect"] == "allow"}
    assert allowed == {"read", "glob", "grep"} and seen["config"]["permissions"][0]["action"] == "*"
    assert "\x1b" not in res.answer and "Found it" in res.answer_file.read_text()
    rec = json.loads((res.folder / "record.json").read_text())
    assert rec["status"] == "answered" and rec["ran_at"] == "this computer" and rec["sensitivity"] == "standard"
    assert res.folder.parent.stat().st_mode & 0o077 == 0 and not Path(seen["cwd"]).exists()
    assert "answered" in (res.folder.parent / "log.tsv").read_text()


def test_ask_refuses_work_more_sensitive_than_the_route_and_names_the_others(here, monkeypatch) -> None:
    _model(here)
    policy = _policy(data=("standard",))
    policy.routes["other"] = P.Route("other", "opencode", "m", "this_computer", ("standard", "restricted"))
    monkeypatch.chdir(_project(here, "secretish", "restricted", monkeypatch))
    with pytest.raises(A.AskError, match="this is restricted.*Routes that take restricted work: other"):
        A.ask("laptop", "q", policy=policy)
    assert not here.seen_file.exists()


def test_a_files_own_project_counts_from_anywhere(here, monkeypatch) -> None:
    repo = _project(here, "ward", "protected", monkeypatch)
    (repo / "t.txt").write_text("x")
    (here.work / "link.txt").symlink_to(repo / "t.txt")
    note = here.work / "n.md"
    note.write_text("---\ntitle: x\nsensitivity: clinical\n---\nx\n")
    data = here.tmp / "data" / "append_only" / "ward" / "r.csv"
    data.parent.mkdir(parents=True)
    data.write_text("1\n")
    for f in (repo / "t.txt", here.work / "link.txt", note, data):
        assert A.work_tier(here.work, [f.resolve()]).tier == "protected", f
    stray = here.tmp / "data" / "append_only" / "unknown" / "r.csv"
    stray.parent.mkdir()
    stray.write_text("1\n")
    with pytest.raises(A.AskError, match="no project"):
        A.work_tier(here.work, [stray])


def test_naming_a_project_never_lowers_the_tier(here, monkeypatch) -> None:
    repo = _project(here, "ward", "protected", monkeypatch)
    _project(here, "open", "standard", monkeypatch)
    assert A.work_tier(repo, [], "open").tier == "protected"
    with pytest.raises(A.AskError, match="no record"):
        A.work_tier(here.work, [], "nosuch")


def test_unreadable_records_are_refused_not_taken_as_standard(here, monkeypatch) -> None:
    from murmurent.core import cert_projects as cp

    repo = _project(here, "p", "standard", monkeypatch)
    monkeypatch.setattr(cp, "get", lambda *a, **k: (_ for _ in ()).throw(OSError("gone")))
    with pytest.raises(A.AskError, match="could not be read"):
        A.work_tier(repo, [])


@pytest.mark.parametrize("setup,why", [
    (lambda h: h.mode.write_text("fail"), "did not answer: no such agent"),
    (lambda h: h.mode.write_text("hang"), "no answer within"),
])
def test_a_failed_question_is_recorded_and_the_server_stopped(here, setup, why) -> None:
    m = _model(here)
    setup(here)
    with pytest.raises(A.AskError, match=why):
        A.ask("laptop", "q", policy=_policy(), timeout=2)
    [folder] = [d for d in (here.home / ".murmurent/asks").iterdir() if d.is_dir()]
    assert json.loads((folder / "record.json").read_text())["status"] == "failed"
    assert not (folder / "answer.md").exists() and M.serving(m) is None


def test_ask_refuses_a_key_a_folder_an_unknown_route_and_a_second_hop(here, monkeypatch) -> None:
    _model(here)
    (here.work / "k.txt").write_text("-----BEGIN " + "RSA PRIVATE KEY-----\n")
    for kw, why in (({"files": ["k.txt"]}, "password or key"), ({"files": ["."]}, "not a file")):
        with pytest.raises(A.AskError, match=why):
            A.ask("laptop", "q", policy=_policy(), **kw)
    with pytest.raises(A.AskError, match="no route called"):
        A.ask("nope", "q", policy=_policy())
    monkeypatch.setenv(A.INSIDE, "1")
    with pytest.raises(A.AskError, match="cannot ask another"):
        A.ask("laptop", "q", policy=_policy())
    assert not here.seen_file.exists()


def test_a_server_elsewhere_is_not_this_computer(here, monkeypatch) -> None:
    from murmurent.core import model_bridge as mb

    monkeypatch.setattr(mb, "machine_model", lambda: {"url": "http://model.example.org:8000/v1"})
    route = _policy().routes["laptop"]
    assert "not set up on this computer" in A.target_for(route).problem
    monkeypatch.setattr(mb, "load", lambda home=None: None)
    lab = P.Route("lab", "opencode", "m", "lab_server", ("standard",))
    assert "no lab model server" in A.target_for(lab).problem
    agy = P.Route("g", "antigravity", "m", "google_personal", ("standard",))
    assert "cannot start antigravity" in A.target_for(agy).problem


def test_claude_is_asked_with_reading_tools_only(here) -> None:
    route = P.Route("c", "claude_code", "claude-opus-5-6", "anthropic_cloud", ("standard",), "adversary")
    cmd = A._command(route, A.Target(program="claude"))
    assert cmd[cmd.index("--tools") + 1] == "Read,Grep,Glob" and "--strict-mcp-config" in cmd
    assert cmd[-2:] == ["--agent", "adversary"]


def test_routes_says_yes_or_no_with_the_reason(here, monkeypatch) -> None:
    policy = _policy()
    policy.routes["c"] = P.Route("c", "opencode", "x", "lab_server", ("standard",))
    monkeypatch.setattr(P, "load_routes", lambda *a, **k: policy)
    _model(here)
    r = CliRunner().invoke(cli, ["routes", "--json"])
    rows = {x["kind"]: x for x in json.loads(r.output)["routes"]}
    assert rows["laptop"]["usable"] is True and rows["c"]["usable"] is False and rows["c"]["reason"]
    text = CliRunner().invoke(cli, ["routes"]).output
    assert "This work is standard" in text and "laptop" in text


# --- the icon, and agents calling agents ------------------------------------


@pytest.mark.parametrize("plat", [L.MAC, L.LINUX])
def test_the_icon_opens_a_window_and_is_removed_whole(here, monkeypatch, plat) -> None:
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    monkeypatch.setattr(L, "murmurent_program", lambda: Path("/opt/a b/murmurent"))
    res = L.create_local_model(platform=plat)
    L.create_local_model(platform=plat)
    script = L._local_paths(plat)["script"]
    assert "PROGRAM='/opt/a b/murmurent'" in script.read_text() and "local-model open" in script.read_text()
    if plat == L.MAC:
        exe = (res.location / "Contents/MacOS/murmurent-launcher").read_text()
        assert "open -a Terminal" in exe and "local_model.command" in exe
        info = (res.location / "Contents/Info.plist").read_text()
        assert "org.murmurent.localmodel" in info and "Dashboard" not in info
    else:
        assert "Terminal=true" in res.location.read_text()
    assert L.remove_local_model(platform=plat).files and not script.exists() and not res.location.exists()


def test_an_agent_that_was_called_may_call_one_more(here) -> None:
    assert SUBAGENT_DEPTH == 2
    assert with_depth({})["experimental"]["subagent_depth"] == 2
    assert with_depth({"experimental": {"subagent_depth": 5}})["experimental"]["subagent_depth"] == 5
    assert with_depth({"experimental": "x"}) == {"experimental": "x"}
    _, text, _ = OpenCodeProfile().mcp_config({}, here.home)
    assert json.loads(text)["experimental"]["subagent_depth"] == 2
