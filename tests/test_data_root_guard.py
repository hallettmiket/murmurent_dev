"""
Purpose: Pin :mod:`murmurent.hooks.data_root_guard`, the hook for the parts
         of the data root the two tier guards leave alone.

         - modifiable/: create, overwrite, delete all ALLOW
         - mothballed/: create ALLOW, overwrite and delete DENY
         - anywhere else under the root (release/, cottage/, tools/, db/, an
           unlisted folder, a loose file at the top): create ALLOW,
           overwrite DENY, delete or move out ASK
         - immutable/, raw/, append_only/, refined/: ALLOW here (their own
           hooks rule on them)
         - outside the root, or with no root set: ALLOW
Author: Mike Hallett (with Claude Code)
Date: 2026-11-25
Input: synthetic tool calls; no network.
Output: pytest cases.
"""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from murmurent.hooks import data_root_guard as g


def _run(payload: dict) -> dict:
    stdout = io.StringIO()
    assert g.main(stdin=io.StringIO(json.dumps(payload)), stdout=stdout) == 0
    raw = stdout.getvalue().strip()
    if not raw:
        return {"decision": "allow"}
    hso = json.loads(raw)["hookSpecificOutput"]
    return {"decision": hso["permissionDecision"], "reason": hso["permissionDecisionReason"]}


def _write(path) -> dict:
    return _run({"tool_name": "Write", "tool_input": {"file_path": str(path), "content": "x"}})


def _edit(path) -> dict:
    return _run({"tool_name": "Edit", "tool_input": {"file_path": str(path), "old_string": "a", "new_string": "b"}})


def _bash(command: str) -> dict:
    return _run({"tool_name": "Bash", "tool_input": {"command": command}})


@pytest.fixture
def root(monkeypatch, tmp_path):
    monkeypatch.setenv("MURMURENT_DATA_ROOT", str(tmp_path))
    monkeypatch.delenv("MURMURENT_LAB_VM_ROOT", raising=False)
    for folder in ("immutable", "append_only", "modifiable", "mothballed", "release", "cottage", "tools", "odd"):
        (tmp_path / folder / "proj").mkdir(parents=True)
        (tmp_path / folder / "proj" / "old.csv").write_text("1\n", encoding="utf-8")
    (tmp_path / "loose.txt").write_text("x\n", encoding="utf-8")
    return tmp_path


# -- where a path sits ------------------------------------------------------


def test_tier_of(root):
    assert g.tier_of(str(root / "immutable" / "p")) == "own_hook"
    assert g.tier_of(str(root / "refined" / "p")) == "own_hook"
    assert g.tier_of(str(root / "modifiable" / "p")) == "modifiable"
    assert g.tier_of(str(root / "mothballed" / "p")) == "mothballed"
    assert g.tier_of(str(root / "release" / "p")) == "other"
    assert g.tier_of(str(root / "loose.txt")) == "other"
    assert g.tier_of(str(root)) == "other"
    assert g.tier_of("/somewhere/else") == ""
    assert g.tier_of("relative/path") == ""


def test_no_root_set_allows_everything(monkeypatch, tmp_path):
    monkeypatch.delenv("MURMURENT_DATA_ROOT", raising=False)
    monkeypatch.delenv("MURMURENT_LAB_VM_ROOT", raising=False)
    assert _bash(f"rm -rf {tmp_path}/mothballed")["decision"] == "allow"


# -- modifiable: free -------------------------------------------------------


def test_modifiable_allows_overwrite_and_delete(root):
    old = root / "modifiable" / "proj" / "old.csv"
    assert _write(old)["decision"] == "allow"
    assert _edit(old)["decision"] == "allow"
    assert _bash(f"rm -rf {root}/modifiable/proj")["decision"] == "allow"
    assert _bash(f"echo 1 > {old}")["decision"] == "allow"


# -- mothballed: never touched ---------------------------------------------


