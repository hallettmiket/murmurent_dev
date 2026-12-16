"""
Purpose: A project's question: a posed question that
         contributors answer by offering contributions. A member (the *poser*) states
         the question, the candidate-identity space, and the judging criteria;
         members then attach contributions (:mod:`murmurent.core.contribution_spec`). The
         KEY invariant this module enforces is *joinability*: every contributed
         contribution's output contract must share the question's ``candidate_key``
         so the contributions can be aligned + combined later by the judge.
Author: Mike Hallett (with Claude Code)
Date: 2026-07-21
Input: Keyword args (posing a question) or a schema-validated markdown entry
       (YAML frontmatter + optional body).
Output: :class:`Question` instances; markdown serialization via
        ``to_markdown()`` / ``from_markdown()`` / ``from_file()``; operations to
        pose, attach a contribution, and ``validate()`` (incl. the candidate-key
        joinability check across all attached contributions).

Boundary: this module defines, poses, and validates the question artefact
only. It does NOT run the contributions, invoke the judge, or express results.
See ``docs/project_questions.md`` / ``docs/contributions.md``.

Path resolution (for the default write location):
  - ``$MURMURENT_QUESTION_DIR`` if set, else
  - the lab-management repo's ``questions/`` folder (questions are
    group-shared), else
  - ``<personal-vault>/questions/`` (beside the Oracle dir), else
  - ``None`` — the caller falls back to an explicit ``--out`` path or stdout.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import contribution_contract as _pc
from . import contribution_spec as _ps
from .frontmatter import dump_document, parse_file, parse_text

#: Frontmatter fields that must be present and non-empty for a valid object.
REQUIRED_FIELDS: tuple[str, ...] = (
    "question",
    "poser",
    "title",
    "candidate_key",
    "criteria",
)

#: Marker written into the frontmatter so tooling can recognise the artefact.
#: Files written by an older murmurent say ``kind: choreography``; the kind is
#: not checked on reading, so they still load.
KIND = "question"

slugify = _pc.slugify


class QuestionError(ValueError):
    """Raised when a question cannot be parsed from markdown."""


@dataclass
class Question:
    """A question a project poses, with the contributions offered to answer it.

    ``candidate_key`` is the identity space for the whole question (same
    vocabulary as :class:`~murmurent.core.contribution_contract.ContributionContract`); it
    is the join column that makes the contributed contributions combinable. ``contributions``
    holds references (path or slug) to the contributed contribution specs.
    """

    question: str
    poser: str
    title: str
    candidate_key: str
    criteria: str
    contributions: list[str] = field(default_factory=list)
    notes: str = ""
    #: The project's code repository this question belongs to, by repo name.
    #: Optional: a question can be posed without a repository behind it.
    repo: str = ""
    #: Set by :meth:`from_file`; base dir for resolving contribution references.
    source: Path | None = field(default=None, compare=False)

    # -- operations --------------------------------------------------------

    def attach_contribution(self, reference: str) -> bool:
        """Attach a contribution contribution by reference (path or slug).

        Returns ``True`` if newly added, ``False`` if it was already attached
        (idempotent — attaching the same reference twice is a no-op).
        """
        reference = (reference or "").strip()
        if not reference or reference in self.contributions:
            return False
        self.contributions.append(reference)
        return True

    # -- validation --------------------------------------------------------

    def validate(self, base_dir: str | Path | None = None) -> list[str]:
        """Return a list of problems; an empty list means the object is valid.

        Checks:
          - every required field is present and non-empty;
          - ``poser`` is a handle of the form ``@name``;
          - ``candidate_key`` is in the shared vocabulary (or an ``other:``
            escape);
          - **joinability**: each attached contribution resolves to a valid spec whose
            output contract's ``candidate_key`` equals this question's
            ``candidate_key``. Any contribution whose contract key differs (or whose
            spec/contract cannot be resolved) is reported.
        """
        problems: list[str] = []

        for name in REQUIRED_FIELDS:
            value = getattr(self, name, None)
            if value is None or (isinstance(value, str) and not value.strip()):
                problems.append(f"missing required field: {name}")

        if self.poser and not self.poser.startswith("@"):
            problems.append(
                f"poser must be a handle of the form '@name' (got {self.poser!r})"
            )

        if self.candidate_key and not _pc.candidate_key_ok(self.candidate_key):
            allowed = ", ".join(sorted(_pc.CANDIDATE_KEY_VOCAB))
            problems.append(
                f"candidate_key {self.candidate_key!r} not in vocabulary "
                f"({allowed}) and not an 'other:<text>' escape"
            )

        problems.extend(self._validate_joinability(base_dir))
        return problems

    def _validate_joinability(self, base_dir: str | Path | None) -> list[str]:
        base = self._resolve_base_dir(base_dir)
        problems: list[str] = []
        for ref in self.contributions:
            spec_path = _ps.resolve_spec_reference(ref, base)
            if spec_path is None:
                problems.append(f"contribution {ref!r}: spec could not be resolved")
                continue
            try:
                spec = _ps.ContributionSpec.from_file(spec_path)
            except _ps.ContributionSpecError as exc:
                problems.append(f"contribution {ref!r}: spec could not be parsed: {exc}")
                continue
            contract = spec.resolved_contract()
            if contract is None:
                problems.append(
                    f"contribution {ref!r}: its output contract could not be resolved"
                )
                continue
            if contract.candidate_key != self.candidate_key:
                problems.append(
                    f"contribution {ref!r}: contract candidate_key "
                    f"{contract.candidate_key!r} does not join the question's "
                    f"{self.candidate_key!r} — contributions are not combinable"
                )
        return problems

    def _resolve_base_dir(self, base_dir: str | Path | None) -> Path:
        if base_dir is not None:
            return Path(base_dir).expanduser()
        if self.source is not None:
            return Path(self.source).expanduser().parent
        return Path.cwd()

    def is_valid(self, base_dir: str | Path | None = None) -> bool:
        """Convenience: ``True`` when :meth:`validate` finds no problems."""
        return not self.validate(base_dir)

    # -- serialization -----------------------------------------------------

    def to_frontmatter(self) -> dict[str, Any]:
        """The ordered frontmatter mapping this question serializes to."""
        return {
            "kind": KIND,
            "question": self.question,
            "poser": self.poser,
            "title": self.title,
            "candidate_key": self.candidate_key,
            "criteria": self.criteria,
            "contributions": list(self.contributions),
            # Written only when set, so a question with no repository behind it
            # round-trips exactly as it did before the field existed.
            **({"repo": self.repo} if self.repo else {}),
        }

    def to_markdown(self) -> str:
        """Serialize to a markdown entry: YAML frontmatter + optional body."""
        body = self.notes.strip() + "\n" if self.notes.strip() else ""
        return dump_document(self.to_frontmatter(), body)

    @classmethod
    def from_meta(
        cls, meta: dict[str, Any], body: str = "", source: Path | None = None
    ) -> "Question":
        """Build a question from a parsed frontmatter mapping + body text."""
        if not isinstance(meta, dict):
            raise QuestionError("question frontmatter must be a mapping")
        contributions_raw = meta.get("contributions") or []
        if isinstance(contributions_raw, str):
            contributions = [p.strip() for p in contributions_raw.split(",") if p.strip()]
        else:
            contributions = [str(p) for p in contributions_raw]
        return cls(
            question=str(meta.get("question", "") or ""),
            poser=str(meta.get("poser", "") or ""),
            title=str(meta.get("title", "") or ""),
            candidate_key=str(meta.get("candidate_key", "") or ""),
            criteria=str(meta.get("criteria", "") or ""),
            contributions=contributions,
            notes=body.strip(),
            repo=str(meta.get("repo", "") or ""),
            source=source,
        )

    @classmethod
    def from_markdown(cls, text: str) -> "Question":
        """Parse a question from a markdown string (frontmatter + body)."""
        doc = parse_text(text)
        if not doc.meta:
            raise QuestionError(
                "no YAML frontmatter found — a question needs a '---' block"
            )
        return cls.from_meta(doc.meta, doc.body)

    @classmethod
    def from_file(cls, path: str | Path) -> "Question":
        """Read + parse a question file (records ``source`` for resolution)."""
        p = Path(path)
        doc = parse_file(p)
        if not doc.meta:
            raise QuestionError(
                f"no YAML frontmatter found in {path} — not a question"
            )
        return cls.from_meta(doc.meta, doc.body, source=p)


# ---------------------------------------------------------------------------
# Pose (create) helper
# ---------------------------------------------------------------------------


def pose(
    *,
    question: str,
    poser: str,
    title: str,
    candidate_key: str,
    criteria: str,
) -> Question:
    """Pose a new question (no contributions attached yet)."""
    return Question(
        question=question,
        poser=poser,
        title=title,
        candidate_key=candidate_key,
        criteria=criteria,
    )


# ---------------------------------------------------------------------------
# Default write location
# ---------------------------------------------------------------------------

ENV_QUESTION_DIR = "MURMURENT_QUESTION_DIR"

#: Names an older murmurent used for the same setting and folder. Read only,
#: so a lab whose questions are still in ``choreographies/`` keeps them.
LEGACY_ENV_DIR = "MURMURENT_CHOREOGRAPHY_DIR"
LEGACY_FOLDER = "choreographies"


def _folder_in(parent: Path) -> Path:
    """``parent/questions``, or ``parent/choreographies`` when only that exists."""
    new, old = parent / "questions", parent / LEGACY_FOLDER
    return old if (old.is_dir() and not new.exists()) else new


def default_question_dir() -> Path | None:
    """Where ``murmurent project question new`` writes by default.

    ``$MURMURENT_QUESTION_DIR`` wins; otherwise, because questions are
    group-shared, a ``questions/`` folder in the lab-management repo if one
    resolves; failing that a ``questions/`` folder beside the personal
    Oracle dir. Returns ``None`` when neither resolves, so the caller can fall
    back to an explicit ``--out`` path or stdout.
    """
    pin = (os.environ.get(ENV_QUESTION_DIR, "").strip()
           or os.environ.get(LEGACY_ENV_DIR, "").strip())
    if pin:
        return Path(pin).expanduser()
    # Group-shared: prefer the lab-mgmt repo when it is resolvable on disk.
    try:
        from .repo import lab_mgmt_repo_root  # deferred: optional in some envs

        root = lab_mgmt_repo_root()
        if root and root.exists():
            return _folder_in(root)
    except Exception:
        pass
    # Fall back to the personal vault (beside the Oracle dir).
    try:
        from . import oracle_publish as _op  # deferred: optional dashboard deps

        return _folder_in(_op.personal_oracle_dir().parent)
    except Exception:
        return None


def default_question_filename(question: str) -> str:
    """The default basename for a question file, from the question slug."""
    slug = slugify(question) or "question"
    return f"{slug}.md"
