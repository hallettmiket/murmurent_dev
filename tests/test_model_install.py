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
import subprocess
import sys
import threading
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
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
    state = SimpleNamespace(body=BODY, ranges=[], cut=0, mode="", wake=threading.Event())

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a): pass

        def do_GET(self):
            asked = self.headers.get("Range")
            state.ranges.append(asked)
            if state.mode == "page":        # a network's sign-in page, whatever was asked for
                page = b"<html>sign in to the wifi</html>"
                self.send_response(200)
                self.send_header("Content-Length", str(len(page)))
                self.end_headers()
                self.wfile.write(page)
                return
            start = int(asked.removeprefix("bytes=").split("-")[0]) if asked else 0
            body = state.body[start:start + 40_000] if state.mode == "pieces" else state.body[start:]
            self.send_response(206 if asked else 200)
            if asked:
                self.send_header("Content-Range", f"bytes {start}-{len(state.body) - 1}/{len(state.body)}")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body[:state.cut] if state.cut else body)
            if state.mode == "silent":
                self.wfile.flush()
                state.wake.wait(20)

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    known = replace(I.INKLING, url=f"http://127.0.0.1:{server.server_port}/m.gguf", size=len(BODY),
                    sha256=hashlib.sha256(BODY).hexdigest())
    monkeypatch.setattr(I, "INKLING", known)
    monkeypatch.setattr(I, "SPARE", 0)
    monkeypatch.setattr(I, "PAUSE", 0)
    monkeypatch.setattr(I, "STALL", 1)
    monkeypatch.setattr(I, "memory", lambda: 64 * I.GIB)
    monkeypatch.setattr(I.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(I.platform, "machine", lambda: "arm64")
    monkeypatch.setattr(L, "create_local_model", lambda: None)
    monkeypatch.setattr(L, "where_to_find_local_model", lambda _res: "icon made")
    state.target = here.home / "models" / "inkling_2_mini" / known.file
    state.part = Path(str(state.target) + ".part")
    yield state
    state.wake.set()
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
    monkeypatch.setattr(I.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=7, stdout="", stderr=""))
    res = _run(here, "--yes")
    assert res.exit_code == 1 and "Run the same command again" in res.output and M.load() is None


def test_two_downloads_at_once(here, web) -> None:  # noqa: F811
    web.target.parent.mkdir(parents=True)
    with I._alone(web.target.parent), pytest.raises(M.LocalModelError, match="another download"):
        I.download(I.INKLING, web.target, lambda _t: None)


@pytest.mark.parametrize("system,chip,gib,why", [
    ("Windows", "AMD64", 64, "Windows"), ("Darwin", "x86_64", 64, "Intel"), ("Darwin", "arm64", 16, "16 GB of memory")])
def test_a_computer_that_cannot_run_it(here, web, monkeypatch, system, chip, gib, why) -> None:  # noqa: F811
    monkeypatch.setattr(I.platform, "system", lambda: system)
    monkeypatch.setattr(I.platform, "machine", lambda: chip)
    monkeypatch.setattr(I, "apple_chip", lambda: False)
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


def test_the_former_file_is_kept_until_asked_and_then_replaced(here, web) -> None:  # noqa: F811
    old = here.tmp / I.FORMER[0]
    old.write_text("weights")
    assert _run(here, "--file", str(old), "--name", "ink").exit_code == 0
    res = _run(here)
    assert res.exit_code == 0 and "lighter" in res.output and "--inkling" in res.output and web.ranges == []
    assert M.load().file == str(old.resolve())
    res = CliRunner().invoke(cli, ["local-model", "setup", "--inkling"], input="y\n")
    assert res.exit_code == 0, res.output
    assert (M.load().file, M.load().port, M.load().alias) == (str(web.target.resolve()), here.port, "ink")
    assert old.exists() and str(old) in res.output


def test_both_inkling_files_give_the_name_the_labs_route_uses() -> None:
    assert {M.alias_for(f) for f in (I.INKLING.file, *I.FORMER)} == {"inkling-2-mini"}


