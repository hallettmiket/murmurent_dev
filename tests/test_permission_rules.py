"""Tests for the permission rules ``murmurent install --hooks`` writes into
Claude Code's settings: no agent reads murmurent's own secrets, and a person
is asked before the memory server pushes a draft off the machine."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from murmurent.commands import doctor_cmd
from murmurent.core import harness_claude_code as _cc

#: The real function; conftest replaces the module's name with "unknown".
REAL_VERSION = _cc.claude_code_version

TOOL = "mcp__murmurent-oracle__oracle_publish_draft"
PUSH = f"{TOOL}(push:true)"


@pytest.fixture
def home(monkeypatch, tmp_path):
    """A home folder of the test's own, with murmurent's folder at its usual place."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.delenv("MURMURENT_HOME", raising=False)
    return tmp_path


def _install(home: Path) -> dict:
    target = home / ".claude" / "settings.json"
    _cc.install(target, backup=False, mcp_path=home / ".claude.json")
    return json.loads(target.read_text(encoding="utf-8"))


def _rule_notes(notes: list[str]) -> list[str]:
    """The install's notes about the permission rules. With the version of
    Claude Code unknown, as it is in these tests, the install also says that
    the guards were not put on a skill's commands; that is another test's."""
    return [note for note in notes if "skill" not in note]


def _state(home: Path) -> dict:
    path = home / ".murmurent" / _cc.RULES_STATE_FILE
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def _write(home: Path, settings: dict) -> None:
    target = home / ".claude" / "settings.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(settings), encoding="utf-8")


# --- which files, and how a rule names them ---------------------------------


def test_every_secret_has_a_rule(home):
    assert _cc.secret_read_rules() == [
        "Read(~/.config/murmurent/slack-token*)",
        "Read(~/.config/murmurent/groups/*/slack-token*)",
        "Read(~/.murmurent/keyring/identity.age.key)",
        "Read(~/.murmurent/keyring/identity.age.key.bak)",
        "Read(~/.murmurent/keys/id_ed25519)",
        "Read(~/.murmurent/keys/id_ed25519.bak)",
        "Read(~/.murmurent/keys/centre_root_ed25519)",
        "Read(~/.murmurent/keys/centre_root_ed25519.bak)",
        "Read(~/.murmurent/age/mayor.key)",
        "Read(~/.murmurent/age/mayor.key.bak)",
        "Read(~/.murmurent/cores/*/google_calendar.json)",
        "Read(~/.murmurent/cores/*/google_oauth_client.json)",
        "Read(~/.murmurent/dashboard_secret)",
        "Read(~/.murmurent/runs/*.env.json)",
        "Read(~/.murmurent_backups/reset_*.tgz)",
    ]


def test_the_public_half_of_a_key_is_not_closed(home):
    rules = _cc.secret_read_rules()
    assert not any(".pub" in rule for rule in rules)
    assert not any(rule.endswith("/keys/**)") or rule.endswith("/keys/*)") for rule in rules)
    # A wildcard after a key's name would close the .pub beside it.
    assert not any("ed25519*" in rule for rule in rules)


def test_the_copy_the_keyring_keeps_of_a_key_is_closed_too(home):
    rules = _cc.secret_read_rules()
    for key in ("keyring/identity.age.key", "keys/id_ed25519", "keys/centre_root_ed25519", "age/mayor.key"):
        assert f"Read(~/.murmurent/{key})" in rules and f"Read(~/.murmurent/{key}.bak)" in rules


def test_listing_the_rules_creates_nothing(home):
    _cc.secret_read_rules()
    assert list(home.iterdir()) == []


def test_a_murmurent_folder_outside_home_is_named_from_the_top_of_the_disk(home, monkeypatch):
    monkeypatch.setenv("MURMURENT_HOME", "/srv/lab/murmurent_state")
    rules = _cc.secret_read_rules()
    assert "Read(//srv/lab/murmurent_state/keyring/identity.age.key)" in rules
    assert "Read(//srv/lab/murmurent_state/cores/*/google_calendar.json)" in rules
    # A single leading slash would mean the folder of the settings file.
    assert not any(rule.startswith("Read(/srv") for rule in rules)
    # The Slack tokens do not move with the murmurent folder.
    assert "Read(~/.config/murmurent/slack-token*)" in rules


