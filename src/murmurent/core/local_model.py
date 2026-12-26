"""
Purpose: A model on this computer, started when it is needed and stopped when
         nobody uses it any more: the settings of one model file, the server
         (llama.cpp's ``llama-server``) that serves it, and an OpenCode
         session that talks to that model and to no other.
Author:  Mike Hallett (with Claude Code)
Date:    2026-12-26
Input:   ``local_model:`` in ``~/.murmurent/machine.yaml``.
Output:  A server on 127.0.0.1 while someone uses it; its log and state in
         ``~/.murmurent/local_model/``.

Several sessions may share the server. Each one is listed in ``state.json``
while it runs, and the last one to end stops the server, but only a server
murmurent started. One a person started by hand is used and left running.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import time
from collections.abc import Iterator
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import yaml

from . import model_bridge as _mb

MACHINE_KEY = "local_model"
PROGRAM = "llama-server"
DEFAULT_PORT = 8181
DEFAULT_CONTEXT = 49152
#: The name OpenCode sees for this model's server.
PROVIDER = "this_computer"
START_WAIT = 300.0        # seconds: a large model file is read from disk first
STOP_WAIT = 15.0
SCRATCH = "murmurent_scratch"


class LocalModelError(Exception):
    """Why the model on this computer cannot be used, in words for a person."""


@dataclass(frozen=True)
class LocalModel:
    file: str
    alias: str
    port: int = DEFAULT_PORT
    context: int = DEFAULT_CONTEXT
    program: str = PROGRAM
    args: list[str] = field(default_factory=list)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/v1"

    def command(self) -> list[str]:
        return [self.program, "-m", self.file, "--host", "127.0.0.1", "--port", str(self.port),
                "--alias", self.alias, "-c", str(self.context), "-ngl", "999", "--parallel", "1", *self.args]


def alias_for(file: str | Path) -> str:
    """A short name for a model file: ``Inkling-2-Mini-Q4_K_M.gguf`` is
    ``inkling-2-mini`` (the ending says only how it was compressed)."""
    stem = Path(file).name.removesuffix(".gguf")
    stem = re.sub(r"[-_.](?:UD-)?(?:I?Q\d\w*|F16|BF16|F32)$", "", stem, flags=re.IGNORECASE)
    return re.sub(r"[^a-z0-9.]+", "-", stem.lower()).strip("-")


# --- the settings -----------------------------------------------------------


def _machine_file() -> Path:
    from . import repo as _repo

    return _repo.MACHINE_SETTINGS_FILE


def load() -> LocalModel | None:
    """The model set up on this computer, or None."""
    try:
        data = yaml.safe_load(_machine_file().read_text(encoding="utf-8")) or {}
        raw = data.get(MACHINE_KEY)
        if not isinstance(raw, dict) or not raw.get("file") or not raw.get("alias"):
            return None
        args = raw.get("args")
        return LocalModel(file=str(raw["file"]), alias=str(raw["alias"]), port=int(raw.get("port") or DEFAULT_PORT),
                          context=int(raw.get("context") or DEFAULT_CONTEXT),
                          program=str(raw.get("program") or PROGRAM),
                          args=[str(a) for a in args] if isinstance(args, list) else [])
    except (OSError, ValueError, TypeError, AttributeError, yaml.YAMLError):
        return None


def save(model: LocalModel) -> None:
    """Write the settings to ``machine.yaml``; every other setting is kept."""
    path = _machine_file()
    data: Any = {}
    if path.is_file():
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError) as exc:
            raise LocalModelError(f"{path} could not be read ({exc.__class__.__name__}), so it was not changed") from exc
        if not isinstance(data, dict):
            raise LocalModelError(f"{path} is not a list of settings, so it was not changed")
    data[MACHINE_KEY] = asdict(model)
    path.parent.mkdir(parents=True, exist_ok=True)
    fresh = path.with_name(path.name + f".{os.getpid()}.new")
    fresh.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
    fresh.replace(path)


def set_up(file: str, *, alias: str = "", port: int = DEFAULT_PORT, context: int = DEFAULT_CONTEXT,
           program: str = "") -> LocalModel:
    """Check and save the settings for one model file."""
    path = Path(file).expanduser().resolve()
    if not path.is_file():
        raise LocalModelError(f"there is no file at {path}")
    if path.suffix != ".gguf":
        raise LocalModelError(f"{path.name} does not end in .gguf, the kind of model file {PROGRAM} reads")
    found = shutil.which(program or PROGRAM)
    if not found:
        raise LocalModelError(f"the program {program or PROGRAM} is not installed. On a Mac: brew install llama.cpp")
    name = alias or alias_for(path)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name):
        raise LocalModelError(f"{name!r} cannot be a model name: use letters, digits, dots and dashes")
    model = LocalModel(file=str(path), alias=name, port=port, context=context, program=os.path.abspath(found))
    save(model)
    return model


# --- the server -------------------------------------------------------------


def _folder() -> Path:
    d = Path.home() / ".murmurent" / "local_model"
    d.mkdir(parents=True, exist_ok=True)
    d.chmod(0o700)
    return d


def log_path() -> Path:
    return _folder() / "server.log"


def _born(pid: int) -> str:
    """When a process started, or "" when it is gone. A process number is used
    again after its process ends; with the start time it names one process."""
    try:
        r = subprocess.run(["ps", "-o", "stat=,lstart=", "-p", str(pid)], capture_output=True, text=True,
                           timeout=10, check=False, env={**os.environ, "LC_ALL": "C"})
    except (OSError, subprocess.SubprocessError):
        return ""
    stat, _, started = r.stdout.strip().partition(" ")
    return "" if r.returncode != 0 or stat.startswith("Z") else " ".join(started.split())


def _alive(who: Any) -> bool:
    return bool(isinstance(who, dict) and who.get("pid") and who.get("born") and _born(int(who["pid"])) == who["born"])


@contextlib.contextmanager
def _locked() -> Iterator[dict[str, Any]]:
    """The shared state, held by one process at a time and saved at the end."""
    try:
        import fcntl        # not on Windows, where the rest of murmurent must still load
    except ImportError as exc:
        raise LocalModelError("murmurent cannot run a model on Windows yet") from exc
    path = _folder() / "state.json"
    with open(_folder() / "lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            state = {}
        if not isinstance(state, dict):
            state = {}
        state["users"] = [u for u in state.get("users") or [] if _alive(u)]
        if not _alive(state.get("server")):
            state.pop("server", None)
        try:
            yield state
        finally:
            fresh = path.with_suffix(".new")
            fresh.touch(mode=0o600)
            fresh.write_text(json.dumps(state), encoding="utf-8")
            fresh.replace(path)


def serving(model: LocalModel) -> list[str] | None:
    """The names of the models the port serves, or None when it does not answer."""
    try:
        return [m["id"] for m in _mb.served_models(url=model.url, timeout=5.0)]
    except _mb.BridgeError:
        return None


def _tail(lines: int = 6) -> str:
    try:
        return "\n".join(log_path().read_text(encoding="utf-8", errors="replace").splitlines()[-lines:])
    except OSError:
        return ""


def _start(model: LocalModel) -> dict[str, Any]:
    if not Path(model.file).is_file():
        raise LocalModelError(f"the model file is not at {model.file} any more; run: murmurent local-model setup")
    if not shutil.which(model.program):
        raise LocalModelError(f"the program {model.program} is not there any more; run: murmurent local-model setup")
    # The key keeps other accounts on this computer from using the model.
    key = secrets.token_urlsafe(24)
    fd = os.open(log_path(), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        # Its own session: Ctrl+C in the window stops OpenCode, not the server.
        proc = subprocess.Popen(model.command(), stdin=subprocess.DEVNULL, stdout=fd, stderr=fd,
                                start_new_session=True, env={**os.environ, "LLAMA_API_KEY": key})
    except OSError as exc:
        raise LocalModelError(f"{model.program} could not be started ({exc})") from exc
    finally:
        os.close(fd)
    return {"pid": proc.pid, "born": _born(proc.pid), "key": key, "alias": model.alias, "port": model.port}


def _stop(server: dict[str, Any]) -> None:
    pid = int(server["pid"])
    for sig, wait in ((signal.SIGTERM, STOP_WAIT), (signal.SIGKILL, 5.0)):
        if not _alive(server):
            return
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.kill(pid, sig)
        end = time.monotonic() + wait
        while time.monotonic() < end:
            with contextlib.suppress(ChildProcessError, OSError):
                os.waitpid(pid, os.WNOHANG)      # ours to clear when we started it
            if not _alive(server):
                return
            time.sleep(0.1)


@contextlib.contextmanager
def in_use(model: LocalModel, *, say: Any = lambda _text: None, wait: float = START_WAIT) -> Iterator[str]:
    """The model server, running for as long as the ``with`` block lasts.
    Yields the key a request must carry. Starts the server when it is not
    running; stops it at the end when murmurent started it and no other
    session is using it."""
    me = {"pid": os.getpid(), "born": _born(os.getpid()), "n": secrets.token_hex(4)}
    with _locked() as state:
        server = state.get("server")
        if server and (server.get("alias"), server.get("port")) != (model.alias, model.port):
            if state["users"]:
                raise LocalModelError(f"another session is using the model {server.get('alias')}; close it first")
            _stop(server)
            state.pop("server")
            server = None
        if server is None:
            now = serving(model)
            if now is not None and model.alias not in now:
                raise LocalModelError(f"port {model.port} already serves another model ({', '.join(now) or 'unnamed'}). "
                                      "Stop that server, or choose another port with: murmurent local-model setup")
            if now is None:
                if _mb.port_open(model.port):
                    raise LocalModelError(f"another program is using port {model.port}. Stop it, or choose another "
                                          "port with: murmurent local-model setup")
                say(f"Starting the model {model.alias} on this computer. This can take a minute or two.")
                server = state["server"] = _start(model)
        state["users"].append(me)
    try:
        end = time.monotonic() + wait
        while model.alias not in (serving(model) or []):
            if server is not None and not _alive(server):
                raise LocalModelError(f"the model server stopped before it was ready. Its last lines:\n{_tail()}")
            if time.monotonic() > end:
                raise LocalModelError(f"the model server did not answer within {wait:.0f} seconds. "
                                      f"Its record is {log_path()}")
            time.sleep(0.5)
        yield str((server or {}).get("key") or "local")
    finally:
        with _locked() as state:
            state["users"] = [u for u in state["users"] if u.get("n") != me["n"]]
            left = state.get("server")
            if left and not state["users"]:
                say(f"Stopping the model {left.get('alias')}.")
                _stop(left)
                state.pop("server", None)


def stop() -> str:
    """Stop a server murmurent left running (after a crash, say). Returns what
    was done, in a sentence."""
    with _locked() as state:
        server = state.get("server")
        if not server:
            return "murmurent has no model server running on this computer."
        if state["users"]:
            raise LocalModelError(f"{len(state['users'])} session(s) are using the model; close them and it stops by itself")
        _stop(server)
        state.pop("server", None)
        return f"Stopped the model {server.get('alias')}."


# --- a session --------------------------------------------------------------


def opencode_settings(provider: str, *, base_url: str, key: str, model: str, context: int = 0,
                      where: str = "", read_only: bool = False) -> str:
    """Settings for one OpenCode session, given in its environment and never
    written to the member's own files: this model server, and no other."""
    from .harness_opencode import with_depth

    data: dict[str, Any] = {
        "share": "disabled",
        "model": f"{provider}/{model}",
        "providers": {provider: {
            "name": where or provider,
            "package": "@opencode/ai/providers/openai-compatible",
            "settings": {"baseURL": base_url, "apiKey": key, "headerTimeout": False},
            "models": {model: {"name": model, **({"limit": {"context": context}} if context else {})}},
        }},
        "policies": [{"action": "provider.use", "resource": "*", "effect": "deny"},
                     {"action": "provider.use", "resource": provider, "effect": "allow"}],
    }
    if read_only:
        data["permissions"] = [{"action": "*", "resource": "*", "effect": "deny"}] + [
            {"action": a, "resource": "*", "effect": "allow"} for a in ("read", "glob", "grep")] + [
            {"action": "external_directory", "resource": "*", "effect": "deny"}]
    else:
        with_depth(data)
    return json.dumps(data)


