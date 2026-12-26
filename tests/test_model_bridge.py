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
import time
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

    def __init__(self, model: str = "qwen-test") -> None:
        self.models = {"object": "list", "data": [{"id": model, "max_model_len": 131072}]}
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
            payload = json.dumps(self.models if b"/v1/models" in head else {"ok": True}).encode()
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
    assert f"const BRIDGE = {json.dumps(str(mb.settings_path(home)))}" in plugin and "__MURMURENT" not in plugin
    assert '"model.request"' in plugin      # the connector is checked before every request, not once
    assert any("never protected" in w for w in report.warnings)


def test_install_with_a_model_server_that_does_not_answer(commons, tmp_path):
    home = tmp_path / "home"
    report = OpenCodeProfile().install(home, commons, model_socket=str(tmp_path / "none.sock"))
    data = json.loads((home / ".config" / "opencode" / "opencode.json").read_text())
    assert "providers" not in data and "model" not in data
    assert any(s.startswith("model:") and "did not answer" in s for s in report.skipped)
    assert mb.load(home) is None
    # No connector was set up, so the plugin must not look for one: it stops
    # OpenCode when the connector cannot be started.
    plugin = (home / ".config" / "opencode" / "plugins" / "murmurent-governance" / "index.js").read_text()
    assert 'const BRIDGE = ""' in plugin


def test_install_without_a_model_leaves_the_connector_off(commons, tmp_path):
    home = tmp_path / "home"
    OpenCodeProfile().install(home, commons)
    plugin = (home / ".config" / "opencode" / "plugins" / "murmurent-governance" / "index.js").read_text()
    assert 'const BRIDGE = ""' in plugin


def test_dry_run_writes_no_pass(upstream, commons, tmp_path):
    home = tmp_path / "home"
    OpenCodeProfile().install(home, commons, dry_run=True, model_socket=upstream.path)
    assert not home.exists() and mb.load(home) is None


# --- the routing table -------------------------------------------------------


def test_an_open_route_on_the_lab_server_never_takes_protected_data(monkeypatch):
    monkeypatch.setattr(rp, "lab_model_here", lambda: False)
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


def test_the_label_does_not_decide_where_the_lab_model_is_installed(monkeypatch):
    """A route that calls the place 'this_computer' on a machine whose OpenCode
    uses a shared server's model reaches that model all the same."""
    monkeypatch.setattr(rp, "lab_model_here", lambda: True)
    harnesses = hp.load_harnesses(env={})
    problems: list[str] = []
    raw = {"harness": "opencode", "model": "qwen", "place": "this_computer",
           "data": ["standard", "protected"]}
    route = rp._route_from("everyday", raw, "models.yaml: everyday", harnesses, problems)
    assert route is not None and route.data == ("standard",)
    assert any("does not take protected data" in p for p in problems)
    assert rp._route_from("p", {**raw, "data": ["clinical"]}, "x", harnesses, []) is None
    # a harness with no open place of its own is not touched by this
    cc = rp._route_from("c", {"harness": "claude_code", "model": "m", "data": ["protected"]}, "x", harnesses, [])
    assert cc is not None and cc.data == ("protected",)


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


# ------------------------------------------------- faults found in review


def test_a_header_hidden_behind_a_bare_newline_is_refused(bridge, upstream):
    raw = (b"POST /v1/chat/completions HTTP/1.1\r\nAuthorization: Bearer " + bridge.token.encode()
           + b"\r\nX-A: b\nTransfer-Encoding: chunked\r\nContent-Length: 2\r\n\r\n{}")
    assert ask(bridge.port, raw).startswith(b"HTTP/1.1 400")
    assert upstream.seen == []


def test_the_upgrade_header_is_not_passed_on(bridge, upstream):
    raw = (b"POST /v1/chat/completions HTTP/1.1\r\nAuthorization: Bearer " + bridge.token.encode()
           + b"\r\nUpgrade: websocket\r\nContent-Length: 2\r\n\r\n{}")
    assert ask(bridge.port, raw).startswith(b"HTTP/1.1 200")
    assert b"pgrade" not in upstream.seen[0]


