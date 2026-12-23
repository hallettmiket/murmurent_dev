"""
Purpose: The OpenCode profile: murmurent's agents, rules and data guards in
         OpenCode (https://opencode.ai), the open-source harness that runs a
         model served on our own machines. Written to OpenCode's own folders
         and overwritten on every install.
Author:  Mike Hallett (with Claude Code)
Date:    2026-12-16
Input:   The commons (``rules/``, ``agents/``, ``output_styles/``).
Output:  Files under ``~/.config/opencode/``; an :class:`InstallReport`.

Every name below was read from OpenCode 2.5.1's own documents (the plugin
guide, ``permissions``, ``instructions``, ``agents`` and ``skills`` pages) and
from what OpenCode actually sent a logging plugin on 2026-12-16:

* a plugin is ``export default {id, setup(ctx)}`` in
  ``~/.config/opencode/plugins/<name>/index.js``, loaded with no package;
* ``ctx.tool.hook("execute.before")`` fires before every tool call with
  ``{tool, id, input}``: the full shell line, or the file path;
* ``ctx.permission.hook("evaluate")`` fires for every call that is not already
  refused by a rule, with ``{action, resources, metadata, source.id}``;
  setting ``effect = "deny"`` refuses the call. The write tool arrives as
  action ``edit``; ``metadata.files[].status`` says ``added``, ``modified``
  or ``deleted``. Shell ``resources`` are the line split at ``&&``, so the
  full line is taken from ``execute.before`` by the shared call id;
* paths are relative to the session's folder.

The guard is the same Python murmurent runs for Claude Code
(``murmurent.hooks.adapter``), so one set of rules serves both. The plugin
refuses a write or a shell call when that Python cannot answer: a broken
guard stops work near the data rather than letting it through.
"""

from __future__ import annotations

import json
import os
import posixpath
import re
import shutil
import sys
from pathlib import Path
from typing import Any

import yaml

from . import frontmatter as _fm
from .harness_policy import Harness, InstallPaths, InstallReport, Installed, Profile, ToolEvent

CONFIG_DIR = ".config/opencode"           # global config (docs: config)
AGENTS_FILE = "AGENTS.md"                 # global rules file (docs: instructions)
AGENTS_DIR = "agents"                     # ~/.config/opencode/agents/<name>.md (docs: agents)
PLUGIN_DIR = "plugins/murmurent-governance"
CONFIG_FILE = "opencode.json"             # {"mcp": {"servers": {name: {type, command, environment}}}}
BINARY = "opencode"
MARKER = "<!-- written by murmurent install --harness opencode; rewritten on every install -->"
#: The agent fields OpenCode reads (docs: agents); the rest are murmurent's own.
AGENT_KEYS: tuple[str, ...] = ("description", "model")

#: OpenCode's permission actions and murmurent's kind for each. An action not
#: listed whose resources look like paths is governed as a write (the safe
#: direction); one that names nothing is "other".
KINDS: dict[str, str] = {"shell": "shell", "bash": "shell", "edit": "edit", "write": "write",
                         "patch": "edit", "read": "read", "glob": "read", "grep": "read", "list": "read"}
#: ``metadata.files[].status`` and the kind it means.
STATUS_KIND: dict[str, str] = {"added": "write", "modified": "edit", "deleted": "delete"}


#: Words of a ``find`` that are syntax, not files: a ``(`` or ``!`` among its
#: tests. The ``;`` or ``+`` that ends an ``-exec`` is recognised where it stands.
_FIND_TESTS = frozenset({"!", "(", ")"})
#: A redirect as the shared reading hands it over, a word of its own (``>``,
#: ``>>``, ``>&``, ``&>``, ``<``).
_REDIRECT = re.compile(r"[<>&|]*[<>][<>&|]*")
#: A number, with or without a unit: a count, a mode, a size, a time, or the
#: number of a stream beside a redirect (``5``, ``600``, ``0.5``, ``30s``,
#: ``10M``). Never taken for a file. A name that only starts with a digit
#: (``3_qc``, ``2024_data.csv``) is a file like any other.
_AMOUNT = re.compile(r"\d+(\.\d+)?[A-Za-z%]{0,2}")


#: Commands in a pipe that hand on the lines they are given, unchanged.
_PASS_ON = frozenset({"sort", "uniq", "head", "tail", "tac", "shuf"})