def scratch_folder() -> Path:
    d = Path.home() / SCRATCH
    d.mkdir(exist_ok=True)
    return d


def open_session(folder: Path | None = None, *, say: Any = print) -> int:
    """OpenCode in this terminal, with the model on this computer. Returns
    OpenCode's exit code; the model server is stopped on the way out."""
    from .harness_opencode import BINARY, OpenCodeProfile

    model = load()
    if model is None:
        raise LocalModelError("no model is set up on this computer; run: "
                              "murmurent local-model setup --file <the .gguf model file>")
    program = shutil.which(BINARY)
    if program is None:
        raise LocalModelError("OpenCode is not installed on this computer (https://opencode.ai)")
    ready = OpenCodeProfile().installed(Path.home())
    if not ready.yes:
        # Without the plugin nothing would guard the data folders.
        raise LocalModelError(f"murmurent is not set up in OpenCode: {ready.detail}")
    where = Path(folder).expanduser().resolve() if folder else scratch_folder()
    if not where.is_dir():
        raise LocalModelError(f"there is no folder at {where}")

    def leave(signum: int, _frame: Any) -> None:
        raise SystemExit(128 + signum)

    # Closing the window sends SIGHUP: stop the server then too.
    before = {s: signal.signal(s, leave) for s in (signal.SIGHUP, signal.SIGTERM)}
    try:
        with in_use(model, say=say) as key:
            env = {**os.environ, "OPENCODE_CONFIG_PROJECT_DISABLE": "1", "OPENCODE_CONFIG_CONTENT": opencode_settings(
                PROVIDER, base_url=model.url, key=key, model=model.alias, context=model.context,
                where="This computer")}
            say(f"Opening OpenCode in {where}, with {model.alias}. Nothing you type goes to another model.")
            proc = subprocess.Popen([program, "--standalone"], cwd=str(where), env=env)
            try:
                while True:
                    try:
                        return proc.wait()
                    except KeyboardInterrupt:     # Ctrl+C is OpenCode's to answer
                        continue
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    with contextlib.suppress(subprocess.TimeoutExpired):
                        proc.wait(10)
    finally:
        for s, h in before.items():
            signal.signal(s, h)
