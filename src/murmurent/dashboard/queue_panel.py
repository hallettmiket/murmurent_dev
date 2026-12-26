"""
Purpose: The dashboard's panel for the shared issue queue. For each
         repository on this computer that is set up for murmurent it shows
         whether the queue may run there and what is in it, and it holds one
         button: the queue's own switch for a repository. The button starts
         no session, no agent and no job, and the panel never marks an issue
         ready, takes one, or posts anything to GitHub.
Author: Timothy Wu (with Claude Code)
Date: 2026-12-25
Input: The repositories the dashboard's kept inventory lists on this computer
       (handed in by ``server.py``), each one's ``.murmurent.yaml``, the lab's
       project records, and, only for a repository whose own copy turns the
       queue on, GitHub through ``gh`` (read only).
Output: Two routes on the dashboard's app. ``GET /api/queue/panel`` answers
        with the repositories grouped by project. ``POST /api/queue/switch``
        writes one line in one repository's ``.murmurent.yaml``.

Everything shown is worked out by the functions ``murmurent queue status`` and
``murmurent queue list`` use (``issue_queue.decide`` and ``list_queue``). This
file holds no second copy of their rules: it decides only when GitHub is
asked, and what is sent to the page. Design: docs/issue_queue_plan.md, "The
dashboard panel". Guide: docs/issue_queue.md, "On the dashboard".
"""

from __future__ import annotations

import datetime as _dt
import re
import time
from pathlib import Path
from typing import Any, Callable, Iterable

from fastapi import FastAPI, HTTPException, Query, Request
from pydantic import BaseModel

from ..core import issue_queue as _q
from ..core import lookout_reports as _lr
from ..core import queue_text as _qt
from ..core import repo as _repo
from ..core import sensitivity as _sens
from ..core.repo_ready import read_marker

#: How long what GitHub said about one repository is kept.
KEEP_SECONDS = 15 * 60
#: A title is cut to this many characters, a reason to that many.
TITLE_MAX = 120
REASON_MAX = 300
#: A title is cleaned from at most this many of its first characters.
_TITLE_READ = 2000
#: At most this many cards are sent for one lane; the rest are counted.
LANE_MAX = 50
#: A refresh does not read GitHub again for a repository it read less than
#: this many seconds ago, however often it is asked.
REREAD_FLOOR = 30
#: A project's or a repository's name is cut to this many characters.
NAME_MAX = 120

STATE_RUN = "run"                # the queue may run here
STATE_STOPPED = "stopped"        # switched on in this copy, and something stops it
STATE_OFF = "off"                # switched off in this copy; GitHub was not asked
STATE_PROTECTED = "protected"    # protected work: named, and nothing else
STATE_ERROR = "error"            # GitHub, or the repository, could not be read

OFF_REASON = ("off in this copy: its .murmurent.yaml does not turn the queue on. GitHub was "
              "not asked. The setting that counts is the one on the default branch, so pull "
              "first if this copy may be behind")
SWITCH_NOTE = ("This is saved only in the copy of the repository on this computer, and no work was "
               "started. To make it count for everyone, commit .murmurent.yaml and have the change "
               "merged through a reviewed pull request.")
LABELS_NOTE = (" The first time, also type murmurent queue on in a terminal in that folder: it makes "
               "the labels the queue needs on GitHub.")

