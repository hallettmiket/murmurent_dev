"""Tests for :mod:`murmurent.hooks.raw_guard` (the raw-data guard CC hook)."""

from __future__ import annotations

import io
import json
import os
import sys
from pathlib import Path

import pytest

from murmurent.hooks import raw_guard


def _run(payload: dict, env: dict[str, str] | None = None) -> dict:
    """Pipe ``payload`` through the hook and return a normalised
    decision dict in the legacy ``{"decision": "allow"|"deny", "reason": ...}``
    shape so older test assertions keep working.

    CC's modern wire format is ``hookSpecificOutput.permissionDecision``
    for denies and empty stdout for allows; this helper translates back
    so we don't have to rewrite every test."""
    if env is not None:
        os.environ.update(env)
    stdin = io.StringIO(json.dumps(payload))
    stdout = io.StringIO()
    code = raw_guard.main(stdin=stdin, stdout=stdout)
    assert code == 0
    raw = stdout.getvalue().strip()
    if not raw:
        return {"decision": "allow"}
    data = json.loads(raw)
    hso = data.get("hookSpecificOutput") or {}
    pd = hso.get("permissionDecision")
    if pd == "deny":
        return {"decision": "deny",
                "reason": hso.get("permissionDecisionReason", "")}
    return data   # unchanged for unfamiliar shapes


def test_write_into_legacy_raw_denied(monkeypatch, tmp_path):
    """Dual-name: the legacy raw/ tree is still blocked."""
    monkeypatch.setenv("MURMURENT_LAB_VM_ROOT", str(tmp_path))
    payload = {
        "tool_name": "Write",
        "tool_input": {"file_path": str(tmp_path / "raw" / "p" / "1_e" / "x.fastq.gz")},
    }
    decision = _run(payload)
    assert decision["decision"] == "deny"
    assert "immutable" in decision["reason"].lower()


def test_write_into_immutable_denied(monkeypatch, tmp_path):
    """The new immutable/ tree is blocked."""
    monkeypatch.setenv("MURMURENT_LAB_VM_ROOT", str(tmp_path))
    payload = {
        "tool_name": "Write",
        "tool_input": {"file_path": str(tmp_path / "immutable" / "p" / "1_e" / "x.fastq.gz")},
    }
    assert _run(payload)["decision"] == "deny"


def test_new_env_var_honored(monkeypatch, tmp_path):
    """MURMURENT_DATA_ROOT resolves the immutable tree for the hook."""
    monkeypatch.delenv("MURMURENT_LAB_VM_ROOT", raising=False)
    monkeypatch.setenv("MURMURENT_DATA_ROOT", str(tmp_path))
    for sub in ("immutable", "raw"):
        payload = {
            "tool_name": "Write",
            "tool_input": {"file_path": str(tmp_path / sub / "p" / "1_e" / "x.fastq.gz")},
        }
        assert _run(payload)["decision"] == "deny"


def test_write_outside_raw_allowed(monkeypatch, tmp_path):
    monkeypatch.setenv("MURMURENT_LAB_VM_ROOT", str(tmp_path))
    payload = {
        "tool_name": "Write",
        "tool_input": {"file_path": str(tmp_path / "refined" / "x.csv")},
    }
    assert _run(payload)["decision"] == "allow"


def test_bash_redirect_into_raw_denied(monkeypatch, tmp_path):
    monkeypatch.setenv("MURMURENT_LAB_VM_ROOT", str(tmp_path))
    target = tmp_path / "raw" / "p" / "1_e" / "log.txt"
    payload = {
        "tool_name": "Bash",
        "tool_input": {"command": f"echo done > {target}"},
    }
    decision = _run(payload)
    assert decision["decision"] == "deny"


def test_bash_rm_on_raw_denied(monkeypatch, tmp_path):
    monkeypatch.setenv("MURMURENT_LAB_VM_ROOT", str(tmp_path))
    target = tmp_path / "raw" / "p" / "1_e" / "x.fastq.gz"
    payload = {
        "tool_name": "Bash",
        "tool_input": {"command": f"rm {target}"},
    }
    assert _run(payload)["decision"] == "deny"


