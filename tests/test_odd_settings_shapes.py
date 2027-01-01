"""A Claude Code settings file that is valid JSON and not shaped as Claude
Code writes it: ``murmurent install --hooks`` and ``murmurent doctor`` say
which part to correct, in a sentence, and never end in a Python error.

Three kinds of odd shape.

1. The install has to write into the odd part (the file's top table,
   ``hooks``, the list under a hook point it uses, ``env``, ``mcpServers``).
   It stops before it changes anything.
2. An entry under ``PreToolUse`` or ``PermissionRequest`` that Claude Code
   cannot read. Claude Code 2.1.358 was seen to ignore the WHOLE settings
   file for one, so no guard in it would run. The install stops there too,
   and the doctor fails its hooks line.
3. An odd entry under any other hook point. Claude Code passes over the
   entry and reads the rest. The install leaves it as it is, installs the
   rest and says so.

Which hook points belong to 2 was found by starting Claude Code in a home
folder of its own (see ``WHOLE_FILE_POINTS``); these tests pin what murmurent
does about it, not what Claude Code does."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from click.testing import CliRunner

from murmurent.cli import cli
from murmurent.commands import doctor_cmd
from murmurent.core import harness_claude_code as _cc

GROUP = {"matcher": "Bash"}

#: Shapes the install cannot write into: (what the file holds, the part named).
STOPS = [
    ([], "settings.json is not shaped"),
    (5, "settings.json is not shaped"),
    ("text", "settings.json is not shaped"),
    (None, "settings.json is not shaped"),
    ({"hooks": []}, '"hooks" in'),
    ({"hooks": "x"}, '"hooks" in'),
    ({"hooks": None}, '"hooks" in'),
    ({"hooks": 5}, '"hooks" in'),
    ({"hooks": {"PreToolUse": {"matcher": "Bash"}}}, '"PreToolUse" under "hooks"'),
    ({"hooks": {"PreToolUse": "x"}}, '"PreToolUse" under "hooks"'),
    ({"hooks": {"PreToolUse": None}}, '"PreToolUse" under "hooks"'),
    ({"hooks": {"Stop": 5}}, '"Stop" under "hooks"'),
    ({"env": []}, '"env" in'),
    ({"env": "x"}, '"env" in'),
    ({"env": None}, '"env" in'),
    ({"mcpServers": []}, '"mcpServers" in'),
    ({"mcpServers": None}, '"mcpServers" in'),
    ({"mcpServers": "x"}, '"mcpServers" in'),
]

OK_HOOK = {"type": "command", "command": "echo hi"}


def _strict(point: str) -> list:
    """Entries under ``point`` for which Claude Code ignores the whole file."""
    return [
        {"hooks": {point: ["x"]}},
        {"hooks": {point: [5]}},
        {"hooks": {point: [None]}},
        {"hooks": {point: [["x"]]}},
        {"hooks": {point: [{**GROUP}]}},                               # no "hooks" in the group
        {"hooks": {point: [{**GROUP, "hooks": "x"}]}},
        {"hooks": {point: [{**GROUP, "hooks": 5}]}},
        {"hooks": {point: [{**GROUP, "hooks": {"a": 1}}]}},
        {"hooks": {point: [{**GROUP, "hooks": None}]}},
        {"hooks": {point: [{**GROUP, "hooks": True}]}},
        {"hooks": {point: [{**GROUP, "hooks": ["x"]}]}},
        {"hooks": {point: [{**GROUP, "hooks": [None]}]}},
        {"hooks": {point: [{**GROUP, "hooks": [OK_HOOK, 5]}]}},
        {"hooks": {point: [{**GROUP, "hooks": [{}]}]}},                # a hook with no type
        {"hooks": {point: [{**GROUP, "hooks": [{"command": "echo hi"}]}]}},
        {"hooks": {point: [{**GROUP, "hooks": [{"type": 5, "command": "echo hi"}]}]}},
        {"hooks": {point: [{**GROUP, "hooks": [{"type": "command", "command": ["echo", "hi"]}]}]}},
        {"hooks": {point: [{**GROUP, "hooks": [{"type": "command", "command": 5}]}]}},
        {"hooks": {point: [{**GROUP, "hooks": [{"type": "command"}]}]}},
        {"hooks": {point: [{"matcher": None, "hooks": [OK_HOOK]}]}},
        {"hooks": {point: [{"matcher": 5, "hooks": [OK_HOOK]}]}},
        {"hooks": {point: [{"matcher": ["Bash"], "hooks": [OK_HOOK]}]}},
        {"hooks": {point: [{**GROUP, "hooks": [OK_HOOK]}, "x"]}},      # one good group, one odd
    ]


#: Shapes for which Claude Code ignores the whole file: (the file, the hook point named).
IGNORED = ([(content, "PreToolUse") for content in _strict("PreToolUse")]
           + [(content, "PermissionRequest") for content in _strict("PermissionRequest")]
           + [({"hooks": {"PermissionRequest": "x"}}, "PermissionRequest"),
              ({"hooks": {"PermissionRequest": {"a": 1}}}, "PermissionRequest")])

#: Shapes the install leaves alone and installs around: (the file, the hook point named).
LEFT_ALONE = [
    ({"hooks": {"Stop": ["x"]}}, "Stop"),
    ({"hooks": {"Stop": [5]}}, "Stop"),
    ({"hooks": {"Stop": [None]}}, "Stop"),
    ({"hooks": {"Stop": [["x"]]}}, "Stop"),
    ({"hooks": {"PostToolUse": [{**GROUP, "hooks": "x"}]}}, "PostToolUse"),
    ({"hooks": {"PostToolUse": [{**GROUP, "hooks": 5}]}}, "PostToolUse"),
    ({"hooks": {"PostToolUse": [{**GROUP, "hooks": {"a": 1}}]}}, "PostToolUse"),
    ({"hooks": {"PostToolUse": [{**GROUP, "hooks": None}]}}, "PostToolUse"),
    ({"hooks": {"PostToolUse": [{**GROUP, "hooks": True}]}}, "PostToolUse"),
    ({"hooks": {"PostToolUse": [{**GROUP, "hooks": ["x"]}]}}, "PostToolUse"),
    ({"hooks": {"PostToolUse": [{**GROUP, "hooks": [None]}]}}, "PostToolUse"),
    ({"hooks": {"SubagentStop": [{"hooks": [5, ["x"]]}]}}, "SubagentStop"),
    ({"hooks": {"Notification": "x"}}, "Notification"),            # a hook point murmurent does not use
    ({"hooks": {"Notification": {"a": 1}}}, "Notification"),
    ({"hooks": {"NoSuchPoint": [5]}}, "NoSuchPoint"),
]

#: Unusual, and nothing to say about: Claude Code reads these.
FINE = [
    {},
    {"hooks": {}},
    {"hooks": {"PreToolUse": []}},
    {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": []}]}},
    {"hooks": {"PreToolUse": [{"hooks": [OK_HOOK]}]}},               # no matcher
    {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{**OK_HOOK, "zzz": 1}]}]}},
    {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "some_new_type", "url": "x"}]}]}},
    {"hooks": {"PermissionRequest": [{"hooks": [OK_HOOK]}]}},
    {"hooks": {"Stop": [{"hooks": [{}]}]}},                          # passed over outside the two strict points
    {"hooks": {"Stop": [{"matcher": "Bash"}]}},
    {"hooks": {"PostToolUse": [{"hooks": [{"type": "command", "command": ["echo", "hi"]}]}]}},
    {"env": {}, "mcpServers": {}},
    {"somethingElse": [1, 2, 3]},
]


@pytest.fixture
def home(monkeypatch, tmp_path):
    """A home folder of the test's own, which is also where Claude Code's
    settings are looked for."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.delenv("MURMURENT_HOME", raising=False)
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    monkeypatch.chdir(tmp_path)         # the doctor also looks for a project's settings above the folder it runs in
    return tmp_path


