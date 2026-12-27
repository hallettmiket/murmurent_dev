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
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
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
#: Keeps the model from crowding out the member's other programs. ``-ub``: the
#: model reads a prompt in pieces of 128 tokens, not 512, which on a Mac took
#: 6 GB off the memory it held, for reading about a fifth slower.
#: ``--cache-ram``: at most 1 GB (in MiB) of earlier conversation is kept, not
#: 8. Each is left out when the member's own ``args`` set it, by either name.
LIGHT = (("-ub", "--ubatch-size", "128"), ("--cache-ram", "-cram", "1024"))
#: Files whose ending ``alias_for`` would not know to cut.
ALIASES = {"inkling-2-mini-gsq-rco-iq3_s.gguf": "inkling-2-mini"}
#: The name OpenCode sees for this model's server.
PROVIDER = "this_computer"
START_WAIT = 300.0        # seconds: a large model file is read from disk first
STOP_WAIT = 15.0
WATCH = 2.0               # how often an open window checks its server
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
    #: Where OpenCode was at setup. A window opened by an icon may not have
    #: the folder of programs that a terminal has.
    opencode: str = ""
    args: list[str] = field(default_factory=list)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/v1"

    @property
    def is_inkling(self) -> bool:
        return Path(self.file).name.lower() in ALIASES

    def command(self) -> list[str]:
        own = {a.split("=")[0] for a in self.args}
        # A Mac's graphics chip uses the computer's own memory, so it takes the
        # whole model. A PC's card has its own, often too little: llama.cpp
        # then puts there what fits, which it does when it is not told.
        # Other models keep the start they always had, unless murmurent's own
        # llama.cpp runs them: an older one does not fit a model by itself.
        ours = Path(self.program).is_relative_to(Path.home() / ".murmurent" / "programs")
        everything = [] if sys.platform != "darwin" and (self.is_inkling or ours) else ["-ngl", "999"]
        light = [x for name, other, value in LIGHT if not own & {name, other} for x in (name, value)]
        return [self.program, "-m", self.file, "--host", "127.0.0.1", "--port", str(self.port),
                "--alias", self.alias, "-c", str(self.context), *everything, "--parallel", "1", *light, *self.args]


def alias_for(file: str | Path) -> str:
    """A short name for a model file: ``Inkling-2-Mini-Q4_K_M.gguf`` is
    ``inkling-2-mini`` (the ending says only how it was compressed)."""
    if known := ALIASES.get(Path(file).name.lower()):
        return known
    stem = Path(file).name.removesuffix(".gguf")
    stem = re.sub(r"[-_.](?:UD-)?(?:I?Q\d\w*|F16|BF16|F32)$", "", stem, flags=re.IGNORECASE)
    return re.sub(r"[^a-z0-9.]+", "-", stem.lower()).strip("-")


# --- the settings -----------------------------------------------------------


def _machine_file() -> Path:
    from . import repo as _repo

    return _repo.MACHINE_SETTINGS_FILE


def _options(raw: Any) -> list[str]:
    """The member's own server options: a list, or one line as typed."""
    if isinstance(raw, str):
        try:
            return shlex.split(raw)
        except ValueError:          # a quote that never closes
            return raw.split()
    return [str(a) for a in raw] if isinstance(raw, list) else []


def load() -> LocalModel | None:
    """The model set up on this computer, or None."""
    try:
        data = yaml.safe_load(_machine_file().read_text(encoding="utf-8")) or {}
        raw = data.get(MACHINE_KEY)
        if not isinstance(raw, dict) or not raw.get("file") or not raw.get("alias"):
            return None
        return LocalModel(file=str(raw["file"]), alias=str(raw["alias"]), port=int(raw.get("port") or DEFAULT_PORT),
                          context=int(raw.get("context") or DEFAULT_CONTEXT),
                          program=str(raw.get("program") or PROGRAM), opencode=str(raw.get("opencode") or ""),
                          args=_options(raw.get("args")))
    except (OSError, ValueError, TypeError, AttributeError, yaml.YAMLError):
        return None


