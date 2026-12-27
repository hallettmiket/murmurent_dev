"""
Purpose: Everything ``murmurent local-model setup`` does when it is not given
         a model file: check that this computer can run the model murmurent
         knows, install the two programs it needs, download the model, and
         check the download.
Author:  Mike Hallett (with Claude Code)
Date:    2026-12-26
Input:   The one model in :data:`INKLING`; ``curl``; on a Mac, Homebrew.
Output:  The model file in ``~/models/<folder>/``; on Linux (and so on a
         Windows PC, where murmurent runs in WSL) the two programs in
         ``~/.murmurent/programs/``. Settings are not written here:
         :func:`murmurent.core.local_model.set_up` does that.

The address names one fixed version of the file, and the file is used only if
its checksum is the one written here, so a changed or damaged download is
never run. A download that stops is carried on by the next run.
"""

from __future__ import annotations

import contextlib
import ctypes
import functools
import hashlib
import os
import platform
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

from . import wsl as _wsl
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
#: What WSL itself must have, in GiB, and the least PC that can spare it.
WSL_LEAST = 20
PC_LEAST = 32
#: How much less a computer may show and still count: Linux keeps some of the
#: memory for itself, and a PC's graphics chip some more.
WSL_SHOWS = 1
PC_SHOWS = 4
LINUX_SHOWS = 2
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
    if system == "Linux" and _wsl.in_wsl():
        return _check_wsl()
    have = round(memory() / GIB)
    if have and have < MEMORY_LEAST - (LINUX_SHOWS if system == "Linux" else 0):
        raise LocalModelError(f"this computer has {have} GB of memory, and the model needs at least "
                              f"{MEMORY_LEAST} GB")
    if have and have < MEMORY_TRIED:
        notes.append(f"This computer has {have} GB of memory. The model has been tried only on "
                     f"{MEMORY_TRIED} GB, so it may be slow or may not start.")
    return notes


def _check_wsl() -> list[str]:
    """The same for Ubuntu inside Windows, which has only the memory Windows
    gives it: half the PC's, unless the member's settings say otherwise."""
    if _wsl.is_version_one():
        raise LocalModelError("this Ubuntu runs on the older WSL 1, which cannot run the model well. In Windows' "
                              "PowerShell, wsl --list shows its name, and wsl --set-version <name> 2 changes it")
    have = round(memory() / GIB)
    if not have or have >= WSL_LEAST - WSL_SHOWS:
        return []
    pc = round(_wsl.pc_memory() / GIB)
    if pc and pc < PC_LEAST - PC_SHOWS:
        raise LocalModelError(f"this PC has {pc} GB of memory, and the model needs one with at least {PC_LEAST} GB")
    whole = f"This PC has {pc} GB of memory, but" if pc else f"The model needs a PC with at least {PC_LEAST} GB of memory, and"
    raise LocalModelError(f"""{whole} Windows gives Ubuntu only {have} GB of it. The model needs {WSL_LEAST}.
To change that, open PowerShell in Windows and type:

    notepad $env:USERPROFILE\\.wslconfig

Say yes if it asks to create the file. Put these two lines in it, and save. If
the file has a [wsl2] line already, add only the second line, under it; if it
has a memory= line, change that one:

    [wsl2]
    memory={WSL_LEAST}GB

Then type the next line in PowerShell. It closes every Ubuntu window, so save
your work there first:

    wsl --shutdown

Open Ubuntu again and run this again""")


def missing_programs(server: str = "", model: KnownModel | None = None) -> list[str]:
    """What must be installed. ``server`` is a server program the member
    chose, which takes the place of llama.cpp's. Where murmurent can put its
    own copy, one found here that is too old for ``model`` counts as missing."""
    def good(program: str) -> bool:
        if program == PROGRAM and server and shutil.which(server):
            return True
        found, made = shutil.which(program), ready_made(program)
        if found and made and Path(found).is_relative_to(programs_folder()):
            return _whole(made)         # an earlier copy of murmurent's own gives way to today's
        if program != PROGRAM:
            return found is not None
        return found is not None and not (model and made and _too_old(program, model))

    return [p for p in PROGRAMS if not good(p)]


