"""
Purpose: File a copy of a file so that nothing already filed can be replaced.
         The one place that states the rule "create, never replace" for data
         under ``immutable/`` and ``append_only/`` (rules/data-storage.md).
Author: Timothy Wu (with Claude Code)
Date: 2026-12-25
Input: A source file and the path its copy should have.
Output: The copy, checked against its source by SHA-256 and read-only when
        asked; the digest as a hex string. ``AlreadyFiled`` when a file is
        already at that path, with nothing changed.
"""

from __future__ import annotations

import errno
import hashlib
import os
import re
import secrets
import stat
from pathlib import Path

CHUNK_SIZE = 1 << 20

_READ_ONLY = stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH

# What ``os.link`` raises on a filesystem that has no hard links.
_NO_LINKS = {errno.EPERM, errno.ENOTSUP, errno.EOPNOTSUPP, errno.ENOSYS, errno.EXDEV}

# The longest file name most filesystems accept, in bytes.
_NAME_MAX = 255


class AlreadyFiled(Exception):
    """Something is already at the destination. Nothing was changed.

    ``dest`` is the path that was asked for. ``same_content`` is True when what
    is there is a regular file with the same bytes as the source, so the caller
    can treat it as already done. It is False for different bytes and for
    anything that is not a regular file (a folder, a link).
    """

    def __init__(self, dest: Path, same_content: bool) -> None:
        self.dest = Path(dest)
        self.same_content = bool(same_content)
        what = "the same content" if self.same_content else "different content"
        super().__init__(f"already filed with {what}: {self.dest}")


class FilingError(OSError):
    """The copy did not match its source after it was written. Nothing was filed."""


def sha256_of(path: Path) -> str:
    """Return the SHA-256 of ``path`` as a hex string."""
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(CHUNK_SIZE), b""):
            h.update(chunk)
    return h.hexdigest()


