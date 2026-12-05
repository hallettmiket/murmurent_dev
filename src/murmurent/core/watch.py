"""
Purpose: What the two scheduled watches share: the on/off word, the decision
         a status command prints, a repository's sensitivity, and the watch
         profile, which is the only source of what a literature watch may
         search for.
Author: Mike Hallett (with Claude Code)
Date: 2026-12-05
Input: A repository's ``.murmurent.yaml`` and project record, and its
       ``bookworm_watch.md`` (or the older ``lookout_profile.md``).
Output: :class:`Decision`, :class:`Profile` and the checks on a search.

The profile began as the lookout's research profile (2026-11-30). The
literature watch is the bookworm's job now (``core/bookworm_watch.py``); the
lookout watches what is not literature (``core/lookout.py``). The profile's
rules are unchanged by the move: at most five goals with at most four
searches each, a person approves them in a terminal, a fingerprint of the
searches is stored so an edit undoes the approval, and a search that names
the project or looks like a path, a file, an address or an identifier is
refused.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

PROFILE_FILENAME = "bookworm_watch.md"
#: Read in this order; the second is the profile's name before the move.
PROFILE_FILENAMES = (PROFILE_FILENAME, "lookout_profile.md")
APPROVE = "murmurent bookworm watch approve"
#: The lookout's own list for a repository (``core/lookout.py``). Approved the
#: same way, so the same hook guards it.
LIST_FILENAME = "lookout_watch.md"
#: Every file whose approval lines only a person may write.
GUARDED_FILENAMES = PROFILE_FILENAMES + (LIST_FILENAME,)
MAX_GOALS = 5
MAX_SEARCHES_PER_GOAL = 4
#: A profile older than this is still used, with a reminder to re-read the
#: repository and re-approve: a project's goals drift.
PROFILE_STALE_DAYS = 120
MAX_SEARCH_CHARS = 150
SENSITIVE_TIERS = ("restricted", "protected", "unknown")

_ON_WORDS = {"on", "true", "yes", "enabled"}
_OFF_WORDS = {"off", "false", "no", "disabled"}


@dataclass
class Decision:
    run: bool
    mode: str
    reasons: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    #: On, and stopped only because a person has not yet approved what it
    #: may read or search for. Never true together with ``run``.
    waiting: bool = False

    def headline(self) -> str:
        if self.run:
            return f"RUN {self.mode}"
        if self.waiting:
            return f"WAIT {self.mode}: {self.reasons[-1]}"
        return f"STOP {self.mode}: {self.reasons[-1] if self.reasons else 'turned off'}"


@dataclass
class Goal:
    goal: str
    searches: list[str]


@dataclass
class Profile:
    path: Path
    goals: list[Goal]
    approved_by: str = ""
    approved: str = ""
    problems: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems


def _word(value: Any) -> bool | None:
    """True for on, False for off, None for anything else."""
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        v = value.strip().casefold()
        if v in _ON_WORDS:
            return True
        if v in _OFF_WORDS:
            return False
    return None


def parse_switch(raw: Any, key: str) -> tuple[bool | None, str, list[str]]:
    """``(enabled, sensitive_ok_by, problems)`` from a marker's ``<key>:``.

    Accepted: ``<key>: off`` / ``on`` (or true/false), or a block
    ``{enabled: on, sensitive_ok_by: '@pi'}``.
    """
    problems: list[str] = []
    if raw is None:
        return None, "", problems
    flag = _word(raw)
    if flag is not None:
        return flag, "", problems
    if not isinstance(raw, dict):
        return None, "", [f"{key}: {raw!r} is not on, off or a block; ignored"]
    enabled = None
    if "enabled" in raw:
        enabled = _word(raw.get("enabled"))
        if enabled is None:
            problems.append(f"{key}.enabled: {raw.get('enabled')!r} is not on or off; ignored")
    ok_by = str(raw.get("sensitive_ok_by") or "").strip()
    unknown = sorted(set(raw) - {"enabled", "sensitive_ok_by"})
    if unknown:
        problems.append(f"{key}: unknown field(s) {', '.join(unknown)}; ignored")
    return enabled, ok_by, problems


def machine_switch(key: str, path: Path | None = None) -> bool | None:
    """This machine's ``<key>:`` line in machine.yaml: True, False or None."""
    if path is None:
        from .repo import MACHINE_SETTINGS_FILE
        path = MACHINE_SETTINGS_FILE
    path = Path(path)
    if not path.exists():
        return None
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return False          # a file that is there but cannot be read: off, to be safe
    return _word(data.get(key)) if isinstance(data, dict) else False


