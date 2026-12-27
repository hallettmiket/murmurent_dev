"""
Purpose: Murmurent CLI entry point. Builds the full command tree from cli_manual.md;
         most subcommands stub out with a clear message in v1 phase 1. Phase-1
         working commands: ``agent list``, ``--help`` everywhere.
Author: Mike Hallett (with Claude Code)
Date: 2026-05-06
Input: Command-line arguments.
Output: Side effects per subcommand; v1 working commands write to stdout.
"""

from __future__ import annotations

import sys
from pathlib import Path

import click
from rich.console import Console
from rich.table import Table

from .core.hosts import DEFAULT_REMOTE_PROJECT_ROOT as _DEFAULT_REMOTE_PROJECT_ROOT
from .core.repo import repos_root_for_display as _repos_display
from . import __version__
from .commands import dashboard_cmd as dashboard_impl
from .commands import data_cmd
from .commands import experiment_cmd, install_cmd, project_cmd, setup_cmd
from .commands import push_cmd as push_impl
from .commands import reconcile_cmd as reconcile_impl
from .commands import sea_cmd
from .commands import security_cmd as security_impl
from .core import sensitivity as _sens

NOT_IMPLEMENTED_MSG = "not yet implemented in v1"


class SensitivityChoice(click.Choice):
    """The three sensitivity tiers as a click choice.

    Help text lists only the current names (standard, restricted, protected).
    The former name ``clinical`` is still accepted on the command line and is
    turned into ``protected`` before the command sees it.
    """

    def __init__(self) -> None:
        super().__init__(list(_sens.TIERS), case_sensitive=False)

    def convert(self, value, param, ctx):  # type: ignore[override]
        if isinstance(value, str):
            value = _sens.normalize(value) or value
        return super().convert(value, param, ctx)


def _stub(*_args, **_kwargs) -> None:
    """Default body for v1-deferred subcommands."""
    click.echo(NOT_IMPLEMENTED_MSG)


def tolerate_console_encoding() -> None:
    """Let murmurent's ✓ and ✗ reach a console that cannot encode them.

    A Windows console usually runs with a legacy code page (cp1252), on which
    ``click.echo("✓")`` raises ``UnicodeEncodeError`` and the command dies
    half-way through its output (#281). Swap the undecodable character for
    ``?`` instead. Streams that are not real consoles (the test runner's, a
    pipe already in UTF-8) are left alone.
    """
    for stream in (sys.stdout, sys.stderr):
        encoding = (getattr(stream, "encoding", None) or "").lower().replace("-", "")
        if encoding and encoding != "utf8" and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(errors="replace")
            except (ValueError, OSError):  # pragma: no cover - closed or odd stream
                pass


@click.group(help="murmurent — group-level agentic infrastructure CLI.")
@click.version_option(__version__, prog_name="murmurent")
@click.pass_context
def cli(ctx: click.Context) -> None:
    """Top-level entry point."""
    tolerate_console_encoding()
    # Clone-first identity: the first real command a member runs after cloning
    # mints THIS machine's ed25519 keypair (their unique murmurent ID). Idempotent
    # + best-effort; ``MURMURENT_NO_AUTOKEY`` (set by the test suite) opts out. Only
    # runs when a subcommand is actually being invoked, not for bare/--help/--version.
    if ctx.invoked_subcommand:
        from .core import identity_bootstrap as _ib

        _ib.ensure_local_keypair()


# ---------------------------------------------------------------------------
# install / onboard / doctor / offboard
# ---------------------------------------------------------------------------


@cli.command("install", help="Install the murmurent commons into the harnesses this machine uses.")
@click.option("--hooks", is_flag=True, help="Install hook + MCP registrations only (phase 4).")
@click.option(
    "--settings",
    "settings_path",
    type=click.Path(path_type=Path),
    default=None,
    help="Override the settings.json target path (mostly for tests).",
)
@click.option("--no-backup", is_flag=True, help="Skip the .bak copy of settings.json.")
@click.option("--no-launcher", is_flag=True,
              help="Don't create the Murmurent Dashboard icon.")
@click.option("--harness", "harnesses", multiple=True,
              help="Install into this harness (repeatable) and record the choice; "
                   "with none given, into every harness this machine has chosen, "
                   "or has, if none is chosen.")
@click.option("--dry-run", is_flag=True, help="Say what would be written; write nothing.")
@click.option("--all-skills", is_flag=True,
              help="Also link the skills meant to be typed by a person into a harness that cannot keep that guard.")
@click.option("--model-socket", "model_socket", multiple=True,
              help="OpenCode: use the model a lab server offers at this Unix socket (a file on this machine). "
                   "Repeat it for a server that offers each model at its own socket: OpenCode then lists "
                   "every model, and opens with the first socket's.")
@click.option("--model-url", default="",
              help="OpenCode: use the model server at this http:// address on this machine.")
@click.option("--short-rules/--full-rules", "short_rules", default=None,
              help="OpenCode: give the model only the short set of rules a person keeps in "
                   "rules/short/keep.yaml, for a small model that follows a few rules more "
                   "reliably than many; --full-rules gives every rule again. The choice is "
                   "remembered on this machine.")
def install_command(hooks: bool, settings_path: Path | None, no_backup: bool,
                    no_launcher: bool, harnesses: tuple[str, ...], dry_run: bool,
                    all_skills: bool, model_socket: tuple[str, ...], model_url: str,
                    short_rules: bool | None) -> None:
    """Bare ``murmurent install`` is the whole install: wire the commons,
    register the hooks, then re-link every murmurent-ready repo on the machine.
    It used to say "not yet implemented in v1", which left the obvious command
    as a dead end and made a clone plus setup.sh the only way in. ``--hooks``
    still means hooks only, so existing callers and scripts/bootstrap.sh are
    unaffected.

    The third step is what makes an UPGRADE complete rather than half-done.
    Agent, rule and skill text reaches a ready repo by itself, because its
    ``.claude/agents/`` holds symlinks; what does not is a marker whose schema
    moved, or links into a commons that is no longer the installed one. Leaving
    that to a command the user has to know about meant an upgrade silently
    landed everywhere except the repos they actually work in.

    It re-links the roster each repo already chose; it does NOT add agents that
    are new in this release. Adding an agent to a repo changes what that repo
    is, and an install should not make that choice on the user's behalf — the
    readiness notice in ``hooks.context_inject`` tells them a new agent exists,
    and ``repo upgrade --all-agents`` opts in.
    """
    from .commands import harness_cmd as _harness_cmd

    if model_socket and model_url:
        raise click.ClickException("give --model-socket or --model-url, not both")
    if (model_socket or model_url) and "opencode" not in harnesses:
        raise click.ClickException("--model-socket and --model-url go with --harness opencode")
    if short_rules is not None and "opencode" not in harnesses:
        raise click.ClickException("--short-rules and --full-rules go with --harness opencode")
    targets = _harness_cmd.install_targets(list(harnesses), hooks_only=hooks)
    if "claude_code" in targets:
        if not hooks:
            rc = setup_cmd.cmd_setup(show_next_step=False)
            if rc != 0:
                raise SystemExit(rc)
            click.echo()
        if dry_run:
            click.echo("claude_code: would register the hooks and MCP servers (no dry run for Claude Code yet)")
        else:
            install_cmd.cmd_install(hooks=True, settings_path=settings_path, backup=not no_backup)
        if not hooks and not dry_run:
            from .commands import repo_cmd as _repo_cmd
            _repo_cmd.cmd_upgrade(path=None, all_repos=True, add_agents_csv=None,
                                  all_agents=False, quiet=True, marker_only=True)
            if not no_launcher:
                _make_launcher_quietly()
    stopped = []
    for name in targets:
        if name == "claude_code":
            continue
        if not _harness_cmd.install_into(name, dry_run=dry_run, all_skills=all_skills,
                                         model_socket=model_socket, model_url=model_url,
                                         short_rules=short_rules):
            stopped.append(name)
    if stopped:
        raise click.exceptions.Exit(1)


def _make_launcher_quietly() -> None:
    """Create the dashboard icon as the last step of ``murmurent install`` (#156).

    By default rather than on request: an icon nobody knows to ask for was the
    problem. A failure here never fails the install; it says so in one line.
    """
    from .core import launcher as _launcher

    click.echo()
    try:
        res = _launcher.create()
    except OSError as exc:
        click.echo(f"  ! could not create the dashboard icon: {exc}. "
                   "Try again later with: murmurent launcher")
        return
    click.echo(f"  {_launcher.where_to_find(res)}")


@cli.command("launcher",
             help="Create the Murmurent Dashboard icon: an app in Applications on a "
                  "Mac, an applications-menu entry on Linux. Run it again to "
                  "re-create the icon; --remove deletes it.")
@click.option("--remove", is_flag=True, help="Delete the icon.")
@click.option("--local-model", "local_model", is_flag=True,
              help="The other icon: OpenCode with the model on this computer "
                   "(set up with murmurent local-model setup).")
@click.option("--user", "user", default="",
              help="Always open the dashboard as this handle (for a shared demo "
                   "machine). Default: whoever `murmurent init` recorded.")
def launcher_command(remove: bool, local_model: bool, user: str) -> None:
    from .core import launcher as _launcher

    if local_model:
        if remove:
            gone = _launcher.remove_local_model()
            click.echo(f"Removed the icon ({gone.files[0]})." if gone.files else "There was no such icon to remove.")
            if gone.note:
                click.echo(gone.note)
        else:
            click.echo(_launcher.where_to_find_local_model(_launcher.create_local_model()))
        return
    if remove:
        res = _launcher.remove()
        if not res.supported:
            click.echo("There is no dashboard icon on this platform.")
        elif res.files:
            click.echo(f"Removed the dashboard icon ({res.files[0]}).")
        else:
            click.echo("There was no dashboard icon to remove.")
        return
    res = _launcher.create(user=user.lstrip("@"))
    if res.supported:
        click.echo(f"Created {res.location}" + (f" ({res.note})" if res.note else "") + ".")
    click.echo(_launcher.where_to_find(res))


@cli.group("config", help="Settings for this computer.")
def config_group() -> None:
    pass


@config_group.command("repos-root",
                      help="Show or set where this computer keeps its git repositories "
                           "(for example repos, repo or repositories in your home "
                           "folder). Stored in "
                           "~/.murmurent/machine.yaml.")
@click.argument("folder", required=False)
def config_repos_root(folder: str | None) -> None:
    from .core import repo as _repo

    if not folder:
        root, source = _repo.repos_root_and_source()
        click.echo(f"{root}  (from {source})")
        return
    stored = _repo.set_repos_root(folder)
    click.echo(f"Repositories folder set to {stored}.")
    if not stored.is_dir():
        click.echo("  It does not exist yet; it will be created when a repository is first put there.")
    click.echo("  Repositories already elsewhere are not moved.")


@config_group.command("project-layout",
                      help="Show or set where NEW projects go: 'nested' (a project folder "
                           "holding its code, manuscript and seminar repositories; the "
                           "default) or 'flat' (each repository directly in your "
                           "repositories folder). Existing projects are not moved.")
@click.argument("layout", required=False, type=click.Choice(["nested", "flat"]))
def config_project_layout(layout: str | None) -> None:
    from .core import repo as _repo
    from .core import repo_paths as _rp

    if not layout:
        click.echo(_rp.project_layout())
        return
    import yaml
    path = _repo.MACHINE_SETTINGS_FILE
    data = {}
    if path.is_file():
        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
        data = loaded if isinstance(loaded, dict) else {}
    data["project_layout"] = layout
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
    click.echo(f"New projects will be {layout}. Existing projects are not moved "
               "(to move one: murmurent project gather <name>).")


@config_group.command("speak-language",
                      help="Show or set the language agents speak their verdicts in on "
                           "this computer (a Piper language code such as fr_FR; "
                           "'en' goes back to English). Stored as the 'language' "
                           "line of ~/.murmurent/speak. Fetches the language's voice "
                           "when Piper is installed.")
@click.argument("code", required=False)
@click.option("--voice", default="", metavar="NAME",
              help="A Piper voice for every agent in this language, instead of the "
                   "table's. Required for a language the table does not list.")
@click.option("--list", "list_", is_flag=True, help="List the languages with a voice.")
def config_speak_language(code: str | None, voice: str, list_: bool) -> None:
    import shutil
    import subprocess
    from .core import speak as _speak

    table = _speak.languages()
    if list_:
        click.echo("en     English     (one voice per agent)")
        for l in table:
            click.echo(f"{l.code:6} {l.name:11} {l.piper_voice:28} {l.say_voice}")
        return
    if not code:
        lang, chosen = _speak.current()
        if not lang:
            click.echo("English (the default; one voice per agent)")
            return
        known = {l.code: l for l in table}.get(lang)
        name = known.name if known else lang
        v = chosen or (known.piper_voice if known else "no voice set")
        click.echo(f"{name} ({lang}), Piper voice {v}")
        return
    known = {l.code: l for l in table}.get(code)
    if not _speak.is_english(code) and known is None and not voice:
        raise click.ClickException(
            f"{code} is not in the table (murmurent config speak-language --list). "
            "Name a Piper voice for it with --voice; "
            "~/.local/share/uv/tools/piper-tts/bin/python -m piper.download_voices lists them.")
    path = _speak.set_language(code, voice)
    if _speak.is_english(code):
        click.echo(f"Agents speak English again ({path}).")
        return
    chosen = voice or known.piper_voice
    click.echo(f"Agents will write and speak their Aloud line in "
               f"{known.name if known else code}, Piper voice {chosen} ({path}).")
    installer = _speak.hook_script().with_name("install_piper_voices.sh")
    if shutil.which("piper") and installer.is_file():
        click.echo("Fetching the voice if it is not there yet...")
        subprocess.run(["bash", str(installer)], check=False)
    else:
        click.echo(f"Piper is not installed; the Mac's own voice is used. "
                   f"For Piper voices: bash {installer}")
    click.echo("Restart Claude Code for agents already running to pick it up.")


@config_group.command("lookout",
                      help="Show, or turn on or off, the lookout for every repository on "
                           "this computer. Off wins over any repository's own setting. "
                           "Stored in ~/.murmurent/machine.yaml.")
@click.argument("state", required=False, type=click.Choice(["on", "off"]))
def config_lookout(state: str | None) -> None:
    from .core import lookout as _lk

    if not state:
        current = _lk.machine_setting()
        click.echo({True: "on", False: "off"}.get(current,
                   "not set (each repository decides: on in murmurent_dev, "
                   "off elsewhere)"))
        return
    path = _lk.set_machine_setting(state == "on")
    if state == "off":
        click.echo(f"The lookout is off for every repository on this computer ({path}).")
    else:
        click.echo(f"The machine-wide switch is on ({path}); each repository's own "
                   "setting decides (murmurent lookout status).")


@config_group.command("install-guard",
                      help="Show, or turn on or off, the check before an agent installs a "
                           "Python package on this computer (docs/install_guard.md). On "
                           "unless turned off. Stored in ~/.murmurent/machine.yaml.")
@click.argument("state", required=False, type=click.Choice(["on", "off"]))
def config_install_guard(state: str | None) -> None:
    from .core import watch as _watch
    from .hooks import install_guard as _ig

    if not state:
        click.echo("off" if _ig.switched_off() else "on")
        return
    path = _watch.set_machine_switch(_ig.SWITCH, state == "on")
    if state == "off":
        click.echo(f"The check before a package install is off on this computer ({path}).")
    else:
        click.echo(f"The check before a package install is on ({path}): a package an agent "
                   "installs is looked up on PyPI and in OSV first.")


@config_group.command("bookworm-watch",
                      help="Show, or turn on or off, the bookworm's literature watch for "
                           "every repository on this computer. Off wins over any "
                           "repository's own setting. Stored in ~/.murmurent/machine.yaml.")
