"""
Purpose: The dashboard's board for lab-in-the-loop projects: that it shows
         what ``murmurent loop status`` and ``loop check`` show at every
         stage of a cycle, that what it shows for a project depends on the
         project's sensitivity (a protected project's question, titles,
         people, dates, report text and counts never appear, and no measured
         value or sample name appears for any project), that the check route
         answers only for a repository and a loop the board lists, that
         neither route writes a file or starts another program, that the
         routes are open or closed exactly as the watch panel's are, and
         that the page's file is wired into the dashboard.
Author: Timothy Wu (with Claude Code)
Date: 2026-12-25
Input: The ``world`` fixture of ``tests/loop_fixtures.py``: a project record,
       a data root and a repository, all temporary. Every name and number is
       invented and marked SYNTHETIC. No network.
Output: None; assertions only.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import pytest
import yaml

from murmurent.core import loop_records as lr
from murmurent.core import loop_status as status
from murmurent.dashboard import loop_board as lb

from .loop_fixtures import (  # noqa: F401
    LOOP, SAMPLES, World, analysis_file, audit, fill_design, memo_to, new_loop, original_file,
    plate, report_file, returned, signed_design, world, write_analysis, write_table,
)

ROOT = Path(__file__).resolve().parents[1]
PAGES = ROOT / "docs" / "designer_dashboard"
JSX = PAGES / "hifi-loop.jsx"
APP = PAGES / "hifi-app.jsx"
HTML = PAGES / "Murmurent Dashboard Hi-Fi.html"

# Strings planted in the fixtures, to be looked for in what the board sends.
QUESTION = "SYNTHETIC compound class X"
TITLE = "SYNTHETIC_TITLE_PLANT"
CHANGE = "SYNTHETIC_CHANGE_PLANT"
REASON = "SYNTHETIC_REASON_PLANT"
DECISION_REASON = "SYNTHETIC_DECISION_PLANT"
ROW_NOTE = "SYNTHETIC_NOTE_PLANT"
RAW_VALUE, VALUE = "61.2345", "0.612345"
AUDIT_LINE = "SYNTHETIC audit, nothing to fix"
REPORT_TEXT = ("plate read 20 minutes late", "moderate trust")
ANALYSIS_TEXT = "SYNTHETIC: viability"
SAMPLE_NAMES = ("SYNTHETIC_cmpd_01", "SYNTHETIC_ref_01", "SYNTHETIC_vehicle", "SYNTHETIC_kill")
#: Never sent, whatever the project's sensitivity.
NEVER = (RAW_VALUE, VALUE, ROW_NOTE, DECISION_REASON, ANALYSIS_TEXT, *REPORT_TEXT, *SAMPLE_NAMES)


# --------------------------------------------------------------------------
# A dashboard whose inventory lists the temporary repository
# --------------------------------------------------------------------------

def client_for(w: World, *repos: Path, raise_server_exceptions: bool = True):
    """A test client of the dashboard, with ``repos`` (default: the world's
    repository) as the murmurent-ready clones its inventory lists."""
    from fastapi.testclient import TestClient
    from murmurent.core import bookworm_watch as bw
    from murmurent.core import lookout as lk
    from murmurent.core import repo_inventory as inv
    from murmurent.dashboard import auth
    from murmurent.dashboard.server import create_app

    mp = w.monkeypatch
    mp.setenv("HOME", str(w.tmp / "home"))
    mp.setenv("MURMURENT_HOSTS_FILE", str(w.tmp / "hosts.yaml"))
    mp.setenv("MURMURENT_NO_AUTO_PULL", "1")
    mp.delenv(auth.ENV_VAR, raising=False)
    mp.setattr(auth, "SECRET_FILE", w.tmp / "home" / ".murmurent" / "dashboard_secret")
    mp.setattr(lk, "machine_setting", lambda path=None: None)
    mp.setattr(bw, "machine_setting", lambda path=None: None)
    report = w.tmp / "inventory_report.yaml"
    report.write_text(yaml.safe_dump({"rows": [
        {"name": Path(r).name, "clones": [
            {"host": "local", "path": str(r), "is_murmurent_ready": True}]}
        for r in (repos or (w.repo,))]}), encoding="utf-8")
    mp.setattr(inv, "latest_report_path", lambda: report)
    return TestClient(create_app(), raise_server_exceptions=raise_server_exceptions)


def board_of(client) -> dict:
    res = client.get("/api/loop/board")
    assert res.status_code == 200, res.text
    return res.json()


def only_loop(client) -> dict:
    body = board_of(client)
    (repo,) = body["repos"]
    (entry,) = repo["loops"]
    return entry


def check_of(client, w: World, loop: str = LOOP):
    return client.get("/api/loop/check", params={"path": str(w.repo), "loop": loop})


def planted_cycle(w: World, upto: str = "decided") -> str:
    """One cycle with a string planted in every place a person types or a
    table holds: the memo's title, a proposed change and its reason, a
    flagged row's note and value, the report, the analysis, the decision."""
    signed_design(w)
    memo_id = memo_to(w, "sent", "--title", TITLE)
    w.ok("memo", "propose", memo_id, "--change", CHANGE, "--reason", REASON, user="bench")
    w.ok("approve", LOOP, "--memo", memo_id, user="member")
    for act, who in (("send", "member"), ("agree", "bench"), ("start", "bench")):
        w.ok("memo", act, memo_id, user=who)
    rows = plate(memo_id, samples=SAMPLES)
    rows[0].update(raw_value=RAW_VALUE, value=VALUE, qc="flag", note=ROW_NOTE)
    (w.tmp / "bench").mkdir(exist_ok=True)
    table = write_table(w.tmp / "bench" / "SYNTHETIC_result.csv", rows)
    out = w.run("return", memo_id, str(table), "--original", str(original_file(w)),
                "--report", str(report_file(w)), user="bench")
    assert out.exit_code == 0, out.output
    if upto == "returned":
        return memo_id
    w.ok("memo", "accept", memo_id, user="member")
    w.ok("analyze", LOOP, user="member")
    write_analysis(w)
    w.ok("analyze", LOOP, "--with-reading", user="member")
    write_analysis(w, comparison=True)
    w.ok("decide", LOOP, "--next", "--reason", DECISION_REASON, user="member")
    return memo_id


