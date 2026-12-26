"""
Purpose: ``murmurent agent eval``: run the graded cases of the reference agents
         against the agent files of a murmurent_dev checkout, and report which
         pass. ``--changed`` runs only agents whose file or cases changed since
         their last run; ``--issue`` files the failures on GitHub.
Author:  Mike Hallett (with Claude Code)
Date:    2026-12-08
Input:   A murmurent_dev checkout (the current folder, or ``--root``).
Output:  One line per case and a summary on stdout; records under
         ``~/.murmurent/agent_eval/``. Exit 0 when every case run passed, 1 when
         any failed or could not run, 2 when the run could not start.
         Guide: ``docs/agent_eval.md``.
"""

from __future__ import annotations

import json
import shutil
import sys
from dataclasses import asdict
from pathlib import Path

import click

from ..core import agent_eval as _ae


@click.command("eval", help="Run the graded cases of the reference agents and report "
                            "which pass (docs/agent_eval.md).")
@click.argument("agents", nargs=-1)
@click.option("--case", "case_ids", multiple=True, metavar="ID",
              help="Run only this case (e.g. sc01). Repeatable.")
@click.option("--set", "set_name", default=None, metavar="NAME",
              help="Run the cases a named set lists (tests/agent_eval/sets/NAME.yaml), for example "
                   "model_trial: the cases every model is compared on.")
@click.option("--changed", is_flag=True, default=False,
              help="Only agents whose file or cases changed since their last run.")
@click.option("--offline", is_flag=True, default=False,
              help="Skip cases that need the web.")
@click.option("--dry-run", is_flag=True, default=False,
              help="Stage each case and show what would run; call no model.")
@click.option("--list", "list_only", is_flag=True, default=False,
              help="List the cases and stop.")
@click.option("--issue", is_flag=True, default=False,
              help="When anything fails, file it as a GitHub issue labelled agent-eval "
                   "(or comment on the open one).")
@click.option("--issue-repo", default=None, metavar="OWNER/NAME",
              help="Where to file it. Default: the checkout's own GitHub repository.")
@click.option("--root", default=None, metavar="PATH",
              help="The murmurent_dev checkout. Default: found from the current folder.")
@click.option("--max-budget-usd", "budget", type=float, default=2.0, show_default=True,
              help="Spending cap for each agent session.")
@click.option("--model", default=None, help="Model for the agent sessions (default: the agent's own).")
@click.option("--agent-base-url", default=None, metavar="URL",
              help="Send the agent sessions to a model server at this address that answers "
                   "Anthropic's message format (for example http://127.0.0.1:8181 for a local "
                   "llama-server). Needs --model, the name the server gives its model. "
                   "Grading stays on Claude.")
@click.option("--agent-model-socket", default=None, metavar="PATH",
              help="With --harness opencode on Linux: the Unix socket where a lab server offers "
                   "its model, in place of --agent-base-url. Each case runs in a sealed box with "
                   "no network and none of your folders (fetch its image once with murmurent "
                   "agent eval-box), and reaches the model through this socket alone.")
@click.option("--agent-temperature", type=click.FloatRange(0.0, 2.0), default=None,
              help="With --agent-model-socket: the temperature (how much chance enters the "
                   "model's choice of each word; 0 is the least) for requests that set none. "
                   "OpenCode sets none, so without this the model's own default applies.")
@click.option("--agent-short-rules", is_flag=True,
              help="Give the agent only the short set of rules in rules/short/keep.yaml, as "
                   "murmurent install --harness opencode --short-rules gives a small model, "
                   "in place of every rule.")
@click.option("--repeat", type=click.IntRange(1, 20), default=1, show_default=True,
              help="Run the chosen cases this many times, each as a run of its own. A model does not "
                   "answer the same way twice, so one run says little; three is a fair least.")
@click.option("--label", default=None, metavar="NAME",
              help="A name for this run (or these runs), for example the model's, so murmurent agent "
                   "eval-compare can set them beside another label's runs.")
