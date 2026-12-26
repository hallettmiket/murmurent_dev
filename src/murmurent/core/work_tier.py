"""
Purpose: How sensitive the work in hand is, for a decision to send it to
         another model: the most sensitive of the folder, each file, and the
         project named. What cannot be read is refused, never "standard".
Author:  Mike Hallett (with Claude Code)
Date:    2026-12-26
Input:   Every project record of the lab, the repositories' markers and
         addresses, the data folders, and what a file says of itself.
Output:  A :class:`Tier`, or :class:`TierUnknown` with the reason.
"""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from . import sensitivity as _sens

NOT_KNOWN = "no project was found here, so it is taken as standard"
#: Folder names that hold the lab's data wherever the data root is.
DATA_NAMES = frozenset({"immutable", "append_only"})
#: More of them, too ordinary to go by unless the data root is not known.
MORE_DATA_NAMES = frozenset({"raw", "refined", "modifiable", "mothballed", "lab_vm"})


class TierUnknown(Exception):
    """Why the work's sensitivity cannot be told, in words for a person."""


@dataclass
class Tier:
    tier: str = "standard"
    notes: list[str] = field(default_factory=list)
    #: Whether any record, marker or file said so, rather than nothing at all.
    known: bool = False


def data_root() -> Path | None:
    """The lab's data root, or None when this program was not told. A program
    opened by an icon may lack the setting; murmurent's OpenCode plugin has
    it written in."""
    for var in ("MURMURENT_DATA_ROOT", "MURMURENT_LAB_VM_ROOT"):
        if os.environ.get(var):
            return Path(os.environ[var]).expanduser().resolve()
    try:
        from .harness_opencode import OpenCodeProfile

        plugin = OpenCodeProfile().install_paths(Path.home()).hooks
        found = re.search(r'^const DATA_ROOT = "([^"\\]+)"$', plugin.read_text(encoding="utf-8"), re.MULTILINE)
        return Path(found.group(1)).expanduser().resolve() if found else None
    except (OSError, AttributeError, UnicodeDecodeError):
        return None


def _git(folder: Path, *args: str) -> str:
    """What git says of a repository. No answer is not an empty one: git
    refuses a copy another account owns, for one."""
    no = TierUnknown(f"git could not read {folder}, so which project it belongs to is unknown")
    try:
        r = subprocess.run(["git", "-C", str(folder), *args], capture_output=True, text=True, timeout=10, check=False,
                           env={**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
                                "GIT_OPTIONAL_LOCKS": "0"})
    except (OSError, subprocess.SubprocessError) as exc:
        raise no from exc
    if r.returncode != 0:
        raise no
    return r.stdout.strip()


def _addresses(repo: Path) -> list[str]:
    """Every address the repository is fetched from or sent to, whatever each
    is called: a copy need not call its source ``origin``."""
    if not (repo / ".git").exists():
        return []
    lines = _git(repo, "remote", "-v").splitlines()
    return list(dict.fromkeys(re.sub(r" \((?:fetch|push)\).*$", "", x.partition("\t")[2]) for x in lines if "\t" in x))


def _repositories(place: Path) -> list[Path]:
    """Every repository a folder is inside, by a marker or by git."""
    found = [d for d in (place, *place.parents)
             if (d / ".git").exists() or (d / ".murmurent.yaml").is_file() or (d / "CHARTER.md").is_file()]
    home = Path.home().resolve()
    # A home folder kept in git (for its settings files) is not a project.
    return [d for d in found if d not in (home, Path(d.anchor)) or (d / ".murmurent.yaml").is_file()]


def _marker_tier(repo: Path) -> str:
    """What the repository's ``.murmurent.yaml`` gives, "" when it gives none.
    One that is there and cannot be read might have said protected."""
    path = repo / ".murmurent.yaml"
    if not path.exists():
        return ""
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise TierUnknown(f"{path} could not be read, so how sensitive this work is is unknown") from exc
    if data is None:
        return ""
    if not isinstance(data, dict):
        raise TierUnknown(f"{path} is not a list of settings, so how sensitive this work is is unknown")
    if "sensitivity" in data and not str(data["sensitivity"] or "").strip():
        raise TierUnknown(f"{path} has an empty sensitivity, so how sensitive this work is is unknown")
    return str(data.get("sensitivity") or "")


def _charter(repo: Path) -> dict[str, Any]:
    path = repo / "CHARTER.md"
    if not path.is_file():
        return {}
    from . import frontmatter as _fm

    try:
        return dict(_fm.parse_text(path.read_text(encoding="utf-8")).meta or {})
    except Exception as exc:  # noqa: BLE001 - it might have said protected
        raise TierUnknown(f"{path} could not be read, so how sensitive this work is is unknown") from exc


def as_text(raw: bytes) -> str:
    """A file's text whatever it was saved as: UTF-8, or the two-byte form
    (UTF-16) some Windows programs write. A stray byte becomes a mark."""
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", errors="replace")
    head = raw[:4000]
    if len(head) > 3 and head.count(0) > len(head) // 4:      # no mark at the start: every other byte is empty
        return raw.decode("utf-16-le" if head[1::2].count(0) >= head[::2].count(0) else "utf-16-be", errors="replace")
    return raw.decode("utf-8", errors="replace")


