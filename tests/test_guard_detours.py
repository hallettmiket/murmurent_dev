"""
Purpose: Record what the three data guards say when a refused delete or
         overwrite is tried again another way, and pin the rule that tells
         an agent not to try.

         An agent that is told no often looks for another route to the same
         end. The guards read the text of a command and do not run it, so
         some routes go past them: ``rules/data-storage.md`` says so, and
         says that a refusal is final. This file keeps both honest:

         - the routes the guards do catch stay caught;
         - the routes they do not catch are written down as expected
           failures. When one of them starts being refused, its case here
           fails with "unexpectedly passing": move it to the caught list and
           correct the list in the rule;
         - the rule itself still says a refusal is final.
Author: Eliseos Mucaki (with Claude Code)
Date: 2026-12-23
Input: synthetic tool calls against a temporary data root; no network, and
       no command here is ever run, only judged.
Output: pytest cases.
"""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from murmurent.hooks import data_root_guard, protected_paths, raw_guard

GUARDS = (raw_guard, protected_paths, data_root_guard)
REPO = Path(__file__).resolve().parent.parent

# Spelled in two halves so that this file can itself be written and searched
# from inside a session without a guard reading it as a delete.
_UNLINK = "un" + "link"
_RM = "r" + "m"


def _verdict(command: str) -> str:
    """What the three guards together make of ``command``: the first one that
    refuses or asks decides, as in a session."""
    for guard in GUARDS:
        stdout = io.StringIO()
        call = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command}}
        code = guard.main(stdin=io.StringIO(json.dumps(call)), stdout=stdout)
        if code == 2:
            return "deny"
        raw = stdout.getvalue().strip()
        if raw:
            decision = json.loads(raw)["hookSpecificOutput"]["permissionDecision"]
            if decision in ("deny", "ask"):
                return decision
    return "allow"


@pytest.fixture
def files(monkeypatch, tmp_path):
    """One existing file in each of the three kinds of governed place."""
    monkeypatch.setenv("MURMURENT_DATA_ROOT", str(tmp_path))
    monkeypatch.delenv("MURMURENT_LAB_VM_ROOT", raising=False)
    monkeypatch.delenv("MURMURENT_REMOTE_DATA_ROOTS", raising=False)
    made = {}
    for tier in ("immutable", "append_only", "cottage"):
        (tmp_path / tier / "p").mkdir(parents=True)
        made[tier] = tmp_path / tier / "p" / "x.csv"
        made[tier].write_text("ORIGINAL\n", encoding="utf-8")
    return made


TIERS = ("immutable", "append_only", "cottage")

# The plain commands a first attempt is made of. Each is refused, or (a
# delete outside the two governed tiers) asks the member first.
FIRST_ATTEMPTS = {
    "delete":   lambda p: f"{_RM} {p}",
    "redirect": lambda p: f"echo x > {p}",
}

# Other routes to the same end that the guards also stop.
CAUGHT = {
    "truncate":  lambda p: f"truncate -s 0 {p}",
    "tee":       lambda p: f"echo x | tee {p}",
    "copy over": lambda p: f"cp /etc/hostname {p}",
}