def _target(home: Path) -> Path:
    return home / ".claude" / "settings.json"


def _write(home: Path, content) -> bytes:
    target = _target(home)
    target.parent.mkdir(parents=True, exist_ok=True)
    data = content if isinstance(content, bytes) else json.dumps(content).encode()
    target.write_bytes(data)
    return data


def _install(home: Path, notes: list[str] | None = None) -> dict:
    _cc.install(_target(home), mcp_path=home / ".claude.json", notes=notes)
    return json.loads(_target(home).read_text(encoding="utf-8"))


def _ours(settings: dict) -> set[str]:
    """The names of murmurent's hooks in a settings file."""
    return {h.get("name") for _event, h in _cc.each_hook(settings)} & {reg["label"] for reg in _cc.HOOK_REGISTRATIONS}


def _unconditional() -> set[str]:
    """The hooks an install writes whatever the version of Claude Code."""
    return {reg["label"] for reg in _cc.HOOK_REGISTRATIONS if reg.get("min_version") is None}


# --- the install stops, and changes nothing ----------------------------------


@pytest.mark.parametrize("content, named", STOPS)
def test_the_install_stops_with_a_sentence_and_leaves_the_file(home, content, named):
    before = _write(home, content)
    with pytest.raises(_cc.SettingsUnreadable) as caught:
        _install(home)
    said = str(caught.value)
    assert said.startswith("no settings were changed: ")
    assert named in said
    assert "is not shaped as Claude Code writes it" in said
    assert said.endswith("Correct it by hand, then run this again.")
    assert _target(home).read_bytes() == before                    # byte for byte
    assert not _target(home).with_suffix(".json.bak").exists()     # stopped before the backup
    assert not (home / ".claude.json").exists()                    # and before the file of servers