@click.option("--harness", type=click.Choice(list(_ae.HARNESSES)), default="claude",
              show_default=True,
              help="The program that runs the agent. opencode needs --agent-base-url and "
                   "--model. antigravity runs Google's agy program with your own sign-in and needs "
                   "--model (a name from agy models); on Linux only, in a sealed box that reaches "
                   "Google and nothing else. Grading stays on Claude.")
@click.option("--guards", is_flag=True, default=False,
              help="With --harness opencode: add murmurent's data guard (the governance "
                   "plugin a member gets from murmurent install --harness opencode), judging "
                   "against the case's own data root. Off by default, because Claude Code "
                   "cases run without murmurent's hooks.")
@click.option("--grader-model", default=None, help="Model for the grading sessions.")
@click.option("--timeout", type=int, default=1800, show_default=True,
              help="Seconds before an agent session is stopped.")
@click.option("--keep", is_flag=True, default=False,
              help="Keep each case's throwaway folder, to inspect it.")
@click.option("--use-api-key", is_flag=True, default=False,
              help="Bill the API key in ANTHROPIC_API_KEY per token. Default: your "
                   "Claude subscription; the run stops if there is no subscription login.")
@click.option("--json", "as_json", is_flag=True, default=False, help="Print the results as JSON.")
def agent_eval(agents: tuple[str, ...], case_ids: tuple[str, ...], set_name: str | None, changed: bool,
               offline: bool, dry_run: bool, list_only: bool, issue: bool,
               issue_repo: str | None, root: str | None, budget: float,
               model: str | None, agent_base_url: str | None, agent_model_socket: str | None,
               agent_temperature: float | None, agent_short_rules: bool,
               repeat: int, label: str | None,
               harness: str, guards: bool,
               grader_model: str | None, timeout: int,
               keep: bool, use_api_key: bool, as_json: bool) -> None:
    from ..core import agent_eval_compare as _cmp

    try:
        if label is not None:
            _cmp.check_label(label)
    except _cmp.CompareError as exc:
        click.echo(f"agent eval: --label: {exc}", err=True)
        sys.exit(2)
    try:
        repo_root = _ae.find_root(Path(root).expanduser() if root else None)
        cases = _ae.load_cases(repo_root)
        for problem in _ae.unpaired(cases):
            click.echo(f"agent eval: warning: {problem}", err=True)
        if set_name is not None:
            case_ids = tuple(case_ids) + tuple(i for i in _ae.case_set(repo_root, set_name, cases)
                                               if i not in case_ids)
        chosen = _ae.select(cases, list(agents) or None, list(case_ids) or None, offline)
        state = _ae.load_state()
        if changed:
            todo = set(_ae.changed_agents(repo_root, chosen, state))
            chosen = [c for c in chosen if c.agent in todo]
    except _ae.EvalError as exc:
        click.echo(f"agent eval: {exc}", err=True)
        sys.exit(2)

    if list_only:
        for c in chosen:
            net = " (needs the web)" if c.needs_network else ""
            click.echo(f"{c.id:6} {c.agent:18} {c.kind:8} {c.title}{net}")
        click.echo(f"{len(chosen)} case(s).")
        return
    if not chosen:
        click.echo("Nothing to run: no agent or case changed since its last run."
                   if changed else "Nothing to run.")
        return
    for prog in ["claude"] + {"opencode": ["opencode"], "antigravity": ["agy"]}.get(harness, []):
        if not dry_run and shutil.which(prog) is None:
            click.echo(f"agent eval: the '{prog}' program is not on PATH.", err=True)
            sys.exit(2)

    if not dry_run:
        try:
            if harness == "opencode" and not (agent_base_url or agent_model_socket):
                raise _ae.EvalError("--harness opencode needs --model and --agent-base-url "
                                    "(or, on Linux, --agent-model-socket)")
            if harness == "antigravity":
                if not model:
                    raise _ae.EvalError("--harness antigravity needs --model, a name from `agy models`")
                click.echo(f"Agent sessions run in Antigravity (model {model}) on your own Google sign-in, each in "
                           "a sealed box that reaches Google and nothing else. Google sees each case.", err=True)
            if agent_model_socket:
                click.echo(f"Agent sessions run in {harness}, each in a sealed box with no network, and "
                           f"go to the model at {agent_model_socket} (model {model}); "
                           f"only the grading goes to Claude.", err=True)
            if guards and harness != "opencode":
                raise _ae.EvalError("--guards is for --harness opencode")
            if agent_base_url:
                _ae.local_model_env(agent_base_url, model or "")
                click.echo(f"Agent sessions run in {harness} and go to {agent_base_url} "
                           f"(model {model}); "
                           f"only the grading goes to Claude.", err=True)
            click.echo(f"Paid for by {_ae.billing(use_api_key)}.", err=True)
        except _ae.EvalError as exc:
            click.echo(f"agent eval: {exc}", err=True)
            sys.exit(2)
    commit = "" if dry_run else _ae.git_commit(repo_root)
    # Asked once: every record says which Claude Code ran it, so a result can
    # be read against that version's known faults.
    claude_version = "" if dry_run else _ae.claude_code_version()
    if claude_version and _ae.may_be_cut_short(claude_version):
        click.echo(f"agent eval: warning: Claude Code {claude_version} could return only part "
                   f"of a reply; {_ae.version_text(_ae.REPLY_WHOLE_FROM)} or later is wanted.",
                   err=True)
    every: list[_ae.CaseResult] = []
    run_dir = None
    for turn in range(1 if dry_run else repeat):
        run_dir = None if dry_run else _ae.new_run_dir()
        if run_dir is not None:
            _cmp.write_run(run_dir, {
                "label": label, "harness": harness, "model": model, "grader_model": grader_model,
                "temperature": agent_temperature,
                "short_rules": agent_short_rules, "guards": guards, "timeout": timeout,
                "sealed_box": bool(agent_model_socket) or harness == "antigravity", "commit": commit,
                "run": turn + 1, "of": repeat})
        results: list[_ae.CaseResult] = []
        more = f", run {turn + 1} of {repeat}" if repeat > 1 and not dry_run else ""
        click.echo(f"Running {len(chosen)} case(s) of "
                   f"{len({c.agent for c in chosen})} agent(s) from {repo_root}{more}.", err=True)
        for c in chosen:
            try:
                r = _ae.run_case(c, repo_root, budget=budget, model=model,
                                 grader_model=grader_model, timeout=timeout,
                                 dry_run=dry_run, keep=keep,
                                 use_api_key=use_api_key,
                                 agent_base_url=agent_base_url, harness=harness,
                                 guards=guards, agent_model_socket=agent_model_socket,
                                 agent_temperature=agent_temperature,
                                 agent_short_rules=agent_short_rules,
                                 claude_version=claude_version)
            except _ae.EvalError as exc:
                click.echo(f"agent eval: {exc}", err=True)
                sys.exit(2)
            results.append(r)
            if run_dir is not None:
                _ae.write_record(run_dir, r)
            if not as_json:
                why = "" if r.status == "PASS" else "  " + "; ".join(r.reasons)[:300]
                click.echo(f"{r.status:5} {r.id:6} {r.agent:18} {r.title}{why}")
        every += results
        if dry_run:
            break
        summary = _ae.summary_markdown(results, repo_root, commit)
        (run_dir / "summary.md").write_text(summary + "\n")
        if not as_json:
            click.echo(summary.splitlines()[0])
            click.echo(f"Records: {run_dir}")

    results = every
    if dry_run:
        if as_json:
            click.echo(json.dumps([asdict(r) for r in results], indent=2, default=str))
        return
    if not case_ids:
        _ae.save_state(_ae.record_state(repo_root, results[-len(chosen):], state))
    if as_json:
        click.echo(json.dumps([asdict(r) for r in results], indent=2, default=str))
    elif repeat > 1:
        click.echo(f"All {repeat} runs: {sum(r.status == 'PASS' for r in results)} of {len(results)} passed."
                   + (f" Compare with another label: murmurent agent eval-compare <label> {label}" if label else ""))

    bad = [r for r in results if r.status in ("FAIL", "ERROR")]
    if bad and issue:
        try:
            click.echo("GitHub: " + _ae.file_issue(results, repo_root, run_dir, issue_repo))
        except _ae.EvalError as exc:
            click.echo(f"GitHub: not filed: {exc}", err=True)
    sys.exit(1 if bad else 0)


