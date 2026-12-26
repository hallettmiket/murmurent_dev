"""
Purpose: Tests of returning a result to a job memo and accepting it: the
         order of the steps, that nothing already filed is ever replaced,
         the identifier scan, what the record in the repository may hold by
         sensitivity, corrected returns, interrupted returns, and the three
         outcomes with who may sign each.
Author: Timothy Wu (with Claude Code)
Date: 2026-12-25
Input: The ``world`` fixture. Its data root is a temporary folder; nothing
       here reads or writes a real ``immutable/`` or ``append_only/``.
Output: None; assertions only.
"""

from __future__ import annotations

import json
import os

import pytest

from murmurent.core import filing
from murmurent.core import loop_memo as lm
from murmurent.core import loop_records as lr
from murmurent.core import loop_return as ret

from .loop_fixtures import (LOOP, REPORT, memo_file, memo_to, new_memo, original_file,
                            report_file, returned, signed_design, table_for, world)  # noqa: F401


def memo(w, memo_id):
    return lm.get_memo(w.loop(), memo_id)


def state(w, memo_id):
    return lm.memo_state(memo(w, memo_id))


def data_files(w):
    """Every file under the temporary data root, as paths from it."""
    return sorted(p.relative_to(w.data).as_posix() for p in w.data.rglob("*") if p.is_file())


def exp_name(w):
    return w.loop().experiment_dir(1).name


def problems(w):
    return [f.message for f in lr.check_loop(w.loop()) if f.level == "problem"]


# ---- a complete return ---------------------------------------------------------------------

def test_a_return_files_originals_table_and_manifest(world):
    signed_design(world)
    memo_id = memo_to(world, "in progress")
    table, original = table_for(world, memo_id), original_file(world)
    out = world.ok("return", memo_id, str(table), "--original", str(original),
                   "--report", str(report_file(world)), user="bench")
    assert "Return 1 of memo C01-T1 is filed" in out.output and "OK:" in out.output
    base = f"project_a/{exp_name(world)}/{memo_id}/return_1"
    assert data_files(world) == [
        f"append_only/{base}/SYNTHETIC_result.csv", f"append_only/{base}/manifest.json",
        f"append_only/{base}/report_deviations.md", f"append_only/{base}/report_reading.md",
        f"append_only/{base}/samples_as_signed.csv",
        f"immutable/{base}/SYNTHETIC_reader_export.txt"]
    # Exactly as returned, and the sources are untouched.
    assert (world.data / f"append_only/{base}/SYNTHETIC_result.csv").read_bytes() == table.read_bytes()
    assert (world.data / f"immutable/{base}/SYNTHETIC_reader_export.txt").read_bytes() \
        == original.read_bytes()
    manifest = json.loads((world.data / f"append_only/{base}/manifest.json").read_text())
    assert manifest["verdict"] == "OK" and manifest["return"] == 1
    assert manifest["immutable"] == f"immutable/{base}" and manifest["machine"]
    assert str(world.data) not in json.dumps(manifest)          # paths are from the data root
    for entry in manifest["files"]:
        assert filing.sha256_of(world.data / entry["path"]) == entry["sha256"]
    assert manifest["signed_parts"] == lm.memo_parts(memo(world, memo_id))
    assert manifest["assay"]["name"] == "plate_viability" and len(manifest["assay"]["sha256"]) == 64
    record = ret.live_return(memo(world, memo_id))
    assert record.k == 1 and record.verdict == "OK" and record.returned_by == "@bench"
    assert record.manifest_sha == filing.sha256_of(world.data / f"append_only/{base}/manifest.json")
    assert ret.manifest_state(record) == "ok" and ret.files_problems(record) == []
    st = state(world, memo_id)
    assert st.state == lm.RETURNED and st.waiting_on == "@lead, @member"
    assert memo(world, memo_id).history[-1]["to"] == "returned"
    assert memo(world, memo_id).history[-1]["return"] == 1
    assert problems(world) == []


def test_the_report_is_kept_in_two_parts_and_the_reading_stays_out_of_the_repository(world):
    signed_design(world)
    memo_id = returned(world)
    record = ret.live_return(memo(world, memo_id))
    text = record.record.path.read_text()
    assert "plate read 20 minutes late" in text
    assert "looks active" not in text
    folder = record.folder("append_only")
    assert "looks active" in (folder / "report_reading.md").read_text()
    assert "looks active" not in (folder / "report_deviations.md").read_text()
    assert record.meta["report"]["reading_sha256"] == filing.sha256_of(folder / "report_reading.md")


@pytest.mark.parametrize("text", [
    "## Reading\n\nfine\n", "## Deviations and observations\n\nnone\n",
    "## Reading\n\nx\n\n## Deviations and observations\n\ny\n",
    "## Deviations and observations\n\n## Reading\n\nx\n",
    "## Deviations and observations\n\nnone\n\n## Reading\n",
])
def test_a_report_without_its_two_parts_is_refused_before_anything_is_filed(world, text):
    signed_design(world)
    memo_id = memo_to(world, "in progress")
    out = world.run("return", memo_id, str(table_for(world, memo_id)),
                    "--report", str(report_file(world, text)), user="bench")
    assert out.exit_code != 0 and "report" in out.output
    assert data_files(world) == []
    assert state(world, memo_id).state == lm.IN_PROGRESS


def test_the_notebook_goes_from_planned_to_running(world):
    signed_design(world)
    notebook = world.loop().experiment_dir(1) / "notebook.md"
    assert "status: planned" in notebook.read_text()
    returned(world)
    assert lr.read_record(notebook).meta["status"] == "running"


def test_a_return_on_an_agreed_memo_starts_it(world):
    signed_design(world)
    memo_id = memo_to(world, "agreed")
    world.ok("return", memo_id, str(table_for(world, memo_id)), user="bench")
    assert [h["to"] for h in memo(world, memo_id).history][-2:] == ["in progress", "returned"]
    assert lm.history_problems(memo(world, memo_id)) == []


def test_a_folder_of_originals_keeps_its_sub_folders(world):
    signed_design(world)
    memo_id = memo_to(world, "in progress")
    original_file(world, "plates/day1/SYNTHETIC_a.txt", "SYNTHETIC a\n")
    original_file(world, "plates/day2/SYNTHETIC_a.txt", "SYNTHETIC b\n")
    world.ok("return", memo_id, str(table_for(world, memo_id)),
             "--original", str(world.tmp / "bench" / "plates"), user="bench")
    base = f"immutable/project_a/{exp_name(world)}/{memo_id}/return_1/plates"
    assert (world.data / base / "day1/SYNTHETIC_a.txt").read_text() == "SYNTHETIC a\n"
    assert (world.data / base / "day2/SYNTHETIC_a.txt").read_text() == "SYNTHETIC b\n"


def test_a_leftover_working_file_is_never_taken_as_an_original(world):
    signed_design(world)
    memo_id = memo_to(world, "in progress")
    original_file(world, "plates/SYNTHETIC_a.txt", "SYNTHETIC a\n")
    left = original_file(world, "plates/.SYNTHETIC_b.txt.partial-0123456789ab", "half a copy\n")
    assert filing.is_working_name(left.name)
    out = world.run("return", memo_id, str(table_for(world, memo_id)),
                    "--original", str(left), user="bench")
    assert out.exit_code != 0 and "never" in out.output and data_files(world) == []
    world.ok("return", memo_id, str(table_for(world, memo_id)),
             "--original", str(world.tmp / "bench" / "plates"), user="bench")
    assert not [p for p in data_files(world) if "partial" in p]
    manifest = ret.read_manifest(ret.live_return(memo(world, memo_id)))
    assert [f["path"].rsplit("/", 1)[-1] for f in manifest["files"] if f["role"] == "original"] \
        == ["SYNTHETIC_a.txt"]
    # Nothing a finished return holds is a working file.
    assert not [p for p in world.data.rglob("*") if filing.is_working_name(p.name)]


# ---- refusals, each before anything is copied ----------------------------------------------

@pytest.mark.parametrize("reach, said", [
    ("approved", "agreed or in progress"), ("sent", "agreed or in progress"),
])
def test_state_comes_first(world, reach, said):
    signed_design(world)
    memo_id = memo_to(world, reach)
    out = world.run("return", memo_id, str(table_for(world, memo_id)), user="bench")
    assert out.exit_code != 0 and said in out.output
    assert data_files(world) == []


def test_state_is_checked_before_the_table_is_even_looked_for(world):
    signed_design(world)
    memo_id = memo_to(world, "sent")
    out = world.run("return", memo_id, str(world.tmp / "no_such_file.csv"), user="bench")
    assert "agreed or in progress" in out.output


