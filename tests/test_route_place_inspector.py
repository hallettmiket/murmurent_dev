"""Edge cases for a place per route, written by the inspector on commit 8f6c965 and kept as tests: lab overrides of place and places in any order, bad values, routes dropped by an unreachable or narrowed place, and harness map placing each route at its own place."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner

from murmurent.core import harness_policy as _hp
from murmurent.core import route_policy as _rp
from murmurent.core import harness_map as _hm


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setattr(_hp, "lab_harnesses_path", lambda env=None: None)
    monkeypatch.setattr(_rp, "lab_models_path", lambda env=None: None)
    monkeypatch.delenv(_hp.MACHINE_ENV, raising=False)
    monkeypatch.setattr(_hp, "_machine_file", lambda: tmp_path / ".murmurent" / "machine.yaml")
    return tmp_path


def lab_harnesses(monkeypatch, tmp_path, text):
    p = tmp_path / "harnesses.yaml"
    p.write_text(text, encoding="utf-8")
    monkeypatch.setenv(_hp.HARNESSES_ENV, str(p))
    return _hp.load_harnesses()


def routes(monkeypatch, tmp_path, rows):
    p = tmp_path / "models.yaml"
    p.write_text(yaml.safe_dump({"routes": rows}), encoding="utf-8")
    monkeypatch.setenv(_rp.MODELS_ENV, str(p))
    return _rp.load_routes()


def test_profiles_claim_1(env):
    h = _hp.load_harnesses().harnesses
    assert h["opencode"].reachable == ("this_computer", "lab_server")
    assert h["claude_code"].reachable == ("anthropic_cloud", "this_computer")
    assert h["antigravity"].reachable == ("google_personal", "google_cloud")
    for f in h.values():
        assert f.place in f.reachable


@pytest.mark.parametrize("text", [
    "harnesses:\n  claude_code:\n    place: this_computer\n    places: [this_computer, anthropic_cloud]\n",
    "harnesses:\n  claude_code:\n    places: [this_computer, anthropic_cloud]\n    place: this_computer\n",
])
def test_key_order_place_inside(env, monkeypatch, tmp_path, text):
    pol = lab_harnesses(monkeypatch, tmp_path, text)
    assert pol.harnesses["claude_code"].place == "this_computer"
    assert pol.problems == []


@pytest.mark.parametrize("text", [
    "harnesses:\n  opencode:\n    place: this_computer\n    places: [lab_server]\n",
    "harnesses:\n  opencode:\n    places: [lab_server]\n    place: this_computer\n",
])
def test_key_order_place_outside_narrowed(env, monkeypatch, tmp_path, text):
    pol = lab_harnesses(monkeypatch, tmp_path, text)
    assert pol.harnesses["opencode"].place == "lab_server"
    assert any("not among its places" in p for p in pol.problems)


def test_refused_lab_place_keeps_profile_default_when_inside(env, monkeypatch, tmp_path):
    """Claim 3: a refused lab place keeps the default if it is inside the list."""
    pol = lab_harnesses(monkeypatch, tmp_path,
                        "harnesses:\n  claude_code:\n    places: [this_computer, anthropic_cloud]\n"
                        "    place: google_cloud\n")
    assert pol.harnesses["claude_code"].place == "anthropic_cloud", pol.problems


@pytest.mark.parametrize("value", ["[]", "lab_server", "[3]", "{a: 1}", "null", "[nowhere]",
                                   "[[this_computer]]"])
def test_bad_places_never_crash(env, monkeypatch, tmp_path, value):
    pol = lab_harnesses(monkeypatch, tmp_path, f"harnesses:\n  opencode:\n    places: {value}\n")
    assert pol.harnesses["opencode"].reachable == ("this_computer", "lab_server")
    assert pol.problems


@pytest.mark.parametrize("value", ["3", "[this_computer]", "{a: 1}", "null"])
def test_bad_place_never_crash(env, monkeypatch, tmp_path, value):
    pol = lab_harnesses(monkeypatch, tmp_path, f"harnesses:\n  opencode:\n    place: {value}\n")
    assert pol.harnesses["opencode"].place == "this_computer"
    assert pol.problems


def test_duplicate_places(env, monkeypatch, tmp_path):
    pol = lab_harnesses(monkeypatch, tmp_path,
                        "harnesses:\n  opencode:\n    places: [lab_server, lab_server]\n")
    assert pol.harnesses["opencode"].reachable.count("lab_server") == 1


@pytest.mark.parametrize("place,kept", [("lab_server", True), ("this_computer", True), (None, True),
                                         ("", True), ("google_cloud", False), (5, False),
                                         ("nowhere", False)])
def test_route_place(env, monkeypatch, tmp_path, place, kept):
    row = {"harness": "opencode", "model": "m"}
    if place is not None:
        row["place"] = place
    pol = routes(monkeypatch, tmp_path, {"k": row})
    assert ("k" in pol.routes) == kept
    if not kept:
        assert any("row dropped" in p for p in pol.problems)


def test_route_valid_only_before_narrowing(env, monkeypatch, tmp_path):
    lab_harnesses(monkeypatch, tmp_path, "harnesses:\n  claude_code:\n    places: [anthropic_cloud]\n")
    pol = routes(monkeypatch, tmp_path, {
        "local": {"harness": "claude_code", "model": "inkling", "place": "this_computer"},
        "dflt": {"harness": "claude_code", "model": "claude-opus-5-5"}})
    assert "local" not in pol.routes and pol.routes["dflt"].place == "anthropic_cloud"


def test_default_route_follows_narrowed_default(env, monkeypatch, tmp_path):
    lab_harnesses(monkeypatch, tmp_path, "harnesses:\n  opencode:\n    places: [lab_server]\n")
    pol = routes(monkeypatch, tmp_path, {"d": {"harness": "opencode", "model": "q"}})
    assert pol.routes["d"].place == "lab_server"


def test_refusal_names_route_place(env, monkeypatch, tmp_path):
    pol = routes(monkeypatch, tmp_path, {
        "l": {"harness": "claude_code", "model": "inkling", "place": "this_computer", "data": ["standard"]}})
    monkeypatch.setattr(_rp, "project_sensitivity", lambda p: ("protected", "x"))
    ans = _rp.route_for("l", project="p", policy=pol)
    assert ans.refused and "at this_computer" in ans.refused


def test_harness_list_json(env):
    from murmurent.commands.harness_cmd import harness_list
    r = CliRunner().invoke(harness_list, ["--json"])
    assert r.exit_code == 0, r.output
    data = json.loads(r.output)
    rows = data if isinstance(data, list) else data.get("harnesses", data)
    oc = [x for x in rows if x["name"] == "opencode"][0]
    assert oc["places"] == ["this_computer", "lab_server"]
    r = CliRunner().invoke(harness_list, [])
    assert "this_computer, lab_server" in r.output


def test_map_shows_route_place_when_model_already_listed(env, monkeypatch, tmp_path):
    """Claim 4: harness map shows each route's own place."""
    pol = routes(monkeypatch, tmp_path, {
        "local": {"harness": "claude_code", "model": "claude-opus-5-5", "place": "this_computer",
                  "data": ["protected"]}})
    row = _hm.MachineRow(name="m", kind="laptop", reachable=True, programs={"claude": "1"})
    offers = _hm.offers_for(row, None, None, _hp.load_harnesses(), list(pol.routes.values()), here=True)
    places = {o.runs_on for o in offers if o.model == "claude-opus-5-5"}
    assert "this_computer" in places, [(o.model, o.runs_on, o.allowed_for) for o in offers]
