"""
Purpose: Tests of ``murmurent queue submit`` (core/issue_queue.py): the claim
         read again, the refusals, the push check's two stops, the push, the
         draft pull request, the report, and running it again after a
         failure. GitHub is a stand-in; git is real, with a bare repository
         standing for the one on GitHub.
Author: Timothy Wu (with Claude Code)
Date: 2026-12-25
Input: Temporary git repositories and the stand-in in issue_queue_fake.
Output: pytest results.
Usage: uv run --python 3.12 --extra dev pytest -q tests/test_queue_submit.py
"""
from __future__ import annotations

import json
import os
import re

import pytest

from murmurent.core import cert_projects as cp
from murmurent.core import issue_queue as q
from murmurent.core import queue_gate as gate

from .issue_queue_fake import FakeHub, at, commit, git, make_clone

O, N = "o", "n"
NOTE = ("Add the QC table\n\nApproach: one row per sample, written by the existing writer.\n"
        "Rejected: a new writer, which would repeat the column rules.")


def project():
    return cp.CertProject(name="proj", lab="mh", lead="@pi", sensitivity="standard",
                          members=("@pi", "@tim"), repos=(cp.RepoRef(name="repo"),))


@pytest.fixture()
def hub():
    return FakeHub()


@pytest.fixture()
def clone(tmp_path, monkeypatch):
    monkeypatch.setattr(q, "SETTLE_SECONDS", 0)
    monkeypatch.setattr(q, "load_roster", lambda *a, **k: q.Roster())
    return make_clone(tmp_path)


@pytest.fixture()
def env(tmp_path):
    return {"MURMURENT_HOME": str(tmp_path / "home"), "HOME": str(tmp_path / "userhome"),
            "USER": "localuser", "HOSTNAME": "labserver.example.invalid",
            "MURMURENT_USER": "localhandle"}


@pytest.fixture()
def sent():
    return []


def picked(hub, clone, env, **kw):
    hub.add(42, **kw)
    hub.stamp(42)
    return q.pick(O, N, 42, repo_path=clone, runner=hub, env=env, projects=[project()])


def worked(hub, clone, env, **kw):
    """A picked issue with one commit of work on its branch."""
    done = picked(hub, clone, env, **kw)
    commit(done.worktree, "src/table.py", "ROWS = 'samples'\n", NOTE)
    commit(done.worktree, "tests/test_table.py", "def test_rows():\n    assert True\n",
           "Test the table")
    return done


def submit(hub, clone, env, sent=None, **kw):
    def note(text):
        if sent is not None:
            sent.append(text)
        return "posted (test)"
    kw.setdefault("confirm", lambda names: True)        # a person agreed to the names
    kw.setdefault("runner", hub)
    return q.submit(O, N, 42, repo_path=clone, env=env, projects=[project()], note=note, **kw)


def on_origin(clone, branch="queue/issue-42"):
    return git(clone.parent / "origin.git", "rev-parse", "--verify", "-q", branch, ok=False)


def posted(hub):
    """Every text sent to GitHub."""
    return [json.loads(text) for call, text in zip(hub.calls, hub.inputs)
            if call[0] == "gh" and text]


def issue(hub):
    return q.read_issue(O, N, 42, now=at(hub.minute), runner=hub)


# ---- the report ---------------------------------------------------------------------------

def test_the_report_reads_as_the_plan_s_example():
    report = q.RunReport(
        issue=42, result=q.RESULT_REVIEW,
        stamped_text="fingerprint 3f9a…c2e1, unchanged since it was stamped",
        base_head="d37866e → 8c1f0aa", changed="3 files, +84 −12, on branch queue/issue-42",
        test_files="1 changed, 0 deleted",
        tests_after="41 passed, 0 failed" + q.AS_REPORTED,
        push_check="7 commits read; 0 sensitive paths; nothing skipped",
        unsure="Column name for missing values")
    assert report.text() == "\n".join([
        "Issue         42",
        "Result        NEEDS REVIEW",
        "Mode          picked by hand",
        "Stamped text  fingerprint 3f9a…c2e1, unchanged since it was stamped",
        "Base → head   d37866e → 8c1f0aa",
        "Changed       3 files, +84 −12, on branch queue/issue-42",
        "Test files    1 changed, 0 deleted",
        "Tests before  not recorded",
        "Tests after   41 passed, 0 failed   (as reported by the session)",
        "Push check    7 commits read; 0 sensitive paths; nothing skipped",
        "Model, time   not recorded",
        "Inspector     not run: ask the inspector before merging",
        "Security guard not run",
        "Unsure about  Column name for missing values",
    ])
    assert list(report.to_dict()) == [
        "issue", "result", "mode", "stamped_text", "base_head", "changed", "test_files",
        "tests_before", "tests_after", "push_check", "model_time", "inspector",
        "security_guard", "unsure", "note"]


# ---- the whole way --------------------------------------------------------------------------

