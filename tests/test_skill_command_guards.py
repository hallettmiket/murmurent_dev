"""
Purpose: Pin the guards on a shell command that a skill runs as it loads.

         Claude Code does not send such a command (``!`command``` in a
         skill's file) through ``PreToolUse``. From version 2.1.332 it has a
         second hook point for them, ``PreSkillShellCommand``, which hands a
         hook the command as a Bash tool call is handed over.

         - each guard judges a call from that hook point as it judges a tool
           call, and names the hook point it answers
         - where the third guard would ask, it refuses there, because Claude
           Code cannot ask while a skill loads
         - ``murmurent install --hooks`` registers the guards there only on a
           Claude Code known to be 2.1.332 or later, and takes its own
           entries out after a downgrade; a member's hooks are left alone
         - ``murmurent doctor`` says when the guards are not there, and why
Author: Eliseos Mucaki (with Claude Code)
Date: 2026-12-23
Input: synthetic hook calls and temporary settings files; no network, no
       Claude Code session.
Output: pytest cases.
"""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from murmurent.commands import doctor_cmd
from murmurent.core import harness_claude_code as _cc
from murmurent.hooks import _event, data_root_guard, phi_check, protected_paths, raw_guard, watch_approval_guard

SKILL = _cc.SKILL_COMMAND_EVENT
FIRST = _cc.SKILL_COMMANDS_FROM
SKILL_LABELS = [
    "murmurent-raw-guard-skill",
    "murmurent-protected-paths-skill",
    "murmurent-data-root-guard-skill",
    "murmurent-watch-approval-guard-skill",
    "murmurent-phi-pre-skill",
    "murmurent-install-guard-skill",
]
DELETE = "r" + "m"


# --- the guards ---------------------------------------------------------------


@pytest.fixture
def root(monkeypatch, tmp_path):
    monkeypatch.setenv("MURMURENT_DATA_ROOT", str(tmp_path))
    monkeypatch.delenv("MURMURENT_LAB_VM_ROOT", raising=False)
    for folder in ("immutable", "append_only", "cottage"):
        (tmp_path / folder / "proj").mkdir(parents=True)
        (tmp_path / folder / "proj" / "old.csv").write_text("1\n", encoding="utf-8")
    return tmp_path


def _call(command: str, event: str | None = SKILL) -> dict:
    """What Claude Code hands a hook, as recorded from version 2.1.357."""
    call = {"session_id": "s", "cwd": "/somewhere", "permission_mode": "default", "tool_name": "Bash",
            "tool_input": {"command": command}}
    if event is not None:
        call["hook_event_name"] = event
    if event == SKILL:
        call.update({"tool_use_id": "x:inner:preamble-0", "command_name": "a-skill",
                     "command_source": "plugin", "invoked_by": "user"})
    return call


def _answer(guard, call: dict) -> dict:
    out = io.StringIO()
    assert guard.main(stdin=io.StringIO(json.dumps(call)), stdout=out) == 0
    said = out.getvalue().strip()
    return json.loads(said)["hookSpecificOutput"] if said else {}


def _refusals(root: Path) -> list[tuple]:
    return [
        (raw_guard, f"echo x >> {root}/immutable/proj/old.csv"),
        (protected_paths, f"echo x > {root}/append_only/proj/old.csv"),
        (data_root_guard, f"echo x > {root}/cottage/proj/old.csv"),
        (watch_approval_guard, "murmurent lookout approve"),
    ]


def test_each_guard_refuses_a_skills_command_and_names_that_hook_point(root):
    for guard, command in _refusals(root):
        said = _answer(guard, _call(command))
        assert said["permissionDecision"] == "deny", guard.__name__
        assert said["hookEventName"] == SKILL, guard.__name__
        assert said["permissionDecisionReason"]


@pytest.mark.parametrize("event", ["PreToolUse", None, "", "SomethingElse", 7])
def test_a_tool_call_is_answered_as_before(root, event):
    """No name, or one this code does not know, is answered as a tool call."""
    for guard, command in _refusals(root):
        said = _answer(guard, _call(command, event))
        assert said["permissionDecision"] == "deny" and said["hookEventName"] == "PreToolUse", guard.__name__