def set_machine_switch(key: str, on: bool, path: Path | None = None) -> Path:
    if path is None:
        from .repo import MACHINE_SETTINGS_FILE
        path = MACHINE_SETTINGS_FILE
    path = Path(path)
    data: dict = {}
    if path.is_file():
        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
        data = loaded if isinstance(loaded, dict) else {}
    data[key] = "on" if on else "off"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return path


def repo_sensitivity(repo: Path, marker: dict | None = None,
                     projects: list | None = None) -> str:
    """The most sensitive of the marker's tier and the owning project's tier."""
    from . import sensitivity as _sens
    tiers: list[str] = []
    if marker and marker.get("sensitivity"):
        tiers.append(_sens.normalize(marker.get("sensitivity")))
    try:
        from .project_unit import owning_project
        from .repo import repo_name
        cp = owning_project(repo_name(repo), projects=projects)
        if cp is not None:
            tiers.append(_sens.normalize(cp.sensitivity))
    except Exception:  # noqa: BLE001 - no records is [] and None; an error is not
        return "unknown"
    for tier in ("protected", "restricted"):
        if tier in tiers:
            return tier
    return "standard"


# --- the watch profile -------------------------------------------------------


PROFILE_TEMPLATE = """\
---
# The bookworm's watch profile for this repository. A watch run searches
# with the searches below, word for word, and nothing else: they are the only
# text about this project that leaves the machine. Write them in public terms
# (a method, a tissue, a disease, a question), never the project's name, a
# person's, a sample identifier or an unpublished result.
#
# At most five goals, each with at most four searches. The goal line is for
# the bookworm's judging and stays here; only the searches are sent.
# When you are happy with it: murmurent bookworm watch approve (in a terminal; it
# shows the searches and asks). Editing a search afterwards undoes the approval.
approved_by: ''
approved: ''
approved_hash: ''
goals:
  - goal: ''
    searches:
      - ''
---

This whole file is committed with the repository. Put nothing in it you
would not publish: no unpublished result, no sample or cohort identifier.
Notes for the bookworm (optional, never searched): papers the project already
cites, methods it already uses.
"""


def _front_matter(text: str) -> tuple[dict, str]:
    if not text.startswith("---"):
        return {}, text
    end = text.find("\n---", 3)
    if end < 0:
        return {}, text
    data = yaml.safe_load(text[3:end]) or {}
    return (data if isinstance(data, dict) else {}), text[end + 4:]


def _norm(text: str) -> str:
    """Lower case, with ``_``, ``-`` and ``.`` read as spaces."""
    return " ".join(re.sub(r"[_\-.]+", " ", text.casefold()).split())


def _private_words(repo: Path) -> set[str]:
    """Names a search must not carry: the repository's, its project's and the
    project's other repositories', normalised (see :func:`_norm`)."""
    names: set[str] = set()
    try:
        from .repo import repo_name
        names.add(repo_name(repo))
    except Exception:  # noqa: BLE001
        pass
    names.add(Path(repo).name)
    try:
        from .project_unit import owning_project
        cp = owning_project(Path(repo).name)
        if cp is not None:
            names.add(cp.name or "")
            for r in getattr(cp, "repos", None) or []:
                name = getattr(r, "name", None) or (r.get("name") if isinstance(r, dict) else r)
                names.add(str(name or ""))
    except Exception:  # noqa: BLE001
        pass
    return {_norm(n) for n in names if n and len(_norm(n)) >= 4}


