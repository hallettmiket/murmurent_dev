"""
Purpose: Run the worked example of a lab-in-the-loop cycle exactly as its
         walkthrough is written, line by line, and check that every file and
         every row of the example says SYNTHETIC.
Author: Timothy Wu (with Claude Code)
Date: 2026-12-25
Input: ``examples/lab_loop_example/`` and the ``world`` fixture, whose project
       record and data root are temporary folders.
Output: None; assertions only.

The three commands that sign (``loop approve``, ``loop memo accept``,
``loop decide``) run here through click's runner with the terminal check
replaced by the fixture. No person has yet run them at a real terminal.
"""

from __future__ import annotations

import csv
import os
import re
import shlex
import subprocess
from pathlib import Path

from click.testing import CliRunner

from murmurent.core import loop_memo as lm
from murmurent.core import loop_pack as lp
from murmurent.core import loop_records as lr
from murmurent.core import loop_return as ret

from .loop_fixtures import world  # noqa: F401

EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "lab_loop_example"
README = EXAMPLE / "SYNTHETIC_README.md"


def walkthrough_lines() -> list[str]:
    """The command lines of the walkthrough: every line of every ``bash``
    block after the marker."""
    text = README.read_text(encoding="utf-8").split("<!-- walkthrough", 1)[1]
    return [line for block in re.findall(r"```bash\n(.*?)```", text, re.S)
            for line in block.splitlines() if line.strip()]


def test_every_file_and_every_row_says_synthetic():
    files = sorted(p for p in EXAMPLE.rglob("*") if p.is_file())
    assert len(files) >= 10
    for path in files:
        assert "SYNTHETIC" in path.name, path.name
        assert "SYNTHETIC" in path.read_text(encoding="utf-8"), path.name
        if path.suffix == ".csv":
            with path.open(newline="", encoding="utf-8") as handle:
                for n, row in enumerate(csv.reader(handle), start=1):
                    if n > 1 or "sample_id" not in row:      # a header names columns
                        assert any("SYNTHETIC" in cell for cell in row), (path.name, n)


def test_the_example_holds_no_identifier_shape():
    for path in EXAMPLE.rglob("*"):
        if path.is_file():
            assert lm.identifier_shapes(path.read_text(encoding="utf-8")) == [], path.name


def test_the_walkthrough_runs_as_written(world):
    from murmurent.cli import cli
    world.monkeypatch.chdir(world.repo)
    world.monkeypatch.setenv("EXAMPLE", str(EXAMPLE))
    world.project(slack_channel_id="C0SYNTHETIC1")
    lines = walkthrough_lines()
    assert sum("murmurent loop" in line for line in lines) >= 17
    outputs: dict[str, str] = {}
    for line in lines:
        if "murmurent " not in line:
            done = subprocess.run(line, shell=True, cwd=world.repo, capture_output=True,
                                  text=True, env=dict(os.environ))
            assert done.returncode == 0, (line, done.stderr)
            continue
        words = shlex.split(os.path.expandvars(line))
        assert words[0].startswith("MURMURENT_USER=") and words[1] == "murmurent", line
        world.user(words[0].split("=", 1)[1])
        out = CliRunner().invoke(cli, words[2:], input="y\n")
        assert out.exit_code == 0, (line, out.output)
        outputs[" ".join(words[3:5])] = out.output

    loop = world.loop()
    assert "OK WITH FLAGS" in outputs["return C01-T1"]
    assert "bubble" in outputs["return C01-T1"]            # a standard project shows the flag
    assert "started no agent and no model" in outputs["analyze compound_viability"]
    memo = lm.get_memo(loop, "C01-T1")
    assert lm.memo_state(memo).state == lm.ACCEPTED
    standing = ret.live_return(memo)
    assert standing.verdict == "OK WITH FLAGS" and ret.files_problems(standing) == []
    assert [p["with_reading"] for p in lp.packs_on_record(loop, 1)] == [False, True]
    assert lp.decision_sign(loop, 1).valid
    assert lp.decision_record(loop, 1).meta["decision"] == "next"
    assert loop.current_cycle == 2
    found = lr.check_loop(loop)
    assert not [f for f in found if f.level == "problem"], [f.message for f in found]
    assert "cycle 1 decided:  next" in outputs["status compound_viability"]
    # Every Slack line went to the recorder, and holds nothing but an identifier, a state and a handle.
    assert [text for _c, text in world.posted] == [
        "C01-T1: approved (@member)", "C01-T1: sent (@member)", "C01-T1: agreed (@bench)",
        "C01-T1: in progress (@bench)", "C01-T1: returned (@bench)", "C01-T1: accepted (@member)",
        "C01: decided, next (@member)"]
    # The reading stayed out of the repository and out of the first pack.
    in_repo = "\n".join(p.read_text(errors="replace") for p in world.repo.rglob("*.md"))
    assert "I trust the plate" not in in_repo
    packs = world.data / "append_only" / "project_a" / loop.experiment_dir(1).name
    first = "\n".join(p.read_text(errors="replace") for p in (packs / "context_pack_1").rglob("*")
                      if p.is_file())
    second = "\n".join(p.read_text(errors="replace") for p in (packs / "context_pack_2").rglob("*")
                       if p.is_file())
    assert "I trust the plate" not in first and "I trust the plate" in second
