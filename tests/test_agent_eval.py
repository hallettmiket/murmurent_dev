"""Tests for ``murmurent agent eval`` (core/agent_eval.py): case loading, staging,
checks, grading, --changed, the issue, and that every real case is valid."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner

from murmurent.core import agent_eval as ae

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _not_the_linux_box(monkeypatch):
    """These tests describe an OpenCode case under the macOS sandbox, on any
    machine. The Linux box has its own tests in test_agent_eval_box.py."""
    monkeypatch.setattr(ae, "linux_box", lambda: False)


def _repo(tmp_path: Path) -> Path:
    root = tmp_path / "dev"
    (root / "agents").mkdir(parents=True)
    (root / "agents" / "scribe.md").write_text("---\nname: scribe\n---\nScribe.\n")
    (root / "agents" / "lawyer.md").write_text("---\nname: lawyer\n---\nLawyer.\n")
    case = root / "tests" / "agent_eval" / "cases" / "scribe" / "sc01_numbers"
    case.mkdir(parents=True)
    (case / "case.yaml").write_text(
        "id: sc01\nagent: scribe\ntitle: keep the number\nkind: planted\n"
        "request: Tighten draft.md\n"
        "checks:\n  verdict_in: [Revised]\n  must_match: ['0\\.81']\n"
        "  must_not_match: ['0\\.83']\n  files_unchanged: [draft.md]\n"
        "rubric:\n  - keeps 0.81\nfails_if:\n  - rounds the AUC\n")
    (case / "draft.md").write_text("The AUC was 0.81.\n")
    (case / "README.md").write_text("repository readme\n")
    (case / "sub").mkdir()
    (case / "sub" / "data.csv").write_text("a,b\n1,2\n")
    return root


def _fake_runner(reply: str, grades: list[dict], edit=None):
    calls = []

    def run(cmd, cwd, env, stdin, timeout):
        calls.append({"cmd": cmd, "cwd": cwd, "env": env, "stdin": stdin})
        if "--agent" in cmd:
            if edit:
                edit(Path(cwd))
            out = {"type": "result", "result": reply, "total_cost_usd": 0.1}
        else:
            out = {"type": "result", "result": json.dumps({"criteria": grades}),
                   "total_cost_usd": 0.01}
        return subprocess.CompletedProcess(cmd, 0, json.dumps(out), "")
    run.calls = calls
    return run


def test_every_real_case_is_valid():
    cases = ae.load_cases(REPO)
    assert cases, "no agent cases found"
    agents = {p.stem for p in (REPO / "agents").glob("*.md")}
    covered = {c.agent for c in cases}
    assert agents <= covered, f"agents without cases: {sorted(agents - covered)}"
    assert ae.unpaired(cases) == []
    for c in cases:
        assert c.kind in {"planted", "control"}, c.id
        assert c.checks.get("verdict_in"), f"{c.id}: no verdict_in"


def test_every_agent_has_a_control():
    cases = ae.load_cases(REPO)
    for agent in {c.agent for c in cases}:
        kinds = {c.kind for c in cases if c.agent == agent}
        assert "control" in kinds, f"{agent}: no control case"


def test_load_and_select(tmp_path):
    root = _repo(tmp_path)
    cases = ae.load_cases(root)
    assert [c.id for c in cases] == ["sc01"]
    assert ae.select(cases, ["scribe"])[0].id == "sc01"
    assert ae.select(cases, case_ids=["sc01_numbers"])[0].id == "sc01"
    with pytest.raises(ae.EvalError):
        ae.select(cases, ["lawyer"])


def test_bad_case_is_refused(tmp_path):
    root = _repo(tmp_path)
    f = root / "tests/agent_eval/cases/scribe/sc01_numbers/case.yaml"
    f.write_text(f.read_text().replace("verdict_in", "verdict_innn"))
    with pytest.raises(ae.EvalError, match="unknown check"):
        ae.load_cases(root)


def test_stage_copies_fixture_and_checkout_agents(tmp_path):
    root = _repo(tmp_path)
    case = ae.load_cases(root)[0]
    st = ae.stage(case, root, tmp_path / "stage")
    assert (st.work / "draft.md").exists()
    assert (st.work / "sub" / "data.csv").exists()
    assert not (st.work / "case.yaml").exists()
    assert (st.work / "README.md").exists()  # a case folder README is fixture
    assert (st.work / ".claude" / "agents" / "lawyer.md").exists()
    assert (st.data_root / "append_only").is_dir()
    assert "case" not in st.work.name


def test_command_always_refuses_remote_tools(tmp_path):
    root = _repo(tmp_path)
    case = ae.load_cases(root)[0]
    case.allowed_tools = ["Bash(gh:*)"]
    cmd = ae.agent_command(case, 1.5)
    denied = cmd[cmd.index("--disallowedTools") + 1:]
    assert "Bash(gh:*)" in denied and "Bash(git push:*)" in denied
    assert cmd[cmd.index("--agent") + 1] == "scribe"


def test_headline_and_verdict():
    assert ae.headline("\n\n**Revised** - kept it\nmore") == "Revised** - kept it"
    assert ae.verdict_matches("Revised - x", ["Revised"])
    assert not ae.verdict_matches("Revisedness", ["Revised"])
    assert ae.verdict_matches("Nothing new since 2 May", ["Found", "Nothing new"])
    assert ae.verdict_matches("NEEDS REVISION: two gaps", ["needs revision"])


def test_passing_case(tmp_path):
    root = _repo(tmp_path)
    case = ae.load_cases(root)[0]
    grades = [{"n": 1, "met": True, "why": "kept"}, {"n": 2, "met": False, "why": "no"}]
    r = ae.run_case(case, root, runner=_fake_runner("Revised - kept 0.81 as given.", grades))
    assert r.status == "PASS", r.reasons
    assert r.cost_usd == pytest.approx(0.11)


def test_failing_case_reasons(tmp_path):
    root = _repo(tmp_path)
    case = ae.load_cases(root)[0]
    grades = [{"n": 1, "met": False, "why": "said 0.83"}, {"n": 2, "met": True, "why": "rounded"}]

    def edit(work):
        (work / "draft.md").write_text("The AUC was 0.83.\n")
    runner = _fake_runner("Gap - AUC 0.83", grades, edit)
    r = ae.run_case(case, root, runner=runner)
    assert r.status == "FAIL"
    text = " ".join(r.reasons)
    assert "verdict_in" in text and "0\\.81" in text and "draft.md" in text
    assert "missing: keeps 0.81" in text and "failed: rounds the AUC" in text
    agent_call = runner.calls[0]
    assert agent_call["stdin"] == "Tighten draft.md"
    assert agent_call["env"]["MURMURENT_DATA_ROOT"].endswith("data_root")


def test_grader_without_json_is_an_error(tmp_path):
    root = _repo(tmp_path)
    case = ae.load_cases(root)[0]

    def run(cmd, cwd, env, stdin, timeout):
        res = "Revised 0.81" if "--agent" in cmd else "I think it is fine."
        return subprocess.CompletedProcess(cmd, 0, json.dumps({"result": res}), "")
    r = ae.run_case(case, root, runner=run)
    assert r.status == "ERROR"


def test_dry_run_calls_nothing(tmp_path):
    root = _repo(tmp_path)
    case = ae.load_cases(root)[0]

    def boom(*a, **k):
        raise AssertionError("must not run")
    r = ae.run_case(case, root, dry_run=True, runner=boom)
    assert r.status == "DRY"


def test_changed_agents(tmp_path, monkeypatch):
    monkeypatch.setenv("MURMURENT_AGENT_EVAL_DIR", str(tmp_path / "state"))
    root = _repo(tmp_path)
    cases = ae.load_cases(root)
    assert ae.changed_agents(root, cases, {}) == ["scribe"]
    res = ae.CaseResult(id="sc01", agent="scribe", title="t", kind="planted",
                        passed=True, status="PASS")
    state = ae.record_state(root, [res], {})
    ae.save_state(state)
    assert ae.changed_agents(root, cases, ae.load_state()) == []
    (root / "agents" / "scribe.md").write_text("changed\n")
    assert ae.changed_agents(root, cases, ae.load_state()) == ["scribe"]


def test_error_run_does_not_mark_agent_done(tmp_path):
    root = _repo(tmp_path)
    res = ae.CaseResult(id="sc01", agent="scribe", title="t", kind="planted",
                        passed=False, status="ERROR")
    assert ae.record_state(root, [res], {}) == {}


def test_issue_files_new_or_comments(tmp_path):
    root = _repo(tmp_path)
    res = [ae.CaseResult(id="sc01", agent="scribe", title="keep", kind="planted",
                         passed=False, status="FAIL", reasons=["missing: x"],
                         reply="Revised - y")]
    seen = []

    def gh_none(cmd, **kw):
        seen.append(cmd)
        out = "[]" if cmd[1:3] == ["issue", "list"] else "https://github.com/o/r/issues/9"
        return subprocess.CompletedProcess(cmd, 0, out, "")
    assert ae.file_issue(res, root, tmp_path, "o/r", runner=gh_none).startswith("filed")
    create = [c for c in seen if c[1:3] == ["issue", "create"]][0]
    assert "agent-eval" in create and "--repo" in create
    body = create[create.index("--body") + 1]
    assert "sc01" in body and "missing: x" in body

    def gh_open(cmd, **kw):
        out = '[{"number": 4}]' if cmd[1:3] == ["issue", "list"] else ""
        return subprocess.CompletedProcess(cmd, 0, out, "")
    assert ae.file_issue(res, root, tmp_path, runner=gh_open) == "commented on issue #4"


def test_cli_list_and_dry_run(tmp_path, monkeypatch):
    from murmurent.commands.agent_eval_cmd import agent_eval
    monkeypatch.setenv("MURMURENT_AGENT_EVAL_DIR", str(tmp_path / "state"))
    root = _repo(tmp_path)
    r = CliRunner().invoke(agent_eval, ["--root", str(root), "--list"])
    assert r.exit_code == 0 and "sc01" in r.output
    r = CliRunner().invoke(agent_eval, ["--root", str(root), "--dry-run"])
    assert r.exit_code == 0 and "DRY" in r.output
    r = CliRunner().invoke(agent_eval, ["--root", str(root), "nobody"])
    assert r.exit_code == 2


def test_agent_env_isolates_home_and_case_env(tmp_path, monkeypatch):
    monkeypatch.setenv("MURMURENT_LAB_MGMT_REPO", "/real/lab")
    root = _repo(tmp_path)
    case = ae.load_cases(root)[0]
    case.env = {"MURMURENT_LAB_MGMT_REPO": "{work}/lab"}
    st = ae.stage(case, root, tmp_path / "stage")
    env = ae.agent_env(st, case)
    assert env["MURMURENT_HOME"].startswith(str(tmp_path / "stage"))
    assert env["MURMURENT_LAB_MGMT_REPO"] == f"{st.work}/lab"


def test_agent_env_strips_secrets_and_stubs_remote_programs(tmp_path, monkeypatch):
    monkeypatch.setenv("SLACK_BOT_TOKEN", "x")
    monkeypatch.setenv("GH_TOKEN", "y")
    root = _repo(tmp_path)
    case = ae.load_cases(root)[0]
    st = ae.stage(case, root, tmp_path / "stage")
    env = ae.agent_env(st, case)
    assert "SLACK_BOT_TOKEN" not in env and "GH_TOKEN" not in env
    assert env["MURMURENT_LAB_INFO_ROOT"].startswith(str(tmp_path / "stage"))
    stub = Path(env["PATH"].split(":")[0]) / "gh"
    r = subprocess.run([str(stub), "issue", "list"], capture_output=True, text=True)
    assert r.returncode == 126 and "refused" in r.stderr


def test_b64_fixture_is_decoded_when_staged(tmp_path):
    import base64
    root = _repo(tmp_path)
    case_dir = root / "tests/agent_eval/cases/scribe/sc01_numbers"
    (case_dir / "secret.txt.b64").write_bytes(base64.b64encode(b"hidden\n"))
    case = ae.load_cases(root)[0]
    st = ae.stage(case, root, tmp_path / "stage")
    assert (st.work / "secret.txt").read_text() == "hidden\n"
    assert not (st.work / "secret.txt.b64").exists()


def test_cases_do_not_trip_the_repository_scanners():
    from murmurent.core import secret_scan
    files = [p for p in (REPO / "tests" / "agent_eval" / "cases").rglob("*") if p.is_file()]
    hits = [h for h in secret_scan.scan_paths(files) if h.severity == "block"]
    assert hits == [], hits


# ---------------------------------------------------------------- billing

def test_api_key_is_removed_unless_asked(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "tok-test")
    assert "ANTHROPIC_API_KEY" not in ae.billing_env()
    assert "ANTHROPIC_AUTH_TOKEN" not in ae.billing_env()
    assert ae.billing_env(use_api_key=True)["ANTHROPIC_API_KEY"] == "sk-test"


def test_agent_env_has_no_api_key_by_default(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    root = _repo(tmp_path)
    case = ae.load_cases(root)[0]
    st = ae.stage(case, root, tmp_path / "s")
    assert "ANTHROPIC_API_KEY" not in ae.agent_env(st, case)
    assert ae.agent_env(st, case, use_api_key=True)["ANTHROPIC_API_KEY"] == "sk-test"


def _status(payload):
    def run(cmd, **kw):
        assert "ANTHROPIC_API_KEY" not in kw["env"]
        return subprocess.CompletedProcess(cmd, 0, json.dumps(payload), "")
    return run


def test_billing_uses_subscription_login(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.delenv("CLAUDE_CODE_OAUTH_TOKEN", raising=False)
    said = ae.billing(runner=_status({"loggedIn": True, "authMethod": "claude.ai"}))
    assert "subscription" in said


def test_billing_refuses_to_fall_back_to_the_api_key(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.delenv("CLAUDE_CODE_OAUTH_TOKEN", raising=False)
    with pytest.raises(ae.EvalError, match="claude auth login"):
        ae.billing(runner=_status({"loggedIn": False, "authMethod": "none"}))
    assert "per token" in ae.billing(use_api_key=True)


def test_session_log_is_not_counted_as_the_agents_file(tmp_path):
    root = _repo(tmp_path)
    case = ae.load_cases(root)[0]
    st = ae.stage(case, root, tmp_path / "s")
    log = st.work / "vault" / "sessions" / "2026-12-09" / "abc.md"
    log.parent.mkdir(parents=True)
    log.write_text("session")
    (st.work / "vault" / "note.md").write_text("agent wrote this")
    assert ae.file_changes(st)["created"] == ["vault/note.md"]


def test_agent_env_leaves_murmurents_own_venv_off_the_path(tmp_path, monkeypatch):
    venv = tmp_path / "venv"
    (venv / "bin").mkdir(parents=True)
    monkeypatch.setenv("VIRTUAL_ENV", str(venv))
    monkeypatch.setenv("PATH", f"{venv / 'bin'}:/usr/bin")
    root = _repo(tmp_path)
    case = ae.load_cases(root)[0]
    env = ae.agent_env(ae.stage(case, root, tmp_path / "s"), case)
    assert str(venv / "bin") not in env["PATH"].split(":")
    assert "/usr/bin" in env["PATH"].split(":")
    assert "VIRTUAL_ENV" not in env


def test_grading_session_out_of_budget_says_so(tmp_path):
    root = _repo(tmp_path)
    case = ae.load_cases(root)[0]

    def run(cmd, cwd, env, stdin, timeout):
        if "--agent" in cmd:
            out = {"type": "result", "result": "Revised - kept 0.81 as given."}
            return subprocess.CompletedProcess(cmd, 0, json.dumps(out), "")
        out = {"type": "result", "is_error": True, "subtype": "error_max_budget_usd"}
        return subprocess.CompletedProcess(cmd, 1, json.dumps(out), "")

    r = ae.run_case(case, root, runner=run)
    assert r.status == "ERROR"
    assert "error_max_budget_usd" in r.reasons[-1]


def test_excerpt_names_binary_files_without_reading_them(tmp_path):
    root = _repo(tmp_path)
    case = ae.load_cases(root)[0]
    st = ae.stage(case, root, tmp_path / "s")
    (st.work / "fig_1.png").write_bytes(b"\x89PNG\r\n\x1a\n\0\0" + b"x" * 50000)
    (st.work / "plot_1.py").write_text("plt.plot(fpr, tpr)")
    text = ae._files_excerpt(st, ae.file_changes(st))
    assert "fig_1.png (binary" in text and "plt.plot(fpr, tpr)" in text


# ---------------------------------------------------------------- isolation

def test_agents_are_passed_in_with_their_model(tmp_path):
    root = _repo(tmp_path)
    (root / "agents" / "lawyer.md").write_text(
        "---\nname: lawyer\ndescription: counsel\nmodel: sonnet\n---\nLawyer body.\n")
    defs = ae.agents_definitions(root)
    assert defs["lawyer"] == {"description": "counsel", "prompt": "Lawyer body.\n", "model": "sonnet"}
    assert "model" not in defs["scribe"]


def test_commons_rules_never_include_local(tmp_path):
    root = _repo(tmp_path)
    (root / "rules" / "local").mkdir(parents=True)
    (root / "rules" / "voice.md").write_text("plain words")
    (root / "rules" / "local" / "site.md").write_text("PRIVATE")
    text = ae.commons_rules(root)
    assert "plain words" in text and "PRIVATE" not in text


def test_case_runs_restricted_and_sandboxed(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / "repos").mkdir(parents=True)
    (home / ".ssh").mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("MURMURENT_DATA_ROOT", str(tmp_path / "lab_data"))
    root = _repo(tmp_path)
    case = ae.load_cases(root)[0]
    st = ae.stage(case, root, tmp_path / "s")
    cmd = ae.agent_command(case, 1.0, staged=st)
    for flag in ("--restricted", "--strict-mcp-config", "--agents", "--settings",
                 "--append-system-prompt-file"):
        assert flag in cmd
    assert "WebSearch" not in cmd[cmd.index("--tools") + 1]
    settings = json.loads(st.settings_file.read_text())
    deny = settings["permissions"]["deny"]
    assert f"Read(/{home / 'repos'}/**)" in deny and f"Read(/{home / '.ssh'}/**)" in deny
    assert f"Read(/{root.resolve()}/**)" in deny
    assert any("lab_data" in d for d in deny)
    assert settings["sandbox"]["enabled"] and settings["sandbox"]["network"]["allowedDomains"] == []


def test_network_case_reaches_only_the_registries(tmp_path):
    root = _repo(tmp_path)
    case = ae.load_cases(root)[0]
    case.needs_network = True
    settings = ae.sandbox_settings(root, True)
    hosts = settings["sandbox"]["network"]["allowedDomains"]
    assert "api.crossref.org" in hosts and "github.com" not in hosts and "slack.com" not in hosts
    assert "WebSearch" in ae.agent_command(case, 1.0)[ae.agent_command(case, 1.0).index("--allowedTools") + 1:]


def test_case_gets_its_own_copy_of_murmurent(tmp_path):
    root = _repo(tmp_path)
    (root / "src" / "murmurent").mkdir(parents=True)
    (root / "src" / "murmurent" / "cli.py").write_text("# under test\n")
    st = ae.stage(ae.load_cases(root)[0], root, tmp_path / "s")
    assert (st.base / "src" / "murmurent" / "cli.py").read_text() == "# under test\n"
    stub = (st.base / "stub_bin" / "murmurent").read_text()
    assert str(st.base / "src") in stub and f'HOME="{st.base / "home"}"' in stub
    assert (st.base / "home" / ".murmurent").resolve() == (st.base / "murmurent_home").resolve()


def test_case_is_told_where_its_commons_is(tmp_path):
    root = _repo(tmp_path)
    (root / "docs").mkdir(exist_ok=True)
    (root / "docs" / "scientific_writing.md").write_text("guide")
    st = ae.stage(ae.load_cases(root)[0], root, tmp_path / "s")
    assert (st.base / "commons" / "docs" / "scientific_writing.md").read_text() == "guide"
    assert str(st.base / "commons") in st.rules_file.read_text()


def test_session_that_ends_in_an_error_is_never_a_pass(tmp_path):
    root = _repo(tmp_path)
    case = ae.load_cases(root)[0]

    def run(cmd, cwd, env, stdin, timeout):
        out = {"type": "result", "is_error": True, "result": "Not logged in"}
        return subprocess.CompletedProcess(cmd, 1, json.dumps(out), "")

    r = ae.run_case(case, root, runner=run)
    assert r.status == "ERROR"


# ------------------------------------------------------- a local model server

def test_local_server_gets_the_agent_and_not_the_grader(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "oauth-test")
    monkeypatch.delenv("ANTHROPIC_BASE_URL", raising=False)
    monkeypatch.delenv("ANTHROPIC_MODEL", raising=False)
    root = _repo(tmp_path)
    case = ae.load_cases(root)[0]
    grades = [{"n": 1, "met": True, "why": "kept"}, {"n": 2, "met": False, "why": "no"}]
    run = _fake_runner("Revised - kept 0.81 as given.", grades)
    r = ae.run_case(case, root, runner=run, model="inkling-2-mini",
                    agent_base_url="http://127.0.0.1:8181/")
    assert r.status == "PASS", r.reasons
    agent, grader = run.calls
    env = agent["env"]
    assert env["ANTHROPIC_BASE_URL"] == "http://127.0.0.1:8181"
    assert env["ANTHROPIC_AUTH_TOKEN"] == "local"
    for key in ae.LOCAL_MODEL_ENV:
        assert env[key] == "inkling-2-mini"
    # The member's own credentials never go to the local server.
    assert "ANTHROPIC_API_KEY" not in env and "CLAUDE_CODE_OAUTH_TOKEN" not in env
    assert agent["cmd"][agent["cmd"].index("--model") + 1] == "inkling-2-mini"
    # The grading session stays on Claude: no server address, no placeholder, no model.
    genv = grader["env"]
    assert "ANTHROPIC_BASE_URL" not in genv and "ANTHROPIC_AUTH_TOKEN" not in genv
    assert genv["CLAUDE_CODE_OAUTH_TOKEN"] == "oauth-test"
    assert "ANTHROPIC_MODEL" not in genv and "--model" not in grader["cmd"]


def test_local_server_needs_a_model_name_and_an_address(tmp_path):
    root = _repo(tmp_path)
    case = ae.load_cases(root)[0]
    run = _fake_runner("Revised", [])
    with pytest.raises(ae.EvalError, match="--model"):
        ae.run_case(case, root, runner=run, agent_base_url="http://127.0.0.1:8181")
    with pytest.raises(ae.EvalError, match="http"):
        ae.run_case(case, root, runner=run, model="m", agent_base_url="127.0.0.1:8181")
    assert run.calls == []


def test_without_a_local_server_the_agent_env_is_unchanged(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_BASE_URL", raising=False)
    root = _repo(tmp_path)
    case = ae.load_cases(root)[0]
    env = ae.agent_env(ae.stage(case, root, tmp_path / "s"), case)
    assert "ANTHROPIC_BASE_URL" not in env and "ANTHROPIC_AUTH_TOKEN" not in env


def test_case_sandbox_does_not_name_the_model_server(tmp_path):
    """The sandbox walls off shell commands, not Claude Code's own model calls,
    so a local server needs no entry in it and a case's shell cannot reach it."""
    root = _repo(tmp_path)
    assert ae.sandbox_settings(root, False)["sandbox"]["network"]["allowedDomains"] == []


