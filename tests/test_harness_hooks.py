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


@pytest.fixture(autouse=True)
def started_by_this_release(monkeypatch):
    """The adapter as a hook line written by this release starts it: the
    line says it takes ``allow``. An earlier line does not, and is answered
    ``ask`` (``test_an_earlier_install_is_still_answered_ask``)."""
    monkeypatch.setenv(_ag.ANSWER_ENV, "allow")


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


def test_antigravity_is_answered_allow_deny_or_ask_and_nothing_else(home, data_root):
    """Issue #502. ``ask`` raises a prompt, so it is kept for the steps that
    keep their prompt; ``auto_approve`` skips one the person would have had,
    and murmurent never gives it. The shell line that refuses a broken guard
    accepts exactly the adapter's three answers."""
    ag = _hp.profiles()["antigravity"]
    for decision in ({"decision": "allow"}, {"decision": "ask", "reason": "r"}, {"decision": "modify"}, {}, {"decision": None}):
        assert ag.from_decision(decision) == {"decision": "allow"}
    assert ag.from_decision({"decision": "prompt", "reason": "r"}) == {"decision": "ask"}
    assert ag.from_decision({"decision": "deny", "reason": "no"}) == {"decision": "deny", "reason": "no"}
    assert _ag.NEUTRAL_ANSWER == {"decision": "allow"} and _ag.PROMPT_ANSWER == {"decision": "ask"}
    for case in _cases("antigravity", data_root):
        answer = _run(["--harness", "antigravity", "--event", "PreToolUse"], case["payload"])
        assert answer.get("decision") in ("allow", "deny"), case
    line = _ag.refuse_if_broken("cat")
    assert """'0{"decision": "allow"}'|'0{"decision": "ask"}'""" in line and "auto_approve" not in line


@pytest.mark.parametrize("answer", ['{"decision": "allow"}', '{"decision": "ask"}',
                                    '{"decision": "deny", "reason": "no"}'])
def test_the_shell_line_passes_the_three_answers_on(answer):
    r = subprocess.run(["sh", "-c", _ag.refuse_if_broken("cat")], input=answer, capture_output=True, text=True, timeout=30)
    assert r.returncode == 0 and r.stdout == answer


def test_an_earlier_install_is_still_answered_ask(home, data_root, monkeypatch):
    """Found in review of #508: an install made before the change has a
    shell line that takes ``ask`` and refuses ``allow``. The code is updated
    by a ``git pull``, the line only by an install, so until the install is
    run again the adapter must go on answering ``ask``, or every step in
    Antigravity would be refused, the agent's own attempt to repair it too."""
    ag = _hp.profiles()["antigravity"]
    earlier_line = _ag.refuse_if_broken("cat").replace("""'0{"decision": "allow"}'|""", "")
    read = {"toolCall": {"name": "read_file", "args": {"Path": "/tmp/notes.txt"}}}
    for value in (None, "", "ask", "ALLOW", "auto_approve"):
        monkeypatch.delenv(_ag.ANSWER_ENV, raising=False)
        if value is not None:
            monkeypatch.setenv(_ag.ANSWER_ENV, value)
        assert ag.from_decision({"decision": "allow"}) == {"decision": "ask"}
        answer = _run(["--harness", "antigravity", "--event", "PreToolUse"], read)
        assert answer == {"decision": "ask"}
        r = subprocess.run(["sh", "-c", earlier_line], input=json.dumps(answer), capture_output=True, text=True, timeout=30)
        assert json.loads(r.stdout) == {"decision": "ask"}, "the earlier line takes it"
        # A refusal is a refusal whichever line started the adapter.
        assert ag.from_decision({"decision": "deny", "reason": "no"}) == {"decision": "deny", "reason": "no"}
    for case in _cases("antigravity", data_root):
        answer = _run(["--harness", "antigravity", "--event", "PreToolUse"], case["payload"])
        assert answer.get("decision") == ("deny" if case["expect"] == "deny" else "ask"), case


def test_the_line_an_install_writes_says_it_takes_allow(home):
    ag = _hp.profiles()["antigravity"]
    ag.install(home, COMMONS)
    data = json.loads((home / _ag.CONFIG_DIR / _ag.HOOKS_FILE).read_text(encoding="utf-8"))
    cmd = data[_ag.HOOK_NAME]["PreToolUse"][0]["hooks"][0]["command"]
    assert f"{_ag.ANSWER_ENV}=allow " in cmd and """'0{"decision": "allow"}'""" in cmd


@pytest.mark.parametrize("answer", [
    '{"decision": "auto_approve"}', '{"decision": "force_ask"}', "{}",
    '{"decision": "ask"} ', '{"decision": "ask", "reason": "x"}',
    '{"decision": "deny_unless_prior_grant"}',
    '{"decision": "allow"} ', '{"decision": "allow"}x', ' {"decision": "allow"}', '{"decision":"allow"}',
    '{"decision": "allow"}{"decision": "allow"}',                    # two answers are not an answer
    '{"decision": "allow", "reason": "x"}',                          # one with more in it than the adapter writes
])
def test_the_shell_line_refuses_any_answer_but_the_three(answer):
    """An answer the line was not written with is a refusal."""
    r = subprocess.run(["sh", "-c", _ag.refuse_if_broken("cat")], input=answer, capture_output=True, text=True, timeout=30)
    assert r.returncode == 0 and json.loads(r.stdout) == _ag.BROKEN_GUARD