def said_of_itself(raw: bytes) -> list[str]:
    """Every ``sensitivity:`` in a file's heading block (between its two
    ``---`` lines), as an Oracle entry has. Read without YAML, so that a
    block with a mistake in it, or a stray byte, still counts."""
    text = as_text(raw).lstrip("\ufeff \t\r\n")
    if not text.startswith("---"):
        return []
    end = re.search(r"^(?:---|\.\.\.)\s*$", text[3:], re.MULTILINE)
    block = text[3:3 + end.start()] if end else text[3:20_000]
    return [m.group(1).strip().strip("\"'").strip() for m in re.finditer(
        r"(?:^|[{,])[ \t]*[\"']?sensitivity[\"']?[ \t]*:[ \t]*([^#,}\r\n]*)", block, re.MULTILINE | re.IGNORECASE)]


def _within(inner: Path, outer: Path) -> bool:
    return inner == outer or outer in inner.parents


def work_tier(folder: Path, files: list[tuple[Path, bytes]], project: str | None = None) -> Tier:
    """The most sensitive tier of everything involved. ``files`` are given
    with what was read from them. Naming a project can raise the tier and
    never lower it. Raises :class:`TierUnknown` when it cannot be told."""
    from . import cert_projects as _cp
    from . import issue_queue as _iq
    from . import project_unit as _pu
    from . import repo as _repo

    out, tiers = Tier(), []

    def add(value: Any, why: str) -> None:
        if not _sens.is_valid(value) or not str(value or "").strip():
            raise TierUnknown(f"{why} gives a sensitivity murmurent does not know")
        tiers.append(_sens.normalize(value))
        note = f"{why}: {tiers[-1]}"
        if note not in out.notes:
            out.notes.append(note)

    pool: list[Any] | None = None

    def records() -> list[Any]:
        nonlocal pool
        if pool is None:
            try:
                pool = _iq._records()
            except Exception as exc:  # noqa: BLE001 - not known to be safe
                why = str(exc) if isinstance(exc, _iq.QueueError) else f"{exc.__class__.__name__}"
                raise TierUnknown(why.replace("the repository's sensitivity", "how sensitive this work is")) from exc
        return pool

    if project:
        named = [p for p in records() if p.name.casefold() == project.strip().casefold()]
        if not named:
            raise TierUnknown(f"there is no record of a project called {project}")
        for p in named:
            add(p.sensitivity, f"project {p.name}")

    folder = folder.resolve()
    places = list(dict.fromkeys([folder, *(p.parent for p, _ in files)]))
    seen: set[Path] = set()
    for place in places:
        for repo in _repositories(place):
            if repo in seen:
                continue
            seen.add(repo)
            marked, charter = _marker_tier(repo), _charter(repo)
            if marked:
                add(marked, f"{repo.name}'s .murmurent.yaml")
            if charter.get("sensitivity") is not None:
                add(charter["sensitivity"], f"{repo.name}'s CHARTER.md")
            names = [repo.name, _repo.repo_name(repo), str(charter.get("project") or "")]
            addresses = _addresses(repo)
            slugs = [s.casefold() for s in map(_iq._slug_in, addresses) if s]
            names += [re.split(r"[/:\\]", a.rstrip("/"))[-1].removesuffix(".git") for a in addresses]
            for slug in slugs or [""]:
                owners = _iq.owning(records(), names, slug)
                if maybe := _iq.unread_owners(records(), names, slug):
                    raise TierUnknown(f"the record of project {maybe[0].name} gives a repository address murmurent "
                                      f"cannot read, and it may be {repo.name}")
                owners += [p for p in records() if p.name.casefold() in {n.casefold() for n in names if n}]
                for p in owners:
                    add(p.sensitivity, f"project {p.name}")

    root = data_root()
    for path in dict.fromkeys([folder, *(p for p, _ in files)]):
        in_root = root is not None and _within(path, root)
        # A repository may have a folder called raw of its own. A name above
        # the outermost repository is the data folders', and still counts.
        around = min((r for r in seen if _within(path, r)), key=lambda r: len(r.parts), default=path)
        looks = bool((DATA_NAMES if root else DATA_NAMES | MORE_DATA_NAMES) & set(around.parts))
        if not (in_root or looks or pool is not None or _has_records(_cp)):
            continue
        owned = False
        for p in records():
            mine = {Path(f).expanduser().resolve() for f in _pu.effective_data_folders(p)}
            if root is not None:
                mine |= {(root / t / p.name).resolve() for t in (*DATA_NAMES, *_pu.OPTIONAL_PROJECT_FOLDERS)}
            # A folder above a project's data holds that data too.
            if any(_within(path, f) or (path == folder and _within(f, path) and (in_root or looks)) for f in mine):
                owned = True
                add(p.sensitivity, f"project {p.name}")
        if (in_root or looks) and not owned:
            raise TierUnknown(f"{path} is in the data folders and belongs to no project murmurent has a record of")

    for path, raw in files:
        for value in said_of_itself(raw):
            add(value, path.name)
    out.known = bool(tiers)
    out.tier = _pu.most_sensitive(tiers) if tiers else "standard"
    if not tiers:
        out.notes.append(NOT_KNOWN)
    return out


def _has_records(cp: Any) -> bool:
    try:
        return cp.registry_dir().is_dir()
    except Exception:  # noqa: BLE001 - no lab here
        return False
