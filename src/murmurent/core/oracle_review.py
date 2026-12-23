"""
Purpose: Review pass over the Oracle (``murmurent oracle review``). Reads the
         entries of the personal Oracle, the Lab Oracle, or both, and lists
         what a person may want to look at again: entries that fail the
         schema, likely duplicates, ``related:`` links that point at nothing,
         and old entries nobody has revisited. Every finding is a proposal.
         Nothing in this module writes to, renames or deletes an entry.
Author: Vaibhav Gupta (with Claude Code)
Date: 2026-12-23
Input: one or two Oracle folders of Markdown entries with YAML frontmatter
       (rules/oracle_schema.md).
Output: a list of :class:`Finding` and a Markdown report built from it.

Design notes:
  - No model call and no network. Duplicates are found by comparing titles
    and by the overlap of three-word runs between two bodies.
  - The report never carries the text of an entry. A finding on a
    ``restricted`` or ``protected`` entry names the file only, and is left out
    of a report written outside the personal vault.
  - The personal vault is not pulled from its remote first (the search server
    does that); a review reads what is on disk and changes nothing.
"""

from __future__ import annotations

import datetime as _dt
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from . import sensitivity as _sens
from .oracle_publish import REQUIRED_FIELDS

SCHEMA = "schema"
DUPLICATE = "duplicate"
BROKEN_LINK = "broken_link"
STALE = "stale"

#: Order and heading of each kind of finding in the report.
KIND_HEADINGS: dict[str, str] = {
    SCHEMA: "Entries that do not follow the schema",
    BROKEN_LINK: "Links that point at nothing",
    DUPLICATE: "Likely duplicates",
    STALE: "Old entries nobody has revisited",
}

VALID_SENSITIVITIES: frozenset[str] = frozenset({"standard", "restricted", "protected"})
DEFAULT_STALE_DAYS = 365
#: Share of three-word runs two bodies must have in common to be called
#: near-identical (intersection over union).
BODY_OVERLAP_THRESHOLD = 0.8
#: Share of title words two entries of one project with the same tags must
#: have in common to be called an overlap.
TITLE_OVERLAP_THRESHOLD = 0.6
#: Bodies shorter than this many words are not compared: two one-line notes
#: share most of their words by chance.
MIN_BODY_WORDS = 20
SHINGLE_WORDS = 3
SKIPPED_NAMES: frozenset[str] = frozenset({"MEMORY.md", "README.md"})
INDEX_NAME = "MEMORY.md"

_FRONTMATTER_RE = re.compile(r"^---\n(.*?)\n---\n?(.*)", re.DOTALL)
_WIKILINK_RE = re.compile(r"\[\[([^\]]+)\]\]")
_ISO_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
_HEADING_RE = re.compile(r"^#{1,6}\s+(.*)$", re.MULTILINE)
_WORD_RE = re.compile(r"[a-z0-9]+")


@dataclass(frozen=True)
class Finding:
    """One thing a person may want to look at. Never carries entry text."""

    kind: str                     # SCHEMA | DUPLICATE | BROKEN_LINK | STALE
    tier: str                     # "personal" | "lab"
    files: tuple[str, ...]        # file names relative to the tier's folder
    problem: str                  # what was found, in plain words
    proposal: str                 # what a person could do about it
    is_sensitive: bool = False    # a restricted or protected entry is involved


@dataclass
class ReviewResult:
    """Everything one review found, plus what it looked at."""

    findings: list[Finding] = field(default_factory=list)
    entries_read: dict[str, int] = field(default_factory=dict)   # tier -> count
    folders: dict[str, str] = field(default_factory=dict)        # tier -> path


@dataclass
class _Entry:
    tier: str
    path: Path
    name: str                      # path relative to the tier folder
    meta: dict[str, Any] | None    # None: no readable frontmatter
    body: str
    schema_problem: str = ""       # set when meta is None

    @property
    def is_sensitive(self) -> bool:
        """True unless the entry says ``standard``. An entry with no readable
        label, or a label that is not one of the three, could be anything."""
        if not self.meta:
            return True
        return _sens.normalize(self.meta.get("sensitivity")) != "standard"

    @property
    def is_superseded(self) -> bool:
        return bool(self.meta and self.meta.get("superseded_by"))


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------


