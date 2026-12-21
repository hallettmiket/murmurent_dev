"""
Purpose: Compare the graded-case records of two sets of runs, for example a
         new model against the one in use.
Author:  Mike Hallett
Date:    2026-12-21
Input:   The run folders under ``~/.murmurent/agent_eval/`` (one JSON record
         for each case, written by ``murmurent agent eval``), and the
         ``run.json`` in each that says how the run was made.
Output:  A table: for each case, how many runs passed on each side.

A model does not give the same answer twice, so one run of the cases says
little: the same model has scored 2 and 6 of 8 on the same day. The comparison
therefore counts passes over several runs a side, and says how often a
difference of that size would arise by chance.
"""
from __future__ import annotations

import datetime as _dt
import json
import math
import re
from pathlib import Path
from typing import Any

from . import agent_eval as _ae

RUN_FILE = "run.json"
_LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")
_RUN_NAME = re.compile(r"\d{4}-\d{2}-\d{2}-\d{6}(-\d+)?\Z")


class CompareError(ValueError):
    """A label or run that cannot be used, with the reason."""


def check_label(label: str) -> str:
    if not _LABEL.match(label) or _RUN_NAME.match(label):
        raise CompareError(f"a label is letters, digits, dots, dashes and underscores, at most 64, and not "
                           f"shaped like a run's own name; got {label!r}")
    return label


def write_run(run_dir: Path, settings: dict[str, Any]) -> None:
    """Record how a run was made beside its case records."""
    (run_dir / RUN_FILE).write_text(json.dumps(settings, indent=2, default=str) + "\n")