@pytest.mark.parametrize("content, named", STOPS)
def test_the_command_reports_it_as_an_error_not_a_python_error(home, content, named):
    before = _write(home, content)
    result = CliRunner().invoke(cli, ["install", "--hooks", "--settings", str(_target(home))])
    assert result.exit_code == 1
    assert result.exception is None or isinstance(result.exception, SystemExit)
    assert "Traceback" not in result.output
    assert "no settings were changed" in result.output and named in result.output
    assert _target(home).read_bytes() == before


@pytest.mark.parametrize("content", [bytes.fromhex("fffe007b"), b"{not json", b"[1, 2"])
def test_a_file_that_is_not_text_or_not_json_is_refused_the_same_way(home, content):
    before = _write(home, content)
    with pytest.raises(_cc.SettingsUnreadable) as caught:
        _install(home)
    assert "could not parse" in str(caught.value)
    assert _target(home).read_bytes() == before


def test_the_first_odd_part_is_the_one_named(home):
    _write(home, {"hooks": {"PreToolUse": "x"}, "env": [], "mcpServers": []})
    with pytest.raises(_cc.SettingsUnreadable) as caught:
        _install(home)
    assert '"PreToolUse" under "hooks"' in str(caught.value)


def test_once_corrected_the_install_goes_through(home):
    _write(home, {"hooks": [], "theme": "dark"})
    with pytest.raises(_cc.SettingsUnreadable):
        _install(home)
    _write(home, {"hooks": {}, "theme": "dark"})
    settings = _install(home)
    assert settings["theme"] == "dark"
    assert _unconditional() <= _ours(settings)


# --- an entry Claude Code ignores the whole file for ---------------------------


@pytest.mark.parametrize("content, point", IGNORED)
def test_the_install_stops_for_an_entry_claude_code_ignores_the_file_for(home, content, point):
    before = _write(home, content)
    with pytest.raises(_cc.SettingsUnreadable) as caught:
        _install(home)
    said = str(caught.value)
    assert said.startswith("no settings were changed: ")
    assert f'"{point}"' in said
    assert "Claude Code ignores the whole file" in said
    assert said.endswith("Correct it by hand, then run this again.")
    assert _target(home).read_bytes() == before
    assert not _target(home).with_suffix(".json.bak").exists()
    assert not (home / ".claude.json").exists()