def test_a_stranger_may_not_return(world):
    signed_design(world)
    world.project(members="['@lead', '@member', '@bench', '@other']")
    memo_id = memo_to(world, "in progress")
    out = world.run("return", memo_id, str(table_for(world, memo_id)), user="other")
    assert out.exit_code != 0 and "designated member for them" in out.output
    assert data_files(world) == []
    # A designated member may, and the record says for whom.
    world.ok("return", memo_id, str(table_for(world, memo_id)), user="member")
    assert ret.live_return(memo(world, memo_id)).meta["on_behalf_of"] == "@bench"


def test_the_data_root_must_be_set(world):
    signed_design(world)
    memo_id = memo_to(world, "in progress")
    table = table_for(world, memo_id)
    world.monkeypatch.delenv("MURMURENT_DATA_ROOT")
    world.monkeypatch.setenv("HOME", str(world.tmp / "home"))
    out = world.run("return", memo_id, str(table), user="bench")
    assert out.exit_code != 0 and "data root is not set" in out.output
    assert not (world.tmp / "home").exists()


def test_a_protected_project_is_not_filed_on_a_laptop(world):
    signed_design(world)
    world.project(sensitivity="protected", reb_number="SYNTHETIC-1", reb_expires="2099-01-01")
    memo_id = memo_to(world, "in progress")
    world.monkeypatch.setenv("MURMURENT_MACHINE_ROLE", "laptop")
    before = data_files(world)
    out = world.run("return", memo_id, str(table_for(world, memo_id)), user="bench")
    assert out.exit_code != 0 and "must stay on a server" in out.output
    assert "MURMURENT_MACHINE_ROLE=host" in out.output
    assert data_files(world) == before


def test_a_broken_design_signature_stops_the_return(world):
    signed_design(world)
    memo_id = memo_to(world, "in progress")
    world.edit(world.loop_dir / "cycle_01" / "design.md", "SYNTHETIC content for this section.",
               "Changed SYNTHETIC content.")
    out = world.run("return", memo_id, str(table_for(world, memo_id)), user="bench")
    assert out.exit_code != 0 and "design's signature is broken" in out.output
    assert data_files(world) == []


def test_a_changed_memo_stops_the_return(world):
    signed_design(world)
    memo_id = memo_to(world, "in progress")
    world.edit(memo_file(world, memo_id), "due: 2027-01-15", "due: 2027-03-01")
    out = world.run("return", memo_id, str(table_for(world, memo_id)), user="bench")
    assert out.exit_code != 0 and "signed again" in out.output
    assert data_files(world) == []


def test_two_originals_of_one_name_are_refused(world):
    signed_design(world)
    memo_id = memo_to(world, "in progress")
    a = original_file(world, "one/SYNTHETIC_same.txt", "a\n")
    b = original_file(world, "two/SYNTHETIC_same.txt", "b\n")
    out = world.run("return", memo_id, str(table_for(world, memo_id)),
                    "--original", str(a), "--original", str(b), user="bench")
    assert out.exit_code != 0 and "under one name" in out.output
    assert data_files(world) == []


def test_a_missing_original_and_a_reserved_table_name_are_refused(world):
    signed_design(world)
    memo_id = memo_to(world, "in progress")
    out = world.run("return", memo_id, str(table_for(world, memo_id)),
                    "--original", str(world.tmp / "nowhere.txt"), user="bench")
    assert out.exit_code != 0 and "is not there" in out.output
    out = world.run("return", memo_id, str(table_for(world, memo_id, name="manifest.json")),
                    user="bench")
    assert out.exit_code != 0 and "may not be called" in out.output
    assert data_files(world) == []


# ---- the identifier scan ---------------------------------------------------------------------

IDENTIFIER = "1234 567 890"


def _in_a_cell(w, memo_id):
    from .loop_fixtures import SAMPLES, plate, write_table
    rows = plate(memo_id, samples=SAMPLES)
    rows[1]["note"] = f"SYNTHETIC card {IDENTIFIER}"
    return ["return", memo_id, str(write_table(w.tmp / "bench_table.csv", rows))]


def _in_a_file_name(w, memo_id):
    return ["return", memo_id, str(table_for(w, memo_id)),
            "--original", str(original_file(w, f"scan {IDENTIFIER}.txt"))]


def _in_the_report(w, memo_id):
    return ["return", memo_id, str(table_for(w, memo_id)), "--report",
            str(report_file(w, REPORT.replace("20 minutes late", f"for MRN-99887766")))]


def _in_the_sample_list(w, memo_id):
    # The list was signed with it: the scan still looks, at return.
    return ["return", memo_id, str(table_for(w, memo_id))]


@pytest.mark.parametrize("build, where, secret", [
    (_in_a_cell, "the table, line 3, column note", IDENTIFIER),
    (_in_a_file_name, "a file name", IDENTIFIER),
    (_in_the_report, "the report, line 5", "99887766"),
])
def test_an_identifier_shape_stops_a_return_and_is_never_printed(world, build, where, secret):
    signed_design(world)
    memo_id = memo_to(world, "in progress")
    out = world.run(*build(world, memo_id), user="bench")
    assert out.exit_code != 0 and "nothing was filed" in out.output and where in out.output
    assert secret not in out.output
    assert data_files(world) == []
    assert state(world, memo_id).state == lm.IN_PROGRESS


def test_the_scan_reads_the_sample_list_too(world):
    signed_design(world)
    memo_id = new_memo(world, samples=("SYNTHETIC_cmpd_01", "MRN-12345678"))
    for act, who in (("approve", "member"),):
        world.ok("approve", LOOP, "--memo", memo_id, user=who)
    for act, who in (("send", "member"), ("agree", "bench"), ("start", "bench")):
        world.ok("memo", act, memo_id, user=who)
    out = world.run("return", memo_id, str(table_for(world, memo_id)), user="bench")
    assert out.exit_code != 0 and "the sample list, line" in out.output
    assert "12345678" not in out.output


def test_a_protected_project_is_filed_and_no_row_text_is_printed(world):
    from .loop_fixtures import SAMPLES, plate, write_table
    signed_design(world)
    world.project(sensitivity="protected", reb_number="SYNTHETIC-1", reb_expires="2099-01-01")
    memo_id = memo_to(world, "in progress", samples=("SYNTHETIC_cmpd_01",))
    rows = plate(memo_id, samples=SAMPLES)
    rows[1]["note"] = f"SYNTHETIC card {IDENTIFIER}"
    rows[0]["qc"], rows[0]["note"] = "flag", "SYNTHETIC secret remark"
    rows.append(dict(rows[0], sample_id="SYNTHETIC_unasked", bio_rep="9"))
    table = write_table(world.tmp / "SYNTHETIC_protected.csv", rows)
    out = world.run("return", memo_id, str(table), "--original", str(original_file(world)),
                    "--report", str(report_file(world)), user="bench")
    assert out.exit_code == 0, out.output
    for hidden in (IDENTIFIER, "secret remark", "SYNTHETIC_unasked", "SYNTHETIC_cmpd_01", "P1"):
        assert hidden not in out.output, hidden
    record = ret.live_return(memo(world, memo_id))
    text = record.record.path.read_text()
    for hidden in ("20 minutes late", "SYNTHETIC_reader_export", "SYNTHETIC_protected.csv",
                   IDENTIFIER, "secret remark"):
        assert hidden not in text, hidden
    assert record.meta["counts"] == ret.WITHHELD       # no count at all: see record_counts
    assert problems(world) == []
    # Writing a small count out by hand is a problem.
    world.edit(record.record.path, "counts: " + json.dumps(ret.WITHHELD),
               'counts: {"rows": 12, "problems": 0}')
    assert any("holds the verdict and no counts" in p for p in problems(world))


def test_a_restricted_return_record_holds_no_file_names_or_report_text(world):
    signed_design(world)
    world.project(sensitivity="restricted")
    memo_id = returned(world)
    record = ret.live_return(memo(world, memo_id))
    text = record.record.path.read_text()
    assert "20 minutes late" not in text and "SYNTHETIC_reader_export" not in text
    assert record.meta["counts"]["rows"] >= 6 and record.manifest_sha
    assert problems(world) == []
    with record.record.path.open("a") as handle:
        handle.write("\n## Deviations and observations\n\nSYNTHETIC pasted in by hand.\n")
    assert any("no file names or report text" in p for p in problems(world))


# ---- verdicts --------------------------------------------------------------------------------