def _names_in_full(stages: list[list[str]]) -> bool:
    """Do the commands feeding a pipe hand over only paths written in full?
    Yes when the first prints its own arguments (``echo``, ``printf``) or
    what lies under them (``find``), every one of those is written in full,
    and the commands after it only pass lines on. Anything else (``ls``,
    ``cat``, a group in brackets) may hand over bare names."""
    from ..hooks import _shell

    if not stages:
        return False
    first, *rest = stages
    name = os.path.basename(first[0])
    if name == "find":
        folders = (_shell.find_folders(first) or (0, []))[1]
        full = (bool(folders) and all(folder.startswith("/") for folder in folders)
                and not any(w in _shell.FIND_EXEC or w.startswith(("-printf", "-fprint")) for w in first))
    else:
        plain = [w for w in first[1:] if not w.startswith("-")]
        full = (name in ("echo", "printf") and bool(plain)
                and all(w.startswith("/") and not any(ch.isspace() for ch in w) for w in plain))
    for stage in rest:
        words = [w for w in stage[1:] if not w.startswith("-") and not w.lstrip("+").isdigit()]
        full = full and os.path.basename(stage[0]) in _PASS_ON and not words
    return full


def _resolve(path: str, cwd: str) -> str:
    """An absolute, normalised path, so a relative path or ``..`` cannot slip
    past a guard that compares against the data root."""
    if not path:
        return ""
    if path.startswith("~"):
        path = os.path.expanduser(path)
    if not os.path.isabs(path) and cwd:
        path = os.path.join(cwd, path)
    return posixpath.normpath(path)


def absolute_command(line: str, cwd: str) -> str:
    """The shell line with every relative word made absolute against the
    folder it runs in, following ``cd``, so that ``rm out.csv`` run inside a
    governed folder is judged as the full path it touches. Used only for
    judging; the command itself runs unchanged.

    The shape of the line is kept: a pipe stays a pipe and a bracket a
    bracket, so the guards still see which command feeds which
    (``find . -name '*.tmp' | xargs rm``); every other separator is written
    ``;``. A word that is syntax and no file is kept as it is: the ``;`` that
    ends a ``find -exec``, the ``{}`` that stands for a path.

    Two things the folder decides are written in, because nothing in the
    line names them. A ``find`` with no folder searches the folder it runs
    in, so that folder is added. And a name that reaches ``xargs`` or
    ``parallel``, from a pipe or from a file of names, may be a bare one
    (``ls | xargs rm``), which the command then looks for in the folder it
    runs in; so ``echo <that folder> |`` is put in front of such a command,
    unless a pipe feeds it directly and hands over only paths written in
    full (see :func:`_names_in_full`).

    When part of the line cannot be read
    (a quote that never closes), the part that can is rewritten and the line
    as typed follows it, for the guards to judge on its text."""
    import shlex

    from ..hooks import _shell

    tokens, complete = _shell.words(line)
    # The line as operators (text) and simple commands (lists of words).
    shape: list[str | list[str]] = []
    for is_operator, text in tokens:
        if not is_operator:
            if shape and isinstance(shape[-1], list):
                shape[-1].append(text)
            else:
                shape.append([text])
        elif text in ("|", "|&", "(", ")"):
            shape.append(text)
        elif shape and shape[-1] not in (";", "|", "|&", "("):
            shape.append(";")       # one is enough, and none after a pipe: the line goes on
    while shape and shape[-1] == ";":
        shape.pop()
    cur = cwd
    out: list[str] = []
    stages: list[list[str]] = []    # the commands of the pipe being read, as rewritten
    for seg in shape:
        if isinstance(seg, str):
            out.append(seg)
            if seg not in ("|", "|&"):
                stages = [[seg]] if seg == ")" else []      # a group feeds a pipe like a command
            continue
        if seg[0] == "cd":
            target = seg[1] if len(seg) > 1 else os.path.expanduser("~")
            cur = _resolve(target, cur)
            out.append(shlex.join(["cd", cur]))
            stages.append(["cd"])
            continue
        # Words that are not names of files stay as typed: the ; + ! ( )
        # of a find, and the text that find, xargs or parallel replaces with
        # each path ({} unless -I names another).
        in_find = any(os.path.basename(word) == "find" for word in seg)
        feeds = any(os.path.basename(word) in _shell.FEEDERS for word in seg)
        mark = _shell.replacement_text(seg)
        folders = _shell.find_folders(seg)
        # Where the folders of a find stand. Whatever is written there is a
        # folder, whether it looks like a number, a + or an operator in quotes.
        roots = range(folders[0], folders[0] + len(folders[1])) if folders is not None else range(0)
        words = [seg[0]]
        runs = False        # inside an -exec of this find, before the word that ends it
        for i, tok in enumerate(seg[1:], 1):
            marked = mark is not None and bool(mark.match(tok))
            # A ; ends an -exec, and so does a + that follows {}.
            ends = runs and (tok == ";" or (tok == "+" and seg[i - 1] == "{}"))
            if i in roots:
                keep = marked or tok.startswith(("/", "$"))
            else:
                keep = (ends or marked or not tok or tok.startswith(("-", "/", "$")) or "=" in tok
                        or "://" in tok or bool(_REDIRECT.fullmatch(tok)) or bool(_AMOUNT.fullmatch(tok))
                        or (in_find and tok.startswith("{}"))
                        or (in_find and tok in _FIND_TESTS))
            words.append(tok if keep else _resolve(tok, cur))
            runs = (runs or tok in _shell.FIND_EXEC) and not ends
        if folders is not None and not folders[1] and cur:
            # A find with no folder searches the folder it runs in.
            words.insert(folders[0], cur)
        if feeds and cur and not (out and out[-1] in ("|", "|&") and _names_in_full(stages)):
            # A bare name, from a pipe or from a file of names, is looked for
            # in the folder this runs in.
            out += ["echo " + shlex.quote(cur), "|"]
        stages.append(words)
        # A redirect (>, >>, 2>&1) goes back as it was; every other word is
        # quoted, so that a quoted & or | is not read as the end of the command.
        out.append(" ".join(w if w and set(w) <= set("<>&|0123456789") and set(w) & set("<>")
                            else shlex.quote(w) for w in words))
    rewritten = " ".join(out)
    return rewritten if complete else f"{rewritten}\n{line}"


