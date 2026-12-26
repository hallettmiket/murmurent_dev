"""Tests for :mod:`murmurent.hooks.phi_check`."""

from __future__ import annotations

import io
import json

import pytest

from murmurent.commands import project_cmd
from murmurent.core.projects import find_project
from murmurent.hooks import phi_check


def _run(payload, *, mode="pre"):
    """Normalise CC-modern hook output back to the legacy decision
    shape tests assert on (see test_raw_guard._run for rationale)."""
    stdin = io.StringIO(json.dumps(payload))
    stdout = io.StringIO()
    code = phi_check.main(stdin=stdin, stdout=stdout, mode=mode)
    assert code == 0
    raw = stdout.getvalue().strip()
    if not raw:
        return {"decision": "allow"}
    data = json.loads(raw)
    hso = data.get("hookSpecificOutput") or {}
    pd = hso.get("permissionDecision")
    if pd == "deny":
        return {"decision": "deny",
                "reason": hso.get("permissionDecisionReason", "")}
    if hso.get("additionalContext"):
        return {"decision": "modify",
                "reason": hso.get("additionalContext", "")}
    return data


@pytest.fixture
def clinical_project(monkeypatch, tmp_path):
    monkeypatch.setenv("MURMURENT_PROJECTS_ROOT", str(tmp_path / "repos"))
    monkeypatch.setenv("MURMURENT_LAB_MGMT_REPO", str(tmp_path / "lab-mgmt"))
    monkeypatch.setenv("MURMURENT_LAB_VM_ROOT", str(tmp_path / "lab_vm"))
    (tmp_path / "lab-mgmt" / "projects").mkdir(parents=True)
    project_cmd.cmd_new(
        "dcis_test",
        charter_path=None,
        members_csv="@allie",
        description="x",
        sensitivity="clinical",
        reb_number="WREM-1",
        reb_expires="2027-01-01",
        data_residency="ca",
        skip_github=True,
    )
    repo = find_project("dcis_test")
    monkeypatch.chdir(repo.path)
    return repo


@pytest.fixture
def standard_project(monkeypatch, tmp_path):
    monkeypatch.setenv("MURMURENT_PROJECTS_ROOT", str(tmp_path / "repos"))
    monkeypatch.setenv("MURMURENT_LAB_MGMT_REPO", str(tmp_path / "lab-mgmt"))
    monkeypatch.setenv("MURMURENT_LAB_VM_ROOT", str(tmp_path / "lab_vm"))
    (tmp_path / "lab-mgmt" / "projects").mkdir(parents=True)
    project_cmd.cmd_new(
        "std_test",
        charter_path=None,
        members_csv="@allie",
        description="x",
        sensitivity="standard",
        skip_github=True,
    )
    repo = find_project("std_test")
    monkeypatch.chdir(repo.path)
    return repo


def test_clinical_detected_via_cert_projects(clinical_project, monkeypatch):
    """Sensitivity comes from the cert-project registry, not a CHARTER: after
    migrate-charters removes the CHARTER (and stamps the marker), a clinical
    project is still detected + blocks PHI via its cert record."""
    from murmurent.core import cert_projects as CP
    out = CP.migrate_charters()
    assert "dcis_test" in out["deleted"]
    assert not (clinical_project.path / "CHARTER.md").exists()
    assert (clinical_project.path / ".murmurent.yaml").is_file()
    decision = _run({
        "tool_name": "Bash",
        "tool_input": {"command": "curl https://x -d 'p=1234-567-890-AB'"},  # pragma: allowlist secret
    })
    assert decision["decision"] == "deny" and "OHIP" in decision["reason"]


def test_unreadable_records_fail_closed(monkeypatch, tmp_path):
    """When the lab-mgmt records can't be read (dangling root) and there is no
    CHARTER to fall back on, the project is treated as clinical (fail closed)."""
    monkeypatch.setenv("MURMURENT_PROJECTS_ROOT", str(tmp_path / "repos"))
    # Point lab-mgmt at a dangling symlink → registry unreadable.
    link = tmp_path / "lm_link"
    link.symlink_to(tmp_path / "does_not_exist")
    monkeypatch.setenv("MURMURENT_LAB_MGMT_REPO", str(link))
    repo = tmp_path / "repos" / "mystery"
    repo.mkdir(parents=True)
    (repo / ".murmurent.yaml").write_text("murmurent: 1\nlab: mh\n", encoding="utf-8")
    monkeypatch.chdir(repo)
    assert phi_check._is_clinical_project() is True          # fail closed


def test_pre_blocks_ohip_in_curl(clinical_project):
    decision = _run(
        {
            "tool_name": "Bash",
            "tool_input": {"command": "curl https://example.com -d 'patient=1234-567-890-AB'"},  # pragma: allowlist secret
        }
    )
    assert decision["decision"] == "deny"
    assert "OHIP" in decision["reason"]


