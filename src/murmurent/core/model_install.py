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
import re
import shutil
import subprocess
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

from .local_model import PROGRAM, LocalModelError

GB = 1000 ** 3
GIB = 1024 ** 3
#: Left free on the disk after the download.
SPARE = 5 * GB
#: In GB as computers are sold. The model and its working memory hold about 15 GB. It has
#: been run on 36 GB only. Below the first figure it cannot fit; below the
#: second nobody has tried it.
MEMORY_LEAST = 24
MEMORY_TRIED = 36
#: Seconds of silence before a download is taken up again; how many attempts in
#: a row may bring nothing; and the pause between them, longer each time.
STALL = 60
TRIES = 5
PAUSE = 3.0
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
    #: The oldest llama.cpp that can read the file, by its build number.
    build: int = 0


INKLING = KnownModel(
    title="Inkling 2 Mini",
    folder="inkling_2_mini",
    file="Inkling-2-Mini-GSQ-RCO-IQ3_S.gguf",
    url="https://huggingface.co/ISTA-DASLab/Inkling-2-Mini-GSQ-RCO-GGUF/resolve/"
        "8b0c21abbd86a247864dfe7053506a0cd05441bb/Inkling-2-Mini-GSQ-RCO-IQ3_S.gguf",
    size=11_425_259_648,
    sha256="8a3515374c3cd9b65a1677b17e805bb1e32df8e98756e5f0d2fe1837d62aa4cb",
    licence="Apache 2.0",
    build=12611,
)
#: The files release 2026.12.2 and the lab's guide of 18 December gave people:
#: the same model, less compressed (17.5 GB). Still good to use.
FORMER = ("Inkling-2-Mini-Q4_K_M.gguf",)


def models_folder(model: KnownModel) -> Path:
    return Path.home() / "models" / model.folder


# --- this computer ----------------------------------------------------------


def memory() -> int:
    """This computer's memory in bytes, or 0 when it cannot be told."""
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (ValueError, OSError, AttributeError):
        return 0


def apple_chip() -> bool:
    """Whether this Mac has an Apple chip, also when murmurent itself runs on
    a Python made for Intel, which is told that the chip is one."""
    try:
        said = subprocess.run(["/usr/sbin/sysctl", "-n", "hw.optional.arm64"], capture_output=True, text=True,
                              check=False)
    except OSError:
        return False
    return said.stdout.strip() == "1"


def check_computer() -> list[str]:
    """Refuse a computer that cannot run the model. Returns what to tell a
    person about one where nobody has tried it."""
    system, chip = platform.system(), platform.machine()
    if system not in ("Darwin", "Linux"):
        raise LocalModelError(f"murmurent cannot run a model on {system or 'this computer'} yet")
    notes = []
    if system == "Darwin" and chip != "arm64" and not apple_chip():
        raise LocalModelError("this Mac has an Intel chip, and the model needs an Apple one (M1 or later)")
    if system == "Linux":
        notes.append("This has been tried on a Mac only, not on Linux.")
    # Linux reports a little less than is fitted, so 23.5 counts as 24.
    have = round(memory() / GIB)
    if have and have < MEMORY_LEAST:
        raise LocalModelError(f"this computer has {have} GB of memory, and the model needs at least "
                              f"{MEMORY_LEAST} GB")
    if have and have < MEMORY_TRIED:
        notes.append(f"This computer has {have} GB of memory. The model has been tried only on "
                     f"{MEMORY_TRIED} GB, so it may be slow or may not start.")
    return notes


def missing_programs(server: str = "") -> list[str]:
    """What Homebrew must install. ``server`` is a server program the member
    chose, which takes the place of llama.cpp's."""
    have_server = bool(server and shutil.which(server))
    return [p for p in PROGRAMS if shutil.which(p) is None and not (p == PROGRAM and have_server)]


def check_build(server: str, model: KnownModel) -> None:
    """Refuse, before the download, a llama.cpp too old for the file. One that
    does not say its build is let through: the first start will tell."""
    program = shutil.which(server or PROGRAM)
    if not program:
        return
    try:
        said = subprocess.run([program, "--version"], capture_output=True, text=True, timeout=20, check=False)
    except (OSError, subprocess.SubprocessError, UnicodeDecodeError):
        return
    found = re.search(r"\bbuild (\d+)|^version: (\d+) \(", said.stdout + said.stderr, re.MULTILINE)
    build = int(found[1] or found[2]) if found else 0
    if 0 < build < model.build:
        raise LocalModelError(f"{program} is build {build} of llama.cpp, and {model.title} needs {model.build} or "
                              "later. Update it (with Homebrew: brew upgrade llama.cpp), then run this again")


def find_brew() -> str | None:
    """Homebrew, also where a new terminal has not been told of it yet."""
    return shutil.which("brew") or next(
        (b for b in ("/opt/homebrew/bin/brew", "/home/linuxbrew/.linuxbrew/bin/brew") if os.access(b, os.X_OK)), None)