@pytest.mark.parametrize("path, rule", [
    ("{home}/.config/x", "~/.config/x"),
    ("{home}", "~"),
    ("/etc/x", "//etc/x"),
    ("/etc/x/", "//etc/x"),
    ("/", "/"),
    # a character a rule reads as a wildcard, in the folder's own name
    ("/srv/lab [new]/a*b/c?", "//srv/lab \\[new\\]/a\\*b/c\\?"),
    ("{home}/run[1]", "~/run\\[1\\]"),
])
def test_rule_path(home, path, rule):
    assert _cc._rule_path(Path(path.format(home=home))) == rule


def test_a_tilde_in_the_setting_is_not_expanded_because_murmurent_does_not(home, monkeypatch):
    """The rule has to name the folder the key is really kept in."""
    from murmurent.core import keyring
    monkeypatch.chdir(home)
    monkeypatch.setenv("MURMURENT_HOME", "~/state")
    kept = Path(os.path.abspath(keyring.identity_path()))
    assert kept == home / "~" / "state" / "keyring" / "identity.age.key"
    assert "Read(~/~/state/keyring/identity.age.key)" in _cc.secret_read_rules()


def test_the_job_folder_is_named_where_the_job_code_keeps_it(home, monkeypatch):
    """The job code expands a ~ in the setting and follows links; the key code
    does neither. Both places get a rule, and the usual setup gets one."""
    from murmurent.core import run_cards
    assert [rule for rule in _cc.secret_read_rules() if "/runs/" in rule] == ["Read(~/.murmurent/runs/*.env.json)"]
    monkeypatch.chdir(home)
    monkeypatch.setenv("MURMURENT_HOME", "~/state")
    rules = _cc.secret_read_rules()
    assert not (home / "state").exists()                      # working it out created nothing
    assert run_cards.runs_dir() == home / "state" / "runs"
    assert "Read(~/state/runs/*.env.json)" in rules and "Read(~/~/state/runs/*.env.json)" in rules
    real = home / "real"
    real.mkdir()
    (home / "link").symlink_to(real)
    monkeypatch.setenv("MURMURENT_HOME", str(home / "link"))
    rules = _cc.secret_read_rules()
    assert "Read(~/real/runs/*.env.json)" in rules and "Read(~/link/runs/*.env.json)" in rules


def test_a_relative_murmurent_folder_is_named_in_full(home, monkeypatch):
    monkeypatch.chdir(home)
    monkeypatch.setenv("MURMURENT_HOME", "state/here")
    assert "Read(~/state/here/keyring/identity.age.key)" in _cc.secret_read_rules()
    monkeypatch.setenv("MURMURENT_HOME", "/srv/state/")
    assert "Read(//srv/state/keyring/identity.age.key)" in _cc.secret_read_rules()
    assert _cc.missing_permission_rules({"permissions": _cc.permission_rules()}) == []


def test_a_murmurent_folder_with_a_wildcard_in_its_name_closes_only_itself(home, monkeypatch):
    monkeypatch.setenv("MURMURENT_HOME", "/srv/lab*/state")
    rules = _cc.secret_read_rules()
    assert "Read(//srv/lab\\*/state/keyring/identity.age.key)" in rules
    assert "Read(//srv/lab\\*/state/cores/*/google_calendar.json)" in rules      # murmurent's own * stays one


# --- the rule on the publish tool --------------------------------------------


@pytest.mark.parametrize("version, rule", [
    (None, TOOL),                   # unknown: the form every version reads
    ((2, 1, 351), TOOL),
    ((2, 1, 352), PUSH),
    ((2, 1, 357), PUSH),
    ((2, 2, 0), PUSH),
    ((3, 0, 0), PUSH),
    ((1, 9, 999), TOOL),
])
def test_the_publish_rule_follows_the_version(home, version, rule):
    assert _cc.permission_rules(version)["ask"] == [rule]