def test_mothballed_takes_new_files_and_nothing_else(root):
    folder = root / "mothballed" / "proj"
    assert _write(folder / "new.csv")["decision"] == "allow"
    assert _bash(f"cp a.csv {folder}/b.csv")["decision"] == "allow"
    assert _bash(f"mv /tmp/done.tar {folder}/done.tar")["decision"] == "allow"
    assert _write(folder / "old.csv")["decision"] == "deny"
    assert _edit(folder / "old.csv")["decision"] == "deny"
    r = _bash(f"rm {folder}/old.csv")
    assert r["decision"] == "deny" and "mothballed" in r["reason"]
    assert _bash(f"mv {folder}/old.csv /tmp/back.csv")["decision"] == "deny"
    assert _bash(f"gzip -c {folder}/old.csv > {folder}/old.csv")["decision"] == "deny"


# -- everywhere else: new file yes, overwrite no, delete asks ---------------


@pytest.mark.parametrize("folder", ["release", "cottage", "tools", "odd"])
def test_other_folders_create_allowed_overwrite_denied_delete_asks(root, folder):
    old = root / folder / "proj" / "old.csv"
    assert _write(root / folder / "proj" / "new.csv")["decision"] == "allow"
    assert _bash(f"mkdir -p {root}/{folder}/proj/sub && echo 1 > {root}/{folder}/proj/sub/new.txt")["decision"] == "allow"
    r = _write(old)
    assert r["decision"] == "deny" and "versioned" in r["reason"]
    assert _edit(old)["decision"] == "deny"
    assert _bash(f"echo 1 > {old}")["decision"] == "deny"
    assert _bash(f"echo 1 >> {old}")["decision"] == "deny"
    assert _bash(f"truncate -s 0 {old}")["decision"] == "deny"
    r = _bash(f"rm {old}")
    assert r["decision"] == "ask" and "permission" in r["reason"]
    assert _bash(f"rm -rf {root}/{folder}/proj")["decision"] == "ask"
    assert _bash(f"mv {old} /tmp/elsewhere.csv")["decision"] == "ask"


def test_loose_file_at_the_top(root):
    assert _write(root / "loose.txt")["decision"] == "deny"
    assert _write(root / "new_loose.txt")["decision"] == "allow"
    assert _bash(f"rm {root}/loose.txt")["decision"] == "ask"


def test_move_into_other_folder(root):
    assert _bash(f"mv /tmp/a.csv {root}/release/proj/fresh.csv")["decision"] == "allow"
    assert _bash(f"mv /tmp/a.csv {root}/release/proj/old.csv")["decision"] == "deny"
    assert _bash(f"cp /tmp/a.csv {root}/tools/proj/old.csv")["decision"] == "deny"


def test_strictest_operation_wins(root):
    # a delete (ask) and an overwrite (deny) in one command: deny
    old = root / "release" / "proj" / "old.csv"
    assert _bash(f"rm {root}/tools/proj/old.csv && echo 1 > {old}")["decision"] == "deny"


# -- the tiers with their own hooks are left alone -------------------------


def test_own_hook_tiers_are_not_ruled_on_here(root):
    for folder in ("immutable", "append_only"):
        old = root / folder / "proj" / "old.csv"
        assert _write(old)["decision"] == "allow"
        assert _bash(f"rm {old}")["decision"] == "allow"


def test_outside_the_root_is_allowed(root, tmp_path):
    assert _bash("rm -rf /tmp/scratch")["decision"] == "allow"
    assert _write("/tmp/scratch/x.txt")["decision"] == "allow"


def test_reads_and_bad_input_are_allowed(root):
    assert _run({"tool_name": "Read", "tool_input": {"file_path": str(root / "mothballed" / "proj" / "old.csv")}})["decision"] == "allow"
    stdout = io.StringIO()
    g.main(stdin=io.StringIO("not json"), stdout=stdout)
    assert stdout.getvalue() == ""


def test_hook_is_registered_in_install_cmd():
    from murmurent.commands.install_cmd import HOOK_REGISTRATIONS
    labels = [h["label"] for h in HOOK_REGISTRATIONS]
    assert "murmurent-data-root-guard" in labels
    assert labels.index("murmurent-data-root-guard") > labels.index("murmurent-protected-paths")


