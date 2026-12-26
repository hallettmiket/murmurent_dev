"""
Purpose: The model connector: lets a harness on this machine (OpenCode) use a
         model that a lab server offers at a Unix socket, which is a file that
         two programs on one machine connect through. A harness expects a web
         address, so this small program listens on this machine's own loopback
         address and passes each request to the socket.
Author:  Mike Hallett (with Claude Code)
Date:    2026-12-20
Input:   ``~/.murmurent/model_bridge.json`` (the socket, the port, the pass),
         written by ``murmurent install --harness opencode --model-socket``.
Output:  A listener on ``127.0.0.1:<port>``; a process number in
         ``~/.murmurent/model_bridge.pid``.

Every account on a shared server can connect to a loopback port, and the
model server counts requests against the account that connects to its socket.
So the connector passes a request on only when it carries the pass (a random
value in the member's own settings, readable by them alone). Without it,
another account could use the model under this member's name.

One request for each connection, and only as many body bytes as the request
declares, so nothing a client sends after its request reaches the socket. The
pass is removed before the request is passed on. Nothing is recorded.

The other direction matters as much: while the connector is not running,
another account could listen on its port and be sent the member's prompts and
pass. So nothing here ever sends the pass to find out what holds the port. The
connector proves itself instead: asked with a random value, it answers with a
keyed digest of it that only a holder of the pass can compute. A port held by
anything that cannot is reported, never used, and OpenCode's plugin then stops
OpenCode before it sends a word.

Run in the foreground with ``python -m murmurent.core.model_bridge``;
``murmurent harness bridge`` starts it in the background.
"""

from __future__ import annotations

import asyncio
import hmac
import http.client
import json
import os
import secrets
import signal
import socket
import stat
import subprocess
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import yaml

SETTINGS_NAME = "model_bridge.json"
PID_NAME = "model_bridge.pid"
#: The key in ``machine.yaml`` that remembers which model server this machine
#: uses, so a plain ``murmurent install`` writes it again.
MACHINE_KEY = "model_server"
HOST = "127.0.0.1"
MAX_HEAD = 64 * 1024
HEAD_SECONDS = 10.0
#: The longest the connector waits for the next piece of a request's body.
BODY_SECONDS = 120.0
#: Connections that may be waiting to send their first lines at one time. Any
#: account on the machine can connect, so without a bound one account could
#: use up every connection this member's process may hold.
MAX_WAITING = 64
#: Sampling values the connector may add to a request that does not set them.
#: A harness that sends none leaves the choice to the model's own defaults,
#: which can be high (a temperature of 1.0, say); these make it a setting.
DEFAULT_KEYS = {"temperature": (0.0, 2.0), "top_p": (0.0, 1.0)}
#: The largest request body the connector reads whole in order to add them.
DEFAULTS_MAX_BODY = 32 * 1024 * 1024
#: The most model servers one connector passes to.
MAX_ROUTES = 32
CONNECT_SECONDS = 5.0
#: The connector answers this path itself, so a caller can tell it from any
#: other program that happens to hold the port.
SELF_PATH = "/murmurent-bridge"
#: Headers that are the connector's own business and are not passed on.
_NOT_PASSED = {b"authorization", b"connection", b"proxy-authorization", b"proxy-connection", b"keep-alive",
               b"upgrade"}


class _Listing:
    """One ``GET /v1/models`` answered at a time, made on first use so it
    belongs to the loop that serves."""

    def __init__(self) -> None:
        self._lock: asyncio.Lock | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    async def __aenter__(self) -> None:
        loop = asyncio.get_running_loop()
        if self._lock is None or self._loop is not loop:
            self._lock, self._loop = asyncio.Lock(), loop
        await self._lock.acquire()

    async def __aexit__(self, *_: object) -> None:
        assert self._lock is not None
        self._lock.release()


_LISTING = _Listing()


class BridgeError(Exception):
    """A plain-English reason the connector cannot be set up or started."""


class PortHeld(BridgeError):
    """Another program listens on the connector's port."""


def proof(token: str, nonce: str, socket_path: str) -> str:
    """What only a holder of the pass can answer to ``nonce``."""
    return hmac.new(token.encode(), f"{nonce}|{socket_path}".encode(), "sha256").hexdigest()