def build_of(program: str) -> int:
    """llama.cpp's build number, or 0 when the program does not say."""
    try:
        said = subprocess.run([program, "--version"], capture_output=True, text=True, timeout=20, check=False)
    except (OSError, subprocess.SubprocessError, UnicodeDecodeError):
        return 0
    found = re.search(r"\bbuild (\d+)|^version: (\d+) \(", said.stdout + said.stderr, re.MULTILINE)
    return int(found[1] or found[2]) if found else 0


def too_old(program: str, model: KnownModel) -> bool:
    """Whether murmurent can and should use its own copy in place of this."""
    return bool(ready_made(PROGRAM) and _too_old(program, model))


def _too_old(program: str, model: KnownModel) -> int:
    """The build, when it is one that cannot read the file. One that does not
    say its build is let through: the first start will tell."""
    build = build_of(program)
    return build if 0 < build < model.build else 0


def check_build(server: str, model: KnownModel) -> None:
    """Refuse, before the download, a llama.cpp too old for the file."""
    program = shutil.which(server or PROGRAM)
    if program and (build := _too_old(program, model)):
        raise LocalModelError(f"{program} is build {build} of llama.cpp, and {model.title} needs {model.build} or "
                              "later. Update it (with Homebrew: brew upgrade llama.cpp), then run this again")


# --- the two programs, where there is no Homebrew ----------------------------


@dataclass(frozen=True)
class ReadyMade:
    """A program as its makers publish it: unpacked, it runs."""

    title: str
    folder: str
    program: str
    archives: tuple[KnownModel, ...]
    #: System libraries it needs, and the Ubuntu package of each.
    needs: tuple[tuple[str, str], ...] = ()

    @property
    def size(self) -> int:
        return sum(a.size for a in self.archives)

    @property
    def licence(self) -> str:
        return " and ".join(dict.fromkeys(a.licence for a in self.archives))

    @property
    def place(self) -> Path:
        return programs_folder() / self.folder


def _archive(title: str, address: str, size: int, sha256: str, licence: str = "MIT") -> KnownModel:
    return KnownModel(title=title, folder="", file=address.rsplit("/", 1)[1], url=f"https://github.com/{address}",
                      size=size, sha256=sha256, licence=licence)


#: The build of llama.cpp's release 1.2.0, and the OpenCode murmurent's own
#: checks were made with. Each checksum is the one GitHub shows for the file.
_LLAMA = "ggml-org/llama.cpp/releases/download/b13368/"
_OPENCODE = "anomalyco/opencode/releases/download/v2.5.1/"
_LLAMA_NEEDS = (("libgomp.so.1", "libgomp1"), ("libssl.so.3", "libssl3"), ("libstdc++.so.6", "libstdc++6"))
LLAMA_CARD = ReadyMade(
    "llama.cpp for NVIDIA cards", "llama_cpp_b13368_nvidia", PROGRAM,
    (_archive("llama.cpp", _LLAMA + "llama-b13368-bin-ubuntu-cuda-12.8-x64.tar.gz", 242_645_820,
              "ded84158a9ea5af84349398dee449a17ab266584a2aa77ddfd1cf8dd7729cf82"),
     _archive("NVIDIA's libraries for llama.cpp", _LLAMA + "cudart-llama-b13368-bin-ubuntu-cuda-12.8-x64.tar.gz",
              594_379_620, "c9bd3c9415eecbd5295e160845264d153e6715977be83b3469130d2900f5bc22", "NVIDIA's own")), _LLAMA_NEEDS)
LLAMA_PLAIN = {
    "x86_64": ReadyMade("llama.cpp", "llama_cpp_b13368", PROGRAM, (
        _archive("llama.cpp", _LLAMA + "llama-b13368-bin-ubuntu-x64.tar.gz", 24_501_903,
                 "20bc773e5520fd593df1cd7f51d9845f4b7e565296fbda940db739727358ba83"),), _LLAMA_NEEDS),
    "aarch64": ReadyMade("llama.cpp", "llama_cpp_b13368", PROGRAM, (
        _archive("llama.cpp", _LLAMA + "llama-b13368-bin-ubuntu-arm64.tar.gz", 19_904_357,
                 "d8d87879ea308f4f3e6bfcd2ed2b913e39da20d1da890958607be6aa51494580"),), _LLAMA_NEEDS)}
