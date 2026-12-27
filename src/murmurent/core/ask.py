"""
Purpose: ``murmurent ask``: put one question to another model, by a route the
         lab declared, and keep the answer in a file. A person names the
         route; murmurent checks that the work may go there, starts the other
         program without a window, waits, and saves what it said.
Author:  Mike Hallett (with Claude Code)
Date:    2026-12-26
Input:   ``policy/models.yaml`` (:mod:`murmurent.core.route_policy`), the
         project's record and marker, the question, the files named with it.
Output:  A folder ``~/.murmurent/asks/<when>_<route>/`` with ``question.md``,
         ``answer.md`` and ``record.json``; one line in ``asks/log.tsv``.

What is sent is the question and copies of the files named with it. The other
program starts in a folder that holds those copies and nothing else, may read
there, and may not write, run a command, or open a web page.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from . import local_model as _lm
from . import model_bridge as _mb
from . import route_policy as _rp
from . import sensitivity as _sens
from .local_model import plain
from .work_tier import Tier, TierUnknown, as_text, work_tier

DEFAULT_TIMEOUT = 1800            # a model on a laptop has taken 12 minutes
NO_CARD_TIMEOUT = 7200            # on a PC's processor, over an hour
LONGEST = 5 * 3600                # past the longest --timeout
MAX_FILES = 50
MAX_BYTES = 2 * 1024 * 1024
MAX_OUTPUT = 50 * 1024 * 1024
#: Set for the program ``ask`` starts, so that it cannot ask again.
INSIDE = "MURMURENT_ASK"
RUNNABLE = ("opencode", "claude_code")
NO_PROTECTED = "murmurent ask does not take protected work"


class AskError(Exception):
    """Why the question was not sent, or has no answer, in words for a person."""


# --- where a route goes on this computer ------------------------------------


@dataclass
class Target:
    """How to reach a route's model from here, or why it cannot be reached."""

    problem: str = ""
    program: str = ""
    provider: str = ""
    base_url: str = ""
    key: str = ""
    context: int = 0
    #: Where the model really runs, as found; kept in the record.
    where: str = ""
    #: The connector's settings file, for a lab server's model.
    bridge: str = ""
    #: A model on this computer that has to be started first.
    local: _lm.LocalModel | None = None


def target_for(route: _rp.Route) -> Target:
    """Look, and start nothing. The model must be found at the place the
    route names: a server elsewhere that offers the same name is not it."""
    if route.harness not in RUNNABLE:
        return Target(problem=f"murmurent ask cannot start {route.harness} yet")
    program = shutil.which("claude") if route.harness == "claude_code" else _lm.find_opencode()
    if program is None:
        return Target(problem=f"the program for {route.harness} is not installed on this computer")
    if route.harness == "claude_code":
        return Target(program=program, where=route.place)
    from .harness_opencode import PROVIDER

    t = Target(program=program)
    if route.place == "this_computer":
        local = _lm.load()
        if local is not None and local.alias == route.model:
            return Target(program=program, provider=_lm.PROVIDER, base_url=local.url, context=local.context,
                          where="this computer", local=local)
        url = _mb.machine_model().get("url", "")
        from urllib.parse import urlsplit

        try:
            at, port = urlsplit(url).hostname or "", urlsplit(url).port or 80
        except ValueError:
            at, port = "", 0
        if at not in ("127.0.0.1", "localhost"):
            t.problem = f"{route.model} is not set up on this computer; run: murmurent local-model setup"
            return t
        if not _lm.is_mine(port):
            t.problem = (f"no program of this account serves a model on port {port}" if not _mb.port_open(port)
                         else f"a program of another account is using port {port}, so it is not asked")
            return t
        base = url.rstrip("/")
        t.provider, t.key, t.where = _lm.PROVIDER, "local", "this computer"
        t.base_url = base if base.endswith("/v1") else base + "/v1"
        try:
            served = _mb.served_models(url=url, timeout=5.0)
        except _mb.BridgeError as exc:
            t.problem = str(exc)
            return t
    else:
        connector = _mb.load()
        if connector is None:
            t.problem = ("no lab model server is set up on this computer; run: murmurent install --harness "
                         "opencode --model-socket <the socket's path>")
            return t
        t.provider, t.base_url, t.key = PROVIDER, connector.base_url, connector.token
        t.bridge = str(_mb.settings_path())
        served = _mb.all_models(connector)
        t.where = next((str(m.get("socket") or connector.socket) for m in served if m["id"] == route.model), "")
    found = next((m for m in served if m["id"] == route.model), None)
    if found is None:
        t.problem = (f"{route.model} is not being served now"
                     + (f" (the server has {plain(', '.join(m['id'] for m in served))})" if served
                        else " (the server does not answer)"))
        return t
    t.context = int(found.get("context") or 0)
    return t


