"""Tests for :mod:`murmurent.hooks.protected_paths` — the refined/notebook
write-once guard.

Contract this hook must enforce:
  - Write to a NEW path under refined/notebook → ALLOW
  - Write to an EXISTING path under refined/notebook → DENY (overwrite)
  - Edit / NotebookEdit on any path under refined/notebook → DENY
  - Bash rm/rmdir/truncate/shred/chmod/chown on protected → DENY
  - Bash mv that removes source FROM protected → DENY
  - Bash mv/cp/rsync whose destination is an EXISTING protected file → DENY
  - Bash `> path` redirect into an EXISTING protected file → DENY
  - Bash `>> path` append to a protected file → DENY (modifies)
  - Reads / Glob / Grep / outside-of-protected calls → ALLOW
  - Both the new ``append_only/`` and legacy ``refined/`` sub-dirs of the
    configured data root are protected (dual-name transition)
"""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from murmurent.hooks import protected_paths as pp


def _run(payload: dict) -> dict:
    """Pipe ``payload`` through the hook and return a normalised
    decision dict in the legacy ``{"decision": ..., "reason": ...}``
    shape (see test_raw_guard._run for the rationale)."""
    stdin = io.StringIO(json.dumps(payload))
    stdout = io.StringIO()
    code = pp.main(stdin=stdin, stdout=stdout)
    assert code == 0
    raw = stdout.getvalue().strip()
    if not raw:
        return {"decision": "allow"}
    data = json.loads(raw)
    hso = data.get("hookSpecificOutput") or {}
    if hso.get("permissionDecision") == "deny":
        return {"decision": "deny",
                "reason": hso.get("permissionDecisionReason", "")}
    return data


@pytest.fixture
def refined(monkeypatch, tmp_path):
    """Point MURMURENT_LAB_VM_ROOT at tmp; create refined/ + a file inside."""
    monkeypatch.setenv("MURMURENT_LAB_VM_ROOT", str(tmp_path))
    monkeypatch.delenv("MURMURENT_NOTEBOOK_ROOT", raising=False)
    refined_dir = tmp_path / "refined" / "proj" / "exp"
    refined_dir.mkdir(parents=True)
    existing = refined_dir / "results.csv"
    existing.write_text("a,b\n1,2\n", encoding="utf-8")
    return {"root": tmp_path, "refined": refined_dir, "existing": existing}


@pytest.fixture
def notebook(monkeypatch, tmp_path):
    """Pin MURMURENT_NOTEBOOK_ROOT so the hook protects a known vault."""
    vault = tmp_path / "Obsidian" / "lab-notebook"
    vault.mkdir(parents=True)
    existing = vault / "2026-05-13.md"
    existing.write_text("# notes\n", encoding="utf-8")
    monkeypatch.setenv("MURMURENT_NOTEBOOK_ROOT", str(vault))
    monkeypatch.setenv("MURMURENT_LAB_VM_ROOT", str(tmp_path / "novm"))
    return {"vault": vault, "existing": existing}


# ---------------------------------------------------------------------------
# Write
# ---------------------------------------------------------------------------


def test_write_new_file_under_refined_allowed(refined):
    new_file = refined["refined"] / "results_2.csv"
    decision = _run({
        "tool_name": "Write",
        "tool_input": {"file_path": str(new_file)},
    })
    assert decision["decision"] == "allow"


def test_write_existing_file_under_refined_denied(refined):
    decision = _run({
        "tool_name": "Write",
        "tool_input": {"file_path": str(refined["existing"])},
    })
    assert decision["decision"] == "deny"
    assert "overwrite" in decision["reason"].lower()
    assert "versioned" in decision["reason"].lower() or "_2" in decision["reason"]


def test_write_new_file_under_notebook_allowed(notebook):
    new_note = notebook["vault"] / "2026-05-14.md"
    decision = _run({
        "tool_name": "Write",
        "tool_input": {"file_path": str(new_note)},
    })
    assert decision["decision"] == "allow"


def test_write_existing_notebook_denied(notebook):
    decision = _run({
        "tool_name": "Write",
        "tool_input": {"file_path": str(notebook["existing"])},
    })
    assert decision["decision"] == "deny"