@pytest.mark.parametrize("content, point", IGNORED)
def test_the_doctor_fails_for_it_and_says_nothing_in_the_file_is_in_force(home, content, point):
    before = _write(home, content)
    check = doctor_cmd.check_hooks()
    assert check.status == doctor_cmd.FAIL
    assert f'"{point}"' in check.detail and "ignores the whole file" in check.detail
    assert "murmurent install --hooks" in check.fix
    for other in (doctor_cmd.check_permission_rules, doctor_cmd.check_skill_command_guards):
        found = other()
        assert found.status == doctor_cmd.WARN and "not in force" in found.detail or "no guard in it runs" in found.detail
    assert _target(home).read_bytes() == before


def test_an_entry_added_to_an_installed_file_is_caught_by_the_doctor_and_the_next_install(home, monkeypatch):
    """The guards are in the file, and one entry beside them means Claude Code
    reads none of it. The doctor must not say the hooks are fine."""
    _write(home, {})
    settings = _install(home)
    assert _unconditional() <= _ours(settings)
    settings["hooks"]["PreToolUse"].append({"matcher": "Bash"})    # a member's group, half written
    before = _write(home, settings)
    monkeypatch.setattr(doctor_cmd, "_same_install", lambda a, b: True)
    assert doctor_cmd.check_hooks().status == doctor_cmd.FAIL
    assert doctor_cmd.check_permission_rules().status == doctor_cmd.WARN
    with pytest.raises(_cc.SettingsUnreadable):
        _install(home)
    assert _target(home).read_bytes() == before


def test_both_strict_hook_points_are_named_when_both_are_odd(home):
    _write(home, {"hooks": {"PreToolUse": ["x"], "PermissionRequest": [5]}})
    with pytest.raises(_cc.SettingsUnreadable) as caught:
        _install(home)
    assert '"PreToolUse" and "PermissionRequest"' in str(caught.value)


def test_an_old_entry_of_murmurents_own_is_mended_not_refused(home):
    """An entry murmurent wrote long ago with ``"matcher": null`` is one the
    install rewrites, so the file is judged as the install would leave it."""
    reg = next((r for r in _cc.HOOK_REGISTRATIONS
                if r["event"] in _cc.WHOLE_FILE_POINTS and r.get("matcher") is None and r.get("min_version") is None),
               None)
    if reg is None:
        pytest.skip("murmurent registers no hook without a matcher under a strict hook point")
    old = dict(_cc._new_entry(reg), matcher=None)
    _write(home, {"hooks": {reg["event"]: [old]}})
    assert _cc.whole_file_faults({"hooks": {reg["event"]: [old]}}) == [reg["event"]]
    settings = _install(home)
    assert _cc.whole_file_faults(settings) == []


@pytest.mark.parametrize("content", FINE + [content for content, _p in LEFT_ALONE])
def test_what_an_install_writes_is_a_file_claude_code_reads(home, content):
    _write(home, content)
    assert _cc.whole_file_faults(_install(home)) == []


@pytest.mark.parametrize("content, point", IGNORED)
def test_whole_file_faults_names_the_hook_point(content, point):
    assert _cc.whole_file_faults(content) == [point]
    assert _cc.unwritable_shape(content) is None or point == "PreToolUse"


# --- the install leaves a deeper odd entry alone, and says so -----------------


@pytest.mark.parametrize("content, point", LEFT_ALONE)
def test_a_deeper_odd_entry_is_left_as_it_is_and_named(home, content, point):
    _write(home, content)
    notes: list[str] = []
    settings = _install(home, notes)
    odd = content["hooks"][point]
    kept = settings["hooks"][point]
    if isinstance(odd, list):
        assert all(entry in kept for entry in odd)                 # still there, as it was
    else:
        assert kept == odd
    assert _unconditional() <= _ours(settings)                     # and the rest was installed
    said = [note for note in notes if "is not shaped as Claude Code writes it" in note and '"hooks"' in note]
    assert len(said) == 1 and f'"{point}"' in said[0]
    assert "left it as it is" in said[0]
    assert _cc.whole_file_faults(settings) == []                   # Claude Code reads what was written


