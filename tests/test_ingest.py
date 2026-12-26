"""Tests for :mod:`murmurent.core.ingest`."""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from murmurent.core import ingest, lab_vm


def _make_source(root: Path) -> Path:
    src = root / "scope_export"
    src.mkdir()
    (src / "S001_R1.fastq.gz").write_bytes(b"\x1f\x8b\x08\x00fakebody")
    (src / "S001_R2.fastq.gz").write_bytes(b"\x1f\x8b\x08\x00fakebody")
    (src / "RunInfo.xml").write_text("<RunInfo/>", encoding="utf-8")
    (src / "run_qc.html").write_text("<html/>", encoding="utf-8")
    (src / "run_summary.pdf").write_bytes(b"%PDF-1.4 fake")
    return src


def test_plan_classifies_with_profile(tmp_path, monkeypatch):
    monkeypatch.setenv("MURMURENT_LAB_VM_ROOT", str(tmp_path / "vm"))
    src = _make_source(tmp_path)
    plan = ingest.plan_ingest(
        project="dcis_sc_tutorial",
        experiment="1_sample_qc",
        source=src,
    )
    raw_names = {p.name for p in plan.raw_files}
    derived_names = {p.name for p in plan.derived_files}
    assert "S001_R1.fastq.gz" in raw_names
    assert "RunInfo.xml" in raw_names
    assert "run_qc.html" in derived_names
    assert "run_summary.pdf" in derived_names
    assert plan.profile is not None
    assert plan.profile.instrument == "illumina-novaseq"


def test_execute_ingest_chmods_raw(tmp_path, monkeypatch):
    monkeypatch.setenv("MURMURENT_LAB_VM_ROOT", str(tmp_path / "vm"))
    src = _make_source(tmp_path)
    plan = ingest.plan_ingest(
        project="p",
        experiment="1_e",
        source=src,
    )
    result = ingest.execute_ingest(plan)
    assert result.raw_dir == lab_vm.experiment_raw_dir("p", "1_e")
    raw_file = result.raw_dir / "S001_R1.fastq.gz"
    assert raw_file.is_file()
    mode = stat.S_IMODE(os.stat(raw_file).st_mode)
    assert mode & stat.S_IWUSR == 0, f"raw file should not be writable: mode={oct(mode)}"
    assert all(len(c.sha256) == 64 for c in result.raw)
    assert all(len(c.sha256) == 64 for c in result.instrument_outputs)
    instr_dir = lab_vm.experiment_instrument_outputs_dir("p", "1_e")
    assert (instr_dir / "run_qc.html").is_file()


def test_unknown_instrument_raises(tmp_path, monkeypatch):
    monkeypatch.setenv("MURMURENT_LAB_VM_ROOT", str(tmp_path / "vm"))
    src = _make_source(tmp_path)
    with pytest.raises(KeyError):
        ingest.plan_ingest(
            project="p",
            experiment="1_e",
            source=src,
            instrument="nonexistent",
        )


# --- a file already filed is never replaced --------------------------------


def _plan(src: Path, experiment: str = "1_e"):
    return ingest.plan_ingest(project="p", experiment=experiment, source=src)


def _snapshot(path: Path) -> tuple[bytes, int, int, int]:
    st = os.stat(path)
    return path.read_bytes(), stat.S_IMODE(st.st_mode), st.st_mtime_ns, st.st_ino


