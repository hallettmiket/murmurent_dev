"""
Purpose: The one opening in the sealed box of an Antigravity graded case: a
         small web proxy that connects to a short list of Google's addresses
         and to nothing else. It has two halves in this one file, which uses
         only Python's own library because the second half is copied into the
         box. The *door* runs outside the box and decides; the *relay* runs
         inside it and only carries bytes to the door's socket.
Author:  Mike Hallett (with Claude Code)
Date:    2026-12-24
Input:   The door: the host names it may connect to. The relay: the door's
         socket and the command to run.
Output:  The door: a Unix socket, and a list of the hosts asked for. The
         relay: the command's own output and exit code.

What is carried is encrypted from Antigravity to Google, so the door sees the
host asked for and never what is said.
"""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

HEAD_LIMIT = 16_384             # bytes of a request's first lines
HEAD_SECONDS = 30.0             # a connection that asks for nothing is closed
MAX_CONNECTIONS = 64
CHUNK = 65_536
_CONNECT = re.compile(rb"^CONNECT ([A-Za-z0-9.-]{1,253}):(\d{1,5}) HTTP/1\.[01]$")


def _answer(status: int, reason: str) -> bytes:
    return f"HTTP/1.1 {status} {reason}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".encode()


async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while True:
            data = await reader.read(CHUNK)
            if not data:
                break
            writer.write(data)
            await writer.drain()
        if writer.can_write_eof():
            writer.write_eof()
    except (OSError, RuntimeError):
        writer.close()


async def _join(a: tuple[asyncio.StreamReader, asyncio.StreamWriter],
                b: tuple[asyncio.StreamReader, asyncio.StreamWriter]) -> None:
    try:
        await asyncio.gather(_pipe(a[0], b[1]), _pipe(b[0], a[1]))
    finally:
        for writer in (a[1], b[1]):
            writer.close()


class Door:
    """``with Door(hosts) as door:`` listens at ``door.socket`` until the end
    of the block. Only ``CONNECT <host>:443`` for a host in ``hosts``, spelled
    exactly, is answered; every other request is refused."""

    def __init__(self, hosts: tuple[str, ...]) -> None:
        self.hosts = frozenset(h.lower() for h in hosts)
        self.asked: list[tuple[str, bool]] = []     # (host:port, let through)
        self._dir: Path | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._error: BaseException | None = None
        self._open = 0
        self._tasks: set[asyncio.Task[None]] = set()    # held, or Python may drop a quiet connection

    @property
    def socket(self) -> Path:
        if self._dir is None:
            raise RuntimeError("the door is not open")
        return self._dir / "door.sock"

    async def _connect(self, host: str, port: int) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        return await asyncio.wait_for(asyncio.open_connection(host, port), HEAD_SECONDS)

    def _accept(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        task = asyncio.ensure_future(self._handle(reader, writer))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if self._open >= MAX_CONNECTIONS:
            writer.write(_answer(503, "Too many connections"))
            writer.close()
            return
        self._open += 1
        try:
            try:
                head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), HEAD_SECONDS)
            except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, asyncio.TimeoutError, OSError):
                return
            match = _CONNECT.match(head.split(b"\r\n", 1)[0])
            if match is None:
                self.asked.append(("(not a CONNECT request)", False))
                writer.write(_answer(405, "Only CONNECT"))
                await writer.drain()
                return
            host, port = match.group(1).decode().lower(), int(match.group(2))
            ok = port == 443 and host in self.hosts
            self.asked.append((f"{host}:{port}", ok))
            if not ok:
                writer.write(_answer(403, "Not on the list"))
                await writer.drain()
                return
            try:
                far = await self._connect(host, port)
            except (OSError, asyncio.TimeoutError):
                writer.write(_answer(502, "Could not connect"))
                await writer.drain()
                return
            writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
            await writer.drain()
            await _join((reader, writer), far)
        except OSError:
            pass
        finally:
            self._open -= 1
            writer.close()

    def _run(self) -> None:
        async def main() -> None:
            self._loop = asyncio.get_running_loop()
            self._stop = asyncio.Event()
            server = await asyncio.start_unix_server(self._accept, path=str(self.socket), limit=HEAD_LIMIT)
            os.chmod(self.socket, 0o600)
            self._ready.set()
            await self._stop.wait()
            server.close()
            for task in list(self._tasks):          # whatever is still talking
                task.cancel()
            await asyncio.gather(*self._tasks, return_exceptions=True)
        try:
            asyncio.run(main())
        except BaseException as exc:  # noqa: BLE001 - handed to the thread that waits
            self._error = exc
        finally:
            self._ready.set()

    def __enter__(self) -> "Door":
        self._dir = Path(tempfile.mkdtemp(prefix="agent_eval_door_"))     # this account's alone (0700)
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        self._ready.wait(10)
        if self._error is not None or self._loop is None:
            self.__exit__()
            raise RuntimeError(f"the door to Google could not be opened: {self._error}")
        return self

    def __exit__(self, *_exc: object) -> None:
        if self._loop is not None and self._thread is not None and self._thread.is_alive():
            try:
                self._loop.call_soon_threadsafe(self._stop.set)
            except RuntimeError:
                pass
            self._thread.join(10)
        if self._dir is not None:
            shutil.rmtree(self._dir, ignore_errors=True)


def relay(socket_path: str, command: list[str]) -> int:
    """Inside the box: listen on the box's own loopback address, carry each
    connection to the door's socket, and run ``command`` told to use it."""
    port: list[int] = []
    ready = threading.Event()

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            door = await asyncio.open_unix_connection(socket_path)
        except OSError:
            writer.close()
            return
        await _join((reader, writer), door)

    def run() -> None:
        async def main() -> None:
            server = await asyncio.start_server(handle, "127.0.0.1", 0)
            port.append(server.sockets[0].getsockname()[1])
            ready.set()
            await server.serve_forever()
        asyncio.run(main())

    threading.Thread(target=run, daemon=True).start()
    if not ready.wait(10):
        print("the relay to the door did not start", file=sys.stderr)
        return 1
    env = dict(os.environ)
    for name in ("HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy"):
        env[name] = f"http://127.0.0.1:{port[0]}"
    for name in ("NO_PROXY", "no_proxy"):
        env[name] = "127.0.0.1,localhost"
    return subprocess.run(command, env=env, check=False).returncode


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) >= 4 and args[0] == "--relay" and args[2] == "--":
        code = relay(args[1], args[3:])
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(code)      # connections still open are dropped here, without a word on the session's output
    print("usage: agent_eval_door.py --relay <socket> -- <command> ...", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