def file_new(src: Path, dest: Path, *, read_only: bool = True) -> str:
    """Copy ``src`` to ``dest``, which must not exist, and return its SHA-256.

    **A file under its final name is always a whole, checked copy.** The bytes
    are first written to a working file beside the destination, whose name
    starts with a dot and ends in ``.partial-<random>``. The working file is
    flushed to disk, read back, and its SHA-256 compared with the source's.
    Only then is it given its final name, with a hard link, which the
    operating system refuses when the name is taken. So a file that is
    already there cannot be replaced, also when two processes file the same
    name at once: the second one gets ``AlreadyFiled``. The working name is
    then removed; it is this function's own file, never one that was filed.

    Missing parent folders are made. The copy keeps the source's timestamps.
    It is made read-only (0444) when ``read_only`` is true, and otherwise
    keeps the source's permissions.

    Read-only is a courtesy and not the protection: some shared filesystems
    (the NFS export a lab's data root often sits on) keep their own
    permissions and ignore the change. What stops a replacement is how the
    file gets its name, which holds there too.

    If something is already at ``dest`` this raises ``AlreadyFiled`` and
    changes nothing. It never changes the mode of, truncates, renames or
    deletes an existing file.

    If the copy is interrupted (Ctrl-C, a full disk), nothing appears under
    the final name and the working file is removed, so running the same
    command again files the whole file. If the process is killed outright
    (or the terminal is closed), a ``.partial-`` file may stay behind; it is never mistaken for a filed copy
    and a person may remove it. If the copy does not match its source,
    ``FilingError`` is raised and nothing is filed.

    On a filesystem with no hard links the file is created directly under its
    final name instead (still exclusively, so nothing is replaced). There a
    copy that fails or is interrupted is taken away again, but a process that
    is killed outright leaves a partial file under the final name.
    """
    src = Path(src)
    dest = Path(dest)

    # The source is opened first, so a source that is missing or cannot be
    # read creates nothing at the destination, not even its folder.
    with open(src, "rb") as fh:
        src_stat = os.stat(src)
        if not stat.S_ISREG(src_stat.st_mode):
            raise IsADirectoryError(f"not a regular file: {src}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        if os.path.lexists(dest):
            raise AlreadyFiled(dest, _same_content(src, dest))
        mode = _READ_ONLY if read_only else stat.S_IMODE(src_stat.st_mode)

        work = dest.parent / _working_name(dest.name)
        fd = os.open(work, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        try:
            with os.fdopen(fd, "w+b") as out:
                digest = _copy_and_check(fh, out, dest)
                _finish(out.fileno(), src_stat, mode)
                try:
                    os.link(work, dest)
                except FileExistsError:
                    raise AlreadyFiled(dest, _same_content(src, dest)) from None
                except OSError as exc:
                    if exc.errno not in _NO_LINKS:
                        raise
                    fh.seek(0)
                    return _file_directly(fh, src, dest, src_stat, mode)
        finally:
            try:
                os.unlink(work)
            except OSError:
                # The working name could not be removed (a folder that allows
                # no deletes, say). What was filed is filed; the extra name is
                # harmless and a person may remove it.
                pass
    return digest


_WORKING_NAME = re.compile(r"^\..*\.partial-[0-9a-f]{12}$", re.DOTALL)


def is_working_name(name: str) -> bool:
    """True for the name ``file_new`` gives a copy while it is being written."""
    return bool(_WORKING_NAME.match(name))


def _working_name(name: str) -> str:
    """A hidden name for the copy while it is being written, short enough to be legal."""
    suffix = f".partial-{secrets.token_hex(6)}"
    room = _NAME_MAX - 1 - len(suffix.encode())
    kept = name.encode()[:room].decode("utf-8", errors="ignore")
    return f".{kept}{suffix}"


def _copy_and_check(fh, out, dest: Path) -> str:
    """Copy ``fh`` into ``out``, flush it to disk, read it back, return the digest."""
    h = hashlib.sha256()
    for chunk in iter(lambda: fh.read(CHUNK_SIZE), b""):
        h.update(chunk)
        out.write(chunk)
    out.flush()
    os.fsync(out.fileno())
    out.seek(0)
    back = hashlib.sha256()
    for chunk in iter(lambda: out.read(CHUNK_SIZE), b""):
        back.update(chunk)
    if back.hexdigest() != h.hexdigest():
        raise FilingError(f"the copy does not match its source: {dest}")
    return h.hexdigest()


def _finish(fd: int, src_stat: os.stat_result, mode: int) -> None:
    """Set the timestamps and permissions on the open file, not through its name.

    Going through the open file means a name swapped for a link in the
    meantime cannot send the change to another file.
    """
    try:
        os.utime(fd, ns=(src_stat.st_atime_ns, src_stat.st_mtime_ns))
    except (OSError, TypeError, NotImplementedError):
        pass  # timestamps are a courtesy; the bytes are what was checked
    try:
        os.fchmod(fd, mode)
    except OSError:
        pass  # some shared filesystems refuse; see the note on read-only above


def _file_directly(fh, src: Path, dest: Path, src_stat: os.stat_result, mode: int) -> str:
    """The route for a filesystem with no hard links: create ``dest`` itself, exclusively."""
    try:
        fd = os.open(dest, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    except FileExistsError:
        raise AlreadyFiled(dest, _same_content(src, dest)) from None
    with os.fdopen(fd, "w+b") as out:
        try:
            digest = _copy_and_check(fh, out, dest)
        except BaseException:
            # The copy failed or was stopped. The file under the final name is
            # the one this call created a moment ago and never finished, so it
            # is taken away again; nothing that was filed before is touched.
            _remove_own(out.fileno(), dest)
            raise
        _finish(out.fileno(), src_stat, mode)
    return digest


def _remove_own(fd: int, dest: Path) -> None:
    """Remove ``dest`` only if it is still the very file open as ``fd``."""
    try:
        mine = os.fstat(fd)
        there = os.lstat(dest)
        if (mine.st_dev, mine.st_ino) == (there.st_dev, there.st_ino):
            os.unlink(dest)
    except OSError:
        pass


def _same_content(src: Path, dest: Path) -> bool:
    """True when ``dest`` is a regular file with the same bytes as ``src``."""
    try:
        if dest.is_symlink() or not dest.is_file():
            return False
        if dest.stat().st_size != src.stat().st_size:
            return False
        return sha256_of(dest) == sha256_of(src)
    except OSError:
        return False
