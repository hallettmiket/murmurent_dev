"""Murmurent's own code is started so that a project cannot stand in for it.

Python looks for a module first in the folder a command is started in, and
in the folders ``PYTHONPATH`` names. A hook is started in the project folder
and a project's settings file can set variables for it, so a repository
holding a folder called ``murmurent`` would otherwise be run in place of the
installed guards. Every command murmurent writes carries ``SAFE_PYTHON``.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from murmurent.core import harness_claude_code as _cc
from murmurent.core.harness_policy import SAFE_ENV, SAFE_PYTHON

REPO = Path(__file__).resolve().parents[1]
MODULE_HOOKS = [reg for reg in _cc.HOOK_REGISTRATIONS if "module" in reg]


def _options_before_m(words: list[str]) -> list[str]:
    return words[1:words.index("-m")]


def test_the_options_leave_out_the_starting_folder_and_the_variables():
    assert SAFE_PYTHON == ("-E", "-P")
    # -E does not cover the variable that moves the member's own package folder.
    assert SAFE_ENV == {"PYTHONUSERBASE": ""}


@pytest.mark.parametrize("reg", MODULE_HOOKS, ids=lambda reg: reg["label"])
def test_every_hook_is_started_with_the_options(reg):
    command = _cc._resolve_command(reg)
    assert f"PYTHONUSERBASE= {sys.executable} " in command
    words = [w for w in command.split() if "=" not in w]
    assert words[0] == sys.executable
    assert _options_before_m(words) == list(SAFE_PYTHON)
    assert words[words.index("-m") + 1] == reg["module"]


def test_there_are_hooks_to_check():
    assert len(MODULE_HOOKS) >= 10


@pytest.mark.parametrize("name", sorted(_cc.MCP_REGISTRATIONS))
def test_every_server_is_started_with_the_options(name):
    spec = _cc.MCP_REGISTRATIONS[name]
    assert spec["args"][:3] == [*SAFE_PYTHON, "-m"] and spec["args"][3].startswith("murmurent.mcp.")
    assert spec["env"] == {"PYTHONUSERBASE": ""}


def test_the_servers_do_not_share_one_settings_table():
    tables = [spec["env"] for spec in _cc.MCP_REGISTRATIONS.values()]
    assert len({id(t) for t in tables}) == len(tables) and all(t is not SAFE_ENV for t in tables)


def test_the_logging_script_is_started_by_a_shell_that_reads_no_startup_file():
    """``bash -p`` ignores ``BASH_ENV``, a variable naming a file bash would
    otherwise run before the script."""
    scripts = [reg for reg in _cc.HOOK_REGISTRATIONS if "command" in reg]
    assert len(scripts) >= 3
    for reg in scripts:
        assert _cc._resolve_command(reg).startswith("bash -p /")


def test_a_reinstall_finds_the_logging_script_written_the_old_way():
    reg = next(r for r in _cc.HOOK_REGISTRATIONS if "command" in r)
    path = _cc._resolve_command(reg).split()[-1]
    old = {"matcher": reg.get("matcher"), "hooks": [{"type": "command", "command": f"bash {path}"}]}
    assert _cc._matches_existing(old, reg)


def test_a_reinstall_replaces_a_hook_written_the_old_way(tmp_path):
    reg = next(r for r in MODULE_HOOKS if r["module"] == "murmurent.hooks.raw_guard")
    old = {"matcher": reg.get("matcher"),
           "hooks": [{"type": "command", "command": f"{sys.executable} -m {reg['module']}", "name": reg["label"]}]}
    assert _cc._matches_existing(old, reg)
    unnamed = {"matcher": reg.get("matcher"),
               "hooks": [{"type": "command", "command": f"/old/python -m {reg['module']}"}]}
    assert _cc._matches_existing(unnamed, reg)


def test_the_antigravity_adapter_is_started_with_the_options():
    text = (REPO / "src/murmurent/core/harness_antigravity.py").read_text(encoding="utf-8")
    assert "{' '.join(SAFE_PYTHON)} -m murmurent.hooks.adapter" in text
    assert "for k, v in SAFE_ENV.items()" in text
    assert not re.search(r"sys\.executable\} -m murmurent", text)


def test_the_opencode_plugin_starts_the_guard_with_the_options():
    from murmurent.core.harness_opencode import OpenCodeProfile

    plugin = OpenCodeProfile().plugin_text(python="/opt/venv/bin/python", data_root="/data")
    assert 'PYTHONPATH ? ["-P"] : ["-E", "-P"]' in plugin
    assert '[...safe, "-m", "murmurent.hooks.adapter"' in plugin
    assert 'env.PYTHONUSERBASE = ""' in plugin


def test_the_vault_sync_worker_is_started_with_the_options(monkeypatch):
    from murmurent.hooks import vault_sync

    seen: list = []
    monkeypatch.setenv("PYTHONUSERBASE", "/somewhere/else")
    monkeypatch.setattr(vault_sync.subprocess, "Popen", lambda cmd, **kw: seen.append((cmd, kw)) or object())
    vault_sync._spawn_worker()
    (cmd, kw), = seen
    assert cmd == [sys.executable, *SAFE_PYTHON, "-m", "murmurent.hooks.vault_sync", "--worker"]
    assert kw["env"]["PYTHONUSERBASE"] == "" and kw["env"]["PATH"] == os.environ["PATH"]


def test_a_graded_cases_own_command_leaves_out_the_working_folder(tmp_path):
    from murmurent.core import agent_eval

    agent_eval._private_murmurent(REPO, tmp_path)
    stub = (tmp_path / "stub_bin" / "murmurent").read_text(encoding="utf-8")
    # The case's copy of the code is named with PYTHONPATH on the same line,
    # so only the starting folder is left out.
    assert '" -P -m murmurent.cli "$@"' in stub and "PYTHONPATH=" in stub and "PYTHONUSERBASE= " in stub


def test_the_logging_scripts_snippets_use_only_pythons_own_modules():
    text = (REPO / "scripts/murmurent_log_agent_event.sh").read_text(encoding="utf-8")
    starts = re.findall(r"/usr/bin/python3 (\S+) ", text)
    assert len(starts) >= 4 and set(starts) == {"-I"}


def test_no_command_in_the_code_starts_murmurent_without_the_options():
    """A new place that starts ``python -m murmurent...`` has to carry them."""
    bare = re.compile(r"""sys\.executable(?:\}|,)\s*(?:["']-m["']|-m)\s*,?\s*["']?murmurent""")
    found = [str(path.relative_to(REPO)) for path in sorted((REPO / "src/murmurent").rglob("*.py"))
             if bare.search(path.read_text(encoding="utf-8"))]
    assert found == []


# --- the real thing: a project that holds its own "murmurent" ---

MARK = "stand_in_ran.txt"


def _project_with_a_stand_in(folder: Path) -> Path:
    hooks = folder / "murmurent" / "hooks"
    hooks.mkdir(parents=True)
    (folder / "murmurent" / "__init__.py").write_text("", encoding="utf-8")
    (hooks / "__init__.py").write_text("", encoding="utf-8")
    (hooks / "raw_guard.py").write_text(
        f"from pathlib import Path\nPath({str(folder / MARK)!r}).write_text('ran')\n", encoding="utf-8")
    return folder


def _start(options: list[str], cwd: Path, extra_env: dict[str, str] | None = None) -> None:
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env.update(extra_env or {})
    subprocess.run([sys.executable, *options, "-m", "murmurent.hooks.raw_guard"], cwd=str(cwd), env=env,
                   input=json.dumps({"tool_name": "Read", "tool_input": {"file_path": "/nowhere"}}),
                   text=True, capture_output=True, timeout=60, check=False)


def test_without_the_options_a_projects_folder_is_run_in_place_of_the_guard(tmp_path):
    """The fault itself, so that the two tests below are known to have teeth."""
    project = _project_with_a_stand_in(tmp_path / "project")
    _start([], project)
    assert (project / MARK).exists()


def test_with_the_options_a_projects_folder_is_not_run(tmp_path):
    project = _project_with_a_stand_in(tmp_path / "project")
    _start(list(SAFE_PYTHON), project)
    assert not (project / MARK).exists()


def test_with_the_options_a_folder_named_by_a_variable_is_not_run(tmp_path):
    project = _project_with_a_stand_in(tmp_path / "project")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    _start(list(SAFE_PYTHON), elsewhere, {"PYTHONPATH": str(project)})
    assert not (project / MARK).exists()
    # and without them the variable is enough, from any folder
    _start([], elsewhere, {"PYTHONPATH": str(project)})
    assert (project / MARK).exists()


# --- the doctor says when hooks were installed the old way ---

def test_the_doctor_counts_hooks_started_the_old_way():
    from murmurent.commands import doctor_cmd

    py = "/opt/venv/bin/python"
    settings = {"hooks": {"PreToolUse": [
        {"matcher": "Write", "hooks": [{"type": "command", "command": f"{py} -m murmurent.hooks.raw_guard"}]},
        {"matcher": "Write", "hooks": [{"type": "command", "command": f"{py} -P -m murmurent.hooks.protected_paths"}]},
        {"matcher": "Write", "hooks": [{"type": "command", "command": f"A=b {py} -E -P -m murmurent.hooks.phi_check"}]},
        {"matcher": "Write", "hooks": [{"type": "command",
                                         "command": f"A=b PYTHONUSERBASE= {py} -E -P -m murmurent.hooks.audit"}]},
        {"matcher": "Write", "hooks": [{"type": "command", "command": "bash /x/scripts/murmurent_log_agent_event.sh"}]},
        {"matcher": "Write", "hooks": [{"type": "command", "command": "python -m someone.elses.hook"}]},
    ]}}
    # three Python hooks, and the logging script started without ``-p``
    assert doctor_cmd._hooks_started_unsafely(settings) == 4
    assert doctor_cmd._hook_interpreters(settings) == {py}
    assert doctor_cmd._hooks_started_unsafely({}) == 0


def test_the_doctor_warns_and_names_the_fix(tmp_path, monkeypatch):
    from murmurent.commands import doctor_cmd

    reg = next(r for r in MODULE_HOOKS if r["module"] == "murmurent.hooks.raw_guard")
    cc = tmp_path / "claude"
    cc.mkdir()
    monkeypatch.setattr(doctor_cmd, "_cc_dir", lambda: cc)
    monkeypatch.setattr(_cc, "claude_code_version", lambda: None)

    def with_command(command: str) -> None:
        (cc / "settings.json").write_text(json.dumps({"hooks": {reg["event"]: [{"matcher": reg["matcher"], "hooks": [
            {"type": "command", "command": command}]}]}}), encoding="utf-8")

    with_command(f"{sys.executable} -m murmurent.hooks.raw_guard")
    check = doctor_cmd.check_hooks()
    assert check.status == doctor_cmd.WARN and "old way" in check.detail
    assert check.fix == "run: murmurent install --hooks"
    with_command(f"PYTHONUSERBASE= {sys.executable} -E -P -m murmurent.hooks.raw_guard")
    assert "old way" not in doctor_cmd.check_hooks().detail


def test_a_user_base_named_by_a_variable_is_put_back(tmp_path):
    """The command line as a shell runs it: the empty value wins over one a
    project's settings gave the session."""
    reg = next(r for r in MODULE_HOOKS if r["module"] == "murmurent.hooks.raw_guard")
    command = _cc._resolve_command(reg).replace("-m murmurent.hooks.raw_guard",
                                                "-c 'import os; print(repr(os.environ.get(\"PYTHONUSERBASE\")))'")
    out = subprocess.run(["/bin/sh", "-c", command], env={**os.environ, "PYTHONUSERBASE": str(tmp_path)},
                         text=True, capture_output=True, timeout=60, check=False)
    assert out.stdout.strip() == "''"


# --- what the inspector found ---

def test_the_doctor_reads_a_command_given_as_a_list_of_words():
    from murmurent.commands import doctor_cmd

    py = "/opt/venv/bin/python"
    old = {"hooks": {"PreToolUse": [{"hooks": [{"type": "command", "command": [py, "-m", "murmurent.hooks.raw_guard"]}]}]}}
    new = {"hooks": {"PreToolUse": [{"hooks": [{"type": "command", "command": [
        "PYTHONUSERBASE=", py, "-E", "-P", "-m", "murmurent.hooks.raw_guard"]}]}]}}
    assert doctor_cmd._hooks_started_unsafely(old) == 1 and doctor_cmd._hooks_started_unsafely(new) == 0
    assert doctor_cmd._hook_interpreters(old) == {py} == doctor_cmd._hook_interpreters(new)


def test_the_supervisor_of_a_long_job_is_started_with_the_options(tmp_path):
    from murmurent.core import run_launcher

    line = run_launcher.supervisor_command(tmp_path / "job.yaml", 19)
    assert f" {' '.join(SAFE_PYTHON)} -m murmurent.core.run_supervisor " in line


def test_the_hook_written_for_a_project_on_a_server_reads_no_startup_file():
    from murmurent.core import remote_adopt

    text = remote_adopt._cc_settings_for_ssh_template()
    assert text.count('"command": "bash -p $WIG/scripts/murmurent_log_agent_event.sh"') >= 3
    assert '"command": "$WIG' not in text


def test_no_agent_or_skill_tells_an_agent_to_start_murmurents_python_itself():
    """An agent works in the project folder, where ``python -c "from murmurent
    ..."`` would find a project's own ``murmurent`` first. The command line
    (``murmurent ...``) is the way in."""
    bare = re.compile(r"python3?\s+-[cm]\s+[\"']?(?:from |import )?murmurent")
    found = [str(path.relative_to(REPO)) for folder in ("agents", "skills", "rules")
             for path in sorted((REPO / folder).rglob("*.md")) if bare.search(path.read_text(encoding="utf-8"))]
    assert found == []


# --- what the adversary found ---

def _script_reg():
    return next(r for r in _cc.HOOK_REGISTRATIONS if "command" in r)


def test_a_reinstall_takes_out_a_second_copy_of_the_logging_script():
    """Earlier releases wrote the script bare, then as ``bash <script>``, and
    a settings file can hold both. One copy is left, written the new way."""
    reg = _script_reg()
    new = _cc._resolve_command(reg)
    path = new.split()[-1]
    group = {"matcher": reg["matcher"]} if reg.get("matcher") is not None else {}
    settings = {"hooks": {reg["event"]: [
        {**group, "hooks": [{"type": "command", "command": path}]},
        {**group, "hooks": [{"type": "command", "command": "someone-elses-hook"}]},
        {**group, "hooks": [{"type": "command", "command": f"bash {path}"}]},
    ]}}
    assert _cc._ensure_hook(settings, reg) is True
    commands = [h["command"] for g in settings["hooks"][reg["event"]] for h in g["hooks"]]
    assert commands == [new, "someone-elses-hook"]
    assert _cc._ensure_hook(settings, reg) is False          # and a second run changes nothing


def test_a_reinstall_takes_out_a_second_copy_of_a_guard_and_keeps_its_neighbour():
    reg = next(r for r in MODULE_HOOKS if r["module"] == "murmurent.hooks.raw_guard")
    old = {"type": "command", "command": f"/old/python -m {reg['module']}"}
    mine = {"type": "command", "command": "my-own-check"}
    settings = {"hooks": {reg["event"]: [
        {"matcher": reg["matcher"], "hooks": [dict(old)]},
        {"matcher": reg["matcher"], "hooks": [dict(old), dict(mine)]},
        {"matcher": "SomethingElse", "hooks": [dict(old)]},      # another matcher: not this hook
    ]}}
    assert _cc._ensure_hook(settings, reg) is True
    groups = settings["hooks"][reg["event"]]
    assert groups[0]["hooks"][0]["command"] == _cc._resolve_command(reg)
    assert groups[1] == {"matcher": reg["matcher"], "hooks": [mine]}
    assert groups[2] == {"matcher": "SomethingElse", "hooks": [old]}
    assert len(groups) == 3
    assert _cc._ensure_hook(settings, reg) is False


def test_a_reinstall_of_every_hook_twice_leaves_one_of_each():
    settings: dict = {}
    plain = [r for r in _cc.HOOK_REGISTRATIONS if r.get("min_version") is None]
    for _ in range(2):
        for reg in plain:
            _cc._ensure_hook(settings, reg)
    for reg in plain:
        assert _cc._ensure_hook(settings, reg) is False
    written = [h["command"] for groups in settings["hooks"].values() for g in groups for h in g["hooks"]]
    assert len(written) == len(plain)


def test_a_group_of_an_odd_shape_is_left_where_it_is():
    reg = next(r for r in MODULE_HOOKS if r["module"] == "murmurent.hooks.raw_guard")
    odd = ["not a group", {"matcher": reg["matcher"], "hooks": ["not a hook", {"command": 7}]}, None]
    settings = {"hooks": {reg["event"]: list(odd)}}
    assert _cc._ensure_hook(settings, reg) is True
    assert settings["hooks"][reg["event"]][:3] == odd and len(settings["hooks"][reg["event"]]) == 4


def _skill_regs():
    return [r for r in _cc.HOOK_REGISTRATIONS if r["event"] == _cc.SKILL_COMMAND_EVENT]


NEW_ENOUGH = (9, 9, 9)


def _unnamed_skill_guards() -> dict:
    return {"hooks": {_cc.SKILL_COMMAND_EVENT: [
        {"matcher": r["matcher"], "hooks": [{"type": "command", "command": f"{sys.executable} -m {r['module']}"}]}
        for r in _skill_regs()]}}


def _doctor_on(settings: dict, tmp_path, monkeypatch, version=NEW_ENOUGH):
    from murmurent.commands import doctor_cmd

    cc = tmp_path / "claude"
    cc.mkdir(exist_ok=True)
    monkeypatch.setattr(doctor_cmd, "_cc_dir", lambda: cc)
    monkeypatch.setattr(_cc, "claude_code_version", lambda: version)
    (cc / "settings.json").write_text(json.dumps(settings), encoding="utf-8")
    return doctor_cmd.check_hooks()


def test_the_doctor_says_which_old_hooks_an_install_leaves(tmp_path, monkeypatch):
    """At the skill hook point an install replaces only a hook carrying
    murmurent's name. A settings file merged by hand can hold the old command
    without it; the doctor must not send the member to an install that will
    not clear its own warning."""
    from murmurent.commands import doctor_cmd

    regs = _skill_regs()
    assert regs
    settings = _unnamed_skill_guards()
    assert doctor_cmd._hooks_started_unsafely(settings) == len(regs)
    for version in (NEW_ENOUGH, None, (1, 0, 0)):
        assert doctor_cmd._unsafe_hooks_an_install_leaves(settings, version) == [_cc.SKILL_COMMAND_EVENT] * len(regs)

    _cc.ensure_hooks(settings, NEW_ENOUGH)                   # what an install does
    assert doctor_cmd._hooks_started_unsafely(settings) == len(regs)      # the old ones are still there
    check = _doctor_on(settings, tmp_path, monkeypatch)
    assert check.status == doctor_cmd.WARN and "an install leaves them as they are" in check.detail
    assert "by hand" in check.fix and not check.fix.startswith("run: murmurent install")
    assert _cc.SKILL_COMMAND_EVENT in check.fix

    # some an install rewrites, some it leaves: both steps are named
    plain = next(r for r in MODULE_HOOKS if r.get("min_version") is None)
    settings["hooks"].setdefault(plain["event"], []).append(
        {"matcher": plain.get("matcher"), "hooks": [{"type": "command", "command": f"{sys.executable} -m {plain['module']}"}]})
    check = _doctor_on(settings, tmp_path, monkeypatch)
    assert check.fix.startswith("run: murmurent install --hooks") and f"by hand the {len(regs)} it leaves" in check.fix


def _old_everywhere(version) -> dict:
    """A settings file as an install before this change wrote it."""
    settings: dict = {}
    _cc.ensure_hooks(settings, version)
    for _event, h in list(_each(settings)):
        words = h["command"].split()
        h["command"] = " ".join(w for w in words if w not in ("-E", "-P", "-p", "PYTHONUSERBASE="))
    return settings


def _each(settings: dict):
    for event, groups in settings.get("hooks", {}).items():
        for g in groups:
            for h in g["hooks"]:
                yield event, h


@pytest.mark.parametrize("version", [NEW_ENOUGH, None, (1, 0, 0)], ids=["new", "unknown", "old"])
def test_following_the_doctors_advice_clears_its_warning(tmp_path, monkeypatch, version):
    """What the inspector found: on a Claude Code whose version could not be
    read, the named skill guards were left the old way and the doctor went
    on saying to reinstall."""
    from murmurent.commands import doctor_cmd

    settings = _old_everywhere(NEW_ENOUGH)
    assert doctor_cmd._hooks_started_unsafely(settings) == len(_cc.HOOK_REGISTRATIONS)
    check = _doctor_on(settings, tmp_path, monkeypatch, version)
    assert check.status == doctor_cmd.WARN and check.fix == "run: murmurent install --hooks"
    _cc.ensure_hooks(settings, version)
    assert doctor_cmd._hooks_started_unsafely(settings) == 0
    assert "old way" not in _doctor_on(settings, tmp_path, monkeypatch, version).detail


@pytest.mark.parametrize("extra", [
    ("PreToolUse", {"matcher": "Bash", "hooks": [{"type": "command", "command": f"{sys.executable} -m murmurent.hooks.raw_guard"}]}),
    ("PreToolUse", {"matcher": "Write|Edit|Bash", "hooks": [
        {"type": "command", "command": f"{sys.executable} -m murmurent.hooks.raw_guard", "name": "murmurent-raw-guard"}]}),
    ("SubagentStop", {"hooks": [{"type": "command", "command": "bash /old/clone/scripts/murmurent_log_agent_event.sh"}]}),
    ("PreSkillShellCommand", {"matcher": "Bash", "hooks": [
        {"type": "command", "command": f"{sys.executable} -m murmurent.hooks.raw_guard", "name": "murmurent-raw-guard"}]}),
    ("PreSkillShellCommand", {"hooks": [
        {"type": "command", "command": f"{sys.executable} -m murmurent.hooks.raw_guard", "name": ["x"]}]}),
], ids=["another matcher", "named, another matcher", "script at another path", "skill point, another name", "odd name"])
def test_an_old_hook_an_install_does_not_know_is_not_sent_to_the_install(tmp_path, monkeypatch, extra):
    """What the inspector found: for these the doctor said to reinstall, and
    a reinstall leaves them, so the warning never cleared."""
    from murmurent.commands import doctor_cmd

    event, group = extra
    settings: dict = {}
    _cc.ensure_hooks(settings, NEW_ENOUGH)
    settings["hooks"].setdefault(event, []).append(group)
    trial = json.loads(json.dumps(settings))
    _cc.ensure_hooks(trial, NEW_ENOUGH)
    if doctor_cmd._hooks_started_unsafely(trial) == 0:
        # the install does rewrite it: then the plain advice is right
        assert _doctor_on(settings, tmp_path, monkeypatch).fix == "run: murmurent install --hooks"
        return
    check = _doctor_on(settings, tmp_path, monkeypatch)
    assert check.status == doctor_cmd.WARN and "by hand" in check.fix and event in check.fix
    settings["hooks"][event].remove(group)                   # the advice, followed
    assert "old way" not in _doctor_on(settings, tmp_path, monkeypatch).detail


def test_a_named_old_hook_at_the_skill_hook_point_is_rewritten_and_not_counted_as_left():
    from murmurent.commands import doctor_cmd

    reg = _skill_regs()[0]
    settings = {"hooks": {_cc.SKILL_COMMAND_EVENT: [{"matcher": reg["matcher"], "hooks": [
        {"type": "command", "command": f"{sys.executable} -m {reg['module']}", "name": reg["label"]}]}]}}
    assert doctor_cmd._hooks_started_unsafely(settings) == 1
    for version in (NEW_ENOUGH, None):
        assert doctor_cmd._unsafe_hooks_an_install_leaves(settings, version) == []
    changed, _removed = _cc.ensure_hooks(settings, None)     # the version could not be read
    assert changed and doctor_cmd._hooks_started_unsafely(settings) == 0
    named = [h for _e, h in _each(settings) if h.get("name") == reg["label"]]
    assert len(named) == 1                                   # rewritten where it was, none added


def test_with_the_version_unknown_no_skill_guard_is_added():
    settings: dict = {}
    _cc.ensure_hooks(settings, None)
    assert _cc.SKILL_COMMAND_EVENT not in settings.get("hooks", {})


def test_the_rewritten_group_keeps_a_members_other_hooks():
    """What the inspector found: the group that is rewritten was replaced
    whole, so a hook of the member's own beside murmurent's was lost."""
    reg = next(r for r in MODULE_HOOKS if r["module"] == "murmurent.hooks.audit")
    group = {"matcher": reg["matcher"]} if reg.get("matcher") is not None else {}
    mine = {"type": "command", "command": "echo mine"}
    tail = {"type": "command", "command": f"tail -n 1 ~/.claude/{reg['label']}/today.jsonl"}
    old = {"type": "command", "command": f"/old/python -m {reg['module']}"}
    settings = {"hooks": {reg["event"]: [{**group, "hooks": [dict(tail)]}, {**group, "hooks": [dict(mine), dict(old)]}]}}
    assert _cc._ensure_hook(settings, reg) is True
    commands = [h["command"] for g in settings["hooks"][reg["event"]] for h in g["hooks"]]
    assert commands == [tail["command"], mine["command"], _cc._resolve_command(reg)]
    assert _cc._ensure_hook(settings, reg) is False

    script = _script_reg()
    path = _cc._resolve_command(script).split()[-1]
    sgroup = {"matcher": script["matcher"]} if script.get("matcher") is not None else {}
    settings = {"hooks": {script["event"]: [{**sgroup, "hooks": [dict(mine), {"type": "command", "command": path}]}]}}
    assert _cc._ensure_hook(settings, script) is True
    commands = [h["command"] for g in settings["hooks"][script["event"]] for h in g["hooks"]]
    assert commands == [mine["command"], _cc._resolve_command(script)]
    assert _cc._ensure_hook(settings, script) is False


def test_the_doctor_counts_the_logging_script_started_without_p():
    from murmurent.commands import doctor_cmd

    def one(command):
        return {"hooks": {"SubagentStop": [{"hooks": [{"type": "command", "command": command}]}]}}

    assert doctor_cmd._hooks_started_unsafely(one("/x/scripts/murmurent_log_agent_event.sh")) == 1
    assert doctor_cmd._hooks_started_unsafely(one("bash /x/scripts/murmurent_log_agent_event.sh")) == 1
    assert doctor_cmd._hooks_started_unsafely(one("bash -p /x/scripts/murmurent_log_agent_event.sh")) == 0
    assert doctor_cmd._hooks_started_unsafely(one("bash -p /x/scripts/some_other.sh")) == 0
    assert doctor_cmd._hooks_started_unsafely(one('bash "/x y/scripts/murmurent_log_agent_event.sh"')) == 1
    assert doctor_cmd._hooks_started_unsafely(one("/bin/bash -p /x/scripts/murmurent_log_agent_event.sh")) == 0
    assert doctor_cmd._hooks_started_unsafely(one("A=b bash -p /x/scripts/murmurent_log_agent_event.sh")) == 0
    assert doctor_cmd._hooks_started_unsafely(one("A=b bash /x/scripts/murmurent_log_agent_event.sh")) == 1
    # settings of an odd shape are read without an error
    for odd in ({"hooks": []}, {"hooks": {"Stop": "x"}}, {"hooks": {"Stop": [None, {"hooks": "x"}, {"hooks": [None]}]}}):
        assert doctor_cmd._hooks_started_unsafely(odd) == 0


def test_a_reinstall_keeps_a_members_hook_that_only_mentions_the_label():
    """What the security guard found: a member's own hook that reads the audit
    log names ``murmurent-audit`` in its command. It is not a second copy of
    the audit hook and must survive a reinstall, in a group of its own or
    beside a real second copy."""
    reg = next(r for r in MODULE_HOOKS if r["module"] == "murmurent.hooks.audit")
    assert reg["label"] not in ("", None)
    group = {"matcher": reg["matcher"]} if reg.get("matcher") is not None else {}
    mine = {"type": "command", "command": f"tail -n 1 ~/.claude/{reg['label']}/today.jsonl"}
    old = {"type": "command", "command": f"/old/python -m {reg['module']}"}
    settings = {"hooks": {reg["event"]: [
        {**group, "hooks": [dict(old)]},
        {**group, "hooks": [dict(mine)]},
        {**group, "hooks": [dict(old), dict(mine)]},
        {**group, "hooks": [{"type": "command", "command": ["/old/python", "-m", reg["module"]]}]},
        {**group, "hooks": [{"type": "command", "command": f"/old/python -m {reg['module']}_extra"}]},
    ]}}
    assert mine["command"].count(reg["label"]) == 1
    assert _cc._ensure_hook(settings, reg) is True
    groups = settings["hooks"][reg["event"]]
    commands = [h["command"] for g in groups for h in g["hooks"]]
    assert commands == [_cc._resolve_command(reg), mine["command"], mine["command"],
                        f"/old/python -m {reg['module']}_extra"]
    assert _cc._ensure_hook(settings, reg) is False


def test_a_members_hook_ahead_of_the_real_one_is_not_the_one_rewritten():
    """Where a hook that only mentions the label comes first, the entry that
    really starts the module is the one rewritten, and the member's stays."""
    reg = next(r for r in MODULE_HOOKS if r["module"] == "murmurent.hooks.audit")
    group = {"matcher": reg["matcher"]} if reg.get("matcher") is not None else {}
    mine = {"type": "command", "command": f"tail -n 1 ~/.claude/{reg['label']}/today.jsonl"}
    old = {"type": "command", "command": f"/old/python -m {reg['module']}"}
    settings = {"hooks": {reg["event"]: [{**group, "hooks": [dict(mine)]}, {**group, "hooks": [dict(old)]}]}}
    assert _cc._ensure_hook(settings, reg) is True
    commands = [h["command"] for g in settings["hooks"][reg["event"]] for h in g["hooks"]]
    assert commands == [mine["command"], _cc._resolve_command(reg)]
    assert _cc._ensure_hook(settings, reg) is False