def test_not_accepted_is_filed_and_the_memo_stays_in_progress(world):
    signed_design(world)
    world.project(slack_channel_id="C0SYNTHETIC1")
    memo_id = memo_to(world, "in progress")
    world.posted.clear()
    out = world.run("return", memo_id, str(table_for(world, memo_id, "bad")),
                    "--original", str(original_file(world)), user="bench")
    assert out.exit_code == 1 and "NOT ACCEPTED" in out.output and "stays in progress" in out.output
    assert len(data_files(world)) == 4                      # a failed attempt is still evidence
    assert state(world, memo_id).state == lm.IN_PROGRESS
    assert ret.live_return(memo(world, memo_id)) is None
    assert world.posted == []                               # the state did not change
    assert memo(world, memo_id).history[-1]["to"] == "return not accepted"
    assert lm.history_problems(memo(world, memo_id)) == []
    # The corrected table is simply returned again, and takes the next number.
    out = world.ok("return", memo_id, str(table_for(world, memo_id)), user="bench")
    assert "Return 2" in out.output
    assert ret.live_return(memo(world, memo_id)).k == 2
    assert world.posted == [("C0SYNTHETIC1", f"{memo_id}: returned (@bench)")]
    assert problems(world) == []


def test_a_failed_run_is_filed_and_waits_for_a_decision(world):
    signed_design(world)
    memo_id = memo_to(world, "in progress")
    out = world.run("return", memo_id, str(table_for(world, memo_id, "failed")), user="bench")
    assert out.exit_code == 3 and "FAILED RUN" in out.output and "--close-failed" in out.output
    assert state(world, memo_id).state == lm.RETURNED
    assert ret.live_return(memo(world, memo_id)).verdict == "FAILED RUN"


def test_a_make_memo_with_no_assay_returns_files_and_no_table(world):
    signed_design(world)
    memo_id = new_memo(world, stage="make", assay=None)
    world.ok("approve", LOOP, "--memo", memo_id, user="member")
    for act, who in (("send", "member"), ("agree", "bench"), ("start", "bench")):
        world.ok("memo", act, memo_id, user=who)
    out = world.run("return", memo_id, user="bench")
    assert out.exit_code != 0 and "at least one original" in out.output
    out = world.run("return", memo_id, str(table_for(world, memo_id)), user="bench")
    assert out.exit_code != 0 and "names no assay format" in out.output
    out = world.ok("return", memo_id, "--original", str(original_file(world)), user="bench")
    assert "NO TABLE" in out.output
    world.ok("memo", "accept", memo_id, user="member")
    assert state(world, memo_id).state == lm.ACCEPTED


def test_a_test_memo_needs_its_table(world):
    signed_design(world)
    memo_id = memo_to(world, "in progress")
    out = world.run("return", memo_id, "--original", str(original_file(world)), user="bench")
    assert out.exit_code != 0 and "give the table's file" in out.output


# ---- nothing is ever replaced ----------------------------------------------------------------

def test_a_second_return_needs_supersedes_and_never_touches_the_first(world):
    signed_design(world)
    memo_id = returned(world)
    first = {p: (world.data / p).read_bytes() for p in data_files(world)}
    out = world.run("return", memo_id, str(table_for(world, memo_id, "flags")), user="bench")
    assert out.exit_code != 0 and "only a corrected file" in out.output
    out = world.run("return", memo_id, str(table_for(world, memo_id, "flags")),
                    "--supersedes", "1", user="bench")
    assert out.exit_code != 0 and "--reason" in out.output
    out = world.run("return", memo_id, str(table_for(world, memo_id, "flags")),
                    "--supersedes", "3", "--reason", "x", user="bench")
    assert out.exit_code != 0 and "standing return is 1" in out.output
    assert set(data_files(world)) == set(first)
    out = world.ok("return", memo_id, str(table_for(world, memo_id, "flags")),
                   "--supersedes", "1", "--reason", "wrong export file was sent", user="bench")
    assert "Return 2" in out.output and "OK WITH FLAGS" in out.output
    for path, content in first.items():
        assert (world.data / path).read_bytes() == content
    live = ret.live_return(memo(world, memo_id))
    assert live.k == 2 and live.supersedes == 1
    st = state(world, memo_id)
    assert st.state == lm.RETURNED and any("replaces return 1" in n for n in st.notes)
    assert problems(world) == []


def test_an_accepted_return_is_not_replaced(world):
    signed_design(world)
    memo_id = returned(world)
    world.ok("memo", "accept", memo_id, user="member")
    out = world.run("return", memo_id, str(table_for(world, memo_id)),
                    "--supersedes", "1", "--reason", "late correction", user="bench")
    assert out.exit_code != 0 and "nobody has signed it" in out.output
    out = world.run("return", memo_id, str(table_for(world, memo_id)), user="bench")
    assert out.exit_code != 0 and "accepted" in out.output


def test_a_folder_with_no_manifest_is_an_interrupted_return_that_nothing_reuses(world, monkeypatch):
    signed_design(world)
    memo_id = memo_to(world, "in progress")
    real = filing.file_new
    calls = []

    def fails_on_the_table(src, dest, **kwargs):
        calls.append(dest.name)
        if dest.name == "SYNTHETIC_result.csv":
            raise OSError("SYNTHETIC full disk")
        return real(src, dest, **kwargs)

    monkeypatch.setattr(filing, "file_new", fails_on_the_table)
    out = world.run("return", memo_id, str(table_for(world, memo_id)),
                    "--original", str(original_file(world)), user="bench")
    assert out.exit_code != 0 and "interrupted" in out.output and "next number" in out.output
    base = f"project_a/{exp_name(world)}/{memo_id}"
    assert (world.data / "immutable" / base / "return_1" / "SYNTHETIC_reader_export.txt").is_file()
    assert not (world.data / "append_only" / base / "return_1" / "manifest.json").exists()
    assert state(world, memo_id).state == lm.IN_PROGRESS
    assert ret.returns_of(memo(world, memo_id)) == []
    assert ret.interrupted_returns(memo(world, memo_id)) == [f"append_only/{base}/return_1"]
    notes = [f.message for f in lr.check_loop(world.loop()) if f.level == "note"]
    assert any("an interrupted return" in n for n in notes) and problems(world) == []
    monkeypatch.setattr(filing, "file_new", real)
    out = world.ok("return", memo_id, str(table_for(world, memo_id)),
                   "--original", str(original_file(world)), user="bench")
    assert "Return 2" in out.output
    # The interrupted folder is as it was left.
    assert sorted(p.name for p in (world.data / "immutable" / base / "return_1").iterdir()) \
        == ["SYNTHETIC_reader_export.txt"]
    assert ret.live_return(memo(world, memo_id)).k == 2


def test_a_number_already_taken_on_disk_is_never_reused(world):
    signed_design(world)
    memo_id = memo_to(world, "in progress")
    base = world.data / "append_only" / "project_a" / exp_name(world) / memo_id
    (base / "return_1").mkdir(parents=True)
    (base / "return_1" / "SYNTHETIC_left_behind.txt").write_text("SYNTHETIC\n")
    out = world.ok("return", memo_id, str(table_for(world, memo_id)), user="bench")
    assert "Return 2" in out.output
    assert sorted(p.name for p in (base / "return_1").iterdir()) == ["SYNTHETIC_left_behind.txt"]


def test_a_failed_or_ignored_read_only_request_is_not_an_error(world, monkeypatch):
    """Some network filesystems ignore the request; nothing depends on it."""
    signed_design(world)
    memo_id = memo_to(world, "in progress")

    def refuses(*args, **kwargs):
        raise PermissionError("SYNTHETIC: this filesystem keeps its own permissions")

    monkeypatch.setattr(os, "fchmod", refuses)
    monkeypatch.setattr("pathlib.Path.chmod", refuses)
    world.ok("return", memo_id, str(table_for(world, memo_id)),
             "--original", str(original_file(world)), user="bench")
    assert ret.manifest_state(ret.live_return(memo(world, memo_id))) == "ok"


def test_check_notices_a_changed_or_missing_file_and_a_changed_manifest(world):
    signed_design(world)
    memo_id = returned(world)
    record = ret.live_return(memo(world, memo_id))
    folder = record.folder("append_only")
    assert problems(world) == []
    table = folder / "SYNTHETIC_result.csv"
    kept = table.read_bytes()
    os.chmod(table, 0o644)
    table.write_bytes(kept + b"x")                 # a person outside any session
    assert any("not the file that was returned" in p for p in problems(world))
    table.write_bytes(kept)
    manifest = folder / "manifest.json"
    os.chmod(manifest, 0o644)
    manifest.write_text(manifest.read_text() + "\n")
    assert any("fingerprints differ" in p for p in problems(world))
    st = state(world, memo_id)
    assert st.state == lm.IN_PROGRESS and any("does not stand" in n for n in st.notes)