def test_the_model_is_started_light_and_a_members_own_options_win() -> None:
    cmd = M.LocalModel(file="m.gguf", alias="m", args=["-ub", "512"]).command()
    assert cmd.count("-ub") == 1 and cmd[cmd.index("--cache-ram") + 1] == "1024"
    assert "-ub 128" in " ".join(M.LocalModel(file="m.gguf", alias="m").command())
    assert cmd[-2:] == ["-ub", "512"]


OLD = "Inkling-2-Mini-Q4_K_M.gguf"


@pytest.fixture
def former(here, web):  # noqa: F811
    old = here.tmp / OLD
    old.write_text("weights")
    return M.set_up(str(old), port=here.port)


def test_a_change_of_file_waits_until_the_old_window_is_closed(here, web, former) -> None:  # noqa: F811
    with M.in_use(former):
        res = _run(here, "--inkling", "--yes")
        assert res.exit_code == 1 and "Close its window" in res.output and web.ranges == []
        assert M.load() == former
        with pytest.raises(M.LocalModelError, match="Close its window"), M.in_use(replace(former, file="/new.gguf")):
            pass


def test_a_server_a_crash_left_is_replaced_by_one_with_the_new_file(here, web, former) -> None:  # noqa: F811
    with M._locked() as state:
        left = state["server"] = M._start(former)
    res = _run(here, "--inkling", "--yes")
    assert res.exit_code == 0 and "Starting the model inkling-2-mini" in res.output
    assert not M._alive(left)


def test_a_new_file_that_does_not_start_leaves_the_earlier_setup(here, web, former) -> None:  # noqa: F811
    M.save(replace(former, args=["--die"]))
    res = _run(here, "--inkling", "--yes")
    assert res.exit_code == 1 and "earlier setup is back" in res.output and M.load().file == former.file


def test_an_interrupted_first_start_leaves_the_earlier_setup(here, web, former, monkeypatch) -> None:  # noqa: F811
    def interrupted(*_a, **_k):
        raise KeyboardInterrupt

    monkeypatch.setattr(M, "in_use", interrupted)
    res = _run(here, "--inkling", "--yes")
    assert res.exit_code == 1 and "earlier setup is back" in res.output and M.load() == former


def test_status_names_the_file_that_is_running(here, web, former) -> None:  # noqa: F811
    new = here.tmp / I.INKLING.file
    new.write_text("weights")
    with M.in_use(former):
        assert _run(here, "--file", str(new)).exit_code == 0
        assert former.file in CliRunner().invoke(cli, ["local-model", "status"]).output


def test_a_former_file_that_is_gone_is_not_said_to_stay(here, web, former) -> None:  # noqa: F811
    Path(former.file).unlink()
    res = _run(here, "--inkling", "--yes")
    assert res.exit_code == 0 and "stays at" not in res.output


@pytest.mark.parametrize(("said", "ok"), [("version: 1.0.0 (build 12610, commit a)", False), ("version: 9000 (abc)", False),
                                          ("version: 1.1.1 (build 12611, commit a)", True), ("who knows", True)])
def test_a_llama_cpp_too_old_for_the_file(here, web, said, ok) -> None:  # noqa: F811
    program = here.bin / "llama-server"
    program.write_text(program.read_text().replace("a = sys.argv\n", f"a = sys.argv\nif '--version' in a: print({said!r}); sys.exit()\n"))
    res = _run(here, "--yes")
    assert (res.exit_code == 0) == ok
    assert ok or ("brew upgrade llama.cpp" in res.output and web.ranges == [])


@pytest.mark.parametrize("own", ["-ub 512", "--ubatch-size 512", ["--ubatch-size", 512]])
def test_own_options_in_any_form_win_and_survive_a_setup(here, web, former, own) -> None:  # noqa: F811
    path = M._machine_file()
    data = yaml.safe_load(path.read_text())
    data["local_model"]["args"] = own
    path.write_text(yaml.safe_dump(data))
    for _ in range(2):
        cmd = " ".join(M.load().command())
        assert "512" in cmd and "-ub 128" not in cmd and "--cache-ram 1024" in cmd
        assert _run(here).exit_code == 0