def test_submit_pushes_opens_a_draft_and_posts_the_report(hub, clone, env, sent):
    tree = worked(hub, clone, env).worktree
    claim_id = hub.marks(42, "claim")[0]["id"]
    done = submit(hub, clone, env, sent, tests="2 passed, 0 failed", unsure="The column name")
    assert done.result == q.RESULT_REVIEW and done.pushed and not done.dry_run
    assert on_origin(clone) == git(tree, "rev-parse", "HEAD")
    [pull] = hub.pulls
    assert pull["draft"] is True and pull["base"] == "main"
    assert pull["head"] == {"ref": "queue/issue-42"}
    assert pull["title"] == "Shared issue queue: issue #42"
    assert "Refs #42" in pull["body"] and "Approach: one row per sample" in pull["body"]
    assert "## Commits" not in pull["body"] and "Test the table" not in pull["body"]
    assert done.pull_request == "https://github.com/o/n/pull/57"
    [on_pull] = hub.issues[57]["comments"]
    assert on_pull["body"].startswith("Report of the shared issue queue, issue 42: NEEDS REVIEW.")
    assert q.read_marker_line(on_pull["body"]) is None
    assert hub.marks(42, "result") == [
        {"v": 1, "kind": "result", "id": claim_id, "result": "NEEDS REVIEW"}]
    assert "A draft pull request is open: #57." in hub.issues[42]["comments"][-1]["body"]
    assert hub.issues[42]["labels"] == [q.LABEL_REVIEW]
    assert issue(hub).state == q.STATE_REVIEW
    rows = dict(done.report.rows())
    base = git(clone, "rev-parse", "main")[:7]
    assert rows["Base → head"] == f"{base} → {git(tree, 'rev-parse', 'HEAD')[:7]}"
    assert rows["Changed"] == "2 files, +3 −0, on branch queue/issue-42"
    assert rows["Test files"] == "1 changed, 0 deleted"
    assert rows["Tests after"] == "2 passed, 0 failed   (as reported by the session)"
    assert rows["Push check"] == "2 commits read; 0 sensitive paths; nothing skipped"
    assert rows["Stamped text"].endswith("unchanged since it was stamped")
    assert rows["Unsure about"] == "The column name"
    record = q.read_record(clone, 42, env)
    assert record["state"] == "needs_review" and record["pull_request"] == done.pull_request
    assert record["report"] == done.report.to_dict()
    assert record["report_text"] == done.report.comment() and record["note_posted"] is True
    assert sent == ["Shared issue queue: issue #42, NEEDS REVIEW. Draft pull request #57 "
                    "waits for a different person's review."]
    assert "Slack: posted (test)" in done.lines


def pushes(hub):
    return [n for n, c in enumerate(hub.calls) if c[:2] == ["git", "push"]]


def test_the_push_names_the_checked_commit_and_is_never_forced(hub, clone, env):
    tree = worked(hub, clone, env).worktree
    head = git(tree, "rev-parse", "HEAD")
    submit(hub, clone, env)
    [at_call] = pushes(hub)
    assert hub.calls[at_call] == ["git", "push", "--quiet", "--no-follow-tags",
                                  "--recurse-submodules=no", "origin",
                                  f"{head}:refs/heads/queue/issue-42"]
    given = hub.envs[at_call]
    count = int(given["GIT_CONFIG_COUNT"])
    settings = {given[f"GIT_CONFIG_KEY_{n}"]: given[f"GIT_CONFIG_VALUE_{n}"]
                for n in range(count)}
    assert settings == q.PUSH_SETTINGS and settings["core.hooksPath"] == os.devnull
    assert settings["push.default"] == "nothing"
    assert given["GIT_NO_REPLACE_OBJECTS"] == "1"
    assert all(e and e.get("GIT_NO_REPLACE_OBJECTS") == "1"
               for c, e in zip(hub.calls, hub.envs) if c[0] == "git")


def _rival_branch(clone, tmp_path):
    """Somebody else pushes a different commit to the same branch name."""
    other = tmp_path / "rival"
    git(tmp_path, "clone", "-q", str(tmp_path / "origin.git"), str(other))
    git(other, "checkout", "-q", "-b", "queue/issue-42")
    theirs = commit(other, "theirs.txt", "theirs\n", "someone else's work")
    git(other, "push", "-q", "origin", "queue/issue-42")
    return theirs


@pytest.mark.parametrize("key, value", [
    ("remote.origin.push", "+refs/heads/queue/issue-42:refs/heads/queue/issue-42"),
    ("remote.origin.push", "+refs/heads/*:refs/heads/*"),
    ("remote.origin.push", "+refs/heads/queue/issue-42:refs/heads/main"),
    ("remote.origin.push", "refs/heads/queue/issue-42:refs/heads/main"),
    ("push.default", "matching"),
    ("remote.origin.mirror", "true"),
])
def test_a_setting_of_the_clone_cannot_force_the_push_or_send_it_elsewhere(
        hub, clone, env, tmp_path, key, value):
    worked(hub, clone, env)
    theirs = _rival_branch(clone, tmp_path)
    main_before = on_origin(clone, "main")
    git(clone, "config", key, value)
    with pytest.raises(q.QueueError, match="git push failed"):
        submit(hub, clone, env)
    assert on_origin(clone, "main") == main_before
    assert on_origin(clone) == theirs, "someone else's commits were overwritten"
    assert hub.pulls == [] and hub.marks(42, "result") == []