@pytest.mark.parametrize("said, code, version", [
    (b"2.1.357 (Claude Code)\n", 0, (2, 1, 357)),
    (b"  10.20.30-beta\n", 0, (10, 20, 30)),
    (b"no numbers here\n", 0, None),
    (b"", 0, None),
    (b"\xff\xfe\x80", 0, None),                                    # bytes that are not text
    (b"\xff 2.1.357\n", 0, None),
    # Anything but a version at the start is unknown, which gives the wider rule.
    (b"claude needs Node.js 18.0.0 or later\n", 0, None),
    (b"2.1.357 (Claude Code)\n", 1, None),                           # a claude that failed
])
def test_claude_code_version_reads_what_claude_says(monkeypatch, said, code, version):
    monkeypatch.setattr(_cc.shutil, "which", lambda name: "/usr/bin/claude")
    monkeypatch.setattr(_cc.subprocess, "run",
                        lambda *a, **k: subprocess.CompletedProcess(a, code, stdout=said, stderr=b""))
    assert REAL_VERSION() == version


def test_claude_code_version_is_unknown_without_claude(monkeypatch):
    monkeypatch.setattr(_cc.shutil, "which", lambda name: None)
    assert REAL_VERSION() is None


def test_claude_code_version_is_unknown_when_claude_does_not_answer(monkeypatch):
    def hangs(*a, **k):
        raise subprocess.TimeoutExpired(a, 30)
    monkeypatch.setattr(_cc.shutil, "which", lambda name: "/usr/bin/claude")
    monkeypatch.setattr(_cc.subprocess, "run", hangs)
    assert REAL_VERSION() is None


# --- what the install writes -------------------------------------------------


def test_install_writes_the_rules(home):
    perms = _install(home)["permissions"]
    assert perms["deny"] == _cc.secret_read_rules()
    assert perms["ask"] == [TOOL]
    assert _state(home) == {str(home / ".claude" / "settings.json"): {"deny": perms["deny"], "ask": [TOOL]}}


def test_install_twice_changes_nothing(home):
    target = home / ".claude" / "settings.json"
    _install(home)
    first = target.read_text(encoding="utf-8")
    state = _state(home)
    _, changed = _cc.install(target, backup=False, mcp_path=home / ".claude.json")
    assert changed is False
    assert target.read_text(encoding="utf-8") == first
    assert _state(home) == state


def test_a_members_own_rules_stay_where_they_are(home):
    _write(home, {"permissions": {"allow": ["Bash(ls *)"], "deny": ["Read(~/.ssh/**)", "Bash(curl *)"],
                                  "ask": ["Bash(git push *)"], "defaultMode": "acceptEdits"}})
    perms = _install(home)["permissions"]
    assert perms["allow"] == ["Bash(ls *)"]
    assert perms["defaultMode"] == "acceptEdits"
    assert perms["deny"] == ["Read(~/.ssh/**)", "Bash(curl *)"] + _cc.secret_read_rules()
    assert perms["ask"] == ["Bash(git push *)", TOOL]


def test_a_rule_the_member_already_had_is_not_counted_as_murmurents(home, monkeypatch):
    mine = "Read(~/.config/murmurent/slack-token*)"
    _write(home, {"permissions": {"deny": [mine], "ask": [TOOL]}})
    perms = _install(home)["permissions"]
    assert perms["deny"].count(mine) == 1 and perms["ask"] == [TOOL]
    ours = _state(home)[str(home / ".claude" / "settings.json")]
    assert mine not in ours["deny"] and ours["ask"] == []
    # Claude Code is upgraded: murmurent now wants the narrow rule, and the
    # member's own rule on the whole tool is not murmurent's to take out.
    monkeypatch.setattr(_cc, "claude_code_version", lambda: (2, 1, 357))
    assert _install(home)["permissions"]["ask"] == [TOOL, PUSH]


