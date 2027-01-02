"""
Purpose: The Google Antigravity profile: where the commons go in Antigravity's
         own folders, rendered from one source and overwritten on every
         install (rule 3 of ``docs/harnesses_plan.md``). Phase 1: rules,
         skills, agents and MCP servers. Phase 2 adds the hooks.
Author:  Mike Hallett (with Claude Code)
Date:    2026-11-16
Input:   The commons (``rules/``, ``skills/``, ``agents/``,
         ``output_styles/``) and the MCP registrations.
Output:  Files under ``~/.gemini/config/``; an :class:`InstallReport` saying
         what was written, linked, skipped and what the person must know.

Every path, limit and name below was read from Antigravity's own documents
on 2026-11-16 (the App 2.32.1, its shipped guide under
``~/.gemini/antigravity/builtin/skills/agy-customizations/docs/`` and the
public pages under ``https://antigravity.google/docs/``). Each constant names
its source. Antigravity changes quickly: when something here stops matching,
the constant is the only line to change. Anything not read from a source is
marked unconfirmed in its comment.
"""

from __future__ import annotations

import dataclasses
import json
import os
import re
import shutil
from pathlib import Path
from typing import Any

from . import frontmatter as _fm
from .harness_policy import SAFE_ENV, SAFE_PYTHON, Event, Harness, InstallPaths, InstallReport, Installed, Profile, ToolEvent, TranscriptStore

# --- Paths (docs/hooks, docs/mcp, docs/rules, docs/skills, docs/subagents; the shipped guide) ---
CONFIG_DIR = ".gemini/config"                    # shared by the App, the IDE and the CLI
RULES_DIR = "rules"                              # ~/.gemini/config/rules/*.md, front matter `trigger`
SKILLS_DIR = "skills"                            # ~/.gemini/config/skills/<name>/SKILL.md
AGENTS_DIR = "agents"                            # ~/.gemini/config/agents/<name>.md (subagents)
MCP_FILE = "mcp_config.json"                     # {"mcpServers": {...}}, stdio: command, args, env
HOOKS_FILE = "hooks.json"                        # phase 2
APP_DATA_DIR = ".gemini/antigravity"             # the App's data folder; brain/<id>/.system_generated/logs/transcript.jsonl
CLI_DATA_DIR = ".gemini/antigravity-cli"         # the CLI's data folder, same layout
APP_BUNDLE = "/Applications/Antigravity.app"     # macOS; the App is the surface installed here
CLI_BINARY = "agy"                               # the CLI, a separate install

# --- Limits (docs/rules; the shipped rules.md) ---
RULE_FILE_LIMIT = 24_000                         # bytes per rule file, truncated past it
RULES_BUDGET_TOKENS = 20_000                     # all always-on rules together; past it, demoted to a path
BYTES_PER_TOKEN = 4                              # a rough rate for the budget warning; unconfirmed

#: What murmurent writes into the rules folder is prefixed, so an install can
#: tell its own files from the person's and overwrite only those.
PREFIX = "murmurent_"

#: Rules that are read when the model decides they apply, with the sentence
#: that lets it decide; every other rule is always on.
MODEL_DECISION: dict[str, str] = {
    "oracle_schema.md": "The front matter every oracle entry needs; read it before writing or editing an oracle or lab-oracle entry.",
}

#: Claude Code tool names and the Antigravity tool each maps to, as
#: Antigravity's own guide for moving Claude Code agents over gives them (the
#: shipped ``migrate-agent-settings`` skill and docs/hooks, "Supported tools";
#: tried with ``agy`` 1.6.4 on 2026-12-25). Reading covers listing and
#: searching folders. Nothing opens a web page by its address: ``search_web``
#: is the nearest. An agent given a name Antigravity does not know does not
#: start at all, so a tool that is not here is left out and reported.
TOOL_MAP: dict[str, str] = {
    "Read": "read_file",
    "Glob": "read_file",
    "Grep": "read_file",
    "Write": "write_file",
    "Edit": "edit_file",
    "MultiEdit": "edit_file",
    "NotebookEdit": "edit_file",
    "Bash": "run_command",
    "WebSearch": "search_web",
    "WebFetch": "search_web",
}
#: What an agent that names no tools may use. One Claude Code name for each, so
#: that an agent refused ``Edit`` does not get it back under another name.
EVERY_TOOL: list[str] = ["Read", "Write", "Edit", "Bash", "WebSearch"]

