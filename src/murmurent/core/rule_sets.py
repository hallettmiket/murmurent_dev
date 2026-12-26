"""
Purpose: Which rules a harness is given: the full set, or the short set a
         person chose for a small model.
Author:  Mike Hallett
Date:    2026-12-21
Input:   The commons' ``rules/`` folder; ``rules/short/keep.yaml`` for the
         short set; ``machine.yaml`` for the choice this machine last made.
Output:  The rule files to give a model, in order.

A small model follows a few rules more reliably than many (docs/harnesses.md,
"A shorter set of rules for a small model"). The short set is not chosen by
code: it is the list in ``rules/short/keep.yaml``, which a person edits. A name
on the list that also has a file in ``rules/short/`` uses that shorter text;
every other name uses the full rule.
"""
from __future__ import annotations

from pathlib import Path

import yaml

SHORT_DIR = "short"
KEEP_FILE = "keep.yaml"
#: The key in ``machine.yaml`` that remembers this machine's choice for
#: OpenCode, so a plain ``murmurent install`` does not change it back.
MACHINE_KEY = "opencode_rules"
SHORT, FULL = "short", "full"


class RuleSetError(ValueError):
    """The short list is missing, unreadable, or names a rule that does not exist."""


def full_rules(commons: Path) -> list[Path]:
    """Every shared rule (``rules/*.md``), in name order. Never ``rules/local``."""
    return sorted((commons / "rules").glob("*.md"))


def short_rules(commons: Path) -> list[Path]:
    """The rules ``rules/short/keep.yaml`` names, in its order, each as the
    shorter text in ``rules/short/`` when there is one."""
    rules = commons / "rules"
    keep = rules / SHORT_DIR / KEEP_FILE
    if not keep.is_file():
        raise RuleSetError(f"there is no short list of rules at {keep}")
    try:
        data = yaml.safe_load(keep.read_text(encoding="utf-8"))
    except (yaml.YAMLError, OSError, UnicodeError) as exc:
        raise RuleSetError(f"{keep} cannot be read: {exc}") from exc
    names = data.get("keep") if isinstance(data, dict) else None
    if not isinstance(names, list) or not names:
        raise RuleSetError(f"{keep} must hold a list named 'keep' with at least one rule")
    out: list[Path] = []
    for name in names:
        if not isinstance(name, str) or Path(name).name != name or not name.endswith(".md"):
            raise RuleSetError(f"{keep}: {name!r} is not the name of a rule file (like voice.md)")
        shorter, full = rules / SHORT_DIR / name, rules / name
        chosen = shorter if shorter.is_file() else full
        if not chosen.is_file():
            raise RuleSetError(f"{keep} names {name}, and there is no such rule in {rules}")
        if chosen in out:
            raise RuleSetError(f"{keep} names {name} twice")
        out.append(chosen)
    return out


def rules_for(commons: Path, *, short: bool = False) -> list[Path]:
    return short_rules(commons) if short else full_rules(commons)


def machine_choice() -> str:
    """``"short"`` when this machine last installed OpenCode with the short
    set, else ``"full"``. A missing or broken file means full."""
    from .repo import MACHINE_SETTINGS_FILE

    try:
        data = yaml.safe_load(MACHINE_SETTINGS_FILE.read_text(encoding="utf-8")) or {}
    except Exception:  # noqa: BLE001 - nothing chosen
        return FULL
    return SHORT if isinstance(data, dict) and data.get(MACHINE_KEY) == SHORT else FULL


def set_machine_choice(choice: str) -> None:
    """Remember the choice in ``machine.yaml``; every other line is kept."""
    from .repo import MACHINE_SETTINGS_FILE

    path = MACHINE_SETTINGS_FILE
    data: dict = {}
    if path.is_file():
        try:
            loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (yaml.YAMLError, OSError, UnicodeError) as exc:
            raise RuleSetError(f"{path} cannot be read, so the choice of rules cannot be remembered "
                               f"in it: {exc}") from exc
        data = loaded if isinstance(loaded, dict) else {}
    if choice == SHORT:
        data[MACHINE_KEY] = SHORT
    else:
        data.pop(MACHINE_KEY, None)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