def test_second_ingest_of_same_content_leaves_files_alone(tmp_path, monkeypatch):
    monkeypatch.setenv("MURMURENT_DATA_ROOT", str(tmp_path / "vm"))
    src = _make_source(tmp_path)
    first = ingest.execute_ingest(_plan(src))
    raw_file = first.raw_dir / "S001_R1.fastq.gz"
    derived = lab_vm.experiment_instrument_outputs_dir("p", "1_e") / "run_qc.html"
    before_raw, before_derived = _snapshot(raw_file), _snapshot(derived)

    second = ingest.execute_ingest(_plan(src))

    assert second.refused == []
    assert sorted(p.name for p in second.already_filed) == sorted(
        p.name for p in list(first.raw_dir.iterdir()) + list(derived.parent.iterdir())
    )
    assert _snapshot(raw_file) == before_raw
    assert _snapshot(derived) == before_derived
    # The notebook still gets every file, with the digest already on record.
    assert {(e.path, e.sha256) for e in second.raw} == {(e.path, e.sha256) for e in first.raw}
    assert {(e.path, e.sha256) for e in second.instrument_outputs} == {
        (e.path, e.sha256) for e in first.instrument_outputs
    }


def test_second_ingest_with_different_content_does_not_replace_the_original(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("MURMURENT_DATA_ROOT", str(tmp_path / "vm"))
    src = _make_source(tmp_path)
    first = ingest.execute_ingest(_plan(src))
    raw_file = first.raw_dir / "S001_R1.fastq.gz"
    derived = lab_vm.experiment_instrument_outputs_dir("p", "1_e") / "run_qc.html"
    before_raw, before_derived = _snapshot(raw_file), _snapshot(derived)
    assert before_raw[1] == 0o444

    # The same names come back with other bytes, plus one file that is new.
    (src / "S001_R1.fastq.gz").write_bytes(b"\x1f\x8b\x08\x00a different run")
    (src / "run_qc.html").write_text("<html>changed</html>", encoding="utf-8")
    (src / "S002_R1.fastq.gz").write_bytes(b"\x1f\x8b\x08\x00new sample")
    second = ingest.execute_ingest(_plan(src))

    assert _snapshot(raw_file) == before_raw  # bytes, mode, time and inode unchanged
    assert _snapshot(derived) == before_derived
    refused = {r.src.name: r for r in second.refused}
    assert set(refused) == {"S001_R1.fastq.gz", "run_qc.html"}
    assert "S001_R1_2.fastq.gz" in refused["S001_R1.fastq.gz"].reason
    assert "not replaced" in refused["S001_R1.fastq.gz"].reason
    # The others are still filed: the new one copied, the unchanged ones left alone.
    assert (first.raw_dir / "S002_R1.fastq.gz").read_bytes().endswith(b"new sample")
    filed = {e.path.name for e in second.raw} | {e.path.name for e in second.instrument_outputs}
    assert "S002_R1.fastq.gz" in filed
    assert "S001_R1.fastq.gz" not in filed and "run_qc.html" not in filed
    assert "S001_R2.fastq.gz" in {p.name for p in second.already_filed}


def test_existing_read_only_original_is_not_made_writable(tmp_path, monkeypatch):
    monkeypatch.setenv("MURMURENT_DATA_ROOT", str(tmp_path / "vm"))
    src = _make_source(tmp_path)
    raw_dir = lab_vm.experiment_immutable_dir("p", "1_e")
    raw_dir.mkdir(parents=True)
    placed = raw_dir / "RunInfo.xml"
    placed.write_text("<RunInfo>placed by hand</RunInfo>", encoding="utf-8")
    placed.chmod(0o444)
    before = _snapshot(placed)

    result = ingest.execute_ingest(_plan(src))

    assert _snapshot(placed) == before
    assert [r.src.name for r in result.refused] == ["RunInfo.xml"]
    assert (raw_dir / "S001_R1.fastq.gz").is_file()


def test_two_source_files_of_one_name_are_both_refused_before_any_copy(tmp_path, monkeypatch):
    monkeypatch.setenv("MURMURENT_DATA_ROOT", str(tmp_path / "vm"))
    src = tmp_path / "export"
    (src / "plate_a").mkdir(parents=True)
    (src / "plate_b").mkdir()
    (src / "plate_a" / "reads.fastq.gz").write_bytes(b"\x1f\x8b plate a")
    (src / "plate_b" / "reads.fastq.gz").write_bytes(b"\x1f\x8b plate b")
    (src / "plate_a" / "summary.pdf").write_bytes(b"%PDF a")
    (src / "plate_b" / "summary.pdf").write_bytes(b"%PDF b")
    (src / "other.fastq.gz").write_bytes(b"\x1f\x8b other")

    plan = _plan(src)
    assert set(ingest.duplicate_names(plan.raw_files)) == {"reads.fastq.gz"}
    assert set(ingest.duplicate_names(plan.derived_files)) == {"summary.pdf"}
    result = ingest.execute_ingest(plan)

    raw_dir = lab_vm.experiment_immutable_dir("p", "1_e")
    instr_dir = lab_vm.experiment_instrument_outputs_dir("p", "1_e")
    assert not (raw_dir / "reads.fastq.gz").exists()
    assert not (instr_dir / "summary.pdf").exists()
    assert (raw_dir / "other.fastq.gz").is_file()
    assert len(result.refused) == 4
    assert all("same name" in r.reason for r in result.refused)
    assert [e.path.name for e in result.raw] == ["other.fastq.gz"]
    assert result.instrument_outputs == []


def test_two_identical_source_files_of_one_name_are_still_refused(tmp_path, monkeypatch):
    # Refusing is simpler to explain than "copied one of the two".
    monkeypatch.setenv("MURMURENT_DATA_ROOT", str(tmp_path / "vm"))
    src = tmp_path / "export"
    (src / "a").mkdir(parents=True)
    (src / "b").mkdir()
    (src / "a" / "reads.fastq.gz").write_bytes(b"same")
    (src / "b" / "reads.fastq.gz").write_bytes(b"same")
    result = ingest.execute_ingest(_plan(src))
    assert len(result.refused) == 2
    assert not (lab_vm.experiment_immutable_dir("p", "1_e") / "reads.fastq.gz").exists()


@pytest.mark.parametrize(
    "name, expected",
    [
        ("file.csv", "file_2.csv"),
        ("file_2.csv", "file_3.csv"),
        ("file_1.csv", "file_2.csv"),
        ("reads.fastq.gz", "reads_2.fastq.gz"),
        ("S001_R1.fastq.gz", "S001_R1_2.fastq.gz"),
        ("noext", "noext_2"),
        ("run_9", "run_10"),
        (".hidden", ".hidden_2"),
        ("_3.csv", "_3_2.csv"),
        ("scan_007.tif", "scan_008.tif"),
        ("scan_099.tif", "scan_100.tif"),
        ("cells_10\u2075.csv", "cells_10\u2075_2.csv"),  # a superscript is not a number
        ("run_\u00b2", "run_\u00b2_2"),
        ("plate_\u2460.tif", "plate_\u2460_2.tif"),
    ],
)
def test_numbered_name(name, expected):
    assert ingest.numbered_name(name) == expected


def test_suggested_name_is_one_that_is_not_taken(tmp_path):
    (tmp_path / "plate_2.csv").write_text("v2", encoding="utf-8")
    (tmp_path / "plate_3.csv").write_text("v3", encoding="utf-8")
    assert ingest.free_numbered_name("plate.csv", tmp_path) == "plate_4.csv"
    assert ingest.free_numbered_name("other.csv", tmp_path) == "other_2.csv"


def test_refused_file_with_a_superscript_name_does_not_stop_the_ingest(tmp_path, monkeypatch):
    monkeypatch.setenv("MURMURENT_DATA_ROOT", str(tmp_path / "vm"))
    src = tmp_path / "export"
    src.mkdir()
    odd = "cells_10\u2075.fastq.gz"
    (src / odd).write_bytes(b"first")
    plan = _plan(src)
    ingest.execute_ingest(plan)

    (src / odd).write_bytes(b"changed")
    (src / "a_new.fastq.gz").write_bytes(b"a")
    (src / "zz_new.fastq.gz").write_bytes(b"z")
    plan = _plan(src)
    result = ingest.execute_ingest(plan)

    raw_dir = lab_vm.experiment_immutable_dir("p", "1_e")
    assert [r.src.name for r in result.refused] == [odd]
    assert (raw_dir / odd).read_bytes() == b"first"
    assert (raw_dir / "a_new.fastq.gz").is_file() and (raw_dir / "zz_new.fastq.gz").is_file()


def test_interrupted_ingest_is_finished_by_running_it_again(tmp_path, monkeypatch):
    monkeypatch.setenv("MURMURENT_DATA_ROOT", str(tmp_path / "vm"))
    src = tmp_path / "export"
    src.mkdir()
    (src / "a_small.fastq.gz").write_bytes(b"a")
    (src / "big_reads.fastq.gz").write_bytes(b"r" * 4000)
    (src / "z_last.fastq.gz").write_bytes(b"z")
    plan = _plan(src)

    from murmurent.core import filing

    monkeypatch.setattr(filing, "CHUNK_SIZE", 256)
    real_fsync = filing.os.fsync
    calls = {"n": 0}

    def stop_on_second(fd):
        calls["n"] += 1
        if calls["n"] == 2:
            raise KeyboardInterrupt
        return real_fsync(fd)

    monkeypatch.setattr(filing.os, "fsync", stop_on_second)
    with pytest.raises(KeyboardInterrupt):
        ingest.execute_ingest(plan)
    monkeypatch.setattr(filing.os, "fsync", real_fsync)

    raw_dir = lab_vm.experiment_immutable_dir("p", "1_e")
    # Nothing half written under a real name, and no working file left.
    assert sorted(p.name for p in raw_dir.iterdir()) == ["a_small.fastq.gz"]

    result = ingest.execute_ingest(plan)
    assert result.refused == []
    assert (raw_dir / "big_reads.fastq.gz").read_bytes() == b"r" * 4000
    assert sorted(p.name for p in raw_dir.iterdir()) == [
        "a_small.fastq.gz",
        "big_reads.fastq.gz",
        "z_last.fastq.gz",
    ]


def test_read_only_pass_only_removes_write_permission(tmp_path):
    folder = tmp_path / "raw"
    folder.mkdir()
    private = folder / "private.txt"
    private.write_text("p", encoding="utf-8")
    private.chmod(0o600)
    shared = folder / "shared.txt"
    shared.write_text("s", encoding="utf-8")
    shared.chmod(0o664)
    outside = tmp_path / "outside.txt"
    outside.write_text("o", encoding="utf-8")
    outside.chmod(0o664)
    (folder / "link.txt").symlink_to(outside)

    ingest.chmod_readonly_recursive(folder)

    assert stat.S_IMODE(private.stat().st_mode) == 0o400  # still private
    assert stat.S_IMODE(shared.stat().st_mode) == 0o444
    assert stat.S_IMODE(outside.stat().st_mode) == 0o664  # not reached through the link


def test_leftover_working_file_in_the_source_is_not_filed(tmp_path, monkeypatch):
    monkeypatch.setenv("MURMURENT_DATA_ROOT", str(tmp_path / "vm"))
    src = tmp_path / "export"
    src.mkdir()
    (src / "S001_R1.fastq.gz").write_bytes(b"reads")
    (src / ".S002_R1.fastq.gz.partial-0123456789ab").write_bytes(b"half")
    plan = _plan(src)
    assert [f.name for f in plan.raw_files + plan.derived_files] == ["S001_R1.fastq.gz"]


def test_suggested_name_avoids_names_the_same_ingest_carries(tmp_path):
    assert (
        ingest.free_numbered_name("plate.csv", tmp_path, taken={"plate.csv", "plate_2.csv"})
        == "plate_3.csv"
    )


def test_no_suggestion_when_the_numbered_name_would_be_too_long(tmp_path):
    name = "n" * 251 + ".csv"
    assert ingest._suggestion(name, tmp_path, ()) == ""
    assert ingest._suggestion("plate.csv", tmp_path, ()) == " (plate_2.csv)"
