"""
Purpose: The lookout's deterministic half: whether it runs in a repository
         and which of its jobs it does there.
Author: Mike Hallett (with Claude Code)
Date: 2026-11-30
Input: A repository's ``.murmurent.yaml`` (its ``lookout:`` setting and
       sensitivity), its project record and this machine's
       ``~/.murmurent/machine.yaml`` (``lookout: off``).
Output: A :class:`Decision` (run or not, which job, why); ``murmurent
        lookout`` prints it.

The lookout's job is picked by the repository it is run in:

- ``dev``: murmurent's own development repository, which declares it in its
  ``.murmurent.yaml`` (``lookout: {mode: dev}``; the release withholds that
  file). New agentic-AI techniques for murmurent itself, from the watch list.
  On unless turned off.
- ``research``: any other repository. The lookout does nothing there yet.
  Until 2026-12 this was a literature watch; that is the bookworm's job now
  (``core/bookworm_watch.py``, ``murmurent bookworm watch``), with the same
  approved profile (``core/watch.py``).
- ``release``: a copy of the release (it carries ``agents/lookout.md`` but no
  ``dev`` declaration). Off.

A member may turn the lookout off for every repository on their machine; that
wins over any repository's setting.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .watch import (SENSITIVE_TIERS, Decision, _word, machine_switch,  # noqa: F401
                    repo_sensitivity, set_machine_switch)

MODES = ("dev", "research", "release")
DEFAULT_ON = {"dev": True, "research": False, "release": False}
#: Why the lookout stops in a research repository, and where the job went.
MOVED = ("watching a project's literature is the bookworm's job now: "
         "murmurent bookworm watch status")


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
    if mode == "research":
        d.reasons.append(MOVED)
        return d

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
    - ``profile`` and ``profile_detail``: always empty now; kept so the panel
      that reads them does not change until it shows the bookworm's watch.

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