@pytest.mark.parametrize("body", [b'{"messages": ' + b"[" * 100_000 + b"]" * 100_000 + b"}",
                                  b'{"messages": [], "x": 1e400}'])
def test_a_body_the_connector_cannot_rewrite_goes_on_as_it_came(cool_bridge, upstream, body):
    assert ask(cool_bridge.port, request(cool_bridge.token, body)).startswith(b"HTTP/1.1 200")
    assert upstream.seen[0].endswith(body)


def test_a_client_that_waits_to_be_told_to_send_is_told(cool_bridge, upstream):
    body = b'{"messages": []}'
    head = (b"POST /v1/chat/completions HTTP/1.1\r\nAuthorization: Bearer " + cool_bridge.token.encode()
            + b"\r\nExpect: 100-continue\r\nContent-Length: " + str(len(body)).encode() + b"\r\n\r\n")
    with socket.create_connection((mb.HOST, cool_bridge.port), timeout=5) as s:
        s.sendall(head)
        assert s.recv(64).startswith(b"HTTP/1.1 100 Continue")
        s.sendall(body)
        out = b""
        while chunk := s.recv(65536):
            out += chunk
    assert b"HTTP/1.1 200" in out and b"xpect" not in upstream.seen[0]
    assert json.loads(upstream.seen[0].partition(b"\r\n\r\n")[2])["temperature"] == 0.2


def test_idle_connections_cannot_use_up_the_connector(upstream, monkeypatch):
    monkeypatch.setattr(mb, "MAX_WAITING", 3)
    monkeypatch.setattr(mb, "HEAD_SECONDS", 1.0)
    settings = mb.Settings(socket=upstream.path, port=mb._free_port(), token="p" * 32)
    stop = _serve(settings)
    idle = [socket.create_connection((mb.HOST, settings.port), timeout=5) for _ in range(3)]
    try:
        time.sleep(0.3)
        try:    # full: refused at once, with a 503 or, if the request was still arriving, a closed connection
            assert ask(settings.port, request(settings.token)).startswith(b"HTTP/1.1 503")
        except ConnectionError:
            pass
        assert upstream.seen == []
        time.sleep(1.2)                                                                 # the idle ones are dropped
        assert ask(settings.port, request(settings.token)).startswith(b"HTTP/1.1 200")
    finally:
        for s in idle:
            s.close()
        stop()


def test_a_bad_list_of_models_is_a_plain_reason(tmp_path):
    for answer in (b'{"data": 5}', b'{"data": true}', b'{"data": {"id": "m"}}'):
        u = Upstream()
        u_reply = b"HTTP/1.1 200 OK\r\nContent-Length: " + str(len(answer)).encode() + b"\r\n\r\n" + answer
        u.sock.close()                      # replace the stock upstream with one that sends this answer
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        path = str(u.dir / "bad.sock")
        srv.bind(path)
        srv.listen(1)

        def once(srv=srv, reply=u_reply) -> None:
            conn, _ = srv.accept()
            conn.recv(65536)
            conn.sendall(reply)
            conn.close()
        threading.Thread(target=once, daemon=True).start()
        with pytest.raises(mb.BridgeError):
            mb.served_models(socket_path=path)
        srv.close()
        shutil.rmtree(u.dir, ignore_errors=True)


def test_wrap_with_a_command_that_does_not_exist_gives_a_plain_reason(upstream, tmp_path):
    f = tmp_path / "bridge.json"
    f.write_text(json.dumps({"socket": upstream.path, "port": mb._free_port(), "token": "t" * 32}))
    with pytest.raises(mb.BridgeError, match="could not run"):
        mb.wrap(f, ["/no/such/program"])


