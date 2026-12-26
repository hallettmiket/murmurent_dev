"""
Purpose: Guard ``murmurent local-model setup`` with no file: what it refuses,
         what it asks, and that only the right model file is ever used.
Author:  Mike Hallett (with Claude Code)
Date:    2026-12-26
Input:   A small stand-in model file on a local web server; stand-in programs.
Output:  pytest assertions
"""

from __future__ import annotations

import hashlib
import http.server
import sys
import threading
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from click.testing import CliRunner

from murmurent.cli import cli
from murmurent.core import launcher as L
from murmurent.core import local_model as M
from murmurent.core import model_install as I

sys.path.insert(0, str(Path(__file__).parent))
from test_ask_and_local_model import here  # noqa: F401  (a fixture)

BODY = bytes(range(256)) * 400


@pytest.fixture
def web(here, monkeypatch):  # noqa: F811
    """A web server that can carry on a download, and a Mac with room."""
    state = SimpleNamespace(body=BODY, ranges=[], cut=0)

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a): pass

        def do_GET(self):
            asked = self.headers.get("Range")
            state.ranges.append(asked)
            start = int(asked.removeprefix("bytes=").split("-")[0]) if asked else 0
            body = state.body[start:]
            self.send_response(206 if asked else 200)
            if asked:
                self.send_header("Content-Range", f"bytes {start}-{len(state.body) - 1}/{len(state.body)}")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body[:state.cut] if state.cut else body)

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    known = replace(I.INKLING, url=f"http://127.0.0.1:{server.server_port}/m.gguf", size=len(BODY),
                    sha256=hashlib.sha256(BODY).hexdigest())
    monkeypatch.setattr(I, "INKLING", known)
    monkeypatch.setattr(I, "SPARE", 0)
    monkeypatch.setattr(I, "memory", lambda: 64 * I.GIB)
    monkeypatch.setattr(I.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(I.platform, "machine", lambda: "arm64")
    monkeypatch.setattr(L, "create_local_model", lambda: None)
    monkeypatch.setattr(L, "where_to_find_local_model", lambda _res: "icon made")
    state.target = here.home / "models" / "inkling_2_mini" / known.file
    state.part = Path(str(state.target) + ".part")
    yield state
    server.shutdown()
    server.server_close()


def _run(here, *args, **kw):  # noqa: F811
    return CliRunner().invoke(cli, ["local-model", "setup", "--port", str(here.port), *args], **kw)


def test_one_command_does_everything(here, web) -> None:  # noqa: F811
    res = _run(here, input="y\n")
    assert res.exit_code == 0, res.output
    assert "Go ahead?" in res.output and "huggingface.co" in res.output and "It runs." in res.output
    assert "icon made" in res.output
    assert web.target.read_bytes() == BODY and not web.part.exists()
    assert M.load().file == str(web.target.resolve()) and M.load().alias == "inkling-2-mini"
    assert not M.serving_now(M.load())      # it was stopped again


def test_no_means_nothing_is_changed(here, web) -> None:  # noqa: F811
    res = _run(here, input="n\n")
    assert res.exit_code == 1
    assert not web.target.parent.exists() and M.load() is None and web.ranges == []


def test_a_second_run_downloads_nothing(here, web) -> None:  # noqa: F811
    assert _run(here, "--yes").exit_code == 0
    web.ranges.clear()
    res = _run(here)                        # nothing to ask about either
    assert res.exit_code == 0 and web.ranges == [] and "Go ahead?" not in res.output


def test_a_stopped_download_is_carried_on(here, web) -> None:  # noqa: F811
    web.part.parent.mkdir(parents=True)
    web.part.write_bytes(BODY[:5000])
    res = _run(here, "--yes")
    assert res.exit_code == 0, res.output
    assert web.ranges == ["bytes=5000-"] and web.target.read_bytes() == BODY


def test_a_finished_download_that_was_not_checked_is_checked(here, web) -> None:  # noqa: F811
    web.part.parent.mkdir(parents=True)
    web.part.write_bytes(BODY)
    assert _run(here, "--yes").exit_code == 0
    assert web.ranges == [] and web.target.read_bytes() == BODY


def test_a_changed_file_is_never_used(here, web) -> None:  # noqa: F811
    web.body = b"x" + BODY[1:]
    res = _run(here, "--yes")
    assert res.exit_code == 1 and "not the one murmurent knows" in res.output
    assert not web.target.exists() and not web.part.exists() and M.load() is None


def test_a_file_already_there_but_wrong_is_left_alone(here, web) -> None:  # noqa: F811
    web.target.parent.mkdir(parents=True)
    web.target.write_text("something of yours")
    res = _run(here, "--yes")
    assert res.exit_code == 1 and "not the complete model file" in res.output
    assert web.target.read_text() == "something of yours" and web.ranges == []


def test_a_web_address_that_fails_says_run_it_again(here, web, monkeypatch) -> None:  # noqa: F811
    monkeypatch.setattr(I, "INKLING", replace(I.INKLING, url="http://127.0.0.1:9/m.gguf"))
    monkeypatch.setattr(I.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=7))
    res = _run(here, "--yes")
    assert res.exit_code == 1 and "Run the same command again" in res.output and M.load() is None


