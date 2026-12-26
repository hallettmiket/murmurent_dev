"""
Purpose: The push check of the shared issue queue (``murmurent queue
         submit``). Before a branch that a session worked on is pushed, this
         module reads every commit on it and the whole difference from the
         default branch, and stops the push in two cases:

         NEEDS PERSON: the branch touches a file that decides what runs on
         other people's computers (workflows, Claude Code and editor
         settings, packaging, hooks, agents, rules, the queue's own checks,
         and the like), or makes a file executable.

         FAILED: the branch holds a symbolic link or a submodule, a new
         binary file, a file over 1 MB, a path under the data root, a file
         with a secret-shaped name, a path the default branch's
         ``.gitignore`` ignores, a merge commit, a line that silences the
         secret scan, a secret-scan finding, or this computer's home folder,
         login name, host name or data root, in any added line or commit
         message. A scan that could not finish also counts as FAILED.

         It reads the range itself with git, commit by commit, because
         ``secret_scan.scan_history`` takes no range, gives up after 500
         commits or 8 seconds, and does not read merge commits.

         It is a guardrail for an agent's mistake, not a security perimeter.
Author: Timothy Wu (with Claude Code)
Date: 2026-12-25
Input: A git worktree; the commit at the tip of the freshly fetched default
       branch; the default branch's ``.gitignore`` text and the repository's
       extra ``needs_person_paths``, both read from GitHub by the caller and
       never from the worktree.
Output: :class:`GateResult`: the verdict, counts for the public report (no
        paths, no names), and the details for the member's own terminal.
Usage: from murmurent.core import queue_gate
       result = queue_gate.check(worktree, tip=commit, gitignore=text)
       Guide: docs/issue_queue.md
"""
from __future__ import annotations

import fnmatch
import os
import re
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from . import queue_text as _qt
from . import secret_scan as _scan

RESULT_PERSON = "NEEDS PERSON"
RESULT_FAILED = "FAILED"
MAX_FILE_BYTES = 1024 * 1024

#: Folders that stop a push wherever they sit in the tree: settings of
#: GitHub, of Claude Code and the other agent programs, of editors, and
#: folders of git hooks.
DIRS_ANYWHERE: tuple[str, ...] = (
    ".github", ".claude", ".vscode", ".githooks", ".husky", ".agents", ".cursor",
    ".devcontainer")
#: Folders that stop a push at the top of the repository.
DIRS_AT_TOP: tuple[str, ...] = (
    "overrides", "scripts", "agents", "rules", "skills", "output_styles", "templates",
    "release", "hooks", "requirements", "src/murmurent/hooks", "src/murmurent/mcp")
#: File names that stop a push, in any folder: git, a shell, a test run, an
#: agent program or a build tool reads each of them wherever it finds one.
NAMES: tuple[str, ...] = (
    ".mcp.json", ".murmurent.yaml", ".gitignore", ".gitattributes", ".gitmodules",
    "pyproject.toml", "uv.lock", "setup.py", "setup.cfg", "makefile", "conftest.py",
    "claude.md", "agents.md", "gemini.md", "mkdocs.yml", ".pre-commit-config.yaml",
    "pytest.ini", "tox.ini", "noxfile.py", "sitecustomize.py", "usercustomize.py", ".envrc",
    "environment.yml", "package.json", ".rprofile")
NAME_PATTERNS: tuple[str, ...] = ("requirements*.txt", "dockerfile*")
#: Single files: the queue's own code and checks, the secret scan, the
#: program that installs the hooks, and the file that makes ``tests`` load.
PATH_PATTERNS: tuple[str, ...] = (
    "src/murmurent/core/harness_*.py", "src/murmurent/core/queue_gate.py",
    "src/murmurent/core/queue_text.py", "src/murmurent/core/issue_queue.py",
    "src/murmurent/core/secret_scan.py", "src/murmurent/commands/install_cmd.py",
    "src/murmurent/commands/queue_cmd.py", "tests/__init__.py")

_GOVERNED = re.compile(r"(?:^|/)(?:immutable|append_only|raw|refined)/")
_TESTS = re.compile(r"(?:^|/)tests?/|(?:^|/)test_[^/]*$|_test\.[a-z]+$|(?:^|/)conftest\.py$"
                    r"|\.(?:test|spec)\.[a-z]+$", re.I)