def test_bash_chmod_writable_on_raw_denied(monkeypatch, tmp_path):
    monkeypatch.setenv("MURMURENT_LAB_VM_ROOT", str(tmp_path))
    target = tmp_path / "raw" / "p" / "1_e"
    payload = {
        "tool_name": "Bash",
        "tool_input": {"command": f"chmod -R u+w {target}"},
    }
    assert _run(payload)["decision"] == "deny"


def test_bash_read_on_raw_allowed(monkeypatch, tmp_path):
    monkeypatch.setenv("MURMURENT_LAB_VM_ROOT", str(tmp_path))
    target = tmp_path / "raw" / "p" / "1_e" / "x.fastq.gz"
    payload = {
        "tool_name": "Bash",
        "tool_input": {"command": f"zcat {target} | head"},
    }
    assert _run(payload)["decision"] == "allow"


def test_read_tool_on_raw_allowed(monkeypatch, tmp_path):
    monkeypatch.setenv("MURMURENT_LAB_VM_ROOT", str(tmp_path))
    payload = {
        "tool_name": "Read",
        "tool_input": {"file_path": str(tmp_path / "raw" / "p" / "1_e" / "x.fastq.gz")},
    }
    assert _run(payload)["decision"] == "allow"


def test_stale_wigamig_path_no_longer_hardcoded(monkeypatch, tmp_path):
    """The stale ``/data/lab_vm/wigamig/raw`` branding was removed; protection now
    follows the configured data root only, not a hardcoded lab-specific path."""
    monkeypatch.delenv("MURMURENT_DATA_ROOT", raising=False)
    monkeypatch.setenv("MURMURENT_LAB_VM_ROOT", str(tmp_path))
    payload = {
        "tool_name": "Write",
        "tool_input": {"file_path": "/data/lab_vm/wigamig/raw/some_proj/exp/x.fastq.gz"},
    }
    assert _run(payload)["decision"] == "allow"


def test_empty_stdin_allows():
    """CC modern protocol: empty stdout == allow."""
    stdout = io.StringIO()
    code = raw_guard.main(stdin=io.StringIO(""), stdout=stdout)
    assert code == 0
    assert stdout.getvalue() == ""


# ---------------------------------------------------------------- in-place edits, find, command lists

@pytest.mark.parametrize("cmd", [
    "sed -i '' 's/42/43/' {f}",
    "sed -i.bak 's/42/43/' {f}",
    "sed -Ei 's/42/43/' {f}",
    "perl -pi -e 's/42/43/' {f}",
    "find {d} -name '*.csv' -delete",
    "find {d} -type f -exec rm {{}} +",
    "unlink {f}",
    "cd /tmp && sed -i 's/a/b/' {f}",
])
def test_in_place_and_find_mutations_denied(tmp_path, monkeypatch, cmd):
    monkeypatch.setenv("MURMURENT_DATA_ROOT", str(tmp_path))
    d = tmp_path / "immutable" / "p"
    d.mkdir(parents=True)
    f = d / "x.csv"
    f.write_text("1,42\n")
    out = _run({"tool_name": "Bash", "tool_input": {"command": cmd.format(f=f, d=d)}})
    assert out["decision"] == "deny"


@pytest.mark.parametrize("cmd", [
    "mv /tmp/a.txt /tmp/b.txt && ls -l {f}",
    "mv /tmp/a.txt /tmp/b.txt; cat {f}",
    "sed 's/42/43/' {f} > /tmp/out.csv",
    "find {d} -name '*.csv'",
    "find {d} -name '*.csv' -exec cat {{}} +",
])
def test_reads_next_to_a_write_elsewhere_allowed(tmp_path, monkeypatch, cmd):
    monkeypatch.setenv("MURMURENT_DATA_ROOT", str(tmp_path))
    d = tmp_path / "immutable" / "p"
    d.mkdir(parents=True)
    f = d / "x.csv"
    f.write_text("1,42\n")
    out = _run({"tool_name": "Bash", "tool_input": {"command": cmd.format(f=f, d=d)}})
    assert out["decision"] == "allow"


# ---------------------------------------------------------------- paths over a pipe, folders that hold immutable/

