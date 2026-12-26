"""
Purpose: Classify, copy, and finalise instrument-export files for an experiment.
Author: Mike Hallett (with Claude Code)
Date: 2026-05-07
Input: A source directory of files; instrument profiles loaded from
       :mod:`murmurent.core.instrument`; project + experiment slugs.
Output: ``IngestPlan`` describing the proposed classification; ``IngestResult``
        after copying, ``chmod a-w`` of the raw dir, and SHA-256 computation.
        A file already filed is never replaced: the result lists what was left
        alone (same content) and what was refused (different content, or two
        source files of one name).
"""

from __future__ import annotations

import os
import stat
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from . import lab_vm
from .filing import AlreadyFiled, file_new, is_working_name, sha256_of
from .instrument import InstrumentProfile, detect_profile, generic_classify, load_profiles
from .notebook import ChecksumEntry


@dataclass
class IngestPlan:
    """Proposed classification of source files prior to copying."""

    project: str
    experiment: str
    source: Path
    raw_files: list[Path] = field(default_factory=list)
    derived_files: list[Path] = field(default_factory=list)
    profile: InstrumentProfile | None = None
    fallback_used: bool = False
    skipped: list[Path] = field(default_factory=list)

    @property
    def total(self) -> int:
        return len(self.raw_files) + len(self.derived_files)


@dataclass
class Refusal:
    """One source file that was not copied, and why, in a plain sentence."""

    src: Path
    dest: Path
    reason: str


@dataclass
class IngestResult:
    """Outcome of a confirmed ingest: paths filed + their SHA-256 sums.

    ``raw`` and ``instrument_outputs`` list every file that is now at its
    destination with the source's content: the ones copied in this run and
    the ones in ``already_filed``, which were there before with the same
    content and were left alone. ``refused`` lists the source files that were
    not copied. Nothing already filed is ever replaced.
    """

    raw_dir: Path
    refined_dir: Path
    raw: list[ChecksumEntry] = field(default_factory=list)
    instrument_outputs: list[ChecksumEntry] = field(default_factory=list)
    already_filed: list[Path] = field(default_factory=list)
    refused: list[Refusal] = field(default_factory=list)


def collect_source_files(source: Path) -> list[Path]:
    """Return all regular files under ``source`` (recursive).

    A working file that an interrupted ``file_new`` left behind (a hidden
    name ending in ``.partial-`` and some letters) is not data and is skipped.
    """
    if not source.is_dir():
        raise FileNotFoundError(f"ingest source is not a directory: {source}")
    files: list[Path] = []
    for root, _dirs, names in os.walk(source):
        for n in names:
            p = Path(root) / n
            if is_working_name(n):
                continue  # an unfinished copy left by an earlier run, not data
            if p.is_file() and not p.is_symlink():
                files.append(p)
    files.sort()
    return files


def plan_ingest(
    *,
    project: str,
    experiment: str,
    source: str | Path,
    instrument: str | None = None,
    profiles: dict[str, InstrumentProfile] | None = None,
) -> IngestPlan:
    """Build an :class:`IngestPlan` for ``source``.

    Resolution order matches the design:
    1. Explicit ``--instrument`` (``instrument`` parameter), if given.
    2. Auto-detection via each profile's ``detect_marker``.
    3. Generic fallback patterns (with ``fallback_used=True`` set).
    """
    source_path = Path(source).expanduser().resolve()
    files = collect_source_files(source_path)

    profile_map = profiles if profiles is not None else load_profiles()
    selected: InstrumentProfile | None = None
    if instrument is not None:
        if instrument not in profile_map:
            raise KeyError(
                f"unknown instrument profile: {instrument!r}; " f"known: {sorted(profile_map)}"
            )
        selected = profile_map[instrument]
    else:
        selected = detect_profile(profile_map, files)

    plan = IngestPlan(
        project=project,
        experiment=experiment,
        source=source_path,
        profile=selected,
    )

    for f in files:
        decision: str | None = None
        if selected is not None:
            decision = selected.classify(f.name)
        if decision is None:
            decision = generic_classify(f.name)
            plan.fallback_used = True
        if decision == "raw":
            plan.raw_files.append(f)
        elif decision == "derived":
            plan.derived_files.append(f)
        else:  # pragma: no cover - generic_classify always returns raw or derived
            plan.skipped.append(f)
    return plan