def test_two_downloads_at_once(here, web) -> None:  # noqa: F811
    web.target.parent.mkdir(parents=True)
    with I._alone(web.target.parent), pytest.raises(M.LocalModelError, match="another window"):
        I.download(I.INKLING, web.target, lambda _t: None)


@pytest.mark.parametrize("system,chip,gib,why", [
    ("Windows", "AMD64", 64, "Windows"), ("Darwin", "x86_64", 64, "Intel"), ("Darwin", "arm64", 16, "16 GB of memory")])
def test_a_computer_that_cannot_run_it(here, web, monkeypatch, system, chip, gib, why) -> None:  # noqa: F811
    monkeypatch.setattr(I.platform, "system", lambda: system)
    monkeypatch.setattr(I.platform, "machine", lambda: chip)
    monkeypatch.setattr(I, "memory", lambda: gib * I.GIB)
    res = _run(here, "--yes")
    assert res.exit_code == 1 and why in res.output and web.ranges == []


def test_less_memory_than_was_tried_is_said(here, web, monkeypatch) -> None:  # noqa: F811
    monkeypatch.setattr(I, "memory", lambda: 24 * I.GIB)
    res = _run(here, "--yes")
    assert res.exit_code == 0 and "has 24 GB of memory" in res.output


def test_a_full_disk(here, web, monkeypatch) -> None:  # noqa: F811
    monkeypatch.setattr(I.shutil, "disk_usage", lambda _p: SimpleNamespace(free=10))
    res = _run(here, "--yes")
    assert res.exit_code == 1 and "Make room" in res.output and web.ranges == []


def test_missing_programs_are_installed(here, web, monkeypatch) -> None:  # noqa: F811
    parked = here.tmp / "parked"
    (here.bin / "opencode").rename(parked)
    brew = here.bin / "brew"
    brew.write_text(f'#!/bin/sh\necho "$@" > {here.tmp}/brewed\nmv {parked} {here.bin}/opencode\n')
    brew.chmod(0o755)
    monkeypatch.setenv("PATH", f"{here.bin}:/usr/bin:/bin")
    res = _run(here, input="y\n")
    assert res.exit_code == 0, res.output
    assert "install opencode with Homebrew" in res.output
    assert (here.tmp / "brewed").read_text().strip() == "install opencode"
    assert M.load().opencode == str(here.bin / "opencode")


def test_no_homebrew(here, web, monkeypatch) -> None:  # noqa: F811
    (here.bin / "opencode").unlink()
    monkeypatch.setenv("PATH", f"{here.bin}:/usr/bin:/bin")
    monkeypatch.setattr(I, "find_brew", lambda: None)
    res = _run(here, "--yes")
    assert res.exit_code == 1 and "https://brew.sh" in res.output and web.ranges == []


def test_another_model_set_up_here_is_kept(here, web) -> None:  # noqa: F811
    mine = here.tmp / "Other-Model-Q4_K_M.gguf"
    mine.write_text("weights")
    assert _run(here, "--file", str(mine), "--name", "mine").exit_code == 0
    res = _run(here)
    assert res.exit_code == 0, res.output
    assert "--inkling" in res.output and web.ranges == []
    assert (M.load().file, M.load().alias) == (str(mine.resolve()), "mine")
    res = _run(here, "--inkling", input="y\n")
    assert res.exit_code == 0 and "in place of mine" in res.output
    assert M.load().alias == "inkling-2-mini"


def test_a_later_run_keeps_the_port_and_the_name(here, web) -> None:  # noqa: F811
    assert _run(here, "--yes", "--name", "ink").exit_code == 0
    res = CliRunner().invoke(cli, ["local-model", "setup"])
    assert res.exit_code == 0, res.output
    assert (M.load().port, M.load().alias) == (here.port, "ink")


def test_file_and_inkling_together(here, web) -> None:  # noqa: F811
    assert _run(here, "--inkling", "--file", "x.gguf").exit_code == 2


def test_the_download_is_pinned() -> None:
    assert "/resolve/main/" not in I.INKLING.url and len(I.INKLING.sha256) == 64
