"""
Purpose: Tests of the dashboard's panel for the shared issue queue: what
         ``GET /api/queue/panel`` answers for a queue that is on, off, stopped,
         protected or unreadable; that GitHub is asked only where the
         repository's own copy turns the queue on, and at most once in 15
         minutes; the one button (``POST /api/queue/switch``) and its
         refusals; that words from GitHub arrive cleaned and cut; and that the
         page's file is wired into the dashboard.
Author:  Timothy Wu (with Claude Code)
Date:    2026-12-25
Input:   A stand-in for GitHub (tests/issue_queue_fake.py) and temporary
         folders. No network and no real ``gh``.
Output:  Pass or fail.
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient

from murmurent.core import cert_projects as cp
from murmurent.core import issue_queue as q
from murmurent.core import queue_text as qt
from murmurent.dashboard import queue_panel as qp

from .issue_queue_fake import FakeHub

ROOT = Path(__file__).resolve().parents[1]
PAGES = ROOT / "docs" / "designer_dashboard"
ON = "# kept comment\nmurmurent: 1\nlab: x\nqueue: on\n"
OFF = "# kept comment\nmurmurent: 1\nlab: x\n"


class Hubs:
    """Several stand-ins for GitHub behind one runner. A question to git is
    answered by the folder it is asked in, one to ``gh`` by the repository it
    names. Every command is recorded."""

    def __init__(self):
        self.by_folder: dict[str, FakeHub] = {}
        self.by_slug: dict[str, FakeHub] = {}
        self.calls: list[list[str]] = []

    def add(self, folder: Path, slug: str) -> FakeHub:
        hub = FakeHub()
        hub.remote_url = f"git@github.com:{slug}.git"
        self.by_folder[str(folder)] = hub
        self.by_slug[slug.casefold()] = hub
        return hub

    def gh(self) -> list[list[str]]:
        return [c for c in self.calls if c[0] == "gh"]

    def __call__(self, cmd, **kw):
        self.calls.append(list(cmd))
        nothing = SimpleNamespace(returncode=128, stdout="", stderr="fatal: not here")
        if cmd[0] == "git":
            hub = self.by_folder.get(str(kw.get("cwd")))
            if hub is None or cmd[1:3] != ["remote", "get-url"]:
                return nothing
            return hub(cmd, **kw)
        path = next((a for a in cmd[2:] if not a.startswith("-")), "")
        parts = path.split("?")[0].split("/")
        if parts[0] == "repos":
            hub = self.by_slug.get("/".join(parts[1:3]).casefold())
        else:
            hub = next((h for h in self.by_slug.values() if not h.no_gh), None)
        return hub(cmd, **kw) if hub is not None else nothing


class World:
    """Some repositories on "this computer", the lab's project records, the
    stand-ins for GitHub, and a clock the test moves by hand."""

    def __init__(self, tmp_path: Path, monkeypatch):
        self.tmp, self.hubs = tmp_path, Hubs()
        self.clones: list[tuple[str, dict]] = []
        self.projects: list[cp.CertProject] = []
        self.clock = [1_000_000.0]
        monkeypatch.setattr(q, "_records", lambda env=None: list(self.projects))
        monkeypatch.setattr(q, "load_roster", lambda *a, **k: q.Roster())
        # Every git command the queue runs is given the member's own ssh
        # program, which the queue asks git for directly (a read of the
        # member's own settings, on this computer). The panel never connects
        # anywhere, so the tests give a fixed answer and keep refusing every
        # other real command below.
        monkeypatch.setattr(q, "_own_ssh_command", lambda: "ssh")

        def refuse(*a, **k):
            raise AssertionError(f"a real command was run: {a[0] if a else k}")
        monkeypatch.setattr(subprocess, "run", refuse)

    def repo(self, name: str, marker: str = ON, slug: str | None = None,
             project: str | None = "alpha_project", sensitivity: str = "standard"):
        folder = self.tmp / name
        folder.mkdir()
        (folder / ".murmurent.yaml").write_text(marker, encoding="utf-8")
        self.clones.append((name, {"host": "local", "path": str(folder)}))
        hub = self.hubs.add(folder, slug or f"example-lab/{name}")
        if project:
            for p in self.projects:
                if p.name == project:
                    p.repos = (*p.repos, cp.RepoRef(name=name))
                    break
            else:
                self.projects.append(cp.CertProject(
                    name=project, lab="x", lead="@pi", members=("@pi", "@tim"),
                    sensitivity=sensitivity, repos=(cp.RepoRef(name=name),)))
        return folder, hub

    def client(self) -> TestClient:
        app = FastAPI()
        qp.register(app, lambda: list(self.clones), runner=self.hubs,
                    clock=lambda: self.clock[0])
        return TestClient(app)


@pytest.fixture()
def world(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("MURMURENT_LAB_MGMT_REPO", str(tmp_path / "lab-mgmt"))
    return World(tmp_path, monkeypatch)


def only(body: dict) -> dict:
    (project,) = body["projects"]
    (entry,) = project["repos"]
    return entry


def fill(hub: FakeHub) -> None:
    """One issue in every place the queue has, and some outside it."""
    hub.add(1, title="Add a QC table")
    hub.stamp(1)
    hub.add(2, title="Plot the batch effect", labels=(q.LABEL_CLAIMED,))
    hub.stamp(2)
    hub.claim(2, 190, login="bob")
    hub.add(3, title="Tidy the loader", labels=(q.LABEL_REVIEW,))
    hub.stamp(3)
    hub.result(3, 50)
    hub.add(4, title="Rename the columns", labels=(q.LABEL_PERSON,))
    hub.stamp(4)
    hub.result(4, 60, result=q.RESULT_PERSON)
    hub.add(5, title="An outsider's words, never stamped")
    hub.add(6, title="Not in the queue", labels=())
    hub.add(7, title="Not in the queue either", labels=())
    hub.add(8, title="A pull request", labels=(), pull_request=True)


# ---- the panel's answer -------------------------------------------------------------------

def test_on_shows_the_decision_and_the_issues_as_status_and_list_do(world):
    folder, hub = world.repo("alpha_code")
    fill(hub)
    q.write_record(folder, {"number": 3, "pull_request":
                            "https://github.com/example-lab/alpha_code/pull/57"})
    body = world.client().get("/api/queue/panel").json()
    (project,) = body["projects"]
    assert project["project"] == "alpha_project" and project["listed"] is True
    assert project["protected"] is False
    (e,) = project["repos"]
    assert e["state"] == "run" and e["run"] is True and e["switch"] is True
    assert e["stops"] == [] and any("sensitivity standard" in r for r in e["reasons"])
    assert e["github"] == {"owner": "example-lab", "name": "alpha_code"}
    assert e["asked_github"] is True and e["from_cache"] is False and e["error"] == ""

    (ready,) = e["ready"]
    # the note queue list prints beside a stamp the roster could not confirm
    assert ready.pop("note").endswith("accepted on GitHub's write permission alone")
    assert ready == {"number": 1, "title": "Add a QC table", "pick": "murmurent queue pick 1"}
    (claimed,) = e["claimed"]
    assert claimed["number"] == 2 and claimed["holder"] == "bob" and claimed["mine"] is False
    assert claimed["until"] == q.short_when(hub_time(190 + 240))
    (submitted,) = e["submitted"]
    assert submitted["number"] == 3 and submitted["pull"] == 57
    (person,) = e["needs_person"]
    assert person["number"] == 4 and "question" in person["reason"]
    # seven open issues that are not pull requests, four of them in the queue
    assert e["waiting"] == 3 and e["not_ready"] == 1
    # an issue nobody stamped is counted, and its title is never sent
    assert "outsider" not in json.dumps(body)
    assert hubs_writes(world) == []


def hub_time(minutes: float):
    from .issue_queue_fake import at
    return at(minutes)


def hubs_writes(world: World) -> list[list[str]]:
    return [c for c in world.hubs.gh() if "--method" in c]


def test_this_accounts_own_claim_is_marked(world):
    _, hub = world.repo("alpha_code")
    hub.add(2, labels=(q.LABEL_CLAIMED,))
    hub.stamp(2)
    hub.claim(2, 190, login="tim")           # the account gh is signed in as
    (claimed,) = only(world.client().get("/api/queue/panel").json())["claimed"]
    assert claimed["holder"] == "tim" and claimed["mine"] is True


def test_the_pull_request_number_comes_only_from_this_computers_record(world):
    folder, hub = world.repo("alpha_code")
    for number, address in ((3, ""), (4, "https://github.com/someone-else/alpha_code/pull/9"),
                            (5, "https://evil.example/example-lab/alpha_code/pull/9"),
                            (6, "https://github.com/example-lab/alpha_code/pull/9/files")):
        hub.add(number, labels=(q.LABEL_REVIEW,))
        hub.stamp(number)
        hub.result(number, 50 + number, claim_id=f"c{number}")
        if address:
            q.write_record(folder, {"number": number, "pull_request": address})
    e = only(world.client().get("/api/queue/panel").json())
    assert [c["pull"] for c in e["submitted"]] == [None, None, None, None]


def test_off_in_this_copy_asks_github_nothing(world):
    world.repo("alpha_code", marker=OFF)
    e = only(world.client().get("/api/queue/panel").json())
    assert e["state"] == "off" and e["switch"] is False and e["run"] is False
    assert e["asked_github"] is False and e["waiting"] is None
    assert e["stops"][0].startswith("off in this copy") and "GitHub was not asked" in e["stops"][0]
    assert e["ready"] == e["claimed"] == e["submitted"] == []
    assert world.hubs.gh() == []


def test_stopped_lists_every_reason_and_still_shows_the_issues(world):
    _, hub = world.repo("alpha_code")
    fill(hub)
    hub.rules = []                             # no rule makes a second person look
    e = only(world.client().get("/api/queue/panel").json())
    assert e["state"] == "stopped" and e["run"] is False and e["switch"] is True
    assert any("no rule that requires a pull request" in s for s in e["stops"])
    assert [c["number"] for c in e["ready"]] == [1]       # as queue list shows them


def test_on_here_but_off_on_the_default_branch_stops_and_reads_no_issue(world):
    _, hub = world.repo("alpha_code")
    fill(hub)
    hub.files[".murmurent.yaml"] = "murmurent: 1\n"
    e = only(world.client().get("/api/queue/panel").json())
    assert e["state"] == "stopped" and e["switch"] is True
    assert e["stops"][0].startswith("off:") and "This copy says on" in e["stops"][0]
    assert e["ready"] == [] and e["waiting"] is None
    assert not any("/issues" in " ".join(c) for c in world.hubs.gh())


@pytest.mark.parametrize("tier", ["protected", "clinical"])
def test_a_protected_project_is_named_with_its_reason_and_nothing_else(world, tier):
    world.repo("patient_code", project="patient_project", sensitivity=tier)
    body = world.client().get("/api/queue/panel").json()
    (project,) = body["projects"]
    assert project["project"] == "patient_project" and project["protected"] is True
    assert "never runs on protected work" in project["reason"]
    (e,) = project["repos"]
    assert set(e) == {"repo", "state", "reason"} and e["state"] == "protected"
    assert world.hubs.gh() == []


def test_a_repository_its_own_marker_calls_protected_is_not_asked_about(world):
    world.repo("loose_code", marker=ON + "sensitivity: protected\n", project=None)
    (project,) = world.client().get("/api/queue/panel").json()["projects"]
    assert project["project"] == "loose_code" and project["listed"] is False
    assert project["repos"][0]["state"] == "protected"
    assert world.hubs.gh() == []


def test_records_that_cannot_be_read_stop_the_queue_before_github(world, monkeypatch):
    world.repo("alpha_code")

    def broken(env=None):
        raise q.QueueError("the project record x.md could not be read (ValueError), so the "
                           "repository's sensitivity is unknown")
    monkeypatch.setattr(q, "_records", broken)
    e = only(world.client().get("/api/queue/panel").json())
    assert e["state"] == "stopped" and "sensitivity is unknown" in e["stops"][0]
    assert world.hubs.gh() == []


def test_a_clone_whose_origin_is_not_github_is_stopped_and_not_asked_about(world):
    _, hub = world.repo("alpha_code")
    hub.remote_url = "https://evil.example/github.com/example-lab/alpha_code.git"
    e = only(world.client().get("/api/queue/panel").json())
    assert e["state"] == "stopped" and e["github"] is None
    assert "not one repository on GitHub" in e["stops"][0]
    assert world.hubs.gh() == []


def test_github_that_cannot_be_read_is_an_error_for_that_repository_only(world):
    _, broken = world.repo("alpha_code")
    broken.no_gh = True
    _, fine = world.repo("beta_code", project="beta_project")
    fine.add(1)
    fine.stamp(1)
    r = world.client().get("/api/queue/panel")
    assert r.status_code == 200
    alpha, beta = r.json()["projects"]
    e = alpha["repos"][0]
    assert e["state"] == "error" and "GitHub could not be asked" in e["error"]
    assert e["ready"] == [] and e["run"] is False
    assert beta["repos"][0]["state"] == "run" and len(beta["repos"][0]["ready"]) == 1


def test_issues_that_cannot_be_read_keep_the_decision_and_say_so(world):
    _, hub = world.repo("alpha_code")
    hub.fail["issues?state=open"] = "gh: Server Error (HTTP 502)"
    e = only(world.client().get("/api/queue/panel").json())
    assert e["state"] == "run" and "the issues could not be read" in e["error"]
    assert e["waiting"] is None


def test_an_unexpected_failure_in_one_repository_does_not_fail_the_request(world, monkeypatch):
    world.repo("alpha_code")
    monkeypatch.setattr(q, "decide", lambda *a, **k: 1 / 0)
    r = world.client().get("/api/queue/panel")
    e = only(r.json())
    assert r.status_code == 200 and e["state"] == "error" and "ZeroDivisionError" in e["error"]


def test_repositories_are_grouped_by_project_and_sorted(world):
    world.repo("zeta_code", marker=OFF)
    world.repo("alpha_code", marker=OFF)
    world.repo("beta_code", marker=OFF, project="beta_project")
    world.repo("loose_code", marker=OFF, project=None)
    body = world.client().get("/api/queue/panel").json()
    assert [(p["project"], p["listed"], [e["repo"] for e in p["repos"]])
            for p in body["projects"]] == [
        ("alpha_project", True, ["alpha_code", "zeta_code"]),
        ("beta_project", True, ["beta_code"]), ("loose_code", False, ["loose_code"])]
    assert body["keep_minutes"] == 15 and body["from_cache"] is False


def test_no_repository_gives_an_empty_panel(world):
    assert world.client().get("/api/queue/panel").json()["projects"] == []


# ---- the copy kept for 15 minutes ---------------------------------------------------------

def test_githubs_answer_is_kept_15_minutes_and_refresh_reads_again(world):
    _, hub = world.repo("alpha_code")
    hub.add(1)
    hub.stamp(1)
    client = world.client()
    first = client.get("/api/queue/panel").json()
    asked = len(world.hubs.gh())
    assert asked > 0 and first["from_cache"] is False

    world.clock[0] += 899
    again = client.get("/api/queue/panel").json()
    assert len(world.hubs.gh()) == asked                  # nothing new was asked
    assert again["from_cache"] is True and only(again)["from_cache"] is True
    assert only(again)["read_at"] == only(first)["read_at"]
    assert only(again)["ready"] == only(first)["ready"]

    fresh = client.get("/api/queue/panel?refresh=true").json()
    assert len(world.hubs.gh()) == 2 * asked and fresh["from_cache"] is False

    world.clock[0] += 901
    client.get("/api/queue/panel")
    assert len(world.hubs.gh()) == 3 * asked              # the kept copy ran out


def test_the_switch_is_read_on_every_request_not_from_the_kept_copy(world):
    folder, hub = world.repo("alpha_code")
    hub.add(1)
    hub.stamp(1)
    client = world.client()
    assert only(client.get("/api/queue/panel").json())["state"] == "run"
    asked = len(world.hubs.gh())
    (folder / ".murmurent.yaml").write_text(OFF)          # switched off by hand
    e = only(client.get("/api/queue/panel").json())
    assert e["state"] == "off" and e["ready"] == [] and len(world.hubs.gh()) == asked


# ---- the one button -----------------------------------------------------------------------

def test_the_switch_writes_one_line_and_does_nothing_else(world):
    folder, _ = world.repo("alpha_code", marker=OFF)
    client = world.client()
    r = client.post("/api/queue/switch", json={"path": str(folder), "on": True})
    assert r.status_code == 200, r.text
    assert (folder / ".murmurent.yaml").read_text() == OFF + "queue: on\n"
    note = r.json()["note"]
    assert "no work was started" in note and "only in the copy" in note
    assert "reviewed pull request" in note
    # nothing was asked of GitHub, let alone written there: no label, no comment
    assert world.hubs.gh() == []
    assert sorted(p.name for p in folder.iterdir()) == [".murmurent.yaml"]

    assert only(client.get("/api/queue/panel").json())["switch"] is True   # shows at once
    r = client.post("/api/queue/switch", json={"path": str(folder), "on": False})
    assert r.status_code == 200
    assert (folder / ".murmurent.yaml").read_text() == OFF + "queue: off\n"
    assert only(client.get("/api/queue/panel").json())["state"] == "off"


@pytest.mark.parametrize("tier", ["protected", "clinical"])
def test_the_switch_does_not_turn_the_queue_on_for_protected_work(world, tier):
    folder, _ = world.repo("patient_code", marker=OFF, project="patient_project",
                           sensitivity=tier)
    client = world.client()
    r = client.post("/api/queue/switch", json={"path": str(folder), "on": True})
    assert r.status_code == 409, r.text
    assert "not turned on from the dashboard" in r.json()["detail"]
    assert (folder / ".murmurent.yaml").read_text() == OFF          # nothing was written
    assert world.hubs.gh() == []
    # turning it off is always allowed
    r = client.post("/api/queue/switch", json={"path": str(folder), "on": False})
    assert r.status_code == 200, r.text
    assert (folder / ".murmurent.yaml").read_text() == OFF + "queue: off\n"


def test_the_switch_does_not_turn_the_queue_on_when_the_records_cannot_be_read(
        world, monkeypatch):
    folder, _ = world.repo("alpha_code", marker=OFF)

    def broken(env=None):
        raise q.QueueError("the project record x.md could not be read (ValueError), so the "
                           "repository's sensitivity is unknown")
    monkeypatch.setattr(q, "_records", broken)
    r = world.client().post("/api/queue/switch", json={"path": str(folder), "on": True})
    assert r.status_code == 409, r.text
    assert "sensitivity is unknown" in r.json()["detail"]
    assert (folder / ".murmurent.yaml").read_text() == OFF


def test_the_switch_drops_the_kept_copy_for_that_repository(world):
    folder, hub = world.repo("alpha_code")
    client = world.client()
    client.get("/api/queue/panel")
    asked = len(world.hubs.gh())
    client.post("/api/queue/switch", json={"path": str(folder), "on": True})
    assert only(client.get("/api/queue/panel").json())["from_cache"] is False
    assert len(world.hubs.gh()) == 2 * asked


def test_the_switch_refuses_what_the_watch_switch_refuses(world):
    folder, _ = world.repo("alpha_code", marker=OFF)
    elsewhere = world.tmp / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / ".murmurent.yaml").write_text("murmurent: 1\n")
    client = world.client()
    payload = {"path": str(folder), "on": True}

    r = client.post("/api/queue/switch", json=payload, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    r = client.post("/api/queue/switch", content=json.dumps(payload),
                    headers={"Content-Type": "text/plain"})
    assert r.status_code in (403, 422)
    r = client.post("/api/queue/switch", data=payload)             # a plain form post
    assert r.status_code in (403, 422)
    assert (folder / ".murmurent.yaml").read_text() == OFF

    # only a repository the inventory lists on this computer
    for path in (str(elsewhere), str(folder) + "/", str(folder / ".."), ""):
        r = client.post("/api/queue/switch", json={"path": path, "on": True})
        assert r.status_code == 404, path
    assert (elsewhere / ".murmurent.yaml").read_text() == "murmurent: 1\n"
    assert (folder / ".murmurent.yaml").read_text() == OFF

    r = client.post("/api/queue/switch", json=payload, headers={"Origin": "http://testserver"})
    assert r.status_code == 200
    assert world.hubs.gh() == []


def test_the_switch_does_not_write_through_a_link_or_a_broken_file(world):
    folder, _ = world.repo("alpha_code", marker=OFF)
    target = world.tmp / "settings.json"
    target.write_text('{"murmurent": 1}')
    (folder / ".murmurent.yaml").unlink()
    (folder / ".murmurent.yaml").symlink_to(target)
    client = world.client()
    r = client.post("/api/queue/switch", json={"path": str(folder), "on": True})
    assert r.status_code == 404 and target.read_text() == '{"murmurent": 1}'

    (folder / ".murmurent.yaml").unlink()
    (folder / ".murmurent.yaml").write_text('murmurent: 1\n"queue": off\n')
    r = client.post("/api/queue/switch", json={"path": str(folder), "on": True})
    assert r.status_code == 409 and "by hand" in r.json()["detail"]
    assert (folder / ".murmurent.yaml").read_text() == 'murmurent: 1\n"queue": off\n'


def test_the_panel_has_no_route_that_marks_takes_or_submits(world):
    world.repo("alpha_code")
    routes = {(m, r.path) for r in world.client().app.routes for m in getattr(r, "methods", ())
              if r.path.startswith("/api/queue")}
    assert routes == {("GET", "/api/queue/panel"), ("POST", "/api/queue/switch")}


# ---- words that came from GitHub ----------------------------------------------------------

HOSTILE = [
    "<b>bold</b> <img src=x onerror=alert(1)>",
    "<script>fetch('https://evil.example/steal')</script> fix the table",
    "fix\x1b[2J the\x07 table\x00",
    "fix\u200b the\u202e table\ufeff\U000e0041",
    "A" * 5000,
    "see https://evil.example/x?y=1 and www.evil.example now",
    "mail me at someone@evil.example or open evil.example:8080",
    "line one\nline two\ttabbed",
]


@pytest.mark.parametrize("title", HOSTILE)
def test_a_hostile_title_arrives_cleaned_and_cut(world, title):
    _, hub = world.repo("alpha_code")
    hub.add(1, title=title)
    hub.stamp(1)                      # a member with write permission stamped it as it is
    r = world.client().get("/api/queue/panel")
    (card,) = only(r.json())["ready"]
    shown = card["title"]
    assert shown == qp.clean_title(title)
    assert 0 < len(shown) <= qp.TITLE_MAX
    # nothing that could open a tag, and no HTML entity for the reader to see as letters
    assert not re.search(r"<[A-Za-z/!?]", shown) and "&lt;" not in shown
    assert "\n" not in shown and "\t" not in shown
    assert not any(qt.unseen(ch) for ch in shown)
    assert "evil" not in shown and "://" not in shown and "@" not in shown
    # no address taken from GitHub's answer is sent at all; the page builds its own links
    assert "://" not in r.text and "html_url" not in r.text


@pytest.mark.parametrize("title, shown", [
    ("Drop samples with counts < 5", "Drop samples with counts < 5"),
    ("Compare a <-> b", "Compare a <-> b"),
    ("Use R&D budget table", "Use R&D budget table"),
    ("Show <b>bold", "Show \u2039b>bold"),
])
def test_a_less_than_sign_reads_as_written_unless_it_could_open_a_tag(title, shown):
    assert qp.clean_title(title) == shown


def test_the_kept_copy_is_dropped_when_the_records_change(world):
    folder, hub = world.repo("alpha_code")
    fill(hub)
    client = world.client()
    assert only(client.get("/api/queue/panel").json())["state"] == "run"
    asked = len(world.hubs.gh())
    world.clock[0] += 60
    assert only(client.get("/api/queue/panel").json())["from_cache"] is True
    assert len(world.hubs.gh()) == asked                       # the kept copy, no call
    world.projects[0].sensitivity = "restricted"               # and nobody allowed the queue
    e = only(client.get("/api/queue/panel").json())
    assert e["state"] == "stopped" and e["run"] is False and e["from_cache"] is False


def test_refresh_reads_again_only_for_the_dashboards_own_page_and_not_at_once(world):
    folder, hub = world.repo("alpha_code")
    fill(hub)
    client = world.client()
    client.get("/api/queue/panel")
    asked = len(world.hubs.gh())
    for _ in range(5):                                          # at once: the copy just read
        client.get("/api/queue/panel?refresh=true")
    assert len(world.hubs.gh()) == asked
    world.clock[0] += qp.REREAD_FLOOR + 1
    for _ in range(5):                                          # a page on another site
        client.get("/api/queue/panel?refresh=true", headers={"Sec-Fetch-Site": "cross-site"})
    assert len(world.hubs.gh()) == asked
    client.get("/api/queue/panel?refresh=true", headers={"Sec-Fetch-Site": "same-origin"})
    assert len(world.hubs.gh()) > asked


def test_a_protected_project_is_found_by_an_older_form_of_the_clones_origin(world):
    folder, hub = world.repo("local_folder_name", marker=OFF, project=None,
                             slug="example-lab/patient_code")
    hub.remote_url = "https://someone@github.com/example-lab/patient_code.git"
    world.projects.append(cp.CertProject(
        name="patient_project", lab="x", lead="@pi", members=("@pi",), sensitivity="protected",
        repos=(cp.RepoRef(name="code",
                          remote_url="https://github.com/example-lab/patient_code"),)))
    client = world.client()
    (project,) = client.get("/api/queue/panel").json()["projects"]
    assert project["project"] == "patient_project" and project["repos"][0]["state"] == "protected"
    r = client.post("/api/queue/switch", json={"path": str(folder), "on": True})
    assert r.status_code == 409 and (folder / ".murmurent.yaml").read_text() == OFF
    assert world.hubs.gh() == []


@pytest.mark.parametrize("pasted", [
    "https://github.com/example-lab/patient_code/tree/main",
    "https://github.com/example-lab/patient_code/pull/12",
    "https://github.com/example-lab/patient_code?tab=readme-ov-file",
    "https://github.com/example-lab/patient_code#readme",
    "<https://github.com/example-lab/patient_code>",
    "[code](https://github.com/example-lab/patient_code)",
    "https://github.com/example-lab/patient_code.git,",
    "origin git@github.com:example-lab/patient_code.git (push)",
    "https://github.com/example-lab/patient_code\u200b",
])
def test_a_protected_project_is_found_by_an_address_pasted_into_its_record(world, pasted):
    """The record gives the address as a person pastes it from a browser or a
    terminal. The panel names the project as protected, play is refused and
    GitHub is not asked."""
    folder, _ = world.repo("local_folder_name", marker=OFF, project=None,
                           slug="example-lab/patient_code")
    world.projects.append(cp.CertProject(
        name="patient_project", lab="x", lead="@pi", members=("@pi",), sensitivity="protected",
        repos=(cp.RepoRef(name="code", remote_url=pasted),)))
    client = world.client()
    (project,) = client.get("/api/queue/panel").json()["projects"]
    assert project["project"] == "patient_project" and project["repos"][0]["state"] == "protected"
    r = client.post("/api/queue/switch", json={"path": str(folder), "on": True})
    assert r.status_code == 409 and (folder / ".murmurent.yaml").read_text() == OFF
    assert world.hubs.gh() == []


def test_the_switch_answers_409_for_a_file_that_is_not_utf8(world):
    folder, _ = world.repo("alpha_code", marker=OFF)
    (folder / ".murmurent.yaml").write_bytes(b"# caf\xe9\nsensitivity: standard\n")
    before = (folder / ".murmurent.yaml").read_bytes()
    for on in (True, False):
        r = world.client().post("/api/queue/switch", json={"path": str(folder), "on": on})
        assert r.status_code == 409, r.text
    assert (folder / ".murmurent.yaml").read_bytes() == before


def test_the_switch_keeps_windows_line_ends(world):
    folder, _ = world.repo("alpha_code", marker=OFF)
    (folder / ".murmurent.yaml").write_bytes(b"sensitivity: standard\r\nqueue: off\r\nname: x\r\n")
    r = world.client().post("/api/queue/switch", json={"path": str(folder), "on": True})
    assert r.status_code == 200, r.text
    assert (folder / ".murmurent.yaml").read_bytes() == (
        b"sensitivity: standard\r\nqueue: on\r\nname: x\r\n")


def test_clean_title_keeps_an_ordinary_title_and_marks_what_it_took_out():
    assert qp.clean_title("Add a QC table") == "Add a QC table"
    assert qp.clean_title("  Add   a\r\nQC table ") == "Add a QC table"
    assert qp.clean_title("see https://example.org/x now") == "see [removed] now"
    assert qp.clean_title(None) == ""
    assert len(qp.clean_title("word " * 2000)) <= qp.TITLE_MAX
    assert qp.clean_title("x" * 500).endswith("…")


def test_clean_reason_shows_what_cannot_be_seen_and_is_cut():
    assert qp.clean_reason("gh failed:\x1b[31m no\n route") == "gh failed:<U+001B>[31m no route"
    assert len(qp.clean_reason("r" * 5000)) == qp.REASON_MAX


def test_a_reason_quoting_gh_is_cleaned(world):
    _, hub = world.repo("alpha_code")
    hub.fail["repos/example-lab/alpha_code"] = "gh: \x1b[2Jnope\u202e " + "x" * 2000
    e = only(world.client().get("/api/queue/panel").json())
    assert e["state"] == "error" and "<U+001B>" in e["error"] and "\x1b" not in e["error"]
    assert len(e["error"]) <= qp.REASON_MAX


def test_list_queue_counts_every_open_issue(world):
    _, hub = world.repo("alpha_code")
    fill(hub)
    listing = q.list_queue("example-lab", "alpha_code", now=hub_time(200), runner=hub)
    assert listing.open_issues == 7 and len(listing.issues) == 5


# ---- inside the real dashboard ------------------------------------------------------------

@pytest.fixture()
def dashboard(tmp_path, monkeypatch):
    """The real app, with one repository in its inventory whose queue is off."""
    from murmurent.core import bookworm_watch as bw
    from murmurent.core import lookout as lk
    from murmurent.core import repo_inventory as inv
    from murmurent.dashboard.server import create_app

    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("MURMURENT_LAB_MGMT_REPO", str(tmp_path / "lab-mgmt"))
    monkeypatch.setenv("MURMURENT_HOSTS_FILE", str(tmp_path / "hosts.yaml"))
    monkeypatch.delenv("MURMURENT_DASHBOARD_SECRET", raising=False)
    monkeypatch.setattr(lk, "machine_setting", lambda path=None: None)
    monkeypatch.setattr(bw, "machine_setting", lambda path=None: None)
    monkeypatch.setattr(q, "_records", lambda env=None: [])

    def never(*a, **k):
        raise AssertionError("GitHub was asked")
    monkeypatch.setattr(q, "_gh", never)
    repo = tmp_path / "alpha_code"
    repo.mkdir()
    (repo / ".murmurent.yaml").write_text(OFF)
    report = tmp_path / "report.yaml"
    report.write_text(yaml.safe_dump({"rows": [{"name": "alpha_code", "clones": [
        {"host": "local", "path": str(repo), "is_murmurent_ready": True}]}]}))
    monkeypatch.setattr(inv, "latest_report_path", lambda: report)
    return TestClient(create_app()), repo


def test_the_routes_are_gated_like_the_watch_routes(dashboard, monkeypatch):
    client, repo = dashboard
    monkeypatch.setenv("MURMURENT_DASHBOARD_SECRET", "a-test-secret")
    queue = client.post("/api/queue/switch", json={"path": str(repo), "on": True})
    watch = client.post("/api/watch/switch",
                        json={"path": str(repo), "agent": "lookout", "on": False})
    assert queue.status_code == watch.status_code == 401
    assert (repo / ".murmurent.yaml").read_text() == OFF
    # reading is gated the same way for both panels
    assert (client.get("/api/queue/panel").status_code
            == client.get("/api/watch/panel").status_code == 200)

    # with a session, the queue's switch still makes the check of the watch's switch
    from murmurent.dashboard import auth
    client.cookies.set(auth.COOKIE_NAME, auth.mint_token("pi", "pi", "a-test-secret"))
    r = client.post("/api/queue/switch", json={"path": str(repo), "on": True},
                    headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    r = client.post("/api/queue/switch", json={"path": str(repo), "on": True})
    assert r.status_code == 200


def test_both_switches_share_one_check():
    from murmurent.dashboard.auth import from_own_page

    def ask(**headers):
        return from_own_page(SimpleNamespace(headers=headers))
    assert ask(**{"content-type": "application/json", "host": "127.0.0.1:8770"})
    assert ask(**{"content-type": "application/json; charset=utf-8", "host": "h:1",
                  "origin": "http://h:1"})
    assert not ask(**{"content-type": "application/json", "host": "h:1",
                      "origin": "https://evil.example"})
    assert not ask(**{"content-type": "text/plain", "host": "h:1"})
    assert not ask(host="h:1")
    server = (ROOT / "src" / "murmurent" / "dashboard" / "server.py").read_text()
    assert server.count("from_own_page(request)") == 1          # the watch switch
    assert "from_own_page(request)" in (
        ROOT / "src" / "murmurent" / "dashboard" / "queue_panel.py").read_text()


# ---- the page: its file read as text, and served by the real dashboard -------------------

JSX = (PAGES / "hifi-queue.jsx").read_text(encoding="utf-8")


def test_the_dashboard_serves_the_panel_its_file_and_its_script_tag(dashboard):
    client, repo = dashboard
    e = only(client.get("/api/queue/panel").json())
    assert e["repo"] == "alpha_code" and e["state"] == "off" and e["path"] == str(repo)

    served = client.get("/hifi-queue.jsx")
    assert served.status_code == 200 and "window.QueuePanel = QueuePanel" in served.text
    assert served.headers["cache-control"] == client.get("/hifi-app.jsx").headers["cache-control"]
    assert served.headers["content-type"] == client.get("/hifi-app.jsx").headers["content-type"]

    page = client.get("/dashboard").text
    order = [page.index(f'src="{name}"') for name in
             ("hifi-data.jsx", "hifi-notebook.jsx", "hifi-queue.jsx", "hifi-app.jsx")]
    assert order == sorted(order)

    r = client.post("/api/queue/switch", json={"path": str(repo), "on": True})
    assert r.status_code == 200 and (repo / ".murmurent.yaml").read_text() == OFF + "queue: on\n"


def test_the_page_is_wired_in_three_places():
    html = (PAGES / "Murmurent Dashboard Hi-Fi.html").read_text(encoding="utf-8")
    tags = re.findall(r'<script type="text/babel" src="([^"]+)"></script>', html)
    # in this order, whatever other panel's file sits among them
    ours = ["hifi-data.jsx", "hifi-notebook.jsx", "hifi-queue.jsx", "hifi-app.jsx"]
    assert [tag for tag in tags if tag in ours] == ours and tags[-1] == "hifi-app.jsx"

    server = (ROOT / "src" / "murmurent" / "dashboard" / "server.py").read_text()
    assert '_register_static_alias(app, "hifi-queue.jsx", STATIC_DIR / "hifi-queue.jsx")' in server
    assert 'for asset in ("hifi-data.jsx", "hifi-notebook.jsx", "hifi-app.jsx"):' in server
    assert server.count("_register_queue_panel(app, _local_ready_clones)") == 1

    app = (PAGES / "hifi-app.jsx").read_text(encoding="utf-8")
    launcher = '<CCLaunchBar span="c-12" />'
    assert app.count(launcher) == 1 and app.count('<QueuePanel span="c-12" />') == 1
    after = app[app.index(launcher) + len(launcher):]
    assert re.search(r"<([A-Z]\w*)", after).group(1) == "QueuePanel"
    # the page still opens when the panel's file did not load
    assert 'typeof QueuePanel !== "undefined"' in app
    assert "window.QueuePanel = QueuePanel;" in JSX


def test_the_page_is_packaged_with_the_other_dashboard_files():
    assert '"docs/designer_dashboard" = "murmurent/commons/dashboard"' in (
        ROOT / "pyproject.toml").read_text()


def test_the_page_shows_text_only_and_builds_its_own_links():
    for word in ("dangerouslySetInnerHTML", "innerHTML", "outerHTML", "insertAdjacentHTML",
                 "document.write", "eval(", "new Function", "<script", "<iframe", "import("):
        assert word not in JSX, word
    addresses = re.findall(r"[A-Za-z][A-Za-z0-9+.-]*://[^\s\"'`)]*", JSX)
    assert addresses == ["https://github.com/"]
    assert '"//' not in JSX and "'//" not in JSX               # nor one without its scheme
    # every address the page fetches is one of its own two routes
    assert sorted(set(re.findall(r'fetch\("([^"]+)"', JSX))) == [
        "/api/queue/panel", "/api/queue/switch"]
    assert "html_url" not in JSX and ".url" not in JSX


def test_the_page_says_what_the_button_is_and_shows_commands_as_text():
    flat = " ".join(JSX.split())
    assert "Turning the queue on starts no work." in flat
    assert '{on ? "Turn off" : "Turn on"}' in flat
    assert not re.search(r"\b(play|pause)\b", flat, re.I)      # they read as "start work"
    assert "murmurent queue ready {\"<n>\"}" in flat          # shown, never run
    assert "{c.pick}" in flat
    assert "prefers-reduced-motion: reduce" in flat and "animation: none" in flat
    assert "@keyframes" in flat and "setInterval" not in flat and "requestAnimationFrame" not in flat


def test_the_page_clashes_with_no_name_in_the_main_file_and_is_balanced():
    assert JSX.lstrip().startswith("/*") and "Purpose:" in JSX and "Author:" in JSX
    body = JSX[JSX.index("(function () {"):]
    assert body.rstrip().endswith("})();")                     # every name stays inside
    # a rough check only, not a parse: each kind of bracket closes as often as it opens
    for opened, closed in ("()", "[]", "{}"):
        assert JSX.count(opened) == JSX.count(closed), opened


# ---- one repository, several folders --------------------------------------------------------

def _copies(world, *markers, name="alpha_code"):
    """The same repository in several folders; the first is a linked working folder."""
    out = []
    for i, marker in enumerate(markers):
        folder, _ = world.repo(name if i == 1 else f"copy_{i}", marker=marker,
                               slug=f"example-lab/{name}", project=None)
        if i != 1:
            (folder / ".git").write_text("gitdir: elsewhere\n")
        else:
            (folder / ".git").mkdir()
        out.append(folder)
    return out


def test_a_repository_with_several_copies_is_listed_once(world):
    linked, full, third = _copies(world, OFF, OFF, ON)
    e = only(world.client().get("/api/queue/panel").json())
    assert (e["repo"], e["path"], e["state"]) == ("alpha_code", str(full), "off")
    assert sorted(e["other_copies"], key=lambda c: c["path"]) == [
        {"path": str(linked), "on": False}, {"path": str(third), "on": True}]
    assert world.hubs.gh() == []                       # the other copies ask GitHub nothing


def test_two_repositories_with_one_name_stay_apart(world):
    world.repo("a", marker=OFF, slug="lab-one/code", project=None)
    world.repo("b", marker=OFF, slug="lab-two/code", project=None)
    projects = world.client().get("/api/queue/panel").json()["projects"]
    assert sorted(p["repos"][0]["repo"] for p in projects) == ["a", "b"]


def test_one_protected_copy_makes_the_repository_protected(world):
    _copies(world, OFF, OFF, OFF + "sensitivity: protected\n")
    e = only(world.client().get("/api/queue/panel").json())
    assert e["state"] == "protected" and set(e) == {"repo", "state", "reason"}
    assert world.hubs.gh() == []


def test_an_unreadable_copy_does_not_hide_the_others(world):
    linked, full = _copies(world, OFF, OFF)
    (linked / ".murmurent.yaml").write_bytes(b"\xff\xfe\x00 not text")
    e = only(world.client().get("/api/queue/panel").json())
    assert e["path"] == str(full) and [c["path"] for c in e["other_copies"]] == [str(linked)]


def test_the_reasons_are_given_in_plain_words_and_the_queues_own_are_kept(world):
    _, hub = world.repo("alpha_code")
    hub.files[".murmurent.yaml"] = "murmurent: 1\n"
    e = only(world.client().get("/api/queue/panel").json())
    assert e["plain"][0].startswith("You turned the queue on in your copy.")
    assert e["stops"][0].startswith("off:")
    assert qp.plain_reasons([qp.OFF_REASON]) == []
    assert qp.plain_reasons(["a reason nobody foresaw"]) == ["a reason nobody foresaw"]


# ---- how the dashboard looks -----------------------------------------------------------------

@pytest.mark.parametrize("page", sorted(p.name for p in PAGES.iterdir()
                                        if p.suffix in (".html", ".jsx", ".js")
                                        and "Wireframes" not in p.name))
def test_every_page_uses_the_computers_own_font_at_a_readable_size(page):
    text = (PAGES / page).read_text(encoding="utf-8")
    for old in ("Garamond", "Courier Prime", "fonts.googleapis", "--serif", "font-smoothing"):
        assert old not in text, old
    sizes = re.findall(r"(?:font-size: *|fontSize: *)(\d+(?:\.\d+)?)(?!\w*em|\d*rem)", text)
    assert all(float(s) >= 13 for s in sizes), sorted(set(sizes))


# ---- the documents --------------------------------------------------------------------------

def test_the_design_and_the_guides_describe_the_panel():
    plan = (ROOT / "docs" / "issue_queue_plan.md").read_text(encoding="utf-8")
    guide = (ROOT / "docs" / "issue_queue.md").read_text(encoding="utf-8")
    board = (ROOT / "docs" / "dashboard.md").read_text(encoding="utf-8")
    assert "## The dashboard panel" in plan and "**Step 3: the dashboard panel. Built**" in plan
    assert "## On the dashboard" in guide and "starts no session" in " ".join(guide.split())
    assert "issue_queue.md#on-the-dashboard" in board
    section = plan[plan.index("## The dashboard panel"):plan.index("## What this does not do")]
    on_board = guide[guide.index("## On the dashboard"):]
    for text in (section, on_board[:on_board.index("\n## ", 4)], JSX):
        assert "\u2014" not in text                             # the house style: no em dash