#: Antigravity's tool names and murmurent's kind for each: today's (docs/hooks,
#: read 2026-12-25), and the names it used before.
KINDS: dict[str, str] = {
    "run_command": "shell",
    "write_file": "write",
    "edit_file": "edit",
    "write_to_file": "write",
    "replace_file_content": "edit",
    "multi_replace_file_content": "edit",
    "view_file": "read",
    "read_file": "read",
}
#: A tool name not in KINDS is classed by what its name says, in this order,
#: so a write tool murmurent has not met yet still reaches the guards (the
#: safe direction); a name that says nothing is "other", which the guards
#: allow.
KIND_HINTS: tuple[tuple[str, str], ...] = (
    ("replace", "edit"), ("edit", "edit"), ("patch", "edit"),
    ("write", "write"), ("create", "write"), ("save", "write"), ("delete", "write"), ("remove", "write"), ("move", "write"),
    ("command", "shell"), ("shell", "shell"), ("terminal", "shell"), ("exec", "shell"),
    ("read", "read"), ("view", "read"), ("open", "read"),
)
#: Tools that send text out, by Claude Code's names, which is how the
#: patient-data check knows them.
SENDS_OUT: dict[str, str] = {"search_web": "WebSearch", "read_url_content": "WebFetch"}
#: A tool under another name that says it goes to the web (one murmurent has
#: not met yet, or one Antigravity has renamed) keeps its name and is judged
#: by the patient-data check as a page fetch: ``adapter.SENDS_OUT_HINTS``.
#: The argument that names the shell line (docs/hooks, confirmed) and the
#: ones that may name the file (unconfirmed: taken from the tools' common
#: lineage; the adapter also looks at every string argument that is an
#: absolute path, so a wrong key name cannot blind the guards).
COMMAND_KEY = "CommandLine"
PATH_KEYS: tuple[str, ...] = ("TargetFile", "AbsolutePath", "FilePath", "TargetPath", "Path", "file_path", "path")
CONTENT_KEYS: tuple[str, ...] = ("CodeContent", "ReplacementContent", "Replacement", "Content", "content")
#: The matcher for the governance hook: every tool, since a write tool under
#: a name murmurent has not met would otherwise never reach the guards.
GOVERNED_MATCHER = "*"
#: "No opinion": the call goes on to any other hook and to Antigravity's own
#: permission check. Antigravity's hooks page (read 2026-12-31): ``allow``
#: "Passes evaluation to remaining hooks and normal permission checks" and
#: does not approve a call without prompting; ``ask``, which this answer was
#: until issue #502, "Prompts you for approval, respecting "Always Allow"
#: settings", so it raised a prompt for each call the person had not chosen
#: Always Allow for. Taken from the page; not yet tried in Antigravity.
NEUTRAL_ANSWER: dict[str, str] = {"decision": "allow"}
#: The answer until issue #502, and still the answer in two cases. One is a
#: step that keeps its prompt (``adapter.keeps_its_prompt``). The other is
#: an install made before the change: its shell line takes ``ask`` for the
#: only answer that is not a refusal, so ``allow`` is sent only when the line
#: that started the adapter says it takes it (``ANSWER_ENV``). Without this,
#: updating murmurent would refuse every step in Antigravity until the
#: install was run again.
PROMPT_ANSWER: dict[str, str] = {"decision": "ask"}
ANSWER_ENV = "MURMURENT_NEUTRAL_ANSWER"
HOOK_NAME = "murmurent-governance"

#: The data-handling fact every install prints (the terms, Section 5, read
#: 2026-11-16). It is printed every time, not once.
DATA_WARNING = (
    "Under a personal Google sign-in, Antigravity's terms let Google keep, review and "
    "train on every interaction unless telemetry is off, and keep what it needs even "
    "then. Only a Google Cloud sign-in runs under contractual terms. Do not use it in "
    "a restricted or protected project until the PI has decided (docs/antigravity_harness.md)."
)


#: How long the guards may take before the step is refused.
GUARD_SECONDS = 20
BROKEN_GUARD = {"decision": "deny", "reason": (
    "The murmurent data guard could not run, so this step is refused. Nothing is wrong with the step itself. "
    "The person can repair it in a terminal: murmurent install --harness antigravity")}