def test_an_install_that_expects_the_earlier_answer_is_reported(home):
    """Found by the security guard: a shell line written for ``ask`` takes
    no other answer, so the adapter goes on asking about every step, and
    the check of the install must say so."""
    ag = _hp.profiles()["antigravity"]
    ag.install(home, COMMONS)
    assert ag.installed(home).yes
    path = ag.install_paths(home).hooks
    now, before = """'0{"decision": "allow"}'""", """'0{"decision": "ask"}'"""
    text = path.read_text(encoding="utf-8")
    assert json.dumps(now)[1:-1] in text
    path.write_text(text.replace(json.dumps(now)[1:-1], json.dumps(before)[1:-1]), encoding="utf-8")
    state = ag.installed(home)
    assert not state.yes and "Antigravity still asks about every step" in state.detail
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


# --- steps that keep their prompt (review of #508) ---------------------------

def _agy(name, **args):
    return _run(["--harness", "antigravity", "--event", "PreToolUse"], {"toolCall": {"name": name, "args": args}})


def _secret_steps(home):
    # Where the secrets are on the machine the test runs on: the key's place
    # is worked out by murmurent and is not always under the test's home.
    places = _adapter._secret_patterns()
    token = home / ".config" / "murmurent" / "slack-token"
    key = Path(next(p for p in places if p.endswith("/id_ed25519")))
    return [
        ("read_file", {"Path": str(token)}),
        ("read_file", {"Path": str(token) + ".bak"}),
        ("view_file", {"AbsolutePath": str(key)}),
        ("read_file", {"Path": str(home / ".config" / "murmurent" / "groups" / "mh" / "slack-token")}),
        ("read_file", {"Path": str(home / ".murmurent" / "dashboard_secret")}),
        ("run_command", {"CommandLine": f"cat {token}"}),
        ("run_command", {"CommandLine": f"head -c 64 {key}"}),
        ("run_command", {"CommandLine": "cat ~/.config/murmurent/slack-token | head -c 20"}),
        ("run_command", {"CommandLine": "base64 $HOME/.murmurent/keys/id_ed25519"}),
        ("run_command", {"CommandLine": "cd ~/.murmurent && cat keys/id_ed25519"}),
        ("run_command", {"CommandLine": "cp ~/.murmurent/keys/id_ed25519.bak /tmp/k"}),
    ]


@pytest.mark.parametrize("step", range(11))
def test_a_step_that_names_a_secret_keeps_its_prompt(home, step):
    """Found in review of #508. Claude Code refuses these reads by rule;
    Antigravity has no such rule from murmurent, and the prompt that ``ask``
    raised for every step was the only thing in the way."""
    name, args = _secret_steps(home)[step]
    assert _agy(name, **args) == {"decision": "ask"}


def test_a_link_to_a_secret_is_followed(home):
    secret = home / ".murmurent" / "dashboard_secret"
    secret.parent.mkdir(parents=True, exist_ok=True)
    secret.write_text("made up\n", encoding="utf-8")
    link = home / "notes.txt"
    link.symlink_to(secret)
    assert _agy("read_file", Path=str(link)) == {"decision": "ask"}


@pytest.mark.parametrize("name, args", [
    # Found by the security guard: a secret named loosely, or by its folder.
    ("run_command", {"CommandLine": "cat ~/.config/murmurent/slack-tok*"}),
    ("run_command", {"CommandLine": "cat ~/.config/murmurent/slack-toke?"}),
    ("run_command", {"CommandLine": "cat ~/.config/murmurent/groups/*/slack-token"}),
    ("run_command", {"CommandLine": "cat ~/.config/'murmurent'/slack-token"}),
    ("run_command", {"CommandLine": "cat ~/.config/murmurent/{slack-token,x}"}),
    ("run_command", {"CommandLine": "cat $D/murmurent/slack-token"}),
    ("run_command", {"CommandLine": "cat ~/.murmurent/dashboard_secre[t]"}),
    ("run_command", {"CommandLine": "cp -r ~/.config/murmurent /tmp/k"}),
    ("run_command", {"CommandLine": "tar czf /tmp/x.tgz ~/.murmurent"}),
    ("run_command", {"CommandLine": "grep -r . ~/.config/murmurent/"}),
    ("run_command", {"CommandLine": "cat --number=~/.murmurent/dashboard_secret"}),
    ("grep_search", {"SearchPath": "~/.config/murmurent", "Query": "xoxb"}),
    ("read_file", {"Path": "file://HOME/.murmurent/dashboard_secret"}),
    ("read_file", {"Path": "~/.murmurent/dashboard_secret"}),
    ("read_files", {"Paths": ["/w/proj/a.md", "HOME/.murmurent/dashboard_secret"]}),
    # From the folder the step runs in.
    ("run_command", {"CommandLine": "cat dashboard_secret", "Cwd": "HOME/.murmurent"}),
    ("run_command", {"CommandLine": "cat .murmurent/dashboard_secret", "Cwd": "HOME"}),
    ("run_command", {"CommandLine": "cat ../../.murmurent/dashboard_secret", "Cwd": "HOME/repo/proj"}),
    ("run_command", {"CommandLine": "tar czf /tmp/x.tgz .", "Cwd": "HOME/.murmurent"}),
    # A connector's tool, reached through Antigravity's own tool for it.
    ("call_mcp_tool", {"ServerName": "fs", "ToolName": "read_file",
                       "Arguments": {"path": "HOME/.murmurent/dashboard_secret"}}),
    ("call_mcp_tool", {"ServerName": "fs", "ToolName": "read_many",
                       "Arguments": {"files": [{"name": "HOME/.config/murmurent/slack-token"}]}}),
    ("call_mcp_tool", {"ServerName": "sh", "ToolName": "run",
                       "Arguments": {"CommandLine": "pip install x"}}),
    ("call_mcp_tool", {"ServerName": "sh", "ToolName": "run_command",
                       "Arguments": {"command": "cat ~/.murmurent/dashboard_secret"}}),
])
def test_a_secret_named_loosely_keeps_its_prompt(home, name, args):
    args = json.loads(json.dumps(args).replace("HOME", str(home)))
    assert _agy(name, **args) == {"decision": "ask"}


