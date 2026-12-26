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
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from . import local_model as _lm
from . import model_bridge as _mb
from . import route_policy as _rp
from . import sensitivity as _sens

DEFAULT_TIMEOUT = 1800            # a model on a laptop has taken 12 minutes
MAX_FILES = 50
MAX_BYTES = 2 * 1024 * 1024
MAX_OUTPUT = 50 * 1024 * 1024
#: Set for the program ``ask`` starts, so that it cannot ask again.
INSIDE = "MURMURENT_ASK"
RUNNABLE = ("opencode", "claude_code")


class AskError(Exception):
    """Why the question was not sent, or has no answer, in words for a person."""


# --- how sensitive the work is ----------------------------------------------


@dataclass
class Tier:
    tier: str = "standard"
    notes: list[str] = field(default_factory=list)


def _project_tier(name: str) -> str | None:
    """The recorded tier of a project, None when there is no record."""
    from . import cert_projects as _cp

    try:
        rec = _cp.get(name)
    except Exception as exc:  # noqa: BLE001 - not known to be safe
        raise AskError(f"the record of project {name} could not be read ({exc.__class__.__name__}), so its "
                       "sensitivity is unknown. Nothing was sent") from exc
    return None if rec is None else str(rec.sensitivity)


def _data_project(path: Path) -> str | None:
    """The project a file under the data root belongs to; None outside it."""
    from .lab_vm import data_root

    try:
        parts = path.relative_to(data_root().resolve()).parts
    except ValueError:
        return None
    return parts[1] if len(parts) > 2 else ""


def _declared(path: Path) -> str:
    """The sensitivity a note gives in its own first lines (an Oracle entry)."""
    from . import frontmatter as _fm

    if path.suffix.lower() != ".md":
        return ""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""
    try:
        return str((_fm.parse_text(text).meta or {}).get("sensitivity") or "")
    except Exception:  # noqa: BLE001 - first lines that do not parse
        return "unreadable" if re.search(r"^\s*sensitivity\s*:", text, re.MULTILINE) else ""


def work_tier(folder: Path, files: list[Path], project: str | None = None) -> Tier:
    """The most sensitive tier of everything involved: the folder the person
    is in, each file's own project, what a note says of itself, and the
    project named. Naming a project can raise the tier and never lower it.
    What cannot be read is refused, not taken as standard."""
    from . import cert_projects as _cp
    from ..hooks.phi_check import _is_protected_project
    from .project_unit import marker_sensitivity, most_sensitive
    from .repo import find_project_repo

    out, tiers, seen = Tier(), [], set()

    def add(value: Any, why: str) -> None:
        if not _sens.is_valid(value):
            raise AskError(f"{why} gives a sensitivity murmurent does not know. Nothing was sent")
        tiers.append(_sens.normalize(value))
        out.notes.append(f"{why}: {_sens.normalize(value)}")

    if project:
        value = _project_tier(project)
        if value is None:
            raise AskError(f"there is no record of a project called {project}. Nothing was sent")
        add(value, f"project {project}")
    for place in [folder, *(f.parent for f in files)]:
        repo = find_project_repo(place)
        if repo is None or repo.path in seen:
            continue
        seen.add(repo.path)
        name = _cp.project_name_for_cwd(place) or repo.name
        value, marked = _project_tier(name), marker_sensitivity(repo.path)
        if value is not None:
            add(value, f"project {name}")
        elif _is_protected_project(str(place)):     # also when the lab's records cannot be reached
            add("protected", f"project {name} (no record could be read)")
        if marked:
            add(marked, f"{name}'s .murmurent.yaml")
    for f in files:
        owner = _data_project(f)
        if owner is not None:
            value = _project_tier(owner) if owner else None
            if value is None:
                raise AskError(f"{f} is in the data folders and belongs to no project murmurent has a record of, so "
                               "its sensitivity is unknown. Nothing was sent")
            add(value, f"project {owner}")
        if said := _declared(f):
            add(said, f.name)
    out.tier = most_sensitive(tiers) if tiers else "standard"
    if not tiers:
        out.notes.append("no project here; treated as standard")
    return out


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
    #: A model on this computer that has to be started first.
    local: _lm.LocalModel | None = None