@pytest.mark.parametrize("key, value", [
    ("remote.origin.push", "refs/heads/queue/issue-42:refs/heads/main"),
    ("push.default", "matching"),
])
def test_a_setting_of_the_clone_does_not_move_another_branch(hub, clone, env, key, value):
    tree = worked(hub, clone, env).worktree
    main_before = on_origin(clone, "main")
    git(clone, "config", key, value)
    assert submit(hub, clone, env).pushed
    assert on_origin(clone, "main") == main_before
    assert on_origin(clone) == git(tree, "rev-parse", "HEAD")


def test_a_commit_made_after_the_check_is_not_pushed(hub, clone, env):
    """The check reads the branch, then the push sends it. A commit that
    lands in between was never read, so it stays behind."""
    tree = worked(hub, clone, env).worktree
    checked = git(tree, "rev-parse", "HEAD")
    late = []

    def racing(cmd, **kw):
        if cmd[:2] == ["git", "push"] and not late:
            late.append(commit(tree, ".github/workflows/late.yml", "on: push\n", "late"))
        return hub(cmd, **kw)

    done = submit(hub, clone, env, runner=racing)
    assert late and on_origin(clone) == checked
    assert done.report.base_head.endswith(checked[:7])
    assert any("gained a commit after the push check" in line for line in done.lines)


def test_no_hook_of_the_clone_runs_at_the_push(hub, clone, env, tmp_path):
    """A hook is a program git runs at a push. A session can write one, so
    the queue's own push runs none; its own check has already read the
    branch."""
    worked(hub, clone, env)
    ran = tmp_path / "hook_ran"
    hooks = clone / ".git" / "hooks"
    hooks.mkdir(exist_ok=True)
    (hooks / "pre-push").write_text(f"#!/bin/sh\ntouch '{ran}'\nexit 1\n")
    (hooks / "pre-push").chmod(0o755)
    elsewhere = tmp_path / "other_hooks"
    elsewhere.mkdir()
    (elsewhere / "pre-push").write_text(f"#!/bin/sh\ntouch '{ran}'\nexit 1\n")
    (elsewhere / "pre-push").chmod(0o755)
    assert submit(hub, clone, env, dry_run=True).dry_run
    git(clone, "config", "core.hooksPath", str(elsewhere))
    assert submit(hub, clone, env).pushed
    assert not ran.exists()


def test_a_tag_is_not_pushed_with_the_branch(hub, clone, env):
    tree = worked(hub, clone, env).worktree
    git(tree, "tag", "-a", "v9", "-m", "a tag")
    git(clone, "config", "push.followTags", "true")
    assert submit(hub, clone, env).pushed
    assert not git(clone.parent / "origin.git", "tag", "--list").strip()


def test_a_git_too_old_to_take_settings_for_one_command_pushes_nothing(hub, clone, env):
    worked(hub, clone, env)

    def old_git(cmd, **kw):
        if cmd[:3] == ["git", "config", "--get"]:
            return hub._ok("\n")
        return hub(cmd, **kw)

    with pytest.raises(q.QueueError, match="older than version 2.31"):
        submit(hub, clone, env, runner=old_git)
    assert not on_origin(clone) and hub.pulls == []


def test_a_commit_shown_in_place_of_another_does_not_hide_what_is_pushed(hub, clone, env):
    """`git replace` makes this computer show one commit in place of
    another. The check and the push both read the real one."""
    tree = picked(hub, clone, env).worktree
    commit(tree, "src/table.py", "ROWS = 'samples'\n", NOTE)
    clean = git(tree, "rev-parse", "HEAD")
    git(tree, "reset", "-q", "--hard", "HEAD~1")
    commit(tree, ".github/workflows/ci.yml", "on: push\n", "Change the workflow")
    real = git(tree, "rev-parse", "HEAD")
    git(tree, "replace", real, clean)
    done = submit(hub, clone, env)
    assert done.result == q.RESULT_PERSON and not done.pushed and not on_origin(clone)


# ---- the names the commits carry ------------------------------------------------------------

def test_the_names_are_handed_over_before_the_push(hub, clone, env):
    worked(hub, clone, env)
    seen = []

    def agree(names):
        seen.append((list(names), len(pushes(hub)), len(hub.pulls)))
        return True

    assert submit(hub, clone, env, confirm=agree).pushed
    assert seen == [(["Test <test@example.invalid>"], 0, 0)]