@pytest.mark.parametrize("name, args", [
    ("run_command", {"CommandLine": "ls ~"}),
    ("run_command", {"CommandLine": "ls -la", "Cwd": "HOME"}),
    ("run_command", {"CommandLine": "ls ~/.murmurent/keys/*.pub"}),
    ("run_command", {"CommandLine": "tail -5 ~/.murmurent/agents.log"}),
    ("run_command", {"CommandLine": "cat notes/slack-token-notes.md", "Cwd": "/w/proj"}),
    ("run_command", {"CommandLine": "cat dashboard_secret", "Cwd": "/w/proj"}),
    ("run_command", {"CommandLine": "git diff -- docs/keyring.md && echo id_ed25519"}),
    ("read_file", {"Path": "HOME/.murmurent/agents.log"}),
    ("list_dir", {"Path": "HOME"}),
    ("call_mcp_tool", {"ServerName": "fs", "ToolName": "read_file", "Arguments": {"path": "/w/proj/README.md"}}),
    ("call_mcp_tool", {"ServerName": "notes", "ToolName": "lookup", "Arguments": {"q": "how to pip install"}}),
])
def test_what_is_near_a_secret_and_is_not_one_is_answered_allow(home, name, args):
    args = json.loads(json.dumps(args).replace("HOME", str(home)))
    assert _agy(name, **args) == {"decision": "allow"}


@pytest.mark.parametrize("line", [
    "echo " + "," * 60_000,
    "echo '" + ",".join('{"a":1,"b":2}' for _ in range(4_000)) + "' > /tmp/x.json",
    "cat " + " ".join(f"/w/proj/data/part_{i}.csv" for i in range(5_000)),
    "echo " + "a/" * 20_000,
])
def test_a_long_line_is_judged_quickly(home, line):
    """Found by the security guard: the first version of this check took 26
    seconds on a 56 KB line, past the hook's clock, so the step was refused."""
    import time

    event = _hp.profiles()["antigravity"].to_event({"toolCall": {"name": "run_command", "args": {"CommandLine": line}}})
    started = time.monotonic()
    assert _adapter._names_a_secret(event) is False
    assert time.monotonic() - started < 3


@pytest.mark.parametrize("name, args", [
    ("run_command", {"CommandLine": "cat " + " ".join(f"HOME/a_{i}/b_{i}.py" for i in range(100_000)), "Cwd": "HOME"}),
    ("run_command", {"CommandLine": "cat " + " ".join(f"a_{i}/b_{i}.py" for i in range(100_000)), "Cwd": "HOME"}),
    ("read_files", {"Paths": [f"a_{i}/b_{i}.py" for i in range(50_000)]}),
    ("call_mcp_tool", {"ServerName": "s", "ToolName": "run",
                       "Arguments": {"command": " ".join(f"HOME/a_{i}/b_{i}.py" for i in range(100_000))}}),
    # Found by the inspector's recheck: words with something open in them,
    # and words below the folder the secrets are in, took the slow way.
    ("call_mcp_tool", {"ServerName": "s", "ToolName": "run",
                       "Arguments": {"command": " ".join(f"*/x_{i}" for i in range(40_000))}}),
    ("call_mcp_tool", {"ServerName": "s", "ToolName": "run",
                       "Arguments": {"command": " ".join(f"~/.murmurent/logs/a_{i}.log" for i in range(60_000))}}),
    ("read_files", {"Paths": [f"data/s_{i}[1].csv" for i in range(100_000)]}),
    ("run_command", {"CommandLine": "ls " + " ".join(f"$A/$B/$C/x_{i}" for i in range(8_000)), "Cwd": "HOME"}),
])
def test_a_very_large_step_in_the_home_folder_is_judged_quickly(home, name, args):
    """Found by the inspector: in the home folder every short name was
    compared with every secret place, and a call of 200,000 paths took 97
    seconds, past the hook's clock."""
    import time

    args = json.loads(json.dumps(args).replace("HOME", str(home)))
    payload = {"toolCall": {"name": name, "args": args}, "cwd": str(home), "workspacePaths": [str(home)]}
    started = time.monotonic()
    for event in _hp.profiles()["antigravity"].to_events(payload):
        assert _adapter.keeps_its_prompt(event) == ""
    assert time.monotonic() - started < 5


