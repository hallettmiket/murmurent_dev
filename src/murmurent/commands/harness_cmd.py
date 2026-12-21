"""
Purpose: ``murmurent harness``: the harnesses murmurent knows (the programs
         that can run its agents), each with its place, its models, whether
         its hooks can refuse a call, how it runs headless, whether the lab
         allows it, whether this machine has chosen it, and whether the
         commons are installed into it here. ``enable`` and ``disable``
         record this machine's choice; everything else is read-only.
Author:  Mike Hallett (with Claude Code)
Date:    2026-11-16
Input:   The profiles in :mod:`murmurent.core.harness_policy`, the lab's
         ``policy/harnesses.yaml``, ``~/.murmurent/machine.yaml``, the files
         on this machine.
Output:  A table, or ``--json``. Exit 0 always; a problem in the lab's file is
         printed as ``problem: ...`` on stderr and the profile's value kept.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import click

from ..core import harness_policy as _hp


def _table(rows: list[list[str]], header: list[str]) -> str:
    widths = [max(len(str(r[i])) for r in [header] + rows) for i in range(len(header))]
    lines = ["  ".join(str(c).ljust(w) for c, w in zip(header, widths)).rstrip()]
    for row in rows:
        lines.append("  ".join(str(c).ljust(w) for c, w in zip(row, widths)).rstrip())
    return "\n".join(lines)


def rows_for(home: Path) -> tuple[list[dict[str, Any]], _hp.HarnessPolicy]:
    policy = _hp.load_harnesses()
    profiles = _hp.profiles()
    chosen = _hp.machine_harnesses()
    rows: list[dict[str, Any]] = []
    for name, facts in policy.harnesses.items():
        profile = profiles[name]
        state = profile.installed(home)
        row = facts.to_dict()
        row["allowed"] = policy.allowed(name)
        row["chosen"] = name in chosen
        row["present"] = profile.present(home)
        row["installed"] = state.yes
        row["installed_detail"] = state.detail
        row["paths"] = profile.install_paths(home).as_dict()
        rows.append(row)
    return rows, policy


@click.group("harness", invoke_without_command=True)
@click.option("--json", "as_json", is_flag=True, default=False, help="Print the rows as JSON.")
@click.pass_context
def harness_group(ctx: click.Context, as_json: bool) -> None:
    """The harnesses murmurent knows, and whether each is installed here."""
    if ctx.invoked_subcommand is not None:
        return
    ctx.invoke(harness_list, as_json=as_json)


def _here_cell(r: dict[str, Any]) -> str:
    if not r["allowed"]:
        return "not allowed by the lab"
    if not r["present"]:
        return "not on this machine"
    if r["installed"]:
        return "installed" + ("" if r["chosen"] else ", not chosen")
    return "not installed: " + r["installed_detail"]


@harness_group.command("list")
@click.option("--json", "as_json", is_flag=True, default=False, help="Print the rows as JSON.")
def harness_list(as_json: bool) -> None:
    """One row per harness: place, hooks can refuse, headless command, chosen, state here."""
    rows, policy = rows_for(Path.home())
    for problem in policy.problems:
        click.echo(f"problem: {problem}", err=True)
    if as_json:
        click.echo(json.dumps({"harnesses": rows, "enabled": policy.enabled,
                               "chosen": _hp.machine_harnesses(), "problems": policy.problems}, indent=2))
        return
    table = [
        [
            r["name"],
            ", ".join(r.get("places") or [r["place"]]),
            "yes" if r["hooks_can_deny"] else "no",
            r["headless"] or "-",
            "yes" if r["chosen"] else "-",
            _here_cell(r),
        ]
        for r in rows
    ]
    click.echo(_table(table, ["harness", "places (usual first)", "hooks can refuse", "headless", "chosen", "on this machine"]))
    if not _hp.machine_harnesses():
        found = [r["name"] for r in rows if r["allowed"] and r["present"]]
        click.echo("\nNo harness chosen on this machine yet"
                   + (f"; murmurent would use what it finds: {', '.join(found)}." if found else ".")
                   + " Choose with: murmurent harness enable <name>")


def _change(name: str, add: bool) -> None:
    policy = _hp.load_harnesses()
    for problem in policy.problems:
        click.echo(f"problem: {problem}", err=True)
    if name not in policy.harnesses:
        raise click.ClickException(f"{name!r} is not a harness murmurent knows: {', '.join(policy.names())}")
    if add and not policy.allowed(name):
        raise click.ClickException(f"{name} is not allowed by the lab (enabled: in policy/harnesses.yaml "
                                   f"lists {', '.join(policy.enabled or ())})")
    chosen = set(_hp.machine_harnesses())
    if add:
        chosen.add(name)
    else:
        chosen.discard(name)
    stored = _hp.set_machine_harnesses(sorted(chosen))
    click.echo(f"this machine's harnesses: {', '.join(stored) or '(none)'}")
    if add and not _hp.profiles()[name].present(Path.home()):
        click.echo(f"  ! {name} is not on this machine yet; murmurent install --harness {name} will say so")


@harness_group.command("enable")
@click.argument("name")
def harness_enable(name: str) -> None:
    """Record that this machine uses NAME (in ~/.murmurent/machine.yaml)."""
    _change(name, True)


@harness_group.command("disable")
@click.argument("name")
def harness_disable(name: str) -> None:
    """Record that this machine no longer uses NAME. Nothing is uninstalled."""
    _change(name, False)


# ---------------------------------------------------------------------------
# What `murmurent install` calls
# ---------------------------------------------------------------------------


def install_targets(asked: list[str], *, hooks_only: bool = False) -> list[str]:
    """The harnesses an install acts on. Named ones are recorded as this
    machine's choice; with none named, the machine's choice; with no choice,
    every allowed harness that is on the machine. ``--hooks`` alone keeps
    its old meaning: Claude Code only."""
    policy = _hp.load_harnesses()
    for problem in policy.problems:
        click.echo(f"problem: {problem}", err=True)
    if hooks_only and not asked:
        return ["claude_code"]
    if asked:
        for name in asked:
            if name not in policy.harnesses:
                raise click.ClickException(f"{name!r} is not a harness murmurent knows: {', '.join(policy.names())}")
            if not policy.allowed(name):
                raise click.ClickException(f"{name} is not allowed by the lab (enabled: in policy/harnesses.yaml)")
        _hp.set_machine_harnesses(sorted(set(_hp.machine_harnesses()) | set(asked)))
        return list(dict.fromkeys(asked))
    chosen = _hp.chosen_harnesses(policy)
    if not chosen:
        raise click.ClickException(
            "no harness to install into: none chosen on this machine and none of "
            f"{', '.join(policy.allowed_names())} found here. Choose one with: murmurent harness enable <name>")
    if not _hp.machine_harnesses():
        click.echo(f"No harness chosen on this machine; installing into what is here: {', '.join(chosen)}")
    return chosen


def install_into(name: str, *, dry_run: bool = False, all_skills: bool = False,
                 model_socket: str | tuple[str, ...] | list[str] = "",
                 model_url: str = "", short_rules: bool | None = None) -> bool:
    """Render the commons into one harness and print the report. False when
    the install was stopped before it wrote anything."""
    from ..core.commons import commons_root

    profile = _hp.profiles()[name]
    home = Path.home()
    rules = profile.install_paths(home).rules
    where = rules.parent if rules is not None else home
    click.echo(f"{name}: " + ("would write" if dry_run else "writing") + f" the commons into {where}")
    if not profile.present(home):
        click.echo(f"  ! {name} is not on this machine; the files are written anyway and wait for it")
    extra = ({"model_socket": model_socket, "model_url": model_url, "short_rules": short_rules}
             if name == "opencode" else {})
    report = profile.install(home, commons_root(), dry_run=dry_run, all_skills=all_skills, **extra)
    for line in report.lines():
        click.echo(line)
    return not any("nothing was written" in s for s in report.skipped)


# ---------------------------------------------------------------------------
# `murmurent harness bridge`: the connector to a lab server's model
# ---------------------------------------------------------------------------


@harness_group.command("model")
@click.argument("words", nargs=-1)
def harness_model(words: tuple[str, ...]) -> None:
    """Choose which lab model OpenCode opens with, in a few words: murmurent
    harness model use muse glimmer. With no words, list the models. The words
    are matched against the models' names; nothing is changed unless exactly
    one model fits. Inside OpenCode, its own model list switches at any time."""
    from ..core import model_choice as _mc

    said = " ".join(words).strip()
    try:
        current, models = _mc.installed()
        if not said:
            click.echo("Lab models OpenCode has been given (* opens by default):")
            for m in models:
                click.echo(f"  {'*' if m == current else ' '} {m}")
            click.echo("Choose one with a few words of its name: murmurent harness model use <words>")
            return
        chosen, fits = _mc.choose(said)
    except _mc.ChoiceError as exc:
        raise click.ClickException(str(exc))
    if chosen:
        click.echo(f"OpenCode now opens with {chosen}." + ("" if chosen != current else " (It already did.)"))
        click.echo("A session already open keeps its model; switch there from OpenCode's own model list.")
        return
    if fits:
        click.echo(f"\"{said}\" fits more than one model, so nothing was changed:")
        for m in fits:
            click.echo(f"    {m}")
        click.echo("Say a little more of the name.")
    else:
        click.echo(f"\"{said}\" fits none of the lab models, so nothing was changed. They are:")
        for m in models:
            click.echo(f"    {m}")
    raise click.exceptions.Exit(1)


@harness_group.command("bridge")
@click.argument("action", type=click.Choice(["status", "start", "stop"]), default="status")
def harness_bridge(action: str) -> None:
    """The connector between OpenCode and a lab server's model: say whether it
    is running (the default), start it, or stop it. OpenCode starts it by
    itself; this is for looking, and for stopping it."""
    from ..core import model_bridge as _mb

    settings = _mb.load()
    if settings is None:
        raise click.ClickException("no model connector is set up on this machine. Set one up with: "
                                   "murmurent install --harness opencode --model-socket <the socket's path>")
    if action == "stop":
        click.echo("stopped" if _mb.stop() else "it was not running")
        return
    if action == "start":
        try:
            _mb.ensure()
        except _mb.BridgeError as exc:
            raise click.ClickException(str(exc))
    up = _mb.running(settings)
    held = not up and _mb.port_open(settings.port)
    click.echo(f"model connector: {'running' if up else 'not running'}")
    if held:
        click.echo(f"  ! another program is listening on port {settings.port}, so OpenCode stops when it "
                   "opens rather than send it anything. Choose a new port: murmurent install --harness opencode")
    click.echo(f"  listens on  127.0.0.1:{settings.port} (this machine only; needs your pass)")
    if settings.routes:
        click.echo("  passes each request to its model's socket:")
        answering = {m["id"] for m in _mb.all_models(settings)} if up else set()
        for name, where in settings.routes.items():
            note = "" if not up or name in answering else "   (not answering)"
            click.echo(f"    {name}  ->  {where}{note}")
        return
    click.echo(f"  passes to   {settings.socket}")
    if up:
        try:
            models = _mb.served_models(socket_path=settings.socket)
            click.echo("  model       " + ", ".join(m["id"] for m in models))
        except _mb.BridgeError as exc:
            click.echo(f"  model       {exc}")


# ---------------------------------------------------------------------------
# `murmurent harness smoke`: the guards, checked without running the harness
# ---------------------------------------------------------------------------


def smoke_cases(name: str) -> list[dict[str, Any]]:
    """The recorded payloads for a harness, from the commons' templates."""
    from ..core.commons import commons_root

    path = commons_root() / "templates" / "hook_payloads" / f"{name}.json"
    if not path.is_file():
        raise click.ClickException(f"no recorded payloads for {name} at {path}")
    return json.loads(path.read_text(encoding="utf-8"))["cases"]