# -- commands that name no file to the delete: find, sed -i, xargs ----------
#
# The same shapes raw_guard and protected_paths catch. Before 2026-12-22
# this hook saw none of them.


@pytest.mark.parametrize("cmd", [
    "find {d} -name '*.csv' -delete",
    "find {d} -type f -exec rm {{}} +",
    "find {d} -type f -exec chmod g-w {{}} +",
    "sed -i 's/1/2/' {d}/old.csv",
    "perl -pi -e 's/1/2/' {d}/old.csv",
    "find {d} -type f | xargs rm",
    "find {d} -type f -print0 | xargs -0 rm -f",
    "ls {d}/* | xargs -I{{}} rm {{}}",
    "find {d} -type f | parallel rm",
    "find {d} -type f | xargs -I{{}} mv {{}} /tmp/elsewhere/",
    "find {d} -type f | xargs sed -i 's/1/2/'",
    "find {d} -type f | xargs chmod g-w",
    "# tidy up\nfind {d} -type f | xargs rm",
    "find {d} \\\n  -name '*.csv' -delete",
    "find {d} -type f |\n  xargs rm",
    "( find {d} -type f ) | xargs rm",
    "{{ find {d} -type f; }} | xargs rm",
    "find {d} -type f | ( xargs rm )",
    "find {d} \\( -name '*.csv' -o -name '*.tmp' \\) -delete",
    "find {d} -exec ls {{}} \\; -delete",
    "find -L {d} -delete",
    "find {d} -type f -exec sudo rm {{}} +",
    "find {d} -type f | xargs tee",
])
def test_mothballed_refuses_find_in_place_edits_and_piped_deletes(root, cmd):
    r = _bash(cmd.format(d=root / "mothballed" / "proj"))
    assert r["decision"] == "deny" and "mothballed" in r["reason"]


@pytest.mark.parametrize("folder", ["release", "cottage", "tools", "odd"])
def test_other_folders_find_and_piped_deletes_ask_changes_are_refused(root, folder):
    d = root / folder / "proj"
    # a delete asks the member
    for cmd in (f"find {d} -name '*.csv' -delete",
                f"find {d} -type f -exec rm {{}} +",
                f"find {d} -type f | xargs rm",
                f"ls {d}/* | xargs -I{{}} rm {{}}",
                f"find {d} -type f | xargs -I{{}} mv {{}} /tmp/elsewhere/"):
        r = _bash(cmd)
        assert r["decision"] == "ask" and "permission" in r["reason"], cmd
    # a change to an existing file is refused, as an overwrite is
    for cmd in (f"sed -i 's/1/2/' {d}/old.csv",
                f"find {d} -type f -exec chmod g-w {{}} +",
                f"find {d} -type f | xargs sed -i 's/1/2/'",
                f"find {d} -type f | xargs chmod g-w"):
        r = _bash(cmd)
        assert r["decision"] == "deny" and "versioned" in r["reason"], cmd


def test_find_from_the_root_itself_asks(root):
    assert _bash(f"find {root} -name '*.tmp' -delete")["decision"] == "ask"
    assert _bash(f"find {root} -name '*.tmp' | xargs rm")["decision"] == "ask"


