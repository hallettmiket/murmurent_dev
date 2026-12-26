"""
Purpose: Validate the ported agent registry and the loader in ``murmurent.core.agents``.
Author: Mike Hallett (with Claude Code)
Date: 2026-05-06
Input: ``agents/`` directory at the repo root + synthetic agent files for negative tests.
Output: pytest cases asserting all eight agents load with valid frontmatter.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from murmurent.core.agents import (
    VALID_CATEGORY_VALUES,
    VALID_FREEZE_VALUES,
    load_agent,
    load_registry,
)
from murmurent.core.frontmatter import FrontmatterError

REPO_AGENTS_DIR = Path(__file__).resolve().parents[1] / "agents"
# receptionist was deprecated in #38 (its only surface, the inbound-SEA
# dashboard panel, was removed; the SEA backend stays but dormant).
EXPECTED_AGENTS = {
    "adversary",
    "artist",
    "blacksmith",
    "bookworm",
    "millwright",
    "centre_millwright",
    "clerk",
    "conscience",
    "detective",
    "inspector",
    "docent",
    "judge",
    "lab_oracle",
    "oracle",
    "prospector",
    "lookout",
    "registrar",
    "lawyer",
    "scribe",
    "security_guard",
    "teacher",
}

# Commons-agent categories (#38). The rest default to "member".
EXPECTED_CATEGORY = {
    "registrar": "administrative",
    "centre_millwright": "administrative",
    "clerk": "administrative",
    "lookout": "administrative",
    "judge": "question-support",
}


def test_registry_contains_all_expected_agents() -> None:
    registry = load_registry(REPO_AGENTS_DIR)
    names = {record.name for record in registry}
    assert names == EXPECTED_AGENTS


def test_each_agent_has_required_new_fields() -> None:
    for record in load_registry(REPO_AGENTS_DIR):
        assert record.freeze in VALID_FREEZE_VALUES, record
        assert record.category in VALID_CATEGORY_VALUES, record
        assert isinstance(record.required_tools, tuple)
        assert isinstance(record.denied_tools, tuple)
        assert isinstance(record.defaults, dict)
        assert record.description, f"{record.name} missing description"


def test_agent_categories_match_expected() -> None:
    registry = {r.name: r for r in load_registry(REPO_AGENTS_DIR)}
    for name, record in registry.items():
        assert record.category == EXPECTED_CATEGORY.get(name, "member"), name


def test_descriptions_dropped_the_verdict_boilerplate() -> None:
    """The "MUST: first line…" prefix was removed from every description in #38;
    the rule lives in rules/headline_first.md + each agent body, not the blurb."""
    for record in load_registry(REPO_AGENTS_DIR):
        assert "MUST: first line" not in record.description, record.name


def test_load_agent_rejects_invalid_category(tmp_path: Path) -> None:
    bad = tmp_path / "bad.md"
    bad.write_text(
        "---\nname: bad\nfreeze: personal\ncategory: purple\n---\n\nbody\n",
        encoding="utf-8",
    )
    with pytest.raises(FrontmatterError):
        load_agent(bad)


def test_security_guard_is_frozen() -> None:
    registry = {r.name: r for r in load_registry(REPO_AGENTS_DIR)}
    assert registry["security_guard"].freeze == "frozen"
    assert "WebFetch" in registry["security_guard"].denied_tools


# --- Tool denials must reach Claude Code (lookout, 2026-11-27) -------------
#
# Claude Code reads ``tools`` and ``disallowedTools`` and silently ignores any
# other frontmatter field, so murmurent's ``denied_tools`` on its own denies
# nothing. Every agent therefore carries both lines with the same list, and the
# registry refuses a file where they differ.


def test_denied_tools_mirrored_as_disallowed_tools() -> None:
    for path in sorted(REPO_AGENTS_DIR.glob("*.md")):
        fm, _ = _front_matter_and_body(path)
        denied = list(fm.get("denied_tools") or [])
        disallowed = list(fm.get("disallowedTools") or [])
        assert denied == disallowed, (
            f"{path.stem}: denied_tools {denied} != disallowedTools {disallowed}; "
            "only disallowedTools is honoured by Claude Code, keep the two equal")
        if denied:
            assert "disallowedTools" in fm, f"{path.stem}: add a disallowedTools line"


def test_tools_line_when_present_matches_required_tools() -> None:
    """``tools`` is a ceiling in Claude Code (everything else, MCP connectors
    and the Agent tool included, is withheld), so it is not written by default.
    An agent that does set it must list exactly its ``required_tools``."""
    for path in sorted(REPO_AGENTS_DIR.glob("*.md")):
        fm, _ = _front_matter_and_body(path)
        if "tools" in fm:
            assert list(fm["tools"]) == list(fm.get("required_tools") or []), path.stem


def test_load_agent_reads_disallowed_tools_alone(tmp_path: Path) -> None:
    f = tmp_path / "cc_style.md"
    f.write_text(
        "---\nname: cc_style\nfreeze: personal\ndescription: x\n"
        "disallowedTools: [Edit, Write]\n---\n\nbody\n", encoding="utf-8")
    assert load_agent(f).denied_tools == ("Edit", "Write")


def test_load_agent_refuses_drift_between_denied_and_disallowed(tmp_path: Path) -> None:
    f = tmp_path / "drift.md"
    f.write_text(
        "---\nname: drift\nfreeze: personal\ndescription: x\n"
        "denied_tools: [Edit]\ndisallowedTools: [Write]\n---\n\nbody\n",
        encoding="utf-8")
    with pytest.raises(FrontmatterError, match="disallowedTools"):
        load_agent(f)


def test_load_agent_rejects_invalid_freeze(tmp_path: Path) -> None:
    bad = tmp_path / "bad.md"
    bad.write_text(
        "---\nname: bad\nfreeze: blue\n---\n\nbody\n",
        encoding="utf-8",
    )
    with pytest.raises(FrontmatterError):
        load_agent(bad)


# --- Which agent works where, and optional helpers (rules/optional_helpers.md) ---

HARNESSES = ("claude_code", "antigravity", "faraday")
HARNESS_STATUSES = {"verified", "degraded", "untested"}

# Plugins, skills and connectors from outside the commons that an agent may
# use when present. An agent may name one only under "## Optional helpers".
OUTSIDE_HELPERS = (
    "deep-research", "ip-legal", "`Legal` plugin", "Research Desk", "Bio Research",
    "`pubmed` plugin", "PubMed connector", "claude-security",
    "Artifact tool", "claude.ai artifact",
)


def _front_matter_and_body(path: Path) -> tuple[dict, str]:
    import yaml
    text = path.read_text(encoding="utf-8")
    end = text.index("\n---", 4)
    return yaml.safe_load(text[4:end]) or {}, text[end + 4:]


def test_every_agent_declares_its_harnesses() -> None:
    for path in sorted(REPO_AGENTS_DIR.glob("*.md")):
        fm, _ = _front_matter_and_body(path)
        block = fm.get("harnesses")
        assert isinstance(block, dict), f"{path.stem}: no harnesses block"
        for h in HARNESSES:
            entry = block.get(h)
            assert isinstance(entry, dict), f"{path.stem}: no entry for {h}"
            assert entry.get("status") in HARNESS_STATUSES, (path.stem, h, entry)
            assert entry.get("checked"), f"{path.stem}/{h}: no checked date"
            if entry["status"] == "verified":
                assert entry.get("evidence"), f"{path.stem}/{h}: verified without evidence"
                ev = REPO_AGENTS_DIR.parent / entry["evidence"]
                assert ev.exists(), f"{path.stem}/{h}: evidence {entry['evidence']} missing"
            if entry["status"] == "degraded":
                assert entry.get("note"), f"{path.stem}/{h}: degraded without a note"


def test_outside_helpers_only_under_optional_helpers() -> None:
    heading = "## Optional helpers"
    for path in sorted(REPO_AGENTS_DIR.glob("*.md")):
        fm, body = _front_matter_and_body(path)
        assert "helpers" not in fm, f"{path.stem}: helpers belong in the body, not front matter"
        if heading in body:
            before, after = body.split(heading, 1)
            # The section ends at the next level-two heading.
            rest = after.split("\n## ", 1)
            section, outside = rest[0], before + (rest[1] if len(rest) > 1 else "")
        else:
            section, outside = "", body
        for helper in OUTSIDE_HELPERS:
            assert helper not in outside, (
                f"{path.stem} names {helper!r} outside its '## Optional helpers' section")


def test_harness_matrix_script_runs(tmp_path: Path) -> None:
    import subprocess, sys
    runs = tmp_path / "runs.tsv"
    runs.write_text("2026-11-22\tclaude_code\tclaude-x\tlawyer\tClear\n", encoding="utf-8")
    script = REPO_AGENTS_DIR.parent / "scripts" / "harness_matrix.py"
    out = subprocess.run([sys.executable, str(script), "--agents", str(REPO_AGENTS_DIR),
                          "--runs", str(runs)], capture_output=True, text=True, check=True).stdout
    assert "| lawyer |" in out and "1 run recorded" in out


# --- Effort (lookout report #460, item 2) ----------------------------------
#
# Claude Code reads ``effort`` in an agent's front matter and uses it in place
# of the session's level. From 2.1.354 a session on the newest models starts
# at medium, so the agents that give a verdict name their own.

EFFORT_LEVELS = ("low", "medium", "high", "xhigh", "max")
VERDICT_AGENTS = ("adversary", "conscience", "detective", "judge", "lawyer")


def test_agents_that_give_a_verdict_name_their_effort() -> None:
    for name in VERDICT_AGENTS:
        fm, _ = _front_matter_and_body(REPO_AGENTS_DIR / f"{name}.md")
        assert fm.get("effort") == "high", f"{name}: effort is {fm.get('effort')!r}, not 'high'"


def test_an_effort_line_names_a_level_claude_code_knows() -> None:
    """A level Claude Code does not know is ignored without a word, which
    would leave the agent at the session's level with nobody the wiser."""
    for path in sorted(REPO_AGENTS_DIR.glob("*.md")):
        fm, _ = _front_matter_and_body(path)
        if "effort" in fm:
            assert fm["effort"] in EFFORT_LEVELS, f"{path.stem}: effort {fm['effort']!r}"