def test_write_outside_protected_allowed(refined, tmp_path):
    decision = _run({
        "tool_name": "Write",
        "tool_input": {"file_path": str(tmp_path / "outside.txt")},
    })
    assert decision["decision"] == "allow"


# ---------------------------------------------------------------------------
# Edit / NotebookEdit
# ---------------------------------------------------------------------------


def test_edit_on_refined_always_denied(refined):
    decision = _run({
        "tool_name": "Edit",
        "tool_input": {"file_path": str(refined["existing"])},
    })
    assert decision["decision"] == "deny"


def test_edit_outside_protected_allowed(refined, tmp_path):
    decision = _run({
        "tool_name": "Edit",
        "tool_input": {"file_path": str(tmp_path / "code.py")},
    })
    assert decision["decision"] == "allow"


def test_notebook_edit_on_protected_denied(notebook):
    decision = _run({
        "tool_name": "NotebookEdit",
        "tool_input": {"notebook_path": str(notebook["existing"])},
    })
    assert decision["decision"] == "deny"
    assert "notebook" in decision["reason"].lower()


# ---------------------------------------------------------------------------
# Bash — destructive commands
# ---------------------------------------------------------------------------


def test_bash_rm_on_protected_denied(refined):
    decision = _run({
        "tool_name": "Bash",
        "tool_input": {"command": f"rm {refined['existing']}"},
    })
    assert decision["decision"] == "deny"
    assert "rm" in decision["reason"]


def test_bash_rmdir_on_protected_denied(refined):
    decision = _run({
        "tool_name": "Bash",
        "tool_input": {"command": f"rmdir {refined['refined']}"},
    })
    assert decision["decision"] == "deny"


def test_bash_chmod_on_protected_denied(refined):
    decision = _run({
        "tool_name": "Bash",
        "tool_input": {"command": f"chmod -R u+w {refined['existing']}"},
    })
    assert decision["decision"] == "deny"


def test_bash_truncate_on_protected_denied(refined):
    decision = _run({
        "tool_name": "Bash",
        "tool_input": {"command": f"truncate -s 0 {refined['existing']}"},
    })
    assert decision["decision"] == "deny"


# ---------------------------------------------------------------------------
# Bash — mv
# ---------------------------------------------------------------------------


def test_bash_mv_from_protected_denied(refined, tmp_path):
    """Moving a file OUT of refined effectively deletes it from refined."""
    elsewhere = tmp_path / "elsewhere.csv"
    decision = _run({
        "tool_name": "Bash",
        "tool_input": {"command": f"mv {refined['existing']} {elsewhere}"},
    })
    assert decision["decision"] == "deny"
    assert "remove" in decision["reason"].lower() or "protected" in decision["reason"].lower()


def test_bash_mv_to_existing_protected_denied(refined, tmp_path):
    src = tmp_path / "src.csv"
    src.write_text("x", encoding="utf-8")
    decision = _run({
        "tool_name": "Bash",
        "tool_input": {"command": f"mv {src} {refined['existing']}"},
    })
    assert decision["decision"] == "deny"
    assert "overwrite" in decision["reason"].lower()


def test_bash_mv_to_new_protected_allowed(refined, tmp_path):
    """Moving INTO a protected dir at a brand-new path is allowed."""
    src = tmp_path / "src.csv"
    src.write_text("x", encoding="utf-8")
    dest = refined["refined"] / "results_new.csv"
    decision = _run({
        "tool_name": "Bash",
        "tool_input": {"command": f"mv {src} {dest}"},
    })
    assert decision["decision"] == "allow"


# ---------------------------------------------------------------------------
# Bash — cp / rsync
# ---------------------------------------------------------------------------


def test_bash_cp_to_existing_protected_denied(refined, tmp_path):
    src = tmp_path / "src.csv"
    src.write_text("x", encoding="utf-8")
    decision = _run({
        "tool_name": "Bash",
        "tool_input": {"command": f"cp {src} {refined['existing']}"},
    })
    assert decision["decision"] == "deny"