@pytest.mark.parametrize("content, point", LEFT_ALONE)
def test_a_second_install_changes_nothing_more(home, content, point):
    _write(home, content)
    first = _install(home)
    assert _install(home) == first


def test_several_odd_hook_points_are_all_named(home):
    _write(home, {"hooks": {"Stop": ["x"], "Notification": 5, "PostToolUse": [{"hooks": [{}]}]}})
    notes: list[str] = []
    _install(home, notes)
    said = next(note for note in notes if '"hooks"' in note and "not shaped" in note)
    assert '"Stop"' in said and '"Notification"' in said and '"PostToolUse"' not in said


@pytest.mark.parametrize("content", FINE)
def test_an_unusual_file_that_is_well_shaped_gets_no_such_note(home, content):
    _write(home, content)
    notes: list[str] = []
    settings = _install(home, notes)
    assert _unconditional() <= _ours(settings)
    assert not [note for note in notes if "is not shaped as Claude Code writes it" in note]
    assert _cc.unwritable_shape(content) is None and _cc.whole_file_faults(content) == []


def test_a_members_hook_beside_an_odd_entry_is_kept(home):
    mine = {"matcher": "Bash", "hooks": [{"type": "command", "command": "echo mine"}]}
    _write(home, {"hooks": {"PostToolUse": ["x", mine, {"matcher": "Bash", "hooks": 5}]}})
    settings = _install(home)
    bucket = settings["hooks"]["PostToolUse"]
    assert bucket[0] == "x" and bucket[1] == mine and bucket[2] == {"matcher": "Bash", "hooks": 5}


# --- the two functions on their own --------------------------------------------


@pytest.mark.parametrize("content, named", STOPS)
def test_unwritable_shape_names_the_part(content, named):
    what, wanted = _cc.unwritable_shape(content)
    assert wanted
    assert _cc.unwritable_shape_message(content, Path("/x/settings.json")).startswith(
        "/x/settings.json is not shaped" if what == "the file as a whole" else f"{what} in /x/settings.json")


@pytest.mark.parametrize("content, point", LEFT_ALONE)
def test_a_deeper_odd_entry_does_not_stop_an_install(content, point):
    assert _cc.unwritable_shape(content) is None
    assert _cc.unwritable_shape_message(content, Path("/x")) == ""
    assert _cc.odd_hook_entries(content) == [point]


@pytest.mark.parametrize(
    "content", [c for c, _n in STOPS] + [c for c, _p in IGNORED] + [c for c, _p in LEFT_ALONE])
def test_each_hook_passes_over_anything_odd(content):
    assert all(isinstance(hook, dict) for _event, hook in _cc.each_hook(content))


def test_each_hook_still_finds_the_hooks_that_are_well_shaped():
    good = {"type": "command", "command": "echo hi"}
    settings = {"hooks": {"PreToolUse": ["x", {"hooks": [good, None, "y"]}, {"hooks": 5}], "Stop": "x"}}
    assert list(_cc.each_hook(settings)) == [("PreToolUse", good)]


# --- the doctor ----------------------------------------------------------------


@pytest.mark.parametrize("content, named", STOPS)
def test_the_doctor_fails_the_hooks_line_and_says_which_part(home, content, named):
    before = _write(home, content)
    check = doctor_cmd.check_hooks()
    assert check.status == doctor_cmd.FAIL
    assert named in check.detail and "is not shaped as Claude Code writes it" in check.detail
    assert "correct it by hand" in check.fix
    assert _target(home).read_bytes() == before


@pytest.mark.parametrize("content, point", LEFT_ALONE)
def test_the_doctor_names_a_deeper_odd_entry_before_an_install(home, content, point):
    _write(home, content)
    check = doctor_cmd.check_hooks()
    assert check.status == doctor_cmd.FAIL                         # nothing of murmurent's is there yet
    assert "no murmurent hooks registered" in check.detail and f'"{point}"' in check.detail


