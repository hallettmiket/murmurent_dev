"""Phase 2 of docs/harnesses_plan.md: the governance hooks hold in every
harness. The same recorded cases go through the Claude Code adapter and the
Antigravity adapter and get the same decisions; the adapter entry point
answers in Antigravity's shape; the audit, the agents log and the session
record carry the harness; hooks.json is rendered and merged; the ACL check
reads the filesystem. No harness is run."""

from __future__ import annotations

import io
import json
import shutil
import signal
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from click.testing import CliRunner

from murmurent.commands import harness_cmd, security_cmd
from murmurent.core import harness_antigravity as _ag
from murmurent.core import harness_policy as _hp
from murmurent.hooks import adapter as _adapter
from murmurent.hooks import audit as _audit

COMMONS = Path(__file__).resolve().parents[1]


@pytest.fixture
def home(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setenv("MURMURENT_COMMONS_ROOT", str(COMMONS))
    monkeypatch.setenv("MURMURENT_HARNESS_STATE", str(tmp_path / "state"))
    monkeypatch.setenv("MURMURENT_AGENT_LOG", str(tmp_path / "agents.log"))
    monkeypatch.setenv("MURMURENT_AUDIT_LOG_DIR", str(tmp_path / "audit"))
    monkeypatch.delenv("MURMURENT_NO_SESSION_LOG", raising=False)
    monkeypatch.setattr(_hp, "lab_harnesses_path", lambda env=None: None)
    monkeypatch.setattr(_hp, "_machine_file", lambda: tmp_path / ".murmurent" / "machine.yaml")
    return tmp_path


@pytest.fixture
def data_root(monkeypatch, tmp_path):
    root = tmp_path / "data"
    for rel in ("immutable/proj/raw_1.csv", "append_only/proj/1_qc/result_1.csv"):
        (root / rel).parent.mkdir(parents=True)
        (root / rel).write_text("x\n", encoding="utf-8")
    monkeypatch.setenv("MURMURENT_DATA_ROOT", str(root))
    return root


def _cases(name: str, root: Path) -> list[dict]:
    text = (COMMONS / "templates" / "hook_payloads" / f"{name}.json").read_text(encoding="utf-8")
    return json.loads(text.replace("<DATA_ROOT>", str(root)))["cases"]


# ---------------------------------------------------------------------------
# The adapters
# ---------------------------------------------------------------------------


def test_both_adapters_produce_the_same_event(data_root):
    cc = _hp.profiles()["claude_code"]
    ag = _hp.profiles()["antigravity"]
    a = cc.to_event({"tool_name": "Bash", "tool_input": {"command": "rm x"}, "session_id": "s", "cwd": "/w"})
    b = ag.to_event({"toolCall": {"name": "run_command", "args": {"CommandLine": "rm x"}},
                     "conversationId": "s", "cwd": "/w"})
    assert (a.tool, a.command, a.session, a.cwd) == (b.tool, b.command, b.session, b.cwd) == ("shell", "rm x", "s", "/w")
    assert a.as_claude_call() == b.as_claude_call() == {"tool_name": "Bash", "tool_input": {"command": "rm x"},
                                                           "cwd": "/w"}
    w = ag.to_event({"toolCall": {"name": "write_to_file", "args": {"TargetFile": "/a/b.csv", "CodeContent": "hi"}}})
    assert (w.tool, w.path, w.content, w.tool_name) == ("write", "/a/b.csv", "hi", "write_to_file")
    other = ag.to_event({"toolCall": {"name": "browser_click", "args": {"x": 1}}})
    assert other.tool == "other" and other.as_claude_call()["tool_name"] == "browser_click"


def test_the_names_antigravity_uses_since_december_reach_the_guards():
    ag = _hp.profiles()["antigravity"]
    w = ag.to_event({"toolCall": {"name": "write_file", "args": {"Path": "/a/b.csv", "Content": "hi"}}})
    e = ag.to_event({"toolCall": {"name": "edit_file", "args": {"Path": "/a/b.csv", "Target": "x", "Replacement": "y"}}})
    t = ag.to_event({"toolCall": {"name": "manage_task", "args": {"Action": "send_input", "TaskId": "1", "Input": "rm x"}}})
    assert (w.tool, w.path, w.content) == ("write", "/a/b.csv", "hi")
    assert (e.tool, e.path, e.content) == ("edit", "/a/b.csv", "y")
    assert (t.tool, t.command) == ("shell", "rm x")
    t = ag.to_event({"toolCall": {"name": "manage_task", "args": {"Input": {"text": ["rm x", 1]}}}})
    assert (t.tool, t.command) == ("shell", "rm x\n1")
    assert ag.to_event({"toolCall": {"name": "manage_task", "args": {"Action": "list"}}}).tool == "other"


def test_an_unexpected_path_key_does_not_blind_the_guard():
    ag = _hp.profiles()["antigravity"]
    ev = ag.to_event({"toolCall": {"name": "write_to_file", "args": {"Whatever": "/data/immutable/p/x.csv"}}})
    assert ev.path == "/data/immutable/p/x.csv"


@pytest.mark.parametrize("name", ["claude_code", "antigravity"])
def test_the_guards_answer_the_recorded_cases_alike(name, data_root):
    profile = _hp.profiles()[name]
    for case in _cases(name, data_root):
        decision, guard = _adapter.decide(profile.to_event(case["payload"]))
        assert decision["decision"] == case["expect"], (name, case["name"], decision, guard)
        if case["expect"] == "deny":
            assert guard in ("raw_guard", "protected_paths", "phi_check"), case["name"]


def test_from_decision_shapes():
    cc = _hp.profiles()["claude_code"]
    ag = _hp.profiles()["antigravity"]
    deny = {"decision": "deny", "reason": "no"}
    assert cc.from_decision(deny)["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert cc.from_decision({"decision": "allow"}) == {}
    assert ag.from_decision(deny) == {"decision": "deny", "reason": "no"}
    assert ag.from_decision({"decision": "allow"}) == {"decision": "allow"}   # explicit; Antigravity's own check decides


# ---------------------------------------------------------------------------
# The entry point and the records
# ---------------------------------------------------------------------------


def _run(argv: list[str], payload: dict) -> dict:
    out = io.StringIO()
    assert _adapter.main(argv, stdin=io.StringIO(json.dumps(payload)), stdout=out) == 0
    return json.loads(out.getvalue())


def test_entry_point_denies_in_antigravity_shape_and_audits_it(home, data_root):
    payload = {"hookEventName": "PreToolUse", "conversationId": "c1", "cwd": str(data_root),
               "modelName": "gemini-4-argon",
               "toolCall": {"name": "run_command", "args": {"CommandLine": f"rm {data_root}/immutable/proj/raw_1.csv"}}}
    answer = _run(["--harness", "antigravity", "--event", "PreToolUse"], payload)
    assert answer["decision"] == "deny" and "immutable" in answer["reason"]
    rows = [json.loads(l) for f in (home / "audit").glob("*.log") for l in f.read_text().splitlines()]
    assert rows and rows[-1]["harness"] == "antigravity" and rows[-1]["decision"] == "deny"
    assert rows[-1]["hook"] == "raw_guard" and rows[-1]["model"] == "gemini-4-argon"
    assert rows[-1]["place"] == "google_personal"


def test_entry_point_allows_an_allowed_call_and_audits_post(home, data_root):
    """Antigravity's command-line tool refused every call answered ``{}``
    (2026-11-16), so the answer is explicit. ``allow`` leaves the call to
    Antigravity's own permission check; ``ask`` would prompt for every call
    (issue #502)."""
    payload = {"hookEventName": "PreToolUse", "toolCall": {"name": "run_command", "args": {"CommandLine": "ls"}}}
    assert _run(["--harness", "antigravity", "--event", "PreToolUse"], payload) == {"decision": "allow"}
    assert _run(["--harness", "antigravity", "--event", "PostToolUse"], dict(payload, error="exit status 1")) == {}
    rows = [json.loads(l) for f in (home / "audit").glob("*.log") for l in f.read_text().splitlines()]
    assert rows[-1]["outcome"] == "error" and rows[-1]["tool"] == "Bash" and rows[-1]["harness"] == "antigravity"


def test_what_antigravity_sends_out_is_named_as_the_patient_data_check_knows_it():
    ag = _hp.profiles()["antigravity"]
    web = ag.to_event({"toolCall": {"name": "search_web", "args": {"query": "a name"}}}).as_claude_call()
    assert web == {"tool_name": "WebSearch", "tool_input": {"query": "a name"}}
    mcp = ag.to_event({"toolCall": {"name": "call_mcp_tool", "args": {
        "ServerName": "slack", "ToolName": "post", "Arguments": {"text": "hi"}}}}).as_claude_call()
    assert mcp == {"tool_name": "mcp__slack__post", "tool_input": {"Arguments": {"text": "hi"}}}


def test_every_path_a_call_names_is_judged():
    ag = _hp.profiles()["antigravity"]
    both = {"toolCall": {"name": "write_file", "args": {"TargetFile": "/tmp/ok", "Path": "/data/immutable/x", "Content": "1"}}}
    assert [e.path for e in ag.to_events(both)] == ["/tmp/ok", "/data/immutable/x"]
    assert len(ag.to_events({"toolCall": {"name": "run_command", "args": {"CommandLine": "ls"}}})) == 1


def test_an_adapter_that_fails_refuses_a_step_and_stops_nothing_else(home, monkeypatch):
    """As on Claude Code: a guard that cannot judge a step refuses it."""
    assert _run(["--harness", "nope", "--event", "PreToolUse"], {"x": 1}) == {}
    for sent in ("not json", "", "[]"):
        out = io.StringIO()
        assert _adapter.main(["--harness", "antigravity", "--event", "PreToolUse"], stdin=io.StringIO(sent), stdout=out) == 0
        assert json.loads(out.getvalue())["decision"] == "deny"
    monkeypatch.setattr(_adapter, "handle", lambda *a: (_ for _ in ()).throw(RuntimeError("boom")))
    assert _run(["--harness", "antigravity", "--event", "PreToolUse"], {"toolCall": {"name": "run_command"}})["decision"] == "deny"
    assert _run(["--harness", "antigravity", "--event", "PostToolUse"], {}) == {}


def test_antigravity_is_only_ever_answered_allow_or_deny(home, data_root):
    """Issue #502. ``ask`` raises a prompt for every call and ``auto_approve``
    skips one the person would have had; murmurent gives neither. The shell
    line that refuses a broken guard accepts exactly the same two answers."""
    ag = _hp.profiles()["antigravity"]
    for decision in ({"decision": "allow"}, {"decision": "ask", "reason": "r"}, {"decision": "modify"}, {}, {"decision": None}):
        assert ag.from_decision(decision) == {"decision": "allow"}
    assert ag.from_decision({"decision": "deny", "reason": "no"}) == {"decision": "deny", "reason": "no"}
    assert _ag.NEUTRAL_ANSWER == {"decision": "allow"}
    for case in _cases("antigravity", data_root):
        answer = _run(["--harness", "antigravity", "--event", "PreToolUse"], case["payload"])
        assert answer.get("decision") in ("allow", "deny"), case
    line = _ag.refuse_if_broken("cat")
    assert """'0{"decision": "allow"}'""" in line and "ask" not in line and "auto_approve" not in line


@pytest.mark.parametrize("answer", [
    '{"decision": "ask"}', '{"decision": "auto_approve"}', '{"decision": "force_ask"}', "{}",
    '{"decision": "deny_unless_prior_grant"}',
    '{"decision": "allow"} ', '{"decision": "allow"}x', ' {"decision": "allow"}', '{"decision":"allow"}',
    '{"decision": "allow"}{"decision": "allow"}',                    # two answers are not an answer
    '{"decision": "allow", "reason": "x"}',                          # one with more in it than the adapter writes
])
def test_the_shell_line_refuses_any_answer_but_the_two(answer):
    """An install made before issue #502 expects ``ask``; this one refuses it.
    Either way an answer the line was not written with is a refusal."""
    r = subprocess.run(["sh", "-c", _ag.refuse_if_broken("cat")], input=answer, capture_output=True, text=True, timeout=30)
    assert r.returncode == 0 and json.loads(r.stdout) == _ag.BROKEN_GUARD


def test_an_install_that_expects_the_earlier_answer_is_reported(home):
    """Found by the security guard: with a shell line written for ``ask``
    every step is refused, and the check of the install must say so."""
    ag = _hp.profiles()["antigravity"]
    ag.install(home, COMMONS)
    assert ag.installed(home).yes
    path = ag.install_paths(home).hooks
    now, before = """'0{"decision": "allow"}'""", """'0{"decision": "ask"}'"""
    text = path.read_text(encoding="utf-8")
    assert json.dumps(now)[1:-1] in text
    path.write_text(text.replace(json.dumps(now)[1:-1], json.dumps(before)[1:-1]), encoding="utf-8")
    state = ag.installed(home)
    assert not state.yes and "every step in Antigravity is refused" in state.detail
    assert "murmurent install --harness antigravity" in state.detail
    ag.install(home, COMMONS)
    assert ag.installed(home).yes


@pytest.mark.parametrize("payload", [{}, {"toolCall": {}}, {"toolCall": {"name": ""}}, {"toolCall": {"name": " \n"}},
                                     {"toolCall": {"args": {"Path": "/tmp/x"}}},
                                     {"tool_call": {"name": "write_file", "args": {"Path": "/tmp/x"}}}])
def test_a_call_that_names_no_tool_is_refused(home, payload):
    """Found by the security guard: if Antigravity renamed a field, every
    guard would see nothing, and with ``allow`` nothing would prompt either."""
    answer = _run(["--harness", "antigravity", "--event", "PreToolUse"], payload)
    assert answer == _adapter.NO_TOOL and "could not read which tool" in answer["reason"]
    assert _run(["--harness", "antigravity", "--event", "PostToolUse"], payload) == {}
    # The shell line around the adapter passes this refusal on as it is.
    said = json.dumps(answer)
    r = subprocess.run(["sh", "-c", _ag.refuse_if_broken("cat")], input=said, capture_output=True, text=True, timeout=30)
    assert json.loads(r.stdout) == answer


@pytest.mark.parametrize("name, args, decision", [
    ("search_web", {"query": "x"}, "deny"), ("read_url_content", {"Url": "https://example.org"}, "deny"),
    ("call_mcp_tool", {"ServerName": "records", "ToolName": "lookup", "Arguments": {"q": "x"}}, "deny"),
    ("read_file", {"Path": "/tmp/x"}, "allow"), ("list_dir", {"Path": "/tmp"}, "allow"),
])
def test_a_patient_data_check_that_crashes_refuses_what_sends_words_out(home, monkeypatch, name, args, decision):
    """Found by the security guard: on a web search the patient-data check is
    the only guard, and the prompt that ``ask`` raised is gone."""
    def broken(call):
        raise RuntimeError("boom")
    monkeypatch.setattr(_adapter, "guards", lambda: [("phi_check", broken)])
    answer = _run(["--harness", "antigravity", "--event", "PreToolUse"], {"toolCall": {"name": name, "args": args}})
    assert answer["decision"] == decision
    # A data guard that crashes on the same calls still lets them go on: they change no file.
    monkeypatch.setattr(_adapter, "guards", lambda: [("raw_guard", broken)])
    assert _run(["--harness", "antigravity", "--event", "PreToolUse"], {"toolCall": {"name": name, "args": args}})["decision"] == "allow"


@pytest.mark.parametrize("name, decision", [("write_file", "deny"), ("run_command", "deny"), ("read_file", "allow"), ("search_web", "allow")])
def test_a_guard_that_crashes_refuses_what_may_change_a_file(home, monkeypatch, name, decision):
    def broken(call):
        raise RuntimeError("boom")
    monkeypatch.setattr(_adapter, "guards", lambda: [("raw_guard", broken)])
    args = {"Path": "/tmp/x", "CommandLine": "ls"}
    assert _run(["--harness", "antigravity", "--event", "PreToolUse"], {"toolCall": {"name": name, "args": args}})["decision"] == decision


@pytest.mark.parametrize("shell", ["sh", "bash", "dash"])
@pytest.mark.parametrize("guard, answer", [
    ("cat", "allow"),                                               # it is given the call, and its answer is passed on
    ("sh -c 'exit 1'", "deny"), ("sleep 30", "deny"), ("echo hello", "deny"), ("/no/such/program", "deny"),
    ("true", "deny"), ("sh -c 'echo {\\\"decision\\\": \\\"allow\\\"}; exit 3'", "deny"),
    ("sh -c 'cat; cat'", "allow"), ("sh -c 'cat; echo; echo {}'", "deny"), ("sh -c 'cat; echo Traceback'", "deny"),
    ("sh -c 'sleep 9 & cat'", "allow"),                               # a program it leaves behind does not hold up the answer
    ("sh -c 'trap : TERM; sleep 9 & wait; sleep 9'", "deny"),
])
def test_a_guard_that_breaks_refuses_the_step(monkeypatch, shell, guard, answer):
    """Antigravity goes ahead with a step when its hook fails, so the command itself must refuse."""
    if not shutil.which(shell):
        pytest.skip(f"no {shell} here")
    monkeypatch.setattr(_ag, "GUARD_SECONDS", 1)
    r = subprocess.run([shell, "-c", _ag.refuse_if_broken(guard)], input='{"decision": "allow"}',
                       capture_output=True, text=True, timeout=5)
    assert r.returncode == 0 and json.loads(r.stdout)["decision"] == answer


@pytest.mark.parametrize("name", ["mcp__fs__write_file", "mcp__fs__delete", "mcp__x__run_command"])
def test_a_connector_tool_that_names_a_protected_file_is_refused(home, tmp_path, monkeypatch, name):
    monkeypatch.setenv("MURMURENT_DATA_ROOT", str(tmp_path))
    bad = tmp_path / "immutable" / "p" / "x.csv"
    call = {"toolCall": {"name": name, "args": {"Path": str(bad), "CommandLine": f"rm {bad}"}}}
    assert _run(["--harness", "antigravity", "--event", "PreToolUse"], call)["decision"] == "deny"


@pytest.mark.parametrize("start", ["trap '' USR1; ", "exec <&-; ", "PATH=/none; "])
def test_the_wrapper_refuses_however_it_is_started(monkeypatch, start):
    monkeypatch.setattr(_ag, "GUARD_SECONDS", 1)
    for shell in ("sh", "bash"):
        r = subprocess.run([shell, "-c", start + _ag.refuse_if_broken("/bin/sleep 9")], capture_output=True, text=True, timeout=5)
        assert r.returncode == 0 and json.loads(r.stdout)["decision"] == "deny"


@pytest.mark.parametrize("shell", ["sh", "bash", "dash"])
@pytest.mark.parametrize("start", ["", "exec <&-; "])
def test_the_wrapper_answers_once(shell, start):
    """A part of the wrapper stopped just as it starts printed a second refusal (bash, about 1 time in 60
    with no input and 1 in 300 with it), and two answers run together may not be read as a refusal."""
    if not shutil.which(shell):
        pytest.skip(f"no {shell} here")

    def answer(_: int) -> str:
        return subprocess.run([shell, "-c", start + _ag.refuse_if_broken("/no/such/guard")], input="{}",
                              capture_output=True, text=True, timeout=30).stdout
    with ThreadPoolExecutor(12) as pool:
        assert set(pool.map(answer, range(400))) == {json.dumps(_ag.BROKEN_GUARD)}


@pytest.mark.parametrize("name", ["TERM", "INT", "HUP"])
@pytest.mark.parametrize("shell", ["sh", "bash"])
def test_a_wrapper_that_is_stopped_still_refuses_once(shell, name):
    command = _ag.refuse_if_broken("sleep 0.2").replace("(exec env", "echo up >&2; (exec env", 1)   # its traps are set by then

    def answer(i: int) -> str:
        p = subprocess.Popen([shell, "-c", command], stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        p.stderr.readline()
        time.sleep(i * 0.0002)
        p.send_signal(getattr(signal, "SIG" + name))
        time.sleep(i * 0.0001)
        p.send_signal(signal.SIGTERM)                       # a second one changes nothing
        return p.communicate(timeout=30)[0]
    with ThreadPoolExecutor(8) as pool:
        assert set(pool.map(answer, range(60))) == {json.dumps(_ag.BROKEN_GUARD)}


@pytest.mark.parametrize("shell", ["sh", "bash"])
def test_a_folder_the_wrapper_did_not_make_is_never_removed(tmp_path, shell):
    mine = tmp_path / "mine"
    mine.mkdir()
    (mine / "x.csv").write_text("1")
    fake = tmp_path / "mktemp"
    fake.write_text(f"#!/bin/sh\necho {mine}\nexit 1\n")
    fake.chmod(0o755)
    r = subprocess.run([shell, "-c", f"PATH={tmp_path}:$PATH; " + _ag.refuse_if_broken("cat")], input='{"decision": "allow"}',
                       capture_output=True, text=True, timeout=30)
    assert json.loads(r.stdout) == _ag.BROKEN_GUARD and (mine / "x.csv").exists()


def test_the_refusal_is_printed_by_the_shell_itself():
    """There may be no process left to start: from the trap to the printing, nothing may need one."""
    command = _ag.refuse_if_broken("cat")
    leaving = command[command.index("; trap '") + 8:command.index("' EXIT")]
    assert leaving.startswith("printf ") and "$(" not in leaving


def test_an_install_with_the_first_wrapper_is_reported(home):
    ag = _hp.profiles()["antigravity"]
    ag.install(home, COMMONS)
    f = home / _ag.CONFIG_DIR / _ag.HOOKS_FILE
    f.write_text(f.read_text(encoding="utf-8").replace("mktemp -d", "mktemp"), encoding="utf-8")
    assert "earlier install" in ag.installed(home).detail


def test_a_refusal_keeps_its_reason_through_the_wrapper():
    said = json.dumps({"decision": "deny", "reason": "é \"x\" $HOME `id` 'y' {z} a\"}b"})
    r = subprocess.run(["sh", "-c", _ag.refuse_if_broken("cat")], input=said, capture_output=True, text=True, timeout=5)
    assert json.loads(r.stdout) == json.loads(said)


@pytest.mark.parametrize("tool", ["slack_send_message", "create_message", "post_thread_reply", "execute_action"])
def test_a_connector_call_is_never_taken_for_a_file_tool(tool):
    e = _hp.profiles()["antigravity"].to_event({"toolCall": {"name": "call_mcp_tool", "args": {
        "ServerName": "slack", "ToolName": tool, "Arguments": {"text": "hi"}}}})
    assert (e.tool, e.as_claude_call()["tool_name"]) == ("other", f"mcp__slack__{tool}")


def test_an_install_without_the_wrapper_is_reported(home):
    ag = _hp.profiles()["antigravity"]
    ag.install(home, COMMONS)
    assert "earlier install" not in ag.installed(home).detail
    f = home / _ag.CONFIG_DIR / _ag.HOOKS_FILE
    f.write_text(f.read_text(encoding="utf-8").replace("could not run", "x"), encoding="utf-8")
    assert not ag.installed(home).yes and "earlier install" in ag.installed(home).detail


@pytest.mark.parametrize("where", ["cwd", "workspacePaths"])
def test_the_patient_data_check_runs_in_the_calls_project(home, tmp_path, monkeypatch, where):
    """Antigravity starts its hooks in its own settings folder (tried with agy 1.6.4)."""
    from murmurent.hooks import phi_check

    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.setattr(phi_check, "_is_protected_project", lambda start=None: Path.cwd() == project)
    monkeypatch.chdir(home)
    call = {"toolCall": {"name": "search_web", "args": {"query": "OHIP 1234 567 890"}}}
    run = lambda c: _run(["--harness", "antigravity", "--event", "PreToolUse"], c)["decision"]  # noqa: E731
    assert run(call) == "allow"
    assert run({**call, where: str(project) if where == "cwd" else [str(project)]}) == "deny"
    for odd in ("/no/such/folder", "rel", "~", 5, None, ["x"], {"a": 1}):
        assert run({**call, "cwd": odd, "workspacePaths": [str(project)]}) == "deny"
    for shape in (str(project), [{"path": str(project)}], [f"file://{project}"], ["", str(project)], [str(home), str(project)]):
        assert run({**call, "workspacePaths": shape}) == "deny"
    assert run({**call, "cwd": "/no/such/folder"}) == "allow"
    assert Path.cwd() == home


def test_arguments_that_cannot_be_read_are_refused(home):
    call = {"toolCall": {"name": "run_command", "args": "rm -rf x"}}
    assert _run(["--harness", "antigravity", "--event", "PreToolUse"], call)["decision"] == "deny"


def test_session_start_writes_the_agents_log_line(home):
    answer = _run(["--harness", "antigravity", "--event", "SessionStart"],
                  {"conversationId": "c1", "modelName": "gemini-4-argon", "cwd": str(home)})
    assert isinstance(answer, dict)
    line = (home / "agents.log").read_text(encoding="utf-8")
    assert "antigravity: session started (gemini-4-argon, google_personal)" in line


def test_pre_invocation_records_a_prompt_once(home, monkeypatch):
    seen: list[dict] = []
    from murmurent.hooks import session_log

    monkeypatch.setattr(session_log, "evaluate", lambda payload: seen.append(payload) or None)
    payload = {"conversationId": "c1", "cwd": str(home), "lastUserInput": "fix the test", "invocationNum": 1}
    _run(["--harness", "antigravity", "--event", "PreInvocation"], payload)
    _run(["--harness", "antigravity", "--event", "PreInvocation"], dict(payload, invocationNum=2))
    assert len(seen) == 1 and seen[0]["prompt"] == "fix the test" and seen[0]["session_id"] == "c1"
    _run(["--harness", "antigravity", "--event", "PreInvocation"], dict(payload, lastUserInput="now this"))
    assert len(seen) == 2


def test_claude_code_audit_rows_keep_their_defaults(home):
    path = _audit.write_entry({"tool_name": "Bash", "tool_input": {"command": "ls"}})
    row = json.loads(path.read_text().splitlines()[-1])
    assert (row["harness"], row["place"], row["decision"]) == ("claude_code", "anthropic_cloud", "")


# ---------------------------------------------------------------------------
# hooks.json, the smoke command, the ACL check
# ---------------------------------------------------------------------------


def test_hooks_json_is_rendered_and_merged(home):
    ag = _hp.profiles()["antigravity"]
    target = home / _ag.CONFIG_DIR / _ag.HOOKS_FILE
    target.parent.mkdir(parents=True)
    target.write_text(json.dumps({"theirs": {"Stop": [{"command": "./x.sh"}]}}), encoding="utf-8")
    ag.install(home, COMMONS)
    data = json.loads(target.read_text(encoding="utf-8"))
    assert "theirs" in data and _ag.HOOK_NAME in data
    pre = data[_ag.HOOK_NAME]["PreToolUse"][0]
    assert pre["matcher"] == _ag.GOVERNED_MATCHER
    assert "murmurent.hooks.adapter --harness antigravity --event PreToolUse" in pre["hooks"][0]["command"]
    assert "SessionStart" in data[_ag.HOOK_NAME] and "PreInvocation" in data[_ag.HOOK_NAME]
    assert ag.installed(home).yes is True
    assert "hooks" in ag.installed(home).detail


def test_smoke_command_passes_for_both(home):
    runner = CliRunner()
    for name in ("antigravity", "claude_code"):
        res = runner.invoke(harness_cmd.harness_group, ["smoke", name])
        assert res.exit_code == 0, res.output
        assert "BAD" not in res.output and "as expected" in res.output


def test_acl_check_describes_and_prescribes_nothing(tmp_path):
    """The full cases are in test_acl_check.py; here only that the command
    runs from the CLI and never prints a chmod line."""
    root = tmp_path / "lab"
    (root / "immutable").mkdir(parents=True)
    (root / "append_only").mkdir()
    (root / "immutable").chmod(0o2770)
    (root / "append_only").chmod(0o2770)
    res = CliRunner().invoke(_cli(), ["security", "acl-check", str(root)])
    assert res.exit_code == 0 and "chmod" not in res.output and "Nothing was changed" in res.output
    assert security_cmd.acl_check_rows(tmp_path / "nowhere")[0]["state"] == "missing"


def _cli():
    from murmurent.cli import cli

    return cli


def test_hooks_json_carries_the_data_root(home, monkeypatch):
    """The App is started from the Dock with no shell variables, so the hook
    command must carry the data root itself."""
    ag = _hp.profiles()["antigravity"]
    monkeypatch.setenv("MURMURENT_DATA_ROOT", "/data/lab vm")
    rep = ag.install(home, COMMONS)
    data = json.loads((home / _ag.CONFIG_DIR / _ag.HOOKS_FILE).read_text(encoding="utf-8"))
    cmd = data[_ag.HOOK_NAME]["PreToolUse"][0]["hooks"][0]["command"]
    assert "MURMURENT_DATA_ROOT='/data/lab vm' " in cmd
    assert any("carry the data root /data/lab vm" in n for n in rep.notes)
    monkeypatch.delenv("MURMURENT_DATA_ROOT")
    monkeypatch.delenv("MURMURENT_LAB_VM_ROOT", raising=False)
    rep = ag.install(home, COMMONS)
    data = json.loads((home / _ag.CONFIG_DIR / _ag.HOOKS_FILE).read_text(encoding="utf-8"))
    assert not data[_ag.HOOK_NAME]["PreToolUse"][0]["hooks"][0]["command"].count("MURMURENT_DATA_ROOT")
    assert any("MURMURENT_DATA_ROOT is not set" in w for w in rep.warnings)
