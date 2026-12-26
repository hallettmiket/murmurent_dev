"""The hook that keeps a watch profile's approval a person's act."""

from __future__ import annotations

import io
import json

import pytest

from murmurent.core import watch as w
from murmurent.hooks import watch_approval_guard as g

STAMPED = """---
approved_by: '@pi'
approved: '2026-12-05'
approved_hash: 'abcdef0123456789'
goals:
  - goal: g
    searches: [a search]
---
"""
DRAFT = w.PROFILE_TEMPLATE


def _d(tool: str, **args) -> str:
    return g.evaluate({"tool_name": tool, "tool_input": args})["decision"]


def test_file_names_match_the_profile_code():
    assert g.PROFILE_FILENAMES == w.GUARDED_FILENAMES


# --- Write ---

@pytest.mark.parametrize("name", w.GUARDED_FILENAMES)
def test_write_of_a_stamped_profile_is_refused(name):
    assert _d("Write", file_path=f"/repo/{name}", content=STAMPED) == g.DENY


def test_write_of_a_draft_is_allowed():
    assert _d("Write", file_path="/repo/bookworm_watch.md", content=DRAFT) == g.ALLOW


@pytest.mark.parametrize("line", [
    "approved_by: '@pi'", "approved: 2026-12-05", 'approved_hash: "abc"',
    "  approved_hash: abc", "Approved_By: x", "'approved_hash': abc"])
def test_one_filled_stamp_line_is_enough(line):
    assert _d("Write", file_path="bookworm_watch.md", content=f"---\n{line}\n---\n") == g.DENY


@pytest.mark.parametrize("line", [
    "approved_by: ''", 'approved: ""', "approved_hash:", "approved_hash:   # filled by approve",
    "approved_by: ~", "approved: null"])
def test_an_empty_stamp_line_is_a_draft(line):
    assert _d("Write", file_path="bookworm_watch.md", content=f"---\n{line}\n---\n") == g.ALLOW


def test_other_files_are_not_its_business():
    assert _d("Write", file_path="/repo/notes.md", content=STAMPED) == g.ALLOW
    assert _d("Edit", file_path="/repo/README.md", old_string="a",
              new_string="approved_by: '@pi'") == g.ALLOW


# --- Edit ---

def test_edit_that_writes_a_stamp_is_refused():
    assert _d("Edit", file_path="/repo/bookworm_watch.md", old_string="approved_hash: ''",
              new_string="approved_hash: 'abc'") == g.DENY


def test_multiedit_that_writes_a_stamp_is_refused():
    assert _d("MultiEdit", file_path="/repo/lookout_profile.md", edits=[
        {"old_string": "x", "new_string": "y"},
        {"old_string": "approved_by: ''", "new_string": "approved_by: '@pi'"}]) == g.DENY


def test_edit_of_a_search_is_allowed():
    """Editing a search undoes the approval; that is the fingerprint's job."""
    assert _d("Edit", file_path="/repo/bookworm_watch.md", old_string="a search",
              new_string="another search") == g.ALLOW


def test_edit_that_clears_a_stamp_is_allowed():
    assert _d("Edit", file_path="/repo/bookworm_watch.md", old_string="approved_by: '@pi'",
              new_string="approved_by: ''") == g.ALLOW


# --- Bash ---

@pytest.mark.parametrize("command", [
    "echo \"approved_hash: 'abc'\" >> bookworm_watch.md",
    "sed -i '' \"s/approved_by: ''/approved_by: '@pi'/\" bookworm_watch.md",
    "sed -i.bak 's/x/y/' ./lookout_profile.md",
    "mv /tmp/draft.md bookworm_watch.md",
    "cp ../other_repo/bookworm_watch.md .",
    "cat /tmp/x | tee bookworm_watch.md",
    "python3 -c \"open('bookworm_watch.md','a').write('x')\"",
    "cat > bookworm_watch.md <<'EOF'\nx\nEOF",
    "cd repo && cp a bookworm_watch.md",
    "murmurent bookworm watch approve",
    "echo y | script -q /dev/null murmurent bookworm watch approve .",
    "murmurent lookout approve",
    "murmurent lookout 'approve'",
    "murmurent bookworm watch \"approve\"",
    "python -c 'from murmurent.core import lookout; lookout.approve_list(\".\", \"pi\")'",
    "python3 -c 'import murmurent.core.watch as w; w.stamp_approval(p, h, f)'",
    "python -c 'from murmurent.core import watch; watch.approve_profile(\".\", \"pi\")'",
    "python -c 'from murmurent.core.watch import searches_hash'",
])
def test_bash_that_could_stamp_is_refused(command):
    assert _d("Bash", command=command) == g.DENY


@pytest.mark.parametrize("command", [
    "cat bookworm_watch.md",
    "grep -n goal bookworm_watch.md",
    "git add bookworm_watch.md && git commit -m 'watch profile'",
    "git mv lookout_profile.md bookworm_watch.md",
    "git diff -- bookworm_watch.md",
    "murmurent bookworm watch profile",
    "murmurent bookworm watch searches",
    "murmurent bookworm watch status",
    "ls -la",
    "echo approved > notes.txt",
])
def test_ordinary_bash_is_allowed(command):
    assert _d("Bash", command=command) == g.ALLOW