#: The queue's own reasons, in plain words for the page: the first line whose
#: words all stand in a reason is shown instead of it. The reason as written
#: stays one click away, under "Technical details".
_PLAIN: tuple[tuple[tuple[str, ...], str], ...] = (
    (("off in this copy",), ""),       # the word "Off" beside the button says it
    (("off:", "This copy says on"),
     "You turned the queue on in your copy. It starts to work once that change is merged into the "
     "main version on GitHub."),
    (("off:",), "The queue is off in the main version on GitHub."),
    (("the default branch", "has no .murmurent.yaml"),
     "The main version on GitHub is not set up for murmurent yet."),
    (("Nothing would make a second person look",),
     "GitHub must first be set to require a review before anything is merged here. That rule is "
     "missing, or could not be read."),
    (("gh is not signed in",), "This computer is not signed in to GitHub."),
    (("no write permission",), "Your GitHub account is not allowed to change this repository."),
    (("GitHub could not be asked",), "GitHub could not be reached."),
    (("not one repository on GitHub",), "This folder is not linked to one repository on GitHub."),
    (("the repository is public and its work is restricted",),
     "The repository is public but its work is restricted, so the queue does not run here."),
    (("sensitivity restricted",),
     "This is restricted work. The project's lead or the PI must allow the queue here first."),
    (("sensitivity is unknown",),
     "The lab's records could not be read, so murmurent cannot tell whether this is protected work."),
)

#: The address ``submit`` saved in this computer's own record of an issue.
_PULL = re.compile(r"https://github\.com/([A-Za-z0-9-]+)/([A-Za-z0-9._-]+)/pull/(\d{1,9})")

Clones = Callable[[], Iterable[tuple[str, dict]]]


class QueueSwitchBody(BaseModel):
    """JSON body for ``POST /api/queue/switch``."""
    path: str
    on: bool


# ---- what is sent to the page -------------------------------------------------------------

def _cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def clean_title(text: object) -> str:
    """An issue's title made fit to show: one line of at most
    :data:`TITLE_MAX` characters. It was written by someone else, perhaps
    someone outside the project, so it goes through the queue's own
    ``queue_text.scrub``: characters nobody can see are dropped; a word that
    holds a web address, a path or an ``@`` becomes ``[removed]``. A ``<``
    stays as written unless it could open a tag, where it becomes a
    look-alike. The page links to the issue, where the title stands in
    full."""
    raw = _qt.normalise(text)[:_TITLE_READ]
    shown = " ".join(_qt.scrub(raw, local={}, limit=10 * _TITLE_READ).split())
    # ``scrub`` writes ``<`` as ``&lt;`` for text that goes into a pull
    # request. The page shows a title as text, never as HTML, so a reader
    # would see the letters "&lt;". The sign is put back where it cannot
    # open a tag ("counts < 5", "a <-> b"); where it could ("<img"), it
    # becomes the look-alike "‹", so no entity and no tag is ever sent.
    shown = re.sub(r"&lt;(?=[A-Za-z/!?])", "\u2039", shown).replace("&lt;", "<")
    return _cut(shown, TITLE_MAX)


def clean_name(text: object) -> str:
    """A project's or a repository's name on one line of at most
    :data:`NAME_MAX` characters, with every character nobody can see shown as
    its number. Names come from the lab's records and from folders on this
    computer, not from GitHub, and are cleaned all the same."""
    return _cut(" ".join(_qt.plain(text).split()), NAME_MAX)


def clean_reason(text: object) -> str:
    """A reason or a note on one line of at most :data:`REASON_MAX`
    characters, with every character nobody can see shown as its number. Most
    are the queue's own words, but one can quote what ``gh`` printed."""
    return _cut(" ".join(_qt.plain(text).split()), REASON_MAX)


def plain_reasons(stops: Iterable[str]) -> list[str]:
    """The reasons the queue does not run, in plain words and each once. A
    reason :data:`_PLAIN` does not know is shown as it is written."""
    out: list[str] = []
    for stop in stops:
        said = next((words for keys, words in _PLAIN if all(k in stop for k in keys)), stop)
        if said and said not in out:
            out.append(said)
    return out


def _own_pull(repo: Path, number: int, owner: str, name: str) -> int | None:
    """The number of the draft pull request for an issue, when this computer
    submitted it and so holds the address in its own record. The address
    itself is never sent, and it counts only when it is a pull request of
    this same repository."""
    record = _q.read_record(repo, number) or {}
    found = _PULL.fullmatch(str(record.get("pull_request") or ""))
    if found and f"{found.group(1)}/{found.group(2)}".casefold() == f"{owner}/{name}".casefold():
        return int(found.group(3))
    return None


