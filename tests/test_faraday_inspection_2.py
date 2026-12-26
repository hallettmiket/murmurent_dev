"""
Purpose: The defects the inspector found on 21 December 2026 in the short
         rules, the several-model connector and the comparison of runs, each
         held fixed; and that a Claude Code case is never run unsealed on Linux.
Author:  Mike Hallett
Date:    2026-12-21
Input:   Throwaway folders and stand-in settings.
Output:  Pass or fail.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from murmurent.core import agent_eval as ae
from murmurent.core import agent_eval_compare as cmp
from murmurent.core import model_bridge as mb
from murmurent.core import rule_sets as rs


@pytest.fixture()
def runs(tmp_path, monkeypatch):
    base = tmp_path / "agent_eval"
    monkeypatch.setenv("MURMURENT_AGENT_EVAL_DIR", str(base))

    def make(name: str, statuses: dict[str, str], label: str) -> Path:
        d = base / name
        d.mkdir(parents=True)
        for cid, status in statuses.items():
            (d / f"{cid}.json").write_text(json.dumps({"id": cid, "agent": "scribe", "title": cid,
                                                         "status": status}))
        (d / cmp.RUN_FILE).write_text(json.dumps({"label": label}))
        return d
    return make


def test_runs_started_in_the_same_second_get_a_folder_each(tmp_path, monkeypatch):
    monkeypatch.setenv("MURMURENT_AGENT_EVAL_DIR", str(tmp_path / "agent_eval"))
    made = [ae.new_run_dir() for _ in range(4)]
    assert len({d.name for d in made}) == 4
    assert all(d.is_dir() for d in made)
    assert all(cmp._RUN_NAME.match(d.name) for d in made)     # each can be listed and compared


def test_a_run_that_graded_nothing_is_not_counted_as_a_run(runs):
    for n in (1, 2, 3):
        runs(f"2026-12-01-00000{n}", {"sc01": "PASS"}, "old")
    runs("2026-12-02-000001", {"sc01": "PASS"}, "new")
    runs("2026-12-02-000002", {"sc01": "FAIL"}, "new")
    runs("2026-12-02-000003", {}, "new")                      # stopped at its first case
    runs("2026-12-02-000004", {"sc01": "ERROR"}, "new")       # ran, and graded nothing
    text = cmp.compare_text("old", "new")
    assert "fewer than three runs" in text
    assert "2 run(s), and 2 that graded nothing" in text
    assert cmp.compare("old", "new")["graded_runs"] == {"base": 3, "new": 2}


def test_a_label_ending_in_a_newline_is_refused():
    with pytest.raises(cmp.CompareError):
        cmp.check_label("qwen4\n")
    assert cmp.check_label("qwen4") == "qwen4"


def test_a_record_whose_id_is_not_text_is_left_out(runs):
    d = runs("2026-12-03-000001", {"sc01": "PASS"}, "x")
    (d / "odd.json").write_text(json.dumps({"id": ["sc01"], "status": "PASS"}))
    assert [r["id"] for r in cmp.case_records(d)] == ["sc01"]


def _commons(tmp_path: Path) -> Path:
    c = tmp_path / "commons"
    (c / "rules" / rs.SHORT_DIR).mkdir(parents=True)
    (c / "rules" / "voice.md").write_text("# voice\n")
    (c / "agents").mkdir()
    (c / "agents" / "oracle.md").write_text("---\nname: oracle\ndescription: memory\n---\nBody\n")
    return c


def test_a_short_list_that_is_not_utf8_is_a_reason_not_a_crash(tmp_path):
    c = _commons(tmp_path)
    (c / "rules" / rs.SHORT_DIR / rs.KEEP_FILE).write_bytes(b"keep: [voice.md]  # caf\xe9\n")
    with pytest.raises(rs.RuleSetError, match="cannot be read"):
        rs.short_rules(c)


def test_a_broken_machine_file_is_a_reason_not_a_crash(tmp_path, monkeypatch):
    from murmurent.core import repo

    f = tmp_path / "machine.yaml"
    f.write_text(": not yaml [")
    monkeypatch.setattr(repo, "MACHINE_SETTINGS_FILE", f)
    with pytest.raises(rs.RuleSetError, match="cannot be read"):
        rs.set_machine_choice(rs.SHORT)
    assert f.read_text() == ": not yaml ["                   # and the file is left as it was


def test_an_install_stopped_by_a_bad_list_does_not_report_success(tmp_path, monkeypatch):
    from murmurent.cli import cli
    from murmurent.core import commons as commons_mod

    c = _commons(tmp_path)
    (c / "rules" / rs.SHORT_DIR / rs.KEEP_FILE).write_text("keep: [nothing.md]\n")
    monkeypatch.setattr(commons_mod, "commons_root", lambda: c)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    res = CliRunner().invoke(cli, ["install", "--harness", "opencode", "--short-rules"])
    assert "nothing was written" in res.output
    assert res.exit_code == 1


def test_a_new_first_socket_stops_the_connector_that_held_the_old_one(tmp_path, monkeypatch):
    home = tmp_path / "home"
    old = mb.configure("/tmp/a.sock", home)
    stopped = []
    monkeypatch.setattr(mb, "running", lambda s, timeout=2.0: s.port == old.port)
    monkeypatch.setattr(mb, "stop", lambda h=None: stopped.append(h) or True)
    monkeypatch.setattr(mb, "port_open", lambda port, timeout=0.5: False)
    new = mb.configure("/tmp/b.sock", home, routes={"m1": "/tmp/b.sock", "m2": "/tmp/a.sock"})
    assert stopped == [home]
    assert new.token != old.token and new.socket == "/tmp/b.sock"


def test_one_server_that_lists_a_model_twice_is_one_model(tmp_path, monkeypatch):
    from murmurent.core.harness_opencode import OpenCodeProfile

    c = _commons(tmp_path)
    monkeypatch.setattr(mb, "served_models",
                        lambda socket_path="", url="", **kw: [{"id": "qwen-test"}, {"id": "qwen-test"}])
    home = tmp_path / "home"
    report = OpenCodeProfile().install(home, c, model_socket="/tmp/one.sock")
    assert not any("offered at both" in s for s in report.skipped)
    data = json.loads((home / ".config" / "opencode" / "opencode.json").read_text())
    assert list(data["providers"]["lab"]["models"]) == ["qwen-test"]
    assert mb.load(home).routes == {}


def _a_case() -> tuple[ae.Case, Path]:
    root = ae.find_root(Path(__file__).resolve().parent)
    return next(c for c in ae.load_cases(root) if c.id == "sc01"), root


def test_a_claude_case_is_not_run_unsealed_on_linux(monkeypatch):
    case, root = _a_case()
    monkeypatch.setattr(ae, "linux_box", lambda: True)
    monkeypatch.setattr(ae, "claude_sandbox_missing", lambda: "socat is not installed")
    with pytest.raises(ae.EvalError, match="sandbox or not at all"):
        ae.run_case(case, root)


def test_the_sandbox_check_names_what_is_missing(monkeypatch):
    monkeypatch.setattr(ae.shutil, "which", lambda name: None if name == "socat" else f"/usr/bin/{name}")
    assert ae.claude_sandbox_missing() == "socat is not installed"
    monkeypatch.setattr(ae.shutil, "which", lambda name: None)
    assert ae.claude_sandbox_missing() == "bwrap and socat are not installed"


# ------------------------------------------------ the security guard's review


def test_a_connector_too_busy_to_answer_is_still_stopped(tmp_path, monkeypatch):
    home = tmp_path / "home"
    old = mb.configure("/tmp/a.sock", home)
    stopped = []
    opened = iter([True, True, False, False, False])           # held, then gone once stopped
    monkeypatch.setattr(mb, "running", lambda s, timeout=2.0: False)      # busy: it cannot prove itself
    monkeypatch.setattr(mb, "port_open", lambda port, timeout=0.5: port == old.port and next(opened, False))
    monkeypatch.setattr(mb, "stop", lambda h=None: stopped.append(h) or True)
    new = mb.configure("/tmp/b.sock", home)
    assert stopped == [home] and new.token != old.token


def test_run_records_are_kept_to_this_account(tmp_path, monkeypatch):
    import stat

    base = tmp_path / "agent_eval"
    base.mkdir(mode=0o755)
    monkeypatch.setenv("MURMURENT_AGENT_EVAL_DIR", str(base))
    ae.new_run_dir()
    assert stat.S_IMODE(base.stat().st_mode) == 0o700


def test_a_run_stops_when_claude_says_its_sandbox_was_off(monkeypatch):
    import subprocess

    case, root = _a_case()

    def runner(cmd, cwd, env, stdin, timeout):
        return subprocess.CompletedProcess(cmd, 0, stdout="{}", stderr=(
            "Sandbox disabled: dependencies are missing\n  Commands will run WITHOUT sandboxing."))
    with pytest.raises(ae.EvalError, match="ran unsealed"):
        ae.run_case(case, root, runner=runner)


def test_a_stalled_session_is_described_by_its_repeated_call():
    ev = lambda cmd: json.dumps({"type": "tool_use", "part": {"type": "tool", "tool": "bash",   # noqa: E731
                                                              "state": {"input": {"command": cmd}}}})
    text = ae.opencode_activity("\n".join([ev("ls")] + [ev("python fit.py")] * 5))
    assert "the same call was made 5 times in a row" in text
    assert "times in a row" not in ae.opencode_activity("\n".join([ev("ls"), ev("pwd"), ev("ls")]))


# ------------------------------------------------------- named sets of cases


def test_the_model_trial_set_names_cases_that_exist_and_need_no_web():
    root = ae.find_root(Path(__file__).resolve().parent)
    cases = ae.load_cases(root)
    ids = ae.case_set(root, "model_trial", cases)
    by_id = {c.id: c for c in cases}
    assert len(ids) >= 8 and len(set(ids)) == len(ids)
    assert not [i for i in ids if by_id[i].needs_network]     # the sealed box has no network


@pytest.mark.parametrize("name", ["nope", "../cases", "", "a b"])
def test_an_unknown_set_is_refused_with_the_names_of_the_sets(name):
    root = ae.find_root(Path(__file__).resolve().parent)
    with pytest.raises(ae.EvalError, match="model_trial"):
        ae.case_set(root, name, ae.load_cases(root))


def test_a_set_that_names_a_missing_case_is_refused(tmp_path):
    (tmp_path / "tests" / "agent_eval" / "sets").mkdir(parents=True)
    (tmp_path / "tests" / "agent_eval" / "sets" / "x.yaml").write_text("cases: [zz99]\n")
    with pytest.raises(ae.EvalError, match="do not exist: zz99"):
        ae.case_set(tmp_path, "x", [])


def test_the_connector_reason_is_given_at_the_first_request_not_lost_at_start():
    from murmurent.core.harness_opencode import OpenCodeProfile

    text = OpenCodeProfile().plugin_text(python="/usr/bin/python3", data_root="/tmp/d", bridge="/tmp/b.json")
    start = text.index("startupWhy = ensureBridge()")
    hook = text.index('ctx.session.hook("model.request", checkBridge)')
    assert start < hook and "process.exit(1)" not in text[start:hook]     # the check is always set up
    assert "if (startupWhy) stopOpenCode(event, startupWhy)" in text


# ------------------------------------------------ the second inspection


def test_an_empty_set_name_is_refused_not_taken_as_every_case():
    from murmurent.cli import cli

    res = CliRunner().invoke(cli, ["agent", "eval", "--list", "--set", ""])
    assert res.exit_code == 2 and "no set of cases" in res.output


def test_a_claude_case_that_timed_out_unsealed_also_stops_the_run():
    import subprocess

    case, root = _a_case()

    def runner(cmd, cwd, env, stdin, timeout):
        raise subprocess.TimeoutExpired(cmd, timeout, output=b"", stderr=b"Commands will run WITHOUT sandboxing.")
    with pytest.raises(ae.EvalError, match="ran unsealed"):
        ae.run_case(case, root, runner=runner)


def test_an_event_of_an_unexpected_shape_is_passed_over():
    lines = [json.dumps({"type": "tool_use", "part": "text"}), json.dumps({"type": "x", "part": [1]}),
             json.dumps({"type": "tool_use", "part": {"type": "tool", "tool": "bash", "state": "odd"}})]
    assert "bash x1" in ae.opencode_activity("\n".join(lines))