def listing(*folders: Path) -> dict[str, tuple[int, int, str]]:
    """Every file under ``folders``: its size, when it last changed, and its
    fingerprint."""
    out = {}
    for folder in folders:
        for path in sorted(folder.rglob("*")):
            if path.is_file() and not path.is_symlink():
                stat = path.stat()
                out[str(path)] = (stat.st_size, stat.st_mtime_ns,
                                  hashlib.sha256(path.read_bytes()).hexdigest())
            else:
                out[str(path)] = (0, 0, "folder or link")
    return out


# --------------------------------------------------------------------------
# The rule: what may be shown, by sensitivity
# --------------------------------------------------------------------------

EVERYTHING = ("question", "people", "dates", "design", "next", "returns", "analysis", "check",
              "titles", "history")


@pytest.mark.parametrize("sensitivity, shown", [
    ("standard", set(EVERYTHING)),
    ("restricted", set(EVERYTHING) - {"titles", "history"}),
    ("protected", set()),
    ("clinical", set()),                # the former name of protected
    (" Protected ", set()),
    (None, set()), ("", set()), ("secret", set()), ("STANDARD ", set(EVERYTHING)), (3, set()),
])
def test_what_each_tier_may_be_shown(sensitivity, shown):
    assert {what for what in EVERYTHING if lb.may_show(sensitivity, what)} == shown
    # Nothing outside the table is shown to anyone.
    for what in ("values", "rows", "samples", "report", "counts", "", "anything else"):
        assert lb.may_show(sensitivity, what) is False


def test_unknown_and_missing_sensitivity_count_as_protected():
    for odd in (None, "", "secret", "public", 0, [], "standard-ish"):
        assert lb.tier_of(odd) == "protected"
    assert [lb.tier_of(t) for t in ("standard", "restricted", "protected", "clinical")] == \
        ["standard", "restricted", "protected", "protected"]


def test_text_is_sent_as_one_plain_line_cut_to_length():
    assert lb.cut("a\tb\r\nc\x1b[2Kd") == "a b c?[2Kd"
    assert lb.cut(None) == "" and lb.cut(7) == "7"
    long = lb.cut("x" * 1000)
    assert len(long) == lb.LINE and long.endswith("…")


# --------------------------------------------------------------------------
# The board at every stage of a cycle
# --------------------------------------------------------------------------

def same_as_status(w: World, entry: dict) -> dict:
    """The board's entry says what ``loop status`` says. Returns the state."""
    state = status.loop_state(w.loop())
    current = entry["cycles"][-1]
    assert entry["stage"] == state["stage"] == current["stage"]
    assert entry["cycle"] == state["cycle"] == current["cycle"] and current["current"]
    assert current["next"] == lb.cut(state.get("next"))
    assert current["waiting_on"] == lb.cut(state.get("waiting_on"))
    assert entry["loop_record"]["signed"] is state["loop_record"]["signed"]
    assert current["design"]["state"] == state["design"]["state"]
    assert [(m["memo"], m["state"], m["final"]) for m in current["memos"]] == \
        [(m["memo"], m["state"], m["final"]) for m in state["memos"]]
    return state


