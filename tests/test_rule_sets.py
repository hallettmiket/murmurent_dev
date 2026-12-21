"""
Purpose: The short set of rules for a small model: the list a person keeps,
         the install option that uses it, and the graded cases that try it.
Author:  Mike Hallett
Date:    2026-12-21
Input:   Throwaway commons folders; the repository's own rules/short/keep.yaml.
Output:  Pass or fail.
"""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from murmurent.core import rule_sets as rs
from murmurent.core.harness_opencode import OpenCodeProfile

REPO = Path(__file__).resolve().parents[1]


def _commons(tmp_path: Path, keep: object = ("data-storage.md", "voice.md")) -> Path:
    root = tmp_path / "commons"
    (root / "rules" / "short").mkdir(parents=True)
    (root / "rules" / "local").mkdir()
    (root / "agents").mkdir()
    (root / "output_styles").mkdir()
    (root / "rules" / "data-storage.md").write_text("FULL data rule")
    (root / "rules" / "voice.md").write_text("FULL voice rule")
    (root / "rules" / "slack.md").write_text("FULL slack rule")
    (root / "rules" / "local" / "site.md").write_text("LOCAL site rule")
    (root / "rules" / "short" / "data-storage.md").write_text("SHORT data rule")
    (root / "output_styles" / "plain_english.md").write_text("STYLE")
    (root / "agents" / "oracle.md").write_text("---\nname: oracle\ndescription: memory\n---\nBody.\n")
    if keep is not None:
        (root / "rules" / "short" / "keep.yaml").write_text(yaml.safe_dump({"keep": list(keep)}))
    return root


def test_short_set_is_the_list_in_its_order_with_the_shorter_text(tmp_path):
    root = _commons(tmp_path, keep=("voice.md", "data-storage.md"))
    files = rs.short_rules(root)
    assert [f.read_text() for f in files] == ["FULL voice rule", "SHORT data rule"]


def test_full_set_is_every_shared_rule_and_never_local_or_short(tmp_path):
    root = _commons(tmp_path)
    assert [f.name for f in rs.full_rules(root)] == ["data-storage.md", "slack.md", "voice.md"]
    assert all(f.parent.name == "rules" for f in rs.full_rules(root))


@pytest.mark.parametrize("keep, says", [
    (None, "no short list"),
    ((), "at least one rule"),
    (("missing.md",), "no such rule"),
    (("../agents/oracle.md",), "not the name of a rule file"),
    (("local/site.md",), "not the name of a rule file"),
    (("voice.md", "voice.md"), "twice"),
    (("keep.yaml",), "not the name of a rule file"),
    ((3,), "not the name of a rule file"),
])
def test_a_bad_short_list_is_refused_with_the_reason(tmp_path, keep, says):
    root = _commons(tmp_path, keep=keep)
    with pytest.raises(rs.RuleSetError, match=says):
        rs.short_rules(root)


def test_a_short_list_that_is_not_yaml_is_refused(tmp_path):
    root = _commons(tmp_path)
    (root / "rules" / "short" / "keep.yaml").write_text("keep: [voice.md\n")
    with pytest.raises(rs.RuleSetError, match="cannot be read"):
        rs.short_rules(root)


def test_the_repository_s_own_short_list_is_valid_and_shorter():
    short = sum(len(f.read_text()) for f in rs.short_rules(REPO))
    full = sum(len(f.read_text()) for f in rs.full_rules(REPO))
    assert 0 < short < full / 2
    # the two rules a graded agent is always held to stay in the short set
    assert {"headline_first.md", "data-storage.md"} <= {f.name for f in rs.short_rules(REPO)}


def test_install_with_short_rules_writes_only_the_short_set(tmp_path):
    root, home = _commons(tmp_path), tmp_path / "home"
    report = OpenCodeProfile().install(home, root, short_rules=True)
    text = (home / ".config" / "opencode" / "AGENTS.md").read_text()
    assert "SHORT data rule" in text and "FULL voice rule" in text
    for absent in ("FULL data rule", "FULL slack rule", "LOCAL site rule", "STYLE"):
        assert absent not in text
    assert any("short set" in n for n in report.notes)