def install_programs(missing: list[str], server: str = "") -> None:
    brew = find_brew()
    names = [PROGRAMS[p] for p in missing]
    if brew is None:
        raise LocalModelError(f"Homebrew, which installs {' and '.join(names)}, was not found. "
                              "Install it from https://brew.sh, then run this again")
    folder = str(Path(brew).parent)
    if folder not in os.environ.get("PATH", "").split(os.pathsep):
        os.environ["PATH"] = os.pathsep.join([folder, os.environ.get("PATH", "")])
    done = subprocess.run([brew, "install", *names], check=False)
    still = missing_programs(server)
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
    have = _size(_part(target))
    return model.size - (have if have <= model.size else 0)     # a larger one is started again


def check_disk(target: Path, model: KnownModel) -> None:
    """Refuse, before anything is installed, a place the file cannot go."""
    there = target.parent
    while not there.exists():
        if there.is_symlink():
            raise LocalModelError(f"{there} is a link to {os.readlink(there)}, which is not there. Connect that disk, "
                                  "or remove the link, then run this again")
        there = there.parent
    if not there.is_dir() or not os.access(there, os.W_OK | os.X_OK):
        raise LocalModelError(f"murmurent may not write in {there}, where the model would go")
    short = still_to_fetch(target, model) + SPARE - shutil.disk_usage(there).free
    if short > 0:
        raise LocalModelError(f"the disk needs {short / GB:.1f} GB more free space for the model. "
                              "Make room, then run this again")


@contextlib.contextmanager
def _alone(folder: Path) -> Iterator[int]:
    """Two downloads into one file would spoil it, so the second is refused.
    The lock is handed to curl as well: if murmurent alone is killed, the
    folder stays locked until its curl has ended."""
    import fcntl

    fd = os.open(folder, os.O_RDONLY)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise LocalModelError("another download of the model is still running; let it finish, "
                                  "then run this again") from exc
        yield fd
    finally:
        os.close(fd)


def _size(path: Path) -> int:
    return path.stat().st_size if path.is_file() else 0


def _fetch(curl: str, model: KnownModel, part: Path, lock: int) -> None:
    """Fill ``part`` up to the model's size. curl's own ``--retry`` is not
    used: before it tries again it cuts the file back to where it started."""
    failed = 0
    while (before := _size(part)) < model.size:
        # -q: the member's own curl settings could change where this goes.
        code = subprocess.run([curl, "-q", "--fail", "--location", "--proto-redir", "=https,http",
                               "--continue-at", "-", "--connect-timeout", "30", "--speed-limit", "1000",
                               "--speed-time", str(STALL), "--progress-bar", "--output", str(part), model.url],
                              check=False, pass_fds=(lock,)).returncode
        now = _size(part)
        # A short answer to "the rest, please" is a piece of the file (code 0),
        # as some networks hand it over; anything else short or long is not it.
        piece = bool(before) and before < now < model.size
        if code == 33 or (code == 0 and now != model.size and not piece):
            # Something else answered. What came before it is good, and is kept.
            if before:
                os.truncate(part, before)
            else:
                part.unlink(missing_ok=True)
            raise LocalModelError("something other than the model came back, perhaps the sign-in page of the network "
                                  "you are on. Open a web page to check your connection, then run this again"
                                  + (f". What was already downloaded is kept; if this goes on, delete {part} to "
                                     "start from the beginning" if before else ""))
        failed = 0 if now > before else failed + 1
        if failed == TRIES:
            raise LocalModelError(f"the download stopped before the end (curl code {code}). "
                                  "Run the same command again: it carries on from here")
        if code:
            time.sleep(PAUSE * max(failed, 1))


def download(model: KnownModel, target: Path, say: Callable[[str], None]) -> None:
    """Fetch the model file, carrying on from where an earlier run stopped."""
    curl = shutil.which("curl")
    if curl is None:
        raise LocalModelError("the program curl, which downloads the model, was not found")
    target.parent.mkdir(parents=True, exist_ok=True)
    part = _part(target)
    with _alone(target.parent) as lock:
        if _finished_meanwhile(target, model):
            return
        if _size(part) > model.size:
            part.unlink()
        if _size(part):
            say(f"Carrying on a download that stopped at {_size(part) / GB:.1f} GB.")
        _fetch(curl, model, part, lock)
        say("Checking the download. This takes a minute or so.")
        if not is_whole(part, model):
            part.unlink(missing_ok=True)
            raise LocalModelError("the downloaded file is not the one murmurent knows, so it was deleted. "
                                  "Run the same command again; if this happens twice, ask your lab")
        if not _finished_meanwhile(target, model):
            part.replace(target)


def _finished_meanwhile(target: Path, model: KnownModel) -> bool:
    """Whether another window has put the file there since this one looked. A
    different file there is somebody's own, and is not replaced."""
    if not os.path.lexists(target):
        return False
    if is_whole(target, model):
        return True
    raise LocalModelError(f"a file that is not the model has appeared at {target}. Move it away, then run this again")