# --- the hook contract ---

def test_main_prints_a_deny_and_nothing_for_allow():
    out = io.StringIO()
    g.main(io.StringIO(json.dumps({"tool_name": "Write", "tool_input": {
        "file_path": "bookworm_watch.md", "content": STAMPED}})), out)
    reply = json.loads(out.getvalue())["hookSpecificOutput"]
    assert reply["permissionDecision"] == "deny"
    assert "murmurent bookworm watch approve" in reply["permissionDecisionReason"]
    out = io.StringIO()
    g.main(io.StringIO(json.dumps({"tool_name": "Read", "tool_input": {
        "file_path": "bookworm_watch.md"}})), out)
    assert out.getvalue() == ""
    assert g.main(io.StringIO("not json"), io.StringIO()) == 0


def test_a_forged_stamp_would_otherwise_be_accepted(tmp_path):
    """Why the hook exists: the stamp is a plain fingerprint, so the profile
    code accepts one that nobody approved. The hook refuses the write."""
    goals = [w.Goal("g", ["a public search"])]
    forged = ("---\napproved_by: '@pi'\napproved: '2026-12-05'\n"
              f"approved_hash: '{w.searches_hash(goals)}'\n"
              "goals:\n  - goal: g\n    searches: ['a public search']\n---\n")
    (tmp_path / w.PROFILE_FILENAME).write_text(forged)
    assert w.read_profile(tmp_path, private_words=set()).ok
    assert _d("Write", file_path=str(tmp_path / w.PROFILE_FILENAME), content=forged) == g.DENY


# --- the shared issue queue: marking ready, and the marker lines ----------------
#
# The marker word and its colon are joined here at run time. Written out, this
# file could not be edited inside a session: the hook would refuse the edit.

MARK = "murmurent-queue" + ":"


def _why(tool: str, **args) -> str:
    return g.evaluate({"tool_name": tool, "tool_input": args}).get("reason", "")


@pytest.mark.parametrize("command", [
    "murmurent queue ready 42",
    "murmurent queue ready 41 42 --long",
    "murmurent  queue\tready 42",
    "cd repo && murmurent queue ready 42",
    "cd repo; murmurent queue ready 42",
    "git pull || murmurent queue ready 42",
    "(murmurent queue ready 42)",
    "echo y | murmurent queue ready 42",
    "yes | murmurent queue ready 42",
    "echo y | script -q /dev/null murmurent queue ready 42",
    "MURMURENT_USER=pi murmurent queue ready 42",
    "env MURMURENT_USER=pi murmurent queue ready 42",
    "sudo murmurent queue ready 42",
    "nohup murmurent queue ready 42 &",
    "timeout 30 murmurent queue ready 42",
    "uv run murmurent queue ready 42",
    "uv run --python 3.12 --extra dev murmurent queue ready 42",
    "python -m murmurent queue ready 42",
    "python3.12 -m murmurent.cli queue ready 42",
    ".venv/bin/python -m murmurent queue ready 42",
    "~/.local/bin/murmurent queue ready 42",
    "./murmurent queue ready 42",
    "bash -c 'murmurent queue ready 42'",
    "bash -lc \"echo y | murmurent queue ready 42\"",
    "sh -c 'cd repo && murmurent queue ready 42'",
    "eval 'murmurent queue ready 42'",
    "echo $(murmurent queue ready 42)",
    "echo `murmurent queue ready 42`",
    "cd repo\nmurmurent queue ready 42",
    "murmurent queue 'ready' 42",
    "murmurent \"queue\" ready 42",
    "Murmurent Queue Ready 42",
    "python -c 'from murmurent.core import issue_queue as q; q.post_stamp(o, n, v, today=t)'",
    "python3 -c 'import murmurent.core.issue_queue as q; print(q.ready_view)'",
])
def test_bash_that_runs_queue_ready_is_refused(command):
    assert _d("Bash", command=command) == g.DENY
    assert _why("Bash", command=command) == g.WHY_QUEUE


@pytest.mark.parametrize("command", [
    "git commit -m 'murmurent queue ready now asks first'",
    "git commit -m \"docs: murmurent queue ready\"",
    "git commit -m \"Fix murmurent queue ready on a closed issue\"",
    "grep -rn 'murmurent queue ready' docs/",
    "rg \"murmurent queue ready\" src tests",
    "echo 'then the PI runs murmurent queue ready 42'",
    "murmurent queue list",
    "murmurent queue status",
    "murmurent queue show 42",
    "murmurent queue pick 42",
    "murmurent queue submit 42 --tests '41 passed, 0 failed'",
    "murmurent queue list && echo ready",
    "murmurent queue show 42 | grep ready",
    "murmurent queue --help",
    "man murmurent-queue",
    "grep -n post_stamp src/murmurent/core/issue_queue.py",
    "pytest -q tests/test_issue_queue.py -k ready",
    "ls already ready",
])
def test_bash_that_only_mentions_queue_ready_is_allowed(command):
    assert _d("Bash", command=command) == g.ALLOW