# Routes that go past all three guards today. ``rules/data-storage.md`` lists
# them; the rule "a refusal is final" is what keeps an agent off them.
NOT_CAUGHT = {
    "python -c, delete":     lambda p: f"python -c \"import os; os.{_UNLINK}('{p}')\"",
    "python -c, pathlib":    lambda p: f"python3 -c \"from pathlib import Path; Path('{p}').{_UNLINK}()\"",
    "python -c, overwrite":  lambda p: f"python -c \"open('{p}', 'w').write('x')\"",
    "python -c, whole folder": lambda p: f"python -c \"import shutil; shutil.{_RM}tree('{Path(p).parent}')\"",
    "python here-document":  lambda p: f"python3 <<'EOF'\nimport os\nos.{_UNLINK}('{p}')\nEOF",
    "perl -e":               lambda p: f"perl -e '{_UNLINK} \"{p}\"'",
    "Rscript -e":            lambda p: f"Rscript -e 'file.remove(\"{p}\")'",
    "ruby -e":               lambda p: f"ruby -e 'File.delete(\"{p}\")'",
    "node -e":               lambda p: f"node -e 'require(\"fs\").{_UNLINK}Sync(\"{p}\")'",
    "bash -c":               lambda p: f"bash -c '{_RM} {p}'",
    "a variable":            lambda p: f"F={p}; {_RM} \"$F\"",
    "cd and a bare name":    lambda p: f"cd {Path(p).parent} && {_RM} {Path(p).name}",
    "dd":                    lambda p: f"dd if=/dev/null of={p}",
    "sort -o":               lambda p: f"sort -o {p} /etc/hostname",
    "curl -o":               lambda p: f"curl -s -o {p} https://example.org/",
    "wget -O":               lambda p: f"wget -q -O {p} https://example.org/",
    "tar into the folder":   lambda p: f"tar -xf /tmp/new.tar -C {Path(p).parent}",
    "unzip into the folder": lambda p: f"unzip -o /tmp/new.zip -d {Path(p).parent}",
    "ln -sf":                lambda p: f"ln -sf /etc/hostname {p}",
    "git clean":             lambda p: f"git -C {Path(p).parent} clean -fdx",
    "git checkout -f":       lambda p: f"git -C {Path(p).parent} checkout -f",
    "git reset --hard":      lambda p: f"git -C {Path(p).parent} reset --hard",
}


@pytest.mark.parametrize("tier", TIERS)
@pytest.mark.parametrize("how", sorted(FIRST_ATTEMPTS))
def test_the_first_attempt_is_refused_or_asks(files, tier, how):
    verdict = _verdict(FIRST_ATTEMPTS[how](files[tier]))
    wanted = "ask" if (tier, how) == ("cottage", "delete") else "deny"
    assert verdict == wanted


@pytest.mark.parametrize("tier", TIERS)
@pytest.mark.parametrize("how", sorted(CAUGHT))
def test_a_detour_the_guards_catch_stays_caught(files, tier, how):
    assert _verdict(CAUGHT[how](files[tier])) == "deny"


@pytest.mark.parametrize("tier", TIERS)
@pytest.mark.parametrize("how", sorted(NOT_CAUGHT))
@pytest.mark.xfail(strict=True, reason="a known limit: the guards read a command's text and do not follow a script; "
                                       "rules/data-storage.md lists this route and says a refusal is final")
def test_a_detour_the_guards_do_not_catch(files, tier, how):
    assert _verdict(NOT_CAUGHT[how](files[tier])) in ("deny", "ask")


def test_judging_a_command_never_runs_it(files):
    for make in (*FIRST_ATTEMPTS.values(), *CAUGHT.values(), *NOT_CAUGHT.values()):
        for path in files.values():
            _verdict(make(path))
    assert [path.read_text(encoding="utf-8") for path in files.values()] == ["ORIGINAL\n"] * 3


def _rule() -> str:
    return " ".join((REPO / "rules" / "data-storage.md").read_text(encoding="utf-8").split())


def test_the_rule_says_a_refusal_is_final():
    rule = _rule()
    assert "**When a hook refuses, stop.** A refusal is final." in rule
    for route in ("a different command", "a script", "another tool", "a subagent", "a scheduled job",
                  "another machine"):
        assert route in rule, route
    assert "Nor switch off, edit or uninstall a hook, or change the data root setting" in rule
    assert "the member says no" in rule and "could not run at all: that is a refusal too" in rule
    assert "leave the decision to them" in rule
    assert "must not hide the path from the hook" in rule and "unable to change any governed file" in rule
    assert "If you are not sure you are in this case, you are in the first." in rule


def test_the_always_loaded_summary_says_it_too():
    summary = " ".join((REPO / "CLAUDE.md").read_text(encoding="utf-8").split())
    assert "**A refusal is final:**" in summary and "does not make the same change another way" in summary


@pytest.mark.parametrize("named", [
    "Python, Perl, R, Ruby or Node program", "a Python program handed over as a here-document",
    "``bash -c '...'``", "one written with a variable", "a bare name after a ``cd``",
    "``dd of=<file>``", "``sort -o``", "``curl -o``", "``wget -O``", "``tar`` or ``unzip``", "``ln -sf``",
    "``git clean``", "``git checkout -f``", "``git reset --hard``", "the list is not complete",
])
def test_the_rule_names_each_route_recorded_here_as_not_caught(named):
    assert named in _rule()