def port_open(port: int, timeout: float = 1.0) -> bool:
    """Whether anything at all listens on the loopback port."""
    try:
        with socket.create_connection((HOST, port), timeout=timeout):
            return True
    except OSError:
        return False


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Settings:
    socket: str
    port: int
    token: str
    #: Sampling values added to a chat request that does not set them.
    defaults: dict[str, float] = field(default_factory=dict)
    #: With several model servers, each at its own socket: which socket serves
    #: which model, by the model's name. Empty with one socket, and then every
    #: request goes to ``socket`` unread, as before.
    routes: dict[str, str] = field(default_factory=dict)

    @property
    def sockets(self) -> list[str]:
        """Every socket the connector passes requests to, the first one first."""
        return list(dict.fromkeys([self.socket, *self.routes.values()]))

    @property
    def base_url(self) -> str:
        return f"http://{HOST}:{self.port}/v1"


def _home(home: Path | None = None) -> Path:
    env = os.environ.get("MURMURENT_HOME")
    if home is not None:
        return home / ".murmurent"
    return Path(env) if env else Path.home() / ".murmurent"


def settings_path(home: Path | None = None) -> Path:
    return _home(home) / SETTINGS_NAME


def pid_path(home: Path | None = None) -> Path:
    return _home(home) / PID_NAME


def clean_defaults(raw: Any) -> dict[str, float]:
    """The sampling defaults of a settings file, keeping only the known keys
    with a number in range. Anything else is an error, not a silent drop."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError("defaults must be a mapping")
    out: dict[str, float] = {}
    for key, value in raw.items():
        if key not in DEFAULT_KEYS:
            raise ValueError(f"unknown default {key!r}: one of {sorted(DEFAULT_KEYS)}")
        low, high = DEFAULT_KEYS[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
            raise ValueError(f"{key} must be a number from {low} to {high}")
        out[key] = float(value)
    return out


def with_defaults(body: bytes, defaults: dict[str, float]) -> bytes:
    """``body`` with each default added where the request does not set it.
    A body that is not a JSON object is returned as it came."""
    try:
        request = json.loads(body)
    except (ValueError, RecursionError):
        return body
    if not isinstance(request, dict):
        return body
    missing = {k: v for k, v in defaults.items() if request.get(k) is None}
    if not missing:
        return body
    request.update(missing)
    try:
        # A number too large to hold would be written back as a word that is
        # not JSON; such a body goes on as it came.
        return json.dumps(request, allow_nan=False).encode()
    except (ValueError, RecursionError):
        return body


def clean_routes(raw: Any) -> dict[str, str]:
    """The routes of a settings file, checked: model name to the absolute path
    of a socket. Raises ``ValueError`` for anything else, so a file that does
    not read is not half used."""
    if raw in (None, {}):
        return {}
    if not isinstance(raw, dict) or len(raw) > MAX_ROUTES:
        raise ValueError(f"routes must be a mapping of at most {MAX_ROUTES} model names to sockets")
    out: dict[str, str] = {}
    for name, where in raw.items():
        if (not isinstance(name, str) or not name or len(name) > 256 or not isinstance(where, str)
                or not where.startswith("/") or "\x00" in where or len(where) > 1024):
            raise ValueError(f"route {name!r}: a model name and the full path of a socket")
        out[name] = where
    return out


def route_for(body: bytes, settings: Settings) -> tuple[str | None, str]:
    """Which socket a request's body goes to, and the model it names. A body
    that names no model goes to the first socket; one that names a model the
    connector does not know goes nowhere (``None``)."""
    try:
        request = json.loads(body)
    except (ValueError, RecursionError):
        return settings.socket, ""
    name = request.get("model") if isinstance(request, dict) else None
    if not isinstance(name, str) or not name:
        return settings.socket, ""
    return settings.routes.get(name), name


def _settings(raw: dict[str, Any]) -> Settings:
    return Settings(socket=str(raw["socket"]), port=int(raw["port"]), token=str(raw["token"]),
                    defaults=clean_defaults(raw.get("defaults")), routes=clean_routes(raw.get("routes")))


def load(home: Path | None = None) -> Settings | None:
    """The connector's settings, or None when there are none or they do not read."""
    try:
        path = settings_path(home)
        st = path.stat()
        if st.st_uid != os.getuid() or stat.S_IMODE(st.st_mode) & 0o077:
            return None     # it holds the pass: one that other accounts can read or write is not used
        raw = json.loads(path.read_text(encoding="utf-8"))
        return _settings(raw)
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((HOST, 0))
        return int(s.getsockname()[1])