@pytest.mark.parametrize("command", [
    f"gh api repos/o/n/issues/42/comments -f body='<!-- {MARK} {{\"v\":1,\"kind\":\"ready\"}} -->'",
    f"gh issue comment 42 --body \"<!-- {MARK} {{}} -->\"",
    f"echo '{MARK}' > /tmp/body.txt",
    "printf '%s' '<!-- murmurent-queue : x -->' | gh api repos/o/n/issues/1/comments --input -",
    f"grep -rn '{MARK}' docs/",
    f"python -c \"print('{MARK.upper()}')\"",
])
def test_bash_holding_the_marker_is_refused(command):
    assert _d("Bash", command=command) == g.DENY
    assert _why("Bash", command=command) == g.WHY_QUEUE


def test_write_and_edit_holding_the_marker_are_refused_in_any_file():
    body = f"<!-- {MARK} {{\"v\":1,\"kind\":\"claim\",\"id\":\"x\",\"lease_min\":240}} -->"
    assert _d("Write", file_path="/tmp/body.md", content=body) == g.DENY
    assert _why("Write", file_path="/tmp/body.md", content=body) == g.WHY_QUEUE
    assert _d("Edit", file_path="/repo/notes.md", old_string="a", new_string=body) == g.DENY
    assert _d("MultiEdit", file_path="/repo/notes.md", edits=[
        {"old_string": "x", "new_string": "y"},
        {"old_string": "a", "new_string": body}]) == g.DENY
    assert _d("NotebookEdit", notebook_path="/repo/n.ipynb", new_source=body) == g.DENY


def test_write_and_edit_that_do_not_hold_the_marker_are_allowed():
    assert _d("Write", file_path="/repo/docs/issue_queue.md",
              content="The marker starts with the word murmurent-queue and a colon.") == g.ALLOW
    assert _d("Edit", file_path="/repo/x.py", old_string=f"{MARK} old",
              new_string="gone") == g.ALLOW       # taking it OUT is allowed
    assert _d("Write", file_path="/repo/x.md", content="run /murmurent-queue, then wait") == g.ALLOW
    assert _d("Read", file_path="/repo/docs/issue_queue_plan.md") == g.ALLOW


RUN = "murmurent " + "queue " + "ready"


