"""
Purpose: The lookout's deterministic half: whether it runs in a repository,
         which of its jobs it does there, and the research profile that is the
         only source of what a research run may search for.
Author: Mike Hallett (with Claude Code)
Date: 2026-11-30
Input: A repository's ``.murmurent.yaml`` (its ``lookout:`` setting and
       sensitivity), its project record, this machine's
       ``~/.murmurent/machine.yaml`` (``lookout: off``) and the repository's
       ``lookout_profile.md``.
Output: A :class:`Decision` (run or not, which job, why) and the profile's
        goals and searches; ``murmurent lookout`` prints them.

The lookout has three jobs, picked by the repository it is run in:

- ``dev``: murmurent's own development repository, which declares it in its
  ``.murmurent.yaml`` (``lookout: {mode: dev}``; the release withholds that
  file). New agentic-AI techniques for murmurent itself, from the watch list.
  On unless turned off.
- ``research``: any other repository. New papers, preprints and tools for the
  project's own goals, searched only with the searches a person approved in
  ``lookout_profile.md``. Off unless turned on, because a search query leaves
  the machine and a project's aims are often unpublished.
- ``release``: a copy of the release (it carries ``agents/lookout.md`` but no
  ``dev`` declaration), to be told what murmurent_dev has added since. Off;
  the agent's instructions for it come later.

A member may turn the lookout off for every repository on their machine; that
wins over any repository's setting.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

MODES = ("dev", "research", "release")
DEFAULT_ON = {"dev": True, "research": False, "release": False}
PROFILE_FILENAME = "lookout_profile.md"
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

    def headline(self) -> str:
        if self.run:
            return f"RUN {self.mode}"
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


# --- the setting -----------------------------------------------------------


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
    if mode and mode not in MODES:
        problems.append(f"lookout.mode: {mode!r} is not one of {', '.join(MODES)}; ignored")
        mode = ""
    ok_by = str(raw.get("sensitive_ok_by") or "").strip()
    unknown = sorted(set(raw) - {"enabled", "mode", "sensitive_ok_by"})
    if unknown:
        problems.append(f"lookout: unknown field(s) {', '.join(unknown)}; ignored")
    return enabled, mode, ok_by, problems


def detect_mode(repo: Path) -> str:
    """The job for a repository whose marker names none.

    ``dev`` is never inferred: murmurent_dev declares it in its own
    ``.murmurent.yaml`` (``lookout: {mode: dev}``), which the release withholds.
    A repository that carries the lookout's own files without that declaration
    is a copy of the release (``release``, off); anything else is ``research``.
    """
    repo = Path(repo)
    if (repo / "agents" / "lookout.md").is_file():
        return "release"
    return "research"


def machine_setting(path: Path | None = None) -> bool | None:
    """This machine's ``lookout:`` line in machine.yaml: True, False or None."""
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
    return _word(data.get("lookout")) if isinstance(data, dict) else False


def set_machine_setting(on: bool, path: Path | None = None) -> Path:
    if path is None:
        from .repo import MACHINE_SETTINGS_FILE
        path = MACHINE_SETTINGS_FILE
    path = Path(path)
    data: dict = {}
    if path.is_file():
        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
        data = loaded if isinstance(loaded, dict) else {}
    data["lookout"] = "on" if on else "off"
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


def decide(repo: Path, *, marker: dict | None = None, machine: bool | None = ...,
           sensitivity: str | None = None, projects: list | None = None) -> Decision:
    """Whether the lookout runs in ``repo``, which job, and why.

    ``machine`` and ``sensitivity`` may be passed to keep a test off this
    machine's files and lab records; by default they are read.
    """
    repo = Path(repo).expanduser()
    if marker is None:
        from .repo_ready import read_marker
        marker = read_marker(repo) or {}
    enabled, mode, ok_by, problems = parse_setting(marker.get("lookout"))
    source = "the repository's .murmurent.yaml"
    if not mode:
        mode = detect_mode(repo)
        why_mode = ("a copy of the murmurent release" if mode == "release"
                    else "a research repository")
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

    d.run = True
    d.reasons.append("on" + (" (the default for this job)" if enabled is None else ""))
    return d


# --- the research profile ---------------------------------------------------