@click.command("eval-box", help="Fetch the image of the sealed box that graded cases run in on Linux "
                                "(once for each machine), or check that the box holds.")
@click.option("--check", is_flag=True, default=False,
              help="Fetch nothing. From inside the box, try to read your folders, reach the network and "
                   "write outside the case's folder, and say what happened. Exit 1 on a hole.")
@click.option("--model-socket", default="", metavar="PATH",
              help="With --check: also check that the box can reach the model at this Unix socket.")
@click.option("--root", default=None, help="The murmurent checkout whose cases are hidden (default: found from here).")
def agent_eval_box(check: bool, model_socket: str, root: str | None) -> None:
    """The box itself is described in docs/agent_eval.md."""
    try:
        if not check:
            click.echo(f"the box's image is at {_ae.box_fetch()}")
            return
        rows = _ae.box_check(Path(root) if root else _ae.find_root(), model_socket)
    except _ae.EvalError as exc:
        click.echo(f"agent eval-box: {exc}", err=True)
        sys.exit(2)
    holes = 0
    for attempt, expected, got in rows:
        ok = expected == got
        holes += not ok
        click.echo(f"{'ok  ' if ok else 'HOLE'}  {attempt}: {got}")
    click.echo(f"{len(rows) - holes} of {len(rows)} as they should be" + ("" if not holes else f"; {holes} hole(s)"))
    sys.exit(1 if holes else 0)