@dataclass
class RouteState:
    route: _rp.Route
    usable: bool
    reason: str


def route_states(tier: str, policy: _rp.RoutePolicy | None = None) -> list[RouteState]:
    """Every route the lab declared, whether it can be used for work of this
    tier from this computer now, and the reason."""
    policy = policy or _rp.load_routes()
    out = []
    for r in policy.routes.values():
        if _sens.is_protected(tier):
            out.append(RouteState(r, False, NO_PROTECTED))
            continue
        if not r.allows(tier):
            out.append(RouteState(r, False, f"the lab allows it for {' and '.join(r.data)} work, and this is {tier}"))
            continue
        t = target_for(r)
        ready = ("ready; the sign-in is not checked" if r.harness == "claude_code" else
                 "ready; the model is started for the question" if t.local else "ready; the model is answering")
        out.append(RouteState(r, not t.problem, t.problem or ready))
    return out


# --- asking -----------------------------------------------------------------


@dataclass
class Result:
    folder: Path
    answer: str
    route: _rp.Route
    seconds: float
    tier: str
    where: str
    cost_usd: float | None = None

    @property
    def answer_file(self) -> Path:
        return self.folder / "answer.md"


def quiet(say: Any) -> Any:
    """``say`` for progress only: a window that is gone is no reason to fail."""
    def tell(text: str) -> None:
        with contextlib.suppress(OSError, ValueError):
            say(text)
    return tell


def summary(answer: str, limit: int = 600) -> str:
    """The start of an answer: its headline, and the rest as far as it fits."""
    text = answer.strip()
    return text if len(text) <= limit else text[:limit].rsplit(None, 1)[0] + " ..."


def _read_files(names: list[str], folder: Path) -> list[tuple[Path, bytes]]:
    """Each named file, read once: what is checked is what is sent. A file or
    folder swapped for another while it was being read is refused."""
    out: list[tuple[Path, bytes]] = []
    total = 0
    for n in names:
        p = Path(n).expanduser()
        p = (p if p.is_absolute() else folder / p).resolve()
        if any(p == q for q, _ in out):
            continue
        try:
            fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except OSError as exc:
            raise AskError(f"{n} could not be read ({exc.strerror})") from exc
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            os.close(fd)
            raise AskError(f"{n} is not a file. Name each file to send; a whole folder is not taken")
        with os.fdopen(fd, "rb") as fh:
            raw = fh.read(MAX_BYTES + 1)
        try:
            now = os.lstat(p)
        except OSError:
            now = None
        if now is None or (now.st_dev, now.st_ino) != (st.st_dev, st.st_ino) or p.resolve() != p:
            raise AskError(f"{n} was changed while it was being read. Nothing was sent")
        out.append((p, raw))
        total += len(raw)
        if len(out) > MAX_FILES or total > MAX_BYTES:
            raise AskError(f"that is more than can go with a question: {MAX_FILES} files and "
                           f"{MAX_BYTES / 1024 / 1024:.0f} MB in all")
    return out


def _short(name: str, most: int = 200) -> str:
    """A file name that still fits when a number is put before it."""
    if len(os.fsencode(name)) <= most:
        return name
    stem, dot, ending = name.rpartition(".")
    ending = dot + ending if stem and len(ending) < 20 else ""
    keep = os.fsencode(stem if ending else name)[: most - len(os.fsencode(ending))]
    return keep.decode("utf-8", errors="ignore") + ending


def _refuse_secrets(question: str, files: list[tuple[Path, bytes]]) -> None:
    from .secret_scan import scan_text

    hits = scan_text(question, "the question")
    for f, raw in files:
        hits += scan_text(as_text(raw), f.name)
    if hits:
        where = ", ".join(dict.fromkeys(f"{h.path} line {h.line}" for h in hits))
        raise AskError(f"this looks like it holds a password or key ({where}). Take it out and ask again. "
                       "Nothing was sent")


