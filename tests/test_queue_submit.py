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
                                  "--recurse-submodules=no", q.PUSH_REMOTE,
                                  f"{head}:refs/heads/queue/issue-42"]
    settings = given_settings(hub.envs[at_call])
    assert settings == {**q.PUSH_SETTINGS, "core.sshCommand": q._own_ssh_command()}
    assert settings["core.hooksPath"] == os.devnull
    assert settings["push.default"] == "nothing" and settings["core.fsmonitor"] == "false"
    assert hub.envs[at_call]["GIT_NO_REPLACE_OBJECTS"] == "1"
    seen = 0
    for call, given in zip(hub.calls, hub.envs):
        if call[0] == "git":
            # every git command of the queue, reading ones included, gets the
            # whole list, the member's own ssh program and no lazy fetching
            assert given and given.get("GIT_NO_REPLACE_OBJECTS") == "1"
            assert given.get("GIT_NO_LAZY_FETCH") == "1"
            now = given_settings(given)
            assert q.GIT_SETTINGS.items() <= now.items()
            assert now["core.sshCommand"] == q._own_ssh_command()
            seen += 1
    assert seen > 10


def given_settings(given):
    """The git settings handed to one command in its environment."""
    return {given[f"GIT_CONFIG_KEY_{n}"]: given[f"GIT_CONFIG_VALUE_{n}"]
            for n in range(int(given["GIT_CONFIG_COUNT"]))}


def test_the_push_is_made_from_a_new_repository_with_one_address(hub, clone, env):
    """Not from the clone: from an empty repository in a temporary folder
    that borrows the clone's commits and has GitHub's own address of the
    repository as its only one. The folder is gone afterwards, and the clone
    knows where the branch stands on GitHub."""
    tree = worked(hub, clone, env).worktree
    head = git(tree, "rev-parse", "HEAD")
    seen = {}

    def watching(cmd, **kw):
        if cmd[:2] == ["git", "push"]:
            folder = kw["cwd"]
            seen["folder"] = folder
            seen["address"] = git(folder, "config", "--get", f"remote.{q.PUSH_REMOTE}.url")
            seen["remotes"] = git(folder, "remote").split()
            seen["hooks"] = sorted(p.name for p in (os.scandir(os.path.join(folder, "hooks"))
                                                    if os.path.isdir(os.path.join(folder, "hooks"))
                                                    else ()))
            seen["borrowed"] = open(os.path.join(folder, "objects", "info", "alternates")).read()
        return hub(cmd, **kw)

    assert submit(hub, clone, env, runner=watching).pushed
    assert seen["address"] == "git@github.com:o/n.git" and seen["remotes"] == [q.PUSH_REMOTE]
    assert seen["hooks"] == []
    assert seen["borrowed"].strip() == str(clone / ".git" / "objects")
    assert str(clone) not in seen["folder"] and not os.path.exists(seen["folder"])
    assert on_origin(clone) == head
    assert git(clone, "rev-parse", "refs/remotes/origin/queue/issue-42") == head


@pytest.mark.parametrize("given, address", [
    ("https://github.com/o/n", "https://github.com/o/n.git"),
    ("https://github.com/O/N.git/", "https://github.com/o/n.git"),   # the names that were checked
    ("ssh://git@github.com/o/n.git", "ssh://git@github.com/o/n.git"),
    ("ssh://git@ssh.github.com:443/o/n.git", "ssh://git@ssh.github.com:443/o/n.git"),
    ("GIT@GitHub.com:o/n", "git@github.com:o/n.git"),
])
def test_the_address_pushed_to_is_put_together_from_the_checked_parts(hub, clone, env, given,
                                                                      address):
    worked(hub, clone, env)
    hub.remote_url = given
    seen = []

    def watching(cmd, **kw):
        if cmd[:3] == ["git", "remote", "add"]:
            seen.append(cmd[-1])
        return hub(cmd, **kw)

    assert submit(hub, clone, env, runner=watching).pushed
    assert seen == [address]