def _lanes(listing: _q.Listing, login: str, repo: Path, owner: str, name: str) -> dict[str, Any]:
    """The issues of one repository as ``queue list`` worked them out, as
    plain values for the page. An issue with no valid stamp is counted and
    never shown: its title is an outsider's text."""
    ready, claimed, submitted, person = [], [], [], []
    for issue in listing.issues:
        card: dict[str, Any] = {"number": int(issue.number), "title": clean_title(issue.title)}
        if issue.state == _q.STATE_READY:
            card["pick"] = f"murmurent queue pick {int(issue.number)}"
            card["note"] = (clean_reason(f"{issue.stamp_note}; accepted on GitHub's write "
                                         "permission alone") if issue.stamp_note else "")
            ready.append(card)
        elif issue.state == _q.STATE_CLAIMED and issue.claim is not None:
            card["holder"] = _q.clean_word(issue.claim.login)
            card["mine"] = bool(login) and issue.claim.login.casefold() == login.casefold()
            card["until"] = _q.short_when(issue.claim.expires_at)
            card["reason"] = clean_reason(issue.reason)
            claimed.append(card)
        elif issue.state == _q.STATE_REVIEW:
            card["pull"] = _own_pull(repo, int(issue.number), owner, name)
            card["reason"] = clean_reason(issue.reason)
            submitted.append(card)
        elif issue.state == _q.STATE_PERSON:
            card["reason"] = clean_reason(issue.reason)
            person.append(card)
    in_queue = len(ready) + len(claimed) + len(submitted) + len(person)
    notes = [clean_reason(n) for n in listing.notes]
    out_of_step = sum(1 for i in listing.issues if not i.labels_in_step)
    if out_of_step:
        notes.append(f"{out_of_step} issue(s) carry labels that are out of step with their "
                     "comments; the next queue command that changes them sets them right")
    lanes = {"ready": ready, "claimed": claimed, "submitted": submitted, "needs_person": person}
    more = sum(max(0, len(cards) - LANE_MAX) for cards in lanes.values())
    return {**{key: cards[:LANE_MAX] for key, cards in lanes.items()}, "more": more,
            "not_ready": len(listing.in_state(_q.STATE_NOT_READY)),
            "waiting": max(0, int(listing.open_issues) - in_queue), "list_notes": notes}


def _empty_lanes() -> dict[str, Any]:
    return {"ready": [], "claimed": [], "submitted": [], "needs_person": [], "more": 0,
            "not_ready": 0, "waiting": None, "list_notes": []}


# ---- one repository -----------------------------------------------------------------------

def _stamp(moment: float) -> str:
    return _dt.datetime.fromtimestamp(moment).astimezone().isoformat(timespec="seconds")


def _ask_github(repo: Path, repo_name: str, owner: str, name: str, pool: list[Any],
                runner: _q.Runner | None, moment: float) -> dict[str, Any]:
    """Everything the panel asks GitHub about one repository, in one value
    that is kept: the decision of ``queue status`` and, where it allows, the
    issues of ``queue list``. Never raises."""
    out: dict[str, Any] = {"slug": f"{owner}/{name}", "state": STATE_ERROR, "run": False,
                           "stops": [], "reasons": [], "warnings": [], "notes": [],
                           "error": "", "read_at": _stamp(moment), **_empty_lanes()}
    try:
        d = _q.decide(repo, owner, name, runner=runner, projects=pool)
    except Exception as exc:  # noqa: BLE001 - one repository never fails the request
        out["error"] = f"the queue's state could not be worked out ({exc.__class__.__name__})"
        return out
    out.update(run=d.run, stops=[clean_reason(s) for s in d.stops],
               reasons=[clean_reason(s) for s in d.reasons],
               warnings=[clean_reason(s) for s in d.warnings],
               notes=[clean_reason(s) for s in d.problems])
    if d.facts is None:
        out["error"] = out["stops"][0] if out["stops"] else "GitHub could not be read"
        return out
    out["state"] = STATE_RUN if d.run else STATE_STOPPED
    listable = (d.settings.enabled is True and d.sensitivity != "unknown"
                and not _sens.is_protected(d.sensitivity))
    if not listable:
        # Off on the default branch, or work the queue never runs on: the
        # reason is shown and GitHub is asked nothing more.
        return out
    try:
        roster = _q.load_roster(repo_name, projects=pool, github=f"{owner}/{name}")
        listing = _q.list_queue(owner, name, now=d.facts.now, roster=roster, runner=runner,
                                also=_q.recorded_numbers(repo))
        out.update(_lanes(listing, d.login, repo, owner, name))
    except _lr.ReportError as exc:
        out["error"] = clean_reason(f"the issues could not be read ({exc})")
    except Exception as exc:  # noqa: BLE001
        out["error"] = f"the issues could not be read ({exc.__class__.__name__})"
    return out