def test_the_same_command_gets_the_same_verdict_at_both_hook_points(root):
    for guard, command in _refusals(root):
        assert _answer(guard, _call(command))["permissionDecision"] \
            == _answer(guard, _call(command, "PreToolUse"))["permissionDecision"]
    for guard in (raw_guard, protected_paths, data_root_guard, watch_approval_guard):
        for command in ("ls -la", f"cat {root}/immutable/proj/old.csv", f"echo x > {root}/append_only/proj/new.csv"):
            assert _answer(guard, _call(command)) == {} == _answer(guard, _call(command, "PreToolUse"))


def test_where_the_third_guard_would_ask_it_refuses_a_skills_command(root):
    """Claude Code treats an "ask" there as a refusal and shows the bare
    reason. The guard refuses itself and says what to do."""
    command = f"{DELETE} {root}/cottage/proj/old.csv"
    asked = _answer(data_root_guard, _call(command, "PreToolUse"))
    assert asked["permissionDecision"] == "ask"
    refused = _answer(data_root_guard, _call(command))
    assert refused["permissionDecision"] == "deny" and refused["hookEventName"] == SKILL
    assert "run it by hand" in refused["permissionDecisionReason"]
    assert asked["permissionDecisionReason"] in refused["permissionDecisionReason"]


def test_a_refusal_of_the_third_guard_is_not_reworded(root):
    command = f"echo x > {root}/cottage/proj/old.csv"
    assert _answer(data_root_guard, _call(command))["permissionDecisionReason"] \
        == _answer(data_root_guard, _call(command, "PreToolUse"))["permissionDecisionReason"]


def test_the_patient_data_check_names_the_hook_point(monkeypatch):
    monkeypatch.setenv("MURMURENT_PHI_HOOK_MODE", "pre")
    monkeypatch.setattr(phi_check, "evaluate_pre", lambda call: {"decision": "deny", "reason": "r"})
    assert _answer(phi_check, _call("curl x"))["hookEventName"] == SKILL
    assert _answer(phi_check, _call("curl x", "PreToolUse"))["hookEventName"] == "PreToolUse"


@pytest.mark.parametrize("call, name", [
    ({"hook_event_name": SKILL}, SKILL),
    ({"hook_event_name": "PreToolUse"}, "PreToolUse"),
    ({}, "PreToolUse"),
    ({"hook_event_name": None}, "PreToolUse"),
    ({"hook_event_name": ["PreSkillShellCommand"]}, "PreToolUse"),
    ([], "PreToolUse"),
    (None, "PreToolUse"),
    ("PreSkillShellCommand", "PreToolUse"),
])
def test_event_name(call, name):
    assert _event.event_name(call) == name
    assert _event.cannot_ask(call) is (name == SKILL)


@pytest.mark.parametrize("guard", [raw_guard, protected_paths, data_root_guard, watch_approval_guard])
@pytest.mark.parametrize("raw", ["", "   ", "not json", "[]", "7", '"text"', "null",
                                 json.dumps({"hook_event_name": SKILL}),
                                 json.dumps({"hook_event_name": SKILL, "tool_name": "Bash"}),
                                 json.dumps({"hook_event_name": SKILL, "tool_name": "Bash", "tool_input": None}),
                                 json.dumps({"hook_event_name": SKILL, "tool_name": "PowerShell",
                                             "tool_input": {"command": "x"}})])
def test_an_input_a_guard_cannot_read_does_not_make_it_raise(root, guard, raw):
    out = io.StringIO()
    assert guard.main(stdin=io.StringIO(raw), stdout=out) == 0
    assert out.getvalue() == ""


# --- what the install writes --------------------------------------------------


