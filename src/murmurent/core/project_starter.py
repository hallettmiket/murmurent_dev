"""
Purpose: The starter files every new project's code repository gets: a
         ``decisions/`` folder for its decision log, ``how_this_project_breaks.md``
         for every defect found, and ``src/ready_to_delete.md`` for files the
         space scan may offer to the PI.
Author: Mike Hallett (with Claude Code)
Date: 2026-12-16
Input: the project's code repository folder.
Output: the files written (an existing file is never replaced).

Called by ``murmurent project new``, which is also what approving a
project request runs, so every new project gets the same files whichever
way it was started.
"""

from __future__ import annotations

from pathlib import Path

DECISIONS_README = """# Decisions

One file per decision, named `<YYYY-MM-DD>_<slug>.md`. Each one says what was
decided, who decided it, on what evidence, and what it replaces. When the
evidence changes, write a new decision that withdraws the old one rather than
editing it, so the record shows what was believed and when.

These records are published with the project, because they are the evidence
for its method.
"""

FAILURES = """# How this project breaks

Every defect found in this project, and how it was caught. Add an entry when
something goes wrong, even when it is fixed the same day.

| Date | What broke | How it was caught | What changed |
|---|---|---|---|
"""

READY_TO_DELETE = """# Ready to delete

Files under the data root for this project that are out of date or superseded,
and can be deleted. List a file here when a newer version replaces it or when
it moves to `obsolete/`.
"""

#: Relative path -> text of every starter file.
STARTER_FILES: dict[str, str] = {
    "decisions/README.md": DECISIONS_README,
    "how_this_project_breaks.md": FAILURES,
    "src/ready_to_delete.md": READY_TO_DELETE,
}


def write_starter_files(repo_dir: Path) -> list[Path]:
    """Write each starter file that is absent; return the ones written."""
    written: list[Path] = []
    for rel, text in STARTER_FILES.items():
        path = Path(repo_dir) / rel
        if path.exists():
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        written.append(path)
    return written
