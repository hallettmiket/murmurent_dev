"""Tests for ``murmurent oracle review`` (discussion #413, item 6).

The review reads Oracle entries and proposes; it never changes one. Each kind
of finding has a test, and so does the promise that nothing is written. Every
entry here is made up and lives under ``tmp_path``.
"""

from __future__ import annotations

import datetime as dt
import hashlib
from pathlib import Path

import pytest
from click.testing import CliRunner

from murmurent.cli import cli
from murmurent.core import oracle_review as rev
from murmurent.mcp import oracle_server as srv

TODAY = dt.date(2026, 12, 23)
LONG_BODY = (
    "The chrM artefact we hit in February with the older reference is patched in the "
    "newer release, so run seventeen is aligned against the newer release and the "
    "cohort keeps one reference from start to finish."
)


def write_entry(folder: Path, name: str, *, body: str = "Body.", **fields) -> Path:
    """Write a made-up entry. ``fields`` override or (with ``None``) drop a field."""
    meta = {
        "title": f"Title of {name}",
        "date": "2026-12-01",
        "project": "general",
        "sensitivity": "standard",
        "tags": "[test]",
        "sources": "['@allie']",
    }
    meta.update(fields)
    lines = ["---", *[f"{k}: {v}" for k, v in meta.items() if v is not None], "---", "", body, ""]
    path = folder / f"{name}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


@pytest.fixture
def vault(tmp_path: Path) -> Path:
    root = tmp_path / "vault"
    (root / "oracle" / "drafts").mkdir(parents=True)
    (root / ".obsidian").mkdir()
    return root


def run(folder: Path, tier: str = "personal", **kwargs) -> rev.ReviewResult:
    return rev.review({tier: folder}, today=TODAY, **kwargs)


def kinds(result: rev.ReviewResult) -> list[str]:
    return [f.kind for f in result.findings]