@pytest.mark.parametrize("cmd", [
    # modifiable/ is free
    "find {root}/modifiable/proj -name '*.csv' -delete",
    "find {root}/modifiable/proj -type f | xargs rm",
    "sed -i 's/1/2/' {root}/modifiable/proj/old.csv",
    # the tiers with their own hooks are left to them
    "find {root}/immutable/proj -type f | xargs rm",
    "find {root}/append_only/proj -name '*.csv' -delete",
    # reading and copying out through a pipe
    "find {root}/mothballed/proj -type f | xargs wc -l",
    "find {root}/mothballed/proj -type f | xargs -I{{}} cp {{}} /tmp/out/",
    "find {root}/cottage/proj -name '*.csv'",
    "find {root}/cottage/proj -type f -exec cat {{}} +",
    "sed 's/1/2/' {root}/cottage/proj/old.csv",
    # outside the root
    "find /tmp/scratch -type f | xargs rm",
    "find /tmp/scratch -name '*.tmp' -delete",
    # a pipe that ends in a command that only reads
    "find {root}/mothballed/proj -name '*.py' | xargs grep -n chmod",
    "find {root}/cottage/proj \\( -name '*.csv' -o -name '*.tmp' \\) -print",
    # a governed path that the feeding command only compares with
    "find /tmp/q -newer {root}/mothballed/proj/old.csv | xargs rm",
    # a tilde that names no user
    "rm '~$budget.xlsx'",
    "find . -name '~*' | xargs rm",
    "ls | grep '~$' | xargs rm",
])
def test_find_and_pipes_that_stay_allowed(root, cmd):
    assert _bash(cmd.format(root=root))["decision"] == "allow"


def test_piped_delete_with_no_root_set_is_allowed(monkeypatch, tmp_path):
    monkeypatch.delenv("MURMURENT_DATA_ROOT", raising=False)
    monkeypatch.delenv("MURMURENT_LAB_VM_ROOT", raising=False)
    assert _bash(f"find {tmp_path}/mothballed -type f | xargs rm")["decision"] == "allow"
    assert _bash(f"find {tmp_path}/mothballed -delete")["decision"] == "allow"


def test_unparseable_command_is_let_through_as_before(root):
    assert _bash(f"find {root}/mothballed/proj -name 'oops -delete")["decision"] == "allow"


def test_the_lines_that_can_be_read_are_judged_beside_one_that_cannot(root):
    """Before 2026-12-23 a quote that never closes anywhere let the whole
    command through. A note with an apostrophe in a here-document is such a
    quote, so a delete on the line before it went unjudged."""
    old = root / "mothballed" / "proj" / "old.csv"
    note = "cat > /tmp/note.txt <<EOF\ndon't use the old file\nEOF"
    assert _bash(f"rm {old}  # superseded\n{note}")["decision"] == "deny"
    assert _bash(f"{note}\nrm {old}")["decision"] == "deny"
    assert _bash(f"rm {root}/cottage/proj/old.csv\necho \"it is gone")["decision"] == "ask"
    assert _bash(f"cp /tmp/new.csv {root}/tools/proj/old.csv\n{note}")["decision"] == "deny"
    # the same notes beside commands that are free to run
    assert _bash(f"rm {root}/modifiable/proj/old.csv\n{note}")["decision"] == "allow"
    assert _bash(f"cp /tmp/new.csv {root}/tools/proj/new.csv\n{note}")["decision"] == "allow"
    assert _bash(f"ls {old}\n{note}")["decision"] == "allow"


# -- shapes an independent test of the guards found ---------------------------


@pytest.mark.parametrize("cmd", [
    "find -- {d} -type f -delete",
    "find {d} -type f -exec sudo -u me rm {{}} +",
    "find {d} -type f -exec sh -c 'rm \"$1\"' _ {{}} \\;",
    "perl -0pi -e 's/1/2/' {d}/old.csv",
    "grep -rl 1 {d} | xargs rm",
    "find {d} -type f | parallel 'echo {{}}; rm {{}}'",
    "find {d} -type f | xargs sudo -u me nice -n 19 rm",
    "echo \"/tmp/a.txt {d}/old.csv\" | xargs rm",
    # a delete beside text with an apostrophe in it: the lines that can be read are judged
    "find {d} -type f -delete  # tidy\ncat > /tmp/note.txt <<EOF\ndon't worry\nEOF",
    "cat > /tmp/note.txt <<EOF\ndon't worry\nEOF\nfind {d} -type f | xargs rm",
    "echo \"it is gone\nfind {d} -type f -delete",
])
def test_mothballed_refuses_more_ways_to_delete_without_naming_the_file(root, cmd):
    r = _bash(cmd.format(d=root / "mothballed" / "proj"))
    assert r["decision"] == "deny" and "mothballed" in r["reason"]