@pytest.mark.parametrize("answer, said", [(None, "Nobody could be asked"),
                                          (False, "You did not agree"),
                                          ("yes", "Nobody could be asked")])
def test_without_a_yes_to_the_names_nothing_is_pushed_or_posted(hub, clone, env, sent, answer,
                                                                said):
    worked(hub, clone, env)
    writes = len(hub.writes())
    confirm = None if answer == "yes" else (lambda names: answer)
    with pytest.raises(q.QueueError, match=said) as stopped:
        submit(hub, clone, env, sent, confirm=confirm)
    assert "Test <test@example.invalid>" in str(stopped.value)
    assert not on_origin(clone) and len(hub.writes()) == writes and sent == []
    assert issue(hub).state == q.STATE_CLAIMED
    assert submit(hub, clone, env, sent).pushed           # and the next run goes through


def test_a_dry_run_shows_the_names_and_asks_nobody(hub, clone, env):
    worked(hub, clone, env)
    done = submit(hub, clone, env, dry_run=True, confirm=None)
    assert any("Test <test@example.invalid>" in line for line in done.lines)


def test_a_claim_this_account_holds_from_another_computer_stops_the_submit(hub, clone, env):
    worked(hub, clone, env)
    hub.minute += 300                                   # this clone's four hours ran out
    hub.claim(42, hub.minute - 1, login="tim", claim_id="elsewhere")
    writes = len(hub.writes())
    with pytest.raises(q.ClaimLost, match="another computer"):
        submit(hub, clone, env)
    assert len(hub.writes()) == writes and not on_origin(clone)


def test_nothing_posted_names_a_person_a_place_the_title_or_the_project(hub, clone, env, sent,
                                                                        tmp_path):
    worked(hub, clone, env, title="Add a QC table for cohort seven")
    before = len(posted(hub))
    done = submit(hub, clone, env, sent, tests="2 passed", unsure="The column name")
    texts = [json.dumps(body, ensure_ascii=False) for body in posted(hub)[before:]] + sent
    assert len(texts) >= 5                    # pull request, two comments, a label, Slack
    for text in texts:
        assert "@" not in text
        assert "cohort seven" not in text and "proj" not in text
        assert "localuser" not in text and "labserver" not in text
        assert str(tmp_path) not in text and "userhome" not in text
        assert "tim" not in text.replace("time", "")
    assert all("@" not in value for value in map(str, done.report.to_dict().values()))


def test_a_finished_issue_is_not_ready_again_and_its_worktree_can_be_cleaned(hub, clone, env):
    tree = worked(hub, clone, env).worktree
    submit(hub, clone, env)
    with pytest.raises(q.QueueError, match="cannot be picked"):
        q.pick(O, N, 42, repo_path=clone, runner=hub, env=env, projects=[project()])
    q.clean(clone, 42, runner=hub, env=env)
    assert not tree.exists()


# ---- running it again -----------------------------------------------------------------------

def test_a_second_run_posts_nothing_twice(hub, clone, env, sent):
    worked(hub, clone, env)
    first = submit(hub, clone, env, sent)
    writes = len(hub.writes())
    again = submit(hub, clone, env, sent)
    assert again.already and again.result == q.RESULT_REVIEW
    assert again.report.to_dict() == first.report.to_dict()
    assert again.pull_request == first.pull_request
    assert len(hub.writes()) == writes and len(sent) == 1
    assert any("already carries this run's result" in line for line in again.lines)


@pytest.mark.parametrize("broken", ["POST pulls", "POST issues/57/comments",
                                    "POST issues/42/comments"])
def test_a_run_that_failed_part_way_is_finished_by_the_next(hub, clone, env, sent, broken):
    worked(hub, clone, env)
    hub.fail[broken] = "gh: Server Error (HTTP 500)"
    with pytest.raises(q.QueueError):
        submit(hub, clone, env, sent)
    assert on_origin(clone)                    # the push came first, and stays
    assert hub.marks(42, "result") == [] and sent == []
    hub.fail.clear()
    done = submit(hub, clone, env, sent)
    assert done.result == q.RESULT_REVIEW and not done.already
    assert len(hub.pulls) == 1 and len(hub.issues[57]["comments"]) == 1
    assert len(hub.marks(42, "result")) == 1 and len(sent) == 1
    assert len([c for c in hub.issues[42]["comments"]
                if c["body"].startswith(q.REPORT_HEADING)]) == 1


def test_a_lost_record_does_not_cause_a_second_result(hub, clone, env, sent):
    worked(hub, clone, env)
    submit(hub, clone, env, sent)
    q._update_record(clone, 42, env, state=q.STATE_CLAIMED, report=None, report_text="",
                     note_posted=True)
    writes = len(hub.writes())
    again = submit(hub, clone, env, sent)
    assert again.already and len(hub.writes()) == writes
    assert q.read_record(clone, 42, env)["state"] == "needs_review"