def _slugs(repo: Path, runner: _q.Runner | None) -> tuple[str, str, str, str]:
    """``(owner, name, slug for the records, why not)`` of a clone's origin.

    ``owner`` and ``name`` are set only when the origin is one of the four
    forms the queue itself fetches from (``origin_slug``); GitHub is asked
    about nothing else. The third value is for finding the project that
    lists the repository, and is read more widely, as the records' own
    reader reads an address: a clone whose origin is an older form (https
    with a user name in front, say) is still the same repository, and a
    protected project that lists it by address must still be found."""
    try:
        owner, name = _q.origin_slug(repo, runner)      # local: asks git, not GitHub
        return owner, name, f"{owner}/{name}", ""
    except _lr.ReportError as exc:
        why = clean_reason(exc)
    try:
        text = _q._git(["remote", "get-url", "--all", "origin"], repo, runner, check=False)
    except Exception:  # noqa: BLE001 - no origin, or git could not be run
        text = ""
    wide = {_q._record_slug(line) for line in str(text or "").split("\n") if line.strip()}
    loose = next(iter(wide)) if len(wide) == 1 and None not in wide else ""
    return "", "", loose or "", why


def _records() -> tuple[list[Any] | None, str]:
    """The lab's project records, read strictly, or ``None`` and why not."""
    try:
        return list(_q._records()), ""
    except _q.QueueError as exc:
        return None, str(exc)
    except Exception as exc:  # noqa: BLE001
        return None, (f"the lab records could not be read ({exc.__class__.__name__}"
                      "), so the repository's sensitivity is unknown")


def _sensitivity(repo_name: str, slug: str, marker: dict, setting: _q.Settings,
                 pool: list[Any] | None, pool_error: str) -> _q.Sensitivity:
    """How sensitive the work in one repository is, as the queue itself
    works it out, from files on this computer only. Records that cannot be
    read give ``unknown``, which the panel treats as possibly protected."""
    if pool is None:
        return _q.Sensitivity(stops=[pool_error])
    tiers = [str(marker.get("sensitivity"))] if marker.get("sensitivity") else []
    return _q.sensitivity_of(repo_name, tiers, setting, public=False, projects=pool, github=slug)


