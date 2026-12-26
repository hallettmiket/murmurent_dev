"""
Purpose: ``murmurent queue``: the shared issue queue, step 1. A project
         member marks issues ready; a member with time to spare lets their own
         Claude Code session take one, in a separate copy of the repository,
         and hand it back as a draft pull request with a standard report. A
         different person reviews it. The queue never merges.
Author: Timothy Wu (with Claude Code)
Date: 2026-12-25
Input: The repository the command is run in (its GitHub remote), a signed-in
       ``gh``, the lab's project records, and the ``queue:`` setting of
       ``.murmurent.yaml`` on the repository's default branch on GitHub.
Output: Text on stdout; ``--json`` on ``list``, ``show`` and ``submit`` prints
        the same facts for a program. ``status`` exits 0 for RUN and 1 for
        STOP. A command that could not do what was asked says why and exits 1.
        ``ready``, ``pick``, ``renew``, ``release`` and ``submit`` write
        comments and labels on GitHub; ``submit`` also pushes a branch and
        opens a draft pull request, and ``--dry-run`` shows all of it first.
Usage: murmurent queue status
       murmurent queue ready 42          (a person, in a terminal)
       murmurent queue pick 42
       murmurent queue submit 42 --tests "41 passed, 0 failed"
       Guide: docs/issue_queue.md
"""

from __future__ import annotations

import datetime as _dt
import json
import sys
from pathlib import Path

import click

from ..core import issue_queue as _q
from ..core import lookout_reports as _lr

_HEADINGS = (
    (_q.STATE_READY, "READY"),
    (_q.STATE_CLAIMED, "CLAIMED"),
    (_q.STATE_REVIEW, "NEEDS REVIEW"),
    (_q.STATE_PERSON, "NEEDS A PERSON"),
    (_q.STATE_NOT_READY, "NOT READY"),
)


class _Here:
    """The repository a command was run in."""

    def __init__(self, path: str | None = None) -> None:
        start = Path(path).expanduser() if path else Path.cwd()
        try:
            self.repo = _q.main_checkout(start)
            self.owner, self.name = _lr.repo_slug(None, cwd=str(self.repo))
        except _lr.ReportError as exc:
            raise click.ClickException(str(exc)) from exc

    @property
    def slug(self) -> str:
        return f"{self.owner}/{self.name}"

    def decision(self) -> _q.Decision:
        return _q.decide(self.repo, self.owner, self.name)

    def roster(self) -> _q.Roster:
        from ..core import repo as _repo
        return _q.load_roster(_repo.repo_name(self.repo), github=self.slug)


def _at_terminal() -> bool:
    return sys.stdin.isatty()


def _plain(text: object) -> str:
    """Text that came from GitHub or from a commit, made safe to print: a
    character that would move the cursor, clear the screen or hide itself is
    shown as its number."""
    return _q._qt.plain(text)


def _echo(message: object = "", **kw) -> None:
    """Print one line. Everything this command prints goes through here,
    because most of it holds words that came from GitHub."""
    click.echo(_plain(message), **kw)


def _fail(exc: Exception) -> click.ClickException:
    return click.ClickException(_plain(str(exc)))


def _print_decision(d: _q.Decision) -> None:
    _echo(d.headline())
    for line in d.stops[1:] if not d.run else []:
        _echo(f"  also: {line}")
    for line in d.warnings:
        _echo(f"  WARNING: {line}")
    for line in d.reasons:
        _echo(f"  {line}")
    for line in d.problems:
        _echo(f"  note: {line}")


def _must_run(here: _Here, what: str) -> _q.Decision:
    d = here.decision()
    if not d.run:
        raise click.ClickException(
            f"{what} is not done: the queue is stopped in {here.slug}. {d.headline()} "
            "(murmurent queue status lists every reason)")
    for line in d.warnings:
        _echo(f"WARNING: {line}", err=True)
    return d


@click.group("queue", help="The shared issue queue: issues a project member marked ready, "
                           "taken one at a time by a member's own Claude Code session in a "
                           "separate copy of the repository, and returned as a draft pull "
                           "request for a different person to review. "
                           "Guide: docs/issue_queue.md.")
def queue_group() -> None:
    pass


@queue_group.command("status", help="Say whether the queue may run in this repository, and "
                                    "every reason why not: RUN or STOP. Exits 0 and 1.")
@click.argument("path", required=False)
def status_cmd(path: str | None) -> None:
    d = _Here(path).decision()
    _print_decision(d)
    raise SystemExit(0 if d.run else 1)