def test_on_a_computer_without_the_data_the_records_still_read(world):
    signed_design(world)
    memo_id = returned(world)
    world.monkeypatch.delenv("MURMURENT_DATA_ROOT")
    assert state(world, memo_id).state == lm.RETURNED
    found = lr.check_loop(world.loop())
    assert any("were not checked" in f.message for f in found if f.level == "note")
    assert not [f for f in found if f.level == "problem"]
    out = world.run("memo", "accept", memo_id, user="member")
    assert out.exit_code != 0 and "data root is not set on this computer" in out.output


def test_stray_files_among_the_returns_are_problems(world):
    signed_design(world)
    memo_id = returned(world)
    folder = world.loop_dir / "cycle_01" / "returns"
    (folder / "notes.md").write_text("stray\n")
    (folder / "C01-T9_r1.md").write_text("---\nmemo: C01-T9\n---\n")
    found = problems(world)
    assert any("not a return's" in p for p in found)
    assert any("no memo C01-T9" in p for p in found)
    assert memo_id


# ---- accepting -------------------------------------------------------------------------------

def test_accepting_signs_the_return(world):
    signed_design(world)
    world.project(slack_channel_id="C0SYNTHETIC1")
    memo_id = returned(world)
    world.posted.clear()
    out = world.ok("memo", "accept", memo_id, user="member")
    assert "Signed: C01-T1 is accepted" in out.output
    st = state(world, memo_id)
    assert st.state == lm.ACCEPTED and st.final
    record = ret.live_return(memo(world, memo_id))
    assert record.outcome == "accepted" and record.meta["approved_by"] == "@member"
    assert ret.acceptance_sign(record).valid
    assert world.posted == [("C0SYNTHETIC1", f"{memo_id}: accepted (@member)")]
    assert problems(world) == []
    out = world.run("memo", "accept", memo_id, user="lead")
    assert out.exit_code != 0 and "already accepted" in out.output


def test_the_assignee_does_not_accept_their_own_return(world):
    signed_design(world)
    memo_id = returned(world, memo_id=None)
    out = world.run("memo", "accept", memo_id, user="bench")
    assert out.exit_code != 0 and "designated member who is not the person" in out.output
    # Also when the assignee is a designated member.
    second = memo_to(world, "approved", assign="@member")
    world.ok("memo", "send", second, user="lead")
    world.ok("memo", "agree", second, user="member")
    world.ok("return", second, str(table_for(world, second)), user="member")
    out = world.run("memo", "accept", second, user="member")
    assert out.exit_code != 0 and "self_accept" in out.output
    world.ok("memo", "accept", second, user="lead")


def test_self_accept_is_signed_by_the_lead_with_the_loop(world):
    from .loop_fixtures import audit, fill_design, new_loop
    new_loop(world)
    world.edit(world.loop_dir / "loop.md", "self_accept: false", "self_accept: true")
    world.ok("approve", LOOP, user="lead")
    world.ok("design", LOOP)
    fill_design(world)
    audit(world)
    world.ok("approve", LOOP, "--design", user="lead")
    memo_id = new_memo(world, assign="@lead")
    world.ok("approve", LOOP, "--memo", memo_id, user="lead")
    for act in ("send", "agree", "start"):
        world.ok("memo", act, memo_id, user="lead")
    world.ok("return", memo_id, str(table_for(world, memo_id)), user="lead")
    world.ok("memo", "accept", memo_id, user="lead")
    assert state(world, memo_id).state == lm.ACCEPTED
    assert any("self_accept" in f.message for f in lr.check_loop(world.loop()) if f.level == "note")
    # Turning it off afterwards undoes the lead's signature of the loop, and with it the rest.
    world.edit(world.loop_dir / "loop.md", "self_accept: true", "self_accept: false")
    assert not lr.loop_sign(world.loop()).valid


def test_accepting_is_refused_away_from_a_terminal_and_when_declined(world):
    signed_design(world)
    memo_id = returned(world)
    world.terminal(False)
    out = world.run("memo", "accept", memo_id, user="member")
    assert out.exit_code != 0 and "terminal" in out.output
    world.terminal(True)
    out = world.run("memo", "accept", memo_id, user="member", answer="n\n")
    assert out.exit_code != 0
    assert state(world, memo_id).state == lm.RETURNED
    assert ret.live_return(memo(world, memo_id)).outcome == ""


def test_an_outcome_written_by_hand_is_not_an_acceptance(world):
    signed_design(world)
    memo_id = returned(world)
    record = ret.live_return(memo(world, memo_id)).record.path
    text = record.read_text().replace("outcome: ''", "outcome: accepted")
    for key, value in (("approved_by", "'@member'"), ("approved", "2026-12-25"),
                       ("approved_hash", "f" * 64)):
        text = text.replace(f"{key}: ''", f"{key}: {value}")
    record.write_text(text)
    st = state(world, memo_id)
    assert st.state == lm.RETURNED and any("says accepted" in n for n in st.notes)
    assert any("it says accepted" in p for p in problems(world))


@pytest.mark.parametrize("kind, flag, said", [
    ("ok", "--close-failed", "it can be accepted, not closed as failed"),
    ("ok", "--admit-despite-failure", "it can be accepted, not admitted despite failure"),
    ("failed", None, "it can be closed as failed or admitted despite failure, not accepted"),
])
def test_the_outcome_must_fit_the_verdict(world, kind, flag, said):
    signed_design(world)
    memo_id = returned(world, kind)
    args = ["memo", "accept", memo_id] + ([flag, "--reason", "SYNTHETIC"] if flag else [])
    out = world.run(*args, user="member")
    assert out.exit_code != 0 and said in out.output


def test_closing_a_failed_run_adds_a_row_to_how_this_project_breaks(world):
    signed_design(world)
    breaks = world.repo / "how_this_project_breaks.md"
    breaks.write_text("# How this project breaks\n\n| Date | What broke | How it was caught | "
                      "What changed |\n|---|---|---|---|\n| 2026-01-01 | SYNTHETIC earlier | x | y |")
    before = breaks.read_text()
    memo_id = returned(world, "failed")
    out = world.ok("memo", "accept", memo_id, "--close-failed", "--reason",
                   "SYNTHETIC: kill control | degraded", user="member")
    assert "A row was added" in out.output
    after = breaks.read_text()
    assert after.startswith(before + "\n")                      # lines are only added
    row = after[len(before):].strip()
    assert row.count("|") == 5 and memo_id in row and "kill control / degraded" in row
    assert state(world, memo_id).state == lm.CLOSED_FAILED
    assert problems(world) == []


def test_the_file_is_made_when_the_project_has_none(world):
    signed_design(world)
    memo_id = returned(world, "failed")
    world.ok("memo", "accept", memo_id, "--close-failed", user="member")
    text = (world.repo / "how_this_project_breaks.md").read_text()
    assert text.startswith("# How this project breaks") and memo_id in text


def test_admitting_a_failed_run_needs_a_second_member_and_a_reason(world):
    signed_design(world)
    memo_id = returned(world, "failed", user="member")      # filed by a designated member
    out = world.run("memo", "accept", memo_id, "--admit-despite-failure", user="lead")
    assert out.exit_code != 0 and "written reason" in out.output
    out = world.run("memo", "accept", memo_id, "--admit-despite-failure", "--reason",
                    "SYNTHETIC: control lot known to be weak", user="member")
    assert out.exit_code != 0 and "second designated member" in out.output
    out = world.ok("memo", "accept", memo_id, "--admit-despite-failure", "--reason",
                   "SYNTHETIC: control lot known to be weak", user="lead")
    assert "with and without it" in out.output
    st = state(world, memo_id)
    assert st.state == lm.ADMITTED
    record = ret.live_return(memo(world, memo_id))
    assert record.meta["outcome_reason"].startswith("SYNTHETIC: control lot")
    # The signature covers the reason.
    world.edit(record.record.path, "control lot known to be weak", "no reason at all")
    assert state(world, memo_id).state == lm.RETURNED