def test_the_board_at_each_stage_of_a_cycle(world):
    w = world
    client = client_for(w)

    # A new loop: nothing is signed, and the lead is asked.
    new_loop(w)
    body = board_of(client)
    assert body["loops"] == 1 and body["read_only"] is True
    assert body["stages"] == ["DESIGN", "MAKE", "TEST", "ANALYZE"]
    assert body["repos"][0]["path"] == str(w.repo) and body["repos"][0]["repo"] == "project_a"
    entry = only_loop(client)
    state = same_as_status(w, entry)
    assert entry["loop"] == LOOP and entry["project"] == "project_a"
    assert entry["sensitivity"] == "standard" and entry["withheld"] is False
    assert entry["involvement"] == "people_led" and entry["kind"] == "hypothesis"
    assert QUESTION in entry["question"] and entry["lead"] == "@lead"
    assert entry["designated_members"] == ["@lead", "@member"]
    assert entry["stage"] == "DESIGN" and entry["loop_record"]["signed"] is False
    assert entry["cycles"][0]["waiting_on"] == "@lead" and LOOP in entry["cycles"][0]["next"]
    assert entry["cycles"][0]["design"]["state"] == "not written"
    assert entry["status_command"] == f"murmurent loop status {LOOP}"

    # The lead has signed; the design is written and audited, and waits for a signature.
    w.ok("approve", LOOP, user="lead")
    w.ok("design", LOOP)
    fill_design(w)
    audit(w)
    entry = only_loop(client)
    same_as_status(w, entry)
    assert entry["loop_record"] == {"signed": True, "why": "", "by": "@lead",
                                    "on": entry["loop_record"]["on"],
                                    "history": entry["loop_record"]["history"]}
    design = entry["cycles"][0]["design"]
    assert design["signed"] is False and design["audit"] == "Pass"
    assert AUDIT_LINE in design["audit_line"] and "--design" in design["next"]

    # The design is signed.
    w.ok("approve", LOOP, "--design", user="member")
    entry = only_loop(client)
    same_as_status(w, entry)
    design = entry["cycles"][0]["design"]
    assert design["signed"] is True and design["signed_by"] == "@member" and design["signed_on"]
    assert [h["to"] for h in design["history"]] == ["signed"]
    assert entry["stage"] == "TEST" and entry["cycles"][0]["memos"] == []

    # A memo is signed and sent.
    memo_id = memo_to(w, "sent", "--title", TITLE)
    entry = only_loop(client)
    same_as_status(w, entry)
    (memo,) = entry["cycles"][0]["memos"]
    assert memo["memo"] == memo_id == "C01-T1" and memo["stage"] == "test"
    assert memo["state"] == "sent" and memo["signed"] is True and memo["final"] is False
    assert memo["assigned_to"] == "@bench" and memo["due"] == "2027-01-15"
    assert memo["waiting_on"] == "@bench" and memo["title"] == TITLE
    assert memo["next"] == f"murmurent loop memo agree {memo_id}"
    assert memo["returns"] == 0 and memo["verdict"] == "" and memo["outcome"] == ""
    assert [h["to"] for h in memo["history"]] == ["approved", "sent"]
    assert all(h["by"] and h["date"] and h["at_terminal"] for h in memo["history"])

    # The result is returned and waits to be accepted.
    w.ok("memo", "agree", memo_id, user="bench")
    w.ok("memo", "start", memo_id, user="bench")
    returned(w, memo_id=memo_id)
    entry = only_loop(client)
    same_as_status(w, entry)
    (memo,) = entry["cycles"][0]["memos"]
    assert memo["state"] == "returned" and memo["returns"] == 1 and memo["verdict"] == "OK"
    assert memo["outcome"] == "" and "accept" in memo["next"]
    assert memo["waiting_on"] == "@lead, @member"

    # Accepted: the memo has reached its end, and the cycle is at the analysis.
    w.ok("memo", "accept", memo_id, user="member")
    entry = only_loop(client)
    same_as_status(w, entry)
    (memo,) = entry["cycles"][0]["memos"]
    assert memo["state"] == memo["outcome"] == "accepted" and memo["final"] is True
    assert memo["accepted_by"] == "@member" and memo["accepted_on"] and memo["next"] == ""
    assert entry["stage"] == "ANALYZE" and entry["cycles"][0]["packs"] == []
    assert entry["cycles"][0]["decision"] is None

    # Analysed: both packs are on record.
    w.ok("analyze", LOOP, user="member")
    write_analysis(w)
    w.ok("analyze", LOOP, "--with-reading", user="member")
    write_analysis(w, comparison=True)
    entry = only_loop(client)
    state = same_as_status(w, entry)
    packs = entry["cycles"][0]["packs"]
    assert [(p["pack"], p["with_reading"]) for p in packs] == [("1", False), ("2", True)]
    assert packs[0]["path"] == state["packs"][0]["path"]
    assert "decide" in entry["cycles"][0]["next"]

    # Decided: the cycle is closed and the next one is open.
    w.ok("decide", LOOP, "--next", "--reason", DECISION_REASON, user="member")
    entry = only_loop(client)
    same_as_status(w, entry)
    first, second = entry["cycles"]
    assert (first["cycle"], first["current"], first["stage"]) == (1, False, "DECIDED")
    assert first["decision"] == {"id": "D0001", "decision": "next", "outcome": "complete",
                                 "signed": True, "draft": False, "why": "",
                                 "signed_by": "@member",
                                 "signed_on": first["decision"]["signed_on"]}
    assert first["design"]["signed"] is True and first["memos"][0]["state"] == "accepted"
    assert "next" not in first and "waiting_on" not in first      # only the open cycle waits
    assert (second["cycle"], second["current"], second["stage"]) == (2, True, "DESIGN")
    assert second["memos"] == [] and second["decision"] is None and entry["cycle"] == 2
    text = json.dumps(board_of(client))
    assert not [s for s in NEVER if s in text]