@pytest.fixture
def lab(tmp_path, monkeypatch):
    """A data root one level below tmp_path, so tmp_path is "a folder above
    the root", with a file under immutable/ and one under modifiable/."""
    root = tmp_path / "lab"
    monkeypatch.setenv("MURMURENT_DATA_ROOT", str(root))
    monkeypatch.delenv("MURMURENT_LAB_VM_ROOT", raising=False)
    for folder in ("immutable", "modifiable"):
        (root / folder / "p").mkdir(parents=True)
        (root / folder / "p" / "x.csv").write_text("1,42\n")
    return {"r": root, "up": tmp_path, "d": root / "immutable" / "p", "m": root / "modifiable" / "p"}


def _bash(command: str) -> dict:
    return _run({"tool_name": "Bash", "tool_input": {"command": command}})


@pytest.mark.parametrize("cmd", [
    # a delete or a change that xargs or parallel runs on paths from a pipe
    "find {d} -name '*.csv' | xargs rm",
    "find {d} -name '*.csv' -print0 | xargs -0 rm -f",
    "ls {d}/* | xargs -I{{}} rm {{}}",
    "echo {d}/x.csv | xargs rm -f",
    "find {d} -type f | parallel rm",
    "find {d} -type f | sort | sudo xargs -n 1 rm",
    "find {d} -type f | xargs -I{{}} mv {{}} /tmp/elsewhere/",
    "grep -l 42 {d}/x.csv | xargs sed -i 's/42/43/'",
    "find {d} -type f | xargs chmod u+w",
    "find {r} -name '*.tmp' | xargs rm",
    "find {up} -name '*.tmp' | xargs rm",
    # a deleting find started at a folder that holds immutable/
    "find {r} -path '*/immutable' -prune -o -name '*.tmp' -delete",
    "find {r} -name '*.tmp' -delete",
    "find {up} -name '*.tmp' -delete",
    "find {r} -path {r}/immutable -prune -o -name '*.tmp' -exec rm {{}} +",
    "find {r}/imm* -name '*.tmp' -delete",
    # a recursive delete, a move or a recursive change of such a folder
    "rm -rf {r}",
    "rm -fr {r}/",
    "rm -r {up}",
    "rm --recursive {r}",
    "mv {r} {up}/lab_old",
    "mv -t {up}/attic {r}",
    "chmod -R g-w {r}",
    "chown -R someone {up}",
    # a wildcard that the shell expands to immutable/ or into it
    "rm -rf {r}/*",
    "rm -rf {r}/imm*",
    "rm {r}/imm*/p/x.csv",
    "truncate -s 0 {r}/*/p/x.csv",
    "sed -i 's/42/43/' {r}/imm*/p/x.csv",
    # a path that climbs back in
    "rm {r}/modifiable/../immutable/p/x.csv",
    "rm -rf {r}/modifiable/..",
    "rm -rf //{r}",
    # a command of several lines
    "# tidy up\nrm {d}/x.csv",
    "ls /tmp  # look first\nrm {d}/x.csv",
    "rm -f \\\n  {d}/x.csv",
    "# tidy up\nfind {d} -type f | xargs rm",
    "find {d} -type f |\n  xargs rm",
    "find {d} -type f | # every file\n  xargs rm",
    "echo a\\\\\nrm {d}/x.csv",                 # the backslash is itself escaped: two commands
    "# note \\\nrm {d}/x.csv",                  # a comment does not continue on the next line
    "rm /tmp/a#1.csv {d}/x.csv",                # a # inside a word starts no comment
    # a group of commands in front of the pipe, or behind it
    "( find {d} -type f ) | xargs rm",
    "(find {d} -type f)|xargs rm",
    "{{ find {d} -type f; }} | xargs rm",
    "for n in a b; do find {d} -name $n; done | xargs rm",
    "find {d} -type f | ( xargs rm )",
    # find written the usual ways
    "find {d} \\( -name '*.csv' -o -name '*.tmp' \\) -delete",
    "find {r} \\( -name '*.tmp' \\) -delete",
    "find {d} -exec ls {{}} \\; -delete",
    "find -L {d} -delete",
    "find -H {r} -name '*.tmp' -delete",
    "find {d} -type f -exec sudo rm {{}} +",
    "sudo -u someone find {d} -type f | xargs rm",
    "find {d} -type f | xargs -P4 /bin/rm",
    # the command xargs runs acts in depth on a folder that holds immutable/
    "echo {r} | xargs rm -rf",
    "echo {r} | xargs -I{{}} mv {{}} /tmp/elsewhere",
    "rm --recurs {r}",
])
def test_piped_deletes_and_folders_that_hold_immutable_denied(lab, cmd):
    out = _bash(cmd.format(**lab))
    assert out["decision"] == "deny"
    assert "immutable" in out["reason"]