def test_bash_cp_to_new_protected_allowed(refined, tmp_path):
    src = tmp_path / "src.csv"
    src.write_text("x", encoding="utf-8")
    dest = refined["refined"] / "fresh.csv"
    decision = _run({
        "tool_name": "Bash",
        "tool_input": {"command": f"cp {src} {dest}"},
    })
    assert decision["decision"] == "allow"


def test_bash_rsync_overwrite_protected_denied(refined, tmp_path):
    src = tmp_path / "src.csv"
    src.write_text("x", encoding="utf-8")
    decision = _run({
        "tool_name": "Bash",
        "tool_input": {"command": f"rsync -av {src} {refined['existing']}"},
    })
    assert decision["decision"] == "deny"


# ---------------------------------------------------------------------------
# Bash — shell redirects
# ---------------------------------------------------------------------------


def test_bash_redirect_overwrite_protected_denied(refined):
    decision = _run({
        "tool_name": "Bash",
        "tool_input": {"command": f"echo broken > {refined['existing']}"},
    })
    assert decision["decision"] == "deny"


def test_bash_redirect_new_file_allowed(refined):
    new_file = refined["refined"] / "log.txt"
    decision = _run({
        "tool_name": "Bash",
        "tool_input": {"command": f"echo first > {new_file}"},
    })
    assert decision["decision"] == "allow"


def test_bash_append_to_protected_denied(refined):
    """`>>` appends to (and thus modifies) an existing protected file."""
    decision = _run({
        "tool_name": "Bash",
        "tool_input": {"command": f"echo extra >> {refined['existing']}"},
    })
    assert decision["decision"] == "deny"


def test_bash_append_to_new_file_allowed(refined):
    """`>>` to a NEW file is fine — same as Write of a new file."""
    new_file = refined["refined"] / "log.txt"
    decision = _run({
        "tool_name": "Bash",
        "tool_input": {"command": f"echo first >> {new_file}"},
    })
    assert decision["decision"] == "allow"


def test_bash_tee_pipe_to_existing_protected_denied(refined):
    decision = _run({
        "tool_name": "Bash",
        "tool_input": {"command": f"echo hi | tee {refined['existing']}"},
    })
    assert decision["decision"] == "deny"


# ---------------------------------------------------------------------------
# mkdir / read / outside
# ---------------------------------------------------------------------------


def test_bash_mkdir_under_protected_allowed(refined):
    """The lab convention is mkdir-as-needed for experiment folders."""
    new_dir = refined["refined"].parent / "new_exp"
    decision = _run({
        "tool_name": "Bash",
        "tool_input": {"command": f"mkdir -p {new_dir}"},
    })
    assert decision["decision"] == "allow"


def test_bash_read_only_command_allowed(refined):
    decision = _run({
        "tool_name": "Bash",
        "tool_input": {"command": f"cat {refined['existing']}"},
    })
    assert decision["decision"] == "allow"


def test_read_tool_on_protected_allowed(refined):
    decision = _run({
        "tool_name": "Read",
        "tool_input": {"file_path": str(refined["existing"])},
    })
    assert decision["decision"] == "allow"


def test_glob_on_protected_allowed(refined):
    decision = _run({
        "tool_name": "Glob",
        "tool_input": {"pattern": str(refined["refined"] / "*.csv")},
    })
    assert decision["decision"] == "allow"


# ---------------------------------------------------------------------------
# Production root protected regardless of env
# ---------------------------------------------------------------------------


def test_prefixes_cover_both_names_and_drop_stale_branding(monkeypatch, tmp_path):
    """Dual-name: both append_only/ and legacy refined/ under the configured
    data root are protected, and the stale ``/data/lab_vm/wigamig/refined``
    branding is gone."""
    monkeypatch.delenv("MURMURENT_DATA_ROOT", raising=False)
    monkeypatch.setenv("MURMURENT_LAB_VM_ROOT", str(tmp_path / "alt"))
    monkeypatch.delenv("MURMURENT_NOTEBOOK_ROOT", raising=False)
    prefixes = pp._refined_prefixes()
    assert str(tmp_path / "alt" / "append_only") in prefixes
    assert str(tmp_path / "alt" / "refined") in prefixes
    assert "/data/lab_vm/wigamig/refined" not in prefixes