def _write_private(path: Path, text: str) -> None:
    """Write a file only its owner can read, never open to others for a moment."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    # A new file under a name nobody can guess, refused if anything is already
    # there or the name is a link, so the text is never written into a file
    # that another account made or can read.
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(8)}.new")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def configure(socket_path: str, home: Path | None = None, routes: dict[str, str] | None = None) -> Settings:
    """Record the socket, with a port and a pass. A second call for the same
    socket keeps both, so a connector already running stays the right one.
    ``routes`` (several model servers, each at its own socket) replaces the
    routes recorded before; a running connector that holds other routes is
    stopped, and OpenCode starts it again with the new ones."""
    routes = clean_routes(routes or {})
    old = load(home)
    if (old is not None and old.socket == socket_path and len(old.token) >= 32
            and (running(old) or not port_open(old.port))):   # never keep a port another program holds
        settings = Settings(socket=old.socket, port=old.port, token=old.token, defaults=old.defaults,
                            routes=routes)
        if old.routes != routes and port_open(old.port):
            # A connector still running holds the old routes, and its proof
            # would still pass. Stop it; if it cannot be stopped, leave it its
            # port and pass and take new ones, so nothing mistakes it for this.
            stop(home)
            deadline = time.monotonic() + 3.0
            while port_open(old.port, timeout=0.2) and time.monotonic() < deadline:
                time.sleep(0.1)
            if port_open(old.port, timeout=0.2):
                settings = Settings(socket=socket_path, port=_free_port(), token=secrets.token_urlsafe(32),
                                    defaults=old.defaults, routes=routes)
    else:
        if old is not None and (running(old) or port_open(old.port)):
            # The first socket changed (another server, the sockets in another
            # order, the first one dropped). The connector still running holds
            # the old socket, the old routes and the old pass: stop it, so the
            # old pass opens nothing once the new settings are written. The
            # port being open is enough to try: a connector kept too busy to
            # answer is still one to stop, and stop() signals nothing that is
            # not this member's connector.
            stop(home)
            deadline = time.monotonic() + 3.0
            while port_open(old.port, timeout=0.2) and time.monotonic() < deadline:
                time.sleep(0.1)
        settings = Settings(socket=socket_path, port=_free_port(), token=secrets.token_urlsafe(32),
                            routes=routes)
    _write_private(settings_path(home), json.dumps(asdict(settings), indent=2) + "\n")
    return settings


def machine_model() -> dict[str, str]:
    """The model server this machine was last installed for: ``{"socket": ...}``,
    ``{"url": ...}`` or empty."""
    from .repo import MACHINE_SETTINGS_FILE

    try:
        data = yaml.safe_load(MACHINE_SETTINGS_FILE.read_text(encoding="utf-8")) or {}
    except Exception:  # noqa: BLE001 - a missing or broken file means "none chosen"
        return {}
    value = data.get(MACHINE_KEY) if isinstance(data, dict) else None
    if not isinstance(value, dict):
        return {}
    return {k: str(value[k]) for k in ("socket", "url") if value.get(k)}


def machine_sockets() -> list[str]:
    """Every model socket this machine was last installed for, the first one
    first. One socket is the usual case."""
    from .repo import MACHINE_SETTINGS_FILE

    try:
        data = yaml.safe_load(MACHINE_SETTINGS_FILE.read_text(encoding="utf-8")) or {}
    except Exception:  # noqa: BLE001 - a missing or broken file means "none chosen"
        return []
    value = data.get(MACHINE_KEY) if isinstance(data, dict) else None
    if not isinstance(value, dict) or not value.get("socket"):
        return []
    more = value.get("sockets") if isinstance(value.get("sockets"), list) else []
    return list(dict.fromkeys([str(value["socket"]), *(str(s) for s in more if isinstance(s, str) and s)]))


def all_models(settings: Settings, timeout: float = 3.0, overall: float = 12.0) -> list[dict[str, Any]]:
    """The models behind every socket of the connector, each with the socket
    that serves it. A socket that does not answer in time is left out, and so
    is every socket not yet asked once ``overall`` seconds have passed."""
    out: list[dict[str, Any]] = []
    deadline = time.monotonic() + overall
    for where in settings.sockets:
        if time.monotonic() >= deadline:
            break
        try:
            rows = served_models(socket_path=where, timeout=timeout)
        except BridgeError:
            continue
        out += [dict(m, socket=where) for m in rows
                if not settings.routes or settings.routes.get(m["id"]) == where]
    return out


def set_machine_model(value: dict[str, str]) -> None:
    """Remember the model server in ``machine.yaml``; every other line is kept."""
    from .repo import MACHINE_SETTINGS_FILE

    path = MACHINE_SETTINGS_FILE
    data: dict = {}
    if path.is_file():
        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
        data = loaded if isinstance(loaded, dict) else {}
    data[MACHINE_KEY] = dict(value)   # "sockets", a list, is kept beside "socket" when there are several
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")


# ---------------------------------------------------------------------------
# Asking a model server what it serves
# ---------------------------------------------------------------------------


class _UnixConnection(http.client.HTTPConnection):
    def __init__(self, path: str, timeout: float) -> None:
        super().__init__("localhost", timeout=timeout)
        self._path = path

    def connect(self) -> None:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(self.timeout)
        s.connect(self._path)
        self.sock = s


def served_models(*, socket_path: str = "", url: str = "", timeout: float = 10.0,
                  key: str = "") -> list[dict[str, Any]]:
    """The models a server offers, each ``{"id": ..., "context": ...}`` (context
    is 0 when the server does not say). ``key`` is sent with the request, for a
    server that answers only those who know it. Raises :class:`BridgeError` with the
    reason when the server does not answer."""
    try:
        if socket_path:
            conn: http.client.HTTPConnection = _UnixConnection(socket_path, timeout)
            path = "/v1/models"
        else:
            from urllib.parse import urlsplit

            parts = urlsplit(url)
            if parts.scheme != "http" or not parts.hostname:
                raise BridgeError(f"the model address must begin http://, not {url!r}")
            conn = http.client.HTTPConnection(parts.hostname, parts.port or 80, timeout=timeout)
            base = parts.path.rstrip("/")
            path = (base if base.endswith("/v1") else base + "/v1") + "/models"
        conn.request("GET", path, headers={"Connection": "close", **({"Authorization": f"Bearer {key}"} if key else {})})
        resp = conn.getresponse()
        body = resp.read(4 * 1024 * 1024)
        conn.close()
    except BridgeError:
        raise
    except (OSError, http.client.HTTPException) as exc:
        where = socket_path or url
        raise BridgeError(f"the model server at {where} did not answer ({exc})") from exc
    if resp.status != 200:
        raise BridgeError(f"the model server answered {resp.status} to the list of models")
    try:
        rows = json.loads(body).get("data") or []
    except (ValueError, AttributeError, RecursionError) as exc:
        raise BridgeError("the model server's list of models did not read as JSON") from exc
    if not isinstance(rows, list):
        raise BridgeError("the model server's list of models is not a list")
    out = []
    for row in rows:
        if isinstance(row, dict) and row.get("id"):
            limit = row.get("max_model_len")
            out.append({"id": str(row["id"]), "context": int(limit) if isinstance(limit, int) else 0})
    if not out:
        raise BridgeError("the model server lists no model")
    return out


# ---------------------------------------------------------------------------
# The connector itself
# ---------------------------------------------------------------------------


def parse_head(head: bytes) -> tuple[bytes, list[tuple[bytes, bytes]]] | None:
    """The request line and the headers of a request's first lines, or None
    when they are not a request this connector passes on."""
    lines = head.split(b"\r\n")
    if any(b"\n" in ln or b"\r" in ln or b"\x00" in ln for ln in lines):
        return None     # a bare newline could hide a second header from this check
    if len(lines[0].split(b" ")) != 3:
        return None
    headers: list[tuple[bytes, bytes]] = []
    for line in lines[1:]:
        if not line:
            continue
        name, sep, value = line.partition(b":")
        if not sep or not name or name != name.strip():
            return None
        headers.append((name, value.strip()))
    return lines[0], headers


def allowed(headers: list[tuple[bytes, bytes]], token: str) -> bool:
    """Whether the request carries the pass. Compared in constant time."""
    want = b"Bearer " + token.encode()
    got = [v for n, v in headers if n.lower() == b"authorization"]
    return len(got) == 1 and hmac.compare_digest(got[0], want)


def _reply(status: int, reason: str, message: str) -> bytes:
    body = json.dumps({"error": {"message": message, "type": "murmurent_bridge"}}).encode()
    return (f"HTTP/1.1 {status} {reason}\r\nContent-Type: application/json\r\n"
            f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n").encode() + body


async def _handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter, settings: Settings,
                  waiting: asyncio.Semaphore | None = None) -> None:
    up_writer: asyncio.StreamWriter | None = None
    try:
        if waiting is not None and waiting.locked():
            writer.write(_reply(503, "Service Unavailable", "too many connections are waiting; try again"))
            return
        try:
            if waiting is not None:
                await waiting.acquire()
            try:
                head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), HEAD_SECONDS)
            finally:
                if waiting is not None:
                    waiting.release()
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, asyncio.TimeoutError):
            return
        parsed = parse_head(head[:-4])
        if parsed is None:
            writer.write(_reply(400, "Bad Request", "not a request the connector passes on"))
            return
        line, headers = parsed
        target = line.split(b" ")[1]
        if target.startswith(SELF_PATH.encode() + b"?nonce="):
            # Asked to prove itself. Needs no pass and gives none away: the
            # answer is a keyed digest of the caller's own random value.
            nonce = target.split(b"=", 1)[1][:128].decode("ascii", "replace")
            body = json.dumps({"proof": proof(settings.token, nonce, settings.socket)}).encode()
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: "
                         + str(len(body)).encode() + b"\r\nConnection: close\r\n\r\n" + body)
            return
        if not allowed(headers, settings.token):
            writer.write(_reply(401, "Unauthorized", "this connector serves one member; the pass is missing or wrong"))
            return
        names = {n.lower() for n, _ in headers}
        if b"transfer-encoding" in names:
            writer.write(_reply(411, "Length Required", "send the request with a Content-Length"))
            return
        lengths = [v for n, v in headers if n.lower() == b"content-length"]
        if len(lengths) > 1 or (lengths and not lengths[0].isdigit()):
            writer.write(_reply(400, "Bad Request", "one Content-Length, in digits"))
            return
        left = int(lengths[0]) if lengths else 0
        ready = b""
        upstream = settings.socket
        routed = bool(settings.routes) and line.startswith(b"POST ")
        if settings.routes and line.startswith(b"GET ") and target.split(b"?")[0] == b"/v1/models":
            # Several model servers: the list is every model the connector routes to.
            async with _LISTING:      # one list at a time: a slow model server cannot use up the threads
                rows = await asyncio.to_thread(all_models, settings)
            body = json.dumps({"object": "list", "data": [
                {"id": m["id"], "object": "model", "max_model_len": m["context"] or None} for m in rows]}).encode()
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: "
                         + str(len(body)).encode() + b"\r\nConnection: close\r\n\r\n" + body)
            return
        if routed and left > DEFAULTS_MAX_BODY:
            writer.write(_reply(413, "Content Too Large", "the request is too large for the connector to read "
                                                          "which model it names"))
            return
        if ((settings.defaults or routed) and line.startswith(b"POST ") and 0 < left <= DEFAULTS_MAX_BODY):
            # Read the whole request, add the sampling defaults it does not
            # set, and send it on with its new length. With several model
            # servers, the model it names decides which socket it goes to.
            if any(n.lower() == b"expect" and v.lower() == b"100-continue" for n, v in headers):
                # The client waits to be told to send the body; the model
                # server cannot tell it, since it has not been asked yet.
                writer.write(b"HTTP/1.1 100 Continue\r\n\r\n")
                await writer.drain()
            try:
                whole = await asyncio.wait_for(reader.readexactly(left), BODY_SECONDS)
            except (asyncio.IncompleteReadError, asyncio.TimeoutError):
                return
            if routed:
                chosen, name = route_for(whole, settings)
                if chosen is None:
                    writer.write(_reply(404, "Not Found", f"the connector passes to no model named {name[:80]!r}; "
                                        "it knows: " + ", ".join(sorted(settings.routes))))
                    return
                upstream = chosen
            ready = with_defaults(whole, settings.defaults)
            headers = [(n, v) for n, v in headers if n.lower() not in (b"content-length", b"expect")]
            headers.append((b"Content-Length", str(len(ready)).encode()))
            left = 0
        try:
            up_reader, up_writer = await asyncio.wait_for(
                asyncio.open_unix_connection(upstream), CONNECT_SECONDS)
        except (OSError, asyncio.TimeoutError) as exc:
            writer.write(_reply(502, "Bad Gateway", f"the model server's socket did not answer ({exc})"))
            return
        kept = [(n, v) for n, v in headers if n.lower() not in _NOT_PASSED]
        up_writer.write(line + b"\r\n" + b"".join(n + b": " + v + b"\r\n" for n, v in kept)
                        + b"Connection: close\r\n\r\n" + ready)

        async def send_body() -> None:
            remaining = left
            while remaining > 0:
                try:
                    chunk = await asyncio.wait_for(reader.read(min(65536, remaining)), BODY_SECONDS)
                except asyncio.TimeoutError:
                    break
                if not chunk:
                    break
                remaining -= len(chunk)
                up_writer.write(chunk)
                await up_writer.drain()

        async def send_reply() -> None:
            while True:
                chunk = await up_reader.read(65536)
                if not chunk:
                    break
                writer.write(chunk)
                await writer.drain()

        body_task = asyncio.ensure_future(send_body())
        try:
            await send_reply()
        finally:
            body_task.cancel()
            await asyncio.gather(body_task, return_exceptions=True)
    except (OSError, ConnectionError):
        pass
    finally:
        for w in (up_writer, writer):
            if w is None:
                continue
            try:
                await w.drain()
            except (OSError, ConnectionError):
                pass
            w.close()


async def serve(settings: Settings, ready: asyncio.Event | None = None,
                listening: Any = None) -> None:
    """Listen on the loopback address until cancelled. ``listening`` is called
    once the port is held, and not before."""
    waiting = asyncio.Semaphore(MAX_WAITING)
    server = await asyncio.start_server(lambda r, w: _handle(r, w, settings, waiting), HOST, settings.port,
                                        limit=MAX_HEAD)
    if listening is not None:
        listening()
    if ready is not None:
        ready.set()
    async with server:
        await server.serve_forever()


# ---------------------------------------------------------------------------
# Starting, stopping and asking after it
# ---------------------------------------------------------------------------


def state(settings: Settings, timeout: float = 2.0) -> str:
    """What is on the connector's port: ``ours`` (this member's connector for
    this socket), ``busy`` (it holds too many waiting connections to answer),
    ``down`` (nothing listens) or ``other`` (another program). The pass is
    never sent: whatever listens there must prove it holds it."""
    nonce = secrets.token_hex(16)
    try:
        conn = http.client.HTTPConnection(HOST, settings.port, timeout=timeout)
        conn.request("GET", f"{SELF_PATH}?nonce={nonce}", headers={"Connection": "close"})
        resp = conn.getresponse()
        body = resp.read(65536)
        conn.close()
    except ConnectionRefusedError:
        return "down"
    except TimeoutError:
        return "busy"
    except (OSError, http.client.HTTPException):
        return "other" if port_open(settings.port) else "down"
    if resp.status == 503:
        return "busy"
    try:
        answer = json.loads(body)
    except ValueError:
        return "other"
    got = answer.get("proof") if isinstance(answer, dict) else None
    ours = (resp.status == 200 and isinstance(got, str)
            and hmac.compare_digest(got, proof(settings.token, nonce, settings.socket)))
    return "ours" if ours else "other"


def running(settings: Settings, timeout: float = 2.0) -> bool:
    """Whether this member's connector, for this socket, answers on the port."""
    return state(settings, timeout) == "ours"


