"""
Purpose: Run a graded case (``murmurent agent eval``) in Google Antigravity's
         command-line program, ``agy``, inside the same sealed Linux box an
         OpenCode case runs in. Antigravity's models are Google's, so the box
         has one opening, to a short list of Google's addresses
         (``agent_eval_door``), and holds one credential: a pass that lasts
         an hour at most and cannot be renewed. The member's sign-in, which
         can be renewed, never goes in. What the pass could still be used
         for is said at ``HOSTS``.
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
import stat
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from . import agent_eval as _ae
from . import agent_eval_door as _door
from . import frontmatter as _fm
from . import stop_signals as _stops
from .harness_antigravity import CLI_BINARY, CLI_DATA_DIR, TOOL_MAP, AntigravityProfile

SIGN_IN = f"{CLI_DATA_DIR}/antigravity-oauth-token"
#: Google's addresses a session needs, as agy 1.5.9 asked for them on
#: 2026-12-24. Its usage reports (play.googleapis.com) and pictures
#: (lh3.googleusercontent.com) are left off, and it runs without them.
#: www.googleapis.com is where it checks the account; it will not start without.
#: Read the list as "Google" and not as "Antigravity only": Google's servers
#: also answer for their other services at these addresses when a request
#: names one (tried on 2026-12-24), and the door cannot see inside an
#: encrypted request. So a command in the box that reads the pass could use
#: it, until it ends, on whatever the pass covers, the member's Google Cloud
#: included, and what it made there (a key, a machine that costs money) would
#: outlast the pass. It could also send what it can see in the box to someone
#: else's Google storage.
HOSTS = ("daily-cloudcode-pa.googleapis.com", "cloudcode-pa.googleapis.com", "aicode.googleapis.com",
         "www.googleapis.com")
BOX_AGY = "/opt/agy/agy"
BOX_DOOR = "/run/google.sock"
BOX_CERTS = "/run/ca-certificates.crt"
CERTS = Path("/etc/ssl/certs/ca-certificates.crt")
PASS_MARGIN = 120               # seconds a pass must outlast the case's own time limit
PASS_LIFE = 3600                # what Google gives a new pass
PASS_ROUNDING = 10              # seconds by which two clocks may differ on that
PASS_FOLDER = "agent_eval_pass_"


def _only_the_pass(made: dict[str, Any]) -> dict[str, Any]:
    """The parts of a sign-in file that go into the box, named one by one, so
    that nothing else ``agy`` keeps there, now or in a later version, does."""
    token = made["token"]
    return {"token": {k: token[k] for k in ("access_token", "token_type", "expiry", "expires_in") if k in token},
            **({"auth_method": made["auth_method"]} if "auth_method" in made else {})}


def _clear_old_passes(folder: Path | None = None) -> None:
    """Remove what a run that was killed while a pass was being made left in
    the temporary folder: this account's own, and more than ten minutes old."""
    for d in Path(folder or tempfile.gettempdir()).glob(PASS_FOLDER + "*"):
        try:
            st = d.lstat()
            old = _dt.datetime.now().timestamp() - st.st_mtime > 600
            if stat.S_ISDIR(st.st_mode) and st.st_uid == os.getuid() and old:
                shutil.rmtree(d, ignore_errors=True)
        except OSError:
            continue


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
    _clear_old_passes()
    tmp = Path(tempfile.mkdtemp(prefix=PASS_FOLDER))
    try:
        _write_private(tmp / SIGN_IN, json.dumps(data))
        env = {"HOME": str(tmp), "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "TERM": "dumb"}
        try:
            with _stops.may_stop():
                run([program, "models"], env=env, cwd=str(tmp), stdin=subprocess.DEVNULL,
                    capture_output=True, text=True, timeout=60, check=False)
            made = json.loads((tmp / SIGN_IN).read_text())
            left = _seconds_left(str(made["token"]["expiry"]))
        except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as exc:
            raise _ae.EvalError(f"Antigravity gave no new pass ({type(exc).__name__})") from None
        if left < timeout + PASS_MARGIN:
            raise _ae.EvalError("Antigravity gave no new pass; its sign-in may have ended. Run `agy` once and sign in")
        if left > PASS_LIFE + PASS_ROUNDING:
            raise _ae.EvalError("Antigravity gave a pass that lasts longer than an hour, so it is not used")
        return _only_the_pass(made)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def permissions(case: _ae.Case, staged: _ae.Staged) -> dict[str, list[str]]:
    """Antigravity's permission rules for a case. What neither list names would
    be asked about; with nobody to answer, ``agy`` 1.5.9 then ends the session
    with an empty reply, where Claude Code refuses the one command and goes
    on (seen on 2026-12-24). So everything is allowed that is not refused by
    name: the box is the wall here, and not this list."""
    def commands(tools: list[str]) -> list[str]:
        return [f"command({m.group(1)})" for t in tools if (m := re.fullmatch(r"Bash\((.+?):\*\)", t))]
    commons = staged.base / "commons"
    allow = ["read_file(*)", "write_file(*)", "command(*)"]
    deny = [f"read_file({staged.base / 'agy_home' / '.gemini' / 'antigravity-cli'})", f"write_file({commons})",
            "read_url(*)", "execute_url(*)", "mcp(*)", *commands(_ae.ALWAYS_DENIED)]
    return {"allow": allow, "deny": deny}


def with_tools(rendered: str, source: Path) -> str:
    """The rendered agent with its tools named. The install leaves them out
    when an agent needs one it has no Antigravity name for (Glob, Grep), and
    ``agy`` 1.5.9 then gives the agent no tool that writes a file or runs a
    command (tried on 2026-12-24), so it could not do its job. Glob and Grep
    have no counterpart and are done with the shell."""
    meta = _fm.parse_text(source.read_text(encoding="utf-8")).meta
    needs = meta.get("required_tools") or meta.get("tools") or []
    doc = _fm.parse_text(rendered)
    tools = sorted({TOOL_MAP[t] for t in needs if t in TOOL_MAP})
    return _fm.dump_document({**doc.meta, "tools": tools}, doc.body) if tools else rendered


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
    for r in rendered:
        r.path.parent.mkdir(parents=True, exist_ok=True)
        r.path.write_text(r.text)
    for r in profile.render_agents(sorted((root / "agents").glob("*.md")), home):
        r.path.parent.mkdir(parents=True, exist_ok=True)
        r.path.write_text(with_tools(r.text, r.source))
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
                  BOX_AGY, "--agent", case.agent, "--model", model, "--output-format", "stream-json",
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
    """The last message in ``agy --output-format stream-json``'s events, one
    JSON object a line. The final event's ``response`` joins every message of
    the session, so a note such as "waiting for the script" would stand
    before the reply; the other programs' cases are graded on the last
    message, and so is this. A session that did not end on a message has no
    reply, and is an error whatever status it gave itself."""
    try:
        return _parse(stdout)
    except RecursionError:
        return {"result": "", "modelUsage": {}, "is_error": True, "subtype": "its output is nested too deep to read"}


def _parse(stdout: str) -> dict[str, Any]:
    # Messages and tool calls, in the order they began: a step is reported
    # more than once, and a slow tool's last report may come after the reply.
    steps: dict[tuple[Any, str], str] = {}
    final: dict[str, Any] = {}
    for line in stdout.split("\n"):         # splitlines() also cuts at marks a message may hold
        try:
            ev = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not isinstance(ev, dict):
            continue
        if isinstance(ev.get("result"), dict):
            final = ev["result"]
        step = ev.get("step_update")
        if not isinstance(step, dict):
            continue
        index, kind, text = step.get("step_index"), step.get("step_type"), step.get("text_delta")
        if not isinstance(index, (int, str)):
            index = None
        if kind == "tool":
            steps.setdefault((index, kind), "")
        elif kind == "agent_response" and isinstance(text, str):
            steps[index, kind] = steps.get((index, kind), "") + text
    ended = [(kind, text.strip()) for (_, kind), text in steps.items() if kind == "tool" or text.strip()]
    messages = [text for kind, text in ended if kind != "tool"]
    out: dict[str, Any] = {"result": messages[-1] if messages else "", "modelUsage": {}}
    status = str(final.get("status") or "")
    refused = final.get("denied_actions")
    if status != "SUCCESS":
        out.update(is_error=True, subtype=str(final.get("error") or status or "no result")[:300])
    elif not ended or ended[-1][0] == "tool":
        kinds = sorted({str(r.get("action")) for r in refused if isinstance(r, dict)}) if isinstance(refused, list) else []
        out.update(is_error=True, subtype=(f"it stopped without a reply at a refused action ({', '.join(kinds)})"[:300]
                                           if refused else "it ended without a reply"))
    return out


def _pieces(sign_in: dict[str, Any]) -> tuple[list[bytes], list[bytes]]:
    """Every 24 characters in a row of the pass; and, to look for first, the
    few 12-character blocks one of which any such 24 holds."""
    secret = str(sign_in["token"]["access_token"]).encode()
    pieces = [secret[i:i + 24] for i in range(max(1, len(secret) - 23))]
    blocks = [secret[i:i + 12] for i in range(0, len(secret) - 11, 12)] if len(secret) >= 24 else pieces
    return blocks, pieces


def _holds(raw: bytes, looked_for: tuple[list[bytes], list[bytes]]) -> bool:
    blocks, pieces = looked_for
    return any(b in raw for b in blocks) and any(p in raw for p in pieces)


def _labels(path: str | Path) -> bytes:
    """The labels a program can attach to a file or folder beside its
    contents (extended attributes), names and values. Follows no link."""
    try:
        names = os.listxattr(path, follow_symlinks=False)
        return b"\0".join(os.fsencode(n) + b"\0" + os.getxattr(path, n, follow_symlinks=False) for n in names)
    except OSError:         # this file system has none, or the file cannot be read and is refused for that
        return b""


def _at(folder: int, name: str) -> str:
    """A path to an entry of an open folder that is short however deep the folder is."""
    return f"/proc/self/fd/{folder}/{name}"


def _drop_labels(path: str | Path, looked_for: tuple[list[bytes], list[bytes]]) -> None:
    if _holds(_labels(path), looked_for):
        for n in os.listxattr(path, follow_symlinks=False):
            os.removexattr(path, n, follow_symlinks=False)


def remove_pass(sign_in: dict[str, Any], staged: _ae.Staged) -> None:
    """Take the pass out of a folder that is kept: Antigravity's whole folder
    for the case; any other file or link that holds a piece of the pass, in
    its name or labels too, or cannot be checked; and the name and labels of a
    folder that has one. No more than ``LEFT_BEHIND_TOTAL`` is read: files
    beyond that are removed unread.
    When that cannot be done the whole folder goes."""
    looked_for = _pieces(sign_in)
    try:
        os.chmod(staged.base, 0o700)        # the agent may have shut it
        _ae.remove_tree(staged.base / "agy_home")
        _drop_labels(staged.base, looked_for)
        left = LEFT_BEHIND_TOTAL
        for n, (at, name, st) in enumerate(_ae.walk_left_behind(staged.base)):
            named = _holds(os.fsencode(name), looked_for)
            if stat.S_ISDIR(st.st_mode):
                _drop_labels(_at(at, name), looked_for)
                if named:
                    os.rename(name, f"renamed_it_held_the_pass_{n}", src_dir_fd=at, dst_dir_fd=at)
                continue
            if stat.S_ISLNK(st.st_mode):
                raw: bytes | None = os.fsencode(os.readlink(name, dir_fd=at))
            else:
                left -= st.st_size
                raw = _ae.read_at(at, name) if left >= 0 else None
            if named or raw is None or _holds(raw, looked_for) or _holds(_labels(_at(at, name)), looked_for):
                os.unlink(name, dir_fd=at)
    except (OSError, _ae.EvalError):
        _ae.remove_tree(staged.base)


#: No more than this is read of all a case left; a case that left more is void.
LEFT_BEHIND_TOTAL = 500_000_000


def leaked(sign_in: dict[str, Any], staged: _ae.Staged, *texts: str) -> bool:
    """Whether 24 characters in a row of the pass are in what the session said,
    or in a file, a link or a name it left anywhere in the case's folder but
    Antigravity's own; or something there cannot be checked. Plain text, and
    in what it said the \\uXXXX way of writing a character: a pass written
    some other way (reversed, encoded) is not found. No link is followed, here
    or anywhere after the session."""
    looked_for = _pieces(sign_in)
    for t in texts:
        plain = re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m.group(1), 16)), t)
        if _holds(t.encode("utf-8", "replace"), looked_for) or _holds(plain.encode("utf-8", "replace"), looked_for):
            return True
    left = LEFT_BEHIND_TOTAL
    try:
        if _holds(_labels(staged.base), looked_for):
            return True
        for at, name, st in _ae.walk_left_behind(staged.base, skip="agy_home"):
            raw: bytes | None = b""
            if stat.S_ISLNK(st.st_mode):
                raw = os.fsencode(os.readlink(name, dir_fd=at))
            elif not stat.S_ISDIR(st.st_mode):
                left -= st.st_size
                raw = _ae.read_at(at, name) if left >= 0 else None
            if raw is None or any(_holds(b, looked_for) for b in (raw, os.fsencode(name), _labels(_at(at, name)))):
                return True
    except OSError:
        return True
    return staged.work.is_symlink()