@click.argument("state", required=False, type=click.Choice(["on", "off"]))
def config_bookworm_watch(state: str | None) -> None:
    from .core import bookworm_watch as _bw

    if not state:
        current = _bw.machine_setting()
        click.echo({True: "on", False: "off"}.get(current,
                   "not set (each repository decides; on unless turned off)"))
        return
    path = _bw.set_machine_setting(state == "on")
    if state == "off":
        click.echo("The bookworm's watch is off for every repository on this computer "
                   f"({path}).")
    else:
        click.echo(f"The machine-wide switch is on ({path}); each repository's own "
                   "setting decides (murmurent bookworm watch status).")


@cli.command("setup", help="Wire the murmurent commons (agents, rules, skills) into ~/.claude/.")
def setup_command() -> None:
    raise SystemExit(setup_cmd.cmd_setup())


@cli.command("onboard", help="One-shot setup for a new member (clone, key, profile, PR).")
@click.argument("group")
@click.option("--profile", required=True, help="Onboarding profile to apply.")
def onboard_cmd(group: str, profile: str) -> None:
    _stub()


@cli.command(
    "doctor",
    help="Check the local install (Python, PATH, commons links, hooks, clone remote, "
         "access to the lab's records repository) "
         "and print the one command that fixes each problem found. Exit 1 if anything failed.",
)
def doctor_cmd() -> None:
    from .commands import doctor_cmd as _doctor
    raise SystemExit(_doctor.cmd_doctor())


@cli.command("offboard", help="PI-only mirror of onboard.")
@click.option("--member", required=True, help="GitHub handle of the departing member.")
def offboard_cmd(member: str) -> None:
    _stub()


# ---------------------------------------------------------------------------
# agent
# ---------------------------------------------------------------------------


@cli.group("agent", help="Manage agent installs from the registry.")
def agent_group() -> None:
    pass


from .commands.agent_eval_cmd import agent_eval as _agent_eval  # noqa: E402
from .commands.agent_eval_cmd import agent_eval_box as _agent_eval_box  # noqa: E402
from .commands.agent_eval_cmd import agent_eval_compare as _agent_eval_compare  # noqa: E402
from .commands.agent_eval_cmd import agent_eval_runs as _agent_eval_runs  # noqa: E402

agent_group.add_command(_agent_eval)
agent_group.add_command(_agent_eval_box)
agent_group.add_command(_agent_eval_compare)
agent_group.add_command(_agent_eval_runs)


@agent_group.command("list", help="List installed agents with linked/forked + drift status.")
def agent_list() -> None:
    """List every agent in ~/.claude/agents/ (linked vs forked, + drift)."""
    from .commands import agent_cmd as _agent_cmd
    _agent_cmd.cmd_list()


@agent_group.command(
    "which",
    help="Show which version of each agent Claude Code will use, and where it "
         "comes from: the centre, your own copy, the project, or a problem such "
         "as a broken link.",
)
@click.option("--repo", "repo", default=None, metavar="PATH",
              help="Describe a session started in this repo (its own "
                   ".claude/agents/ wins). Default: a session outside any repo.")
def agent_which(repo: str | None) -> None:
    """Which definition of each agent is in use, and why (#186)."""
    from .commands import agent_cmd as _agent_cmd
    _agent_cmd.cmd_which(repo)


@agent_group.command(
    "new",
    help="Create your OWN (net-new) personal agent — kept in your vault (backed "
         "up to your GitHub on `murmurent vault sync`) and loaded by Claude Code. "
         "Not part of the commons, so it stays in your village only.",
)
@click.argument("name")
@click.option("--description", "-d", default="", help="One-line description of what it does.")
@click.option("--model", default=None, metavar="MODEL",
              help="Model this agent uses: fable, opus, sonnet or haiku, or a model's full "
                   "name such as claude-opus-5-5 (default: inherit).")
@click.option("--tool", "tools", multiple=True, help="A tool the agent may use (repeatable).")
def agent_new(name: str, description: str, model: str | None, tools: tuple[str, ...]) -> None:
    from .commands import agent_cmd as _agent_cmd
    _agent_cmd.cmd_new(name, description=description, model=model, tools=list(tools))


@agent_group.command(
    "fork",
    help="Replace an agent's commons symlink with a personal copy that survives "
         "commons upgrades. Records provenance for drift detection.",
)
@click.argument("name")
@click.option("--force", is_flag=True,
              help="Overwrite an existing real file / re-snapshot from the current commons.")
@click.option("--project", default="", metavar="PROJECT",
              help="Make your own version for this project only, kept in your vault "
                   "(#186). Without it, your version applies to all your projects.")
def agent_fork(name: str, force: bool, project: str) -> None:
    from .commands import agent_cmd as _agent_cmd
    if project:
        _agent_cmd.cmd_fork_for_project(name, project)
    else:
        _agent_cmd.cmd_fork(name, force=force)


@agent_group.command(
    "sync",
    help="Install the version of each agent that should win: the lab's into your "
         "agents folder (unless you have your own), and the project's or your "
         "per-project versions into a repo. Also applies agents switched off "
         "there. Default: the repo in the current folder.",
)
@click.option("--repo", default=None, metavar="PATH", help="This repo.")
@click.option("--all", "all_repos", is_flag=True, help="Every project repo on this machine.")
def agent_sync(repo: str | None, all_repos: bool) -> None:
    from .commands import agent_cmd as _agent_cmd
    _agent_cmd.cmd_sync(repo, all_repos)


@agent_group.command("off", help="Switch an agent off for you in one project.")
@click.argument("name")
@click.option("--project", required=True, metavar="PROJECT")
def agent_off(name: str, project: str) -> None:
    from .commands import agent_cmd as _agent_cmd
    _agent_cmd.cmd_switch(name, project, off=True)


@agent_group.command("on", help="Switch an agent back on for you in one project.")
@click.argument("name")
@click.option("--project", required=True, metavar="PROJECT")
def agent_on(name: str, project: str) -> None:
    from .commands import agent_cmd as _agent_cmd
    _agent_cmd.cmd_switch(name, project, off=False)


@agent_group.command(
    "share",
    help="Share the version of an agent you use now: with the whole lab (--lab, "
         "PI only; members' own versions still win), or with a project team "
         "(--repo, copied into the repo for you to commit).",
)
@click.argument("name")
@click.option("--lab", "to_lab", is_flag=True, help="Make it the lab's version.")
@click.option("--repo", default=None, metavar="PATH", help="Make it this repo's project version.")
def agent_share(name: str, to_lab: bool, repo: str | None) -> None:
    from .commands import agent_cmd as _agent_cmd
    _agent_cmd.cmd_share(name, to_lab, repo)


@agent_group.command(
    "drift",
    help="Merge indicator: compare each fork against the current commons agent "
         "and report which have upstream and/or local changes.",
)
@click.argument("name", required=False)
def agent_drift(name: str | None) -> None:
    from .commands import agent_cmd as _agent_cmd
    _agent_cmd.cmd_drift(name)


@agent_group.command("unfork", help="Restore the commons symlink, dropping the personal copy.")
@click.argument("name")
@click.option("--force", is_flag=True, help="Skip the confirmation prompt.")
def agent_unfork(name: str, force: bool) -> None:
    from .commands import agent_cmd as _agent_cmd
    _agent_cmd.cmd_unfork(name, force=force)


@agent_group.command(
    "relink",
    help="Re-link your vault's personal agents (symlinks) + forks (hardlinks) "
         "into ~/.claude/agents — run after a vault pull on another machine. "
         "Also migrates a legacy ~/.murmurent/agent_forks/ into the vault once.",
)
def agent_relink() -> None:
    from .commands import agent_cmd as _agent_cmd
    _agent_cmd.cmd_relink()


# ---------------------------------------------------------------------------
# preference
# ---------------------------------------------------------------------------


@cli.group("preference", help="Manage personal preference profile.")
def preference_group() -> None:
    pass


@preference_group.command("show", help="Print the effective preferences profile.")
def preference_show() -> None:
    _stub()


@preference_group.command("set", help="Set a preference field.")
@click.argument("field")
@click.argument("value")
def preference_set(field: str, value: str) -> None:
    _stub()


@preference_group.command("unset", help="Remove a preference field.")
@click.argument("field")
def preference_unset(field: str) -> None:
    _stub()


@preference_group.command("validate", help="Validate the profile against vocabularies.")
def preference_validate() -> None:
    _stub()


# ---------------------------------------------------------------------------
# host
# ---------------------------------------------------------------------------


@cli.group("host", help="Manage remote install targets (laptops, lab-server, …).")
def host_group() -> None:
    """Hosts are registered in ~/.murmurent/hosts.yaml; ``local`` is built-in."""


@host_group.command("list", help="Print every registered host.")
def host_list_cmd() -> None:
    from .commands import host_cmd as _host_cmd
    raise SystemExit(_host_cmd.cmd_list())


@host_group.command("add", help="Register a new SSH host as an install target.")
@click.argument("name")
@click.option(
    "--ssh-host",
    required=True,
    help="Alias in ~/.ssh/config (e.g. 'lab-server'). Omit to register a local host.",
)
@click.option("--remote-user", default="", help="Username on the remote host.")
@click.option("--project-root", default=_DEFAULT_REMOTE_PROJECT_ROOT, show_default=True,
              help="Where projects live on the remote host (first repo location).")
@click.option("--scan-dir", "scan_dirs", multiple=True,
              help="Repo location to scan on the host (repeatable). "
                   "$HOME-relative or absolute.")
@click.option("--lab-vm-root", default="", hidden=True,
              help="DEPRECATED (#80): ignored — configure on the machine's own dashboard.")
@click.option("--vault-root", default="", hidden=True,
              help="DEPRECATED (#80): ignored — configure on the machine's own dashboard.")
@click.option("--mount-point", default="",
              help="Optional SSHFS mount point on the laptop (for Obsidian).")
@click.option("--description", default="", help="Free-form note for `host list`.")
def host_add_cmd(
    name: str, ssh_host: str, remote_user: str,
    project_root: str, scan_dirs: tuple[str, ...], lab_vm_root: str, vault_root: str,
    mount_point: str, description: str,
) -> None:
    from .commands import host_cmd as _host_cmd
    raise SystemExit(_host_cmd.cmd_add(
        name=name, ssh_host=ssh_host, remote_user=remote_user,
        project_root=project_root, scan_dirs=scan_dirs,
        lab_vm_root=lab_vm_root, vault_root=vault_root,
        mount_point=mount_point, description=description,
    ))


@host_group.command("remove", help="Drop a host from the registry. 'local' cannot be removed.")
@click.argument("name")
def host_remove_cmd(name: str) -> None:
    from .commands import host_cmd as _host_cmd
    raise SystemExit(_host_cmd.cmd_remove(name))


@host_group.command("test", help="Probe SSH + murmurent + lab_vm + gh on a registered host.")
@click.argument("name")
def host_test_cmd(name: str) -> None:
    from .commands import host_cmd as _host_cmd
    raise SystemExit(_host_cmd.cmd_test(name))


# ---------------------------------------------------------------------------
# repo — terminal twin of the dashboard's Repos panel
# ---------------------------------------------------------------------------


@cli.group("repo", help="Cross-machine repo inventory: list, adoption status, adopt.")
def repo_group() -> None:
    pass


@repo_group.command(
    "list",
    help="List every git clone on every registered machine (local included) "
         "with its adoption verdict.",
)
@click.option("--host", "host_name", default=None,
              help="Limit to one registered host (see `murmurent host list`).")
def repo_list_cmd(host_name: str | None) -> None:
    from .commands import repo_cmd as _repo_cmd
    raise SystemExit(_repo_cmd.cmd_list(host_name))


@repo_group.command(
    "status",
    help="Is this repo murmurent-ready? TARGET is a path (checked directly) "
         "or a repo name (searched on every registered machine). "
         "Exit 0 = ready, 1 = not ready, 2 = not found.",
)
@click.argument("target")
@click.option("--host", "host_name", default=None,
              help="Check on this registered host (default: local for paths, "
                   "all hosts for names).")
def repo_status_cmd(target: str, host_name: str | None) -> None:
    from .commands import repo_cmd as _repo_cmd
    raise SystemExit(_repo_cmd.cmd_status(target, host_name))


@repo_group.command(
    "adopt",
    help="Make an existing clone murmurent-READY (readiness marker, commons "
         "agent symlinks and a CLAUDE.md stub). The same as the dashboard Repos "
         "panel's ↑ adopt button. Every repository belongs to a project: when "
         "no project lists this one, a one-repository project is recorded for "
         "it. An existing project is never changed.",
)
@click.argument("path")
@click.option("--lab", default=None,
              help="Owning lab slug (default: this machine's lab).")
@click.option("--all-agents", is_flag=True,
              help="Link every commons agent, adding to an existing pick. A "
                   "repository with no marker yet gets every agent anyway, as "
                   "the dashboard does.")
@click.option("--agents", "agents_csv", default=None,
              help="Comma-separated agents to link instead of all of them, or "
                   "'none' to link nothing. The links stay on this machine "
                   "(listed in .gitignore).")
@click.option("--host", "host_name", default="local", show_default=True,
              help="'local' or a registered SSH host; remote adopts bootstrap "
                   "over one batched SSH session.")
@click.option("--commit/--no-commit", default=True,
              help="Commit the marker and CLAUDE.md stub so every clone is ready "
                   "(default: yes).")
def repo_adopt_cmd(path: str, lab: str | None, agents_csv: str | None,
                   all_agents: bool,
                   host_name: str, commit: bool) -> None:
    from .commands import repo_cmd as _repo_cmd
    raise SystemExit(_repo_cmd.cmd_adopt(
        path=path, lab=lab, agents_csv=agents_csv, host_name=host_name,
        all_agents=all_agents, commit=commit))


@repo_group.command(
    "upgrade",
    help="Bring a murmurent-ready repo up to the CURRENT murmurent release: "
         "stamp the readiness marker on a legacy CHARTER.md bootstrap "
         "(preserving the CHARTER.md), migrate the marker schema, re-link "
         "commons agents, and re-stamp bootstrap_version. Agent CONTENT "
         "updates never need this — the symlinks track the commons clone "
         "automatically.",
)
@click.argument("path", required=False)
@click.option("--all", "all_repos", is_flag=True,
              help="Upgrade every murmurent-ready repo in your repositories folder.")
@click.option("--add-agents", "add_agents_csv", default=None,
              help="Comma-separated commons agents to ADD to the repo's links.")
@click.option("--all-agents", is_flag=True,
              help="Pin every commons agent to this repo (new releases included). "
                   "Rarely needed: every agent already works in every folder.")
def repo_upgrade_cmd(path: str | None, all_repos: bool,
                     add_agents_csv: str | None, all_agents: bool) -> None:
    from .commands import repo_cmd as _repo_cmd
    raise SystemExit(_repo_cmd.cmd_upgrade(
        path=path, all_repos=all_repos, add_agents_csv=add_agents_csv,
        all_agents=all_agents))


@repo_group.group("private", help="Keep a repo out of the inventory entirely — "
                                  "your own work, not the lab's.")
def repo_private_group() -> None:
    pass


@repo_private_group.command(
    "list",
    help="Show this machine's private repos.",
)
def repo_private_list_cmd() -> None:
    from .commands import repo_cmd as _repo_cmd
    raise SystemExit(_repo_cmd.cmd_private_list())


@repo_private_group.command(
    "add",
    help="Mark PATTERN private: never scanned, never listed in the dashboard, "
         "never published. PATTERN is a repo name (cmwim_website) or a glob "
         "over paths (~/personal/*). The clone itself is not touched.",
)
@click.argument("pattern")
def repo_private_add_cmd(pattern: str) -> None:
    from .commands import repo_cmd as _repo_cmd
    raise SystemExit(_repo_cmd.cmd_private_add(pattern))


