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
