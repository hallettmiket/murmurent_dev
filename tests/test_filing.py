"""Tests for :mod:`murmurent.core.filing`: a filed copy is never replaced."""

from __future__ import annotations

import hashlib
import os
import stat
from pathlib import Path

import pytest

from murmurent.core import filing
from murmurent.core.filing import AlreadyFiled, FilingError, file_new, sha256_of


def _mode(path: Path) -> int:
    return stat.S_IMODE(os.stat(path).st_mode)


def test_sha256_of_matches_hashlib(tmp_path):
    f = tmp_path / "a.bin"
    f.write_bytes(b"abc" * 1000)
    assert sha256_of(f) == hashlib.sha256(b"abc" * 1000).hexdigest()


def test_sha256_of_empty_file(tmp_path):
    f = tmp_path / "empty"
    f.write_bytes(b"")
    assert sha256_of(f) == hashlib.sha256(b"").hexdigest()


def test_file_new_copies_checks_and_makes_read_only(tmp_path):
    src = tmp_path / "plate.csv"
    src.write_bytes(b"well,value\nA1,0.9\n")
    dest = tmp_path / "filed" / "deep" / "plate.csv"

    digest = file_new(src, dest)

    assert dest.read_bytes() == src.read_bytes()
    assert digest == hashlib.sha256(src.read_bytes()).hexdigest()
    assert _mode(dest) == 0o444
    assert src.read_bytes() == b"well,value\nA1,0.9\n"  # the source is untouched
    assert _mode(src) & stat.S_IWUSR  # and still writable


def test_file_new_can_leave_the_copy_writable(tmp_path):
    src = tmp_path / "qc.html"
    src.write_text("<html/>")
    src.chmod(0o640)
    dest = tmp_path / "out" / "qc.html"
    file_new(src, dest, read_only=False)
    assert _mode(dest) == 0o640


def test_file_new_keeps_the_source_timestamp(tmp_path):
    src = tmp_path / "a.txt"
    src.write_text("x")
    os.utime(src, (1_600_000_000, 1_600_000_000))
    dest = tmp_path / "out" / "a.txt"
    file_new(src, dest)
    assert int(dest.stat().st_mtime) == 1_600_000_000


def test_file_new_handles_an_empty_file(tmp_path):
    src = tmp_path / "empty.txt"
    src.write_bytes(b"")
    dest = tmp_path / "out" / "empty.txt"
    assert file_new(src, dest) == hashlib.sha256(b"").hexdigest()
    assert dest.read_bytes() == b""


def test_file_new_handles_a_file_larger_than_one_chunk(tmp_path, monkeypatch):
    monkeypatch.setattr(filing, "CHUNK_SIZE", 16)
    body = bytes(range(256)) * 3
    src = tmp_path / "big.bin"
    src.write_bytes(body)
    dest = tmp_path / "out" / "big.bin"
    assert file_new(src, dest) == hashlib.sha256(body).hexdigest()
    assert dest.read_bytes() == body


def test_existing_file_with_same_content_is_left_alone(tmp_path):
    src = tmp_path / "a.csv"
    src.write_bytes(b"same")
    dest = tmp_path / "out" / "a.csv"
    file_new(src, dest)
    before = os.stat(dest)

    with pytest.raises(AlreadyFiled) as info:
        file_new(src, dest)

    assert info.value.same_content is True
    assert info.value.dest == dest
    after = os.stat(dest)
    assert dest.read_bytes() == b"same"
    assert (after.st_mode, after.st_mtime_ns, after.st_ino) == (
        before.st_mode,
        before.st_mtime_ns,
        before.st_ino,
    )


def test_existing_file_with_different_content_is_never_replaced(tmp_path):
    first = tmp_path / "v1" / "a.csv"
    first.parent.mkdir()
    first.write_bytes(b"the original")
    second = tmp_path / "v2" / "a.csv"
    second.parent.mkdir()
    second.write_bytes(b"a later, different file")
    dest = tmp_path / "out" / "a.csv"
    file_new(first, dest)
    before = os.stat(dest)

    with pytest.raises(AlreadyFiled) as info:
        file_new(second, dest)

    assert info.value.same_content is False
    after = os.stat(dest)
    assert dest.read_bytes() == b"the original"
    assert stat.S_IMODE(after.st_mode) == 0o444
    assert (after.st_mtime_ns, after.st_ino) == (before.st_mtime_ns, before.st_ino)


def test_same_size_different_content_is_different(tmp_path):
    a = tmp_path / "a"
    b = tmp_path / "b"
    a.write_bytes(b"AAAA")
    b.write_bytes(b"BBBB")
    dest = tmp_path / "out" / "x"
    file_new(a, dest)
    with pytest.raises(AlreadyFiled) as info:
        file_new(b, dest)
    assert info.value.same_content is False
    assert dest.read_bytes() == b"AAAA"