@repo_private_group.command(
    "remove",
    help="Un-mark PATTERN, so the repo is inventoried again.",
)
@click.argument("pattern")
def repo_private_remove_cmd(pattern: str) -> None:
    from .commands import repo_cmd as _repo_cmd
    raise SystemExit(_repo_cmd.cmd_private_remove(pattern))


# ---------------------------------------------------------------------------
# group
# ---------------------------------------------------------------------------


@cli.group("group", help="Manage group memberships.")
def group_group() -> None:
    pass


@group_group.command("list", help="List groups visible from your identity.")
def group_list() -> None:
    _stub()


@group_group.command("join", help="Request membership in a group.")
@click.argument("group")
def group_join(group: str) -> None:
    _stub()


@group_group.command("leave", help="Remove yourself from a group.")
@click.argument("group")
def group_leave(group: str) -> None:
    _stub()


# ---------------------------------------------------------------------------
# role
# ---------------------------------------------------------------------------


@cli.group("role", help="Manage group-level roles.")
def role_group() -> None:
    pass


@role_group.command("list", help="List roles and current operators.")
@click.option("--group", "group_name", default=None)
def role_list(group_name: str | None) -> None:
    _stub()


@role_group.command("describe", help="Print a role's charter and operators.")
@click.argument("role")
def role_describe(role: str) -> None:
    _stub()


@role_group.command("assign", help="(PI) Open a role-transition issue.")
@click.argument("role")
@click.argument("member")
def role_assign(role: str, member: str) -> None:
    _stub()


@role_group.command("revoke", help="(PI) Open a revoke issue.")
@click.argument("role")
@click.argument("member")
def role_revoke(role: str, member: str) -> None:
    _stub()


@role_group.command("transfer", help="(PI) Open a transfer issue.")
@click.argument("role")
@click.argument("from_member", metavar="FROM")
@click.argument("to_member", metavar="TO")
def role_transfer(role: str, from_member: str, to_member: str) -> None:
    _stub()


@role_group.command("ack", help="Acknowledge a proposed role assignment.")
@click.argument("issue")
def role_ack(issue: str) -> None:
    _stub()


# ---------------------------------------------------------------------------
# project
# ---------------------------------------------------------------------------


@cli.group("project", help="Manage projects.")
def project_group() -> None:
    pass


@project_group.command("list", help="List projects you are a member of.")
def project_list() -> None:
    project_cmd.cmd_list()


@project_group.command("describe", help="Print charter, MEMBERS, status.")
@click.argument("name")
def project_describe(name: str) -> None:
    project_cmd.cmd_describe(name)


@project_group.command("status",
                       help="Show one project: its repositories, its data folders, what it "
                            "reads without owning, its keep-until date, when it was last "
                            "used, and whether it is active, quiet or dormant. NAME defaults "
                            "to the project of the repository you are in.")
@click.argument("name", required=False)
def project_status(name: str | None) -> None:
    raise SystemExit(project_cmd.cmd_status(name))


@project_group.command("set",
                       help="Set a project's data folders, the folders or repositories it "
                            "reads without owning, and its keep-until date (YYYY-MM-DD). "
                            "Each option replaces that list; --clear empties it. The PI or "
                            "project lead runs this; it commits and pushes the record.")
@click.argument("name")
@click.option("--data-folder", "data_folders", multiple=True, metavar="FOLDER",
              help="A folder the project owns, in full or relative to the data root "
                   "(append_only/x). Repeat for several.")
@click.option("--reads-from", "reads_from", multiple=True, metavar="FOLDER_OR_REPO",
              help="A folder or repository the project reads but does not own. Repeat for several.")
@click.option("--retain-until", "retain_until", default=None, metavar="YYYY-MM-DD",
              help="Nothing may be suggested for deletion before this date; empty clears it.")
@click.option("--clear", "clear", multiple=True,
              type=click.Choice(["data-folders", "reads-from"]),
              help="Empty a list (back to the default data folders, or nothing read).")
def project_set(name: str, data_folders: tuple, reads_from: tuple,
                retain_until: str | None, clear: tuple) -> None:
    raise SystemExit(project_cmd.cmd_set(name, data_folders=data_folders,
                                         reads_from=reads_from, retain_until=retain_until,
                                         clear=clear))


@project_group.command("migrate",
                       help="List every repository and data folder that no project claims, "
                            "and propose project records for them (x, x_manuscript and "
                            "x_seminar become one project x). Writes nothing unless you add "
                            "--apply and confirm. Never moves, renames or deletes anything.")
@click.option("--apply", "apply_records", is_flag=True,
              help="Write the proposed project records, after asking.")
@click.option("--yes", is_flag=True, help="With --apply, write without asking (for scripts).")
def project_migrate(apply_records: bool, yes: bool) -> None:
    raise SystemExit(project_cmd.cmd_migrate(apply=apply_records, yes=yes))


@project_group.command("new", help="Create a new project.")
@click.argument("name")
@click.option("--charter", "charter_path", default=None, type=click.Path())
@click.option("--members", "members_list", required=True, help="Comma-separated handles.")
@click.option(
    "--sensitivity",
    type=SensitivityChoice(),
    default=None,
)
@click.option("--lead", default=None, help="Project lead handle (defaults to first member).")
@click.option("--description", default=None, help="One-paragraph charter body.")
# Accepted and ignored, so an older computer that still sends it over SSH
# (``project new --host``) does not fail against a newer one.
@click.option("--choreography", "_legacy_choreography", default=None, hidden=True)
@click.option("--reb-number", "reb_number", default=None)
@click.option("--reb-expires", "reb_expires", default=None)
@click.option("--data-residency", "data_residency", default=None)
@click.option("--skip-github", is_flag=True, help="Skip the gh repo create + push step.")
@click.option(
    "--host",
    "host_name",
    default="local",
    show_default=True,
    help="Install target. 'local' = this laptop; any other registered host (see "
         "`murmurent host list`) scaffolds the project on that machine over SSH "
         "and leaves a remote-pointer placeholder in your repositories folder.",
)
def project_new(
    name: str,
    charter_path: str | None,
    members_list: str,
    sensitivity: str | None,
    lead: str | None,
    description: str | None,
    _legacy_choreography: str | None,
    reb_number: str | None,
    reb_expires: str | None,
    data_residency: str | None,
    skip_github: bool,
    host_name: str,
) -> None:
    if host_name and host_name != "local":
        if charter_path is not None:
            raise click.ClickException(
                "--charter is not yet supported with --host; pass --description instead."
            )
        project_cmd.cmd_new_remote(
            name,
            host_name=host_name,
            members_csv=members_list,
            description=description,
            sensitivity=sensitivity,
            reb_number=reb_number,
            reb_expires=reb_expires,
            data_residency=data_residency,
            lead=lead,
            skip_github=skip_github,
        )
        return
    project_cmd.cmd_new(
        name,
        charter_path=charter_path,
        members_csv=members_list,
        description=description,
        sensitivity=sensitivity,
        reb_number=reb_number,
        reb_expires=reb_expires,
        data_residency=data_residency,
        lead=lead,
        skip_github=skip_github,
    )


@project_group.command("members", help="Print the MEMBERS file for a project.")
@click.argument("name")
def project_members(name: str) -> None:
    project_cmd.cmd_members(name)


@project_group.command("admit", help="(PI) Add a member to a project.")
@click.argument("name")
@click.argument("member")
def project_admit(name: str, member: str) -> None:
    project_cmd.cmd_admit(name, member)


@project_group.command("release", help="(PI) Remove a member from a project.")
@click.argument("name")
@click.argument("member")
def project_release(name: str, member: str) -> None:
    _stub()


@project_group.command("pause", help="(PI) Mark a project inactive.")
@click.argument("name")
def project_pause(name: str) -> None:
    _stub()


@project_group.command("resume", help="(PI) Mark a project active.")
@click.argument("name")
def project_resume(name: str) -> None:
    _stub()


@project_group.command("end", help="(PI) Terminal event for a project.")
@click.argument("name")
@click.option("--reason", required=True)
def project_end(name: str, reason: str) -> None:
    _stub()


@project_group.command("gather",
                       help="Move a project's repositories (code, manuscript, seminar, ...) "
                            "into one project folder in your repositories folder. Shows the "
                            "plan; moves nothing without --yes. This computer only.")
@click.argument("name")
@click.option("--yes", is_flag=True, help="Carry out the plan shown.")
def project_gather(name: str, yes: bool) -> None:
    from .core import project_gather as _pg

    try:
        plan = _pg.plan(name)
    except _pg.GatherError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"Project folder: {plan.folder}")
    for move in plan.moves:
        click.echo(f"  move  {move.source}  ->  {move.target}")
    for repo_name in plan.already_inside:
        click.echo(f"  ok    {repo_name} is already inside")
    for repo_name in plan.not_found:
        click.echo(f"  skip  {repo_name} is not on this computer")
    if plan.to_fix_by_hand:
        click.echo("\nAfter the move, fix these by hand (murmurent cannot update them):")
        for note in dict.fromkeys(plan.to_fix_by_hand):
            click.echo(f"  - {note}")
    if not plan.moves:
        click.echo("\nNothing to move.")
        return
    if not yes:
        click.echo("\nNothing was moved. Run again with --yes to move these folders.")
        return
    try:
        for line in _pg.apply(plan):
            click.echo(f"moved {line}")
    except (_pg.GatherError, OSError) as exc:
        raise click.ClickException(f"stopped: {exc}") from exc
    click.echo("Done. Other members' copies are not affected; murmurent finds each copy on its own machine.")


@project_group.command("archive", help="(PI) Archive a project repo + data.")
@click.argument("name")
def project_archive(name: str) -> None:
    _stub()


@project_group.command("sensitivity", help="Read or change a project's sensitivity tier.")
@click.argument("name")
@click.option(
    "--set",
    "set_value",
    type=SensitivityChoice(),
    default=None,
)
def project_sensitivity(name: str, set_value: str | None) -> None:
    project_cmd.cmd_sensitivity(name, set_value)


@project_group.command("backfill",
                       help="Mirror existing CHARTER code-projects into the "
                            "cert-project registry (the authoritative model). "
                            "Idempotent; run once to migrate.")
def project_backfill() -> None:
    from .core import cert_projects as _cp
    try:
        names = _cp.backfill_from_charter()
    except _cp.CertProjectError as exc:
        raise click.ClickException(str(exc)) from exc
    if not names:
        click.echo(f"No CHARTER projects found under {_repos_display()} to backfill.")
        return
    click.echo(f"✓ backfilled {len(names)} project(s) into the cert-project "
               f"registry: {', '.join(sorted(names))}")


@project_group.command("migrate-charters",
                       help="One-shot: backfill every CHARTER.md in your repositories folder into the "
                            "cert-project registry, then delete the CHARTER files "
                            "whose migration is verified. --keep skips deletion.")
@click.option("--keep", is_flag=True, default=False,
              help="Backfill + verify but leave CHARTER files on disk.")
def project_migrate_charters(keep: bool) -> None:
    from .core import cert_projects as _cp
    try:
        out = _cp.migrate_charters(delete=not keep)
    except _cp.CertProjectError as exc:
        raise click.ClickException(str(exc)) from exc
    if not out["migrated"]:
        click.echo(f"No CHARTER projects found under {_repos_display()} to migrate.")
        return
    click.echo(f"✓ migrated {len(out['migrated'])} project(s) into the "
               f"cert-project registry: {', '.join(sorted(out['migrated']))}")
    if out["deleted"]:
        click.echo(f"✓ deleted {len(out['deleted'])} CHARTER file(s): "
                   f"{', '.join(sorted(out['deleted']))}")
    elif keep:
        click.echo("  (--keep) CHARTER files left on disk.")
    for name, reason in out["skipped"]:
        click.echo(f"  ! {name}: kept CHARTER — {reason}")


@project_group.command("provision-slack",
                       help="(PI) Create the cert-project's private Slack channel "
                            "and invite its certified members. Idempotent; needs a "
                            "Slack bot token.")
@click.argument("name")
def project_provision_slack(name: str) -> None:
    from .core import cert_provision as _cprov
    try:
        out = _cprov.provision_slack(name)
    except _cprov.CertProvisionError as exc:
        raise click.ClickException(str(exc)) from exc
    if not out["ok"]:
        raise click.ClickException(
            f"could not create channel ({out.get('error')}): {out.get('detail')}")
    verb = "created + " if out["created"] else "reused; "
    click.echo(f"✓ channel {verb}synced ({out['channel_id']}).")
    if out["invited"]:
        click.echo(f"  invited: {', '.join(out['invited'])}")
    if out["already_in"]:
        click.echo(f"  already in: {', '.join(out['already_in'])}")
    for u in out["unresolved"]:
        click.echo(f"  ! {u.get('handle')}: {u.get('reason')}")
    # Inter-group: bring outside-group members in as single-channel guests in the
    # LEAD's workspace. Free plan / no admin token → surface the invite link and
    # mark them "invite pending — ad hoc" (never an error).
    try:
        g = _cprov.invite_outside_members(name)
    except _cprov.CertProvisionError:
        g = None
    if g and (g["invited_guests"] or g["pending"]):
        click.echo(f"  workspace: {g['workspace']}")
        for gi in g["invited_guests"]:
            click.echo(f"  ✓ guest invited: {gi['handle']} ({gi['email']})")
        for p in g["pending"]:
            link = f" — {p['invite_link']}" if p.get("invite_link") else ""
            click.echo(f"  ⏳ {p['handle']}: {p['status']}{link} [{p['detail']}]")


@project_group.command("rename-slack",
                       help="(PI) Rename the cert-project's Slack channel. With no "
                            "--to, renames it to the standard proj-<project> name.")
@click.argument("name")
@click.option("--to", "new_name", default="",
              help="The new channel name. Default: proj-<project>.")
def project_rename_slack(name: str, new_name: str) -> None:
    from .core import cert_provision as _cprov
    try:
        out = _cprov.rename_slack(name, new_name or None)
    except _cprov.CertProvisionError as exc:
        raise click.ClickException(str(exc)) from exc
    if not out["ok"]:
        hint = ""
        if out["detail"] in ("not_in_channel", "channel_not_found"):
            hint = " The bot must be in the channel; invite it once, then retry."
        elif out["detail"] == "missing_scope":
            hint = " Add the channels:manage and groups:write scopes to the bot."
        elif out["detail"] == "name_taken":
            hint = " Another channel already has that name; pick one with --to."
        raise click.ClickException(
            f"could not rename the channel ({out['detail']}).{hint}")
    click.echo(f"✓ channel renamed to #{out['name']} ({out['channel_id']}).")


@project_group.command("provision-github",
                       help="(PI) Give the project's certified members collaborator "
                            "access on every GitHub repository the project lists. "
                            "Idempotent; needs the gh CLI. --create makes a private "
                            "<org>/<name> repository first, for a project that has "
                            "no repository yet.")
@click.argument("name")
@click.option("--org", default="", help="GitHub org for --create (default: lab.md github_org).")
@click.option("--create", is_flag=True,
              help="Create <org>/<name> when the project lists no GitHub repository.")
def project_provision_github(name: str, org: str, create: bool) -> None:
    from .core import cert_provision as _cprov
    try:
        out = _cprov.provision_github(name, org=org or None, create=create)
    except _cprov.CertProvisionError as exc:
        raise click.ClickException(str(exc)) from exc
    if not out["ok"]:
        raise click.ClickException(
            f"could not grant access ({out.get('error')}): {out.get('detail')}")
    click.echo(f"✓ access granted on: {', '.join(out['repos'])}")
    for c in out["collaborators"]:
        mark = {"ok": "✓", "fail": "!", "no_github": "·"}.get(c.get("status"), "·")
        who = c.get("login") or c.get("handle")
        where = f" on {c['repo']}" if c.get("repo") else ""
        click.echo(f"  {mark} {c.get('handle')} → {who}{where}: {c.get('detail', c.get('status'))}")