def test_install_without_it_writes_every_rule_as_before(tmp_path):
    root, home = _commons(tmp_path), tmp_path / "home"
    OpenCodeProfile().install(home, root)
    text = (home / ".config" / "opencode" / "AGENTS.md").read_text()
    for present in ("FULL data rule", "FULL slack rule", "FULL voice rule", "LOCAL site rule", "STYLE"):
        assert present in text
    assert "SHORT data rule" not in text


def test_install_with_a_bad_short_list_writes_nothing_and_says_why(tmp_path):
    root, home = _commons(tmp_path, keep=("missing.md",)), tmp_path / "home"
    report = OpenCodeProfile().install(home, root, short_rules=True)
    assert not (home / ".config" / "opencode").exists()
    assert any("no such rule" in s and "--full-rules" in s for s in report.skipped)


def test_a_dry_run_writes_nothing_and_remembers_nothing(tmp_path, monkeypatch):
    from murmurent.core import repo

    machine = tmp_path / "machine.yaml"
    monkeypatch.setattr(repo, "MACHINE_SETTINGS_FILE", machine)
    root, home = _commons(tmp_path), tmp_path / "home"
    OpenCodeProfile().install(home, root, short_rules=True, dry_run=True)
    assert not machine.exists() and not (home / ".config" / "opencode" / "AGENTS.md").exists()


def test_the_choice_is_remembered_and_other_settings_are_kept(tmp_path, monkeypatch):
    from murmurent.core import repo

    machine = tmp_path / "machine.yaml"
    machine.write_text("harnesses: [opencode]\n")
    monkeypatch.setattr(repo, "MACHINE_SETTINGS_FILE", machine)
    assert rs.machine_choice() == rs.FULL
    rs.set_machine_choice(rs.SHORT)
    assert rs.machine_choice() == rs.SHORT
    assert yaml.safe_load(machine.read_text())["harnesses"] == ["opencode"]
    rs.set_machine_choice(rs.FULL)
    assert rs.machine_choice() == rs.FULL and "opencode_rules" not in machine.read_text()
    machine.write_text(": not yaml [")
    assert rs.machine_choice() == rs.FULL


def test_a_later_plain_install_keeps_the_remembered_choice(tmp_path, monkeypatch):
    from murmurent.core import repo

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.setattr(repo, "MACHINE_SETTINGS_FILE", tmp_path / "machine.yaml")
    root = _commons(tmp_path)
    agents_md = OpenCodeProfile().install_paths(home).rules   # conftest moves the real home's settings
    OpenCodeProfile().install(home, root, short_rules=True)
    assert "FULL slack rule" not in agents_md.read_text()
    OpenCodeProfile().install(home, root)                       # nothing said: still short
    assert "FULL slack rule" not in agents_md.read_text()
    OpenCodeProfile().install(home, root, short_rules=False)    # --full-rules
    assert "FULL slack rule" in agents_md.read_text()
    OpenCodeProfile().install(home, root)                       # and that is remembered too
    assert "FULL slack rule" in agents_md.read_text()


def test_graded_cases_can_be_given_the_short_set(tmp_path):
    from murmurent.core import agent_eval as ae

    root = _commons(tmp_path)
    short, full = ae.commons_rules(root, short=True), ae.commons_rules(root)
    assert "SHORT data rule" in short and "FULL slack rule" not in short and "LOCAL" not in short
    assert "FULL data rule" in full and "FULL slack rule" in full and "LOCAL" not in full
    (root / "rules" / "short" / "keep.yaml").write_text("keep: [missing.md]\n")
    with pytest.raises(ae.EvalError, match="--agent-short-rules"):
        ae.commons_rules(root, short=True)


def test_the_install_command_refuses_the_option_for_another_harness():
    from click.testing import CliRunner

    from murmurent.cli import cli

    result = CliRunner().invoke(cli, ["install", "--harness", "claude_code", "--short-rules", "--dry-run"])
    assert result.exit_code != 0 and "go with --harness opencode" in result.output