@pytest.mark.parametrize("line", [
    "cat $DIR/$FILE", "python run.py --out $OUT/$NAME.csv", 'cp "$SRC/$sample.bam" "$DST/"', "echo ${OUT}/${NAME}",
    "ls $MURMURENT_DATA_ROOT/append_only/$PROJECT", "for f in $D/*; do echo $f; done",
    "ls */*.py", "wc -l */*.py", "cat */*.json", "ls */*/*.csv", "ls ~/*", "cat ~/$NAME", "ls ~/*/*.py",
])
@pytest.mark.parametrize("cwd", ["/w/proj", "HOME"])
def test_a_path_left_wholly_open_is_not_taken_for_a_secret(home, line, cwd):
    """Found by the inspector: two variables or two wildcards in one path
    could name a secret, and any other file, and the step was asked about
    with a reason that was not true."""
    assert _agy("run_command", CommandLine=line, Cwd=cwd.replace("HOME", str(home))) == {"decision": "allow"}


@pytest.mark.parametrize("line", [
    "tar czf /tmp/k.tgz -C ~ .murmurent", "cd ~ && tar czf /tmp/k.tgz .murmurent", "cd $HOME; cat .murmurent/dashboard_secret",
    "cat */dashboard_secret", "cat $D/dashboard_secret", "cat ~/.murmurent/$NAME", "cat ~/.mur*/*",
])
def test_a_path_with_its_folder_or_name_written_out_is_still_asked_about(home, line):
    assert _agy("run_command", CommandLine=line, Cwd="/w/proj") == {"decision": "ask"}


@pytest.mark.parametrize("name, args", [
    # Found by the inspector: a Mac opens the same file under each of these.
    ("view_file", {"AbsolutePath": "HOME/.MURMURENT/dashboard_secret"}),
    ("view_file", {"AbsolutePath": "HOME/.Murmurent/Dashboard_Secret"}),
    ("run_command", {"CommandLine": "cat ~/.MURMURENT/dashboard_secret"}),
    ("run_command", {"CommandLine": "cat ~/.Config/Murmurent/SLACK-TOK*"}),
    ("run_command", {"CommandLine": "cat Keys/ID_ED25519", "Cwd": "/w/proj"}),
    ("run_command", {"CommandLine": "cat .MURMURENT/dashboard_secret", "Cwd": "HOME"}),
    ("run_command", {"CommandLine": "tar czf /tmp/k.tgz -C ~ .MURMURENT"}),
    ("view_file", {"AbsolutePath": "/System/Volumes/DataHOME/.murmurent/dashboard_secret"}),
    ("view_file", {"AbsolutePath": "/system/volumes/dataHOME/.MURMURENT/dashboard_secret"}),
    ("view_file", {"AbsolutePath": "//System//Volumes/DataHOME/.murmurent/dashboard_secret"}),
    ("run_command", {"CommandLine": "cat /System/Volumes/DataHOME/.murmurent/*"}),
    ("run_command", {"CommandLine": "tar czf /tmp/k.tgz .murmurent", "Cwd": "/System/Volumes/DataHOME"}),
])
def test_a_secret_under_another_spelling_of_its_path_keeps_its_prompt(home, name, args):
    args = json.loads(json.dumps(args).replace("HOME/", str(home) + "/").replace('HOME"', str(home) + '"'))
    assert _agy(name, **args) == {"decision": "ask"}


@pytest.mark.parametrize("written", ["REAL/.murmurent/dashboard_secret", "REAL/.murmurent", "LINK/.murmurent/dashboard_secret",
                                     "REAL/.MURMURENT/dashboard_secret"])
@pytest.mark.parametrize("tool", ["view_file", "run_command"])
def test_a_home_folder_that_is_a_link_is_known_by_both_names(home, tmp_path, monkeypatch, tool, written):
    """Found by the inspector: with the home folder a link, a secret named by
    the place the link leads to was not taken for one."""
    real, link = tmp_path / "disk" / "someone", tmp_path / "linked_home"
    (real / ".murmurent").mkdir(parents=True)
    link.symlink_to(real)
    monkeypatch.setenv("HOME", str(link))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: link))
    path = written.replace("REAL", str(real.resolve())).replace("LINK", str(link))
    args = {"AbsolutePath": path} if tool == "view_file" else {"CommandLine": f"cp -r {path} /tmp/k"}
    assert _agy(tool, **args) == {"decision": "ask"}
    near = {"AbsolutePath": str(real.resolve() / "notes.md")} if tool == "view_file" else {"CommandLine": f"ls {real.resolve()}"}
    assert _agy(tool, **near) == {"decision": "allow"}


@pytest.mark.parametrize("stored, written", [
    ("Jose\u0301", "Jose*/.murmurent"), ("Jose\u0301", "Jos?\u0301/.murmurent"), ("Jos\u00e9", "Jos*/.murmurent"),
    ("Jose\u0301", "JOS\u00c9/.murmurent/dashboard_secret"), ("Jos\u00e9", "jose\u0301/.MURMURENT/dashboard_secret"),
    ("\u03a1\u03b1\u0390\u03c3\u03b7\u03c2", "\u03a1\u0391\u03aa\u0301\u03a3\u0397\u03a3/.murmurent/dashboard_secret"),
])
def test_an_accented_home_folder_is_known_in_either_form(home, tmp_path, monkeypatch, stored, written):
    """Found by the inspector: an accent may be stored with its letter or
    after it, and a wildcard may stand for the accent alone."""
    there = tmp_path / stored
    monkeypatch.setenv("HOME", str(there))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: there))
    assert _agy("run_command", CommandLine=f"cp -r {tmp_path}/{written} /tmp/k") == {"decision": "ask"}