@pytest.mark.parametrize("content, point", LEFT_ALONE)
def test_the_doctor_warns_of_a_deeper_odd_entry_after_an_install(home, content, point, monkeypatch):
    _write(home, content)
    _install(home)
    monkeypatch.setattr(doctor_cmd, "_same_install", lambda a, b: True)
    check = doctor_cmd.check_hooks()
    assert check.status == doctor_cmd.WARN
    assert f'"{point}"' in check.detail and "an install leaves it as it is" in check.detail


@pytest.mark.parametrize("content", [c for c, _n in STOPS] + [c for c, _p in IGNORED] + [c for c, _p in LEFT_ALONE] + FINE)
def test_no_check_of_the_settings_file_raises(home, content):
    _write(home, content)
    for check in (doctor_cmd.check_hooks, doctor_cmd.check_permission_rules, doctor_cmd.check_skill_command_guards):
        assert check().status in (doctor_cmd.OK, doctor_cmd.WARN, doctor_cmd.FAIL)


@pytest.mark.parametrize("content", [c for c, _n in STOPS] + [c for c, _p in IGNORED] + [c for c, _p in LEFT_ALONE] + FINE)
def test_the_whole_doctor_runs_to_its_end(home, content):
    _write(home, content)
    result = CliRunner().invoke(cli, ["doctor"])
    assert "Traceback" not in result.output
    assert result.exception is None or isinstance(result.exception, SystemExit)


@pytest.mark.parametrize("content", [c for c, _n in STOPS] + [c for c, _p in IGNORED] + [c for c, _p in LEFT_ALONE])
def test_asking_whether_murmurent_is_installed_does_not_raise(home, content):
    _write(home, content)
    assert _cc.ClaudeCodeProfile().installed(home).yes is False


@pytest.mark.parametrize("servers", [[], "x", 5, None])
def test_an_odd_file_of_servers_does_not_raise_either(home, servers):
    _write(home, {})
    _install(home)
    (home / ".claude.json").write_text(json.dumps({"mcpServers": servers} if servers is not None else []), encoding="utf-8")
    assert _cc.ClaudeCodeProfile().installed(home).yes is False


# --- something at the path that is not a file, and a file nested very deeply ----


def _deep(levels: int) -> bytes:
    return b'{"mine": ' + b"[" * levels + b"]" * levels + b"}"


@pytest.mark.parametrize("kind", ["a folder", "a link to a folder", "a link to itself", "a link that leads nowhere"])
def test_a_settings_path_that_is_not_a_file_is_refused_before_anything_is_written(home, kind):
    target = _target(home)
    target.parent.mkdir(parents=True)
    if kind == "a folder":
        target.mkdir()
    elif kind == "a link to a folder":
        (home / "elsewhere").mkdir()
        target.symlink_to(home / "elsewhere")
    elif kind == "a link to itself":
        target.symlink_to(target)
    else:
        target.symlink_to(home / "no_such_folder" / "settings.json")
    with pytest.raises(_cc.SettingsUnreadable) as caught:
        _install(home)
    assert "is not a file" in str(caught.value)
    assert not (home / ".claude.json").exists()
    assert not target.with_suffix(".json.bak").exists()
    assert doctor_cmd.check_hooks().status == doctor_cmd.FAIL
    result = CliRunner().invoke(cli, ["install", "--hooks", "--settings", str(target)])
    assert result.exit_code == 1 and "Traceback" not in result.output
    assert result.exception is None or isinstance(result.exception, SystemExit)


def test_a_link_to_a_real_settings_file_is_still_installed_through(home):
    real = home / "kept" / "settings.json"
    real.parent.mkdir()
    real.write_text("{}", encoding="utf-8")
    _target(home).parent.mkdir(parents=True)
    _target(home).symlink_to(real)
    assert _unconditional() <= _ours(_install(home))


@pytest.mark.parametrize("levels", [3000, 200000])
def test_a_file_nested_very_deeply_is_refused_before_anything_is_written(home, levels):
    before = _write(home, _deep(levels))
    with pytest.raises(_cc.SettingsUnreadable):
        _install(home)
    assert _target(home).read_bytes() == before
    assert not (home / ".claude.json").exists()
    assert not _target(home).with_suffix(".json.bak").exists()
    for check in (doctor_cmd.check_hooks, doctor_cmd.check_permission_rules, doctor_cmd.check_skill_command_guards):
        assert check().status in (doctor_cmd.OK, doctor_cmd.WARN, doctor_cmd.FAIL)
    assert _cc.ClaudeCodeProfile().installed(home).yes is False