def refuse_if_broken(command: str) -> str:
    """``command`` so that a guard that crashes, hangs, prints something else
    or cannot start refuses the step. Antigravity goes ahead when a hook fails
    (docs/hooks, "Timeouts and failure behavior": a safety gate must itself
    answer ``deny``), where Claude Code has ``"onFailure": "block"``.

    Only ``sh`` is needed, on macOS as on Linux. The answer is printed as the
    shell ends, however it ends, and is a refusal until the guard has given
    another. The guard writes to a file, not to this shell, and a clock both
    stops it and interrupts the wait, so neither a program it left running
    nor a guard that cannot be stopped (a hung disk) holds up the refusal.
    Its answer counts only if it ended well and is one of the adapter's
    three (``allow``, ``ask``, a refusal); Antigravity goes ahead on any other.

    The answer must be printed once, since two together are not an answer, and
    printing it must need no new process, since there may be none to be had. A
    part the shell has just started holds the shell's own traps for a moment;
    stopped by a signal then (bash), it would print the refusal as well. So
    the clock leaves a file once its own trap is set, and is asked to stop
    only after that; before it, it is killed, which runs no trap. A second
    signal is ignored, so that it cannot cut the printing short."""
    clock = ("trap 'kill $s; exit' TERM; true >\"$d/c\"; "
             f"sleep {GUARD_SECONDS} & s=$!; wait $s; kill -9 $p; kill -USR1 $$")
    return (
        f"b='{json.dumps(BROKEN_GUARD)}'; d=; o=; l=; s=; "
        "trap 'printf %s \"${o:-$b}\"; [ -z \"$d\" ] || rm -rf -- \"$d\"; exit 0' EXIT; "
        "trap 'trap \"\" HUP INT TERM; exit 1' HUP INT TERM; trap 'l=1' USR1; "
        "exec 3<&0; d=$(mktemp -d 2>/dev/null) || { d=; exit 1; }; "
        "(exec env " + command + ") <&3 3<&- >\"$d/a\" 2>/dev/null & p=$!; "
        f"({clock}) 3<&- >/dev/null 2>&1 & w=$!; "
        "wait $p; r=$?; if [ -e \"$d/c\" ]; then kill $w; else kill -9 $w; fi 2>/dev/null; [ -z \"$l\" ] || r=1; "
        "c=$(dd if=\"$d/a\" bs=65536 count=16 2>/dev/null); n='\n'; "
        # A second closing `"}` means something follows the answer; `\\"}` is a quote inside the reason.
        "case \"$r$c\" in *\"$n\"*|*[!\\\\]'\"}'?*) ;; "
        f"'0{json.dumps(NEUTRAL_ANSWER)}'|'0{json.dumps(PROMPT_ANSWER)}'"
        "|'0{\"decision\": \"deny\", \"reason\": \"'*'\"}') o=$c;; esac"
    )


def _data_root_in(entry: Any) -> str:
    """The data root murmurent's hooks carry in ``entry`` (murmurent's part
    of ``hooks.json``), or '' when they carry none or cannot be read."""
    import shlex

    try:
        command = entry["PreToolUse"][0]["hooks"][0]["command"]
        # Before 25 December 2026 the line began with the setting; since
        # then it stands after ``exec env``.
        found = re.search(r"""(?:^|[\s(])MURMURENT_DATA_ROOT=('(?:[^']|'"'"')*'|[^\s'"]+)""", command)
        return shlex.split(found.group(1))[0] if found else ""
    except (KeyError, IndexError, TypeError, ValueError):
        return ""


def _hook_entry(text: str) -> Any:
    """murmurent's part of a ``hooks.json`` given as text, or None."""
    try:
        data = json.loads(text or "{}")
    except json.JSONDecodeError:
        return None
    return data.get(HOOK_NAME) if isinstance(data, dict) else None


def _trigger_front_matter(name: str) -> str:
    """The front matter Antigravity reads a rule by (docs/rules)."""
    if name in MODEL_DECISION:
        return f"---\ntrigger: model_decision\ndescription: {MODEL_DECISION[name]}\n---\n\n"
    return "---\ntrigger: always_on\n---\n\n"