def _entry(name: str, clone: dict, pool: list[Any] | None, pool_error: str,
           kept: dict[str, tuple[float, dict]], refresh: bool, runner: _q.Runner | None,
           moment: float) -> tuple[str, bool, dict[str, Any]]:
    """``(project, listed by a project, the repository's entry)``. What is
    local is worked out here on every request; GitHub is asked only for a
    repository whose own copy turns the queue on, and at most once in
    :data:`KEEP_SECONDS` unless ``refresh``."""

    path = str(clone.get("path") or "")
    repo = Path(path)
    repo_name = _repo.repo_name(repo)
    owner, gh_name, for_records, slug_error = _slugs(repo, runner)
    slug = f"{owner}/{gh_name}" if owner else ""
    owners = (sorted(clean_name(p.name) for p in _q.owning(pool, repo_name, for_records))
              if pool else [])
    name = clean_name(name)
    project = owners[0] if owners else name

    marker = read_marker(repo) or {}
    setting = _q.parse_setting(marker.get("queue"))
    verdict = _sensitivity(repo_name, for_records, marker, setting, pool, pool_error)
    if _sens.is_protected(verdict.tier):
        reason = verdict.stops[0] if verdict.stops else "the queue never runs on protected work"
        return project, bool(owners), {"repo": name, "state": STATE_PROTECTED,
                                       "reason": clean_reason(reason)}

    entry: dict[str, Any] = {
        "repo": name, "path": path, "state": STATE_OFF, "switch": setting.enabled is True,
        "run": False, "github": {"owner": owner, "name": gh_name} if slug else None,
        "also_listed_by": owners[1:], "asked_github": False, "from_cache": False,
        "read_at": "", "stops": [], "reasons": [], "warnings": [],
        "notes": [clean_reason(p) for p in setting.problems], "error": "", **_empty_lanes()}
    # The records could not be read, or name a sensitivity murmurent does not
    # know. It might be protected work, so GitHub is not asked either way.
    unknown = ([clean_reason(s) for s in verdict.stops] or ["sensitivity unknown"]
               if verdict.tier == "unknown" else [])
    if not entry["switch"]:
        entry["stops"] = [OFF_REASON, *unknown]
    elif unknown:
        entry.update(state=STATE_STOPPED, stops=unknown)
    elif not slug:
        entry.update(state=STATE_STOPPED, stops=[slug_error])
    else:
        # What GitHub said is kept; what this computer knows is not. The
        # kept answer holds a decision that rests on the records (their
        # sensitivity, who allowed what), so it is used only while those
        # local facts are what they were when GitHub was asked.
        local = repr((slug, verdict.tier, verdict.stops, verdict.projects, setting, owners))
        held = kept.get(path)
        age = moment - held[0] if held is not None else KEEP_SECONDS
        fresh = (held is not None and held[1].get("local") == local and age < KEEP_SECONDS
                 and (not refresh or age < REREAD_FLOOR))
        if not fresh:
            answer = _ask_github(repo, repo_name, owner, gh_name, pool or [], runner, moment)
            answer["local"] = local
            held = (moment, answer)
            kept[path] = held
        entry.update({k: v for k, v in held[1].items() if k not in ("slug", "notes", "local")})
        entry["notes"] = entry["notes"] + list(held[1].get("notes") or [])
        entry.update(asked_github=True, from_cache=fresh)
    entry["notes"] = entry["notes"] + list(entry.pop("list_notes", []) or [])
    entry["plain"] = plain_reasons(entry["stops"])
    return project, bool(owners), entry


# ---- one repository, several folders -----------------------------------------------------

def _main_first(clone: dict) -> tuple[bool, bool, int, str]:
    """Sorts the copies of one repository, the one to show first: a full copy
    before a linked working folder (``git worktree``, whose ``.git`` is a
    file), then the folder named after the repository, then the shortest path."""
    path = Path(str(clone.get("path") or ""))
    return ((path / ".git").is_file(), path.name != clone.get("_name"), len(str(path)), str(path))