def _switch(on: bool) -> None:
    here = _Here()
    try:
        written = _q.set_switch(here.repo, on)
    except _lr.ReportError as exc:
        raise _fail(exc) from exc
    word = "on" if on else "off"
    _echo(f"Wrote queue: {word} in {written.name} of this copy.")
    _echo("It does nothing yet. Every computer reads the setting from the default branch "
               "on GitHub, so commit the file and merge it through a reviewed pull request.")
    if on:
        for note in _q.ensure_labels(here.owner, here.name):
            _echo(f"  {note}")
    _echo("  now: " + here.decision().headline())


@queue_group.command("on", help="Turn the queue on for this repository: writes the switch "
                                "into .murmurent.yaml, keeping the file's comments, and "
                                "creates the queue's labels on GitHub. Takes effect once the "
                                "file is merged into the default branch.")
def on_cmd() -> None:
    _switch(True)


@queue_group.command("off", help="Turn the queue off for this repository (writes the switch "
                                 "into .murmurent.yaml; takes effect once merged).")
def off_cmd() -> None:
    _switch(False)


def _title(text: str, width: int = 64) -> str:
    text = " ".join(text.split())
    return text if len(text) <= width else text[: width - 1] + "…"


@queue_group.command("list", help="Show the queue: ready issues, claimed ones (until when), "
                                  "those waiting for review or for a person, and those not "
                                  "ready. An issue with no valid stamp is shown by number and "
                                  "reason only: its title is an outsider's text. Reads only.")
@click.option("--json", "as_json", is_flag=True, help="Print the issues as a list for a program.")
def list_cmd(as_json: bool) -> None:
    here = _Here()
    try:
        d = here.decision()
        if d.facts is None:
            raise click.ClickException(d.headline())
        listing = _q.list_queue(here.owner, here.name, now=d.facts.now, roster=here.roster(),
                                also=_q.recorded_numbers(here.repo))
    except _lr.ReportError as exc:
        raise _fail(exc) from exc
    if as_json:
        _echo(json.dumps({"repository": here.slug, "run": d.run, "status": d.headline(),
                               "issues": [i.to_dict() for i in listing.issues],
                               "notes": listing.notes}, indent=1))
        return
    _echo(f"{here.slug}: {d.headline()}")
    for note in listing.notes:
        _echo(f"  note: {note}")
    if not listing.issues:
        _echo("  Nothing in the queue. An open issue joins it when a project member runs "
                   "murmurent queue ready <issue> in a terminal.")
    for state, heading in _HEADINGS:
        rows = listing.in_state(state)
        if not rows:
            continue
        _echo(f"  {heading}")
        for i in rows:
            mine = (" (this account's)" if i.claim is not None and d.login
                    and i.claim.login.casefold() == d.login.casefold() else "")
            shown = f"  {_title(i.title)}" if i.title and state != _q.STATE_NOT_READY else ""
            _echo(f"    #{i.number:<5}{shown}")
            _echo(f"           {i.reason}{mine}")
            if i.stamp_note and i.state == _q.STATE_READY:
                _echo(f"           note: {i.stamp_note}; accepted on GitHub's write "
                           "permission alone")
            if not i.labels_in_step:
                _echo("           note: its labels are out of step with its comments; "
                           "the next queue command that changes it sets them right")


@queue_group.command("ready", help="Mark issues ready for the queue. For a person, in a "
                                   "terminal: shows each issue's title and text exactly as a "
                                   "session would be given them, with what the website hides "
                                   "and every link, asks, and stamps what was shown. The "
                                   "queue is for small, well-described issues.")
@click.argument("issues", nargs=-1, required=True, type=click.IntRange(min=1))
@click.option("--long", "long_ok", is_flag=True,
              help="Allow a title and text longer than 20,000 characters.")