def test_a_signature_is_worked_out_and_a_status_word_is_not_believed(world):
    w = world
    signed_design(w)
    memo_id = memo_to(w, "sent")
    client = client_for(w)
    memo_path = w.loop_dir / "cycle_01" / "memos" / f"{memo_id}.md"
    # A status word typed into the records changes nothing.
    w.edit(w.loop_dir / "loop.md", "---\n", "---\nstatus: draft\n")
    w.edit(memo_path, "---\n", "---\nstatus: accepted\n")
    entry = only_loop(client)
    (memo,) = entry["cycles"][0]["memos"]
    assert entry["loop_record"]["signed"] is True and memo["state"] == "sent" and memo["signed"]
    # A change to what was signed undoes the signature.
    w.edit(memo_path, "Why: SYNTHETIC", "Why: changed after signing, SYNTHETIC")
    (memo,) = only_loop(client)["cycles"][0]["memos"]
    assert memo["signed"] is False and memo["state"] == "sent (signature broken)"
    assert memo["next"].endswith(f"--memo {memo_id}")
    w.edit(w.loop_dir / "loop.md", "budget: 4000 CAD", "budget: 9000 CAD")
    entry = only_loop(client)
    assert entry["loop_record"]["signed"] is False and entry["stage"] == "DESIGN"
    assert entry["cycles"][0]["design"]["signed"] is False


def test_a_shared_loop_and_the_scale(world):
    new_loop(world, "--involvement", "shared")
    client = client_for(world)
    body = board_of(client)
    assert [(s["key"], s["built"]) for s in body["spectrum"]] == \
        [("people_led", True), ("shared", True), ("model_driven", False)]
    assert [s["key"] for s in body["spectrum"]] == [*lr.INVOLVEMENT, *lr.INVOLVEMENT_NOT_BUILT]
    assert all(s["who_signs"] and s["label"] for s in body["spectrum"])
    assert "Not available yet" in body["spectrum"][-1]["who_signs"]
    assert only_loop(client)["involvement"] == "shared"
    # A record that claims the place that is not built is shown as it is written.
    world.edit(world.loop_dir / "loop.md", "involvement: shared", "involvement: model_driven")
    assert only_loop(client)["involvement"] == "model_driven"


def test_who_signs_what_is_the_guides_table():
    guide = (ROOT / "docs" / "lab_loop.md").read_text(encoding="utf-8")
    table = guide.split("## Who signs what", 1)[1].split("Three things follow", 1)[0]
    table = table.replace("`", "")
    assert set(lb.SIGNS) == {"loop", "design", "memo", "return", "decision"}
    for row in lb.SIGNS.values():
        line = next(l for l in table.splitlines() if l.startswith(f"| {row['record']} "))
        assert row["who"] in line and row["covers"] in line
        assert row["command"].replace("<memo>", "C01-T1") in line


# --------------------------------------------------------------------------
# Loops that cannot be read; several loops; none
# --------------------------------------------------------------------------

def test_an_unreadable_loop_carries_an_error_and_the_rest_still_answer(world):
    w = world
    new_loop(w)
    w.ok("new", "second_loop", "--question", "A second SYNTHETIC question?")
    broken = w.repo / "loops" / "broken_loop"
    broken.mkdir()
    (broken / "loop.md").write_text("---\nloop: broken_loop\nquestion: [SYNTHETIC_BROKEN_PLANT\n---\n",
                                    encoding="utf-8")
    nameless = w.repo / "loops" / "no_project"
    nameless.mkdir()
    (nameless / "loop.md").write_text("---\nloop: no_project\nquestion: SYNTHETIC_ORPHAN_PLANT\n---\n",
                                      encoding="utf-8")
    client = client_for(w)
    body = board_of(client)
    loops = {e["loop"]: e for e in body["repos"][0]["loops"]}
    assert set(loops) == {LOOP, "second_loop", "broken_loop", "no_project"} and body["loops"] == 4
    assert loops[LOOP]["error"] == "" and loops["second_loop"]["error"] == ""
    assert "second SYNTHETIC question" in loops["second_loop"]["question"]
    for name in ("broken_loop", "no_project"):
        bad = loops[name]
        assert bad["error"].startswith("This loop could not be read (LoopError)")
        assert bad["withheld"] is True and bad["sensitivity"] == "unknown" and bad["cycles"] == []
        assert set(bad) == {"loop", "checkable", "name_note", "status_command", "check_command",
                            "sensitivity", "withheld", "cycles", "error"}
    text = json.dumps(body)
    assert "SYNTHETIC_BROKEN_PLANT" not in text and "SYNTHETIC_ORPHAN_PLANT" not in text
    # The check answers for it as the command does: one problem, and no more words.
    res = check_of(client, w, "broken_loop")
    assert res.status_code == 200
    got = res.json()
    assert got["ok"] is False and got["problems"] == 1
    assert got["findings"][0]["message"].startswith("This loop could not be read")
    assert "SYNTHETIC_BROKEN_PLANT" not in res.text


