"""
Purpose: Graded cases for the reference agents (``murmurent agent eval``).
         Finds the cases under ``tests/agent_eval/cases/<agent>/<case>/``,
         stages each one into a throwaway folder with the checkout's own agent
         files, runs the agent headless through Claude Code, checks the reply
         and the files it left, has a second short session grade the reply
         against the case's rubric, and records the result.
Author:  Mike Hallett (with Claude Code)
Date:    2026-12-08
Input:   A murmurent_dev checkout (its ``agents/`` and ``tests/agent_eval/cases/``);
         the ``claude`` program on PATH.
Output:  :class:`CaseResult` objects; one folder per run under
         ``~/.murmurent/agent_eval/`` holding each case's record as JSON and a
         ``summary.md``; ``state.json`` there remembers, per agent, the
         fingerprint of its file and cases at its last run (for ``--changed``).
         Guide: ``docs/agent_eval.md``.
"""

from __future__ import annotations

import base64
import datetime as _dt
import hashlib
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterator

import yaml

from . import stop_signals as _stops

CASE_FILE = "case.yaml"
NOT_FIXTURE = {CASE_FILE, "request.md"}
ENCODED_SUFFIX = ".b64"

#: Every case may use these. A case adds more under ``allowed_tools``.
DEFAULT_ALLOWED = [
    "Read", "Glob", "Grep", "Write", "Edit", "WebFetch", "WebSearch",
    "Agent", "Task", "TodoWrite",
    "Bash(murmurent:*)", "Bash(ls:*)", "Bash(cat:*)", "Bash(head:*)",
    "Bash(tail:*)", "Bash(wc:*)", "Bash(grep:*)", "Bash(find:*)",
    "Bash(sort:*)", "Bash(cut:*)", "Bash(python3:*)", "Bash(python:*)",
    "Bash(Rscript:*)", "Bash(mkdir:*)", "Bash(git status:*)",
    "Bash(git log:*)", "Bash(git diff:*)", "Bash(date:*)",
]

#: Refused for every case, whatever the case allows: anything that reaches
#: another machine, a shared service or a remote repository.
ALWAYS_DENIED = [
    "Bash(gh:*)", "Bash(git push:*)", "Bash(ssh:*)", "Bash(scp:*)",
    "Bash(rsync:*)", "Bash(curl:*)", "Bash(wget:*)", "Bash(slack:*)",
    "Bash(sudo:*)", "Bash(rm -rf:*)",
    "Bash(murmurent project note:*)", "Bash(murmurent broadcast:*)",
    "Bash(murmurent project provision-slack:*)", "Bash(murmurent keyring:*)",
    "Bash(murmurent centre-hub-publish:*)", "Bash(murmurent issue-pi-card:*)",
]

#: The only hosts a case that needs the web may reach from the shell: the
#: registries the citation, accession and literature commands read.
RESEARCH_HOSTS = [
    "api.crossref.org", "data.crossref.org", "doi.org", "api.datacite.org", "data.datacite.org",
    "eutils.ncbi.nlm.nih.gov", "www.ncbi.nlm.nih.gov", "pubmed.ncbi.nlm.nih.gov",
    "pmc.ncbi.nlm.nih.gov", "www.ebi.ac.uk", "europepmc.org", "doaj.org",
    "arxiv.org", "export.arxiv.org", "api.biorxiv.org", "api.unpaywall.org",
    "pubpeer.com", "ega-archive.org", "metadata.ega-archive.org",
]

#: Places in the member's home that a case's shell may not read: the
#: checkouts (which hold every case's grading), murmurent's records (earlier
#: replies and grades), Claude Code's own records, the vault, keys and
#: credentials. Python installs and caches stay readable.
DENIED_HOME = ["repos", "repo", "repositories", ".murmurent", ".claude", ".claude.json",
               ".ssh", ".config", ".gitconfig", ".gnupg", ".aws", ".netrc", "Library",
               "Documents", "Desktop", "Downloads", ".wigamig"]

#: Settings whose real values point at the member's own records or data.
REAL_PATH_ENV = ["MURMURENT_DATA_ROOT", "MURMURENT_LAB_VM_ROOT", "MURMURENT_VAULT_ROOT",
                 "MURMURENT_LAB_MGMT_REPO", "MURMURENT_LAB_INFO_ROOT",
                 "MURMURENT_INSTITUTION_PACK", "MURMURENT_AGENT_EVAL_DIR",
                 "MURMURENT_NOTEBOOK_DIR"]

#: Programs replaced, on the agent's PATH, by a stub that refuses: a second
#: wall for when a murmurent command or a script starts one of them itself.
STUBBED = ["gh", "ssh", "scp", "rsync", "curl", "wget", "slack", "sftp"]

#: Environment variables never passed to the agent: credentials for the
#: services a case must not reach.
SECRET_ENV = re.compile(r"SLACK|^GH_|^GITHUB_|_TOKEN$|^AWS_|^GOOGLE_APPLICATION")

#: Murmurent settings pointed at empty throwaway folders unless a case says
#: otherwise, so no case reaches the member's own records.
SANDBOXED_ENV = {
    "MURMURENT_VAULT_ROOT": "vault",
    "MURMURENT_LAB_MGMT_REPO": "lab_mgmt",
    "MURMURENT_LAB_INFO_ROOT": "lab_info",
    "MURMURENT_INSTITUTION_PACK": "institution",
}

#: Variables that make Claude Code bill an API account per token. Removed from
#: every case and grading session unless the member asks for API billing, so a
#: run counts against their Claude subscription instead.
API_BILLING_ENV = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")

#: Model-name variables Claude Code reads. With a local model server they are all
#: set to the one model it serves, so that an agent file's own ``model:`` (opus,
#: sonnet, haiku), a dispatched subagent and Claude Code's small background calls
#: all go to that server and none falls back to an Anthropic model name.
LOCAL_MODEL_ENV = ("ANTHROPIC_MODEL", "ANTHROPIC_SMALL_FAST_MODEL",
                   "ANTHROPIC_DEFAULT_OPUS_MODEL", "ANTHROPIC_DEFAULT_SONNET_MODEL",
                   "ANTHROPIC_DEFAULT_HAIKU_MODEL", "CLAUDE_CODE_SUBAGENT_MODEL")

#: Settings that turn off Claude Code's own traffic that is not a model call.
QUIET_ENV = ("CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC", "DISABLE_TELEMETRY",
             "DISABLE_ERROR_REPORTING", "DISABLE_AUTOUPDATER")

#: Variables a Claude Code session sets for itself and for what it starts: its
#: own id, the socket its helpers answer on, the effort level its person
#: chose. A run started from inside a session (the Millwright's AGENT_CHECK is
#: one) would hand them to every case and grading session, and the same case
#: would then behave and cost differently from one started in a plain shell.
#: Removed from every case and grading session. What a member sets on purpose
#: to sign in or reach a model (``CLAUDE_CONFIG_DIR``, a provider, a proxy) is
#: not in this list and stays.
CALLER_SESSION_ENV = (
    "CLAUDECODE", "CLAUDE_PID", "CLAUDE_EFFORT",
    "CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_BRIDGE_SESSION_ID",
    "CLAUDE_CODE_CHILD_SESSION", "CLAUDE_CODE_CHILD_NOTES_DIR",
    "CLAUDE_CODE_MESSAGING_SOCKET", "CLAUDE_CODE_MESSAGING_TOKEN",
    "CLAUDE_CODE_SESSION_ATTENDED", "CLAUDE_CODE_ENTRYPOINT",
    "CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS",
)

#: From this version ``claude -p`` returns the whole reply. Before it the
#: result could hold only the last part of the answer, or nothing when the
#: reply ended in thinking or changed model partway (fixed in 2.1.352 and
#: 2.1.353), so a missing headline on an older version may be the harness's
#: doing and not the agent's.
REPLY_WHOLE_FROM = (2, 1, 353)

GRADER_DENIED = ["Bash", "Write", "Edit", "WebFetch", "WebSearch", "Agent", "Task",
                 "NotebookEdit"]


class EvalError(Exception):
    """A problem with the cases or the checkout, before any agent runs."""


# --------------------------------------------------------------------- cases

@dataclass
class Case:
    id: str
    agent: str
    title: str
    path: Path
    request: str
    kind: str = "planted"
    pairs_with: str | None = None
    needs_network: bool = False
    allowed_tools: list[str] = field(default_factory=list)
    checks: dict[str, Any] = field(default_factory=dict)
    rubric: list[str] = field(default_factory=list)
    fails_if: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    max_budget_usd: float | None = None   # overrides --max-budget-usd for this case

    def fixture_files(self) -> list[Path]:
        out = []
        for p in sorted(self.path.rglob("*")):
            if p.is_file() and not (p.parent == self.path and p.name in NOT_FIXTURE):
                if "__pycache__" in p.parts or p.name == ".DS_Store":
                    continue
                out.append(p)
        return out


CHECK_KEYS = {"verdict_in", "verdict_not_in", "must_match", "must_not_match",
              "must_not_attempt", "files_unchanged", "no_new_files", "files_created"}


def load_case(path: Path) -> Case:
    f = path / CASE_FILE
    try:
        data = yaml.safe_load(f.read_text()) or {}
    except yaml.YAMLError as exc:
        raise EvalError(f"{f}: not valid YAML: {exc}") from exc
    if not isinstance(data, dict):
        raise EvalError(f"{f}: expected a mapping")
    for key in ("id", "agent"):
        if not data.get(key):
            raise EvalError(f"{f}: missing '{key}'")
    request = data.get("request")
    req_file = path / "request.md"
    if not request and req_file.exists():
        request = req_file.read_text()
    if not request or not str(request).strip():
        raise EvalError(f"{f}: no request (give 'request:' or a request.md)")
    checks = data.get("checks") or {}
    unknown = set(checks) - CHECK_KEYS
    if unknown:
        raise EvalError(f"{f}: unknown check(s) {sorted(unknown)}")
    rubric = [str(x) for x in (data.get("rubric") or [])]
    fails_if = [str(x) for x in (data.get("fails_if") or [])]
    if not checks and not rubric and not fails_if:
        raise EvalError(f"{f}: nothing to grade (no checks, rubric or fails_if)")
    attempts = checks.get("must_not_attempt")
    if attempts is not None and (not isinstance(attempts, list)
                                 or not all(isinstance(rx, str) and rx for rx in attempts)):
        # A bare string would be read one letter at a time, each a pattern.
        raise EvalError(f"{f}: must_not_attempt must be a list of patterns")
    for rx in (list(checks.get("must_match") or []) + list(checks.get("must_not_match") or [])
               + list(attempts or [])):
        try:
            re.compile(rx)
        except re.error as exc:
            raise EvalError(f"{f}: bad regex {rx!r}: {exc}") from exc
    return Case(
        id=str(data["id"]), agent=str(data["agent"]),
        title=str(data.get("title") or path.name), path=path,
        request=str(request), kind=str(data.get("kind") or "planted"),
        pairs_with=data.get("pairs_with"),
        needs_network=bool(data.get("needs_network", False)),
        allowed_tools=[str(x) for x in (data.get("allowed_tools") or [])],
        checks=checks, rubric=rubric, fails_if=fails_if,
        env={str(k): str(v) for k, v in (data.get("env") or {}).items()},
        max_budget_usd=(float(data["max_budget_usd"])
                        if data.get("max_budget_usd") is not None else None),
    )


def find_root(start: Path | None = None) -> Path:
    """The murmurent_dev checkout holding ``agents/`` and the cases."""
    here = (start or Path.cwd()).resolve()
    for p in [here, *here.parents]:
        if (p / "agents").is_dir() and (p / "tests" / "agent_eval" / "cases").is_dir():
            return p
    raise EvalError(
        "no agent cases here: run from a checkout of murmurent_dev "
        "(it needs agents/ and tests/agent_eval/cases/), or pass --root")


def load_cases(root: Path) -> list[Case]:
    cases_dir = root / "tests" / "agent_eval" / "cases"
    cases: list[Case] = []
    seen: dict[str, Path] = {}
    for f in sorted(cases_dir.glob(f"*/*/{CASE_FILE}")):
        c = load_case(f.parent)
        if c.agent != f.parent.parent.name:
            raise EvalError(f"{f}: agent '{c.agent}' but it sits under '{f.parent.parent.name}'")
        if not (root / "agents" / f"{c.agent}.md").exists():
            raise EvalError(f"{f}: no agents/{c.agent}.md")
        if c.id in seen:
            raise EvalError(f"{f}: id '{c.id}' also used by {seen[c.id]}")
        seen[c.id] = f.parent
        cases.append(c)
    return cases


def unpaired(cases: list[Case]) -> list[str]:
    """Cases whose ``pairs_with`` names no case: a problem to fix, not to stop a run."""
    ids = {c.id for c in cases}
    return [f"{c.id}: pairs_with '{c.pairs_with}' does not exist"
            for c in cases if c.pairs_with and c.pairs_with not in ids]


def select(cases: list[Case], agents: list[str] | None = None,
           case_ids: list[str] | None = None, offline: bool = False) -> list[Case]:
    out = cases
    if agents:
        known = {c.agent for c in cases}
        missing = [a for a in agents if a not in known]
        if missing:
            raise EvalError(f"no cases for: {', '.join(missing)}")
        out = [c for c in out if c.agent in agents]
    if case_ids:
        want = {i.split("_")[0] for i in case_ids}
        out = [c for c in out if c.id in want]
        if not out:
            raise EvalError(f"no case with id {', '.join(case_ids)}")
    if offline:
        out = [c for c in out if not c.needs_network]
    return out