#: What any program needs of this session's settings, and what Claude Code
#: needs besides to sign in as this member. Nothing else is passed on: not
#: the keys of other services, nor a setting that points Claude Code at
#: another server than the one the route names.
_PASSED = re.compile(r"PATH|HOME|USER|LOGNAME|SHELL|TMPDIR|LANG|LC_\w+|TZ|TERM|MURMURENT_\w+")
_PASSED_CLAUDE = re.compile(r"CLAUDE_CONFIG_DIR|CLAUDE_CODE_OAUTH_TOKEN|ANTHROPIC_API_KEY|NODE_EXTRA_CA_CERTS|"
                            r"SSL_CERT_\w+|(?:https?|no)_proxy", re.IGNORECASE)


def _environment(route: _rp.Route, target: Target, model_key: str, private: Path) -> dict[str, str]:
    """The other program's settings, with a private folder in place of the
    member's own OpenCode settings and records."""
    claude = route.harness == "claude_code"
    env = {k: v for k, v in os.environ.items()
           if (_PASSED.fullmatch(k) and not re.search("TOKEN|SECRET|KEY|PASS", k))
           or (claude and _PASSED_CLAUDE.fullmatch(k))}
    env[INSIDE] = "1"
    if claude:
        return env
    settings = _lm.opencode_settings(target.provider, base_url=target.base_url, key=model_key, model=route.model,
                                     context=target.context, where=target.where, read_only=True)
    env.update(_lm.private_opencode(private, settings, bridge=target.bridge, tools=False))
    for var, sub in (("XDG_DATA_HOME", "data"), ("XDG_STATE_HOME", "state"), ("XDG_CACHE_HOME", "cache")):
        (private / sub).mkdir()
        env[var] = str(private / sub)
    env["OPENCODE_DISABLE_CLAUDE_CODE"] = "1"
    env["GIT_CEILING_DIRECTORIES"] = str(private.parent)
    return env


def _agent_for_claude(name: str) -> str:
    """The agent's file from the commons, as Claude Code takes it on its
    command line: in restricted mode it reads none of the member's."""
    from . import frontmatter as _fm
    from .commons import commons_root

    path = commons_root() / "agents" / f"{name}.md"
    if not re.fullmatch(r"[A-Za-z0-9_-]+", name) or not path.is_file():
        raise AskError(f"the route names an agent murmurent does not have: {name}")
    doc = _fm.parse_text(path.read_text(encoding="utf-8"))
    return json.dumps({name: {"description": str(doc.meta.get("description") or name), "prompt": doc.body}})


def _command(route: _rp.Route, target: Target, private: Path) -> list[str]:
    """The program and its options. The question goes in by standard input:
    on a shared computer other people can read a command line."""
    if route.harness == "claude_code":
        cmd = [target.program, "-p", "--restricted", "--strict-mcp-config", "--tools", "Read,Grep,Glob",
               "--model", route.model, "--output-format", "json"]
        if route.agent:
            agents = private / "agents.json"
            agents.write_text(_agent_for_claude(route.agent), encoding="utf-8")
            cmd += ["--agents", str(agents), "--agent", route.agent]
        return cmd
    cmd = [target.program, "run", "--standalone", "--archived", "--format", "json", "--model",
           f"{target.provider}/{route.model}"]
    return cmd + (["--agent", route.agent] if route.agent else [])


