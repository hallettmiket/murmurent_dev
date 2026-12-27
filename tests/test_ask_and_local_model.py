"""
Purpose: Guard ``murmurent ask``, ``murmurent routes`` and ``murmurent
         local-model`` (issue #407): what is sent, where, and what is refused.
Author:  Mike Hallett (with Claude Code)
Date:    2026-12-26
Input:   Stand-in programs for OpenCode and llama-server, a temporary home.
Output:  pytest assertions
"""

from __future__ import annotations

import contextlib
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
from murmurent.core import model_bridge as _mb
from murmurent.core import repo as R
from murmurent.core import route_policy as P
from murmurent.core import work_tier as W
from murmurent.core.harness_opencode import SUBAGENT_DEPTH, OpenCodeProfile, with_depth

SERVER = '''#!{py}
import http.server, json, os, sys, time
a = sys.argv
port, alias = int(a[a.index("--port") + 1]), a[a.index("--alias") + 1]
key = os.environ.get("LLAMA_API_KEY", "")
if "--die" in a:
    print("cannot load the model"); sys.exit(3)
if "--stop-soon" in a:
    import threading
    threading.Timer(3, lambda: os._exit(0)).start()
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *x): pass
    def do_GET(self):
        # As llama-server 1.1.1 does: with a key set, the list of models needs it too.
        if key and self.headers.get("Authorization") != "Bearer " + key:
            self.send_response(401); self.send_header("Content-Length", "0"); self.end_headers(); return
        body = json.dumps({{"data": [{{"id": alias}}]}}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
time.sleep(0.3)
http.server.ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
'''