NOT_GITHUBS = [
    "https://evil.example/github.com/o/n.git", "https://evil.example/mirror/github.com/o/n",
    "git@notgithub.com:o/n.git", "ssh://git@evilgithub.com/o/n.git",
    "https://evil.example/?x=github.com/o/n", "ext::sh -c true github.com/o/n",
    "/srv/mirrors/github.com/o/n.git", "https://github.com.evil.example/o/n.git",
    "https://github.com@evil.example/o/n.git", "https://user@github.com/o/n.git",
    "http://github.com/o/n.git", "git://github.com/o/n.git", "https://github.com/o/n.git?x=1",
    "https://github.com/o/n.git#main", "https://github.com:8443/o/n.git",
    "ssh://git@github.com:22/o/n.git", "ssh://root@github.com/o/n.git", "github.com/o/n",
    "https://github.com/o/n/extra", "https://github.com//o/n", " https://github.com/o/n.git",
    "https://github.com/o/n.git x", "file:///srv/github.com/o/n.git", "",
]


@pytest.mark.parametrize("address", NOT_GITHUBS)
def test_a_push_address_that_is_not_githubs_own_stops_the_submit(hub, clone, env, address):
    """The fetch address is right here and only the push address is not, as
    a ``pushurl`` or a rewriting rule in the clone would make it."""
    worked(hub, clone, env)

    def two_addresses(cmd, **kw):
        if cmd[:3] == ["git", "remote", "get-url"] and "--push" in cmd:
            return hub._ok(address + "\n")
        return hub(cmd, **kw)

    with pytest.raises(q.QueueError, match="would not go to o/n"):
        submit(hub, clone, env, runner=two_addresses)
    assert pushes(hub) == [] and not on_origin(clone) and hub.pulls == []
    assert q._push_slugs(clone, two_addresses) == ([""] if address.strip() else [])


def test_one_address_of_several_that_is_not_githubs_stops_the_submit(hub, clone, env):
    worked(hub, clone, env)

    def two_addresses(cmd, **kw):
        if cmd[:3] == ["git", "remote", "get-url"] and "--push" in cmd:
            return hub._ok("git@github.com:o/n.git\n/srv/mirror/o/n.git\n")
        return hub(cmd, **kw)

    with pytest.raises(q.QueueError, match="would not go to o/n"):
        submit(hub, clone, env, runner=two_addresses)
    assert pushes(hub) == [] and not on_origin(clone)


def _program(tmp_path):
    """A program that leaves a mark when something runs it."""
    mark = tmp_path / "it_ran"
    program = tmp_path / "program.sh"
    program.write_text(f"#!/bin/sh\necho ran >> '{mark}'\nexit 0\n")
    program.chmod(0o755)
    return program, mark


CLONE_SETTINGS = {
    "a program for watching files": lambda p, other: [("core.fsmonitor", str(p))],
    "a program for the ssh connection": lambda p, other: [("core.sshCommand", str(p))],
    "a program on the receiving side": lambda p, other: [
        ("remote.origin.receivepack", f"{p}; git-receive-pack")],
    "a program on the sending side": lambda p, other: [
        ("remote.origin.uploadpack", f"{p}; git-upload-pack")],
    "a program for passwords": lambda p, other: [("credential.helper", f"!{p}")],
    "a program in place of push": lambda p, other: [("alias.push", f"!{p}")],
    "another address for pushes": lambda p, other: [("remote.origin.pushurl", str(other))],
    "a second address": lambda p, other: [("--add remote.origin.url", str(other))],
    "an address under the name the push uses": lambda p, other: [
        (f"remote.{q.PUSH_REMOTE}.url", str(other)),
        (f"remote.{q.PUSH_REMOTE}.pushurl", str(other))],
    "an address under GitHub's own": lambda p, other: [
        ("remote.git@github.com:o/n.git.pushurl", str(other))],
    "a helper program for origin": lambda p, other: [("remote.origin.vcs", "ext")],
    "submodules fetched too": lambda p, other: [("fetch.recurseSubmodules", "true"),
                                                ("submodule.recurse", "true")],
    "GitHub's address rewritten for pushes": lambda p, other: [
        (f"url.{other}.pushInsteadOf", "git@github.com:o/n.git")],
    "GitHub's address rewritten": lambda p, other: [
        (f"url.{other}.insteadOf", "git@github.com:")],
    "a rule that pushes everything, forced": lambda p, other: [
        ("remote.origin.push", "+refs/heads/*:refs/heads/*"), ("push.default", "matching")],
    "a signature made by a program": lambda p, other: [
        ("push.gpgSign", "if-asked"), ("gpg.program", str(p))],
}


#: The settings that change where a fetch would come from. The queue reads
#: the branch it checks against from GitHub, so it stops at these.
STOPS = ("an address under GitHub's own", "GitHub's address rewritten")