def test_a_loop_whose_project_says_nothing_about_sensitivity_is_withheld(world):
    w = world
    planted_cycle(w, upto="returned")
    client = client_for(w)
    assert QUESTION in only_loop(client)["question"]
    for change in ({"sensitivity": None}, {"sensitivity": "secret"}):
        w.project(**change)
        entry = only_loop(client)
        assert entry["withheld"] is True and entry["sensitivity"] == "unknown" and entry["error"]
        text = json.dumps(board_of(client))
        for s in (QUESTION, TITLE, CHANGE, REASON, "@bench", "@member", "2027-01-15", *NEVER):
            assert s not in text, s
        got = check_of(client, w)
        assert got.status_code == 200 and got.json()["ok"] is False
        for s in (QUESTION, TITLE, "secret", "@bench", *NEVER):
            assert s not in got.text, s


def test_a_folder_name_that_no_command_takes_gets_no_command(world):
    new_loop(world)
    odd = world.repo / "loops" / "Odd Name; rm"
    odd.mkdir()
    (odd / "loop.md").write_text("---\nloop: x\nproject: project_a\n---\n", encoding="utf-8")
    client = client_for(world)
    loops = {e["loop"]: e for e in board_of(client)["repos"][0]["loops"]}
    assert loops["Odd Name; rm"]["status_command"] == "" == loops["Odd Name; rm"]["check_command"]
    assert loops[LOOP]["check_command"] == f"murmurent loop check {LOOP}"
    # the board says the folder cannot be checked from the page, and the route agrees
    assert loops["Odd Name; rm"]["checkable"] is False and loops[LOOP]["checkable"] is True
    assert "cannot be checked from here" in loops["Odd Name; rm"]["name_note"]
    r = client.get("/api/loop/check", params={"path": str(world.repo), "loop": "Odd Name; rm"})
    assert r.status_code == 404


def test_a_loop_folder_that_is_a_link_out_of_the_repository_is_not_read(world, tmp_path):
    new_loop(world)
    elsewhere = tmp_path / "elsewhere" / "linked"
    elsewhere.mkdir(parents=True)
    (elsewhere / "loop.md").write_text(
        "---\nloop: linked\nproject: project_a\nquestion: SYNTHETIC_LINK_PLANT\n---\n",
        encoding="utf-8")
    (world.repo / "loops" / "linked").symlink_to(elsewhere, target_is_directory=True)
    client = client_for(world)
    body = board_of(client)
    loops = {e["loop"]: e for e in body["repos"][0]["loops"]}
    assert "link" in loops["linked"]["error"] and loops["linked"]["checkable"] is False
    assert loops["linked"]["withheld"] is True and loops["linked"]["cycles"] == []
    assert "SYNTHETIC_LINK_PLANT" not in json.dumps(body)
    r = client.get("/api/loop/check", params={"path": str(world.repo), "loop": "linked"})
    assert r.status_code == 404


def test_the_most_sensitive_project_that_lists_the_repository_decides(world):
    planted_cycle(world, upto="returned")
    (world.lab / "cert_projects" / "patients_b.md").write_text(
        "---\nproject: patients_b\nlab: synthetic\nstatus: active\nlead: '@lead'\n"
        "sensitivity: protected\nreb_number: SYNTHETIC-2\nreb_expires: 2099-01-01\n"
        "members: ['@lead']\nrepos:\n  - {name: " + world.repo.name + ", role: code}\n---\n",
        encoding="utf-8")
    client = client_for(world)
    (entry,) = board_of(client)["repos"][0]["loops"]
    assert entry["sensitivity"] == "protected" and entry["withheld"] is True
    assert "question" not in entry and "lead" not in entry
    r = client.get("/api/loop/check", params={"path": str(world.repo), "loop": entry["loop"]})
    assert r.status_code == 200 and r.json()["withheld"] is True


def test_the_check_is_not_run_for_a_page_on_another_site(world):
    new_loop(world)
    client = client_for(world)
    params = {"path": str(world.repo), "loop": LOOP}
    for site in ("cross-site", "same-site"):
        r = client.get("/api/loop/check", params=params, headers={"Sec-Fetch-Site": site})
        assert r.status_code == 403, site
    for headers in ({}, {"Sec-Fetch-Site": "same-origin"}, {"Sec-Fetch-Site": "none"}):
        assert client.get("/api/loop/check", params=params, headers=headers).status_code == 200


def test_no_loops_gives_an_empty_board(world):
    client = client_for(world)
    body = board_of(client)
    assert body["repos"] == [] and body["loops"] == 0
    (world.repo / "loops").mkdir()                       # a loops/ folder with no loop in it
    (world.repo / "loops" / "assay_formats").mkdir()
    assert board_of(client)["repos"] == []


def test_two_repositories_and_only_those_the_inventory_lists(world):
    w = world
    new_loop(w)
    plain = w.tmp / "no_loops_here"
    plain.mkdir()
    (plain / ".murmurent.yaml").write_text("lab: synthetic\n", encoding="utf-8")
    unlisted = w.tmp / "unlisted"
    (unlisted / "loops" / "hidden_loop").mkdir(parents=True)
    (unlisted / ".murmurent.yaml").write_text("lab: synthetic\n", encoding="utf-8")
    (unlisted / "loops" / "hidden_loop" / "loop.md").write_text(
        "---\nloop: hidden_loop\nproject: project_a\n---\n", encoding="utf-8")
    client = client_for(w, w.repo, plain)
    body = board_of(client)
    assert [r["repo"] for r in body["repos"]] == ["project_a"]
    assert "hidden_loop" not in json.dumps(body)


