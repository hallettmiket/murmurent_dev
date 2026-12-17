"""murmurent harness map: machines, the harnesses on each, their models."""

from __future__ import annotations

import json
from types import SimpleNamespace

from click.testing import CliRunner

from murmurent.core import harness_map as hm
from murmurent.core import machine_policy as mp


def _member(name: str, *, set_up: bool = True, local: bool = False, via: str = ""):
    machine = SimpleNamespace(name=name, profile="laptop" if local else "ssh_server", via=via,
                              is_local=lambda: local)
    return SimpleNamespace(name=name, machine=machine, set_up=set_up)


OC = {"model": "local/inkling", "providers": {"local": {
    "settings": {"baseURL": "http://127.0.0.1:8181/v1"}, "models": {"inkling": {}, "other": {}}}}}

ANSWERS = {
    "laptop": (0, "BIN claude /x/claude\nBIN opencode /x/opencode\nOC-BEGIN\n" + json.dumps(OC) + "\nOC-END\n", ""),
    "server": (0, "motd line\nBIN qwen /y/qwen\nQW-BEGIN\n{\"model\": {\"name\": \"qwen3-coder\"}}\nQW-END\n", ""),
    "stage": (0, "motd only\n", ""),
    "far": (255, "", "ssh: connect to host far: Operation timed out"),
}


def _fake(monkeypatch):
    def probe_for(member, runner=None, env=None):
        return SimpleNamespace(_run=lambda cmd, t: ANSWERS[member.name])
    monkeypatch.setattr(mp, "probe_for", probe_for)
    monkeypatch.setattr(mp, "setup_hint", lambda m, mem: "no login recorded")
    monkeypatch.setattr(hm, "_routes", lambda: ([], []))


def test_build(monkeypatch):
    _fake(monkeypatch)
    members = [_member("laptop", local=True), _member("server"), _member("stage", via="server"),
               _member("far"), _member("new", set_up=False)]
    res = hm.build(members, ask_server=lambda url: ["inkling"])
    rows = {m.name: m for m in res.machines}

    laptop = rows["laptop"]
    assert laptop.reachable and set(laptop.programs) == {"claude", "opencode"}
    oc = [o for o in laptop.offers if o.harness == "opencode"]
    assert [o.model for o in oc] == ["local/inkling", "local/other"]
    assert oc[0].serving == "serving" and oc[1].serving == "not served"
    assert oc[0].runs_on == "laptop"
    assert any(o.harness == "claude_code" and o.source == "murmurent's list" for o in laptop.offers)
    assert all(o.allowed_for == [] for o in laptop.offers)

    qwen = rows["server"].offers
    assert [(o.harness, o.model, o.profile) for o in qwen] == [("qwen_code", "qwen3-coder", False)]

    assert rows["stage"].reachable and rows["stage"].compute_only
    assert not rows["far"].reachable and "timed out" in rows["far"].problem
    assert not rows["new"].set_up and rows["new"].problem == "no login recorded"


def test_server_down_is_not_serving(monkeypatch):
    _fake(monkeypatch)
    res = hm.build([_member("laptop", local=True)], ask_server=lambda url: None)
    oc = [o for o in res.machines[0].offers if o.harness == "opencode"]
    assert {o.serving for o in oc} == {"not serving"}


def test_remote_server_never_asked(monkeypatch):
    _fake(monkeypatch)
    asked = []
    hm.build([_member("laptop", local=False)], ask_server=lambda url: asked.append(url) or [])
    assert asked == []


def test_routes_give_tiers(monkeypatch):
    _fake(monkeypatch)
    route = SimpleNamespace(kind="quick", harness="opencode", model="inkling", place="this_computer",
                            data=("standard",))
    monkeypatch.setattr(hm, "_routes", lambda: ([route], []))
    res = hm.build([_member("laptop", local=True)], ask_server=lambda url: ["inkling"])
    oc = {o.model: o.allowed_for for o in res.machines[0].offers if o.harness == "opencode"}
    assert oc == {"local/inkling": ["standard"], "local/other": []}


def test_parse_probe_jsonc_and_bad_json():
    programs, oc, qw, notes = hm.parse_probe("BIN nope /z\nOC-BEGIN\n{bad\nOC-END\nOC-JSONC\n")
    assert programs == {} and oc is None
    assert any("not be read as JSON" in n for n in notes) and any("jsonc" in n for n in notes)


def test_cli_saves_and_reads_back(monkeypatch, tmp_path):
    from murmurent.commands.harness_cmd import harness_group
    _fake(monkeypatch)
    monkeypatch.setenv("MURMURENT_HOME", str(tmp_path))
    monkeypatch.setattr(mp, "load_machines", lambda: SimpleNamespace(problems=[]))
    monkeypatch.setattr(mp, "person_set", lambda p: [_member("stage")])
    runner = CliRunner()
    out = runner.invoke(harness_group, ["map"])
    assert out.exit_code == 0 and "compute only" in out.output and "no tier is claimed" in out.output
    again = runner.invoke(harness_group, ["map", "--no-check", "--json"])
    assert json.loads(again.output)["machines"][0]["compute_only"] is True