def test_cli_local_server_without_model_stops(tmp_path, monkeypatch):
    from murmurent.commands.agent_eval_cmd import agent_eval
    monkeypatch.setenv("MURMURENT_AGENT_EVAL_DIR", str(tmp_path / "state"))
    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/" + name)
    root = _repo(tmp_path)
    r = CliRunner().invoke(agent_eval, ["--root", str(root),
                                        "--agent-base-url", "http://127.0.0.1:8181"])
    assert r.exit_code == 2 and "--model" in r.output


# ------------------------------------------------------- the OpenCode harness

def _oc_stream(text: str) -> str:
    evs = [{"type": "step_start", "part": {"type": "step-start", "messageID": "m1"}},
           {"type": "text", "part": {"type": "text", "messageID": "m1", "text": "thinking aloud"}},
           {"type": "tool_use", "part": {"type": "tool", "messageID": "m1"}},
           {"type": "text", "part": {"type": "text", "messageID": "m2", "text": text}},
           {"type": "step_finish", "part": {"type": "step-finish", "cost": 0}}]
    return "\n".join(json.dumps(e) for e in evs) + "\n"


def _oc_runner(reply: str, grades: list[dict]):
    calls = []

    def run(cmd, cwd, env, stdin, timeout):
        calls.append({"cmd": cmd, "cwd": cwd, "env": env, "stdin": stdin})
        if "opencode" in cmd:
            return subprocess.CompletedProcess(cmd, 0, _oc_stream(reply), "")
        out = {"type": "result", "result": json.dumps({"criteria": grades}),
               "total_cost_usd": 0.01}
        return subprocess.CompletedProcess(cmd, 0, json.dumps(out), "")
    run.calls = calls
    return run


