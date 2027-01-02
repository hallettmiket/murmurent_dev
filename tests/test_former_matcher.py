"""
Purpose: a hook whose matcher changed in a later release is moved, not left
         running twice. Lookout report #460, item 4: the patient-data hook now
         watches every connector call, where it used to watch Slack's alone.
Input:   settings built in memory; no real settings file is read or written.
Output:  pytest cases for ``harness_claude_code.ensure_hooks`` and the
         doctor's ``hooks`` line.
"""

from __future__ import annotations

import copy
import json

import pytest

from murmurent.core import harness_claude_code as _cc

NEW_ENOUGH = (9, 9, 9)
REG = next(r for r in _cc.HOOK_REGISTRATIONS if r["label"] == "murmurent-phi-pre")
OLD = "Bash|WebFetch|WebSearch|mcp__slack__.*|mcp__claude_ai_Slack__.*"
NEW = REG["matcher"]
MINE = {"type": "command", "command": "echo mine", "name": "members-own"}


def _installed() -> dict:
    settings: dict = {}
    _cc.ensure_hooks(settings, NEW_ENOUGH)
    return settings


def _as_an_earlier_release_wrote_it() -> dict:
    """Today's install, with the patient-data hook back under its old matcher."""
    settings = _installed()
    for group in settings["hooks"]["PreToolUse"]:
        if any(h.get("name") == REG["label"] for h in group["hooks"]):
            group["matcher"] = OLD
    return settings


def _phi_groups(settings: dict) -> list[dict]:
    return [g for g in settings["hooks"]["PreToolUse"]
            if isinstance(g, dict) and isinstance(g.get("hooks"), list)
            and any(isinstance(h, dict) and "murmurent.hooks.phi_check" in str(h.get("command")) for h in g["hooks"])]


def test_the_registration_names_its_former_matcher():
    assert OLD in REG["former_matchers"] and NEW != OLD
    assert NEW == "Bash|WebFetch|WebSearch|Write|Edit|MultiEdit|NotebookEdit|mcp__.*"


@pytest.mark.parametrize("earlier", REG["former_matchers"])
def test_every_earlier_matcher_is_moved(earlier):
    """The matcher changed twice: to every connector (#460), then to the
    tools that write a file (#506). An install from either release is moved."""
    settings = _installed()
    for group in settings["hooks"]["PreToolUse"]:
        if any(h.get("name") == REG["label"] for h in group["hooks"]):
            group["matcher"] = earlier
    assert _cc.hooks_under_a_former_matcher(settings) == [REG["label"]]
    assert _cc.ensure_hooks(settings, NEW_ENOUGH)[0]
    assert settings == _installed() and _cc.hooks_under_a_former_matcher(settings) == []


def test_an_install_moves_the_hook_to_the_new_matcher_where_it_stands():
    settings = _as_an_earlier_release_wrote_it()
    before = [g.get("matcher") for g in settings["hooks"]["PreToolUse"]]
    assert _cc.hooks_under_a_former_matcher(settings) == [REG["label"]]
    changed, _ = _cc.ensure_hooks(settings, NEW_ENOUGH)
    assert changed
    after = [g.get("matcher") for g in settings["hooks"]["PreToolUse"]]
    assert after == [NEW if m == OLD else m for m in before]            # same place, same order
    assert settings == _installed()                                    # exactly a fresh install
    assert _cc.hooks_under_a_former_matcher(settings) == []
    assert _cc.ensure_hooks(settings, NEW_ENOUGH) == (False, False)    # and a second run changes nothing


def test_a_member_s_hook_in_the_same_group_keeps_its_matcher():
    settings = _as_an_earlier_release_wrote_it()
    (group,) = _phi_groups(settings)
    group["hooks"].insert(0, dict(MINE))
    _cc.ensure_hooks(settings, NEW_ENOUGH)
    pre = settings["hooks"]["PreToolUse"]
    assert {"matcher": OLD, "hooks": [MINE]} in pre                     # theirs: untouched, still under OLD
    (mine,) = _phi_groups(settings)
    assert mine["matcher"] == NEW and [h["name"] for h in mine["hooks"]] == [REG["label"]]
    assert _cc.ensure_hooks(copy.deepcopy(settings), NEW_ENOUGH) == (False, False)