def test_a_slack_note_that_failed_is_sent_by_the_next_run(hub, clone, env):
    worked(hub, clone, env)

    def broken(text):
        raise RuntimeError("no network")
    done = q.submit(O, N, 42, repo_path=clone, runner=hub, env=env, projects=[project()],
                    note=broken, confirm=lambda names: True)
    assert done.result == q.RESULT_REVIEW
    assert any(line.startswith("Slack: not posted (RuntimeError") for line in done.lines)
    assert "note_posted" not in q.read_record(clone, 42, env)
    sent = []
    submit(hub, clone, env, sent)
    assert len(sent) == 1


# ---- the claim, read again ------------------------------------------------------------------

def test_a_claim_now_held_by_another_account_stops_the_submit(hub, clone, env):
    worked(hub, clone, env)
    hub.minute += 300                                   # the four hours ran out
    hub.claim(42, hub.minute - 1, login="bob", claim_id="theirs")
    writes = len(hub.writes())
    with pytest.raises(q.ClaimLost, match="held by another account"):
        submit(hub, clone, env)
    assert len(hub.writes()) == writes and not on_origin(clone)


def test_a_lapsed_claim_that_nobody_took_is_claimed_again(hub, clone, env):
    worked(hub, clone, env)
    hub.minute += 300
    done = submit(hub, clone, env)
    claims = hub.marks(42, "claim")
    assert len(claims) == 2 and claims[1]["lease_min"] == q.RECLAIM_MINUTES
    assert hub.marks(42, "result")[0]["id"] == claims[1]["id"]
    assert done.result == q.RESULT_REVIEW
    assert any("claimed again" in line for line in done.lines)


def test_a_lapsed_claim_on_an_issue_that_changed_cannot_be_taken_again(hub, clone, env):
    worked(hub, clone, env)
    hub.minute += 300
    hub.issues[42]["body"] = "Something else entirely."
    writes = len(hub.writes())
    with pytest.raises(q.QueueError, match="ran out and it cannot be claimed again"):
        submit(hub, clone, env)
    assert len(hub.writes()) == writes


def test_text_changed_while_claimed_is_said_in_the_report(hub, clone, env):
    worked(hub, clone, env)
    hub.issues[42]["body"] = "Please add it. And one more thing."
    done = submit(hub, clone, env)
    assert dict(done.report.rows())["Stamped text"].endswith("CHANGED since it was stamped")
    assert any("changed after it was stamped" in line for line in done.lines)


# ---- a branch that is not ready to go -------------------------------------------------------

def _untracked(hub, clone, tree):
    (tree / "scratch.txt").write_text("left over\n")


def _wrong_branch(hub, clone, tree):
    git(tree, "checkout", "-q", "-b", "elsewhere")


def _other_base(hub, clone, tree):
    git(clone, "checkout", "-q", "-b", "side")
    other = commit(clone, "side.txt", "x\n", "not an ancestor")
    git(clone, "checkout", "-q", "main")
    q._update_record(clone, 42, {"MURMURENT_HOME": str(clone.parent / "home")}, base=other)


def _other_remote(hub, clone, tree):
    hub.remote_url = "git@github.com:somebody-else/n.git"


def _no_review_rule(hub, clone, tree):
    hub.rules = []


@pytest.mark.parametrize("spoil, word", [
    (_untracked, "1 change.* not committed"),
    (_wrong_branch, "not on the branch queue/issue-42"),
    (_other_base, "does not descend from the commit recorded"),
    (_other_remote, "would not go to o/n"),
    (_no_review_rule, "the queue is stopped"),
])
def test_submit_refuses_and_posts_nothing(hub, clone, env, spoil, word):
    tree = worked(hub, clone, env).worktree
    spoil(hub, clone, tree)
    writes = len(hub.writes())
    with pytest.raises(q.QueueError, match=word):
        submit(hub, clone, env)
    assert len(hub.writes()) == writes and not on_origin(clone)
    assert q.read_record(clone, 42, env)["state"] == q.STATE_CLAIMED


def test_an_empty_branch_is_refused(hub, clone, env):
    picked(hub, clone, env)
    with pytest.raises(q.QueueError, match="holds no commit"):
        submit(hub, clone, env)
    assert hub.marks(42, "result") == []


def test_submit_without_a_pick_on_this_computer_is_refused(hub, clone, env):
    hub.add(42)
    hub.stamp(42)
    with pytest.raises(q.QueueError, match="no record of picking #42"):
        submit(hub, clone, env)
    assert hub.writes() == []


def test_a_worktree_that_is_gone_is_refused(hub, clone, env):
    tree = worked(hub, clone, env).worktree
    git(clone, "worktree", "remove", "--force", str(tree))
    with pytest.raises(q.QueueError, match="worktree of #42 is gone"):
        submit(hub, clone, env)