def test_an_upgrade_of_claude_code_narrows_murmurents_own_rule(home, monkeypatch):
    assert _install(home)["permissions"]["ask"] == [TOOL]
    monkeypatch.setattr(_cc, "claude_code_version", lambda: (2, 1, 352))
    assert _install(home)["permissions"]["ask"] == [PUSH]
    # and a downgrade widens it again
    monkeypatch.setattr(_cc, "claude_code_version", lambda: (2, 1, 300))
    assert _install(home)["permissions"]["ask"] == [TOOL]


def test_a_moved_murmurent_folder_moves_murmurents_rules(home, monkeypatch):
    before = _install(home)["permissions"]["deny"]
    assert "Read(~/.murmurent/keyring/identity.age.key)" in before
    state = home / ".murmurent" / _cc.RULES_STATE_FILE
    monkeypatch.setenv("MURMURENT_HOME", str(home / "elsewhere"))
    target = home / ".claude" / "settings.json"
    _cc.install(target, backup=False, mcp_path=home / ".claude.json", rules_state=state)
    after = json.loads(target.read_text(encoding="utf-8"))["permissions"]["deny"]
    assert "Read(~/elsewhere/keyring/identity.age.key)" in after
    assert "Read(~/.murmurent/keyring/identity.age.key)" not in after
    assert "Read(~/.config/murmurent/slack-token*)" in after


@pytest.mark.parametrize("odd", [
    {"permissions": ["Read(x)"]},
    {"permissions": "none"},
    {"permissions": None},
    {"permissions": {"deny": "Read(x)"}},
    {"permissions": {"ask": {"a": 1}}},
    {"permissions": {"deny": ["Read(x)", {"rule": "y"}]}},      # a rule that is no text
    {"permissions": {"deny": [["Read(x)"]], "ask": []}},
    {"permissions": {"ask": [None]}},
])
def test_permissions_of_an_unexpected_shape_are_left_alone(home, odd):
    _write(home, dict(odd))
    settings = _install(home)
    assert settings["permissions"] == odd["permissions"]
    assert "hooks" in settings                      # the rest of the install still happened


def test_a_damaged_note_of_murmurents_rules_does_not_stop_the_install(home):
    state = home / ".murmurent" / _cc.RULES_STATE_FILE
    state.parent.mkdir(parents=True)
    for text in ("not json", "[1, 2]", json.dumps({str(home / ".claude" / "settings.json"): "x"}),
                 json.dumps({str(home / ".claude" / "settings.json"): {"deny": "x", "ask": [1, None]}})):
        state.write_text(text, encoding="utf-8")
        assert _install(home)["permissions"]["ask"] == [TOOL]


def test_a_note_that_claims_a_members_rule_does_not_cost_them_the_rule(home):
    """The note is a file anyone with the account can write. Whatever it says,
    only a rule shaped like one of murmurent's is ever taken out."""
    mine = {"deny": ["Read(~/.ssh/**)", "Bash(curl *)", "Read(~/.aws/credentials)"], "ask": ["Bash(git push *)"]}
    _write(home, {"permissions": json.loads(json.dumps(mine))})
    state = home / ".murmurent" / _cc.RULES_STATE_FILE
    state.parent.mkdir(parents=True)
    state.write_text(json.dumps({str(home / ".claude" / "settings.json"): mine}), encoding="utf-8")
    perms = _install(home)["permissions"]
    assert perms["deny"][:3] == mine["deny"]
    assert perms["ask"][0] == "Bash(git push *)"