def test_append_only_overwrite_denied_new_env(monkeypatch, tmp_path):
    """New append_only/ tree is write-once, resolved via MURMURENT_DATA_ROOT."""
    monkeypatch.delenv("MURMURENT_LAB_VM_ROOT", raising=False)
    monkeypatch.setenv("MURMURENT_DATA_ROOT", str(tmp_path))
    monkeypatch.delenv("MURMURENT_NOTEBOOK_ROOT", raising=False)
    ao_dir = tmp_path / "append_only" / "proj" / "exp"
    ao_dir.mkdir(parents=True)
    existing = ao_dir / "results.csv"
    existing.write_text("a,b\n1,2\n", encoding="utf-8")
    # New file → allow
    assert _run({
        "tool_name": "Write",
        "tool_input": {"file_path": str(ao_dir / "results_2.csv")},
    })["decision"] == "allow"
    # Overwrite existing → deny
    assert _run({
        "tool_name": "Write",
        "tool_input": {"file_path": str(existing)},
    })["decision"] == "deny"


# ---------------------------------------------------------------------------
# Empty / malformed input
# ---------------------------------------------------------------------------


def test_empty_stdin_allows():
    """CC modern protocol: empty stdout == allow."""
    stdout = io.StringIO()
    pp.main(stdin=io.StringIO(""), stdout=stdout)
    assert stdout.getvalue() == ""


def test_malformed_json_allows_silently():
    """Defensive: bad input still means 'no opinion, proceed'."""
    stdout = io.StringIO()
    pp.main(stdin=io.StringIO("not json"), stdout=stdout)
    assert stdout.getvalue() == ""


# ---------------------------------------------------------------------------
# Install registration
# ---------------------------------------------------------------------------


def test_hook_is_registered_in_install_cmd():
    """The new hook must be in HOOK_REGISTRATIONS so `murmurent install --hooks`
    wires it into ~/.claude/settings.json."""
    from murmurent.commands.install_cmd import HOOK_REGISTRATIONS
    labels = {h["label"] for h in HOOK_REGISTRATIONS}
    assert "murmurent-protected-paths" in labels
    # ``module`` is only present on Python-module registrations; the
    # bash-script registrations (e.g. the agent reporter) use
    # ``command`` instead.
    modules = {h["module"] for h in HOOK_REGISTRATIONS if "module" in h}
    assert "murmurent.hooks.protected_paths" in modules


# ---------------------------------------------------------------- in-place edits and find

@pytest.mark.parametrize("cmd", [
    "sed -i '' 's/1/2/' {f}",
    "perl -pi -e 's/1/2/' {f}",
    "find {d} -name '*.csv' -delete",
    r"find {d} -exec rm {{}} \;",
])
def test_in_place_and_find_mutations_denied(refined, cmd):
    c = cmd.format(f=refined["existing"], d=refined["refined"])
    assert pp.evaluate({"tool_name": "Bash", "tool_input": {"command": c}})["decision"] == "deny"


def test_read_after_a_move_elsewhere_allowed(refined):
    c = f"mv /tmp/a /tmp/b && cat {refined['existing']}"
    assert pp.evaluate({"tool_name": "Bash", "tool_input": {"command": c}})["decision"] == "allow"


# ---------------------------------------------------------------- paths over a pipe, folders that hold a protected one

def _bash(command: str) -> dict:
    return _run({"tool_name": "Bash", "tool_input": {"command": command}})