@project_group.command("invite-guests",
                       help="(PI) Invite a cross-group project's OUTSIDE-group "
                            "members into its channel as single-channel guests in "
                            "the lead's workspace. Where guests aren't supported "
                            "(free plan / no admin token), surfaces the invite "
                            "link and marks them 'invite pending — ad hoc'.")
@click.argument("name")
def project_invite_guests(name: str) -> None:
    from .core import cert_provision as _cprov
    try:
        out = _cprov.invite_outside_members(name)
    except _cprov.CertProvisionError as exc:
        raise click.ClickException(str(exc)) from exc
    if out.get("error") == "not_provisioned":
        click.echo("  (no channel provisioned yet — run provision-slack first)")
    if not (out["invited_guests"] or out["pending"]):
        click.echo(f"project {name} — no outside-group members to invite.")
        return
    click.echo(f"project {name} — outside members (workspace: {out['workspace']})")
    for gi in out["invited_guests"]:
        click.echo(f"  ✓ guest invited: {gi['handle']} ({gi['email']})")
    for p in out["pending"]:
        link = f" — {p['invite_link']}" if p.get("invite_link") else ""
        click.echo(f"  ⏳ {p['handle']}: {p['status']}{link} [{p['detail']}]")


@project_group.command("reconcile",
                       help="(PI) Compare a cert-project's Slack channel + GitHub "
                            "repo membership with its certified members and report "
                            "the drift; --apply invites the missing and removes the "
                            "extras. Nobody is removed while a member's Slack "
                            "account is unresolved.")
@click.argument("name")
@click.option("--apply", "apply_changes", is_flag=True,
              help="Make the changes. Without it the drift is only reported.")
@click.option("--check", is_flag=True, hidden=True, help="(the default) report only.")
def project_reconcile(name: str, apply_changes: bool, check: bool) -> None:
    from .core import cert_provision as _cprov
    from .core import project_members as _pm
    apply = bool(apply_changes) and not check
    try:
        s = _cprov.reconcile_slack(name, apply=apply)
        g = _cprov.reconcile_github(name, apply=apply)
    except _cprov.CertProvisionError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"project {name} — {'reconcile' if apply else 'check (no changes; add --apply to make them)'}")
    # Cards a lead removed on a machine that could not sign the revocation
    # list (#255): the PI's machine finishes them here.
    from .core import cert_projects as _cp
    rec = _cp.get(name)
    if rec is not None and rec.pending_revocations:
        if apply:
            r = _pm.apply_pending_revocations(name)
            if r["applied"]:
                click.echo(f"  cards:  revoked {len(r['applied'])} card(s) a lead removed: "
                           + ", ".join(str(x.get("handle")) for x in r["applied"]))
            if r["pending"]:
                click.echo(f"  cards:  {len(r['pending'])} removal(s) still await the PI's "
                           f"machine ({r['detail']})")
        else:
            click.echo(f"  cards:  {len(rec.pending_revocations)} card(s) removed by a lead "
                       "await revocation; --apply on the PI's machine revokes them")
    if s.get("error") == "not_provisioned":
        click.echo("  slack:  (no channel provisioned)")
    else:
        click.echo(f"  slack:  {'in sync' if s['in_sync'] else 'drift'}"
                   f" — +{len(s['to_invite'])} invite, -{len(s.get('extras', s['to_kick']))} remove"
                   + (f", {len(s['unresolved'])} unresolved" if s['unresolved'] else ""))
        if s.get("kick_blocked"):
            click.echo(f"          {s['kick_blocked']}")
        if apply and s.get("invited"):
            click.echo(f"          invited: {', '.join(s['invited'])}")
        for f in s.get("invite_failed") or []:
            click.echo(f"          ! {f.get('handle')}: {f.get('reason')}")
    if g.get("error") == "not_provisioned":
        click.echo("  github: (the project lists no GitHub repository)")
    else:
        click.echo(f"  github: {'in sync' if g['in_sync'] else 'drift'}"
                   f": +{len(g['to_add'])} add, -{len(g['to_remove'])} remove"
                   f" across {len(g['repos'])} repositor{'y' if len(g['repos']) == 1 else 'ies'}")
        for row in g.get("per_repo") or []:
            if not row["in_sync"]:
                click.echo(f"          {row['repo']}: +{', '.join(row['to_add']) or '-'}"
                           f"  -{', '.join(row['to_remove']) or '-'}")
    for prob in list(s.get("invite_failed") and [] or []) + list(g.get("problems") or []):
        click.echo(f"  ! {prob}")


@project_group.command("workspace-check",
                       help="(PI) Report which of a cert-project's certified "
                            "members are in the Slack workspace (so you know who "
                            "still needs the workspace invite link).")
@click.argument("name")
def project_workspace_check(name: str) -> None:
    from .core import cert_provision as _cprov
    try:
        out = _cprov.workspace_check(name)
    except _cprov.CertProvisionError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"project {name} — Slack workspace membership")
    for r in out["in_workspace"]:
        click.echo(f"  ✓ {r['handle']} ({r['email']}) in workspace")
    for r in out["missing"]:
        click.echo(f"  ✗ {r['handle']} ({r['email']}) NOT in workspace — send the invite link")
    for h in out["no_email"]:
        click.echo(f"  · {h}: no email on roster — can't check")


@project_group.command("push",
                       help="Commit + push EVERY repo of a project in one go "
                            "(intra-group). Runs the /murmurent-push pre-flight "
                            "per repo (governed-data paths, secret-shaped names, "
                            "staged-content secret scan, large files); a repo that "
                            "fails is blocked, the rest proceed. Plain-language "
                            "summary + one Slack note to the project channel.")
@click.option("--project", "project", default="", help="Project name (default: "
              "the project repo you're in).")
@click.option("--message", "-m", "message", default=None,
              help="Shared commit message for every repo (default: an "
                   "autogenerated per-repo message).")
@click.option("--detail", is_flag=True, default=False,
              help="Show the git-level detail under each repo line.")
def project_push(project: str, message: str | None, detail: bool) -> None:
    from .commands import project_push_cmd
    code = project_push_cmd.cmd_project_push(project or None, message=message,
                                             detail=detail)
    raise SystemExit(code)


@project_group.command("channel",
                       help="Print the Slack channel id for a project (the repo "
                            "you're in by default). Used by /murmurent-push to post "
                            "the release note to the project's own channel.")
@click.option("--project", "project", default="", help="Project name (default: "
              "the project repo you're in).")
def project_channel(project: str) -> None:
    from .core import cert_projects as _cp
    from .core import slack_routing as _sr
    if not project:
        route = _sr.resolve_route()
        if route.ok and route.source == "project":
            # A repository in several projects has several channels (#253):
            # one per line.
            for one in route.all:
                click.echo(one.channel_id)
            return
    name = project or _cp.project_name_for_cwd()
    if not name:
        raise click.ClickException(
            "not inside a project repo (no .murmurent.yaml found); pass --project")
    if _cp.get(name) is None:
        raise click.ClickException(
            f"no cert-project registered for {name!r} — run `murmurent project "
            f"backfill` or create it")
    channel = _cp.slack_channel_for(name)
    if not channel:
        raise click.ClickException(
            f"project {name!r} has no Slack channel yet — run `murmurent project "
            f"provision-slack {name}`")
    click.echo(channel)


@project_group.command("note",
                       help="Post a short note (a release note after a push, say) "
                            "to the Slack channel this repository's notes belong "
                            "in: the project's channel, else the lab's. Prints "
                            "where it went, or why it was not posted. Never "
                            "guesses a channel.")
@click.argument("text")
@click.option("--project", "project", default="",
              help="Project name (default: the project this repository belongs to).")
@click.option("--dry-run", is_flag=True, help="Show the destination; post nothing.")
def project_note(text: str, project: str, dry_run: bool) -> None:
    from .core import slack_routing as _sr
    if dry_run:
        route = _sr.resolve_route(project=project or None)
        click.echo(route.describe())
        raise SystemExit(0 if route.ok else 1)
    ok, route, detail = _sr.post_note(text, project=project or None)
    click.echo(detail)
    raise SystemExit(0 if ok else 1)


@project_group.command("add-repo",
                       help="List one more repository on a project's record: a folder on "
                            "this machine, or a repository name. A repository may be in "
                            "several projects; a note about it then goes to each project's "
                            "channel, and its data stays with the project that listed it "
                            "first unless --home moves it here. The PI or project lead "
                            "runs this; it commits and pushes the record.")
@click.argument("name")
@click.argument("repo")
@click.option("--role", default="code", show_default=True,
              help="code, manuscript, seminar, data or infra.")
@click.option("--home", is_flag=True,
              help="Make this project the home of the repository's data folders.")
@click.option("--create-remote", is_flag=True,
              help="For a clone with no GitHub remote: create a private <org>/<repo> "
                   "(org from lab.md), push, record the remote and grant every member "
                   "access. Needs the gh CLI.")
def project_add_repo(name: str, repo: str, role: str, home: bool, create_remote: bool) -> None:
    raise SystemExit(project_cmd.cmd_add_repo(name, repo, role=role, home=home,
                                              create_remote=create_remote))


@project_group.command("release-repo",
                       help="Take a repository off a project's record, so the project no "
                            "longer claims it. The clone on disk is untouched. Use it when "
                            "`murmurent project channels` says two projects claim one "
                            "repository. The PI or project lead runs this; it commits and "
                            "pushes the record.")
@click.argument("name")
@click.argument("repo")
def project_release_repo(name: str, repo: str) -> None:
    raise SystemExit(project_cmd.cmd_release_repo(name, repo))


@project_group.command("channels",
                       help="Audit every project's Slack channel: id, name, whether "
                            "it is archived, whether the bot is in it, and the "
                            "repositories that two projects both claim. Read-only.")
def project_channels() -> None:
    from .core import cert_projects as _cp
    from .core import cert_provision as _cprov
    from .core import slack_routing as _sr
    rows = []
    claims: dict[str, list[str]] = {}
    for p in _cp.iter_projects():
        for r in p.repos:
            # only ACTIVE projects compete for a repository; an archived record
            # that still lists it is ignored by the routing (see owning_project)
            if p.status == "active":
                claims.setdefault((r.name or "").casefold(), []).append(p.name)
        info = ""
        if p.slack_channel_id:
            try:
                _ws, tok = _cprov.resolve_project_slack(p.name)
                import httpx
                j = httpx.get("https://slack.com/api/conversations.info",
                              headers={"Authorization": f"Bearer {tok}"},
                              params={"channel": p.slack_channel_id}, timeout=8).json()
                if j.get("ok"):
                    c = j["channel"]
                    info = "#" + str(c.get("name", "?"))
                    if c.get("is_archived"):
                        info += "  ARCHIVED"
                    if not c.get("is_member"):
                        info += "  bot not a member"
                else:
                    info = f"({j.get('error')})"
            except Exception as exc:  # noqa: BLE001
                info = f"(lookup failed: {exc})"
        rows.append((p.name, p.status, p.slack_channel_id or "(none)", info))
    width = max(len(r[0]) for r in rows) if rows else 10
    for name, status, cid, info in rows:
        click.echo(f"{name:{width}s}  {status:8s}  {cid:12s}  {info}")
    dup = {k: v for k, v in claims.items() if len(v) > 1}
    if dup:
        click.echo("")
        click.echo("Repositories in more than one active project (a note about one goes "
                   "to each project's channel; `murmurent project release-repo <project> "
                   "<repo>` takes it off a project that should not list it):")
        for repo, names in sorted(dup.items()):
            click.echo(f"  {repo}: {', '.join(names)}")
    missing = [n for n, s, cid, _i in rows if cid == "(none)" and s == "active"]
    if missing:
        click.echo("")
        click.echo("Active projects with no channel: " + ", ".join(missing)
                   + "  (PI: murmurent project provision-slack <name>)")
    here = _sr.resolve_route()
    click.echo("")
    click.echo(f"A note from this folder would go to: {here.describe()}")


@project_group.group("mirror",
                     help="Manage a project repo's managed GitHub mirrors — extra "
                          "push destinations (a second org/account) that `murmurent "
                          "project push` backs each repo up to, reporting every "
                          "destination separately.")
def project_mirror_group() -> None:
    pass


def _resolve_mirror_project(project: str) -> str:
    from .core import cert_projects as _cp
    name = project or _cp.project_name_for_cwd()
    if not name:
        raise click.ClickException(
            "not inside a project repo (no readiness marker / CHARTER found); "
            "pass --project <name>.")
    return name


# TODO(#95 Phase 2): gate `mirror add`/`remove` to the project lead once a
# reusable lead-gate helper exists. Today's PI-only project commands (admit,
# release, …) are stubs with no shared gate, so — per the issue's guidance —
# these are left ungated for now; a mirror a member can't authenticate to simply
# surfaces as a per-remote failure at push time (never a silent or unsafe write).
@project_mirror_group.command("add",
                              help="Add a GitHub mirror (an `org/name` or a full "
                                   "git URL) to REPO. Idempotent.")
@click.argument("repo")
@click.argument("dest")
@click.option("--project", "project", default="", help="Project name (default: "
              "the project repo you're in).")
def project_mirror_add(repo: str, dest: str, project: str) -> None:
    from .core import cert_projects as _cp
    name = _resolve_mirror_project(project)
    try:
        ref = _cp.add_mirror(name, repo, dest)
    except _cp.CertProjectError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"✓ {name}/{ref.name}: mirror '{dest}' recorded "
               f"({len(ref.mirrors)} total). It will be backed up on the next "
               f"`murmurent project push`.")


@project_mirror_group.command("remove",
                              help="Remove a GitHub mirror from REPO. The working "
                                   "clone's git remotes are left untouched.")
@click.argument("repo")
@click.argument("dest")
@click.option("--project", "project", default="", help="Project name (default: "
              "the project repo you're in).")
def project_mirror_remove(repo: str, dest: str, project: str) -> None:
    from .core import cert_projects as _cp
    name = _resolve_mirror_project(project)
    try:
        ref = _cp.remove_mirror(name, repo, dest)
    except _cp.CertProjectError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"✓ {name}/{ref.name}: mirror '{dest}' removed "
               f"({len(ref.mirrors)} remaining).")


@project_mirror_group.command("list",
                              help="List the GitHub mirrors recorded for REPO.")
@click.argument("repo")
@click.option("--project", "project", default="", help="Project name (default: "
              "the project repo you're in).")
def project_mirror_list(repo: str, project: str) -> None:
    from .core import cert_projects as _cp
    name = _resolve_mirror_project(project)
    try:
        mirrors = _cp.list_mirrors(name, repo)
    except _cp.CertProjectError as exc:
        raise click.ClickException(str(exc)) from exc
    if not mirrors:
        click.echo(f"{name}/{repo}: no mirrors — pushes go to origin only.")
        return
    click.echo(f"{name}/{repo}: {len(mirrors)} mirror(s):")
    for m in mirrors:
        click.echo(f"  • {m}")


# ---------------------------------------------------------------------------
# experiment
# ---------------------------------------------------------------------------


@cli.group("experiment", help="Manage experiments inside a project.")
def experiment_group() -> None:
    pass