#: What a search must not look like: a path or file, an address, or an
#: identifier (a sample, a record, a long number).
_REFUSED_SHAPES = (
    (re.compile(r"(^|\s)(~|\.{1,2})?/\S|\\|\w/\w+/"), "a path"),
    (re.compile(r"\b\w[\w-]*\.(py|r|rmd|csv|tsv|xlsx?|h5ad|h5|rds|ipynb|md|txt|bam|vcf|fastq|gz)\b",
                re.I), "a file name"),
    (re.compile(r"https?://|www\.|\S+@\S+\.\w+", re.I), "an address"),
    (re.compile(r"\b[A-Za-z]{1,5}[-_]?\d{4,}\b|\d{6,}"), "an identifier or a long number"),
    # A search is put into a web address by whoever sends it; these would
    # change what that address asks for.
    (re.compile(r"[&#%=;<>{}|`$]"), "part of a web address or a command (one of & # % = ; < > { } | ` $)"),
)

#: A line break, a tab or any other control character. A value holding one
#: could pass for a second line of a command's output, or hide part of
#: itself on the screen where a person approves it.
CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")


def one_line(value: object) -> tuple[str, bool]:
    """``value`` as one line of text, and whether it had to be changed to get
    there (it held a control character). Callers refuse the second case."""
    text = str(value or "").strip()
    return " ".join(CONTROL.sub(" ", text).split()), bool(CONTROL.search(text))


def search_problems(search: str, private: set[str]) -> list[str]:
    """Why ``search`` may not be sent, or [] when it may."""
    out: list[str] = []
    if len(search) > MAX_SEARCH_CHARS:
        out.append(f"is {len(search)} characters; at most {MAX_SEARCH_CHARS}")
    padded = f" {_norm(search)} "
    hit = sorted(w for w in private if f" {w} " in padded or (len(w) >= 6 and w in padded))
    if hit:
        out.append(f"names the project ({', '.join(hit)})")
    for pattern, what in _REFUSED_SHAPES:
        if pattern.search(search):
            out.append(f"looks like {what}")
    return out