@pytest.mark.parametrize("cmd", [
    # a delete or a change that xargs or parallel runs on paths from a pipe
    "find {d} -name '*.csv' | xargs rm",
    "find {d} -name '*.csv' -print0 | xargs -0 rm -f",
    "ls {d}/* | xargs -I{{}} rm {{}}",
    "echo {f} | xargs rm -f",
    "find {d} -type f | parallel rm",
    "find {d} -type f | xargs -I{{}} mv {{}} /tmp/elsewhere/",
    "find {d} -type f | xargs sed -i 's/1/2/'",
    "find {d} -type f | xargs chmod u+w",
    "find {root} -name '*.tmp' | xargs rm",
    # a deleting find started at a folder that holds the protected one
    "find {root} -path '*/refined' -prune -o -name '*.tmp' -delete",
    "find {root} -name '*.tmp' -delete",
    "find {up} -name '*.tmp' -exec rm {{}} +",
    # a recursive delete, a move or a recursive change of such a folder
    "rm -rf {root}",
    "rm -r {up}",
    "mv {root} /tmp/lab_old",
    "mv -t /tmp/attic {root}",
    "chmod -R g-w {root}",
    # a wildcard that the shell expands to the protected folder or into it
    "rm -rf {root}/*",
    "rm -rf {root}/ref*",
    "rm {root}/ref*/proj/exp/results.csv",
    # a path that climbs back in
    "rm {root}/elsewhere/../refined/proj/exp/results.csv",
    # a command of several lines
    "# tidy up\nrm {f}",
    "rm -f \\\n  {f}",
    "find {d} -type f |\n  xargs rm",
    "find {d} -type f | # every file\n  xargs rm",
    "echo a\\\\\nrm {f}",                       # the backslash is itself escaped: two commands
    "# note \\\nrm {f}",                        # a comment does not continue on the next line
    "rm /tmp/a#1.csv {f}",                      # a # inside a word starts no comment
    # a group of commands in front of the pipe, or behind it
    "( find {d} -type f ) | xargs rm",
    "(find {d} -type f)|xargs rm",
    "{{ find {d} -type f; }} | xargs rm",
    "for n in a b; do find {d} -name $n; done | xargs rm",
    "find {d} -type f | ( xargs rm )",
    # find written the usual ways
    "find {d} \\( -name '*.csv' -o -name '*.tmp' \\) -delete",
    "find {root} \\( -name '*.tmp' \\) -delete",
    "find {d} -exec ls {{}} \\; -delete",
    "find -L {d} -delete",
    "find -H {root} -name '*.tmp' -delete",
    "find {d} -type f -exec sudo rm {{}} +",
    # the command xargs runs acts in depth on a folder that holds the protected one
    "echo {root} | xargs rm -rf",
    "rm --recurs {root}",
    # tee writes over the files it is handed
    "find {d} -type f | xargs tee",
])
def test_piped_deletes_and_folders_that_hold_protected_denied(refined, cmd):
    c = cmd.format(d=refined["refined"], f=refined["existing"], root=refined["root"], up=refined["root"].parent)
    out = _bash(c)
    assert out["decision"] == "deny"
    assert "protected" in out["reason"]


@pytest.mark.parametrize("cmd", [
    # reading and copying out through a pipe stays allowed
    "find {d} -name '*.csv' | xargs -I{{}} cp {{}} /tmp/out/",
    "find {d} -name '*.csv' | xargs wc -l",
    "find {d} -name '*.csv' | xargs cat > /tmp/all.csv",
    "find {root} -name '*.tmp'",
    # a neighbouring folder is none of this guard's business
    "find {root}/elsewhere -name '*.tmp' | xargs rm",
    "find {root}/elsewhere -name '*.tmp' -delete",
    "rm -rf {root}/elsewhere",
    "rm -rf {root}/elsewhere/*",
    # a command that touches only what it names
    "mv /tmp/new.csv {root}/",
    "rm {root}/loose.txt",
    "rmdir {root}",
    "chmod g-w {root}",
    # new files and folders under the protected folder, as before
    "find /tmp/new -name '*.csv' | xargs -I{{}} cp {{}} {d}/",
    "mkdir -p {d}/figures",
    # a pipe that ends in a command that only reads
    "find {d} -name '*.py' | xargs grep -n chmod",
    "find {d} \\( -name '*.csv' -o -name '*.tmp' \\) -print",
    # a protected path that the feeding command only compares with
    "find /tmp/q -newer {f} | xargs rm",
    # a separator character is not the folder above everything
    "ls /tmp/q | cut -d / -f 1 | xargs rm",
    # without -r, rm cannot take a folder that holds the protected one
    "echo {root} | xargs rm",
    # the neighbouring folder, written the same ways
    "find {root}/elsewhere -type f |\n  xargs rm",
    "( find {root}/elsewhere -type f ) | xargs rm",
    "find {root}/elsewhere \\( -name '*.tmp' -o -name '*.bak' \\) -delete",
    # a tilde that names no user
    "rm '~$budget.xlsx'",
    "find . -name '~*' | xargs rm",
    "ls | grep '~$' | xargs rm",
])
def test_piped_reads_and_neighbouring_folders_allowed(refined, cmd):
    c = cmd.format(d=refined["refined"], f=refined["existing"], root=refined["root"], up=refined["root"].parent)
    assert _bash(c)["decision"] == "allow"