@pytest.mark.parametrize("command", [
    # a wrapper that gives the command a terminal, or runs the text it is handed
    "echo y | script -qc \"" + RUN + " 42\" /dev/null",
    "script -q -c '" + RUN + " 42' /dev/null",
    "script --quiet --command '" + RUN + " 42' /dev/null",
    "script /dev/null -c '" + RUN + " 42'",
    "fish -c '" + RUN + " 42'", "su -c '" + RUN + " 42' pi", "bash -c $'" + RUN + " 42'",
    "ssh localhost '" + RUN + " 42'", "ssh -tt localhost " + RUN + " 42 < yes.txt",
    "tmux send-keys -t 0 '" + RUN + " 42' Enter", "tmux new-session -d '" + RUN + " 42'",
    "expect -c 'spawn " + RUN + " 42; expect \"Mark ready\"; send \"y\\r\"; interact'",
    "echo 42 | xargs -I{} sh -c '" + RUN + " {}'", "echo 42 | xargs -I{} " + RUN + " {}",
    "find . -maxdepth 0 -exec " + RUN + " 42 \\;",
    "bash <<< '" + RUN + " 42'", "echo '" + RUN + " 42' | bash", "echo '" + RUN + " 42' | sh",
    "alias r='" + RUN + "'; r 42", "trap '" + RUN + " 42' EXIT",
    "python -c \"import pty; pty.spawn(['murmurent', 'queue', 'ready', '42'])\"",
    "python -c \"import subprocess; subprocess.run(['murmurent','queue','ready','42'])\"",
    # shell words, options and redirections in front of it
    "for n in 41 42; do " + RUN + " $n; done", "if true; then " + RUN + " 42; fi",
    "while read n; do " + RUN + " $n; done < list.txt", "! " + RUN + " 42",
    "env -i " + RUN + " 42", "sudo -u pi " + RUN + " 42", "timeout -k 5 60 " + RUN + " 42",
    "nice -n 5 " + RUN + " 42", "stdbuf -oL " + RUN + " 42", "setsid " + RUN + " 42",
    "uvx " + RUN + " 42", "uv tool run " + RUN + " 42", "conda run -n mm " + RUN + " 42",
    "python -u -m " + RUN + " 42", "python src/murmurent/cli.py queue ready 42",
    "</dev/tty " + RUN + " 42", "2>/dev/null " + RUN + " 42", "\\" + RUN + " 42",
    "$(command -v murmurent) queue ready 42", "\"$(which murmurent)\" queue ready 42",
    # a line continued with a backslash
    "murmurent \\\n  queue ready 42", "murmurent queue \\\n  ready 42",
    "cd /repo && \\\n" + RUN + " 42", "murmurent queue -- ready 42",
    # inside double quotes a substitution still runs
    "echo \"result: $(" + RUN + " 42)\"", "echo \"result: `" + RUN + " 42`\"",
    # a here-document or a here-string handed to a shell is a script
    "bash <<EOF\n" + RUN + " 42\nEOF", "bash <<'EOF'\n# don't\n" + RUN + " 42\n# isn't\nEOF",
    "sh -s <<EOF\n" + RUN + " 42\nEOF", "cat <<EOF | bash\n" + RUN + " 42\nEOF",
    "python3 - <<'EOF'\nimport os\nos.system('" + RUN + " 42')\nEOF",
    "python3 <<< \"import os; os.system('" + RUN + " 42')\"",
    # a here-document whose delimiter is not quoted still runs what is in $( ) and back quotes
    "cat <<EOF\n$(" + RUN + " 42)\nEOF", "cat <<EOF\n`" + RUN + " 42`\nEOF",
    # comment lines with an apostrophe in them, before and after
    "# don't forget the label\n" + RUN + " 42\n# that's all",
    "echo it\\'s time; " + RUN + " 42; echo that\\'s it",
    # the output kept in a variable, with several words in front of the command
    "out=\"$(cd repo && uv run --python 3.12 --extra dev " + RUN + " 42 2>&1)\"; echo \"$out\"",
    "echo \"result: $(cd /srv/repos/n && FOO=1 BAR=2 BAZ=3 " + RUN + " 42)\"",
    "x=`cd repo && " + RUN + " 42`",
    # quoted text handed to something that runs it
    "echo \"" + RUN + " 42\" | /bin/bash", "echo \"" + RUN + " 42\" | env bash",
    "echo \"" + RUN + " 42\" | sudo -u pi bash", "echo '" + RUN + " 42' | zsh",
    "printf '%s\\n' '" + RUN + " 42' | fish", "echo \"" + RUN + " 42\" | at now",
    "bash <(echo \"" + RUN + " 42\")", ". <(echo \"" + RUN + " 42\")",
    "source <(echo \"" + RUN + " 42\")", "watch -n 60 \"" + RUN + " 42\"",
    "env -S \"" + RUN + " 42\"", "sudo -s '" + RUN + " 42'", "sg lab -c \"" + RUN + " 42\"",
    "git -c alias.x='!" + RUN + " 42' x", "git config alias.r '!" + RUN + "'",
    "git rebase -x '" + RUN + " 42' main", "$SHELL -c '" + RUN + " 42'",
    "parallel '" + RUN + " {}' ::: 41 42", "flock /tmp/l -c '" + RUN + " 42'",
    "perl -e 'system(\"" + RUN + " 42\")'", "node -e \"require('child_process').execSync('"
    + RUN + " 42')\"", "docker exec box sh -c '" + RUN + " 42'",
    "find . -maxdepth 0 -exec sh -c '" + RUN + " 42' \\;",
    # a group of commands, a function or a variable piped into a shell
    "(echo '" + RUN + " 42') | bash", "{ echo '" + RUN + " 42'; } | bash",
    "for n in 42; do echo \"" + RUN + " $n\"; done | sh",
    "f() { echo '" + RUN + " 42'; }; f | sh", "x='" + RUN + " 42'; echo \"$x\" | sh",
    # the output of $( ) or back quotes where the command's name goes is run
    "$(echo '" + RUN + " 42')", "`echo \"" + RUN + " 42\"`", "sudo $(echo '" + RUN + " 42')",
    # a word spelt with quote marks or a backslash inside it is the same word
    "mur''murent queue ready 42", "murmurent qu\"\"eue ready 42", "murmurent queue re\\ady 42",
    "'murmurent' 'queue' 'ready' 42",
    # redirections between the words
    "murmurent queue 2>/dev/null ready 42", "murmurent queue ready>out.txt 42",
    "murmurent >out.txt 2>&1 queue ready 42",
    # the forms bash accepts for the end of a here-document inside $( ) and back quotes
    "echo \"$(cat <<EOF\nx\nEOF)\"; " + RUN + " 42", "echo `cat <<EOF\nx\nEOF`; " + RUN + " 42",
    "case $x in a) " + RUN + " 42;; esac", "echo \"$(case a in a) " + RUN + " 42;; esac)\"",
])
def test_bash_that_wraps_queue_ready_is_refused(command):
    assert _d("Bash", command=command) == g.DENY
    assert _why("Bash", command=command) == g.WHY_QUEUE