@experiment_group.command("new", help="Scaffold a new experiment folder.")
@click.option("--project", "project_name", required=True)
@click.option("--name", "exp_name", required=True)
@click.option(
    "--status",
    "status",
    default="planned",
    type=click.Choice(["planned", "running", "complete", "failed", "inconclusive"]),
)
@click.option(
    "--analysis-status",
    "analysis_status",
    default="not_started",
    type=click.Choice(["not_started", "examined", "concluded"]),
)
@click.option(
    "--output-tier",
    "output_tier",
    default=None,
    type=click.Choice(["append_only", "modifiable"]),
    help="Where the experiment's code writes its output: append_only (never overwritten) "
         "or modifiable (working data that may change). Default: the repository's "
         "output_tier in .murmurent.yaml, else append_only.",
)
def experiment_new(project_name: str, exp_name: str, status: str, analysis_status: str,
                   output_tier: str | None) -> None:
    experiment_cmd.cmd_new(project_name, exp_name, status=status, analysis_status=analysis_status,
                           output_tier=output_tier or "")


@experiment_group.command("list", help="List experiments and their statuses.")
@click.option("--project", "project_name", default=None)
def experiment_list(project_name: str | None) -> None:
    experiment_cmd.cmd_list(project_name)


@experiment_group.command("status", help="Update an experiment's notebook status.")
@click.argument("project_name")
@click.argument("slug")
@click.option("--set", "set_value", required=True)
def experiment_status(project_name: str, slug: str, set_value: str) -> None:
    experiment_cmd.cmd_status(project_name, slug, set_value)


@experiment_group.command("ingest", help="Classify and copy raw + derived files.")
@click.argument("project_name")
@click.argument("slug")
@click.argument("source", type=click.Path(exists=False))
@click.option("--instrument", default=None)
@click.option("--accept", is_flag=True)
@click.option("--dry-run", is_flag=True)
def experiment_ingest(
    project_name: str,
    slug: str,
    source: str,
    instrument: str | None,
    accept: bool,
    dry_run: bool,
) -> None:
    # Exit 1 when a file was refused (a file already filed is never replaced).
    raise SystemExit(
        experiment_cmd.cmd_ingest(
            project_name,
            slug,
            source,
            instrument=instrument,
            accept=accept,
            dry_run=dry_run,
        )
    )


@experiment_group.command("attach", help="Attach a documentation file to an experiment.")
@click.argument("project_name")
@click.argument("slug")
@click.argument("file_path", type=click.Path())
def experiment_attach(project_name: str, slug: str, file_path: str) -> None:
    _stub()


# ---------------------------------------------------------------------------
# squad
# ---------------------------------------------------------------------------


@cli.group("data", help="Data-root maintenance (migrate legacy dir names, …).")
def data_group() -> None:
    pass


@data_group.command(
    "migrate",
    help="Rename legacy raw/->immutable/ and refined/->append_only/ under the data root.",
)
@click.option(
    "--root",
    "root",
    default=None,
    help="Data root to migrate (default: the resolved $MURMURENT_DATA_ROOT).",
)
@click.option("--dry-run", "dry_run", is_flag=True, help="Preview without renaming.")
def data_migrate(root: str | None, dry_run: bool) -> None:
    data_cmd.cmd_migrate(root, dry_run=dry_run)


@cli.group("squad", help="Manage squads (subgroups).")
def squad_group() -> None:
    pass


@squad_group.command("form", help="Create a squad.")
@click.option("--scope", required=True, type=click.Choice(["project", "experiment", "sea"]))
@click.option("--target", required=True)
@click.option("--lead", required=True)
@click.option("--members", required=True)
def squad_form(scope: str, target: str, lead: str, members: str) -> None:
    _stub()


@squad_group.command("list", help="Browse squads.")
@click.option("--scope", default=None)
@click.option("--member", default=None)
def squad_list(scope: str | None, member: str | None) -> None:
    _stub()


@squad_group.command("describe", help="Print a squad's charter, lead, and members.")
@click.argument("name")
def squad_describe(name: str) -> None:
    _stub()


@squad_group.command("invite", help="Propose adding a member to a squad.")
@click.argument("name")
@click.argument("member")
def squad_invite(name: str, member: str) -> None:
    _stub()


@squad_group.command("release", help="Remove a member from a squad.")
@click.argument("name")
@click.argument("member")
def squad_release(name: str, member: str) -> None:
    _stub()


@squad_group.command("transfer-lead", help="Open a lead-transfer issue.")
@click.argument("name")
@click.argument("new_lead")
def squad_transfer_lead(name: str, new_lead: str) -> None:
    _stub()


@squad_group.command("dissolve", help="End a squad.")
@click.argument("name")
def squad_dissolve(name: str) -> None:
    _stub()


@squad_group.command("promote", help="Upgrade a squad's scope.")
@click.argument("name")
@click.option("--to", "new_scope", required=True)
def squad_promote(name: str, new_scope: str) -> None:
    _stub()


# ---------------------------------------------------------------------------
# sea (operational + finalisation)
# ---------------------------------------------------------------------------


@cli.group("sea", help="Manage SEAs (Skill / Experiment-as-event / Analysis).")
def sea_group() -> None:
    pass


@sea_group.command("request", help="File an SEA request.")
@click.option("--project", "project_name", default=None)
@click.option("--to", "to_target", required=True)
@click.option("--kind", required=True, type=click.Choice(["skill", "experiment", "analysis"]))
@click.option("--description", required=True)
def sea_request(project_name: str | None, to_target: str, kind: str, description: str) -> None:
    sea_cmd.cmd_request(
        project_name=project_name,
        to_target=to_target,
        kind=kind,
        description=description,
    )


@sea_group.command("list", help="Browse SEAs.")
@click.option("--project", "project_name", default=None)
@click.option("--mine", is_flag=True)
@click.option("--incoming", is_flag=True)
@click.option("--outgoing", is_flag=True)
def sea_list(project_name: str | None, mine: bool, incoming: bool, outgoing: bool) -> None:
    sea_cmd.cmd_list(project_name=project_name, mine=mine, incoming=incoming, outgoing=outgoing)


@sea_group.command("claim", help="Declare you'll perform an offered SEA.")
@click.argument("sea_id", type=int)
@click.option("--project", "project_name", default=None)
def sea_claim(sea_id: int, project_name: str | None) -> None:
    sea_cmd.cmd_claim(sea_id, project_name=project_name)


@sea_group.command("complete", help="Mark operational completion of an SEA.")
@click.argument("sea_id", type=int)
@click.option("--delivery", required=True, type=click.Path())
@click.option("--project", "project_name", default=None)
def sea_complete(sea_id: int, delivery: str, project_name: str | None) -> None:
    sea_cmd.cmd_complete(sea_id, delivery=delivery, project_name=project_name)


@sea_group.command("decline", help="Refuse an SEA with a reason.")
@click.argument("sea_id", type=int)
@click.option("--reason", required=True)
@click.option("--project", "project_name", default=None)
def sea_decline(sea_id: int, reason: str, project_name: str | None) -> None:
    sea_cmd.cmd_decline(sea_id, reason=reason, project_name=project_name)


@sea_group.command("examine", help="Trigger common agents to scaffold the deliberation doc.")
@click.argument("sea_id", type=int)
@click.option("--project", "project_name", default=None)
def sea_examine(sea_id: int, project_name: str | None) -> None:
    sea_cmd.cmd_examine(sea_id, project_name=project_name)


@sea_group.command("conclude", help="Close the deliberation; optionally promote a finding.")
@click.argument("sea_id", type=int)
@click.option("--statement", default=None, type=click.Path())
@click.option("--project", "project_name", default=None)
def sea_conclude(sea_id: int, statement: str | None, project_name: str | None) -> None:
    sea_cmd.cmd_conclude(sea_id, statement=statement, project_name=project_name)


@sea_group.command("reopen", help="Re-open a concluded deliberation.")
@click.argument("sea_id", type=int)
@click.option("--project", "project_name", default=None)
def sea_reopen(sea_id: int, project_name: str | None) -> None:
    sea_cmd.cmd_reopen(sea_id, project_name=project_name)


# ---------------------------------------------------------------------------
# experiment / project finalisation umbrella
# ---------------------------------------------------------------------------


@cli.command("finalize", help="Run examine then conclude end-to-end for a scope.")
@click.argument("scope", type=click.Choice(["sea", "experiment", "project"]))
@click.argument("target_id")
@click.option("--project", "project_name", default=None)
def finalize_cmd(scope: str, target_id: str, project_name: str | None) -> None:
    sea_cmd.cmd_finalize(scope, target_id, project_name=project_name)


# ---------------------------------------------------------------------------
# discuss
# ---------------------------------------------------------------------------


@cli.group("discuss", help="Record discussions and decisions.")
def discuss_group() -> None:
    pass


@discuss_group.command("new", help="Scaffold a discussion file.")
@click.option("--project", "project_name", required=True)
@click.option("--topic", required=True)
@click.option("--participants", default=None)
def discuss_new(project_name: str, topic: str, participants: str | None) -> None:
    _stub()


@discuss_group.command("list", help="Browse discussions.")
@click.option("--project", "project_name", default=None)
@click.option("--open", "open_only", is_flag=True)
def discuss_list(project_name: str | None, open_only: bool) -> None:
    _stub()


@discuss_group.command("close", help="Set the outcome on a discussion.")
@click.argument("discussion_id")
@click.option(
    "--outcome",
    required=True,
    type=click.Choice(["decided", "open", "blocked", "tabled"]),
)
@click.option("--decision", default=None)
def discuss_close(discussion_id: str, outcome: str, decision: str | None) -> None:
    _stub()


# ---------------------------------------------------------------------------
# teach
# ---------------------------------------------------------------------------


@cli.group("teach", help="Codify protocols and skills.")
def teach_group() -> None:
    pass


@teach_group.command("protocol", help="Scaffold a protocol.")
@click.option("--name", required=True)
@click.option("--scope", default="project", type=click.Choice(["project", "group", "center"]))
@click.option("--from-experiment", "from_experiment", nargs=2, default=None)
def teach_protocol(name: str, scope: str, from_experiment: tuple[str, str] | None) -> None:
    _stub()


@teach_group.command("skill", help="Scaffold a Claude Code skill.")
@click.option("--name", required=True)
@click.option("--scope", default="group", type=click.Choice(["group", "center"]))
def teach_skill(name: str, scope: str) -> None:
    _stub()


@teach_group.command("promote", help="Move a protocol or skill to a wider scope.")
@click.argument("name")
@click.option("--to", "new_scope", required=True)
def teach_promote(name: str, new_scope: str) -> None:
    _stub()


# ---------------------------------------------------------------------------
# freeze
# ---------------------------------------------------------------------------


@cli.group("freeze", help="Snapshot project state for citation.")
def freeze_group() -> None:
    pass


@freeze_group.command("create", help="Compute manifest, create tag, encrypt bundle.")
@click.argument("project_name")
@click.option("--purpose", required=True)
@click.option("--include-raw", is_flag=True)
def freeze_create(project_name: str, purpose: str, include_raw: bool) -> None:
    _stub()


@freeze_group.command("list", help="List past freezes for a project.")
@click.argument("project_name")
def freeze_list(project_name: str) -> None:
    _stub()


@freeze_group.command("restore", help="Extract a freeze to a temp location.")
@click.argument("project_name")
@click.argument("tag")
@click.option("--to", "destination", default=None, type=click.Path())
def freeze_restore(project_name: str, tag: str, destination: str | None) -> None:
    _stub()


# ---------------------------------------------------------------------------
# compliance / audit / secrets / breach
# ---------------------------------------------------------------------------


@cli.group("compliance", help="Compliance status and certification commands.")
def compliance_group() -> None:
    pass


@compliance_group.command("status", help="Show compliance state.")
@click.option("--project", "project_name", default=None)
def compliance_status(project_name: str | None) -> None:
    _stub()


@compliance_group.command("certify", help="Record a certification on your member profile.")
@click.argument("cert_name")
@click.option("--expires", required=True)
def compliance_certify(cert_name: str, expires: str) -> None:
    _stub()


@cli.group("audit", help="Audit log + adversary invocations.")
def audit_group() -> None:
    pass


@audit_group.command("verify", help="Walk the audit chain and verify signatures.")
@click.argument("repo_path")
def audit_verify(repo_path: str) -> None:
    _stub()


@audit_group.command("run", help="Invoke adversary on a path or PR.")
@click.argument("target")
def audit_run(target: str) -> None:
    _stub()


@cli.group("secret", help="Manage secrets.")
def secret_group() -> None:
    pass


@secret_group.command("rotate", help="Rotate a secret.")
@click.argument("scope", type=click.Choice(["personal", "group", "project"]))
@click.argument("name")
def secret_rotate(scope: str, name: str) -> None:
    _stub()


@cli.command("breach", help="Open a breach incident.")
@click.argument("project_name")
@click.option("--description", required=True)
def breach_cmd(project_name: str, description: str) -> None:
    _stub()


# ---------------------------------------------------------------------------
# dashboard
# ---------------------------------------------------------------------------


@cli.command("dashboard", help="Open the murmurent dashboard or print snapshots.")
@click.option("--pi", "pi_view", is_flag=True, help="Open PI view (rejected if not PI).")
@click.option("--snapshot", is_flag=True, help="Print the latest markdown snapshot.")
@click.option("--outstanding", is_flag=True, help="Print only the Outstanding panel.")
@click.option(
    "--hifi",
    is_flag=True,
    help="Launch the FastAPI hi-fi dashboard (Phase 0 of the redesign).",
)
@click.option("--host", default="127.0.0.1", show_default=True, help="Hi-fi server host.")
@click.option("--port", default=8770, show_default=True, type=int, help="Hi-fi server port.")
@click.option(
    "--tunnel",
    default="",
    metavar="HOST",
    help="Don't start a server; SSH port-forward HOST's dashboard to this "
    "machine (HOST = a name from `murmurent host list` or a literal ssh "
    "destination like you@host).",
)
@click.option(
    "--tunnel-port",
    default=None,
    type=int,
    metavar="PORT",
    help="Local port for --tunnel if the default (--port, 8770) is taken.",
)
@click.option(
    "--stop", is_flag=True,
    help="Stop the dashboard running on this machine (on --port), for example "
    "one started in the background by the dashboard icon.",
)
def dashboard_cmd(
    pi_view: bool,
    snapshot: bool,
    outstanding: bool,
    hifi: bool,
    host: str,
    port: int,
    tunnel: str,
    tunnel_port: int | None,
    stop: bool,
) -> None:
    dashboard_impl.cmd_dashboard(
        pi_view=pi_view,
        snapshot=snapshot,
        outstanding=outstanding,
        hifi=hifi,
        host=host,
        port=port,
        tunnel=tunnel,
        tunnel_port=tunnel_port,
        stop=stop,
    )


# ---------------------------------------------------------------------------
# day-to-day verbs (push, pull, cite, publish, request-sea, review, capture, triage)
# ---------------------------------------------------------------------------


@cli.command("push", help="Push current branch (or finalize via PR).")
@click.argument("project_name")
@click.option("--message", default=None)
@click.option("--finalize", is_flag=True)
@click.option("--topic", default=None, help="Personal-branch topic suffix (default: wip).")
@click.option(
    "--refined", default=None, help="Recompute checksums for an experiment's refined dir."
)
def push_cmd(
    project_name: str,
    message: str | None,
    finalize: bool,
    topic: str | None,
    refined: str | None,
) -> None:
    push_impl.cmd_push(
        project_name,
        message=message,
        finalize=finalize,
        refined=refined,
        topic=topic,
    )


@cli.command("pull", help="Fetch the latest project state.")
@click.argument("project_name")
def pull_cmd(project_name: str) -> None:
    push_impl.cmd_pull(project_name)


@cli.group("cite", help="Check the citations in a file.")
def cite_group() -> None:
    pass


@cite_group.command(
    "check",
    help="Look up every DOI, PMID and arXiv ID in a .bib, .tex or .md file. Reports "
         "any that do not exist, name a different paper from the one the bibliography "
         "claims, or have been retracted, and exits 1 if there are any.")
