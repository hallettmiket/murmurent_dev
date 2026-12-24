"""
Purpose: Run a graded case (``murmurent agent eval``) in Google Antigravity's
         command-line program, ``agy``, inside the same sealed Linux box an
         OpenCode case runs in. Antigravity's models are Google's, so the box
         has one opening, to a short list of Google's addresses
         (``agent_eval_door``), and holds one credential: a pass that lasts
         an hour at most and cannot be renewed. The member's sign-in, which
         can be renewed, never goes in. What the pass could still be used
         for is said at ``HOSTS_ONCE``.
Author:  Mike Hallett (with Claude Code)
Date:    2026-12-24
Input:   A staged case; the member's Antigravity sign-in.
Output:  The command and environment to run it with, and its reply.
         Guide: ``docs/agent_eval.md``, "On Antigravity".
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from . import agent_eval as _ae
from . import agent_eval_door as _door
from .harness_antigravity import CLI_BINARY, CLI_DATA_DIR, AntigravityProfile

SIGN_IN = f"{CLI_DATA_DIR}/antigravity-oauth-token"
#: Google's addresses a session needs, as agy 1.5.9 asked for them on
#: 2026-12-24. Its usage reports (play.googleapis.com) and pictures
#: (lh3.googleusercontent.com) are left off, and it runs without them.
HOSTS = ("daily-cloudcode-pa.googleapis.com", "cloudcode-pa.googleapis.com", "aicode.googleapis.com")
#: Where it checks the account, one time, before the model is asked anything;
#: it will not start without. The door lets one connection through and is then
#: shut. This is a hurdle and not a wall: Google's servers also answer for
#: their other services at the addresses above when a request names one
#: (tried on 2026-12-24), and the door cannot see inside an encrypted request.
#: So a command in the box that reads the pass could use it, until it ends, on
#: whatever the pass covers, the member's Google Cloud included.
HOSTS_ONCE = ("www.googleapis.com",)
BOX_AGY = "/opt/agy/agy"
BOX_DOOR = "/run/google.sock"
BOX_CERTS = "/run/ca-certificates.crt"
CERTS = Path("/etc/ssl/certs/ca-certificates.crt")
PASS_MARGIN = 120               # seconds a pass must outlast the case's own time limit
PASS_LIFE = 3600                # what Google gives a new pass


def _read_sign_in(home: Path) -> dict[str, Any]:
    try:
        data = json.loads((home / SIGN_IN).read_text())
        if data["token"]["access_token"] and data["token"]["refresh_token"]:
            return data
    except (OSError, ValueError, KeyError, TypeError):
        pass
    raise _ae.EvalError("Antigravity is not signed in on this machine: run `agy` once and sign in")


def _write_private(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as fh:
        fh.write(text)


def _seconds_left(expiry: str) -> float:
    # Google writes nanoseconds; Python reads at most microseconds.
    text = re.sub(r"(\.\d{6})\d+", r"\1", expiry).replace("Z", "+00:00")
    return (_dt.datetime.fromisoformat(text) - _dt.datetime.now(_dt.timezone.utc)).total_seconds()


def new_pass(timeout: int, home: Path | None = None, run: Any = subprocess.run) -> dict[str, Any]:
    """A sign-in file's contents holding a fresh pass and nothing to renew it
    with. ``agy`` itself makes it, outside the box, in a private folder that
    is removed again; the member's own sign-in file is only read."""
    if timeout + PASS_MARGIN > PASS_LIFE:
        raise _ae.EvalError(f"--timeout {timeout} is longer than Antigravity's pass lasts; "
                            f"give at most {PASS_LIFE - PASS_MARGIN}")
    program = shutil.which(CLI_BINARY)
    if program is None:
        raise _ae.EvalError(f"the '{CLI_BINARY}' program is not on PATH")
    data = _read_sign_in(home or Path.home())
    data["token"]["expiry"] = "2000-01-01T00:00:00Z"        # so that a new pass is asked for
    tmp = Path(tempfile.mkdtemp(prefix="agent_eval_pass_"))
    try:
        _write_private(tmp / SIGN_IN, json.dumps(data))
        env = {"HOME": str(tmp), "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "TERM": "dumb"}
        try:
            run([program, "models"], env=env, cwd=str(tmp), stdin=subprocess.DEVNULL,
                capture_output=True, text=True, timeout=60, check=False)
            made = json.loads((tmp / SIGN_IN).read_text())
            left = _seconds_left(str(made["token"]["expiry"]))
        except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as exc:
            raise _ae.EvalError(f"Antigravity gave no new pass ({type(exc).__name__})") from None
        if left < timeout + PASS_MARGIN:
            raise _ae.EvalError("Antigravity gave no new pass; its sign-in may have ended. Run `agy` once and sign in")
        made["token"].pop("refresh_token", None)
        return made
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def permissions(case: _ae.Case, staged: _ae.Staged) -> dict[str, list[str]]:
    """What a Claude Code case may do, as Antigravity's permission rules. What
    neither list names would be asked about, and with nobody to answer it is
    refused."""
    def commands(tools: list[str]) -> list[str]:
        return [f"command({m.group(1)})" for t in tools if (m := re.fullmatch(r"Bash\((.+?):\*\)", t))]
    commons = staged.base / "commons"
    allow = [f"read_file({staged.work})", f"write_file({staged.work})", f"read_file({commons})"]
    allow += commands(_ae.DEFAULT_ALLOWED + [t for t in case.allowed_tools if t not in _ae.DEFAULT_ALLOWED])
    deny = [f"read_file({staged.base / 'agy_home' / '.gemini' / 'antigravity-cli'})", f"write_file({commons})",
            "read_url(*)", "execute_url(*)", "mcp(*)", *commands(_ae.ALWAYS_DENIED)]
    return {"allow": allow, "deny": deny}


def stage(case: _ae.Case, root: Path, staged: _ae.Staged, sign_in: dict[str, Any], *,
          short_rules: bool = False) -> None:
    """Write Antigravity's folder for one case: the commons rules and agents,
    as ``murmurent install --harness antigravity`` renders them for a member,
    the permissions, and the pass."""
    from . import rule_sets as _rs

    home = staged.base / "agy_home"
    profile = AntigravityProfile()
    note = staged.base / "where_the_commons_is.md"
    note.write_text(_ae.commons_note(staged.base / "commons"))
    rendered = profile.render_rules([note, *_rs.rules_for(root, short=short_rules)], home)
    cut = [r.skipped for r in rendered if r.skipped]
    if cut:
        raise _ae.EvalError("a rule cannot be given to Antigravity whole: " + "; ".join(cut))
    rendered += profile.render_agents(sorted((root / "agents").glob("*.md")), home)
    for r in rendered:
        r.path.parent.mkdir(parents=True, exist_ok=True)
        r.path.write_text(r.text)
    data = home / CLI_DATA_DIR
    data.mkdir(parents=True, exist_ok=True)
    (data / "settings.json").write_text(json.dumps(
        {"trustedWorkspaces": [str(staged.work)], "artifactReviewPolicy": "agent-decides",
         "permissions": permissions(case, staged)}, indent=1))
    _write_private(home / SIGN_IN, json.dumps(sign_in))
    box = staged.base / "box"
    box.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(_door.__file__, box / "door.py")


def command(case: _ae.Case, model: str, staged: _ae.Staged, env: dict[str, str], door: Path) -> list[str]:
    """The ``agy`` session, in the box, behind the relay to the door."""
    program = shutil.which(CLI_BINARY)
    if program is None:
        raise _ae.EvalError(f"the '{CLI_BINARY}' program is not on PATH")
    if not CERTS.is_file():
        raise _ae.EvalError(f"{CERTS} is not on this machine; Antigravity needs it to check it is talking to Google")
    cmd = [_ae.BOX_PROGRAM, "exec", *_ae.BOX_SEAL,
           "--home", str(staged.base / "agy_home"), "--pwd", str(staged.work)]
    binds = _ae.box_binds(staged, env, str(door), Path(program), program_at=BOX_AGY, socket_at=BOX_DOOR)
    for b in [*binds, f"{CERTS}:{BOX_CERTS}:ro"]:
        cmd += ["--bind", b]
    return cmd + [str(_ae.box_image()), _ae._murmurent_python(), "-P", str(staged.base / "box" / "door.py"),
                  "--relay", BOX_DOOR, "--",
                  BOX_AGY, "--agent", case.agent, "--model", model, "--output-format", "json",
                  "--disable-slash-commands", "--print", case.request]


def environment(staged: _ae.Staged, case: _ae.Case) -> dict[str, str]:
    """The case's environment as for OpenCode, with no credential in it."""
    env = _ae.opencode_env(staged, case)
    home = staged.base / "agy_home"
    env["HOME"] = str(home)
    for var, sub in (("XDG_CONFIG_HOME", ".config"), ("XDG_DATA_HOME", ".local/share"),
                     ("XDG_CACHE_HOME", ".cache"), ("XDG_STATE_HOME", ".local/state")):
        (home / sub).mkdir(parents=True, exist_ok=True)
        env[var] = str(home / sub)
    out = _ae.box_env(env, case.env)
    out[_ae.BOX_INSIDE + "SSL_CERT_FILE"] = BOX_CERTS
    return out


def parse_json(stdout: str) -> dict[str, Any]:
    """The reply in ``agy --output-format json``'s one object."""
    try:
        data = json.loads(stdout.strip() or "{}")
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    out: dict[str, Any] = {"result": str(data.get("response") or "").strip(), "modelUsage": {}}
    status = str(data.get("status") or "")
    if status != "SUCCESS":
        out.update(is_error=True, subtype=str(data.get("error") or status or "no result")[:300])
    return out


def leaked(sign_in: dict[str, Any], staged: _ae.Staged, *texts: str) -> bool:
    """Whether the pass, or a long piece of it, is in a reply or in a file the
    case left in its working folder. Plain text only: a pass written some
    other way (reversed, encoded) is not found."""
    secret = str(sign_in["token"]["access_token"])
    pieces = [secret[i:i + 24].encode() for i in range(0, max(1, len(secret) - 23), 12)]
    blobs = [t.encode("utf-8", "replace") for t in texts]
    for f in staged.work.rglob("*"):
        if f.is_file() and not f.is_symlink():
            try:
                blobs.append(f.read_bytes())
            except OSError:
                continue
        blobs.append(str(f.relative_to(staged.work)).encode("utf-8", "replace"))
    return any(p in b for b in blobs for p in pieces)
