"""
Purpose: Choosing a lab model for OpenCode from a few words of its name.
Author:  Mike Hallett
Date:    2026-12-21
Input:   A throwaway OpenCode settings file.
Output:  Pass or fail.
"""
from __future__ import annotations

import json
import stat
from pathlib import Path

import pytest
from click.testing import CliRunner

from murmurent.core import model_choice as mc

MODELS = ["qwen3.8-27b-fp8", "Qwen4-35B-A3B-FP8", "Muse-Glimmer-30B", "Devstral-Small-2-24B-Instruct-2512"]


@pytest.fixture()
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"
    monkeypatch.setattr(Path, "home", lambda: h)
    f = mc.config_path(h)
    f.parent.mkdir(parents=True)
    f.write_text(json.dumps({"mcp": {"servers": {}}, "model": "lab/qwen3.8-27b-fp8",
                             "providers": {"lab": {"settings": {"apiKey": "a-pass"},
                                                   "models": {m: {"name": m} for m in MODELS}}}}))
    f.chmod(0o644)
    return h


@pytest.mark.parametrize("words, want", [
    ("use muse glimmer", ["Muse-Glimmer-30B"]),
    ("please switch to the Glimmer model", ["Muse-Glimmer-30B"]),
    ("glim", ["Muse-Glimmer-30B"]),
    ("devstral", ["Devstral-Small-2-24B-Instruct-2512"]),
    ("I want to use qwen 4", ["Qwen4-35B-A3B-FP8"]),
    ("qwen 3.8", ["qwen3.8-27b-fp8"]),
    ("lab/Qwen4-35B-A3B-FP8", ["Qwen4-35B-A3B-FP8"]),
    ("qwen", ["qwen3.8-27b-fp8", "Qwen4-35B-A3B-FP8"]),
    ("fp8", ["qwen3.8-27b-fp8", "Qwen4-35B-A3B-FP8"]),
    ("qwen 3", ["qwen3.8-27b-fp8"]),    # the 3 after "qwen", not the 3 in Qwen4's A3B
    ("qwen 35", []),                     # 35 follows the 4 in that name, not "qwen"
    ("35b", ["Qwen4-35B-A3B-FP8"]),
    ("glimmer 30", ["Muse-Glimmer-30B"]),
    ("devstral small 2", ["Devstral-Small-2-24B-Instruct-2512"]),
    ("qwen a3b", ["Qwen4-35B-A3B-FP8"]),  # the "a" of a3b is part of a name, not filler
    ("a3b", ["Qwen4-35B-A3B-FP8"]),
    ("use a qwen", ["qwen3.8-27b-fp8", "Qwen4-35B-A3B-FP8"]),   # "a" as a word of its own is filler
    ("claude", []),
    ("use the model please", []),
    ("", []),
])
def test_words_are_matched_to_model_names(words, want):
    assert mc.match(words, MODELS) == want


def test_one_fit_becomes_the_default_and_the_file_is_made_private(home):
    chosen, fits = mc.choose("use muse glimmer", home)
    assert chosen == "Muse-Glimmer-30B" and fits == [chosen]
    f = mc.config_path(home)
    data = json.loads(f.read_text())
    assert data["model"] == "lab/Muse-Glimmer-30B"
    assert data["providers"]["lab"]["settings"]["apiKey"] == "a-pass" and "mcp" in data   # the rest is kept
    assert stat.S_IMODE(f.stat().st_mode) == 0o600
    assert mc.installed(home) == ("Muse-Glimmer-30B", MODELS)


@pytest.mark.parametrize("words", ["qwen", "claude", ""])
def test_no_single_fit_changes_nothing(home, words):
    before = mc.config_path(home).read_text()
    chosen, _ = mc.choose(words, home)
    assert chosen == "" and mc.config_path(home).read_text() == before


def test_a_settings_file_that_is_a_link_is_not_written_through(home, tmp_path):
    f = mc.config_path(home)
    real = tmp_path / "elsewhere.json"
    real.write_text(f.read_text())
    f.unlink()
    f.symlink_to(real)
    before = real.read_text()
    with pytest.raises(mc.ChoiceError, match="cannot be written"):
        mc.choose("devstral", home)
    assert real.read_text() == before


def test_no_lab_model_is_said_plainly(tmp_path):
    with pytest.raises(mc.ChoiceError, match="no lab model"):
        mc.installed(tmp_path / "nobody")


def test_the_command_lists_chooses_and_refuses(home):
    from murmurent.cli import cli

    run = CliRunner()
    listed = run.invoke(cli, ["harness", "model"])
    assert listed.exit_code == 0 and "* qwen3.8-27b-fp8" in listed.output and "Muse-Glimmer-30B" in listed.output
    done = run.invoke(cli, ["harness", "model", "use", "muse", "glimmer"])
    assert done.exit_code == 0 and "now opens with Muse-Glimmer-30B" in done.output
    many = run.invoke(cli, ["harness", "model", "qwen"])
    assert many.exit_code == 1 and "more than one" in many.output
    none = run.invoke(cli, ["harness", "model", "claude"])
    assert none.exit_code == 1 and "fits none" in none.output
    assert json.loads(mc.config_path(home).read_text())["model"] == "lab/Muse-Glimmer-30B"


def test_a_filler_word_that_is_part_of_a_name_still_counts():
    assert mc.match("org model 9", ["org/model-7b", "org/model-9b"]) == ["org/model-9b"]


@pytest.mark.parametrize("body", ['{"providers": ["lab"]}', '{"providers": {"lab": "x"}}',
                                  '{"providers": {"lab": {"models": 5}}}',
                                  '{"providers": {"lab": {"models": "abc"}}}'])
def test_a_settings_file_of_the_wrong_shape_is_refused_and_left_alone(home, body):
    f = mc.config_path(home)
    f.write_text(body)
    with pytest.raises(mc.ChoiceError, match="no lab model"):
        mc.choose("a", home)
    assert f.read_text() == body


def test_a_read_only_settings_file_is_a_reason(home):
    from murmurent.cli import cli

    f = mc.config_path(home)
    f.chmod(0o400)
    before = f.read_text()
    res = CliRunner().invoke(cli, ["harness", "model", "devstral"])
    assert res.exit_code == 1 and "cannot be written" in res.output and f.read_text() == before