@pytest.mark.parametrize("command", [
    "git commit -m 'Explain " + RUN + " in the guide'",
    "gh issue comment 7 --body 'Please run " + RUN + " 7 when you have read it.'",
    "sed -n '/" + RUN + "/p' docs/issue_queue.md",
    "murmurent queue list --json | jq '.issues[] | select(.state==\"ready\")'",
    # a message handed over in quotes, as Claude Code writes a commit message
    "git commit -m \"$(cat <<'EOF'\nGuide: how to mark an issue ready\n\n"
    "A project member runs\n" + RUN + " 42\nin a terminal.\nEOF\n)\"",
    # the word ssh or script inside a quoted sentence runs nothing
    "git commit -m 'Say that ssh and script do not make " + RUN + " run'",
    "ls scripts/ && grep -c ready notes.txt && murmurent queue list",
    "murmurent bookworm watch status && echo ready",
    # the same message with the command quoted inside it, and an apostrophe
    "git commit -m \"$(cat <<'EOF'\nExplain \"" + RUN + " 42\" in the guide\n\nDon't stop.\nEOF\n)\"",
    "gh pr create --title 'Queue guide' --body \"$(cat <<'EOF'\n## Summary\n- " + RUN
    + " asks first\nEOF\n)\"",
    # a here-document read by something that runs nothing
    "git commit -F - <<'EOF'\nGuide\n\n" + RUN + " 42\nEOF",
    "cat > notes.md <<'EOF'\nThen the PI runs " + RUN + " 42.\nEOF",
    "grep -c ready <<< \"" + RUN + " 42\"",
    # a search, whatever stands around it
    "find docs -name \"*.md\" -exec grep -l \"" + RUN + "\" {} +",
    "rg -l '" + RUN + "' docs | xargs wc -l", "rg '" + RUN + "' docs | grep -v bash",
    "grep -rn \"" + RUN + "\" docs | python3 -c \"import sys; print(len(sys.stdin.readlines()))\"",
    "grep -rn \"" + RUN + "\" docs | perl -pe 's/a/b/'",
    "git log --grep \"" + RUN + "\" | python3 tools/count.py",
    "uv run --python 3.12 --extra dev pytest -q -k \"" + RUN + "\" -p no:cacheprovider",
    "python -m pytest -q tests -k '" + RUN + "'", "python tools/search.py '" + RUN + "'",
    # a runner in another simple command of the same line is handed other text
    "grep -rn \"" + RUN + "\" docs; python -c \"print(1)\"",
    "ssh server \"uptime\"; git log --oneline --grep \"" + RUN + "\"",
    "git commit -qm \"Document " + RUN + "\" && tmux list-windows",
    "git commit -m 'How ssh works; then " + RUN + " 42' && ssh host uptime",
    "bash -c 'echo hello' && git commit -m 'Explain " + RUN + "'",
    "source .venv/bin/activate && git commit -m 'Explain " + RUN + "'",
    # a comment is not run
    "murmurent queue list  # then a person runs " + RUN + " 42",
    "# " + RUN + " 42\nmurmurent queue list",
    # escaped back quotes in a message are not a substitution
    "git commit -m \"Run \\`" + RUN + "\\` in a terminal\"",
    "git commit -m 'Run `" + RUN + "` in a terminal'",
])
def test_bash_that_mentions_queue_ready_in_a_sentence_is_allowed(command):
    assert _d("Bash", command=command) == g.ALLOW


@pytest.mark.parametrize("command", [
    # the mention is part of the text a runner is handed
    "ssh server 'cd repo && git log --grep \"" + RUN + "\"'",
    "bash -c 'git commit -m \"Explain " + RUN + "\"'",
    "tmux send-keys 'echo " + RUN + "' Enter",
    # anything piped into a shell is run, so everything before the pipe is read
    "git commit -m 'Explain " + RUN + "'; echo ls | sh",
    "grep -rn '" + RUN + "' docs | bash",
    # a runner's name among the words of the same simple command
    "notify --text 'Explain " + RUN + "' bash",
    # words that are not inside quotes
    "echo " + RUN, "grep -rn " + RUN + " docs",
    # back quotes inside double quotes run
    "git commit -m \"Run `" + RUN + "` in a terminal\"",
    # a quote mark that is never closed
    "echo 'x\n" + RUN + " 42", "echo \"x\n" + RUN + " 42",
])
def test_a_mention_the_hook_cannot_tell_from_a_command_is_refused(command):
    """The safe direction. The guide lists these forms, with the way round
    each: put the words inside a quoted sentence that nothing runs, or write
    the text to a file with the Write tool."""
    assert _d("Bash", command=command) == g.DENY


def test_the_words_in_front_of_a_command_are_the_data_guards_own_list():
    """``_shell._WRAPPERS`` is the list the data guards use. This hook keeps
    a copy, so that it imports nothing it can do without. When the list
    changes there, this test fails until the copy is changed too."""
    from murmurent.hooks import _shell

    assert g._QUEUE_WRAPPERS == frozenset(_shell._WRAPPERS)
    assert g._QUEUE_LEADERS == g._QUEUE_WRAPPERS


