"""
Purpose: Choose which of a lab server's models OpenCode opens with, from a few
         words ("use muse glimmer") instead of the model's exact name.
Author:  Mike Hallett
Date:    2026-12-21
Input:   The words, and the models murmurent's install wrote into OpenCode's
         settings file (``opencode.json``, provider ``lab``).
Output:  The one model the words name, written as OpenCode's default model;
         or the candidates, and no change, when the words fit none or several.

The match is plain and repeatable: no model is asked what the words mean. The
words are cut into letters-and-digits pieces, filler ("use", "the", "model",
"please") is dropped, and a model fits when every remaining piece is found in
its name. Several fits are narrowed to an exact name, if there is one, and
otherwise reported back for the person to say more.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from .harness_opencode import CONFIG_FILE, PROVIDER, OpenCodeProfile

#: Words in a request that say nothing about which model is meant.
FILLER = frozenset("""a an and for i id like me model models my now on our please switch the to use
using want we with would lab faraday local server""".split())


class ChoiceError(Exception):
    """The settings file is missing, unreadable, or holds no lab model."""


def config_path(home: Path | None = None) -> Path:
    rules = OpenCodeProfile().install_paths(home or Path.home()).rules
    assert rules is not None
    return rules.parent / CONFIG_FILE


def _read(home: Path | None = None) -> tuple[Path, dict[str, Any]]:
    path = config_path(home)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ChoiceError("OpenCode has no lab model set up on this machine. Set one up with: "
                          "murmurent install --harness opencode --model-socket <the socket's path>") from None
    except (OSError, ValueError) as exc:
        raise ChoiceError(f"{path} cannot be read: {exc}") from exc
    if not isinstance(data, dict):
        raise ChoiceError(f"{path} is not a settings file murmurent wrote")
    return path, data


def installed(home: Path | None = None) -> tuple[str, list[str]]:
    """The model OpenCode opens with (``""`` when it is not a lab model) and
    the lab models it has been given, in the order the install wrote them."""
    _, data = _read(home)
    providers = data.get("providers")
    lab = providers.get(PROVIDER) if isinstance(providers, dict) else None
    listed = lab.get("models") if isinstance(lab, dict) else None
    models = [m for m in listed if isinstance(m, str)] if isinstance(listed, dict) else []
    if not models:
        raise ChoiceError("OpenCode has no lab model set up on this machine. Set one up with: "
                          "murmurent install --harness opencode --model-socket <the socket's path>")
    current = str(data.get("model") or "")
    prefix = PROVIDER + "/"
    return (current[len(prefix):] if current.startswith(prefix) else ""), models


def pieces(text: str) -> list[str]:
    """Lower-case runs of letters, and numbers with their decimal points:
    "Qwen3.8-27B" gives qwen, 3.8, 27, b."""
    return re.findall(r"[a-z]+|[0-9]+(?:\.[0-9]+)*", text.lower())


def _letters_fit(word: str, piece: str) -> bool:
    return piece.isalpha() and piece.startswith(word)       # "glim" for glimmer


def _number_fits(word: str, piece: str) -> bool:
    return piece == word or piece.startswith(word + ".")    # "3" for 3.8, never for 35


def _fits(wanted: list[str], have: list[str]) -> bool:
    """Whether every wanted piece is in the name. A number said straight after
    a word belongs to that word: "qwen 3" fits a name where a number starting
    with 3 follows "qwen", and not one that has a 3 somewhere else."""
    for i, w in enumerate(wanted):
        if w[0].isdigit():
            before = wanted[i - 1] if i and wanted[i - 1].isalpha() else ""
            ok = any(_number_fits(w, h) and (not before or (j and _letters_fit(before, have[j - 1])))
                     for j, h in enumerate(have))
        else:
            ok = any(_letters_fit(w, h) for h in have)
        if not ok:
            return False
    return True


def match(words: str, models: list[str]) -> list[str]:
    """The models the words fit. One model: that is the choice. None or
    several: the person must say more."""
    said = words.strip()
    for m in models:                       # the exact name, with or without "lab/", always wins
        if said in (m, f"{PROVIDER}/{m}"):
            return [m]
    # Filler is dropped only as a whole word: the "a" of "a3b" is part of a
    # name. And when every word said, filler included, fits exactly one model
    # ("org model 9" for org/model-9b), that reading wins.
    whole = [w for w in said.split() if pieces(w)]
    everything = [p for w in whole for p in pieces(w)]
    wanted = [p for w in whole if w.lower().strip(".,;:!?\"'") not in FILLER for p in pieces(w)]
    if not wanted:
        return []
    strict = [m for m in models if _fits(everything, pieces(m))]
    if len(strict) == 1:
        return strict
    return [m for m in models if _fits(wanted, pieces(m))]


def choose(words: str, home: Path | None = None) -> tuple[str, list[str]]:
    """Make the one model the words fit OpenCode's default. Returns that model
    and the candidates considered. With no single fit nothing is written and
    the model returned is ``""``."""
    path, data = _read(home)
    _, models = installed(home)
    fits = match(words, models)
    if len(fits) != 1:
        return "", fits
    data["model"] = f"{PROVIDER}/{fits[0]}"
    text = json.dumps(data, indent=2) + "\n"
    # The file holds the connector's pass: this account's alone, and never
    # written through a link another program put in its place.
    try:
        fd = os.open(path, os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0))
    except OSError as exc:
        raise ChoiceError(f"{path} cannot be written ({exc.strerror or exc}), so nothing was changed. "
                          "If it is a link, or not yours to write, run the install again: "
                          "murmurent install --harness opencode") from exc
    try:
        os.fchmod(fd, 0o600)
        os.ftruncate(fd, 0)
        os.write(fd, text.encode("utf-8"))
    except OSError as exc:
        raise ChoiceError(f"{path} could not be written: {exc.strerror or exc}") from exc
    finally:
        os.close(fd)
    return fits[0], fits