def searches_hash(goals: list[Goal]) -> str:
    """A fingerprint of every search and the goal it sits under, so an edit
    after approval is noticed. Built from JSON, so two values never pass for
    one."""
    text = json.dumps([list(g.searches) for g in goals], ensure_ascii=True,
                      separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _searches_hash_2026_11(goals: list[Goal]) -> str:
    """The fingerprint written before 2026-12, still accepted so that an
    approval given then stands. Safe to accept now that a search holding a
    line break is refused before this is reached."""
    text = "\n".join(" ".join(s.split()) for g in goals for s in g.searches)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def profile_path(repo: Path) -> Path | None:
    """The repository's watch profile: ``bookworm_watch.md``, else the older
    ``lookout_profile.md`` (same format), else None."""
    repo = Path(repo).expanduser()
    for name in PROFILE_FILENAMES:
        if (repo / name).is_file():
            return repo / name
    return None


def read_profile(repo: Path, *, today: _dt.date | None = None,
                 private_words: set[str] | None = None) -> Profile | None:
    """The repository's watch profile, checked, or None when there is none."""
    repo = Path(repo).expanduser()
    path = profile_path(repo)
    if path is None:
        return None
    try:
        data, _ = _front_matter(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        return Profile(path=path, goals=[], problems=[f"cannot read it: {exc}"])
    prof = Profile(path=path, goals=[],
                   approved_by=str(data.get("approved_by") or "").strip(),
                   approved=str(data.get("approved") or "").strip())
    approved_hash = str(data.get("approved_hash") or "").strip()
    raw_goals = data.get("goals") or []
    if not isinstance(raw_goals, list):
        prof.problems.append("goals: must be a list")
        raw_goals = []
    private = private_words if private_words is not None else _private_words(repo)
    for i, g in enumerate(raw_goals, 1):
        if not isinstance(g, dict):
            prof.problems.append(f"goal {i}: must have a goal line and searches")
            continue
        text, bad = one_line(g.get("goal"))
        if bad:
            prof.problems.append(f"goal {i}: the goal line holds a line break, a tab or a "
                                 "control character; write it on one line")
        raw = g.get("searches") or []
        searches = []
        for s in (raw if isinstance(raw, list) else [raw]):
            s, bad = one_line(s)
            if bad:
                prof.problems.append(f"goal {i}: a search holds a line break, a tab or a "
                                     "control character; write it on one line")
            if s:
                searches.append(s)
        if not text:
            prof.problems.append(f"goal {i}: the goal line is empty")
        if not searches:
            prof.problems.append(f"goal {i}: no searches")
        if len(searches) > MAX_SEARCHES_PER_GOAL:
            prof.problems.append(f"goal {i}: {len(searches)} searches; at most "
                                 f"{MAX_SEARCHES_PER_GOAL}")
        for s in searches:
            for why in search_problems(s, private):
                prof.problems.append(f"goal {i}: the search {s!r} {why}; searches are "
                                     "sent outside")
        if text or searches:
            prof.goals.append(Goal(goal=text, searches=searches))
    if not prof.goals:
        prof.problems.append("no goals yet")
    if len(prof.goals) > MAX_GOALS:
        prof.problems.append(f"{len(prof.goals)} goals; at most {MAX_GOALS}")
    if not prof.approved_by or not prof.approved:
        prof.problems.append(f"not approved yet ({APPROVE})")
    elif approved_hash not in (searches_hash(prof.goals), _searches_hash_2026_11(prof.goals)):
        prof.problems.append("not approved yet: the searches changed after approval, or "
                             f"it was approved by hand ({APPROVE})")
    else:
        try:
            when = _dt.date.fromisoformat(prof.approved)
        except ValueError:
            prof.problems.append(f"approved: {prof.approved!r} is not YYYY-MM-DD")
        else:
            age = ((today or _dt.date.today()) - when).days
            if age > PROFILE_STALE_DAYS:
                prof.warnings.append(f"approved {age} days ago; the project may have "
                                     "moved on (ask the bookworm to re-draft it)")
    return prof


def stamp_approval(path: Path, handle: str, fingerprint: str, *,
                   today: _dt.date | None = None) -> None:
    """Write ``approved_by``, ``approved`` and ``approved_hash`` into a file's
    front matter, keeping every other line as the person wrote it."""
    handle = "@" + handle.strip().lstrip("@")
    date = (today or _dt.date.today()).isoformat()
    text = Path(path).read_text(encoding="utf-8")
    end = text.find("\n---", 3)
    head, rest = text[:end], text[end:]
    for key, value in (("approved_by", f"'{handle}'"), ("approved", f"'{date}'"),
                       ("approved_hash", f"'{fingerprint}'")):
        pattern = re.compile(rf"^{key}:.*$", re.M)
        if pattern.search(head):
            head = pattern.sub(f"{key}: {value}", head, count=1)
        else:
            head = head + f"\n{key}: {value}"
    Path(path).write_text(head + rest, encoding="utf-8")


def approve_profile(repo: Path, handle: str, *, today: _dt.date | None = None) -> Path:
    """Stamp ``approved_by`` and ``approved`` in the profile, keeping the rest.

    Only the three stamp lines are rewritten, so the person's own comments and layout
    survive. Refuses a profile with problems other than not being approved.
    """
    repo = Path(repo).expanduser()
    prof = read_profile(repo)
    if prof is None:
        raise FileNotFoundError(f"no {PROFILE_FILENAME} in {repo}")
    blocking = [p for p in prof.problems if not p.startswith("not approved")
                and not p.startswith("approved:")]
    if blocking:
        raise ValueError("; ".join(blocking))
    stamp_approval(prof.path, handle, searches_hash(prof.goals), today=today)
    return prof.path


# --- a repository's own switch -------------------------------------------------


def set_repo_switch(repo: Path, key: str, on: bool) -> Path:
    """Write ``<key>: on|off`` in the repository's ``.murmurent.yaml``, keeping a
    block's other lines (``mode``, ``sensitive_ok_by``). Raises
    ``FileNotFoundError`` when the repository has no marker. The file is
    committed with the repository, so this changes the setting for every
    member once it is pushed."""
    from .repo_ready import read_marker, update_marker
    repo = Path(repo).expanduser()
    f = repo / ".murmurent.yaml"
    if f.is_symlink() or (f.exists() and not f.is_file()):
        # A cloned repository could ship its marker as a link to some other
        # file, which this write would then replace.
        raise FileNotFoundError(f"{f} is a link, not a file; not written")
    marker = read_marker(repo)
    if marker is None:
        raise FileNotFoundError(f"{repo} has no .murmurent.yaml; make it murmurent-ready "
                                "first (murmurent repo adopt)")
    current = marker.get(key)
    if isinstance(current, dict):
        value: Any = dict(current)
        value["enabled"] = "on" if on else "off"
    else:
        value = "on" if on else "off"
    update_marker(repo, {key: value})
    return repo / ".murmurent.yaml"


# --- reports kept on this computer ---------------------------------------------
#
# A timed run files its report as a GitHub issue where that is safe. Where it
# is not (the bookworm's watch in a public repository: the issue would show
# what a project is reading), the report is kept here instead, and the
# dashboard reads both.

MAX_REPORT_BYTES = 200_000
REPORTS_KEPT = 30


def reports_dir(repo: Path, agent: str, root: Path | None = None) -> Path:
    base = Path(root) if root is not None else Path.home() / ".murmurent" / "watch_reports"
    full = Path(repo).expanduser().resolve()
    name = re.sub(r"[^A-Za-z0-9_-]+", "_", full.name).strip("_") or "repo"
    # The folder's whole path is part of the name, so two clones that share a
    # folder name (one public, one private) never share reports.
    tag = hashlib.sha256(str(full).encode("utf-8")).hexdigest()[:8]
    return base / re.sub(r"[^a-z_]+", "", agent) / f"{name}_{tag}"


def save_report(repo: Path, agent: str, text: str, *, now: _dt.datetime | None = None,
                root: Path | None = None) -> Path:
    """Keep one report on this computer; returns the file. Older ones beyond
    ``REPORTS_KEPT`` are left alone (nothing here deletes)."""
    text = (text or "").strip()
    if not text:
        raise ValueError("the report is empty")
    if len(text.encode("utf-8")) > MAX_REPORT_BYTES:
        raise ValueError(f"the report is over {MAX_REPORT_BYTES // 1000} kB")
    folder = reports_dir(repo, agent, root)
    for part in (folder.parent.parent, folder.parent, folder):
        part.mkdir(parents=True, exist_ok=True, mode=0o700)
    when = now or _dt.datetime.now().astimezone()
    path = folder / (when.strftime("%Y-%m-%d_%H%M%S") + ".md")
    n = 1
    while path.exists():
        n += 1
        path = folder / (when.strftime("%Y-%m-%d_%H%M%S") + f"_{n}.md")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as out:
        out.write(text + "\n")
    return path


def local_reports(repo: Path, agent: str, *, limit: int = 5,
                  root: Path | None = None) -> list[dict]:
    """The newest reports kept here, shaped like ``gh issue list --json`` rows
    (no number, no url) so one summariser reads both."""
    folder = reports_dir(repo, agent, root)
    out: list[dict] = []
    try:
        files = sorted(folder.glob("*.md"), reverse=True)[:limit]
    except OSError:
        return out
    for f in files:
        m = re.match(r"(\d{4}-\d{2}-\d{2})_(\d{2})(\d{2})(\d{2})", f.name)
        if not m:
            continue
        try:
            body = f.read_text(encoding="utf-8")[:MAX_REPORT_BYTES]
        except OSError:
            continue
        out.append({"number": None, "url": "", "state": "local", "title": "",
                    "createdAt": f"{m.group(1)}T{m.group(2)}:{m.group(3)}:{m.group(4)}",
                    "body": body, "comments": [], "local_path": str(f)})
    return out