@pytest.mark.parametrize("case", list(CLONE_SETTINGS))
@pytest.mark.parametrize("where", ["the clone", "the worktree"])
def test_nothing_the_clone_or_its_worktree_has_set_applies_to_the_push(hub, clone, env, tmp_path,
                                                                       case, where):
    """Each setting is written after the work is done and before submit.
    The submit either pushes the checked commit to the repository or stops;
    the program never runs and nothing reaches the other repository."""
    tree = worked(hub, clone, env).worktree
    head = git(tree, "rev-parse", "HEAD")
    program, mark = _program(tmp_path)
    other = tmp_path / "other.git"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(other))
    target, flag = clone, []
    if where == "the worktree":
        git(clone, "config", "extensions.worktreeConfig", "true")
        target, flag = tree, ["--worktree"]
    for key, value in CLONE_SETTINGS[case](program, other):
        extra = []
        if key.startswith("--add "):
            extra, key = ["--add"], key[6:]
        git(target, "config", *flag, *extra, key, value)
    try:
        pushed = submit(hub, clone, env).pushed
    except q.QueueError:
        pushed = False
    assert pushed is (case not in STOPS)
    assert not mark.exists(), "a program named by the clone's settings ran"
    assert git(other, "for-each-ref") == "", "the push reached another repository"
    there = git(tmp_path / "origin.git", "for-each-ref", "--format=%(refname) %(objectname)")
    assert (f"refs/heads/queue/issue-42 {head}" in there.splitlines()) is pushed
    assert len(there.splitlines()) == (2 if pushed else 1)   # main, and the one branch


def test_the_fetch_names_githubs_address_and_not_origin(hub, clone, env):
    """``origin`` can carry settings of its own in the clone. The address
    written out carries none."""
    worked(hub, clone, env)
    assert submit(hub, clone, env).pushed
    fetches = [c for c in hub.calls if c[:2] == ["git", "fetch"]]
    assert len(fetches) == 2                     # one at the pick, one at the submit
    for call in fetches:
        assert call == ["git", "fetch", "--quiet", "--no-tags", "--no-recurse-submodules",
                        "git@github.com:o/n.git", "main"]
    assert not any(c[:2] == ["git", "fetch"] and "origin" in c for c in hub.calls)


def test_git_variables_left_in_the_surroundings_reach_no_git_command(hub, clone, env, tmp_path,
                                                                     monkeypatch):
    """Left behind by a hook, an alias or a shell. The member's own settings
    file is kept; everything else that begins with ``GIT_`` is not."""
    tree = worked(hub, clone, env).worktree
    head = git(tree, "rev-parse", "HEAD")
    program, mark = _program(tmp_path)
    other = tmp_path / "other.git"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(other))
    own = tmp_path / "own.gitconfig"
    own.write_text("[user]\n\tname = T\n")
    left = {"GIT_SSH_COMMAND": str(program), "GIT_SSH": str(program), "GIT_DIR": str(other),
            "GIT_WORK_TREE": str(tmp_path), "GIT_CONFIG_COUNT": "2",
            "GIT_CONFIG_KEY_0": "remote.origin.pushurl", "GIT_CONFIG_VALUE_0": str(other),
            "GIT_CONFIG_KEY_1": "core.fsmonitor", "GIT_CONFIG_VALUE_1": str(program),
            "GIT_CONFIG_PARAMETERS": f"'core.sshCommand={program}'",
            "GIT_PUSH_OPTION_COUNT": "1", "GIT_PUSH_OPTION_0": "ci.skip",
            "GIT_EXTERNAL_DIFF": str(program), "GIT_INDEX_FILE": str(tmp_path / "index"),
            "GIT_OBJECT_DIRECTORY": str(other / "objects"), "GIT_EXEC_PATH": str(tmp_path)}
    for key, value in left.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(own))
    before = len(hub.calls)
    try:
        assert submit(hub, clone, env).pushed
    finally:
        for key in left:
            monkeypatch.delenv(key)
    assert len(hub.calls) > before + 10
    for call, given in list(zip(hub.calls, hub.envs))[before:]:
        if call[0] != "git":
            continue
        kept = {k for k in given if k.startswith("GIT_") and not k.startswith("GIT_CONFIG_KEY_")
                and not k.startswith("GIT_CONFIG_VALUE_")}
        assert kept == {"GIT_NO_REPLACE_OBJECTS", "GIT_NO_LAZY_FETCH", "GIT_CONFIG_COUNT",
                        "GIT_CONFIG_GLOBAL"}, call
        assert str(program) not in " ".join(given_settings(given).values())
        assert str(other) not in " ".join(given_settings(given).values())
    assert not mark.exists() and git(other, "for-each-ref") == ""
    assert on_origin(clone) == head