def test_a_reason_with_an_identifier_shape_is_not_recorded(world):
    signed_design(world)
    memo_id = returned(world, "failed")
    out = world.run("memo", "accept", memo_id, "--close-failed", "--reason",
                    "sample from MRN-44556677", user="member")
    assert out.exit_code != 0 and "44556677" not in out.output
    assert state(world, memo_id).state == lm.RETURNED


def test_accepting_is_refused_while_the_design_is_unsigned(world):
    signed_design(world)
    memo_id = returned(world)
    world.edit(world.loop_dir / "cycle_01" / "design.md", "SYNTHETIC content for this section.",
               "Changed SYNTHETIC content.")
    out = world.run("memo", "accept", memo_id, user="member")
    assert out.exit_code != 0 and "design's signature is broken" in out.output


def test_a_closed_memo_whose_format_changed_later_is_a_note_not_a_problem(world):
    from murmurent.core import assay_format as af
    from murmurent.core.commons import commons_root
    signed_design(world)
    memo_id = returned(world)
    world.ok("memo", "accept", memo_id, user="member")
    text = (commons_root() / af.SHIPPED_FORMAT_DIR / "plate_viability.yaml").read_text()
    target = world.repo / af.PROJECT_FORMAT_DIR / "plate_viability.yaml"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text + "\n# SYNTHETIC later change\n")
    assert ret.changed_since_return(memo(world, memo_id)) == ["format"]
    found = lr.check_loop(world.loop())
    assert any("the assay format file changed after" in f.message for f in found if f.level == "note")
    assert not [f for f in found if f.level == "problem"]
    # A change to the memo itself after its result came back stays a problem.
    world.edit(memo_file(world, memo_id), "Why: SYNTHETIC", "Why: rewritten SYNTHETIC")
    assert any(memo_id in f.where for f in lr.check_loop(world.loop()) if f.level == "problem")


# ---- what the inspector and the security guard found -----------------------------------------

def return_record(w, memo_id, k=1):
    return w.loop_dir / "cycle_01" / "returns" / f"{memo_id}_r{k}.md"


def check_exit(w):
    out = w.run("check", LOOP)
    return out.exit_code, out.output


def test_a_verdict_typed_over_in_the_record_is_not_believed(world):
    """The manifest under the data root says FAILED RUN and the record in the
    repository is changed by hand to say OK. The manifest is what is read."""
    signed_design(world)
    memo_id = returned(world, "failed")
    record = return_record(world, memo_id)
    world.edit(record, "verdict: FAILED RUN", "verdict: OK")
    live = ret.live_return(memo(world, memo_id))
    assert live.verdict == "FAILED RUN" and live.said_verdict == "OK"
    assert ret.disagreements(live) == ["verdict"]
    code, text = check_exit(world)
    assert code == 1 and "does not say what its manifest" in text and record.name in text
    out = world.run("memo", "accept", memo_id, user="member")
    assert out.exit_code != 0 and "the record says OK, the manifest says FAILED RUN" in out.output
    assert state(world, memo_id).state == lm.RETURNED
    # Put back, it is a failed run again, to be closed as one.
    world.edit(record, "verdict: OK", "verdict: FAILED RUN")
    assert check_exit(world)[0] == 0
    world.ok("memo", "accept", memo_id, "--close-failed", user="member")


def test_a_table_that_was_not_accepted_cannot_be_made_ok_by_hand(world):
    signed_design(world)
    memo_id = returned(world, "bad")
    world.edit(return_record(world, memo_id), "verdict: NOT ACCEPTED", "verdict: OK")
    assert state(world, memo_id).state == lm.IN_PROGRESS
    assert check_exit(world)[0] == 1
    assert world.run("memo", "accept", memo_id, user="member").exit_code != 0


def test_counts_typed_over_in_the_record_are_reported(world):
    signed_design(world)
    memo_id = returned(world, "flags")
    record = return_record(world, memo_id)
    text = record.read_text(encoding="utf-8")
    assert '"row_flag": 1' in text
    record.write_text(text.replace('"row_flag": 1', '"row_flag": 0'), encoding="utf-8")
    code, said = check_exit(world)
    assert code == 1 and "counts" in said
    assert world.run("memo", "accept", memo_id, user="member").exit_code != 0


def test_a_return_is_not_accepted_where_its_manifest_cannot_be_read(world):
    signed_design(world)
    memo_id = returned(world)
    manifest = next(world.data.rglob("manifest.json"))
    kept = manifest.read_bytes()
    os.chmod(manifest, 0o644)
    manifest.write_bytes(kept.replace(b'"verdict": "OK"', b'"verdict": "OK WITH FLAGS"'))
    out = world.run("memo", "accept", memo_id, user="member")
    assert out.exit_code != 0 and "the manifest of return 1 is changed" in out.output
    manifest.write_bytes(kept)
    world.ok("memo", "accept", memo_id, user="member")


def test_someone_who_left_the_project_accepts_nothing(world):
    signed_design(world)
    memo_id = returned(world)
    world.project(members="['@lead', '@bench']")
    out = world.run("memo", "accept", memo_id, user="member")
    assert out.exit_code != 0 and "no longer a member of project" in out.output
    assert state(world, memo_id).state == lm.RETURNED
    world.project()
    world.ok("memo", "accept", memo_id, user="member")
    # A signature made while a member stops counting when the signer leaves.
    world.project(members="['@lead', '@bench']")
    assert check_exit(world)[0] == 1


def test_a_forged_stamp_on_a_closed_memo_is_a_problem(world):
    """Once a memo's result is accepted, a later change to what the memo's
    signature covered is a note. A stamp that was typed over is not such a
    change: the hash is wrong, or the signer is not designated."""
    signed_design(world)
    memo_id = returned(world)
    world.ok("memo", "accept", memo_id, user="member")
    path = memo_file(world, memo_id)
    assert check_exit(world)[0] == 0
    signed_by = "approved" + "_by: '@member'"
    assert signed_by in path.read_text(encoding="utf-8")
    world.edit(path, signed_by, signed_by.replace("@member", "@bench"))
    code, text = check_exit(world)
    assert code == 1 and path.name in text
    world.edit(path, signed_by.replace("@member", "@bench"), signed_by)
    assert check_exit(world)[0] == 0
    line = next(l for l in path.read_text(encoding="utf-8").splitlines()
                if l.startswith("approved" + "_hash:"))
    world.edit(path, line, "approved" + "_hash: " + "f" * 64)
    code, text = check_exit(world)
    assert code == 1 and path.name in text


def test_two_returns_standing_at_once_are_reported_and_the_lower_stands(world, monkeypatch):
    """Two people return a result to one memo at the same moment, each seeing
    no return yet. Here the second is let past both looks that would stop it."""
    signed_design(world)
    memo_id = returned(world)
    monkeypatch.setattr(ret, "standing_returns", lambda memo: [])
    monkeypatch.setattr(ret, "_filed_meanwhile", lambda *a, **k: None)
    world.ok("return", memo_id, str(table_for(world, memo_id, "flags")), user="bench")
    monkeypatch.undo()
    world.monkeypatch.setenv("MURMURENT_LAB_MGMT_REPO", str(world.lab))
    world.monkeypatch.setenv("MURMURENT_DATA_ROOT", str(world.data))
    world.monkeypatch.setenv("MURMURENT_MACHINE_ROLE", "host")
    world.terminal(True)
    m = memo(world, memo_id)
    assert [r.k for r in ret.standing_returns(m)] == [1, 2]
    assert ret.live_return(m).k == 1
    code, text = check_exit(world)
    assert code == 1 and "returns 1 and 2 standing at once" in text
    out = world.run("memo", "accept", memo_id, user="member")
    assert out.exit_code != 0 and "the lower number, stands" in out.output


def test_a_return_filed_meanwhile_stops_the_later_one_after_it_claimed_its_folder(world, monkeypatch):
    """The second of two returns at the same moment sees, once it has claimed
    its own folder, that a lower number stands under the data root."""
    signed_design(world)
    memo_id = returned(world)
    before = data_files(world)
    monkeypatch.setattr(ret, "standing_returns", lambda memo: [])
    out = world.run("return", memo_id, str(table_for(world, memo_id, "flags")), user="bench")
    assert out.exit_code != 0 and "nothing was filed" in out.output, out.output
    assert "Return 1 of memo" in out.output and "The lower number stands" in out.output
    assert data_files(world) == before            # nothing of the second was filed
    assert not return_record(world, memo_id, 2).exists()
    monkeypatch.undo()
    world.monkeypatch.setenv("MURMURENT_LAB_MGMT_REPO", str(world.lab))
    world.monkeypatch.setenv("MURMURENT_DATA_ROOT", str(world.data))
    assert ret.live_return(memo(world, memo_id)).k == 1