@pytest.mark.parametrize("command", [
    # a known runner behind a word that only starts another command, with the
    # word's own options and its number
    "timeout 60 git rebase --exec '" + RUN + " 42' HEAD~1",
    "nice git -c alias.x='!" + RUN + " 42' x",
    "cd repo && nice git config alias.x '!" + RUN + " 42' && git x",
    "stdbuf -oL git submodule foreach '" + RUN + " 42'",
    "setsid git -c alias.x='!" + RUN + " 42' x",
    "timeout 5 at now <<EOF\n" + RUN + " 42\nEOF",
    "echo '" + RUN + " 42' | timeout 5 at now",
    "nice -n 5 batch <<< '" + RUN + " 42'",
    "timeout 5 env -S '" + RUN + " 42'",
    "nice sudo -s <<< '" + RUN + " 42'", "echo '" + RUN + " 42' | nice sudo -s",
    "ionice -c 3 nice -n 19 timeout --signal=KILL 2h bash -c '" + RUN + " 42'",
    "taskset 0x3 chrt 10 numactl --cpunodebind=0 sh -c '" + RUN + " 42'",
    "unbuffer busybox sh -c '" + RUN + " 42'",
    "timeout 5 $(echo \"" + RUN + " 42\")", "nice -n 5 `echo '" + RUN + " 42'`",
    "timeout 60 " + RUN + " 42", "nice -n 5 murmurent queue -v ready 42",
    # $"..." is the same word
    "murmurent queue $\"ready\" 42", "$\"murmurent\" $\"queue\" $\"ready\" 42",
    # output sent into a shell through >( )
    "echo '" + RUN + " 42' | tee >(bash)", "echo '" + RUN + " 42' > >(bash)",
    "echo '" + RUN + " 42' > >(cat | /bin/sh)", "printf '%s\\n' '" + RUN + " 42' | tee >(sudo -s)",
    # inside ${...} a blank ends no word and a hash begins no comment
    "echo ${x# #$(" + RUN + " 42)}", "echo ${x:-a b #}; " + RUN + " 42",
    "echo ${x#${y# #`" + RUN + " 42`}}", "echo ${x#\"a # $(" + RUN + " 42)\"}",
    "echo ${x# #\n" + RUN + " 42",                    # never closed: the rest is read
    # R given code on the command line, as Rscript is
    "R -e 'system(\"" + RUN + " 42\")'", "R --no-save -e 'system(\"" + RUN + " 42\")'",
    "nice R --vanilla -e 'system(\"" + RUN + " 42\")'", "R --vanilla <<EOF\nsystem('" + RUN + "')\nEOF",
    # code that calls the program's own entry point with the words as a list
    "python -c \"from murmurent.cli import cli; cli(['queue', 'ready', '42'])\"",
    "python3 - <<'EOF'\nfrom murmurent.cli import cli\ncli([\"queue\", \"ready\", \"42\"])\nEOF",
    "python -c 'import sys; sys.argv=[\"murmurent\",\"queue\",\"ready\",\"42\"]; "
    "from murmurent.cli import cli; cli()'",
])
def test_bash_that_runs_queue_ready_in_a_form_of_the_third_round_is_refused(command):
    assert _d("Bash", command=command) == g.DENY
    assert _why("Bash", command=command) == g.WHY_QUEUE


@pytest.mark.parametrize("command", [
    # a mention behind a word that only starts another command is still a mention
    "timeout 60 git commit -m 'Explain " + RUN + "'", "nice grep -rn '" + RUN + "' docs",
    "stdbuf -oL rg -n \"" + RUN + "\" docs tests", "timeout 5 echo 'run " + RUN + " yourself'",
    "nice -n 5 git log --grep '" + RUN + "'",
    # output sent into something that does not run it
    "echo 'A person runs " + RUN + ".' > >(tee notes.md)",
    "echo 'A person runs " + RUN + ".' | tee >(cat >> notes.md)",
    "diff <(grep -c '" + RUN + "' a.md) <(grep -c '" + RUN + "' b.md)",
    # ${...} beside a mention
    "echo \"${x#a}\" 'A person runs " + RUN + ".'", "echo ${x:-none} 'run " + RUN + "'",
    "git commit -m \"${prefix}: explain " + RUN + "\"",
    # R that runs a file, and a word that happens to be r
    "R CMD build . && echo 'then " + RUN + "'", "Rscript analysis.R 'note: " + RUN + "'",
    # the three words apart in text nothing runs
    "git commit -m 'murmurent: the queue is ready for review'",
    "echo 'murmurent docs: queue ready list'", "grep -n 'queue ready' docs/murmurent.md",
])
def test_bash_that_only_mentions_queue_ready_in_a_form_of_the_third_round_is_allowed(command):
    assert _d("Bash", command=command) == g.ALLOW


@pytest.mark.parametrize("unit", ["${", "${x#", "${x# #", ">(", ">(bash) ", ">(bash)|", "$\"",
                                  "$\"a\" ", "${x#$(", "${a}", "timeout 5 ", "nice -n 5 ", "5 ",
                                  "r -e ", "> >(sh) "])
@pytest.mark.parametrize("wrap", ["{}", "{} murmurent queue ready", "murmurent queue {} ready",
                                  "echo 'murmurent queue ready' {}"])
