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
    import time
    command = _long_command(kind, 60_000)
    started = time.perf_counter()
    decision = _d("Bash", command=command)
    took = time.perf_counter() - started
    assert decision == g.ALLOW
    assert took < 1.0, f"{took:.2f} s for {len(command):,} characters ({kind})"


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
        if took > 0.2:
            slow.append(f"{took:.2f} s: {command!r}")
    assert not slow, f"{len(slow)} slow:\n" + "\n".join(slow[:20])


@pytest.mark.parametrize("option", ['--name="" ', "--out='' ", '-a"" ', '--name="x" ', "-v' "])
@pytest.mark.parametrize("n", [14, 18, 40])
def test_the_command_that_hung_is_allowed_at_once(option, n):
    import time
    for head, tail in (("bash -c '", "'"), ("python - <<EOF\n", "\nEOF"), ("ssh server \"", "\"")):
        if (option.count("'") and head.startswith("bash")) or \
                (option.count('"') and head.startswith("ssh")):
            continue
        started = time.perf_counter()
        assert _d("Bash", command=f"{head}murmurent {option * n}list # accept{tail}") == g.ALLOW
        assert time.perf_counter() - started < 0.2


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
    "uv run python scripts/who_signed.py loops/a/loop.md --field approved_by",
    "ssh server \"grep approved_by repo/loops/a/loop.md\"",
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