class AntigravityProfile(Profile):
    """Google Antigravity: the App on a Mac today; the CLI reads the same config."""

    facts = Harness(
        name="antigravity",
        description="Google Antigravity (the App, the IDE or the agy CLI); runs Gemini and Claude models",
        place="google_personal",
        places=("google_personal", "google_cloud"),
        # The model list of 2026-11-16 (docs/models); it changes often and is
        # never trusted from here.
        models=("gemini-4-carbon", "gemini-4-argon", "gemini-4-hydrogen", "gemini-3.8-flash",
                "claude-opus-5-5", "claude-sonnet-5-5"),
        hooks_can_deny=True,
        headless="agy -p",
    )

    # --- where ---------------------------------------------------------------

    def config_dir(self, home: Path) -> Path:
        return home / CONFIG_DIR

    def install_paths(self, home: Path) -> InstallPaths:
        cfg = self.config_dir(home)
        return InstallPaths(
            mcp=cfg / MCP_FILE,
            rules=cfg / RULES_DIR,
            skills=cfg / SKILLS_DIR,
            agents=cfg / AGENTS_DIR,
            hooks=cfg / HOOKS_FILE,
        )

    def present(self, home: Path) -> bool:
        return (
            Path(APP_BUNDLE).is_dir()
            or (home / APP_DATA_DIR).is_dir()
            or (home / CLI_DATA_DIR).is_dir()
            or shutil.which(CLI_BINARY) is not None
        )

    def installed(self, home: Path) -> Installed:
        paths = self.install_paths(home)
        assert paths.rules is not None and paths.mcp is not None and paths.skills is not None
        missing: list[str] = []
        if not any(paths.rules.glob(f"{PREFIX}*.md")) if paths.rules.is_dir() else True:
            missing.append(f"no murmurent rules in {paths.rules}")
        try:
            data = json.loads(paths.mcp.read_text(encoding="utf-8") or "{}")
        except (OSError, json.JSONDecodeError):
            data = {}
        if not any(str(k).startswith("murmurent") for k in (data.get("mcpServers") or {})):
            missing.append(f"no murmurent MCP servers in {paths.mcp}")
        if not (paths.skills.is_dir() and any(p.name.startswith("murmurent") for p in paths.skills.iterdir())):
            missing.append(f"no murmurent skills in {paths.skills}")
        assert paths.hooks is not None
        try:
            hooks = json.loads(paths.hooks.read_text(encoding="utf-8") or "{}")
        except (OSError, json.JSONDecodeError):
            hooks = {}
        if HOOK_NAME not in hooks:
            missing.append(f"no governance hooks in {paths.hooks}")
        elif any(part not in json.dumps(hooks[HOOK_NAME]) for part in (BROKEN_GUARD["reason"], "mktemp -d")):
            missing.append(f"the governance hooks in {paths.hooks} are from an earlier install, "
                           "where a guard that breaks may not stop the step")
        elif json.dumps(f"'0{json.dumps(NEUTRAL_ANSWER)}'")[1:-1] not in json.dumps(hooks[HOOK_NAME]):
            # The shell line accepts only the answers it was written with, so
            # the adapter goes on answering ``ask`` for it (``ANSWER_ENV``).
            missing.append(f"the governance hooks in {paths.hooks} were written before murmurent's answer to an "
                           "allowed step changed, so Antigravity still asks about every step")
        if missing:
            return Installed(False, "; ".join(missing) + " (run: murmurent install --harness antigravity)")
        if not _data_root_in(hooks[HOOK_NAME]):
            return Installed(True, "rules, skills, MCP servers and the governance hooks in place; the hooks name "
                                   "no data root, so the data guards have nothing to guard in Antigravity (set "
                                   "MURMURENT_DATA_ROOT and run the install again if this machine has one)")
        return Installed(True, "rules, skills, MCP servers and the governance hooks in place")

    def headless_command(self, prompt: str, model: str, cwd: Path) -> list[str] | None:
        cmd = [CLI_BINARY, "-p", prompt]
        if model:
            cmd += ["--model", model]
        return cmd

    def transcript_stores(self, home: Path) -> list[TranscriptStore]:
        pattern = "brain/*/.system_generated/logs/transcript.jsonl"
        return [
            TranscriptStore(harness=self.facts.name, root=home / APP_DATA_DIR, pattern=pattern),
            TranscriptStore(harness=self.facts.name, root=home / CLI_DATA_DIR, pattern=pattern),
        ]

    # --- the session record (phase 4) ------------------------------------------

    def read_events(self, path: Path):
        """Every tool call in one Antigravity conversation transcript
        (``brain/<id>/.system_generated/logs/transcript.jsonl``), as an
        :class:`Event`. Read from the App 2.32.1's own files on 2026-11-16:
        one JSON object per step; a ``PLANNER_RESPONSE`` step carries
        ``tool_calls``, each ``{"name", "args"}``, and ``created_at``. The
        transcript names no model; the row's model is empty."""
        from .harness_policy import summarise

        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError:
            return
        session = path.parents[2].name if len(path.parents) > 2 else path.stem
        for line in lines:
            try:
                d = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(d, dict):
                continue
            for call in d.get("tool_calls") or []:
                if not isinstance(call, dict):
                    continue
                yield Event(
                    t=str(d.get("created_at") or ""),
                    harness=self.facts.name,
                    model="",
                    place=self.facts.place,
                    session=session,
                    project="",
                    repo="",
                    tool=str(call.get("name") or ""),
                    summary=summarise(call.get("args")),
                    decision="",
                )

    # --- the hook contract (phase 2) --------------------------------------------

    def to_event(self, payload: dict[str, Any]) -> ToolEvent:
        call = payload.get("toolCall") or {}
        name = str(call.get("name") or "")
        args = call.get("args") or {}
        if not isinstance(args, dict):
            raise ValueError("the arguments of the call cannot be read")
        if name == "manage_task" and args.get("Input"):
            # Text typed into a command that is already running is a command too.
            name, args = "run_command", {COMMAND_KEY: _all_text(args["Input"])}
        elif name == "call_mcp_tool":
            # A connector's tool, under the name Claude Code gives it.
            name = f"mcp__{args.get('ServerName') or ''}__{args.get('ToolName') or ''}"
            args = {"Arguments": args.get("Arguments")}
        name = SENDS_OUT.get(name, name)
        # A connector's tool is never a file tool, whatever words are in its name.
        kind = "other" if name.startswith("mcp__") else KINDS.get(name) or next((k for hint, k in KIND_HINTS if hint in name.lower()), "other")
        path = next((str(args[k]) for k in PATH_KEYS if args.get(k)), "")
        if not path and kind in ("write", "edit", "read"):
            # A key name we did not expect: take the first absolute path among
            # the arguments rather than see nothing.
            path = next((v for v in args.values() if isinstance(v, str) and v.startswith("/")), "")
        content = next((str(args[k]) for k in CONTENT_KEYS if args.get(k)), "")
        return ToolEvent(
            harness=self.facts.name,
            session=str(payload.get("conversationId") or ""),
            # A command names the folder it runs in; a file is named in full.
            cwd=str((kind == "shell" and args.get("Cwd")) or payload.get("cwd")
                    or (payload.get("workspacePaths") or [""])[0] or ""),
            tool=kind,
            tool_name=name,
            command=(str(args.get(COMMAND_KEY)
                         or next((v for k, v in args.items() if isinstance(v, str) and ("command" in k.lower() or "cmd" in k.lower())), "")
                         or next((v for v in args.values() if isinstance(v, str)), ""))
                     if kind == "shell" else ""),
            path=path,
            content=content,
            raw={**payload, "tool_input": args},
        )

    def to_events(self, payload: dict[str, Any]) -> list[ToolEvent]:
        """One event for each path the call names, so that a second path
        cannot go past the guards behind the first."""
        event = self.to_event(payload)
        call = payload.get("toolCall") or {}
        given = call.get("args") if isinstance(call.get("args"), dict) else {}
        if call.get("name") == "call_mcp_tool" and given.get("ToolName") and isinstance(given.get("Arguments"), dict):
            # A connector's tool reached through Antigravity's own tool for
            # it: also judged as the tool it names, with that tool's
            # arguments, so a path or a command inside them is read.
            as_tool = {**payload, "toolCall": {"name": str(given["ToolName"]), "args": given["Arguments"]}}
            return [event, *self.to_events(as_tool)]
        if str(call.get("name") or "").startswith("mcp__"):
            # A connector's tool sent under its own name may be a file tool
            # too (mcp__fs__write_file): judged as both.
            as_file = {**payload, "toolCall": {**call, "name": call["name"][len("mcp__"):]}}
            return [event, *self.to_events(as_file)]
        args = event.raw["tool_input"]
        paths = dict.fromkeys(str(args[k]) for k in PATH_KEYS if args.get(k))
        if event.tool not in ("write", "edit", "read", "notebook") or len(paths) < 2:
            return [event]
        return [dataclasses.replace(event, path=p) for p in paths]

    def from_decision(self, decision: dict[str, Any]) -> dict[str, Any]:
        """Antigravity's PreToolUse answer. A deny is a hard block. For allow
        the answer is an explicit ``allow``, which by Antigravity's hooks
        page (read 2026-12-31) hands the call to the remaining hooks and to
        its own permission check: the person's preset and their allow rules
        decide, and nothing is approved that they would be asked about.
        ``auto_approve`` is the answer that skips a prompt, and murmurent
        never gives it. ``ask``, the answer until issue #502, prompts for
        each call the person has not chosen Always Allow for, whatever the
        preset. All of this is from the page and has not been tried in
        Antigravity. ``ask`` is still the answer for a step that keeps its
        prompt and for an install made before the change (``PROMPT_ANSWER``).
        The answer is never ``{}``: the
        page now reads a missing ``decision`` as ``allow``, but the
        command-line tool refused every call answered that way on
        2026-11-16."""
        if decision.get("decision") == "deny":
            return {"decision": "deny", "reason": decision.get("reason", "")}
        if decision.get("decision") == "prompt" or os.environ.get(ANSWER_ENV) != NEUTRAL_ANSWER["decision"]:
            # A step that keeps its prompt, or a shell line from before the
            # change, which takes no other answer: see PROMPT_ANSWER.
            return dict(PROMPT_ANSWER)
        return dict(NEUTRAL_ANSWER)

    def hook_config(self, home: Path) -> RenderedFileList:
        """``hooks.json`` with murmurent's named hook merged in; every other
        named hook the person has is kept."""
        import sys

        target = self.install_paths(home).hooks
        assert target is not None
        data: dict[str, Any] = {}
        if target.is_file():
            try:
                data = json.loads(target.read_text(encoding="utf-8") or "{}")
            except json.JSONDecodeError:
                data = {}
        # The App is started from the Dock, with none of the shell's variables,
        # so the data root the guards protect is written into the command the
        # way Claude Code's hooks carry their own settings. Read at install
        # time; re-run the install when it changes.
        import os
        import shlex

        # A terminal where the variable is not set must not take the data
        # root out of hooks that carry one: the guards would stop guarding,
        # with nothing to say so. The root already there is kept.
        root = (os.environ.get("MURMURENT_DATA_ROOT") or os.environ.get("MURMURENT_LAB_VM_ROOT")
                or _data_root_in(data.get(HOOK_NAME)))
        prefix = f"MURMURENT_DATA_ROOT={shlex.quote(root)} " if root else ""
        prefix += f"{ANSWER_ENV}={NEUTRAL_ANSWER['decision']} "
        prefix += "".join(f"{k}={shlex.quote(v) if v else ''} " for k, v in SAFE_ENV.items())
        adapter = f"{prefix}{shlex.quote(sys.executable)} {' '.join(SAFE_PYTHON)} -m murmurent.hooks.adapter --harness antigravity"
        data[HOOK_NAME] = {
            "PreToolUse": [{"matcher": GOVERNED_MATCHER,
                            "hooks": [{"type": "command", "command": refuse_if_broken(f"{adapter} --event PreToolUse"),
                                       "timeout": GUARD_SECONDS + 10}]}],
            "PostToolUse": [{"matcher": "*",
                             "hooks": [{"type": "command", "command": f"{adapter} --event PostToolUse", "timeout": 20}]}],
            "SessionStart": [{"type": "command", "command": f"{adapter} --event SessionStart", "timeout": 20}],
            "PreInvocation": [{"type": "command", "command": f"{adapter} --event PreInvocation", "timeout": 20}],
        }
        return RenderedFileList(target, json.dumps(data, indent=2) + "\n", None)

    # --- rendering -------------------------------------------------------------

    def render_rules(self, rules: list[Path], home: Path) -> list[RenderedFileList]:
        """Each rule file becomes ``rules/murmurent_<name>.md`` with a trigger
        front matter. A file past Antigravity's per-file limit is not
        rendered (it would be truncated silently); the report says so."""
        out: list[RenderedFileList] = []
        folder = self.install_paths(home).rules
        assert folder is not None
        for src in rules:
            text = src.read_text(encoding="utf-8")
            rendered = _trigger_front_matter(src.name) + text
            size = len(rendered.encode("utf-8"))
            if size > RULE_FILE_LIMIT:
                out.append(RenderedFileList(folder / f"{PREFIX}{src.name}", "", src,
                                            skipped=f"{src.name} is {size:,} bytes, over Antigravity's "
                                                    f"{RULE_FILE_LIMIT:,}-byte limit for one rule file; it would be cut off"))
                continue
            out.append(RenderedFileList(folder / f"{PREFIX}{src.name}", rendered, src))
        return out

    def render_agents(self, agents: list[Path], home: Path) -> list[RenderedFileList]:
        """Each commons agent becomes a subagent file: ``name`` and
        ``description`` kept, ``model: inherit`` (Antigravity's tiers do not
        name Claude Code's models), every other field dropped and named in the
        report. The body, the system prompt, is unchanged.

        ``tools`` is always written. Antigravity gives an agent without that
        line a few tools that cannot write a file or run a command. The line
        holds what the agent requires, less what it is refused; an agent that
        names no tools may use every tool in Claude Code, and so here."""
        out: list[RenderedFileList] = []
        folder = self.install_paths(home).agents
        assert folder is not None
        for src in agents:
            text = src.read_text(encoding="utf-8")
            doc = _fm.parse_text(text); meta, body = doc.meta, doc.body
            name = str(meta.get("name") or src.stem)
            front: dict[str, Any] = {"name": name, "description": str(meta.get("description") or "").strip(),
                                     "model": "inherit"}
            dropped = [k for k in meta if k not in ("name", "description")]
            fields = ("required_tools", "tools", "disallowedTools", "denied_tools")
            odd = [f for f in fields if not isinstance(meta.get(f), (str, list, type(None)))]
            if odd:
                out.append(RenderedFileList(folder / f"{name}.md", "", src, skipped=(
                    f"agent {name}: `{odd[0]}` in {src.name} is not a list of tools, so the agent is not installed")))
                continue
            required = _tool_names(meta.get("required_tools")) or _tool_names(meta.get("tools")) or EVERY_TOOL
            refused = _tool_names(meta.get("disallowedTools")) + _tool_names(meta.get("denied_tools"))
            # Refusing Edit refuses it under another name too (MultiEdit); refusing
            # WebFetch still leaves WebSearch.
            shut = {TOOL_MAP[t] for t in refused if t in EVERY_TOOL}
            wanted = [t for t in required if t not in refused and TOOL_MAP.get(t) not in shut]
            unmapped = [t for t in wanted if t not in TOOL_MAP]
            front["tools"] = sorted({TOOL_MAP[t] for t in wanted if t in TOOL_MAP})
            if not front["tools"]:
                out.append(RenderedFileList(folder / f"{name}.md", "", src, unmapped=unmapped, skipped=(
                    f"agent {name}: it may use no tool that Antigravity has, so it is not installed")))
                continue
            rendered = _fm.dump_document(front, body)
            out.append(RenderedFileList(folder / f"{name}.md", rendered, src,
                                        dropped=dropped, unmapped=unmapped))
        return out

    def mcp_config(self, registrations: dict[str, dict[str, Any]], home: Path) -> RenderedFileList:
        """The registrations merged under ``mcpServers``; every other server
        the person has is kept."""
        target = self.install_paths(home).mcp
        assert target is not None
        data: dict[str, Any] = {}
        if target.is_file():
            try:
                data = json.loads(target.read_text(encoding="utf-8") or "{}")
            except json.JSONDecodeError:
                data = {}
        servers = data.setdefault("mcpServers", {})
        for name, spec in registrations.items():
            servers[name] = spec
        return RenderedFileList(target, json.dumps(data, indent=2) + "\n", None)

    # --- the install -------------------------------------------------------------

    def install(self, home: Path, commons: Path, *, dry_run: bool = False,
                all_skills: bool = False) -> InstallReport:
        from .harness_claude_code import MCP_REGISTRATIONS

        report = InstallReport(self.facts.name)
        paths = self.install_paths(home)
        assert paths.rules and paths.skills and paths.agents and paths.mcp

        # Rules: the shared ones, the deployment's own, and the output style.
        sources = sorted((commons / "rules").glob("*.md"))
        sources += sorted((commons / "rules" / "local").glob("*.md")) if (commons / "rules" / "local").is_dir() else []
        for extra in (commons / "output_styles" / "plain_english.md", commons / "CLAUDE.md",
                      commons.parent / "CLAUDE.md"):
            # The output style and the commons overview are rules here. CLAUDE.md
            # sits beside a clone's commons and one level up from a packaged copy.
            if extra.is_file() and extra.name not in {s.name for s in sources}:
                sources.append(extra)
                if extra.name == "CLAUDE.md":
                    break
        rendered = self.render_rules(sources, home)
        always_on = 0
        for r in rendered:
            if r.skipped:
                report.skipped.append(r.skipped)
                continue
            if "trigger: always_on" in r.text[:40]:
                always_on += len(r.text.encode("utf-8"))
            _write(r.path, r.text, dry_run, report)
        if always_on > RULES_BUDGET_TOKENS * BYTES_PER_TOKEN:
            report.warnings.append(
                f"the always-on rules come to about {always_on // BYTES_PER_TOKEN:,} tokens, over Antigravity's "
                f"{RULES_BUDGET_TOKENS:,}-token budget; it will demote the largest to a path the agent reads on demand")

        # Skills: links. A skill meant to be typed, never chosen by the model,
        # is left out unless asked for, since Antigravity ignores that guard.
        if not dry_run:
            paths.skills.mkdir(parents=True, exist_ok=True)
        for src in sorted(d for d in (commons / "skills").iterdir() if d.is_dir()):
            meta = _fm.parse_text((src / "SKILL.md").read_text(encoding="utf-8")).meta if (src / "SKILL.md").is_file() else {}
            if meta.get("disable-model-invocation") and not all_skills:
                report.skipped.append(f"skill {src.name}: meant to be typed by a person, and Antigravity would let "
                                      "the model choose it (--all-skills links it anyway)")
                continue
            dest = paths.skills / src.name
            if dest.exists() and not dest.is_symlink():
                report.skipped.append(f"skill {src.name}: {dest} is your own, not a link; left alone")
                continue
            if not dry_run:
                if dest.is_symlink():
                    dest.unlink()
                dest.symlink_to(src)
            report.linked.append(dest)

        # Agents: translated copies. What was dropped is said once, not per agent.
        dropped: set[str] = set()
        unmapped: set[str] = set()
        for r in self.render_agents(sorted((commons / "agents").glob("*.md")), home):
            unmapped.update(r.unmapped)
            if r.skipped:
                report.skipped.append(r.skipped)
                continue
            _write(r.path, r.text, dry_run, report)
            dropped.update(r.dropped)
        if dropped:
            report.skipped.append("agents: fields Antigravity has no place for, left out of every agent: "
                                  + ", ".join(sorted(dropped)))
        if unmapped:
            report.warnings.append("agents: these tools have no counterpart in Antigravity, and the agents that ask "
                                   "for them go without: " + ", ".join(sorted(unmapped)))
        report.notes.append("agents: Antigravity has no tool that opens a web page by its address, so an agent that "
                            "does so in Claude Code searches the web instead")

        # MCP servers.
        mcp = self.mcp_config(MCP_REGISTRATIONS, home)
        _write(mcp.path, mcp.text, dry_run, report)
        report.notes.append(
            "MCP tools run in ask mode until a permission rule allows them; add in Antigravity's settings: "
            + ", ".join(f"mcp({n}/*)" for n in MCP_REGISTRATIONS) + ", and command(murmurent)")
        # The governance hooks.
        hooks = self.hook_config(home)
        _write(hooks.path, hooks.text, dry_run, report)
        root = os.environ.get("MURMURENT_DATA_ROOT") or os.environ.get("MURMURENT_LAB_VM_ROOT") or ""
        kept = "" if root else _data_root_in(_hook_entry(hooks.text))
        if root:
            report.notes.append(f"the governance hooks carry the data root {root}; re-run this install if it changes")
        elif kept:
            report.warnings.append(f"MURMURENT_DATA_ROOT is not set here, so the hooks keep the data root they "
                                   f"already carried, {kept}; set it and run this install again if that is no "
                                   "longer the lab's data root")
        else:
            report.warnings.append("MURMURENT_DATA_ROOT is not set, so the hooks do not know the lab's data root "
                                   "and will not refuse writes under it; set it and run this install again")
        report.notes.append("the governance hooks run through murmurent.hooks.adapter; check them with: "
                            "murmurent harness smoke antigravity")
        report.warnings.append(DATA_WARNING)
        return report


