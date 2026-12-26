"""Assay formats: reading a format, finding the copy in use, and checking a
returned table. The three plate rules are tested against hand-worked numbers."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from murmurent.core import assay_format as af

from .loop_fixtures import HEADER, NEG, POS, plate, shipped, write_table


def _raw(**changes) -> dict:
    base = {
        "assay": "plate_viability", "version": 1, "description": "x",
        "measures": {"viability": {"raw_unit": ["RFU"], "unit": ["fraction_viable"]}},
        "row_key": ["sample_id", "dose_uM", "plate", "bio_rep", "tech_rep"],
        "extra_columns": [{"name": "dose_uM", "type": "number", "required": True}],
        "roles": ["sample", "reference", "positive_control", "negative_control", "blank"],
        "required_controls": {"negative_control": 3, "positive_control": 3},
        "plate_rules": [
            {"rule": "z_prime", "high": "negative_control", "low": "positive_control", "min": 0.5},
            {"rule": "control_cv", "role": "negative_control", "max": 0.15}],
    }
    base.update(changes)
    return {k: v for k, v in base.items() if v is not None}


# ---- the three rules, by hand ----------------------------------------------------------------

def test_z_prime_by_hand():
    # means 100 and 10, sample sds 10 and 2: 1 - 3 * 12 / 90
    assert af.z_prime(list(NEG), list(POS)) == pytest.approx(0.6)


def test_z_prime_does_not_depend_on_which_is_high():
    assert af.z_prime(list(POS), list(NEG)) == pytest.approx(0.6)


@pytest.mark.parametrize("high, low", [([1.0], [2.0, 3.0]), ([1.0, 2.0], [3.0]),
                                       ([], []), ([5.0, 7.0], [5.0, 7.0])])
def test_z_prime_that_cannot_be_worked_out(high, low):
    assert af.z_prime(high, low) is None


def test_z_prime_can_be_negative():
    # means 10 and 8, sample sds sqrt(2) each: 1 - 3 * 2 sqrt(2) / 2
    assert af.z_prime([9.0, 11.0], [7.0, 9.0]) == pytest.approx(1 - 3 * 2 ** 0.5)


def test_control_cv_by_hand():
    assert af.control_cv(list(NEG)) == pytest.approx(0.1)      # sd 10 over mean 100
    assert af.control_cv(list(POS)) == pytest.approx(0.2)      # sd 2 over mean 10


@pytest.mark.parametrize("values", [[], [4.0], [-1.0, 1.0]])
def test_control_cv_that_cannot_be_worked_out(values):
    assert af.control_cv(values) is None


def test_control_mean_by_hand():
    assert af.control_mean([38.0, 40.0, 36.0]) == pytest.approx(38.0)
    assert af.control_mean([]) is None


# ---- the format file -------------------------------------------------------------------------

@pytest.mark.parametrize("name", ["plate_viability", "qpcr", "binding"])
def test_the_shipped_formats_are_sound(name):
    fmt = shipped(name)
    assert fmt.name == name and fmt.version == 1
    assert "starting point" in fmt.description.lower()
    assert set(af.SHARED_COLUMNS) <= set(fmt.header)
    assert fmt.plate_rules and fmt.required_controls


def test_the_plan_example_reads():
    fmt, problems = af.format_from_dict(_raw(), stem="plate_viability")
    assert problems == []
    assert fmt.header == HEADER
    assert fmt.key_columns == ["sample_id", "dose_uM", "plate", "bio_rep", "tech_rep", "measure"]
    assert fmt.controls == ("positive_control", "negative_control", "blank")
    assert fmt.plate_rules[0].on == "raw_value" and fmt.plate_rules[0].measure == "viability"


@pytest.mark.parametrize("change, said", [
    ({"assay": "Plate"}, "lower case"),
    ({"assay": "other"}, "must match"),
    ({"version": 0}, "whole number"),
    ({"version": True}, "whole number"),
    ({"measures": {}}, "at least one"),
    ({"measures": {"viability": {"raw_unit": [], "unit": ["x"]}}}, "raw_unit"),
    ({"measures": {"viability": {"raw_unit": ["RFU"]}}}, "`unit`"),
    ({"row_key": ["sample_id", "nothing"]}, "not a column"),
    ({"extra_columns": [{"name": "value", "type": "number"}]}, "already has"),
    ({"extra_columns": [{"name": "dose_uM", "type": "float"}]}, "`type`"),
    ({"extra_columns": [{"name": "dose_uM", "type": "number", "required": False}]}, "leave empty"),
    ({"roles": ["reference", "blank"]}, "include `sample`"),
    ({"required_controls": {"sample": 3}}, "not a control"),
    ({"required_controls": {"blank": 0}}, "1 or more"),
    ({"plate_rules": [{"rule": "robust_z", "role": "blank", "max": 1}]}, "there are no others"),
    ({"plate_rules": [{"rule": "z_prime", "high": "negative_control", "low": "sample",
                       "min": 0.5}]}, "not a control role"),
    ({"plate_rules": [{"rule": "z_prime", "high": "negative_control",
                       "low": "positive_control"}]}, "needs `min`"),
    ({"plate_rules": [{"rule": "control_cv", "role": "blank", "min": 0.1}]}, "needs `max`"),
    ({"plate_rules": [{"rule": "control_mean", "role": "blank"}]}, "needs `min`, `max` or both"),
    ({"plate_rules": [{"rule": "control_cv", "role": "blank", "max": 0.1, "when": "x"}]},
     "not a setting of this rule"),
    ({"plate_rules": [{"rule": "control_cv", "role": "blank", "max": 0.1, "column": "note"}]},
     "raw_value or value"),
    ({"summary": {"ic50": "fit"}}, "not a setting of an assay format"),
])
def test_a_malformed_format_says_what_is_wrong(change, said):
    _fmt, problems = af.format_from_dict(_raw(**change), stem="plate_viability")
    assert any(said in p for p in problems), problems


def test_a_rule_must_name_its_measure_when_there_are_two():
    two = {"a": {"raw_unit": ["x"], "unit": ["y"]}, "b": {"raw_unit": ["x"], "unit": ["y"]}}
    _fmt, problems = af.format_from_dict(
        _raw(measures=two, plate_rules=[{"rule": "control_cv", "role": "blank", "max": 1}]),
        stem="plate_viability")
    assert any("more than one" in p for p in problems)


@pytest.mark.parametrize("content, said", [
    (b"", "empty"), (b"assay: [", "not valid YAML"), (b"\xff\xfe\x00bad", "not UTF-8"),
    (b"- a\n- b\n", "named settings"),
])
def test_a_file_that_cannot_be_read_never_raises(tmp_path, content, said):
    p = tmp_path / "x.yaml"
    p.write_bytes(content)
    found = af.load_format_file(p)
    assert not found.ok and any(said in q for q in found.problems)
    assert af.load_format_file(tmp_path / "absent.yaml").problems


# ---- which copy is in use --------------------------------------------------------------------

def _env(tmp_path: Path) -> dict[str, str]:
    lab = tmp_path / "lab_records"
    lab.mkdir(exist_ok=True)
    return {"MURMURENT_LAB_MGMT_REPO": str(lab)}


def _put(folder: Path, version: int, name: str = "plate_viability") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / f"{name}.yaml"
    p.write_text(yaml.safe_dump(_raw(assay=name, version=version)), encoding="utf-8")
    return p


def test_the_shipped_copy_is_used_when_there_is_no_other(tmp_path):
    found = af.require_format("plate_viability", tmp_path / "repo", _env(tmp_path))
    assert found.source == af.SOURCE_SHIPPED and len(found.sha256) == 64


def test_the_lab_copy_replaces_the_shipped_one_and_the_project_copy_both(tmp_path):
    env = _env(tmp_path)
    repo = tmp_path / "repo"
    _put(Path(env["MURMURENT_LAB_MGMT_REPO"]) / "assay_formats", 2)
    found = af.require_format("plate_viability", repo, env)
    assert (found.source, found.format.version) == (af.SOURCE_LAB, 2)
    _put(repo / "loops" / "assay_formats", 3)
    found = af.require_format("plate_viability", repo, env)
    assert (found.source, found.format.version) == (af.SOURCE_PROJECT, 3)
    names = [(f.source, f.name) for f in af.find_formats(repo, env, include_replaced=True)
             if f.name == "plate_viability"]
    assert len(names) == 3


def test_a_broken_copy_is_a_refusal_not_a_fall_back(tmp_path):
    env = _env(tmp_path)
    repo = tmp_path / "repo"
    bad = repo / "loops" / "assay_formats" / "plate_viability.yaml"
    bad.parent.mkdir(parents=True)
    bad.write_text("assay: plate_viability\nversion: 1\nmeasures: {}\n", encoding="utf-8")
    with pytest.raises(af.FormatError) as err:
        af.require_format("plate_viability", repo, env)
    assert "does not fall back" in str(err.value) and str(bad) in str(err.value)


def test_a_format_that_is_nowhere_is_a_refusal(tmp_path):
    with pytest.raises(af.FormatError):
        af.require_format("no_such_assay", tmp_path, _env(tmp_path))
    with pytest.raises(af.FormatError):
        af.require_format("../plate_viability", tmp_path, _env(tmp_path))


def test_the_fingerprint_follows_the_file(tmp_path):
    p = _put(tmp_path, 1)
    first = af.load_format_file(p).sha256
    p.write_text(p.read_text(encoding="utf-8").replace("min: 0.5", "min: 0.4"), encoding="utf-8")
    assert af.load_format_file(p).sha256 != first


def test_the_starting_text_of_a_new_format_reads():
    raw = yaml.safe_load(af.new_format_text("my_assay"))
    fmt, problems = af.format_from_dict(raw, stem="my_assay")
    assert fmt is not None and problems == []
    assert fmt.measures[0].name == "replace_me"


# ---- checking a table ------------------------------------------------------------------------

@pytest.fixture()
def fmt():
    return shipped()


def test_a_clean_table_is_ok(tmp_path, fmt):
    table = write_table(tmp_path / "t.csv", plate())
    out = af.check_table(fmt, table, memo="C01-T1", requested=["SYNTHETIC_cmpd_01"])
    assert out.verdict == af.VERDICT_OK and out.exit_code == 0
    assert [p.verdict for p in out.plates] == [af.VERDICT_OK]
    assert out.counts()["returned_of_requested"] == 1 and out.rows == 8


def _one(tmp_path, fmt, rows, **kw):
    return af.check_table(fmt, write_table(tmp_path / "t.csv", rows), memo="C01-T1", **kw)


@pytest.mark.parametrize("change, column, said", [
    ({"role": "treated"}, "role", "not a role"),
    ({"measure": "growth"}, "measure", "not a measure"),
    ({"raw_unit": "counts"}, "raw_unit", "not a raw unit"),
    ({"unit": "percent"}, "unit", "not a unit"),
    ({"qc": "good"}, "qc", "must be one of"),
    ({"censor": "low"}, "censor", "must be one of"),
    ({"censor": ""}, "censor", "write none"),
    ({"raw_value": "12,5"}, "raw_value", "decimal with a point"),
    ({"raw_value": ""}, "raw_value", "raw signal is empty"),
    ({"value": "n/a"}, "value", "not a number"),
    ({"value": "", "unit": ""}, "value", "censor says none"),
    ({"dose_uM": ""}, "dose_uM", "empty"),
    ({"dose_uM": "-1"}, "dose_uM", "below the smallest"),
    ({"bio_rep": "0"}, "bio_rep", "1 or more"),
    ({"tech_rep": "1.5"}, "tech_rep", "not a whole number"),
    ({"performed_on": "01/12/2026"}, "performed_on", "YYYY-MM-DD"),
    ({"performed_on": "2999-01-01"}, "performed_on", "future"),
    ({"memo": "C09-T9"}, "memo", "another memo"),
    ({"sample_id": ""}, "sample_id", "empty"),
    ({"plate": ""}, "plate", "empty"),
    ({"performed_by": ""}, "performed_by", "empty"),
])
def test_what_makes_a_table_not_accepted(tmp_path, fmt, change, column, said):
    rows = plate()
    rows[0].update(change)
    out = _one(tmp_path, fmt, rows)
    assert out.verdict == af.VERDICT_NOT_ACCEPTED and out.exit_code == 1
    assert any(p.column == column and said in p.message and p.line == 2 for p in out.problems), \
        [str(p) for p in out.problems]
    assert out.plates == [] and out.flags == []


def test_two_rows_with_the_same_row_key_are_refused(tmp_path, fmt):
    rows = plate()
    rows.append(dict(rows[0], dose_uM="1.0"))          # 1 and 1.0 are one dose
    out = _one(tmp_path, fmt, rows)
    assert out.verdict == af.VERDICT_NOT_ACCEPTED
    assert any("same row key as line 2" in p.message for p in out.problems)


def test_a_missing_column_is_refused_and_named(tmp_path, fmt):
    for gone in ("raw_value", "censor", "dose_uM", "note"):
        table = write_table(tmp_path / "t.csv", plate(), [h for h in HEADER if h != gone])
        out = af.check_table(fmt, table)
        assert out.verdict == af.VERDICT_NOT_ACCEPTED
        assert [p.column for p in out.problems] == [gone]


def test_a_message_never_carries_the_row_text(tmp_path, fmt):
    rows = plate()
    rows[0].update(role="patient_x", note="seen 2026-01-02")
    out = _one(tmp_path, fmt, rows)
    p = out.problems[0]
    assert "patient_x" not in p.message and p.detail == "patient_x"
    assert "patient_x" not in p.text(show_values=False) and "patient_x" in p.text()
    assert "patient_x" not in str(out.to_dict(show_values=False))


def test_an_unmeasured_row_needs_no_numbers(tmp_path, fmt):
    rows = plate()
    rows[0].update(raw_value="", value="", unit="", censor="not_measured", qc="fail",
                   note="well was empty")
    out = _one(tmp_path, fmt, rows)
    assert out.verdict == af.VERDICT_FLAGS
    assert [f.kind for f in out.flags] == ["row_fail"]


def test_a_censored_row_may_leave_the_value_empty_but_not_the_raw_signal(tmp_path, fmt):
    rows = plate()
    rows[0].update(value="", unit="", censor="above_range")
    assert _one(tmp_path, fmt, rows).verdict == af.VERDICT_OK
    rows[0].update(raw_value="")
    assert _one(tmp_path, fmt, rows).verdict == af.VERDICT_NOT_ACCEPTED


@pytest.mark.parametrize("content, said", [
    (b"", "empty"), (b"PK\x03\x04\x00\x00binary", "not a text file"),
    (b"\xff\xfe\xfd", "not UTF-8"), (b"memo;sample_id;role\n", "not separated by commas"),
])
def test_a_file_that_is_not_a_table_is_not_accepted_and_never_raises(tmp_path, fmt, content, said):
    p = tmp_path / "t.csv"
    p.write_bytes(content)
    out = af.check_table(fmt, p)
    assert out.verdict == af.VERDICT_NOT_ACCEPTED and said in out.problems[0].message
    assert af.check_table(fmt, tmp_path / "absent.csv").verdict == af.VERDICT_NOT_ACCEPTED


def test_a_header_with_no_rows_is_not_accepted(tmp_path, fmt):
    out = af.check_table(fmt, write_table(tmp_path / "t.csv", []))
    assert out.verdict == af.VERDICT_NOT_ACCEPTED and "no rows" in out.problems[0].message


def test_spreadsheet_leftovers_are_tolerated(tmp_path, fmt):
    table = write_table(tmp_path / "t.csv", plate())
    text = table.read_text(encoding="utf-8").replace("\r\n", "\n")
    lines = [line + ",," for line in text.splitlines()]
    table.write_bytes(("\ufeff" + "\r\n".join(lines) + "\r\n\r\n,,,\r\n").encode("utf-8"))
    assert af.check_table(fmt, table).verdict == af.VERDICT_OK


def test_an_unknown_column_is_kept_and_named(tmp_path, fmt):
    rows = [dict(r, operator_mood="fine") for r in plate()]
    out = af.check_table(fmt, write_table(tmp_path / "t.csv", rows, HEADER + ["operator_mood"]))
    assert out.verdict == af.VERDICT_OK and out.unknown_columns == ["operator_mood"]


# ---- a verdict per plate ---------------------------------------------------------------------

def test_too_few_controls_fails_the_plate(tmp_path, fmt):
    out = _one(tmp_path, fmt, plate(neg=NEG[:2]))
    assert out.verdict == af.VERDICT_FAILED_RUN and out.exit_code == 3
    assert any("2 usable negative_control rows" in r for r in out.plates[0].reasons)


def test_a_control_row_marked_fail_fails_the_plate(tmp_path, fmt):
    rows = plate(neg=NEG + (101.0,))
    bad = next(r for r in rows if r["role"] == "negative_control")
    bad.update(qc="fail", note="pipetting error")
    out = _one(tmp_path, fmt, rows)
    assert out.verdict == af.VERDICT_FAILED_RUN
    assert any("negative_control row is marked fail" in r for r in out.plates[0].reasons)


def test_a_plate_rule_not_met_fails_the_plate_and_says_the_number(tmp_path, fmt):
    # negative control 100, 160, 40: mean 100, sd 60. Z prime = 1 - 3 * 62 / 90 = -1.067
    out = _one(tmp_path, fmt, plate(neg=(100.0, 160.0, 40.0)))
    assert out.verdict == af.VERDICT_FAILED_RUN
    reasons = " ".join(out.plates[0].reasons)
    assert "z_prime" in reasons and "-1.067" in reasons
    assert "control_cv" in reasons and "0.6" in reasons


def test_a_rule_that_cannot_be_worked_out_fails_the_plate(tmp_path, fmt):
    out = _one(tmp_path, fmt, plate(pos=(10.0,)))
    assert out.verdict == af.VERDICT_FAILED_RUN
    assert any("at least 3 usable positive_control wells and this plate has 1" in r
               for r in out.plates[0].reasons)
    # control_cv of one reading cannot be worked out either
    out = _one(tmp_path, fmt, plate(neg=(100.0,)))
    assert any("could not be worked out" in r for r in out.plates[0].reasons)


# ---- the direction of the two controls, the fewest wells, and a spread of zero ---------------

def test_controls_the_wrong_way_round_fail_the_rule_whatever_the_score(tmp_path, fmt):
    # vehicle 10, 10.5, 9.5 (mean 10, sd 0.5); kill 100, 110, 90 (mean 100, sd 10).
    # The size of the gap alone gives 1 - 3 * 10.5 / 90 = 0.65, above the limit of 0.5.
    wrong = ((10.0, 10.5, 9.5), NEG)
    assert af.z_prime(list(wrong[0]), list(wrong[1])) == pytest.approx(0.65)
    out = _one(tmp_path, fmt, plate(neg=wrong[0], pos=wrong[1]))
    assert out.verdict == af.VERDICT_FAILED_RUN
    reasons = " ".join(out.plates[0].reasons)
    assert "the controls read the wrong way round" in reasons
    assert "the mean of negative_control (10) is not above the mean of positive_control (100)" \
        in reasons


def test_controls_with_equal_means_fail_the_same_way(tmp_path, fmt):
    out = _one(tmp_path, fmt, plate(neg=(10.0, 12.0, 8.0), pos=(10.0, 12.0, 8.0)))
    assert out.verdict == af.VERDICT_FAILED_RUN
    assert any("wrong way round" in r for r in out.plates[0].reasons)


def test_high_and_low_describe_the_signal_not_the_biology(tmp_path):
    # An assay whose kill control gives the larger number names it as `high`.
    swapped, problems = af.format_from_dict(_raw(plate_rules=[
        {"rule": "z_prime", "high": "positive_control", "low": "negative_control", "min": 0.5}]),
        stem="plate_viability")
    assert problems == []
    kill_reads_high = plate(neg=POS, pos=NEG)                  # vehicle 10, kill 100
    assert _one(tmp_path, swapped, kill_reads_high).verdict == af.VERDICT_OK
    assert _one(tmp_path, swapped, plate()).verdict == af.VERDICT_FAILED_RUN


def test_z_prime_is_not_worked_out_from_two_wells(tmp_path, fmt):
    # 100 and 90 against 10 and 12 would score 1 - 3 * (7.0711 + 1.4142) / 84 = 0.697.
    assert af.z_prime([100.0, 90.0], [10.0, 12.0]) == pytest.approx(0.69696, abs=1e-4)
    loose, problems = af.format_from_dict(_raw(), stem="plate_viability")
    assert problems == []
    out = _one(tmp_path, loose, plate(neg=(100.0, 90.0), pos=(10.0, 12.0)))
    assert out.verdict == af.VERDICT_FAILED_RUN
    assert any("at least 3 usable negative_control wells and this plate has 2" in r
               for r in out.plates[0].reasons)


@pytest.mark.parametrize("controls", [None, {"negative_control": 3},
                                      {"negative_control": 2, "positive_control": 3},
                                      {"negative_control": 3, "positive_control": 1}])
def test_a_format_must_ask_for_three_of_each_control_z_prime_reads(controls):
    _found, problems = af.format_from_dict(_raw(required_controls=controls),
                                           stem="plate_viability")
    assert any("Z prime needs at least 3 wells of each control" in p for p in problems), problems


def test_z_prime_of_a_control_against_itself_is_refused():
    _found, problems = af.format_from_dict(_raw(plate_rules=[
        {"rule": "z_prime", "high": "negative_control", "low": "negative_control", "min": 0.5}]),
        stem="plate_viability")
    assert any("two different control roles" in p for p in problems)


@pytest.mark.parametrize("neg, pos", [((100.0, 100.0, 100.0), POS), (NEG, (10.0, 10.0, 10.0))])
def test_identical_control_wells_are_flagged_not_passed_as_perfect(tmp_path, fmt, neg, pos):
    # vehicle 100, 100, 100 (sd 0) against kill 10, 12, 8 (sd 2): 1 - 3 * 2 / 90 = 0.9333.
    out = _one(tmp_path, fmt, plate(neg=neg, pos=pos), requested=["SYNTHETIC_cmpd_01"])
    assert out.verdict == af.VERDICT_FLAGS
    assert [f.kind for f in out.flags] == ["controls_identical"]
    assert "the control wells are identical" in out.flags[0].message
    assert out.plates[0].verdict == af.VERDICT_FLAGS and not out.plates[0].reasons


def test_a_censored_control_counted_at_its_bound_can_be_the_identical_one(tmp_path, fmt):
    rows = plate(neg=(100.0, 100.0, 100.0))
    for r in rows:
        if r["role"] == "negative_control":
            r["censor"] = "above_range"                        # the reader was saturated
    out = _one(tmp_path, fmt, rows)
    assert [f.kind for f in out.flags] == ["controls_identical"]


# ---- what is printed, and files that are not read as formats ----------------------------------

def test_printable_replaces_what_a_terminal_would_obey():
    assert af.printable("a\x1b[2Jb\x07c\td\ne") == "a?[2Jb?c d e"
    assert af.printable("x\u202ey") == "x?y"                      # the mark that reverses text
    assert af.printable("one\ntwo\x1b[0m", lines=True) == "one\ntwo?[0m"
    assert af.printable("SYNTHETIC caf\u00e9 \u00b5M") == "SYNTHETIC caf\u00e9 \u00b5M"


@pytest.mark.parametrize("encoding, said", [("utf-16", "zero bytes"), ("utf-16-le", "zero bytes"),
                                            ("latin-1", "is not UTF-8 text")])
def test_a_table_that_is_not_utf8_text_is_named_as_such(tmp_path, encoding, said):
    path = tmp_path / "t.csv"
    path.write_bytes("sample_id,note\nSYNTHETIC_a,caf\u00e9\n".encode(encoding))
    assert said in af.not_text(path)
    path.write_bytes("sample_id,note\nSYNTHETIC_a,caf\u00e9\n".encode("utf-8-sig"))
    assert af.not_text(path) == ""


@pytest.mark.parametrize("how", ["yml", "capitals", "broken_link", "folder"])
def test_a_project_copy_that_would_be_passed_over_in_silence_is_refused(tmp_path, monkeypatch, how):
    monkeypatch.setenv("MURMURENT_LAB_MGMT_REPO", str(tmp_path / "no_lab"))
    folder = tmp_path / "repo" / af.PROJECT_FORMAT_DIR
    folder.mkdir(parents=True)
    text = yaml.safe_dump(_raw())
    if how == "yml":
        (folder / "plate_viability.yml").write_text(text)
    elif how == "capitals":
        (folder / "Plate_Viability.yaml").write_text(text)
    elif how == "broken_link":
        (folder / "plate_viability.yaml").symlink_to(folder / "gone.yaml")
    else:
        (folder / "plate_viability.yaml").mkdir()
    stray = af.stray_format_files(tmp_path / "repo")
    assert [means for _p, means, _why in stray] == ["plate_viability"]
    with pytest.raises(af.FormatError, match="is not read as one"):
        af.require_format("plate_viability", tmp_path / "repo")
    # another format is not held up by it
    assert af.require_format("qpcr", tmp_path / "repo").source == af.SOURCE_SHIPPED


def test_one_bad_plate_does_not_fail_the_good_ones(tmp_path, fmt):
    rows = plate(plate_id="P1") + plate(plate_id="P2", neg=(100.0, 160.0, 40.0)) \
        + plate(plate_id="P3")
    out = _one(tmp_path, fmt, rows)
    assert [p.verdict for p in out.plates] == [af.VERDICT_OK, af.VERDICT_FAILED_RUN, af.VERDICT_OK]
    assert out.verdict == af.VERDICT_FLAGS and out.exit_code == 0
    assert [f.kind for f in out.flags] == ["plate_failed"]
    assert out.counts()["plates_failed"] == 1


def test_every_plate_failed_is_a_failed_run(tmp_path, fmt):
    rows = plate(plate_id="P1", neg=NEG[:1]) + plate(plate_id="P2", pos=POS[:1])
    assert _one(tmp_path, fmt, rows).verdict == af.VERDICT_FAILED_RUN


def test_a_censored_control_counts_at_its_bound(tmp_path):
    # qPCR: wells with no template that never amplify are written at the
    # number of cycles run, censor above_range. Mean 40 meets "at least 35".
    fmt = shipped("qpcr")
    header = fmt.header

    def well(i, role, ct, censor="none", sid="SYNTHETIC_s1"):
        return {"memo": "C01-T1", "sample_id": sid, "role": role, "target": "SYNTHETIC_gene",
                "target_role": "gene_of_interest", "measure": "ct", "raw_value": str(ct),
                "raw_unit": "ct", "value": str(ct), "unit": "ct", "censor": censor,
                "plate": "P1", "bio_rep": "1", "tech_rep": str(i), "qc": "pass",
                "performed_by": "@bench", "performed_on": "2026-12-01"}

    rows = [well(1, "sample", 22.5), well(1, "negative_control", 40, "above_range", "SYNTHETIC_ntc"),
            well(2, "negative_control", 40, "above_range", "SYNTHETIC_ntc")]
    out = af.check_table(fmt, write_table(tmp_path / "q.csv", rows, header))
    assert out.verdict == af.VERDICT_OK, [str(p) for p in out.problems] + out.plates[0].reasons
    rows[1].update(raw_value="28", value="28", censor="none")       # one well amplified: mean 34
    out = af.check_table(fmt, write_table(tmp_path / "q.csv", rows, header))
    assert out.verdict == af.VERDICT_FAILED_RUN and "this plate has 34" in out.plates[0].reasons[0]


# ---- flags -----------------------------------------------------------------------------------

def test_a_flagged_row_is_listed_and_kept(tmp_path, fmt):
    rows = plate()
    rows[1].update(qc="flag", note="bubble in well")
    out = _one(tmp_path, fmt, rows)
    assert out.verdict == af.VERDICT_FLAGS and out.rows == 8
    assert [(f.kind, f.line, f.detail) for f in out.flags] == [("row_flag", 3, "bubble in well")]
    assert out.plates[0].verdict == af.VERDICT_FLAGS


def test_a_flag_with_no_note_is_listed_not_refused(tmp_path, fmt):
    rows = plate()
    rows[1].update(qc="fail")
    out = _one(tmp_path, fmt, rows)
    assert out.verdict == af.VERDICT_FLAGS
    assert [f.kind for f in out.flags] == ["row_fail", "no_note"]


def test_requested_and_returned_are_compared(tmp_path, fmt):
    rows = plate(samples=("SYNTHETIC_cmpd_01", "SYNTHETIC_cmpd_03"))
    out = _one(tmp_path, fmt, rows, requested=["SYNTHETIC_cmpd_01", "SYNTHETIC_cmpd_02"])
    assert out.verdict == af.VERDICT_FLAGS
    assert {(f.kind, f.detail) for f in out.flags} == {
        ("not_returned", "SYNTHETIC_cmpd_02"), ("not_requested", "SYNTHETIC_cmpd_03")}
    assert (out.requested, out.returned_of_requested, out.samples_returned) == (2, 1, 2)


def test_controls_are_never_counted_as_requested_samples(tmp_path, fmt):
    out = _one(tmp_path, fmt, plate(), requested=["SYNTHETIC_cmpd_01"])
    assert out.flags == []


def test_a_sample_list_is_read_by_its_sample_id_column(tmp_path):
    p = tmp_path / "s.csv"
    p.write_text("sample_id,what\nSYNTHETIC_a,x\nSYNTHETIC_b,y\nSYNTHETIC_a,z\n", encoding="utf-8")
    assert af.read_sample_ids(p) == (["SYNTHETIC_a", "SYNTHETIC_b"], "")
    p.write_text("id\nSYNTHETIC_a\n", encoding="utf-8")
    assert "no `sample_id` column" in af.read_sample_ids(p)[1]


def test_a_doubled_column_the_format_does_not_know_is_not_named_where_values_are_withheld(tmp_path):
    """A column's name is text from the table. The name of one the format
    knows may be printed; any other is kept apart, like a cell."""
    fmt = shipped()
    rows = plate()
    header = HEADER + ["SYNTHETIC_secret_column", "SYNTHETIC_secret_column"]
    path = tmp_path / "SYNTHETIC_doubled.csv"
    with path.open("w", encoding="utf-8", newline="") as handle:
        handle.write(",".join(header) + "\n")
        for r in rows:
            handle.write(",".join(str(r.get(h, "")) for h in header) + "\n")
    result = af.check_table(fmt, path, memo="C01-T1")
    assert result.verdict == af.VERDICT_NOT_ACCEPTED
    said = [p.text(show_values=False) for p in result.problems]
    assert any("appears twice" in s for s in said)
    assert not any("SYNTHETIC_secret_column" in s for s in said)
    assert any("SYNTHETIC_secret_column" in p.text() for p in result.problems)
    assert "SYNTHETIC_secret_column" not in str(result.to_dict(show_values=False))
    # A column of the format, doubled, is named: the name is the format's own.
    header = HEADER + ["qc"]
    with path.open("w", encoding="utf-8", newline="") as handle:
        handle.write(",".join(header) + "\n")
    result = af.check_table(fmt, path, memo="C01-T1")
    assert any(p.column == "qc" and "appears twice" in p.message for p in result.problems)