def snapshot(root: Path) -> dict[str, tuple[str, int]]:
    """Content hash and modification time of every file under ``root``."""
    return {
        str(p.relative_to(root)): (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
        for p in sorted(root.rglob("*")) if p.is_file()
    }


# -- a clean Oracle ----------------------------------------------------------


def test_clean_oracle_has_no_findings(vault: Path) -> None:
    write_entry(vault / "oracle", "2026-12-01_a")
    write_entry(vault / "oracle", "2026-12-02_b", title="Something else entirely")
    result = run(vault / "oracle")
    assert result.findings == []
    assert result.entries_read == {"personal": 2}
    assert "Nothing to propose." in rev.render_report(result, today=TODAY)


def test_drafts_and_index_are_not_entries(vault: Path) -> None:
    (vault / "oracle" / "drafts" / "no_frontmatter.md").write_text("draft\n")
    (vault / "oracle" / "MEMORY.md").write_text("# index\n")
    assert run(vault / "oracle").entries_read == {"personal": 0}


# -- schema ------------------------------------------------------------------


def test_missing_frontmatter_is_a_schema_finding(vault: Path) -> None:
    (vault / "oracle" / "legacy.md").write_text("### MMP11\nflagged in exp 3\n")
    (finding,) = run(vault / "oracle").findings
    assert finding.kind == rev.SCHEMA
    assert finding.files == ("legacy.md",)
    assert "no frontmatter" in finding.problem


def test_missing_and_malformed_fields(vault: Path) -> None:
    write_entry(vault / "oracle", "no_project", project=None, tags="[]")
    write_entry(vault / "oracle", "bad_date", date="last spring", title="Bad date")
    write_entry(vault / "oracle", "bad_tier", sensitivity="secret", title="Bad tier")
    write_entry(vault / "oracle", "bad_tags", tags="qc", title="Bad tags")
    write_entry(vault / "oracle", "bad_reviewed", reviewed="2026-01-01", title="Reviewed early")
    problems = {f.files[0]: f.problem for f in run(vault / "oracle").findings}
    assert problems["no_project.md"] == "missing required field(s): project, tags"
    assert "not a date" in problems["bad_date.md"]
    assert "not one of standard" in problems["bad_tier.md"]
    labels = {f.files[0]: f.is_sensitive for f in run(vault / "oracle").findings}
    assert labels["bad_tier.md"] and not labels["bad_date.md"]
    assert "`tags` is not a list" in problems["bad_tags.md"]
    assert "earlier than `date`" in problems["bad_reviewed.md"]


def test_former_name_clinical_is_valid(vault: Path) -> None:
    write_entry(vault / "oracle", "old", sensitivity="clinical")
    assert run(vault / "oracle").findings == []


# -- links -------------------------------------------------------------------


def test_related_link_to_nothing_is_reported(vault: Path) -> None:
    write_entry(vault / "oracle", "2026-12-01_a",
                related="['[[2026-12-02_b]]', '[[gone_entry|shown text]]', '[[methods/qc#drift]]']")
    write_entry(vault / "oracle", "2026-12-02_b", title="B")
    write_entry(vault / "oracle" / "methods", "qc", title="QC")
    (finding,) = run(vault / "oracle").findings
    assert finding.kind == rev.BROKEN_LINK
    assert "[[gone_entry]]" in finding.problem


def test_link_may_name_a_note_elsewhere_in_the_vault(vault: Path) -> None:
    (vault / "lab-notebook").mkdir()
    (vault / "lab-notebook" / "2026-11-30.md").write_text("gel\n")
    write_entry(vault / "oracle", "a", related="['[[2026-11-30]]']")
    assert kinds(run(vault / "oracle")) == [rev.BROKEN_LINK]
    assert run(vault / "oracle", link_roots={"personal": [vault]}).findings == []


def test_broken_superseded_by_and_index_links(vault: Path) -> None:
    write_entry(vault / "oracle", "a", superseded_by="'[[never_written]]'")
    (vault / "oracle" / "MEMORY.md").write_text("- [[a]] ok\n- [[deleted_note]] gone\n")
    findings = run(vault / "oracle").findings
    assert [f.kind for f in findings] == [rev.BROKEN_LINK, rev.BROKEN_LINK]
    assert {f.files[0] for f in findings} == {"a.md", "MEMORY.md"}
    assert any("[[deleted_note]]" in f.problem for f in findings)


# -- duplicates --------------------------------------------------------------


def test_same_title_is_a_duplicate(vault: Path) -> None:
    write_entry(vault / "oracle", "2026-12-01_a", title="GPC3 marks early HCC")
    write_entry(vault / "oracle", "2026-12-05_b", title="gpc3 marks early hcc.", project="liver")
    (finding,) = run(vault / "oracle").findings
    assert finding.kind == rev.DUPLICATE
    assert finding.files == ("2026-12-01_a.md", "2026-12-05_b.md")
    assert "same title" in finding.problem


def test_nearly_the_same_text_is_a_duplicate(vault: Path) -> None:
    write_entry(vault / "oracle", "a", title="Reference genome", body=LONG_BODY)
    write_entry(vault / "oracle", "b", title="chrM note", body=LONG_BODY + " Checked again.")
    write_entry(vault / "oracle", "c", title="Unrelated",
                body="A different note about puromycin kill curves in two cell lines, "
                     "with the doses tried and the day each well was read under the scope.")
    (finding,) = run(vault / "oracle").findings
    assert finding.files == ("a.md", "b.md")
    assert "nearly the same text" in finding.problem


def test_same_project_tags_and_most_of_title(vault: Path) -> None:
    write_entry(vault / "oracle", "a", title="QC drift on sequencer two", tags="[qc, drift]")
    write_entry(vault / "oracle", "b", title="QC drift on sequencer two again", tags="[drift, qc]")
    write_entry(vault / "oracle", "c", title="QC drift on sequencer two once more",
                tags="[drift, qc]", project="other")
    (finding,) = run(vault / "oracle").findings
    assert finding.files == ("a.md", "b.md")


def test_superseded_entry_is_not_reported_again(vault: Path) -> None:
    write_entry(vault / "oracle", "a", title="Same", date="2020-01-01",
                superseded_by="'[[b]]'")
    write_entry(vault / "oracle", "b", title="Same")
    assert run(vault / "oracle").findings == []


def test_duplicates_are_not_looked_for_across_tiers(vault: Path, tmp_path: Path) -> None:
    lab = tmp_path / "lab" / "oracle"
    write_entry(vault / "oracle", "a", title="Published finding")
    write_entry(lab, "2026-12-01_a", title="Published finding")
    result = rev.review({"personal": vault / "oracle", "lab": lab}, today=TODAY)
    assert result.findings == []


# -- old entries -------------------------------------------------------------


def test_old_entry_never_revisited_is_reported(vault: Path) -> None:
    write_entry(vault / "oracle", "old", date="2025-06-01")
    write_entry(vault / "oracle", "new", date="2026-06-01", title="New")
    (finding,) = run(vault / "oracle").findings
    assert finding.kind == rev.STALE
    assert finding.files == ("old.md",)
    assert "written 2025-06-01" in finding.problem and "not revisited" in finding.problem
    assert kinds(run(vault / "oracle", stale_days=100)) == [rev.STALE, rev.STALE]


def test_dated_section_or_reviewed_field_resets_the_clock(vault: Path) -> None:
    write_entry(vault / "oracle", "revised", date="2025-01-01", title="Revised",
                body="First.\n\n## 2026-10-02 update\n\nStill true on the new chip.")
    write_entry(vault / "oracle", "confirmed", date="2025-01-01", title="Confirmed",
                reviewed="2026-11-01")
    write_entry(vault / "oracle", "date_in_text", date="2025-01-01", title="Date in text",
                body="We ran it on 2026-10-02 and it worked.")
    (finding,) = run(vault / "oracle").findings
    assert finding.files == ("date_in_text.md",)


def test_old_revision_is_reported_with_its_date(vault: Path) -> None:
    write_entry(vault / "oracle", "a", date="2023-01-01", reviewed="2024-01-01")
    (finding,) = run(vault / "oracle").findings
    assert "last revisited 2024-01-01" in finding.problem


# -- the Lab Oracle ----------------------------------------------------------


def test_lab_tier_reads_top_level_entries_only(tmp_path: Path) -> None:
    lab = tmp_path / "lab" / "oracle"
    write_entry(lab, "2025-01-01_old", date="2025-01-01")
    write_entry(lab / "archive", "ignored", date="2020-01-01", title="Archived")
    result = run(lab, tier="lab")
    assert result.entries_read == {"lab": 1}
    assert [(f.tier, f.kind) for f in result.findings] == [("lab", rev.STALE)]


# -- what the report may carry ----------------------------------------------


def test_report_never_carries_entry_text_or_titles(vault: Path) -> None:
    secret = "PATIENT-0042 relapsed after the second line"
    write_entry(vault / "oracle", "p1", title=secret, sensitivity="protected", body=secret,
                date="2024-01-01", related="['[[nowhere]]']")
    write_entry(vault / "oracle", "p2", title=secret, sensitivity="restricted", body=secret)
    result = run(vault / "oracle")
    assert set(kinds(result)) == {rev.DUPLICATE, rev.BROKEN_LINK, rev.STALE}
    assert all(f.is_sensitive for f in result.findings)
    full = rev.render_report(result, today=TODAY)
    assert "PATIENT" not in full and "relapsed" not in full
    assert "`p1.md`" in full
    outside = rev.render_report(result, today=TODAY, include_sensitive=False)
    assert "p1.md" not in outside and "p2.md" not in outside
    assert "3 finding(s) on entries that are restricted, protected or carry no" in outside
    assert "are left out of this copy" in outside


def test_entry_without_frontmatter_counts_as_sensitive(vault: Path) -> None:
    (vault / "oracle" / "unknown.md").write_text("no label, could be anything\n")
    (finding,) = run(vault / "oracle").findings
    assert finding.is_sensitive


# -- nothing is ever changed -------------------------------------------------


@pytest.fixture
def messy_world(vault: Path, tmp_path: Path, monkeypatch) -> dict[str, Path]:
    """A personal vault and a lab records folder with one of every finding."""
    oracle = vault / "oracle"
    write_entry(oracle, "old", date="2024-01-01", related="['[[gone]]']")
    write_entry(oracle, "dup_1", title="Same thing")
    write_entry(oracle, "dup_2", title="Same thing")
    write_entry(oracle, "protected_old", title="Patient note", sensitivity="protected",
                date="2024-01-01")
    (oracle / "legacy.md").write_text("no frontmatter\n")
    (oracle / "MEMORY.md").write_text("- [[old]]\n- [[vanished]]\n")
    (oracle / "drafts" / "staged.md").write_text("draft\n")
    lab_repo = tmp_path / "lab_mgmt"
    write_entry(lab_repo / "oracle", "2024-02-02_lab", date="2024-02-02")
    monkeypatch.setenv("MURMURENT_PERSONAL_ORACLE_DIR", str(oracle))
    monkeypatch.setenv("MURMURENT_LAB_MGMT_REPO", str(lab_repo))
    monkeypatch.setenv("MURMURENT_NO_VAULT_PULL", "1")
    return {"vault": vault, "lab": lab_repo, "tmp": tmp_path}


def test_review_changes_no_file(messy_world: dict[str, Path]) -> None:
    before = (snapshot(messy_world["vault"]), snapshot(messy_world["lab"]))
    result = CliRunner().invoke(cli, ["oracle", "review", "--tier", "both"])
    assert result.exit_code == 0, result.output
    assert (snapshot(messy_world["vault"]), snapshot(messy_world["lab"])) == before
    for kind_heading in rev.KIND_HEADINGS.values():
        assert kind_heading in result.output
    assert "Nothing was changed." in result.output
    assert "[lab] `2024-02-02_lab.md`" in result.output


def test_cli_default_is_the_personal_tier(messy_world: dict[str, Path]) -> None:
    result = CliRunner().invoke(cli, ["oracle", "review"])
    assert result.exit_code == 0, result.output
    assert "Entries read: 5 personal." in result.output
    assert "[lab]" not in result.output


def test_out_inside_the_vault_keeps_sensitive_findings(messy_world: dict[str, Path]) -> None:
    out = messy_world["vault"] / "reviews" / "review.md"
    out.parent.mkdir()
    result = CliRunner().invoke(cli, ["oracle", "review", "--out", str(out)])
    assert result.exit_code == 0, result.output
    assert "protected_old.md" in out.read_text()


def test_out_outside_the_vault_leaves_sensitive_findings_out(
    messy_world: dict[str, Path],
) -> None:
    out = messy_world["tmp"] / "elsewhere" / "review.md"
    out.parent.mkdir()
    result = CliRunner().invoke(cli, ["oracle", "review", "--tier", "both", "--out", str(out)])
    assert result.exit_code == 0, result.output
    text = out.read_text()
    assert "protected_old.md" not in text and "legacy.md" not in text
    assert "are left out of this copy" in text
    assert "`old.md`" in text and "2024-02-02_lab.md" in text


def test_out_refuses_to_overwrite_or_to_write_among_the_entries(
    messy_world: dict[str, Path],
) -> None:
    oracle = messy_world["vault"] / "oracle"
    before = snapshot(messy_world["vault"])
    runner = CliRunner()
    over = runner.invoke(cli, ["oracle", "review", "--out", str(oracle / "old.md")])
    assert over.exit_code != 0 and "already exists" in over.output
    inside = runner.invoke(cli, ["oracle", "review", "--out", str(oracle / "review.md")])
    assert inside.exit_code != 0 and "outside the Oracle folder" in inside.output
    lab = runner.invoke(cli, ["oracle", "review", "--tier", "lab", "--out",
                              str(messy_world["lab"] / "oracle" / "review.md")])
    assert lab.exit_code != 0
    assert snapshot(messy_world["vault"]) == before
    assert not (messy_world["lab"] / "oracle" / "review.md").exists()


def test_missing_folder_is_an_error_not_an_empty_report(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("MURMURENT_PERSONAL_ORACLE_DIR", str(tmp_path / "nowhere"))
    result = CliRunner().invoke(cli, ["oracle", "review"])
    assert result.exit_code != 0
    assert "does not exist" in result.output


# -- the schema parser carries the two optional fields -----------------------


def test_search_reports_reviewed_and_superseded_by(messy_world: dict[str, Path]) -> None:
    oracle = messy_world["vault"] / "oracle"
    write_entry(oracle, "retired", title="Retired finding", reviewed="2026-12-20",
                superseded_by="'[[dup_1]]'")
    hits = {Path(h["path"]).name: h for h in srv.tool_search("", kind="personal")}
    assert hits["retired.md"]["reviewed"] == "2026-12-20"
    assert hits["retired.md"]["superseded_by"] == "[[dup_1]]"
    assert hits["dup_1.md"]["reviewed"] == "" and hits["dup_1.md"]["superseded_by"] == ""
