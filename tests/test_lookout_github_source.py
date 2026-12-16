"""The watch list carries GitHub's new and trending repositories (issue 394),
and the lookout reads them without treating popularity as a finding."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SECTION = "## GitHub: new repositories rising fast"


def _section(text: str, heading: str) -> str:
    start = text.index(heading)
    end = text.find("\n## ", start + len(heading))
    return text[start:] if end == -1 else text[start:end]


def test_watch_list_has_github_rows():
    sec = _section((ROOT / "docs" / "watch.md").read_text(), SECTION)
    assert "https://api.github.com/search/repositories?q=topic:" in sec
    assert "created:>=" in sec  # only what is new since the last report
    assert "https://github.com/trending/" in sec
    for topic in ("mcp", "claude-code", "ai-agents"):
        assert f"`{topic}`" in sec
    assert "Popularity is not a finding" in sec
    # every table row carries a read date, like the rest of the list
    rows = [l for l in sec.splitlines() if l.startswith("| GitHub")]
    assert len(rows) == 2 and all(l.rstrip().endswith("2026-12-16 |") for l in rows)


def test_lookout_reads_the_github_section():
    agent = (ROOT / "agents" / "lookout.md").read_text()
    flat = " ".join(agent.split())
    assert '"GitHub: new repositories rising fast"' in flat
    assert "never reported because it is popular" in flat