def test_another_model_with_that_ending_keeps_its_name() -> None:
    assert M.alias_for("Foo-GSQ-RCO-Q4_K_M.gguf") == "foo-gsq-rco"


def test_file_and_inkling_together(here, web) -> None:  # noqa: F811
    assert _run(here, "--inkling", "--file", "x.gguf").exit_code == 2


def test_the_download_is_pinned() -> None:
    assert "/resolve/main/" not in I.INKLING.url and len(I.INKLING.sha256) == 64


# --- found by the inspector, 26 December 2026 --------------------------------


def test_a_connection_that_goes_silent_loses_nothing(here, web) -> None:  # noqa: F811
    web.mode, web.cut = "silent", 40_000
    res = _run(here, "--yes")
    assert res.exit_code == 0, res.output
    assert web.ranges == [None, "bytes=40000-", "bytes=80000-"] and web.target.read_bytes() == BODY


def test_no_network_after_a_silence_keeps_the_part(here, web, monkeypatch) -> None:  # noqa: F811
    web.mode, web.cut = "silent", 40_000
    real = I.subprocess.run

    def then_gone(cmd, **kw):
        if "--continue-at" in cmd and web.ranges:
            cmd = [*cmd[:-1], "http://127.0.0.1:9/m.gguf"]
        return real(cmd, **kw)
    monkeypatch.setattr(I.subprocess, "run", then_gone)
    res = _run(here, "--yes")
    assert res.exit_code == 1 and "it carries on from here" in res.output
    assert web.part.read_bytes() == BODY[:40_000]


@pytest.mark.parametrize("already", [0, 5000])
def test_a_sign_in_page_is_not_kept_and_costs_nothing(here, web, already) -> None:  # noqa: F811
    web.part.parent.mkdir(parents=True)
    if already:
        web.part.write_bytes(BODY[:already])
    web.mode = "page"
    res = _run(here, "--yes")
    assert res.exit_code == 1 and "sign-in page" in res.output
    assert (web.part.read_bytes() if web.part.exists() else b"") == BODY[:already]
    web.mode = ""
    assert _run(here, "--yes").exit_code == 0 and web.target.read_bytes() == BODY


def test_curl_left_behind_keeps_the_folder_locked(here, web) -> None:  # noqa: F811
    """If murmurent alone is killed, its curl still holds the lock it was given."""
    folder = web.target.parent
    folder.mkdir(parents=True)
    with I._alone(folder) as lock:
        curl = subprocess.Popen(["sleep", "30"], pass_fds=(lock,))
    try:
        with pytest.raises(M.LocalModelError, match="another download"), I._alone(folder):
            pass
    finally:
        curl.kill()
        curl.wait()
    with I._alone(folder):
        pass


# Named, because pytest puts the values in the test's name, which Linux passes to every program it starts.
@pytest.mark.parametrize("found,ok", [(BODY, True), (b"something of yours", False)], ids=["the_model", "another_file"])
def test_a_file_that_appears_while_it_waits(here, web, monkeypatch, found, ok) -> None:  # noqa: F811
    def answer(*_a, **_k):
        web.target.parent.mkdir(parents=True)
        web.target.write_bytes(found)
        return True
    monkeypatch.setattr("click.confirm", answer)
    res = _run(here)
    assert (res.exit_code == 0) is ok, res.output
    assert web.ranges == [] and web.target.read_bytes() == found