# --------------------------------------------------------------------------
# Each sensitivity
# --------------------------------------------------------------------------

PROTECTED_RECORD = dict(sensitivity="protected", reb_number="SYNTHETIC-1", reb_expires="2099-01-01")


def test_a_standard_project_shows_titles_and_history_and_never_values(world):
    w = world
    memo_id = planted_cycle(w)
    client = client_for(w)
    body = board_of(client)
    text = json.dumps(body)
    for s in (QUESTION, TITLE, CHANGE, REASON, AUDIT_LINE, "@bench", "2027-01-15"):
        assert s in text, s
    assert not [s for s in NEVER if s in text]
    assert "counts" not in text
    memo = body["repos"][0]["loops"][0]["cycles"][0]["memos"][0]
    assert memo["memo"] == memo_id and memo["verdict"] == "OK WITH FLAGS" and memo["returns"] == 1
    proposed = next(h for h in memo["history"] if h["to"] == "proposed")
    assert CHANGE in proposed["text"] and REASON in proposed["text"] and proposed["by"] == "@bench"
    got = check_of(client, w)
    assert got.status_code == 200 and not [s for s in NEVER if s in got.text]


def test_a_restricted_project_shows_what_loop_status_prints(world):
    w = world
    w.project(sensitivity="restricted")
    planted_cycle(w)
    client = client_for(w)
    body = board_of(client)
    text = json.dumps(body)
    entry = body["repos"][0]["loops"][0]
    assert entry["sensitivity"] == "restricted" and entry["withheld"] is False
    # What `loop status` and `loop memo list` print for it is there ...
    printed = "\n".join(status.format_state(status.loop_state(w.loop())))
    assert QUESTION in printed and QUESTION in entry["question"]
    first = entry["cycles"][0]
    memo = first["memos"][0]
    assert memo["assigned_to"] == "@bench" and memo["due"] == "2027-01-15"
    assert memo["verdict"] == "OK WITH FLAGS" and memo["outcome"] == "accepted"
    assert first["design"]["audit"] == "Pass" and first["decision"]["decision"] == "next"
    # ... and what they do not print is not: titles, typed reasons, the audit's line, history.
    for s in (TITLE, CHANGE, REASON, AUDIT_LINE, *NEVER):
        assert s not in text, s
    assert "history" not in text and "audit_line" not in text and "counts" not in text
    assert "title" not in memo
    got = check_of(client, w)
    assert got.status_code == 200 and got.json()["withheld"] is False
    for s in (TITLE, CHANGE, REASON, *NEVER):
        assert s not in got.text, s


@pytest.mark.parametrize("upto", ["returned", "decided"])
def test_a_protected_project_shows_names_stages_and_states_and_nothing_else(world, upto):
    w = world
    w.project(**PROTECTED_RECORD)
    memo_id = planted_cycle(w, upto=upto)
    client = client_for(w)
    body = board_of(client)
    text = json.dumps(body)
    (entry,) = body["repos"][0]["loops"]
    assert entry["sensitivity"] == "protected" and entry["withheld"] is True
    # "checkable" and "name_note" are the board's own: a yes or no, and a fixed sentence
    assert set(entry) == {"loop", "checkable", "name_note", "status_command", "check_command",
                          "project", "sensitivity", "withheld", "involvement", "cycle", "stage",
                          "error", "cycles"}
    assert entry["checkable"] is True and entry["name_note"] == ""
    for cycle in entry["cycles"]:
        assert set(cycle) == {"cycle", "current", "stage", "memos"}
        for memo in cycle["memos"]:
            assert set(memo) == {"memo", "stage", "state", "final", "signed"}
    first = entry["cycles"][0]
    assert first["memos"] == [{"memo": memo_id, "stage": "test", "signed": True,
                               "state": "returned" if upto == "returned" else "accepted",
                               "final": upto == "decided"}]
    assert entry["stage"] == ("TEST" if upto == "returned" else "DESIGN")
    assert entry["cycle"] == (1 if upto == "returned" else 2)
    # No question, title, typed line, person, date, verdict, count or text of a record.
    for s in (QUESTION, TITLE, CHANGE, REASON, AUDIT_LINE, "@lead", "@member", "@bench",
              "2027-01-15", "OK WITH FLAGS", "Pass", "D0001", "context_pack", "withheld (protected",
              "SYNTHETIC-1", *NEVER):
        assert s not in text, s
    loops_text = json.dumps(body["repos"])
    for key in ("question", "lead", "designated_members", "counts", "returns", "verdict",
                "outcome", "title", "history", "notes", "waiting_on", "next", "due", "design",
                "decision", "packs", "loop_record", "kind"):
        assert f'"{key}"' not in loops_text, key