def test_a_link_inside_a_folder_of_originals_is_refused(world):
    signed_design(world)
    memo_id = memo_to(world, "in progress")
    folder = world.tmp / "bench" / "run_folder"
    (folder / "day1").mkdir(parents=True)
    (folder / "day1" / "SYNTHETIC_a.txt").write_text("SYNTHETIC\n", encoding="utf-8")
    elsewhere = world.tmp / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "SYNTHETIC_other.txt").write_text("SYNTHETIC\n", encoding="utf-8")
    (folder / "linked").symlink_to(elsewhere, target_is_directory=True)
    out = world.run("return", memo_id, str(table_for(world, memo_id)), "--original", str(folder),
                    user="bench")
    assert out.exit_code != 0 and "holds a link (linked)" in out.output
    assert data_files(world) == []
    (folder / "linked").unlink()
    (folder / "day1" / "SYNTHETIC_link.txt").symlink_to(elsewhere / "SYNTHETIC_other.txt")
    out = world.run("return", memo_id, str(table_for(world, memo_id)), "--original", str(folder),
                    user="bench")
    assert out.exit_code != 0 and "holds a link" in out.output and data_files(world) == []


def test_a_working_file_left_out_of_a_folder_of_originals_is_said(world):
    signed_design(world)
    memo_id = memo_to(world, "in progress")
    folder = world.tmp / "bench" / "run_folder"
    folder.mkdir(parents=True)
    (folder / "SYNTHETIC_a.txt").write_text("SYNTHETIC\n", encoding="utf-8")
    working = ".SYNTHETIC_a.txt.partial-0123456789ab"
    assert filing.is_working_name(working)
    (folder / working).write_text("half\n", encoding="utf-8")
    out = world.ok("return", memo_id, str(table_for(world, memo_id)), "--original", str(folder),
                   user="bench")
    assert "1 file(s) inside a folder of originals were left out" in out.output
    assert not [p for p in data_files(world) if p.endswith(working)]


@pytest.mark.parametrize("name", ["patient_9999-888-777.txt", "export_999-888-777_plate1.txt"])
def test_an_identifier_joined_to_a_file_name_by_an_underscore_is_seen(world, name):
    signed_design(world)
    memo_id = memo_to(world, "in progress")
    out = world.run("return", memo_id, str(table_for(world, memo_id)),
                    "--original", str(original_file(world, name)), user="bench")
    assert out.exit_code != 0 and "a file name" in out.output and "888" not in out.output
    assert data_files(world) == []


def test_an_identifier_joined_by_an_underscore_in_a_cell_is_seen(world):
    from .loop_fixtures import SAMPLES, plate, write_table
    signed_design(world)
    memo_id = memo_to(world, "in progress")
    rows = plate(memo_id, samples=SAMPLES)
    rows[2]["note"] = "SYNTHETIC_card_9999-888-777_x"
    out = world.run("return", memo_id, str(write_table(world.tmp / "SYNTHETIC_t.csv", rows)),
                    user="bench")
    assert out.exit_code != 0 and "column note" in out.output and "888" not in out.output
    assert data_files(world) == []
    assert lr.identifier_shapes("ward_9999-888-777") and not lr.identifier_shapes("plate_12_well_3")


@pytest.mark.parametrize("encoding", ["utf-16", "utf-16-le", "latin-1"])
def test_a_table_that_is_not_utf8_text_is_refused_before_anything_is_filed(world, encoding):
    """A spreadsheet's "Unicode text" is UTF-16. Read as UTF-8 it shows no
    identifier, whatever it holds, so it is not filed at all."""
    signed_design(world)
    memo_id = memo_to(world, "in progress")
    table = table_for(world, memo_id)
    text = table.read_text(encoding="utf-8").replace("SYNTHETIC bubble", "caf\u00e9")
    table.write_bytes((text + "caf\u00e9 9999-888-777\n").encode(encoding))
    out = world.run("return", memo_id, str(table), "--original", str(original_file(world)),
                    user="bench")
    assert out.exit_code != 0 and "UTF-8" in out.output and "CSV" in out.output
    assert data_files(world) == [] and not return_record(world, memo_id).exists()


def test_a_protected_record_holds_the_verdict_and_no_counts(world):
    signed_design(world)
    world.project(sensitivity="protected", reb_number="SYNTHETIC-1", reb_expires="2099-01-01")
    memo_id = memo_to(world, "in progress", samples=("SYNTHETIC_cmpd_01",))
    world.ok("return", memo_id, str(table_for(world, memo_id, "flags")),
             "--original", str(original_file(world)), user="bench")
    meta = lr.read_record(return_record(world, memo_id)).meta
    assert meta["verdict"] == "OK WITH FLAGS" and meta["counts"] == ret.WITHHELD
    text = return_record(world, memo_id).read_text(encoding="utf-8")
    assert "rows:" not in text and "row_flag" not in text and "<6" not in text
    manifest = json.loads(next(world.data.rglob("manifest.json")).read_text())
    assert manifest["counts"]["row_flag"] == 1         # the counts are with the data
    assert check_exit(world)[0] == 0


def test_nothing_from_a_table_reaches_the_terminal_as_an_escape_sequence(world):
    from .loop_fixtures import SAMPLES, plate, write_table
    signed_design(world)
    memo_id = memo_to(world, "in progress")
    rows = plate(memo_id, samples=SAMPLES)
    rows[0]["qc"], rows[0]["note"] = "flag", "SYNTHETIC \x1b[2J\x1b[1;1H cleared \x07"
    rows[1]["plate"] = "P1\x1b]0;title\x07"
    out = world.run("return", memo_id, str(write_table(world.tmp / "SYNTHETIC_e.csv", rows)),
                    "--original", str(original_file(world, "SYNTHETIC_\x1b[31mred.txt")),
                    user="bench")
    assert "is filed" in out.output
    assert "\x1b" not in out.output and "\x07" not in out.output
    assert "SYNTHETIC ?[2J" in out.output


@pytest.mark.parametrize("record, why", [
    (dict(sensitivity="protected", reb_number="SYNTHETIC-1", reb_expires="2099-01-01"),
     "is protected"),
    (dict(sensitivity=None), "does not say how sensitive"),
    (dict(sensitivity="SYNTHETIC-unknown-word"), "does not say how sensitive"),
])
def test_assay_check_prints_no_row_text_where_the_project_is_protected_or_unknown(world, record, why):
    """`murmurent assay check` is run on a table before it is returned. In a
    protected project, or one whose record does not say, it prints the
    verdict and where each problem is, and nothing a row holds."""
    from click.testing import CliRunner

    from murmurent.cli import cli

    from .loop_fixtures import SAMPLES, plate, write_table
    world.project(**record)
    rows = plate("C01-T1", samples=SAMPLES)
    rows[0]["qc"], rows[0]["note"] = "flag", "SYNTHETIC secret remark"
    rows[1]["value"] = "SYNTHETIC-not-a-number"
    table = write_table(world.tmp / "SYNTHETIC_named_for_someone.csv", rows)
    for extra in ([], ["--json"]):
        out = CliRunner().invoke(cli, ["assay", "check", str(table), "--assay", "plate_viability",
                                       "--repo", str(world.repo), *extra])
        assert out.exit_code == 1, out.output
        for hidden in ("secret remark", "not-a-number", "SYNTHETIC_ref_01", "named_for_someone"):
            assert hidden not in out.output, hidden
        assert "NOT ACCEPTED" in out.output
    out = CliRunner().invoke(cli, ["assay", "check", str(table), "--assay", "plate_viability",
                                   "--repo", str(world.repo)])
    assert "nothing from the table's rows is printed" in out.output and why in out.output
    # In a standard project the same table is described in full.
    world.project()
    out = CliRunner().invoke(cli, ["assay", "check", str(table), "--assay", "plate_viability",
                                   "--repo", str(world.repo)])
    assert "not-a-number" in out.output and "named_for_someone" in out.output


# ---- a return nobody filed, and a verdict nobody computed (the inspector's second round) ----

def _front(path, **changes):
    """Change lines of a record's top part by hand, as a person in an editor could."""
    import yaml
    head, body = path.read_text(encoding="utf-8")[4:].split("\n---\n", 1)
    meta = yaml.safe_load(head)
    meta.update(changes)
    path.write_text("---\n" + yaml.safe_dump(meta, sort_keys=False) + "---\n" + body,
                    encoding="utf-8")
    return meta