def test_submit_refuses_when_murmurent_runs_from_the_worktree(hub, clone, env, monkeypatch):
    worked(hub, clone, env)
    monkeypatch.setattr(gate, "loaded_from", lambda worktree: True)
    writes = len(hub.writes())
    with pytest.raises(q.QueueError, match="usual murmurent command"):
        submit(hub, clone, env)
    assert len(hub.writes()) == writes and not on_origin(clone)


# ---- the push check stops the push ----------------------------------------------------------

def test_a_change_to_what_runs_elsewhere_needs_a_person_and_is_not_pushed(hub, clone, env,
                                                                          sent):
    tree = worked(hub, clone, env).worktree
    commit(tree, "pyproject.toml", "[project]\nname = 'x'\n", "Change the packaging")
    commit(tree, ".github/workflows/ci.yml", "on: push\n", "Change the workflow")
    done = submit(hub, clone, env, sent)
    assert done.result == q.RESULT_PERSON and not done.pushed
    assert not on_origin(clone) and hub.pulls == []
    body = hub.issues[42]["comments"][-1]["body"]
    assert "touches 2 files that decide what runs on other people's computers" in body
    assert "4 commits read; 2 sensitive paths; nothing skipped; not pushed" in body
    assert "pyproject" not in body and ".github" not in body
    assert any("pyproject.toml" in line for line in done.lines)
    assert hub.marks(42, "result")[0]["result"] == "NEEDS PERSON"
    assert hub.issues[42]["labels"] == [q.LABEL_PERSON]
    assert issue(hub).state == q.STATE_PERSON
    assert sent == ["Shared issue queue: issue #42, NEEDS PERSON. A person's decision is "
                    "needed; see the issue."]
    with pytest.raises(q.QueueError, match="never pushed"):
        q.clean(clone, 42, runner=hub, env=env)          # the work is kept for the person


@pytest.mark.parametrize("name, text", [
    ("src/key.py", "TOKEN = '" + "ghp_" + "a1B2" * 9 + "'\n"),
    ("src/where.py", "DATA = '{home}/data'\n"),
    ("src/who.py", "# written by localuser\n"),
    ("src/host.py", "SERVER = 'labserver'\n"),
])
def test_a_secret_or_this_computer_s_names_fail_the_run_and_are_not_pushed(hub, clone, env,
                                                                           name, text):
    tree = worked(hub, clone, env).worktree
    text = text.format(home=env["HOME"])
    commit(tree, name, text, "Add it")
    done = submit(hub, clone, env)
    assert done.result == q.RESULT_FAILED and not done.pushed
    assert not on_origin(clone) and hub.pulls == []
    body = hub.issues[42]["comments"][-1]["body"]
    assert "The push check stopped the branch" in body
    assert re.search(r"; \d problems? found; not pushed", body)
    for secret in ("ghp_", env["HOME"], "localuser", "labserver", name):
        assert secret not in body
    assert hub.issues[42]["labels"] == [q.LABEL_PERSON]


def test_a_symbolic_link_fails_the_run(hub, clone, env):
    tree = worked(hub, clone, env).worktree
    (tree / "link.md").symlink_to("README.md")
    git(tree, "add", "-A")
    git(tree, "commit", "-q", "-m", "Add a link")
    assert submit(hub, clone, env).result == q.RESULT_FAILED
    assert not on_origin(clone)


def test_the_repository_s_own_stop_list_comes_from_the_default_branch(hub, clone, env):
    hub.files[".murmurent.yaml"] = ("queue:\n  enabled: on\n  needs_person_paths: "
                                    "['exp/shared/']\n")
    tree = worked(hub, clone, env).worktree
    commit(tree, "exp/shared/run.py", "a = 1\n", "Change shared code")
    assert submit(hub, clone, env).result == q.RESULT_PERSON


def test_the_ignore_list_comes_from_the_default_branch_on_github(hub, clone, env):
    hub.files[".gitignore"] = "*.tmp\n"                 # the local copy only ignores *.log
    tree = worked(hub, clone, env).worktree
    commit(tree, "notes.tmp", "x\n", "Add notes")
    done = submit(hub, clone, env)
    assert done.result == q.RESULT_FAILED
    assert any(".gitignore ignores: notes.tmp" in line for line in done.lines)


def test_the_names_the_commits_are_signed_with_are_shown_before_the_push(hub, clone, env):
    worked(hub, clone, env)
    done = submit(hub, clone, env, dry_run=True)
    assert any("Test <test@example.invalid>" in line for line in done.lines)


# ---- a person is needed, or it cannot be done -----------------------------------------------