def _make_desk(desk: Path) -> None:
    """The folder the other program works in, as a repository of its own.
    OpenCode lets a session read the whole repository it is in, and a person
    may keep their home folder in one; the nearest one ends the search."""
    git = desk / ".git"
    for sub in ("objects", "refs"):
        (git / sub).mkdir(parents=True)
    (git / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    (git / "config").write_text("[core]\n\trepositoryformatversion = 0\n\tbare = false\n", encoding="utf-8")


def _clear_left_over() -> None:
    """Working folders a question left when its program was killed outright.
    They hold copies of files and a pass, and no question lasts this long."""
    for d in _asks_folder().glob("*/.working_*"):
        with contextlib.suppress(OSError):
            if time.time() - d.lstat().st_mtime > LONGEST and not d.is_symlink():
                shutil.rmtree(d)


def _run(cmd: list[str], cwd: Path, env: dict[str, str], question: str, timeout: float) -> tuple[int, str, str]:
    """Run the program to its end, or stop it and everything it started."""
    with tempfile.TemporaryFile() as given, tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        given.write(question.encode("utf-8", errors="replace"))
        given.seek(0)
        proc = subprocess.Popen(cmd, cwd=str(cwd), env=env, stdin=given, stdout=out, stderr=err,
                                start_new_session=True)
        end, why = time.monotonic() + timeout, ""
        try:
            while proc.poll() is None:
                if time.monotonic() > end:
                    why = f"no answer within {timeout / 60:.0f} minutes, so it was stopped"
                    break
                if os.fstat(out.fileno()).st_size > MAX_OUTPUT:
                    why = "it wrote far more than an answer, so it was stopped"
                    break
                time.sleep(0.2)
        finally:
            if proc.poll() is None:
                with contextlib.suppress(ProcessLookupError, PermissionError):
                    os.killpg(proc.pid, signal.SIGTERM)
                with contextlib.suppress(subprocess.TimeoutExpired):
                    proc.wait(10)
            # Then whatever is left of what it started, the deaf included.
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
        if why:
            raise AskError(why)
        out.seek(0)
        err.seek(0)
        return (proc.returncode, out.read(MAX_OUTPUT).decode("utf-8", errors="replace"),
                err.read(100_000).decode("utf-8", errors="replace"))


def _asks_folder() -> Path:
    d = Path.home() / ".murmurent" / "asks"
    d.mkdir(parents=True, exist_ok=True)
    d.chmod(0o700)
    return d


def _new_folder(kind: str, now: datetime) -> Path:
    name = f"{now:%Y-%m-%d_%H%M%S}_{re.sub(r'[^A-Za-z0-9_-]+', '_', kind)[:60]}"
    for n in range(1, 100):
        d = _asks_folder() / (name if n == 1 else f"{name}_{n}")
        with contextlib.suppress(FileExistsError):
            d.mkdir(mode=0o700)
            return d
    raise AskError(f"could not make a folder for the answer in {_asks_folder()}")


def on_processor(target: Target) -> bool:
    """Whether the model runs on this PC without a graphics card."""
    from .model_install import why_no_card

    return target.local is not None and sys.platform != "darwin" and bool(why_no_card())


def ask(kind: str, question: str, *, files: list[str] | None = None, project: str | None = None,
        folder: Path | None = None, timeout: float | None = None, policy: _rp.RoutePolicy | None = None,
        say: Any = lambda _text: None) -> Result:
    """Send ``question`` by the route ``kind`` and return the saved answer.
    With no ``timeout`` it waits 30 minutes, or two hours for a model that
    runs on this PC without a graphics card.
    Raises :class:`AskError` with the reason when it is not sent or fails."""
    from .agent_eval import parse_claude_json, parse_opencode_json

    say = quiet(say)
    if os.environ.get(INSIDE):
        raise AskError("a model that was itself asked by murmurent cannot ask another one")
    if not question.strip():
        raise AskError("there is no question")
    if any(0xD800 <= ord(c) <= 0xDFFF for c in question):
        raise AskError("the question holds bytes that are not text (UTF-8). Save it as UTF-8 and ask again")
    folder = (folder or Path.cwd()).resolve()
    policy = policy or _rp.load_routes()
    route = policy.routes.get(kind)
    if route is None:
        raise AskError(f"the lab has no route called {kind!r} (it has: {', '.join(policy.kinds()) or 'none'})")
    named = _read_files(files or [], folder)
    try:
        work: Tier = work_tier(folder, named, project)
    except TierUnknown as exc:
        raise AskError(f"not sent. {exc}") from exc
    if _sens.is_protected(work.tier):
        raise AskError(f"not sent. {NO_PROTECTED} ({'; '.join(work.notes)})")
    if not route.allows(work.tier):
        others = [r.kind for r in policy.routes.values() if r.allows(work.tier) and r.harness in RUNNABLE]
        raise AskError(f"not sent. {kind} goes to {route.model} at {route.place}, which the lab allows for "
                       f"{' and '.join(route.data)} work, and this is {work.tier} ({'; '.join(work.notes)}). "
                       + (f"Routes that take {work.tier} work: {', '.join(others)}" if others
                          else f"The lab has no route that takes {work.tier} work"))
    _refuse_secrets(question, named)
    target = target_for(route)
    if target.problem:
        raise AskError(f"not sent. {target.problem}")

    slow = on_processor(target)
    timeout = timeout or (NO_CARD_TIMEOUT if slow else DEFAULT_TIMEOUT)

    _clear_left_over()
    now = datetime.now()
    saved = _new_folder(kind, now)
    (saved / "question.md").write_text(question, encoding="utf-8")
    record: dict[str, Any] = {
        "asked": now.isoformat(timespec="seconds"), "route": route.to_dict(), "ran_at": target.where,
        "sensitivity": work.tier, "sensitivity_from": work.notes, "from_folder": str(folder),
        "files": [str(f) for f, _ in named], "status": "failed"}
    began = time.monotonic()
    # Beside the answer, not in /tmp: Claude Code reads instructions from every
    # folder above the one it runs in, and anyone can write one in /tmp.
    with _lm.stopping_cleanly(ctrl_c=True), tempfile.TemporaryDirectory(prefix=".working_", dir=saved) as tmp:
        desk, private = Path(tmp).resolve() / "desk", Path(tmp).resolve() / "private"
        _make_desk(desk)
        private.mkdir(mode=0o700)
        try:
            sent = question
            if named:
                (desk / "files").mkdir()
                labels = []
                for i, (f, raw) in enumerate(named, 1):
                    label = f"files/{i:02d}_{_short(f.name)}"
                    (desk / label).write_bytes(raw)
                    labels.append(label)
                sent += "\n\nThe files for this question are in the current folder:\n" + "\n".join(
                    f"- {x}" for x in labels)
            sent += ("\n\nYou can read those files and nothing else: you cannot write, run a command or open a web "
                     "page here. Give the whole answer in your reply.")
            use = (_lm.in_use(target.local, say=say) if target.local
                   else contextlib.nullcontext(target.key))
            with use as key:
                if route.place == "lab_server" and route.harness == "opencode":
                    _mb.ensure()
                say(f"Asking {route.model} at {target.where}. This can take "
                    + ("more than an hour, because there is no graphics card it can use." if slow else "several minutes."))
                code, out, err = _run(_command(route, target, private), desk,
                                      _environment(route, target, key, private), sent, timeout)
            try:
                reply = (parse_claude_json if route.harness == "claude_code" else parse_opencode_json)(out)
            except (RecursionError, AttributeError, TypeError, ValueError, KeyError) as exc:
                raise AskError(f"what {route.model} sent back could not be read") from exc
            answer = plain(str(reply.get("result") or "")).strip()
            if reply.get("is_error") or code != 0 or not answer:
                why = plain(str(reply.get("subtype") or err.strip()[-300:] or "it gave no answer"))
                raise AskError(f"{route.model} did not answer: {why}")
        except (AskError, _lm.LocalModelError, _mb.BridgeError, OSError) as exc:
            record["error"] = str(exc)
            _finish(saved, record, began)
            raise AskError(f"{exc}\nThe question is kept in {saved}") from exc
        except BaseException:
            record["error"] = "stopped"
            _finish(saved, record, began)
            raise
    cost = reply.get("total_cost_usd") if route.harness == "claude_code" else None
    record.update(status="answered", cost_usd=cost)
    (saved / "answer.md").write_text(
        f"<!-- {route.model} at {target.where}, {now:%Y-%m-%d %H:%M}, asked with murmurent ask. "
        f"Another model's answer: check it before you rely on it. -->\n\n{answer}\n", encoding="utf-8")
    seconds = _finish(saved, record, began)
    return Result(saved, answer, route, seconds, work.tier, target.where, cost)


def _finish(saved: Path, record: dict[str, Any], began: float) -> float:
    seconds = round(time.monotonic() - began, 1)
    record["seconds"] = seconds
    (saved / "record.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    r = record["route"]
    line = "\t".join(re.sub(r"\s+", " ", str(x)) for x in (
        record["asked"], r["kind"], r["harness"], r["model"], record["ran_at"], record["sensitivity"],
        record["status"], seconds, saved.name))
    with open(saved.parent / "log.tsv", "a", encoding="utf-8") as fh:
        fh.write(line + "\n")
    return seconds