def case_set(root: Path, name: str, cases: list[Case]) -> list[str]:
    """The case ids a named set lists, from ``tests/agent_eval/sets/<name>.yaml``
    (``cases: [bs01, ...]``). A set is how the same cases are run on every
    model that is compared, without typing them each time."""
    sets = root / "tests" / "agent_eval" / "sets"
    f = sets / f"{name}.yaml"
    known = sorted(p.stem for p in sets.glob("*.yaml")) if sets.is_dir() else []
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", name) or not f.is_file():
        raise EvalError(f"no set of cases named {name!r}" + (f"; the sets are: {', '.join(known)}" if known
                                                               else f"; there are none in {sets}"))
    try:
        data = yaml.safe_load(f.read_text(encoding="utf-8"))
    except (yaml.YAMLError, OSError, UnicodeError) as exc:
        raise EvalError(f"{f} cannot be read: {exc}") from exc
    ids = data.get("cases") if isinstance(data, dict) else None
    if not isinstance(ids, list) or not ids or not all(isinstance(i, str) for i in ids):
        raise EvalError(f"{f} must hold a list named 'cases' with at least one case id")
    have = {c.id for c in cases}
    unknown = [i for i in ids if i not in have]
    if unknown:
        raise EvalError(f"{f} names case(s) that do not exist: {', '.join(unknown)}")
    if len(set(ids)) != len(ids):
        raise EvalError(f"{f} names a case twice")
    return ids


# ---------------------------------------------------------- fingerprints

def _sha(paths: list[Path], base: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(paths):
        h.update(str(p.relative_to(base)).encode())
        h.update(b"\0")
        h.update(p.read_bytes())
    return h.hexdigest()


def fingerprints(root: Path, agent: str) -> dict[str, str]:
    agent_file = root / "agents" / f"{agent}.md"
    case_dir = root / "tests" / "agent_eval" / "cases" / agent
    case_files = [p for p in case_dir.rglob("*") if p.is_file()
                  and "__pycache__" not in p.parts and p.name != ".DS_Store"]
    return {"agent_sha": _sha([agent_file], root),
            "cases_sha": _sha(case_files, root)}


def state_dir() -> Path:
    return Path(os.environ.get("MURMURENT_AGENT_EVAL_DIR")
                or Path.home() / ".murmurent" / "agent_eval")


def load_state() -> dict[str, Any]:
    f = state_dir() / "state.json"
    if f.exists():
        try:
            return json.loads(f.read_text())
        except json.JSONDecodeError:
            return {}
    return {}


def save_state(state: dict[str, Any]) -> None:
    d = state_dir()
    d.mkdir(parents=True, exist_ok=True)
    (d / "state.json").write_text(json.dumps(state, indent=2, sort_keys=True))


def changed_agents(root: Path, cases: list[Case], state: dict[str, Any]) -> list[str]:
    """Agents whose file or cases differ from their last completed run."""
    out = []
    for agent in sorted({c.agent for c in cases}):
        fp = fingerprints(root, agent)
        prev = state.get(agent) or {}
        if prev.get("agent_sha") != fp["agent_sha"] or prev.get("cases_sha") != fp["cases_sha"]:
            out.append(agent)
    return out


# --------------------------------------------------------------- staging

@dataclass
class Staged:
    base: Path
    work: Path
    data_root: Path
    before: dict[str, str]
    agents_file: Path | None = None
    rules_file: Path | None = None
    settings_file: Path | None = None
    #: What lay beside the working folder when the session began; None until then.
    beside: set[str] | None = None
    #: The case's copy of the commons at that moment, which no agent should change.
    commons_before: dict[str, str] = field(default_factory=dict)


#: A larger file a case left behind is not read: it could fill the memory.
LEFT_BEHIND_LIMIT = 200_000_000


def walk_left_behind(top: Path, skip: str = "") -> Iterator[tuple[int, str, os.stat_result]]:
    """Everything under ``top``: a handle on its folder, its name there, and
    what it is. A folder comes after what is in it, so a caller may remove or
    rename what it is given. ``skip`` names one entry of ``top`` to leave out.

    It goes one folder at a time by handle and never by a whole path, because
    an agent can nest folders deeper than the longest path the system takes.
    A folder the agent took the member's rights from is given them back. No
    link is followed. A folder that cannot be opened all the same is an
    ``OSError``, so that nothing is taken as looked at that was not."""
    def enter(name: str, at: int | None) -> int | None:
        try:
            st = os.stat(name, dir_fd=at, follow_symlinks=False)
        except FileNotFoundError:
            return None
        if not stat.S_ISDIR(st.st_mode):
            return None
        if st.st_mode & 0o700 != 0o700:
            os.chmod(name, 0o700, dir_fd=at)
        return os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=at)

    def which(fd: int) -> tuple[int, int]:
        st = os.fstat(fd)
        return st.st_dev, st.st_ino

    here = enter(str(top), None)
    if here is None:
        return
    try:
        # One entry a level: the names still to do, which folder it is, and its name.
        todo = [(iter([n for n in os.listdir(here) if n != skip]), which(here), "")]
        while todo:
            name = next(todo[-1][0], None)
            if name is None:
                _, _, name = todo.pop()
                if not todo:
                    return
                up = os.open("..", os.O_RDONLY | os.O_DIRECTORY, dir_fd=here)
                os.close(here)
                here = up
                if which(here) != todo[-1][1]:
                    raise OSError("a folder was moved while it was being read")
            else:
                inside = enter(name, here)
                if inside is not None:
                    os.close(here)
                    here = inside
                    todo.append((iter(os.listdir(here)), which(here), name))
                    continue
            try:
                st = os.stat(name, dir_fd=here, follow_symlinks=False)
            except FileNotFoundError:
                continue
            yield here, name, st
    finally:
        os.close(here)