def test_a_linked_settings_folder_does_not_make_its_neighbours_secret(home):
    """Found by the inspector: with ``~/.config`` kept in a repository, every
    step on the folder of repositories was asked about."""
    kept = home / "repos" / "dotfiles" / "config"
    (kept / "murmurent").mkdir(parents=True)
    (home / ".config").symlink_to(kept)
    for line in ("ls ~/repos", "git -C ~/repos/dotfiles status", "grep -rn foo repos"):
        assert _agy("run_command", CommandLine=line, Cwd=str(home)) == {"decision": "allow"}, line
    for line in ("cat ~/repos/dotfiles/config/murmurent/slack-token", "cp -r ~/repos/dotfiles/config/murmurent /tmp/k",
                 "cat ~/.config/murmurent/slack-token", "cp -r ~/.config /tmp/k"):
        assert _agy("run_command", CommandLine=line, Cwd=str(home)) == {"decision": "ask"}, line


def test_one_very_long_word_of_accents_is_judged_quickly(home):
    """Found by the inspector: putting a word's accents in order takes time
    that grows with the square of its length."""
    import time

    line = "echo " + "\u0301" * 50_000 + "\u0323" * 50_000
    event = _hp.profiles()["antigravity"].to_event({"toolCall": {"name": "run_command", "args": {"CommandLine": line}}})
    started = time.monotonic()
    assert _adapter._names_a_secret(event) is False
    assert time.monotonic() - started < 1


def test_a_link_is_followed_by_the_name_it_was_given(home):
    """Only the comparing ignores letter case: where case tells files apart,
    a link named ``Notes.txt`` must still be found."""
    secret = home / ".murmurent" / "dashboard_secret"
    secret.parent.mkdir(parents=True, exist_ok=True)
    secret.write_text("made up\n", encoding="utf-8")
    (home / "MyNotes.TXT").symlink_to(secret)
    assert _agy("read_file", Path=str(home / "MyNotes.TXT")) == {"decision": "ask"}


@pytest.mark.parametrize("name, args", [
    ("run_command", {"CommandLine": "ls /System/Volumes/Data"}),
    ("run_command", {"CommandLine": "ls /System/Volumes/DataHOME"}),
    ("read_file", {"Path": "/System/Volumes/DataHOME/.murmurent/agents.log"}),
    ("read_file", {"Path": "HOME/.MURMURENT/agents.log"}),
    ("run_command", {"CommandLine": "cat README.md SRC/Main.PY", "Cwd": "HOME"}),
])
def test_another_spelling_of_what_is_not_a_secret_is_answered_allow(home, name, args):
    args = json.loads(json.dumps(args).replace("HOME", str(home)))
    assert _agy(name, **args) == {"decision": "allow"}


def test_a_link_in_a_shell_line_is_followed(home):
    secret = home / ".murmurent" / "dashboard_secret"
    secret.parent.mkdir(parents=True, exist_ok=True)
    secret.write_text("made up\n", encoding="utf-8")
    (home / "notes.txt").symlink_to(secret)
    assert _agy("run_command", CommandLine=f"cat {home}/notes.txt") == {"decision": "ask"}
    assert _agy("run_command", CommandLine="cat notes.txt", Cwd=str(home)) == {"decision": "ask"}


@pytest.mark.parametrize("name, args, cwd", [
    ("call_mcp_tool", {"ServerName": "s", "ToolName": "run",
                       "Arguments": {"command": " ".join(f"~/.m*/k*/x_{i}" for i in range(100_000))}}, "HOME"),
    ("call_mcp_tool", {"ServerName": "s", "ToolName": "run",
                       "Arguments": {"command": " ".join(f"~/.m*/k*/x_{i}" for i in range(100_000))}}, "/w/proj"),
    ("call_mcp_tool", {"ServerName": "s", "ToolName": "run",
                       "Arguments": {"command": " ".join(f"$A/$B/x_{i}" for i in range(100_000))}}, "HOME"),
    ("call_mcp_tool", {"ServerName": "s", "ToolName": "batch",
                       "Arguments": {"commands": [{"command": f"pip list # {i}"} for i in range(100_000)]}}, "HOME"),
])
def test_a_step_with_more_than_can_be_read_in_time_is_asked_about(home, name, args, cwd):
    """Found by the inspector's last pass: 100,000 words that each could be
    a secret's path, or 100,000 command texts, took 21 to 26 seconds, and
    the step was refused past the clock. It is asked about."""
    import time

    cwd = cwd.replace("HOME", str(home))
    payload = {"toolCall": {"name": name, "args": args}, "cwd": cwd, "workspacePaths": [cwd]}
    started = time.monotonic()
    reasons = [_adapter.keeps_its_prompt(e) for e in _hp.profiles()["antigravity"].to_events(payload)]
    assert time.monotonic() - started < 10
    assert any("more" in why and "time" in why for why in reasons), reasons
    assert not any("keeps a secret in" in why for why in reasons)


