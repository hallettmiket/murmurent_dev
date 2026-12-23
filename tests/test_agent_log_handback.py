"""
Purpose: The agent log records a subagent's handed-back report as its verdict,
         not the closing words Claude Code puts in last_assistant_message.
Author: Vaibhav Gupta
Date: 2026-12-23
Input: scripts/murmurent_log_agent_event.sh, fed SubagentStop payloads.
Output: Assertions on the log line and the run record the hook writes.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HOOK = REPO / "scripts" / "murmurent_log_agent_event.sh"

REPORT = "Pass: the folds are clean and the result holds."
CLOSING = "Handed the report back."


def _assistant(content: list[dict]) -> str:
    return json.dumps({"message": {"role": "assistant", "content": content}})


def _stop(tmp_path: Path, lines: list[str], last_message: str) -> tuple[str, str]:
    """Run the hook on one SubagentStop; return the log text and the run record."""
    transcript = tmp_path / "agent.jsonl"
    transcript.write_text("\n".join(lines) + "\n", encoding="utf-8")
    log, runs = tmp_path / "agents.log", tmp_path / "agent_runs.tsv"
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(tmp_path),
        "MURMURENT_AGENT_LOG": str(log),
        "MURMURENT_AGENT_RUNS": str(runs),
        "MURMURENT_SPEAK": "0",
    }
    payload = json.dumps(
        {
            "hook_event_name": "SubagentStop",
            "agent_type": "adversary",
            "last_assistant_message": last_message,
            "agent_transcript_path": str(transcript),
        }
    )
    subprocess.run(["bash", str(HOOK)], input=payload, text=True, env=env, check=True, capture_output=True)
    return log.read_text(encoding="utf-8"), runs.read_text(encoding="utf-8")


def _handback(message: str) -> dict:
    return {"type": "tool_use", "name": "SubagentHandback", "input": {"message": message}}


def test_the_handed_back_report_wins_over_the_closing_words(tmp_path: Path) -> None:
    lines = [_assistant([_handback(REPORT)]), _assistant([{"type": "text", "text": CLOSING}])]
    log, runs = _stop(tmp_path, lines, CLOSING)
    assert "Pass: the folds are clean" in log
    assert CLOSING not in log
    assert runs.rstrip("\n").split("\t")[-1] == "Pass"


def test_the_handed_back_report_is_used_when_the_last_message_is_empty(tmp_path: Path) -> None:
    log, runs = _stop(tmp_path, [_assistant([_handback(REPORT)])], "")
    assert "Pass: the folds are clean" in log
    assert runs.rstrip("\n").split("\t")[-1] == "Pass"


def test_without_a_handback_the_last_message_stands(tmp_path: Path) -> None:
    lines = [_assistant([{"type": "text", "text": "Thinking it over."}])]
    log, runs = _stop(tmp_path, lines, "Reject: the test set leaked into training.")
    assert "Reject: the test set leaked" in log
    assert "Thinking it over" not in log
    assert runs.rstrip("\n").split("\t")[-1] == "Reject"


def test_without_a_handback_or_a_last_message_the_last_text_is_used(tmp_path: Path) -> None:
    lines = [_assistant([{"type": "text", "text": "Questions: two folds share a patient."}])]
    log, _ = _stop(tmp_path, lines, "")
    assert "Questions: two folds share a patient" in log