def test_only_the_background_connector_counts_as_the_connector(monkeypatch):
    py = "/a/very/long/path/" + "x" * 90 + "/bin/python"       # longer than the 80 columns ps cuts at
    cases = {
        (py, "-P", "-m", "murmurent.core.model_bridge"): True,
        (py, "-m", "murmurent.core.model_bridge"): True,
        (py, "/src/murmurent/core/model_bridge.py"): True,
        (py, "-P", "/case/box/model_bridge.py", "--wrap", "/case/box/bridge.json", "--", "opencode"): False,
        (py, "-P", "-m", "murmurent.core.model_bridge", "--ensure"): False,
        (py, "-c", "open('notes_on_murmurent.core.model_bridge.txt')"): False,
        ("vim", "murmurent.core.model_bridge"): False,
        (): False,
    }
    for words, expected in cases.items():
        monkeypatch.setattr(mb, "_command_line", lambda pid, words=words: list(words))
        assert mb._is_bridge(1234) is expected, words


def test_the_command_line_is_read_whole_and_only_for_this_account():
    words = mb._command_line(os.getpid())
    assert words and "pytest" in " ".join(words)
    if Path("/proc/1").is_dir() and os.getuid() != 0:
        assert mb._command_line(1) == []        # another account's process is never ours to stop


def test_the_process_number_is_recorded_only_once_the_port_is_held(upstream, tmp_path, monkeypatch):
    monkeypatch.setenv("MURMURENT_HOME", str(tmp_path / ".murmurent"))
    settings = mb.configure(upstream.path)
    holder = socket.socket()
    holder.bind((mb.HOST, settings.port))       # another program has the port
    holder.listen(1)
    try:
        assert mb.main([]) == 1
        assert not mb.pid_path().exists()       # so a real connector's record is never overwritten
    finally:
        holder.close()


def test_the_pass_is_never_written_into_a_file_someone_else_made(upstream, tmp_path):
    home = tmp_path
    (home / ".murmurent").mkdir()
    planted = home / ".murmurent" / (mb.SETTINGS_NAME + ".new")
    planted.write_text("")
    os.chmod(planted, 0o644)                    # a leftover under the old temporary name, open to others
    settings = mb.configure(upstream.path, home)
    assert planted.read_text() == ""            # the pass did not go into it
    assert stat.S_IMODE(mb.settings_path(home).stat().st_mode) == 0o600
    assert settings.token in mb.settings_path(home).read_text()
    assert [p.name for p in (home / ".murmurent").iterdir() if p.name.startswith(".")] == []   # no temporary file left


# ------------------------------------------------- the second review


def test_a_busy_connector_is_not_mistaken_for_another_program(upstream, monkeypatch):
    monkeypatch.setattr(mb, "MAX_WAITING", 2)
    monkeypatch.setattr(mb, "HEAD_SECONDS", 30.0)
    settings = mb.Settings(socket=upstream.path, port=mb._free_port(), token="p" * 32)
    stop = _serve(settings)
    idle = [socket.create_connection((mb.HOST, settings.port), timeout=5) for _ in range(2)]
    try:
        time.sleep(0.3)
        assert mb.state(settings) == "busy"
        for s in idle:
            s.close()
        time.sleep(0.3)
        assert mb.state(settings) == "ours"
    finally:
        stop()
    assert mb.state(settings) == "down"


def test_another_program_on_the_port_is_told_apart(upstream):
    port = mb._free_port()
    squatter = socket.socket()
    squatter.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    squatter.bind((mb.HOST, port))
    squatter.listen(1)

    def answer() -> None:
        conn, _ = squatter.accept()
        conn.recv(65536)
        conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 13\r\n\r\n{\"proof\":\"x\"}")
        conn.close()
    threading.Thread(target=answer, daemon=True).start()
    try:
        assert mb.state(mb.Settings(socket=upstream.path, port=port, token="p" * 32)) == "other"
    finally:
        squatter.close()


def test_settings_that_other_accounts_can_read_are_not_used(upstream, tmp_path):
    mb.configure(upstream.path, tmp_path)
    assert mb.load(tmp_path) is not None
    os.chmod(mb.settings_path(tmp_path), 0o640)
    assert mb.load(tmp_path) is None
    fresh = tmp_path / "new_home"
    mb.configure(upstream.path, fresh)
    assert stat.S_IMODE((fresh / ".murmurent").stat().st_mode) == 0o700      # made private when murmurent makes it