@pytest.mark.parametrize("cmd", [
    "find {d} -type f -exec sudo -u me cat {{}} +",
    "find {d} -type f | parallel 'echo {{}}; wc -l {{}}'",
    "find {d} -type f | xargs sudo -u me grep -n rm",
    "perl -0ne 'print' {d}/old.csv",
    "grep -rl 1 {d} | xargs wc -l",
    "cat <<EOF\nall of {d} was read\nEOF",
])
def test_the_same_shapes_that_only_read_stay_allowed(root, cmd):
    assert _bash(cmd.format(d=root / "mothballed" / "proj"))["decision"] == "allow"


def test_a_wildcard_for_the_top_folder_is_not_expanded(root):
    """This guard sorts a path by the name of its top folder as typed, so
    ``<root>/mod*`` is not taken for modifiable/: it counts as somewhere else
    under the root, where a delete asks the member. A find is treated as a
    plain delete of the same path always was."""
    assert _bash(f"rm -rf {root}/mod*")["decision"] == "ask"
    assert _bash(f"find {root}/mod* -name '*.tmp' -delete")["decision"] == "ask"


@pytest.mark.parametrize("cmd", [
    "for a in 1; do for b in 1; do find {d} -type f; done; done | xargs rm",
    "find {d} -type f | xargs -I % rm %",
    "find {d} -type f | xargs -I{{}} rm {{}}.bak",
    "find {d} -type f | parallel 'gzip {{}} && rm {{}}'",
    "ls /tmp/names | xargs -I{{}} rm {d}/{{}}",
    "ruby -pi -e 'gsub(/1/, \"2\")' {d}/old.csv",
])
def test_mothballed_refuses_nested_groups_and_replacement_texts(root, cmd):
    r = _bash(cmd.format(d=root / "mothballed" / "proj"))
    assert r["decision"] == "deny" and "mothballed" in r["reason"]


@pytest.mark.parametrize("cmd", [
    # names read from a governed folder and used to delete or change somewhere else
    "ls {d} | xargs -I{{}} rm -f /tmp/scratch/{{}}",
    "cat {d}/old.csv | xargs -I{{}} rm -rf /tmp/work/{{}}",
    "cat {d}/old.csv | xargs -I{{}} mv /tmp/in/{{}}.bam /tmp/out/",
    "find {d} -name '*.yml' | xargs -I{{}} sed -i 's/a/b/' /tmp/copy.yml",
    "find {d} -type f | xargs -I{{}} dd if={{}} of=/dev/null",
    # an option that holds the letter i without being -i
    "perl -Mbigint -ne 'print' {d}/old.csv",
    "perl -MTime::HiRes -ne 'print' {d}/old.csv",
    "ruby -rirb -ne 'print' {d}/old.csv",
])
def test_names_from_a_governed_folder_used_elsewhere_stay_allowed(root, cmd):
    for folder in ("mothballed", "cottage"):
        assert _bash(cmd.format(d=root / folder / "proj"))["decision"] == "allow", folder


@pytest.mark.parametrize("cmd", [
    "find /tmp/zz -exec ls {{}} \\; -exec find {d} -delete \\;",
    "find {d} -exec echo {{}} \\; -delete",
    "bash <<'EOF'\nrm -f {d}/old.csv && echo \"done\nnow\"\nEOF",
    "x=$((1<<2))\nrm -f {d}/old.csv && git commit -m \"one\ntwo\"",
    "rm {d}/old.csv; find /tmp/zz -name '*.log' | xargs gzip\u00a0-9",
])
def test_mothballed_refuses_the_shapes_from_the_security_review(root, cmd):
    r = _bash(cmd.format(d=root / "mothballed" / "proj"))
    assert r["decision"] == "deny" and "mothballed" in r["reason"]