_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")
_SYMLINK, _SUBMODULE, _RUNS = "120000", "160000", "100755"


class GateRefused(RuntimeError):
    """The check would not run at all; the message says why."""


class _Unfinished(RuntimeError):
    """The scan could not finish. Counts as FAILED, never as a pass."""


@dataclass
class Finding:
    """One reason the push is stopped. ``where`` and ``detail`` are for the
    member's own terminal and are never posted."""

    kind: str
    where: str
    detail: str = ""

    def line(self) -> str:
        return f"{self.kind}: {self.where}" + (f" ({self.detail})" if self.detail else "")


@dataclass
class GateResult:
    base: str = ""
    head: str = ""
    commits: int = 0
    sensitive: list[str] = field(default_factory=list)
    failures: list[Finding] = field(default_factory=list)
    files_changed: int = 0
    insertions: int = 0
    deletions: int = 0
    tests_changed: int = 0
    tests_deleted: int = 0
    identities: list[str] = field(default_factory=list)
    made_to_run: list[str] = field(default_factory=list)
    messages: list[str] = field(default_factory=list)
    unfinished: bool = False

    @property
    def result(self) -> str:
        """"" when the branch may be pushed, else the result the run ends with."""
        if self.failures or self.unfinished:
            return RESULT_FAILED
        return RESULT_PERSON if self.sensitive else ""

    def summary(self) -> str:
        """One line for the public report: counts only, never a path."""
        n, s = self.commits, len(self.sensitive)
        text = (f"{n} commit{'' if n == 1 else 's'} read; "
                f"{s} sensitive path{'' if s == 1 else 's'}; ")
        text += "the scan could not finish" if self.unfinished else "nothing skipped"
        if self.failures:
            f = len(self.failures)
            text += f"; {f} problem{'' if f == 1 else 's'} found"
        if self.result:
            text += "; not pushed"
        return text

    def local_lines(self, names: bool = True) -> list[str]:
        """Everything found, with paths, for the member's own terminal.
        ``names=False`` leaves out the names the commits carry, for when
        they were already shown."""
        lines: list[str] = []
        if self.sensitive:
            lines.append("These paths decide what runs on other people's computers, so a "
                         "person takes this change from here:")
            lines += [f"  {p}" + ("   (made executable)" if p in self.made_to_run else "")
                      for p in self.sensitive]
        if self.failures:
            lines.append("The branch is not pushed because of:")
            lines += [f"  {f.line()}" for f in self.failures]
        if self.identities and names:
            lines.append("The commits carry these names and addresses, which become public "
                         "when the branch is pushed:")
            lines += [f"  {i}" for i in self.identities]
        return lines


# ---- which paths stop a push --------------------------------------------------------------

def needs_person(path: str, extra: tuple[str, ...] | list[str] = ()) -> bool:
    """True when a change to ``path`` must be looked at by a person before
    it is pushed. Compared without regard to case, as some file systems do."""
    low = path.casefold().strip("/")
    parts = low.split("/")
    base = parts[-1]
    if any(part in DIRS_ANYWHERE for part in parts):
        return True
    if any(low == d or low.startswith(d + "/") for d in DIRS_AT_TOP):
        return True
    if base in NAMES or any(fnmatch.fnmatchcase(base, p) for p in NAME_PATTERNS):
        return True
    if any(fnmatch.fnmatchcase(low, p) for p in PATH_PATTERNS):
        return True
    for raw in extra:
        pattern = str(raw).casefold().strip().lstrip("/")
        if not pattern:
            continue
        if pattern.endswith("/"):
            if low.startswith(pattern) or low == pattern.rstrip("/"):
                return True
        elif fnmatch.fnmatchcase(low, pattern) or fnmatch.fnmatchcase(base, pattern):
            return True
    return False


def is_test_file(path: str) -> bool:
    return bool(_TESTS.search(path))


def _secret_shaped(path: str) -> bool:
    from ..commands.project_push_cmd import _secret_shaped as shaped
    return shaped(path)