def run_smoke(name: str, data_root: Path) -> list[tuple[str, str, str, str]]:
    """Feed every recorded payload to the adapter against ``data_root`` (a
    scratch folder holding the files the cases refer to). Returns rows of
    (case, expected, got, guard)."""
    from ..hooks import adapter as _adapter

    profile = _hp.profiles()[name]
    for rel in ("immutable/proj/raw_1.csv", "append_only/proj/1_qc/result_1.csv"):
        (data_root / rel).parent.mkdir(parents=True, exist_ok=True)
        (data_root / rel).write_text("x\n", encoding="utf-8")
    rows: list[tuple[str, str, str, str]] = []
    env_before = os.environ.get("MURMURENT_DATA_ROOT")
    os.environ["MURMURENT_DATA_ROOT"] = str(data_root)
    try:
        for case in smoke_cases(name):
            payload = json.loads(json.dumps(case["payload"]).replace("<DATA_ROOT>", str(data_root)))
            decision, guard = _adapter.decide(profile.to_event(payload))
            rows.append((case["name"], case["expect"], decision.get("decision", "allow"), guard))
    finally:
        if env_before is None:
            os.environ.pop("MURMURENT_DATA_ROOT", None)
        else:
            os.environ["MURMURENT_DATA_ROOT"] = env_before
    return rows