# Records how it was started, and answers as `opencode run --format json` does.
OPENCODE = '''#!{py}
import json, os, sys, time, pathlib
seen = {{"argv": sys.argv[1:], "stdin": "" if sys.stdin.isatty() else sys.stdin.read(), "cwd": os.getcwd(),
        "files": sorted(str(p.relative_to(".")) for p in pathlib.Path(".").rglob("*") if p.is_file() and ".git" not in p.parts),
        "config": json.loads(pathlib.Path(os.environ["XDG_CONFIG_HOME"], "opencode", "opencode.json").read_text()),
        "settings": sorted(p.name for p in pathlib.Path(os.environ["XDG_CONFIG_HOME"], "opencode").iterdir()),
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
    monkeypatch.delenv("LLAMA_API_KEY", raising=False)
    monkeypatch.setenv("PATH", f"{bin_}:{os.environ['PATH']}")
    seen, mode = tmp_path / "seen.json", tmp_path / "mode"
    for name, text in (("llama-server", SERVER), ("opencode", OPENCODE)):
        (bin_ / name).write_text(text.format(py=sys.executable, seen=str(seen), mode=str(mode)))
        (bin_ / name).chmod(0o755)
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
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


def _project(here: SimpleNamespace, name: str, tier: str, *, repos: tuple[str, ...] = (), extra: str = "") -> Path:
    """A project's record in the lab's records, and its repository."""
    listed = "".join(f"  - {{name: {r}, role: code}}\n" for r in (repos or (name,)))
    (here.tmp / "lab" / "cert_projects" / f"{name}.md").write_text(
        f"---\nproject: {name}\nstatus: active\nsensitivity: {tier}\nrepos:\n{listed}{extra}---\n")
    repo = here.tmp / "repos" / name
    repo.mkdir(parents=True)
    (repo / ".murmurent.yaml").write_text(f"project: {name}\n")
    return repo


def _git(folder: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(folder), *args], check=True, capture_output=True)


def _tier(folder: Path, *files: Path, project: str | None = None) -> str:
    return W.work_tier(folder, [(f.resolve(), f.read_bytes()) for f in files], project).tier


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
        assert len(key) > 20 and M.serving_now(m) == ["inkling-2-mini"]
        with M.in_use(m) as again:
            assert again == key
        assert M.serving_now(m) == ["inkling-2-mini"]      # one user is left
        with pytest.raises(M.LocalModelError, match="session"):
            M.stop()
    assert not _mb.port_open(m.port)
    assert (here.home / ".murmurent/local_model/state.json").stat().st_mode & 0o077 == 0


def test_the_list_of_models_is_asked_for_with_the_servers_key(here, monkeypatch) -> None:
    """llama-server 1.1.1 refuses the list without the key; the check then
    waited five minutes for a model that was ready (2026-12-26)."""
    m = _model(here)
    with M.in_use(m, wait=20.0) as key:
        assert M.serving(m) is None and M.serving(m, "wrong") is None
        assert M.serving(m, key) == ["inkling-2-mini"]
        assert "inkling-2-mini: running" in CliRunner().invoke(cli, ["local-model", "status"]).output
    assert "inkling-2-mini: not running" in CliRunner().invoke(cli, ["local-model", "status"]).output


@pytest.mark.parametrize("text", ['{"server": {"pid": 1e999, "born": "y"}}', "[" * 200000, "[]", "{", '{"server": 3}'],
                         ids=["huge", "deep", "list", "cut", "number"])
def test_status_survives_a_damaged_record(here, text) -> None:
    m = _model(here)
    (M._folder() / "state.json").write_text(text)
    assert M.serving_now(m) is None
    r = CliRunner().invoke(cli, ["local-model", "status"])
    assert r.exit_code == 0 and "not running" in r.output


def _record(m: M.LocalModel, **kw) -> None:
    me = {"pid": os.getpid(), "born": M._born(os.getpid()), "key": "k", "alias": m.alias, "port": m.port, **kw}
    (M._folder() / "state.json").write_text(json.dumps({"server": me}))


def test_status_with_a_damaged_key_and_with_a_model_still_loading(here, monkeypatch) -> None:
    m = _model(here)
    monkeypatch.setattr(M, "is_mine", lambda port: True)
    for key in ("a\nb", "k"):
        _record(m, key=key)
        r = CliRunner().invoke(cli, ["local-model", "status"])
        assert r.exit_code == 0 and "starting, not ready yet" in r.output


def test_a_server_that_names_another_model_is_said_at_once(here) -> None:
    m = _model(here)
    text = Path(m.program).read_text().replace('"id": alias', '"id": "other"')
    Path(m.program).write_text(text)
    with pytest.raises(M.LocalModelError, match="calls its model other"), M.in_use(m, wait=20.0):
        pass
    assert not _mb.port_open(m.port)


def test_one_failed_look_at_the_port_does_not_stop_a_start(here, monkeypatch) -> None:
    m, looks, real = _model(here), [], M.is_mine
    monkeypatch.setattr(M, "is_mine", lambda port: (looks.append(1), len(looks) != 1 and real(port))[1])
    with M.in_use(m, wait=20.0):
        assert len(looks) > 1


def test_the_key_is_not_sent_to_another_accounts_program(here, monkeypatch) -> None:
    m = _model(here)
    keys: list[str] = []
    asked = M.serving
    monkeypatch.setattr(M, "serving", lambda model, key="": keys.append(key) or asked(model, key))
    monkeypatch.setattr(M, "is_mine", lambda port: False)
    with pytest.raises(M.LocalModelError, match="taken by a program of another account"), M.in_use(m, wait=20.0):
        pass
    assert not any(keys) and not _mb.port_open(m.port)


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
    assert M.serving_now(m) == ["inkling-2-mini"]
    with M.in_use(m):
        pass
    assert not _mb.port_open(m.port)


def test_open_uses_only_this_computer_and_stops_the_server(here) -> None:
    m = _model(here)
    assert M.open_session(say=lambda _t: None) == 0
    seen = here.seen()
    assert seen["cwd"] == str(here.home / M.SCRATCH) and seen["argv"] == ["--standalone"]
    c = seen["config"]
    assert c["model"] == "this_computer/inkling-2-mini" and list(c["providers"]) == ["this_computer"]
    assert c["policies"][0] == {"action": "provider.use", "resource": "*", "effect": "deny"}
    assert "OPENCODE_CONFIG_PROJECT_DISABLE" in seen["env"] and not _mb.port_open(m.port)


def test_open_refuses_a_protected_project_and_its_data(here) -> None:
    _model(here)
    repo = _project(here, "ward", "protected")
    data = here.tmp / "data" / "immutable" / "ward"
    data.mkdir(parents=True)
    for folder in (repo, data, data.parent):
        r = CliRunner().invoke(cli, ["local-model", "open", str(folder)])
        assert r.exit_code == 1 and "protected" in r.output, folder
    assert not here.seen_file.exists()


def test_the_window_uses_none_of_the_members_opencode_settings(here, monkeypatch) -> None:
    _model(here)
    mine = here.home / ".config" / "opencode"
    mine.mkdir(parents=True)
    (mine / "opencode.json").write_text('{"providers": {"this_computer": {"models": {"x": {}}}}}')
    (here.home / ".config" / "git").mkdir()
    for var in ("OPENCODE_CONFIG", "OPENCODE_CONFIG_DIR", "OPENCODE_CONFIG_CONTENT"):
        monkeypatch.setenv(var, "/elsewhere")
    M.open_session(say=lambda _t: None)
    seen = here.seen()
    assert seen["settings"] == ["AGENTS.md", "agents", "opencode.json", "plugins"]
    assert not {e for e in seen["env"] if e.startswith("OPENCODE_")} - {"OPENCODE_CONFIG_PROJECT_DISABLE"}
    assert json.loads((mine / "opencode.json").read_text())["providers"]["this_computer"]["models"] == {"x": {}}
    assert not list((here.home / ".murmurent/local_model").glob("session_*"))


def test_a_port_of_another_account_is_never_asked(here, monkeypatch) -> None:
    m = _model(here)
    p = subprocess.Popen(m.command())
    try:
        while M.serving(m) is None:
            time.sleep(0.05)
        assert M.is_mine(m.port) and not M.is_mine(_free_port())
        monkeypatch.setattr(M, "is_mine", lambda port: False)
        with pytest.raises(M.LocalModelError, match="another account"), M.in_use(m):
            pass
        monkeypatch.setattr(M, "load", lambda: None)
        from murmurent.core import model_bridge as mb
        monkeypatch.setattr(mb, "machine_model", lambda: {"url": m.url})
        assert "another account" in A.target_for(_policy().routes["laptop"]).problem
    finally:
        p.kill()
        p.wait()


def test_a_second_session_in_another_time_zone_sees_the_first(here, monkeypatch) -> None:
    born = M._born(os.getpid())
    monkeypatch.setenv("TZ", "Asia/Tokyo")
    assert born and M._born(os.getpid()) == born


def test_the_model_server_is_not_given_other_services_keys(here, monkeypatch) -> None:
    monkeypatch.setenv("GH_TOKEN", "x")
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "0")
    env = M._server_environment()
    assert "GH_TOKEN" not in env and env["CUDA_VISIBLE_DEVICES"] == "0" and "PATH" in env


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
    monkeypatch.chdir(_project(here, "secretish", "restricted"))
    with pytest.raises(A.AskError, match="this is restricted.*Routes that take restricted work: other"):
        A.ask("laptop", "q", policy=policy)
    assert not here.seen_file.exists()


def test_a_files_own_project_counts_from_anywhere(here) -> None:
    repo = _project(here, "ward", "protected")
    (repo / "t.txt").write_text("x")
    (here.work / "link.txt").symlink_to(repo / "t.txt")
    note = here.work / "n.md"
    note.write_text("---\ntitle: x\nsensitivity: clinical\n---\nx\n")
    data = here.tmp / "data" / "append_only" / "ward" / "r.csv"
    data.parent.mkdir(parents=True)
    data.write_text("1\n")
    for f in (repo / "t.txt", here.work / "link.txt", note, data):
        assert _tier(here.work, f) == "protected", f
    for folder in (data.parent, data.parents[1]):
        assert _tier(folder) == "protected"
    stray = here.tmp / "data" / "append_only" / "unknown" / "r.csv"
    stray.parent.mkdir()
    stray.write_text("1\n")
    with pytest.raises(W.TierUnknown, match="no project"):
        _tier(here.work, stray)


def test_naming_a_project_never_lowers_the_tier(here) -> None:
    repo = _project(here, "ward", "protected")
    _project(here, "open", "standard")
    assert _tier(repo, project="open") == "protected"
    with pytest.raises(W.TierUnknown, match="no record"):
        _tier(here.work, project="nosuch")


def test_the_most_sensitive_of_several_owners_decides(here) -> None:
    _project(here, "ward", "protected", repos=("shared",))
    _project(here, "open", "standard", repos=("shared",))
    shared = here.tmp / "repos" / "shared"
    shared.mkdir(parents=True)       # and it has no marker file
    _git(shared, "init", "-q")
    assert _tier(shared) == "protected"


def test_a_folder_a_protected_project_names_as_its_own_counts(here) -> None:
    _project(here, "ward", "protected", extra="data_folders: [immutable/plainp/cohort]\n")
    _project(here, "plainp", "standard")
    f = here.tmp / "data" / "immutable" / "plainp" / "cohort" / "a.csv"
    f.parent.mkdir(parents=True)
    f.write_text("1\n")
    assert _tier(here.work, f) == "protected"


def test_what_cannot_be_read_is_refused_and_never_standard(here) -> None:
    repo = _project(here, "p", "standard")
    assert _tier(repo) == "standard"
    marker = repo / ".murmurent.yaml"
    for text in ("a: [1\n", "sensitivity: protectd\n", "sensitivity: ''\n", "- x\n"):
        marker.write_text(text)
        with pytest.raises(W.TierUnknown):
            _tier(repo)
    marker.write_text("project: p\n")
    (here.tmp / "lab" / "cert_projects" / "other.md").write_text("---\nproject: [\n---\n")
    with pytest.raises(W.TierUnknown, match="could not be read"):
        _tier(repo)


@pytest.mark.parametrize("head", [
    b"---\ntitle: caf\xe9\nsensitivity: protected\n---\n", b"---\ntitle: a: b: [\nsensitivity: clinical\n---\n",
    b"\xef\xbb\xbf---\r\nsensitivity: 'Protected'  # note\r\n---\r\n", b"---\nsensitivity: protected\n",
    b"---\nsensitivity: standard\nsensitivity: protected\n---\n"])
def test_a_note_that_says_protected_is_believed_however_it_is_written(here, head) -> None:
    f = here.work / "n.txt"
    f.write_bytes(head)
    assert _tier(here.work, f) == "protected"
    f.write_bytes(b"---\nsensitivity: protectd\n---\n")
    with pytest.raises(W.TierUnknown):
        _tier(here.work, f)


def test_data_is_known_without_the_data_root_setting(here, monkeypatch) -> None:
    monkeypatch.delenv("MURMURENT_DATA_ROOT")
    monkeypatch.delenv("MURMURENT_LAB_VM_ROOT", raising=False)
    f = here.tmp / "data" / "immutable" / "x" / "a.csv"
    f.parent.mkdir(parents=True)
    f.write_text("1\n")
    with pytest.raises(W.TierUnknown, match="no project"):
        _tier(here.work, f)


def test_protected_work_is_refused_whatever_the_route_says(here, monkeypatch) -> None:
    _model(here)
    monkeypatch.chdir(_project(here, "ward", "protected"))
    with pytest.raises(A.AskError, match="does not take protected"):
        A.ask("laptop", "q", policy=_policy(data=("standard", "restricted", "protected")))
    assert not A.route_states("protected", _policy(data=("protected",)))[0].usable


def test_a_file_is_read_once_and_a_swap_is_refused(here, monkeypatch) -> None:
    _model(here)
    f = here.work / "a.txt"
    f.write_text("harmless")
    (here.work / "secret").write_text("the password file")
    real = A.target_for

    def swap(route):
        f.unlink()
        f.symlink_to(here.work / "secret")
        return real(route)

    monkeypatch.setattr(A, "target_for", swap)
    sent = {}
    run = A._run
    monkeypatch.setattr(A, "_run", lambda cmd, cwd, *a: sent.update(
        {p.name: p.read_text() for p in (cwd / "files").iterdir()}) or run(cmd, cwd, *a))
    A.ask("laptop", "q", files=["a.txt"], policy=_policy())
    assert sent == {"01_a.txt": "harmless"}
    os.mkfifo(here.work / "pipe")
    with pytest.raises(A.AskError, match="not a file"):
        A._read_files(["pipe"], here.work)


def test_only_what_is_needed_is_passed_on(here, monkeypatch) -> None:
    for k in ("GH_TOKEN", "AWS_SECRET_ACCESS_KEY", "ANTHROPIC_BASE_URL", "CLAUDE_CODE_USE_BEDROCK", "MURMURENT_SLACK_TOKEN"):
        monkeypatch.setenv(k, "x")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    c = P.Route("c", "claude_code", "claude-opus-5-6", "anthropic_cloud", ("standard",), "adversary")
    env = A._environment(c, A.Target(program="claude"), "", here.tmp)
    assert not {"GH_TOKEN", "AWS_SECRET_ACCESS_KEY", "ANTHROPIC_BASE_URL", "CLAUDE_CODE_USE_BEDROCK",
                "MURMURENT_SLACK_TOKEN"} & set(env)
    assert env["ANTHROPIC_API_KEY"] == "k"
    _model(here)
    A.ask("laptop", "q", policy=_policy())
    assert not {"ANTHROPIC_API_KEY", "GH_TOKEN"} & set(here.seen()["env"])


def test_being_told_to_stop_leaves_nothing_running(here) -> None:
    m = _model(here)
    here.mode.write_text("hang")
    (here.tmp / "models.yaml").write_text(
        "routes:\n  laptop: {harness: opencode, model: inkling-2-mini, place: this_computer, data: [standard]}\n")
    env = {**os.environ, "PYTHONPATH": str(Path(M.__file__).parents[2]),
           "MURMURENT_MODELS_FILE": str(here.tmp / "models.yaml")}
    p = subprocess.Popen([sys.executable, "-m", "murmurent.cli", "ask", "--route", "laptop", "q"], env=env,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    end = time.monotonic() + 30
    while not here.seen_file.exists() and time.monotonic() < end:
        time.sleep(0.1)
    assert here.seen_file.exists()
    p.terminate()
    p.communicate(timeout=30)
    assert not _mb.port_open(m.port)
    left = subprocess.run(["pgrep", "-f", str(here.bin / "opencode")], capture_output=True, text=True, check=False)
    assert left.stdout == ""
    assert not list((here.home / ".murmurent" / "asks").rglob(".working_*"))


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
    assert not (folder / "answer.md").exists() and not _mb.port_open(m.port)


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
    cmd = A._command(route, A.Target(program="claude"), here.tmp)
    assert cmd[cmd.index("--tools") + 1] == "Read,Grep,Glob" and "--strict-mcp-config" in cmd and "--restricted" in cmd
    assert "adversary" in json.loads(Path(cmd[cmd.index("--agents") + 1]).read_text())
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
    assert "No project was found here, so this work is taken as standard" in text and "laptop" in text


# --- what the inspector found (2026-12-26) -----------------------------------


def test_the_model_stops_when_the_window_is_already_gone(here) -> None:
    m = _model(here)

    def gone(_text: str) -> None:
        raise OSError(5, "Input/output error")

    with M.in_use(m):
        pass
    with pytest.raises(OSError), M.in_use(m, say=gone):      # said before it starts
        pass
    assert not _mb.port_open(m.port)
    A.ask("laptop", "q", policy=_policy(), say=gone)
    assert not _mb.port_open(m.port)


def test_an_answer_keeps_every_kind_of_space_and_no_control() -> None:
    assert M.plain("10\u00a0000, p\u2009=\u202f0.05\x1b[2J\u202e\r") == "10\u00a0000, p\u2009=\u202f0.05[2J"


def test_a_child_that_ignores_the_stop_signal_is_stopped_too(here) -> None:
    pid = here.tmp / "pid"
    child = f"import signal,time,os; signal.signal(15, signal.SIG_IGN); open({str(pid)!r},'w').write(str(os.getpid())); time.sleep(60)"
    code = f"import subprocess,sys,time; subprocess.Popen([sys.executable,'-c',{child!r}]); time.sleep(60)"
    with pytest.raises(A.AskError, match="no answer within"):
        A._run([sys.executable, "-c", code], here.work, dict(os.environ), "", 2)
    time.sleep(0.2)
    assert not M._born(int(pid.read_text()))


@pytest.mark.parametrize("how", ["utf-16", "utf-16-le", "utf-16-be"])
def test_a_two_byte_text_file_is_read_like_any_other(here, how) -> None:
    f = here.work / "n.md"
    f.write_bytes("---\ntitle: x\nsensitivity: protected\n---\nx\n".encode(how))
    assert _tier(here.work, f) == "protected"
    f.write_bytes(("-----BEGIN " + "RSA PRIVATE KEY-----\n").encode(how))
    with pytest.raises(A.AskError, match="password or key"):
        A._refuse_secrets("q", [(f, f.read_bytes())])


def test_odd_input_is_answered_plainly(here, monkeypatch) -> None:
    _model(here)
    monkeypatch.setattr(P, "load_routes", lambda *a, **k: _policy())
    run = CliRunner()
    r = run.invoke(cli, ["ask", "--route", "laptop"], input="caf\u00e9 ?".encode("latin-1"))
    assert r.exit_code == 1 and "UTF-8" in r.output
    r = run.invoke(cli, ["ask", "--route", "laptop", "caf\udce9"])
    assert r.exit_code == 1 and "UTF-8" in r.output
    long = here.work / ("n" * 250 + ".csv")
    long.write_text("1\n")
    A.ask("laptop", "q", files=[str(long)], policy=_policy())
    [name] = here.seen()["files"]
    assert name.endswith("n.csv") and len(name) < 215
    monkeypatch.setattr(A, "_run", lambda *a: (0, '{"type": "text", "part": ["x"]}\n', ""))
    with pytest.raises(A.AskError, match="could not be read|did not answer"):
        A.ask("laptop", "q", policy=_policy())


def test_the_icons_window_finds_opencode_where_setup_did(here, monkeypatch) -> None:
    _model(here)
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    assert M.open_session(say=lambda _t: None) == 0


# --- the security guard's second look (2026-12-26) ---------------------------


@pytest.mark.parametrize("remote", ["origin", "upstream"])
@pytest.mark.parametrize("address", ["git@github.com:lab/ward.git", "https://github.com/lab/ward", "/srv/git/ward.git"])
def test_a_renamed_copy_is_known_by_any_of_its_addresses(here, remote, address) -> None:
    _project(here, "ward", "protected")
    copy = here.tmp / "my_copy"
    copy.mkdir()
    _git(copy, "init", "-q")
    assert _tier(copy) == "standard"
    _git(copy, "remote", "add", remote, address)
    assert _tier(copy) == "protected"


def test_a_copy_git_cannot_read_is_refused(here, monkeypatch) -> None:
    copy = here.tmp / "c"
    copy.mkdir()
    _git(copy, "init", "-q")
    (copy / ".git" / "config").write_text("[core\n")
    with pytest.raises(W.TierUnknown, match="git could not read"):
        _tier(copy)
    monkeypatch.setenv("PATH", "/nonexistent")
    with pytest.raises(W.TierUnknown, match="git could not read"):
        _tier(copy)


@pytest.mark.parametrize("name", ["raw", "refined", "modifiable", "mothballed"])
def test_every_data_folder_counts_when_the_data_root_is_not_known(here, monkeypatch, name) -> None:
    monkeypatch.delenv("MURMURENT_DATA_ROOT")
    monkeypatch.delenv("MURMURENT_LAB_VM_ROOT", raising=False)
    d = here.tmp / "data" / name / "ward"
    d.mkdir(parents=True)
    with pytest.raises(W.TierUnknown, match="data folders"):
        _tier(d)


def test_a_repositorys_own_raw_folder_is_not_the_labs(here, monkeypatch) -> None:
    repo = _project(here, "p", "standard")
    (repo / "raw" / "immutable").mkdir(parents=True)
    assert _tier(repo / "raw" / "immutable") == "standard"
    monkeypatch.delenv("MURMURENT_DATA_ROOT")
    assert _tier(repo / "raw") == "standard"


@pytest.mark.parametrize("name", ["immutable", "append_only", "refined"])
def test_a_repository_inside_a_data_folder_does_not_hide_it(here, monkeypatch, name) -> None:
    _project(here, "ward", "protected")
    code = here.tmp / "data" / name / "ward" / "tool"
    code.mkdir(parents=True)
    _git(code, "init", "-q")
    assert _tier(code) == "protected"
    monkeypatch.delenv("MURMURENT_DATA_ROOT")
    monkeypatch.delenv("MURMURENT_LAB_VM_ROOT", raising=False)
    with pytest.raises(W.TierUnknown, match="data folders"):
        _tier(code)


def test_a_heading_on_one_line_counts(here) -> None:
    f = here.work / "n.md"
    f.write_text("---\n{title: t, sensitivity: protected}\n---\n")
    assert _tier(here.work, f) == "protected"


def test_the_working_folder_is_a_repository_of_its_own(here) -> None:
    _git(here.home, "init", "-q")
    desk = here.home / "a" / "desk"
    desk.parent.mkdir()
    A._make_desk(desk)
    top = subprocess.run(["git", "-C", str(desk), "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=True)
    assert Path(top.stdout.strip()) == desk.resolve()


def test_left_over_working_folders_are_cleared(here) -> None:
    _model(here)
    old, new = (here.home / ".murmurent" / "asks" / n / ".working_x" for n in ("a", "b"))
    for d in (old, new):
        d.mkdir(parents=True)
    os.utime(old, (1, 1))
    A.ask("laptop", "q", policy=_policy())
    assert not old.exists() and new.exists()


def test_the_window_closes_when_its_model_stops(here, monkeypatch) -> None:
    _model(here)
    here.mode.write_text("hang")
    monkeypatch.setattr(M, "WATCH", 0.2)
    start = M._start
    monkeypatch.setattr(M, "_start", lambda m: start(M.LocalModel(**{**m.__dict__, "args": ["--stop-soon"]})))
    began = time.monotonic()
    with pytest.raises(M.LocalModelError, match="the model stopped, so the window was closed"):
        M.open_session(say=lambda _t: None)
    assert time.monotonic() - began < 30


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


def test_inkling_has_its_own_picture_and_other_models_the_ink_drop(here, monkeypatch) -> None:
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    used: list[Path] = []
    monkeypatch.setattr(L, "_mac_icon", lambda png, resources: bool(used.append(png)) or True)
    L.create_local_model(platform=L.MAC)                       # nothing set up yet
    for name in ("inkling-2-mini", "qwen3.8-9b"):
        _model(here, alias=name)
        L.create_local_model(platform=L.MAC)
        entry = L.create_local_model(platform=L.LINUX)
        picture = L._local_paths(L.LINUX)["picture"]
        assert picture.read_bytes() == used[-1].read_bytes() and f"Icon={picture}" in entry.location.read_text()
    assert [p.name for p in used] == [L.LOCAL_ICON_NAME, L.MODEL_ICONS["inkling"], L.LOCAL_ICON_NAME]
    listed = (Path(L.__file__).parents[3] / "pyproject.toml").read_text()
    pictures = {L.icon_source(n) for n in (L.ICON_NAME, L.LOCAL_ICON_NAME, *L.MODEL_ICONS.values())}
    assert len({p.read_bytes() for p in pictures}) == 3
    assert all(listed.count(f"assets/{p.name}") == 3 for p in pictures)     # in the wheel (from, to) and the source package


def test_an_agent_that_was_called_may_call_one_more(here) -> None:
    assert SUBAGENT_DEPTH == 2
    assert with_depth({})["experimental"]["subagent_depth"] == 2
    assert with_depth({"experimental": {"subagent_depth": 5}})["experimental"]["subagent_depth"] == 5
    assert with_depth({"experimental": "x"}) == {"experimental": "x"}
    _, text, _ = OpenCodeProfile().mcp_config({}, here.home)
    assert json.loads(text)["experimental"]["subagent_depth"] == 2


@pytest.mark.parametrize("system, no_card, given, waits", [
    ("linux", "no NVIDIA graphics card was found", None, A.NO_CARD_TIMEOUT),
    ("linux", "", None, A.DEFAULT_TIMEOUT),
    ("darwin", "no NVIDIA graphics card was found", None, A.DEFAULT_TIMEOUT),
    ("linux", "no NVIDIA graphics card was found", 60, 60),
])
def test_a_pc_without_a_card_gets_more_time(here, monkeypatch, system, no_card, given, waits) -> None:
    from murmurent.core import model_install

    monkeypatch.setattr(model_install, "why_no_card", lambda: no_card)
    monkeypatch.setattr(A.sys, "platform", system)
    monkeypatch.setattr(A, "target_for", lambda _r: A.Target(where="this computer", 
                                                             local=M.LocalModel(file="m", alias="m")))
    monkeypatch.setattr(A._lm, "in_use", lambda *_a, **_k: contextlib.nullcontext("key"))
    seen: list[float] = []

    def run(_cmd, _cwd, _env, _question, timeout):
        seen.append(timeout)
        raise A.AskError("stop here")

    monkeypatch.setattr(A, "_run", run)
    monkeypatch.setattr(A, "_command", lambda *_a: [])
    monkeypatch.setattr(A, "_environment", lambda *_a: {})
    said: list[str] = []
    with pytest.raises(A.AskError, match="stop here"):
        A.ask("laptop", "q", policy=_policy(), timeout=given, say=said.append)
    assert seen == [waits]
    assert ("more than an hour" in " ".join(said)) == (system == "linux" and bool(no_card))