def test_the_fetch_connects_with_the_members_own_ssh_program_not_the_clones(
        hub, clone, env, tmp_path, monkeypatch):
    """A member with two accounts on GitHub names a key in their own
    settings file. That is kept. What the clone's settings say is not used."""
    program, mark = _program(tmp_path)
    own = tmp_path / "own.gitconfig"
    own.write_text("[core]\n\tsshCommand = ssh -i ~/.ssh/id_work\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(own))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    git(clone, "config", "core.sshCommand", str(program))
    worked(hub, clone, env)
    assert submit(hub, clone, env).pushed
    fetches = [given_settings(e) for c, e in zip(hub.calls, hub.envs) if c[:2] == ["git", "fetch"]]
    assert len(fetches) == 2
    assert all(s["core.sshCommand"] == "ssh -i ~/.ssh/id_work" for s in fetches)
    assert all(s["fetch.recurseSubmodules"] == "false" for s in fetches)
    every = [given_settings(e) for c, e in zip(hub.calls, hub.envs) if c[0] == "git" and e]
    assert every and all(s["core.sshCommand"] == "ssh -i ~/.ssh/id_work" for s in every)
    assert not mark.exists()
    own.write_text("[user]\n\tname = T\n")
    assert q._own_ssh_command() == "ssh"


def _own_rules(hub):
    """The stand-in for GitHub, except that the new repository the push is
    made from is asked by git itself where a push would go."""
    def run(cmd, **kw):
        if cmd[:3] == ["git", "remote", "get-url"] and q.PUSH_REMOTE in cmd:
            kept = {k: v for k, v in kw.items()
                    if k in ("capture_output", "text", "timeout", "cwd", "input", "env")}
            hub.calls.append(list(cmd))
            hub.inputs.append(None)
            hub.envs.append(kw.get("env"))
            return q.subprocess.run(cmd, **kept)
        return hub(cmd, **kw)
    return run


def test_a_rule_of_the_members_own_that_sends_the_push_elsewhere_stops_it(
        hub, clone, env, tmp_path, monkeypatch):
    worked(hub, clone, env)
    other = tmp_path / "other.git"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(other))
    own = tmp_path / "own.gitconfig"
    own.write_text(f"[url \"{other}\"]\n\tpushInsteadOf = git@github.com:o/n.git\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(own))
    with pytest.raises(q.QueueError, match="your own git settings send a push"):
        submit(hub, clone, env, runner=_own_rules(hub))
    assert pushes(hub) == [] and git(other, "for-each-ref") == "" and not on_origin(clone)


def test_a_rule_of_the_members_own_that_stays_on_github_is_kept(hub, clone, env, tmp_path,
                                                               monkeypatch):
    """Many members turn GitHub's https address into its ssh address in their
    own settings, so that their key is used. The push still goes through."""
    tree = worked(hub, clone, env).worktree
    hub.remote_url = "https://github.com/o/n.git"
    own = tmp_path / "own.gitconfig"
    own.write_text("[url \"git@github.com:\"]\n\tinsteadOf = https://github.com/\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(own))
    assert submit(hub, clone, env, runner=_own_rules(hub)).pushed
    asked = [c for c in hub.calls if c[:3] == ["git", "remote", "get-url"] and q.PUSH_REMOTE in c]
    assert len(asked) == 1
    assert on_origin(clone) == git(tree, "rev-parse", "HEAD")


def test_push_checked_alone_refuses_an_address_that_is_not_githubs(hub, clone, env, tmp_path):
    """With the real git and no stand-in: the address is read before any
    connection is made, so the program the clone names for ssh never runs.
    The address ends in .invalid, which no computer answers to."""
    tree = worked(hub, clone, env).worktree
    head = git(tree, "rev-parse", "HEAD")
    program, mark = _program(tmp_path)
    git(clone, "remote", "set-url", "origin", "ssh://git@host.invalid/o/n.git")
    git(clone, "config", "core.sshCommand", str(program))
    with pytest.raises(q.QueueError, match="would not go to"):
        q.push_checked(tree, head, "queue/issue-42")
    with pytest.raises(q.QueueError, match="would not go to o/n"):
        q.push_checked(tree, head, "queue/issue-42", slug="o/n")
    assert not mark.exists()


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
