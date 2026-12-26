"""
Purpose: PHI pattern detection hook for Claude Code. Active *only* when the
         current project is ``sensitivity: protected`` (or the former name
         ``clinical``). Pre-call: refuses
         outbound prompts containing PHI-shaped patterns. Post-call: redacts
         matches in the returned content. Prompt: refuses a prompt that
         carries an attached document, or an attached image that holds a
         PHI-shaped pattern or cannot be checked.
Author: Mike Hallett (with Claude Code)
Date: 2026-05-07
Input: Tool-call (PreToolUse), tool-result (PostToolUse) or prompt
       (UserPromptSubmit) JSON on stdin.
Output: Decision JSON ({"decision": "allow"|"deny", ...}) or modified result
        JSON ({"decision": "modify", "tool_response": {...}}) on stdout. For a
        prompt: nothing (the prompt goes ahead) or
        ``{"decision": "block", "reason": ...}``.

Run as ``python -m murmurent.hooks.phi_check``. The phase-4 ``murmurent install --hooks``
registers it under ``PreToolUse``, ``PostToolUse`` and ``UserPromptSubmit``
matchers in ``~/.claude/settings.json``.

The prompt check (lookout discussion #426, item 9). Claude Code 2.1.348 or
later tells a ``UserPromptSubmit`` hook what was attached to a prompt: an
``attachments`` list whose entries have a ``type`` of ``image`` or
``document``, and can have a ``media_type`` and, for a saved image, a
``file_path``. A document has no file a hook can read. A file named by its
path in the prompt (with ``@``) is not listed, so this check never sees it.
An older Claude Code sends no ``attachments`` key, and the check then does
nothing, as before.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import IO, Any

from ..core import sensitivity as _sens
from ..core.frontmatter import parse_file
from ..core.repo import find_project_repo
from . import _event

REDACTION = "[REDACTED-PHI]"

# Patterns kept conservative — favour false-positives over silent leakage.
PHI_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("OHIP", re.compile(r"\b\d{4}[ -]\d{3}[ -]\d{3}(?:[ -]?[A-Z]{1,2})?\b")),
    ("MRN", re.compile(r"\bMRN[-_ ]\w{4,}\b", re.IGNORECASE)),
    ("SIN", re.compile(r"\b\d{3}[ -]\d{3}[ -]\d{3}\b")),
]
NAME_LIKE = re.compile(r"\b[A-Z][a-z]{2,}\b")
DATE_LIKE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
DOB_NEAR_NAME_WINDOW = 50

OUTBOUND_TOOLS: frozenset[str] = frozenset({"WebFetch", "WebSearch", "Bash"})
OUTBOUND_BASH_HEADS: frozenset[str] = frozenset(
    {"curl", "wget", "ssh", "scp", "rsync", "http", "httpie"}
)


def _project_name(repo) -> str:
    """Resolve the project name for ``repo`` — from a legacy CHARTER's
    ``project`` field if one is still on disk, else the repo directory name
    (which is the cert-project registry key, per the project-structure rule)."""
    try:
        if repo.charter_path.is_file():
            name = (parse_file(repo.charter_path).meta or {}).get("project")
            if name:
                return str(name)
    except Exception:  # noqa: BLE001
        pass
    return repo.name


def _lab_mgmt_records_readable() -> bool:
    """True only when this machine can actually read the cert-project registry.

    A dangling or absent lab-mgmt root means we CANNOT confirm a project's
    sensitivity — and PHI enforcement must never silently weaken, so callers
    treat "records unreadable" as protected (fail closed)."""
    try:
        from ..core import cert_projects as _cp
        root = _cp.registry_dir().parent
    except Exception:  # noqa: BLE001
        return False
    try:
        if root.is_symlink() and not root.exists():
            return False
        return root.exists()
    except OSError:
        return False


def _is_protected_project(start: str | None = None) -> bool:
    """Whether the project rooted at ``start`` is protected-tier.

    A record that still says ``clinical`` (the former name) counts as protected.

    Sensitivity now comes from the authoritative cert-project registry
    (repo-name → ``cert_projects/<name>`` → ``sensitivity``), NOT a CHARTER.
    The lookup FAILS CLOSED — treats the project as protected / most-restrictive —
    whenever the lab-mgmt records can't be read (registry access raises, or the
    lab-mgmt root is dangling/absent). That way a broken records path can never
    downgrade a protected project to "not protected" and leak PHI.
    """
    repo = find_project_repo(start or os.getcwd())
    if repo is None:
        return False  # not inside a project repo → no PHI context to guard
    name = _project_name(repo)

    # 1. Authoritative: the cert-project registry.
    try:
        from ..core import cert_projects as _cp
        rec = _cp.get(name)
    except Exception:  # noqa: BLE001 — records unreadable → fail closed
        return True
    if rec is not None:
        return _sens.is_protected(rec.sensitivity)

    # 2. No cert record. Legacy fallback: a CHARTER still on disk (pre-migration).
    charter = repo.charter_path
    if charter.is_file():
        try:
            meta = parse_file(charter).meta or {}
        except Exception:  # noqa: BLE001 — charter present but unreadable → fail closed
            return True
        return _sens.is_protected(meta.get("sensitivity"))

    # 3. No record and no charter. If the registry itself isn't readable we
    #    cannot rule out protected → fail closed; otherwise there is genuinely
    #    no protected signal for this repo.
    return not _lab_mgmt_records_readable()


#: Former name, kept so existing callers keep working.
_is_clinical_project = _is_protected_project


def _bash_is_outbound(command: str) -> bool:
    if not command:
        return False
    head = command.strip().split()[0] if command.strip() else ""
    if "/" in head:
        head = head.rsplit("/", 1)[-1]
    return head in OUTBOUND_BASH_HEADS


def _pattern_hits(text: str) -> list[tuple[str, str]]:
    """Return (label, match_text) for every PHI hit in ``text``."""
    hits: list[tuple[str, str]] = []
    if not text:
        return hits
    for label, pattern in PHI_PATTERNS:
        for m in pattern.finditer(text):
            hits.append((label, m.group(0)))
    # DOB-near-name: a date and a name-shape within 50 chars.
    for date_match in DATE_LIKE.finditer(text):
        start, end = date_match.span()
        window_start = max(0, start - DOB_NEAR_NAME_WINDOW)
        window_end = min(len(text), end + DOB_NEAR_NAME_WINDOW)
        window = text[window_start:window_end]
        if NAME_LIKE.search(window):
            hits.append(("DOB-near-name", date_match.group(0)))
    return hits


def _flatten(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, (list, tuple)):
        return "\n".join(_flatten(v) for v in value)
    if isinstance(value, dict):
        return "\n".join(_flatten(v) for v in value.values())
    return str(value)


def _redact(text: str) -> str:
    out = text
    for _label, pattern in PHI_PATTERNS:
        out = pattern.sub(REDACTION, out)
    return out


# ---------------------------------------------------------------------------
# Pre / Post evaluators
# ---------------------------------------------------------------------------


def evaluate_pre(call: dict[str, Any]) -> dict[str, Any]:
    """Decide on a PreToolUse call: deny if outbound + PHI-shaped + protected."""
    if not _is_protected_project():
        return {"decision": "allow"}
    tool = call.get("tool_name") or call.get("tool") or ""
    args = call.get("tool_input") or call.get("args") or {}

    # MCP outbound channels (slack post, etc.) by name pattern.
    is_outbound = (
        tool in OUTBOUND_TOOLS
        or tool.startswith("mcp__slack__")
        or tool.startswith("mcp__claude_ai_Slack__")
    )
    if tool == "Bash":
        is_outbound = _bash_is_outbound(args.get("command", ""))
    if not is_outbound:
        return {"decision": "allow"}

    text = _flatten(args)
    hits = _pattern_hits(text)
    if not hits:
        return {"decision": "allow"}
    labels = sorted({h[0] for h in hits})
    return {
        "decision": "deny",
        "reason": (
            f"PHI hook: refusing outbound {tool} with {', '.join(labels)} pattern(s). "
            f"Active project is protected-tier; de-identify before retrying."
        ),
    }


def evaluate_post(payload: dict[str, Any]) -> dict[str, Any]:
    """Decide on a PostToolUse result: redact PHI in the response."""
    if not _is_protected_project():
        return {"decision": "allow"}
    response = payload.get("tool_response") or payload.get("response") or payload.get("result")
    text = _flatten(response)
    hits = _pattern_hits(text)
    if not hits:
        return {"decision": "allow"}
    redacted = _redact(text)
    return {
        "decision": "modify",
        "tool_response": redacted,
        "reason": f"PHI hook: redacted {len(hits)} match(es) of {sorted({h[0] for h in hits})!r}.",
    }


# ---------------------------------------------------------------------------
# Prompt attachments (UserPromptSubmit)
# ---------------------------------------------------------------------------

PROMPT_EVENT = "UserPromptSubmit"

#: The program that reads the text in an image (optical character
#: recognition). Not a dependency of murmurent: used when it is installed.
TEXT_READER = "tesseract"

#: Claude Code cancels a prompt hook after 30 seconds and then lets the prompt
#: through. The clock starts when the check starts, before the project is
#: looked up, and all images of one prompt are read within this many seconds,
#: well inside that limit. An image not read in time is refused.
IMAGE_READ_BUDGET_SECONDS = 12.0

#: An image larger than this is not handed to the text reader.
IMAGE_MAX_BYTES = 25 * 1024 * 1024


def _text_reader() -> str | None:
    """Full path of the text reader on this machine, or ``None``."""
    return shutil.which(TEXT_READER)


def _read_image_text(path: Path, reader: str, timeout: float) -> str | None:
    """The text ``reader`` finds in the image at ``path``; ``None`` when it
    could not read the image (it failed, or took longer than ``timeout``)."""
    try:
        res = subprocess.run(  # noqa: S603 - fixed program, path passed as one argument
            [reader, str(path), "stdout"],
            capture_output=True, text=True, errors="replace",
            timeout=timeout, check=False, stdin=subprocess.DEVNULL,
            # One thread: the reader must not take every core of a shared server.
            env={**os.environ, "OMP_THREAD_LIMIT": "1"},
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if res.returncode != 0:
        return None
    return res.stdout


def _check_image(entry: dict[str, Any], reader: str | None, deadline: float) -> tuple[str, list[str]]:
    """Judge one attached image.

    Returns ``("clean", [])``, ``("phi", labels)`` or ``("unchecked", [why])``.
    """
    raw_path = entry.get("file_path")
    if not isinstance(raw_path, str) or not raw_path.strip():
        return "unchecked", ["Claude Code did not save it as a file"]
    if reader is None:
        return "unchecked", [f"the text reader `{TEXT_READER}` is not installed on this machine"]
    try:
        path = Path(raw_path).expanduser().resolve()
        if not path.is_file():
            return "unchecked", ["its saved file could not be found"]
        if path.stat().st_size > IMAGE_MAX_BYTES:
            return "unchecked", ["it is too large to read"]
    except (OSError, RuntimeError, ValueError):
        return "unchecked", ["its saved file could not be opened"]
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        return "unchecked", ["there was no time left to read it"]
    text = _read_image_text(path, reader, remaining)
    if text is None:
        return "unchecked", ["the text reader could not read it in time"]
    labels = sorted({h[0] for h in _pattern_hits(text)})
    if labels:
        return "phi", labels
    return "clean", []


_SEND_AGAIN = "Remove the attachment, or de-identify the file first, and send the prompt again."


def evaluate_prompt(payload: dict[str, Any]) -> dict[str, Any]:
    """Decide on a submitted prompt by what is attached to it.

    Nothing attached, or no ``attachments`` key at all (Claude Code before
    2.1.348): allow, without looking the project up. Not a protected project:
    allow. In a protected project: refuse a document or anything of an unknown
    kind (neither can be read), and refuse an image that holds a PHI-shaped
    pattern or that could not be read.
    """
    attachments = payload.get("attachments")
    if not attachments:
        return {"decision": "allow"}
    deadline = time.monotonic() + IMAGE_READ_BUDGET_SECONDS
    try:
        return _evaluate_attachments(payload, attachments, deadline)
    except Exception:  # noqa: BLE001 - something is attached and unjudged: refuse
        return {
            "decision": "block",
            "reason": (
                "murmurent stopped this prompt. Something is attached to it, and the check "
                "for patient identifiers failed before it could tell whether this project "
                f"holds patient data. {_SEND_AGAIN}"
            ),
        }


def _evaluate_attachments(payload: dict[str, Any], attachments: Any, deadline: float) -> dict[str, Any]:
    cwd = payload.get("cwd")
    if not _is_protected_project(cwd if isinstance(cwd, str) and cwd else None):
        return {"decision": "allow"}
    entries = attachments if isinstance(attachments, list) else [attachments]

    unreadable = 0          # documents and anything that is not an image
    phi_labels: set[str] = set()
    unchecked: list[str] = []
    reader = _text_reader()
    for entry in entries:
        kind = entry.get("type") if isinstance(entry, dict) else None
        if kind != "image":
            unreadable += 1
            continue
        verdict, detail = _check_image(entry, reader, deadline)
        if verdict == "phi":
            phi_labels.update(detail)
        elif verdict == "unchecked":
            unchecked.extend(d for d in detail if d not in unchecked)

    if not (unreadable or phi_labels or unchecked):
        return {"decision": "allow"}

    why: list[str] = []
    if unreadable:
        why.append(
            "It has an attached document. An attached document goes to the model as it "
            "is, and Claude Code does not at present give murmurent a file to open, so it "
            "cannot be checked for patient identifiers."
        )
    if phi_labels:
        why.append(
            "An attached image holds text shaped like a patient identifier "
            f"({', '.join(sorted(phi_labels))})."
        )
    if unchecked:
        why.append(
            "An attached image could not be checked for patient identifiers: "
            f"{'; '.join(unchecked)}."
        )
    return {
        "decision": "block",
        "reason": (
            "murmurent stopped this prompt because this project is marked as holding "
            f"patient data (sensitivity: protected). {' '.join(why)} {_SEND_AGAIN}"
        ),
    }


def main(
    stdin: IO[str] | None = None, stdout: IO[str] | None = None, mode: str | None = None
) -> int:
    """Read stdin, write the decision JSON to stdout.

    ``mode`` is ``"pre"`` (default), ``"post"`` or ``"prompt"``. Inferred from
    ``$MURMURENT_PHI_HOOK_MODE`` when not passed. The shipped install registers
    one hook entry per mode, each pointing at this same module. An input that
    names itself a ``UserPromptSubmit`` is judged as a prompt whatever the mode.
    """
    src = stdin or sys.stdin
    dst = stdout or sys.stdout
    if mode is None:
        mode = os.environ.get("MURMURENT_PHI_HOOK_MODE", "pre").lower()

    raw = src.read()
    if not raw.strip():
        return 0
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return 0
    if not isinstance(payload, dict):
        return 0
    if mode == "prompt" or payload.get("hook_event_name") == PROMPT_EVENT:
        decision = evaluate_prompt(payload)
        if decision.get("decision") == "block":
            # The form Claude Code's hooks page gives for refusing a prompt:
            # the reason is shown to the member and is not sent to the model.
            dst.write(json.dumps({"decision": "block", "reason": decision.get("reason", "")}))
        return 0
    decision = evaluate_post(payload) if mode == "post" else evaluate_pre(payload)
    dec = decision.get("decision")
    if dec == "deny":
        event = "PostToolUse" if mode == "post" else _event.event_name(payload)
        dst.write(json.dumps({
            "hookSpecificOutput": {
                "hookEventName": event,
                "permissionDecision": "deny",
                "permissionDecisionReason": decision.get("reason", ""),
            },
        }))
    elif dec == "modify" and mode == "post" and "tool_response" in decision:
        # PHI redaction on the response — emit modern PostToolUse
        # additionalContext (the tool already ran; this is feedback to
        # the model that the response was redacted).
        dst.write(json.dumps({
            "hookSpecificOutput": {
                "hookEventName": "PostToolUse",
                "additionalContext": decision.get("reason", "PHI redacted"),
            },
        }))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