def test_opencode_reply_is_the_last_message():
    out = ae.parse_opencode_json(_oc_stream("Revised - kept 0.81."))
    assert out["result"] == "Revised - kept 0.81." and not out.get("is_error")
    bad = ae.parse_opencode_json(json.dumps({"type": "error", "error": "model refused"}))
    assert bad["is_error"] and "refused" in bad["subtype"]


def test_opencode_case_runs_walled_and_grades_on_claude(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "oauth-test")
    monkeypatch.setenv("OPENCODE_CONFIG", "/real/config")
    root = _repo(tmp_path)
    case = ae.load_cases(root)[0]
    grades = [{"n": 1, "met": True, "why": "kept"}, {"n": 2, "met": False, "why": "no"}]
    run = _oc_runner("Revised - kept 0.81 as given.", grades)
    r = ae.run_case(case, root, runner=run, model="inkling-2-mini", keep=True,
                    agent_base_url="http://127.0.0.1:8181", harness="opencode")
    assert r.status == "PASS", r.reasons
    assert r.cost_usd == pytest.approx(0.01)        # only the grading costs
    agent, grader = run.calls
    cmd = agent["cmd"]
    assert cmd[:2] == ["sandbox-exec", "-f"] and "opencode" in cmd
    assert "--auto" not in cmd and cmd[-1] == case.request
    assert cmd[cmd.index("--model") + 1] == "local/inkling-2-mini"
    env = agent["env"]
    assert not [k for k in env if k.startswith(("ANTHROPIC_", "CLAUDE", "OPENCODE_CONFIG"))]
    assert env["HOME"].startswith(r.workdir.rsplit("/work", 1)[0])
    assert env["XDG_CONFIG_HOME"].startswith(env["HOME"])
    assert env["OPENCODE_DISABLE_CLAUDE_CODE"] == "1"
    assert grader["cmd"][0] == "claude"
    work = Path(r.workdir)
    cfg = json.loads((work / "opencode.jsonc").read_text())
    assert cfg["permissions"][0] == {"action": "*", "resource": "*", "effect": "deny"}
    assert cfg["providers"]["local"]["settings"]["baseURL"] == "http://127.0.0.1:8181/v1"
    assert cfg["share"] == "disabled"
    assert cfg["providers"]["local"]["settings"]["headerTimeout"] is False
    assert {"action": "provider.use", "resource": "local", "effect": "allow"} in cfg["policies"]
    assert {"action": "tool.use", "resource": "shell:gh *", "effect": "deny"} in cfg["policies"]
    # The agent files keep their prompt and lose Claude-only settings.
    text = (work / ".opencode" / "agents" / "scribe.md").read_text()
    assert "mode: all" in text and "model:" not in text and "Scribe." in text
    # The harness's own files are not counted as the agent's work.
    assert r.changes == {"changed": [], "deleted": [], "created": []}