def test_existing_writable_file_is_not_replaced_either(tmp_path):
    src = tmp_path / "a.csv"
    src.write_bytes(b"new")
    dest = tmp_path / "out" / "a.csv"
    dest.parent.mkdir()
    dest.write_bytes(b"old")
    dest.chmod(0o664)
    with pytest.raises(AlreadyFiled):
        file_new(src, dest)
    assert dest.read_bytes() == b"old"
    assert _mode(dest) == 0o664


def test_a_folder_at_the_destination_is_already_filed_not_the_same(tmp_path):
    src = tmp_path / "a.csv"
    src.write_bytes(b"x")
    dest = tmp_path / "out" / "a.csv"
    dest.mkdir(parents=True)
    with pytest.raises(AlreadyFiled) as info:
        file_new(src, dest)
    assert info.value.same_content is False
    assert dest.is_dir()


def test_a_link_at_the_destination_is_not_followed(tmp_path):
    src = tmp_path / "a.csv"
    src.write_bytes(b"new bytes")
    elsewhere = tmp_path / "elsewhere.csv"
    elsewhere.write_bytes(b"new bytes")
    dest = tmp_path / "out" / "a.csv"
    dest.parent.mkdir()
    dest.symlink_to(elsewhere)

    with pytest.raises(AlreadyFiled) as info:
        file_new(src, dest)

    assert info.value.same_content is False  # a link is never "the same file"
    assert dest.is_symlink()
    assert elsewhere.read_bytes() == b"new bytes"


def test_a_dangling_link_at_the_destination_is_not_written_through(tmp_path):
    src = tmp_path / "a.csv"
    src.write_bytes(b"x")
    target = tmp_path / "not_there.csv"
    dest = tmp_path / "out" / "a.csv"
    dest.parent.mkdir()
    dest.symlink_to(target)
    with pytest.raises(AlreadyFiled):
        file_new(src, dest)
    assert not target.exists()


def test_a_missing_source_creates_nothing_at_the_destination(tmp_path):
    dest = tmp_path / "out" / "a.csv"
    with pytest.raises(FileNotFoundError):
        file_new(tmp_path / "no_such_file", dest)
    assert not dest.exists()
    assert not dest.parent.exists()


def test_a_folder_as_source_creates_nothing_at_the_destination(tmp_path):
    src = tmp_path / "a_folder"
    src.mkdir()
    dest = tmp_path / "out" / "a.csv"
    with pytest.raises(OSError):
        file_new(src, dest)
    assert not dest.exists()


def _leftovers(folder):
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


def test_interrupted_copy_files_nothing_and_a_second_try_files_the_whole_file(
    tmp_path, monkeypatch
):
    src = tmp_path / "a.bin"
    src.write_bytes(b"0123456789" * 10)
    dest = tmp_path / "out" / "a.bin"

    def boom(_fd):
        raise OSError("disk full")

    monkeypatch.setattr(filing.os, "fsync", boom)
    with pytest.raises(OSError):
        file_new(src, dest)
    monkeypatch.undo()

    # Nothing under the final name, and the working file is gone too.
    assert _leftovers(dest.parent) == []

    digest = file_new(src, dest)
    assert dest.read_bytes() == src.read_bytes()
    assert digest == sha256_of(src)
    assert _leftovers(dest.parent) == ["a.bin"]


def test_ctrl_c_part_way_files_nothing(tmp_path, monkeypatch):
    src = tmp_path / "a.bin"
    src.write_bytes(b"x" * 4000)
    dest = tmp_path / "out" / "a.bin"
    monkeypatch.setattr(filing, "CHUNK_SIZE", 256)
    real_fsync = filing.os.fsync

    def stop(_fd):
        raise KeyboardInterrupt

    monkeypatch.setattr(filing.os, "fsync", stop)
    with pytest.raises(KeyboardInterrupt):
        file_new(src, dest)
    monkeypatch.setattr(filing.os, "fsync", real_fsync)
    assert _leftovers(dest.parent) == []


def test_copy_that_does_not_match_its_source_files_nothing(tmp_path, monkeypatch):
    src = tmp_path / "a.bin"
    src.write_bytes(b"payload")
    dest = tmp_path / "out" / "a.bin"

    class Liar:
        """A hash whose answer differs each time, so the read-back never matches."""

        count = 0

        def __init__(self, *_a):
            Liar.count += 1
            self.n = Liar.count

        def update(self, _b):
            pass

        def hexdigest(self):
            return f"{self.n:064d}"

    monkeypatch.setattr(filing.hashlib, "sha256", Liar)
    with pytest.raises(FilingError):
        file_new(src, dest)
    monkeypatch.undo()
    assert _leftovers(dest.parent) == []