def _entry_paths(folder: Path, tier: str) -> list[Path]:
    """Entry files of one tier: the same files the search server reads."""
    if tier == "lab":
        paths = folder.glob("*.md")
    else:
        paths = (p for p in folder.rglob("*.md") if "drafts" not in p.relative_to(folder).parts)
    return sorted(p for p in paths if p.name not in SKIPPED_NAMES)


def _read_entry(tier: str, folder: Path, path: Path) -> _Entry | None:
    name = path.relative_to(folder).as_posix()
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return _Entry(tier, path, name, None, "", "the file could not be read")
    m = _FRONTMATTER_RE.match(text)
    if not m:
        return _Entry(tier, path, name, None, text,
                      "no frontmatter block (the file must start with `---` ... `---`)")
    try:
        meta = yaml.safe_load(m.group(1)) or {}
    except yaml.YAMLError:
        return _Entry(tier, path, name, None, m.group(2), "the frontmatter is not valid YAML")
    if not isinstance(meta, dict):
        return _Entry(tier, path, name, None, m.group(2),
                      "the frontmatter is not a list of `field: value` lines")
    return _Entry(tier, path, name, meta, m.group(2))


def _as_date(value: Any) -> _dt.date | None:
    """A frontmatter value as a date, or ``None`` when it is not one."""
    if isinstance(value, _dt.datetime):
        return value.date()
    if isinstance(value, _dt.date):
        return value
    if isinstance(value, str):
        try:
            return _dt.date.fromisoformat(value.strip())
        except ValueError:
            return None
    return None


def _link_targets(value: Any) -> list[str]:
    """Wikilink targets in a frontmatter value: ``[[a|shown]]`` gives ``a``.

    A value written without brackets (``related: [other_entry]``) is taken as
    a target too, since that is what its author meant.
    """
    items = value if isinstance(value, list) else [value]
    targets: list[str] = []
    for item in items:
        if item in (None, ""):
            continue
        text = str(item)
        found = _WIKILINK_RE.findall(text)
        for raw in found or [text]:
            target = raw.split("|", 1)[0].split("#", 1)[0].strip()
            if target:
                targets.append(target)
    return targets


def _known_targets(roots: list[Path]) -> set[str]:
    """Every name a wikilink may resolve to under ``roots``.

    Obsidian resolves ``[[note]]`` by file name and ``[[folder/note]]`` by
    path, with or without ``.md``; names are compared without regard to case.
    """
    known: set[str] = set()
    for root in roots:
        try:
            files = list(root.rglob("*.md"))
        except OSError:
            continue
        for f in files:
            rel = f.relative_to(root).with_suffix("")
            known.add(f.stem.lower())
            parts = rel.parts
            for i in range(len(parts)):
                known.add("/".join(parts[i:]).lower())
    return known


def _resolves(target: str, known: set[str]) -> bool:
    return target.removesuffix(".md").strip("/").lower() in known


# ---------------------------------------------------------------------------
# The four checks
# ---------------------------------------------------------------------------


def _check_schema(e: _Entry) -> list[Finding]:
    def make(problem: str, proposal: str) -> Finding:
        return Finding(SCHEMA, e.tier, (e.name,), problem, proposal, e.is_sensitive)

    if e.meta is None:
        return [make(e.schema_problem,
                     "Add the required fields at the top of the file (rules/oracle_schema.md). "
                     "Until then a search does not return this entry.")]
    out: list[Finding] = []
    meta = e.meta
    missing = [f for f in REQUIRED_FIELDS if meta.get(f) in (None, "", [])]
    if missing:
        out.append(make(f"missing required field(s): {', '.join(missing)}",
                        "Fill them in."))
    if "date" not in missing and _as_date(meta.get("date")) is None:
        out.append(make("`date` is not a date written YYYY-MM-DD",
                        "Write the day the entry was first recorded."))
    if "sensitivity" not in missing and (
        _sens.normalize(meta.get("sensitivity")) not in VALID_SENSITIVITIES
    ):
        out.append(make("`sensitivity` is not one of standard, restricted, protected",
                        "Choose one of the three."))
    for name in ("tags", "sources"):
        if name not in missing and not isinstance(meta.get(name), list):
            out.append(make(f"`{name}` is not a list", f"Write it as a list: `{name}: [a, b]`."))
    reviewed = meta.get("reviewed")
    if reviewed not in (None, ""):
        reviewed_on = _as_date(reviewed)
        written_on = _as_date(meta.get("date"))
        if reviewed_on is None:
            out.append(make("`reviewed` is not a date written YYYY-MM-DD",
                            "Write the day someone last confirmed the entry."))
        elif written_on is not None and reviewed_on < written_on:
            out.append(make("`reviewed` is earlier than `date`",
                            "Correct whichever of the two is wrong."))
    return out


