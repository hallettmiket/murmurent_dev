"""
Purpose: Read and validate the murmurent agent registry on disk.
Author: Mike Hallett (with Claude Code)
Date: 2026-05-06
Input: ``agents/`` directory inside the murmurent repo (one ``<name>.md`` per agent).
Output: ``AgentRecord`` instances with the new murmurent frontmatter fields
        (``freeze``, ``required_tools``, ``denied_tools``, ``defaults``).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .frontmatter import FrontmatterError, parse_file
from .repo import murmurent_repo_root

AGENTS_DIRNAME = "agents"
VALID_FREEZE_VALUES = {"frozen", "personal"}

# Commons-agent category (orthogonal to ``freeze``, which is about editability).
# Groups the shared agents in the dashboard: the per-member/per-lab science
# toolkit (``member``), the centre-level singletons that act above a single lab
# (``administrative`` — registrar, centre_millwright, and eventually a
# centre_security_guard), and the agents that specifically support building
# a project's question from several contributions (``question-support``: the
# judge, plus the data-shaping / filtering / chaining agents to come).
VALID_CATEGORY_VALUES = {"member", "administrative", "question-support"}
#: Category names an older agent file may carry, and what they now mean.
LEGACY_CATEGORY_VALUES = {"choreography-support": "question-support"}
DEFAULT_CATEGORY = "member"


@dataclass(frozen=True)
class AgentRecord:
    """A single agent definition loaded from the registry."""

    name: str
    freeze: str
    description: str
    required_tools: tuple[str, ...]
    denied_tools: tuple[str, ...]
    defaults: dict[str, Any] = field(default_factory=dict)
    path: Path | None = None
    category: str = DEFAULT_CATEGORY


def agents_dir(repo_root: Path | None = None) -> Path:
    """Return the path to the agents directory inside the murmurent repo."""
    if repo_root is not None:
        base = repo_root
    else:
        from .commons import commons_root
        base = commons_root()
    return base / AGENTS_DIRNAME


def _coerce_tools(value: Any) -> tuple[str, ...]:
    """Normalise a tool list from frontmatter into a tuple of strings."""
    if value is None:
        return ()
    if isinstance(value, str):
        items = [piece.strip() for piece in value.split(",") if piece.strip()]
        return tuple(items)
    if isinstance(value, (list, tuple)):
        return tuple(str(item).strip() for item in value if str(item).strip())
    raise FrontmatterError(
        f"Tool list must be a list or comma-separated string; got {type(value).__name__}."
    )


def _denied_tools(name: Any, meta: dict[str, Any]) -> tuple[str, ...]:
    """The tools an agent may not use, from ``denied_tools`` (murmurent's
    field, read by the registry and the personal audit) and
    ``disallowedTools`` (Claude Code's field, the one that actually withholds
    the tool from the subagent; Claude Code silently ignores any field it does
    not know, so ``denied_tools`` alone denies nothing).

    Either field alone is accepted. When both are present they must list the
    same tools, or the file is refused: a denial the registry shows and Claude
    Code does not honour is worse than none.
    """
    denied = _coerce_tools(meta.get("denied_tools"))
    disallowed = _coerce_tools(meta.get("disallowedTools"))
    if "denied_tools" in meta and "disallowedTools" in meta and \
            sorted(denied) != sorted(disallowed):
        raise FrontmatterError(
            f"Agent {name!r}: 'denied_tools' {list(denied)} and 'disallowedTools' "
            f"{list(disallowed)} differ; they must list the same tools "
            "(only disallowedTools is honoured by Claude Code)."
        )
    return denied or disallowed


def load_agent(path: str | Path) -> AgentRecord:
    """Parse a single agent markdown file."""
    doc = parse_file(path)
    meta = doc.meta
    name = meta.get("name") or Path(path).stem
    freeze = meta.get("freeze")
    if freeze not in VALID_FREEZE_VALUES:
        raise FrontmatterError(
            f"Agent {name!r}: 'freeze' must be one of {sorted(VALID_FREEZE_VALUES)}; "
            f"got {freeze!r}."
        )

    defaults = meta.get("defaults") or {}
    if not isinstance(defaults, dict):
        raise FrontmatterError(
            f"Agent {name!r}: 'defaults' must be a mapping; got {type(defaults).__name__}."
        )

    category = meta.get("category", DEFAULT_CATEGORY)
    category = LEGACY_CATEGORY_VALUES.get(category, category)
    if category not in VALID_CATEGORY_VALUES:
        raise FrontmatterError(
            f"Agent {name!r}: 'category' must be one of "
            f"{sorted(VALID_CATEGORY_VALUES)}; got {category!r}."
        )

    return AgentRecord(
        name=str(name),
        freeze=str(freeze),
        description=str(meta.get("description", "")).strip(),
        required_tools=_coerce_tools(meta.get("required_tools")),
        denied_tools=_denied_tools(name, meta),
        defaults=dict(defaults),
        path=Path(path),
        category=str(category),
    )


def load_registry(directory: str | Path | None = None) -> list[AgentRecord]:
    """Load every ``*.md`` agent in ``directory`` (defaults to the murmurent agents dir)."""
    base = Path(directory) if directory is not None else agents_dir()
    if not base.is_dir():
        return []
    return sorted(
        (load_agent(p) for p in base.glob("*.md")),
        key=lambda a: a.name,
    )