@pytest.mark.parametrize("cmd", [
    # reading and copying out through a pipe stays allowed
    "find {d} -name '*.csv' | xargs -I{{}} cp {{}} /tmp/out/",
    "find {d} -name '*.csv' | xargs wc -l",
    "find {d} -name '*.csv' | xargs cat > /tmp/all.csv",
    "find {d} -name '*.csv' | xargs md5sum | sort",
    "cat {d}/x.csv | xargs echo",
    "ls {r} | xargs echo",
    "# count\nfind {d} -name '*.csv' | wc -l",
    "find {r} -name '*.tmp'",
    # the neighbouring folder is none of this guard's business
    "find {m} -name '*.tmp' | xargs rm",
    "find {m} -name '*.tmp' -delete",
    "find {r}/mod* -name '*.tmp' -delete",
    "rm -rf {m}",
    "rm -rf {r}/modifiable/*",
    "chmod -R g+w {r}/modifiable",
    # a command that touches only what it names
    "mv /tmp/new.csv {r}/",
    "mv /tmp/new.csv {r}",
    "rm {r}/loose.txt",
    "rmdir {r}",
    "chmod g-w {r}",
    # a relative path is not resolved against a working folder
    "rm -rf *",
    "rm -rf ./build",
    "find . -name '*.pyc' -delete",
    # a pipe that ends in a command that only reads
    "find {d} -name '*.py' | xargs grep -n chmod",
    "find {d} -name '*.py' | xargs grep -l rm",
    "find {d} \\( -name '*.csv' -o -name '*.tmp' \\) -print",
    # a path under immutable/ that the feeding command only reads or compares with
    "find /tmp/q -newer {d}/x.csv | xargs rm",
    # a separator character is not the folder above everything
    "ls /tmp/q | cut -d / -f 1 | xargs rm",
    "ls /tmp/q | tr / ' ' | xargs rm",
    "ls /tmp/q | awk -F / '{{print $1}}' | xargs rm",
    # without -r, rm cannot take a folder that holds immutable/
    "echo {r} | xargs rm",
    # the neighbouring folder, written the same ways
    "find {m} -type f |\n  xargs rm",
    "( find {m} -type f ) | xargs rm",
    "find {m} \\( -name '*.tmp' -o -name '*.bak' \\) -delete",
    "find -L {m} -delete",
    "grep 'a|b' {d}/x.csv; ls /tmp",
])
def test_reads_and_neighbouring_folders_allowed(lab, cmd):
    assert _bash(cmd.format(**lab))["decision"] == "allow"


def test_prune_refusal_says_why_prune_does_not_help(lab):
    out = _bash("find {r} -path '*/immutable' -prune -o -name '*.tmp' -delete".format(**lab))
    assert out["decision"] == "deny"
    assert "-prune does not protect" in out["reason"]
    assert "start the find inside" in out["reason"]
    # with -exec rm the prune would hold, so the refusal does not claim otherwise
    out = _bash("find {r} -name immutable -prune -o -name '*.tmp' -exec rm {{}} +".format(**lab))
    assert out["decision"] == "deny"
    assert "-prune does not protect" not in out["reason"]


def test_a_folder_above_is_free_when_there_is_no_immutable_folder(tmp_path, monkeypatch):
    """An ancestor delete cannot harm a folder that is not there: a machine
    with no data root keeps its ordinary commands."""
    root = tmp_path / "lab"
    (root / "modifiable").mkdir(parents=True)
    monkeypatch.setenv("MURMURENT_DATA_ROOT", str(root))
    monkeypatch.delenv("MURMURENT_LAB_VM_ROOT", raising=False)
    assert _bash(f"rm -rf {root}")["decision"] == "allow"
    assert _bash(f"find {tmp_path} -name '*.tmp' -delete")["decision"] == "allow"
    assert _bash(f"rm -rf {root}/*")["decision"] == "allow"
    # a path spelled out under immutable/ is refused whether or not it exists, as before
    assert _bash(f"rm {root}/immutable/p/x.csv")["decision"] == "deny"