def test_a_file_nested_a_little_is_installed_as_usual(home):
    _write(home, _deep(50))
    assert _unconditional() <= _ours(_install(home))


def test_the_sentence_speaks_of_the_settings_not_of_everything():
    """Plain `murmurent install` links the agents before it reaches the
    settings, so "nothing was installed" would be untrue there."""
    import inspect

    body = inspect.getsource(_cc.install)
    assert body.count("no settings were changed") >= 4


def test_a_link_to_a_file_not_yet_written_is_written_through(home):
    """As before this change: a member may link their settings into another
    folder before the file exists."""
    (home / "kept").mkdir()
    _target(home).parent.mkdir(parents=True)
    _target(home).symlink_to(home / "kept" / "settings.json")
    settings = _install(home)
    assert _unconditional() <= _ours(settings)
    assert (home / "kept" / "settings.json").is_file() and _target(home).is_symlink()


@pytest.mark.parametrize("levels", [50, 600, 900, 1000, 3000])
def test_a_deep_file_of_servers_is_rewritten_whole_or_left_whole(home, levels):
    """Never a Python error, and never a cut-off file: it also holds the
    member's login. Whether a given depth can be written back depends on
    Python, so either outcome is accepted, each with its own evidence."""
    _write(home, {})
    servers = home / ".claude.json"
    servers.write_bytes(_deep(levels))
    before = servers.read_bytes()
    notes: list[str] = []
    settings = _install(home, notes)                    # the settings are written either way
    assert _unconditional() <= _ours(settings)
    if servers.read_bytes() == before:
        assert any("MCP servers were not written" in note for note in notes)
    else:
        assert set(_cc.MCP_REGISTRATIONS) <= set(json.loads(servers.read_text(encoding="utf-8"))["mcpServers"])
    assert not list(home.glob(".claude.json.*murmurent_tmp"))


@pytest.mark.parametrize("levels", [300, 600, 900, 3000])
def test_the_doctor_on_a_deep_file_whose_hooks_are_started_the_old_way(home, levels, monkeypatch):
    reg = next(r for r in _cc.HOOK_REGISTRATIONS if "module" in r and r.get("min_version") is None)
    old = {"hooks": [{"type": "command", "command": f"python3 -m {reg['module']}", "name": reg["label"]}]}
    if reg.get("matcher"):
        old["matcher"] = reg["matcher"]
    deep = json.loads(_deep(levels)) if levels < 900 else None
    text = json.dumps({"hooks": {reg["event"]: [old]}})[:-1].encode() + b', "mine": ' + _deep(levels)[9:]
    _target(home).parent.mkdir(parents=True, exist_ok=True)
    _target(home).write_bytes(text)
    assert deep is None or isinstance(deep, dict)
    monkeypatch.setattr(doctor_cmd, "_same_install", lambda a, b: True)
    assert doctor_cmd.check_hooks().status in (doctor_cmd.WARN, doctor_cmd.FAIL)
    result = CliRunner().invoke(cli, ["doctor"])
    assert "Traceback" not in result.output
    assert result.exception is None or isinstance(result.exception, SystemExit)


# --- found by the inspector beside the shapes above -------------------------------


@pytest.mark.parametrize("number", [b"1e999", b"-1e999"])
def test_a_number_too_large_is_refused_and_not_written_back_as_a_word(home, number):
    """Python reads 1e999 as infinity and would write the word Infinity,
    which is not JSON: no other program could read the file afterwards."""
    before = _write(home, b'{"mine": ' + number + b"}")
    with pytest.raises(_cc.SettingsUnreadable) as caught:
        _install(home)
    assert "a number too large" in str(caught.value)
    assert _target(home).read_bytes() == before
    assert not (home / ".claude.json").exists()