def test_no_working_file_is_left_after_a_normal_copy(tmp_path):
    src = tmp_path / "a.csv"
    src.write_text("a,b\n", encoding="utf-8")
    dest = tmp_path / "out" / "a.csv"
    file_new(src, dest)
    assert _leftovers(dest.parent) == ["a.csv"]
    assert dest.stat().st_nlink == 1


def test_a_name_at_the_length_limit_can_be_filed(tmp_path):
    name = "n" * 251 + ".csv"
    src = tmp_path / name
    src.write_text("x", encoding="utf-8")
    dest = tmp_path / "out" / name
    file_new(src, dest)
    assert _leftovers(dest.parent) == [name]


def test_without_read_only_the_copy_keeps_the_source_permissions(tmp_path):
    src = tmp_path / "a.csv"
    src.write_text("x", encoding="utf-8")
    src.chmod(0o640)
    dest = tmp_path / "out" / "a.csv"
    file_new(src, dest, read_only=False)
    assert _mode(dest) == 0o640


def test_filesystem_without_hard_links_still_never_replaces(tmp_path, monkeypatch):
    import errno

    def no_links(_a, _b, **_k):
        raise OSError(errno.EPERM, "Operation not permitted")

    monkeypatch.setattr(filing.os, "link", no_links)
    src = tmp_path / "a.csv"
    src.write_text("first", encoding="utf-8")
    dest = tmp_path / "out" / "a.csv"
    digest = file_new(src, dest)
    assert dest.read_text(encoding="utf-8") == "first"
    assert digest == sha256_of(src)
    assert _mode(dest) == 0o444
    assert _leftovers(dest.parent) == ["a.csv"]

    other = tmp_path / "b.csv"
    other.write_text("second", encoding="utf-8")
    with pytest.raises(AlreadyFiled) as info:
        file_new(other, dest)
    assert info.value.same_content is False
    assert dest.read_text(encoding="utf-8") == "first"


def test_mode_and_times_are_not_sent_through_a_swapped_name(tmp_path, monkeypatch):
    """The mode is set on the open file, so a link put at the name gets nothing."""
    src = tmp_path / "a.csv"
    src.write_text("x", encoding="utf-8")
    victim = tmp_path / "victim.txt"
    victim.write_text("keep", encoding="utf-8")
    victim.chmod(0o660)
    before = victim.stat()
    dest = tmp_path / "out" / "a.csv"

    real_link = filing.os.link

    def link_then_swap(a, b, **k):
        real_link(a, b, **k)
        # Someone swaps the final name for a link straight after it appears.
        filing.os.unlink(b)
        filing.os.symlink(victim, b)

    monkeypatch.setattr(filing.os, "link", link_then_swap)
    file_new(src, dest)
    after = victim.stat()
    assert stat.S_IMODE(after.st_mode) == 0o660
    assert after.st_mtime_ns == before.st_mtime_ns



def test_fallback_copy_that_fails_its_check_leaves_nothing(tmp_path, monkeypatch):
    import errno

    def no_links(_a, _b, **_k):
        raise OSError(errno.EOPNOTSUPP, "Operation not supported")

    monkeypatch.setattr(filing.os, "link", no_links)
    src = tmp_path / "a.bin"
    src.write_bytes(b"payload" * 50)
    dest = tmp_path / "out" / "a.bin"

    calls = {"n": 0}
    real = filing._copy_and_check

    def fail_second(fh, out, d):
        calls["n"] += 1
        if calls["n"] == 2:  # the direct copy under the final name
            out.write(b"half")
            out.flush()
            raise FilingError(f"the copy does not match its source: {d}")
        return real(fh, out, d)

    monkeypatch.setattr(filing, "_copy_and_check", fail_second)
    with pytest.raises(FilingError):
        file_new(src, dest)
    monkeypatch.undo()
    assert _leftovers(dest.parent) == []


def test_file_is_filed_when_its_working_name_cannot_be_removed(tmp_path, monkeypatch):
    src = tmp_path / "a.csv"
    src.write_text("x", encoding="utf-8")
    dest = tmp_path / "out" / "a.csv"

    def refuse(_p):
        raise PermissionError("no deletes here")

    monkeypatch.setattr(filing.os, "unlink", refuse)
    digest = file_new(src, dest)
    monkeypatch.undo()
    assert digest == sha256_of(src)
    assert dest.read_text(encoding="utf-8") == "x"


@pytest.mark.parametrize(
    "name, expected",
    [
        (".plate.csv.partial-0123456789ab", True),
        (".partial-0123456789ab", False),
        ("plate.csv.partial-0123456789ab", False),
        (".plate.csv.partial-xyz", False),
        ("plate.csv", False),
    ],
)
def test_is_working_name(name, expected):
    assert filing.is_working_name(name) is expected