def _tool_names(value: Any) -> list[str]:
    """The tools an agent file lists: a list, or one line with commas; a rule
    such as ``Bash(git:*)`` counts as its tool."""
    parts = re.split(r",(?![^(]*\))", value) if isinstance(value, str) else (value or [])
    known = {k.lower(): k for k in TOOL_MAP}
    names = [str(p).split("(")[0].strip() for p in parts if p is not None]
    return [known.get(n.lower(), n) for n in names if n]


def _all_text(value: Any) -> str:
    """Every piece of text in ``value``, one to a line, whatever holds it."""
    if isinstance(value, dict):
        value = list(value.values())
    return "\n".join(_all_text(v) for v in value) if isinstance(value, list) else str(value)


class RenderedFileList:
    """One rendered file plus what the renderer wants the report to say.
    (A plain class rather than the frozen RenderedFile, since it carries notes.)"""

    def __init__(self, path: Path, text: str, source: Path | None, *, skipped: str = "",
                 dropped: list[str] | None = None, unmapped: list[str] | None = None) -> None:
        self.path = path
        self.text = text
        self.source = source
        self.skipped = skipped
        self.dropped = dropped or []
        self.unmapped = unmapped or []


def _write(path: Path, text: str, dry_run: bool, report: InstallReport) -> None:
    if not dry_run:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    report.written.append(path)


def chosen_here(home: Path | None = None) -> bool:
    """Whether this machine lists Antigravity among its harnesses."""
    from .harness_policy import machine_harnesses

    return "antigravity" in machine_harnesses()


__all__ = ["AntigravityProfile", "DATA_WARNING", "GOVERNED_MATCHER", "HOOK_NAME", "KINDS", "RULE_FILE_LIMIT", "TOOL_MAP", "chosen_here"]