def _relabel_ok(manifest):
    """Make the manifest of a failed run say OK, in a plain shell."""
    data = json.loads(manifest.read_text(encoding="utf-8"))
    data["verdict"] = data["check"]["verdict"] = "OK"
    data["counts"]["plates_failed"] = data["check"]["counts"]["plates_failed"] = 0
    for plate_ in data["check"]["plates"]:
        plate_["verdict"], plate_["reasons"] = "OK", []
    os.chmod(manifest, 0o644)
    manifest.write_text(json.dumps(data, indent=1), encoding="utf-8")
    return data


def _manifest(w, memo_id, k=1):
    return ret.returns_of(memo(w, memo_id))[k - 1].folder("append_only") / "manifest.json"


def test_the_line_in_the_memos_history_names_the_manifest_that_was_filed(world):
    signed_design(world)
    memo_id = returned(world, "failed")
    live = ret.live_return(memo(world, memo_id))
    line = ret.filed_line(live)
    assert line["verdict"] == "FAILED RUN" and line["return"] == 1
    assert line["manifest_sha256"] == live.manifest_sha == filing.sha256_of(_manifest(world, memo_id))
    assert ret.not_as_filed(live) == []


def test_a_failed_run_relabelled_ok_in_manifest_and_record_is_not_accepted(world):
    """The manifest is rewritten to say OK and the record's fingerprint,
    verdict and counts are changed to match, so the two agree. The table is
    checked again: a verdict is what the check gives, not what a file says."""
    signed_design(world)
    memo_id = returned(world, "failed")
    manifest = _manifest(world, memo_id)
    data = _relabel_ok(manifest)
    _front(return_record(world, memo_id), manifest_sha256=filing.sha256_of(manifest),
           verdict="OK", counts=data["counts"])
    live = ret.live_return(memo(world, memo_id))
    assert ret.disagreements(live) == [] and live.verdict == "OK"      # the two files agree
    code, said = check_exit(world)
    assert code == 1 and "checked again it is FAILED RUN; the manifest says OK" in said
    assert "is not the return the memo's history says was filed" in said
    out = world.run("memo", "accept", memo_id, user="member")
    assert out.exit_code != 0 and "not signed" in out.output
    assert state(world, memo_id).state == lm.RETURNED
    out = world.run("analyze", LOOP, user="member")
    assert out.exit_code != 0 and "cannot be relied on" in out.output
    assert not list(world.data.rglob("context_pack_*"))


def test_a_history_line_typed_to_match_does_not_help(world):
    """The same, with the memo's history line changed too. The check of the
    table still gives FAILED RUN."""
    signed_design(world)
    memo_id = returned(world, "failed")
    manifest = _manifest(world, memo_id)
    data = _relabel_ok(manifest)
    digest = filing.sha256_of(manifest)
    _front(return_record(world, memo_id), manifest_sha256=digest, verdict="OK",
           counts=data["counts"])
    file = memo_file(world, memo_id)
    text = file.read_text(encoding="utf-8")
    old = ret.filed_line(ret.live_return(memo(world, memo_id)))["manifest_sha256"]
    file.write_text(text.replace(old, digest).replace('"verdict": "FAILED RUN"', '"verdict": "OK"'),
                    encoding="utf-8")
    live = ret.live_return(memo(world, memo_id))
    assert ret.filed_line(live)["verdict"] == "OK" and ret.filed_line(live)["manifest_sha256"] == digest
    wrong = ret.not_as_filed(live)
    assert len(wrong) == 1 and "checked again it is FAILED RUN" in wrong[0]
    assert world.run("memo", "accept", memo_id, user="member").exit_code != 0


def test_a_return_made_by_hand_is_not_a_return(world):
    """A second return folder and a second record, written by hand from copies
    of the first, saying OK and that they replace return 1. Nothing was
    overwritten, and `murmurent loop return` was never run."""
    import shutil
    signed_design(world)
    memo_id = returned(world, "failed")
    first = _manifest(world, memo_id).parent
    second = first.parent / "return_2"
    second.mkdir()
    for path in first.iterdir():
        if path.name != "manifest.json":
            shutil.copy(path, second / path.name)
    data = json.loads((first / "manifest.json").read_text(encoding="utf-8"))
    data.update({"return": 2, "supersedes": 1, "reason": "SYNTHETIC corrected file", "verdict": "OK",
                 "append_only": data["append_only"].replace("return_1", "return_2")})
    data["counts"]["plates_failed"] = 0
    for entry in data["files"]:
        if entry["path"].startswith("append_only"):
            entry["path"] = entry["path"].replace("return_1", "return_2")
    (second / "manifest.json").write_text(json.dumps(data, indent=1), encoding="utf-8")
    record = return_record(world, memo_id, 2)
    record.write_text(return_record(world, memo_id).read_text(encoding="utf-8"), encoding="utf-8")
    _front(record, **{"return": 2, "supersedes": 1, "reason": data["reason"], "verdict": "OK",
                      "counts": data["counts"], "append_only": data["append_only"],
                      "manifest_sha256": filing.sha256_of(second / "manifest.json")})
    live = ret.live_return(memo(world, memo_id))
    assert live.k == 2 and ret.disagreements(live) == []
    code, said = check_exit(world)
    assert code == 1 and "has no line in the memo's history" in said and record.name in said
    out = world.run("memo", "accept", memo_id, user="member")
    assert out.exit_code != 0 and "made by hand are not a return" in out.output
    assert world.run("analyze", LOOP, user="member").exit_code != 0
    assert not list(world.data.rglob("context_pack_*"))


@pytest.mark.parametrize("line, typed", [("memo", "C01-T9"), ("loop", "another_loop"),
                                         ("cycle", 2), ("return", 2)])
@pytest.mark.parametrize("signed", [False, True])
def test_the_lines_that_say_which_return_it_is_are_held_against_the_files_name(world, line,
                                                                               typed, signed):
    signed_design(world)
    memo_id = returned(world, "failed")
    if signed:
        world.ok("memo", "accept", memo_id, "--close-failed", user="member")
    record = return_record(world, memo_id)
    _front(record, **{line: typed})
    assert ret.misnamed(ret.returns_of(memo(world, memo_id))[0]) == [line]
    code, said = check_exit(world)
    assert code == 1 and "says it is another return" in said and f"line(s) {line}" in said
    if not signed:
        out = world.run("memo", "accept", memo_id, "--close-failed", user="member")
        assert out.exit_code != 0 and "says it is another return" in out.output


def test_a_format_changed_after_a_return_was_filed(world):
    """The table cannot be checked again against a format that is no longer
    the one it was filed under. Before anyone signs, that stops acceptance;
    a return signed while the format was unchanged stays signed."""
    from murmurent.core import assay_format as af
    signed_design(world)
    memo_id = returned(world, "ok")
    shipped = af.require_format("plate_viability", world.repo, None)
    copy = world.repo / af.PROJECT_FORMAT_DIR / "plate_viability.yaml"
    copy.parent.mkdir(parents=True, exist_ok=True)
    copy.write_text(shipped.path.read_text(encoding="utf-8") + "\n# SYNTHETIC: a later remark\n",
                    encoding="utf-8")
    live = ret.live_return(memo(world, memo_id))
    assert any("is not the file this return was checked against" in s for s in ret.recheck(live))
    out = world.run("memo", "accept", memo_id, user="member")
    assert out.exit_code != 0 and "--supersedes 1" in out.output
    copy.unlink()
    world.ok("memo", "accept", memo_id, user="member")
    copy.write_text(shipped.path.read_text(encoding="utf-8") + "\n# SYNTHETIC: a later remark\n",
                    encoding="utf-8")
    assert ret.recheck(ret.live_return(memo(world, memo_id))) == []


def _later_remark(world):
    """A project copy of the shipped format with one remark added: another
    file, so another fingerprint, and the same rules."""
    from murmurent.core import assay_format as af
    shipped = af.require_format("plate_viability", world.repo, None)
    copy = world.repo / af.PROJECT_FORMAT_DIR / "plate_viability.yaml"
    copy.parent.mkdir(parents=True, exist_ok=True)
    copy.write_text(shipped.path.read_text(encoding="utf-8") + "\n# SYNTHETIC: a later remark\n",
                    encoding="utf-8")
    return copy