def test_needs_person_posts_the_question_and_pushes_nothing(hub, clone, env, sent):
    tree = worked(hub, clone, env).worktree
    (tree / "half.txt").write_text("not committed, and that is fine here\n")
    done = submit(hub, clone, env, sent, needs_person="Should missing values be NA or blank?")
    assert done.result == q.RESULT_PERSON and not done.pushed
    assert not on_origin(clone) and hub.pulls == []
    body = hub.issues[42]["comments"][-1]["body"]
    assert "Question for a person: Should missing values be NA or blank?" in body
    assert "Push check    not run: nothing was pushed" in body
    assert hub.marks(42, "result")[0]["result"] == "NEEDS PERSON"
    assert hub.issues[42]["labels"] == [q.LABEL_PERSON]
    assert q.read_record(clone, 42, env)["state"] == q.STATE_PERSON
    assert len(sent) == 1


def test_failed_posts_the_reason_and_pushes_nothing(hub, clone, env):
    picked(hub, clone, env)                             # no commit at all is fine here
    done = submit(hub, clone, env, failed="The writer has no hook for extra columns")
    assert done.result == q.RESULT_FAILED
    body = hub.issues[42]["comments"][-1]["body"]
    assert "Why it failed: The writer has no hook for extra columns" in body
    assert q.read_record(clone, 42, env)["state"] == "failed"
    assert issue(hub).state == q.STATE_PERSON and not on_origin(clone)


def test_after_a_person_stamps_again_the_issue_is_ready(hub, clone, env):
    worked(hub, clone, env)
    submit(hub, clone, env, needs_person="NA or blank?")
    hub.issues[42]["body"] += "\n\nAnswer: use NA."
    hub.stamp(42, minutes=hub.minute + 1)
    assert issue(hub).state == q.STATE_READY


@pytest.mark.parametrize("option, text, word", [
    ("tests", "see src/out/log.txt", "file path"),
    ("unsure", "ask @pi", "an @"),
    ("needs_person", "see https://example.org", "web address"),
    ("failed", "two\nlines", "one line"),
    ("tests", "x" * 201, "limit is 200"),
    ("unsure", "hidden\u200bword", "cannot see"),
    ("tests", "token " + "ghp_" + "a1B2" * 9, "looks like a secret"),
    ("unsure", "ran as localuser", "login"),
])
def test_free_text_is_screened_before_anything_is_done(hub, clone, env, option, text, word):
    worked(hub, clone, env)
    writes = len(hub.writes())
    with pytest.raises(q.QueueError, match=word):
        submit(hub, clone, env, **{option: text})
    assert len(hub.writes()) == writes


def test_needs_person_and_failed_together_are_refused(hub, clone, env):
    worked(hub, clone, env)
    with pytest.raises(q.QueueError, match="not both"):
        submit(hub, clone, env, needs_person="a", failed="b")


# ---- dry run --------------------------------------------------------------------------------

def test_dry_run_shows_everything_and_changes_nothing(hub, clone, env, sent):
    worked(hub, clone, env)
    writes, record = len(hub.writes()), q.read_record(clone, 42, env)
    done = submit(hub, clone, env, sent, tests="2 passed", dry_run=True)
    assert done.dry_run and done.result == q.RESULT_REVIEW and not done.pushed
    text = "\n".join(done.lines)
    assert "Would push the commit " in text and "to the branch queue/issue-42 of o/n" in text
    assert "Shared issue queue: issue #42" in text and "Refs #42" in text
    assert "Tests after   2 passed   (as reported by the session)" in text
    assert text.rstrip().endswith("Nothing was changed.")
    assert len(hub.writes()) == writes and sent == [] and not on_origin(clone)
    assert q.read_record(clone, 42, env) == record
    assert issue(hub).state == q.STATE_CLAIMED


def test_dry_run_of_a_branch_the_check_would_stop(hub, clone, env):
    tree = worked(hub, clone, env).worktree
    commit(tree, "conftest.py", "import os\n", "Change what the tests load")
    writes = len(hub.writes())
    done = submit(hub, clone, env, dry_run=True)
    assert done.result == q.RESULT_PERSON and len(hub.writes()) == writes
    assert hub.marks(42, "result") == []
    assert any(line.strip() == "conftest.py" for line in done.lines)


def test_dry_run_does_not_claim_a_lapsed_issue(hub, clone, env):
    worked(hub, clone, env)
    hub.minute += 300
    done = submit(hub, clone, env, dry_run=True)
    assert len(hub.marks(42, "claim")) == 1
    assert any("would claim it again" in line for line in done.lines)


# ---- the pull request -----------------------------------------------------------------------

def test_a_repository_without_draft_pull_requests_stops_and_says_so(hub, clone, env):
    worked(hub, clone, env)
    hub.drafts_supported = False
    with pytest.raises(q.QueueError, match="no draft pull requests"):
        submit(hub, clone, env)
    assert hub.pulls == [] and hub.marks(42, "result") == []


def test_a_closed_pull_request_for_the_branch_stops_the_submit(hub, clone, env):
    worked(hub, clone, env)
    hub.pulls.append({"number": 9, "html_url": "https://github.com/o/n/pull/9",
                      "state": "closed", "head": {"ref": "queue/issue-42"}})
    with pytest.raises(q.QueueError, match="already exists and is closed"):
        submit(hub, clone, env)
    assert hub.marks(42, "result") == []