def test_prune_refusal_says_why_prune_does_not_help(refined):
    out = _bash(f"find {refined['root']} -path '*/refined' -prune -o -name '*.tmp' -delete")
    assert out["decision"] == "deny"
    assert "-prune does not protect" in out["reason"]
    assert "start the find inside" in out["reason"]


def test_a_folder_above_is_free_when_there_is_no_protected_folder(monkeypatch, tmp_path):
    """An ancestor delete cannot harm a folder that is not there."""
    monkeypatch.setenv("MURMURENT_DATA_ROOT", str(tmp_path / "lab"))
    monkeypatch.delenv("MURMURENT_LAB_VM_ROOT", raising=False)
    monkeypatch.delenv("MURMURENT_NOTEBOOK_ROOT", raising=False)
    (tmp_path / "lab" / "modifiable").mkdir(parents=True)
    assert _bash(f"rm -rf {tmp_path}/lab")["decision"] == "allow"
    assert _bash(f"find {tmp_path}/lab -name '*.tmp' -delete")["decision"] == "allow"
    assert _bash(f"rm -rf {tmp_path}/lab/*")["decision"] == "allow"


def test_a_folder_that_holds_the_notebook(notebook):
    """The lab notebook is protected the same way: a recursive delete of the
    vault, or a deleting find started above it, is refused."""
    vault = notebook["vault"]
    assert _bash(f"rm -rf {vault.parent}")["decision"] == "deny"
    assert _bash(f"find {vault.parent} -name '*.md' -delete")["decision"] == "deny"
    assert _bash(f"find {vault} -name '*.md' | xargs rm")["decision"] == "deny"
    assert _bash(f"find {vault} -name '*.md' | xargs wc -w")["decision"] == "allow"
    assert _bash(f"rm -rf {vault.parent.parent}/elsewhere")["decision"] == "allow"


def test_protected_folders_are_looked_up_once_per_command(refined, monkeypatch):
    """Finding the notebook folder reads the machine's settings. A command
    pays for that once, however many paths it names and however many ways of
    writing them in full are judged."""
    calls = []
    real = pp._protected_prefixes
    monkeypatch.setattr(pp, "_protected_prefixes", lambda: calls.append(1) or real())
    assert _bash("rm /tmp/a /tmp/b /tmp/c /tmp/d /tmp/e")["decision"] == "allow"
    assert len(calls) == 1
    calls.clear()
    assert _bash("ls -la /tmp && cat /tmp/a")["decision"] == "allow"
    assert len(calls) <= 1
    calls.clear()
    assert _bash(f"rm /tmp/a {refined['existing']}")["decision"] == "deny"
    assert len(calls) == 1


# ---------------------------------------------------------------- shapes an independent test of the guards found