def test_a_folder_that_holds_the_legacy_raw_tree(tmp_path, monkeypatch):
    root = tmp_path / "lab"
    (root / "raw" / "p").mkdir(parents=True)
    monkeypatch.setenv("MURMURENT_LAB_VM_ROOT", str(root))
    monkeypatch.delenv("MURMURENT_DATA_ROOT", raising=False)
    assert _bash(f"rm -rf {root}")["decision"] == "deny"
    assert _bash(f"find {root}/raw/p -type f | xargs rm")["decision"] == "deny"


@pytest.mark.parametrize("cmd", [
    "rm '~$budget.xlsx'",                   # the lock file an office program leaves behind
    "rm ~nosuchuser_zz/x.csv",
    "find . -name '~*' | xargs rm",
    "ls | grep '~$' | xargs rm",
    "ls ~nosuchuser_zz | xargs rm",
])
def test_a_tilde_that_names_no_user_does_not_crash_the_guard(lab, cmd):
    """Before 2026-12-22 a word such as '~*' raised inside the guard. A guard
    that fails refuses the call (or, on an older Claude Code, lets the whole
    command through)."""
    assert _bash(cmd)["decision"] == "allow"


def test_the_word_find_as_an_argument_hides_no_path(lab):
    """Only the folders a find searches count for a find. A command that
    merely has the word among its arguments counts with every argument."""
    assert _bash("grep -l -e find -r {d} | xargs rm".format(**lab))["decision"] == "deny"
    assert _bash("echo {d}/x.csv find | xargs rm".format(**lab))["decision"] == "deny"
    assert _bash("sudo -u someone find {r} -name '*.tmp' | xargs rm".format(**lab))["decision"] == "deny"


# ---------------------------------------------------------------- shapes an independent test of the guards found


@pytest.mark.parametrize("cmd", [
    # a copy that a find runs on each file: it writes to the word before the \;
    "find /tmp/zz -type f -exec cp {{}} {d}/ \\;",
    "find /tmp/zz -type f -exec cp {{}} {d}/ ';'",
    "find /tmp/zz -type f -exec rsync -a {{}} {d}/ \\;",
    "find /tmp/zz -type f -exec install -m 644 {{}} {d}/ \\;",
    "find /tmp/zz -name '*.csv' -exec mv {{}} {d}/ \\;",
    # a delete, then a comment, then text with an apostrophe in it
    "rm {d}/x.csv  # old copy\ncat > /tmp/note.txt <<EOF\ndon't use the old file\nEOF",
    "rm -f {r}/./immutable/p/x.csv  # old copy\ncat > /tmp/note.txt <<EOF\ndon't use the old file\nEOF",
    "rm -f {r}//immutable/p/x.csv  # old copy\necho \"it is gone",
    "cat > /tmp/note.txt <<EOF\ndon't use the old file\nEOF\nrm {r}/./immutable/p/x.csv",
    "echo \"it is gone\nrm {r}/./immutable/p/x.csv",
    # a here-document that feeds a shell
    "bash <<EOF\nrm -f {r}/./immutable/p/x.csv\nEOF",
    # the paths are handed over as one quoted word, which xargs splits at the spaces
    "echo \"/tmp/a.txt {d}/x.csv\" | xargs rm",
    # a change of group
    "chgrp lab {d}/x.csv",
    "chgrp -R lab {r}",
    "find {d} -type f | xargs chgrp lab",
    # wildcards the shell knows and Python's file matching does not
    "rm -rf {r}/[^m]*",
    "rm -rf {r}/[[:alpha:]]*",
    "rm -f {up}/**/x.csv",
    # commands that print every file beneath a folder
    "grep -rl 42 {r} | xargs sed -i 's/42/43/'",
    "grep -rlZ tmp {r} | xargs -0 rm -f",
    "rg -l 42 {up} | xargs rm",
    "rg --files {r} | xargs rm",
    "ag -l 42 {r} | xargs truncate -s 0",
    # a command given to parallel, or to a shell, as one quoted string
    "find {d} -type f | parallel 'echo {{}}; rm {{}}'",
    "find {d} -type f | parallel \"echo removing {{}} && rm {{}}\"",
    "find {d} -type f | parallel 'cd {{//}} && rm {{/}}'",
    "find {d} -type f | xargs -I{{}} sh -c 'rm \"$1\"' _ {{}}",
    "find {d} -type f -exec sh -c 'rm \"$1\"' _ {{}} \\;",
    # perl in place, with a record separator among its options
    "perl -0pi -e 's/42/43/' {d}/x.csv",
    "perl -0777pi -e 's/42/43/' {d}/x.csv",
    "perl -0pi.bak -e 's/42/43/' {d}/x.csv",
    "find {d} -type f | xargs perl -p0i -e 's/42/43/'",
    # the deleting command behind a wrapper that has options of its own
    "find {d} -type f -exec sudo -u me rm {{}} +",
    "find {d} -type f -exec timeout -s KILL 10 rm {{}} +",
    "find {d} -type f -exec env -u LD_PRELOAD rm {{}} +",
    "find {d} -type f -exec taskset -c 0-3 rm {{}} +",
    "find {d} -type f | xargs sudo -u me nice -n 19 rm",
    # a double dash before the folders a find searches
    "find -- {d} -type f -delete",
    "find -- {d} -type f | xargs rm",
    "find -L -- {r} -name '*.tmp' -exec rm {{}} +",
])
def test_more_ways_to_reach_immutable_denied(lab, cmd):
    assert _bash(cmd.format(**lab))["decision"] == "deny"