def test_a_file_viewer_on_the_connectors_source_is_not_the_connector(monkeypatch):
    for words, expected in {("less", "model_bridge.py"): False, ("/usr/bin/python3.12", "model_bridge.py"): True,
                            ("pytest", "-q", "tests/model_bridge.py"): False}.items():
        monkeypatch.setattr(mb, "_command_line", lambda pid, words=words: list(words))
        assert mb._is_bridge(1) is expected, words


def test_the_plugin_ties_its_check_to_the_address_opencode_uses():
    js = (Path(mb.__file__).with_name("opencode_plugin.js")).read_text()
    assert "event.baseURL" in js and '"busy"' in js and "NO_PROXY" in js and "statSync" in js


@pytest.mark.parametrize("model,file_text,settings,expected", [
    ({"socket": "/srv/m.sock"}, "x: 1\n", False, True),
    ({"url": "http://127.0.0.1:8181"}, "x: 1\n", False, False),
    ({"url": "http://localhost:8181/v1"}, "x: 1\n", False, False),
    ({"url": "http://gpu-server.example:8000/v1"}, "x: 1\n", False, True),     # a shared server by its address
    ({}, "x: 1\n", True, True),                                                # a connector is set up here
    ({}, "- not\n- a mapping\n", False, True),                                 # a machine file that does not read
    ({}, "x: [unclosed\n", False, True),
    ({}, None, False, False),                                                   # no machine file at all
])
def test_where_the_lab_model_may_be(monkeypatch, tmp_path, model, file_text, settings, expected):
    from murmurent.core import repo
    machine = tmp_path / "machine.yaml"
    if file_text is not None:
        machine.write_text(file_text)
    monkeypatch.setattr(repo, "MACHINE_SETTINGS_FILE", machine)
    monkeypatch.setattr(mb, "machine_model", lambda: model)
    present = tmp_path / "bridge.json"
    if settings:
        present.write_text("{}")
    monkeypatch.setattr(mb, "settings_path", lambda home=None: present)
    assert rp.lab_model_here() is expected


# ---------------------------------------------------------------------------
# Several model servers, each at its own socket
# ---------------------------------------------------------------------------


@pytest.fixture()
def second():
    u = Upstream("muse-test")
    yield u
    u.close()


@pytest.fixture()
def two_way(upstream, second):
    settings = mb.Settings(socket=upstream.path, port=mb._free_port(), token="p" * 32,
                           routes={"qwen-test": upstream.path, "muse-test": second.path})
    stop = _serve(settings)
    yield settings
    stop()


def _chat(model: str) -> bytes:
    return json.dumps({"model": model, "messages": [{"role": "user", "content": "hi"}]}).encode()


def test_each_request_goes_to_the_socket_of_the_model_it_names(two_way, upstream, second):
    assert b"200 OK" in ask(two_way.port, request(two_way.token, _chat("muse-test")))
    assert len(second.seen) == 1 and not upstream.seen
    assert json.loads(second.seen[0].partition(b"\r\n\r\n")[2])["model"] == "muse-test"
    assert b"Bearer" not in second.seen[0]           # the pass stops at the connector, as with one socket
    assert b"200 OK" in ask(two_way.port, request(two_way.token, _chat("qwen-test")))
    assert len(upstream.seen) == 1 and len(second.seen) == 1


def test_a_model_the_connector_does_not_know_reaches_no_server(two_way, upstream, second):
    out = ask(two_way.port, request(two_way.token, _chat("someone-elses-model")))
    assert out.startswith(b"HTTP/1.1 404") and b"muse-test" in out and b"qwen-test" in out
    assert not upstream.seen and not second.seen


@pytest.mark.parametrize("name", ["../../etc/passwd", "/tmp/evil.sock", "", "muse-test\x00", "MUSE-TEST"])
def test_a_request_cannot_name_a_socket_only_a_model_on_the_list(two_way, upstream, second, name):
    out = ask(two_way.port, request(two_way.token, _chat(name)))
    if name == "":                    # names no model: the first socket, as a request with none does
        assert b"200 OK" in out and len(upstream.seen) == 1 and not second.seen
    else:
        assert out.startswith(b"HTTP/1.1 404") and not upstream.seen and not second.seen