PROFILE_TEMPLATE = """\
---
# The lookout's research profile for this repository. A research run searches
# with the searches below, word for word, and nothing else: they are the only
# text about this project that leaves the machine. Write them in public terms
# (a method, a tissue, a disease, a question), never the project's name, a
# person's, a sample identifier or an unpublished result.
#
# At most five goals, each with at most four searches. The goal line is for
# the lookout's judging and stays here; only the searches are sent.
# When you are happy with it: murmurent lookout approve (in a terminal; it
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
Notes for the lookout (optional, never searched): papers the project already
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
)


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
    """A fingerprint of every search, so an edit after approval is noticed."""
    text = "\n".join(" ".join(s.split()) for g in goals for s in g.searches)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def read_profile(repo: Path, *, today: _dt.date | None = None,
                 private_words: set[str] | None = None) -> Profile | None:
    """The repository's research profile, checked, or None when there is none."""
    repo = Path(repo).expanduser()
    path = repo / PROFILE_FILENAME
    if not path.is_file():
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
        text = str(g.get("goal") or "").strip()
        searches = [str(s).strip() for s in (g.get("searches") or []) if str(s or "").strip()]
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
        prof.problems.append("not approved yet (murmurent lookout approve)")
    elif approved_hash != searches_hash(prof.goals):
        prof.problems.append("not approved yet: the searches changed after approval, or "
                             "it was approved by hand (murmurent lookout approve)")
    else:
        try:
            when = _dt.date.fromisoformat(prof.approved)
        except ValueError:
            prof.problems.append(f"approved: {prof.approved!r} is not YYYY-MM-DD")
        else:
            age = ((today or _dt.date.today()) - when).days
            if age > PROFILE_STALE_DAYS:
                prof.warnings.append(f"approved {age} days ago; the project may have "
                                     "moved on (ask the lookout to re-draft it)")
    return prof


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
    handle = "@" + handle.strip().lstrip("@")
    date = (today or _dt.date.today()).isoformat()
    text = prof.path.read_text(encoding="utf-8")
    end = text.find("\n---", 3)
    head, rest = text[:end], text[end:]
    for key, value in (("approved_by", f"'{handle}'"), ("approved", f"'{date}'"),
                       ("approved_hash", f"'{searches_hash(prof.goals)}'")):
        pattern = re.compile(rf"^{key}:.*$", re.M)
        if pattern.search(head):
            head = pattern.sub(f"{key}: {value}", head, count=1)
        else:
            head = head + f"\n{key}: {value}"
    prof.path.write_text(head + rest, encoding="utf-8")
    return prof.path


# --- for the dashboard --------------------------------------------------------


def dashboard_state(repo: Path, *, machine: bool | None = ...,
                    projects: list | None = None) -> dict | None:
    """What the dashboard's Repos panel shows about the lookout for one clone.

    ``None`` when the repository has no ``.murmurent.yaml`` (the lookout never
    runs there). Otherwise a small dict:

    - ``asked``: the repository's own setting has the lookout on (turned on, or
      the dev job, which is on unless turned off);
    - ``run``: it would actually run now (``asked``, and neither this
      computer's switch nor the sensitivity gate stops it);
    - ``job``, ``why`` (the last reason, in plain words);
    - ``profile``: for the research job, ``none``, ``not ready`` or
      ``approved``, with ``profile_detail``.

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
        state = {"asked": asked, "run": d.run, "job": d.mode,
                 "why": d.reasons[-1] if d.reasons else "",
                 "profile": "", "profile_detail": ""}
        if d.mode == "research" and asked:
            prof = read_profile(repo)
            if prof is None:
                state["profile"] = "none"
                state["profile_detail"] = (f"no {PROFILE_FILENAME} yet: ask the lookout to "
                                           "draft one; it searches nothing until then")
            elif not prof.ok:
                state["profile"] = "not ready"
                state["profile_detail"] = "; ".join(prof.problems)
            else:
                state["profile"] = "approved"
                state["profile_detail"] = (f"{len(prof.goals)} goals, approved by "
                                           f"{prof.approved_by} on {prof.approved}"
                                           + (f"; {prof.warnings[0]}" if prof.warnings else ""))
        return state
    except Exception:  # noqa: BLE001 - the panel must load whatever one repo holds
        return None


# ---------------------------------------------------------------------------
# Recent reports, for the dashboard's "What the lookout found" panel
# ---------------------------------------------------------------------------

REPORTS_SHOWN = 5          # issues read per repository
ITEMS_SHOWN = 10           # items listed for one report (the agent caps at ten)
_HEADLINE_RE = re.compile(r"^\*\*(Found [^*]+|Nothing new[^*]*|Unknown[^*]*)\*\*\s*(.*)$")
_TITLE_PREFIX_RE = re.compile(r"^Lookout:\s*\d{4}-\d{2}-\d{2}:\s*")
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


def recent_reports(repo: Path, *, limit: int = REPORTS_SHOWN, runner=None) -> dict:
    """The last ``limit`` lookout issues of one clone, summarised.

    One ``gh`` call per repository. Never raises: a clone with no GitHub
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
    slug = github_slug(repo, runner=run)
    if not slug:
        out["error"] = "no GitHub remote, so there are no lookout issues to read"
        return out
    out["slug"] = slug
    out["issues_url"] = (f"https://github.com/{slug}/issues?q=label%3Alookout"
                         "+sort%3Acreated-desc")
    try:
        res = run(["gh", "issue", "list", "--repo", slug, "--label", "lookout",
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
    issues.sort(key=lambda i: i.get("createdAt") or "", reverse=True)
    out["reports"] = [summarise_report(i) for i in issues[:limit]]
    return out