@pytest.mark.parametrize("cmd", [
    # a find that copies out of immutable/: the \; ends the command it runs
    "find {d} -type f -exec cp {{}} /tmp/out/ \\;",
    "find {d} -name '*.csv' -exec cp {{}} /tmp/out/ \\; -print",
    # text with an apostrophe in it, beside commands that touch nothing governed
    "rm /tmp/old.csv  # old copy\ncat > /tmp/note.txt <<EOF\ndon't use the old file\nEOF",
    "cat > /tmp/note.txt <<EOF\ndon't use the old file\nEOF\nrm {m}/x.csv",
    "grep a <<< \"it's fine\"\nls {d}",
    "cat <<EOF\nall of {d} was read\nEOF",
    # commands that only read, behind the same wrappers and inside the same quotes
    "find {d} -type f -exec sudo -u me cat {{}} +",
    "find {d} -type f | parallel 'echo {{}}; wc -l {{}}'",
    "find {d} -type f | xargs sudo -u me grep -n rm",
    "find {d} -type f | xargs -I{{}} sh -c 'wc -l \"$1\"' _ {{}}",
    "grep -rl 42 {d} | xargs wc -l",
    "perl -0ne 'print' {d}/x.csv",
    # the same shapes aimed at a neighbouring folder
    "grep -rl 42 {m} | xargs rm",
    "rm -rf {r}/[^i]*",
    "rm -rf {r}/mod*",
    "chgrp -R lab {m}",
    "find -- {m} -type f -delete",
    "find {m} -type f | parallel 'echo {{}}; rm {{}}'",
    "echo \"/tmp/a.txt {m}/x.csv\" | xargs rm",
])
def test_the_same_shapes_that_stay_allowed(lab, cmd):
    assert _bash(cmd.format(**lab))["decision"] == "allow"


def test_a_command_not_read_in_full_that_names_immutable_is_refused_as_before(lab):
    """A line with a quote that never closes is left out. What the guard did
    with such a command before, it still does: refuse when the text names
    the immutable folder anywhere, here in a line that only lists it."""
    out = _bash("cat > /tmp/note.txt <<EOF\ndon't worry\nEOF\nls {d}".format(**lab))
    assert out["decision"] == "deny" and "command references raw prefix" in out["reason"]


