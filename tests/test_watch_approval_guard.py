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


# --- lab in the loop: sign-offs under a loops/ folder ---

LOOP_RECORD = "/repo/loops/compound_viability/cycle_01/design.md"
LOOP_STAMPED = "---\nloop: x\napproved_by: '@lead'\napproved: '2026-12-25'\napproved_hash: 'abc'\n---\n"
LOOP_DRAFT = "---\nloop: x\napproved_by: ''\napproved: ''\napproved_hash: ''\n---\n# Design\n"


def _why(tool: str, **args) -> str:
    return g.evaluate({"tool_name": tool, "tool_input": args}).get("reason", "")


@pytest.mark.parametrize("path", [
    LOOP_RECORD, "loops/a/loop.md", "/repo/loops/a/cycle_02/memos/C02-T1.md",
    "/repo/loops/a/cycle_01/returns/C01-T1_r1.md", "/repo/loops/a/cycle_01/decision.md",
    "/work/examples/x/loops/a/loop.md"])
def test_write_of_a_signed_loop_record_is_refused(path):
    assert _d("Write", file_path=path, content=LOOP_STAMPED) == g.DENY
    assert "person's signature" in _why("Write", file_path=path, content=LOOP_STAMPED)


def test_a_loop_record_with_empty_stamp_lines_may_be_written_and_edited():
    assert _d("Write", file_path=LOOP_RECORD, content=LOOP_DRAFT) == g.ALLOW
    assert _d("Edit", file_path=LOOP_RECORD, old_string="# Design",
              new_string="# Design of cycle 1") == g.ALLOW
    assert _d("Edit", file_path=LOOP_RECORD, old_string="approved_by: '@lead'",
              new_string="approved_by: ''") == g.ALLOW


def test_edit_that_signs_a_loop_record_is_refused():
    assert _d("Edit", file_path=LOOP_RECORD, old_string="approved_hash: ''",
              new_string="approved_hash: 'abc'") == g.DENY
    assert _d("MultiEdit", file_path="loops/a/loop.md",
              edits=[{"old_string": "a", "new_string": "b"},
                     {"old_string": "approved_by: ''", "new_string": "approved_by: '@me'"}]) == g.DENY


def test_a_stamp_line_outside_a_loops_folder_is_still_not_its_business():
    assert _d("Write", file_path="/repo/docs/loops.md", content=LOOP_STAMPED) == g.ALLOW
    assert _d("Write", file_path="/repo/loopsy/design.md", content=LOOP_STAMPED) == g.ALLOW
    assert _d("Write", file_path="/repo/notes/loops", content=LOOP_STAMPED) == g.ALLOW


@pytest.mark.parametrize("command", [
    "murmurent loop approve compound_viability",
    "murmurent loop approve compound_viability --design",
    "murmurent loop memo accept C01-T1",
    "murmurent loop decide compound_viability --next --reason x",
    "cd repo && murmurent loop approve x --memo C01-T1",
    "echo y | murmurent loop approve x",
    "yes | uv run --python 3.12 murmurent loop decide x --stop --reason done",
    "MURMURENT_USER=lead murmurent loop approve x",
    "echo y | script -q /dev/null murmurent loop approve x",
    "python -m murmurent.cli loop memo accept C01-T1 --close-failed",
    "timeout 30 murmurent loop approve x < answers.txt",
    "murmurent loop 'approve' x",
    "murmurent \"loop\" memo  accept C01-T1",
    "bash -c 'murmurent loop approve x'",
    "sh -c \"echo y | murmurent loop decide x --stop --reason r\"",
    "echo \"$(murmurent loop approve x)\"",
    "cd repo\nmurmurent loop approve x",
    "python3 -c 'from murmurent.core import loop_ops; loop_ops.approve_design(l, 1, \"@me\")'",
    "python3 - <<'EOF'\nfrom murmurent.core.loop_memo import approve_memo\nEOF",
    "python -c 'import murmurent.core.loop_return as r; r.accept(memo, \"@me\")'",
    "python -c \"from murmurent.core import loop_ops as o; o.stamp('loops/a/loop.md', 'me', 'abc')\"",
    "echo 'from murmurent.core.loop_pack import finish_decision' | python3",
    "uv run python -c 'from murmurent.core.loop_pack import decide_cycle'",
    # the words between two quoted strings
    "echo \"start\" && murmurent loop approve x && echo \"all done\"",
    "echo 'start' && murmurent loop memo accept C01-T1 && echo 'all done'",
    "export MURMURENT_USER=\"lead\"; murmurent loop decide x --stop; echo \"rc=$? done\"",
    # the command split over two lines, or over a quote
    "murmurent loop \\\n  approve x",
    "murmurent loop appr\\\nove x",
    "murmurent loop appr\"\"ove x",
    # a string handed to something that runs it
    "script -qc \"murmurent loop approve x\" /dev/null",
    "ssh server \"cd repo && murmurent loop approve x\"",
    "tmux send-keys -t 1 \"murmurent loop decide x --stop\" Enter",
    "expect -c \"spawn murmurent loop approve x\"",
    "su -c \"murmurent loop approve x\" lead",
    "echo \"murmurent loop approve x\" | xargs -I{} sh -c {}",
    "find . -name loop.md -exec murmurent loop approve x \\;",
    "echo \"murmurent loop approve x\" | bash",
    "bash <<'EOF'\nmurmurent loop approve x\nEOF",
    "cat <<'EOF' | sh\nmurmurent loop approve x\nEOF",
    "eval \"murmurent loop approve x\"",
    "echo `murmurent loop approve x`",
    # a stamp written from inside the loops folder, or named by its end
    "cd loops && cd a && sed -i \"s/^approved_by:.*/approved_by: '@lead'/\" loop.md",
    "sed -i \"s/_by: ''/_by: '@lead'/\" loops/a/loop.md",
    "grep -v approved_by loops/a/loop.md > loops/a/loop.md.new",
    "awk -i inplace '{sub(/approved_by: ../, \"approved_by: me\")}1' loops/a/loop.md",
    "echo \"approved_hash: 'abc'\" >> loops/a/loop.md",
    "sed -i \"s/approved_by: ''/approved_by: '@lead'/\" loops/a/cycle_01/design.md",
    "python3 -c \"p='loops/a/loop.md'; open(p,'a').write('approved_hash: x')\"",
    "cat > ./loops/a/cycle_01/memos/C01-T1.md <<'EOF'\napproved_by: '@lead'\nEOF",
])
def test_bash_that_would_sign_a_loop_record_is_refused(command):
    assert _d("Bash", command=command) == g.DENY
    assert "person's signature" in _why("Bash", command=command)


@pytest.mark.parametrize("command", [
    "murmurent loop status",
    "murmurent loop --help",
    "murmurent loop check compound_viability",
    "murmurent loop new x --project project_a",
    "murmurent loop design x",
    "murmurent loop audited x --verdict 'Pass: sound' --report outputs/adversary/a.html",
    "murmurent loop memo new x --stage test --assay plate_viability",
    "murmurent loop memo send C01-T1",
    "murmurent loop memo show C01-T1",
    "murmurent loop return C01-T1 table.csv --report report.md",
    "murmurent loop analyze x",
    "git commit -m 'docs: the lead runs murmurent loop approve in a terminal'",
    "git commit -m \"guard refuses murmurent loop memo accept and murmurent loop decide\"",
    "git commit -m \"$(cat <<'EOF'\nSign-offs\n\nThe lead signs with murmurent loop approve <loop>.\nEOF\n)\"",
    "grep -rn 'murmurent loop approve' docs/",
    "grep -rn \"loop decide\" src/ tests/",
    "grep -n approved_by loops/a/loop.md",
    "cat loops/a/cycle_01/design.md",
    "git add loops/ && git commit -m 'cycle 1 design'",
    "git diff -- loops/a/loop.md",
    "cp /tmp/samples.csv loops/a/cycle_01/memos/C01-T1_samples.csv",
    "pytest tests/test_loop_ops.py -k approve_design",
    "uv run --python 3.12 --extra dev pytest -q tests/test_loop_cmd.py",
    "grep -rn approve_design src/",
    # a here-document that is a message, not a command
    "git commit -m \"$(cat <<'EOF'\nDocument murmurent loop approve in the guide\n\nWho signs what.\nEOF\n)\"",
    "git commit -F - <<'EOF'\nloops/ records: say what approved_by means\nEOF",
    "gh pr create --title t --body \"$(cat <<'EOF'\nThe lead runs murmurent loop decide.\nEOF\n)\"",
    "gh issue comment 5 --body-file - <<'EOF'\nmurmurent loop memo accept signs loops/a records (approved_by).\nEOF",
    "cat > docs/notes.md <<'EOF'\nThe lead runs murmurent loop approve x in a terminal.\nEOF",
    # reading a stamp line
    "grep -n approved_by loops/a/loop.md 2>/dev/null",
    "grep -c \"approved_hash\" loops/*/loop.md 2>&1 | head",
    "awk '/approved_by/' loops/a/loop.md",
    "sed -n '/approved_by/p' loops/a/loop.md",
    "grep approved_by loops/a/loop.md >/dev/null && echo signed",
    # a shell running a script file is not handed the quoted words
    "bash scripts/setup.sh && git commit -m 'guide: murmurent loop approve is for the lead'",
    "python scripts/report.py --title 'murmurent loop approve'",
    "python -m pytest tests/test_loop_return.py -k accept",
])
def test_bash_that_only_reads_or_mentions_a_loop_is_allowed(command):
    assert _d("Bash", command=command) == g.ALLOW