def ensure(home: Path | None = None, wait: float = 10.0) -> Settings:
    """Start the connector in the background unless it already answers."""
    settings = load(home)
    if settings is None:
        raise BridgeError("no model connector is set up on this machine; run: "
                          "murmurent install --harness opencode --model-socket <the socket's path>")
    now = state(settings)
    for _ in range(5):      # busy is not proof of another program: ask again before saying so
        if now != "busy":
            break
        time.sleep(1.0)
        now = state(settings)
    if now == "ours":
        return settings
    if now == "busy":
        raise BridgeError(f"the connector on port {settings.port} is too busy to answer. Try again; if it "
                          "goes on, another account on this machine may be holding connections to it")
    if now == "other" or port_open(settings.port):
        raise PortHeld(f"another program is listening on port {settings.port}, where the connector "
                       "should be, so nothing was sent to it. Choose a new port by running the install "
                       "again: murmurent install --harness opencode")
    if not Path(settings.socket).exists():
        raise BridgeError(f"there is no socket at {settings.socket}: the model server may be stopped, "
                          "or you may not be in the group that can reach it")
    env = dict(os.environ)
    if home is not None:
        env["MURMURENT_HOME"] = str(_home(home))
    with open(os.devnull, "rb") as null_in, open(os.devnull, "wb") as null_out:
        # -P: never load code from the folder the member happens to be in.
        proc = subprocess.Popen([sys.executable, "-P", "-m", "murmurent.core.model_bridge"], stdin=null_in,
                                stdout=null_out, stderr=null_out, env=env, start_new_session=True)
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        if running(settings, timeout=1.0):
            return settings
        if proc.poll() is not None:
            break
        time.sleep(0.1)
    raise BridgeError(f"the connector did not start on port {settings.port}. Run the install again: "
                      "murmurent install --harness opencode")