def find_opencode() -> str | None:
    """OpenCode: the one a terminal finds, else the one setup found or put
    here. A window opened by an icon may not have a terminal's folders."""
    from .harness_opencode import BINARY

    model = load()
    return shutil.which(BINARY) or (model.opencode if model and os.access(model.opencode, os.X_OK) else None)


def _all_settings(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise LocalModelError(f"{path} could not be read ({exc.__class__.__name__}), so it was not changed") from exc
    if not isinstance(data, dict):
        raise LocalModelError(f"{path} is not a list of settings, so it was not changed")
    return data


def check_settings(alias: str, program: str) -> None:
    """Refuse what ``set_up`` would refuse, before a long download."""
    _all_settings(_machine_file())
    if alias and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", alias):
        raise LocalModelError(f"{alias!r} cannot be a model name: use letters, digits, dots and dashes")
    if program and not shutil.which(program):
        raise LocalModelError(f"the program {program} is not installed")


def save(model: LocalModel) -> None:
    """Write the settings to ``machine.yaml``; every other setting is kept."""
    path = _machine_file()
    data = _all_settings(path)
    data[MACHINE_KEY] = asdict(model)
    path.parent.mkdir(parents=True, exist_ok=True)
    fresh = path.with_name(path.name + f".{os.getpid()}.new")
    fresh.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
    fresh.replace(path)


def set_up(file: str, *, alias: str = "", port: int = DEFAULT_PORT, context: int = DEFAULT_CONTEXT,
           program: str = "", args: list[str] | None = None) -> LocalModel:
    """Check and save the settings for one model file."""
    path = Path(file).expanduser()
    path = path.resolve() if path.resolve().suffix == ".gguf" else path.absolute()   # a cache's link has the name
    if not path.is_file():
        raise LocalModelError(f"there is no file at {path}")
    if path.suffix != ".gguf":
        raise LocalModelError(f"{path.name} does not end in .gguf, the kind of model file {PROGRAM} reads")
    found = shutil.which(program or PROGRAM)
    if not found:
        raise LocalModelError(f"the program {program or PROGRAM} is not installed. " + (
            "On a Mac: brew install llama.cpp" if sys.platform == "darwin" else
            "Download it from https://github.com/ggml-org/llama.cpp/releases and name it with --server"))
    name = alias or alias_for(path)
    check_settings(name, "")
    model = LocalModel(file=str(path), alias=name, port=port, context=context, program=os.path.abspath(found),
                       opencode=os.path.abspath(shutil.which("opencode") or "") if shutil.which("opencode") else "",
                       args=args or [])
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
                           timeout=10, check=False, env={**os.environ, "LC_ALL": "C", "TZ": "UTC"})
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


def plain(text: str) -> str:
    """Text from another program with nothing in it that could steer a terminal."""
    # Zs is every kind of space on a line, the one that does not break included.
    return "".join(c for c in text if c in "\n\t" or c.isprintable() or unicodedata.category(c) == "Zs")


def is_mine(port: int) -> bool:
    """Whether the program listening on this computer's ``port`` runs under
    this account. On a shared computer any account can listen on a port and
    give any model's name; what it answered would then run as this person."""
    table = Path("/proc/net/tcp")
    try:
        if table.is_file():
            owners = [row[7] for row in (line.split() for line in table.read_text().splitlines()[1:])
                      if row[3] == "0A" and row[1].endswith(f":{port:04X}")
                      and row[1].split(":")[0] in ("0100007F", "00000000")]
            wide = Path("/proc/net/tcp6")
            if wide.is_file():
                owners += [row[7] for row in (line.split() for line in wide.read_text().splitlines()[1:])
                           if row[3] == "0A" and row[1].endswith(f":{port:04X}")]
            return bool(owners) and set(owners) == {str(os.getuid())}
        # A window opened by an icon may not have /usr/sbin, where a Mac keeps lsof.
        r = subprocess.run([shutil.which("lsof") or "/usr/sbin/lsof", "-nP", "-a", f"-iTCP:{port}", "-sTCP:LISTEN", "-Fu"], capture_output=True,
                           text=True, timeout=15, check=False)
    except (OSError, subprocess.SubprocessError, IndexError):
        return False
    # Without administrator rights lsof lists this account's programs only.
    owners = {line[1:] for line in r.stdout.splitlines() if line.startswith("u")}
    return owners == {str(os.getuid())}


