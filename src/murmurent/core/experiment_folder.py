"""
Purpose: Make an experiment folder: ``exp/<n>_<slug>/`` in a project's code
         repository with its ``notebook.md``, ``README.md`` and ``run_all.py``,
         and the matching folders under the data root. One function, used by
         ``murmurent experiment new`` and by a loop's cycles
         (``murmurent loop new``, ``murmurent loop decide --next``), so both
         make the same folder.
Author: Timothy Wu (with Claude Code)
Date: 2026-12-25
Input: The repository's folder, the project's name, a slug, and where the
       experiment's output goes (``append_only`` or ``modifiable``).
Output: The folders and files, and an :class:`ExperimentFolder` naming them.

The caller finds the repository (through ``CHARTER.md`` for ``experiment
new``, through the project's record for a loop) and decides the output tier.
This module only makes the folder.
"""

from __future__ import annotations

import datetime as _dt
import re
from dataclasses import dataclass
from pathlib import Path

from . import lab_vm
from . import output_tier as _tier
from .notebook import render_notebook

EXPERIMENT_SUBDIRS = ("pages", "sketches", "data")
EXPERIMENT_DIR_PATTERN = re.compile(r"^(?P<idx>\d+)_(?P<slug>[a-z0-9_]+)$")


class ExperimentError(ValueError):
    """The experiment folder cannot be made as asked."""


@dataclass(frozen=True)
class ExperimentFolder:
    """What :func:`create_experiment` made."""

    name: str                 # <n>_<slug>
    exp_dir: Path             # in the repository
    immutable_dir: Path       # under the data root
    output_dir: Path          # under the data root, in the output tier
    tier: str


def list_experiments(repo_path: Path) -> list[Path]:
    """Every ``exp/<n>_<slug>/`` folder of a repository, sorted by name."""
    exp_root = Path(repo_path) / "exp"
    if not exp_root.is_dir():
        return []
    return sorted(p for p in exp_root.iterdir()
                  if p.is_dir() and EXPERIMENT_DIR_PATTERN.match(p.name))


def next_experiment_index(repo_path: Path) -> int:
    indices = [int(EXPERIMENT_DIR_PATTERN.match(p.name).group("idx"))  # type: ignore[union-attr]
               for p in list_experiments(repo_path)]
    return (max(indices) + 1) if indices else 1


def create_experiment(
    repo_path: Path,
    project_name: str,
    slug: str,
    *,
    performer: list[str],
    tier: str,
    status: str = "planned",
    analysis_status: str = "not_started",
    env: dict[str, str] | None = None,
    today: str | None = None,
) -> ExperimentFolder:
    """Make ``exp/<n>_<slug>/`` and its folders under the data root.

    ``tier`` is ``append_only`` or ``modifiable``, already decided by the
    caller. Raises :class:`ExperimentError` for a slug that is not lower case
    snake_case, and ``FileExistsError`` if the folder is already there.
    """
    if not EXPERIMENT_DIR_PATTERN.match(f"1_{slug}"):
        raise ExperimentError(
            f"slug must be lowercase snake_case (matched against /^\\d+_{{slug}}$/): {slug!r}")
    today = today or _dt.date.today().isoformat()
    exp_name = f"{next_experiment_index(repo_path)}_{slug}"
    exp_dir = Path(repo_path) / "exp" / exp_name
    exp_dir.mkdir(parents=True, exist_ok=False)
    for sub in EXPERIMENT_SUBDIRS:
        (exp_dir / sub).mkdir(parents=True, exist_ok=True)

    (exp_dir / "notebook.md").write_text(render_notebook(
        project=project_name, experiment=exp_name, date=today, performer=performer,
        status=status, analysis_status=analysis_status, output_tier=tier), encoding="utf-8")
    (exp_dir / "README.md").write_text(
        f"# {exp_name}\n\n"
        f"Experiment {exp_name} of project {project_name}.\n\n"
        "See `notebook.md` for the lab notebook entry, `run_all.py` for the entry-point analysis script, and "
        "the `pages/`, `sketches/`, `data/` subfolders for documentation media.\n",
        encoding="utf-8",
    )
    (exp_dir / "run_all.py").write_text(
        '"""\n'
        f"Purpose: Entry-point analysis script for experiment {exp_name}.\n"
        "Author: TBD\n"
        f"Date: {today}\n"
        "Input: see notebook.md immutable_data section.\n"
        f"Output: see notebook.md append_only_data section (output_tier: {tier}).\n"
        '"""\n\n'
        "from __future__ import annotations\n\n\n"
        "def main() -> int:\n"
        '    """Run the experiment\'s analysis pipeline. Stub for v1."""\n'
        '    print("run_all stub - implement me")\n'
        "    return 0\n\n\n"
        'if __name__ == "__main__":\n'
        "    raise SystemExit(main())\n",
        encoding="utf-8",
    )

    immutable_dir, _append = lab_vm.ensure_experiment_dirs(project_name, exp_name, env)
    out_dir = _tier.experiment_output_dir(project_name, exp_name, tier, env)
    out_dir.mkdir(parents=True, exist_ok=True)
    return ExperimentFolder(exp_name, exp_dir, immutable_dir, out_dir, tier)