def test_a_hook_with_no_name_is_still_moved_when_it_starts_the_module():
    """A settings file merged by hand can hold the hook without its name."""
    settings = _as_an_earlier_release_wrote_it()
    (group,) = _phi_groups(settings)
    del group["hooks"][0]["name"]
    _cc.ensure_hooks(settings, NEW_ENOUGH)
    (mine,) = _phi_groups(settings)
    assert mine["matcher"] == NEW and mine["hooks"][0]["name"] == REG["label"]


def test_the_hook_under_both_matchers_is_left_once():
    """What a release without this step would leave after a re-install."""
    settings = _as_an_earlier_release_wrote_it()
    settings["hooks"]["PreToolUse"].append(copy.deepcopy(_cc._new_entry(REG)))
    assert len(_phi_groups(settings)) == 2
    _cc.ensure_hooks(settings, NEW_ENOUGH)
    (mine,) = _phi_groups(settings)
    assert mine["matcher"] == NEW and len(mine["hooks"]) == 1


def test_a_member_s_hook_that_only_mentions_the_name_is_not_moved():
    settings = _installed()
    theirs = {"matcher": OLD, "hooks": [{"type": "command", "command": "grep murmurent-phi-pre ~/notes.txt"}]}
    settings["hooks"]["PreToolUse"].append(copy.deepcopy(theirs))
    assert _cc.hooks_under_a_former_matcher(settings) == []
    assert _cc.ensure_hooks(settings, NEW_ENOUGH) == (False, False)
    assert theirs in settings["hooks"]["PreToolUse"]


def test_other_hooks_under_the_old_matcher_are_not_touched():
    """Only the registration whose matcher changed looks under it."""
    settings = _installed()
    audit = next(r for r in _cc.HOOK_REGISTRATIONS if r["label"] == "murmurent-audit")
    theirs = {"matcher": OLD, "hooks": [dict(_cc._new_entry(audit)["hooks"][0])]}
    settings["hooks"]["PreToolUse"].append(copy.deepcopy(theirs))
    _cc.ensure_hooks(settings, NEW_ENOUGH)
    assert theirs in settings["hooks"]["PreToolUse"]


@pytest.mark.parametrize("odd", [
    {"hooks": "not a table"},
    {"hooks": {"PreToolUse": "not a list"}},
    {"hooks": {"PreToolUse": [None, "text", 3, {"matcher": OLD}, {"matcher": OLD, "hooks": "x"},
                              {"matcher": [OLD], "hooks": [{"name": "murmurent-phi-pre"}]},
                              {"matcher": {"a": 1}, "hooks": [None, 4, {"command": ["a", "-m", 5]}]}]}},
    {},
])
def test_settings_of_an_odd_shape_do_not_stop_the_look(odd):
    assert _cc.hooks_under_a_former_matcher(copy.deepcopy(odd)) == []
    for reg in _cc.HOOK_REGISTRATIONS:
        assert _cc._leave_former_matcher(copy.deepcopy(odd), reg) is False


def test_a_registration_whose_matcher_never_changed_looks_nowhere():
    settings = _as_an_earlier_release_wrote_it()
    for reg in _cc.HOOK_REGISTRATIONS:
        if "former_matchers" not in reg:
            assert _cc._under_former_matcher(settings, reg) == []


def test_the_doctor_says_to_install_again_and_the_install_clears_it(tmp_path, monkeypatch):
    from murmurent.commands import doctor_cmd

    cc = tmp_path / "claude"
    cc.mkdir()
    monkeypatch.setattr(doctor_cmd, "_cc_dir", lambda: cc)
    monkeypatch.setattr(_cc, "claude_code_version", lambda: NEW_ENOUGH)
    monkeypatch.setattr(doctor_cmd, "_project_settings_with_agent_hook", lambda: "")
    settings = _as_an_earlier_release_wrote_it()
    (cc / "settings.json").write_text(json.dumps(settings), encoding="utf-8")
    check = doctor_cmd.check_hooks()
    assert check.status == doctor_cmd.WARN
    assert "murmurent-phi-pre" in check.detail and "earlier release" in check.detail
    assert check.fix == "run: murmurent install --hooks"
    _cc.ensure_hooks(settings, NEW_ENOUGH)
    (cc / "settings.json").write_text(json.dumps(settings), encoding="utf-8")
    assert doctor_cmd.check_hooks().status == doctor_cmd.OK
