"""
Purpose: Everything ``murmurent local-model setup`` does when it is not given
         a model file: check that this computer can run the model murmurent
         knows, install the two programs it needs, download the model, and
         check the download.
Author:  Mike Hallett (with Claude Code)
Date:    2026-12-26
Input:   The one model in :data:`INKLING`; Homebrew; ``curl``.
Output:  The model file in ``~/models/<folder>/``. Settings are not written
         here: :func:`murmurent.core.local_model.set_up` does that.

The address names one fixed version of the file, and the file is used only if
its checksum is the one written here, so a changed or damaged download is
never run. A download that stops is carried on by the next run.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import platform
import shutil
import subprocess
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

from .local_model import PROGRAM, LocalModelError

GB = 1000 ** 3
GIB = 1024 ** 3
#: Left free on the disk after the download.
SPARE = 5 * GB
#: The model fills about 17.5 GB and its working memory comes on top. It has
#: been run on 36 GB only. Below the first figure it cannot fit; below the
#: second nobody has tried it.
MEMORY_LEAST = 24 * GIB
MEMORY_TRIED = 36 * GIB
#: Program -> its name in Homebrew.
PROGRAMS = {PROGRAM: "llama.cpp", "opencode": "opencode"}


@dataclass(frozen=True)
class KnownModel:
    title: str
    folder: str
    file: str
    url: str
    size: int
    sha256: str
    licence: str


INKLING = KnownModel(
    title="Inkling 2 Mini",
    folder="inkling_2_mini",
    file="Inkling-2-Mini-Q4_K_M.gguf",
    url="https://huggingface.co/lmstudio-community/Inkling-2-Mini-GGUF/resolve/"
        "23c938b028945d4b0fa9f71fb603b5cd1a683e71/Inkling-2-Mini-Q4_K_M.gguf",
    size=17_478_094_048,
    sha256="dac3702abcb5684cbcb1fbd148d94b2d531283be974630ac61964d194db483de",
    licence="Apache 2.0",
)


def models_folder(model: KnownModel) -> Path:
    return Path.home() / "models" / model.folder


# --- this computer ----------------------------------------------------------


def memory() -> int:
    """This computer's memory in bytes, or 0 when it cannot be told."""
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (ValueError, OSError, AttributeError):
        return 0


def check_computer() -> list[str]:
    """Refuse a computer that cannot run the model. Returns what to tell a
    person about one where nobody has tried it."""
    system, chip = platform.system(), platform.machine()
    if system not in ("Darwin", "Linux"):
        raise LocalModelError(f"murmurent cannot run a model on {system or 'this computer'} yet")
    notes = []
    if system == "Darwin" and chip != "arm64":
        raise LocalModelError("this Mac has an Intel chip, and the model needs an Apple one (M1 or later)")
    if system == "Linux":
        notes.append("This has been tried on a Mac only, not on Linux.")
    have = memory()
    if have and have < MEMORY_LEAST:
        raise LocalModelError(f"this computer has {have / GIB:.0f} GB of memory, and the model needs at least "
                              f"{MEMORY_LEAST // GIB} GB")
    if have and have < MEMORY_TRIED:
        notes.append(f"This computer has {have / GIB:.0f} GB of memory. The model has been tried only on "
                     f"{MEMORY_TRIED // GIB} GB, so it may be slow or may not start.")
    return notes


def missing_programs() -> list[str]:
    return [p for p in PROGRAMS if shutil.which(p) is None]


def find_brew() -> str | None:
    """Homebrew, also where a new terminal has not been told of it yet."""
    return shutil.which("brew") or next(
        (b for b in ("/opt/homebrew/bin/brew", "/home/linuxbrew/.linuxbrew/bin/brew") if os.access(b, os.X_OK)), None)


def install_programs(missing: list[str]) -> None:
    brew = find_brew()
    names = [PROGRAMS[p] for p in missing]
    if brew is None:
        raise LocalModelError(f"Homebrew, which installs {' and '.join(names)}, was not found. "
                              "Install it from https://brew.sh, then run this again")
    folder = str(Path(brew).parent)
    if folder not in os.environ.get("PATH", "").split(os.pathsep):
        os.environ["PATH"] = os.pathsep.join([folder, os.environ.get("PATH", "")])
    done = subprocess.run([brew, "install", *names], check=False)
    still = missing_programs()
    if still:
        raise LocalModelError(f"Homebrew did not install {' and '.join(still)} (it ended with code {done.returncode}). "
                              "Its message is above")


# --- the file ---------------------------------------------------------------


def checksum(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def is_whole(path: Path, model: KnownModel) -> bool:
    """Whether this is the model file, complete and unchanged."""
    return path.is_file() and path.stat().st_size == model.size and checksum(path) == model.sha256


def _part(target: Path) -> Path:
    return target.with_name(target.name + ".part")


def still_to_fetch(target: Path, model: KnownModel) -> int:
    part = _part(target)
    return max(0, model.size - (part.stat().st_size if part.is_file() else 0))


def check_disk(target: Path, model: KnownModel) -> None:
    there = target.parent
    while not there.exists():
        there = there.parent
    free, need = shutil.disk_usage(there).free, still_to_fetch(target, model) + SPARE
    if free < need:
        raise LocalModelError(f"the disk has {free / GB:.0f} GB free, and this needs {need / GB:.0f} GB. "
                              "Make room, then run this again")


@contextlib.contextmanager
def _alone(folder: Path) -> Iterator[None]:
    """Two downloads into one file would spoil it, so the second is refused."""
    import fcntl

    fd = os.open(folder, os.O_RDONLY)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise LocalModelError("another window is downloading the model; let it finish") from exc
        yield
    finally:
        os.close(fd)


def download(model: KnownModel, target: Path, say: Callable[[str], None]) -> None:
    """Fetch the model file, carrying on from where an earlier run stopped."""
    curl = shutil.which("curl")
    if curl is None:
        raise LocalModelError("the program curl, which downloads the model, was not found")
    target.parent.mkdir(parents=True, exist_ok=True)
    part = _part(target)
    with _alone(target.parent):
        if part.is_file() and part.stat().st_size > model.size:
            part.unlink()
        if still_to_fetch(target, model):
            if part.is_file():
                say(f"Carrying on a download that stopped at {part.stat().st_size / GB:.1f} GB.")
            # -q: the member's own curl settings could change where this goes.
            done = subprocess.run([curl, "-q", "--fail", "--location", "--proto-redir", "=https,http",
                                   "--continue-at", "-", "--retry", "5", "--connect-timeout", "30",
                                   "--speed-limit", "1000", "--speed-time", "120",
                                   "--progress-bar", "--output", str(part), model.url], check=False)
            if done.returncode or still_to_fetch(target, model):
                raise LocalModelError(f"the download stopped before the end (curl code {done.returncode}). "
                                      "Run the same command again: it carries on from here")
        say("Checking the download. This takes a minute or so.")
        if not is_whole(part, model):
            part.unlink(missing_ok=True)
            raise LocalModelError("the downloaded file is not the one murmurent knows, so it was deleted. "
                                  "Run the same command again; if this happens twice, ask your lab")
        part.replace(target)