def ready_cmd(issues: tuple[int, ...], long_ok: bool) -> None:
    if not _at_terminal():
        raise click.ClickException("ready asks a person; run it in a terminal")
    here = _Here()
    d = here.decision()
    if d.facts is None or not d.login:
        raise click.ClickException(d.headline())
    if not d.facts.can_push:
        raise click.ClickException(f"this account has no write permission on {here.slug}, so "
                                   "its stamp would not count")
    if not d.run:
        _echo(f"note: the queue is stopped here, so nothing will be picked yet. "
                   f"{d.headline()}")
    roster = here.roster()
    failed = 0
    for number in dict.fromkeys(issues):
        _echo(f"\n======== issue #{number} of {here.slug} ========")
        try:
            view = _q.ready_view(here.owner, here.name, number, now=d.facts.now, login=d.login,
                                 long_ok=long_ok, roster=roster)
        except _lr.ReportError as exc:
            _echo(f"#{number}: {exc}")
            failed += 1
            continue
        if view.problems:
            _echo(f"#{number} cannot be marked ready:")
            for problem in view.problems:
                _echo(f"  {problem}")
            failed += 1
            continue
        _echo(view.shown.text)
        _echo(f"======== end of issue #{number} ========")
        if view.shown.hidden:
            _echo(f"{view.shown.hidden} part(s) above are marked {_q._qt.HIDDEN}: a "
                       "session reads them although the website does not show them.")
        if view.shown.links:
            _echo(f"Links and images ({_q._qt.LINKS_NOTE}):")
            for kind, address in view.shown.links:
                _echo(f"  {kind:<6} {address}")
        _echo(f"Fingerprint of the text shown: {view.fingerprint}")
        _echo("A stamp approves this task for a session to work on. It is for small, "
                   "well-described issues; an edit to the issue undoes it.")
        if not click.confirm("Mark ready?", default=False):
            _echo(f"#{number}: not marked.")
            continue
        try:
            notes = _q.post_stamp(here.owner, here.name, view, today=_dt.date.today())
        except _lr.ReportError as exc:
            _echo(f"#{number}: {exc}")
            failed += 1
            continue
        _echo(f"#{number}: marked ready.")
        for note in notes:
            _echo(f"  note: {note}")
    if failed:
        raise SystemExit(1)


def _show_record(record: dict) -> None:
    _echo(f"  on this computer: {str(record.get('state') or '').replace('_', ' ')}, "
               f"picked {record.get('picked_at') or 'at an unknown time'}")
    if record.get("worktree"):
        _echo(f"  work in:   {record['worktree']} (branch {record.get('branch')})")
    if record.get("pull_request"):
        _echo(f"  pull request: {record['pull_request']}")


@queue_group.command("show", help="Show one issue: its place in the queue, and for an issue "
                                  "this computer picked, where the work is and its report.")
@click.argument("issue", type=click.IntRange(min=1))
@click.option("--json", "as_json", is_flag=True, help="Print the facts for a program.")
def show_cmd(issue: int, as_json: bool) -> None:
    here = _Here()
    record = _q.read_record(here.repo, issue)
    try:
        facts = _q.repo_facts(here.owner, here.name)
        found = _q.read_issue(here.owner, here.name, issue, now=facts.now, roster=here.roster())
    except _lr.ReportError as exc:
        if record is None:
            raise _fail(exc) from exc
        found, note = None, str(exc)
    else:
        note = ""
    if as_json:
        _echo(json.dumps({"issue": found.to_dict() if found else None, "note": note,
                               "record": record}, indent=1))
        return
    if found is not None:
        title = f"  {_title(found.title)}" if found.title else ""
        _echo(f"#{found.number}{title}")
        _echo(f"  {found.state.replace('_', ' ')}: {found.reason}")
        if found.stamp_note and found.state == _q.STATE_READY:
            _echo(f"  note: {found.stamp_note}")
    else:
        _echo(f"#{issue}\n  {note}")
    if record is None:
        _echo("  This computer has not picked it.")
        return
    _show_record(record)
    report = _q.report_text(record)
    if report:
        _echo("")
        _echo(report)
    else:
        _echo("  No report yet: the run is not finished.")


@queue_group.command("pick", help="Take one ready issue into this session: check that the "
                                  "queue may run here, claim the issue on GitHub so nobody "
                                  "else starts it, make a worktree at "
                                  ".claude/worktrees/issue-<n> on a new branch "
                                  "queue/issue-<n>, and print the task.")
@click.argument("issue", type=click.IntRange(min=1))
@click.option("--lease", default="4h", show_default=True,
              help="How long the claim lasts: 4h, 90m, 1h30m. At most 24h.")
def pick_cmd(issue: int, lease: str) -> None:
    here = _Here()
    try:
        picked = _q.pick(here.owner, here.name, issue, repo_path=here.repo,
                         lease_minutes=_q.parse_lease(lease))
    except _lr.ReportError as exc:
        raise _fail(exc) from exc
    for note in picked.notes:
        _echo(f"note: {note}", err=True)
    _echo(_q.brief(picked))


@queue_group.command("renew", help="Extend your claim on an issue by posting a fresh one "
                                   "before the old one runs out.")
@click.argument("issue", type=click.IntRange(min=1))
@click.option("--lease", default="4h", show_default=True,
              help="How long the new claim lasts, counted from now. At most 24h.")
def renew_cmd(issue: int, lease: str) -> None:
    here = _Here()
    try:
        d = _must_run(here, "renew")
        claim = _q.renew_claim(here.owner, here.name, issue, repo=here.repo, login=d.login,
                               lease_minutes=_q.parse_lease(lease), now=d.facts.now,
                               roster=here.roster())
    except _lr.ReportError as exc:
        raise _fail(exc) from exc
    _echo(f"#{issue} is yours until {_q.short_when(claim.expires_at)}.")


