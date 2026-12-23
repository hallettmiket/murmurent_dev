"""
Purpose: ``murmurent doctor``: check the local install and say, for each thing
         that is wrong, the one command that puts it right.
Author: Mike Hallett (with Claude Code)
Date: 2026-09-04
Input: the running interpreter, the commons (core.commons), ``~/.claude/``
Output: one line per check; exit 0 when nothing failed, 1 otherwise

Why this exists. Every one of these checks corresponds to a way an install has
actually gone wrong for a real person, and every one of them was silent at the
time:

* ``pip install -e .`` run from a shell whose ``pip`` belonged to an OLDER Python
  than the one murmurent runs under. pip refused with "requires a different
  Python", which reads as a murmurent defect and is really a PATH one.
* a development clone whose ``origin`` was still the release repository after
  the two were split. ``git pull`` then fails with unrelated histories.
* symlinks in ``~/.claude/agents/`` pointing at an agent that has since left
  the commons, so Claude Code loads a broken link every session.
* hooks in ``settings.json`` still pinned to an interpreter that was removed or
  replaced, so no hook fires and nothing says so.

Each check is a small function returning a :class:`Check`; the command prints
them and never raises, because a doctor that crashes on the second check tells
you nothing about the third.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import click

from .. import __version__
from ..core.commons import commons_root, commons_source, packaged_commons_root

OK = "ok"
WARN = "warn"
FAIL = "fail"

_ICON = {OK: "✓", WARN: "!", FAIL: "✗"}
_ASCII_ICON = {OK: "ok", WARN: "!", FAIL: "x"}


def _icons() -> dict[str, str]:
    """The ✓/✗ icons, or ASCII ones on a console that cannot encode them.

    A Windows console with a legacy code page would otherwise show "?" for
    both OK and FAIL, which is the one distinction the report is for (#281).
    """
    import sys

    encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
    try:
        "✓✗".encode(encoding)
    except (UnicodeEncodeError, LookupError):
        return _ASCII_ICON
    return _ICON

#: The release repository carries one commit per release. A clone with far more
#: history than that is a development clone, whatever its remote says.
RELEASE_HISTORY_MAX = 50

#: The remote a clone with full history should be pulling from.
DEV_REMOTE = "git@github.com:hallettmiket/murmurent_dev.git"


@dataclass
class Check:
    name: str
    status: str
    detail: str
    fix: str = ""


def _cc_dir() -> Path:
    override = os.environ.get("MURMURENT_CC_DIR")
    return Path(override).expanduser() if override else Path.home() / ".claude"


def _clone_hint(root: Path) -> str:
    """The reinstall command for THIS install, with the right interpreter."""
    return f"uv tool install --python 3.12 --reinstall -e {root}"


# ---------------------------------------------------------------------------
# checks
# ---------------------------------------------------------------------------


def check_python() -> Check:
    v = sys.version_info
    detail = f"Python {v.major}.{v.minor}.{v.micro} at {sys.executable}"
    if (v.major, v.minor) >= (3, 12):
        return Check("python", OK, detail)
    return Check(
        "python", FAIL, detail,
        "murmurent needs Python 3.12 or newer; reinstall with "
        f"{_clone_hint(commons_root())}",
    )


def _same_install(a: str | None, b: str) -> bool:
    if not a:
        return True
    try:
        return Path(a).resolve().parent == Path(b).resolve().parent
    except OSError:
        return True


def check_path_tools() -> Check:
    """``pip`` and ``python`` on PATH belong to the interpreter running murmurent.

    When they belong to another interpreter, ``pip install -e .`` installs into
    the wrong Python, or refuses because that Python is too old, and the person
    reads either as murmurent being broken.
    """
    if "uv/tools" in sys.executable.replace("\\", "/") or "uv/tools" in sys.prefix.replace("\\", "/"):
        return Check("path", OK, "installed by uv, which manages its own interpreter; "
                                 "upgrade with `uv tool upgrade murmurent`")
    strangers: list[str] = []
    for tool in ("pip", "python", "python3"):
        found = shutil.which(tool)
        if found and not _same_install(found, sys.executable):
            strangers.append(f"{tool} -> {found}")
    if not strangers:
        return Check("path", OK, "pip and python on PATH match the murmurent interpreter")
    return Check(
        "path", WARN,
        "PATH has another Python first: " + "; ".join(strangers),
        "reinstall or upgrade with uv, which picks its own interpreter: "
        f"{_clone_hint(commons_root())}. A bare `pip install` would go to the "
        "wrong Python.",
    )


def check_version() -> Check:
    root = commons_root()
    return Check("version", OK, f"murmurent {__version__}, commons from the {commons_source()} at {root}")


def _git(root: Path, *args: str) -> str | None:
    try:
        out = subprocess.run(
            ["git", "-C", str(root), *args],
            capture_output=True, text=True, timeout=10, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.stdout.strip() if out.returncode == 0 else None


def check_clone_remote() -> Check:
    """A clone with development history should pull from the development remote.

    The release repository is rewritten at every release, so a development clone
    that still points at it can never ``git pull`` again. The two are told apart
    by history depth, since a release history is a handful of commits.
    """
    root = commons_root()
    if not (root / ".git").exists():
        return Check("clone", OK, "installed from the package; no clone to check")
    origin = _git(root, "remote", "get-url", "origin") or ""
    count_s = _git(root, "rev-list", "--count", "HEAD")
    head = _git(root, "rev-parse", "--short", "HEAD") or "?"
    try:
        count = int(count_s or 0)
    except ValueError:
        count = 0
    detail = f"{root} at {head}, {count} commits, origin {origin or '(none)'}"
    is_release_remote = origin.rstrip("/").removesuffix(".git").endswith("hallettmiket/murmurent")
    if is_release_remote and count > RELEASE_HISTORY_MAX:
        return Check(
            "clone", WARN, detail,
            "this is a development clone pointed at the release repository, so "
            "`git pull` will fail. Run: git -C "
            f"{root} remote set-url origin {DEV_REMOTE}",
        )
    return Check("clone", OK, detail)


def _links(dest_dir: Path, root: Path) -> tuple[int, list[str], int]:
    """(links into the commons, dangling names, other entries)."""
    into = 0
    dangling: list[str] = []
    other = 0
    if not dest_dir.is_dir():
        return (0, [], 0)
    root_s = str(root.resolve())
    for p in sorted(dest_dir.iterdir()):
        if not p.is_symlink():
            other += 1
            continue
        target = os.readlink(p)
        try:
            in_commons = str(Path(target).resolve()).startswith(root_s) or target.startswith(str(root))
        except OSError:
            in_commons = target.startswith(str(root))
        if not p.exists():
            if in_commons:
                dangling.append(p.name)
            else:
                other += 1
        elif in_commons:
            into += 1
        else:
            other += 1
    return (into, dangling, other)


def check_links() -> list[Check]:
    root = commons_root()
    cc = _cc_dir()
    out: list[Check] = []
    for sub, pattern in (("agents", "*.md"), ("rules", "*.md"), ("skills", "*")):
        src = root / sub
        wanted = {p.name for p in src.glob(pattern) if (p.is_file() if sub != "skills" else p.is_dir())}
        if sub == "rules" and (src / "local").is_dir():
            wanted |= {p.name for p in (src / "local").glob("*.md")}
        into, dangling, other = _links(cc / sub, root)
        linked = {p.name for p in (cc / sub).iterdir()} if (cc / sub).is_dir() else set()
        missing = sorted(wanted - linked)
        detail = f"{into} linked into the commons, {len(wanted)} available, {other} of your own"
        if into == 0 and wanted:
            out.append(Check(sub, FAIL, detail, "run: murmurent install"))
            continue
        if dangling:
            out.append(Check(
                sub, WARN, detail + f"; dangling: {', '.join(dangling)}",
                "these point at files that left the commons. Run: murmurent setup",
            ))
        elif missing:
            out.append(Check(
                sub, WARN, detail + f"; unlinked: {', '.join(missing)}",
                "run: murmurent setup",
            ))
        else:
            out.append(Check(sub, OK, detail))
    return out


def check_config_dir() -> Check | None:
    """When ``CLAUDE_CONFIG_DIR`` is set, is murmurent in that folder too?

    From Claude Code 2.1.347 a session started with the variable loads no rule
    from ``~/.claude``, and reads its settings, and so its hooks, from the
    folder the variable names. A member who set it after installing has
    sessions with no data-storage rule and no data guards, and nothing in the
    session says so. None when the variable is not set, or when
    ``MURMURENT_CC_DIR`` names the one folder to look at.
    """
    from ..core import harness_claude_code as _cc

    name = "config folder"
    if os.environ.get("MURMURENT_CC_DIR"):
        return None
    try:
        folder = _cc.config_dir_override()
    except _cc.ConfigDirUnusable as exc:
        return Check(name, FAIL, str(exc))
    if folder is None:
        return None
    root = commons_root()
    lacking: list[str] = []
    for sub in ("rules", "agents", "skills"):
        if (root / sub).is_dir() and _links(folder / sub, root)[0] == 0:
            lacking.append(f"no murmurent {sub}")
    # One link is not enough for the rule that protects the data: name it.
    rule = "data-storage.md"
    if (root / "rules" / rule).is_file() and not (folder / "rules" / rule).is_file() \
            and "no murmurent rules" not in lacking:
        lacking.append(f"no rules/{rule}")
    try:
        settings = json.loads((folder / "settings.json").read_text(encoding="utf-8") or "{}")
    except (OSError, ValueError):
        settings = {}
    try:
        names = {h.get("name") for entries in (settings.get("hooks") or {}).values()
                 for entry in entries or [] for h in entry.get("hooks") or []}
    except AttributeError:          # not shaped as Claude Code writes it
        names = set()
    if _cc.INSTALLED_MARKER not in names:
        lacking.append("no murmurent hooks in its settings.json")
    if lacking:
        return Check(
            name, FAIL,
            f"{_cc.CONFIG_DIR_VAR} points Claude Code at {folder}, which has {', '.join(lacking)}; "
            "a session started with it runs without the data-storage rule or the data guards",
            "run: murmurent install",
        )
    return Check(name, OK, f"{_cc.CONFIG_DIR_VAR} points Claude Code at {folder}; "
                           "the commons and the hooks are there too")


def _hook_interpreters(settings: dict) -> set[str]:
    found: set[str] = set()
    for groups in (settings.get("hooks") or {}).values():
        for grp in groups or []:
            for h in grp.get("hooks") or []:
                cmd = str(h.get("command") or "")
                if "murmurent.hooks" not in cmd:
                    continue
                first = cmd.split()[0] if cmd.split() else ""
                if first and "=" not in first:
                    found.add(first)
    return found


def check_hooks() -> Check:
    settings_path = _cc_dir() / "settings.json"
    if not settings_path.is_file():
        return Check("hooks", FAIL, f"{settings_path} is missing", "run: murmurent install --hooks")
    try:
        settings = json.loads(settings_path.read_text(encoding="utf-8") or "{}")
    except (OSError, json.JSONDecodeError) as exc:
        return Check("hooks", FAIL, f"{settings_path} could not be parsed: {exc}",
                     "fix the JSON, then run: murmurent install --hooks")
    interpreters = _hook_interpreters(settings)
    if not interpreters:
        return Check("hooks", FAIL, "no murmurent hooks registered in settings.json",
                     "run: murmurent install --hooks")
    gone = sorted(i for i in interpreters if not Path(i).exists())
    if gone:
        return Check(
            "hooks", FAIL,
            f"hooks call an interpreter that no longer exists: {', '.join(gone)}",
            "run: murmurent install --hooks",
        )
    stale = sorted(i for i in interpreters if not _same_install(i, sys.executable))
    if stale:
        return Check(
            "hooks", WARN,
            f"hooks run under {', '.join(stale)}, murmurent runs under {sys.executable}",
            "run: murmurent install --hooks   (re-pins the hooks to this interpreter)",
        )
    twice = _project_settings_with_agent_hook()
    if twice:
        return Check(
            "hooks", WARN,
            f"the agent-event hook is also registered in {twice}; every verdict is logged and spoken twice",
            "remove the murmurent_log_agent_event entries from that file (the hooks moved to "
            "~/.claude/settings.json on 2026-05-17; the project file is per machine and not in git)",
        )
    n_mcp = sum(1 for k in (settings.get("mcpServers") or {}) if str(k).startswith("murmurent"))
    return Check("hooks", OK, f"{len(interpreters)} interpreter, {n_mcp} murmurent MCP servers registered")


def check_permission_rules() -> Check:
    """Are the permission rules of ``murmurent install --hooks`` in place:
    Claude Code's file tools are refused murmurent's secrets, and a person is
    asked before a draft is pushed to GitHub. A warning, not a failure: the
    data guards do not depend on them. It says the rules are written, not
    that the secrets are safe: a program an agent runs can still open them
    unless the sandbox is on."""
    from ..core import harness_claude_code as _cc

    settings_path = _cc_dir() / "settings.json"
    try:
        settings = json.loads(settings_path.read_text(encoding="utf-8") or "{}")
    except (OSError, ValueError):       # unreadable, not text, or not JSON
        return Check("permission rules", WARN, f"{settings_path} could not be read",
                     "run: murmurent install --hooks")
    if isinstance(settings, dict) and not _cc.permissions_readable(settings):
        return Check("permission rules", WARN,
                     f"\"permissions\" in {settings_path} is not shaped as Claude Code writes it, so murmurent "
                     "leaves it alone and its rules are not there",
                     "make \"permissions\" a table whose \"deny\" and \"ask\" are lists of text, "
                     "then run: murmurent install --hooks")
    missing = _cc.missing_permission_rules(settings if isinstance(settings, dict) else {})
    if missing:
        return Check("permission rules", WARN,
                     f"{len(missing)} missing from {settings_path}: Claude Code's file tools could read a "
                     "murmurent secret, or a draft could be pushed without asking",
                     "run: murmurent install --hooks")
    return Check("permission rules", OK,
                 "written: Claude Code's file tools are refused murmurent's secrets; a push of a draft asks first")


def check_skill_command_guards() -> Check:
    """Do the data guards also judge a shell command that a skill runs as it
    loads? Claude Code does not send those through the hook the guards have
    always used; from version 2.1.332 it has a second hook point for them,
    and ``murmurent install --hooks`` registers the guards there. A warning,
    not a failure: the guards on ordinary tool calls do not depend on it."""
    from ..core import harness_claude_code as _cc

    name = "skill commands"
    first = ".".join(map(str, _cc.SKILL_COMMANDS_FROM))
    settings_path = _cc_dir() / "settings.json"
    try:
        settings = json.loads(settings_path.read_text(encoding="utf-8") or "{}")
    except (OSError, ValueError):       # unreadable, not text, or not JSON
        return Check(name, WARN, f"{settings_path} could not be read", "run: murmurent install --hooks")
    missing = _cc.missing_skill_command_guards(settings if isinstance(settings, dict) else {})
    version = _cc.claude_code_version()
    old = version is not None and version < _cc.SKILL_COMMANDS_FROM
    here = "unknown" if version is None else ".".join(map(str, version))
    if not missing:
        if old:
            return Check(name, WARN,
                         f"the settings register guards that Claude Code {here} does not know, so it shows a "
                         f"warning at each start and the guards do not see a skill's commands (needs {first})",
                         "update Claude Code, or run: murmurent install --hooks   (takes the entries out)")
        return Check(name, OK, "the guards also judge a command a skill runs as it loads")
    gap = f"{len(missing)} guard(s) do not see a command a skill runs as it loads"
    if isinstance(settings, dict) and not _cc.skill_hooks_readable(settings) and not old and version is not None:
        return Check(name, WARN,
                     f"{gap}: \"{_cc.SKILL_COMMAND_EVENT}\" under \"hooks\" in {settings_path} is not a list, "
                     "so murmurent leaves it alone",
                     f"make \"{_cc.SKILL_COMMAND_EVENT}\" a list (or take it out), then run: murmurent install --hooks")
    if old:
        return Check(name, WARN, f"{gap}: Claude Code {here} cannot show it to them (needs {first} or later)",
                     "update Claude Code, then run: murmurent install --hooks")
    if version is None:
        return Check(name, WARN, f"{gap}, and the version of Claude Code could not be read (needs {first} or later)",
                     "make sure `claude --version` works in this shell, then run: murmurent install --hooks")
    return Check(name, WARN, gap, "run: murmurent install --hooks")


def _project_settings_with_agent_hook(start: Path | None = None) -> str:
    """A project-level ``.claude/settings.json`` (here or in a parent folder) that still
    registers the agent-event hook, which the user-level settings also register."""
    here = (start or Path.cwd()).resolve()
    user_settings = {(_cc_dir() / "settings.json").resolve(), (Path.home() / ".claude" / "settings.json").resolve()}
    for folder in [here, *here.parents]:
        f = folder / ".claude" / "settings.json"
        if not f.is_file() or f.resolve() in user_settings:
            continue        # the user's own settings are where the hook belongs
        try:
            doc = json.loads(f.read_text(encoding="utf-8") or "{}")
        except (OSError, json.JSONDecodeError):
            continue
        for groups in (doc.get("hooks") or {}).values():
            for grp in groups or []:
                for h in grp.get("hooks") or []:
                    if "murmurent_log_agent_event" in str(h.get("command", "")):
                        return str(f)
    return ""


def check_packaged_commons() -> Check:
    """Only meaningful for a package install; a clone always wins."""
    if commons_source() != "package":
        return Check("package", OK, "reading the commons from a clone; the packaged copy is unused")
    pk = packaged_commons_root()
    n = len(list((pk / "agents").glob("*.md"))) if (pk / "agents").is_dir() else 0
    if n:
        return Check("package", OK, f"packaged commons has {n} agents")
    return Check("package", FAIL, f"packaged commons at {pk} has no agents",
                 "reinstall: uv tool install --reinstall murmurent")


def check_repos_root() -> Check:
    """Where this computer keeps its repositories, and where that came from (#166)."""
    from ..core import repo as _repo

    root, source = _repo.repos_root_and_source()
    note = "" if root.is_dir() else "; does not exist yet, created on first use"
    return Check("repositories folder", OK, f"{root} (from {source}{note})")


def check_launcher() -> Check:
    """The dashboard icon (#156): present, missing with the fix, or not
    available on this platform. Missing is a warning, never a failure."""
    from ..core import launcher as _launcher

    st = _launcher.status()
    if not st.supported:
        return Check("dashboard icon", OK,
                     "not available on this platform; start it with `murmurent dashboard --hifi`")
    if st.present:
        return Check("dashboard icon", OK, str(st.location))
    return Check("dashboard icon", WARN, "no Murmurent Dashboard icon", "murmurent launcher")


def check_platform() -> Check:
    """Where this operating system stands (#281). Windows is supported through
    WSL (Windows Subsystem for Linux, an Ubuntu inside Windows); a native
    Windows Python can run this command but not the bash hooks, the symlinked
    commons or spoken verdicts. Inside WSL ``sys.platform`` is ``linux``, so
    this check passes there."""
    if sys.platform.startswith("win"):
        return Check("operating system", WARN,
                     "native Windows: murmurent is supported on Windows through WSL only",
                     "install WSL (`wsl --install` in an administrator PowerShell), then "
                     "follow the Linux steps in docs/setup.md inside it")
    return Check("operating system", OK, {"darwin": "macOS"}.get(sys.platform, sys.platform))


def check_lab_records() -> Check:
    """Is the group's records repo on this machine, and if not, can this
    GitHub account get it? A failed clone has four different causes that all
    look alike to the member; this names the one that applies."""
    from ..core import lab_records as _lr

    try:
        st = _lr.records_status()
    except Exception as exc:  # noqa: BLE001 - never let the doctor die on this
        return Check("lab records", WARN, f"could not resolve the records repo: {exc}")
    if st is None:
        return Check("lab records", OK, "no group on this machine's card; nothing to check")
    if st.present:
        return Check("lab records", OK, f"{st.group}: clone at {st.path}")
    try:
        acc = _lr.records_access_probe(st.group)
    except Exception as exc:  # noqa: BLE001
        return Check("lab records", WARN, f"{st.group}: not cloned, and the access check "
                     f"failed: {exc}", st.hint)
    if acc.kind == "access":
        return Check("lab records", WARN, f"{st.group}: not cloned yet, and {acc.detail}",
                     st.hint)
    status = FAIL if acc.kind in ("no_access", "wrong_account") else WARN
    return Check("lab records", status, f"{st.group}: not cloned; {acc.detail}", acc.fix)


def check_harnesses() -> list[Check]:
    """One check per harness this machine uses (rule 6 of docs/harnesses_plan.md:
    none is required). Claude Code keeps its detailed link and hook checks;
    every other harness is asked whether the commons are installed into it.
    With no choice made, the harnesses found on the machine are checked."""
    from ..core import harness_policy as _hp

    policy = _hp.load_harnesses()
    out: list[Check] = []
    for problem in policy.problems:
        out.append(Check("harnesses", WARN, problem, "fix policy/harnesses.yaml in the lab records"))
    chosen = _hp.chosen_harnesses(policy)
    if not chosen:
        return out + [Check("harnesses", FAIL, "no harness chosen and none found on this machine",
                            "run: murmurent harness enable <name>")]
    explicit = bool(_hp.machine_harnesses())
    if not explicit:
        out.append(Check("harnesses", OK, f"none chosen on this machine; checking what is here: {', '.join(chosen)}"))
    for name in chosen:
        if name == "claude_code":
            out.extend(check_links())
            out.append(check_hooks())
            out.append(check_permission_rules())
            out.append(check_skill_command_guards())
            config_dir = check_config_dir()
            if config_dir is not None:
                out.append(config_dir)
            continue
        state = _hp.profiles()[name].installed(Path.home())
        if state.yes:
            out.append(Check(name, OK, state.detail))
        elif explicit:
            out.append(Check(name, FAIL, state.detail, f"run: murmurent install --harness {name}"))
        else:
            out.append(Check(name, WARN, f"on this machine but without the commons: {state.detail}",
                             f"run: murmurent install --harness {name}, or murmurent harness enable claude_code "
                             "to say this machine uses Claude Code only"))
    return out


def run_checks() -> list[Check]:
    checks: list[Check] = [check_platform(), check_python(), check_path_tools(), check_version(),
                           check_clone_remote()]
    checks.extend(check_harnesses())
    checks.append(check_packaged_commons())
    checks.append(check_repos_root())
    checks.append(check_launcher())
    checks.append(check_lab_records())
    return checks


def cmd_doctor() -> int:
    checks = run_checks()
    icons = _icons()
    for c in checks:
        click.echo(f"  {icons[c.status]} {c.name}: {c.detail}")
        if c.fix and c.status != OK:
            click.echo(f"      fix: {c.fix}")
    fails = sum(1 for c in checks if c.status == FAIL)
    warns = sum(1 for c in checks if c.status == WARN)
    click.echo()
    if fails == 0 and warns == 0:
        click.echo("All checks passed.")
        return 0
    if fails == 0:
        click.echo(f"{warns} warning(s); nothing is broken, the fixes above keep it that way.")
        return 0
    click.echo(f"{fails} problem(s), {warns} warning(s). Run the fixes above, then `murmurent doctor` again.")
    return 1