def test_an_apple_mac_whose_python_is_made_for_intel(here, web, monkeypatch) -> None:  # noqa: F811
    monkeypatch.setattr(I.platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(I, "apple_chip", lambda: True)
    assert I.check_computer() == []


def test_a_little_under_24_gb_counts_as_24(here, web, monkeypatch) -> None:  # noqa: F811
    monkeypatch.setattr(I, "memory", lambda: int(23.6 * I.GIB))
    assert "24 GB" in I.check_computer()[0]


def test_a_place_that_cannot_hold_the_file(here, web) -> None:  # noqa: F811
    models = here.home / "models"
    models.symlink_to(here.tmp / "disk_not_connected")
    res = _run(here, "--yes")
    assert res.exit_code == 1 and "Connect that disk" in res.output and web.ranges == []
    models.unlink()
    models.mkdir(mode=0o500)
    res = _run(here, "--yes")
    models.chmod(0o700)
    assert res.exit_code == 1 and "may not write" in res.output and web.ranges == []


def test_a_rerun_keeps_the_chosen_server_and_its_options(here, web) -> None:  # noqa: F811
    assert _run(here, "--yes").exit_code == 0
    mine = here.bin / "my-server"
    mine.write_bytes((here.bin / "llama-server").read_bytes())
    mine.chmod(0o755)
    M.save(replace(M.load(), program=str(mine), args=["--threads", "4"]))
    assert _run(here).exit_code == 0
    assert (M.load().program, M.load().args) == (str(mine), ["--threads", "4"])


def test_another_model_whose_disk_is_not_connected_is_kept(here, web) -> None:  # noqa: F811
    mine = here.tmp / "Other-Model-Q4_K_M.gguf"
    mine.write_text("weights")
    assert _run(here, "--file", str(mine), "--name", "mine").exit_code == 0
    mine.unlink()
    res = _run(here, "--yes")
    assert res.exit_code == 1 and "--inkling" in res.output and web.ranges == [] and M.load().alias == "mine"


@pytest.mark.parametrize("args", [("--name", "my model"), ("--server", "no-such-program")])
def test_a_setting_that_cannot_work_is_refused_before_the_download(here, web, args) -> None:  # noqa: F811
    res = _run(here, "--yes", *args)
    assert res.exit_code == 1 and web.ranges == []


def test_another_model_with_the_same_file_name_is_another_model(here, web) -> None:  # noqa: F811
    files = []
    for lab in ("qwen", "llama"):
        (here.tmp / lab).mkdir()
        files.append(here.tmp / lab / "ggml-model-Q4_K_M.gguf")
        files[-1].write_text(lab)
    assert _run(here, "--file", str(files[0]), "--name", "qwen").exit_code == 0
    M.save(replace(M.load(), args=["--threads", "4"]))
    assert _run(here, "--file", str(files[1])).exit_code == 0
    assert (M.load().alias, M.load().args) == ("ggml-model", [])


def test_a_model_named_through_a_link_keeps_its_settings(here, web) -> None:  # noqa: F811
    real, link = here.tmp / "Real-Q4_K_M.gguf", here.tmp / "my.gguf"
    real.write_text("weights")
    link.symlink_to(real)
    assert _run(here, "--file", str(link), "--name", "mine").exit_code == 0
    assert _run(here, "--file", str(link)).exit_code == 0 and M.load().alias == "mine"


def test_the_server_of_another_model_does_not_count_for_inkling(here, web, monkeypatch) -> None:  # noqa: F811
    other, mine = here.tmp / "Other-Model-Q4_K_M.gguf", here.bin / "my-server"
    other.write_text("weights")
    (here.bin / "llama-server").rename(mine)
    assert _run(here, "--file", str(other), "--server", str(mine)).exit_code == 0
    monkeypatch.setenv("PATH", f"{here.bin}:/usr/bin:/bin")
    monkeypatch.setattr(I, "find_brew", lambda: None)
    res = _run(here, "--inkling", "--yes")
    assert res.exit_code == 1 and "https://brew.sh" in res.output and web.ranges == []


def test_a_network_that_hands_the_file_over_in_pieces(here, web) -> None:  # noqa: F811
    web.part.parent.mkdir(parents=True)
    web.part.write_bytes(BODY[:5000])
    web.mode = "pieces"
    assert _run(here, "--yes").exit_code == 0 and web.target.read_bytes() == BODY
    assert len(web.ranges) > 1


def test_a_dead_link_in_the_models_place_is_refused_first(here, web) -> None:  # noqa: F811
    web.target.parent.mkdir(parents=True)
    web.target.symlink_to(here.tmp / "gone.gguf")
    res = _run(here)
    assert res.exit_code == 1 and "Go ahead?" not in res.output and web.target.is_symlink()