@queue_group.command("release", help="Give an issue you claimed back to the queue at once.")
@click.argument("issue", type=click.IntRange(min=1))
def release_cmd(issue: int) -> None:
    here = _Here()
    try:
        facts = _q.repo_facts(here.owner, here.name)
        lines = _q.release_issue(here.owner, here.name, issue, repo=here.repo,
                                 login=_q.my_login(), now=facts.now, roster=here.roster())
    except _lr.ReportError as exc:
        raise _fail(exc) from exc
    _echo(lines[0])
    for note in lines[1:]:
        _echo(f"  note: {note}")
    if _q.worktree_path(here.repo, issue).exists():
        _echo(f"Its worktree is still there; murmurent queue clean {issue} removes it.")


@queue_group.command("clean", help="Remove an issue's worktree and its local branch, once "
                                   "the work is submitted or abandoned. Refuses while work "
                                   "there exists nowhere else.")
@click.argument("issue", type=click.IntRange(min=1))
@click.option("--discard", is_flag=True,
              help="Remove it even when it holds uncommitted changes or commits that were "
                   "never pushed.")
def clean_cmd(issue: int, discard: bool) -> None:
    here = _Here()
    try:
        for line in _q.clean(here.repo, issue, discard=discard):
            _echo(line)
    except _lr.ReportError as exc:
        raise _fail(exc) from exc


@queue_group.command("submit", help="Finish a picked issue: read the claim again, check "
                                    "every commit on the branch, push it, open a draft pull "
                                    "request, and post the report. A branch the check stops "
                                    "is not pushed. Safe to run again after a failure.")
@click.argument("issue", type=click.IntRange(min=1))
@click.option("--tests", default="",
              help="What the tests said, in one line, such as \"41 passed, 0 failed\". The "
                   "report marks it as reported by the session.")
@click.option("--unsure", default="", help="One line on what the session is not sure about.")
@click.option("--needs-person", "needs_person", default="",
              help="End the run with a question only a person can answer. Nothing is pushed.")
@click.option("--failed", default="",
              help="End the run saying why it could not be done. Nothing is pushed.")
@click.option("--dry-run", "dry_run", is_flag=True,
              help="Show what would be pushed and posted, and change nothing.")
@click.option("--yes-names", "yes_names", is_flag=True,
              help="Say yes to the names and addresses the commits carry, which become public "
                   "with the push. Without it submit shows them and asks at the terminal; "
                   "with no terminal and no flag it stops. --dry-run shows them first.")
@click.option("--json", "as_json", is_flag=True, help="Print the report's fields for a program.")
def submit_cmd(issue: int, tests: str, unsure: str, needs_person: str, failed: str,
               dry_run: bool, yes_names: bool, as_json: bool) -> None:
    here = _Here()

    def agree(names: list[str]) -> bool | None:
        """Show the names the commits carry, before anything is pushed."""
        _echo("The commits on the branch carry these names and addresses. They become "
                   "public when the branch is pushed:", err=as_json)
        for name in names:
            _echo(f"  {_plain(name)}", err=as_json)
        if yes_names:
            return True
        if not _at_terminal():
            return None
        return bool(click.confirm("Push the branch with these names?", default=False,
                                  err=as_json))

    try:
        done = _q.submit(here.owner, here.name, issue, repo_path=here.repo, tests=tests,
                         unsure=unsure, needs_person=needs_person, failed=failed,
                         dry_run=dry_run, confirm=agree)
    except _lr.ReportError as exc:
        raise _fail(exc) from exc
    asked = bool(needs_person or failed)
    stopped = done.result != _q.RESULT_REVIEW and not asked
    if as_json:
        _echo(json.dumps(done.to_dict(), indent=1, ensure_ascii=False))
        raise SystemExit(1 if stopped else 0)
    for line in done.lines:
        _echo(line)
    if not done.dry_run:
        _echo("")
        _echo(done.report.comment())
        _echo("")
        if done.pull_request:
            _echo(f"Draft pull request: {done.pull_request}")
        if done.result == _q.RESULT_REVIEW:
            _echo("A different person reviews and merges it, and asks the inspector "
                       f"first. murmurent queue clean {issue} removes the worktree.")
        elif stopped:
            _echo(f"#{issue} now waits for a person. Nothing was pushed: the work is "
                       "still in the worktree, for a person to look at.")
        else:
            _echo(f"#{issue} now waits for a person. To queue it again, a person writes "
                       "the answer into the issue's text and stamps it ready.")
    raise SystemExit(1 if stopped else 0)