def read_run(run_dir: Path) -> dict[str, Any]:
    try:
        data = json.loads((run_dir / RUN_FILE).read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def all_runs() -> list[Path]:
    base = _ae.state_dir()
    return sorted(d for d in base.iterdir() if d.is_dir() and _RUN_NAME.match(d.name)) if base.is_dir() else []


def case_records(run_dir: Path) -> list[dict[str, Any]]:
    out = []
    for f in sorted(run_dir.glob("*.json")):
        if f.name == RUN_FILE:
            continue
        try:
            row = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if (isinstance(row, dict) and isinstance(row.get("id"), str) and row["id"]
                and row.get("status") in ("PASS", "FAIL", "ERROR")):
            out.append(row)
    return out


def pick(selector: str) -> list[Path]:
    """The runs a selector names: run folder names or labels, comma separated."""
    runs = all_runs()
    by_name = {d.name: d for d in runs}
    out: list[Path] = []
    for word in [w.strip() for w in selector.split(",") if w.strip()]:
        if word in by_name:
            found = [by_name[word]]
        else:
            found = [d for d in runs if read_run(d).get("label") == word]
        if not found:
            labels = sorted({str(read_run(d).get("label")) for d in runs if read_run(d).get("label")})
            raise CompareError(f"no run is named or labelled {word!r}. Labels in use: "
                               f"{', '.join(labels) or 'none'}. Runs are listed by: murmurent agent eval-runs")
        out += [d for d in found if d not in out]
    if not out:
        raise CompareError("name at least one run or label")
    return out


def label_runs(label: str, names: list[str]) -> list[Path]:
    """Give earlier runs a label. Only the label is written; the case records
    are never touched."""
    check_label(label)
    by_name = {d.name: d for d in all_runs()}
    missing = [n for n in names if n not in by_name]
    if missing:
        raise CompareError(f"no such run: {', '.join(missing)}")
    done = []
    for n in names:
        d = by_name[n]
        settings = read_run(d)
        settings["label"] = label
        settings.setdefault("labelled_afterwards", _dt.date.today().isoformat())
        write_run(d, settings)
        done.append(d)
    return done


def tally(run_dirs: list[Path]) -> dict[str, dict[str, Any]]:
    """For each case: in how many of the runs it passed, failed, or could not
    be graded (ran out of time or ended in an error)."""
    out: dict[str, dict[str, Any]] = {}
    for d in run_dirs:
        for row in case_records(d):
            t = out.setdefault(row["id"], {"agent": row.get("agent", ""), "title": row.get("title", ""),
                                           "PASS": 0, "FAIL": 0, "ERROR": 0})
            t[row["status"]] += 1
    return out


def chance(a_pass: int, a_n: int, b_pass: int, b_n: int) -> float:
    """Fisher's exact test, two-sided: how often two sides that pass equally
    often would differ by at least this much. 1.0 when either side is empty."""
    if a_n <= 0 or b_n <= 0:
        return 1.0
    total_pass, n = a_pass + b_pass, a_n + b_n

    def p(k: int) -> float:
        return math.comb(a_n, k) * math.comb(b_n, total_pass - k) / math.comb(n, total_pass)

    low, high = max(0, total_pass - b_n), min(a_n, total_pass)
    seen = p(a_pass)
    return min(1.0, sum(p(k) for k in range(low, high + 1) if p(k) <= seen * (1 + 1e-9)))


def _cell(t: dict[str, Any] | None) -> str:
    if not t:
        return "not run"
    n = t["PASS"] + t["FAIL"] + t["ERROR"]
    return f"{t['PASS']} of {n}" + (f" ({t['ERROR']} not graded)" if t["ERROR"] else "")


def _describe(run_dirs: list[Path]) -> str:
    models = sorted({str(read_run(d).get("model")) for d in run_dirs if read_run(d).get("model")})
    graded = graded_runs(run_dirs)
    empty = len(run_dirs) - graded
    return (f"{graded} run(s)" + (f", and {empty} that graded nothing" if empty else "")
            + (f", model {', '.join(models)}" if models else ""))


def graded_runs(run_dirs: list[Path]) -> int:
    """How many of the runs graded at least one case. A run that stopped
    before its first case (a mistyped model name, say) leaves a folder and a
    label behind, and it is not a run of anything."""
    return sum(1 for d in run_dirs if any(r["status"] in ("PASS", "FAIL") for r in case_records(d)))


def compare(base: str, new: str) -> dict[str, Any]:
    """The comparison as data: each case's tally on each side, and the totals
    over the cases both sides ran."""
    base_runs, new_runs = pick(base), pick(new)
    both = set(base_runs) & set(new_runs)
    if both:
        raise CompareError("the same run is on both sides: " + ", ".join(sorted(d.name for d in both)))
    a, b = tally(base_runs), tally(new_runs)
    shared = sorted(set(a) & set(b))
    tot = {side: {k: sum(t[c][k] for c in shared) for k in ("PASS", "FAIL", "ERROR")}
           for side, t in (("base", a), ("new", b))}
    for side in tot.values():
        side["n"] = side["PASS"] + side["FAIL"] + side["ERROR"]
    return {"base": {"selector": base, "runs": [d.name for d in base_runs], "what": _describe(base_runs)},
            "new": {"selector": new, "runs": [d.name for d in new_runs], "what": _describe(new_runs)},
            "graded_runs": {"base": graded_runs(base_runs), "new": graded_runs(new_runs)},
            "cases": {c: {"agent": (a.get(c) or b.get(c))["agent"], "title": (a.get(c) or b.get(c))["title"],
                          "base": a.get(c), "new": b.get(c)} for c in sorted(set(a) | set(b))},
            "shared": shared, "totals": tot,
            "chance": chance(tot["base"]["PASS"], tot["base"]["n"], tot["new"]["PASS"], tot["new"]["n"])}


def compare_text(base: str, new: str) -> str:
    """The comparison as a table a person can read, in Markdown."""
    c = compare(base, new)
    lines = [f"**{base}** ({c['base']['what']}) against **{new}** ({c['new']['what']})", "",
             f"| Case | Agent | {base} | {new} |", "|---|---|---|---|"]
    for cid, row in c["cases"].items():
        lines.append(f"| `{cid}` | {row['agent']} | {_cell(row['base'])} | {_cell(row['new'])} |")
    tb, tn = c["totals"]["base"], c["totals"]["new"]

    def share(t: dict[str, int]) -> str:
        return f"{t['PASS']} of {t['n']}" + (f" ({100 * t['PASS'] / t['n']:.0f}%)" if t["n"] else "")

    lines += [f"| **Passed**, cases both ran | | **{share(tb)}** | **{share(tn)}** |", ""]
    if not c["shared"]:
        lines.append("The two sides ran no case in common, so there is nothing to compare.")
        return "\n".join(lines)
    only = [cid for cid in c["cases"] if cid not in c["shared"]]
    if only:
        lines.append(f"Left out of the totals, because only one side ran them: {', '.join(only)}.")
    p = c["chance"]
    few = min(c["graded_runs"]["base"], c["graded_runs"]["new"]) < 3
    if tb["n"] and tn["n"]:
        lines.append(f"If the two passed equally often, a difference at least this large would arise by chance "
                     f"about {100 * p:.0f} times in 100. " +
                     ("That is too often to call one better." if p > 0.05 else
                      "That is seldom enough to take the difference seriously.") +
                     " The figure is rough: cases in one run are not independent of each other.")
    if few:
        lines.append("One side has fewer than three runs. The same model has scored 2 and 6 of 8 on these "
                     "cases on one day, so run each side at least three times before deciding.")
    lines.append("A case counted as not graded ran out of time or ended in an error; it is not a pass.")
    return "\n".join(lines)


def runs_text() -> str:
    """Every run on this machine, newest last: its label, model and score."""
    lines = []
    for d in all_runs():
        rows, s = case_records(d), read_run(d)
        if not rows:
            continue
        passed = sum(r["status"] == "PASS" for r in rows)
        extra = [str(s[k]) if k in ("label", "model") else f"{k} {s[k]}"
                 for k in ("label", "model", "temperature") if s.get(k) not in (None, "")]
        if s.get("short_rules"):
            extra.append("short rules")
        lines.append(f"{d.name}  {passed} of {len(rows)} passed" + ("  " + ", ".join(extra) if extra else ""))
    return "\n".join(lines) or "No runs recorded on this machine."