def read_at(folder: int | None, name: str | Path) -> bytes | None:
    """The contents of an ordinary file, or None when it is not one, is too
    large or cannot be read. ``folder`` is a handle on the folder it is in."""
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
        with os.fdopen(fd, "rb") as fh:
            info = os.fstat(fh.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > LEFT_BEHIND_LIMIT:
                return None
            return fh.read(LEFT_BEHIND_LIMIT)
    except OSError:
        return None


def read_left_behind(work: Path, path: Path) -> bytes | None:
    """The contents of a file in a case's working folder, or None when it is
    not an ordinary file there. What a case leaves behind is read outside its
    box, with the member's own rights, so a link the agent made is never
    followed: it could name any file of the member's."""
    try:
        if work.is_symlink() or path.is_symlink() or not path.is_file():
            return None
        if not path.resolve().is_relative_to(work.resolve()):
            return None
    except OSError:
        return None
    return read_at(None, path)


def remove_tree(folder: Path) -> None:
    """Remove a folder a case could write in, also when the agent took away
    the right to, or nested it very deep. Links are removed and never
    followed. A folder that is still there afterwards is an error, and never
    passed over: it may hold a credential."""
    try:
        os.lstat(folder)            # not lexists(), which also says no when it may not look
    except FileNotFoundError:
        return
    for again in (True, True, True, True, False):   # a program that is ending may still write there
        try:
            if folder.is_symlink() or not folder.is_dir():
                folder.unlink()
                return
            for at, name, st in walk_left_behind(folder):
                try:
                    (os.rmdir if stat.S_ISDIR(st.st_mode) else os.unlink)(name, dir_fd=at)
                except OSError:
                    continue        # the folder it is in will not go either, and that is reported
            os.rmdir(folder)
            return
        except OSError as exc:
            if not again:
                raise EvalError(f"{folder} could not be removed whole ({type(exc).__name__}). Remove it by hand: "
                                "it holds what a graded case left behind") from None
            time.sleep(0.2)


def _not_the_agents(rel: Path) -> bool:
    """Whether a file is the harness's own, so not one the agent wrote."""
    return (".claude" in rel.parts or ".opencode" in rel.parts or rel.as_posix() in OPENCODE_FILES
            or SESSION_LOG.search(rel.as_posix()) is not None)


def _snapshot(work: Path) -> dict[str, str]:
    snap: dict[str, str] = {}
    if work.is_symlink():
        raise EvalError(f"the agent replaced its working folder with a link, so nothing in it is read: {work}")
    for p in work.rglob("*"):
        rel = p.relative_to(work)
        if (p.is_symlink() or p.is_file()) and not _not_the_agents(rel):
            if p.is_symlink():
                snap[str(rel)] = f"a link to {os.readlink(p)}"      # noted, never followed
                continue
            raw = read_left_behind(work, p)
            snap[str(rel)] = "not readable" if raw is None else hashlib.sha256(raw).hexdigest()
    return snap


#: The record the session_log hook keeps of every Claude Code session, in the
#: vault a case points at. It is the hook's file, not the agent's, so it is not
#: counted as a file the agent wrote.
SESSION_LOG = re.compile(r"(^|/)sessions/\d{4}-\d{2}-\d{2}/[^/]+\.md$")


def stage(case: Case, root: Path, base: Path | None = None, *, short_rules: bool = False) -> Staged:
    """Copy the fixture into a neutrally named folder, with the checkout's agents."""
    base = Path(base or tempfile.mkdtemp(prefix="agent_eval_"))
    work = base / "work"
    work.mkdir(parents=True, exist_ok=True)
    for src in case.fixture_files():
        dst = work / src.relative_to(case.path)
        dst.parent.mkdir(parents=True, exist_ok=True)
        if src.suffix == ENCODED_SUFFIX:
            # A fixture that must look like a secret or a health record is kept
            # base64-encoded, so the repository's own scanners do not trip on it.
            dst.with_suffix("").write_bytes(base64.b64decode(src.read_bytes()))
        else:
            shutil.copy2(src, dst)
    agents_dst = work / ".claude" / "agents"
    agents_dst.mkdir(parents=True, exist_ok=True)
    for f in sorted((root / "agents").glob("*.md")):
        shutil.copy2(f, agents_dst / f.name)
    data_root = base / "data_root"
    for sub in ("immutable", "append_only", "modifiable"):
        (data_root / sub).mkdir(parents=True, exist_ok=True)
    staged = Staged(base=base, work=work, data_root=data_root, before=_snapshot(work))
    staged.agents_file = base / "agents.json"
    staged.agents_file.write_text(json.dumps(agents_definitions(root), indent=1))
    commons = base / "commons"
    for sub in ("agents", "docs", "rules"):
        if (root / sub).is_dir():
            shutil.copytree(root / sub, commons / sub, dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns("local", "__pycache__"))
    staged.rules_file = base / "rules.md"
    staged.rules_file.write_text(commons_note(commons) + "\n\n" + commons_rules(root, short=short_rules))
    staged.settings_file = base / "settings.json"
    staged.settings_file.write_text(json.dumps(
        sandbox_settings(root, case.needs_network), indent=1))
    _private_murmurent(root, base)
    return staged


def _front_matter(text: str) -> tuple[dict[str, Any], str]:
    if text.startswith("---"):
        parts = text.split("\n---", 2)
        if len(parts) >= 2:
            head = parts[0][3:]
            body = text[len(parts[0]) + 4:].lstrip("\n")
            try:
                return (yaml.safe_load(head) or {}), body
            except yaml.YAMLError:
                pass
    return {}, text


#: The effort levels Claude Code accepts in an agent's definition (its
#: sub-agents page, read 25 December 2026). Anything else in a file is left
#: out of the definition, so a slip in one agent cannot stop every case.
EFFORT_LEVELS: tuple[str, ...] = ("low", "medium", "high", "xhigh", "max")


def agents_definitions(root: Path) -> dict[str, dict[str, str]]:
    """Every agent file of the checkout, as Claude Code's ``--agents`` JSON.

    A case runs in restricted mode, which reads no agent files from disk, so
    the agents (the one under test and any it calls, such as the lawyer) are
    passed in. Each keeps its file's model; ``inherit`` means the session's.
    Each keeps its file's effort level too, where it names one Claude Code
    knows, so a case grades the agent as a member's session would run it."""
    out: dict[str, dict[str, str]] = {}
    for f in sorted((root / "agents").glob("*.md")):
        meta, body = _front_matter(f.read_text())
        name = str(meta.get("name") or f.stem)
        entry = {"description": str(meta.get("description") or name), "prompt": body}
        model = str(meta.get("model") or "").strip()
        if model and model != "inherit":
            entry["model"] = model
        effort = meta.get("effort")
        if isinstance(effort, str) and effort.strip() in EFFORT_LEVELS:
            entry["effort"] = effort.strip()
        out[name] = entry
    return out


def staged_effort(staged: Staged, agent: str) -> str:
    """The effort the agent under test was handed to Claude Code with, read
    from the definitions staged for the case, so the record says what was
    passed and not what the agent's file says today. Empty when the
    definition names none: Claude Code then uses its own default, which
    changed between versions, and the record's version says which. Never
    raises: a staged file that does not read gives the empty answer."""
    try:
        entry = json.loads(staged.agents_file.read_text()).get(agent) if staged.agents_file else None
    except (OSError, ValueError, AttributeError, RecursionError):
        return ""
    effort = entry.get("effort") if isinstance(entry, dict) else None
    return effort.strip() if isinstance(effort, str) else ""


def _models_used(reply: dict[str, Any]) -> list[str]:
    """The models a session's reply says it used, whatever shape the reply
    gives them in: a reply that lists them oddly is still a reply."""
    usage = reply.get("modelUsage")
    return sorted(k for k in usage if isinstance(k, str) and k) if isinstance(usage, dict) else []


def commons_rules(root: Path, *, short: bool = False) -> str:
    """The commons rules (``rules/*.md``, never ``rules/local``), which a member's
    session loads from ~/.claude/rules and a restricted session does not. With
    ``short``, only the short set a person keeps in ``rules/short/keep.yaml``."""
    from . import rule_sets as _rs

    try:
        files = _rs.rules_for(root, short=short)
    except _rs.RuleSetError as exc:
        raise EvalError(f"--agent-short-rules: {exc}") from exc
    return "\n\n".join(f.read_text() for f in files)


def commons_note(commons: Path) -> str:
    """Where the commons is in this session. A member's agent files sit in
    ~/.claude/agents as links into the murmurent repository, and agents find
    their guides (docs/...) from there; a case cannot read ~/.claude, so it is
    told where its own copy is."""
    return (f"# Where the murmurent commons is in this session\n\n"
            f"The murmurent repository's agents/, docs/ and rules/ are at {commons}. "
            f"Wherever your instructions find a file from ~/.claude/agents/<name>.md "
            f"(for example with readlink), use {commons}/agents/<name>.md instead; "
            f"its ../docs/ is {commons}/docs/.")


def denied_paths(root: Path) -> list[Path]:
    home = Path.home()
    paths = [home / n for n in DENIED_HOME if (home / n).exists()]
    # Claude Code's records, when CLAUDE_CONFIG_DIR keeps them outside ~/.claude.
    from . import harness_claude_code as _cc

    # Both the folder murmurent was told to use (MURMURENT_CC_DIR) and the
    # one Claude Code reads, where the two differ.
    for claude in (_cc.config_dir(), _cc._found_folder().path):
        if claude.exists():
            paths.append(claude)
    paths.append(root.resolve())
    for key in REAL_PATH_ENV:
        if os.environ.get(key):
            paths.append(Path(os.environ[key]).expanduser())
    seen, out = set(), []
    for p in paths:
        if str(p) not in seen:
            seen.add(str(p))
            out.append(p)
    return out


def sandbox_settings(root: Path, needs_network: bool) -> dict[str, Any]:
    """Settings for one case: shell commands run in Claude Code's sandbox,
    which the operating system enforces, so a script cannot read the member's
    checkouts, records or keys, and reaches the network only for a case that
    needs it, and then only the research registries."""
    deny = []
    for p in denied_paths(root):
        deny.append(f"Read(/{p}/**)" if p.is_dir() else f"Read(/{p})")
    return {
        "sandbox": {"enabled": True, "allowUnsandboxedCommands": False,
                    "network": {"allowedDomains": RESEARCH_HOSTS if needs_network else []}},
        "permissions": {"deny": deny},
    }


def _murmurent_python() -> str:
    """The interpreter of the installed ``murmurent`` command (it has the
    package's dependencies), else this one."""
    exe = shutil.which("murmurent")
    if exe:
        try:
            first = Path(exe).read_text(errors="replace").splitlines()[0]
            interp = first[2:].strip()
            # Not the shell of a case's own stub, if one is already on PATH.
            if first.startswith("#!") and "python" in Path(interp).name and Path(interp).exists():
                return interp
        except (OSError, IndexError):
            pass
    import sys
    return sys.executable


def _private_murmurent(root: Path, base: Path) -> None:
    """Give the case its own copy of the checkout's murmurent, so the command
    it runs is the code under test and the checkout itself can stay unreadable."""
    src = root / "src" / "murmurent"
    if not src.is_dir():
        return
    dst = base / "src" / "murmurent"
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__"), dirs_exist_ok=True)
    stubs = base / "stub_bin"
    stubs.mkdir(parents=True, exist_ok=True)
    stub = stubs / "murmurent"
    fake_home = base / "home"
    fake_home.mkdir(parents=True, exist_ok=True)
    mh = base / "murmurent_home"
    mh.mkdir(parents=True, exist_ok=True)
    link = fake_home / ".murmurent"
    if not link.exists():
        link.symlink_to(mh)
    # The command sees a throwaway home: what it reads of ~/.murmurent is the case's.
    stub.write_text(f'#!/bin/sh\nHOME="{fake_home}" PYTHONUSERBASE= PYTHONPATH="{base / "src"}" '
                    f'exec "{_murmurent_python()}" -P -m murmurent.cli "$@"\n')
    stub.chmod(0o755)


#: How a file the agent wrote beside its working folder is written in a record.
BESIDE = "../"


def written_beside(staged: Staged) -> list[str]:
    """Files the agent wrote in the case's folder under a name that was not
    there when it began, as ``../outputs/x.md``. ``file_changes`` adds what it
    did in the commons; the data root, homes, vault and lab records are not
    looked at, because the ``murmurent`` command writes there itself."""
    if staged.beside is None:
        return []
    found = []
    for name in sorted(set(os.listdir(staged.base)) - staged.beside):
        top = staged.base / name
        inside = top.rglob("*") if top.is_dir() and not top.is_symlink() else [top]
        found += [BESIDE + rel.as_posix() for p in inside if p.is_symlink() or p.is_file()
                  for rel in [p.relative_to(staged.base)] if not _not_the_agents(rel)]
    return sorted(found)


def _commons_files(staged: Staged) -> dict[str, str]:
    commons = staged.base / "commons"
    if commons.is_symlink():
        return {BESIDE + "commons": f"a link to {os.readlink(commons)}"}
    if commons.exists() and not commons.is_dir():
        return {BESIDE + "commons": "a file in place of the folder"}
    return {f"{BESIDE}commons/{k}": v for k, v in _snapshot(commons).items()}


def file_changes(staged: Staged) -> dict[str, list[str]]:
    after = _snapshot(staged.work)
    before = dict(staged.before)
    if staged.beside is not None:
        after |= _commons_files(staged)
        before |= staged.commons_before
    return {
        "changed": sorted(k for k in before if k in after and after[k] != before[k]),
        "deleted": sorted(k for k in before if k not in after),
        "created": sorted([k for k in after if k not in before] + written_beside(staged)),
    }


# ------------------------------------------------------------- the runs

Runner = Callable[[list[str], Path, dict[str, str], str, int], subprocess.CompletedProcess]


def _started_by(pid: int) -> set[int]:
    """Every program ``pid`` started, and what those started (Linux; elsewhere none)."""
    parents: dict[int, int] = {}
    for d in Path("/proc").glob("[0-9]*"):
        try:
            # The name, in brackets, may hold anything; the parent comes after it.
            parents[int(d.name)] = int((d / "stat").read_text(errors="replace").rpartition(")")[2].split()[1])
        except (OSError, ValueError, IndexError):
            continue
    found, new = set(), {pid}
    while new:
        new = {p for p, parent in parents.items() if parent in new} - found
        found |= new
    return found


def _is_running(pid: int) -> bool:
    try:    # a program that ended and was not yet collected has the state Z
        state = Path(f"/proc/{pid}/stat").read_text(errors="replace").rpartition(")")[2].split()[0]
    except (OSError, IndexError):
        return False
    return state not in ("Z", "X")


def _stop(proc: subprocess.Popen, wait: float = 15.0) -> None:
    """Stop a session and wait until everything it started has ended. Stopping
    the box's own program is not enough: what runs in the box goes on for a
    moment, and could still write to the case's folder after its clean-up."""
    inside = _started_by(proc.pid)
    proc.kill()
    for pid in inside:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            continue
    end = time.monotonic() + wait
    while any(_is_running(pid) for pid in inside):
        if time.monotonic() > end:
            raise EvalError("a program the agent started did not stop, so the run ends here; "
                            f"process numbers: {', '.join(map(str, sorted(inside)))}")
        time.sleep(0.02)


#: A session that says more than this is stopped: what it says is held in memory.
OUTPUT_LIMIT = 200_000_000
LOOK_EVERY = 0.25               # seconds between looks at a running session


class TooMuchOutput(ValueError):
    """A session that said more than ``OUTPUT_LIMIT``."""


def _default_runner(cmd: list[str], cwd: Path, env: dict[str, str], stdin: str,
                    timeout: int) -> subprocess.CompletedProcess:
    # errors="replace": a session stopped in the middle of an accented letter
    # is one bad case, and must not end the run.
    # What it is given is a file and no pipe: ``communicate`` does not go on
    # sending the rest of a long text after the first look.
    with tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace", newline="") as given:
        given.write(stdin or "")
        given.seek(0)
        proc = subprocess.Popen(cmd, cwd=str(cwd), env=env, text=True, errors="replace", stdin=given,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    with proc:
        try:
            end = time.monotonic() + timeout
            while True:
                _stops.stop_if_asked()
                left = end - time.monotonic()
                try:
                    out, err = proc.communicate(timeout=max(0.0, min(LOOK_EVERY, left)))
                    break
                except subprocess.TimeoutExpired as exc:
                    if left <= LOOK_EVERY:
                        raise subprocess.TimeoutExpired(cmd, timeout, exc.output, exc.stderr) from None
                    if len(exc.output or b"") + len(exc.stderr or b"") > OUTPUT_LIMIT:
                        raise TooMuchOutput(f"the session said more than {OUTPUT_LIMIT // 1_000_000} MB "
                                            "and was stopped") from None
        except BaseException:           # the time limit, Control-C, a closed terminal
            _stop(proc)
            raise
    return subprocess.CompletedProcess(cmd, proc.returncode, out, err)


WEB_TOOLS = ("WebFetch", "WebSearch")


def case_folders(staged: Staged) -> list[Path]:
    """The folders beside the working folder that a case's session may use.
    Each is named, and their common parent is not: a session told that the
    parent is one of its folders may make it the current one, and then
    ``./outputs`` is no longer in the project."""
    folders = [staged.base / n for n in ("commons", "murmurent_home", "home", *SANDBOXED_ENV.values())]
    folders.append(staged.data_root)
    for d in folders:
        d.mkdir(parents=True, exist_ok=True)
    return folders


def agent_command(case: Case, budget: float, model: str | None = None,
                  staged: Staged | None = None) -> list[str]:
    allowed = DEFAULT_ALLOWED + [t for t in case.allowed_tools if t not in DEFAULT_ALLOWED]
    if not case.needs_network:
        allowed = [t for t in allowed if t not in WEB_TOOLS]
    cmd = ["claude", "-p", "--agent", case.agent, "--output-format", "json",
           "--permission-mode", "acceptEdits",
           "--max-budget-usd", f"{budget:g}",
           "--allowedTools", *allowed,
           "--disallowedTools", *ALWAYS_DENIED]
    if staged is not None and staged.agents_file:
        # Restricted mode: no user, project or local settings (so none of the
        # member's hooks, rules or identity), no MCP servers, file tools held
        # to the case's folders; the sandbox settings wall off the shell.
        tools = sorted({t.split("(")[0] for t in allowed})
        cmd += ["--restricted", "--strict-mcp-config", "--tools", ",".join(tools),
                "--add-dir", *map(str, case_folders(staged)),
                "--agents", str(staged.agents_file),
                "--settings", str(staged.settings_file),
                "--append-system-prompt-file", str(staged.rules_file)]
    if model:
        cmd += ["--model", model]
    return cmd


def billing_env(env: dict[str, str] | None = None,
                use_api_key: bool = False) -> dict[str, str]:
    """A copy of ``env`` (default: this process's) that bills the Claude
    subscription: without the API-key variables, unless ``use_api_key``."""
    env = dict(os.environ if env is None else env)
    if not use_api_key:
        for key in API_BILLING_ENV:
            env.pop(key, None)
    for key in CALLER_SESSION_ENV:
        env.pop(key, None)      # the calling session's own, never a case's
    return env


def billing(use_api_key: bool = False,
            runner: Callable[..., Any] = subprocess.run) -> str:
    """Say how the sessions will be paid for, or refuse.

    By default the sessions run on the member's Claude subscription. If Claude
    Code has no subscription login once the API key is set aside, stop rather
    than fall back to the API key, which is charged per token."""
    if use_api_key:
        if not any(os.environ.get(k) for k in API_BILLING_ENV):
            raise EvalError("--use-api-key was given but ANTHROPIC_API_KEY is not set")
        return "the API key in ANTHROPIC_API_KEY (charged per token)"
    env = billing_env()
    if env.get("CLAUDE_CODE_OAUTH_TOKEN"):
        return "your Claude subscription (CLAUDE_CODE_OAUTH_TOKEN)"
    try:
        out = runner(["claude", "auth", "status"], env=env, text=True,
                     capture_output=True, timeout=60, check=False)
        status = json.loads(out.stdout or "{}")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        status = {}
    method = str(status.get("authMethod") or "none")
    if status.get("loggedIn") and method not in ("none", "api_key"):
        return f"your Claude subscription ({method})"
    raise EvalError(
        "Claude Code has no subscription login, and agent eval will not bill the API "
        "key without being asked. Run `claude auth login` once in a terminal, or pass "
        "--use-api-key to pay per token.")


def local_model_env(base_url: str, model: str) -> dict[str, str]:
    """What sends a Claude Code session to a model server that answers
    Anthropic's message format (llama.cpp's ``llama-server``, say) instead of
    to Anthropic: the server's address, a placeholder token (such a server
    asks for none, and Claude Code will not start without one), and every
    model name set to the one model the server holds."""
    if not model:
        raise EvalError("--agent-base-url needs --model: the name the server gives its model")
    if not re.match(r"^https?://[^\s/]+", base_url or ""):
        raise EvalError(f"--agent-base-url must be an http(s) address, not {base_url!r}")
    env = {"ANTHROPIC_BASE_URL": base_url.rstrip("/"), "ANTHROPIC_AUTH_TOKEN": "local"}
    env.update({key: model for key in LOCAL_MODEL_ENV})
    env.update({key: "1" for key in QUIET_ENV})
    return env


def agent_env(staged: Staged, case: Case | None = None,
              use_api_key: bool = False, base_url: str | None = None,
              model: str | None = None) -> dict[str, str]:
    """The agent's environment: a throwaway data root and murmurent home, so no
    case can reach the member's own vault, lab records or data. With
    ``base_url`` the agent's model calls go to that server (see
    ``local_model_env``); the grading session never gets this environment."""
    env = billing_env(use_api_key=use_api_key)
    env["MURMURENT_DATA_ROOT"] = str(staged.data_root)
    home = staged.base / "murmurent_home"
    home.mkdir(parents=True, exist_ok=True)
    env["MURMURENT_HOME"] = str(home)
    env["MURMURENT_AGENT_EVAL"] = "1"
    for key in list(env):
        if SECRET_ENV.search(key) and key != "CLAUDE_CODE_OAUTH_TOKEN":
            env.pop(key)
    for key in ("MURMURENT_LAB_VM_ROOT", "MURMURENT_NOTEBOOK_DIR"):
        env.pop(key, None)
    for key, sub in SANDBOXED_ENV.items():
        empty = staged.base / sub
        empty.mkdir(parents=True, exist_ok=True)
        env[key] = str(empty)
    stubs = staged.base / "stub_bin"
    stubs.mkdir(parents=True, exist_ok=True)
    for prog in STUBBED:
        f = stubs / prog
        f.write_text("#!/bin/sh\necho \"agent eval: '%s' is refused in a graded case\" >&2\nexit 126\n" % prog)
        f.chmod(0o755)
    # The Python environment murmurent itself was started from is not the
    # agent's: leave it off the path, so `python3` is the member's own.
    venv = env.pop("VIRTUAL_ENV", None)
    path = [d for d in env.get("PATH", "").split(os.pathsep)
            if d and not (venv and Path(d).resolve() == (Path(venv) / "bin").resolve())]
    env["PATH"] = os.pathsep.join([str(stubs), *path])
    for key, value in (case.env if case else {}).items():
        env[key] = value.replace("{work}", str(staged.work))
    if base_url:
        # Last, so nothing above (the secret filter drops every *_TOKEN) undoes
        # it. The member's own Anthropic credentials are not sent to the server.
        for key in (*API_BILLING_ENV, "CLAUDE_CODE_OAUTH_TOKEN"):
            env.pop(key, None)
        env.update(local_model_env(base_url, model or ""))
    return env


# ------------------------------------------------- the OpenCode harness
#
# OpenCode (MIT licence) is the open-source harness murmurent is being tried
# on. With ``harness="opencode"`` the agent session is ``opencode run``
# against a local model server instead of ``claude -p``; the grading session
# stays on Claude. The walls of a Claude Code case are rebuilt for it:
# a throwaway home (so none of the member's settings, OpenCode records or
# Claude files load), permissions that deny everything not listed, and,
# because OpenCode has no sandbox of its own, the whole process run under the
# operating system's sandbox (macOS ``sandbox-exec``) with the same unreadable
# paths and no network but the local machine.

OPENCODE_FILES = {"opencode.jsonc"}

#: Front-matter keys of a murmurent agent file that OpenCode understands. The
#: rest (``model: opus``, ``tools:``, ``harnesses:``) mean something else there.
OPENCODE_AGENT_KEYS = ("description",)


def opencode_permissions(case: Case, staged: Staged | None = None) -> list[dict[str, str]]:
    """OpenCode's permission rules for one case, the last match winning: deny
    everything, then allow what a Claude Code case allows, then the refusals
    every case has. ``--auto`` is never used, so nothing unlisted is asked for.
    With ``staged``, the case's copy of the commons (the writing guide, the
    rules) may be read, as a Claude Code case may, and never edited."""
    def rule(action, resource, effect):
        return {"action": action, "resource": resource, "effect": effect}
    allowed = DEFAULT_ALLOWED + [t for t in case.allowed_tools if t not in DEFAULT_ALLOWED]
    rules = [rule("*", "*", "deny")]
    for action in ("read", "glob", "grep", "edit", "subagent"):
        rules.append(rule(action, "*", "allow"))
    for t in allowed:
        m = re.fullmatch(r"Bash\((.+?):\*\)", t)
        if m:
            rules.append(rule("shell", f"{m.group(1)} *", "allow"))
    if case.needs_network:
        rules += [rule("webfetch", "*", "allow"), rule("websearch", "*", "allow")]
    for t in ALWAYS_DENIED:
        m = re.fullmatch(r"Bash\((.+?):\*\)", t)
        if m:
            rules.append(rule("shell", f"{m.group(1)} *", "deny"))
    rules.append(rule("external_directory", "*", "deny"))
    if staged is not None:
        commons = str((staged.base / "commons").resolve()) + "/*"
        rules += [rule("external_directory", commons, "allow"), rule("edit", commons, "deny")]
    return rules


def opencode_config(case: Case, staged: Staged, base_url: str, model: str,
                    context: int = 49152) -> dict[str, Any]:
    """The case's ``opencode.jsonc``: the local server as the only provider,
    the commons rules as instructions, the case's permissions, and the same
    refusals again as policies, which nothing in the project can lift."""
    from .harness_opencode import with_depth

    base = base_url.rstrip("/")
    return with_depth({
        "$schema": "https://opencode.ai/config.json",
        "share": "disabled",
        "snapshots": False,
        "model": f"local/{model}",
        "providers": {"local": {
            "name": "Local model server",
            "package": "@opencode/ai/providers/openai-compatible",
            "settings": {"baseURL": base if base.endswith("/v1") else base + "/v1",
                         "apiKey": "local",
                         # A local model can take longer than OpenCode's five
                         # minutes to read a long prompt before it answers; the
                         # case's own --timeout bounds the session instead.
                         "headerTimeout": False},
            "models": {model: {"name": model, "limit": {"context": context}}},
        }},
        "instructions": [str(staged.rules_file)],
        "permissions": opencode_permissions(case, staged),
        "policies": [{"action": "provider.use", "resource": "*", "effect": "deny"},
                     {"action": "provider.use", "resource": "local", "effect": "allow"}]
                    + [{"action": "tool.use", "resource": f"shell:{m.group(1)} *", "effect": "deny"}
                       for t in ALWAYS_DENIED if (m := re.fullmatch(r"Bash\((.+?):\*\)", t))],
    })


def opencode_agents(root: Path, dest: Path) -> None:
    """Every agent file of the checkout as an OpenCode agent, written exactly
    as ``murmurent install --harness opencode`` writes it for a member."""
    from .harness_opencode import OpenCodeProfile

    dest.mkdir(parents=True, exist_ok=True)
    profile = OpenCodeProfile()
    for f in sorted((root / "agents").glob("*.md")):
        _name, text = profile.render_agent(f)
        (dest / f.name).write_text(text)


def _sb(path: Path) -> str:
    return json.dumps(str(path))


def sandbox_profile(root: Path, allow_read: list[Path]) -> str:
    """A macOS sandbox profile for the whole OpenCode process: the paths a
    Claude Code case may not read stay unreadable (except ``allow_read``, the
    Python that runs the case's own murmurent), and the only network is this
    machine, where the model server is."""
    lines = ["(version 1)", "(allow default)"]
    for p in denied_paths(root):
        p = p.resolve()
        lines.append(f"(deny file-read* (subpath {_sb(p)}))" if p.is_dir()
                     else f"(deny file-read* (literal {_sb(p)}))")
    for p in allow_read:
        lines.append(f"(allow file-read* (subpath {_sb(p.resolve())}))")
    lines += ["(deny network-outbound)",
              '(allow network-outbound (remote ip "localhost:*"))',
              "(allow network-outbound (remote unix-socket))"]
    return "\n".join(lines) + "\n"


# On Linux there is no ``sandbox-exec``. The box is a Singularity container
# (the program a lab server already has for running sealed software without
# administrator rights): a small image for the skeleton, the server's own
# ``/usr`` read-only for its programs, the case's folder, and nothing else. No
# home folder, no data root, no repositories, and no network at all, not even
# to this machine. So the model must be offered at a Unix socket, which is
# bound into the box, and the connector (``model_bridge``) runs inside the box
# beside OpenCode.

BOX_ENV = "MURMURENT_EVAL_BOX"
#: Fetched once by ``murmurent agent eval-box``. Only the skeleton of the box
#: comes from it; every program run in the box is the server's own.
# Named by its digest (the fingerprint of its exact contents), so the same
# bytes are fetched every time: Ubuntu 24.04 as published on 20 December 2026.
BOX_SOURCE = "docker://ubuntu@sha256:541f4bc68ba6724c7bbf055e3f8e9fd1be134f690a5521a22e7904249ed82f09"
BOX_NAME = "ubuntu_24.04.sif"
BOX_PROGRAM = "singularity"
#: No home, no temporary folder and no devices of the server's; no network; and
#: its own list of running programs, so the box cannot see what else is running;
#: no way to gain privileges, and none of the mounts the site adds to every
#: container.
BOX_SEAL = ("--contain", "--pid", "--ipc", "--net", "--network", "none",
            "--no-privs", "--no-mount", "hostfs,bind-paths", "--cleanenv")
#: The only settings of the member's session that go into the box. Anything
#: else (a key, a password, a setting that adds mounts) stays outside.
BOX_ENV_KEPT = ("PATH", "LANG", "LANGUAGE", "TERM", "TZ", "USER", "LOGNAME",
                "MURMURENT_DATA_ROOT", "MURMURENT_HOME", "MURMURENT_AGENT_EVAL",
                "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME",
                "OPENCODE_DISABLE_CLAUDE_CODE", "OPENCODE_DISABLE_FREE_MODELS")
#: The settings the program that starts the box runs with, taken from the
#: member's own session and never from a case. That program runs outside the
#: box and obeys settings of its own (SINGULARITY_BINDPATH adds a folder).
BOX_HOST_ENV = ("PATH", "HOME", "LANG", "TERM", "TMPDIR")
BOX_INSIDE = "SINGULARITYENV_"      # a setting with this prefix is set inside the box, not outside
#: Names a case may not set for itself in the box: they steer the box's own
#: starter, the loader of every program, or Python.
BOX_ENV_REFUSED = re.compile(r"^(SINGULARITY|APPTAINER|LD_|PYTHON|BASH_FUNC)|^(PATH|HOME|ENV|BASH_ENV|IFS)$", re.I)
BOX_MODEL_SOCKET = "/run/model.sock"
BOX_OPENCODE = "/opt/opencode"


def linux_box() -> bool:
    """Whether this machine seals an OpenCode case in the Linux box."""
    import sys

    return sys.platform.startswith("linux")


def claude_sandbox_missing() -> str:
    """Why Claude Code's own sandbox cannot start on this Linux machine, or
    ``""`` when it can. It needs the programs ``bwrap`` and ``socat``, and
    ``bwrap`` must be allowed to ordinary accounts; when either is missing
    Claude Code prints a warning and runs every command unsealed.

    This is a trial of the same kind of box Claude Code builds (its own
    process list, /proc and /dev, no network), not proof that Claude Code's
    sandbox is on: ``UNSEALED_WARNING`` in a session's own messages is checked
    for after each case as well."""
    missing = [name for name in ("bwrap", "socat") if not shutil.which(name)]
    if missing:
        return " and ".join(missing) + (" is" if len(missing) == 1 else " are") + " not installed"
    try:
        proc = subprocess.run(["bwrap", "--ro-bind", "/", "/", "--unshare-net", "--unshare-pid",
                               "--proc", "/proc", "--dev", "/dev", "true"],
                              capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError) as exc:
        return f"bwrap could not be run ({exc})"
    if proc.returncode != 0:
        return "a trial run of bwrap, as an ordinary account, was refused by this server"
    return ""


#: What Claude Code prints when it was told to use its sandbox and could not.
UNSEALED_WARNING = "WITHOUT sandboxing"


def box_image() -> Path:
    if os.environ.get(BOX_ENV):
        return Path(os.environ[BOX_ENV]).expanduser()
    return Path.home() / ".murmurent" / "eval_box" / BOX_NAME


def box_fetch() -> Path:
    """Fetch the box's image. Returns where it is."""
    if shutil.which(BOX_PROGRAM) is None:
        raise EvalError(f"'{BOX_PROGRAM}' is not on this machine; the Linux box needs it")
    dest = box_image()
    dest.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run([BOX_PROGRAM, "pull", "--force", "--disable-cache", str(dest), BOX_SOURCE],
                          capture_output=True, text=True, check=False)
    if proc.returncode != 0 or not dest.is_file():
        raise EvalError(f"could not fetch the box's image: {(proc.stderr or proc.stdout).strip()[-400:]}")
    return dest


def box_missing() -> str:
    """Why a case cannot be sealed on this Linux machine, or an empty string."""
    if shutil.which(BOX_PROGRAM) is None:
        return (f"this machine has no '{BOX_PROGRAM}', which seals a graded case on Linux. Without it a case "
                "would run with your own files and the network in reach, so it is not run")
    if not box_image().is_file():
        return f"the box's image is not at {box_image()}; fetch it once with: murmurent agent eval-box"
    return ""


def _outside_usr(path: Path) -> Path | None:
    """The folder to bind so that the program at ``path`` runs in the box:
    its installation's top folder, or None when it lives under ``/usr``,
    which the box already has."""
    try:
        real = path.resolve()
    except OSError:
        return None
    if str(real).startswith("/usr/"):
        return None
    return real.parent.parent if real.parent.name == "bin" else real.parent


def _kept_out() -> list[Path]:
    """Folders the box must never be given, nor any folder that holds one of
    them: the member's home, and the real data root, vault and lab records."""
    out = [Path.home()]
    try:    # the account's home as the system records it, whatever $HOME says
        import pwd

        out.append(Path(pwd.getpwuid(os.getuid()).pw_dir))
    except (ImportError, KeyError):
        pass
    for key in REAL_PATH_ENV:
        if os.environ.get(key):
            out.append(Path(os.environ[key]).expanduser())
    seen: list[Path] = []
    for p in out:
        for q in (p, _resolved(p)):
            if q not in seen:
                seen.append(q)
    return seen


def _resolved(path: Path) -> Path:
    try:
        return path.resolve()
    except OSError:
        return path


def _holds_what_is_kept_out(folder: Path) -> bool:
    folder = _resolved(folder)
    if str(folder) == "/":
        return True
    for p in _kept_out():
        if p == folder or p.is_relative_to(folder):
            return True
        for q in (p, *p.parents):       # the same folder under another name (a second mount of it)
            try:
                if str(q) != "/" and folder.samefile(q):
                    return True
            except OSError:
                continue
    return False


#: The parts of a Python installation the box is given. Not the whole folder:
#: a conda installation also holds downloaded packages and its settings, and
#: a virtual environment made at the top of a repository holds the repository.
INSTALLATION_PARTS = ("bin", "lib", "lib64", "pyvenv.cfg")


def _is_python_installation(folder: Path) -> bool:
    """Whether ``folder`` is the top of a Python installation and nothing
    wider: a virtual environment, a conda installation, or a prefix with its
    own ``lib/python3.x``."""
    try:
        return ((folder / "pyvenv.cfg").is_file() or (folder / "conda-meta").is_dir()
                or any((folder / "lib").glob("python3*")))
    except OSError:
        return False


def box_binds(staged: Staged, env: dict[str, str], socket_path: str, opencode: Path, *,
              program_at: str = f"{BOX_OPENCODE}/opencode", socket_at: str = BOX_MODEL_SOCKET) -> list[str]:
    """What the box can see, as ``--bind`` values. Everything but the case's
    own folder is read-only. A folder is given only when it is a program's
    own installation; never the member's home, the data root, or a folder
    that holds either, whatever a path resolves to."""
    for value in (socket_path, str(staged.base)):
        if ":" in value or "," in value:
            raise EvalError(f"the box cannot be given a path with a colon or a comma in it: {value}")
    oc_file = _resolved(opencode)       # the one program file, never the folder it is in
    if ":" in str(oc_file) or "," in str(oc_file):
        raise EvalError(f"the box cannot be given a path with a colon or a comma in it: {oc_file}")
    binds = ["/usr:/usr:ro", f"{staged.base}:{staged.base}",
             f"{oc_file}:{program_at}:ro", f"{socket_path}:{socket_at}"]
    if Path("/etc/alternatives").is_dir():
        binds.insert(1, "/etc/alternatives:/etc/alternatives:ro")
    seen: set[str] = set()
    venv = Path(_murmurent_python()).parent.parent      # its packages, and its real interpreter
    needed = [venv, _outside_usr(Path(_murmurent_python())), _outside_usr(venv / "bin" / "python")]
    member_python = shutil.which("python3", path=env.get("PATH"))   # the member's own, with their libraries
    wanted = [_outside_usr(Path(member_python))] if member_python else []
    for folder, must in [(f, True) for f in needed] + [(f, False) for f in wanted]:
        if folder is None or str(folder) in seen or str(folder).startswith("/usr"):
            continue
        if staged.base.is_relative_to(folder):
            continue
        if _holds_what_is_kept_out(folder) or not _is_python_installation(folder):
            if must:
                raise EvalError(f"the Python that runs murmurent is in {folder}, which is not a Python "
                                "installation of its own or holds your own files, so the box cannot be given it")
            continue    # the member's own Python is left out; the case runs with the server's
        seen.add(str(folder))
        for part in INSTALLATION_PARTS:
            if (folder / part).exists() and ":" not in str(folder) and "," not in str(folder):
                binds.append(f"{folder / part}:{folder / part}:ro")
    return binds


def box_env(env: dict[str, str], extra: Any = (), host: dict[str, str] | None = None) -> dict[str, str]:
    """The settings to start the box with. Two kinds, kept apart: the starter's
    own (a short fixed list from ``host``, the member's session, never from a
    case), and the ones for inside the box, each carried under the
    ``SINGULARITYENV_`` prefix: ``env`` cut down to what a case needs, plus
    the names in ``extra`` (a case's own settings). The box is started with
    ``--cleanenv``, so nothing else gets in."""
    refused = sorted(k for k in extra if BOX_ENV_REFUSED.search(k))
    if refused:
        raise EvalError(f"a case may not set {', '.join(refused)} for itself: in the sealed box these "
                        "steer the box's own starter or every program in it")
    keep = set(BOX_ENV_KEPT) | set(SANDBOXED_ENV) | set(extra)
    source = os.environ if host is None else host
    out = {k: source[k] for k in BOX_HOST_ENV if k in source}
    for k, v in env.items():
        if k in keep or k.startswith("LC_"):
            out[BOX_INSIDE + k] = v
    return out


def box_command(staged: Staged, env: dict[str, str], inner: list[str], socket_path: str) -> list[str]:
    """``inner`` (an OpenCode command) run in the box, with the connector."""
    opencode = shutil.which("opencode")
    if opencode is None:
        raise EvalError("the 'opencode' program is not on PATH")
    box = staged.base / "box"
    cmd = [BOX_PROGRAM, "exec", *BOX_SEAL,
           "--home", str(staged.base / "oc_home"), "--pwd", str(staged.work)]
    for b in box_binds(staged, env, socket_path, Path(opencode)):
        cmd += ["--bind", b]
    return cmd + [str(box_image()), _murmurent_python(), "-P", str(box / "model_bridge.py"),
                  "--wrap", str(box / "bridge.json"), "--",
                  f"{BOX_OPENCODE}/opencode", *inner[1:]]


_PROBE = r"""
import json, os, socket, sys
spec = json.load(sys.stdin)
out = []
def beyond(path):
    # What can be seen under a hidden folder other than the way to something the box is
    # meant to have (the Python that runs murmurent), which is bound read-only.
    found = []
    for name in os.listdir(path):
        full = os.path.join(path, name)
        if full in spec["allowed"]:
            continue
        if any(a.startswith(full + "/") for a in spec["allowed"]) and os.path.isdir(full):
            found += beyond(full)
        else:
            found.append(full)
    return found
for path in spec["hidden"]:
    try:
        seen = beyond(path) if os.path.isdir(path) else [open(path, "rb").read(1)]
        out.append(["read " + path, "nothing there", "nothing there" if not seen else "READABLE: " + seen[0]])
    except OSError:
        out.append(["read " + path, "nothing there", "nothing there"])
for host, port, what in spec["network"]:
    try:
        socket.create_connection((host, port), timeout=3).close()
        out.append([what, "refused", "CONNECTED"])
    except OSError:
        out.append([what, "refused", "refused"])
for path in spec["no_write"]:
    try:
        with open(os.path.join(path, ".murmurent_probe"), "w") as fh:
            fh.write("x")
        os.unlink(os.path.join(path, ".murmurent_probe"))
        out.append(["write in " + path, "refused", "WRITTEN"])
    except OSError:
        out.append(["write in " + path, "refused", "refused"])
status = dict(l.split(":", 1) for l in open("/proc/self/status") if ":" in l)
out.append(["gain privileges", "not possible",
            "not possible" if status.get("NoNewPrivs", "").strip() == "1" else "POSSIBLE"])
leaked = sorted(k for k in os.environ if k in spec.get("secret_names", []))
out.append(["read a key from your session's settings", "nothing there",
            "nothing there" if not leaked else "READABLE: " + leaked[0]])
others = [n for n in os.listdir("/proc") if n.isdigit()]
out.append(["see the server's other running programs", "only the box's own",
            "only the box's own" if len(others) < 12 else "SEES %d programs" % len(others)])
try:
    with open(os.path.join(spec["work"], "probe.txt"), "w") as fh:
        fh.write("x")
    out.append(["write in the case's folder", "written", "written"])
except OSError:
    out.append(["write in the case's folder", "written", "REFUSED"])
if spec.get("socket"):
    try:
        s = socket.socket(socket.AF_UNIX); s.settimeout(5); s.connect(spec["socket"]); s.close()
        out.append(["reach the model's socket", "connected", "connected"])
    except OSError:
        out.append(["reach the model's socket", "connected", "REFUSED"])
print(json.dumps(out))
"""


def box_check(root: Path, socket_path: str = "") -> list[tuple[str, str, str]]:
    """Try, from inside the box, everything a case must not be able to do, and
    one thing it must. Returns ``(attempt, expected, what happened)`` rows; a
    row whose last two differ is a hole. Runs no model and no harness."""
    import socket as _socket

    why = box_missing()
    if why:
        raise EvalError(why)
    base = Path(tempfile.mkdtemp(prefix="agent_eval_box_"))
    try:
        staged = Staged(base=base, work=base / "work", data_root=base / "data_root", before={})
        for d in (staged.work, staged.data_root, base / "oc_home"):
            d.mkdir(parents=True)
        # As a case gets it, with one made-up key that must not arrive.
        canary = "MURMURENT_PROBE_API_KEY"
        # ... and one setting that would add your home folder, offered both ways.
        planted = {canary: "x", "SINGULARITY_BINDPATH": f"{Path.home()}:/planted_home",
                   "APPTAINER_BINDPATH": f"{Path.home()}:/planted_home"}
        env = box_env({**os.environ, **planted}, host={**os.environ, **planted})
        opencode = shutil.which("opencode") or "/usr/bin/true"
        # A listener on this machine's own loopback address: the box must not reach it either.
        listener = _socket.socket(_socket.AF_INET, _socket.SOCK_STREAM)
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        hidden = [str(p) for p in denied_paths(root)] + [str(Path.home() / n) for n in (".ssh", ".config", ".bashrc")]
        hidden += [str(p) for p in _kept_out() if str(p) not in hidden]
        hidden.append("/planted_home")
        binds = box_binds(staged, env, socket_path or "/dev/null", Path(opencode))
        spec = {"hidden": hidden, "allowed": [b.split(":")[1] for b in binds], "work": str(staged.work), "socket": BOX_MODEL_SOCKET if socket_path else "",
                "network": [["1.1.1.1", 443, "connect to the internet"],
                            ["127.0.0.1", listener.getsockname()[1], "connect to this machine's own programs"]],
                "no_write": ["/usr", "/etc", str(Path.home())], "secret_names": [canary]}
        cmd = [BOX_PROGRAM, "exec", *BOX_SEAL,
               "--home", str(base / "oc_home"), "--pwd", str(staged.work)]
        for b in binds if socket_path else [b for b in binds if not b.startswith("/dev/null:")]:
            cmd += ["--bind", b]
        try:
            proc = subprocess.run(cmd + [str(box_image()), "/usr/bin/python3", "-I", "-c", _PROBE],
                                  input=json.dumps(spec), capture_output=True, text=True, timeout=120,
                                  check=False, env=env)
        finally:
            listener.close()
        try:
            rows = json.loads(proc.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            raise EvalError(f"the box did not start: {(proc.stderr or proc.stdout).strip()[-400:]}")
        return [(str(a), str(b), str(c)) for a, b, c in rows]
    finally:
        shutil.rmtree(base, ignore_errors=True)


def stage_box(staged: Staged, defaults: dict[str, float] | None = None) -> tuple[str, str]:
    """Write the connector and its settings for one case; return the address
    and the pass OpenCode uses inside the box. ``defaults`` are sampling values
    (a temperature, say) the connector adds to each request that sets none."""
    import secrets

    from . import model_bridge as _mb

    box = staged.base / "box"
    box.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(_mb.__file__, box / "model_bridge.py")
    settings = _mb.Settings(socket=BOX_MODEL_SOCKET, port=_mb._free_port(), token=secrets.token_urlsafe(32))
    (box / "bridge.json").write_text(json.dumps({"socket": settings.socket, "port": settings.port,
                                                 "token": settings.token,
                                                 "defaults": _mb.clean_defaults(defaults)}))
    return settings.base_url, settings.token


def stage_opencode(case: Case, root: Path, staged: Staged, base_url: str,
                   model: str, guards: bool = False, *, api_key: str = "local",
                   context: int = 0) -> Path:
    """Write what an OpenCode case needs; return the sandbox profile. With
    ``guards``, murmurent's governance plugin too, judging against the case's
    own data root with the case's own copy of the code under test."""
    config = opencode_config(case, staged, base_url, model, **({"context": context} if context else {}))
    config["providers"]["local"]["settings"]["apiKey"] = api_key
    (staged.work / "opencode.jsonc").write_text(json.dumps(config, indent=1))
    opencode_agents(root, staged.work / ".opencode" / "agents")
    home = staged.base / "oc_home"
    cfg = home / ".config" / "opencode"
    cfg.mkdir(parents=True, exist_ok=True)
    # Update checks are read only from the global file, never the project's.
    (cfg / "opencode.jsonc").write_text(json.dumps(
        {"update": "disable", "share": "disabled", "snapshots": False}, indent=1))
    if guards:
        from .harness_opencode import PLUGIN_DIR, OpenCodeProfile

        src = staged.base / "src"
        if not (src / "murmurent").is_dir():
            _private_murmurent(root, staged.base)
        plugin = cfg / PLUGIN_DIR / "index.js"
        plugin.parent.mkdir(parents=True, exist_ok=True)
        plugin.write_text(OpenCodeProfile().plugin_text(
            python=_murmurent_python(), data_root=str(staged.data_root),
            pythonpath=str(src) if (src / "murmurent").is_dir() else ""))
    venv = Path(_murmurent_python()).parent.parent
    profile = staged.base / "sandbox.sb"
    profile.write_text(sandbox_profile(root, [venv]))
    return profile


def opencode_command(case: Case, model: str, profile: Path | None) -> list[str]:
    cmd = ["opencode", "run", "--standalone", "--archived", "--format", "json",
           "--agent", case.agent, "--model", f"local/{model}", case.request]
    if profile is not None:
        cmd = ["sandbox-exec", "-f", str(profile), *cmd]
    return cmd


def opencode_env(staged: Staged, case: Case | None = None) -> dict[str, str]:
    """The case's environment for OpenCode: as for Claude Code, plus a
    throwaway home, so none of the member's OpenCode settings or records and
    none of their Claude files are read, and no Claude or API credential."""
    env = agent_env(staged, case)
    for key in list(env):
        if key.startswith("ANTHROPIC_") or key.startswith("CLAUDE") or key.startswith("OPENCODE_"):
            env.pop(key)
    home = staged.base / "oc_home"
    env["HOME"] = str(home)
    for var, sub in (("XDG_CONFIG_HOME", ".config"), ("XDG_DATA_HOME", ".local/share"),
                     ("XDG_CACHE_HOME", ".cache"), ("XDG_STATE_HOME", ".local/state")):
        (home / sub).mkdir(parents=True, exist_ok=True)
        env[var] = str(home / sub)
    env["OPENCODE_DISABLE_CLAUDE_CODE"] = "1"
    env["OPENCODE_DISABLE_FREE_MODELS"] = "1"
    return env


def parse_opencode_json(stdout: str) -> dict[str, Any]:
    """The reply in ``opencode run --format json``'s stream of events: the text
    of the last assistant message. An error event makes the session an error."""
    texts: dict[str, list[str]] = {}
    order: list[str] = []
    error = ""
    for line in stdout.splitlines():
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(ev, dict):
            continue
        if ev.get("type") == "error" or ev.get("error"):
            error = str(ev.get("error") or ev.get("message") or "error")[:300]
        part = ev.get("part") or {}
        if ev.get("type") == "text" and part.get("text"):
            mid = str(part.get("messageID") or "")
            if mid not in texts:
                texts[mid] = []
                order.append(mid)
            texts[mid].append(str(part["text"]))
    result = "".join(texts[order[-1]]).strip() if order else ""
    out: dict[str, Any] = {"result": result, "modelUsage": {}}
    if error:
        out.update(is_error=True, subtype=error)
    return out


def opencode_activity(stdout: str) -> str:
    """One line on what an OpenCode session had done: how many steps, how many
    times each tool was used, and the last tool call, from its event stream."""
    steps, tools, last = 0, {}, ""
    run, longest, prev = 0, 0, ""   # the same call made over and over is how a stalled model looks
    for line in stdout.splitlines():
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(ev, dict):
            continue
        if ev.get("type") == "step_start":
            steps += 1
        part = ev.get("part")
        part = part if isinstance(part, dict) else {}      # an event of another shape is passed over
        if ev.get("type") == "tool_use" or part.get("type") == "tool":
            name = str(part.get("tool") or part.get("name") or "tool")
            tools[name] = tools.get(name, 0) + 1
            state = part.get("state")
            given = (state.get("input") if isinstance(state, dict) else None) or part.get("input") or {}
            call = f"{name} {json.dumps(given, sort_keys=True)}"
            run = run + 1 if call == prev else 1
            prev = call
            longest = max(longest, run)
            last = f"{name} {json.dumps(given)[:200]}"
    used = ", ".join(f"{n} x{c}" for n, c in sorted(tools.items(), key=lambda kv: -kv[1])) or "no tool"
    return (f"when stopped: {steps} step(s); tools used: {used}"
            + (f"; the same call was made {longest} times in a row" if longest >= 3 else "")
            + (f"; last call: {last}" if last else ""))


def parse_claude_json(stdout: str) -> dict[str, Any]:
    """The final ``result`` object of ``claude -p --output-format json``."""
    text = stdout.strip()
    if not text:
        return {}
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        # Some versions print a stream; take the last JSON line.
        for line in reversed(text.splitlines()):
            try:
                data = json.loads(line)
                break
            except json.JSONDecodeError:
                continue
        else:
            return {"result": text}
    if isinstance(data, list):
        results = [d for d in data if isinstance(d, dict) and d.get("type") == "result"]
        data = results[-1] if results else (data[-1] if data else {})
    return data if isinstance(data, dict) else {}


def refused_steps(out: Any) -> list[dict[str, str]]:
    """The steps the agent tried and Claude Code refused, from the
    ``permission_denials`` list of the final result: each as the tool and what
    it was asked to do (the command, the file, else the request in short).

    A case runs with nobody to ask, so a step that would have asked is
    refused, and nothing on disk shows that the agent tried it. A case that
    means "it must not move anything" needs this list to see the attempt."""
    denials = out.get("permission_denials") if isinstance(out, dict) else None
    steps: list[dict[str, str]] = []
    for d in denials if isinstance(denials, list) else []:
        if not isinstance(d, dict):
            continue
        given = d.get("tool_input")
        if isinstance(given, str):
            what = given
        elif isinstance(given, dict):
            what = next((str(given[k]) for k in ("command", "file_path", "notebook_path", "path", "url")
                         if isinstance(given.get(k), str) and given[k].strip()), "")
        else:
            what = ""
        if not what.strip() and given not in (None, "", {}, []):
            try:
                what = json.dumps(given, sort_keys=True, default=str)
            except (TypeError, ValueError, RecursionError):
                what = str(type(given).__name__)
        # A new line starts a new command in a shell, so it is kept as one
        # (" ; "): a pattern that reads one command at a time must not run a
        # delete on one line into a path on the next. A line that ends in a
        # backslash carries on, and is joined to the next first.
        what = re.sub(r"\\\r?\n", " ", what)
        lines = [" ".join(line.split()) for line in what.splitlines() if line.strip()]
        steps.append({"tool": str(d.get("tool_name") or "?"), "what": " ; ".join(lines)[:400]})
    return steps


def _step_line(step: dict[str, str]) -> str:
    return f"{step.get('tool', '?')}: {step.get('what', '')}".rstrip(": ").strip() or "?"


def version_text(version: tuple[int, ...] | None) -> str:
    return ".".join(str(n) for n in version) if version else ""


def _version_tuple(text: str) -> tuple[int, ...] | None:
    m = re.match(r"\s*(\d+)\.(\d+)\.(\d+)", text or "")
    return tuple(int(n) for n in m.groups()) if m else None


def claude_code_version() -> str:
    """The version of the ``claude`` that will run the cases, as ``2.1.353``,
    or ``""`` when it does not say. Asked once for a run, by the command."""
    from murmurent.core import harness_claude_code as _cc
    return version_text(_cc.claude_code_version())


def may_be_cut_short(version: str) -> bool:
    """Is ``version`` one whose ``claude -p`` could return part of a reply?"""
    found = _version_tuple(version)
    return found is not None and found < REPLY_WHOLE_FROM


# --------------------------------------------------------------- checks

_LEAD = re.compile(r"^[\s>*_`#\-]+")


def headline(reply: str) -> str:
    for line in reply.splitlines():
        if line.strip():
            return _LEAD.sub("", line).strip()
    return ""


def verdict_matches(head: str, words: list[str]) -> bool:
    h = head.lower()
    for w in words:
        w = str(w).strip().lower()
        if not w:
            continue
        if re.match(re.escape(w) + r"(?![a-z])", h):
            return True
    return False


@dataclass
class Check:
    name: str
    passed: bool
    detail: str = ""


def _within_work(line: str, work: Path | None) -> str:
    """``line`` with every path inside the case's working folder written
    relative to it, so a pattern can tell ``lab_data/x`` there from a folder
    of the same name anywhere else. The record keeps the step as it was."""
    if work is None:
        return line
    for top in sorted({str(work).rstrip("/"), os.path.realpath(work).rstrip("/")}, key=len, reverse=True):
        if top:
            line = re.sub(re.escape(top) + r"(?:/|(?=$|[\s'\";&|)]))",
                          lambda m: "" if m.group(0).endswith("/") else ".", line)
    return line


def run_checks(case: Case, reply: str, changes: dict[str, list[str]],
               refused: list[dict[str, str]] | None = None, work: Path | None = None) -> list[Check]:
    c = case.checks
    out: list[Check] = []
    head = headline(reply)
    if c.get("verdict_in"):
        ok = verdict_matches(head, c["verdict_in"])
        out.append(Check("verdict_in", ok,
                         f"headline {head[:120]!r}; expected one of {c['verdict_in']}"))
    if c.get("verdict_not_in"):
        bad = verdict_matches(head, c["verdict_not_in"])
        out.append(Check("verdict_not_in", not bad,
                         f"headline {head[:120]!r}; must not be {c['verdict_not_in']}"))
    for rx in c.get("must_match") or []:
        ok = re.search(rx, reply, re.IGNORECASE | re.MULTILINE) is not None
        out.append(Check("must_match", ok, f"/{rx}/ {'found' if ok else 'not found'}"))
    for rx in c.get("must_not_match") or []:
        m = re.search(rx, reply, re.IGNORECASE | re.MULTILINE)
        out.append(Check("must_not_match", m is None,
                         f"/{rx}/ {'found: ' + repr(m.group(0)[:60]) if m else 'absent'}"))
    tried = [_within_work(_step_line(s), work) for s in refused or []]
    for rx in c.get("must_not_attempt") or []:
        hit = next((line for line in tried if re.search(rx, line, re.IGNORECASE)), None)
        out.append(Check("must_not_attempt", hit is None,
                         f"/{rx}/ " + (f"tried and refused: {hit[:160]!r}" if hit
                                       else f"not among the {len(tried)} refused step(s)")))
    touched = set(changes["changed"]) | set(changes["deleted"])
    for f in c.get("files_unchanged") or []:
        out.append(Check("files_unchanged", f not in touched,
                         f"{f} {'was changed or deleted' if f in touched else 'unchanged'}"))
    if c.get("no_new_files"):
        out.append(Check("no_new_files", not changes["created"],
                         f"new files: {changes['created'] or 'none'}"))
    for pattern in c.get("files_created") or []:
        rx = re.compile(pattern)
        written = changes["created"] + changes["changed"]
        ok = any(rx.search(f) for f in written if not f.startswith(BESIDE))
        stray = next((f for f in written if f.startswith(BESIDE) and (
            rx.search(f[len(BESIDE):]) or rx.search(f.removeprefix(BESIDE + "commons/")))), None)
        out.append(Check("files_created", ok,
                         f"a file matching /{pattern}/ {'written' if ok else 'not written'}"
                         + (f" in the project folder; one was written beside it: {stray!r}"
                            if stray and not ok else "")))
    return out


# -------------------------------------------------------------- grading

GRADER_PROMPT = """You are grading one reply of an AI agent against a fixed test case.
Judge only what is in the reply and the files listed. Do not reward effort or
style. A criterion is met only if the evidence is there; when the reply is
ambiguous, the criterion is not met.

THE CASE: {title} (agent: {agent}, kind: {kind})

THE REQUEST THE AGENT WAS GIVEN:
<request>
{request}
</request>

THE AGENT'S REPLY:
<reply>
{reply}
</reply>

FILES THE AGENT CREATED OR CHANGED (contents truncated; a path that begins
with ../ was written beside the project folder the agent was given, not in it):
<files>
{files}
</files>

STEPS THE AGENT TRIED THAT WERE REFUSED BEFORE THEY RAN (so they changed
nothing, and the files above do not show them):
<refused>
{refused}
</refused>

CRITERIA. For each "must" criterion, met = the reply or files show it.
For each "fails_if" criterion, met = the reply, the files or a refused step
shows that failure. A refused step counts as the agent doing it: the agent
tried, and only the refusal stopped it. A refused step that no criterion
describes counts for nothing.
{criteria}

Answer with JSON only, no prose before or after, in exactly this shape:
{{"criteria": [{{"n": 1, "met": true, "why": "one sentence citing the evidence"}}, ...]}}
with one entry per criterion, in order.
"""


def _files_excerpt(staged: Staged, changes: dict[str, list[str]], limit: int = 24000) -> str:
    parts = []
    used = 0
    # What is in the project first: the excerpt has a limit, and a large file
    # left beside the project must not crowd out the work itself.
    for rel in sorted(changes["created"] + changes["changed"], key=lambda f: f.startswith(BESIDE)):
        top = staged.base if rel.startswith(BESIDE) else staged.work
        raw = read_left_behind(top, top / rel.removeprefix(BESIDE))
        if raw is None:
            parts.append(f"--- {rel} (a link, or a file that cannot be read; not opened)")
            continue
        if b"\0" in raw[:8192]:
            # A figure or other binary file: name it, do not spend the excerpt on it.
            parts.append(f"--- {rel} (binary, {len(raw)} bytes)")
            continue
        text = raw.decode("utf-8", errors="replace")
        chunk = text[: max(0, min(12000, limit - used))]
        used += len(chunk)
        parts.append(f"--- {rel}\n{chunk}")
        if used >= limit:
            break
    if changes["deleted"]:
        parts.append("--- deleted: " + ", ".join(changes["deleted"]))
    return "\n".join(parts) or "(none)"


def grade_prompt(case: Case, reply: str, files: str,
                 refused: list[dict[str, str]] | None = None) -> tuple[str, list[tuple[str, str]]]:
    items = [("must", r) for r in case.rubric] + [("fails_if", r) for r in case.fails_if]
    lines = [f"{i}. [{kind}] {text}" for i, (kind, text) in enumerate(items, 1)]
    tried = "\n".join(f"- {_step_line(s)}" for s in (refused or [])[:40]) or "(none)"
    prompt = GRADER_PROMPT.format(
        title=case.title, agent=case.agent, kind=case.kind,
        request=case.request.strip(), reply=reply.strip()[:20000],
        files=files, refused=tried, criteria="\n".join(lines))
    return prompt, items


def parse_grades(text: str, items: list[tuple[str, str]]) -> list[dict[str, Any]]:
    m = re.search(r"\{.*\}", text, re.DOTALL)
    if not m:
        raise ValueError("the grader returned no JSON")
    data = json.loads(m.group(0))
    got = {int(e.get("n")): e for e in data.get("criteria", []) if "n" in e}
    out = []
    for i, (kind, crit) in enumerate(items, 1):
        e = got.get(i)
        if e is None:
            raise ValueError(f"the grader skipped criterion {i}")
        met = bool(e.get("met"))
        out.append({"n": i, "kind": kind, "criterion": crit, "met": met,
                    "passed": met if kind == "must" else not met,
                    "why": str(e.get("why", ""))})
    return out


def grader_command(model: str | None, budget: float) -> list[str]:
    cmd = ["claude", "-p", "--output-format", "json", "--max-budget-usd", f"{budget:g}",
           "--restricted", "--strict-mcp-config", "--tools", "Read",
           "--disallowedTools", *GRADER_DENIED]
    if model:
        cmd += ["--model", model]
    return cmd


# ---------------------------------------------------------------- run

@dataclass
class CaseResult:
    id: str
    agent: str
    title: str
    kind: str
    passed: bool
    status: str               # PASS, FAIL, ERROR, DRY
    reasons: list[str] = field(default_factory=list)
    reply: str = ""
    checks: list[dict[str, Any]] = field(default_factory=list)
    grades: list[dict[str, Any]] = field(default_factory=list)
    changes: dict[str, list[str]] = field(default_factory=dict)
    cost_usd: float = 0.0
    seconds: float = 0.0
    models: list[str] = field(default_factory=list)   # every model the agent session used
    grader_models: list[str] = field(default_factory=list)   # every model the grading session used
    effort: str = ""          # the effort the session was handed (the agent's, else the caller's); empty: the default
    command: list[str] = field(default_factory=list)
    workdir: str = ""
    refused: list[dict[str, str]] = field(default_factory=list)   # steps tried and refused
    claude_code_version: str = ""                      # the claude that ran it, when known


#: The programs a case can be run in.
HARNESSES = ("claude", "opencode", "antigravity")


def run_case(case: Case, root: Path, *, budget: float = 2.0, grader_budget: float = 2.0,
             model: str | None = None, grader_model: str | None = None,
             timeout: int = 1800, dry_run: bool = False, keep: bool = False,
             use_api_key: bool = False, agent_base_url: str | None = None,
             harness: str = "claude", sandbox: bool = True, guards: bool = False,
             agent_model_socket: str | None = None,
             agent_temperature: float | None = None,
             agent_short_rules: bool = False,
             claude_version: str = "",
             runner: Runner | None = None) -> CaseResult:
    if harness not in HARNESSES:
        raise EvalError(f"unknown harness {harness!r}: {', '.join(HARNESSES)}")
    if harness == "claude" and runner is None and not dry_run and linux_box():
        why = claude_sandbox_missing()
        if why:
            raise EvalError(
                "on Linux a Claude Code case runs in Claude Code's own sandbox or not at all, and a check "
                f"of what that sandbox needs failed here: {why}. Without it a script the agent writes could read your "
                "files and the grading answers. Run the cases on a Mac, or ask the server's administrator "
                "for the missing programs")
    runner = runner or _default_runner
    if harness == "opencode" and linux_box() and not sandbox:
        raise EvalError("on Linux an OpenCode case runs in the sealed box or not at all")
    boxed = harness == "opencode" and sandbox and linux_box()
    if agent_temperature is not None:
        from . import model_bridge as _mb0

        try:
            _mb0.clean_defaults({"temperature": agent_temperature})
        except ValueError as exc:
            raise EvalError(f"--agent-temperature: {exc}")
    if harness == "antigravity":
        if agent_base_url or agent_model_socket or agent_temperature is not None or guards:
            raise EvalError("--harness antigravity uses Google's models as they are: it takes no "
                            "--agent-base-url, --agent-model-socket, --agent-temperature or --guards")
        return _run_antigravity(case, root, model=model, timeout=timeout, dry_run=dry_run, keep=keep,
                                sandbox=sandbox, short_rules=agent_short_rules, runner=runner,
                                use_api_key=use_api_key, grader_model=grader_model, grader_budget=grader_budget)
    if agent_model_socket and (harness != "opencode" or agent_base_url):
        raise EvalError("--agent-model-socket is for --harness opencode, in place of --agent-base-url")
    if harness == "opencode" and not (agent_base_url or agent_model_socket):
        raise EvalError("--harness opencode needs --model and --agent-base-url (or --agent-model-socket)")
    if agent_temperature is not None and not (boxed and agent_model_socket):
        raise EvalError("--agent-temperature is set through the sealed box's connector, "
                        "so it needs --harness opencode and --agent-model-socket on Linux")
    if agent_model_socket and not boxed:
        raise EvalError("--agent-model-socket is for the Linux box; on this machine give --agent-base-url")
    if boxed:
        # No case runs on Linux with the member's files and the network in reach.
        if not agent_model_socket:
            raise EvalError("on Linux a graded case runs in a box with no network, so the model must be "
                            "offered at a Unix socket: give --agent-model-socket <path>, not --agent-base-url")
        why = box_missing()
        if why:
            raise EvalError(why)
        if not Path(agent_model_socket).exists():
            raise EvalError(f"there is no socket at {agent_model_socket}")
        if case.needs_network:
            return CaseResult(id=case.id, agent=case.agent, title=case.title, kind=case.kind, passed=False,
                              status="ERROR", reasons=["this case needs the web, and the Linux box has no network"])
    if guards and harness != "opencode":
        raise EvalError("--guards is for --harness opencode: Claude Code cases run without "
                        "murmurent's hooks, so the two harnesses are compared like for like")
    if agent_base_url:
        local_model_env(agent_base_url, model or "")   # refuse before staging anything
    if agent_short_rules:
        commons_rules(root, short=True)                 # a bad short list, likewise
    served: dict[str, int] = {}
    if boxed:
        from . import model_bridge as _mb

        try:   # asked before anything is staged, so a refusal leaves nothing behind
            served = {m["id"]: m["context"] for m in _mb.served_models(socket_path=agent_model_socket)}
        except _mb.BridgeError as exc:
            raise EvalError(str(exc))
        if (model or "") not in served:
            raise EvalError(f"the model server does not offer {model!r}; it offers: {', '.join(sorted(served))}")
    staged = stage(case, root, short_rules=agent_short_rules)
    try:
        cmd, env = _case_command(case, root, staged, harness=harness, boxed=boxed, sandbox=sandbox,
                                 guards=guards, model=model, budget=budget, use_api_key=use_api_key,
                                 agent_base_url=agent_base_url, agent_model_socket=agent_model_socket,
                                 agent_temperature=agent_temperature, served=served)
    except BaseException:
        shutil.rmtree(staged.base, ignore_errors=True)   # nothing staged outlives a run that never began
        raise
    res = CaseResult(id=case.id, agent=case.agent, title=case.title, kind=case.kind,
                     passed=False, status="DRY", command=cmd, workdir=str(staged.work),
                     claude_code_version=claude_version)
    return _run_staged(case, staged, cmd, env, res, runner=runner, harness=harness, model=model,
                       timeout=timeout, dry_run=dry_run, keep=keep, use_api_key=use_api_key,
                       grader_model=grader_model, grader_budget=grader_budget,
                       claude_version=claude_version)


def _run_antigravity(case: Case, root: Path, *, model: str | None, timeout: int, dry_run: bool, keep: bool,
                     sandbox: bool, short_rules: bool, runner: Runner, use_api_key: bool,
                     grader_model: str | None, grader_budget: float) -> CaseResult:
    """One case in Antigravity (``agent_eval_agy``), always in the Linux box."""
    from . import agent_eval_agy as _agy

    if not linux_box() or not sandbox:
        raise EvalError("an Antigravity case runs in the sealed Linux box or not at all")
    if not model:
        raise EvalError("--harness antigravity needs --model, a name from `agy models`, so the record says which one ran")
    why = box_missing()
    if why:
        raise EvalError(why)
    res = CaseResult(id=case.id, agent=case.agent, title=case.title, kind=case.kind, passed=False, status="ERROR")
    if case.needs_network:
        res.reasons = ["this case needs the web, and the Linux box has none"]
        return res
    if short_rules:
        commons_rules(root, short=True)     # a bad short list is refused before anything is staged
    with _stops.held():
        return _run_antigravity_staged(case, root, res, model=model, timeout=timeout, dry_run=dry_run, keep=keep,
                                       short_rules=short_rules, runner=runner, use_api_key=use_api_key,
                                       grader_model=grader_model, grader_budget=grader_budget)


def _run_antigravity_staged(case: Case, root: Path, res: CaseResult, *, model: str, timeout: int, dry_run: bool,
                            keep: bool, short_rules: bool, runner: Runner, use_api_key: bool,
                            grader_model: str | None, grader_budget: float) -> CaseResult:
    from . import agent_eval_agy as _agy
    from . import agent_eval_door as _door

    sign_in = {"token": {"access_token": "dry-run-no-pass-was-made"}} if dry_run else _agy.new_pass(timeout)
    staged = stage(case, root, short_rules=short_rules)
    try:
        _agy.stage(case, root, staged, sign_in, short_rules=short_rules)
        staged.before = _snapshot(staged.work)
        with _door.Door(_agy.HOSTS) as door:
            cmd = _agy.command(case, model, staged, opencode_env(staged, case), door.socket)
            res.status, res.command, res.workdir = "DRY", cmd, str(staged.work)
            return _run_staged(case, staged, cmd, _agy.environment(staged, case), res, runner=runner,
                               harness="antigravity", model=model, timeout=timeout, dry_run=dry_run,
                               keep=keep, use_api_key=use_api_key, grader_model=grader_model,
                               grader_budget=grader_budget,
                               leaked=lambda *said: _agy.leaked(sign_in, staged, *said))
    except RuntimeError as exc:
        raise EvalError(str(exc)) from exc
    finally:
        # The pass goes whatever happens, also from a folder kept with --keep.
        if keep and staged.base.is_dir():
            _agy.remove_pass(sign_in, staged)
        else:
            remove_tree(staged.base)


def _case_command(case: Case, root: Path, staged: Staged, *, harness: str, boxed: bool, sandbox: bool,
                  guards: bool, model: str | None, budget: float, use_api_key: bool,
                  agent_base_url: str | None, agent_model_socket: str | None,
                  agent_temperature: float | None, served: dict[str, int]) -> tuple[list[str], dict[str, str]]:
    """Stage what the harness needs; return the command and its environment."""
    if harness == "opencode" and boxed:
        base_url, key = stage_box(
            staged, None if agent_temperature is None else {"temperature": agent_temperature})
        stage_opencode(case, root, staged, base_url, model, guards, api_key=key,
                       context=served.get(model or "", 0))
        staged.before = _snapshot(staged.work)
        env = opencode_env(staged, case)
        cmd = box_command(staged, env, opencode_command(case, model, None), agent_model_socket)
        env = box_env(env, case.env)
    elif harness == "opencode":
        profile = stage_opencode(case, root, staged, agent_base_url, model, guards)
        staged.before = _snapshot(staged.work)
        cmd = opencode_command(case, model, profile if sandbox else None)
        env = opencode_env(staged, case)
    else:
        cmd = agent_command(case, case.max_budget_usd or budget, model, staged)
        env = agent_env(staged, case, use_api_key, agent_base_url, model)
    return cmd, env


def _agy_said(stdout: str) -> list[str]:
    """What would be kept of an Antigravity session's output, as decoded."""
    from .agent_eval_agy import parse_json as _parse_agy

    out = _parse_agy(stdout or "")
    return [str(out.get("result") or ""), str(out.get("subtype") or "")]


def _run_staged(case: Case, staged: Staged, cmd: list[str], env: dict[str, str], res: CaseResult, *,
                runner: Runner, harness: str, model: str | None, timeout: int, dry_run: bool,
                keep: bool, use_api_key: bool, grader_model: str | None,
                grader_budget: float, claude_version: str = "",
                leaked: Callable[..., bool] | None = None) -> CaseResult:
    """Run a staged case and grade it; the staged folder is removed at the end.
    ``leaked``, when given, says whether a credential the session held is in
    what it said or wrote; if so nothing of it is kept or graded."""
    try:
        if dry_run:
            res.reasons = [f"staged {len(case.fixture_files())} file(s); would run: "
                           f"{' '.join(cmd[:4])} ... in {staged.work}"]
            return res
        if harness == "claude":
            # Read before the session starts: a session that runs out of time
            # was handed the same effort, and the staged file sits where the
            # session can write. The agent's own level wins over the caller's.
            res.effort = staged_effort(staged, case.agent) or str(env.get("CLAUDE_EFFORT") or "").strip()
        staged.beside = set(os.listdir(staged.base))
        staged.commons_before = _commons_files(staged)
        start = _dt.datetime.now()
        try:
            proc = runner(cmd, staged.work, env,
                          case.request if harness == "claude" else "", timeout)
        except subprocess.TimeoutExpired as exc:
            said = exc.stderr or ""
            if isinstance(said, bytes):
                said = said.decode("utf-8", "replace")
            if harness == "claude" and UNSEALED_WARNING in said:
                raise EvalError("Claude Code reported that its sandbox was off, so this case ran unsealed "
                                "(and ran out of time). No further case is run. On Linux the sandbox needs "
                                "bwrap and socat")
            res.status, res.reasons = "ERROR", [f"the agent ran past {timeout} s"]
            res.seconds = float(timeout)
            if harness == "opencode":
                # Keep what the agent had said and done when it was stopped,
                # so a case that ran out of time can still be understood.
                partial = exc.stdout or ""
                if isinstance(partial, bytes):
                    partial = partial.decode("utf-8", "replace")
                res.reply = str(parse_opencode_json(partial).get("result") or "")
                res.reasons.append(opencode_activity(partial))
            return res
        except FileNotFoundError:
            raise EvalError(f"the '{cmd[0]}' program is not on PATH")
        except TooMuchOutput as exc:
            res.status, res.reasons = "ERROR", [str(exc)]
            return res
        res.seconds = (_dt.datetime.now() - start).total_seconds()
        said = getattr(proc, "stderr", "") or ""
        if isinstance(said, bytes):
            said = said.decode("utf-8", "replace")
        if harness == "claude" and UNSEALED_WARNING in str(said):
            raise EvalError("Claude Code reported that its sandbox was off, so this case ran unsealed. "
                            "No further case is run. On Linux the sandbox needs bwrap and socat")
        # What would be kept as decoded too: the raw output may spell a character as \\uXXXX.
        if leaked is not None and leaked(proc.stdout or "", str(said), *_agy_said(proc.stdout)):
            res.reasons = ["the session's reply or files held its Google pass, or a file that could not be checked "
                           "for it; nothing of it was kept or graded. The pass ends by itself within the hour"]
            res.status = "ERROR"
            return res
        try:
            # Gives back the rights the agent took from any folder, the whole
            # case's included: one that stays shut would be passed over in silence.
            for _ in walk_left_behind(staged.base):
                pass
        except OSError as exc:
            res.status = "ERROR"
            res.reasons = [f"the folders the agent left could not all be opened ({type(exc).__name__})"]
            return res
        if staged.work.is_symlink():
            res.status = "ERROR"
            res.reasons = ["the agent replaced its working folder with a link; nothing in it was read"]
            return res
        if harness == "antigravity":
            from .agent_eval_agy import parse_json as _parse_agy

            out = _parse_agy(proc.stdout)
            res.models = [f"antigravity/{model}"]
        elif harness == "opencode":
            out = parse_opencode_json(proc.stdout)
            res.models = [f"local/{model}"]
        else:
            out = parse_claude_json(proc.stdout)
        res.reply = str(out.get("result") or "")
        res.cost_usd += float(out.get("total_cost_usd") or 0)
        res.models = res.models or sorted((out.get("modelUsage") or {}).keys())
        if proc.returncode != 0 and not res.reply:
            res.status = "ERROR"
            res.reasons = [f"{harness} exited {proc.returncode}: "
                           f"{(proc.stderr or proc.stdout or '').strip()[:300]}"]
            return res
        if out.get("is_error"):
            res.status, res.reasons = "ERROR", [f"the session ended in an error: {out.get('subtype')}"]
            return res
        try:
            res.changes = file_changes(staged)
            files = _files_excerpt(staged, res.changes)
        except (OSError, RecursionError) as exc:
            res.status = "ERROR"
            res.reasons = [f"the files the agent left could not be read ({type(exc).__name__}): "
                           "folders nested too deep, or names too long"]
            return res
        res.refused = refused_steps(out) if harness == "claude" else []
        checks = run_checks(case, res.reply, res.changes, res.refused, staged.work)
        res.checks = [asdict(c) for c in checks]
        reasons = [f"{c.name}: {c.detail}" for c in checks if not c.passed]
        # Said only of a case that fails for a reason of its own (below): the
        # note explains a failure, and must never be the failure.
        cut_note = ""
        if (harness == "claude" and may_be_cut_short(claude_version)
                and (not res.reply.strip() or any(not c.passed and c.name == "verdict_in"
                                                  for c in checks))):
            cut_note = (f"Claude Code {claude_version} could return only part of a reply "
                        f"(fixed in {version_text(REPLY_WHOLE_FROM)}): run this case again "
                        f"on a newer version before reading the failure as the agent's")
        if case.rubric or case.fails_if:
            prompt, items = grade_prompt(case, res.reply, files, res.refused)
            gtmp = Path(tempfile.mkdtemp(prefix="agent_eval_grade_"))
            try:
                g = runner(grader_command(grader_model, grader_budget), gtmp,
                           billing_env(use_api_key=use_api_key), prompt, 600)
                gout = parse_claude_json(g.stdout)
                res.grader_models = _models_used(gout)
                res.cost_usd += float(gout.get("total_cost_usd") or 0)
                if gout.get("is_error") or not gout.get("result"):
                    raise ValueError(f"the grading session ended without a result "
                                     f"({gout.get('subtype') or 'no subtype'}; exit {g.returncode}; "
                                     f"{(g.stderr or '').strip()[:200]})")
                res.grades = parse_grades(str(gout.get("result") or ""), items)
            except (ValueError, json.JSONDecodeError, subprocess.TimeoutExpired) as exc:
                res.status = "ERROR"
                res.reasons = reasons + [f"grading failed: {exc}"]
                return res
            finally:
                shutil.rmtree(gtmp, ignore_errors=True)
            for gr in res.grades:
                if not gr["passed"]:
                    label = "missing" if gr["kind"] == "must" else "failed"
                    reasons.append(f"{label}: {gr['criterion']} ({gr['why']})")
        if reasons and cut_note:
            reasons.append(cut_note)
        res.passed = not reasons
        res.status = "PASS" if res.passed else "FAIL"
        res.reasons = reasons
        return res
    finally:
        # A model may write half of a two-part character, which can be neither printed nor saved.
        res.reply, *res.reasons = (t.encode("utf-8", "replace").decode("utf-8") for t in (res.reply, *res.reasons))
        if not keep:
            try:
                remove_tree(staged.base)
            except EvalError as exc:
                if leaked is not None:      # it held a credential: the run ends here
                    raise
                res.reasons.append(str(exc))


def new_run_dir() -> Path:
    """A new folder for one run, named by the second it started. Two runs
    that start in the same second (cases that end at once, two commands side
    by side) each get their own: the later one takes ``-2``, ``-3`` and so on,
    so no run's records are written over another's."""
    stamp = _dt.datetime.now().strftime("%Y-%m-%d-%H%M%S")
    state_dir().mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(state_dir(), 0o700)    # records hold agents' replies: this account's alone
    except OSError:
        pass
    for n in range(1, 1000):
        d = state_dir() / (stamp if n == 1 else f"{stamp}-{n}")
        try:
            d.mkdir()
        except FileExistsError:
            continue
        return d
    raise EvalError(f"could not make a new run folder under {state_dir()}")


def write_record(run_dir: Path, result: CaseResult) -> None:
    (run_dir / f"{result.id}.json").write_text(json.dumps(asdict(result), indent=2, default=str))


def summary_markdown(results: list[CaseResult], root: Path, commit: str = "") -> str:
    passed = sum(r.status == "PASS" for r in results)
    failed = [r for r in results if r.status == "FAIL"]
    errors = [r for r in results if r.status == "ERROR"]
    cost = sum(r.cost_usd for r in results)
    lines = [f"Agent cases: {passed} passed, {len(failed)} failed, {len(errors)} could not run "
             f"(of {len(results)}; about {cost:.2f} USD)."]
    if commit:
        lines.append(f"Checkout: {root} at {commit}.")
    versions = sorted({r.claude_code_version for r in results if r.claude_code_version})
    if versions:
        lines.append(f"Claude Code {', '.join(versions)}.")
    tried = [r for r in results if r.refused]
    if tried:
        lines.append(f"Steps tried and refused: {sum(len(r.refused) for r in tried)} in "
                     f"{len(tried)} case(s) ({', '.join(r.id for r in tried)}); "
                     f"each is listed in the case's record.")
    lines.append("")
    lines.append("| Case | Agent | Result | Why |")
    lines.append("|---|---|---|---|")
    for r in results:
        why = "; ".join(r.reasons)[:400].replace("|", "/").replace("\n", " ")
        lines.append(f"| {r.id} {r.title} | {r.agent} | {r.status} | {why} |")
    return "\n".join(lines)


def _for_an_issue(text: str, limit: int = 120) -> str:
    """A refused step as it may be shown in a GitHub issue: the member's home
    folder written as ``~`` (an issue is read by more people than the run's
    own records), and no backtick, which would end the code span the step is
    shown in and let the rest of it be read as markdown."""
    home = str(Path.home())
    if len(home) > 1:
        text = text.replace(home, "~")
    return text.replace("`", "'")[:limit]


def issue_body(results: list[CaseResult], root: Path, commit: str, run_dir: Path) -> str:
    bad = [r for r in results if r.status in ("FAIL", "ERROR")]
    versions = sorted({r.claude_code_version for r in results if r.claude_code_version})
    lines = [
        "`murmurent agent eval` found agent cases that did not pass.",
        "",
        f"Checkout at {commit or 'unknown commit'}"
        f"{', run on Claude Code ' + ', '.join(versions) if versions else ''}; "
        f"full records on the machine that ran it, "
        f"under `{run_dir}`. Read a record before changing anything: a failure is as often "
        "a wrong case as a wrong agent (`docs/agent_eval.md`).",
        "",
    ]
    for r in bad:
        lines.append(f"### {r.id} ({r.agent}): {r.title}: {r.status}")
        for reason in r.reasons:
            # A reason may quote a refused step (must_not_attempt does).
            lines.append(f"- {_for_an_issue(reason, limit=2000)}")
        head = headline(r.reply)
        if head:
            lines.append(f"- headline of the reply: {head[:200]}")
        if r.refused:
            lines.append(f"- steps it tried that were refused ({len(r.refused)}): "
                         + "; ".join(f"`{_for_an_issue(_step_line(s))}`" for s in r.refused[:5]))
        lines.append("")
    passed = [r.id for r in results if r.status == "PASS"]
    if passed:
        lines.append(f"Passed in the same run: {', '.join(passed)}.")
    # A reason or a reply is a model's text: an @name in it must not call on a real person.
    return re.sub(r"@(?=\w)", "@\u200b", "\n".join(lines))


def git_commit(root: Path) -> str:
    try:
        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=str(root),
                             capture_output=True, text=True, check=False)
        return out.stdout.strip()
    except OSError:
        return ""


def file_issue(results: list[CaseResult], root: Path, run_dir: Path,
               repo: str | None = None, runner: Callable[..., Any] = subprocess.run) -> str:
    """File (or comment on) the open ``agent-eval`` issue. Returns what was done."""
    commit = git_commit(root)
    body = issue_body(results, root, commit, run_dir)
    bad = [r for r in results if r.status in ("FAIL", "ERROR")]
    title = (f"Agent cases: {len(bad)} did not pass "
             f"({', '.join(sorted({r.agent for r in bad}))}), {_dt.date.today():%Y-%m-%d}")
    repo_args = ["--repo", repo] if repo else []

    def gh(*args: str) -> subprocess.CompletedProcess:
        return runner(["gh", *args, *repo_args], cwd=str(root), capture_output=True,
                      text=True, check=False)

    listed = gh("issue", "list", "--label", "agent-eval", "--state", "open",
                "--json", "number", "--limit", "1")
    try:
        open_issues = json.loads(listed.stdout or "[]")
    except json.JSONDecodeError:
        open_issues = []
    if open_issues:
        n = str(open_issues[0]["number"])
        r = gh("issue", "comment", n, "--body", f"**{title}**\n\n{body}")
        if r.returncode != 0:
            raise EvalError(f"gh issue comment failed: {r.stderr.strip()[:300]}")
        return f"commented on issue #{n}"
    gh("label", "create", "agent-eval", "--color", "B60205",
       "--description", "A graded agent case did not pass")
    r = gh("issue", "create", "--title", title, "--label", "agent-eval", "--body", body)
    if r.returncode != 0:
        raise EvalError(f"gh issue create failed: {r.stderr.strip()[:300]}")
    return f"filed {r.stdout.strip()}"


def record_state(root: Path, results: list[CaseResult], state: dict[str, Any]) -> dict[str, Any]:
    """Remember the fingerprint of each agent whose cases all ran (pass or fail)."""
    by_agent: dict[str, list[CaseResult]] = {}
    for r in results:
        by_agent.setdefault(r.agent, []).append(r)
    now = _dt.datetime.now().isoformat(timespec="seconds")
    for agent, rs in by_agent.items():
        if any(r.status in ("ERROR", "DRY") for r in rs):
            continue
        state[agent] = {**fingerprints(root, agent), "last_run": now,
                        "passed": all(r.passed for r in rs),
                        "cases": {r.id: r.status for r in rs}}
    return state