def _check_links(e: _Entry, known: set[str]) -> list[Finding]:
    if not e.meta:
        return []
    out: list[Finding] = []
    for field_name, proposal in (
        ("related", "Point the link at the entry that was meant, or remove it."),
        ("superseded_by", "Point it at the entry that replaces this one."),
    ):
        for target in _link_targets(e.meta.get(field_name)):
            if not _resolves(target, known):
                out.append(Finding(
                    BROKEN_LINK, e.tier, (e.name,),
                    f"`{field_name}` names [[{target}]], and no note has that name",
                    proposal, e.is_sensitive))
    return out


def _check_index(tier: str, folder: Path, known: set[str]) -> list[Finding]:
    """Links in the index file (``MEMORY.md``) that point at nothing."""
    index = folder / INDEX_NAME
    try:
        text = index.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    out: list[Finding] = []
    seen: set[str] = set()
    for raw in _WIKILINK_RE.findall(text):
        target = raw.split("|", 1)[0].split("#", 1)[0].strip()
        if not target or target in seen or _resolves(target, known):
            continue
        seen.add(target)
        out.append(Finding(
            BROKEN_LINK, tier, (INDEX_NAME,),
            f"the index lists [[{target}]], and no note has that name",
            "Remove the line, or point it at the entry that was meant.",
            # An index line may describe a sensitive entry, so stay cautious.
            tier == "personal"))
    return out


def _words(text: str) -> list[str]:
    return _WORD_RE.findall(text.lower())


def _shingles(text: str) -> frozenset[tuple[str, ...]]:
    words = _words(text)
    if len(words) < MIN_BODY_WORDS:
        return frozenset()
    return frozenset(
        tuple(words[i:i + SHINGLE_WORDS]) for i in range(len(words) - SHINGLE_WORDS + 1)
    )


def _overlap(a: frozenset, b: frozenset) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _check_duplicates(entries: list[_Entry]) -> list[Finding]:
    """Pairs of entries in one tier that look like the same note twice."""
    live = [e for e in entries if e.meta and not e.is_superseded]
    titles = [frozenset(_words(str(e.meta.get("title") or ""))) for e in live]
    title_keys = [" ".join(_words(str(e.meta.get("title") or ""))) for e in live]
    bodies = [_shingles(e.body) for e in live]
    out: list[Finding] = []
    for i, a in enumerate(live):
        for j in range(i + 1, len(live)):
            b = live[j]
            if title_keys[i] and title_keys[i] == title_keys[j]:
                why = "the two have the same title"
            elif _overlap(bodies[i], bodies[j]) >= BODY_OVERLAP_THRESHOLD:
                why = "the two have nearly the same text"
            elif (
                a.meta.get("project") == b.meta.get("project")
                and _tag_set(a) and _tag_set(a) == _tag_set(b)
                and _overlap(titles[i], titles[j]) >= TITLE_OVERLAP_THRESHOLD
            ):
                why = "the two share a project, their tags and most of their title"
            else:
                continue
            out.append(Finding(
                DUPLICATE, a.tier, (a.name, b.name), why,
                "Read both. If they say the same thing, keep one and set "
                "`superseded_by` on the other; if they differ, link them with `related`.",
                a.is_sensitive or b.is_sensitive))
    return out


def _tag_set(e: _Entry) -> frozenset[str]:
    tags = e.meta.get("tags") if e.meta else None
    return frozenset(str(t).lower() for t in tags) if isinstance(tags, list) else frozenset()


def _last_revisit(e: _Entry, written_on: _dt.date) -> _dt.date:
    """The latest day the entry shows a sign of being looked at again: its
    ``reviewed`` field, or a heading in the body that carries a later date
    (the schema's "dated section")."""
    latest = written_on
    reviewed_on = _as_date(e.meta.get("reviewed")) if e.meta else None
    if reviewed_on is not None and reviewed_on > latest:
        latest = reviewed_on
    for heading in _HEADING_RE.findall(e.body):
        for text in _ISO_DATE_RE.findall(heading):
            day = _as_date(text)
            if day is not None and day > latest:
                latest = day
    return latest