def test_without_the_pass_nothing_is_routed_anywhere(two_way, upstream, second):
    out = ask(two_way.port, request("wrong" * 8, _chat("muse-test")))
    assert out.startswith(b"HTTP/1.1 401") and not upstream.seen and not second.seen


def test_a_body_that_names_no_model_goes_to_the_first_socket(two_way, upstream, second):
    for body in (b"not json", b"[1,2]", b'{"model": 7}', b'{"a": 1}'):
        assert b"200 OK" in ask(two_way.port, request(two_way.token, body))
    assert len(upstream.seen) == 4 and not second.seen
    assert upstream.seen[0].endswith(b"not json")    # and it goes on as it came


def test_bytes_after_a_routed_request_do_not_reach_either_server(two_way, upstream, second):
    ask(two_way.port, request(two_way.token, _chat("muse-test"), extra=b"GET /pause HTTP/1.1\r\n\r\n"))
    assert b"/pause" not in second.seen[0] and not upstream.seen


def test_a_request_too_large_to_read_is_refused_not_guessed(two_way, upstream, second, monkeypatch):
    monkeypatch.setattr(mb, "DEFAULTS_MAX_BODY", 64)
    out = ask(two_way.port, request(two_way.token, _chat("muse-test") + b" " * 200))
    assert out.startswith(b"HTTP/1.1 413") and not upstream.seen and not second.seen


def test_the_list_of_models_is_every_routed_model(two_way, upstream, second):
    raw = (b"GET /v1/models HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer " + two_way.token.encode() + b"\r\n\r\n")
    out = ask(two_way.port, raw)
    ids = [m["id"] for m in json.loads(out.partition(b"\r\n\r\n")[2])["data"]]
    assert ids == ["qwen-test", "muse-test"]
    second.close()                                   # one server down: the other is still listed
    out = ask(two_way.port, raw)
    assert [m["id"] for m in json.loads(out.partition(b"\r\n\r\n")[2])["data"]] == ["qwen-test"]


def test_the_list_of_models_needs_the_pass(two_way):
    out = ask(two_way.port, b"GET /v1/models HTTP/1.1\r\nHost: x\r\n\r\n")
    assert out.startswith(b"HTTP/1.1 401")


def test_one_socket_still_passes_requests_on_unread(bridge, upstream):
    assert bridge.routes == {}
    body = b'{"model": "anything-at-all", "x": 1}'
    assert b"200 OK" in ask(bridge.port, request(bridge.token, body))
    assert upstream.seen[0].endswith(body)


def test_a_default_temperature_is_added_to_a_routed_request(upstream, second):
    settings = mb.Settings(socket=upstream.path, port=mb._free_port(), token="p" * 32,
                           defaults={"temperature": 0.2},
                           routes={"qwen-test": upstream.path, "muse-test": second.path})
    stop = _serve(settings)
    try:
        ask(settings.port, request(settings.token, _chat("muse-test")))
    finally:
        stop()
    sent = json.loads(second.seen[0].partition(b"\r\n\r\n")[2])
    assert sent["temperature"] == 0.2 and sent["model"] == "muse-test"


@pytest.mark.parametrize("bad", [
    {"m": "relative.sock"}, {"m": 3}, {"": "/tmp/a.sock"}, ["/tmp/a.sock"], {"m": "/tmp/a\x00.sock"},
    {f"m{i}": "/tmp/a.sock" for i in range(mb.MAX_ROUTES + 1)},
])
def test_routes_that_do_not_read_are_refused(bad, upstream, tmp_path):
    with pytest.raises(ValueError):
        mb.clean_routes(bad)
    settings = mb.configure(upstream.path, tmp_path)
    path = mb.settings_path(tmp_path)
    raw = json.loads(path.read_text())
    raw["routes"] = bad
    path.write_text(json.dumps(raw))
    assert mb.load(tmp_path) is None and settings.routes == {}   # a file that does not read is not half used