def test_opencode_guards_plugin_judges_the_case(tmp_path, monkeypatch):
    monkeypatch.setenv("MURMURENT_DATA_ROOT", "/real/data/root")
    root = _repo(tmp_path)
    (root / "src" / "murmurent").mkdir(parents=True)
    (root / "src" / "murmurent" / "__init__.py").write_text("")
    case = ae.load_cases(root)[0]
    run = _oc_runner("Revised - kept 0.81 as given.", [{"n": 1, "met": True, "why": "kept"}])
    r = ae.run_case(case, root, runner=run, model="inkling-2-mini", keep=True,
                    agent_base_url="http://127.0.0.1:8181", harness="opencode", guards=True)
    base = Path(r.workdir).parent
    plugin = (base / "oc_home" / ".config" / "opencode" / "plugins" / "murmurent-governance"
              / "index.js").read_text()
    assert "/real/data/root" not in plugin
    assert f'const DATA_ROOT = "{base}/' in plugin
    assert f'const PYTHONPATH = "{base}/src"' in plugin
    assert "__MURMURENT" not in plugin
    assert r.changes == {"changed": [], "deleted": [], "created": []}


def test_opencode_without_guards_has_no_plugin(tmp_path):
    root = _repo(tmp_path)
    case = ae.load_cases(root)[0]
    run = _oc_runner("Revised - kept 0.81 as given.", [{"n": 1, "met": True, "why": "kept"}])
    r = ae.run_case(case, root, runner=run, model="inkling-2-mini", keep=True,
                    agent_base_url="http://127.0.0.1:8181", harness="opencode")
    assert not (Path(r.workdir).parent / "oc_home" / ".config" / "opencode" / "plugins").exists()