@pytest.fixture
def home(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.delenv("MURMURENT_HOME", raising=False)
    return tmp_path


def _version(monkeypatch, version):
    monkeypatch.setattr(_cc, "claude_code_version", lambda: version)


def _install(home: Path, notes: list[str] | None = None) -> tuple[dict, bool]:
    target = home / ".claude" / "settings.json"
    _target, changed = _cc.install(target, backup=False, mcp_path=home / ".claude.json", notes=notes)
    return json.loads(target.read_text(encoding="utf-8")), changed


def _names(settings: dict, event: str = SKILL) -> list[str]:
    return [hook.get("name") for group in settings.get("hooks", {}).get(event, []) for hook in group["hooks"]]


def test_the_registrations_for_a_skills_command():
    regs = [reg for reg in _cc.HOOK_REGISTRATIONS if reg["event"] == SKILL]
    assert [reg["label"] for reg in regs] == SKILL_LABELS
    assert all(reg["min_version"] == FIRST == (2, 1, 332) and reg["matcher"] == "Bash" for reg in regs)
    assert [reg["label"] for reg in regs if reg.get("on_failure") == "block"] == SKILL_LABELS[:4]
    # The same modules, and the same setting, as on a Bash tool call.
    tool = {reg["module"]: reg for reg in _cc.HOOK_REGISTRATIONS
            if reg["event"] == "PreToolUse" and "Bash" in str(reg.get("matcher")).split("|") and "module" in reg}
    for reg in regs:
        assert reg.get("on_failure") == tool[reg["module"]].get("on_failure")
        assert reg["env"] == tool[reg["module"]]["env"]
    # Nothing else in the list depends on the version.
    assert all("min_version" not in reg for reg in _cc.HOOK_REGISTRATIONS if reg["event"] != SKILL)
    labels = [reg["label"] for reg in _cc.HOOK_REGISTRATIONS]
    assert len(labels) == len(set(labels))


@pytest.mark.parametrize("version", [(2, 1, 332), (2, 1, 357), (2, 2, 0), (3, 0, 0), (2, 1, 332, 1)])
def test_a_new_enough_claude_code_gets_the_guards(home, monkeypatch, version):
    _version(monkeypatch, version)
    notes: list[str] = []
    settings, changed = _install(home, notes)
    assert changed and _names(settings) == SKILL_LABELS
    assert not any("skill" in note for note in notes)
    for group in settings["hooks"][SKILL]:
        assert group["matcher"] == "Bash" and len(group["hooks"]) == 1
    by_name = {hook["name"]: hook for group in settings["hooks"][SKILL] for hook in group["hooks"]}
    for label in SKILL_LABELS[:4]:
        assert by_name[label]["onFailure"] == "block"
        assert by_name[label]["type"] == "command" and " -m murmurent.hooks." in by_name[label]["command"]
    assert "onFailure" not in by_name[SKILL_LABELS[4]]
    assert by_name[SKILL_LABELS[4]]["command"].startswith("MURMURENT_PHI_HOOK_MODE=pre ")
    again, changed = _install(home)
    assert not changed and again == settings


@pytest.mark.parametrize("version", [None, (2, 1, 331), (2, 1, 295), (1, 9, 999), (2,), ()])
def test_an_older_or_unknown_claude_code_does_not(home, monkeypatch, version):
    """An older Claude Code warns at every start about a hook point it does
    not know, and an unknown version may be an old one."""
    _version(monkeypatch, version)
    notes: list[str] = []
    settings, _changed = _install(home, notes)
    assert SKILL not in settings["hooks"]
    said = [note for note in notes if "skill" in note]
    assert len(said) == 1 and "2.1.332" in said[0]
    assert ("could not be read" in said[0]) is (version is None)
    # Everything else is installed as before.
    assert "murmurent-raw-guard" in _names(settings, "PreToolUse")


def test_the_guards_on_tool_calls_do_not_depend_on_the_version(home, monkeypatch):
    _version(monkeypatch, None)
    old, _ = _install(home)
    (home / ".claude" / "settings.json").unlink()
    _version(monkeypatch, (2, 1, 357))
    new, _ = _install(home)
    for event in old["hooks"]:
        assert old["hooks"][event] == new["hooks"][event], event
    assert set(new["hooks"]) - set(old["hooks"]) == {SKILL}


def test_after_a_downgrade_murmurents_entries_go_and_a_members_stay(home, monkeypatch):
    _version(monkeypatch, (2, 1, 357))
    settings, _ = _install(home)
    mine_alone = {"matcher": "Bash", "hooks": [{"type": "command", "command": "/usr/local/bin/my-check"}]}
    mine_named = {"type": "command", "command": "/usr/local/bin/other", "name": "my-own-skill-check"}
    settings["hooks"][SKILL].insert(0, mine_alone)
    settings["hooks"][SKILL][1]["hooks"].append(mine_named)          # beside murmurent's first guard
    target = home / ".claude" / "settings.json"
    target.write_text(json.dumps(settings), encoding="utf-8")
    _version(monkeypatch, (2, 1, 331))
    after, changed = _install(home)
    assert changed
    assert after["hooks"][SKILL] == [mine_alone, {"matcher": "Bash", "hooks": [mine_named]}]
    again, changed = _install(home)
    assert not changed and again == after
    _version(monkeypatch, (2, 1, 357))
    back, _ = _install(home)
    assert _names(back)[:2] == [None, "my-own-skill-check"] and sorted(_names(back)[2:]) == sorted(SKILL_LABELS)


def test_after_a_downgrade_with_nothing_else_there_the_hook_point_goes(home, monkeypatch):
    _version(monkeypatch, (2, 1, 357))
    _install(home)
    _version(monkeypatch, (2, 1, 331))
    notes: list[str] = []
    after, changed = _install(home, notes)
    assert changed and SKILL not in after["hooks"]
    said = [note for note in notes if "skill" in note]
    assert len(said) == 1 and "were removed" in said[0] and "2.1.331" in said[0]
    notes = []
    _install(home, notes)                               # nothing left to remove: it says so differently
    assert "were not put on" in [note for note in notes if "skill" in note][0]


def test_an_unknown_version_never_takes_the_guards_out(home, monkeypatch):
    """An install run where ``claude --version`` cannot be read (no claude on
    the path, a timeout) must not undo what an earlier install put in place."""
    _version(monkeypatch, (2, 1, 357))
    before, _ = _install(home)
    _version(monkeypatch, None)
    notes: list[str] = []
    after, _changed = _install(home, notes)             # (the permission rule's form does follow the version)
    assert after["hooks"] == before["hooks"] and _names(after) == SKILL_LABELS
    said = [note for note in notes if "skill" in note]
    assert len(said) == 1 and "left as they are" in said[0] and "could not be read" in said[0]


@pytest.mark.parametrize("place", ["after", "before"])
def test_a_members_hook_beside_murmurents_survives_another_install(home, monkeypatch, place):
    _version(monkeypatch, (2, 1, 357))
    settings, _ = _install(home)
    mine = {"type": "command", "command": "/usr/local/bin/mine", "timeout": 5}
    group = settings["hooks"][SKILL][0]
    group["hooks"] = group["hooks"] + [mine] if place == "after" else [mine] + group["hooks"]
    group["note"] = "a key of the member's own"
    target = home / ".claude" / "settings.json"
    target.write_text(json.dumps(settings), encoding="utf-8")
    after, changed = _install(home)
    assert not changed and after == settings
    # Murmurent's own hook is still put right, and the member's stays beside it.
    group["hooks"][0 if place == "after" else 1]["command"] = "/old/python -m murmurent.hooks.raw_guard"
    target.write_text(json.dumps(settings), encoding="utf-8")
    after, changed = _install(home)
    assert changed and mine in after["hooks"][SKILL][0]["hooks"] and len(after["hooks"][SKILL][0]["hooks"]) == 2
    assert after["hooks"][SKILL][0]["note"] == "a key of the member's own"
    assert _cc.missing_skill_command_guards(after) == []


def test_a_members_unnamed_hook_that_wraps_a_guard_is_left_alone(home, monkeypatch):
    theirs = {"matcher": "Bash", "hooks": [{"type": "command",
                                            "command": "/usr/local/bin/timeit python -m murmurent.hooks.raw_guard"}]}
    target = home / ".claude" / "settings.json"
    target.parent.mkdir(parents=True)
    target.write_text(json.dumps({"hooks": {SKILL: [theirs]}}), encoding="utf-8")
    _version(monkeypatch, (2, 1, 357))
    after, _ = _install(home)
    assert after["hooks"][SKILL][0] == theirs and _names(after)[1:] == SKILL_LABELS


def test_a_second_copy_or_one_under_another_matcher_is_taken_out(home, monkeypatch):
    """So that a guard runs once for a command, under a matcher that fires."""
    _version(monkeypatch, (2, 1, 357))
    settings, _ = _install(home)
    settings["hooks"][SKILL].append(json.loads(json.dumps(settings["hooks"][SKILL][0])))       # a second copy
    settings["hooks"][SKILL][1]["matcher"] = "PowerShell"                                       # a changed matcher
    (home / ".claude" / "settings.json").write_text(json.dumps(settings), encoding="utf-8")
    after, changed = _install(home)
    assert changed and sorted(_names(after)) == sorted(SKILL_LABELS)
    assert all(group["matcher"] == "Bash" for group in after["hooks"][SKILL])
    assert _install(home)[1] is False


@pytest.mark.parametrize("bucket", [None, "x", 7, {}, {"matcher": "Bash"}])
def test_a_hook_point_that_is_not_a_list_is_left_alone(home, monkeypatch, bucket):
    target = home / ".claude" / "settings.json"
    target.parent.mkdir(parents=True)
    target.write_text(json.dumps({"hooks": {SKILL: bucket}}), encoding="utf-8")
    _version(monkeypatch, (2, 1, 357))
    notes: list[str] = []
    after, _ = _install(home, notes)
    assert after["hooks"][SKILL] == bucket
    assert "murmurent-raw-guard" in _names(after, "PreToolUse")          # the rest is installed
    said = [note for note in notes if "skill" in note]
    assert len(said) == 1 and "not a list" in said[0]
    monkeypatch.setenv("MURMURENT_CC_DIR", str(home / ".claude"))
    check = doctor_cmd.check_skill_command_guards()
    assert check.status == doctor_cmd.WARN and "not a list" in check.detail and check.fix.startswith("make ")


def test_odd_things_in_the_list_stay_where_they_are(home, monkeypatch):
    odd = [None, 7, "x", [], {}, {"hooks": None}, {"hooks": "x"}, {"hooks": 7}, {"hooks": {}},
           {"matcher": "Bash", "hooks": [None, "x", 7, {"command": 7}, {"name": ["murmurent-raw-guard-skill"]}]}]
    target = home / ".claude" / "settings.json"
    target.parent.mkdir(parents=True)
    target.write_text(json.dumps({"hooks": {SKILL: odd}}), encoding="utf-8")
    _version(monkeypatch, (2, 1, 357))
    after, _ = _install(home)
    assert after["hooks"][SKILL][:len(odd)] == odd
    assert [hook["name"] for group in after["hooks"][SKILL][len(odd):] for hook in group["hooks"]] == SKILL_LABELS
    assert _cc.missing_skill_command_guards(after) == []
    assert _install(home)[1] is False
    _version(monkeypatch, (2, 1, 331))
    back, _ = _install(home)
    assert back["hooks"][SKILL] == odd


@pytest.mark.parametrize("hooks", [
    None, [], "x", {SKILL: None}, {SKILL: "x"}, {SKILL: {}}, {SKILL: [None, 7, "x", [], {}]},
    {SKILL: [{"hooks": None}, {"hooks": "x"}, {"hooks": [None, 7, "murmurent-raw-guard-skill"]}]},
])
def test_removal_leaves_an_odd_shape_alone(hooks):
    settings = {"hooks": json.loads(json.dumps(hooks))}
    for reg in _cc.HOOK_REGISTRATIONS:
        if reg["event"] == SKILL:
            assert _cc._remove_hook(settings, reg) is False
    assert settings == {"hooks": hooks}


def test_a_members_hook_that_runs_the_same_module_is_not_removed():
    """Only a hook that carries murmurent's own name goes."""
    theirs = {"matcher": "Bash", "hooks": [{"type": "command", "command": "python -m murmurent.hooks.raw_guard"}]}
    settings = {"hooks": {SKILL: [json.loads(json.dumps(theirs))]}}
    for reg in _cc.HOOK_REGISTRATIONS:
        if reg["event"] == SKILL:
            assert _cc._remove_hook(settings, reg) is False
    assert settings["hooks"][SKILL] == [theirs]


def test_missing_skill_command_guards(home, monkeypatch):
    assert _cc.missing_skill_command_guards({}) == SKILL_LABELS
    assert _cc.missing_skill_command_guards({"hooks": None}) == SKILL_LABELS
    assert _cc.missing_skill_command_guards({"hooks": {SKILL: [None, {"hooks": "x"}, {"hooks": [7]}]}}) == SKILL_LABELS
    _version(monkeypatch, (2, 1, 357))
    settings, _ = _install(home)
    assert _cc.missing_skill_command_guards(settings) == []
    del settings["hooks"][SKILL][0]
    assert _cc.missing_skill_command_guards(settings) == SKILL_LABELS[:1]


@pytest.mark.parametrize("settings", [
    None, [], "x", {"hooks": 7}, {"hooks": {SKILL: 7}}, {"hooks": {SKILL: [{"hooks": 7}]}},
    {"hooks": {SKILL: [{"hooks": [{"name": ["murmurent-raw-guard-skill"]}, {"name": {}}, {"name": None}]}]}},
    {"hooks": {SKILL: [{"matcher": 7, "hooks": [{"name": "murmurent-raw-guard-skill"}]}]}},
])
def test_missing_skill_command_guards_reads_any_shape(settings):
    assert _cc.missing_skill_command_guards(settings) == SKILL_LABELS


@pytest.mark.parametrize("matcher, fires", [
    ("Bash", True), ("Bash|PowerShell", True), ("PowerShell|Bash", True), (None, True), ("", True), ("*", True),
    (".*", True), ("PowerShell", False), ("Write|Edit", False), ("NoSuchTool", False), ("Bashful", False),
])
def test_a_guard_under_a_matcher_that_never_fires_counts_as_missing(matcher, fires):
    group = {"hooks": [{"name": label} for label in SKILL_LABELS]}
    if matcher is not None:
        group["matcher"] = matcher
    assert (_cc.missing_skill_command_guards({"hooks": {SKILL: [group]}}) == []) is fires


# --- the doctor ---------------------------------------------------------------


def _doctor(home: Path, monkeypatch) -> doctor_cmd.Check:
    monkeypatch.setenv("MURMURENT_CC_DIR", str(home / ".claude"))
    return doctor_cmd.check_skill_command_guards()


def test_the_doctor_is_content_when_the_guards_are_there(home, monkeypatch):
    _version(monkeypatch, (2, 1, 357))
    _install(home)
    check = _doctor(home, monkeypatch)
    assert check.status == doctor_cmd.OK and check.name == "skill commands"


def test_the_doctor_says_to_update_an_old_claude_code(home, monkeypatch):
    _version(monkeypatch, (2, 1, 331))
    _install(home)
    check = _doctor(home, monkeypatch)
    assert check.status == doctor_cmd.WARN
    assert "2.1.331" in check.detail and "2.1.332" in check.detail and check.fix.startswith("update Claude Code")


def test_the_doctor_says_so_when_the_version_cannot_be_read(home, monkeypatch):
    _version(monkeypatch, None)
    _install(home)
    check = _doctor(home, monkeypatch)
    assert check.status == doctor_cmd.WARN and "could not be read" in check.detail
    assert "claude --version" in check.fix


def test_the_doctor_names_the_install_when_only_that_is_missing(home, monkeypatch):
    _version(monkeypatch, None)
    _install(home)
    _version(monkeypatch, (2, 1, 357))                  # Claude Code was updated; the install not run again
    check = _doctor(home, monkeypatch)
    assert check.status == doctor_cmd.WARN and check.fix == "run: murmurent install --hooks"


def test_the_doctor_notices_entries_an_older_claude_code_does_not_know(home, monkeypatch):
    _version(monkeypatch, (2, 1, 357))
    _install(home)
    _version(monkeypatch, (2, 1, 331))                  # Claude Code was downgraded
    check = _doctor(home, monkeypatch)
    assert check.status == doctor_cmd.WARN and "warning at each start" in check.detail


@pytest.mark.parametrize("content", [
    None, b"", b"not json", b"\xff\xfe{}", b"[]", b"7", b'{"hooks": 7}',
    b'{"hooks": {"PreSkillShellCommand": [{"hooks": 7}]}}',
    b'{"hooks": {"PreSkillShellCommand": [{"hooks": [{"name": ["x"]}]}]}}',
])
def test_the_doctor_warns_and_never_raises_on_an_odd_settings_file(home, monkeypatch, content):
    if content is not None:
        (home / ".claude").mkdir()
        (home / ".claude" / "settings.json").write_bytes(content)
    assert _doctor(home, monkeypatch).status == doctor_cmd.WARN