def test_the_check_of_a_protected_project_withholds_every_sentence(world):
    w = world
    w.project(**PROTECTED_RECORD)
    memo_id = planted_cycle(w, upto="returned")
    # Something for the check to find: the signed memo is changed, and a stray file is added.
    memo_path = w.loop_dir / "cycle_01" / "memos" / f"{memo_id}.md"
    w.edit(memo_path, "Why: SYNTHETIC", "Why: SYNTHETIC_TAMPER_PLANT")
    (w.loop_dir / "cycle_01" / "returns" / "SYNTHETIC_stray_sample_name.md").write_text("x\n")
    client = client_for(w)
    said = [f for f in lr.check_loop(w.loop()) if f.level == "problem"]
    assert said, "the fixture should give the check something to report"
    res = check_of(client, w)
    assert res.status_code == 200
    got = res.json()
    assert got["withheld"] is True and got["ok"] is False and got["problems"] == len(said)
    assert got["findings"] and {f["message"] for f in got["findings"]} == {lb.WITHHELD}
    wheres = {f["where"] for f in got["findings"]}
    assert f"loops/{LOOP}/cycle_01/memos/{memo_id}.md" in wheres
    assert "" in wheres and not [x for x in wheres if "stray" in x]   # an odd name is not passed on
    for s in ("SYNTHETIC_TAMPER_PLANT", "stray_sample", "@member", "@bench", QUESTION, TITLE,
              "OK WITH FLAGS", *NEVER):
        assert s not in res.text, s
    assert got["seconds"] >= 0 and got["checked_at"]


def test_the_check_says_what_the_command_says(world):
    w = world
    planted_cycle(w, upto="returned")
    client = client_for(w)
    clean = check_of(client, w).json()
    assert clean["repo"] == "project_a" and clean["loop"] == LOOP
    assert clean["ok"] is True and clean["problems"] == 0 and clean["withheld"] is False
    w.edit(w.loop_dir / "loop.md", "budget: 4000 CAD", "budget: 9000 CAD")
    said = lr.check_loop(w.loop())
    got = check_of(client, w).json()
    assert got["ok"] is False
    assert got["problems"] == sum(f.level == "problem" for f in said) > 0
    assert got["notes"] == sum(f.level == "note" for f in said)
    assert [(f["level"], f["where"], f["message"]) for f in got["findings"]] == \
        [(f.level, lb.cut(f.where), lb.cut(f.message, lb.CHECK_LINE)) for f in said]
    assert not [s for s in NEVER if s in json.dumps(got)]


# --------------------------------------------------------------------------
# The check route answers only for what the board lists
# --------------------------------------------------------------------------

def test_the_check_route_refuses_a_path_or_a_loop_the_board_does_not_list(world):
    w = world
    new_loop(w)
    elsewhere = w.tmp / "elsewhere"
    (elsewhere / "loops" / LOOP).mkdir(parents=True)
    (elsewhere / ".murmurent.yaml").write_text("lab: synthetic\n", encoding="utf-8")
    (elsewhere / "loops" / LOOP / "loop.md").write_text(
        (w.loop_dir / "loop.md").read_text(encoding="utf-8"), encoding="utf-8")
    client = client_for(w)
    repo = str(w.repo)
    assert client.get("/api/loop/check", params={"path": repo, "loop": LOOP}).status_code == 200
    bad_paths = [str(elsewhere), repo + "/", repo + "/.", repo + "/../project_a",
                 str(w.tmp / "elsewhere" / ".." / "project_a"), "project_a", "./project_a",
                 "../project_a", "/", "", "~", str(w.repo / "loops"), repo.upper(),
                 "/etc", repo + "\x00"]
    for path in bad_paths:
        res = client.get("/api/loop/check", params={"path": path, "loop": LOOP})
        assert res.status_code == 404, (path, res.status_code)
    bad_loops = ["nope", "", "..", "../" + LOOP, LOOP + "/", LOOP + "/../" + LOOP,
                 str(w.loop_dir), "/etc", "assay_formats", LOOP.upper(), "cycle_01",
                 LOOP + "/cycle_01", ".", LOOP + "\x00"]
    for loop in bad_loops:
        res = client.get("/api/loop/check", params={"path": repo, "loop": loop})
        assert res.status_code == 404, (loop, res.status_code)
    assert client.get("/api/loop/check").status_code == 422
    assert client.get("/api/loop/check", params={"path": repo}).status_code == 422


# --------------------------------------------------------------------------
# Read-only: no file written, no other program started, no connection made
# --------------------------------------------------------------------------