def one_of_each(clones: Iterable[tuple[str, dict]], runner: _q.Runner | None,
                pool: list[Any] | None, pool_error: str) -> list[tuple[str, dict, list[dict]]]:
    """``(name, the copy to show, the other copies)`` for each repository.

    One repository can stand in several folders of a computer. They are the
    same repository when their origin is the same address on GitHub; a folder
    whose origin cannot be read stands alone. When any copy is protected work,
    that copy is the one shown, so that the panel names the repository as
    protected and says nothing more about it."""
    groups: dict[str, list[tuple[str, dict]]] = {}
    for name, clone in clones:
        path = Path(str(clone.get("path") or ""))
        slug = _slugs(path, runner)[2]
        groups.setdefault(slug.casefold() or f"folder {path}", []).append(
            (name, {**clone, "_slug": slug, "_name": slug.rpartition("/")[2] or path.name}))
    out: list[tuple[str, dict, list[dict]]] = []
    for copies in groups.values():
        if len(copies) == 1:
            out.append((*copies[0], []))
            continue
        copies.sort(key=lambda c: _main_first(c[1]))
        shown, others = copies[0], []
        for name, clone in copies:
            repo = Path(str(clone["path"]))
            try:
                marker = read_marker(repo) or {}
                setting = _q.parse_setting(marker.get("queue"))
                verdict = _sensitivity(_repo.repo_name(repo), clone["_slug"], marker, setting,
                                       pool, pool_error)
            except Exception:  # noqa: BLE001 - one unreadable copy never hides the others
                others.append({"path": str(repo), "on": False})
                continue
            if _sens.is_protected(verdict.tier):
                shown, others = (name, clone), []
                break
            others.append({"path": str(repo), "on": setting.enabled is True})
        out.append((shown[1]["_name"], shown[1],
                    [o for o in others if o["path"] != str(shown[1]["path"])]))
    return out


# ---- the whole panel ----------------------------------------------------------------------