@pytest.mark.parametrize("rule, shaped", [
    ("mcp__murmurent-oracle__oracle_publish_draft", True),
    ("mcp__murmurent-oracle__oracle_publish_draft(push:true)", True),
    ("Read(~/.murmurent/keys/id_ed25519)", True),
    ("Read(//old/place/keyring/identity.age.key)", True),      # where the folder used to be
    ("Read(~/.config/murmurent/groups/*/slack-token*)", True),
    ("Read(~/.ssh/**)", False),
    ("Read(~/.ssh/id_ed25519)", False),                         # the same name in another folder is a member's
    ("Read(~/work/mayor.key)", False),
    ("Read(~/backups/reset_*.tgz)", False),
    ("Read(~/.murmurent/keys/id_ed25519.pub)", False),
    ("Bash(curl *)", False),
    ("mcp__murmurent-oracle__oracle_search", False),
    ("Edit(~/.murmurent/keys/id_ed25519)", False),
    ("", False),
])
def test_which_rules_murmurent_may_take_out_again(home, rule, shaped):
    assert _cc._murmurents_shape(rule) is shaped


@pytest.mark.parametrize("spoil", ["a folder", "the murmurent folder is a file"])
def test_a_note_that_cannot_be_written_does_not_stop_the_install(home, spoil):
    """The settings are written first. Losing the note only means murmurent
    leaves those rules in place from then on."""
    state = home / ".murmurent" / _cc.RULES_STATE_FILE
    if spoil == "a folder":
        state.mkdir(parents=True)
    else:
        state.parent.write_text("not a folder", encoding="utf-8")
    target = home / ".claude" / "settings.json"
    notes: list[str] = []
    _cc.install(target, backup=False, mcp_path=home / ".claude.json", notes=notes)
    perms = json.loads(target.read_text(encoding="utf-8"))["permissions"]
    assert perms["deny"] == _cc.secret_read_rules() and perms["ask"] == [TOOL]
    notes = _rule_notes(notes)
    assert len(notes) == 1 and "could not note" in notes[0] and str(state) in notes[0]


def test_the_install_says_so_when_it_leaves_the_rules_out(home):
    _write(home, {"permissions": {"deny": "Read(x)"}})
    notes: list[str] = []
    _cc.install(home / ".claude" / "settings.json", backup=False, mcp_path=home / ".claude.json", notes=notes)
    notes = _rule_notes(notes)
    assert len(notes) == 1 and "were not written" in notes[0]
    notes = []
    _write(home, {})
    _cc.install(home / ".claude" / "settings.json", backup=False, mcp_path=home / ".claude.json", notes=notes)
    assert _rule_notes(notes) == []


def test_odd_permissions_and_a_note_that_cannot_be_written_give_one_true_message(home):
    """Nothing of murmurent's changed, so there is no note to keep and nothing
    may say the rules are written."""
    _write(home, {"permissions": None})
    (home / ".murmurent" / _cc.RULES_STATE_FILE).mkdir(parents=True)
    notes: list[str] = []
    _cc.install(home / ".claude" / "settings.json", backup=False, mcp_path=home / ".claude.json", notes=notes)
    notes = _rule_notes(notes)
    assert len(notes) == 1 and "were not written" in notes[0]


def test_no_note_is_kept_when_murmurent_added_nothing(home):
    _write(home, {"permissions": {"deny": "odd"}})
    _install(home)
    assert not (home / ".murmurent" / _cc.RULES_STATE_FILE).exists()


def test_the_same_short_name_in_two_folders_is_two_files(home, monkeypatch):
    """The note is kept under the file's full path. Kept under the name as
    typed, a rule a member wrote in the second folder was taken for
    murmurent's and removed."""
    one, two = home / "one", home / "two"
    one.mkdir()
    two.mkdir()
    (two / "settings.json").write_text(json.dumps({"permissions": {"ask": [TOOL]}}), encoding="utf-8")
    monkeypatch.chdir(one)
    _cc.install(Path("settings.json"), backup=False, mcp_path=home / ".claude.json")     # adds the tool rule
    monkeypatch.setattr(_cc, "claude_code_version", lambda: (2, 1, 352))
    monkeypatch.chdir(two)
    _cc.install(Path("settings.json"), backup=False, mcp_path=home / ".claude.json")
    ask = json.loads((two / "settings.json").read_text(encoding="utf-8"))["permissions"]["ask"]
    assert TOOL in ask                                                  # the member's own rule is still there
    assert set(_state(home)) == {str(one / "settings.json"), str(two / "settings.json")}