def test_following_the_advice_after_a_format_changed_lets_the_cycle_go_on(world):
    """The message says: put the format back, or file the table again as a
    correction. After the second, the correction is the standing return and
    the only one checked again; the return it replaced is kept as filed and
    its table is not read, and the memo's signature, which covered the format
    as it was, is a note and not a problem."""
    signed_design(world)
    memo_id = returned(world, "ok")
    _later_remark(world)
    refused = world.run("memo", "accept", memo_id, user="member")
    assert refused.exit_code != 0 and "--supersedes 1" in refused.output
    world.ok("return", memo_id, str(table_for(world, memo_id, "ok")),
             "--original", str(original_file(world)), "--report", str(report_file(world)),
             "--supersedes", "1", "--reason", "SYNTHETIC: the format file was changed",
             user="bench")
    world.ok("memo", "accept", memo_id, user="member")
    first, second = ret.returns_of(memo(world, memo_id))
    assert ret.replaced_returns(memo(world, memo_id)) == {1: 2}
    assert ret.recheck(first) and ret.not_as_filed(first) == []   # asked alone it would differ
    assert ret.not_as_filed(second) == [] and ret.acceptance_sign(second).valid
    assert ret.returns_not_in_order(world.loop(), 1) == []
    code, said = check_exit(world)
    assert code == 0, said
    assert "return 1 was replaced by return 2" in said
    assert "the assay format file changed after this memo's result came back" in said
    assert "signature is changed" not in said and f"{memo_id}_r1.md" not in said
    world.ok("analyze", LOOP, user="member")


def test_a_return_that_was_replaced_is_still_one_that_was_filed(world):
    """Its table is not read again, and everything else about it is checked
    as before: the line the filing command wrote, and each file's fingerprint."""
    signed_design(world)
    memo_id = returned(world, "failed")
    world.ok("return", memo_id, str(table_for(world, memo_id, "ok", name="SYNTHETIC_result_2.csv")),
             "--original", str(original_file(world, "SYNTHETIC_reader_export_2.txt")),
             "--report", str(report_file(world)), "--supersedes", "1",
             "--reason", "SYNTHETIC: the first file was the wrong plate", user="bench")
    assert check_exit(world)[0] == 0
    first = ret.returns_of(memo(world, memo_id))[0]
    # the memo's history line for return 1 goes: nobody filed it
    kept = [ln for ln in memo(world, memo_id).history
            if not (isinstance(ln, dict) and ln.get("return") == 1)]
    assert len(kept) == len(memo(world, memo_id).history) - 1
    _front(memo_file(world, memo_id), history=kept)
    again = ret.returns_of(memo(world, memo_id))[0]
    assert first.k == again.k == 1
    assert any("has no line in the memo's history" in s for s in ret.not_as_filed(again))


# ---- a memo changed after it was signed stops what follows -----------------------------------

_WHY_LINE = "SYNTHETIC line for why."


def _change_memo_text(world, memo_id):
    world.edit(memo_file(world, memo_id), _WHY_LINE, _WHY_LINE + " Changed after the result.")


def _put_memo_text_back(world, memo_id):
    world.edit(memo_file(world, memo_id), _WHY_LINE + " Changed after the result.", _WHY_LINE)


def _correction(world, memo_id, replaces, n=2):
    return world.run(
        "return", memo_id, str(table_for(world, memo_id, "ok", name=f"SYNTHETIC_result_{n}.csv")),
        "--original", str(original_file(world, f"SYNTHETIC_reader_export_{n}.txt")),
        "--report", str(report_file(world)), "--supersedes", str(replaces),
        "--reason", "SYNTHETIC: the earlier file was the wrong plate", user="bench")


def test_a_memo_changed_after_its_result_stops_the_correction_the_acceptance_and_the_cycle(world):
    """The memo's own text is changed once its result is back. A correction
    is not a way round the memo's signature: it is refused at the door and
    files nothing. The acceptance, both forms of the analysis and the decision
    stop with the sentence ``loop check`` gives. Putting the text back lets
    the cycle go on."""
    from .loop_fixtures import write_analysis
    signed_design(world)
    memo_id = returned(world, "ok")
    _change_memo_text(world, memo_id)
    before = data_files(world)
    assert lm.rested_on_changed(memo(world, memo_id)) is None
    sentence = "its signature is changed since"
    filed = _correction(world, memo_id, 1)
    assert filed.exit_code != 0 and "nothing was filed" in filed.output
    assert sentence in filed.output and "is not what was signed" in filed.output
    assert data_files(world) == before and len(ret.returns_of(memo(world, memo_id))) == 1
    for words in (("memo", "accept", memo_id), ("analyze", LOOP),
                  ("analyze", LOOP, "--with-reading"),
                  ("decide", LOOP, "--stop", "--reason", "SYNTHETIC: the stopping rule was met")):
        out = world.run(*words, user="member")
        assert out.exit_code != 0, words
        assert sentence in out.output and memo_id in out.output, (words, out.output)
    assert state(world, memo_id).state == lm.RETURNED
    assert not (world.loop_dir / "cycle_01" / "decision.md").exists()
    code, said = check_exit(world)
    assert code != 0 and sentence in said
    # the text put back: the signature holds again and everything goes on
    _put_memo_text_back(world, memo_id)
    assert lm.not_as_signed(memo(world, memo_id)) == ""
    world.ok("memo", "accept", memo_id, user="member")
    world.ok("analyze", LOOP, user="member")
    write_analysis(world)
    world.ok("analyze", LOOP, "--with-reading", user="member")
    write_analysis(world, comparison=True)
    world.ok("decide", LOOP, "--stop", "--reason", "SYNTHETIC: the stopping rule was met",
             user="member")
    assert check_exit(world)[0] == 0


def test_a_memo_changed_after_its_result_was_accepted_stops_the_analysis_and_the_decision(world):
    signed_design(world)
    memo_id = returned(world, "ok")
    world.ok("memo", "accept", memo_id, user="member")
    _change_memo_text(world, memo_id)
    for words in (("analyze", LOOP), ("decide", LOOP, "--stop", "--reason", "SYNTHETIC: met")):
        out = world.run(*words, user="member")
        assert out.exit_code != 0 and "is not the memo that was signed" in out.output, out.output
        assert "its signature is changed since" in out.output
    _put_memo_text_back(world, memo_id)
    world.ok("analyze", LOOP, user="member")


def test_a_changed_memo_is_told_apart_from_a_changed_format(world):
    """The signature is one fingerprint of the memo, the format and the
    design. Which of them changed is read off what the return recorded: only
    a changed format (or design) leaves the correction route open."""
    signed_design(world)
    memo_id = returned(world, "ok")
    _later_remark(world)
    assert not state(world, memo_id).signed.valid
    assert lm.rested_on_changed(memo(world, memo_id)) == ["format"]
    assert lm.not_as_signed(memo(world, memo_id)) == ""
    # the memo changed as well: the correction is refused, and so is the acceptance
    _change_memo_text(world, memo_id)
    assert lm.rested_on_changed(memo(world, memo_id)) is None
    assert _correction(world, memo_id, 1).exit_code != 0
    assert world.run("memo", "accept", memo_id, user="member").exit_code != 0
    # the memo put back: only the format differs, and the correction goes through
    _put_memo_text_back(world, memo_id)
    assert _correction(world, memo_id, 1).exit_code == 0
    world.ok("memo", "accept", memo_id, user="member")
    assert check_exit(world)[0] == 0
    world.ok("analyze", LOOP, user="member")


def test_a_memo_whose_signed_parts_no_return_records_counts_as_changed(world):
    """Where the two cannot be told apart: the fingerprint in the memo's
    signature is not the one any return recorded (typed over by hand, or a
    record from before returns recorded it). That is not excused."""
    signed_design(world)
    memo_id = returned(world, "ok")
    stamped = str(memo(world, memo_id).meta["approved" + "_hash"])
    world.edit(memo_file(world, memo_id), stamped, "0" * len(stamped))
    assert ret.signed_parts_then(memo(world, memo_id)) is None
    assert lm.rested_on_changed(memo(world, memo_id)) is None
    assert "no return of it records what was" in lm.not_as_signed(memo(world, memo_id))
    assert world.run("memo", "accept", memo_id, user="member").exit_code != 0
    assert _correction(world, memo_id, 1).exit_code != 0


def test_a_memo_in_progress_is_not_judged_by_the_rule_for_a_result_that_is_back(world):
    signed_design(world)
    memo_id = memo_to(world, "in progress")
    _change_memo_text(world, memo_id)
    assert lm.not_as_signed(memo(world, memo_id)) == ""      # ``loop return`` has its own refusal
    out = world.run("return", memo_id, str(table_for(world, memo_id, "ok")),
                    "--original", str(original_file(world)), user="bench")
    assert out.exit_code != 0 and "signed again before a result is returned" in out.output