def _check_stale(e: _Entry, today: _dt.date, stale_days: int) -> list[Finding]:
    if not e.meta or e.is_superseded:
        return []
    written_on = _as_date(e.meta.get("date"))
    if written_on is None:
        return []
    last = _last_revisit(e, written_on)
    age = (today - last).days
    if age <= stale_days:
        return []
    if last == written_on:
        problem = f"written {written_on.isoformat()} ({age} days ago) and not revisited since"
    else:
        problem = (f"written {written_on.isoformat()}, last revisited {last.isoformat()} "
                   f"({age} days ago)")
    return [Finding(
        STALE, e.tier, (e.name,), problem,
        "Check that it is still true. If it is, set `reviewed` to today's date. If it has "
        "changed, add a dated section to the body. If another entry replaced it, set "
        "`superseded_by`.",
        e.is_sensitive)]


# ---------------------------------------------------------------------------
# Entry points
# ---------------------------------------------------------------------------


def review(
    folders: dict[str, Path],
    *,
    today: _dt.date | None = None,
    stale_days: int = DEFAULT_STALE_DAYS,
    link_roots: dict[str, list[Path]] | None = None,
) -> ReviewResult:
    """Review the Oracle folders given and return what was found.

    Parameters
    ----------
    folders
        Tier name (``"personal"`` or ``"lab"``) to that tier's Oracle folder.
    today
        The day to measure age from. Defaults to the current day.
    stale_days
        An entry not revisited for more than this many days is listed.
    link_roots
        Per tier, further folders in which a link may find its note (the whole
        vault, for the personal tier). The tier's own folder always counts.

    Notes
    -----
    Read-only: this function opens files for reading and does nothing else.
    Duplicates are looked for inside one tier only, because a published entry
    is expected to exist in the personal vault and the Lab Oracle both.
    """
    today = today or _dt.date.today()
    result = ReviewResult()
    for tier, folder in folders.items():
        result.folders[tier] = str(folder)
        if not folder.is_dir():
            result.entries_read[tier] = 0
            continue
        entries = [e for p in _entry_paths(folder, tier)
                   if (e := _read_entry(tier, folder, p)) is not None]
        result.entries_read[tier] = len(entries)
        known = _known_targets([folder, *((link_roots or {}).get(tier, []))])
        for e in entries:
            result.findings.extend(_check_schema(e))
            result.findings.extend(_check_links(e, known))
            result.findings.extend(_check_stale(e, today, stale_days))
        result.findings.extend(_check_index(tier, folder, known))
        result.findings.extend(_check_duplicates(entries))
    return result


def render_report(
    result: ReviewResult,
    *,
    today: _dt.date | None = None,
    stale_days: int = DEFAULT_STALE_DAYS,
    include_sensitive: bool = True,
) -> str:
    """The review as Markdown: a count, then each finding with its proposal.

    With ``include_sensitive=False``, findings on restricted and protected
    entries are counted and not shown, so the report may be stored outside the
    personal vault.
    """
    today = today or _dt.date.today()
    shown = [f for f in result.findings if include_sensitive or not f.is_sensitive]
    hidden = len(result.findings) - len(shown)
    read = ", ".join(f"{n} {tier}" for tier, n in result.entries_read.items()) or "none"
    lines = [
        f"# Oracle review, {today.isoformat()}",
        "",
        f"Entries read: {read}. Findings: {len(result.findings)}.",
        "Nothing was changed. Each finding is a proposal for a person to accept or not.",
    ]
    if hidden:
        lines.append(
            f"{hidden} finding(s) on entries that are restricted, protected or carry no "
            "readable sensitivity are left out of this copy, because it is stored outside "
            "your personal vault. Run the review without `--out` to see them."
        )
    for kind, heading in KIND_HEADINGS.items():
        of_kind = [f for f in shown if f.kind == kind]
        if not of_kind:
            continue
        title = f"{heading} ({len(of_kind)})"
        if kind == STALE:
            title = f"{heading} in {stale_days} days ({len(of_kind)})"
        lines += ["", f"## {title}", ""]
        for f in of_kind:
            files = " and ".join(f"`{name}`" for name in f.files)
            lines.append(f"- [{f.tier}] {files}: {f.problem}.")
            lines.append(f"  Proposal: {f.proposal}")
    if not result.findings:
        lines += ["", "Nothing to propose."]
    return "\n".join(lines) + "\n"