@pytest.mark.parametrize("cmd", [
    "ls /tmp/zz | xargs gzip\u00a0-9",
    "find /tmp/zz -exec gzip\u202f-9 {{}} \\;",
    "find /tmp/zz -exec find {d} -type f \\;",
])
def test_the_shapes_from_the_security_review_that_stay_allowed(root, cmd):
    assert _bash(cmd.format(d=root / "mothballed" / "proj"))["decision"] == "allow"


@pytest.mark.parametrize("cmd", [
    "ruby -Wpi -e 'x' {d}/old.csv",
    "find {d} -type f | xargs -I{{}} -n 2 rm",
    "find {d} -type f | xargs -I{{}} -L 2 rm",
])
def test_mothballed_refuses_ruby_options_and_a_cancelled_replacement(root, cmd):
    r = _bash(cmd.format(d=root / "mothballed" / "proj"))
    assert r["decision"] == "deny" and "mothballed" in r["reason"]


@pytest.mark.parametrize("cmd", [
    "find {d} -type d -execdir find . -name '*.csv' -delete \\;",
    "find {d} -type d -exec find {{}}/sub -delete \\;",
])
def test_mothballed_refuses_an_inner_find_with_no_folder_of_its_own(root, cmd):
    r = _bash(cmd.format(d=root / "mothballed" / "proj"))
    assert r["decision"] == "deny" and "mothballed" in r["reason"]


@pytest.mark.parametrize("cmd, decision", [
    # a copy or a move that a find runs, onto a file that exists
    ("find /tmp/q -name old.csv -exec cp {{}} {moth}/old.csv \\;", "deny"),
    ("find /tmp/q -name old.csv -exec mv {{}} {moth}/old.csv \\;", "deny"),
    ("find /tmp/q -type f -exec cp -p {{}} {moth}/old.csv +", "deny"),
    ("find /tmp/q -type f -exec sudo cp {{}} {moth}/old.csv \\;", "deny"),
    # to a new file, and out of the tree
    ("find /tmp/q -name new.csv -exec cp {{}} {moth}/new.csv \\;", "allow"),
    ("find /tmp/q -type f -exec cp {{}} /tmp/out/ \\;", "allow"),
])
def test_a_copy_that_a_find_runs(root, cmd, decision):
    assert _bash(cmd.format(moth=root / "mothballed" / "proj"))["decision"] == decision


@pytest.mark.parametrize("cmd, decision", [
    ("find {moth} -type f -exec cp /tmp/a {{}} \\;", "deny"),
    ("find {moth} -type f | xargs -I{{}} cp /tmp/a {{}}", "deny"),
    ("find {moth} -name '*.csv' -exec cp {{}} /tmp/out/ \\;", "allow"),
    ("find {moth} -name '*.csv' -exec cp {{}} {{}}.bak \\;", "allow"),
    ("find {mod} -type f -exec cp /tmp/a {{}} \\;", "allow"),
])
def test_a_copy_onto_what_a_find_or_a_pipe_supplies(root, cmd, decision):
    c = cmd.format(moth=root / "mothballed" / "proj", mod=root / "modifiable" / "proj")
    assert _bash(c)["decision"] == decision


@pytest.mark.parametrize("cmd, decision", [
    # a copy over a file that exists, read as the one command it is
    ("( cp /tmp/o.csv {moth}/old.csv )", "deny"),
    ("(cp /tmp/o.csv {moth}/old.csv)", "deny"),
    ("cp /tmp/o.csv {moth}/old.csv && echo ok", "deny"),
    ("cp /tmp/o.csv {moth}/old.csv; echo ok", "deny"),
    ("true | cp /tmp/o.csv {moth}/old.csv", "deny"),
    ("find {moth} -type f | xargs -I{{}} cp /dev/null {{}} > /tmp/log", "deny"),
    # a new file, and a copy out
    ("( cp /tmp/o.csv {moth}/new.csv )", "allow"),
    ("cp {moth}/old.csv /tmp/out.csv && echo ok", "allow"),
])
def test_a_copy_is_read_as_the_one_command_it_is(root, cmd, decision):
    assert _bash(cmd.format(moth=root / "mothballed" / "proj"))["decision"] == decision