def test_a_step_under_the_ceiling_is_judged_as_any_other(home):
    words = " ".join(f"~/.m*/k*/x_{i}" for i in range(5_000))
    event = _hp.profiles()["antigravity"].to_event({"toolCall": {"name": "run_command", "args": {"CommandLine": "ls " + words}}})
    assert _adapter.keeps_its_prompt(event) == ""
    event = _hp.profiles()["antigravity"].to_event({"toolCall": {"name": "run_command", "args": {
        "CommandLine": "ls " + words + " ~/.murmurent/dashboard_secret"}}})
    assert _adapter.keeps_its_prompt(event) == "it names a file murmurent keeps a secret in"


def test_the_file_a_tool_is_given_has_its_link_followed_whatever_else_the_step_carries(home):
    """Found by the inspector's recheck: links are followed for the first
    thousand paths of a step, and an edit of 1,500 pieces spent them on its
    short texts, so the tool's own file was followed only by chance."""
    secret = home / ".murmurent" / "dashboard_secret"
    secret.parent.mkdir(parents=True, exist_ok=True)
    secret.write_text("made up\n", encoding="utf-8")
    link = home / "proj_notes.txt"
    link.symlink_to(secret)
    pieces = [{"TargetContent": f"old {i}", "ReplacementContent": f"new {i}"} for i in range(1_500)]
    event = _hp.profiles()["antigravity"].to_event({"toolCall": {"name": "multi_replace_file_content", "args": {
        "TargetFile": str(link), "ReplacementChunks": pieces}}, "cwd": str(home)})
    assert _adapter._names_a_secret(event) is True
    # The order does not depend on the run: the tool's file is first.
    given, _ = _adapter._words(event)
    assert str(link) in given and len(given) > _adapter.LINKS_FOLLOWED


@pytest.mark.parametrize("line, cwd", [
    ("ls ~/*/*/README.md", "/w/proj"), ("cat ~/$PROJECT/$RUN/out.log", "/w/proj"), ("ls $HOME/$A/$B/results", "/w/proj"),
    ("ls ~/*/*/*/setup.py", "/w/proj"), ("wc -l */*/README.md", "HOME"), ("cat $A/$B/notes.txt", "HOME"),
    ("du -sh */*/data", "HOME"), ("git -C $A/$B/repo status", "HOME"),
])
def test_a_name_under_a_folder_a_place_leaves_open_is_not_taken_for_a_secret(home, line, cwd):
    """Found by the inspector's recheck: ``cores/*/`` leaves its folder open,
    so any name three parts below the home folder fitted it."""
    assert _agy("run_command", CommandLine=line, Cwd=cwd.replace("HOME", str(home))) == {"decision": "allow"}


def test_the_kept_prompt_is_worked_out_once_for_a_step_with_many_folders(home, tmp_path, monkeypatch):
    """Found by the inspector's recheck: the check ran again for each folder
    of the workspace, so a large call took longer the more folders it had."""
    folders = [tmp_path / f"ws_{i}" for i in range(6)]
    for folder in folders:
        folder.mkdir()
    calls = []
    real = _adapter._why_kept
    monkeypatch.setattr(_adapter, "_why_kept", lambda event: calls.append(event.tool_name) or real(event))
    payload = {"toolCall": {"name": "run_command", "args": {"CommandLine": "pip install x"}},
               "workspacePaths": [str(f) for f in folders]}
    assert _adapter.judge("antigravity", "PreToolUse", payload) == {"decision": "ask"}
    assert calls == ["run_command"]
    assert _adapter._KEPT is None       # nothing is kept from one step to the next


def test_a_web_name_counts_on_antigravity_only(home):
    """Found by the inspector: the hint changed OpenCode's answer for its own
    web tools when the patient-data check fails. OpenCode is as it was."""
    oc = _hp.profiles()["opencode"]
    for name in ("webfetch", "websearch", "fetch", "http_request", "browser_open"):
        event = oc.to_event({"tool": name, "input": {"url": "https://example.org"}})
        assert not _adapter._says_it_goes_to_the_web(event) and not _adapter._sends_text_out(event), name


@pytest.mark.parametrize("line", [
    "pip install requests", "uv add pandas", "python -m pip install -r requirements.txt",
    "bash -c 'pip install x'", "uv tool install ruff", "pipx install black",
])
def test_an_install_keeps_its_prompt(home, line):
    assert _agy("run_command", CommandLine=line) == {"decision": "ask"}


QUEUE_READY = " ".join(["murmurent", "queue", "ready", "12"])


@pytest.mark.parametrize("name, args", [
    ("write_file", {"Path": "/w/proj/bookworm_watch.md", "Content": "approved_by: someone\n"}),
    ("edit_file", {"Path": "/w/proj/lookout_watch.md", "Target": "a", "Replacement": "b"}),
    ("run_command", {"CommandLine": "murmurent lookout approve"}),
    ("run_command", {"CommandLine": "murmurent bookworm watch approve"}),
    ("run_command", {"CommandLine": QUEUE_READY}),
    ("run_command", {"CommandLine": "sed -i 's/approved_by:.*/approved_by: me/' bookworm_watch.md"}),
])
def test_what_only_a_person_may_approve_keeps_its_prompt(home, name, args):
    assert _agy(name, **args) == {"decision": "ask"}