# ---- git ----------------------------------------------------------------------------------

def _run(args: list[str], cwd: Path, *, data: bytes | None = None, timeout: int = 120,
         ok: tuple[int, ...] = (0,)) -> bytes:
    # The same surroundings as every other git command of the queue
    # (issue_queue.GIT_SETTINGS): no ``GIT_`` variable left behind by a hook
    # or a shell, the whole list of settings the queue switches off, the
    # member's own ssh program, no fetching of a missing file, and the real
    # commits where `git replace` shows others (a push sends the real ones).
    from .issue_queue import QueueError, _git_env   # here: issue_queue imports this module

    try:
        env = _git_env()
    except QueueError as exc:      # the member's own ssh program could not be read
        raise _Unfinished(str(exc)) from None
    env["LC_ALL"] = "C"
    try:
        done = subprocess.run(["git", "-c", "core.quotepath=off", *args], cwd=str(cwd),
                              capture_output=True, input=data, timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        raise _Unfinished(f"git {args[0]} did not finish in time") from None
    except OSError as exc:
        raise _Unfinished(f"git could not be run ({exc.__class__.__name__})") from None
    if done.returncode not in ok:
        raise _Unfinished(f"git {args[0]} failed")
    out = done.stdout
    return out if isinstance(out, bytes) else str(out or "").encode("utf-8")


def _text(raw: bytes) -> str:
    return raw.decode("utf-8", errors="replace")


def loaded_from(worktree: Path) -> bool:
    """True when the running ``murmurent`` is the copy inside ``worktree``:
    the branch under check could then have changed the check itself."""
    import murmurent

    try:
        here = Path(murmurent.__file__).resolve()
        tree = Path(worktree).resolve()
    except OSError:
        return True
    return here == tree or tree in here.parents


def ignored_by(paths: list[str], gitignore: str | None) -> set[str]:
    """Which of ``paths`` the given ``.gitignore`` text ignores. Judged in an
    empty scratch repository holding only that text, so that nothing in the
    worktree, and no setting of this computer, changes the answer."""
    if not gitignore or not gitignore.strip() or not paths:
        return set()
    with tempfile.TemporaryDirectory(prefix="murmurent-queue-") as scratch:
        folder = Path(scratch)
        _run(["init", "-q"], folder)
        (folder / ".gitignore").write_text(gitignore, encoding="utf-8")
        out = _run(["-c", "core.excludesFile=", "check-ignore", "--no-index", "-z", "--stdin"],
                   folder, data=b"\0".join(p.encode("utf-8") for p in paths) + b"\0",
                   ok=(0, 1))
    return {_text(p) for p in out.split(b"\0") if p}


@dataclass
class _Change:
    status: str
    old_mode: str
    new_mode: str
    new_blob: str
    path: str


def _raw_changes(out: bytes) -> list[_Change]:
    """Parse ``--raw -z`` records: ``:old new oldsha newsha S`` NUL path NUL."""
    changes: list[_Change] = []
    parts = out.split(b"\0")
    at = 0
    while at < len(parts):
        head = _text(parts[at])
        at += 1
        if not head.startswith(":"):
            continue
        fields = head[1:].split()
        if len(fields) != 5 or at >= len(parts):
            raise _Unfinished("git's list of changes was not in the expected form")
        changes.append(_Change(status=fields[4][:1], old_mode=fields[0], new_mode=fields[1],
                               new_blob=fields[3], path=_text(parts[at])))
        at += 1
    return changes


def _added_lines(patch: bytes) -> list[tuple[str, int, str]]:
    """``(path, line number, text)`` for every line a patch adds."""
    out: list[tuple[str, int, str]] = []
    path, number, in_hunk = "", 0, False
    for raw in patch.split(b"\n"):
        line = _text(raw)
        if line.startswith("diff --git "):
            path, in_hunk = "", False
            continue
        if not in_hunk and line.startswith("+++ "):
            path = line[6:] if line.startswith("+++ b/") else line[4:]
            continue
        found = _HUNK.match(line)
        if found:
            number, in_hunk = int(found.group(1)), True
            continue
        if in_hunk and line.startswith("+"):
            out.append((path, number, line[1:]))
            number += 1
    return out


def _scan_text(text: str, where: str, lineno: int, local: dict, failures: list[Finding],
               commit: str) -> None:
    """One added line, or one line of a commit message."""
    at = f"{where}:{lineno}" if lineno else where
    tag = f"commit {commit[:7]}"
    if _scan._ALLOWLIST_RE.search(text):
        failures.append(Finding("a line that silences the secret scan", at, tag))
        return
    for hit in _scan.scan_line(text, where, lineno, commit=commit):
        failures.append(Finding("something that looks like a secret", at,
                                f"{hit.rule} {hit.redacted}, {tag}"))
    for found in _qt.local_found(text, local):
        failures.append(Finding(found, at, tag))


# ---- the check ----------------------------------------------------------------------------

def check(worktree: Path | str, *, tip: str, extra_paths: tuple[str, ...] | list[str] = (),
          gitignore: str | None = None, env: dict[str, str] | None = None,
          local: dict[str, list[str]] | None = None) -> GateResult:
    """Read every commit between the merge base with ``tip`` and ``HEAD``,
    and the whole difference, and say whether the branch may be pushed.

    Raises :class:`GateRefused` when murmurent itself is loaded from inside
    the worktree. Anything else that goes wrong is a FAILED result.
    """
    worktree = Path(worktree)
    if loaded_from(worktree):
        raise GateRefused(
            "murmurent itself is being loaded from inside the worktree it would check, so the "
            "branch could have changed the check. Run this with your usual murmurent command, "
            "not with one started from this copy")
    result = GateResult()
    local = _qt.local_words(env) if local is None else local
    from . import issue_queue as _queue   # here, because issue_queue imports this module

    try:
        try:
            # A clone holding only part of the files is read without
            # fetching what it lacks; a git that cannot promise that is not
            # used on one.
            _queue.refuse_lazy_fetch(worktree)
        except _queue.QueueError as exc:
            raise _Unfinished(str(exc)) from None
        _check(worktree, tip, tuple(extra_paths), gitignore, local, env, result)
    except _Unfinished as exc:
        result.unfinished = True
        said = str(exc)
        try:
            partial = "--filter" not in said and _queue.is_partial(worktree)
        except _queue.QueueError:      # git's surroundings could not be put together
            partial = False
        if partial:
            said += ". " + _queue.PARTIAL_CLONE
        result.failures.append(Finding("the scan could not finish", said))
    return result


def _check(worktree: Path, tip: str, extra: tuple[str, ...], gitignore: str | None,
           local: dict, env: dict | None, result: GateResult) -> None:
    result.head = _text(_run(["rev-parse", "--verify", "HEAD^{commit}"], worktree)).strip()
    result.base = _text(_run(["merge-base", tip, "HEAD"], worktree)).strip()
    if not result.base:
        raise _Unfinished("the branch shares no history with the default branch")
    span = f"{result.base}..HEAD"
    commits = _text(_run(["rev-list", "--reverse", span], worktree)).split()
    result.commits = len(commits)
    failures = result.failures
    for sha in _text(_run(["rev-list", "--merges", span], worktree)).split():
        failures.append(Finding("a merge commit", f"commit {sha[:7]}"))

    # Who the commits say made them, and what they say.
    meta = _text(_run(["log", "--reverse", "--format=%H%x00%an <%ae>%x00%cn <%ce>%x00%B%x01",
                       span], worktree))
    entries = [e.lstrip("\n") for e in meta.split("\x01") if e.strip()]
    if len(entries) != len(commits):
        raise _Unfinished("the commit messages could not be read one by one")
    names_only = {"folders": local.get("folders", []), "words": local.get("hosts", [])}
    for entry in entries:
        parts = entry.split("\x00")
        if len(parts) != 4:
            raise _Unfinished("a commit's details were not in the expected form")
        sha, author, committer, message = parts
        for who in (author, committer):
            if who not in result.identities:
                result.identities.append(who)
                for found in _qt.local_found(who, names_only):
                    failures.append(Finding(found, "the name or address a commit is signed "
                                            "with", f"commit {sha[:7]}"))
        result.messages.append(message.strip())
        for n, line in enumerate(message.splitlines(), 1):
            _scan_text(line, "commit message", 0, local, failures, sha)

    # Every commit: what it touched, and every line it added.
    touched: dict[str, set[str]] = {}
    blobs: dict[str, str] = {}                       # blob id -> a path that held it
    new_blobs: dict[str, str] = {}                   # blob id -> a NEW path that held it
    made_to_run: set[str] = set()
    flagged: set[tuple[str, str]] = set()
    for sha in commits:
        raw = _run(["diff-tree", "-r", "-m", "--raw", "-z", "--no-renames", "--no-commit-id",
                    "--root", sha], worktree)
        for change in _raw_changes(raw):
            touched.setdefault(change.path, set()).add(change.status)
            for kind, mode in (("a symbolic link", _SYMLINK), ("a submodule", _SUBMODULE)):
                hit = change.new_mode == mode or (mode == _SUBMODULE and change.old_mode == mode)
                if hit and (kind, change.path) not in flagged:
                    flagged.add((kind, change.path))
                    failures.append(Finding(kind, change.path, f"commit {sha[:7]}"))
            if change.status != "D" and change.new_mode.startswith("100"):
                blobs.setdefault(change.new_blob, change.path)
                if change.status == "A":
                    new_blobs.setdefault(change.new_blob, change.path)
            if change.new_mode == _RUNS and change.old_mode != _RUNS:
                made_to_run.add(change.path)
        patch = _run(["show", "--format=", "--no-renames", "--no-textconv", "--no-ext-diff",
                      "--no-color", "--text", "-U0", "-m", sha], worktree, timeout=300)
        for path, number, text in _added_lines(patch):
            _scan_text(text, path, number, local, failures, sha)

    # The whole difference: the numbers for the report.
    for change in _raw_changes(_run(["diff", "--raw", "-z", "--no-renames", result.base, "HEAD"],
                                    worktree)):
        touched.setdefault(change.path, set()).add(change.status)
        result.files_changed += 1
        if is_test_file(change.path):
            if change.status == "D":
                result.tests_deleted += 1
            else:
                result.tests_changed += 1
    for row in _text(_run(["diff", "--numstat", "--no-renames", result.base, "HEAD"],
                          worktree)).splitlines():
        added, removed = (row.split("\t") + ["", ""])[:2]
        result.insertions += int(added) if added.isdigit() else 0
        result.deletions += int(removed) if removed.isdigit() else 0

    # Sizes, and new binary files.
    if blobs:
        sizes = _text(_run(["cat-file", "--batch-check"], worktree,
                           data="\n".join(blobs).encode() + b"\n"))
        for row in sizes.splitlines():
            fields = row.split()
            if len(fields) != 3 or not fields[2].isdigit():
                raise _Unfinished("a file's size could not be read")
            size = int(fields[2])
            if size > MAX_FILE_BYTES:
                failures.append(Finding("a file over 1 MB", blobs.get(fields[0], ""),
                                        f"{size:,} bytes"))
            elif fields[0] in new_blobs and b"\0" in _run(["cat-file", "blob", fields[0]],
                                                      worktree)[:8000]:
                # A new path with binary content, whatever the same bytes did earlier.
                failures.append(Finding("a new binary file", new_blobs[fields[0]]))

    # The paths themselves.
    under_root = False
    try:
        from . import lab_vm as _vm
        root = _vm.data_root(env).resolve()
        tree = worktree.resolve()
        under_root = tree == root or root in tree.parents
    except Exception:  # noqa: BLE001 - no data root on this computer
        under_root = False
    kept = sorted(p for p, statuses in touched.items() if statuses - {"D"})
    ignored = ignored_by(kept, gitignore)
    for path in sorted(touched):
        if needs_person(path, extra):
            result.sensitive.append(path)
        elif path in made_to_run:
            # A file the branch made executable is something that runs.
            result.sensitive.append(path)
            result.made_to_run.append(path)
        if _secret_shaped(path):
            failures.append(Finding("a file with a secret-shaped name", path))
        if under_root or _GOVERNED.search(path):
            failures.append(Finding("a path under the data root", path))
        if path in ignored:
            failures.append(Finding("a path the default branch's .gitignore ignores", path))
