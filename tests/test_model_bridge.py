"""The model connector: a loopback listener that passes one member's requests
to a model server's Unix socket, and the OpenCode install that sets it up."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import socket
import stat
import tempfile
import threading
from pathlib import Path

import pytest

from murmurent.core import harness_policy as hp
from murmurent.core import model_bridge as mb
from murmurent.core import route_policy as rp
from murmurent.core.harness_opencode import PROVIDER, OpenCodeProfile

MODELS = {"object": "list", "data": [{"id": "qwen-test", "max_model_len": 131072}]}


class Upstream:
    """A stand-in model server on a Unix socket: answers one request for each
    connection and keeps every byte it was sent."""

    def __init__(self) -> None:
        self.dir = Path(tempfile.mkdtemp(prefix="mb", dir="/tmp"))   # a socket path must be short
        self.path = str(self.dir / "model.sock")
        self.seen: list[bytes] = []
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.bind(self.path)
        self.sock.listen(8)
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self) -> None:
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            conn.settimeout(2)
            data = b""
            try:
                while b"\r\n\r\n" not in data:
                    chunk = conn.recv(65536)
                    if not chunk:
                        break
                    data += chunk
                head, _, body = data.partition(b"\r\n\r\n")
                length = 0
                for line in head.split(b"\r\n")[1:]:
                    if line.lower().startswith(b"content-length:"):
                        length = int(line.split(b":")[1])
                while len(body) < length:
                    body += conn.recv(65536)
                try:   # anything a client slipped in after its request
                    conn.settimeout(0.3)
                    body += conn.recv(65536)
                except OSError:
                    pass
            except OSError:
                pass
            self.seen.append(head + b"\r\n\r\n" + body)
            payload = json.dumps(MODELS if b"/v1/models" in head else {"ok": True}).encode()
            conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: "
                         + str(len(payload)).encode() + b"\r\n\r\n" + payload)
            conn.close()

    def close(self) -> None:
        self.sock.close()
        shutil.rmtree(self.dir, ignore_errors=True)


@pytest.fixture()
def upstream():
    u = Upstream()
    yield u
    u.close()


@pytest.fixture()
def bridge(upstream, tmp_path):
    settings = mb.configure(upstream.path, tmp_path)
    loop = asyncio.new_event_loop()
    ready = threading.Event()

    def run() -> None:
        asyncio.set_event_loop(loop)
        started = asyncio.Event()
        task = loop.create_task(mb.serve(settings, started))
        loop.run_until_complete(started.wait())
        ready.set()
        try:
            loop.run_until_complete(task)
        except asyncio.CancelledError:
            pass

    t = threading.Thread(target=run, daemon=True)
    t.start()
    assert ready.wait(5)
    yield settings
    loop.call_soon_threadsafe(lambda: [task.cancel() for task in asyncio.all_tasks(loop)])
    t.join(5)


def ask(port: int, raw: bytes) -> bytes:
    with socket.create_connection((mb.HOST, port), timeout=5) as s:
        s.sendall(raw)
        out = b""
        while True:
            chunk = s.recv(65536)
            if not chunk:
                return out
            out += chunk


def request(token: str, body: bytes = b'{"a":1}', extra: bytes = b"") -> bytes:
    return (b"POST /v1/chat/completions HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer " + token.encode()
            + b"\r\nContent-Type: application/json\r\nContent-Length: " + str(len(body)).encode()
            + b"\r\n\r\n" + body + extra)


def test_settings_are_private_and_kept(upstream, tmp_path):
    first = mb.configure(upstream.path, tmp_path)
    assert stat.S_IMODE(mb.settings_path(tmp_path).stat().st_mode) == 0o600
    assert len(first.token) >= 32
    assert mb.configure(upstream.path, tmp_path) == first          # same socket: port and pass kept
    assert mb.configure(upstream.path + "2", tmp_path).token != first.token


def test_no_pass_is_refused_and_nothing_reaches_the_model(bridge, upstream):
    for raw in (request("wrong" * 10),
                b"GET /v1/models HTTP/1.1\r\nHost: x\r\n\r\n",
                # two Authorization headers, the right one among them
                b"GET /v1/models HTTP/1.1\r\nAuthorization: Bearer x\r\nAuthorization: Bearer "
                + bridge.token.encode() + b"\r\n\r\n"):
        assert ask(bridge.port, raw).startswith(b"HTTP/1.1 401")
    assert upstream.seen == []


def test_a_request_with_the_pass_is_passed_on_without_it(bridge, upstream):
    reply = ask(bridge.port, request(bridge.token))
    assert reply.startswith(b"HTTP/1.1 200") and b'{"ok": true}' in reply
    sent = upstream.seen[0]
    assert sent.startswith(b"POST /v1/chat/completions HTTP/1.1\r\n") and sent.endswith(b'{"a":1}')
    assert bridge.token.encode() not in sent and b"uthorization" not in sent
    assert b"Connection: close" in sent and b"Content-Type: application/json" in sent


def test_bytes_after_the_request_do_not_reach_the_model(bridge, upstream):
    second = b"GET /pause HTTP/1.1\r\nHost: x\r\n\r\n"
    assert ask(bridge.port, request(bridge.token, extra=second)).startswith(b"HTTP/1.1 200")
    assert b"/pause" not in upstream.seen[0]


def test_a_chunked_request_is_refused(bridge, upstream):
    raw = (b"POST /v1/chat/completions HTTP/1.1\r\nAuthorization: Bearer " + bridge.token.encode()
           + b"\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n")
    assert ask(bridge.port, raw).startswith(b"HTTP/1.1 411")
    assert upstream.seen == []


def test_running_knows_its_own_connector_without_sending_the_pass(bridge, upstream):
    assert mb.running(bridge)
    assert not mb.running(mb.Settings(socket=bridge.socket, port=bridge.port, token="x" * 40))
    assert not mb.running(mb.Settings(socket="/elsewhere.sock", port=bridge.port, token=bridge.token))
    assert upstream.seen == []          # the connector answers for itself


def test_a_port_held_by_another_program_is_never_sent_the_pass(upstream, tmp_path):
    """Another account listening where the connector should be learns nothing,
    and the install moves to a new port."""
    settings = mb.configure(upstream.path, tmp_path)
    got: list[bytes] = []
    squatter = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    squatter.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    squatter.bind((mb.HOST, settings.port))
    squatter.listen(4)

    def serve() -> None:
        while True:
            try:
                conn, _ = squatter.accept()
            except OSError:
                return
            conn.settimeout(0.5)
            try:
                got.append(conn.recv(65536))
                conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 15\r\n\r\n" + b'{"proof": "aa"}')
            except OSError:
                pass
            conn.close()

    threading.Thread(target=serve, daemon=True).start()
    try:
        assert not mb.running(settings)
        with pytest.raises(mb.PortHeld, match="another program"):
            mb.ensure(tmp_path)
        again = mb.configure(upstream.path, tmp_path)
        assert again.port != settings.port
    finally:
        squatter.close()
    assert got and all(settings.token.encode() not in g for g in got)


def test_a_stopped_model_server_is_said(tmp_path):
    with pytest.raises(mb.BridgeError, match="did not answer"):
        mb.served_models(socket_path=str(tmp_path / "none.sock"))
    mb.configure(str(tmp_path / "none.sock"), tmp_path)
    with pytest.raises(mb.BridgeError, match="no socket"):
        mb.ensure(tmp_path)


def test_served_models(upstream):
    assert mb.served_models(socket_path=upstream.path) == [{"id": "qwen-test", "context": 131072}]


# --- the install -----------------------------------------------------------


@pytest.fixture()
def commons(tmp_path):
    c = tmp_path / "commons"
    (c / "rules").mkdir(parents=True)
    (c / "rules" / "a.md").write_text("# a rule\n")
    (c / "agents").mkdir()
    (c / "agents" / "oracle.md").write_text("---\nname: oracle\ndescription: memory\n---\nBody\n")
    return c


def test_install_writes_the_model_and_keeps_the_file_private(upstream, commons, tmp_path):
    home = tmp_path / "home"
    cfg = home / ".config" / "opencode"
    cfg.mkdir(parents=True)
    (cfg / "opencode.json").write_text(json.dumps({"theme": "mine", "providers": {"other": {"name": "kept"}}}))
    os.chmod(cfg / "opencode.json", 0o644)
    report = OpenCodeProfile().install(home, commons, model_socket=upstream.path)
    data = json.loads((cfg / "opencode.json").read_text())
    settings = mb.load(home)
    lab = data["providers"][PROVIDER]
    assert lab["settings"] == {"baseURL": settings.base_url, "apiKey": settings.token, "headerTimeout": False}
    assert lab["models"] == {"qwen-test": {"name": "qwen-test", "limit": {"context": 131072}}}
    assert data["model"] == f"{PROVIDER}/qwen-test"
    assert data["theme"] == "mine" and data["providers"]["other"] == {"name": "kept"}
    assert any(str(k).startswith("murmurent") for k in data["mcp"]["servers"])
    assert stat.S_IMODE((cfg / "opencode.json").stat().st_mode) == 0o600
    plugin = (cfg / "plugins" / "murmurent-governance" / "index.js").read_text()
    assert "const BRIDGE = true" in plugin and "__MURMURENT" not in plugin
    assert any("never protected" in w for w in report.warnings)


def test_install_with_a_model_server_that_does_not_answer(commons, tmp_path):
    home = tmp_path / "home"
    report = OpenCodeProfile().install(home, commons, model_socket=str(tmp_path / "none.sock"))
    data = json.loads((home / ".config" / "opencode" / "opencode.json").read_text())
    assert "providers" not in data and "model" not in data
    assert any(s.startswith("model:") and "did not answer" in s for s in report.skipped)
    assert mb.load(home) is None


def test_install_without_a_model_leaves_the_connector_off(commons, tmp_path):
    home = tmp_path / "home"
    OpenCodeProfile().install(home, commons)
    plugin = (home / ".config" / "opencode" / "plugins" / "murmurent-governance" / "index.js").read_text()
    assert "const BRIDGE = false" in plugin


def test_dry_run_writes_no_pass(upstream, commons, tmp_path):
    home = tmp_path / "home"
    OpenCodeProfile().install(home, commons, dry_run=True, model_socket=upstream.path)
    assert not home.exists() and mb.load(home) is None


# --- the routing table -------------------------------------------------------


def test_an_open_route_on_the_lab_server_never_takes_protected_data():
    harnesses = hp.load_harnesses(env={})
    problems: list[str] = []
    raw = {"harness": "opencode", "model": "qwen", "place": "lab_server",
           "data": ["standard", "restricted", "protected"]}
    route = rp._route_from("everyday", raw, "models.yaml: everyday", harnesses, problems)
    assert route is not None and route.data == ("standard", "restricted")
    assert any("does not take protected data" in p for p in problems)
    assert rp._route_from("p", {**raw, "data": ["protected"]}, "x", harnesses, []) is None
    # on the member's own computer the lab still decides
    laptop = rp._route_from("l", {**raw, "place": "this_computer"}, "x", harnesses, [])
    assert laptop is not None and "protected" in laptop.data


# ------------------------------------------------- sampling defaults


def _serve(settings):
    """Run a connector with ``settings`` in a thread; return a stop function."""
    loop = asyncio.new_event_loop()
    ready = threading.Event()

    def run() -> None:
        asyncio.set_event_loop(loop)
        started = asyncio.Event()
        task = loop.create_task(mb.serve(settings, started))
        loop.run_until_complete(started.wait())
        ready.set()
        try:
            loop.run_until_complete(task)
        except asyncio.CancelledError:
            pass

    t = threading.Thread(target=run, daemon=True)
    t.start()
    assert ready.wait(5)

    def stop() -> None:
        loop.call_soon_threadsafe(lambda: [task.cancel() for task in asyncio.all_tasks(loop)])
        t.join(5)

    return stop


@pytest.fixture()
def cool_bridge(upstream):
    settings = mb.Settings(socket=upstream.path, port=mb._free_port(), token="p" * 32,
                           defaults={"temperature": 0.2})
    stop = _serve(settings)
    yield settings
    stop()


def _sent_body(upstream) -> tuple[bytes, dict]:
    head, _, body = upstream.seen[0].partition(b"\r\n\r\n")
    return head, json.loads(body)


def test_a_default_temperature_is_added_to_a_request_that_sets_none(cool_bridge, upstream):
    body = json.dumps({"model": "m", "messages": [{"role": "user", "content": "hi"}]}).encode()
    assert ask(cool_bridge.port, request(cool_bridge.token, body)).startswith(b"HTTP/1.1 200")
    head, sent = _sent_body(upstream)
    assert sent["temperature"] == 0.2 and sent["messages"][0]["content"] == "hi"
    lengths = [l for l in head.split(b"\r\n") if l.lower().startswith(b"content-length:")]
    assert len(lengths) == 1                       # one length, and it is the new body's
    assert int(lengths[0].split(b":")[1]) == len(upstream.seen[0].partition(b"\r\n\r\n")[2])
    assert cool_bridge.token.encode() not in upstream.seen[0]


def test_a_request_that_sets_its_own_temperature_keeps_it(cool_bridge, upstream):
    body = json.dumps({"model": "m", "messages": [], "temperature": 0.9}).encode()
    ask(cool_bridge.port, request(cool_bridge.token, body))
    assert _sent_body(upstream)[1]["temperature"] == 0.9


def test_bytes_after_a_rewritten_request_do_not_reach_the_model(cool_bridge, upstream):
    second = b"GET /pause HTTP/1.1\r\nHost: x\r\n\r\n"
    ask(cool_bridge.port, request(cool_bridge.token, b'{"messages": []}', extra=second))
    assert b"/pause" not in upstream.seen[0]


def test_a_body_that_is_not_json_is_passed_on_as_it_came(cool_bridge, upstream):
    ask(cool_bridge.port, request(cool_bridge.token, b"not json"))
    assert upstream.seen[0].endswith(b"not json")


def test_without_defaults_the_request_is_not_touched(bridge, upstream):
    assert bridge.defaults == {}
    ask(bridge.port, request(bridge.token))
    assert upstream.seen[0].endswith(b'{"a":1}')


@pytest.mark.parametrize("bad", [{"temperature": 3}, {"temperature": "low"}, {"seed": 1},
                                 {"temperature": True}, ["temperature"]])
def test_a_default_that_is_unknown_or_out_of_range_is_an_error(bad):
    with pytest.raises(ValueError):
        mb.clean_defaults(bad)
