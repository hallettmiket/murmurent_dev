"""
Purpose: Guard ``murmurent local-model setup`` on a PC: the programs murmurent
         puts there itself, what it says when Windows gives WSL too little
         memory, and the icon on the Windows desktop.
Author:  Mike Hallett (with Claude Code)
Date:    2026-12-27
Input:   Small stand-in archives on a local web server; a stand-in PowerShell.
Output:  pytest assertions
"""

from __future__ import annotations

import base64
import hashlib
import io
import os
import sys
import tarfile
from dataclasses import replace
from pathlib import Path

import pytest
from click.testing import CliRunner

from murmurent.cli import cli
from murmurent.core import launcher as L
from murmurent.core import local_model as M
from murmurent.core import model_install as I
from murmurent.core import wsl

sys.path.insert(0, str(Path(__file__).parent))
from test_ask_and_local_model import here  # noqa: F401  (a fixture)
from test_model_install import _run, web  # noqa: F401

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="what happens on Linux and in WSL")
CARD = I.Card("RTX 4070", 12282, 580)


def _tar(files: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tar:
        for name, body in files.items():
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(body), 0o755
            tar.addfile(info, io.BytesIO(body))
    return out.getvalue()


@pytest.fixture
def pc(here, web, monkeypatch):  # noqa: F811
    """A Linux computer with neither program, and the web server offering both."""
    says_version = b"if '--version' in __import__('sys').argv: raise SystemExit(0)\n"
    server, window = ((here.bin / n).read_bytes().replace(b"\n", b"\n" + says_version, 1) for n in ("llama-server", "opencode"))
    bodies = {"llama.tar.gz": _tar({"llama-b1/llama-server": server,
                                    "llama-b1/lib.so": b"one"}),
              "cuda.tar.gz": _tar({"cudart/libcuda_part.so": b"two"}),
              "opencode.tar.gz": _tar({"opencode": window})}
    for name in ("llama-server", "opencode"):
        (here.bin / name).unlink()
    monkeypatch.setenv("PATH", f"{here.bin}:/usr/bin:/bin")
    monkeypatch.setattr(I.platform, "system", lambda: "Linux")
    monkeypatch.setattr(I.platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(I, "card", lambda: None)
    monkeypatch.setattr(I, "_libc", lambda: (2, 39))
    monkeypatch.setattr(I, "find_brew", lambda: None)
    monkeypatch.setattr(I.ctypes, "CDLL", lambda _name: None)
    monkeypatch.setattr(wsl, "in_wsl", lambda: False)

    fetched: list[str] = []
    real = I.download

    def download(what, target, say):
        body = bodies.get(what.file)
        if body is None:
            return real(what, target, say)
        fetched.append(what.file)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(body)

    monkeypatch.setattr(I, "download", download)

    def one(made, *names):
        return replace(made, archives=tuple(
            replace(a, title=n, file=n, size=len(bodies[n]), sha256=hashlib.sha256(bodies[n]).hexdigest())
            for a, n in zip(made.archives, names, strict=True)))

    monkeypatch.setattr(I, "LLAMA_CARD", one(I.LLAMA_CARD, "llama.tar.gz", "cuda.tar.gz"))
    monkeypatch.setitem(I.LLAMA_PLAIN, "x86_64", one(I.LLAMA_PLAIN["x86_64"], "llama.tar.gz"))
    monkeypatch.setitem(I.OPENCODE, "x86_64", one(I.OPENCODE["x86_64"], "opencode.tar.gz"))
    here.fetched, here.bodies = fetched, bodies
    return here


def test_a_pc_without_homebrew_gets_everything(pc) -> None:
    res = _run(pc, input="y\n")
    assert res.exit_code == 0, res.output
    assert "github.com" in res.output and "Homebrew" not in res.output and "It runs." in res.output
    assert "on the processor, because no NVIDIA graphics card was found" in res.output
    folder = pc.home / ".murmurent" / "programs"
    assert sorted(p.name for p in folder.iterdir()) == ["llama_cpp_b13368", "opencode_2.5.1"]     # and no archives
    assert M.load().program == str(folder / "llama_cpp_b13368" / "llama-server")
    assert M.load().opencode == str(folder / "opencode_2.5.1" / "opencode")


def test_a_second_run_fetches_nothing(pc, monkeypatch) -> None:
    assert _run(pc, "--yes").exit_code == 0
    pc.fetched.clear()
    monkeypatch.setenv("PATH", f"{pc.bin}:/usr/bin:/bin")       # as a new terminal has it
    res = _run(pc)
    assert res.exit_code == 0 and pc.fetched == [] and "Go ahead?" not in res.output
    assert M.find_opencode() == M.load().opencode


def test_no_means_no_program_is_fetched(pc) -> None:
    assert _run(pc, input="n\n").exit_code == 1
    assert pc.fetched == [] and not (pc.home / ".murmurent" / "programs").exists()


def test_a_card_gets_its_own_build_with_its_libraries(pc, monkeypatch) -> None:
    monkeypatch.setattr(I, "card", lambda: CARD)
    res = _run(pc, "--yes")
    assert res.exit_code == 0 and "on the processor" not in res.output, res.output
    place = Path(M.load().program).parent
    assert "MIT and NVIDIA's own licence" in res.output
    assert place.name == "llama_cpp_b13368_nvidia" and (place / "libcuda_part.so").read_bytes() == b"two"


@pytest.mark.parametrize("card,libc,why", [
    (replace(CARD, driver=470), (2, 39), "driver is too old"), (replace(CARD, memory=4096), (2, 39), "too little memory"),
    (CARD, (2, 35), "24.04")])
def test_a_card_that_cannot_be_used_is_explained(pc, monkeypatch, card, libc, why) -> None:
    monkeypatch.setattr(I, "card", lambda: card)
    monkeypatch.setattr(I, "_libc", lambda: libc)
    res = _run(pc, "--yes")
    assert res.exit_code == 0 and why in res.output and M.load().program.endswith("llama_cpp_b13368/llama-server")


def test_a_card_that_became_usable_is_used_by_the_next_run(pc, monkeypatch) -> None:
    assert _run(pc, "--yes").exit_code == 0
    monkeypatch.setenv("PATH", f"{pc.bin}:/usr/bin:/bin")
    monkeypatch.setattr(I, "card", lambda: CARD)
    assert _run(pc, "--yes").exit_code == 0
    assert "nvidia" in M.load().program


def test_an_old_llama_cpp_here_is_left_and_not_used(pc) -> None:
    old = pc.bin / "llama-server"
    old.write_text("#!/bin/sh\necho 'version: 9000 (abc)'\n")
    old.chmod(0o755)
    assert _run(pc, "--yes").exit_code == 0
    assert "programs" in M.load().program and old.exists()


def test_a_missing_library_is_named_before_any_download(pc, web, monkeypatch) -> None:  # noqa: F811
    def cdll(name):
        if "gomp" in name:
            raise OSError
    monkeypatch.setattr(I.ctypes, "CDLL", cdll)
    res = _run(pc, "--yes")
    assert res.exit_code == 1 and "apt install -y libgomp1" in res.output
    assert pc.fetched == [] and web.ranges == []


def test_a_program_that_does_not_run_is_not_kept(pc) -> None:
    pc.bodies["llama.tar.gz"] = _tar({"llama-b1/llama-server": b"#!/bin/sh\necho no such library >&2\nexit 127\n"})
    res = _run(pc, "--yes")
    assert res.exit_code == 1 and "no such library" in res.output and M.load() is None
    assert not (pc.home / ".murmurent" / "programs" / "llama_cpp_b13368").exists()


def test_an_archive_cannot_write_outside_its_folder(pc) -> None:
    pc.bodies["llama.tar.gz"] = _tar({"../../escaped": b"x"})
    res = _run(pc, "--yes")
    assert res.exit_code != 0 and not list(pc.home.rglob("escaped"))


def test_no_other_account_can_add_a_program(pc) -> None:
    before = os.umask(0)
    try:
        assert _run(pc, "--yes").exit_code == 0
    finally:
        os.umask(before)
    assert (pc.home / ".murmurent" / "programs").stat().st_mode & 0o777 == 0o700


def test_a_model_of_ones_own_keeps_its_program_and_its_cards(pc, monkeypatch) -> None:
    assert _run(pc, "--yes").exit_code == 0
    mine = pc.tmp / "Mine-Q4_K_M.gguf"
    mine.write_text("weights")
    assert _run(pc, "--file", str(mine)).exit_code == 0
    before = M.load()
    monkeypatch.setenv("PATH", f"{pc.bin}:/usr/bin:/bin")
    monkeypatch.setattr(I, "card", lambda: CARD)            # today's copy would be another one
    res = _run(pc)
    assert res.exit_code == 0 and M.load() == before, res.output
    monkeypatch.delenv("CUDA_VISIBLE_DEVICES", raising=False)
    assert "CUDA_VISIBLE_DEVICES" not in M._server_environment(before.is_inkling)
    assert "-ngl 999" in " ".join(replace(before, program="/usr/bin/llama-server").command())


def test_no_room_for_the_programs(pc, web, monkeypatch) -> None:  # noqa: F811
    web.target.parent.mkdir(parents=True)
    web.target.write_bytes(web.body)
    monkeypatch.setattr(I.shutil, "disk_usage", lambda _p: type("D", (), {"free": 10})())
    res = _run(pc, "--yes")
    assert res.exit_code == 1 and "for the programs" in res.output and pc.fetched == []


def test_every_published_file_is_pinned() -> None:
    for made in (I.LLAMA_CARD, *I.LLAMA_PLAIN.values(), *I.OPENCODE.values()):
        for a in made.archives:
            assert a.url.startswith("https://github.com/") and "/latest/" not in a.url and len(a.sha256) == 64


def test_the_card_shares_the_model_with_memory_except_on_a_mac(monkeypatch) -> None:
    model = M.LocalModel(file=I.INKLING.file, alias="m")
    monkeypatch.setattr(M.sys, "platform", "linux")
    assert "-ngl" not in model.command()
    monkeypatch.setattr(M.sys, "platform", "darwin")
    assert "-ngl 999" in " ".join(model.command())


def test_what_nvidia_smi_says(here, monkeypatch) -> None:  # noqa: F811
    fake = here.bin / "nvidia-smi"
    fake.write_text("#!/bin/sh\nprintf '8188, 551.86, NVIDIA GeForce RTX 4060, Laptop\\n24564, 551.86, RTX 4090\\n'\n")
    fake.chmod(0o755)
    I.card.cache_clear()
    assert I.card() == I.Card("NVIDIA GeForce RTX 4060, Laptop", 8188, 551, 0)
    fake.write_text("#!/bin/sh\nprintf '[N/A], 551.86, Broken\\n2048, 551.86, GT 1030\\n24564, 551.86, RTX 4090\\n'\n")
    I.card.cache_clear()
    assert I.card() == I.Card("RTX 4090", 24564, 551, 2)
    monkeypatch.delenv("CUDA_VISIBLE_DEVICES", raising=False)
    monkeypatch.delenv("CUDA_DEVICE_ORDER", raising=False)
    assert M._server_environment(True)["CUDA_VISIBLE_DEVICES"] == "2"
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "1")
    assert M._server_environment(True)["CUDA_VISIBLE_DEVICES"] == "1"
    assert "CUDA_DEVICE_ORDER" not in M._server_environment(True)
    fake.write_text("#!/bin/sh\necho 'NVIDIA-SMI has failed'\n")
    I.card.cache_clear()
    assert I.card() is None
    I.card.cache_clear()


# --- Windows -----------------------------------------------------------------


@pytest.fixture
def windows(pc, monkeypatch):
    """The same computer as WSL on a Windows PC, with a PowerShell that writes
    down what it was asked and answers the memory question."""
    monkeypatch.setattr(wsl, "in_wsl", lambda: True)
    monkeypatch.setattr(wsl.platform, "release", lambda: "6.6.87.2-microsoft-standard-WSL2")
    monkeypatch.setenv("WSL_DISTRO_NAME", "Ubuntu-24.04")
    asked = pc.tmp / "asked"
    (pc.bin / "powershell.exe").write_text(
        f"#!/bin/sh\nfor last; do :; done\necho \"$last\" >> {asked}\ncat {pc.tmp}/answer 2>/dev/null; exit $(cat {pc.tmp}/code 2>/dev/null || echo 0)\n")
    (pc.bin / "wslpath").write_text("#!/bin/sh\nprintf '%s\\n' '\\\\wsl.localhost\\Ubuntu'\"$2\"\n")
    for f in ("powershell.exe", "wslpath"):
        (pc.bin / f).chmod(0o755)
    (pc.tmp / "answer").write_text(str(32 * I.GIB - 200_000_000))
    pc.asked = lambda: [base64.b64decode(x).decode("utf-16-le") for x in asked.read_text().split()] if asked.exists() else []
    return pc


@pytest.mark.parametrize("pc_gib,says", [(32, "wsl --shutdown"), (30, "wsl --shutdown"), (0, "wsl --shutdown"),
                                         (16, "this PC has 16 GB")])
def test_wsl_with_too_little_memory(windows, web, monkeypatch, pc_gib, says) -> None:  # noqa: F811
    monkeypatch.setattr(I, "memory", lambda: int(15.6 * I.GIB))
    (windows.tmp / "answer").write_text(str(pc_gib * I.GIB) if pc_gib else "")
    res = _run(windows, "--yes")
    assert res.exit_code == 1 and says in res.output and web.ranges == [] and windows.fetched == []
    assert (r"$env:USERPROFILE\.wslconfig" in res.output and "memory=20GB" in res.output) == (pc_gib != 16)


def test_wsl_with_enough_memory(windows, monkeypatch) -> None:
    monkeypatch.setattr(I, "memory", lambda: int(19.6 * I.GIB))
    assert _run(windows, "--yes").exit_code == 0


def test_wsl_one_is_refused(windows, monkeypatch) -> None:
    monkeypatch.setattr(wsl.platform, "release", lambda: "4.4.0-19041-Microsoft")
    res = _run(windows, "--yes")
    assert res.exit_code == 1 and "--set-version" in res.output


def test_the_icon_on_the_windows_desktop(windows, monkeypatch) -> None:
    monkeypatch.setattr(L, "murmurent_program", lambda: Path("/opt/murmurent"))
    res = REAL_CREATE()
    assert res.present and "Windows desktop" in REAL_WHERE(res)
    [script] = windows.asked()
    assert "--exec" in script and "-d Ubuntu-24.04 -u " in script and "murmurent-local-model.sh" in script
    assert "'murmurent_local_model_icon.ico'" in script and "System32\\wsl.exe" in script
    assert not list(windows.home.rglob("*.desktop"))
    gone = L.remove_local_model()
    assert gone.files and "Remove-Item" in windows.asked()[1]


def test_an_icon_windows_refuses_is_not_called_made(windows) -> None:
    (windows.tmp / "code").write_text("1")
    res = REAL_CREATE()
    assert not res.present and "local-model open" in REAL_WHERE(res)
    assert "could not be made" in REAL_WHERE(res)
    assert "by hand" in L.remove_local_model().note and L._local_paths(L.WSL)["script"].exists()


def test_text_for_powershell_is_taken_literally() -> None:
    assert wsl.quoted("it's $HOME \u2019x") == "'it''s $HOME \u2019\u2019x'"


REAL_CREATE, REAL_WHERE = L.create_local_model, L.where_to_find_local_model


def test_the_pictures_for_windows_exist() -> None:
    for name in (L.LOCAL_ICON_NAME, *L.MODEL_ICONS.values()):
        ico = L.icon_source(name.replace(".png", ".ico"))
        assert ico and ico.read_bytes()[:4] == b"\x00\x00\x01\x00"


def test_a_script_reaches_powershell_whole(windows) -> None:
    (windows.tmp / "answer").write_text("caf\u00e9\r\n")
    assert wsl.powershell("'caf\u00e9'") == "caf\u00e9"
    assert "'caf\u00e9'" in windows.asked()[0]