def serving(model: LocalModel, key: str = "") -> list[str] | None:
    """The names of the models the port serves, or None when it does not answer
    or refuses. A server murmurent started tells only those who send its key."""
    try:
        return [plain(m["id"]) for m in _mb.served_models(url=model.url, timeout=5.0, key=key)]
    except _mb.BridgeError:
        return None


def started(model: LocalModel) -> dict[str, Any] | None:
    """The record of the server murmurent started for this model, while that
    server runs. Changes nothing; a record that cannot be read is no record."""
    try:
        path = Path.home() / ".murmurent" / "local_model" / "state.json"
        server = json.loads(path.read_text(encoding="utf-8"))["server"]
        same = (server.get("alias"), server.get("port")) == (model.alias, model.port)
        return server if same and _alive(server) else None
    except (OSError, ValueError, LookupError, TypeError, AttributeError, OverflowError, RecursionError):
        return None


def serving_now(model: LocalModel) -> list[str] | None:
    """:func:`serving`, with the key when the server is the one murmurent started."""
    key = str((started(model) or {}).get("key") or "")
    # A key murmurent made has no other characters; anything else is a damaged record.
    return serving(model, key if re.fullmatch(r"[A-Za-z0-9_-]+", key) and is_mine(model.port) else "")


def _tail(lines: int = 6) -> str:
    try:
        return plain("\n".join(log_path().read_text(encoding="utf-8", errors="replace").splitlines()[-lines:]))
    except OSError:
        return ""


def _server_environment(one_card: bool = False) -> dict[str, str]:
    """What the model server needs of this session's settings. The rest, sign-in
    keys for other services among it, is not the server's business."""
    keep = re.compile(r"PATH|HOME|USER|LOGNAME|SHELL|TMPDIR|LANG|LC_\w+|TZ|(?:CUDA|NVIDIA|GGML|LLAMA|OMP|DYLD|LD|HIP|"
                      r"ROCR|VK|METAL)_\w+")
    # One card is enough for Inkling; without this a shared server's are all used.
    # Somebody who has chosen a card, or how cards are counted, is not overruled.
    theirs = {"CUDA_VISIBLE_DEVICES", "CUDA_DEVICE_ORDER"} & set(os.environ)
    one = {}
    if one_card and not theirs and sys.platform != "darwin":
        from .model_install import card

        found = card()
        one = {"CUDA_VISIBLE_DEVICES": str(found.place if found else 0), "CUDA_DEVICE_ORDER": "PCI_BUS_ID"}
    return {**one, **{k: v for k, v in os.environ.items() if keep.fullmatch(k)}}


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
                                start_new_session=True, env={**_server_environment(model.is_inkling), "LLAMA_API_KEY": key})
    except OSError as exc:
        raise LocalModelError(f"{model.program} could not be started ({exc})") from exc
    finally:
        os.close(fd)
    return {"pid": proc.pid, "born": _born(proc.pid), "key": key, "alias": model.alias, "port": model.port,
            "file": model.file}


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


def _serves(server: dict[str, Any], model: LocalModel) -> bool:
    """Whether this server is the one the settings describe. Two files of one
    model share a name, so the file counts too; a server started before
    release 2026.12.3 has none on record, and is taken for another."""
    return all(server.get(k) == getattr(model, k) for k in ("alias", "port", "file"))


def _refuse_if_used(state: dict[str, Any]) -> None:
    if state["users"]:
        raise LocalModelError(f"another session is using the model {state['server'].get('alias')}, started from an "
                              "earlier setup. Close its window, then run this again")


def check_free(file: str) -> None:
    """Refuse a change to ``file`` while a session uses a server of another."""
    with _locked() as state:
        server = state.get("server")
        if server and Path(str(server.get("file") or "")).resolve() != Path(file).resolve():
            _refuse_if_used(state)