def test_a_stamp_value_on_the_next_line_is_a_stamp():
    below = "---\nloop: x\napproved_by:\n  '@lead'\napproved:\n  '2026-12-25'\n---\n"
    assert _d("Write", file_path=LOOP_RECORD, content=below) == g.DENY
    assert _d("Edit", file_path=LOOP_RECORD, old_string="approved_by: ''",
              new_string="approved_by:\n  '@lead'") == g.DENY
    empty = "---\nloop: x\napproved_by:\n  ''\napproved:\nquestion: q\n---\n"
    assert _d("Write", file_path=LOOP_RECORD, content=empty) == g.ALLOW


def test_an_edit_is_judged_by_the_record_it_leaves(tmp_path):
    record = tmp_path / "loops" / "a" / "loop.md"
    record.parent.mkdir(parents=True)
    record.write_text(LOOP_DRAFT, encoding="utf-8")
    here = {"file_path": str(record)}
    # only the end of the line, or only the value: the record would be signed
    assert _d("Edit", old_string="_by: ''", new_string="_by: '@lead'", **here) == g.DENY
    assert _d("Edit", old_string="approved_hash: ''", new_string="approved_hash: abc",
              **here) == g.DENY
    assert _d("Edit", old_string="by: ''\napp", new_string="by: me\napp", **here) == g.DENY
    assert _d("MultiEdit", edits=[{"old_string": "# Design", "new_string": "# Plan"},
                                  {"old_string": ": ''", "new_string": ": x",
                                   "replace_all": True}], **here) == g.DENY
    # the rest of the record is the agent's to edit
    assert _d("Edit", old_string="# Design", new_string="# Design\nby: hand", **here) == g.ALLOW
    assert _d("Edit", old_string="loop: x", new_string="loop: y", **here) == g.ALLOW
    # a relative path is read from the folder the session is in
    call = {"tool_name": "Edit", "cwd": str(tmp_path),
            "tool_input": {"file_path": "loops/a/loop.md", "old_string": "_by: ''",
                           "new_string": "_by: '@lead'"}}
    assert g.evaluate(call)["decision"] == g.DENY


def test_an_edit_that_leaves_a_signature_as_it_was_is_allowed(tmp_path):
    record = tmp_path / "loops" / "a" / "loop.md"
    record.parent.mkdir(parents=True)
    record.write_text(LOOP_STAMPED + "# Notes\nfirst\n", encoding="utf-8")
    here = {"file_path": str(record)}
    assert _d("Edit", old_string="first", new_string="second", **here) == g.ALLOW
    assert _d("Edit", old_string="approved_hash: 'abc'\n---\n# Notes",
              new_string="approved_hash: 'abc'\n---\n# Remarks", **here) == g.ALLOW
    # changing a stamp line is writing one
    assert _d("Edit", old_string="'@lead'", new_string="'@other'", **here) == g.DENY
    assert _d("Edit", old_string="approved_by: '@lead'", new_string="approved_by: ''",
              **here) == g.ALLOW


def test_an_edit_of_a_record_that_cannot_be_read_is_judged_by_its_new_text():
    there = {"file_path": "/nowhere/loops/a/loop.md"}
    assert _d("Edit", old_string="_by: ''", new_string="_by: '@lead'", **there) == g.DENY
    assert _d("Edit", old_string="d: ''", new_string="d: '2026-12-25'", **there) == g.DENY
    assert _d("Edit", old_string="a", new_string="question: b", **there) == g.ALLOW
    assert _d("Edit", old_string="a", new_string="returned_by: '@member'", **there) == g.ALLOW


@pytest.mark.parametrize("edits", [5, "abc", {"a": 1}, [None, 3, "x"], None, []])
def test_a_multiedit_with_no_list_of_edits_does_not_raise(edits):
    assert _d("MultiEdit", file_path="loops/a/loop.md", edits=edits) == g.ALLOW


#: A timing test here never fails on a busy machine. Each call is timed five
#: times and the shortest kept, since load makes a run slower and never
#: faster. Growth is compared across sizes with a wide margin (four times for
#: twice the text, where the square would be four times and more at every
#: step). And no limit in seconds is under this one: a hook that hung took
#: 46 seconds, and a machine with a hundred jobs can stretch 50 ms to a second.
_SLOW = 5.0


def _best_of_five(call, times: int = 5):
    """What ``call`` returns, and the shortest of ``times`` timings of it."""
    import time
    best, got = None, None
    for _ in range(times):
        began = time.perf_counter()
        got = call()
        took = time.perf_counter() - began
        best = took if best is None else min(best, took)
    return got, best


def _grows_in_step(make, sizes, monkeypatch, expect=None) -> list[float]:
    """Judge ``make(size)`` at each size, each twice the one before, with the
    ceiling on a command's length lifted so that the reader itself is timed.
    Fails when twice the text takes more than four times as long."""
    monkeypatch.setattr(g, "_LOOP_COMMAND_LIMIT", 10 ** 9)
    timings = []
    for size in sizes:
        command = make(size)
        decision, took = _best_of_five(
            lambda: g.evaluate({"tool_name": "Bash", "cwd": "/repo",
                                "tool_input": {"command": command}})["decision"])
        if expect is not None:
            assert decision == expect, (size, decision)
        timings.append(took)
    for less, more in zip(timings, timings[1:]):
        assert more < 4.0 * less + 0.05, timings
    return timings


