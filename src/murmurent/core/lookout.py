"""
Purpose: The lookout's deterministic half: whether it runs in a repository,
         and, outside murmurent's own repository, the watch list that is the
         only source of what a run may read and search for.
Author: Mike Hallett (with Claude Code)
Date: 2026-11-30
Input: A repository's ``.murmurent.yaml`` (its ``lookout:`` setting and
       sensitivity), its project record, this machine's
       ``~/.murmurent/machine.yaml`` (``lookout: off``) and the repository's
       ``lookout_watch.md``.
Output: A :class:`Decision` (run or not, which job, why) and the watch list's
        sources, video channels and searches; ``murmurent lookout`` prints them.

The lookout does one thing, for whatever repository it is run in: it reads
the places where new tools, models, releases and techniques appear and
reports the few that would improve that repository. Where its list comes
from is the only difference:

- ``dev``: murmurent's own development repository, which declares it in its
  ``.murmurent.yaml`` (``lookout: {mode: dev}``; the release withholds that
  file). The list is ``docs/watch.md``, kept by the bookworm and reviewed
  like any other page of that public repository. On unless turned off.
- ``watch``: any other repository. The list is the repository's own
  ``lookout_watch.md``: pages, video channels and searches, drafted by the
  lookout and approved by a person in a terminal, because what it holds is
  what leaves the machine. On unless turned off, and waiting (it reads
  nothing) until that approval exists.

The literature is not the lookout's: watching papers for a project is the
bookworm's job (``core/bookworm_watch.py``). The approval rules are shared
with it (``core/watch.py``).

A member may turn the lookout off for every repository on their machine; that
wins over any repository's setting.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import ipaddress
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import yaml

from .watch import (LIST_FILENAME, MAX_SEARCH_CHARS, PROFILE_STALE_DAYS,  # noqa: F401
                    SENSITIVE_TIERS, Decision, _front_matter, _norm, _private_words,
                    _word, machine_switch, repo_sensitivity, search_problems,
                    set_machine_switch, stamp_approval)
from .watch import CONTROL as _CONTROL

MODES = ("dev", "watch")
DEFAULT_ON = {"dev": True, "watch": True}
#: Names a marker may still carry from before the jobs became one.
_OLD_MODES = {"research": "watch", "release": "watch"}
APPROVE = "murmurent lookout approve"
MAX_SOURCES = 25
MAX_VIDEOS = 15
MAX_LIST_SEARCHES = 12
MAX_PAGE_CHARS = 300


# --- the setting -----------------------------------------------------------


def parse_setting(raw: Any) -> tuple[bool | None, str, str, list[str]]:
    """``(enabled, mode, sensitive_ok_by, problems)`` from a marker's ``lookout:``.

    Accepted: ``lookout: off`` / ``on`` (or true/false), or a block
    ``{enabled: on, mode: research, sensitive_ok_by: '@pi'}``. Unset fields
    come back as None or "".
    """
    problems: list[str] = []
    if raw is None:
        return None, "", "", problems
    flag = _word(raw)
    if flag is not None:
        return flag, "", "", problems
    if not isinstance(raw, dict):
        return None, "", "", [f"lookout: {raw!r} is not on, off or a block; ignored"]
    enabled = None
    if "enabled" in raw:
        enabled = _word(raw.get("enabled"))
        if enabled is None:
            problems.append(f"lookout.enabled: {raw.get('enabled')!r} is not on or off; ignored")
    mode = str(raw.get("mode") or "").strip().casefold()
    mode = _OLD_MODES.get(mode, mode)
    if mode and mode not in MODES:
        problems.append(f"lookout.mode: {mode!r} is not one of {', '.join(MODES)}; ignored")
        mode = ""
    ok_by = str(raw.get("sensitive_ok_by") or "").strip()
    unknown = sorted(set(raw) - {"enabled", "mode", "sensitive_ok_by"})
    if unknown:
        problems.append(f"lookout: unknown field(s) {', '.join(unknown)}; ignored")
    return enabled, mode, ok_by, problems


def detect_mode(repo: Path) -> str:
    """The job for a repository whose marker names none: always ``watch``.

    ``dev`` is never inferred: murmurent_dev declares it in its own
    ``.murmurent.yaml`` (``lookout: {mode: dev}``), which the release withholds,
    so a copy of the release is an ordinary repository here.
    """
    return "watch"


def machine_setting(path: Path | None = None) -> bool | None:
    """This machine's ``lookout:`` line in machine.yaml: True, False or None."""
    return machine_switch("lookout", path)