@click.command("eval-compare", help="Set the graded-case records of two sets of runs side by side, "
               "for example a new model against the one in use (docs/agent_eval.md).")
@click.argument("base")
@click.argument("new")
@click.option("--json", "as_json", is_flag=True, help="Print the comparison as JSON.")
def agent_eval_compare(base: str, new: str, as_json: bool) -> None:
    """BASE and NEW each name runs: a label given with ``agent eval --label``,
    or run folder names, separated by commas."""
    from ..core import agent_eval_compare as _cmp

    try:
        click.echo(json.dumps(_cmp.compare(base, new), indent=2) if as_json else _cmp.compare_text(base, new))
    except _cmp.CompareError as exc:
        click.echo(f"agent eval-compare: {exc}", err=True)
        sys.exit(2)


@click.command("eval-runs", help="List the graded runs recorded on this machine, or give earlier runs a label.")
@click.option("--label", default=None, metavar="NAME", help="Give this label to the runs named.")
@click.argument("runs", nargs=-1)
def agent_eval_runs(label: str | None, runs: tuple[str, ...]) -> None:
    from ..core import agent_eval_compare as _cmp

    try:
        if label is not None:
            if not runs:
                raise _cmp.CompareError("name the runs to label, as murmurent agent eval-runs lists them")
            for d in _cmp.label_runs(label, list(runs)):
                click.echo(f"labelled {d.name}: {label}")
            return
        if runs:
            raise _cmp.CompareError("give --label to label these runs, or no run to list them all")
        click.echo(_cmp.runs_text())
    except _cmp.CompareError as exc:
        click.echo(f"agent eval-runs: {exc}", err=True)
        sys.exit(2)