def _command_line(pid: int) -> list[str]:
    """The whole command line of a process of this account's, as its separate
    words; empty when there is no such process or it is another account's."""
    proc = Path(f"/proc/{pid}")
    try:
        if proc.is_dir():
            if proc.stat().st_uid != os.getuid():
                return []
            return [w.decode("utf-8", "replace") for w in (proc / "cmdline").read_bytes().split(b"\0") if w]
    except OSError:
        return []
    try:   # no /proc (macOS): ps, told not to cut the line to the width of a terminal
        out = subprocess.run(["ps", "-ww", "-p", str(pid), "-o", "uid=,command="], capture_output=True,
                             text=True, timeout=5, check=False).stdout.split()
    except (OSError, subprocess.TimeoutExpired):
        return []
    return out[1:] if out and out[0] == str(os.getuid()) else []


def _is_bridge(pid: int) -> bool:
    """Whether the process is this member's background connector: started as
    the module or as this file, and not the one that lives inside a sealed
    box for the length of one command."""
    words = _command_line(pid)
    if "--wrap" in words or "--ensure" in words:
        return False
    as_module = any(a == "-m" and b == "murmurent.core.model_bridge" for a, b in zip(words, words[1:]))
    as_file = ("python" in Path(words[0]).name.lower() if words else False) and any(
        Path(w).name == "model_bridge.py" for w in words[1:3])
    return as_module or as_file