@pytest.mark.parametrize("cmd", [
    # a copy that a find runs onto a file that is already there: it writes to the word before the \;
    "find /tmp/zz -name results.csv -exec cp {{}} {f} \\;",
    "find /tmp/zz -name results.csv -exec cp {{}} {d}/results.csv ';'",
    "find /tmp/zz -name results.csv -exec mv {{}} {f} \\;",
    # a delete, then a comment, then text with an apostrophe in it
    "rm {f}  # superseded\ncat > /tmp/note.txt <<EOF\ndon't use the old file\nEOF",
    "rm {f}  # superseded\necho \"it is gone",
    "cat > /tmp/note.txt <<EOF\ndon't use the old file\nEOF\nrm {f}",
    "echo \"it is gone\nrm {f}",
    # a here-document that feeds a shell
    "bash <<EOF\nrm -f {f}\nEOF",
    # the paths are handed over as one quoted word, which xargs splits at the spaces
    "echo \"/tmp/a.txt {f}\" | xargs rm",
    # a change of group
    "chgrp lab {f}",
    "chgrp -R lab {root}",
    # wildcards the shell knows and Python's file matching does not
    "rm -rf {root}/[^m]*",
    "rm -rf {root}/[[:alpha:]]*",
    "rm -f {up}/**/results.csv",
    # commands that print every file beneath a folder
    "grep -rl 1 {root} | xargs rm",
    "rg -l 1 {up} | xargs rm",
    # a command given to parallel, or to a shell, as one quoted string
    "find {d} -type f | parallel 'echo {{}}; rm {{}}'",
    "find {d} -type f | xargs -I{{}} sh -c 'rm \"$1\"' _ {{}}",
    # perl in place, with a record separator among its options
    "perl -0pi -e 's/1/2/' {f}",
    # the deleting command behind a wrapper that has options of its own
    "find {d} -type f -exec sudo -u me rm {{}} +",
    "find {d} -type f | xargs sudo -u me nice -n 19 rm",
    # a double dash before the folders a find searches
    "find -- {d} -type f -delete",
])
def test_more_ways_to_reach_a_protected_file_denied(refined, cmd):
    c = cmd.format(d=refined["refined"], f=refined["existing"], root=refined["root"], up=refined["root"].parent)
    assert _bash(c)["decision"] == "deny"


@pytest.mark.parametrize("cmd", [
    # a find that moves or copies new files in: the \; ends the command it runs
    "find /tmp/zz -name '*.csv' -exec mv {{}} {d}/ \\;",
    "find /tmp/zz -name '*.csv' -exec cp {{}} {d}/ \\;",
    "find /tmp/zz -name '*.csv' -exec cp -n {{}} {d}/new.csv \\; -print",
    # text with an apostrophe in it, beside commands that harm nothing
    "ls {d}\ncat > /tmp/note.txt <<EOF\ndon't worry\nEOF",
    "rm /tmp/old.csv  # old\ncat > /tmp/note.txt <<EOF\ndon't use the old file\nEOF",
    "cat <<EOF\nall of {d} was read\nEOF",
    # commands that only read, behind the same wrappers and inside the same quotes
    "find {d} -type f -exec sudo -u me cat {{}} +",
    "find {d} -type f | parallel 'echo {{}}; wc -l {{}}'",
    "find {d} -type f | xargs sudo -u me grep -n rm",
    "grep -rl 1 {d} | xargs wc -l",
    "perl -0ne 'print' {f}",
    # the same shapes aimed at a neighbouring folder
    "rm -rf {root}/[^r]*",
    "chgrp -R lab {root}/elsewhere",
    "find -- {root}/elsewhere -type f -delete",
    "grep -rl 1 {root}/elsewhere | xargs rm",
])
def test_the_same_shapes_that_stay_allowed(refined, cmd):
    c = cmd.format(d=refined["refined"], f=refined["existing"], root=refined["root"], up=refined["root"].parent)
    assert _bash(c)["decision"] == "allow"


@pytest.mark.parametrize("cmd", [
    "for a in 1; do for b in 1; do find {d} -type f; done; done | xargs rm",
    "if false; then :; else if true; then find {d} -type f; fi; fi | xargs rm",
    "find {d} -type f | xargs -I % rm %",
    "find {d} -type f | xargs -I{{}} truncate -s 0 {{}}",
    "find {d} -type f | parallel 'gzip {{}} && rm {{}}'",
    "cat /tmp/names.txt | xargs -I{{}} rm -rf {root}/{{}}",
])
def test_nested_groups_and_replacement_texts_denied(refined, cmd):
    c = cmd.format(d=refined["refined"], f=refined["existing"], root=refined["root"])
    assert _bash(c)["decision"] == "deny"


@pytest.mark.parametrize("cmd", [
    "cut -f1 {f} | xargs -I{{}} rm -rf /tmp/work/{{}}",
    "ls {d} | xargs -I{{}} rm -f /tmp/scratch/{{}}",
    "find {d} -type f | xargs -I{{}} sed -i 's/a/b/' /tmp/copy.yml",
    "perl -MList::Util=sum -lane 'print' {f}",
    "perl -Ilib -ne 'print' {f}",
    "for a in 1; do for b in 1; do find {d} -type f; done; done | xargs wc -l",
])
def test_nested_groups_and_replacement_texts_that_stay_allowed(refined, cmd):
    c = cmd.format(d=refined["refined"], f=refined["existing"], root=refined["root"])
    assert _bash(c)["decision"] == "allow"


