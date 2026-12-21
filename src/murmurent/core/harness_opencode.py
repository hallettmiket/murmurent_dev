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
#: The name murmurent gives the lab's own model server in ``opencode.json``.
PROVIDER = "lab"

#: OpenCode's permission actions and murmurent's kind for each. An action not
#: listed whose resources look like paths is governed as a write (the safe
#: direction); one that names nothing is "other".
KINDS: dict[str, str] = {"shell": "shell", "bash": "shell", "edit": "edit", "write": "write",
                         "patch": "edit", "read": "read", "glob": "read", "grep": "read", "list": "read"}
#: ``metadata.files[].status`` and the kind it means.
STATUS_KIND: dict[str, str] = {"added": "write", "modified": "edit", "deleted": "delete"}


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
    judging; the command itself runs unchanged. A line that cannot be parsed
    is returned as it is, which the guards then judge on its text."""
    import shlex

    from ..hooks import _shell

    segs = _shell.segments(line)
    if segs is None:
        return line
    cur = cwd
    out: list[str] = []
    for seg in segs:
        if seg[0] == "cd":
            target = seg[1] if len(seg) > 1 else os.path.expanduser("~")
            cur = _resolve(target, cur)
            out.append(shlex.join(["cd", cur]))
            continue
        words = [seg[0]]
        for tok in seg[1:]:
            bare = tok.lstrip("<>0123456789&")
            if (tok.startswith("-") or not bare or "=" in tok or bare.startswith("/")
                    or bare.startswith("$") or "://" in bare):
                words.append(tok)
            else:
                words.append(tok[: len(tok) - len(bare)] + _resolve(bare, cur))
        out.append(" ".join(w if w and set(w) <= set("<>&|0123456789") else shlex.quote(w) for w in words))
    return " ; ".join(out)


class OpenCodeProfile(Profile):
    """OpenCode, the open-source harness, pointed at a model on our own machine."""

    facts = Harness(
        name="opencode",
        description="OpenCode, the open-source harness; runs a model served on this computer or a lab server",
        place="this_computer",
        places=("this_computer", "lab_server"),
        # On a lab server OpenCode runs as an ordinary program with the
        # network, outside any sealed session, so it never takes protected data.
        open_places=("lab_server",),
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
                    pythonpath: str = "", bridge: str = "") -> str:
        """The governance plugin, with this computer's Python and data root
        written in, so it needs nothing from the session's environment.
        ``pythonpath``, when given, is where the guard imports murmurent from
        (a graded case's own copy of the code under test). ``bridge`` is
        the path of the model connector's settings: with it, the plugin starts
        the connector as OpenCode starts and checks it before each request."""
        python = python or sys.executable
        root = data_root if data_root is not None else (
            os.environ.get("MURMURENT_DATA_ROOT") or os.environ.get("MURMURENT_LAB_VM_ROOT") or "")
        template = (Path(__file__).with_name("opencode_plugin.js")).read_text(encoding="utf-8")
        return (template.replace("__MURMURENT_PYTHON__", json.dumps(python))
                        .replace("__MURMURENT_DATA_ROOT__", json.dumps(root))
                        .replace("__MURMURENT_PYTHONPATH__", json.dumps(pythonpath))
                        .replace("__MURMURENT_BRIDGE__", json.dumps(str(bridge or "")))
                        .replace("__MURMURENT_PROVIDER__", json.dumps(PROVIDER)))

    def model_config(self, text: str, *, base_url: str, api_key: str, models: list[dict[str, Any]],
                     where: str) -> str:
        """``opencode.json`` with the lab's model server added as a provider
        (the settings OpenCode needs to reach a model) and its first model
        made the default. Every other setting is kept. ``text`` is the file as
        :meth:`mcp_config` returned it."""
        data = json.loads(text)
        providers = data.setdefault("providers", {})
        providers[PROVIDER] = {
            "name": f"Lab model server ({where})",
            "package": "@opencode/ai/providers/openai-compatible",
            "settings": {"baseURL": base_url, "apiKey": api_key,
                         # A shared model can make a request wait its turn for
                         # longer than OpenCode's five minutes.
                         "headerTimeout": False},
            "models": {m["id"]: ({"name": m["id"], "limit": {"context": m["context"]}} if m.get("context")
                                 else {"name": m["id"]}) for m in models},
        }
        data["model"] = f"{PROVIDER}/{models[0]['id']}"
        return json.dumps(data, indent=2) + "\n"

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

    def install(self, home: Path, commons: Path, *, dry_run: bool = False,
                model_socket: str | list[str] | tuple[str, ...] = "",
                model_url: str = "", short_rules: bool | None = None, **_: Any) -> InstallReport:
        report = InstallReport(self.facts.name)
        from . import model_bridge as _mb
        from . import rule_sets as _rs

        # One socket is the usual case. Several, each a model server of its
        # own, are kept in the order given: the first one's first model is the
        # default, and the connector sends each request to its model's socket.
        sockets = [model_socket] if isinstance(model_socket, str) else list(model_socket)
        sockets = list(dict.fromkeys(s for s in sockets if s))
        if not (sockets or model_url) and home == Path.home():
            sockets = _mb.machine_sockets()   # what this machine was last installed for
        model_socket = sockets[0] if sockets else ""

        if short_rules is None:               # not said: what this machine last chose
            short_rules = home == Path.home() and _rs.machine_choice() == _rs.SHORT

        if not (model_socket or model_url) and home == Path.home():
            model_url = _mb.machine_model().get("url", "")
        p = self.install_paths(home)
        assert p.rules and p.agents and p.hooks

        if short_rules:
            # The short set is the whole of what a small model is told: the list
            # a person keeps in rules/short/keep.yaml, and nothing beside it.
            try:
                sources = _rs.short_rules(commons)
            except _rs.RuleSetError as exc:
                report.skipped.append(f"rules: {exc}; nothing was written. Fix the list, or install with --full-rules")
                return report
            report.notes.append("rules: the short set for a small model (" + ", ".join(s.name for s in sources)
                                + "), from rules/short/keep.yaml; --full-rules gives every rule again")
        else:
            sources = _rs.full_rules(commons)
            if (commons / "rules" / "local").is_dir():
                sources += sorted((commons / "rules" / "local").glob("*.md"))
            style = commons / "output_styles" / "plain_english.md"
            if style.is_file():
                sources.append(style)
        if not dry_run and home == Path.home():
            try:
                _rs.set_machine_choice(_rs.SHORT if short_rules else _rs.FULL)
            except _rs.RuleSetError as exc:
                report.warnings.append(f"rules: {exc}. Repair that file, then install again")
        if p.rules.is_file() and MARKER not in p.rules.read_text(encoding="utf-8"):
            report.skipped.append(f"rules: {p.rules} is your own file, not murmurent's; left alone, so "
                                  "OpenCode will not read murmurent's rules until you move it")
        else:
            _write(p.rules, self.render_rules_text(sources), dry_run, report)

        for src in sorted((commons / "agents").glob("*.md")):
            name, text = self.render_agent(src)
            _write(p.agents / f"{name}.md", text, dry_run, report)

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
            if model_socket or model_url:
                report.skipped.append("model: not written either, for the same reason")
        else:
            if model_socket or model_url:
                text = self._with_model(text, home, sockets, model_url, dry_run, report)
            _write(target, text, dry_run, report, private=bool(model_socket))
            report.notes.append("MCP servers: " + ", ".join(MCP_REGISTRATIONS) + f" in {target}. Quit OpenCode and stop its "
                                "background service (opencode serve --service) so it reads them, then check with "
                                "opencode mcp list inside a git repository")
        # Written last: the plugin stops OpenCode when the connector cannot be
        # started, so it is told of the connector only when one is set up. A
        # first install made while the model server is down leaves it out.
        own_home = None if home == Path.home() else home
        bridge, connector = "", _mb.load(own_home)
        points_at_it = bool(connector and text and connector.base_url in text)
        if (connector is not None and (model_socket or points_at_it)) or (model_socket and dry_run and text is not None):
            bridge = str(_mb.settings_path(own_home))
        _write(p.hooks, self.plugin_text(bridge=bridge), dry_run, report)
        report.warnings.append("the guard checks OpenCode's tool calls only; a script the agent writes and runs "
                               "is beyond it, as in Claude Code. Run OpenCode in the sandbox for protected data "
                               "(docs/harnesses.md)")
        return report


    def _with_model(self, text: str, home: Path, sockets: list[str], model_url: str, dry_run: bool,
                    report: InstallReport) -> str:
        """``text`` with the model server (or servers) added, or unchanged with
        the reason in the report when one does not answer."""
        from . import model_bridge as _mb

        model_socket = sockets[0] if sockets else ""
        where = model_socket or model_url
        left_alone = ("OpenCode's model setting is left as it was. Run this install again when the server answers")
        models: list[dict[str, Any]] = []
        routes: dict[str, str] = {}
        try:
            if not sockets:
                models = _mb.served_models(url=model_url)
            for sock in sockets:
                for m in _mb.served_models(socket_path=sock):
                    if routes.get(m["id"]) == sock:
                        continue    # one server listing a name twice is one model
                    if m["id"] in routes:
                        report.skipped.append(f"model: {m['id']} is offered at both {routes[m['id']]} and {sock}, "
                                              "so a request for it could not be sent to one of them. Give each "
                                              "socket once, and only sockets whose models have different names. "
                                              "OpenCode's model setting is left as it was")
                        return text
                    routes[m["id"]] = sock
                    models.append(m)
        except _mb.BridgeError as exc:
            report.skipped.append(f"model: {exc}; {left_alone}")
            return text
        if len(sockets) < 2:
            routes = {}             # one server: nothing to choose between, and requests pass unread
        if model_socket:
            if dry_run:
                base, key = "http://127.0.0.1:<port>/v1", "<pass>"
            else:
                try:
                    settings = _mb.configure(model_socket, None if home == Path.home() else home, routes=routes)
                except ValueError as exc:
                    report.skipped.append(f"model: {exc}; OpenCode's model setting is left as it was")
                    return text
                base, key = settings.base_url, settings.token
            if routes:
                where = f"{len(sockets)} sockets"
                report.notes.append("models: " + "; ".join(f"{m['id']} at {routes[m['id']]}" for m in models)
                                    + ". OpenCode opens with the first; choose another by name inside OpenCode, "
                                    f"or with: opencode --model {PROVIDER}/<name>")
            report.notes.append(f"model: {models[0]['id']} at the socket {model_socket}, through murmurent's "
                                "connector, which OpenCode starts by itself (murmurent harness bridge shows it). "
                                "opencode.json now holds a pass and is readable by you alone")
            report.warnings.append("OpenCode here is an ordinary program with the network, not a sealed "
                                   "session: standard and restricted work only, never protected data")
        else:
            base = model_url.rstrip("/")
            base, key = (base if base.endswith("/v1") else base + "/v1"), "local"
            report.notes.append(f"model: {models[0]['id']} at {model_url}")
        if not dry_run and home == Path.home():
            _mb.set_machine_model(({"socket": model_socket, "sockets": sockets} if len(sockets) > 1 else
                                   {"socket": model_socket}) if model_socket else {"url": model_url})
        return self.model_config(text, base_url=base, api_key=key, models=models, where=where)


def _write(path: Path, text: str, dry_run: bool, report: InstallReport, *, private: bool = False) -> None:
    if not dry_run:
        path.parent.mkdir(parents=True, exist_ok=True)
        if private:   # the file holds the connector's pass: never readable by others, even for a moment
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
            os.fchmod(fd, 0o600)    # before a byte is written, for a file that was there already
            os.ftruncate(fd, 0)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(text)
        else:
            path.write_text(text, encoding="utf-8")
    report.written.append(path)


__all__ = ["OpenCodeProfile", "KINDS", "STATUS_KIND", "MARKER"]