OPENCODE = {
    "x86_64": ReadyMade("OpenCode", "opencode_2.5.1", "opencode", (
        _archive("OpenCode", _OPENCODE + "opencode-linux-x64.tar.gz", 134_247_627,
                 "44fb9fb3de611c98ea42a1f5b5fc016952044f69afafd392b86f867b64291def"),)),
    "aarch64": ReadyMade("OpenCode", "opencode_2.5.1", "opencode", (
        _archive("OpenCode", _OPENCODE + "opencode-linux-arm64.tar.gz", 132_082_464,
                 "6afc1b953127381518082622e338aec53d4f11f4840d99c3123e3b8845f23372"),))}
#: The oldest NVIDIA driver the card's build works with, and the oldest C
#: library, which is Ubuntu 24.04's.
CARD_DRIVER = 530
CARD_LIBC = (2, 38)
#: A card with less memory than this (in MiB) would hold too little of the model.
CARD_LEAST = 5500


def programs_folder() -> Path:
    return Path.home() / ".murmurent" / "programs"


@dataclass(frozen=True)
class Card:
    name: str
    memory: int     # MiB
    driver: int
    place: int = 0      # among this computer's cards, counted from 0

    @property
    def fits(self) -> bool:
        return self.memory >= CARD_LEAST and self.driver >= CARD_DRIVER


@functools.lru_cache(maxsize=1)
def card() -> Card | None:
    """The first NVIDIA card here that the model can use, else the first."""
    # WSL keeps Windows' copy of the program here, not always on the path.
    program = shutil.which("nvidia-smi") or shutil.which("/usr/lib/wsl/lib/nvidia-smi")
    if not program:
        return None
    try:
        said = subprocess.run([program, "--query-gpu=memory.total,driver_version,name", "--format=csv,noheader,nounits"],
                              capture_output=True, text=True, timeout=30, check=True).stdout
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    cards = []
    for place, line in enumerate(said.splitlines()):
        with contextlib.suppress(ValueError):       # a card in trouble says [N/A]
            size, driver, name = line.split(",", 2)
            cards.append(Card(name.strip(), int(size), int(driver.split(".")[0]), place))
    return next((c for c in cards if c.fits), cards[0] if cards else None)


def _libc() -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", platform.libc_ver()[1])[:2])


def why_no_card() -> str:
    """Why the model will not use a graphics card, or "" when it will."""
    found = card()
    if platform.machine() != "x86_64" or found is None:
        return "no NVIDIA graphics card was found"
    if found.memory < CARD_LEAST:
        return f"the {found.name} has too little memory of its own"
    if found.driver < CARD_DRIVER:
        return f"the {found.name}'s driver is too old; update it from nvidia.com, then run this again to use the card"
    if _libc() < CARD_LIBC:
        return f"the {found.name} can be used from Ubuntu 24.04 on only, and this system is older"
    return ""


def ready_made(program: str) -> ReadyMade | None:
    """The copy murmurent can put here itself, or None (a Mac, or a computer
    its makers publish none for)."""
    if platform.system() != "Linux":
        return None
    if program == PROGRAM:
        return LLAMA_CARD if not why_no_card() else LLAMA_PLAIN.get(platform.machine())
    return OPENCODE.get(platform.machine())


def _whole(made: ReadyMade) -> bool:
    return os.access(made.place / made.program, os.X_OK)


def _go_first(folder: Path) -> None:
    now = os.environ.get("PATH", "").split(os.pathsep)
    os.environ["PATH"] = os.pathsep.join([str(folder), *(p for p in now if p != str(folder))])


def use_own_copies() -> None:
    """Have this run find the programs an earlier one put here: today's
    copies first, then any an earlier release or another card left."""
    for program in PROGRAMS:
        for old in sorted(programs_folder().glob(f"[!.]*/{program}")):
            _go_first(old.parent)
        made = ready_made(program)
        if made and _whole(made):
            _go_first(made.place)


def check_libraries(wanted: list[ReadyMade]) -> None:
    """Refuse, before the download, a system without a library they need."""
    lacks = []
    for library, package in dict.fromkeys(n for made in wanted for n in made.needs):
        try:
            ctypes.CDLL(library)
        except OSError:
            lacks.append(package)
    if lacks:
        if not shutil.which("apt"):
            raise LocalModelError(f"this system lacks {' and '.join(lacks)} (their names on Ubuntu), which llama.cpp "
                                  "needs. Install them, then run this again")
        raise LocalModelError(f"this system lacks {' and '.join(lacks)}, which llama.cpp needs. Install with the line "
                              f"below, which asks for your password, then run this again:\n\n"
                              f"    sudo apt update && sudo apt install -y {' '.join(lacks)}\n")