def set_machine_setting(on: bool, path: Path | None = None) -> Path:
    return set_machine_switch("lookout", on, path)


def decide(repo: Path, *, marker: dict | None = None, machine: bool | None = ...,
           sensitivity: str | None = None, projects: list | None = None) -> Decision:
    """Whether the lookout runs in ``repo``, which job, and why.

    ``machine`` and ``sensitivity`` may be passed to keep a test off this
    machine's files and lab records; by default they are read.
    """
    repo = Path(repo).expanduser()
    if marker is None:
        from .repo_ready import read_marker
        marker = read_marker(repo)
        if marker is None:
            d = Decision(run=False, mode="watch")
            d.reasons.append("not a murmurent-ready repository (no .murmurent.yaml; "
                             "murmurent repo adopt)")
            return d
    enabled, mode, ok_by, problems = parse_setting(marker.get("lookout"))
    source = "the repository's .murmurent.yaml"
    if not mode:
        mode = detect_mode(repo)
        why_mode = "its own lookout_watch.md decides what is read"
    else:
        why_mode = f"lookout.mode in {source}"
    d = Decision(run=False, mode=mode, problems=problems)
    d.reasons.append(f"job: {mode} ({why_mode})")

    if machine is ...:
        machine = machine_setting()
    if machine is False:
        d.reasons.append("turned off on this machine (murmurent config lookout on to undo)")
        return d
    if enabled is False:
        d.reasons.append(f"turned off in {source} (murmurent lookout on to undo)")
        return d
    if enabled is None and not DEFAULT_ON[mode]:
        d.reasons.append(f"off by default for a {mode} repository "
                         "(murmurent lookout on turns it on)")
        return d

    tier = (sensitivity if sensitivity is not None
            else repo_sensitivity(repo, marker, projects))
    if tier in SENSITIVE_TIERS and not ok_by:
        what = ("its sensitivity could not be read from the lab records" if tier == "unknown"
                else f"the project is {tier}")
        d.reasons.append(
            f"{what}: a run could reveal unpublished aims; "
            "the PI allows it with lookout.sensitive_ok_by in .murmurent.yaml")
        return d
    if tier in SENSITIVE_TIERS:
        d.reasons.append(f"sensitivity {tier}; allowed by {ok_by}")

    d.reasons.append("on" + (" (the default)" if enabled is None else ""))
    if mode == "watch":
        wl = read_list(repo)
        if wl is None:
            d.waiting = True
            d.reasons.append(f"waiting: no {LIST_FILENAME} yet; ask the lookout to draft "
                             f"one, then {APPROVE}")
            return d
        if not wl.ok:
            d.waiting = True
            d.reasons.append(f"waiting: {LIST_FILENAME} is not approved "
                             f"({'; '.join(wl.problems)})")
            return d
    d.run = True
    return d


# --- the repository's watch list ---------------------------------------------


@dataclass
class Source:
    name: str
    page: str
    read: str = ""


@dataclass
class Video:
    channel: str
    id: str


@dataclass
class WatchList:
    path: Path
    about: str = ""
    sources: list[Source] = field(default_factory=list)
    videos: list[Video] = field(default_factory=list)
    searches: list[str] = field(default_factory=list)
    approved_by: str = ""
    approved: str = ""
    problems: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems


LIST_TEMPLATE = """\
---
# The lookout's watch list for this repository: where it looks for new
# tools, models, releases and techniques that could improve the work here.
# A run fetches the pages and channels below and sends the searches below,
# word for word, and nothing else: they are what leaves the machine. Write
# the searches in public terms (a tool, a method, a kind of model), never
# the project's name, a person's, or anything unpublished.
#
# Papers are not for this list: the bookworm watches the literature
# (murmurent bookworm watch).
#
# When you are happy with it: murmurent lookout approve (in a terminal; it
# shows everything and asks). Editing anything between the two --- lines
# afterwards undoes the approval. Write every value on one line.
approved_by: ''
approved: ''
approved_hash: ''
# One or two lines on what this repository is for. Read by the lookout when
# it judges an item; never sent anywhere.
about: ''
# Pages to read: a changelog, a release page, a project's news page. A plain
# public https:// address, with no ? or # part.
sources:
  - name: ''
    page: 'https://'
    read: ''
# YouTube channels, read by their transcripts. The id is the 24 characters
# after channel_id= in the channel's feed address.
videos: []
# Web searches, in public terms.
searches: []
---

This whole file is committed with the repository. Text down here is for
people; a run does not read it.
"""

_CHANNEL_ID = re.compile(r"^UC[A-Za-z0-9_-]{22}$")
#: Endings of names that resolve inside a building, not on the public web.
_PRIVATE_SUFFIXES = ("localhost", "local", "internal", "lan", "corp", "home", "intranet",
                     "home.arpa", "localdomain", "test", "invalid", "example")


def _private_host(host: str) -> bool:
    host = host.rstrip(".").casefold()
    if not host or "." not in host:
        return True
    try:
        ipaddress.ip_address(host)
        return True                       # any bare address, whatever its range
    except ValueError:
        pass
    if re.fullmatch(r"[0-9.x]+", host):   # 127.1, 0x7f.1 and the like
        return True
    return any(host == s or host.endswith("." + s) for s in _PRIVATE_SUFFIXES)


def page_problems(page: str, private: set[str]) -> list[str]:
    """Why ``page`` may not be fetched, or [] when it may."""
    out: list[str] = []
    if len(page) > MAX_PAGE_CHARS:
        out.append(f"is {len(page)} characters; at most {MAX_PAGE_CHARS}")
    if _CONTROL.search(page) or " " in page:
        return out + ["holds a space or a control character"]
    try:
        parts = urlsplit(page)
        host = parts.hostname or ""
        port = parts.port
    except ValueError:
        return out + ["is not a web address"]
    if parts.scheme != "https":
        out.append("must begin https://")
    if _private_host(host):
        out.append("is not a public web address")
    if parts.username or parts.password or "@" in parts.netloc:
        out.append("carries a login")
    if port not in (None, 443):
        out.append("names a port; only the ordinary one is read")
    if parts.query or parts.fragment or "?" in page or "#" in page:
        out.append("carries a ? or # part; a page on this list is a plain address")
    if "%" in page:
        out.append("holds %-encoded characters; write the address plainly")
    padded = f" {_norm(re.sub(r'[^A-Za-z0-9]+', ' ', page))} "
    squeezed = re.sub(r"[^a-z0-9]+", "", page.casefold())
    hit = sorted(w for w in private
                 if f" {w} " in padded or (len(w) >= 6 and w.replace(" ", "") in squeezed))
    if hit:
        out.append(f"names the project ({', '.join(hit)})")
    return out


