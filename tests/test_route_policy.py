"""Phase 3 of docs/harnesses_plan.md: the routing table. The lab's file
read with the harnesses' facts, a wrong row reported and dropped, the
project's sensitivity refusing a route by its place, the command line built
and not run, and `murmurent route`."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner

from murmurent.commands.route_cmd import route_command
from murmurent.core import harness_policy as _hp
from murmurent.core import route_policy as _rp

TEMPLATE = Path(__file__).resolve().parents[1] / "templates" / "models.yaml"


@pytest.fixture
def lab(monkeypatch, tmp_path):
    """No lab records; the template as the routes file; a fake project record."""
    monkeypatch.setattr(_hp, "lab_harnesses_path", lambda env=None: None)
    monkeypatch.setattr(_rp, "lab_models_path", lambda env=None: None)
    monkeypatch.setattr(_rp, "lab_model_here", lambda: False)   # not this machine's own install
    monkeypatch.delenv(_hp.HARNESSES_ENV, raising=False)
    monkeypatch.setenv(_rp.MODELS_ENV, str(TEMPLATE))
    tiers = {"open_proj": "standard", "patients": "protected", "pending": "restricted"}
    monkeypatch.setattr(_rp, "project_sensitivity",
                        lambda project: (tiers.get(project or "", "standard"),
                                         f"project {project}: {tiers.get(project or '', 'standard')}"))
    return tmp_path


def test_template_loads_with_no_problems(lab):
    policy = _rp.load_routes()
    assert policy.problems == []
    assert set(policy.kinds()) == {"software_build", "literature_scan", "everyday_work"}
    assert policy.routes["everyday_work"].data == ("standard", "restricted")
    r = policy.routes["literature_scan"]
    assert (r.harness, r.model, r.place, r.data, r.agent) == (
        "antigravity", "gemini-4-argon", "google_personal", ("standard",), "bookworm")


def test_clinical_is_read_as_protected(lab, monkeypatch, tmp_path):
    path = tmp_path / "models.yaml"
    path.write_text(yaml.safe_dump({"routes": {"b": {"harness": "antigravity", "model": "gemini-4-argon",
                                                     "data": ["standard", "clinical"]}}}), encoding="utf-8")
    monkeypatch.setenv(_rp.MODELS_ENV, str(path))
    assert _rp.load_routes().routes["b"].data == ("standard", "protected")


def test_each_route_names_its_own_place(lab, monkeypatch, tmp_path):
    """One harness, two places: Qwen on the lab server, Inkling on this computer."""
    path = tmp_path / "models.yaml"
    path.write_text(yaml.safe_dump({"routes": {
        "server": {"harness": "opencode", "model": "qwen3.8-27b-fp8", "place": "lab_server"},
        "laptop": {"harness": "opencode", "model": "inkling-2-mini", "place": "this_computer"},
        "default": {"harness": "opencode", "model": "inkling-2-mini"},
        "local_cc": {"harness": "claude_code", "model": "inkling-2-mini", "place": "this_computer"},
        "cc_server": {"harness": "claude_code", "model": "qwen", "place": "lab_server"},
    }}), encoding="utf-8")
    monkeypatch.setenv(_rp.MODELS_ENV, str(path))
    policy = _rp.load_routes()
    assert policy.routes["server"].place == "lab_server"
    assert policy.routes["laptop"].place == "this_computer"
    assert policy.routes["default"].place == "this_computer"     # the harness's default
    assert policy.routes["local_cc"].place == "this_computer"
    assert "cc_server" not in policy.routes                       # Claude Code cannot reach Faraday yet
    assert any("'lab_server' is not one claude_code can reach" in p for p in policy.problems)


def test_a_lab_narrowing_drops_routes_beyond_it(lab, monkeypatch, tmp_path):
    hp = tmp_path / "harnesses.yaml"
    hp.write_text("harnesses:\n  opencode:\n    places: [this_computer]\n", encoding="utf-8")
    mp = tmp_path / "models.yaml"
    mp.write_text(yaml.safe_dump({"routes": {
        "server": {"harness": "opencode", "model": "qwen", "place": "lab_server"},
        "laptop": {"harness": "opencode", "model": "inkling-2-mini", "place": "this_computer"},
    }}), encoding="utf-8")
    monkeypatch.setenv(_hp.HARNESSES_ENV, str(hp))
    monkeypatch.setenv(_rp.MODELS_ENV, str(mp))
    policy = _rp.load_routes()
    assert set(policy.kinds()) == {"laptop"}


def test_wrong_rows_are_reported_and_the_rest_stand(lab, monkeypatch, tmp_path):
    path = tmp_path / "models.yaml"
    path.write_text(yaml.safe_dump({"routes": {
        "a": {"harness": "faraday", "model": "qwen"},
        "b": {"harness": "antigravity", "model": "gemini-4-argon", "place": "lab_server", "data": ["standard", "clinical", "secret"]},
        "c": {"harness": "claude_code"},
        "d": "nope",
        "e": {"harness": "claude_code", "model": "claude-opus-5-5"},
        "f": {"harness": "claude_code", "model": "claude-opus-5-5", "data": ["standard", "secret"]},
    }}), encoding="utf-8")
    monkeypatch.setenv(_rp.MODELS_ENV, str(path))
    policy = _rp.load_routes()
    text = "\n".join(policy.problems)
    assert "'faraday' is not one murmurent knows" in text
    assert "place 'lab_server' is not one antigravity can reach" in text
    assert "data tier 'secret'" in text
    assert "c: no model named" in text and "route 'd' must be a mapping" in text
    assert set(policy.kinds()) == {"e", "f"}                      # b's place: dropped, not corrected
    assert policy.routes["f"].data == ("standard",)
    assert policy.routes["e"].data == _hp.TIERS                   # no data: every tier


def test_a_harness_the_lab_disabled_drops_its_rows(lab, monkeypatch, tmp_path):
    path = tmp_path / "harnesses.yaml"
    path.write_text("enabled: [claude_code]\n", encoding="utf-8")
    monkeypatch.setenv(_hp.HARNESSES_ENV, str(path))
    policy = _rp.load_routes()
    assert "literature_scan" not in policy.routes
    assert any("not allowed by the lab" in p for p in policy.problems)


def test_sensitivity_refuses_by_place(lab):
    assert _rp.route_for("literature_scan", project="open_proj").ok
    ans = _rp.route_for("literature_scan", project="patients")
    assert not ans.ok and "google_personal" in ans.refused and "standard data only" in ans.refused
    assert "project patients: protected" in ans.refused
    assert not _rp.route_for("literature_scan", project="pending").ok
    assert _rp.route_for("software_build", project="patients").ok
    missing = _rp.route_for("docking")
    assert missing.route is None and "no route: 'docking'" in missing.missing and "software_build" in missing.missing


def test_headless_command_is_built_not_run(lab):
    route = _rp.load_routes().routes["literature_scan"]
    assert _rp.headless_command(route, "find papers") == ["agy", "-p", "find papers", "--model", "gemini-4-argon"]
    route = _rp.load_routes().routes["software_build"]
    assert _rp.headless_command(route, "build it")[:2] == ["claude", "-p"]


def test_route_command(lab):
    runner = CliRunner()
    res = runner.invoke(route_command, [])
    assert res.exit_code == 0 and "literature_scan" in res.output and "software_build" in res.output
    res = runner.invoke(route_command, ["literature_scan", "--project", "open_proj", "--command", "find papers"])
    assert res.exit_code == 0, res.output
    assert "literature_scan: antigravity (gemini-4-argon) at google_personal, agent bookworm" in res.output
    assert "command (not run): agy -p 'find papers' --model gemini-4-argon" in res.output
    res = runner.invoke(route_command, ["literature_scan", "--project", "patients"])
    assert res.exit_code == 0 and res.output.startswith("refused:")
    res = runner.invoke(route_command, ["docking", "--json"])
    assert res.exit_code == 0
    data = json.loads(res.output)
    assert data["route"] is None and data["ok"] is False and "no route" in data["missing"]
    res = runner.invoke(route_command, ["literature_scan", "--project", "patients", "--json"])
    data = json.loads(res.output)
    assert data["ok"] is False and data["route"]["harness"] == "antigravity" and data["refused"]


def test_route_with_no_file_says_so(lab, monkeypatch):
    monkeypatch.delenv(_rp.MODELS_ENV)
    res = CliRunner().invoke(route_command, [])
    assert res.exit_code == 0 and "no routes declared" in res.output
    res = CliRunner().invoke(route_command, ["software_build"])
    assert "no route" in res.output and "none declared" in res.output


# --- A short model name on a route that carries guarded data ---------------
#
# Lookout report #460, item 1. Claude Code decides what ``opus`` means, and on
# 24 December 2026 (2.1.354) it moved to Opus 5.6, which keeps conversations
# for 30 days unless the organization has zero data retention for it.


def _routes(monkeypatch, tmp_path, rows):
    path = tmp_path / "models.yaml"
    path.write_text(yaml.safe_dump({"routes": rows}), encoding="utf-8")
    monkeypatch.setenv(_rp.MODELS_ENV, str(path))
    return _rp.load_routes()


@pytest.mark.parametrize("name", ["opus", "sonnet", "haiku", "fable", "opusplan", "best", "default",
                                  "Opus", " opus ", "opus[1m]", "sonnet [1m]"])
def test_a_short_claude_name_is_reported_where_guarded_data_goes(lab, monkeypatch, tmp_path, name):
    policy = _routes(monkeypatch, tmp_path, {
        "audit": {"harness": "claude_code", "model": name, "data": ["standard", "restricted"]}})
    assert list(policy.kinds()) == ["audit"]                       # kept, not dropped
    assert policy.routes["audit"].model == name                    # and not rewritten
    (problem,) = policy.problems
    assert "is a short name" in problem and "restricted data" in problem and "row kept" in problem
    assert "such as claude-" in problem


@pytest.mark.parametrize("name, full, says, not_says", [
    ("opus", "claude-opus-5-5", "'opus' means Opus 5.6, which keeps conversations for 30 days", "Sonnet 5.6;"),
    ("opus[1m]", "claude-opus-5-5", "'opus' means Opus 5.6", "Sonnet 5.6;"),
    ("sonnet", "claude-sonnet-5-5", "'sonnet' means Sonnet 5.6", "30 days"),
    ("haiku", "claude-haiku-5-5", "a release of Claude Code can change it", "30 days"),
    ("fable", "claude-fable-5-2", "a release of Claude Code can change it", "30 days"),
    ("best", "claude-opus-5-5", "a release of Claude Code can change it", "30 days"),
])
def test_the_report_speaks_of_the_model_the_row_names(lab, monkeypatch, tmp_path, name, full, says, not_says):
    """A lab that copies the example must not move a haiku route to Opus, and
    only Opus 5.6 is known to keep conversations for 30 days."""
    policy = _routes(monkeypatch, tmp_path, {
        "audit": {"harness": "claude_code", "model": name, "data": ["restricted"]}})
    (problem,) = policy.problems
    assert f"such as {full};" in problem and says in problem and not_says not in problem
    assert full in _hp.profiles()["claude_code"].facts.models             # the example is a model the profile knows


@pytest.mark.parametrize("data, text", [
    (["restricted", "restricted"], "carries restricted data"),
    (["clinical", "protected"], "carries protected data"),
    (["protected", "restricted", "protected"], "carries protected and restricted data"),
])
def test_a_tier_written_twice_is_named_once(lab, monkeypatch, tmp_path, data, text):
    policy = _routes(monkeypatch, tmp_path, {"audit": {"harness": "claude_code", "model": "opus", "data": data}})
    (problem,) = policy.problems
    assert text in problem


def test_the_report_names_each_guarded_tier_the_route_carries(lab, monkeypatch, tmp_path):
    policy = _routes(monkeypatch, tmp_path, {"audit": {"harness": "claude_code", "model": "opus"}})
    (problem,) = policy.problems                                   # no data line: every tier
    assert "restricted and protected data" in problem


@pytest.mark.parametrize("row", [
    {"harness": "claude_code", "model": "claude-opus-5-5"},                              # a full name
    {"harness": "claude_code", "model": "claude-opus-5-6", "data": ["protected"]},       # the lab's choice
    {"harness": "claude_code", "model": "opus", "data": ["standard"]},                   # nothing guarded
    {"harness": "claude_code", "model": "opus", "place": "this_computer"},               # never leaves
    {"harness": "antigravity", "model": "opus", "data": ["standard", "restricted"]},     # not Claude Code
    {"harness": "claude_code", "model": "opus-local-build", "data": ["protected"]},      # not a short name
    {"harness": "claude_code", "model": "us.anthropic.claude-opus-5-5-v1:0"},            # a provider's name
])
def test_other_routes_are_not_reported(lab, monkeypatch, tmp_path, row):
    policy = _routes(monkeypatch, tmp_path, {"r": row})
    assert policy.problems == [] and list(policy.kinds()) == ["r"]


def test_a_short_name_still_routes_and_the_command_shows_the_report(lab, monkeypatch, tmp_path):
    _routes(monkeypatch, tmp_path, {
        "audit": {"harness": "claude_code", "model": "opus", "data": ["standard", "restricted"]}})
    res = CliRunner().invoke(route_command, ["audit", "--project", "pending", "--json"])
    assert res.exit_code == 0, res.output
    data = json.loads(res.output[res.output.index("{"):])
    assert data["ok"] is True and data["route"]["model"] == "opus"
    assert any("is a short name" in p for p in data["problems"])


def test_claude_code_lists_the_models_of_december_2026():
    models = _hp.profiles()["claude_code"].facts.models
    assert {"claude-opus-5-6", "claude-sonnet-5-6"} <= set(models)
    assert {"claude-opus-5-5", "claude-sonnet-5-5"} <= set(models)  # still there for a lab to name
    assert all(m.startswith("claude-") for m in models)             # full names, never a short one


def test_the_template_names_its_claude_model_in_full():
    rows = yaml.safe_load(TEMPLATE.read_text(encoding="utf-8"))["routes"]
    for kind, row in rows.items():
        assert not _rp.is_short_claude_name(row["harness"], row["model"]), kind


def test_the_doctor_shows_what_murmurent_route_would(lab, monkeypatch, tmp_path):
    """A lab that never runs ``murmurent route`` still sees the report."""
    from murmurent.commands import doctor_cmd

    assert doctor_cmd.check_routes() == []                          # the template: nothing to say
    _routes(monkeypatch, tmp_path, {
        "audit": {"harness": "claude_code", "model": "opus", "data": ["standard", "protected"]},
        "gone": {"harness": "claude_code"}})
    checks = doctor_cmd.check_routes()
    assert [c.status for c in checks] == [doctor_cmd.WARN, doctor_cmd.WARN]
    assert all(c.name == "routes" and "policy/models.yaml" in c.fix for c in checks)
    text = " | ".join(c.detail for c in checks)
    assert "is a short name" in text and "no model named" in text


def test_the_doctor_says_nothing_when_the_lab_has_no_table(lab, monkeypatch):
    from murmurent.commands import doctor_cmd

    monkeypatch.delenv(_rp.MODELS_ENV)
    assert doctor_cmd.check_routes() == []


def test_the_doctor_does_not_repeat_a_harness_problem(lab, monkeypatch, tmp_path):
    from murmurent.commands import doctor_cmd

    path = tmp_path / "harnesses.yaml"
    path.write_text(yaml.safe_dump({"harnesses": {"claude_code": {"models": "not a list"}}}), encoding="utf-8")
    monkeypatch.setenv(_hp.HARNESSES_ENV, str(path))
    assert _hp.load_harnesses().problems                            # the harnesses lines show it
    assert doctor_cmd.check_routes() == []


def test_a_table_that_cannot_be_read_is_a_warning_not_a_crash(lab, monkeypatch):
    from murmurent.commands import doctor_cmd

    def boom(**kwargs):
        raise RuntimeError("broken")

    monkeypatch.setattr(_rp, "load_routes", boom)
    (check,) = doctor_cmd.check_routes()
    assert check.status == doctor_cmd.WARN and "could not be read" in check.detail