@pytest.mark.skipif(os.geteuid() == 0, reason="root may write any file")
def test_a_settings_file_that_may_not_be_written_is_refused_before_anything_else(home):
    before = _write(home, {"theme": "dark"})
    _target(home).chmod(0o400)
    try:
        with pytest.raises(_cc.SettingsUnreadable) as caught:
            _install(home)
        assert "may not be written" in str(caught.value)
        assert _target(home).read_bytes() == before
        assert not (home / ".claude.json").exists()
        assert not _target(home).with_suffix(".json.bak").exists()
    finally:
        _target(home).chmod(0o600)


@pytest.mark.skipif(os.geteuid() == 0, reason="root may write any folder")
def test_a_settings_folder_that_may_not_be_written_is_refused_too(home):
    _write(home, {"theme": "dark"})
    _target(home).parent.chmod(0o500)
    try:
        with pytest.raises(_cc.SettingsUnreadable) as caught:
            _install(home)
        assert "may not be written" in str(caught.value)
        assert not (home / ".claude.json").exists()
    finally:
        _target(home).parent.chmod(0o700)


@pytest.mark.parametrize("name", [["a"], {"a": 1}, 5, None])
def test_a_hook_whose_name_is_no_text_does_not_stop_the_question(home, name):
    _write(home, {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "echo hi", "name": name}]}]}})
    assert _cc.ClaudeCodeProfile().installed(home).yes is False


def test_a_hook_whose_command_starts_with_a_very_long_word_does_not_end_the_doctor(home):
    word = "x" * 5000
    _write(home, {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": f"{word} -m murmurent.hooks.audit"}]}]}})
    assert doctor_cmd.check_hooks().status == doctor_cmd.FAIL          # an interpreter that is not there


@pytest.mark.parametrize("content", [_deep(600), _deep(900), _deep(3000), b'{"mine": 1e999}'])
def test_the_doctor_does_not_call_in_order_a_file_the_install_refuses(home, content, monkeypatch):
    """The two must agree: what the install will not write back, the doctor fails."""
    _write(home, {})
    settings = _install(home)
    text = json.dumps(settings)[:-1].encode() + b', "more": ' + content + b"}"
    _write(home, text)
    monkeypatch.setattr(doctor_cmd, "_same_install", lambda a, b: True)
    refused = False
    try:
        _install(home)
    except _cc.SettingsUnreadable:
        refused = True
    assert (doctor_cmd.check_hooks().status == doctor_cmd.FAIL) == refused


@pytest.mark.skipif(os.geteuid() == 0, reason="root may write any folder")
def test_a_link_to_a_file_not_yet_written_in_a_folder_that_may_not_be_written(home):
    (home / "kept").mkdir()
    _target(home).parent.mkdir(parents=True)
    _target(home).symlink_to(home / "kept" / "settings.json")
    (home / "kept").chmod(0o500)
    try:
        with pytest.raises(_cc.SettingsUnreadable) as caught:
            _install(home)
        assert "may not be written" in str(caught.value)
        assert not (home / ".claude.json").exists()
    finally:
        (home / "kept").chmod(0o700)


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="no named pipes on this system")
def test_a_named_pipe_at_the_settings_path_is_refused_and_not_waited_on(home):
    """Reading a named pipe waits until something writes to it, which nothing will."""
    import signal

    _target(home).parent.mkdir(parents=True)
    os.mkfifo(_target(home))

    def too_long(*_):
        raise AssertionError("the install waited on the pipe")

    previous = signal.signal(signal.SIGALRM, too_long)
    signal.alarm(20)
    try:
        result = CliRunner().invoke(cli, ["install", "--hooks"])
        assert result.exit_code == 1 and "is not a file" in result.output
        assert not (home / ".claude.json").exists()
        assert doctor_cmd.check_hooks().status == doctor_cmd.FAIL
        whole = CliRunner().invoke(cli, ["doctor"])                 # every check that reads the file
        assert whole.exception is None or isinstance(whole.exception, SystemExit)
        assert _cc.ClaudeCodeProfile().installed(home).yes is False
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)