def test_pre_allows_ohip_outside_clinical(standard_project):
    decision = _run(
        {
            "tool_name": "Bash",
            "tool_input": {"command": "curl https://example.com -d 'patient=1234-567-890-AB'"},  # pragma: allowlist secret
        }
    )
    assert decision["decision"] == "allow"


def test_pre_allows_local_bash(clinical_project):
    """A `cat` of a local file isn't outbound, so PHI in args should NOT block."""
    decision = _run(
        {
            "tool_name": "Bash",
            "tool_input": {"command": "echo 1234-567-890-AB"},  # not curl/ssh  # pragma: allowlist secret
        }
    )
    assert decision["decision"] == "allow"


def test_pre_blocks_webfetch_with_sin(clinical_project):
    decision = _run(
        {
            "tool_name": "WebFetch",
            "tool_input": {"url": "https://x.example/", "prompt": "look up 123 456 789"},
        }
    )
    assert decision["decision"] == "deny"
    assert "SIN" in decision["reason"]


def test_pre_blocks_dob_near_name(clinical_project):
    decision = _run(
        {
            "tool_name": "Bash",
            "tool_input": {"command": "curl https://x.example -d 'Smith born 1972-03-15'"},
        }
    )
    assert decision["decision"] == "deny"
    assert "DOB-near-name" in decision["reason"]


def test_post_warns_on_phi(clinical_project):
    """Modern CC hook protocol no longer supports tool_response
    replacement from a hook — only additionalContext. So the PHI
    detector now emits a warning to the model rather than redacting
    the response in-place. The user still sees the raw output in
    their terminal; the model gets a flag that PHI was present.

    Tracked as a known regression vs. the legacy hook contract; the
    proper fix requires either a CC protocol extension or moving
    redaction into the tool wrapper itself.
    """
    decision = _run(
        {
            "tool_name": "Bash",
            "tool_input": {"command": "echo something"},
            "tool_response": "Patient 1234-567-890-AB has MRN-12345.",  # pragma: allowlist secret
        },
        mode="post",
    )
    assert decision["decision"] == "modify"
    assert "REDACTED-PHI" in decision["reason"] or "PHI" in decision["reason"]


# ---------------------------------------------------------------------------
# Prompt attachments (UserPromptSubmit; lookout discussion #426, item 9)
# ---------------------------------------------------------------------------

DOCUMENT = {"type": "document", "media_type": "application/pdf"}
FAKE_CARD = "1234-567-890-AB"  # invented; the shape of a health-card number  # pragma: allowlist secret


def _prompt(attachments=None, *, cwd=None, mode="prompt"):
    """Send a prompt through the hook; returns what it printed, parsed, or
    ``None`` when it printed nothing (the prompt goes ahead)."""
    payload = {"hook_event_name": "UserPromptSubmit", "prompt": "summarise this"}
    if attachments is not None:
        payload["attachments"] = attachments
    if cwd is not None:
        payload["cwd"] = str(cwd)
    stdout = io.StringIO()
    assert phi_check.main(stdin=io.StringIO(json.dumps(payload)), stdout=stdout, mode=mode) == 0
    raw = stdout.getvalue().strip()
    return json.loads(raw) if raw else None


def _image(tmp_path, name="shot.png"):
    path = tmp_path / name
    path.write_bytes(b"not a real picture")
    return {"type": "image", "media_type": "image/png", "file_path": str(path)}


@pytest.fixture
def reader(monkeypatch):
    """A stand-in text reader: says it is installed and 'reads' whatever text
    the test puts in ``reader.text`` (``None`` means it failed)."""
    class Reader:
        text: str | None = ""
        calls: list = []

    Reader.calls = []
    monkeypatch.setattr(phi_check, "_text_reader", lambda: "/fake/bin/tesseract")

    def read(path, exe, timeout):
        Reader.calls.append(path)
        return Reader.text

    monkeypatch.setattr(phi_check, "_read_image_text", read)
    return Reader


def test_prompt_with_document_refused_in_protected_project(clinical_project):
    out = _prompt([DOCUMENT])
    assert out["decision"] == "block"
    assert "attached document" in out["reason"]
    assert "protected" in out["reason"]
    assert "\u2014" not in out["reason"]  # no em dash in a message a member reads
    # The message must not send the member round the check (a file named by
    # its path is never seen by it).
    assert "path" not in out["reason"]


def test_prompt_is_recognised_by_its_event_name_when_the_mode_is_missing(clinical_project):
    assert _prompt([DOCUMENT], mode="pre")["decision"] == "block"


