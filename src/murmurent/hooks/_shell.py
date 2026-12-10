"""
Purpose: Shared shell-command parsing for the data hooks (raw_guard,
         protected_paths): split a command line into simple commands, and
         recognize commands that change files in place (sed -i, perl -i) or
         delete what they find (find -delete, find -exec rm).
Author: Mike Hallett (with Claude Code)
Date: 2026-12-09
Input: a Bash command string.
Output: lists of tokens, and the paths a command would change.

Splitting on ``;``, ``&&``, ``||``, ``|``, ``&`` and newlines keeps one
command's arguments from being read as another's, so ``mv a b; ls <governed>``
is not taken as a move of the governed file.
"""

from __future__ import annotations

import re
import shlex

OPERATORS = {";", "&&", "||", "|", "&", "|&", ";;", "\n", "(", ")"}
IN_PLACE_EDITORS = {"sed", "gsed", "perl", "ruby"}
FIND_MUTATING_ACTIONS = {"-delete"}
FIND_EXEC = {"-exec", "-execdir", "-ok", "-okdir"}
FIND_EXEC_MUTATING = {"rm", "unlink", "mv", "shred", "truncate", "chmod", "chown",
                      "sed", "gsed", "perl", "tee", "dd"}


def segments(command: str) -> list[list[str]] | None:
    """The simple commands of ``command``, each as a list of tokens.

    Returns None when the line cannot be parsed (unbalanced quotes)."""
    lex = shlex.shlex(command.replace("\n", " ; "), posix=True, punctuation_chars=True)
    lex.whitespace_split = True
    lex.commenters = "#"
    try:
        tokens = list(lex)
    except ValueError:
        return None
    out: list[list[str]] = [[]]
    for tok in tokens:
        if tok in OPERATORS or (tok and set(tok) <= set(";&|()")):
            if out[-1]:
                out.append([])
        else:
            out[-1].append(tok)
    return [seg for seg in out if seg]


def _name(tok: str) -> str:
    return tok.rsplit("/", 1)[-1]


def in_place_targets(seg: list[str]) -> list[str]:
    """Arguments of an in-place edit (``sed -i``, ``perl -pi``), else []."""
    for i, tok in enumerate(seg):
        if _name(tok) in IN_PLACE_EDITORS:
            args = seg[i + 1:]
            flags = [a for a in args if a.startswith("-")]
            in_place = any(f == "--in-place" or f.startswith("--in-place=")
                           or re.match(r"^-[A-Za-z]*i", f) for f in flags)
            if in_place:
                return [a for a in args if not a.startswith("-")]
    return []


def find_mutation_targets(seg: list[str]) -> list[str]:
    """The search roots of a ``find`` that deletes or changes what it finds."""
    for i, tok in enumerate(seg):
        if _name(tok) != "find":
            continue
        args = seg[i + 1:]
        mutates = any(a in FIND_MUTATING_ACTIONS for a in args)
        for j, a in enumerate(args):
            if a in FIND_EXEC and j + 1 < len(args) and _name(args[j + 1]) in FIND_EXEC_MUTATING:
                mutates = True
        if mutates:
            roots = []
            for a in args:
                if a.startswith("-") or a in ("(", "!"):
                    break
                roots.append(a)
            return roots
    return []