def _long_command(kind: str, size: int) -> str:
    words = "word " * (size // 5)
    start = "echo approved_by accept; "   # so that the command is read in full
    shapes = {
        "plain words": start + "echo " + words,
        "one apostrophe": start + "echo don't " + words,
        "one quoted word": start + "git add \"file.txt\" && echo " + words,
        "one double quote": start + "echo \"" + words,
        "a here-document": start + "cat > notes.md <<'EOF'\nIt doesn't matter. " + words + "\nEOF",
        "many quoted words": start + "echo " + "\"a\" " * (size // 4),
        "many substitutions": start + "echo " + "$(date) " * (size // 8),
        "nested substitutions": start + "echo " + "$(" * (size // 2),
        "many backticks": start + "echo " + "` " * (size // 2),
        "no spaces": start + "echo '" + "a" * size,
        "many backslashes": start + "echo " + "\\" * size,
        "many redirects": start + "echo " + "2>&1 " * (size // 5),
        "many shells": start + "sh x " * (size // 5),
        "many pythons": start + "python x " * (size // 9),
        "many seds": start + "echo loops/ " + "sed x " * (size // 6),
        "many commands": start + "murmurent -q " * (size // 13),
    }
    return shapes[kind][:size]


@pytest.mark.parametrize("kind", [
    "plain words", "one apostrophe", "one quoted word", "one double quote", "a here-document",
    "many quoted words", "many substitutions", "nested substitutions", "many backticks",
    "no spaces", "many backslashes", "many redirects", "many shells", "many pythons",
    "many seds", "many commands"])
def test_a_very_long_command_is_judged_quickly(kind):
    command = _long_command(kind, 60_000)
    decision, took = _best_of_five(lambda: _d("Bash", command=command))
    assert decision == g.ALLOW
    assert took < _SLOW, f"{took:.2f} s for {len(command):,} characters ({kind})"


def test_a_command_with_none_of_the_words_is_not_read_at_all(monkeypatch):
    def never(command):
        raise AssertionError("read in full: " + command)
    monkeypatch.setattr(g, "_read_shell", never)
    for command in ("ls -la", "git status && git diff", "echo \"start\" && pytest -q",
                    "cat > notes.md <<'EOF'\nIt doesn't matter.\nEOF"):
        assert _d("Bash", command=command) == g.ALLOW


def test_the_loop_block_leaves_the_profile_rules_alone():
    # the profile rules above still answer with their own reason
    assert "watch profile" in _why("Bash", command="murmurent lookout approve")
    assert "watch profile" in _why("Write", file_path="/repo/bookworm_watch.md", content=STAMPED)


# --- the inspector's second round: time, comments, runners, YAML, other people's folders ---

SIGNING = ["murmurent loop approve x", "murmurent loop memo accept C01-T1",
           "murmurent loop decide x --stop"]


def _adversarial_commands() -> list[str]:
    """Short commands built mechanically: the program, then 1 to 40 options,
    each followed by a doubled punctuation character or quote, a run of
    backslashes or a mix, inside each kind of string that is handed to
    something that runs it, and ending with a word that makes the hook read
    the command in full."""
    after = [c + c + " " for c in "\"'`()[]{},;:=|&<>#$!*?~^%@+-/."] \
        + ["\\" * k + " " for k in (1, 2, 3, 7, 8)] \
        + ["\"' ", "'\" ", "\"\"'' ", "=\"\" ", "='' ", "\"\\\" ", "$( ", "$(( ", "<<a ", "\\\n"]
    frames = [("bash -c '", "'"), ("bash -c \"", "\""), ("ssh server \"", "\""),
              ("python3 - <<EOF\n", "\nEOF"), ("bash <<'EOF'\n", "\nEOF"), ("eval \"", "\""),
              ("", ""), ("echo '", "'"), ("cd loops && sed -i ", " loop.md")]
    commands = []
    for piece in after:
        for n in (1, 2, 3, 5, 8, 13, 14, 16, 18, 20, 21, 30, 34, 40):
            for (head, tail), option in zip(frames * 2, ["--name", "-a"] * len(frames)):
                if piece.count("'") and head.endswith("'") or piece.count('"') and head.endswith('"'):
                    continue   # the quote would end the string
                body = "murmurent " + (option + piece) * n
                commands.append(f"{head}{body}list # accept{tail}")
                commands.append(f"{head}{body}loop status; echo approved_by: accept{tail}")
    return commands


def test_short_commands_built_to_be_slow_are_each_judged_in_a_fraction_of_a_second():
    """The hook runs on every Bash, Write and Edit call of every member, and
    no answer in time is a refused call. One pattern here once took 46
    seconds on 134 characters. Nothing in the block can do that now: a
    command is cut into words and the words are looked through with loops."""
    import time
    commands = _adversarial_commands()
    assert len(commands) > 5000 and max(map(len, commands)) < 700
    slow = []
    for command in commands:
        started = time.perf_counter()
        g.evaluate({"tool_name": "Bash", "tool_input": {"command": command}})
        took = time.perf_counter() - started
        if took > 0.2:   # slow once: the machine, or the command? Timed again.
            took = _best_of_five(lambda: g.evaluate(
                {"tool_name": "Bash", "tool_input": {"command": command}}))[1]
            if took > _SLOW:
                slow.append(f"{took:.2f} s: {command!r}")
    assert not slow, f"{len(slow)} slow:\n" + "\n".join(slow[:20])


@pytest.mark.parametrize("option", ['--name="" ', "--out='' ", '-a"" ', '--name="x" ', "-v' "])
@pytest.mark.parametrize("n", [14, 18, 40])
def test_the_command_that_hung_is_allowed_at_once(option, n):
    for head, tail in (("bash -c '", "'"), ("python - <<EOF\n", "\nEOF"), ("ssh server \"", "\"")):
        if (option.count("'") and head.startswith("bash")) or \
                (option.count('"') and head.startswith("ssh")):
            continue
        command = f"{head}murmurent {option * n}list # accept{tail}"
        decision, took = _best_of_five(lambda: _d("Bash", command=command))
        assert decision == g.ALLOW and took < _SLOW, (decision, took)


def test_no_pattern_of_the_loop_block_can_backtrack():
    """Every regular expression of the block is one class of characters,
    repeated or not, or a choice between fixed words: no two repeats side by
    side and none inside another."""
    import inspect
    import re
    source = inspect.getsource(g)
    block = source.split("# ---- lab in the loop", 1)[1].split("# ---- end of the lab-in-the-loop", 1)[0]
    patterns = re.findall(r're\.compile\(\s*r?"""(.*?)"""|re\.compile\(\s*r?"(.*?)"\)', block, re.S)
    assert len(patterns) >= 8
    for triple, single in patterns:
        pattern = triple or single
        repeats = len(re.findall(r"(?<!\\)[+*]|\{\d", pattern))
        assert repeats <= 1, pattern
        if repeats:
            assert re.fullmatch(r"\[(?:\\.|[^\]\\])+\][+*]", pattern), pattern


@pytest.mark.parametrize("sign", SIGNING)
@pytest.mark.parametrize("shape", [
    # a comment with an apostrophe before and after the command
    "# don't forget the loop's name\n{s}\n# it's the lead who signs",
    "# what's next\n{s}\necho 'done'",
    "ls  # isn't it\n{s}",
    # ordinary forms
    "OUT=\"$({s} 2>&1)\"; echo \"$OUT\"",
    "x=1; if true; then {s}; fi",
    "for l in a b; do {s}; done",
    "{{ {s}; }} 2>&1 | tail -5",
    "echo $((1<<4))\n{s}",
    "env FOO=1 {s}",
    "conda run -n lab {s}",
    "cat <<'EOF' | /bin/bash\n{s}\nEOF",
    "/bin/bash <<< '{s}'",
    # the command inside a string another program runs
    "python -c \"import os; os.system('{s}')\"",
    "python3 -c 'import subprocess; subprocess.run(\"{s}\".split())'",
    "python3 - <<'EOF'\nimport subprocess\nsubprocess.run('{s}', shell=True)\nEOF",
    "Rscript -e 'system(\"{s}\")'",
    "perl -e 'system(\"{s}\")'",
    "ruby -e 'system(\"{s}\")'",
    "node -e 'require(\"child_process\").execSync(\"{s}\")'",
    "watch -n 60 '{s}'",
    "sbatch --wrap '{s}'",
    "srun --pty sh -c '{s}'",
    "flock /tmp/lock -c '{s}'",
    "sudo -u lead -i '{s}'",
    "docker exec lab '{s}'",
    "at now <<EOF\n{s}\nEOF",
    "env -S '{s}'",
    "sg lab -c '{s}'",
])
def test_more_forms_that_run_a_signing_command_are_refused(sign, shape):
    assert _d("Bash", command=shape.format(s=sign)) == g.DENY


@pytest.mark.parametrize("command", [
    # a comment is not a command, and neither is the text after one
    "murmurent loop status x  # then the lead runs murmurent loop approve x",
    "# murmurent loop approve x\nmurmurent loop check x",
    "echo a#b; murmurent loop status # accept",
    # the runners, handed something that does not sign
    "python -c \"print('accepted', 3)\"",
    "python - <<'EOF'\nprint('we decide later')\nEOF",
    "Rscript -e 'print(\"approve\")'",
    "watch -n 60 'murmurent loop status x'",
    "sbatch --wrap 'python fit.py --accept 0.5'",
    "docker exec lab 'pytest -k accept'",
    "sudo -u lead -i 'ls'",
    "ssh server 'murmurent --name=\"\" list # accept'",
    "gh pr review 12 --approve --body \"I approve of this; it's good\"",
    "murmurent loop memo decline C01-T1 --reason 'cannot accept this week'",
    "murmurent loop return C01-T1 table.csv --report 'we accept the limits'",
    "x=$((1<<4)); echo accept $x",
])
def test_comments_and_runners_that_do_not_sign_are_allowed(command):
    assert _d("Bash", command=command) == g.ALLOW


def test_words_this_block_does_not_chase():
    """Known limits, stated in the guide: the program held in a variable,
    and the words given to a script apart from the code that runs them.
    Here so that a change in either is noticed."""
    assert _d("Bash", command="MUR=\"uv run murmurent\"\n$MUR loop approve x") == g.ALLOW
    assert _d("Bash", command="python -c 'from murmurent.cli import cli; cli()' loop approve x") \
        == g.ALLOW
    # ... while a list of the words inside a script handed to Python is seen.
    listed = "python3 - <<'EOF'\nimport subprocess\nsubprocess.run(['murmurent', 'loop', 'approve'])\nEOF"
    assert _d("Bash", command=listed) == g.DENY


def test_a_stamp_written_from_inside_the_loops_own_folder(tmp_path):
    """The session is in the loop's folder, so the command names no
    ``loops`` at all. The call says which folder the session is in."""
    folder = tmp_path / "loops" / "a"
    (folder / "cycle_01" / "memos").mkdir(parents=True)

    def bash(command, cwd):
        return g.evaluate({"tool_name": "Bash", "cwd": str(cwd),
                           "tool_input": {"command": command}})["decision"]
    fill = "sed -i \"s/^approved_by: ''/approved_by: '@lead'/\" "
    assert bash(fill + "loop.md", folder) == g.DENY
    assert bash(fill + "cycle_01/design.md", folder) == g.DENY
    assert bash(fill + "C01-T1.md", folder / "cycle_01" / "memos") == g.DENY
    assert bash("cat > loop.md <<EOF\n---\napproved_by: '@lead'\n---\nEOF", folder) == g.DENY
    assert bash("grep -v approved_by loop.md > loop.md.new", folder) == g.DENY
    # the same words in a folder that is no loop's, and reads inside one
    assert bash(fill + "loop.md", tmp_path) == g.ALLOW
    assert bash("grep -n approved_by loop.md", folder) == g.ALLOW
    assert bash("grep -n approved_by loop.md > /tmp/who.txt", folder) == g.ALLOW
    # Write and Edit with a path read from the session's folder
    call = {"tool_name": "Write", "cwd": str(folder),
            "tool_input": {"file_path": "loop.md", "content": LOOP_STAMPED}}
    assert g.evaluate(call)["decision"] == g.DENY


@pytest.mark.parametrize("front", [
    "{loop: x, approved_by: '@lead', approved: '2026-12-25', approved_hash: abc}",
    "loop: x\n? approved_by\n: '@lead'\napproved: ''",
    "loop: x\n\"approved\\x5fby\": '@lead'\napproved: ''",
    "loop: x\napproved_by:\n\n  '@lead'\napproved: ''",
    "loop: x\rapproved_by: '@lead'\rapproved: ''",
    "loop: x\napproved_by: !!str '@lead'",
    "loop: x\napproved_by: |-\n  @lead",
    "loop: x\napproved_by: &who '@lead'",
    "loop: x\napproved_by: # who\n  '@lead'",
    "loop: x\napproved_by: ''\napproved_by: '@lead'",
    "loop: x\nApproved: no\napproved: true",
])
def test_a_filled_stamp_in_any_spelling_murmurent_reads_is_refused(front, tmp_path):
    """The text is read with the reader murmurent uses for records, so
    whatever that reader takes for a filled stamp line is one here."""
    from murmurent.core import loop_records
    text = f"---\n{front}\n---\nbody\n"
    file = tmp_path / "loop.md"
    file.write_text(text, encoding="utf-8")
    meta = loop_records.read_record(file).meta
    assert any(meta.get(key) for key in ("approved_by", "approved", "approved_hash"))
    assert _d("Write", file_path=LOOP_RECORD, content=text) == g.DENY


@pytest.mark.parametrize("front", [
    "loop: x\napproved_by: ''\napproved: \"\"\napproved_hash: ~",
    "loop: x\napproved_by: null\napproved:\napproved_hash:   # not yet",
    "{loop: x, approved_by: '', approved: null}",
    "loop: x\nnote: \"approved_by: '@lead' is written by the command\"",
    "loop: x\nhistory:\n  - {by: '@lead', to: approved}",
    "loop: x\nreturned_by: '@bench'\ngroup_by: site",
])
def test_a_record_with_empty_stamp_lines_in_any_spelling_may_be_written(front):
    assert _d("Write", file_path=LOOP_RECORD, content=f"---\n{front}\n---\nbody\n") == g.ALLOW


def test_a_record_whose_top_part_cannot_be_read_may_not_name_a_stamp_line(tmp_path):
    broken = "---\nloop: [x\napproved_by: '@lead'\n---\nbody\n"
    assert _d("Write", file_path=LOOP_RECORD, content=broken) == g.DENY
    assert "cannot be read" in _why("Write", file_path=LOOP_RECORD, content=broken)
    assert "person's signature" in _why("Write", file_path=LOOP_RECORD, content=broken)
    assert _d("Write", file_path=LOOP_RECORD, content="---\nloop: [x\n---\nbody\n") == g.ALLOW
    # no closing line, a top part that is a list, and one too large to read
    assert _d("Write", file_path=LOOP_RECORD, content="---\napproved_by: '@lead'\n") == g.DENY
    assert _d("Write", file_path=LOOP_RECORD, content="---\n- approved_by\n---\n") == g.DENY
    large = "---\nloop: x\n" + "note: x\n" * 5000 + "approved_by: ''\n---\n"
    assert _d("Write", file_path=LOOP_RECORD, content=large) == g.DENY
    huge = "---\nloop: x\n---\n" + "approved_by: ''\n" * 70_000
    assert len(huge) > 1_000_000 and _d("Write", file_path=LOOP_RECORD, content=huge) == g.DENY
    assert _d("Write", file_path=LOOP_RECORD, content="x" * 1_100_000) == g.ALLOW
    # a text with no top part at all holds no stamp murmurent would read
    assert _d("Write", file_path=LOOP_RECORD, content="approved_by: '@lead'\n") == g.ALLOW
    # an edit of a record that is too large to read
    record = tmp_path / "loops" / "a" / "loop.md"
    record.parent.mkdir(parents=True)
    record.write_text(LOOP_DRAFT + "x" * 1_100_000, encoding="utf-8")
    here = {"file_path": str(record)}
    assert _d("Edit", old_string="# Design", new_string="# Plan", **here) == g.ALLOW
    assert _d("Edit", old_string="approved_by: ''", new_string="approved_by: '@lead'",
              **here) == g.DENY


def test_a_write_over_a_signed_record_that_keeps_its_signature_is_allowed(tmp_path):
    """What is refused is a stamp value the record did not have."""
    record = tmp_path / "loops" / "a" / "loop.md"
    record.parent.mkdir(parents=True)
    record.write_text(LOOP_STAMPED + "# Notes\n", encoding="utf-8")
    here = {"file_path": str(record)}
    assert _d("Write", content=LOOP_STAMPED + "# Other notes\n", **here) == g.ALLOW
    assert _d("Write", content=LOOP_STAMPED.replace("'abc'", "'abd'"), **here) == g.DENY
    assert _d("Write", content=LOOP_DRAFT, **here) == g.ALLOW
    # an edit in a spelling a line-by-line reading would miss
    assert _d("Edit", old_string="approved_by: '@lead'", new_string="approved_by: &w '@other'",
              **here) == g.DENY
    record.write_text(LOOP_DRAFT.replace("approved_by: ''\n", ""), encoding="utf-8")
    assert _d("Edit", old_string="loop: x\n", new_string="loop: x\n? approved_by\n: '@x'\n",
              **here) == g.DENY
    assert _d("Edit", old_string="loop: x\n", new_string="loop: x\n? approved_by\n: ''\n",
              **here) == g.ALLOW


@pytest.mark.parametrize("path", [
    "/repo/src/loops/review.py", "/repo/audio/loops/meta.yaml", "/repo/src/loops/README.md",
    "/repo/loops/a/notes.md", "/repo/loops/assay_formats/plate_viability.yaml",
    "/repo/loops/a/cycle_01/memos/C01-T1_samples.csv", "/repo/loops/design.md",
    "/repo/docs/loops/design.txt"])
def test_a_file_under_a_folder_named_loops_that_is_no_record_is_not_its_business(path):
    assert _d("Write", file_path=path, content=LOOP_STAMPED) == g.ALLOW
    assert _d("Edit", file_path=path, old_string="approved_by: ''",
              new_string="approved_by: '@lead'") == g.ALLOW


@pytest.mark.parametrize("command", [
    # another project's folder that happens to be called loops, and other keys
    "sed -i 's/group_by: site/group_by: batch/' src/loops/config.yaml",
    "echo 'order_by: date' >> analysis/loops/settings.yaml",
    "cat > notes.md <<EOF\nBoth loops approved: cycle 2 can start\nEOF",
    "echo \"event loops approved: 3\" > summary.txt",
    "python fit.py --input sim/loops/ --sorted_by: time",
    "sed -i 's/sorted_by: a/sorted_by: b/' loops/a/analysis.md",
    # reading a stamp line, with the output kept somewhere else
    "grep -n approved_by loops/a/loop.md > /tmp/who.txt",
    "grep -rn approved_by loops/ | tee who.txt",
    "cp loops/a/loop.md /tmp/copy.md && grep approved_by /tmp/copy.md",
    "git show HEAD:loops/a/loop.md | grep 'approved:'",
    "python -c \"import yaml; print(yaml.safe_load(open('loops/a/loop.md').read()"
    ".split('---')[1])['approved_by'])\"",
    "ssh server \"grep approved_by repo/loops/a/loop.md\"",
    # a script saved to a file: what it does is not in the command's text
    "uv run python scripts/who_signed.py loops/a/loop.md --field approved_by",
    "python3 scripts/who_signed.py loops/a/loop.md --field approved_by > /tmp/who.txt",
    "Rscript scripts/who_signed.R loops/a/loop.md approved_by",
])
def test_other_folders_named_loops_and_reads_of_a_stamp_line_are_allowed(command):
    assert _d("Bash", command=command) == g.ALLOW


@pytest.mark.parametrize("command", [
    "grep -v approved_by loops/a/loop.md | tee loops/a/loop.md.new",
    "cp /tmp/forged.md loops/a/loop.md && grep approved_by loops/a/loop.md",
    "ssh server \"sed -i 's/_by: ../_by: me/' repo/loops/a/loop.md\"",
    "python3 - <<'EOF'\nfrom pathlib import Path\np = Path('loops/a/loop.md')\n"
    "p.write_text(p.read_text() + 'approved_hash: x')\nEOF",
    "for f in loops/*/loop.md; do sed -i \"s/approved_by: ''/approved_by: me/\" \"$f\"; done",
    "echo \"approved_by: me\" > \"$RECORD\"; ls loops/a/loop.md",
])
def test_writes_of_a_stamp_line_into_a_record_are_still_refused(command):
    assert _d("Bash", command=command) == g.DENY


@pytest.mark.parametrize("value", [None, 5, 1.5, True, [], [1], {}, {"a": 1}, "", "\x00",
                                   "a\x00b", "x" * 5000, "loops/a/loop.md", "/", "loops", [None],
                                   [{"new_string": 5}], [[]]])
def test_odd_values_in_a_call_about_a_loop_record_never_raise(value, tmp_path):
    record = tmp_path / "loops" / "a" / "loop.md"
    record.parent.mkdir(parents=True)
    record.write_text(LOOP_DRAFT, encoding="utf-8")
    for tool in ("Bash", "Write", "Edit", "MultiEdit", "NotebookEdit"):
        for path in (str(record), "loops/a/loop.md", "loops/\x00/loop.md", str(record.parent)):
            for key in ("command", "content", "old_string", "new_string", "edits", "new_source",
                        "replace_all", "file_path", "notebook_path"):
                args = {"file_path": path, "old_string": "# Design", "new_string": "text",
                        "command": "echo accept", "content": "text"}
                args[key] = value
                for cwd in ("", None, 5, str(tmp_path)):
                    decision = g.evaluate({"tool_name": tool, "tool_input": args, "cwd": cwd})
                    assert decision["decision"] in (g.ALLOW, g.DENY)


# --- the inspector's third round: bounds on a record's text, one pass, links, folders ---

FILL = "s/^approved_by:.*/approved_by: \"@lead\"/"


def _bash(command: str, cwd: str = "/repo") -> str:
    return g.evaluate({"tool_name": "Bash", "tool_input": {"command": command},
                       "cwd": cwd})["decision"]


def _in_a_child(code: str, seconds: int = 120) -> tuple[str, float]:
    """Judge one call in another Python with 2 GB of memory at most, so that
    a fault here cannot hang or fill the computer the tests run on. ``code``
    must set ``call``. Returns the decision, or TIMEOUT, and the seconds."""
    import subprocess
    import sys
    script = ("import resource, time, json\n"
              "resource.setrlimit(resource.RLIMIT_AS, (2 * 2**30, 2 * 2**30))\n"
              "from murmurent.hooks import watch_approval_guard as g\n" + code +
              "\nt = time.perf_counter()\n"
              "try:\n    d = g.evaluate(call)['decision']\n"
              "except BaseException as e:\n    d = 'RAISED ' + type(e).__name__\n"
              "print(json.dumps([d, time.perf_counter() - t]))\n")
    try:
        done = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True,
                              timeout=seconds)
    except subprocess.TimeoutExpired:
        return "TIMEOUT", float(seconds)
    assert done.returncode == 0, done.stderr[-1500:]
    decision, took = json.loads(done.stdout.strip().splitlines()[-1])
    return decision, took


def _alias_chain(levels: int, key: str = "approved_by") -> str:
    front = "n0: &n0 [" + ",".join(["x"] * 9) + "]\n"
    for i in range(1, levels + 1):
        front += f"n{i}: &n{i} [" + ",".join([f"*n{i - 1}"] * 9) + "]\n"
    return "---\n" + front + f"{key}: *n{levels}\n---\nbody\n"


@pytest.mark.parametrize("levels", [3, 8, 12])
def test_a_small_text_that_stands_for_an_enormous_value_is_refused_at_once(levels):
    """A chain of YAML aliases: under 600 characters that load in no time
    and would be billions of characters as text. The hook never turns a
    loaded value into text and never walks it, and refuses a top part that
    uses an anchor or an alias before loading it."""
    text = _alias_chain(levels)
    assert len(text) < 700
    decision, took = _in_a_child(f"call = {{'tool_name': 'Write', 'tool_input': "
                                 f"{{'file_path': '/repo/loops/x/loop.md', 'content': {text!r}}}}}")
    assert decision == "deny" and took < _SLOW, (decision, took)


def test_a_top_part_with_an_anchor_or_an_alias_is_refused_with_its_own_sentence(tmp_path):
    for front in ("a: &a x\napproved_by: *a", "a: &a x\napproved_by: ''",
                  "base: &b\n  approved_by: '@lead'\n<<: *b", "\"\\x61pproved_by\": &a [x]\nb: *a"):
        text = f"---\n{front}\n---\nbody\n"
        assert _d("Write", file_path=LOOP_RECORD, content=text) == g.DENY
        assert "anchor or alias" in _why("Write", file_path=LOOP_RECORD, content=text)
    # an asterisk or an ampersand in a title is neither
    for front in ("title: the *best* loop\napproved_by: ''", "title: 'R&D and *more*'",
                  "question: does A & B beat *either* alone?\napproved: ''"):
        assert _d("Write", file_path=LOOP_RECORD, content=f"---\n{front}\n---\n") == g.ALLOW
    # an edit that would bring one in
    record = tmp_path / "loops" / "a" / "loop.md"
    record.parent.mkdir(parents=True)
    record.write_text(LOOP_DRAFT, encoding="utf-8")
    assert _d("Edit", file_path=str(record), old_string="loop: x",
              new_string="loop: &l x\nother: *l") == g.DENY


@pytest.mark.parametrize("value,filled", [
    ("''", False), ('""', False), ("~", False), ("null", False), ("", False), ("' '", False),
    ("'@lead'", True), ("x", True), ("0", True), ("false", True), ("[]", True), ("{}", True),
    ("[a, [b, [c]]]", True), ("2026-12-25", True), ("1.5", True), ("!!binary aGk=", True),
])
def test_a_stamp_line_is_filled_by_anything_but_nothing_and_empty_text(value, filled):
    text = f"---\nloop: x\napproved_by: {value}\n---\n"
    assert _d("Write", file_path=LOOP_RECORD, content=text) == (g.DENY if filled else g.ALLOW)


def test_a_stamp_value_is_never_turned_into_text_or_walked(monkeypatch):
    """The value of a stamp line is judged by its kind and its length."""
    from murmurent.core import frontmatter

    class Loud:
        def __str__(self):
            raise AssertionError("turned into text")
        __repr__ = __iter__ = __len__ = __eq__ = __bool__ = __str__

    class Parsed:
        meta = {"approved_by": Loud(), "approved": None, "approved_hash": ""}
    monkeypatch.setattr(frontmatter, "parse_text", lambda text, source=None: Parsed())
    assert g._loop_stamps("---\nloop: x\n---\n")[1] == "read"
    assert _d("Write", file_path=LOOP_RECORD, content="---\nloop: x\n---\n") == g.DENY


@pytest.mark.parametrize("front", [
    "approved: " + "[" * 150, "approved: " + "{a: " * 150 + "}" * 150,
    "\n".join(" " * i + "a:" for i in range(240)) + "\napproved: ''",
    "\n".join("  " * i + "- a:" for i in range(40)) + "\napproved: ''",
    "approved: " + "[" * 30 + "]" * 30,
])
def test_a_top_part_that_nests_too_deep_is_not_loaded(front, monkeypatch):
    from murmurent.core import frontmatter

    def never(text, source=None):
        raise AssertionError("loaded")
    monkeypatch.setattr(frontmatter, "parse_text", never)
    text = f"---\n{front}\n---\n"
    assert g._loop_stamps(text) == ({}, "unreadable")
    assert _d("Write", file_path=LOOP_RECORD, content=text) == g.DENY


def test_a_record_as_murmurent_writes_it_is_within_every_bound():
    history = "".join(f"  - {{by: '@lead', to: approved, at: '2026-12-25T10:{i:02d}'}}\n"
                      for i in range(60))
    text = ("---\nloop: x\nquestion: \"does [A] beat {B}?\"\ndesignated: ['@a', '@b']\n"
            "limits:\n  cycles: {max: 3}\n  repeats:\n    - {of: 1, max: 2}\n"
            f"history:\n{history}approved_by: ''\napproved: ''\napproved_hash: ''\n---\nbody\n")
    assert g._loop_stamps(text) == ({}, "read")
    assert g._loop_stamps(text.replace("approved_by: ''", "approved_by: '@lead'")) \
        == ({"approved_by": "@lead"}, "read")


@pytest.mark.parametrize("doublings", [24, 40])
def test_edits_tried_on_a_copy_cannot_make_it_grow_without_end(tmp_path, doublings):
    """The same small edit many times over: every `q` becomes `qq`. The size
    the text would have is worked out before each replacement is made."""
    record = tmp_path / "loops" / "x" / "loop.md"
    record.parent.mkdir(parents=True)
    record.write_text("---\nloop: x\n---\nq\n", encoding="utf-8")
    code = (f"edits = [{{'old_string': 'q', 'new_string': 'qq', 'replace_all': True}}] * {doublings}\n"
            f"call = {{'tool_name': 'MultiEdit', 'tool_input': {{'file_path': {str(record)!r}, "
            "'edits': edits}}\n")
    decision, took = _in_a_child(code)
    assert decision == "deny" and took < _SLOW, (decision, took)


def test_an_edit_that_would_make_a_record_enormous_is_refused(tmp_path):
    record = tmp_path / "loops" / "x" / "loop.md"
    record.parent.mkdir(parents=True)
    record.write_text("---\nloop: x\n---\n" + "q\n" * 50_000, encoding="utf-8")
    code = (f"call = {{'tool_name': 'Edit', 'tool_input': {{'file_path': {str(record)!r}, "
            "'old_string': '\\n', 'new_string': '\\n' + 'z' * 10_000, 'replace_all': True}}\n")
    decision, took = _in_a_child(code)
    assert decision == "deny" and took < _SLOW, (decision, took)
    assert "very large" in g.LOOP_UNREADABLE_WHY
    # the same edit made once is an ordinary edit
    assert _d("Edit", file_path=str(record), old_string="q\n", new_string="r\n") == g.ALLOW


def test_one_call_makes_a_bounded_number_of_edits_to_a_record(tmp_path):
    record = tmp_path / "loops" / "x" / "loop.md"
    record.parent.mkdir(parents=True)
    record.write_text(LOOP_DRAFT, encoding="utf-8")
    edit = {"old_string": "Design", "new_string": "Design"}
    assert _d("MultiEdit", file_path=str(record), edits=[edit] * 200) == g.ALLOW
    assert _d("MultiEdit", file_path=str(record), edits=[edit] * 201) == g.DENY


def test_what_cannot_be_judged_within_memory_is_refused_and_never_raises(monkeypatch):
    def out_of_memory(*args, **kwargs):
        raise MemoryError
    monkeypatch.setattr(g, "_loop_text_signs", out_of_memory)
    assert _d("Write", file_path=LOOP_RECORD, content=LOOP_DRAFT) == g.DENY

    def too_deep(*args, **kwargs):
        raise RecursionError
    monkeypatch.setattr(g, "_loop_command_state", too_deep)
    assert _d("Bash", command="ls") == g.DENY


@pytest.mark.parametrize("piece", ["-/murmurent ", "a=/murmurent ", "--cov=src/murmurent ",
                                   "PYTHONPATH=/repos/murmurent ", "murmurent -a ",
                                   "murmurent loop -a b ", "x murmurent loop memo "])
def test_a_long_command_of_words_that_end_in_the_programs_name_grows_in_step(piece, monkeypatch):
    """Twice the text takes about twice the time: the words of a command are
    walked once. An option or NAME=value that ends in the program's name is
    not the program. Measured with the ceiling on length lifted."""
    timings = _grows_in_step(lambda size: piece * (size // len(piece)) + "approve",
                             (100_000, 200_000, 400_000), monkeypatch,
                             expect=g.ALLOW)   # the three words never come in order
    assert timings[-1] < 2 * _SLOW, timings


@pytest.mark.parametrize("command,signs", [
    ("pytest --cov=src/murmurent loop approve", False),
    ("PYTHONPATH=/repos/murmurent loop approve x", False),
    ("ls -/murmurent loop approve", False),
    ("murmurent loop memo list accept", False),
    ("murmurent loop status approve", False),
    ("murmurent murmurent loop approve x", True),
    ("murmurent x murmurent --verbose loop A=1 approve x", True),
    ("murmurent loop memo --json accept C01-T1", True),
    ("murmurent loop murmurent loop decide", True),
    ("python3 -mmurmurent.cli loop approve x", True),
    ("python -mmurmurent loop decide x --stop", True),
])
def test_the_signing_words_are_found_in_one_pass(command, signs):
    assert g._signs(command.split()) is signs
    assert _bash(command) == (g.DENY if signs else g.ALLOW)


@pytest.fixture()
def linked(tmp_path):
    """A made-up repository with one loop, a link to its loop record and a
    link to its memos folder."""
    memos = tmp_path / "loops" / "x" / "cycle_01" / "memos"
    memos.mkdir(parents=True)
    (tmp_path / "loops" / "x" / "loop.md").write_text(LOOP_DRAFT, encoding="utf-8")
    (memos / "C01-T1.md").write_text(LOOP_DRAFT, encoding="utf-8")
    (tmp_path / "notes.md").write_text(LOOP_DRAFT, encoding="utf-8")
    (tmp_path / "link.md").symlink_to(tmp_path / "loops" / "x" / "loop.md")
    (tmp_path / "plain.md").symlink_to(tmp_path / "notes.md")
    (tmp_path / "m").symlink_to(memos)
    return tmp_path


def test_a_record_reached_through_a_link_is_the_record(linked):
    here = str(linked)
    for path in ("link.md", "m/C01-T1.md", "m/C01-T9.md"):
        full = str(linked / path)
        assert _d("Write", file_path=full, content=LOOP_STAMPED) == g.DENY
        assert _d("Write", file_path=full, content=LOOP_DRAFT) == g.ALLOW
        assert g.evaluate({"tool_name": "Write", "cwd": here, "tool_input": {
            "file_path": path, "content": LOOP_STAMPED}})["decision"] == g.DENY
    for path in ("link.md", "m/C01-T1.md"):
        full = str(linked / path)
        assert _d("Edit", file_path=full, old_string="approved_by: ''",
                  new_string="approved_by: '@lead'") == g.DENY
        assert _d("MultiEdit", file_path=full, edits=[
            {"old_string": "approved_by: ''", "new_string": "approved_by: '@lead'"}]) == g.DENY
        assert _d("Edit", file_path=full, old_string="# Design", new_string="# Plan") == g.ALLOW
    assert _bash(f"sed -i --follow-symlinks '{FILL}' link.md", here) == g.DENY
    assert _bash(f"sed -i '{FILL}' m/C01-T1.md", here) == g.DENY
    assert _bash(f"echo 'approved_by: x' >> link.md", here) == g.DENY
    assert _bash(f"cd m && sed -i '{FILL}' C01-T1.md", here) == g.DENY
    # a link that leads to a file that is no record, and reads through a link
    assert _d("Write", file_path=str(linked / "plain.md"), content=LOOP_STAMPED) == g.ALLOW
    assert _bash(f"sed -i '{FILL}' plain.md", here) == g.ALLOW
    assert _bash("grep -n approved_by link.md m/C01-T1.md > /tmp/who.txt", here) == g.ALLOW


@pytest.mark.parametrize("path", [
    "Loops/x/loop.md", "LOOPS/x/cycle_01/memos/C01-T1.md", "loops/x/cycle_01/Memos/C01-T1.md",
    "loops/x/cycle_01/RETURNS/C01-T1_r1.md", "loops/x/Cycle_01/Design.MD"])
def test_folder_names_are_compared_without_regard_to_letter_case(path):
    assert _d("Write", file_path="/repo/" + path, content=LOOP_STAMPED) == g.DENY
    assert _d("Write", file_path="/repo/" + path, content=LOOP_DRAFT) == g.ALLOW
    assert _bash(f"sed -i '{FILL}' {path}") == g.DENY
    assert _bash(f"echo 'approved_by: x' >> {path}") == g.DENY
    assert _bash(f"grep -n approved_by {path}") == g.ALLOW


@pytest.mark.parametrize("command", [
    f"cd loops/x/cycle_01/memos && sed -i '{FILL}' C01-T1.md",
    f"cd loops/x/cycle_01 && cd memos && sed -i '{FILL}' C01-T1.md",
    f"cd loops/x && cd cycle_01/memos; echo 'approved_by: x' >> C01-T1.md",
    f"pushd loops/x/cycle_01/memos; printf 'approved_by: x\\n' >> C01-T1.md; popd",
    f"cd /repo/loops/x && sed -i '{FILL}' loop.md",
    f"(cd /tmp); cd loops/x; sed -i '{FILL}' loop.md",
    f"cd /tmp && cd /repo/loops/x/cycle_01/returns && sed -i '{FILL}' *",
    f"cd loops/x/cycle_01/memos && ls && sed -i '{FILL}' ../design.md",
    # a folder the hook cannot follow, and then a write
    f"cd \"$LOOP\" && sed -i '{FILL}' loop.md",
    f"cd $(git rev-parse --show-toplevel)/loops/x && echo 'approved_by: x' >> loop.md",
    f"pushd \"my folder\" && sed -i '{FILL}' design.md",
    f"cd - && tee -a loop.md <<< 'approved_by: x'",
])
def test_the_folder_a_command_is_in_is_followed_through_cd(command):
    assert _bash(command) == g.DENY


@pytest.mark.parametrize("command", [
    "cd loops/x/cycle_01/memos && grep -n approved_by C01-T1.md",
    "cd loops/x/cycle_01/memos && grep -n approved_by C01-T1.md > /tmp/who.txt",
    f"cd loops/x && cd /tmp && sed -i '{FILL}' scratch.md",
    f"cd docs && sed -i '{FILL}' design.md",
    "cd \"$LOOP\" && grep -n approved_by loop.md",
    "cd $(git rev-parse --show-toplevel) && grep -rn approved_by loops/ | wc -l",
    "cd \"$ROOT\" && git commit -m 'explain the approved_by: line' docs/lab_loop.md",
])
def test_reads_and_writes_elsewhere_after_a_cd_are_allowed(command):
    assert _bash(command) == g.ALLOW


@pytest.mark.parametrize("command", [
    f"yq -i --front-matter=process '.approved_by = \"@lead\"' loops/x/loop.md",
    "sd '^approved_by:.*' 'approved_by: \"@lead\"' loops/x/loop.md",
    f"sed '{FILL}' loops/x/loop.md | sponge loops/x/loop.md",
    f"gsed -i '{FILL}' loops/x/loop.md",
    "ruby -pi -e '$_.sub!(/^approved_by:.*/, %q(approved_by: x))' loops/x/loop.md",
    "git -C . apply <<EOF\n--- a/loops/x/loop.md\n+approved_by: '@lead'\nEOF",
    "git -c core.editor=true -C /repo am <<EOF\n+++ b/loops/x/loop.md\n+approved_by: x\nEOF",
    "some_new_editor --set approved_by=@lead loops/x/cycle_01/memos/C01-T1.md",
    "python3 -c 'import sys; print(sys.argv)' loops/x/loop.md approved_by: x",
    "python3 scripts/fill.py loops/x/loop.md > loops/x/loop.md; echo approved_by",
    "some_new_editor --set approved_by=@lead --file=loops/x/loop.md",
    f"some_new_editor '{FILL}' loops/x/cycle_01/memos/",
    f"some_new_editor '{FILL}' loops/*/loop.md",
    "grep -v approved_by /tmp/a.md > loops/x/loop.md",
    "cat /tmp/signed.md | tee loops/x/cycle_01/design.md | grep approved_by",
    f"sudo -u lead sed -i '{FILL}' loops/x/loop.md",
    f"timeout 5 nice -n 3 yq -i '.approved_by = 1' loops/x/loop.md",
    f"if true; then sd approved_by: x loops/x/loop.md; fi",
])
def test_only_a_program_that_reads_may_name_a_record_beside_a_stamp_key(command):
    """The rule is turned round: not a list of editors that grows, but a
    short list of programs that only read."""
    assert _bash(command) == g.DENY


@pytest.mark.parametrize("command", [
    "grep -n 'approved_by' loops/x/loop.md > /tmp/out.txt",
    "rg -n approved_hash loops/ | wc -l",
    "sed -n '/^approved_by:/p' loops/x/cycle_01/memos/C01-T1.md | tee /tmp/out.txt",
    "awk -F: '/^approved_by/{print $2}' loops/x/loop.md > /tmp/who.txt",
    "cat loops/x/loop.md | grep approved_by | head -3",
    "head -20 loops/x/loop.md; tail -n 5 loops/x/cycle_01/design.md | grep 'approved:'",
    "diff <(grep approved_by loops/x/loop.md) <(grep approved_by loops/y/loop.md)",
    "git diff -- loops/x/loop.md | grep approved_by",
    "git log -p -S approved_hash -- loops/x/loop.md",
    "git -C /repo show HEAD:loops/x/loop.md | grep 'approved:'",
    "git grep -n approved_by -- loops/",
    "git add loops/x/loop.md && git commit -m 'approved_by: left empty for the lead'",
    "for f in loops/*/loop.md; do grep -H approved_by \"$f\"; done",
    "if grep -q \"approved_by: ''\" loops/x/loop.md; then echo unsigned; fi",
    "cp loops/x/loop.md /tmp/copy.md && grep approved_by /tmp/copy.md",
    "find loops -name '*.md' | xargs grep -l approved_by",
    "sudo grep approved_by loops/x/loop.md",
    "murmurent loop check x && grep approved_by loops/x/loop.md",
    "wc -l loops/x/loop.md; echo 'approved_by: is the first of three lines'",
])
def test_programs_that_only_read_may_name_a_record_beside_a_stamp_key(command):
    assert _bash(command) == g.ALLOW


@pytest.mark.parametrize("sign", SIGNING)
@pytest.mark.parametrize("shape", [
    # where the reader of the shell was wrong
    "echo $'it\\'s done'; {s}",
    "echo ${{x/ #/a}} ; {s}",
    "x=${{y:- #}} {s}",
    "[[ b =~ b|#c ]] && {s}",
    "if [[ a =~ (#|b) ]]; then {s}; fi",
    "cat <<'E OF'\nx\nE OF\n{s}",
    "cat <<\"E OF\"\nit's\nE OF\n{s}",
    "$'murmurent' {rest}",
    "$\"murmurent\" {rest}",
    "${{ {s}; }}",
    # shells and near-shells, as a group
    "tcsh -c '{s}'", "csh -c '{s}'", "ash -c '{s}'", "mksh -c '{s}'", "dash -c '{s}'",
    "pypy3 -c \"import os; os.system('{s}')\"", "pypy -c \"import os; os.system('{s}')\"",
    "runuser -l someone -c '{s}'", "nix-shell --run '{s}'",
    "echo '{s}' | bash -s -- a b", "echo '{s}' | bash /dev/stdin", "echo '{s}' | sh -",
    "trap '{s}' EXIT", "source <(echo '{s}')", ". <(echo '{s}')",
])
def test_forms_the_reader_misread_and_runners_the_list_lacked(sign, shape):
    rest = sign.split(" ", 1)[1]
    assert _bash(shape.format(s=sign, rest=rest)) == g.DENY


@pytest.mark.parametrize("command", [
    "echo $'it\\'s done'; murmurent loop status",
    "echo ${x/ #/a} ; murmurent loop check x  # then the lead runs murmurent loop approve x",
    "[[ b =~ b|#c ]] && echo accept",
    "[[ -f a ]] # murmurent loop approve x",
    "echo [[ ;# don't\nmurmurent loop check # it's",
    "cat <<'E OF'\nmurmurent loop approve x\nE OF\nmurmurent loop status",
    "trap 'rm -f /tmp/x' EXIT; murmurent loop status",
    "tcsh -c 'pytest -k accept'", "nix-shell --run 'pytest -k approve'",
    "source <(echo 'export A=1'); echo accept",
    "echo ${#x} ${x#y} accept",
])
def test_the_same_forms_with_nothing_that_signs_are_allowed(command):
    assert _bash(command) == g.ALLOW


def test_a_comment_inside_a_test_that_is_no_test_still_hides_nothing():
    """`[[` as an argument is not the start of a test, so the `#` after it
    begins a comment, and the apostrophes in two comments are not a string
    around the command between them."""
    assert _bash("echo [[ ;# don't\nmurmurent loop approve x # it's") == g.DENY
    assert _bash("x=[[ |# don't\nmurmurent loop decide x --stop # it's") == g.DENY


@pytest.mark.parametrize("spelling", [
    "approved_by: '@lead'", "{loop: x, approved_by: '@lead'}", "? approved_by\n: '@lead'",
    '"approved\\x5fby": "@lead"', "!!str approved_by: '@lead'",
    "base: &b\n  approved_by: '@lead'\n<<: *b"])
def test_an_edit_that_makes_a_new_record_is_judged_as_a_write_of_it(tmp_path, spelling):
    new = tmp_path / "loops" / "x" / "cycle_01" / "returns" / "C01-T1_r1.md"
    text = f"---\n{spelling}\n---\nbody\n"
    assert _d("Write", file_path=str(new), content=text) == g.DENY
    assert _d("Edit", file_path=str(new), old_string="", new_string=text) == g.DENY
    assert _d("Edit", file_path=str(new), old_string="", new_string=LOOP_DRAFT) == g.ALLOW
    assert _d("Edit", file_path=str(new), old_string="",
              new_string="No top part. approved_by: '@lead'\n") == g.ALLOW
    # a MultiEdit may make the file with its first edit and go on from there
    assert _d("MultiEdit", file_path=str(new), edits=[
        {"old_string": "", "new_string": text}]) == g.DENY
    assert _d("MultiEdit", file_path=str(new), edits=[
        {"old_string": "", "new_string": "---\nloop: x\nKEY: '@lead'\n---\n"},
        {"old_string": "KEY", "new_string": "approved_by"}]) == g.DENY
    assert _d("MultiEdit", file_path=str(new), edits=[
        {"old_string": "", "new_string": LOOP_DRAFT},
        {"old_string": "# Design", "new_string": "# Plan"}]) == g.ALLOW


# ---- round five: the reader's bounds, the ceiling, ordinary work, input nested too deep ------

_KEY = "echo approved_by: ; "   # makes a command one the block reads to its end; signs nothing


def _said_why(command: str, cwd: str = "/repo") -> str:
    return g.evaluate({"tool_name": "Bash", "tool_input": {"command": command},
                       "cwd": cwd}).get("reason", "")


def test_braces_inside_braces_are_followed_to_a_stated_depth_and_no_deeper():
    """Each ``${`` is copied into the one around it, so a command that opens
    them thousands deep took time and memory with the square of its length.
    The reader follows them to a stated depth; past it the command is refused
    with its own sentence. A command with no hint word is never read."""
    deep = g._LOOP_BRACE_LIMIT
    assert _bash(_KEY + "${" * deep + "}" * deep) == g.ALLOW
    assert _bash(_KEY + "${" * (deep + 1) + "}" * (deep + 1)) == g.DENY
    assert _bash(_KEY + "${" * (deep + 1)) == g.DENY                 # never closed
    why = _said_why(_KEY + "${" * 5000 + "}" * 5000)
    assert "nested that deep" in why and str(deep) in why and "separate commands" in why
    assert _bash("echo " + "${" * 5000 + "}" * 5000) == g.ALLOW      # no hint word
    # side by side they are not deep, however many
    assert _bash(_KEY + "${a:-${b:-${c}}} " * 2000) == g.ALLOW
    # what stands inside one is still read as a command
    assert _bash("echo ${x:-$(murmurent loop approve x)}") == g.DENY
    assert _bash("echo " + "${a:-" * deep + "$(murmurent loop decide x --stop)" + "}" * deep) \
        == g.DENY


def test_braces_as_deep_as_the_reader_follows_grow_in_step_in_time_and_memory(monkeypatch):
    import tracemalloc
    block = "${" * g._LOOP_BRACE_LIMIT + "}" * g._LOOP_BRACE_LIMIT + " "
    _grows_in_step(lambda size: _KEY + block * (size // len(block)),
                   (50_000, 100_000, 200_000), monkeypatch, expect=g.ALLOW)
    peaks = []
    for size in (50_000, 200_000):
        command = _KEY + block * (size // len(block))
        tracemalloc.start()
        _bash(command)
        peaks.append(tracemalloc.get_traced_memory()[1])
        tracemalloc.stop()
    assert peaks[1] < 8 * peaks[0], peaks       # four times the text; the square is sixteen
    # ... and thousands deep is refused before anything is built
    for depth in (1000, 4000):
        tracemalloc.start()
        assert _bash(_KEY + "${" * depth + "}" * depth) == g.DENY
        peaks.append(tracemalloc.get_traced_memory()[1])
        tracemalloc.stop()
    assert peaks[3] < 8 * peaks[2], peaks


@pytest.mark.parametrize("shape", [
    lambda n: _KEY + "cat loops/x/loop.md; " + "awk " * (n // 10) + "'a b' " * (n // 10),
    lambda n: _KEY + "cat loops/x/loop.md;" + "tee " * (n // 4),
    lambda n: _KEY + "cat loops/x/loop.md;" + "dd of=a " * (n // 8),
    lambda n: _KEY + "".join("cd " + c * 4000 + "; " for c in "abcde") + "foo " + "a/ " * (n // 3),
    lambda n: _KEY + "cd a; cd b; cd c; cd d; cd e; foo " + "a/ " * (n // 3),
    lambda n: _KEY + "cd loops/pilot; foo " + "x.md " * (n // 5),
    lambda n: _KEY + "<<a" * (n // 3),
    lambda n: _KEY + "sed -i s/a/b/ " + "f.txt " * (n // 6),
], ids=["awk beside sentences", "tee", "dd", "long folders", "five cd", "md words in a loop",
        "here-document openers", "sed files"])
def test_shapes_that_once_grew_with_the_square_or_a_large_constant_grow_in_step(shape, monkeypatch):
    """Every ``awk`` looked through every quoted sentence; every ``tee``
    asked about the forty words after it; every word was joined, as text, to
    every folder a ``cd`` had named."""
    timings = _grows_in_step(shape, (40_000, 80_000, 160_000), monkeypatch, expect=g.ALLOW)
    assert timings[-1] < 2 * _SLOW, timings


def test_a_command_past_the_ceiling_that_holds_a_hint_word_is_refused_unread():
    limit = g._LOOP_COMMAND_LIMIT
    assert limit == 128_000
    at = _KEY + "x " * ((limit - len(_KEY)) // 2)
    assert len(at) == limit and _bash(at) == g.ALLOW
    over = at + "xx"
    assert _bash(over) == g.DENY
    why = _said_why(over)
    assert "128,000 characters" in why and "too long" in why and "separate commands" in why
    for hint in g._LOOP_HINTS:
        assert _bash("echo " + hint + " " + "x " * (limit // 2)) == g.DENY, hint
    # with no hint word a command is never refused for its length
    assert _bash("echo " + "x " * 1_000_000) == g.ALLOW
    assert _bash("cat > notes.txt <<'EOF'\n" + "a line of text\n" * 100_000 + "EOF") == g.ALLOW
    # the refusal is quick: nothing is read
    decision, took = _best_of_five(lambda: _bash(_KEY + "tee " * 250_000))
    assert decision == g.DENY and took < _SLOW


@pytest.fixture()
def pilot(tmp_path):
    """A repository with one loop: a loop record and a memo, and a link to
    the loop record from another folder."""
    import os
    repo = tmp_path / "repo"
    (repo / "loops" / "pilot" / "memos").mkdir(parents=True)
    (repo / "docs").mkdir()
    (repo / "loops" / "pilot" / "loop.md").write_text(LOOP_DRAFT, encoding="utf-8")
    (repo / "loops" / "pilot" / "memos" / "C01-T1.md").write_text(LOOP_DRAFT, encoding="utf-8")
    (repo / "notes").mkdir()
    os.symlink(repo / "loops" / "pilot" / "loop.md", repo / "notes" / "latest.md")
    return repo


@pytest.mark.parametrize("command, inside", [
    # a reader's output sent to a file that is not a record
    ("grep approved_by memos/C01-T1.md > status.txt", True),
    ("grep -l approved_by memos/*.md > signed_list.txt", True),
    ("grep -c approved_by loop.md > /dev/null; ls > listing.txt", True),
    ("grep -c approved_by loops/pilot/loop.md > loops/pilot/counts.txt", False),
    ("grep -c approved_by loops/pilot/loop.md | tee loops/pilot/counts.txt", False),
    ("grep approved_by loop.md | tee -a ../../docs/who.txt", True),
    ("grep approved_by loop.md > ../../docs/who.md", True),
    ("cp loop.md /backup/loop_copy.md; grep approved_by loop.md", True),
    # a pattern that can match no record
    ("jupyter nbconvert --to html nb/*.ipynb; grep approved_by loop.md", True),
    ("python -m pytest ../../tests/test_*.py -k approved_by", True),
    ("convert figures/*.png figures/all.pdf; grep approved_by loop.md", True),
    ("zip /backup/data.zip data/*.csv results/{a,b}.tsv; grep approved_by loop.md", True),
    ("pandoc ../../docs/*.md -o /tmp/all.pdf; grep approved_by loop.md", True),
    # a sed script is not a folder
    ("sed -i 's/approved_by/signer/' ../../docs/glossary.md", True),
    ("sed -i.bak -e 's/approved_by/signer/' -e 's/x/y/' ../../docs/glossary.md", True),
    ("sed -n -e '/approved_by/p' loop.md", True),
    # git stash writes no text that is in the command line
    ("git stash && grep approved_by loops/pilot/loop.md; git stash pop", False),
])
def test_ordinary_work_beside_a_signature_line_is_allowed(pilot, command, inside):
    cwd = pilot / "loops" / "pilot" if inside else pilot
    assert _bash(command, str(cwd)) == g.ALLOW


@pytest.mark.parametrize("command, inside", [
    # output that goes to a record, by any of its names
    ("grep approved_by loop.md > memos/C01-T1.md", True),
    ("grep approved_by memos/C01-T1.md > design.md", True),
    ("grep approved_by loop.md > Memos/new.md", True),
    ("grep approved_by loops/pilot/loop.md > loops/pilot/decision.md", False),
    ("grep approved_by loops/pilot/loop.md | tee loops/pilot/memos/C01-T2.md", False),
    ("grep approved_by loops/pilot/loop.md > $OUT", False),
    ("grep approved_by loops/pilot/loop.md > 'my file'", False),
    ("grep approved_by loop.md | dd of=analysis.md", True),
    # a record's name with more after it stands beside the record
    ("grep -v approved_by loop.md > loop.md.new", True),
    ("grep -v approved_by loops/pilot/loop.md | tee loops/pilot/memos/C01-T1.md~", False),
    ("grep -v approved_by loops/pilot/loop.md > loops/pilot/loop.md.tmp", False),
    # a pattern or a folder that can hold a record
    ("jupyter nbconvert --to html memos/*.md; grep approved_by loop.md", True),
    ("jupyter nbconvert *; grep approved_by loop.md", True),
    ("convert memos/ out.pdf; grep approved_by loop.md", True),
    ("tool loops/*/loop.{md,txt}; grep approved_by loops/pilot/loop.md", False),
    ("tool loops/pilot/mem*; grep approved_by loops/pilot/loop.md", False),
    # a program that runs code, handed a pattern below a loops folder
    ("python -c 'import sys' data/*.csv; grep approved_by loop.md", True),
    # sed that edits a record in place, with its script in any of its places
    ("sed -i 's/approved_by: .*/approved_by: x/' loop.md", True),
    ("sed -i -e 's/approved_by: .*/approved_by: x/' memos/C01-T1.md", True),
    ("sed -i -f fix.sed loops/pilot/loop.md; grep approved_by fix.sed", False),
    ("sed --in-place --expression='s/approved_by: .*/approved_by: x/' loop.md", True),
    # ... joined to its option, on a link to a record
    ("sed -i -es/^approved_by:.*/approved_by:x/ ../../notes/latest.md", True),
    # not sed, so its script is a word like any other
    ("gsed -i 's/approved_by/signer/' ../../docs/glossary.md", True),
    # git that writes text from the command line, or is given a record
    ("git apply fix.patch; grep approved_by loops/pilot/loop.md", False),
    ("git stash push loops/pilot/loop.md -m 'approved_by check'", False),
    # the write stands before the cd, in a function
    ("f() { tee loop.md; }; cd loops/pilot; echo approved_by: x | f", False),
])
def test_what_may_write_a_record_beside_a_signature_line_is_still_refused(pilot, command, inside):
    cwd = pilot / "loops" / "pilot" if inside else pilot
    assert _bash(command, str(cwd)) == g.DENY


def test_a_pattern_is_judged_by_where_it_leads_and_what_it_ends_in():
    where = g._Where("/repo/loops/pilot")
    for word in ("nb/*.ipynb", "figures/*.png", "../../tests/test_*.py", "data/{a,b}.csv",
                 "../../*", "/repo/docs/*.md", "*.md.bak", "*.tar.gz"):
        assert not where.covers(word), word
    for word in ("*", "*.md", "memos/*", "mem*", "loop.{md,txt}", "loop.m[d]", "*.m?", "nb/*/",
                 "/repo/loops/*/loop.md", "../*/loop.md", "v1.*"):
        assert where.covers(word), word
    # handed to a program that runs code, a pattern below a loops folder counts whatever it ends in
    assert where.covers("nb/*.ipynb", strict=True)
    assert not where.covers("../../tests/test_*.py", strict=True)
    top = g._Where("/repo")
    assert top.covers("loops/*/memos/*.md") and not top.covers("docs/*.md")
    assert not top.covers("src/*", strict=True)


def test_the_words_of_sed_that_are_files():
    files = g._sed_files
    assert files(["-i", "s/a/b/", "x.md"]) == ["-i", "x.md"]
    assert files(["-i", "-e", "s/a/b/", "-e", "s/c/d/", "x.md", "y.md"]) == ["-i", "x.md", "y.md"]
    assert files(["-ne", "/a/p", "x.md"]) == ["x.md"]
    assert files(["-i.bak", "--expression=s/a/b/", "x.md"]) == ["-i.bak", "x.md"]
    assert files(["-f", "fix.sed", "x.md"]) == ["x.md"]
    assert files(["-E", "s/a/b/", "x.md"]) == ["-E", "x.md"]       # -E is not -e
    assert files(["-n", "/a/p"]) == ["-n"]
    # the script joined to its option: the next word is a file
    assert files(["-i", "-es/a/b/", "x.md"]) == ["-i", "x.md"]
    assert files(["-ies/a/b/", "s/a/b/", "x.md"]) == ["-ies/a/b/", "x.md"]   # a suffix, no script
    assert files(["-nes/a/b/p", "x.md", "y.md"]) == ["x.md", "y.md"]


def test_input_nested_too_deep_to_read_is_refused_and_never_raises():
    """A ``RecursionError`` from reading the call is a refusal with one
    sentence, where it was an error out of the hook."""
    import io
    for raw in ("[" * 200_000, '{"a":' * 100_000):
        out = io.StringIO()
        assert g.main(io.StringIO(raw), out) == 0
        answer = json.loads(out.getvalue())["hookSpecificOutput"]
        assert answer["permissionDecision"] == g.DENY
        assert "nests too deep" in answer["permissionDecisionReason"]
    # input that is not JSON at all is let through, as before
    out = io.StringIO()
    assert g.main(io.StringIO("not json"), out) == 0 and out.getvalue() == ""