def test_prompt_project_is_found_from_the_cwd_in_the_input(clinical_project, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    assert _prompt([DOCUMENT]) is None  # tmp_path is not a project
    assert _prompt([DOCUMENT], cwd=clinical_project.path)["decision"] == "block"


def test_prompt_without_attachments_key_is_untouched(clinical_project, monkeypatch):
    """Claude Code before 2.1.348: no key, no project lookup, nothing printed."""
    def boom(*a, **k):
        raise AssertionError("the project must not be looked up")

    monkeypatch.setattr(phi_check, "_is_protected_project", boom)
    assert _prompt() is None
    assert _prompt([]) is None


def test_prompt_with_document_allowed_outside_protected(standard_project):
    assert _prompt([DOCUMENT]) is None
    assert _prompt([{"type": "image", "media_type": "image/png"}]) is None


def test_prompt_unknown_attachment_kind_refused_in_protected(clinical_project):
    assert _prompt([{"type": "audio"}])["decision"] == "block"
    assert _prompt(["not an entry"])["decision"] == "block"
    assert _prompt({"type": "document"})["decision"] == "block"


def test_prompt_image_with_identifier_refused(clinical_project, tmp_path, reader):
    reader.text = f"Patient card {FAKE_CARD}"
    out = _prompt([_image(tmp_path)])
    assert out["decision"] == "block"
    assert "OHIP" in out["reason"]
    assert FAKE_CARD not in out["reason"]  # the match itself is never repeated


def test_prompt_clean_image_allowed(clinical_project, tmp_path, reader):
    reader.text = "Figure 2. Cells per sample."
    assert _prompt([_image(tmp_path)]) is None
    assert len(reader.calls) == 1


def test_prompt_image_refused_without_text_reader(clinical_project, tmp_path, monkeypatch):
    monkeypatch.setattr(phi_check, "_text_reader", lambda: None)
    out = _prompt([_image(tmp_path)])
    assert out["decision"] == "block"
    assert "tesseract" in out["reason"]


def test_prompt_image_refused_when_it_cannot_be_read(clinical_project, tmp_path, reader):
    # no saved file
    assert "did not save" in _prompt([{"type": "image", "media_type": "image/png"}])["reason"]
    # the file is gone
    gone = {"type": "image", "file_path": str(tmp_path / "gone.png")}
    assert "could not be found" in _prompt([gone])["reason"]
    # the reader failed or ran out of time
    reader.text = None
    assert "could not read it" in _prompt([_image(tmp_path)])["reason"]


def test_prompt_document_beside_clean_image_still_refused(clinical_project, tmp_path, reader):
    out = _prompt([_image(tmp_path), DOCUMENT])
    assert out["decision"] == "block" and "attached document" in out["reason"]


def test_prompt_refused_when_the_check_itself_fails(monkeypatch):
    """Something is attached and the check breaks: refuse, do not let it by."""
    def boom(*a, **k):
        raise RuntimeError("records unreadable")

    monkeypatch.setattr(phi_check, "_is_protected_project", boom)
    assert _prompt([DOCUMENT])["decision"] == "block"


def test_prompt_clock_starts_before_the_project_is_looked_up(clinical_project, tmp_path, reader, monkeypatch):
    """A slow project lookup uses up the time: the image is refused, not read."""
    real = phi_check._is_protected_project
    clock = {"now": 1000.0}
    monkeypatch.setattr(phi_check.time, "monotonic", lambda: clock["now"])

    def slow(start=None):
        clock["now"] += phi_check.IMAGE_READ_BUDGET_SECONDS + 1
        return real(start)

    monkeypatch.setattr(phi_check, "_is_protected_project", slow)
    out = _prompt([_image(tmp_path)])
    assert out["decision"] == "block" and "no time left" in out["reason"]
    assert reader.calls == []


def test_read_image_text_runs_the_reader_without_a_shell(tmp_path):
    """The real call: the path goes to the program as one argument."""
    fake = tmp_path / "reader.sh"
    fake.write_text('#!/bin/sh\necho "read: $1 $2"\n')
    fake.chmod(0o755)
    odd = tmp_path / "a b; echo no.png"
    odd.write_bytes(b"x")
    assert phi_check._read_image_text(odd, str(fake), 5).strip() == f"read: {odd} stdout"
    failing = tmp_path / "fail.sh"
    failing.write_text("#!/bin/sh\nexit 3\n")
    failing.chmod(0o755)
    assert phi_check._read_image_text(odd, str(failing), 5) is None


def test_install_registers_the_prompt_check():
    from murmurent.core import harness_claude_code as cc

    regs = [r for r in cc.HOOK_REGISTRATIONS if r["label"] == "murmurent-phi-prompt"]
    assert len(regs) == 1
    assert regs[0]["event"] == "UserPromptSubmit"
    assert regs[0]["module"] == "murmurent.hooks.phi_check"
    assert regs[0]["env"] == {"MURMURENT_PHI_HOOK_MODE": "prompt"}
