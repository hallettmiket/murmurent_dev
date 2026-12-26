"""``murmurent assay``: list, show, new and check, through the command line."""

from __future__ import annotations

import json

import pytest
from click.testing import CliRunner

from murmurent.cli import cli

from .loop_fixtures import HEADER, NEG, plate, write_table


@pytest.fixture()
def repo(tmp_path, monkeypatch):
    lab = tmp_path / "lab_records"
    lab.mkdir()
    monkeypatch.setenv("MURMURENT_LAB_MGMT_REPO", str(lab))
    repo = tmp_path / "project_a"
    repo.mkdir()
    (repo / ".murmurent.yaml").write_text("lab: synthetic\n", encoding="utf-8")
    return repo


def _run(*args):
    return CliRunner().invoke(cli, ["assay", *args])


def test_list_shows_the_three_starting_formats(repo):
    out = _run("list", "--repo", str(repo))
    assert out.exit_code == 0, out.output
    for name in ("binding", "plate_viability", "qpcr"):
        assert name in out.output
    assert "murmurent" in out.output


def test_show_names_every_column_and_rule(repo):
    out = _run("show", "plate_viability", "--repo", str(repo))
    assert out.exit_code == 0, out.output
    for word in ("raw_value", "censor", "dose_uM", "z_prime", "at least 3 usable negative_control"):
        assert word in out.output
    header = _run("show", "plate_viability", "--header", "--repo", str(repo))
    assert header.output.strip() == ",".join(HEADER)


def test_new_writes_once_and_never_replaces(repo):
    first = _run("new", "my_assay", "--repo", str(repo))
    assert first.exit_code == 0, first.output
    target = repo / "loops" / "assay_formats" / "my_assay.yaml"
    assert target.is_file()
    target.write_text(target.read_text(encoding="utf-8") + "# mine\n", encoding="utf-8")
    again = _run("new", "my_assay", "--repo", str(repo))
    assert again.exit_code != 0 and "already exists" in again.output
    assert target.read_text(encoding="utf-8").endswith("# mine\n")
    assert _run("new", "Bad-Name", "--repo", str(repo)).exit_code != 0


def test_a_project_copy_replaces_the_shipped_one_and_says_so(repo):
    out = _run("new", "plate_viability", "--repo", str(repo))
    assert "now replaces the one from murmurent" in out.output
    listed = json.loads(_run("list", "--json", "--repo", str(repo)).output)
    mine = next(f for f in listed if f["assay"] == "plate_viability")
    assert mine["source"] == "project" and len(mine["sha256"]) == 64


def test_a_broken_project_copy_is_refused_by_show_and_check(repo, tmp_path):
    folder = repo / "loops" / "assay_formats"
    folder.mkdir(parents=True)
    (folder / "plate_viability.yaml").write_text("assay: plate_viability\n", encoding="utf-8")
    table = write_table(tmp_path / "t.csv", plate())
    for args in (("show", "plate_viability"), ("check", str(table), "--assay", "plate_viability")):
        out = _run(*args, "--repo", str(repo))
        assert out.exit_code == 1 and "does not fall back" in out.output
    assert _run("list", "--repo", str(repo)).exit_code == 1


@pytest.mark.parametrize("rows, code, verdict", [
    (plate(), 0, "OK:"),
    (plate(neg=NEG[:1]), 3, "FAILED RUN:"),
    ([dict(plate()[0], qc="maybe")], 1, "NOT ACCEPTED:"),
])
def test_check_exit_codes(repo, tmp_path, rows, code, verdict):
    table = write_table(tmp_path / "t.csv", rows)
    out = _run("check", str(table), "--assay", "plate_viability", "--memo", "C01-T1",
               "--repo", str(repo))
    assert out.exit_code == code, out.output
    assert out.output.startswith(verdict)


def test_check_with_a_sample_list_and_json(repo, tmp_path):
    rows = plate()
    rows[0].update(qc="flag", note="bubble")
    table = write_table(tmp_path / "t.csv", rows)
    samples = tmp_path / "s.csv"
    samples.write_text("sample_id\nSYNTHETIC_cmpd_01\nSYNTHETIC_cmpd_02\n", encoding="utf-8")
    out = _run("check", str(table), "--assay", "plate_viability", "--samples", str(samples),
               "--json", "--repo", str(repo))
    assert out.exit_code == 0, out.output
    data = json.loads(out.output)
    assert data["verdict"] == "OK WITH FLAGS"
    assert {f["kind"] for f in data["flags"]} == {"row_flag", "not_returned"}
    assert data["format_source"] == "murmurent" and len(data["format_sha256"]) == 64
    text = _run("check", str(table), "--assay", "plate_viability", "--samples", str(samples),
                "--repo", str(repo)).output
    assert "plate P1: OK WITH FLAGS" in text and "requested samples back: 1 of 2" in text


def test_check_refuses_what_is_not_there(repo, tmp_path):
    assert _run("check", str(tmp_path / "no.csv"), "--assay", "plate_viability",
                "--repo", str(repo)).exit_code == 1
    table = write_table(tmp_path / "t.csv", plate())
    assert _run("check", str(table), "--assay", "nothing", "--repo", str(repo)).exit_code == 1


def test_a_format_file_with_the_wrong_ending_is_listed_as_not_read(repo):
    folder = repo / "loops" / "assay_formats"
    folder.mkdir(parents=True)
    (folder / "my_assay.yml").write_text("assay: my_assay\n", encoding="utf-8")
    out = _run("list", "--repo", str(repo))
    assert out.exit_code == 1, out.output
    assert "not read:" in out.output and "my_assay.yml" in out.output
    assert "ends in .yml" in out.output
    out = _run("show", "my_assay", "--repo", str(repo))
    assert out.exit_code != 0 and "is not read as one" in out.output


def test_check_never_passes_an_escape_sequence_to_the_terminal(repo, tmp_path):
    rows = plate()
    rows[0].update(qc="flag", note="SYNTHETIC \x1b[2J\x1b[1;1Hcleared \x07")
    rows[1]["plate"] = "P1\x1b[31m"
    table = write_table(tmp_path / "SYNTHETIC_escape.csv", rows)
    out = _run("check", str(table), "--assay", "plate_viability", "--repo", str(repo))
    assert "\x1b" not in out.output and "\x07" not in out.output
    assert "?[2J" in out.output
    assert "nothing from the table's rows is printed" not in out.output


def test_check_prints_no_row_text_where_the_project_is_not_known(repo, tmp_path):
    # A repository that holds loops and that no project's record lists: how
    # sensitive its data are cannot be read, so nothing from a row is printed.
    (repo / "loops").mkdir()
    rows = plate()
    rows[0].update(qc="flag", note="SYNTHETICNOTE in a row")
    rows[1]["role"] = "SYNTHETICBADROLE"
    table = write_table(tmp_path / "SYNTHETIC_named.csv", rows)
    out = _run("check", str(table), "--assay", "plate_viability", "--repo", str(repo))
    assert out.exit_code == 1, out.output
    for hidden in ("SYNTHETICNOTE", "SYNTHETICBADROLE", "SYNTHETIC_named.csv", "P1"):
        assert hidden not in out.output, hidden
    assert "NOT ACCEPTED: the table against plate_viability" in out.output
    assert "nothing from the table's rows is printed" in out.output
    as_json = json.loads(_run("check", str(table), "--assay", "plate_viability", "--repo",
                              str(repo), "--json").output)
    assert "SYNTHETICBADROLE" not in json.dumps(as_json["problems"])