@contextlib.contextmanager
def in_use(model: LocalModel, *, say: Any = lambda _text: None, wait: float = START_WAIT) -> Iterator[str]:
    """The model server, running for as long as the ``with`` block lasts.
    Yields the key a request must carry. Starts the server when it is not
    running; stops it at the end when murmurent started it and no other
    session is using it."""
    me = {"pid": os.getpid(), "born": _born(os.getpid()), "n": secrets.token_hex(4)}
    with _locked() as state:
        server = state.get("server")
        if server and not _serves(server, model):
            _refuse_if_used(state)
            _stop(server)
            state.pop("server")
            server = None
        if server is None:
            if _mb.port_open(model.port) and not is_mine(model.port):
                raise LocalModelError(f"a program of another account is using port {model.port}, so nothing was sent "
                                      "to it. Choose another port with: murmurent local-model setup")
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
            else:
                say(f"Using the model server already running on port {model.port}, which murmurent did not start.")
        state["users"].append(me)
    try:
        end = time.monotonic() + wait
        key = str((server or {}).get("key") or "")
        not_mine = 0
        while True:
            if _mb.port_open(model.port):
                # Before the key is sent: another account's program may have been faster to the port.
                # Twice in a row, because one look can fail on a busy computer.
                not_mine = 0 if is_mine(model.port) else not_mine + 1
                if not_mine > 1:
                    raise LocalModelError(f"port {model.port} was taken by a program of another account, so nothing was "
                                          "sent to it. Choose another port with: murmurent local-model setup")
                names = None if not_mine else serving(model, key)
                if names and model.alias in names:
                    break
                if names:
                    raise LocalModelError(f"the model server calls its model {', '.join(names)}, not {model.alias}. "
                                          "Set the name with: murmurent local-model setup --name")
            if server is not None and not _alive(server):
                raise LocalModelError(f"the model server stopped before it was ready. Its last lines:\n{_tail()}")
            if time.monotonic() > end:
                raise LocalModelError(f"the model server did not answer within {wait:.0f} seconds. "
                                      f"Its record is {log_path()}")
            time.sleep(0.5)
        yield key or "local"
    finally:
        with _undisturbed(), _locked() as state:
            state["users"] = [u for u in state["users"] if u.get("n") != me["n"]]
            left = state.get("server")
            if left and not state["users"]:
                _stop(left)
                state.pop("server", None)
                # Last, and allowed to fail: the window may be gone already.
                with contextlib.suppress(OSError, ValueError):
                    say(f"Stopped the model {left.get('alias')}.")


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
                      where: str = "", read_only: bool = False) -> dict[str, Any]:
    """OpenCode's settings for one session: this model server, and no other."""
    from .harness_opencode import with_depth

    data: dict[str, Any] = {
        "update": "disable",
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
        return data
    return with_depth(data)


def private_opencode(base: Path, settings: dict[str, Any], *, bridge: str = "", tools: bool = True) -> dict[str, str]:
    """A settings folder for one OpenCode session, made fresh in ``base``:
    murmurent's rules, agents and data guard, and ``settings``. The member's
    own OpenCode settings are not read, because they can lift a refusal or
    send a question to another server. Returns the variables that point
    OpenCode at it. ``tools`` adds murmurent's own MCP servers."""
    from . import rule_sets as _rs
    from .commons import commons_root
    from .harness_claude_code import MCP_REGISTRATIONS
    from .harness_opencode import OpenCodeProfile
    from .work_tier import data_root

    base.mkdir(parents=True, exist_ok=True)
    base.chmod(0o700)
    profile = OpenCodeProfile()
    # ``base`` stands in for a home folder, so nothing of the member's is touched.
    report = profile.install(base, commons_root(), short_rules=_rs.machine_choice() == _rs.SHORT)
    paths = profile.install_paths(base)
    if not (paths.hooks and paths.hooks.is_file() and paths.rules and paths.rules.is_file()):
        raise LocalModelError("murmurent's rules and data guard could not be written: " + "; ".join(report.skipped))
    root = data_root()
    paths.hooks.write_text(profile.plugin_text(bridge=bridge, data_root=str(root) if root else ""), encoding="utf-8")
    data = dict(settings)
    if tools:
        merged = json.loads(profile.mcp_config(MCP_REGISTRATIONS, base)[1] or "{}")
        data["mcp"] = merged.get("mcp") or {}
    assert paths.mcp
    paths.mcp.touch(mode=0o600)
    paths.mcp.chmod(0o600)
    paths.mcp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    env = {"XDG_CONFIG_HOME": str(base / ".config"), "OPENCODE_CONFIG_PROJECT_DISABLE": "1"}
    if root:
        env["MURMURENT_DATA_ROOT"] = str(root)
    return env


def _share_other_settings(base: Path) -> None:
    """Links to the member's settings of every program but OpenCode, so that
    git, for one, still finds its own in a window with a private folder."""
    mine = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    if mine.is_dir():
        for entry in mine.iterdir():
            if entry.name != "opencode":
                with contextlib.suppress(OSError):
                    (base / ".config" / entry.name).symlink_to(entry)


#: Closing the window, and being told to stop. Windows has no SIGHUP.
_LEAVE = tuple(getattr(signal, n) for n in ("SIGHUP", "SIGTERM") if hasattr(signal, n))


@contextlib.contextmanager
def _undisturbed() -> Iterator[None]:
    """A second stop signal does not cut the cleaning up short."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    before = {s: signal.signal(s, signal.SIG_IGN) for s in (*_LEAVE, signal.SIGINT)}
    try:
        yield
    finally:
        for s, h in before.items():
            signal.signal(s, h)


@contextlib.contextmanager
def stopping_cleanly(*, ctrl_c: bool = False) -> Iterator[None]:
    """Closing the window, or being told to stop, ends the ``with`` block as an
    error does, so what was started is stopped too. The first signal counts;
    later ones wait for the cleaning up. ``ctrl_c`` treats Ctrl+C the same."""
    which = (*_LEAVE, signal.SIGINT) if ctrl_c else _LEAVE

    def leave(signum: int, _frame: Any) -> None:
        for s in which:
            signal.signal(s, signal.SIG_IGN)
        raise KeyboardInterrupt if signum == signal.SIGINT else SystemExit(128 + signum)

    if threading.current_thread() is not threading.main_thread():
        yield
        return
    before = {s: signal.signal(s, leave) for s in which}
    try:
        yield
    finally:
        for s, h in before.items():
            signal.signal(s, h)


def scratch_folder() -> Path:
    d = Path.home() / SCRATCH
    d.mkdir(exist_ok=True)
    return d


def open_session(folder: Path | None = None, *, say: Any = print) -> int:
    """OpenCode in this terminal, with the model on this computer. Returns
    OpenCode's exit code; the model server is stopped on the way out."""
    model = load()
    if model is None:
        raise LocalModelError("no model is set up on this computer; run: "
                              "murmurent local-model setup")
    program = find_opencode()
    if program is None:
        raise LocalModelError("OpenCode is not installed on this computer (https://opencode.ai)")
    where = Path(folder).expanduser().resolve() if folder else scratch_folder()
    if not where.is_dir():
        raise LocalModelError(f"there is no folder at {where}")

    with stopping_cleanly(), tempfile.TemporaryDirectory(prefix="session_", dir=_folder()) as tmp, \
            in_use(model, say=say) as key:
        base = Path(tmp)
        settings = opencode_settings(PROVIDER, base_url=model.url, key=key, model=model.alias, context=model.context,
                                     where="This computer")
        ours = private_opencode(base, settings)
        _share_other_settings(base)
        env = {**{k: v for k, v in os.environ.items() if not k.startswith("OPENCODE_")}, **ours}
        say(f"Opening OpenCode in {where}, with {model.alias}. What you type goes to no other model.")
        proc = subprocess.Popen([program, "--standalone"], cwd=str(where), env=env)
        try:
            missed = 0
            while missed < 2:
                try:
                    return proc.wait(WATCH)
                except KeyboardInterrupt:     # Ctrl+C is OpenCode's to answer
                    continue
                except subprocess.TimeoutExpired:
                    # A free port can be taken by any account, and what answers
                    # there would tell the agents here what to run.
                    missed = 0 if is_mine(model.port) else missed + 1
            raise LocalModelError("the model stopped, so the window was closed. Its last lines:\n" + _tail())
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