def test_install_with_two_sockets_writes_every_model_and_the_routes(upstream, second, commons, tmp_path):
    home = tmp_path / "home"
    report = OpenCodeProfile().install(home, commons, model_socket=[upstream.path, second.path])
    data = json.loads((home / ".config" / "opencode" / "opencode.json").read_text())
    settings = mb.load(home)
    assert settings.socket == upstream.path
    assert settings.routes == {"qwen-test": upstream.path, "muse-test": second.path}
    lab = data["providers"][PROVIDER]
    assert list(lab["models"]) == ["qwen-test", "muse-test"]
    assert lab["settings"]["baseURL"] == settings.base_url           # one connector, one pass, for both
    assert data["model"] == f"{PROVIDER}/qwen-test"                   # the first socket's model opens
    assert any("muse-test at " + second.path in n for n in report.notes)
    assert any("never protected" in w for w in report.warnings)


def test_install_with_one_socket_records_no_routes(upstream, commons, tmp_path):
    home = tmp_path / "home"
    OpenCodeProfile().install(home, commons, model_socket=(upstream.path, upstream.path))   # given twice
    assert mb.load(home).routes == {}


def test_two_sockets_that_offer_the_same_model_are_refused(upstream, commons, tmp_path):
    twin = Upstream("qwen-test")
    try:
        home = tmp_path / "home"
        report = OpenCodeProfile().install(home, commons, model_socket=[upstream.path, twin.path])
    finally:
        twin.close()
    assert mb.load(home) is None
    assert any("offered at both" in s for s in report.skipped)
    assert PROVIDER not in json.loads((home / ".config" / "opencode" / "opencode.json").read_text()).get("providers", {})


def test_one_socket_that_does_not_answer_leaves_the_model_setting_alone(upstream, commons, tmp_path):
    home = tmp_path / "home"
    report = OpenCodeProfile().install(home, commons, model_socket=[upstream.path, "/tmp/mb-none/x.sock"])
    assert mb.load(home) is None
    assert any("did not answer" in s and "left as it was" in s for s in report.skipped)


def test_changing_the_routes_keeps_the_port_and_the_pass(upstream, second, tmp_path):
    one = mb.configure(upstream.path, tmp_path)
    two = mb.configure(upstream.path, tmp_path, routes={"qwen-test": upstream.path, "muse-test": second.path})
    assert (two.port, two.token) == (one.port, one.token) and two.routes
    back = mb.configure(upstream.path, tmp_path)
    assert (back.port, back.token) == (one.port, one.token) and back.routes == {}


def test_the_machine_remembers_every_socket(tmp_path, monkeypatch):
    from murmurent.core import repo

    monkeypatch.setattr(repo, "MACHINE_SETTINGS_FILE", tmp_path / "machine.yaml")
    assert mb.machine_sockets() == []
    mb.set_machine_model({"socket": "/a.sock"})
    assert mb.machine_sockets() == ["/a.sock"]
    mb.set_machine_model({"socket": "/a.sock", "sockets": ["/a.sock", "/b.sock"]})
    assert mb.machine_sockets() == ["/a.sock", "/b.sock"] and mb.machine_model() == {"socket": "/a.sock"}
    mb.set_machine_model({"url": "http://127.0.0.1:8000"})
    assert mb.machine_sockets() == []


def test_routes_changed_under_a_connector_that_cannot_be_stopped_get_a_new_port_and_pass(
        upstream, second, tmp_path, monkeypatch):
    one = mb.configure(upstream.path, tmp_path, routes={"qwen-test": upstream.path, "muse-test": second.path})
    stop = _serve(one)                               # running, with no pid file: stop() cannot reach it
    try:
        two = mb.configure(upstream.path, tmp_path, routes={"qwen-test": upstream.path})
    finally:
        stop()
    assert two.port != one.port and two.token != one.token and two.routes == {"qwen-test": upstream.path}


def test_a_list_of_models_nested_too_deep_is_a_plain_reason(upstream, monkeypatch):
    def too_deep(_text):
        raise RecursionError

    monkeypatch.setattr(mb.json, "loads", too_deep)
    with pytest.raises(mb.BridgeError, match="did not read as JSON"):
        mb.served_models(socket_path=upstream.path)