@pytest.mark.parametrize("cmd", [
    "find /tmp/zz -exec ls {{}} \\; -exec find {d} -delete \\;",
    "find /tmp/zz -maxdepth 0 -exec find {d} -type f -delete \\;",
    "find {d} -exec echo {{}} \\; -delete",
    "bash <<'EOF'\nrm -f {f} && echo \"done\nnow\"\nEOF",
    "x=$((1<<2))\nrm -f {f} && git commit -m \"one\ntwo\"",
    "(( m = 1 << 3 ))\nrm {f}; echo \"done\nnow\"",
    "let n=1<<3\n(( n = 1<<3 ))\nmv {f} /tmp/zz/ && git commit -am 'a\n\nb'",
    "rm {f}; find /tmp/zz -name '*.log' | xargs gzip\u00a0-9",
])
def test_shapes_from_the_security_review_denied(refined, cmd):
    c = cmd.format(d=refined["refined"], f=refined["existing"], root=refined["root"])
    assert _bash(c)["decision"] == "deny"


@pytest.mark.parametrize("cmd", [
    "ls /tmp/zz | xargs gzip\u00a0-9",
    "find /tmp/zz -exec find {d} -type f \\;",
    "x=$((1<<2))\ncat {f}",
])
def test_shapes_from_the_security_review_that_stay_allowed(refined, cmd):
    c = cmd.format(d=refined["refined"], f=refined["existing"], root=refined["root"])
    assert _bash(c)["decision"] == "allow"


@pytest.mark.parametrize("cmd", [
    "ruby -Wpi -e 'x' {f}",
    "ruby -Kupi -e 'x' {f}",
    "find {d} -type f | xargs -I{{}} -n 2 rm",
    "find {d} -type f | xargs -I{{}} -L 2 rm",
])
def test_ruby_options_and_a_cancelled_replacement_denied(refined, cmd):
    c = cmd.format(d=refined["refined"], f=refined["existing"], root=refined["root"])
    assert _bash(c)["decision"] == "deny"


@pytest.mark.parametrize("cmd", [
    "find {d} -type d -execdir find . -name '*.csv' -delete \\;",
    "find {d} -type d -execdir find -name '*.csv' -delete \\;",
    "find {d} -type d -exec find {{}}/sub -delete \\;",
    "find {d} -type d -exec find . -name x -exec rm {{}} \\; \\;",
])
def test_an_inner_find_with_no_folder_of_its_own_denied(refined, cmd):
    c = cmd.format(d=refined["refined"], f=refined["existing"], root=refined["root"])
    assert _bash(c)["decision"] == "deny"


@pytest.mark.parametrize("cmd, decision", [
    ("find {d} -type f -exec cp /tmp/a {{}} \\;", "deny"),
    ("find {d} -type f | xargs -I{{}} cp /tmp/a {{}}", "deny"),
    ("echo {f} | xargs -I % install /tmp/a %", "deny"),
    ("find {root} -type f -exec cp /dev/null {{}} \\;", "deny"),
    # a new file next to each, and a copy out
    ("find {d} -name '*.csv' -exec cp {{}} {{}}.bak \\;", "allow"),
    ("find {d} -name '*.csv' -exec cp {{}} /tmp/out/ \\;", "allow"),
    ("find {d} -name '*.csv' -exec cp -t /tmp/out {{}} +", "allow"),
    ("find {d} -name '*.csv' | xargs -I{{}} cp {{}} /tmp/out/", "allow"),
])
def test_a_copy_onto_what_a_find_or_a_pipe_supplies(refined, cmd, decision):
    c = cmd.format(d=refined["refined"], f=refined["existing"], root=refined["root"])
    assert _bash(c)["decision"] == decision


def test_a_copy_onto_supplied_paths_then_a_redirect_denied(refined):
    cmd = "find {d} -type f | xargs -I{{}} cp /dev/null {{}} 2>/dev/null"
    assert _bash(cmd.format(d=refined["refined"]))["decision"] == "deny"