def execute_ingest(
    plan: IngestPlan,
    *,
    env: dict[str, str] | None = None,
) -> IngestResult:
    """Copy classified files into the data root, chmod immutable read-only, hash.

    Immutable files go to ``<data-root>/immutable/<project>/<experiment>/``;
    derived files to ``.../append_only/<project>/<experiment>/instrument_outputs/``.
    After copy, the immutable directory tree is set ``a-w`` (owner can still
    ``rm`` since parent perms are unchanged, but files inside are read-only —
    matches the design's "immutable is immutable" rule for code-driven mutation).

    **Nothing already filed is replaced**, in either folder
    (rules/data-storage.md). For each source file:

    - no file of that name at the destination: it is copied and checked;
    - a file of that name with the same content: left alone, listed in
      ``already_filed``;
    - a file of that name with different content: refused, listed in
      ``refused``; the other files are still filed;
    - two source files with one name (the source is read with its
      sub-folders, and every file lands directly in the destination folder):
      both refused, before anything is copied.
    """
    raw_dir = lab_vm.experiment_immutable_dir(plan.project, plan.experiment, env=env)
    refined_dir = lab_vm.experiment_append_only_dir(plan.project, plan.experiment, env=env)
    instr_dir = lab_vm.experiment_instrument_outputs_dir(plan.project, plan.experiment, env=env)
    raw_dir.mkdir(parents=True, exist_ok=True)
    refined_dir.mkdir(parents=True, exist_ok=True)
    instr_dir.mkdir(parents=True, exist_ok=True)

    result = IngestResult(raw_dir=raw_dir, refined_dir=refined_dir)

    # Refusals for a shared name are worked out for both lists before the
    # first copy, so a clash never leaves one of the pair filed by chance.
    batches = (
        (plan.raw_files, raw_dir, result.raw, True),
        (plan.derived_files, instr_dir, result.instrument_outputs, False),
    )
    to_file: list[tuple[Path, Path, list[ChecksumEntry], bool]] = []
    for files, dest_dir, entries, read_only in batches:
        clashes = duplicate_names(files)
        for src in files:
            dest = dest_dir / src.name
            if src.name in clashes:
                others = ", ".join(
                    relpath_under(p, plan.source) for p in clashes[src.name] if p != src
                )
                result.refused.append(
                    Refusal(
                        src=src,
                        dest=dest,
                        reason=(
                            f"{relpath_under(src, plan.source)}: another file in the source "
                            f"has the same name ({others}). Both would land on "
                            f"{dest}, so neither was copied. Rename one and ingest again."
                        ),
                    )
                )
            else:
                to_file.append((src, dest, entries, read_only))

    incoming = {f.name for f in plan.raw_files} | {f.name for f in plan.derived_files}
    for src, dest, entries, read_only in to_file:
        try:
            digest = file_new(src, dest, read_only=read_only)
        except AlreadyFiled as exc:
            if exc.same_content:
                result.already_filed.append(dest)
                entries.append(ChecksumEntry(path=dest, sha256=sha256_of(dest)))
            else:
                result.refused.append(
                    Refusal(
                        src=src,
                        dest=dest,
                        reason=(
                            f"{src.name}: a different file of this name is already filed "
                            f"at {dest}. It was not replaced. If this is a new version, "
                            f"give it a new name ending in the next number"
                            f"{_suggestion(src.name, dest.parent, incoming)} and ingest again."
                        ),
                    )
                )
            continue
        entries.append(ChecksumEntry(path=dest, sha256=digest))

    chmod_readonly_recursive(raw_dir)
    return result


def duplicate_names(files: Iterable[Path]) -> dict[str, list[Path]]:
    """Return the file names that more than one of ``files`` carries.

    Every ingested file lands directly in its destination folder under its own
    name, so two source files of one name (in different sub-folders) would
    land on the same path.
    """
    by_name: dict[str, list[Path]] = {}
    for f in files:
        by_name.setdefault(f.name, []).append(f)
    return {name: paths for name, paths in by_name.items() if len(paths) > 1}