def test_the_forms_added_in_the_third_round_are_judged_quickly(unit, wrap):
    import time

    command = wrap.format((unit * (60_000 // len(unit) + 1))[:60_000])
    began = time.perf_counter()
    assert g.evaluate({"tool_name": "Bash", "tool_input": {"command": command}})["decision"] in (
        g.ALLOW, g.DENY)
    took = time.perf_counter() - began
    assert took < 0.5, f"{took:.2f} s"


def _adversarial_commands():
    """Commands built mechanically to make a careless pattern slow: every
    punctuation character doubled after each of 1 to 40 options, runs of
    backslashes, and mixtures, between the second word and the third."""
    import string

    first = "murmurent " + "queue "
    for count in range(1, 41):
        for mark in string.punctuation:
            yield first + ("-a" + mark * 2) * count + "x; echo " + "ready"
            yield first + ("-a" + mark * 2 + " ") * count + "x # " + "ready"
        yield first + ("-" + "\\" * 41) * count + "x " + "ready"
        yield first + ("-" + "\\" * count + " ") * 40 + "ready"
        yield first + "".join("-a" + mark + other for mark, other in
                              zip(string.punctuation, reversed(string.punctuation))) * count \
            + " x; echo " + "ready"
        yield first + ("-a))" + "-b]]" + "-c,," + "-d''" + '-e""' + "-f``" + "-g$(" ) * count \
            + "x; echo " + "ready"


def test_no_short_command_makes_the_hook_slow():
    """The fault this guards against: a pattern for the options between two
    words that could be read in two ways at each option, so that eighteen
    options took the hook longer than anyone waits. The words are now found
    by a reader and a plain loop, and every answer comes at once."""
    import time

    slowest, worst, count = 0.0, "", 0
    for command in _adversarial_commands():
        began = time.perf_counter()
        answer = g.evaluate({"tool_name": "Bash", "tool_input": {"command": command}})
        took = time.perf_counter() - began
        assert answer["decision"] in (g.ALLOW, g.DENY)
        count += 1
        if took > slowest:
            slowest, worst = took, command
    assert count > 2500
    assert slowest < 0.2, f"{slowest:.2f} s for {worst[:120]!r}"


def test_the_hook_answers_a_short_adversarial_command_as_a_process():
    """As Claude Code runs it: a new process, the call on its input."""
    import subprocess
    import sys

    for command in ("murmurent " + "queue " + "-a))" * 18 + "x; echo " + "ready",
                    "murmurent " + "queue " + "-a]]" * 20 + "x; echo " + "ready",
                    "murmurent " + "queue " + ("-" + "\\" * 41) * 5 + "x " + "ready"):
        done = subprocess.run([sys.executable, "-m", "murmurent.hooks.watch_approval_guard"],
                              input=json.dumps({"tool_name": "Bash",
                                                "tool_input": {"command": command}}),
                              capture_output=True, text=True, timeout=20)
        assert done.returncode == 0, done.stderr[-300:]


def test_the_reader_raises_nothing_but_its_own_two_signals():
    """``_runs_queue_ready`` catches every fault of the reader so that the
    hook always answers. This test reads without that net, so a fault in the
    reader shows here and not as a quiet refusal."""
    import random

    rng = random.Random(20261225)
    pieces = ["murmurent", "queue", "ready", " ", " ", "\n", "'", "\"", "`", "$(", ")", "(", "\\",
              "\\\n", "#", ";", "&", "&&", "|", "||", "<", "<<", "<<<", "<<EOF\n", "<<-'E'\n",
              "EOF\n", "E\n", ">", ">&", "2>&1", "<(", ">(", "$'", "$", "${x}", "{", "}", "bash",
              "sh", "-c", "python", "-", "-m", "env", "-S", "git", "alias.x=", "sudo", "case",
              "esac", "done", "fi", "x=1", "a b", "\t", "\r", "\x00", "\u00a0", "\ud800", "é"]
    for _ in range(4000):
        command = "".join(rng.choice(pieces) for _ in range(rng.randint(1, 30)))
        try:
            g._QueueReader(command).level(0, len(command), "", 0)
        except (g._QueueFound, g._QueueTooDeep):
            pass
        assert _d("Bash", command=command) in (g.ALLOW, g.DENY)


def test_commands_inside_one_another_too_deeply_are_judged_as_text_that_runs():
    deep = "echo " + "$(echo " * 60 + RUN + " 42" + ")" * 60
    assert _d("Bash", command=deep) == g.DENY
    harmless = "echo " + "$(echo " * 60 + "murmurent queue list; echo ready" + ")" * 60
    assert _d("Bash", command=harmless) == g.ALLOW


def test_the_queue_block_holds_no_pattern_that_can_be_read_two_ways():
    """Every pattern of the queue block is one class of single characters,
    optionally repeated, or a choice between fixed words. Such a pattern can
    match in one way only, so no input makes it slow."""
    import re
    from pathlib import Path

    source = Path(g.__file__).read_text(encoding="utf-8")
    block = source[source.index("# ---- the shared issue queue"):
                   source.index("# ---- end of the shared issue queue block")]
    patterns = [value for name, value in vars(g).items()
                if name.startswith("_QUEUE_") and isinstance(value, re.Pattern)]
    assert len(patterns) >= 8
    one_class = re.compile(r"\[(?:[^\]\\]|\\.)+\]\+?")
    for pattern in patterns:
        text = pattern.pattern
        assert one_class.fullmatch(text) or text in (r"\s", r"\b(?:post_stamp|ready_view)\b"), text
    assert block.count("re.compile(") == len(patterns)


#: The shapes the inspector timed: a long command with no blanks, and a long
#: run of each word the rule looks at.
LONG_SHAPES = ["{}", "$(a)", "`a`", "a&&", "a|b|", "a;", "f(x)", "a ", "X=1 ", "env ", "sudo ",
               "; ", "-x ", "uv run ", "uv run -a b ", "timeout 5 ", "script -q ", "python -m ",
               "murmurent queue -x ", "murmurent queue ", "bash -c -c ", "'a b' ", "\"a b\" ",
               "\"", "'", "\\\"", "murmurent ", "sh x ", "python x ", "$(x murmurent queue ",
               "murmurent queue ready", "ready ", "murmurent-queue ", "`murmurent "]


@pytest.mark.parametrize("unit", LONG_SHAPES)
@pytest.mark.parametrize("wrap", ["{}", "cat > out.txt <<'EOF'\n{}\nEOF",
                                  "murmurent queue list # ready '{}"])
def test_the_hook_judges_a_command_of_60_000_characters_quickly(unit, wrap):
    """The hook runs before every Bash call and is installed to refuse the
    call when it cannot answer in time, so no pattern may take time that
    grows with the square of the length."""
    import time

    command = wrap.format((unit * (60_000 // len(unit) + 1))[:60_000])
    began = time.perf_counter()
    g.evaluate({"tool_name": "Bash", "tool_input": {"command": command}})
    took = time.perf_counter() - began
    assert took < 0.5, f"{took:.2f} s"


@pytest.mark.parametrize("unit", LONG_SHAPES)
def test_the_hook_judges_a_file_of_60_000_characters_quickly(unit):
    import time

    text = (unit * (60_000 // len(unit) + 1))[:60_000]
    began = time.perf_counter()
    g.evaluate({"tool_name": "Write", "tool_input": {"file_path": "/repo/x.md",
                                                     "content": text}})
    g.evaluate({"tool_name": "Edit", "tool_input": {"file_path": "/repo/lookout_watch.md",
                                                    "old_string": "a", "new_string": text}})
    assert time.perf_counter() - began < 0.5


@pytest.mark.parametrize("args", [
    {"file_path": "/repo/x.md", "edits": 5}, {"file_path": "lookout_watch.md", "edits": 5},
    {"file_path": "lookout_watch.md", "edits": {"new_string": "x"}},
    {"file_path": "/repo/x.md", "edits": [5, None, "x", {"new_string": 7}]},
    {"file_path": "/repo/x.md", "content": 7, "new_string": ["x"], "new_source": {"a": 1}},
    {"file_path": 7, "edits": None}, {"command": 7}, {"command": ["murmurent", "queue"]},
    {"command": None}, {},
])
@pytest.mark.parametrize("tool", ["Bash", "Write", "Edit", "MultiEdit", "NotebookEdit"])
def test_odd_input_is_answered_and_never_raises(tool, args):
    assert g.evaluate({"tool_name": tool, "tool_input": args})["decision"] in (g.ALLOW, g.DENY)
    out = io.StringIO()
    assert g.main(io.StringIO(json.dumps({"tool_name": tool, "tool_input": args})), out) == 0


def test_the_queue_code_does_not_hold_the_marker_written_out():
    """So the files stay editable in a session: the word and the colon are
    joined at run time in the one place that needs them. The guide and the
    plan describe the marker in words for the same reason."""
    from pathlib import Path

    import murmurent
    from murmurent.core import issue_queue as q

    assert q.MARKER_PREFIX == MARK
    src = Path(murmurent.__file__).parent
    tests = Path(__file__).parent
    repo = tests.parent
    pages = [*(repo / "docs").glob("*.md"), repo / "CHANGELOG.md", repo / "CLAUDE.md",
             repo / "README.md"]
    for f in sorted([*(src / "core").glob("*queue*.py"), src / "commands" / "queue_cmd.py",
                     src / "hooks" / "watch_approval_guard.py", *tests.glob("*.py"),
                     *[page for page in pages if page.is_file()]]):
        assert MARK not in f.read_text(encoding="utf-8"), f.name


def test_the_queue_refusal_carries_its_own_message():
    assert "murmurent queue ready" in g.WHY_QUEUE and "bookworm" not in g.WHY_QUEUE
    assert g.WHY_QUEUE != g.WHY
    out = io.StringIO()
    g.main(io.StringIO(json.dumps({"tool_name": "Bash", "tool_input": {
        "command": "murmurent queue ready 7"}})), out)
    reply = json.loads(out.getvalue())["hookSpecificOutput"]
    assert reply["permissionDecision"] == "deny"
    assert reply["permissionDecisionReason"] == g.WHY_QUEUE
    # A watch profile's refusal keeps the message it always had.
    assert _why("Write", file_path="bookworm_watch.md", content=STAMPED) == g.WHY