def test_the_guide_names_every_agent_that_sets_its_effort() -> None:
    """``docs/agents.md`` says which agents carry an effort line. An agent
    that gains one without the guide saying so would run at a level its
    readers do not expect."""
    guide = (REPO_AGENTS_DIR.parent / "docs" / "agents.md").read_text(encoding="utf-8")
    start = guide.index("**Effort.**")
    paragraph = guide[start:guide.index("\n\n", start)]
    names = [path.stem.replace("_", " ") for path in REPO_AGENTS_DIR.glob("*.md")]
    for path in sorted(REPO_AGENTS_DIR.glob("*.md")):
        fm, _ = _front_matter_and_body(path)
        if "effort" in fm:
            assert _names(paragraph, path.stem.replace("_", " "), names), (
                f"{path.stem} sets effort; the guide does not say so")


def _names(text: str, name: str, names: list[str]) -> bool:
    """Does ``text`` name the agent ``name``, and not only a longer agent's
    name that holds it (the centre millwright for the millwright, the lab
    oracle for the oracle)?"""
    text = " ".join(text.split())                     # a name may break over two lines
    for longer in names:
        if longer != name and name in longer:
            text = text.replace(longer, "")
    return re.search(rf"\b{re.escape(name)}\b", text) is not None


def test_one_agent_s_name_inside_another_s_does_not_count() -> None:
    names = ["millwright", "centre millwright", "oracle", "lab oracle", "judge"]
    assert not _names("the centre millwright and the lab oracle", "millwright", names)
    assert not _names("the centre millwright and the lab oracle", "oracle", names)
    assert _names("the millwright, the centre millwright and the oracle", "millwright", names)
    assert _names("the millwright, the centre millwright and the oracle", "oracle", names)
    assert not _names("the judges", "judge", names) and _names("(the judge)", "judge", names)
    assert not _names("the centre\nmillwright and the lab\n  oracle", "millwright", names)
    assert not _names("the centre\nmillwright and the lab\n  oracle", "oracle", names)
    assert _names("the centre\nmillwright", "centre millwright", names)


def test_the_other_systems_do_not_receive_the_effort_line(tmp_path: Path) -> None:
    """OpenCode and Antigravity give ``effort`` another meaning or none, so
    the files murmurent writes for them leave it out."""
    from murmurent.core import harness_antigravity, harness_opencode

    assert "effort" not in harness_opencode.AGENT_KEYS
    rendered = harness_antigravity.AntigravityProfile().render_agents(
        [REPO_AGENTS_DIR / "adversary.md"], tmp_path)
    assert rendered and "effort" in rendered[0].dropped
    assert "\neffort:" not in rendered[0].text