def numbered_name(name: str) -> str:
    """Return ``name`` with the lab's version suffix: ``file.csv`` -> ``file_2.csv``.

    A name that already ends in a number gets the next one, keeping any
    leading zeros (``file_2.csv`` -> ``file_3.csv``, ``scan_007.tif`` ->
    ``scan_008.tif``). Only the first extension is split off, so
    ``reads.fastq.gz`` becomes ``reads_2.fastq.gz``. Only the plain digits 0
    to 9 count as a number. This is a suggestion for the message; nothing is
    renamed.
    """
    stem, dot, rest = name.partition(".")
    if not stem:  # a dot-file: number the whole name
        return f"{name}_2"
    head, sep, tail = stem.rpartition("_")
    if sep and head and tail.isascii() and tail.isdigit():
        stem = f"{head}_{int(tail) + 1:0{len(tail)}d}"
    else:
        stem = f"{stem}_2"
    return f"{stem}{dot}{rest}"


def free_numbered_name(
    name: str, directory: Path, *, taken: Iterable[str] = (), tries: int = 1000
) -> str:
    """The first numbered name after ``name`` that is free.

    Free means nothing in ``directory`` has it and it is not in ``taken``
    (the names the same ingest is carrying).
    """
    taken = set(taken)
    candidate = numbered_name(name)
    for _ in range(tries):
        if candidate not in taken and not os.path.lexists(directory / candidate):
            break
        candidate = numbered_name(candidate)
    return candidate


def _suggestion(name: str, directory: Path, taken: Iterable[str]) -> str:
    """`` (plate_2.csv)`` for the refusal message, or nothing when no legal name fits."""
    candidate = free_numbered_name(name, directory, taken=taken)
    if len(candidate.encode()) > 255:  # longer than a file name may be
        return ""
    return f" ({candidate})"


def chmod_readonly_recursive(directory: Path) -> None:
    """Take write permission away from every regular file under ``directory`` (a-w).

    Only the write bits are removed, so a file that was private stays
    private. A link is skipped, so a file outside the folder is never
    changed through one. The directory itself is left writeable so later
    ingests of *new* files can still place them; the design's contract is that
    *files* once copied to raw cannot be mutated.
    """
    no_write = ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH)
    for root, _dirs, names in os.walk(directory):
        for n in names:
            p = Path(root) / n
            try:
                st = p.lstat()
                if not stat.S_ISREG(st.st_mode):
                    continue
                p.chmod(stat.S_IMODE(st.st_mode) & no_write)
            except (PermissionError, FileNotFoundError):
                pass


def format_plan(plan: IngestPlan) -> str:
    """Return a human-readable proposed classification block."""
    lines: list[str] = []
    if plan.profile is not None:
        lines.append(
            f"Detected instrument: {plan.profile.instrument} "
            f"(profile: {plan.profile.source.name if plan.profile.source else '?'})"
        )
    else:
        lines.append("No instrument profile matched; using generic fallback patterns.")
    if plan.fallback_used:
        lines.append("WARNING: at least one file classified by generic fallback only.")
    lines.append("")
    lines.append("Proposed classification:")
    lines.append(f"  RAW ({len(plan.raw_files)} files)")
    for f in plan.raw_files:
        lines.append(f"    {f.name}")
    lines.append(f"  DERIVED ({len(plan.derived_files)} files)")
    for f in plan.derived_files:
        lines.append(f"    {f.name}")
    return "\n".join(lines) + "\n"


def relpath_under(target: Path, ancestor: Path) -> str:
    """Return ``target`` rendered relative to ``ancestor`` if possible, else absolute."""
    try:
        return str(target.resolve().relative_to(ancestor.resolve()))
    except ValueError:
        return str(target)


def absolute_paths(entries: Iterable[ChecksumEntry]) -> list[Path]:
    """Return absolute paths from a list of :class:`ChecksumEntry`."""
    return [e.path for e in entries]