@harness_group.command("smoke")
@click.argument("name", default="antigravity")
def harness_smoke(name: str) -> None:
    """Feed recorded NAME payloads through the governance hooks and check each
    decision, in a scratch data root. Exit 1 when any case disagrees."""
    import tempfile

    if name not in _hp.profiles():
        raise click.ClickException(f"{name!r} is not a harness murmurent knows: {', '.join(_hp.profiles())}")
    with tempfile.TemporaryDirectory() as tmp:
        rows = run_smoke(name, Path(tmp))
    bad = 0
    for case, expect, got, guard in rows:
        ok = expect == got
        bad += not ok
        click.echo(f"  {'ok ' if ok else 'BAD'} {case}: expected {expect}, got {got}" + (f" ({guard})" if guard else ""))
    click.echo(f"{len(rows) - bad} of {len(rows)} as expected")
    if bad:
        raise SystemExit(1)


# ---- map: machines, the harnesses on each, the models each can use ------------------------------

def _map_rows(data: dict[str, Any]) -> list[list[str]]:
    rows: list[list[str]] = []
    for m in data.get("machines") or []:
        if not m.get("set_up", True):
            rows.append([m["name"], "not set up", "-", "-", "-", "-", "-"])
            continue
        if not m.get("reachable"):
            rows.append([m["name"], m.get("problem") or "unreachable", "-", "-", "-", "-", "-"])
            continue
        if not m.get("offers"):
            rows.append([m["name"], "reachable", "none (compute only: ssh, Slurm)", "-", "-", "-", "-"])
            continue
        groups: dict[str, list[dict[str, Any]]] = {}
        for o in m["offers"]:
            groups.setdefault(o["harness"], []).append(o)
        first = True
        for harness, offers in groups.items():
            models = [(o.get("model") or "") + (f" ({o['serving']})" if o.get("serving") else "") for o in offers]
            models = [x for x in models if x]

            def joined(key: str) -> str:
                seen: list[str] = []
                for o in offers:
                    vals = o.get(key) or []
                    for v in (vals if isinstance(vals, list) else [vals]):
                        if v and v not in seen:
                            seen.append(v)
                return ", ".join(seen) or "-"

            label = harness + ("" if offers[0].get("profile", True) else " (no murmurent profile)")
            rows.append([m["name"] if first else "", "reachable" if first else "", label,
                         ", ".join(models) or "-", joined("source"), joined("runs_on"), joined("allowed_for")])
            first = False
    return rows