def check_programs_disk(wanted: list[ReadyMade]) -> None:
    """Refuse, before the download, a disk without room for the programs."""
    if wanted:      # packed and unpacked are both there for a moment
        _check_room(programs_folder(), 3 * sum(m.size for m in wanted), "the programs")


def put_here(made: ReadyMade, say: Callable[[str], None]) -> None:
    """Download, check and unpack a program into its own folder, whole or not
    at all, and have this run find it."""
    folder = programs_folder()
    folder.mkdir(parents=True, exist_ok=True)
    # Programs run from here, so no other account may add one.
    folder.chmod(0o700)
    with _alone(folder):        # from the first file to the last, so that two setups do not mix
        for left in folder.glob(".unpack_*"):
            shutil.rmtree(left, ignore_errors=True)
        if not _whole(made):
            _unpack(made, folder, say)
    _go_first(made.place)


def _unpack(made: ReadyMade, folder: Path, say: Callable[[str], None]) -> None:
    packed = folder / ".download"
    for archive in made.archives:
        say(f"Downloading {archive.title} ({archive.size / GB:.2f} GB).")
        download(archive, packed / archive.file, say)
    with tempfile.TemporaryDirectory(prefix=".unpack_", dir=folder) as tmp:
        new = Path(tmp) / "new"
        new.mkdir()
        for i, archive in enumerate(made.archives):
            out = Path(tmp) / str(i)
            try:
                with tarfile.open(packed / archive.file) as tar:
                    tar.extractall(out, filter="data")
            except tarfile.TarError as exc:
                raise LocalModelError(f"{archive.title} could not be unpacked ({exc})") from exc
            inner = list(out.iterdir()) if out.is_dir() else []
            # llama.cpp's archives hold one folder, OpenCode's the program itself.
            for item in (inner[0].iterdir() if len(inner) == 1 and inner[0].is_dir() else inner):
                item.rename(new / item.name)
        try:
            tried = subprocess.run([str(new / made.program), "--version"], capture_output=True, text=True,
                                   timeout=60, check=False)
            problem = "" if tried.returncode == 0 else (tried.stderr or tried.stdout).strip()[-300:] or "no message"
        except (OSError, subprocess.SubprocessError) as exc:
            problem = str(exc)
        if problem:
            raise LocalModelError(f"{made.title} does not run on this computer: {problem}")
        if made.place.exists():
            shutil.rmtree(made.place)       # a damaged one of murmurent's own
        new.rename(made.place)
    shutil.rmtree(packed, ignore_errors=True)


def find_brew() -> str | None:
    """Homebrew, also where a new terminal has not been told of it yet."""
    return shutil.which("brew") or next(
        (b for b in ("/opt/homebrew/bin/brew", "/home/linuxbrew/.linuxbrew/bin/brew") if os.access(b, os.X_OK)), None)


def install_programs(missing: list[str], server: str = "", say: Callable[[str], None] = lambda _t: None) -> None:
    for program in missing:
        if made := ready_made(program):
            put_here(made, say)
    missing = [p for p in missing if not ready_made(p)]
    if not missing:
        return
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
    _check_room(target.parent, still_to_fetch(target, model), "the model")


def _check_room(there: Path, needed: int, what: str) -> None:
    while not there.exists():
        if there.is_symlink():
            raise LocalModelError(f"{there} is a link to {os.readlink(there)}, which is not there. Connect that disk, "
                                  "or remove the link, then run this again")
        there = there.parent
    if not there.is_dir() or not os.access(there, os.W_OK | os.X_OK):
        raise LocalModelError(f"murmurent may not write in {there}, where {what} would go")
    short = needed + SPARE - shutil.disk_usage(there).free
    if short > 0:
        raise LocalModelError(f"the disk needs {short / GB:.1f} GB more free space for {what}. "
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
            raise LocalModelError("another download by this command is still running; let it finish, "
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
            raise LocalModelError(f"something other than {model.title} came back, perhaps the sign-in page of the network "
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
        say("Checking the download." + (" This takes a minute or so." if model.size > 2 * GB else ""))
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