@pytest.mark.parametrize("cmd", [
    # a loop inside a loop, an if inside an if, in front of the pipe
    "for a in 1; do for b in 1; do find {d} -type f; done; done | xargs rm",
    "if true; then if true; then find {d} -type f; fi; fi | xargs rm",
    "{{ {{ find {d} -type f; }}; }} | xargs rm",
    # xargs -I and parallel's braces, the piped word standing as itself
    "find {d} -type f | xargs -I % rm %",
    "find {d} -type f | xargs -i rm {{}}",
    "find {d} -type f | xargs --replace=@ rm @",
    "find {d} -type f | xargs -I{{}} rm {{}}.bak",
    "find {d} -type f | xargs -I{{}} rm /{{}}",
    "find {d} -type f | xargs -I{{}} dd if=/dev/zero of={{}}",
    "find {d} -type f | xargs -I{{}} sh -c 'rm \"{{}}\"'",
    "find {d} -type f | parallel rm {{}}",
    "find {d} -type f | parallel rm {{.}}.tmp",
    "find {d} -type f | parallel 'cd {{//}} && rm {{/}}'",
    # names from a pipe put behind a governed folder, or behind the data root
    "ls /tmp/names | xargs -I{{}} rm {d}/{{}}",
    "cat /tmp/names.txt | xargs -I{{}} rm -rf {r}/{{}}",
    "cat /tmp/names.txt | parallel rm -rf {r}/{{}}",
])
def test_nested_groups_and_replacement_texts_denied(lab, cmd):
    assert _bash(cmd.format(**lab))["decision"] == "deny"


@pytest.mark.parametrize("cmd", [
    # names read from immutable/ and used to delete somewhere else
    "ls {d} | xargs -I{{}} rm -f /tmp/scratch/{{}}",
    "cat {d}/x.csv | xargs -I{{}} rm -rf /tmp/work/{{}}",
    "cat {d}/x.csv | xargs -I{{}} mv /tmp/in/{{}}.bam /tmp/out/",
    "find {d} -type f | parallel rm /tmp/scratch/{{/}}",
    "ls {d} | xargs -I{{}} sh -c 'rm -f \"/tmp/scratch/{{}}\"'",
    "find {d} -type f | xargs -I{{}} sed -i 's/a/b/' /tmp/copy.yml",
    "find {d} -type f | xargs -I{{}} dd if={{}} of=/dev/null",
    "cat /tmp/names.txt | xargs -I{{}} rm -rf {m}/{{}}",
    # an option that holds the letter i without being -i
    "perl -Mbigint -ne 'print' {d}/x.csv",
    "perl -Ilib -ne 'print' {d}/x.csv",
    "find {d} -type f | xargs perl -MList::Util=sum -ne 'print'",
    "sed -finit.sed {d}/x.csv",
    # nested loops that only read, or that feed nothing
    "for a in 1; do for b in 1; do find {d} -type f; done; done | xargs wc -l",
    "for a in 1; do for b in 1; do ls {d}; done; done; rm -f /tmp/zz/a.txt",
])
def test_nested_groups_and_replacement_texts_that_stay_allowed(lab, cmd):
    assert _bash(cmd.format(**lab))["decision"] == "allow"


@pytest.mark.parametrize("cmd", [
    # a find that another find runs
    "find /tmp/zz -exec ls {{}} \\; -exec find {d} -delete \\;",
    "find /tmp/zz -maxdepth 0 -exec find {d} -type f -delete \\;",
    "find {d} -type d -exec find {{}} -name '*.tmp' -delete \\;",
    "find {d} -exec echo {{}} \\; -delete",
    # a here-document fed to a shell, with a quote that closes on its next line
    "bash <<'EOF'\nrm -f {d}/x.csv && echo \"done\nnow\"\nEOF",
    # an arithmetic shift is not a here-document
    "x=$((1<<2))\nrm -f {d}/x.csv && git commit -m \"one\ntwo\"",
    "let n=1<<3\n(( n = 1<<3 ))\nmv {d}/x.csv /tmp/zz/ && git commit -am 'a\n\nb'",
    # a word with a no-break space in it, beside a plain delete
    "rm {d}/x.csv; find /tmp/zz -name '*.log' | xargs gzip\u00a0-9",
    "find /tmp/zz -exec 'a\x0cb' \\; ; rm {d}/x.csv",
])
def test_shapes_from_the_security_review_denied(lab, cmd):
    assert _bash(cmd.format(**lab))["decision"] == "deny"