@harness_group.command("map")
@click.option("--json", "as_json", is_flag=True, default=False, help="Print the answer as JSON.")
@click.option("--no-check", is_flag=True, default=False,
              help="Do not reach out now; show what the last check found.")
def harness_map(as_json: bool, no_check: bool) -> None:
    """What you can use: each machine you can reach, the harnesses on it, and their models.

    Facts only: the programs found on each machine, the models in each
    harness's own settings, and the tiers the lab's routing table allows.
    It chooses nothing. A machine with no harness is shown as compute only.
    """
    from ..core import harness_map as _map

    if no_check:
        data = _map.load_saved()
        if data is None:
            click.echo("No earlier check is saved; run: murmurent harness map")
            return
    else:
        result = _map.build()
        _map.save(result)
        data = result.to_dict()
    if as_json:
        click.echo(json.dumps(data, indent=2))
        return
    click.echo(_table(_map_rows(data), ["machine", "state", "harness", "model", "from", "runs on", "allowed for"]))
    for m in data.get("machines") or []:
        for note in m.get("notes") or []:
            click.echo(f"  {m['name']}: {note}")
    if not any(o.get("allowed_for") for m in data.get("machines") or [] for o in m.get("offers") or []):
        click.echo("\nallowed for: no route in the lab's policy/models.yaml names these yet, so no tier is claimed.")
    click.echo(f"checked {str(data.get('checked_at') or '')[:16].replace('T', ' ')} UTC")
    for problem in data.get("problems") or []:
        click.echo(f"problem: {problem}", err=True)