def panel(clones: Iterable[tuple[str, dict]], kept: dict[str, tuple[float, dict]], *,
          refresh: bool = False, runner: _q.Runner | None = None,
          moment: float | None = None) -> dict[str, Any]:
    """The panel's answer: the repositories in ``clones`` grouped by the
    project that lists them, a repository no project lists under its own
    name. A repository with several copies on this computer is listed once
    (:func:`one_of_each`). ``kept`` is where GitHub's answers stay between requests."""
    moment = time.time() if moment is None else moment
    pool, pool_error = _records()
    groups: dict[str, dict[str, Any]] = {}
    for name, clone, others in one_of_each(clones, runner, pool, pool_error):
        name = clean_name(name)
        try:
            project, listed, entry = _entry(name, clone, pool, pool_error, kept, refresh, runner,
                                            moment)
        except Exception as exc:  # noqa: BLE001 - one repository never fails the request
            project, listed = name, False
            entry = {"repo": name, "state": STATE_ERROR, **_empty_lanes(),
                     "error": f"this repository could not be read ({exc.__class__.__name__})"}
            entry.pop("list_notes", None)
        if others and entry["state"] != STATE_PROTECTED:
            entry["other_copies"] = others
        group = groups.setdefault(project, {"project": project, "listed": False, "repos": []})
        group["listed"] = group["listed"] or listed
        group["repos"].append(entry)
    asked = [e for g in groups.values() for e in g["repos"] if e.get("asked_github")]
    for group in groups.values():
        group["repos"].sort(key=lambda e: e["repo"])
        protected = [e for e in group["repos"] if e["state"] == STATE_PROTECTED]
        group["protected"] = bool(protected) and len(protected) == len(group["repos"])
        group["reason"] = protected[0]["reason"] if group["protected"] else ""
    return {"projects": sorted(groups.values(), key=lambda g: g["project"].casefold()),
            "from_cache": bool(asked) and all(e.get("from_cache") for e in asked),
            "read_at": _stamp(moment), "keep_minutes": KEEP_SECONDS // 60}


def register(app: FastAPI, local_ready_clones: Clones, *, runner: _q.Runner | None = None,
             clock: Callable[[], float] = time.time) -> None:
    """Add the panel's two routes to ``app``. ``local_ready_clones`` gives
    ``(repository name, clone)`` for each repository on this computer that is
    set up for murmurent: the same helper the watch panel reads, so the two
    panels show, and may change, the same repositories."""
    kept: dict[str, tuple[float, dict]] = {}

    @app.get("/api/queue/panel")
    def get_queue_panel(
        request: Request,
        refresh: bool = Query(False, description="Read GitHub again instead of the copy kept "
                                                 "for 15 minutes."),
    ) -> dict:
        """The shared issue queue, project by project and repository by repository.

        For each repository on this computer that is set up for murmurent:
        whether its own copy turns the queue on, what ``murmurent queue
        status`` says there, and the issues ``murmurent queue list`` shows.
        GitHub is asked only where the repository's own copy turns the queue
        on, and its answer is kept for 15 minutes. ``refresh`` reads again,
        but only when the request comes from the dashboard's own page, and
        not within 30 seconds of the last read. Protected work is named
        with its reason and nothing else. A repository GitHub cannot be read
        for carries an ``error``; the request itself never fails for it.
        Reads only.
        """
        # A page on another site, open in the same browser, can make the
        # browser send this request. It may have the kept copy; it may not
        # make this computer read GitHub again. Browsers say where a request
        # came from in ``Sec-Fetch-Site``; a program that is not a browser
        # sends no such header and is the member's own.
        site = (request.headers.get("sec-fetch-site") or "same-origin").strip().lower()
        own = site in ("same-origin", "none")
        return panel(local_ready_clones(), kept, refresh=refresh and own, runner=runner,
                     moment=clock())

    @app.post("/api/queue/switch")
    def post_queue_switch(body: QueueSwitchBody, request: Request) -> dict:
        """Turn the queue's switch on or off for one repository.

        The change ``murmurent queue on`` and ``off`` make to the file: one
        line in the repository's ``.murmurent.yaml``. It starts no session,
        no agent and no job, posts nothing to GitHub, and commits and pushes
        nothing. The setting counts once it is merged into the default
        branch. Only a repository the inventory lists on this computer may be
        changed.
        """
        from .auth import from_own_page

        if not from_own_page(request):
            raise HTTPException(status_code=403, detail="not sent by the dashboard's own page")
        known = {str(c.get("path") or ""): name for name, c in local_ready_clones()}
        if not body.path or body.path not in known:
            raise HTTPException(status_code=404,
                                detail="not a murmurent-ready repository on this computer")
        repo = Path(body.path)
        marker = repo / _q.MARKER_FILENAME
        if marker.is_symlink() or not marker.is_file():
            raise HTTPException(status_code=404, detail=clean_reason(
                f"{repo.name} has no {_q.MARKER_FILENAME} of its own"))
        if body.on:
            # The page offers no turn on button for protected work, and the
            # route does not rely on the page: it refuses too. Work whose
            # sensitivity cannot be read might be protected, so it is refused
            # as well. Turning the queue off is always allowed.
            repo_name = _repo.repo_name(repo)
            slug = _slugs(repo, runner)[2]
            try:
                found = read_marker(repo) or {}
            except (ValueError, OSError) as exc:
                raise HTTPException(status_code=409, detail=clean_reason(
                    f"{_q.MARKER_FILENAME} could not be read ({exc.__class__.__name__}), "
                    "so nothing was changed")) from exc
            pool, pool_error = _records()
            verdict = _sensitivity(repo_name, slug, found, _q.parse_setting(found.get("queue")),
                                   pool, pool_error)
            if _sens.is_protected(verdict.tier) or verdict.tier == "unknown":
                why = verdict.stops[0] if verdict.stops else "the queue never runs on protected work"
                raise HTTPException(status_code=409, detail=clean_reason(
                    f"not turned on from the dashboard: {why}"))
        try:
            _q.set_switch(repo, body.on)
        except _q.QueueError as exc:
            # The file is laid out in a way one line cannot change safely.
            raise HTTPException(status_code=409, detail=clean_reason(exc)) from exc
        except ValueError as exc:
            # Not text murmurent can read (not UTF-8, say): nothing is written.
            raise HTTPException(status_code=409, detail=clean_reason(
                f"{_q.MARKER_FILENAME} is not text that can be read ({exc.__class__.__name__}), "
                "so nothing was changed")) from exc
        except OSError as exc:
            raise HTTPException(status_code=500,
                                detail=clean_reason(f"could not write: {exc}")) from exc
        kept.pop(body.path, None)
        return {"ok": True, "repo": clean_name(known[body.path]), "on": body.on,
                "note": SWITCH_NOTE + (LABELS_NOTE if body.on else "")}