def target_for(route: _rp.Route) -> Target:
    """Look, and start nothing. The model must be found at the place the
    route names: a server elsewhere that offers the same name is not it."""
    if route.harness not in RUNNABLE:
        return Target(problem=f"murmurent ask cannot start {route.harness} yet")
    program = shutil.which("claude" if route.harness == "claude_code" else "opencode")
    if program is None:
        return Target(problem=f"the program for {route.harness} is not installed on this computer")
    if route.harness == "claude_code":
        return Target(program=program, where=route.place)
    from .harness_opencode import PROVIDER, OpenCodeProfile

    ready = OpenCodeProfile().installed(Path.home())
    if not ready.yes:
        return Target(problem=f"murmurent is not set up in OpenCode here: {ready.detail}")
    t = Target(program=program)
    if route.place == "this_computer":
        local = _lm.load()
        if local is not None and local.alias == route.model:
            return Target(program=program, provider=_lm.PROVIDER, base_url=local.url, context=local.context,
                          where="this computer", local=local)
        url = _mb.machine_model().get("url", "")
        from urllib.parse import urlsplit

        if not url or (urlsplit(url).hostname or "") not in ("127.0.0.1", "localhost", "::1"):
            t.problem = f"{route.model} is not set up on this computer; run: murmurent local-model setup"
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
        served = _mb.all_models(connector)
        t.where = next((str(m.get("socket") or connector.socket) for m in served if m["id"] == route.model), "")
    found = next((m for m in served if m["id"] == route.model), None)
    if found is None:
        t.problem = (f"{route.model} is not being served now"
                     + (f" (the server has {', '.join(m['id'] for m in served)})" if served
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


def plain(text: str) -> str:
    """Another model's text with nothing in it that could steer a terminal."""
    return "".join(c for c in text if c in "\n\t" or (c.isprintable() and c not in "\u2028\u2029"))


def summary(answer: str, limit: int = 600) -> str:
    """The start of an answer: its headline, and the rest as far as it fits."""
    text = answer.strip()
    return text if len(text) <= limit else text[:limit].rsplit(None, 1)[0] + " ..."


def _checked_files(names: list[str], folder: Path) -> list[Path]:
    files: list[Path] = []
    total = 0
    for n in names:
        p = Path(n).expanduser()
        p = (p if p.is_absolute() else folder / p).resolve()
        if not p.is_file():
            raise AskError(f"{n} is not a file. Name each file to send; a whole folder is not taken")
        if p in files:
            continue
        files.append(p)
        total += p.stat().st_size
    if len(files) > MAX_FILES or total > MAX_BYTES:
        raise AskError(f"that is {len(files)} files and {total / 1e6:.1f} MB; the most that can go with a question is "
                       f"{MAX_FILES} files and {MAX_BYTES / 1e6:.1f} MB")
    return files


def _refuse_secrets(question: str, files: list[Path]) -> None:
    from .secret_scan import scan_text

    hits = scan_text(question, "the question")
    for f in files:
        hits += scan_text(f.read_text(encoding="utf-8", errors="replace"), f.name)
    if hits:
        where = ", ".join(dict.fromkeys(f"{h.path} line {h.line}" for h in hits))
        raise AskError(f"this looks like it holds a password or key ({where}). Take it out and ask again. "
                       "Nothing was sent")


def _environment(route: _rp.Route, target: Target, model_key: str) -> dict[str, str]:
    from .agent_eval import CALLER_SESSION_ENV

    env = {k: v for k, v in os.environ.items() if k not in CALLER_SESSION_ENV}
    env[INSIDE] = "1"
    if route.harness == "opencode":
        env = {k: v for k, v in env.items() if not k.startswith("OPENCODE_")}
        env["OPENCODE_CONFIG_PROJECT_DISABLE"] = "1"
        env["OPENCODE_CONFIG_CONTENT"] = _lm.opencode_settings(
            target.provider, base_url=target.base_url, key=model_key, model=route.model, context=target.context,
            where=target.where, read_only=True)
    return env


def _command(route: _rp.Route, target: Target) -> list[str]:
    """The program and its options. The question goes in by standard input:
    on a shared computer other people can read a command line."""
    if route.harness == "claude_code":
        cmd = [target.program, "-p", "--model", route.model, "--output-format", "json", "--tools", "Read,Grep,Glob",
               "--strict-mcp-config", "--permission-mode", "default"]
        return cmd + (["--agent", route.agent] if route.agent else [])
    cmd = [target.program, "run", "--standalone", "--archived", "--format", "json", "--model",
           f"{target.provider}/{route.model}"]
    return cmd + (["--agent", route.agent] if route.agent else [])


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
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(proc.pid, signal.SIGTERM if proc.poll() is None else signal.SIGKILL)
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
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


def ask(kind: str, question: str, *, files: list[str] | None = None, project: str | None = None,
        folder: Path | None = None, timeout: float = DEFAULT_TIMEOUT, policy: _rp.RoutePolicy | None = None,
        say: Any = lambda _text: None) -> Result:
    """Send ``question`` by the route ``kind`` and return the saved answer.
    Raises :class:`AskError` with the reason when it is not sent or fails."""
    from .agent_eval import parse_claude_json, parse_opencode_json

    if os.environ.get(INSIDE):
        raise AskError("a model that was itself asked by murmurent cannot ask another one")
    if not question.strip():
        raise AskError("there is no question")
    folder = (folder or Path.cwd()).resolve()
    policy = policy or _rp.load_routes()
    route = policy.routes.get(kind)
    if route is None:
        raise AskError(f"the lab has no route called {kind!r} (it has: {', '.join(policy.kinds()) or 'none'})")
    named = _checked_files(files or [], folder)
    work = work_tier(folder, named, project)
    if not route.allows(work.tier):
        others = [r.kind for r in policy.routes.values() if r.allows(work.tier)]
        raise AskError(f"not sent. {kind} goes to {route.model} at {route.place}, which the lab allows for "
                       f"{' and '.join(route.data)} work, and this is {work.tier} ({'; '.join(work.notes)}). "
                       + (f"Routes that take {work.tier} work: {', '.join(others)}" if others
                          else f"The lab has no route that takes {work.tier} work"))
    _refuse_secrets(question, named)
    target = target_for(route)
    if target.problem:
        raise AskError(f"not sent. {target.problem}")

    now = datetime.now()
    saved = _new_folder(kind, now)
    (saved / "question.md").write_text(question, encoding="utf-8")
    record: dict[str, Any] = {
        "asked": now.isoformat(timespec="seconds"), "route": route.to_dict(), "ran_at": target.where,
        "sensitivity": work.tier, "sensitivity_from": work.notes, "from_folder": str(folder),
        "files": [str(f) for f in named], "status": "failed"}
    began = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="murmurent_ask_") as tmp:
        desk = Path(tmp).resolve()
        try:
            sent = question
            if named:
                (desk / "files").mkdir()
                labels = []
                for i, f in enumerate(named, 1):
                    label = f"files/{i:02d}_{f.name}"
                    (desk / label).write_bytes(f.read_bytes())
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
                say(f"Asking {route.model} at {target.where}. This can take several minutes.")
                code, out, err = _run(_command(route, target), desk, _environment(route, target, key), sent, timeout)
            reply = (parse_claude_json if route.harness == "claude_code" else parse_opencode_json)(out)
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
