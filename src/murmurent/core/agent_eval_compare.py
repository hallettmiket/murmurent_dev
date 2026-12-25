"""
Purpose: Compare the graded-case records of two sets of runs, for example a
         new model against the one in use.
Author:  Mike Hallett
Date:    2026-12-21
Input:   The run folders under ``~/.murmurent/agent_eval/`` (one JSON record
         for each case, written by ``murmurent agent eval``), and the
         ``run.json`` in each that says how the run was made.
Output:  A table: for each case, how many runs passed on each side; and a
         sentence for each thing that differed between the sides besides
         what was meant to (the model that really ran, the grader's model,
         the effort, the Claude Code version).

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
from fractions import Fraction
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
    except (OSError, ValueError, RecursionError):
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
        except (OSError, ValueError, RecursionError):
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
    graded = graded_runs(run_dirs)
    empty = len(run_dirs) - graded
    ran = what_ran(run_dirs)
    on = ", ".join(ran["models"])
    if ran["asked"]:
        model = f", model {', '.join(ran['asked'])}" + ("; no model named in some runs" if ran["asked_none"] else "")
    elif on and not ran["asked_unknown"]:
        model = f", no model named; ran on {on}"
    elif on:
        model = f", ran on {on}; the model asked for is not recorded"
    else:
        model = ""
    return f"{graded} run(s)" + (f", and {empty} that graded nothing" if empty else "") + model


def _names(value: Any) -> list[str]:
    """A record's list of names, whatever a hand-edited record holds there."""
    return [v for v in value if isinstance(v, str) and v] if isinstance(value, list) else []


def _by_claude_code(run: dict[str, Any]) -> bool:
    """Whether a run's agent sessions were Claude Code's. The effort and the
    Claude Code version say something only of those; a run in another program
    has neither, which is not the same as not having written it down."""
    return (run.get("harness") or "claude") == "claude"


def _sessions(run_dirs: list[Path]) -> dict[str, list[dict[str, Any]]]:
    """For each case, what each of its sessions on this side ran: the models,
    the grader's models, the effort and the Claude Code version, each ``None``
    where the record does not say."""
    out: dict[str, list[dict[str, Any]]] = {}
    for d in run_dirs:
        claude = _by_claude_code(read_run(d))
        for row in case_records(d):
            version = row.get("claude_code_version")
            out.setdefault(row["id"], []).append({
                "models": tuple(sorted(set(_names(row.get("models"))))) or None,
                "grader": tuple(sorted(set(_names(row.get("grader_models"))))) or None,
                "effort": (row["effort"].strip(),) if claude and isinstance(row.get("effort"), str) else None,
                "version": (version.strip(),) if claude and isinstance(version, str) and version.strip() else None})
    return out


def what_ran(run_dirs: list[Path]) -> dict[str, Any]:
    """What the records of one side say ran, over all its runs: the models
    asked for, the models the sessions and the grading sessions used, the
    effort the agents were handed, and the Claude Code version.

    Three things are kept apart that are easy to take for one another. A run
    whose record names a model; a run whose record says none was named
    (``asked_none``); and a run whose record does not say either way
    (``asked_unknown``): one made before ``run.json`` existed and labelled
    afterwards. ``recorded`` says the same of the grader, the effort and the
    version: whether the records hold them at all."""
    asked: set[str] = set()
    asked_none = asked_unknown = False
    models: set[str] = set()
    graders: set[str] = set()
    efforts: set[str] = set()
    versions: set[str] = set()
    recorded = {"models": False, "grader": False, "effort": False, "version": False}
    claude_runs = any_record = False
    for d in run_dirs:
        run = read_run(d)
        claude = _by_claude_code(run)
        rows = case_records(d)
        if "model" not in run:
            asked_unknown = True
        elif isinstance(run["model"], str) and run["model"].strip():
            asked.add(run["model"].strip())
        else:
            asked_none = True
        claude_runs = claude_runs or (claude and bool(rows))
        any_record = any_record or bool(rows)
        for row in rows:
            models.update(_names(row.get("models")))
            recorded["models"] = recorded["models"] or bool(_names(row.get("models")))
            if "grader_models" in row:
                recorded["grader"] = True
                graders.update(_names(row["grader_models"]))
            if claude and isinstance(row.get("effort"), str):
                recorded["effort"] = True
                efforts.add(row["effort"].strip())
            version = row.get("claude_code_version")
            if claude and isinstance(version, str) and version.strip():
                recorded["version"] = True
                versions.add(version.strip())
    return {"asked": sorted(asked), "asked_none": asked_none, "asked_unknown": asked_unknown,
            "models": sorted(models), "grader_models": sorted(graders), "effort": sorted(efforts),
            "claude_code_versions": sorted(versions), "recorded": recorded, "by_claude_code": claude_runs,
            "any_record": any_record}


def _mix(sessions: list[dict[str, Any]], what: str) -> dict[tuple[str, ...], Fraction]:
    """The share of a case's sessions that ran each thing, over the sessions
    whose record says. Shares, not counts: three runs against five on the
    same model is the same mix."""
    said = [s[what] for s in sessions if s[what] is not None]
    return {v: Fraction(said.count(v), len(said)) for v in set(said)}