class OpenCodeProfile(Profile):
    """OpenCode, the open-source harness, pointed at a model on our own machine."""

    facts = Harness(
        name="opencode",
        description="OpenCode, the open-source harness; runs a model served on this computer or a lab server",
        place="this_computer",
        places=("this_computer", "lab_server"),
        models=(),
        hooks_can_deny=True,
        headless="opencode run",
    )

    # --- where ---------------------------------------------------------------

    def config_dir(self, home: Path) -> Path:
        xdg = os.environ.get("XDG_CONFIG_HOME")
        return Path(xdg) / "opencode" if xdg and home == Path.home() else home / CONFIG_DIR

    def install_paths(self, home: Path) -> InstallPaths:
        cfg = self.config_dir(home)
        return InstallPaths(rules=cfg / AGENTS_FILE, agents=cfg / AGENTS_DIR,
                            hooks=cfg / PLUGIN_DIR / "index.js", mcp=cfg / CONFIG_FILE)

    def present(self, home: Path) -> bool:
        return shutil.which(BINARY) is not None or self.config_dir(home).is_dir()

    def installed(self, home: Path) -> Installed:
        p = self.install_paths(home)
        missing = []
        if not (p.rules and p.rules.is_file() and MARKER in p.rules.read_text(encoding="utf-8")):
            missing.append(f"no murmurent rules in {p.rules}")
        if not (p.agents and any(p.agents.glob("*.md"))):
            missing.append(f"no murmurent agents in {p.agents}")
        if not (p.hooks and p.hooks.is_file()):
            missing.append(f"no governance plugin at {p.hooks}")
        if p.mcp and not (p.mcp.with_suffix(".jsonc")).is_file():
            try:
                servers = (json.loads(p.mcp.read_text(encoding="utf-8")).get("mcp") or {}).get("servers") or {}
            except (OSError, ValueError, AttributeError):
                servers = {}
            if not any(str(k).startswith("murmurent") for k in servers):
                missing.append(f"no murmurent MCP servers in {p.mcp}")
        if missing:
            return Installed(False, "; ".join(missing) + " (run: murmurent install --harness opencode)")
        return Installed(True, "rules, agents, MCP servers and the governance plugin in place")

    def headless_command(self, prompt: str, model: str, cwd: Path) -> list[str] | None:
        cmd = [BINARY, "run", "--format", "json"]
        if model:
            cmd += ["--model", model]
        return cmd + [prompt]

    # --- rendering -------------------------------------------------------------

    def render_rules_text(self, sources: list[Path]) -> str:
        """The global AGENTS.md: every rule, one after another, under a marker
        that says murmurent owns the file."""
        parts = [MARKER, ""]
        for src in sources:
            parts += [f"<!-- {src.name} -->", src.read_text(encoding="utf-8").strip(), ""]
        return "\n".join(parts)

    def render_agent(self, src: Path) -> tuple[str, str]:
        """One commons agent as an OpenCode agent file: its description, ``mode:
        all`` so it can run first or be called by another, and its body as the
        prompt. Returns ``(name, text)``."""
        doc = _fm.parse_text(src.read_text(encoding="utf-8"))
        name = str(doc.meta.get("name") or src.stem)
        head = {k: doc.meta[k] for k in AGENT_KEYS if doc.meta.get(k) and k != "model"}
        head["mode"] = "all"
        return name, "---\n" + yaml.safe_dump(head, sort_keys=False, allow_unicode=True,
                                              width=10**6) + "---\n\n" + doc.body

    def plugin_text(self, python: str | None = None, data_root: str | None = None,
                    pythonpath: str = "") -> str:
        """The governance plugin, with this computer's Python and data root
        written in, so it needs nothing from the session's environment.
        ``pythonpath``, when given, is where the guard imports murmurent from
        (a graded case's own copy of the code under test)."""
        python = python or sys.executable
        root = data_root if data_root is not None else (
            os.environ.get("MURMURENT_DATA_ROOT") or os.environ.get("MURMURENT_LAB_VM_ROOT") or "")
        template = (Path(__file__).with_name("opencode_plugin.js")).read_text(encoding="utf-8")
        return (template.replace("__MURMURENT_PYTHON__", json.dumps(python))
                        .replace("__MURMURENT_DATA_ROOT__", json.dumps(root))
                        .replace("__MURMURENT_PYTHONPATH__", json.dumps(pythonpath)))

    def mcp_config(self, registrations: dict[str, dict[str, Any]], home: Path) -> tuple[Path, str | None, str]:
        """murmurent's MCP servers merged into ``opencode.json`` under
        ``mcp.servers``, in the shape ``opencode mcp add`` writes: ``type:
        local``, the command and its arguments as one list, and
        ``environment``. Every other setting and server in the file is kept.
        Returns ``(path, text, why)``: text is None when the file cannot be
        written safely (an ``opencode.jsonc`` beside it, or JSON that does not
        parse), and ``why`` then says so."""
        target = self.install_paths(home).mcp
        assert target is not None
        if target.with_suffix(".jsonc").is_file():
            return target, None, (f"{target.with_suffix('.jsonc')} exists and may hold comments murmurent would "
                                  "lose; MCP servers not written. Add them with: opencode mcp add --global")
        data: dict[str, Any] = {}
        if target.is_file():
            try:
                data = json.loads(target.read_text(encoding="utf-8") or "{}")
            except ValueError:
                return target, None, f"{target} is not valid JSON; left alone, MCP servers not written"
            if not isinstance(data, dict):
                return target, None, f"{target} is not a JSON object; left alone, MCP servers not written"
        mcp = data.setdefault("mcp", {})
        servers = mcp.setdefault("servers", {}) if isinstance(mcp, dict) else None
        if not isinstance(servers, dict):
            return target, None, f"{target} has an mcp setting murmurent does not recognise; left alone"
        for name, spec in registrations.items():
            entry: dict[str, Any] = {"type": "local",
                                     "command": [str(spec["command"]), *[str(a) for a in spec.get("args") or []]]}
            if spec.get("env"):
                entry["environment"] = dict(spec["env"])
            servers[name] = entry
        return target, json.dumps(data, indent=2) + "\n", ""

    # --- the guards ------------------------------------------------------------

    def to_events(self, payload: dict[str, Any]) -> list[ToolEvent]:
        """Every file or command one OpenCode call touches, as murmurent events.
        A patch may touch several files, and each is judged."""
        action = str(payload.get("action") or "")
        cwd = str(payload.get("cwd") or "")
        session = str(payload.get("sessionID") or "")
        inp = payload.get("input") if isinstance(payload.get("input"), dict) else {}
        resources = [str(r) for r in (payload.get("resources") or [])]
        meta = payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {}

        def ev(kind: str, *, command: str = "", path: str = "", content: str = "") -> ToolEvent:
            return ToolEvent(harness=self.facts.name, session=session, cwd=cwd, tool=kind,
                             tool_name=action, command=command, path=path, content=content, raw=payload)

        kind = KINDS.get(action)
        if kind == "shell":
            line = str(inp.get("command") or " && ".join(resources))
            return [ev("shell", command=absolute_command(line, cwd) if cwd else line)]
        if kind == "read":
            return [ev("read", path=_resolve(r, cwd)) for r in resources] or [ev("read")]
        files = [f for f in (meta.get("files") or []) if isinstance(f, dict) and f.get("file")]
        if kind in ("edit", "write") or (kind is None and (files or any("/" in r or "." in r for r in resources))):
            out: list[ToolEvent] = []
            for f in files:
                path = _resolve(str(f["file"]), cwd)
                k = STATUS_KIND.get(str(f.get("status") or ""), "edit")
                if k == "delete":
                    out.append(ev("shell", command=f"rm {json.dumps(path)}"))
                else:
                    out.append(ev(k, path=path, content=str(inp.get("content") or "")))
            if not out:
                paths = [str(inp.get("path") or "")] if inp.get("path") else resources
                out = [ev(kind or "write", path=_resolve(p, cwd), content=str(inp.get("content") or ""))
                       for p in paths if p]
            return out or [ev("write")]
        return [ev("other")]

    def to_event(self, payload: dict[str, Any]) -> ToolEvent:
        return self.to_events(payload)[0]

    def from_decision(self, decision: dict[str, Any]) -> dict[str, Any]:
        if decision.get("decision") == "deny":
            return {"decision": "deny", "reason": decision.get("reason", "")}
        return {"decision": "allow"}

    # --- the install -----------------------------------------------------------

    def install(self, home: Path, commons: Path, *, dry_run: bool = False, **_: Any) -> InstallReport:
        report = InstallReport(self.facts.name)
        p = self.install_paths(home)
        assert p.rules and p.agents and p.hooks

        sources = sorted((commons / "rules").glob("*.md"))
        if (commons / "rules" / "local").is_dir():
            sources += sorted((commons / "rules" / "local").glob("*.md"))
        style = commons / "output_styles" / "plain_english.md"
        if style.is_file():
            sources.append(style)
        if p.rules.is_file() and MARKER not in p.rules.read_text(encoding="utf-8"):
            report.skipped.append(f"rules: {p.rules} is your own file, not murmurent's; left alone, so "
                                  "OpenCode will not read murmurent's rules until you move it")
        else:
            _write(p.rules, self.render_rules_text(sources), dry_run, report)

        for src in sorted((commons / "agents").glob("*.md")):
            name, text = self.render_agent(src)
            _write(p.agents / f"{name}.md", text, dry_run, report)

        _write(p.hooks, self.plugin_text(), dry_run, report)
        if os.environ.get("MURMURENT_DATA_ROOT") or os.environ.get("MURMURENT_LAB_VM_ROOT"):
            report.notes.append("the governance plugin carries this computer's data root; re-run this install if it changes")
        else:
            report.warnings.append("MURMURENT_DATA_ROOT is not set, so the guard does not know the lab's data "
                                   "root and will not refuse writes under it; set it and run this install again")
        report.notes.append("skills: OpenCode already reads ~/.claude/skills, where scripts/setup.sh links them")
        from .harness_claude_code import MCP_REGISTRATIONS
        target, text, why = self.mcp_config(MCP_REGISTRATIONS, home)
        if text is None:
            report.skipped.append("mcp: " + why)
        else:
            _write(target, text, dry_run, report)
            report.notes.append("MCP servers: " + ", ".join(MCP_REGISTRATIONS) + f" in {target}. Quit OpenCode and stop its "
                                "background service (opencode serve --service) so it reads them, then check with "
                                "opencode mcp list inside a git repository")
        report.warnings.append("the guard checks OpenCode's tool calls only; a script the agent writes and runs "
                               "is beyond it, as in Claude Code. Run OpenCode in the sandbox for protected data "
                               "(docs/harnesses.md)")
        return report


def _write(path: Path, text: str, dry_run: bool, report: InstallReport) -> None:
    if not dry_run:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    report.written.append(path)


__all__ = ["OpenCodeProfile", "KINDS", "STATUS_KIND", "MARKER"]
