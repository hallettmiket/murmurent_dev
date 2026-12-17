"""
Purpose: Unit + CLI tests for the compositional question object
         (:mod:`murmurent.core.question` and ``murmurent question``).
Author: Mike Hallett (with Claude Code)
Date: 2026-07-21
Input: Synthetic questions + contribution specs/contracts + ``CliRunner``.
Output: pytest cases asserting model round-trip, each validation failure, the
        candidate-key joinability check, and the CLI pose→offer→validate→show flow.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from click.testing import CliRunner

from murmurent.cli import cli
from murmurent.core import question as q
from murmurent.core import contribution_contract as pc
from murmurent.core import contribution_spec as ps


def _make_contribution(directory: Path, *, name: str, key: str) -> Path:
    """Write a contract + a contribution spec referencing it; return the spec path."""
    directory.mkdir(parents=True, exist_ok=True)
    contract = pc.ContributionContract(
        contribution=name,
        author="@member_a",
        question="optimize_sulfopin",
        candidate_key=key,
        metric="binding_affinity",
        units="kcal/mol",
        direction="lower_better",
        uncertainty="stderr",
    )
    (directory / pc.default_contract_filename(name)).write_text(
        contract.to_markdown(), encoding="utf-8"
    )
    spec = ps.ContributionSpec(
        contribution=name,
        author="@member_a",
        question="optimize_sulfopin",
        contract=pc.default_contract_filename(name),
        steps=[ps.Step("dock", "script", "vina")],
    )
    spec_path = directory / ps.default_spec_filename(name)
    spec_path.write_text(spec.to_markdown(), encoding="utf-8")
    return spec_path


def _question() -> q.Question:
    return q.pose(
        question="optimize_sulfopin",
        poser="@the_pi",
        title="optimize sulfopin for potency + BBB permeability",
        candidate_key="inchikey",
        criteria="rank by measured affinity; flag single-contribution favourites",
    )


# -- model round-trip -------------------------------------------------------


def test_markdown_round_trip() -> None:
    c = _question()
    c.attach_contribution("a_contribution.md")
    parsed = q.Question.from_markdown(c.to_markdown())
    assert parsed == c


def test_to_markdown_has_frontmatter_and_kind() -> None:
    md = _question().to_markdown()
    assert md.startswith("---\n")
    assert "kind: question" in md
    assert "candidate_key: inchikey" in md


def test_attach_contribution_is_idempotent() -> None:
    c = _question()
    assert c.attach_contribution("p.md") is True
    assert c.attach_contribution("p.md") is False
    assert c.contributions == ["p.md"]


# -- validation failures ----------------------------------------------------


def test_missing_required_field_flagged() -> None:
    c = _question()
    c.title = ""
    assert any("title" in p for p in c.validate())


def test_poser_without_handle_flagged() -> None:
    c = _question()
    c.poser = "the_pi"
    assert any("poser" in p for p in c.validate())


def test_bad_candidate_key_flagged() -> None:
    c = _question()
    c.candidate_key = "pdb_id"
    assert any("candidate_key" in p for p in c.validate())


# -- the candidate-key joinability check ------------------------------------


def test_joinable_contribution_passes(tmp_path) -> None:
    spec_path = _make_contribution(tmp_path, name="dock_and_filter", key="inchikey")
    c = _question()
    c.attach_contribution(spec_path.name)
    assert c.validate(base_dir=tmp_path) == []


def test_non_joinable_contribution_flagged(tmp_path) -> None:
    # Contribution declares a different candidate key → not combinable.
    spec_path = _make_contribution(tmp_path, name="wrong_key", key="smiles")
    c = _question()  # question key is inchikey
    c.attach_contribution(spec_path.name)
    problems = c.validate(base_dir=tmp_path)
    assert any("does not join" in p for p in problems)
    assert any("smiles" in p for p in problems)


def test_mixed_contributions_reports_only_the_offender(tmp_path) -> None:
    good = _make_contribution(tmp_path, name="good", key="inchikey")
    bad = _make_contribution(tmp_path, name="bad", key="gene_symbol")
    c = _question()
    c.attach_contribution(good.name)
    c.attach_contribution(bad.name)
    problems = c.validate(base_dir=tmp_path)
    assert len(problems) == 1
    assert "bad" in problems[0]


def test_unresolvable_contribution_flagged(tmp_path) -> None:
    c = _question()
    c.attach_contribution("ghost_contribution.md")
    assert any("could not be resolved" in p for p in c.validate(base_dir=tmp_path))


# -- CLI flow: pose → offer → validate → show -------------------------------


def _pose_args(out: Path, **overrides) -> list[str]:
    base = {
        "--question": "optimize_sulfopin",
        "--poser": "@the_pi",
        "--title": "optimize sulfopin for potency + BBB permeability",
        "--candidate-key": "inchikey",
        "--criteria": "rank by measured affinity; flag single-contribution favourites",
    }
    base.update(overrides)
    args = ["project", "question", "new"]
    for k, v in base.items():
        args += [k, str(v)]
    args += ["--out", str(out)]
    return args


def test_cli_full_flow(tmp_path) -> None:
    spec_path = _make_contribution(tmp_path, name="dock_and_filter", key="inchikey")
    q_path = tmp_path / "optimize_sulfopin.md"
    runner = CliRunner()

    r1 = runner.invoke(cli, _pose_args(q_path))
    assert r1.exit_code == 0, r1.output
    assert q_path.is_file()

    r2 = runner.invoke(
        cli, ["project", "question", "offer", str(q_path), "--contribution", str(spec_path)]
    )
    assert r2.exit_code == 0, r2.output

    r3 = runner.invoke(cli, ["project", "question", "validate", str(q_path)])
    assert r3.exit_code == 0, r3.output
    assert "OK" in r3.output

    r4 = runner.invoke(cli, ["project", "question", "show", str(q_path)])
    assert r4.exit_code == 0, r4.output
    assert "optimize sulfopin" in r4.output
    assert "binding_affinity" in r4.output
    assert "@the_pi" in r4.output


def test_cli_validate_flags_non_joinable(tmp_path) -> None:
    spec_path = _make_contribution(tmp_path, name="wrong", key="smiles")
    q_path = tmp_path / "optimize_sulfopin.md"
    runner = CliRunner()
    runner.invoke(cli, _pose_args(q_path))
    runner.invoke(
        cli, ["project", "question", "offer", str(q_path), "--contribution", str(spec_path)]
    )
    res = runner.invoke(cli, ["project", "question", "validate", str(q_path)])
    assert res.exit_code != 0
    assert "does not join" in res.output


def test_cli_new_criteria_from_file(tmp_path) -> None:
    crit = tmp_path / "criteria.txt"
    crit.write_text("weight potency 0.6, permeability 0.4\n", encoding="utf-8")
    q_path = tmp_path / "c.md"
    res = CliRunner().invoke(cli, _pose_args(q_path, **{"--criteria": f"@{crit}"}))
    assert res.exit_code == 0, res.output
    loaded = q.Question.from_file(q_path)
    assert "weight potency" in loaded.criteria


def test_cli_new_refuses_invalid_poser(tmp_path) -> None:
    q_path = tmp_path / "c.md"
    res = CliRunner().invoke(cli, _pose_args(q_path, **{"--poser": "the_pi"}))
    assert res.exit_code != 0
    assert not q_path.exists()


def test_cli_offer_missing_file_errors() -> None:
    res = CliRunner().invoke(
        cli, ["project", "question", "offer", "/no/such.md", "--contribution", "p.md"]
    )
    assert res.exit_code != 0
    assert "no such file" in res.output


# --- files written before choreographies were folded into projects ---------


def test_file_with_old_kind_still_loads() -> None:
    md = _question().to_markdown().replace("kind: question", "kind: choreography")
    loaded = q.Question.from_markdown(md)
    assert loaded.question == _question().question


def test_old_choreographies_folder_is_still_found(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("MURMURENT_QUESTION_DIR", raising=False)
    monkeypatch.delenv("MURMURENT_CHOREOGRAPHY_DIR", raising=False)
    (tmp_path / "choreographies").mkdir()
    import murmurent.core.repo as _repo
    monkeypatch.setattr(_repo, "lab_mgmt_repo_root", lambda: tmp_path)
    assert q.default_question_dir() == tmp_path / "choreographies"
    (tmp_path / "questions").mkdir()
    assert q.default_question_dir() == tmp_path / "questions"


def test_old_environment_setting_is_still_read(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("MURMURENT_QUESTION_DIR", raising=False)
    monkeypatch.setenv("MURMURENT_CHOREOGRAPHY_DIR", str(tmp_path))
    assert q.default_question_dir() == tmp_path