def _differing(a: dict[str, list[dict[str, Any]]], b: dict[str, list[dict[str, Any]]], what: str) -> list[str]:
    """The cases both sides ran whose sessions did not run the same mix of
    ``what``. Compared case by case, because two sides can use the same
    models overall and still have run each case on a different one."""
    return [c for c in sorted(set(a) & set(b))
            if _mix(a[c], what) and _mix(b[c], what) and _mix(a[c], what) != _mix(b[c], what)]


def _share(sessions: dict[str, list[dict[str, Any]]], cases: list[str], what: str) -> str:
    """In words, what one side's sessions of those cases ran."""
    said = [s[what] for c in cases for s in sessions[c] if s[what] is not None]
    count: dict[str, int] = {}
    for value in said:
        for name in value:
            count[name] = count.get(name, 0) + 1
    words = {name: name or "the program's default" for name in count}
    if all(n == len(said) for n in count.values()):
        return ", ".join(words[name] for name in sorted(count))
    first, parts = True, []
    for name in sorted(count, key=lambda k: (-count[k], k)):
        parts.append(f"{words[name]} in {count[name]} of {len(said)}" + (" sessions" if first else ""))
        first = False
    return ", ".join(parts)


def _cases(cases: list[str], most: int = 8) -> str:
    listed = ", ".join(cases[:most]) + (f" and {len(cases) - most} more" if len(cases) > most else "")
    return ("case " if len(cases) == 1 else "cases ") + listed


def _asked(ran: dict[str, Any]) -> tuple[tuple[str, ...], bool]:
    return tuple(ran["asked"]), bool(ran["asked_none"])


def _asked_words(ran: dict[str, Any]) -> str:
    return "; ".join(ran["asked"] + (["no model named"] if ran["asked_none"] else []))


def notes(base: str, new: str, base_runs: list[Path], new_runs: list[Path]) -> list[str]:
    """What differs between the two sides besides what the reader meant to
    change, one plain sentence each.

    Two sides that were each asked for one model, and not the same one, get
    no sentence about the model: that difference is the comparison. A side
    whose records do not say what was asked for is never taken to have asked
    for nothing; the sentence then says the records are silent. A side whose
    records say nothing about the grader, the effort or the version, where
    the other side's do, is named, so that silence is not read as "the
    same"."""
    a, b = what_ran(base_runs), what_ran(new_runs)
    sa, sb = _sessions(base_runs), _sessions(new_runs)
    out: list[str] = []

    def sides(cases: list[str], what: str) -> str:
        one, other = _share(sa, cases, what), _share(sb, cases, what)
        same = " Each side used the same ones overall, but not for the same cases." if one == other else ""
        return f"in {_cases(cases)}: {base} on {one}; {new} on {other}.{same}"

    cases = _differing(sa, sb, "models")
    if cases:
        silent = [label for label, side in ((base, a), (new, b)) if side["asked_unknown"]]
        uniform = all(len(side["asked"]) + side["asked_none"] == 1 for side in (a, b))
        if silent:
            out.append(f"The sessions did not run on the same models {sides(cases, 'models')} The records of "
                       f"{' and of '.join(silent)} do not say which model was asked for, so it cannot be told "
                       "whether that was meant.")
        elif _asked(a) == _asked(b):
            lead = ("Neither side named a model" if not a["asked"] else
                    f"Both sides were asked for {a['asked'][0]}" if uniform else
                    f"Both sides were asked the same way ({_asked_words(a)})")
            out.append(f"{lead}, yet the sessions did not run on the same models {sides(cases, 'models')} "
                       "A difference between the two sides may come from the model and not from what you changed.")
        elif not uniform:
            mixed = [f"{label} ({_asked_words(side)})" for label, side in ((base, a), (new, b))
                     if len(side["asked"]) + side["asked_none"] > 1]
            out.append(f"The sessions did not run on the same models {sides(cases, 'models')} The runs of "
                       f"{' and of '.join(mixed)} were not all asked for the same model, so part of a "
                       "difference between the two sides may come from the model.")
    cases = _differing(sa, sb, "grader")
    if cases:
        out.append(f"The grading did not run on the same models {sides(cases, 'grader')} "
                   "The two sides may not have been marked by the same grader.")
    cases = _differing(sa, sb, "effort")
    if cases:
        out.append(f"The agent was not handed the same effort {sides(cases, 'effort')} "
                   "An agent that thinks harder can pass a case the same instructions failed.")
    cases = _differing(sa, sb, "version")
    if cases:
        out.append(f"Claude Code was not the same version {sides(cases, 'version')} The model and the "
                   "effort a session starts with can change from one version to the next.")
    words = {"models": "which models ran", "grader": "the grader's model", "effort": "the effort",
             "version": "the Claude Code version"}
    for label, side, other in ((base, a, b), (new, b, a)):
        # A side with no record at all has nothing to be silent about, and a
        # side run in another program has no Claude Code effort or version.
        silent = [words[k] for k in words if side["any_record"] and other["recorded"][k] and not side["recorded"][k]
                  and (k in ("models", "grader") or side["by_claude_code"])]
        if silent:
            out.append(f"The records of {label} do not say {', '.join(silent)}, so that could not be compared.")
    return out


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
    return {"base": {"selector": base, "runs": [d.name for d in base_runs], "what": _describe(base_runs),
                     "ran": what_ran(base_runs)},
            "new": {"selector": new, "runs": [d.name for d in new_runs], "what": _describe(new_runs),
                    "ran": what_ran(new_runs)},
            "notes": notes(base, new, base_runs, new_runs),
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
    lines += c["notes"]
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