@click.argument("path", type=click.Path(exists=True, dir_okay=False))
@click.option("--json", "as_json", is_flag=True, help="Machine-readable output, for agents.")
def cite_check_cmd(path: str, as_json: bool) -> None:
    from .commands import cite_cmd as _cite

    _cite.cmd_check(path, as_json=as_json)


@cite_group.command(
    "fetch",
    help="For every DOI, PMID and arXiv ID in a file, find whether the paper can be read "
         "in full and where: Unpaywall, Europe PMC, PubMed Central, bioRxiv and medRxiv, "
         "the publisher's page, the library's link. Writes a reading ledger that says, "
         "paper by paper, what was tried, where a copy is, and what a person does next.")
@click.argument("path", type=click.Path(exists=True, dir_okay=False))
@click.option("--out", type=click.Path(dir_okay=False),
              help="Write the ledger here instead of printing it (outputs/bookworm/... by convention).")
@click.option("--json", "as_json", is_flag=True, help="Machine-readable output, for agents.")
@click.option("--email", help="Contact address for Unpaywall (else UNPAYWALL_EMAIL; without one "
                              "Unpaywall is not asked).")
@click.option("--resolver", help="The library's link-resolver template with {doi} "
                                 "(else MURMURENT_LIBRARY_RESOLVER, else library.yaml in "
                                 "the institution pack).")
def cite_fetch_cmd(path: str, out: str | None, as_json: bool, email: str | None,
                   resolver: str | None) -> None:
    from .commands import cite_cmd as _cite

    _cite.cmd_fetch(path, out=out, as_json=as_json, email=email, resolver=resolver)


@cli.group("integrity", help="The detective's deterministic checks on a manuscript.")
def integrity_group() -> None:
    """Citations, data accessions, availability wording, leftover model text, the journal."""


@integrity_group.command(
    "check",
    help="Check a manuscript (.tex, .md, .txt, .bib or .pdf): every citation through the registries, "
         "every data accession at its archive, the data-availability wording, leftover language-model "
         "phrases, and the journal in DOAJ and the journal registry. Findings in four tiers, PROVEN / "
         "SUSPECTED / NOTED / CLEAN; exits 1 if any is PROVEN.")
@click.argument("path", type=click.Path(exists=True, dir_okay=False))
@click.option("--journal", default="", help="The journal's name, for the DOAJ and registry lookup.")
@click.option("--issn", default="", help="The journal's ISSN, which beats the name.")
@click.option("--json", "as_json", is_flag=True, help="Machine-readable output, for the detective and for `report`.")
def integrity_check_cmd(path: str, journal: str, issn: str, as_json: bool) -> None:
    from .commands import integrity_cmd as _ic

    _ic.cmd_check(path, journal=journal, issn=issn, as_json=as_json)


@integrity_group.command(
    "report",
    help="From the JSON that `check --json` printed, write the manuscript's text with every finding "
         "highlighted where it sits as a self-contained HTML page, and, for a PDF manuscript with "
         "--pdf-out, the same highlights written into a copy of the PDF (needs PyMuPDF).")
@click.argument("findings_json", type=click.Path(exists=True, dir_okay=False))
@click.option("--out", default="", help="The HTML file to write (default: beside the manuscript, .integrity.html).")
@click.option("--pdf-out", default="", help="Also write an annotated copy of the PDF here.")
@click.option("--title", default="", help="The page's title.")
def integrity_report_cmd(findings_json: str, out: str, pdf_out: str, title: str) -> None:
    from .commands import integrity_cmd as _ic

    _ic.cmd_report(findings_json, out=out, pdf_out=pdf_out, title=title)


@integrity_group.command(
    "kept",
    help="Set a text beside a rewrite of it and list what the rewrite lost and what it added: numbers, "
         "names that hold a digit (BRCA1, p53), citations, links, code spans, and LaTeX labels and "
         "references. For checking that a revision changed the wording and nothing else. Reads the two "
         "files and nothing more; exits 1 if anything is listed, 2 if a file could not be read.")
@click.argument("before", type=click.Path())
@click.argument("after", type=click.Path())
@click.option("--json", "as_json", is_flag=True, help="Machine-readable output.")
def integrity_kept_cmd(before: str, after: str, as_json: bool) -> None:
    from .commands import integrity_cmd as _ic

    _ic.cmd_kept(before, after, as_json=as_json)


@cli.command("publish", help="Promote a finding to the group oracle.")
@click.argument("artefact", type=click.Path())
@click.option("--to", "destination", required=True)
def publish_cmd(artefact: str, destination: str) -> None:
    _stub()


@cli.command("request-sea", help="File an SEA request on the group request board.")
@click.option("--to", "to_target", required=True)
@click.option("--kind", required=True, type=click.Choice(["skill", "experiment", "analysis"]))
@click.option("--description", required=True)
def request_sea_cmd(to_target: str, kind: str, description: str) -> None:
    _stub()


@cli.command("review", help="Open a review session for a PR.")
@click.argument("pr_url")
def review_cmd(pr_url: str) -> None:
    _stub()


@cli.command("capture", help="Open inbox/<date>.md for a quick note.")
def capture_cmd() -> None:
    _stub()


@cli.command("triage", help="Process the inbox into structured notes.")
def triage_cmd() -> None:
    _stub()


# ---------------------------------------------------------------------------
# request (project-join, Phase 8)
# ---------------------------------------------------------------------------


@cli.group("request", help="File or manage project-join requests.")
def request_group() -> None:
    pass


@request_group.command("join", help="Ask the PI to admit you to a project.")
@click.argument("project")
@click.option("--reason", "justification", default="", help="Why you want in (visible to PI).")
def request_join_cmd(project: str, justification: str) -> None:
    from .core.identity import resolve as resolve_identity
    from .dashboard import request_actions

    actor = resolve_identity(allow_unknown=False).handle
    try:
        result = request_actions.file_join_request(
            actor=actor, project=project, justification=justification
        )
    except request_actions.RequestActionError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(
        f"Filed request #{result.request.id}: {result.request.requester} → {project}."
    )


@request_group.command("list", help="Browse requests (defaults to your own).")
@click.option("--all", "list_all", is_flag=True, help="(PI) show every pending request.")
def request_list_cmd(list_all: bool) -> None:
    from .core import requests as req_core
    from .core.identity import resolve as resolve_identity
    from .core.lab import pi_handle

    me = resolve_identity(allow_unknown=False).handle.lower()
    if list_all and me != pi_handle().lower():
        raise click.ClickException(
            f"--all is PI-only (lab PI per lab.md is @{pi_handle()})."
        )
    rows = req_core.iter_requests()
    if not list_all:
        rows = [r for r in rows if r.requester.lstrip("@").lower() == me]
    if not rows:
        click.echo("No requests match.")
        return
    console = Console()
    table = Table(title="Project-join requests")
    table.add_column("id", style="bold")
    table.add_column("requester")
    table.add_column("project")
    table.add_column("state")
    table.add_column("created")
    for r in rows:
        table.add_row(
            str(r.id), r.requester, r.project, r.state, r.created_at or "—"
        )
    console.print(table)


@request_group.command("approve", help="(PI) Approve a request — adds requester to MEMBERS.")
@click.argument("request_id", type=int)
def request_approve_cmd(request_id: int) -> None:
    from .core.identity import resolve as resolve_identity
    from .dashboard import request_actions

    actor = resolve_identity(allow_unknown=False).handle
    try:
        result = request_actions.apply_action(
            request_id=request_id, action="approve", actor=actor
        )
    except request_actions.RequestActionError as exc:
        raise click.ClickException(str(exc)) from exc
    r = result.request
    click.echo(
        f"Approved request #{r.id}. {r.requester} added to {r.project} "
        f"(commit + push to share)."
    )


@request_group.command("decline", help="(PI) Decline a request with a reason.")
@click.argument("request_id", type=int)
@click.option("--reason", required=True)
def request_decline_cmd(request_id: int, reason: str) -> None:
    from .core.identity import resolve as resolve_identity
    from .dashboard import request_actions

    actor = resolve_identity(allow_unknown=False).handle
    try:
        result = request_actions.apply_action(
            request_id=request_id, action="decline", actor=actor, reason=reason
        )
    except request_actions.RequestActionError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"Declined request #{result.request.id}: {reason}")


# ---------------------------------------------------------------------------
# slack (Phase 11): mirror + distil
# ---------------------------------------------------------------------------


@cli.group("slack", help="Mirror Slack channels + distil to oracle drafts.")
def slack_group() -> None:
    pass


@slack_group.command("mirror", help="Fetch one channel, one day -> <lab-mgmt>/slack/.")
@click.option("--channel", "channel_name", required=True, help="Channel name (no leading #).")
@click.option("--channel-id", default=None, help="Slack channel id; auto-resolved if omitted.")
@click.option("--date", "date_iso", default=None, help="ISO date (default: yesterday).")
def slack_mirror_cmd(channel_name: str, channel_id: str | None, date_iso: str | None) -> None:
    import datetime as _dt
    from .core import slack_mirror as _sm
    from .core.lab import load_lab_config

    if date_iso:
        date = _dt.date.fromisoformat(date_iso)
    else:
        date = _dt.date.today() - _dt.timedelta(days=1)

    try:
        client = _sm.make_client()
    except _sm.SlackMirrorError as exc:
        raise click.ClickException(str(exc)) from exc

    if channel_id is None:
        # resolve via channel listing
        channels = _sm.list_monitored_channels(client)
        match = next((c for c in channels if c["name"] == channel_name), None)
        if match is None:
            raise click.ClickException(
                f"channel #{channel_name} not in [oracle:on] list. "
                f"Add the marker to its topic, or pass --channel-id."
            )
        channel_id = match["id"]

    try:
        path = _sm.mirror_channel_day(
            channel_name=channel_name,
            channel_id=channel_id,
            date=date,
            workspace=load_lab_config().slack_workspace or "",
            client=client,
        )
    except _sm.SlackMirrorError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"Mirrored #{channel_name} {date.isoformat()} -> {path}")


@slack_group.command("distil", help="Distil one mirror file into oracle drafts.")
@click.option("--channel", "channel_name", required=True)
@click.option("--date", "date_iso", default=None, help="ISO date (default: yesterday).")
def slack_distil_cmd(channel_name: str, date_iso: str | None) -> None:
    import datetime as _dt
    from .core import slack_distill as _distill
    from .core import slack_mirror as _sm
    from .core.lab import load_lab_config

    if date_iso:
        date = _dt.date.fromisoformat(date_iso)
    else:
        date = _dt.date.today() - _dt.timedelta(days=1)
    mirror_path = _sm.mirror_path(channel_name, date)
    if not mirror_path.is_file():
        raise click.ClickException(
            f"no mirror at {mirror_path}; run `murmurent slack mirror` first."
        )

    try:
        result = _distill.distill_mirror(
            mirror_path=mirror_path,
            channel_name=channel_name,
            date=date,
            lab_name=load_lab_config().name,
        )
    except _distill.DistillError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(
        f"Distilled #{channel_name} {date.isoformat()}: "
        f"{len(result.drafts_written)} draft(s)."
    )
    for p in result.drafts_written:
        click.echo(f"  -> {p}")


# ---------------------------------------------------------------------------
# oracle (Phase 11 approval flow)
# ---------------------------------------------------------------------------


@cli.group("oracle", help="Manage oracle drafts and published entries.")
def oracle_group() -> None:
    pass


@oracle_group.command("drafts", help="List oracle entries awaiting approval.")
def oracle_drafts_cmd() -> None:
    from .core import slack_distill as _distill

    drafts = _distill.iter_drafts()
    if not drafts:
        click.echo("No drafts.")
        return
    console = Console()
    table = Table(title="Oracle drafts")
    table.add_column("slug", style="bold")
    table.add_column("title")
    for path in drafts:
        from .core.frontmatter import parse_file
        meta = parse_file(path).meta or {}
        table.add_row(path.name, str(meta.get("title", path.stem)))
    console.print(table)


@oracle_group.command("approve", help="(PI) Promote a draft to published.")
@click.argument("slug")
def oracle_approve_cmd(slug: str) -> None:
    from .core import slack_distill as _distill
    from .core.identity import resolve as resolve_identity
    from .core.lab import pi_handle
    from .core.repo import lab_mgmt_repo_root as _root

    actor = resolve_identity(allow_unknown=False).handle.lower()
    if actor != pi_handle().lower():
        raise click.ClickException(
            f"only the PI (@{pi_handle()}) can approve drafts."
        )
    path = _root() / "oracle" / (slug if slug.endswith(".md") else f"{slug}.md")
    try:
        _distill.approve_draft(path, approver=actor)
    except _distill.DistillError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"Approved {path}")


@oracle_group.command("decline", help="(PI) Decline a draft with a reason.")
@click.argument("slug")
@click.option("--reason", required=True)
def oracle_decline_cmd(slug: str, reason: str) -> None:
    from .core import slack_distill as _distill
    from .core.identity import resolve as resolve_identity
    from .core.lab import pi_handle
    from .core.repo import lab_mgmt_repo_root as _root

    actor = resolve_identity(allow_unknown=False).handle.lower()
    if actor != pi_handle().lower():
        raise click.ClickException(
            f"only the PI (@{pi_handle()}) can decline drafts."
        )
    path = _root() / "oracle" / (slug if slug.endswith(".md") else f"{slug}.md")
    try:
        _distill.decline_draft(path, reason=reason)
    except _distill.DistillError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"Declined {path}: {reason}")


# -- Personal-vault → Lab Oracle promotion (different flow than the
# Slack-distil one above; this one is initiated by the user, not by an
# automated Slack mirror).


@oracle_group.command("path", help="Print the personal Oracle dir on this machine.")
def oracle_path_cmd() -> None:
    """Used by the Oracle agent to resolve its vault without hardcoding
    a per-machine path."""
    from .core import oracle_publish as _op
    try:
        click.echo(str(_op.personal_oracle_dir()))
    except _op.OracleError as exc:
        raise click.ClickException(str(exc)) from exc


@oracle_group.command(
    "doctor",
    help="Check that murmurent can actually READ your Obsidian vault "
         "(diagnoses the macOS Full Disk Access failure on iCloud vaults).",
)
def oracle_doctor_cmd() -> None:
    """Probe the personal Oracle dir for real read access.

    ``murmurent oracle path`` only resolves a path from Obsidian's registry
    — it never touches the vault, so it "works" even when reads are
    blocked. This command walks in and reads an entry, turning the MCP's
    silent degrade-to-empty into a loud, actionable error. Exits non-zero
    when access is blocked so scripts / CI can gate on it.
    """
    from .core import oracle_publish as _op

    probe = _op.probe_personal_oracle()
    label = {
        _op.PROBE_OK: "[green]OK[/green]",
        _op.PROBE_EMPTY: "[green]OK[/green] (empty)",
        _op.PROBE_MISSING: "[yellow]MISSING[/yellow]",
        _op.PROBE_UNREGISTERED: "[yellow]NO VAULT[/yellow]",
        _op.PROBE_BLOCKED: "[bold red]BLOCKED[/bold red]",
    }.get(probe.status, probe.status)
    console = Console()
    if probe.path:
        console.print(f"Personal Oracle dir: {probe.path}")
    console.print(f"Read access: {label}")
    # A blocked read is the failure worth shouting about — surface it as a
    # non-zero ClickException so it can't be mistaken for "no entries".
    if probe.status == _op.PROBE_BLOCKED:
        raise click.ClickException(probe.detail)
    console.print(probe.detail)


@oracle_group.command(
    "review",
    help="List Oracle entries worth a second look (schema, duplicates, broken "
         "links, old entries). Reads only; changes no entry.",
)
@click.option("--tier", type=click.Choice(["personal", "lab", "both"]), default="personal",
              show_default=True, help="Which Oracle to review.")