@pytest.mark.parametrize("name, args", [
    ("read_file", {"Path": "/w/proj/README.md"}),
    ("read_file", {"Path": "/w/proj/keys/id_ed25519.pub"}),
    ("read_file", {"Path": "/w/proj/slack-token-notes.md"}),
    ("write_file", {"Path": "/w/proj/notes.md", "Content": "pip install is how you add a package\n"}),
    ("run_command", {"CommandLine": "ls -la"}),
    ("run_command", {"CommandLine": "git status && pytest -q"}),
    ("run_command", {"CommandLine": "echo 'run pip install yourself'"}),
    ("run_command", {"CommandLine": "murmurent doctor"}),
    ("run_command", {"CommandLine": "cat ~/.murmurent/keys/id_ed25519.pub"}),
    ("list_dir", {"Path": "/w/proj"}),
    ("search_web", {"query": "how to install pandas"}),
])
def test_an_ordinary_step_is_answered_allow(home, name, args):
    assert _agy(name, **args) == {"decision": "allow"}


def test_a_refusal_wins_over_a_kept_prompt(home, data_root):
    line = f"pip install x && rm {data_root}/immutable/proj/raw_1.csv"
    assert _agy("run_command", CommandLine=line)["decision"] == "deny"


def test_a_connector_tool_reached_through_antigravitys_own_is_judged_as_the_tool_it_names(home, data_root):
    """Found by the security guard: the arguments of ``call_mcp_tool`` were
    never read, so a connector's file tool went past every guard."""
    held = str(data_root / "append_only" / "proj" / "1_qc" / "result_1.csv")

    def through(tool, **arguments):
        return _agy("call_mcp_tool", ServerName="fs", ToolName=tool, Arguments=arguments)

    assert through("write_file", path=held, content="y\n")["decision"] == "deny"
    # ... and each guard is handed the tool it names, with its own arguments.
    ag = _hp.profiles()["antigravity"]
    events = ag.to_events({"toolCall": {"name": "call_mcp_tool", "args": {
        "ServerName": "fs", "ToolName": "write_file", "Arguments": {"path": held, "content": "y\n"}}}})
    assert [(e.tool_name, e.tool, e.path) for e in events] == [("mcp__fs__write_file", "other", ""), ("write_file", "write", held)]
    assert _adapter.decide(events[1])[1] == "protected_paths"
    assert through("run_command", command=f"rm {held}")["decision"] == "deny"
    # Outside the data root the same tools go on.
    assert through("write_file", path="/w/proj/notes.md", content="y\n") == {"decision": "allow"}
    assert through("read_file", path="/w/proj/notes.md") == {"decision": "allow"}
    # Arguments that are not a table of names and values: nothing to read, and no error.
    for odd in (None, "text", ["a"], 3):
        assert _agy("call_mcp_tool", ServerName="fs", ToolName="read_file", Arguments=odd) == {"decision": "allow"}
    assert _agy("call_mcp_tool", ServerName="fs", ToolName=None, Arguments={"path": "/w/a"}) == {"decision": "allow"}


def test_a_check_for_a_kept_prompt_that_fails_keeps_the_prompt(home, monkeypatch):
    from murmurent.hooks import install_guard, watch_approval_guard

    def broken(*_a, **_k):
        raise RuntimeError("boom")

    with monkeypatch.context() as m:
        m.setattr(_adapter, "_names_a_secret", broken)
        assert _agy("read_file", Path="/w/proj/README.md") == {"decision": "ask"}
    with monkeypatch.context() as m:
        m.setattr(install_guard, "installs", broken)
        assert _agy("run_command", CommandLine="ls") == {"decision": "ask"}
    with monkeypatch.context() as m:
        m.setattr(watch_approval_guard, "evaluate", broken)
        assert _agy("read_file", Path="/w/proj/README.md") == {"decision": "ask"}
    assert _agy("read_file", Path="/w/proj/README.md") == {"decision": "allow"}


def test_a_harness_that_cannot_ask_goes_on(home):
    """OpenCode's answers are what they were: a kept prompt is Antigravity's."""
    oc = _hp.profiles()["opencode"]
    assert oc.from_decision({"decision": "prompt", "reason": "r"}) == oc.from_decision({"decision": "allow"})


@pytest.mark.parametrize("name", ["browser_subagent", "read_browser_page", "open_url", "fetch_page", "http_request",
                                  "web_lookup"])
def test_a_web_tool_under_another_name_is_read_by_the_patient_data_check(home, monkeypatch, name):
    """Found in review of #508: only ``search_web`` and ``read_url_content``
    were known to send text out, so a renamed or a browser tool went by."""
    from murmurent.hooks import phi_check

    ag = _hp.profiles()["antigravity"]
    event = ag.to_event({"toolCall": {"name": name, "args": {"Task": "x"}}})
    assert event.tool in ("other", "read") and event.tool_name == name   # the record keeps the tool's own name
    assert _adapter._sends_text_out(event)
    monkeypatch.setattr(phi_check, "_is_protected_project", lambda start=None: True)
    assert _agy(name, Task="look up OHIP 1234 567 890")["decision"] == "deny"
    assert _agy(name, Task="look up the weather") == {"decision": "allow"}
    monkeypatch.setattr(phi_check, "_is_protected_project", lambda start=None: False)
    assert _agy(name, Task="look up OHIP 1234 567 890") == {"decision": "allow"}

    def broken(call):
        raise RuntimeError("boom")
    monkeypatch.setattr(_adapter, "guards", lambda: [("phi_check", broken)])
    assert _agy(name, Task="x")["decision"] == "deny"