def test_neither_route_writes_a_file_or_starts_a_program(world, monkeypatch):
    import socket
    import subprocess
    import urllib.request
    w = world
    planted_cycle(w)
    client = client_for(w)
    (w.tmp / "home").mkdir(exist_ok=True)
    before = listing(w.repo, w.data, w.lab, w.tmp / "home")

    def refuse(*_a, **_k):
        raise AssertionError("the loop board started a program or opened a connection")
    monkeypatch.setattr(subprocess, "Popen", refuse)
    monkeypatch.setattr(subprocess, "run", refuse)
    monkeypatch.setattr(subprocess, "check_output", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    posted_before = list(w.posted)

    for _ in range(2):
        body = board_of(client)
        entry = body["repos"][0]["loops"][0]
        assert entry["error"] == "" and len(entry["cycles"]) == 2
        res = check_of(client, w)
        assert res.status_code == 200 and res.json()["ok"] is True
    assert listing(w.repo, w.data, w.lab, w.tmp / "home") == before
    assert w.posted == posted_before                    # and nothing was sent to Slack


def test_the_board_has_no_route_that_changes_anything(world):
    client = client_for(world)
    loop_routes = [r for r in client.app.routes if getattr(r, "path", "").startswith("/api/loop")]
    assert sorted(r.path for r in loop_routes) == ["/api/loop/board", "/api/loop/check"]
    for route in loop_routes:
        assert set(route.methods) <= {"GET", "HEAD"}, (route.path, route.methods)
    for method in ("post", "put", "patch", "delete"):
        for url in ("/api/loop/board", "/api/loop/check"):
            assert getattr(client, method)(url).status_code == 405


def test_the_routes_are_gated_as_the_watch_routes_are(world):
    """The dashboard's session check covers requests that change something
    (POST, PUT, PATCH, DELETE) and no request that only reads. The watch
    panel's reading route is therefore open, and so are the board's two;
    a request that would change something is stopped at the same gate."""
    from murmurent.dashboard import auth
    new_loop(world)
    client = client_for(world)
    params = {"path": str(world.repo), "loop": LOOP}
    open_before = [client.get("/api/watch/panel").status_code,
                   client.get("/api/loop/board").status_code,
                   client.get("/api/loop/check", params=params).status_code]
    assert open_before == [200, 200, 200]
    world.monkeypatch.setenv(auth.ENV_VAR, "SYNTHETIC-dashboard-secret")
    assert auth.request_needs_session("GET", "/api/loop/board") is \
        auth.request_needs_session("GET", "/api/watch/panel") is False
    assert auth.request_needs_session("GET", "/api/loop/check") is False
    assert [client.get("/api/watch/panel").status_code,
            client.get("/api/loop/board").status_code,
            client.get("/api/loop/check", params=params).status_code] == open_before
    for url in ("/api/watch/switch", "/api/loop/board", "/api/loop/check"):
        assert auth.request_needs_session("POST", url) is True
        assert client.post(url, json={}).status_code == 401


# --------------------------------------------------------------------------
# The page's file and how it is wired in
# --------------------------------------------------------------------------

def test_the_page_file_is_served_and_listed_in_the_dashboard_page(world):
    client = client_for(world)
    res = client.get("/hifi-loop.jsx")
    assert res.status_code == 200 and "window.LoopBoard" in res.text
    assert res.text == JSX.read_text(encoding="utf-8")
    page = client.get("/dashboard")
    assert page.status_code == 200 and 'src="hifi-loop.jsx"' in page.text


def test_the_script_tag_sits_between_the_data_and_the_notebook():
    tags = re.findall(r'<script type="text/babel" src="([^"]+)"></script>',
                      HTML.read_text(encoding="utf-8"))
    # in this order, whatever other panel's file sits among them
    ours = ["hifi-data.jsx", "hifi-loop.jsx", "hifi-notebook.jsx", "hifi-app.jsx"]
    assert [tag for tag in tags if tag in ours] == ours and tags[-1] == "hifi-app.jsx"


def test_the_app_shows_the_board_after_the_questions_panel():
    text = APP.read_text(encoding="utf-8")
    assert text.count('<LoopBoard span="c-12" />') == 1
    questions = text.index("<QuestionsPanel questions={D.questions}")
    board = text.index('<LoopBoard span="c-12" />')
    services = text.index("<CoreServicesPanel span=")
    assert questions < board < services
    between = text[questions:board]
    assert between.count('<div className="grid"') == 1     # its own grid, the next one down


def test_the_alias_line_is_its_own_and_comes_before_the_loop_over_the_others():
    text = (ROOT / "src" / "murmurent" / "dashboard" / "server.py").read_text(encoding="utf-8")
    alias = text.index('_register_static_alias(app, "hifi-loop.jsx", STATIC_DIR / "hifi-loop.jsx")')
    others = text.index('for asset in ("hifi-data.jsx", "hifi-notebook.jsx", "hifi-app.jsx"):')
    assert alias < others and text[alias:others].count("\n") == 1
    assert text.count("_loop_board.register(app, _local_ready_clones)") == 1


def test_the_page_only_reads_and_shows_text_as_text():
    text = JSX.read_text(encoding="utf-8")
    code = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    code = "\n".join(line for line in code.splitlines() if not line.strip().startswith("//"))
    for banned in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML",
                   "document.write", "eval(", "new Function", "http://", "https://", "//cdn",
                   "<a ", "href", "<script", "<iframe", "<img", "<form", "window.open",
                   "location.href", "location.assign", "XMLHttpRequest", "WebSocket",
                   "sendBeacon", "localStorage", "import ", "require("):
        assert banned not in code, banned
    # Two addresses, both the board's own, and no request that changes anything.
    assert set(re.findall(r'"(/api/[^"?]*)', code)) == {"/api/loop/board", "/api/loop/check"}
    assert code.count("fetch(") == 2
    for word in ("method:", "POST", "PUT", "PATCH", "DELETE"):
        assert word not in code, word
    assert "window.LoopBoard = LoopBoard" in code
    assert "prefers-reduced-motion: reduce" in code
    # Nothing at load time that a later script defines: the two files loaded after it.
    for later in ("window.NbToday", "window.NbRail", "window.DATA", "useState(", "useEffect("):
        assert later not in code.replace("React.useState(", "").replace("React.useEffect(", ""), later