@click.option("--older-than", "older_than", type=click.IntRange(min=1), default=None,
              help="List an entry not revisited for more than this many days "
                   "(default: 365).")
@click.option("--out", "out_path", type=click.Path(dir_okay=False, path_type=Path), default=None,
              help="Also write the report to this new file. Outside your personal vault, "
                   "findings on entries not marked standard are left out.")
def oracle_review_cmd(tier: str, older_than: int | None, out_path: Path | None) -> None:
    """Print a review of the Oracle: proposals for a person to accept or not.

    Reads the entries on disk and nothing else: no entry is edited, renamed
    or deleted, the vault is not pulled from its remote, and no model or
    network is used.
    """
    from .core import oracle_publish as _op
    from .core import oracle_review as _rev

    stale_days = older_than or _rev.DEFAULT_STALE_DAYS
    folders: dict[str, Path] = {}
    link_roots: dict[str, list[Path]] = {}
    vault: Path | None = None
    if tier in ("personal", "both"):
        try:
            personal = _op.personal_oracle_dir()
        except _op.OracleError as exc:
            raise click.ClickException(str(exc)) from exc
        folders["personal"] = personal
        # A link in the vault may name any note of the vault, so links are
        # looked up in the folder that holds the Oracle folder too, when that
        # folder is an Obsidian vault (it has a `.obsidian` folder).
        if (personal.parent / ".obsidian").is_dir():
            vault = personal.parent
            link_roots["personal"] = [vault]
    if tier in ("lab", "both"):
        try:
            folders["lab"] = _op.lab_oracle_dir()
        except Exception as exc:  # noqa: BLE001 - no lab records repository here
            raise click.ClickException(f"could not find the Lab Oracle: {exc}") from exc
    for name, folder in folders.items():
        if not folder.is_dir():
            raise click.ClickException(f"the {name} Oracle folder does not exist: {folder}")

    result = _rev.review(folders, stale_days=stale_days, link_roots=link_roots)
    click.echo(_rev.render_report(result, stale_days=stale_days), nl=False)

    if out_path is None:
        return
    out_path = out_path.expanduser()
    if out_path.exists():
        raise click.ClickException(f"{out_path} already exists; choose a new file name")
    target = out_path.resolve()
    for folder in folders.values():
        if target.is_relative_to(folder.resolve()):
            raise click.ClickException(
                "the report is not an entry; write it outside the Oracle folder"
            )
    is_in_vault = vault is not None and target.is_relative_to(vault.resolve())
    out_path.write_text(
        _rev.render_report(result, stale_days=stale_days, include_sensitive=is_in_vault),
        encoding="utf-8",
    )
    click.echo(f"\nReport written to {out_path}")


@oracle_group.command("vault-drafts", help="List personal-vault Oracle drafts awaiting publish.")
def oracle_vault_drafts_cmd() -> None:
    from .core import oracle_publish as _op
    try:
        drafts = _op.iter_vault_drafts()
    except _op.OracleError as exc:
        raise click.ClickException(str(exc)) from exc
    if not drafts:
        click.echo(f"No drafts in {_op.vault_drafts_dir()}")
        return
    console = Console()
    table = Table(title=f"Vault drafts ({_op.vault_drafts_dir()})")
    table.add_column("slug", style="bold")
    table.add_column("title")
    table.add_column("project")
    table.add_column("sensitivity")
    for path in drafts:
        from .core.frontmatter import parse_file
        meta = parse_file(path).meta or {}
        table.add_row(
            path.stem,
            str(meta.get("title", path.stem)),
            str(meta.get("project", "—")),
            str(_sens.normalize(meta.get("sensitivity")) or "—"),
        )
    console.print(table)


@oracle_group.command("publish", help="Publish a vault draft to the Lab Oracle.")
@click.argument("slug")
@click.option("--push/--no-push", default=False,
              help="Run `git push` after the commit (default: commit-only).")
@click.option("--dry-run", is_flag=True,
              help="Validate + copy, but skip git commit. Use to preview the result.")
def oracle_publish_cmd(slug: str, push: bool, dry_run: bool) -> None:
    """Promote a draft from <vault>/oracle/drafts/<slug>.md to the Lab
    Oracle. Refuses sensitivity=protected|restricted entries (and the former
    name, clinical).
    """
    from .core import oracle_publish as _op
    from .core.identity import resolve as resolve_identity

    try:
        committer = resolve_identity(allow_unknown=False).handle
    except Exception as exc:
        raise click.ClickException(
            f"could not resolve your handle (set MURMURENT_USER): {exc}"
        ) from exc

    try:
        result = _op.publish_draft(
            slug, committer=committer, commit=not dry_run, push=push,
        )
    except _op.OracleError as exc:
        raise click.ClickException(str(exc)) from exc

    click.echo(f"Published {result.source.name} → {result.target}")
    if result.commit_sha:
        click.echo(f"  commit:  {result.commit_sha}")
    if result.pushed:
        click.echo("  pushed:  yes")
    elif result.commit_sha:
        click.echo("  pushed:  no (re-run with --push or `git push` manually)")


# ---------------------------------------------------------------------------
# vault — personal Obsidian vault (murmurent_vault) provisioning + sync (issue #25)
# ---------------------------------------------------------------------------


@cli.group("vault", help="Provision + sync your personal Obsidian vault (murmurent_vault).")
def vault_group() -> None:
    pass


@vault_group.command("init", help="Create + clone your personal vault (or scaffold the lab vault).")
@click.option("--path", "clone_path", default=None,
              help="Where to clone the personal vault (default: <repos>/murmurent_vault; "
                   "many users point this at an iCloud folder).")
@click.option("--owner", default=None,
              help="Your GitHub login (default: resolved via `gh api user`).")
@click.option("--lab", "lab_vault", is_flag=True,
              help="Instead scaffold the Tier-II subfolders under the EXISTING lab-mgmt "
                   "clone (the lab vault). Creates no repo.")
@click.option("--no-push", is_flag=True, help="Scaffold + commit but skip the push.")
@click.option("--adopt", is_flag=True,
              help="Back an EXISTING (non-git) Obsidian vault at --path: git-init it "
                   "and push to a new private repo. By default tracks ONLY the "
                   "murmurent folders (oracle/, lab-notebook/, maps-legends/, "
                   "murmurent_data/) and "
                   "keeps everything else local. Use for already-onboarded members.")
@click.option("--include-all", is_flag=True,
              help="With --adopt: back the WHOLE vault (minus files tagged "
                   "sensitivity: protected) instead of only the murmurent folders. "
                   "Pushes personal folders (health/, journal/, …) to GitHub.")
@click.option("--dry-run", is_flag=True,
              help="With --adopt: preview exactly what would be tracked vs kept "
                   "local, and print the .gitignore. Creates nothing, pushes nothing.")
def vault_init_cmd(clone_path: str | None, owner: str | None, lab_vault: bool,
                   no_push: bool, adopt: bool, include_all: bool,
                   dry_run: bool) -> None:
    from .core import vault_provision as _vp

    scope = "all" if include_all else "murmurent"

    if lab_vault:
        out = _vp.init_lab_vault()
        if not out.get("ok"):
            raise click.ClickException(out.get("detail") or out.get("error", "failed"))
        click.echo(f"Lab vault (lab-mgmt): {out['path']}")
        if out["created"]:
            click.echo("  scaffolded: " + ", ".join(out["created"]))
        else:
            click.echo("  already scaffolded — nothing to do")
        return

    if dry_run:
        from pathlib import Path as _P
        from .core import repo as _repo
        target = _P(clone_path).expanduser() if clone_path else _repo.personal_vault_path()
        plan = _vp.plan_adopt(target, scope=scope)
        click.echo(f"Adopt preview for {plan['vault']}  (scope: {plan['scope']}):")
        if plan["scope"] == "murmurent":
            click.echo(f"  TRACK on GitHub: {', '.join(plan['tracked_folders'])} + CLAUDE.md "
                       f"(~{plan['tracked_md']} of {plan['total_md']} notes)")
            if plan["kept_local_folders"]:
                click.echo("  KEEP LOCAL (never pushed): "
                           + ", ".join(plan["kept_local_folders"]))
        else:
            click.echo(f"  markdown notes: {plan['total_md']} · track ~"
                       f"{plan['tracked_md_estimate']} · EXCLUDE {plan['excluded_count']} "
                       f"(sensitivity: {', '.join(plan['excluded_sensitivities'])})")
            for rel in plan["excluded_files"]:
                click.echo(f"    - excluded: {rel}")
        click.echo("\n  .gitignore that would be written:")
        for ln in plan["gitignore"]:
            click.echo(f"    | {ln}")
        click.echo("\n  (dry run — nothing created or pushed. Re-run without --dry-run "
                   "to adopt.)")
        return

    out = _vp.init_personal_vault(path=clone_path, owner=owner, adopt=adopt,
                                  adopt_scope=scope, commit=not no_push)
    if not out.get("ok"):
        raise click.ClickException(out.get("detail") or out.get("error", "failed"))
    click.echo(f"Personal vault: {out['repo']} → {out['path']}")
    click.echo("  " + ("adopted existing clone" if out["adopted"]
                       else ("created repo + cloned" if out["created_repo"] else "cloned")))
    if out["scaffolded"]:
        click.echo("  scaffolded: " + ", ".join(out["scaffolded"]))
    click.echo(f"  committed: {'yes' if out['committed'] else 'no'} · "
               f"pushed: {'yes' if out['pushed'] else 'no'} ({out['sync_detail']})")
    click.echo(f"  pinned obsidian_vault_path in machine.yaml: "
               f"{'yes' if out['pinned'] else 'no'}")


@vault_group.command("paths",
                     help="Print JSON with the personal + lab vault roots + "
                          "maps-legends/ + murmurent_data/.")
def vault_paths_cmd() -> None:
    """For agents (oracle, bookworm, lab_oracle, …) whose session starts OUTSIDE
    the vault, so they can locate both vaults + each maps-legends/ and
    murmurent_data/ without a hardcoded per-machine path or an env var."""
    import json as _json
    from .core import vault_provision as _vp

    click.echo(_json.dumps(_vp.resolve_vault_paths(), indent=2))


@vault_group.command("sync", help="Send this machine's vault changes to GitHub, then bring in "
                                  "your other machines'. Notes marked protected or restricted stay "
                                  "here. Also happens by itself; this is for 'now'.")
def vault_sync_cmd() -> None:
    from .core import vault_sync as _vs

    root = _vs.personal_vault_root()
    if root is None:
        raise click.ClickException(
            "no personal vault registered — run `murmurent vault init` or set the "
            "vault path in Machine settings.")
    res = _vs.sync("vault sync (murmurent vault sync)")
    click.echo(f"Personal vault: {root}")
    click.echo(f"  {res.message}")
    for rel in res.kept_local:
        click.echo(f"  kept on this machine: {rel}")
    if res.diverged:
        raise SystemExit(1)


@vault_group.command("info", help="Show the personal vault's clone path + freshness (no network).")
def vault_info_cmd() -> None:
    from .core import vault_sync as _vs

    info = _vs.vault_info()
    click.echo(f"Personal vault: {info.path or '(unregistered)'}")
    click.echo(f"  git clone: {'yes' if info.is_git else 'no'}")
    if info.as_of:
        click.echo(f"  as of: {info.as_of[:10]}")
    click.echo(f"  {info.detail or 'ok'}")


# ---------------------------------------------------------------------------
# member (Phase 13: roster mgmt)
# ---------------------------------------------------------------------------


@cli.group("member", help="Manage the lab's member roster.")
def member_group() -> None:
    pass


@member_group.command("list", help="List every member with their status.")
def member_list_cmd() -> None:
    from .core import membership as _m
    from .core import roster_sync as _rs
    members = _m.iter_members()
    if not members:
        # The roster is not local state — it lives in the lab's governance
        # repo, which every member holds a read-only clone of. An absent
        # clone and an empty roster are very different problems, and
        # reporting both as "No members." sent members hunting for a
        # permissions bug that was never there (issue #112).
        info = _rs.roster_info()
        if not info.is_git and not info.ok:
            click.echo(
                "No roster on this machine.\n\n"
                "The lab roster lives in your lab's governance repository, "
                f"expected at:\n  {info.path}\n\n"
                "Clone it there (ask your PI for the repository name if you "
                "don't have it):\n"
                "  gh repo clone <org>/murmurent_lab_mgmt_<lab> "
                f"{info.path}\n\n"
                "If GitHub refuses, `murmurent doctor` says whether you were "
                "invited and which account it expects.\n\n"
                "See docs/lab_mgmt.md."
            )
            return
        click.echo("No members.")
        return
    console = Console()
    table = Table(title="Lab roster")
    table.add_column("handle", style="bold")
    table.add_column("full_name")
    table.add_column("role")
    table.add_column("status")
    for rec in members:
        table.add_row(
            f"@{rec.handle}", rec.full_name, rec.role, rec.status
        )
    console.print(table)


@member_group.command("add", help="(PI) Add a new member to the roster.")
@click.argument("handle")
@click.option("--full-name", required=True)
@click.option("--role", default="postdoc")
def member_add_cmd(handle: str, full_name: str, role: str) -> None:
    from .core import membership as _m
    from .core.identity import resolve as resolve_identity
    from .core.lab import pi_handle

    actor = resolve_identity(allow_unknown=False).handle.lower()
    if actor != pi_handle().lower():
        raise click.ClickException(f"Only the PI (@{pi_handle()}) can add members.")
    try:
        rec = _m.add(handle=handle, full_name=full_name, role=role)
    except _m.MembershipError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"Added @{rec.handle} ({rec.full_name}, {rec.role}).")


@member_group.command("deactivate", help="(PI) Mark a member inactive.")
@click.argument("handle")
def member_deactivate_cmd(handle: str) -> None:
    from .core import membership as _m
    from .core.identity import resolve as resolve_identity
    from .core.lab import pi_handle

    actor = resolve_identity(allow_unknown=False).handle.lower()
    if actor != pi_handle().lower():
        raise click.ClickException(f"Only the PI (@{pi_handle()}) can deactivate members.")
    try:
        rec = _m.set_status(handle, _m.INACTIVE)
    except _m.MembershipError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"Deactivated @{rec.handle}.")


@member_group.command("activate", help="(PI) Reactivate a previously-deactivated member.")
@click.argument("handle")
def member_activate_cmd(handle: str) -> None:
    from .core import membership as _m
    from .core.identity import resolve as resolve_identity
    from .core.lab import pi_handle

    actor = resolve_identity(allow_unknown=False).handle.lower()
    if actor != pi_handle().lower():
        raise click.ClickException(f"Only the PI (@{pi_handle()}) can activate members.")
    try:
        rec = _m.set_status(handle, _m.ACTIVE)
    except _m.MembershipError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"Activated @{rec.handle}.")


# ---------------------------------------------------------------------------
# contribution (the contribution output-contract)
# ---------------------------------------------------------------------------


@cli.group("contribution", help="Author + validate contribution output-contracts.")
def contribution_group() -> None:
    """A contribution declares a typed output contract so heterogeneous contribution
    outputs can be aligned on a shared candidate identity and judged."""


@contribution_group.group("contract", help="Manage contribution output-contracts.")
def contribution_contract_group() -> None:
    pass


@contribution_contract_group.command("new", help="Write a valid contribution output-contract.")
@click.option("--contribution", "contribution", required=True, help="Contribution name/slug.")
@click.option("--author", required=True, help="Offering member handle (e.g. @member_a).")
@click.option("--question", required=True, help="Posed question id.")
@click.option("--candidate-key", "candidate_key", required=True,
              help="Identity space naming a candidate: inchikey | smiles | "
                   "gene_symbol | uniprot | other:<free-text>.")