@pytest.mark.parametrize("cmd", [
    "ls /tmp/zz | xargs gzip\u00a0-9",
    "find /tmp/zz -exec gzip\u202f-9 {{}} \\;",
    "find /tmp/zz -exec find {d} -type f \\;",           # the inner find only lists
    "x=$((1<<2))\nls {d}",
])
def test_shapes_from_the_security_review_that_stay_allowed(lab, cmd):
    assert _bash(cmd.format(**lab))["decision"] == "allow"


def test_a_command_of_many_words_is_judged_in_reasonable_time(lab):
    """Each word is judged once. Judged again for every command name among
    them, two thousand of these took over a minute."""
    import time
    started = time.perf_counter()
    assert _bash("echo " + "rm " * 2000)["decision"] == "allow"
    assert time.perf_counter() - started < 20


@pytest.mark.parametrize("cmd", [
    "ruby -Wpi -e 'x' {d}/x.csv",
    "ruby -Kupi -e 'x' {d}/x.csv",
    "ruby -wKni.bak -e 'x' {d}/x.csv",
    "find {d} -type f | xargs -I{{}} -n 2 rm",
    "find {d} -type f | xargs -I{{}} -L 2 rm",
    "find {d} -type f | xargs -I{{}} -n 2 rm /tmp/work/{{}}",
])
def test_ruby_options_and_a_cancelled_replacement_denied(lab, cmd):
    assert _bash(cmd.format(**lab))["decision"] == "deny"


@pytest.mark.parametrize("cmd", [
    "find {d} -type d -execdir find . -name '*.csv' -delete \\;",
    "find {d} -type d -execdir find -name '*.csv' -delete \\;",
    "find {d} -type d -exec find {{}}/ -name '*.csv' -delete \\;",
    "find {d} -type d -exec find {{}}/sub -delete \\;",
    "find {d} -type d -exec find . -name x -exec rm {{}} \\; \\;",
])
def test_an_inner_find_with_no_folder_of_its_own_denied(lab, cmd):
    assert _bash(cmd.format(**lab))["decision"] == "deny"


@pytest.mark.parametrize("cmd", [
    "find {d} -type f -exec cp /tmp/a {{}} \\;",
    "find {d} -type f -exec rsync /tmp/a {{}} \\;",
    "find {d} -type f -exec install -m 644 /tmp/a {{}} +",
    "find {d} -type f | xargs -I{{}} cp /tmp/a {{}}",
    "find {d} -type f | parallel cp /tmp/a {{}}",
    "find {d} -name '*.csv' -exec cp {{}} {{}}.bak \\;",     # a new file in immutable is a write too
    "find {r} -type f -exec cp /dev/null {{}} \\;",             # the folder that holds immutable/
])
def test_a_copy_onto_what_a_find_or_a_pipe_supplies_denied(lab, cmd):
    assert _bash(cmd.format(**lab))["decision"] == "deny"


@pytest.mark.parametrize("cmd", [
    "find {d} -name '*.csv' -exec cp {{}} /tmp/out/ \\;",
    "find {d} -name '*.csv' -exec cp -t /tmp/out {{}} +",
    "find {d} -name '*.csv' | xargs -I{{}} cp {{}} /tmp/out/",
    "find {d} -name '*.csv' | xargs cp -t /tmp/out",
    "find /tmp/q -type f -exec cp /tmp/a {{}} \\;",
])
def test_a_copy_out_of_immutable_stays_allowed(lab, cmd):
    assert _bash(cmd.format(**lab))["decision"] == "allow"


@pytest.mark.parametrize("cmd", [
    "find {d} -type f | xargs -I{{}} cp /dev/null {{}} 2>/dev/null",
    "find {d} -type f | xargs -I{{}} cp /dev/null {{}} > /tmp/log",
    "find {d} -type f -exec cp /dev/null {{}} \\; 2>/dev/null",
])
def test_a_copy_onto_supplied_paths_then_a_redirect_denied(lab, cmd):
    assert _bash(cmd.format(**lab))["decision"] == "deny"


def test_a_copy_out_then_a_redirect_stays_allowed(lab):
    cmd = "find {d} -name '*.csv' | xargs -I{{}} cp {{}} /tmp/out/ 2>/dev/null"
    assert _bash(cmd.format(**lab))["decision"] == "allow"