def list_hash(wl: WatchList) -> str:
    """A fingerprint of everything ``murmurent lookout sources`` prints, so
    any edit after approval is noticed: what a run fetches and sends, and
    also the names and notes it reads beside them. Only the text below the
    front matter is outside it, and a run does not read that."""
    covered = {"about": wl.about,
               "pages": [[s.name, s.page, s.read] for s in wl.sources],
               "videos": [[v.channel, v.id] for v in wl.videos],
               "searches": list(wl.searches)}
    text = json.dumps(covered, ensure_ascii=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def read_list(repo: Path, *, today: _dt.date | None = None,
              private_words: set[str] | None = None) -> WatchList | None:
    """The repository's watch list, checked, or None when there is none."""
    repo = Path(repo).expanduser()
    path = repo / LIST_FILENAME
    if not path.is_file():
        return None
    try:
        data, _ = _front_matter(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        return WatchList(path=path, problems=[f"cannot read it: {exc}"])
    wl = WatchList(path=path,
                   approved_by=str(data.get("approved_by") or "").strip(),
                   approved=str(data.get("approved") or "").strip())
    approved_hash = str(data.get("approved_hash") or "").strip()
    private = private_words if private_words is not None else _private_words(repo)

    def rows(key: str) -> list:
        raw = data.get(key) or []
        if not isinstance(raw, list):
            wl.problems.append(f"{key}: must be a list")
            return []
        return raw

    def clean(value: object, what: str) -> str:
        """One line of text. A line break or tab inside a value could pass
        for a second line of ``murmurent lookout sources``, so it is refused."""
        text = str(value or "")
        if _CONTROL.search(text.strip()) or "\t" in text:
            wl.problems.append(f"{what}: holds a line break, a tab or a control "
                               "character; write it on one line")
        return " ".join(_CONTROL.sub(" ", text).split())

    wl.about = clean(data.get("about"), "about")
    for i, s in enumerate(rows("sources"), 1):
        if not isinstance(s, dict):
            wl.problems.append(f"source {i}: must have a name and a page")
            continue
        name, page = clean(s.get("name"), f"source {i}"), clean(s.get("page"), f"source {i}")
        if not name and page in ("", "https://"):
            continue                      # the template's blank row
        if not name:
            wl.problems.append(f"source {i}: no name")
        for why in page_problems(page, private):
            wl.problems.append(f"source {i}: the page {page!r} {why}")
        wl.sources.append(Source(name=name, page=page, read=clean(s.get("read"), f"source {i}")))
    for i, v in enumerate(rows("videos"), 1):
        if not isinstance(v, dict):
            wl.problems.append(f"video {i}: must have a channel and an id")
            continue
        channel, vid = clean(v.get("channel"), f"video {i}"), clean(v.get("id"), f"video {i}")
        if not _CHANNEL_ID.match(vid):
            wl.problems.append(f"video {i}: {vid!r} is not a YouTube channel id "
                               "(UC and 22 more characters)")
        wl.videos.append(Video(channel=channel or vid, id=vid))
    for s in rows("searches"):
        s = clean(s, "a search")
        if not s:
            continue
        for why in search_problems(s, private):
            wl.problems.append(f"the search {s!r} {why}; searches are sent outside")
        wl.searches.append(s)

    if not (wl.sources or wl.videos or wl.searches):
        wl.problems.append("nothing to read yet: no page, channel or search")
    for what, have, most in (("pages", len(wl.sources), MAX_SOURCES),
                             ("channels", len(wl.videos), MAX_VIDEOS),
                             ("searches", len(wl.searches), MAX_LIST_SEARCHES)):
        if have > most:
            wl.problems.append(f"{have} {what}; at most {most}")
    if not wl.approved_by or not wl.approved:
        wl.problems.append(f"not approved yet ({APPROVE})")
    elif approved_hash != list_hash(wl):
        wl.problems.append("not approved yet: the list changed after approval, or it "
                           f"was approved by hand ({APPROVE})")
    else:
        try:
            when = _dt.date.fromisoformat(wl.approved)
        except ValueError:
            wl.problems.append(f"approved: {wl.approved!r} is not YYYY-MM-DD")
        else:
            age = ((today or _dt.date.today()) - when).days
            if age > PROFILE_STALE_DAYS:
                wl.warnings.append(f"approved {age} days ago; the repository may have "
                                   "moved on (ask the lookout to re-draft it)")
    return wl


def approve_list(repo: Path, handle: str, *, today: _dt.date | None = None) -> Path:
    """Stamp the watch list as approved, keeping the rest as the person wrote
    it. Refuses a list with problems other than not being approved."""
    repo = Path(repo).expanduser()
    wl = read_list(repo)
    if wl is None:
        raise FileNotFoundError(f"no {LIST_FILENAME} in {repo}")
    blocking = [p for p in wl.problems if not p.startswith("not approved")
                and not p.startswith("approved:")]
    if blocking:
        raise ValueError("; ".join(blocking))
    stamp_approval(wl.path, handle, list_hash(wl), today=today)
    return wl.path


# --- for the dashboard --------------------------------------------------------


def dashboard_state(repo: Path, *, machine: bool | None = ...,
                    projects: list | None = None) -> dict | None:
    """What the dashboard's Repos panel shows about the lookout for one clone.

    ``None`` when the repository has no ``.murmurent.yaml`` (the lookout never
    runs there). Otherwise a small dict:

    - ``asked``: the repository's own setting has the lookout on (it is on
      unless turned off);
    - ``run``: it would actually run now (``asked``, neither this computer's
      switch nor the sensitivity gate stops it, and its list is approved);
    - ``waiting``: on, and stopped only for want of an approved list;
    - ``reports``: worth reading its reports (the dev job, or an approved list);
    - ``job``, ``why`` (the last reason, in plain words);
    - ``profile``: for the watch job, the state of the repository's watch
      list: ``none``, ``not ready`` or ``approved``, with ``profile_detail``.

    Never raises: a repository it cannot read gives ``None``.
    """
    try:
        from .repo_ready import read_marker
        repo = Path(repo).expanduser()
        marker = read_marker(repo)
        if marker is None:
            return None
        enabled, mode, _, _ = parse_setting(marker.get("lookout"))
        d = decide(repo, marker=marker, machine=machine, projects=projects)
        asked = enabled is True or (enabled is None and DEFAULT_ON[d.mode])
        state = {"asked": asked, "run": d.run, "waiting": d.waiting, "job": d.mode,
                 "reports": asked and d.mode == "dev",
                 "why": d.reasons[-1] if d.reasons else "",
                 "profile": "", "profile_detail": "", "draft": [],
                 "file": LIST_FILENAME, "approve": APPROVE,
                 "machine_off": machine_setting() is False if machine is ... else machine is False}
        if d.mode == "watch" and asked:
            wl = read_list(repo)
            if wl is None:
                state["profile"] = "none"
                state["profile_detail"] = (f"no {LIST_FILENAME} yet: ask the lookout to "
                                           "draft one; it reads nothing until then")
            elif not wl.ok:
                state["profile"] = "not ready"
                state["profile_detail"] = "; ".join(wl.problems)
                state["draft"] = ([f"page: {s.name} ({s.page})" for s in wl.sources]
                                  + [f"channel: {v.channel}" for v in wl.videos]
                                  + [f"search: {s}" for s in wl.searches])[:40]
            else:
                state["profile"] = "approved"
                state["reports"] = True
                state["profile_detail"] = (
                    f"{len(wl.sources)} pages, {len(wl.videos)} channels, "
                    f"{len(wl.searches)} searches, approved by {wl.approved_by} on "
                    f"{wl.approved}" + (f"; {wl.warnings[0]}" if wl.warnings else ""))
        return state
    except Exception:  # noqa: BLE001 - the panel must load whatever one repo holds
        return None


# ---------------------------------------------------------------------------
# Recent reports, for the dashboard's "What the lookout found" panel
# ---------------------------------------------------------------------------

REPORTS_SHOWN = 5          # issues read per repository
ITEMS_SHOWN = 10           # items listed for one report (the agent caps at ten)
_HEADLINE_RE = re.compile(r"^\*\*(Found [^*]+|Nothing new[^*]*|Unknown[^*]*)\*\*\s*(.*)$")
_PLAIN_HEADLINE_RE = re.compile(r"^(Found \d+ |Nothing new|Unknown)")
_TITLE_PREFIX_RE = re.compile(r"^(?:Lookout|Bookworm watch):\s*\d{4}-\d{2}-\d{2}:\s*")
_GITHUB_REMOTE_RE = re.compile(r"github\.com[:/]+([^/\s]+)/([^/\s]+?)(?:\.git)?/?$")


def _strip_md(text: str) -> str:
    """Plain text of one markdown line: no backticks, bold or links."""
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    return text.replace("**", "").replace("`", "").strip()


def _index_items(text: str) -> list[dict]:
    """The rows of the report's index table (``| # | Item | Label | ...``).

    Reads the dev table (Effort column) and the research one (Goal column)
    alike, and a video comment's (V1, V2 ...). Anything else gives ``[]``.
    """
    items: list[dict] = []
    in_table = False
    for line in (text or "").splitlines():
        s = line.strip()
        if not s.startswith("|"):
            if in_table:
                break
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if not in_table:
            if len(cells) >= 3 and cells[0] == "#" and cells[1].lower() == "item":
                in_table = True
            continue
        if set(s) <= set("|-: "):
            continue
        if len(cells) < 3:
            continue
        items.append({"n": cells[0], "name": _strip_md(cells[1]),
                      "label": _strip_md(cells[2]).upper(),
                      "extra": _strip_md(cells[3]) if len(cells) > 3 else ""})
    return items


def summarise_report(issue: dict) -> dict:
    """A short summary of one lookout issue, as ``gh issue list --json`` gives it.

    Never calls a model: the headline is the body's first bold
    ``**Found N worth a look.** ...`` line, and the items are the rows of its
    index table plus those of any video comment. Where the body has neither,
    the title stands in (a research issue's title is counts only, by design).
    """
    title = issue.get("title") or ""
    body = issue.get("body") or ""
    headline = ""
    for line in body.splitlines():
        m = _HEADLINE_RE.match(line.strip())
        if m:
            headline = _strip_md(m.group(1) + " " + m.group(2))
            break
        if not issue.get("title") and _PLAIN_HEADLINE_RE.match(line.strip()):
            headline = _strip_md(line.strip())      # a report kept here: its verdict line
            break
    if not headline:
        headline = _TITLE_PREFIX_RE.sub("", title).strip() or title
    items = _index_items(body)
    comments = issue.get("comments") or []
    for c in comments:
        items.extend(_index_items((c or {}).get("body") or ""))
    return {
        "number": issue.get("number"),
        "url": issue.get("url") or "",
        "date": (issue.get("createdAt") or "")[:10],
        "created": issue.get("createdAt") or "",
        "state": (issue.get("state") or "").lower(),
        "headline": headline[:400],
        "items": items[:ITEMS_SHOWN],
        "more_items": max(0, len(items) - ITEMS_SHOWN),
        "comments": len(comments),
        "local": issue.get("state") == "local",
    }


def github_slug(repo: Path, runner=None) -> str | None:
    """``owner/name`` of the clone's ``origin`` on GitHub, read locally; ``None`` otherwise."""
    import subprocess
    run = runner or subprocess.run
    try:
        out = run(["git", "-C", str(repo), "remote", "get-url", "origin"],
                  capture_output=True, text=True, timeout=5)
    except Exception:  # noqa: BLE001
        return None
    if getattr(out, "returncode", 1) != 0:
        return None
    m = _GITHUB_REMOTE_RE.search((out.stdout or "").strip())
    return f"{m.group(1)}/{m.group(2)}" if m else None


LOOKOUT_CATEGORY = "Lookout"


def lookout_discussions(slug: str, *, limit: int = REPORTS_SHOWN, runner=None) -> dict | None:
    """The lookout's reports filed as discussions in the repository's Lookout category
    (``scripts/lookout_reports.py`` files them there when the category exists), shaped like
    ``gh issue list`` rows, plus the category's address. ``None`` when the repository has no
    such category or GitHub cannot be read: the issues are then the whole record."""
    import json
    import subprocess
    run = runner or subprocess.run
    owner, _, name = slug.partition("/")
    q = ("query($o:String!,$n:String!,$k:Int!){repository(owner:$o,name:$n){"
         "hasDiscussionsEnabled discussionCategories(first:50){nodes{id name slug}} "
         "discussions(first:$k,orderBy:{field:CREATED_AT,direction:DESC}){nodes{"
         "number title url createdAt body category{id} comments{totalCount}}}}}")
    try:
        res = run(["gh", "api", "graphql", "-f", f"query={q}", "-f", f"o={owner}",
                   "-f", f"n={name}", "-F", f"k={max(limit * 3, 10)}"],
                  capture_output=True, text=True, timeout=20)
        data = (json.loads(res.stdout or "{}").get("data") or {}).get("repository") or {}
    except Exception:  # noqa: BLE001 - missing gh, timeout, bad answer: fall back to issues
        return None
    if getattr(res, "returncode", 1) != 0 or not data.get("hasDiscussionsEnabled"):
        return None
    cat = next((c for c in (data.get("discussionCategories") or {}).get("nodes") or []
                if (c.get("name") or "").strip().lower() == LOOKOUT_CATEGORY.lower()), None)
    if not cat:
        return None
    rows = []
    for d in (data.get("discussions") or {}).get("nodes") or []:
        if (d.get("category") or {}).get("id") != cat["id"]:
            continue
        rows.append({"number": d.get("number"), "title": d.get("title") or "",
                     "url": d.get("url") or "", "createdAt": d.get("createdAt") or "",
                     "state": "OPEN", "body": d.get("body") or "",
                     "comments": [{}] * int((d.get("comments") or {}).get("totalCount") or 0)})
    return {"url": f"https://github.com/{slug}/discussions/categories/{cat['slug']}",
            "reports": rows[:limit]}


def recent_reports(repo: Path, *, limit: int = REPORTS_SHOWN, runner=None,
                   label: str = "lookout", local_root: Path | None = None) -> dict:
    """The last ``limit`` reports of one clone for one agent, summarised: its
    GitHub issues with ``label`` (``lookout`` or ``bookworm``) and the reports
    kept on this computer (``core.watch.save_report``), newest first.

    Two ``gh`` calls per repository (the issues, then any Lookout discussions,
    ``lookout_discussions``). Never raises: a clone with no GitHub
    remote, or a ``gh`` that is missing, signed out or offline, gives an
    ``error`` in plain words and no reports, so the panel can still link to
    the issue list.
    """
    import json
    import subprocess
    run = runner or subprocess.run
    repo = Path(repo).expanduser()
    out: dict[str, Any] = {"repo": repo.name, "path": str(repo), "slug": "",
                           "issues_url": "", "reports": [], "error": ""}
    from .watch import local_reports
    kept = local_reports(repo, label, limit=limit, root=local_root)
    out["reports"] = [summarise_report(i) for i in kept]
    if label not in ("lookout", "bookworm"):
        return out
    slug = github_slug(repo, runner=run)
    if not slug:
        if not kept:
            out["error"] = f"no GitHub remote, so there are no {label} issues to read"
        return out
    out["slug"] = slug
    out["issues_url"] = (f"https://github.com/{slug}/issues?q=label%3A{label}"
                         "+sort%3Acreated-desc")
    try:
        res = run(["gh", "issue", "list", "--repo", slug, "--label", label,
                   "--state", "all", "--limit", str(limit),
                   "--json", "number,title,createdAt,url,state,body,comments"],
                  capture_output=True, text=True, timeout=20)
    except FileNotFoundError:
        out["error"] = "the gh command is not installed, so GitHub could not be read"
        return out
    except Exception as exc:  # noqa: BLE001 - timeout and the like
        out["error"] = f"GitHub could not be read: {type(exc).__name__}"
        return out
    if getattr(res, "returncode", 1) != 0:
        msg = (res.stderr or "").strip().splitlines()
        out["error"] = "GitHub could not be read: " + (msg[-1] if msg else "gh failed")
        return out
    try:
        issues = json.loads(res.stdout or "[]")
    except ValueError:
        out["error"] = "GitHub's answer could not be read"
        return out
    found = lookout_discussions(slug, limit=limit, runner=run) if label == "lookout" else None
    if found:
        out["issues_url"] = found["url"]
        issues = list(issues) + found["reports"]
    merged = [i for i in issues if isinstance(i, dict)] + kept
    merged.sort(key=lambda i: (i.get("createdAt") or "")[:19], reverse=True)
    out["reports"] = [summarise_report(i) for i in merged[:limit]]
    return out