@click.option("--metric", required=True, help="What the contribution reports (e.g. binding_affinity).")
@click.option("--units", required=True, help="Metric units (e.g. nM, kcal/mol, dimensionless).")
@click.option("--direction", required=True,
              type=click.Choice(["higher_better", "lower_better"]),
              help="Is a higher or a lower value better?")
@click.option("--uncertainty", default="none", show_default=True,
              help="How uncertainty is expressed (e.g. stderr, ci95, none).")
@click.option("--out", "out", default=None, type=click.Path(),
              help="Output path (file or dir). Default: <vault>/contributions/; stdout if no vault.")
def contribution_contract_new(
    contribution: str,
    author: str,
    question: str,
    candidate_key: str,
    metric: str,
    units: str,
    direction: str,
    uncertainty: str,
    out: str | None,
) -> None:
    from .commands import contribution_cmd as _contribution_cmd
    raise SystemExit(_contribution_cmd.cmd_contract_new(
        contribution=contribution,
        author=author,
        question=question,
        candidate_key=candidate_key,
        metric=metric,
        units=units,
        direction=direction,
        uncertainty=uncertainty,
        out=out,
    ))


@contribution_contract_group.command("validate", help="Validate a contribution output-contract file.")
@click.argument("path", type=click.Path())
def contribution_contract_validate(path: str) -> None:
    from .commands import contribution_cmd as _contribution_cmd
    raise SystemExit(_contribution_cmd.cmd_contract_validate(path))


# -- contribution spec (Phase 2a: the authored contribution — steps + transitions) ------


@contribution_group.group("spec", help="Author + validate contribution specs (steps/transitions).")
def contribution_spec_group() -> None:
    """A contribution spec is the authored contribution a member offers to a
    project's question: an ordered graph of steps + transitions producing an output
    that conforms to its (Phase-1) output contract."""


@contribution_spec_group.command("new", help="Write a valid contribution spec.")
@click.option("--contribution", "contribution", required=True, help="Contribution name/slug.")
@click.option("--author", required=True, help="Offering member handle (e.g. @member_a).")
@click.option("--question", required=True, help="Posed question id.")
@click.option("--contract", required=True,
              help="Reference to the contribution's Phase-1 output contract "
                   "(relative path or slug).")
@click.option("--step", "steps", multiple=True, required=True,
              metavar="NAME:KIND:RUN",
              help="A step 'name:kind:run' (kind = agent|script). Repeatable.")
@click.option("--transition", "transitions", multiple=True,
              metavar="NAME:KIND",
              help="A transition 'name:kind' (kind = rank|filter|select). Repeatable.")
@click.option("--out", "out", default=None, type=click.Path(),
              help="Output path (file or dir). Default: <vault>/contributions/; stdout if no vault.")
def contribution_spec_new(
    contribution: str,
    author: str,
    question: str,
    contract: str,
    steps: tuple[str, ...],
    transitions: tuple[str, ...],
    out: str | None,
) -> None:
    from .commands import contribution_cmd as _contribution_cmd
    raise SystemExit(_contribution_cmd.cmd_spec_new(
        contribution=contribution,
        author=author,
        question=question,
        contract=contract,
        steps=steps,
        transitions=transitions,
        out=out,
    ))


@contribution_spec_group.command("validate", help="Validate a contribution spec file (incl. its contract).")
@click.argument("path", type=click.Path())
def contribution_spec_validate(path: str) -> None:
    from .commands import contribution_cmd as _contribution_cmd
    raise SystemExit(_contribution_cmd.cmd_spec_validate(path))


# ---------------------------------------------------------------------------
# project question: a question a project poses, answered by contributions the
# judge combines
# ---------------------------------------------------------------------------

@project_group.group("question", help="Pose a project's question and run the judge on its contributions.")
def project_question_group() -> None:
    """A project poses a question; members offer contributions whose output
    contracts must all join on the question's candidate-identity key, and the
    judge combines them."""



@project_question_group.command("new", help="Pose a new question for a project.")
@click.option("--question", required=True, help="Question slug/id.")
@click.option("--poser", required=True, help="Posing member handle (e.g. @the_pi).")
@click.option("--title", required=True, help="The human question, in prose.")
@click.option("--candidate-key", "candidate_key", required=True,
              help="Identity space for the whole question: inchikey | smiles | "
                   "gene_symbol | uniprot | other:<free-text>.")
@click.option("--criteria", required=True,
              help="Poser's judging/presentation criteria (text, or @file to read).")
@click.option("--out", "out", default=None, type=click.Path(),
              help="Output path (file or dir). Default: lab-mgmt questions/ "
                   "→ <vault>/questions/; stdout if neither resolves.")
def project_question_new(
    question: str,
    poser: str,
    title: str,
    candidate_key: str,
    criteria: str,
    out: str | None,
) -> None:
    from .commands import question_cmd as _q_cmd
    raise SystemExit(_q_cmd.cmd_new(
        question=question,
        poser=poser,
        title=title,
        candidate_key=candidate_key,
        criteria=criteria,
        out=out,
    ))


@project_question_group.command("offer", help="Attach a contribution to a question.")
@click.argument("question_path", type=click.Path())
@click.option("--contribution", "contribution", required=True, type=click.Path(),
              help="Reference to the contribution spec to attach (path or slug).")
def project_question_offer(question_path: str, contribution: str) -> None:
    from .commands import question_cmd as _q_cmd
    raise SystemExit(_q_cmd.cmd_offer(
        question_path=question_path, contribution=contribution))


@project_question_group.command("validate",
                            help="Validate a question (incl. candidate-key joinability).")
@click.argument("question_path", type=click.Path())
def project_question_validate(question_path: str) -> None:
    from .commands import question_cmd as _q_cmd
    raise SystemExit(_q_cmd.cmd_validate(question_path))


@project_question_group.command("show", help="Print the posed question, criteria, and contributions.")
@click.argument("question_path", type=click.Path())
def project_question_show(question_path: str) -> None:
    from .commands import question_cmd as _q_cmd
    raise SystemExit(_q_cmd.cmd_show(question_path))


@project_question_group.command(
    "prepare-run",
    help="Assemble a run package (question + contracts + outputs + judge version).")
@click.argument("question_path", type=click.Path())
@click.option("--out", "out", default=None, type=click.Path(),
              help="Output dir for the run package. Default: append_only/ if the "
                   "data tree exists, else a temp dir.")
def project_question_prepare_run(question_path: str, out: str | None) -> None:
    from .commands import question_cmd as _q_cmd
    raise SystemExit(_q_cmd.cmd_prepare_run(question_path=question_path, out=out))


@project_question_group.command(
    "freeze-run",
    help="Freeze a run (package + judge result) into an append-only run record.")
@click.argument("question_path", type=click.Path())
@click.option("--result", "result", required=True, type=click.Path(),
              help="The judge's produced result (the combined presentation).")
@click.option("--run", "run", default=None, type=click.Path(),
              help="An existing run package (from prepare-run). If omitted, one is "
                   "assembled first.")
@click.option("--out", "out", default=None, type=click.Path(),
              help="Output dir for the run record. Default: append_only/ if the "
                   "data tree exists, else a temp dir.")
def project_question_freeze_run(
    question_path: str, result: str, run: str | None, out: str | None
) -> None:
    from .commands import question_cmd as _q_cmd
    raise SystemExit(_q_cmd.cmd_freeze_run(
        question_path=question_path, result=result, run=run, out=out))


# Register the `murmurent reconcile` subcommand. Kept at the bottom so
# it sees the fully-built `cli` group object.
reconcile_impl.add_to_cli(cli)
security_impl.add_to_cli(cli)

from .commands.calendar_cmd import core_calendar_auth as _core_calendar_auth
cli.add_command(_core_calendar_auth)

from .commands.reminders_cmd import core_remind as _core_remind
cli.add_command(_core_remind)

from .commands.invoice_cmd import core_invoice as _core_invoice
cli.add_command(_core_invoice)

from .commands.common_seas_cmd import common_sea as _common_sea
cli.add_command(_common_sea)

from .commands.broadcast_cmd import broadcast as _broadcast
cli.add_command(_broadcast)

from .commands.project_centre_cmd import centre_project as _centre_project
cli.add_command(_centre_project)

from .commands.centre_cmd import centre_init as _centre_init_cmd
from .commands.centre_cmd import centre_status as _centre_status_cmd
from .commands.centre_cmd import centre_slack_smoke as _centre_slack_smoke
from .commands.centre_cmd import centre_slack_setup as _centre_slack_setup
from .commands.centre_cmd import centre_age_keygen as _centre_age_keygen
from .commands.centre_cmd import centre_root_keygen as _centre_root_keygen
from .commands.centre_cmd import centre_set as _centre_set
from .commands.centre_cmd import onboard_check as _onboard_check
from .commands.centre_cmd import identity_card as _identity_card
from .commands.centre_cmd import identity_import as _identity_import
from .commands.centre_cmd import identity_init as _identity_init
from .commands.centre_cmd import whoami as _whoami
from .commands.init_cmd import init_command as _init_command
from .commands.centre_cmd import enroll as _enroll
from .commands.centre_cmd import issue_pi_card_cmd as _issue_pi_card_cmd
from .commands.centre_cmd import issue_member_card_cmd as _issue_member_card_cmd
from .commands.centre_cmd import member_audit_cmd as _member_audit_cmd
from .commands.centre_cmd import issue_project_card_cmd as _issue_project_card_cmd
from .commands.centre_cmd import issue_project_lead_card_cmd as _issue_project_lead_card_cmd
from .commands.centre_cmd import project_add_member_cmd as _project_add_member_cmd
from .commands.centre_cmd import project_remove_member_cmd as _project_remove_member_cmd
from .commands.centre_cmd import project_whoami_cmd as _project_whoami_cmd
from .commands.centre_cmd import project_repair_lead_cmd as _project_repair_lead_cmd
from .commands.centre_cmd import project_unarchive_cmd as _project_unarchive_cmd
from .commands.centre_cmd import revoke_project_cmd as _revoke_project_cmd
from .commands.centre_cmd import import_signed_card_cmd as _import_signed_card_cmd
from .commands.centre_cmd import pi_init as _pi_init
from .commands.centre_cmd import revoke_cmd as _revoke_cmd
from .commands.centre_cmd import crl_cmd as _crl_cmd
from .commands.centre_cmd import centre_pin as _centre_pin
from .commands.centre_cmd import centre_hub_publish as _centre_hub_publish
from .commands.centre_cmd import group_setup as _group_setup
from .commands.centre_cmd import group_slack_setup as _group_slack_setup
from .commands.centre_cmd import group_slack_share as _group_slack_share
from .commands.centre_cmd import group_slack_unlock as _group_slack_unlock
from .commands.centre_cmd import group_reconcile_cmd as _group_reconcile_cmd
from .commands.centre_cmd import group_remove_member as _group_remove_member
from .commands.centre_cmd import group_init_toolkit as _group_init_toolkit
from .commands.centre_cmd import join_request_group as _join_request_group
from .commands.keyring_cmd import keyring_group as _keyring_group
from .commands.thesis_cmd import paper_group as _paper_group
from .commands.thesis_cmd import thesis_group as _thesis_group
from .commands.notebook_cmd import notebook_group as _notebook_group
cli.add_command(_paper_group)
cli.add_command(_thesis_group)
cli.add_command(_notebook_group)
from .commands.institution_cmd import institution_group as _institution_group
cli.add_command(_institution_group)
from .commands.prospect_cmd import prospect_group as _prospect_group  # noqa: E402
cli.add_command(_prospect_group)
from .commands.lookout_cmd import lookout_group as _lookout_group  # noqa: E402
cli.add_command(_lookout_group)
from .commands.queue_cmd import queue_group as _queue_group  # noqa: E402
cli.add_command(_queue_group)
from .commands.bookworm_cmd import bookworm_group as _bookworm_group  # noqa: E402
cli.add_command(_bookworm_group)
from .commands.prompt_cmd import prompt_group as _prompt_group
cli.add_command(_prompt_group)
cli.add_command(_centre_init_cmd)
cli.add_command(_centre_status_cmd)
cli.add_command(_centre_slack_smoke)
cli.add_command(_centre_slack_setup)
cli.add_command(_centre_age_keygen)
cli.add_command(_centre_root_keygen)
cli.add_command(_centre_set)
cli.add_command(_onboard_check)
cli.add_command(_identity_card)
cli.add_command(_identity_import)
cli.add_command(_identity_init)
cli.add_command(_whoami)
cli.add_command(_init_command)
cli.add_command(_enroll)
cli.add_command(_issue_pi_card_cmd)
cli.add_command(_issue_member_card_cmd)
cli.add_command(_member_audit_cmd)
cli.add_command(_issue_project_card_cmd)
cli.add_command(_issue_project_lead_card_cmd)
cli.add_command(_project_add_member_cmd)
cli.add_command(_project_remove_member_cmd)
cli.add_command(_project_whoami_cmd)
cli.add_command(_project_repair_lead_cmd)
cli.add_command(_project_unarchive_cmd)
cli.add_command(_revoke_project_cmd)
cli.add_command(_import_signed_card_cmd)
cli.add_command(_pi_init)
cli.add_command(_revoke_cmd)
cli.add_command(_crl_cmd)
cli.add_command(_centre_pin)
cli.add_command(_centre_hub_publish)
cli.add_command(_group_setup)
cli.add_command(_group_slack_setup)
cli.add_command(_group_slack_share)
cli.add_command(_group_slack_unlock)
cli.add_command(_group_reconcile_cmd)
cli.add_command(_group_remove_member)
cli.add_command(_group_init_toolkit)
cli.add_command(_join_request_group)
cli.add_command(_keyring_group)

# Long jobs: `murmurent run` starts one in tmux; `murmurent jobs` reports (#151).
from .commands.run_cmd import jobs_group as _jobs_group
from .commands.run_cmd import run_command as _run_command
cli.add_command(_run_command)
cli.add_command(_jobs_group)

# Space: suggest what a project could delete, compress or move; record decisions (#151).
from .commands.space_cmd import space_group as _space_group
cli.add_command(_space_group)
from .commands.etiquette_cmd import etiquette_group as _etiquette_group
cli.add_command(_etiquette_group)

# Clusters: send work to a Slurm cluster, watch it, bring results back, report use.
from .commands.cluster_cmd import cluster_group as _cluster_group
cli.add_command(_cluster_group)


# Machines: the machines a person can reach, their load and storage, in one table.
# `murmurent machine add` is the same group under its singular name.
from .commands.machines_cmd import machines_group as _machines_group
cli.add_command(_machines_group)
cli.add_command(_machines_group, name="machine")

from .commands.harness_cmd import harness_group as _harness_group  # noqa: E402
cli.add_command(_harness_group)
cli.add_command(_harness_group, name="harnesses")

from .commands.route_cmd import route_command as _route_command  # noqa: E402
cli.add_command(_route_command)
from .commands.ask_cmd import ask_command as _ask_command  # noqa: E402
from .commands.ask_cmd import local_model_group as _local_model_group  # noqa: E402
from .commands.ask_cmd import routes_command as _routes_command  # noqa: E402
cli.add_command(_ask_command)
cli.add_command(_routes_command)
cli.add_command(_local_model_group)

from .commands.sessions_cmd import sessions_command as _sessions_command  # noqa: E402
cli.add_command(_sessions_command)

# Lab in the loop (docs/lab_loop.md): assay formats, and a loop's records.
from .commands.assay_cmd import assay_group as _assay_group  # noqa: E402
from .commands.loop_cmd import loop_group as _loop_group  # noqa: E402
cli.add_command(_assay_group)
cli.add_command(_loop_group)


if __name__ == "__main__":  # pragma: no cover
    cli()