def stop(home: Path | None = None) -> bool:
    """Stop this member's connector. True if one was stopped."""
    try:
        pid = int(pid_path(home).read_text().strip())
    except (OSError, ValueError):
        return False
    stopped = False
    if _is_bridge(pid):   # never signal a process number that is now another program's
        try:
            os.kill(pid, signal.SIGTERM)
            stopped = True
        except OSError:
            pass
    try:
        pid_path(home).unlink()
    except OSError:
        pass
    return stopped


def wrap(settings_file: Path, command: list[str], wait: float = 10.0) -> int:
    """Run the connector for as long as ``command`` runs, and return the
    command's exit status. For a sealed box with no network of its own, where
    the connector must live inside the box beside the harness it serves."""
    import threading

    try:
        raw = json.loads(Path(settings_file).read_text(encoding="utf-8"))
        settings = _settings(raw)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise BridgeError(f"the connector's settings at {settings_file} do not read ({exc})") from exc
    failed: list[BaseException] = []

    def run() -> None:
        try:
            asyncio.run(serve(settings))
        except BaseException as exc:  # noqa: BLE001 - reported below
            failed.append(exc)

    threading.Thread(target=run, daemon=True).start()
    deadline = time.monotonic() + wait
    while not running(settings, timeout=1.0):
        if failed or time.monotonic() > deadline:
            raise BridgeError(f"the connector did not start on port {settings.port}"
                              + (f" ({failed[0]})" if failed else ""))
        time.sleep(0.05)
    try:
        return subprocess.call(command)
    except OSError as exc:
        raise BridgeError(f"could not run {command[0]} ({exc})") from exc


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    try:
        if len(args) >= 4 and args[0] == "--wrap" and args[2] == "--":
            return wrap(Path(args[1]), args[3:])
        if args == ["--ensure"]:   # for OpenCode's plugin: any failure stops OpenCode
            ensure()
            return 0
        settings = load()
        if settings is None:
            raise BridgeError("no model connector is set up on this machine")
        try:   # the process number is recorded only once the port is held
            asyncio.run(serve(settings, listening=lambda: _write_private(pid_path(), f"{os.getpid()}\n")))
        except KeyboardInterrupt:
            pass
        except OSError as exc:
            raise BridgeError(f"could not listen on port {settings.port} ({exc})") from exc
        return 0
    except BridgeError as exc:
        print(f"murmurent model connector: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