def test_one_file_reached_by_two_spellings_is_one_entry(home, monkeypatch):
    folder = home / "one"
    folder.mkdir()
    monkeypatch.chdir(folder)
    _cc.install(Path("settings.json"), backup=False, mcp_path=home / ".claude.json")
    monkeypatch.setattr(_cc, "claude_code_version", lambda: (2, 1, 352))
    _cc.install(folder / "settings.json", backup=False, mcp_path=home / ".claude.json")
    ask = json.loads((folder / "settings.json").read_text(encoding="utf-8"))["permissions"]["ask"]
    assert ask == [PUSH]                                                # murmurent's older rule went
    assert set(_state(home)) == {str(folder / "settings.json")}


def test_two_settings_files_keep_separate_notes(home):
    _install(home)
    other = home / "other" / "settings.json"
    _cc.install(other, backup=False, mcp_path=home / ".claude.json")
    assert set(_state(home)) == {str(home / ".claude" / "settings.json"), str(other)}


# --- what is missing, and what the doctor says -------------------------------


def test_missing_permission_rules(home):
    assert _cc.missing_permission_rules({}) == _cc.secret_read_rules() + [PUSH]
    assert _cc.missing_permission_rules({"permissions": "odd"}) == _cc.secret_read_rules() + [PUSH]
    assert _cc.missing_permission_rules({"permissions": {"deny": [{"a": 1}, None], "ask": [["x"]]}}) \
        == _cc.secret_read_rules() + [PUSH]
    assert _cc.missing_permission_rules(_install(home)) == []
    # either form of the rule on the publish tool will do, and so will a deny
    for perms in ({"ask": [PUSH]}, {"ask": [TOOL]}, {"deny": [TOOL]}):
        settings = {"permissions": {"deny": _cc.secret_read_rules() + perms.get("deny", []), "ask": perms.get("ask", [])}}
        assert _cc.missing_permission_rules(settings) == []
    settings = {"permissions": {"deny": _cc.secret_read_rules()[1:], "ask": [TOOL]}}
    assert _cc.missing_permission_rules(settings) == ["Read(~/.config/murmurent/slack-token*)"]


def test_the_doctor_reports_the_rules(home, monkeypatch):
    monkeypatch.setenv("MURMURENT_CC_DIR", str(home / ".claude"))
    assert doctor_cmd.check_permission_rules().status == doctor_cmd.WARN      # no settings file
    _install(home)
    assert doctor_cmd.check_permission_rules().status == doctor_cmd.OK
    _write(home, {"hooks": {}})
    check = doctor_cmd.check_permission_rules()
    assert check.status == doctor_cmd.WARN
    assert "murmurent install --hooks" in check.fix


@pytest.mark.parametrize("odd", [None, [], "x", {"deny": None}, {"deny": [1]}, {"ask": "x"}])
def test_the_doctor_does_not_send_an_odd_permissions_entry_back_to_the_install(home, monkeypatch, odd):
    """The install leaves such an entry alone, so running it again mends nothing."""
    monkeypatch.setattr(doctor_cmd, "_cc_dir", lambda: home / ".claude")
    _write(home, {"permissions": odd})
    check = doctor_cmd.check_permission_rules()
    assert check.status == doctor_cmd.WARN
    assert "not shaped" in check.detail and check.fix.startswith("make ")


def test_the_doctor_warns_on_a_settings_file_that_is_not_text(home, monkeypatch):
    monkeypatch.setattr(doctor_cmd, "_cc_dir", lambda: home / ".claude")
    (home / ".claude").mkdir()
    (home / ".claude" / "settings.json").write_bytes(b"\xff\xfe{}")
    assert doctor_cmd.check_permission_rules().status == doctor_cmd.WARN