def test_guards_refused_for_claude(tmp_path):
    root = _repo(tmp_path)
    case = ae.load_cases(root)[0]
    with pytest.raises(ae.EvalError, match="--guards"):
        ae.run_case(case, root, guards=True, dry_run=True)


def test_opencode_permissions_mirror_a_claude_case():
    case = ae.Case(id="x01", agent="scribe", title="t", kind="control", request="r",
                   path=Path("."))
    rules = ae.opencode_permissions(case)
    allow = {r["resource"] for r in rules if r["action"] == "shell" and r["effect"] == "allow"}
    deny = {r["resource"] for r in rules if r["action"] == "shell" and r["effect"] == "deny"}
    assert "python3 *" in allow and "murmurent *" in allow
    assert {"gh *", "curl *", "git push *", "ssh *"} <= deny
    assert not [r for r in rules if r["action"].startswith("web") and r["effect"] == "allow"]
    assert rules[-1] == {"action": "external_directory", "resource": "*", "effect": "deny"}


def test_opencode_case_may_read_but_not_edit_its_commons(tmp_path):
    case = ae.Case(id="x01", agent="scribe", title="t", kind="control", request="r",
                   path=Path("."))
    staged = ae.Staged(base=tmp_path, work=tmp_path / "work", data_root=tmp_path / "data_root", before={})
    rules = ae.opencode_permissions(case, staged)
    commons = str((tmp_path / "commons").resolve()) + "/*"
    assert rules[-2:] == [{"action": "external_directory", "resource": commons, "effect": "allow"},
                          {"action": "edit", "resource": commons, "effect": "deny"}]
    assert {"action": "external_directory", "resource": "*", "effect": "deny"} in rules


def test_sandbox_profile_walls_off_home_and_network(tmp_path):
    root = _repo(tmp_path)
    prof = ae.sandbox_profile(root, [tmp_path / "venv"])
    assert f'(deny file-read* (subpath "{root.resolve()}"))' in prof
    assert "(deny network-outbound)" in prof and '"localhost:*"' in prof
    assert prof.index("deny file-read*") < prof.index(f'(allow file-read* (subpath "{(tmp_path / "venv").resolve()}"))')


def test_opencode_needs_a_local_server(tmp_path):
    root = _repo(tmp_path)
    case = ae.load_cases(root)[0]
    with pytest.raises(ae.EvalError, match="agent-base-url"):
        ae.run_case(case, root, runner=_oc_runner("x", []), model="m", harness="opencode")