def test_a_pull_request_of_another_branch_is_not_mistaken_for_this_one(hub, clone, env):
    worked(hub, clone, env)
    hub.pulls.append({"number": 9, "html_url": "https://github.com/o/n/pull/9",
                      "state": "open", "head": {"ref": "x/queue/issue-42"}})
    done = submit(hub, clone, env)
    assert done.pull_request.endswith("/pull/58") and len(hub.pulls) == 2


def test_words_from_the_design_note_are_made_safe_for_the_description(hub, clone, env):
    tree = picked(hub, clone, env).worktree
    commit(tree, "a.py", "a = 1\n",
           "Add a\n\nThanks @alice, this fixes #7.\n<!-- unseen --> <details>more</details>\n"
           "zero\u200bwidth\n\nCo-Authored-By: Someone <someone@example.invalid>")
    done = submit(hub, clone, env)
    body = hub.pulls[0]["body"]
    assert "Thanks [removed] this fixes issue 7." in body
    assert "&lt;!-- unseen --> [removed]" in body and "zerowidth" in body
    assert "@" not in body and "<" not in body and "Co-Authored" not in body
    assert body.count("#") == 3                             # one heading and Refs #42
    assert "Where the note reads [removed]" in body
    assert any("closing word" in line for line in done.lines)


LEAKY = (
    "Add the table for Add a QC table for cohort seven\n\n"
    "Approach: copy the layout of /opt/shared/cohorts/patients_2026.csv into the writer,\n"
    "as in exp/3_qc and ~somebody/notes. Part of proj. See https://tracker.example.org/wiki\n"
    "and ![chart](https://img.example.org/c.png?d=1) and [the doc](www.example.org/d) and\n"
    "bit.ly/abc and 10.20.30.40 and files.example.org:8443.\n"
    "Fixes https://github.com/o/n/issues/7 and fixes GH-4. See o/n/pull/9.\n"
    "Closes #11, resolves o/n#12, fixed: #13.\n")


def test_the_description_carries_no_address_path_title_or_project(hub, clone, env):
    """The only words of the session in the description are the design
    note, and everything that should not be posted is taken out of it."""
    picked(hub, clone, env, title="Add a QC table for cohort seven")
    tree = q.worktree_path(clone, 42)
    commit(tree, "a.py", "a = 1\n", LEAKY)
    commit(tree, "b.py", "b = 1\n", "See https://second.example.org/x for proj")
    submit(hub, clone, env)
    body = hub.pulls[0]["body"]
    for needle in ("cohort seven", "proj", "/opt/shared", "patients_2026", "exp/3_qc",
                   "somebody", "example.org", "://", "www.", "bit.ly", "10.20.30.40", "8443",
                   "o/n", "![", "](", "second"):
        assert needle not in body, needle
    assert "Approach: copy the layout of [removed] into the writer," in body
    closing = re.findall(
        r"(?i)\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?):?\s+"
        r"(?:#\d+|GH-\d+|[\w.-]+/[\w.-]+#\d+|https://github\.com/\S+/issues/\d+)", body)
    assert closing == [] and re.findall(r"#\d+", body) == ["#42"]
    assert "Refs #42" in body


def test_unreadable_project_records_stop_the_description(hub, clone, env, monkeypatch):
    worked(hub, clone, env)
    real = q.owning
    calls = []

    def broken(*a, **k):
        calls.append(1)
        if len(calls) > 2:                      # the decision and the roster read them first
            raise OSError("no such folder")
        return real(*a, **k)

    monkeypatch.setattr(q, "owning", broken)
    try:
        submit(hub, clone, env)
    except q.QueueError as exc:
        assert "project records could not be read" in str(exc)
        assert not on_origin(clone) and hub.pulls == []


def test_a_first_commit_without_a_body_is_said_to_have_no_design_note(hub, clone, env):
    tree = picked(hub, clone, env).worktree
    commit(tree, "a.py", "a = 1\n", "Add a")
    submit(hub, clone, env)
    assert "there is no design note" in hub.pulls[0]["body"]


def test_pull_request_text_cuts_a_very_long_note():
    title, body = q.pull_request_text(7, ["Subject\n\n" + "word " * 2000] + ["s"] * 40,
                                      local={"folders": [], "words": []})
    assert title == "Shared issue queue: issue #7"
    assert "(cut here; the rest is in the commit message)" in body
    assert len(body) < 5000 and "Refs #7" in body


def test_pull_request_text_takes_out_the_title_and_the_names_it_is_given():
    _, body = q.pull_request_text(
        7, ["Subject\n\nApproach: for ADD the\tQC  table, in atlas_one and Atlas_Two."],
        title="Add the QC table", names=["atlas_one", "atlas_two"],
        local={"folders": [], "words": []})
    assert "Approach: for [removed], in [removed] and [removed]." in body