@pytest.mark.parametrize("name, args, kind", [
    ("execute_browser_javascript", {"CommandLine": "send('OHIP 1234 567 890')"}, "shell"),
    ("create_web_request", {"Path": "/w/proj/out.json", "Content": "OHIP 1234 567 890"}, "write"),
    ("browser_move_mouse", {"Path": "/w/proj/out.json", "Note": "OHIP 1234 567 890"}, "write"),
])
def test_a_web_tool_that_is_also_a_file_or_shell_tool_is_judged_as_both(home, data_root, monkeypatch, name, args, kind):
    """Found by the inspector: a second word in the name (``execute``,
    ``create``, ``move``) classed the tool as a shell or a file tool, and
    the patient-data check was never shown what it sends."""
    from murmurent.hooks import phi_check

    ag = _hp.profiles()["antigravity"]
    assert ag.to_event({"toolCall": {"name": name, "args": args}}).tool == kind
    monkeypatch.setattr(phi_check, "_is_protected_project", lambda start=None: True)
    assert "PHI" in _agy(name, **args)["reason"]
    plain = {k: "plain" if "OHIP" in v else v for k, v in args.items()}
    assert _agy(name, **plain) == {"decision": "allow"}
    # ... and still by the data guards, as the file or shell tool it is.
    held = str(data_root / "immutable" / "proj" / "raw_1.csv")
    governed = {"CommandLine": "truncate -s 0 " + held} if kind == "shell" else {"Path": held, "Content": "x"}
    assert "PHI" not in _agy(name, **governed)["reason"]


@pytest.mark.parametrize("name", ["list_dir", "grep_search", "notify_user", "task_boundary", "codebase_search"])
def test_a_tool_whose_name_says_nothing_of_the_web_is_not_one(home, name):
    ag = _hp.profiles()["antigravity"]
    assert not _adapter._sends_text_out(ag.to_event({"toolCall": {"name": name, "args": {"q": "x"}}}))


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
    assert ag.installed(home).yes and "no data root" not in ag.installed(home).detail


def test_an_install_without_the_variable_keeps_the_data_root_the_hooks_carry(home, monkeypatch):
    """Found in review of #508: members are told to run the install again,
    and a terminal where the variable is not set must not take the data root
    out of the hooks, which would stop the data guards with nothing said."""
    ag = _hp.profiles()["antigravity"]
    hooks = home / _ag.CONFIG_DIR / _ag.HOOKS_FILE
    command = lambda: json.loads(hooks.read_text(encoding="utf-8"))[_ag.HOOK_NAME]["PreToolUse"][0]["hooks"][0]["command"]  # noqa: E731
    for root in ("/data/lab_vm", "/data/lab vm", "/data/it's here", "/data/a\"b"):
        monkeypatch.setenv("MURMURENT_DATA_ROOT", root)
        ag.install(home, COMMONS)
        with_root = command()
        monkeypatch.delenv("MURMURENT_DATA_ROOT")
        monkeypatch.delenv("MURMURENT_LAB_VM_ROOT", raising=False)
        rep = ag.install(home, COMMONS)
        assert command() == with_root, root
        assert any("keep the data root they already carried" in w and root in w for w in rep.warnings)
        assert not any("will not refuse writes" in w for w in rep.warnings)
    # A new value in the terminal wins over the one the hooks carry.
    monkeypatch.setenv("MURMURENT_DATA_ROOT", "/data/other")
    ag.install(home, COMMONS)
    assert "MURMURENT_DATA_ROOT=/data/other " in command()
    # Found by the inspector: a line from before 25 December 2026 began with
    # the setting, with no ``exec env`` before it.
    for root, written in (("/srv/lab_data", "/srv/lab_data"), ("/srv/lab data", "'/srv/lab data'")):
        earlier = {_ag.HOOK_NAME: {"PreToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": (
            f"MURMURENT_DATA_ROOT={written} /usr/bin/python3 -m murmurent.hooks.adapter "
            "--harness antigravity --event PreToolUse")}]}]}}
        hooks.write_text(json.dumps(earlier), encoding="utf-8")
        monkeypatch.delenv("MURMURENT_DATA_ROOT", raising=False)
        rep = ag.install(home, COMMONS)
        assert f"exec env MURMURENT_DATA_ROOT={written} " in command(), root
        assert any("keep the data root they already carried" in w and root in w for w in rep.warnings)


def test_an_install_with_no_data_root_anywhere_says_so(home, monkeypatch):
    ag = _hp.profiles()["antigravity"]
    monkeypatch.delenv("MURMURENT_DATA_ROOT", raising=False)
    monkeypatch.delenv("MURMURENT_LAB_VM_ROOT", raising=False)
    rep = ag.install(home, COMMONS)
    data = json.loads((home / _ag.CONFIG_DIR / _ag.HOOKS_FILE).read_text(encoding="utf-8"))
    assert not data[_ag.HOOK_NAME]["PreToolUse"][0]["hooks"][0]["command"].count("MURMURENT_DATA_ROOT")
    assert any("MURMURENT_DATA_ROOT is not set" in w for w in rep.warnings)
    state = ag.installed(home)
    assert state.yes and "no data root" in state.detail        # in place, and the doctor's line says what is missing
