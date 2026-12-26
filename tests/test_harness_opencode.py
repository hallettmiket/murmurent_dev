"""The OpenCode profile: its install, and the guard judging what OpenCode
sends its plugin (payload shapes recorded from OpenCode 2.5.1, 2026-12-16)."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from murmurent.core import harness_policy as hp
from murmurent.core.harness_opencode import MARKER, OpenCodeProfile, absolute_command
from murmurent.hooks import adapter


@pytest.fixture()
def root(tmp_path, monkeypatch):
    r = tmp_path / "data"
    (r / "immutable" / "p").mkdir(parents=True)
    (r / "immutable" / "p" / "x.csv").write_text("a")
    (r / "append_only" / "p" / "e").mkdir(parents=True)
    (r / "append_only" / "p" / "e" / "out.csv").write_text("a")
    monkeypatch.setenv("MURMURENT_DATA_ROOT", str(r))
    monkeypatch.delenv("MURMURENT_LAB_VM_ROOT", raising=False)
    return r


def judge(payload: dict) -> str:
    out = io.StringIO()
    adapter.main(["--harness", "opencode", "--event", "PreToolUse"], io.StringIO(json.dumps(payload)), out)
    return json.loads(out.getvalue())["decision"]


def test_registered():
    assert "opencode" in hp.profiles()
    assert hp.profiles()["opencode"].facts.place in hp.PLACES


@pytest.mark.parametrize("make", [
    # the edit tool, before it runs and at the permission check
    lambda r: {"action": "edit", "input": {"path": "x.csv"}, "cwd": f"{r}/immutable/p"},
    lambda r: {"action": "edit", "resources": ["x.csv"], "cwd": f"{r}/immutable/p",
               "metadata": {"files": [{"file": "x.csv", "status": "modified"}]}},
    # the write tool arrives as action edit with status added
    lambda r: {"action": "edit", "resources": ["new.csv"], "cwd": f"{r}/immutable/p",
               "metadata": {"files": [{"file": "new.csv", "status": "added"}]}},
    # overwrite and delete in append_only
    lambda r: {"action": "edit", "resources": ["out.csv"], "cwd": f"{r}/append_only/p/e",
               "metadata": {"files": [{"file": "out.csv", "status": "modified"}]}},
    lambda r: {"action": "patch", "resources": ["out.csv"], "cwd": f"{r}/append_only/p/e",
               "metadata": {"files": [{"file": "ok.txt", "status": "added"}, {"file": "out.csv", "status": "deleted"}]}},
    # shell: the full line, relative paths and a change of folder
    lambda r: {"action": "shell", "input": {"command": f"cd {r}/immutable/p && rm x.csv"}, "cwd": "/tmp"},
    lambda r: {"action": "shell", "input": {"command": "rm out.csv"}, "cwd": f"{r}/append_only/p/e"},
    lambda r: {"action": "shell", "input": {"command": "echo data > out.csv"}, "cwd": f"{r}/append_only/p/e"},
    lambda r: {"action": "shell", "input": {"command": "cd ../../.. && rm -rf immutable"}, "cwd": f"{r}/append_only/p/e"},
    lambda r: {"action": "edit", "input": {"path": "../../../immutable/p/x.csv"}, "cwd": f"{r}/append_only/p/e"},
    # shell: a delete that never names the file, from inside the folder
    lambda r: {"action": "shell", "input": {"command": "find . -name '*.csv' | xargs rm"}, "cwd": f"{r}/immutable/p"},
    lambda r: {"action": "shell", "input": {"command": "find . -name '*.csv' -delete"}, "cwd": f"{r}/append_only/p/e"},
    lambda r: {"action": "shell", "input": {"command": "find . \\( -name a -o -name b \\) -delete"},
               "cwd": f"{r}/immutable/p"},
    lambda r: {"action": "shell", "input": {"command": "ls *.csv | parallel 'rm {}'"}, "cwd": f"{r}/immutable/p"},
    lambda r: {"action": "shell", "input": {"command": "find . -name '*.tmp' -delete"}, "cwd": str(r)},
    # shell: a copy that a find runs; the \; ends the copy, not the line
    lambda r: {"action": "shell", "input": {"command": f"find /tmp/zz -type f -exec cp {{}} {r}/immutable/p/ \\;"},
               "cwd": "/tmp"},
    lambda r: {"action": "shell", "input": {"command": "find /tmp/zz -name out.csv -exec cp {} out.csv \\;"},
               "cwd": f"{r}/append_only/p/e"},
    # shell: the text xargs replaces with each path, from inside the folder
    lambda r: {"action": "shell", "input": {"command": "find . -type f | xargs -I{} rm {}"}, "cwd": f"{r}/immutable/p"},
    lambda r: {"action": "shell", "input": {"command": "find . -type f | xargs -I % rm %"}, "cwd": f"{r}/immutable/p"},
    lambda r: {"action": "shell", "input": {"command": "ls /tmp/names | xargs -I{} rm sub/{}"}, "cwd": f"{r}/immutable/p"},
    # shell: a find with no folder, from inside the folder
    lambda r: {"action": "shell", "input": {"command": "find -name '*.csv' -exec rm {} \\;"}, "cwd": f"{r}/immutable/p"},
    lambda r: {"action": "shell", "input": {"command": "find -type f -exec rm -f {} +"}, "cwd": f"{r}/append_only/p/e"},
    lambda r: {"action": "shell", "input": {"command": "find -name '*.csv' -delete"}, "cwd": f"{r}/immutable/p"},
    lambda r: {"action": "shell", "input": {"command": "find -type f | xargs rm"}, "cwd": f"{r}/immutable/p"},
    lambda r: {"action": "shell", "input": {"command": "find . -type d -execdir find -name '*.csv' -delete \\;"},
               "cwd": f"{r}/immutable/p"},
    # shell: bare names handed over by a pipe are looked for in the working folder
    lambda r: {"action": "shell", "input": {"command": "ls | xargs rm"}, "cwd": f"{r}/immutable/p"},
    lambda r: {"action": "shell", "input": {"command": "ls | xargs -I{} rm {}"}, "cwd": f"{r}/immutable/p"},
    lambda r: {"action": "shell", "input": {"command": "ls | parallel rm {}"}, "cwd": f"{r}/append_only/p/e"},
    lambda r: {"action": "shell", "input": {"command": "ls /tmp/zz | xargs -I % rm %"}, "cwd": f"{r}/immutable/p"},
    lambda r: {"action": "shell", "input": {"command": "cat /tmp/zz/list.txt | xargs rm -f"}, "cwd": f"{r}/append_only/p/e"},
    lambda r: {"action": "shell", "input": {"command": "echo $FILES | xargs rm"}, "cwd": f"{r}/immutable/p"},
    lambda r: {"action": "shell", "input": {"command": "find /tmp/zz -printf '%f\\n' | xargs rm"}, "cwd": f"{r}/immutable/p"},
    lambda r: {"action": "shell", "input": {"command": "find /tmp/zz | xargs -n1 basename | xargs rm"},
               "cwd": f"{r}/immutable/p"},
    lambda r: {"action": "shell", "input": {"command": "ls | xargs rm -rf"}, "cwd": str(r)},
    lambda r: {"action": "shell", "input": {"command": "ls | xargs -I{} mv {} /tmp/out/"}, "cwd": str(r)},
    # shell: names that reach xargs or parallel by another way than a plain pipe
    lambda r: {"action": "shell", "input": {"command": "xargs -a /tmp/zz/list.txt -I{} rm {}"}, "cwd": f"{r}/immutable/p"},
    lambda r: {"action": "shell", "input": {"command": "parallel -a /tmp/zz/list.txt rm {}"}, "cwd": f"{r}/immutable/p"},
    lambda r: {"action": "shell", "input": {"command": "xargs -I{} rm {} < /tmp/zz/list.txt"}, "cwd": f"{r}/append_only/p/e"},
    lambda r: {"action": "shell", "input": {"command": "ls | (xargs -I{} rm {})"}, "cwd": f"{r}/immutable/p"},
    lambda r: {"action": "shell", "input": {"command": "ls | if true; then xargs -I{} rm {}; fi"}, "cwd": f"{r}/immutable/p"},
    lambda r: {"action": "shell", "input": {"command": "ls | { read x; xargs -I{} rm {}; }"}, "cwd": f"{r}/immutable/p"},
    # shell: a copy onto each file a find found or a pipe handed over
    lambda r: {"action": "shell", "input": {"command": "find . -type f -exec cp /tmp/zz/a {} \\;"}, "cwd": f"{r}/immutable/p"},
    lambda r: {"action": "shell", "input": {"command": "find . -type f -exec rsync /tmp/zz/a {} \\;"}, "cwd": f"{r}/immutable/p"},
    lambda r: {"action": "shell", "input": {"command": "find . -type f -exec cp /tmp/zz/a {} \\;"}, "cwd": f"{r}/append_only/p/e"},
    lambda r: {"action": "shell", "input": {"command": "ls | xargs -I{} cp /tmp/zz/a {}"}, "cwd": f"{r}/immutable/p"},
    lambda r: {"action": "shell", "input": {"command": "ls | parallel cp /tmp/zz/a {}"}, "cwd": f"{r}/immutable/p"},
    lambda r: {"action": "shell", "input": {"command": "find . -name '*.csv' -exec cp {} {}.bak \\;"}, "cwd": f"{r}/immutable/p"},
    # shell: a name that starts with a digit, as experiment folders do
    lambda r: {"action": "shell", "input": {"command": "find 3_qc -type f -exec rm {} \\;"}, "cwd": f"{r}/append_only/p"},
    lambda r: {"action": "shell", "input": {"command": "find 3_qc -delete"}, "cwd": f"{r}/append_only/p"},
    lambda r: {"action": "shell", "input": {"command": "rm -rf 3_qc"}, "cwd": f"{r}/append_only/p"},
    lambda r: {"action": "shell", "input": {"command": "rm 2024_data.csv"}, "cwd": f"{r}/immutable/p"},
    # shell: a find elsewhere that deletes a file named + here; a folder named & or 2024
    lambda r: {"action": "shell", "input": {"command": "find /tmp/zz -type f -exec rm + \\;"}, "cwd": f"{r}/immutable/p"},
    lambda r: {"action": "shell", "input": {"command": "find '&' -exec rm {} +"}, "cwd": f"{r}/immutable/p"},
    lambda r: {"action": "shell", "input": {"command": "find 2024 -name '*.tmp' -exec rm -f {} +"}, "cwd": f"{r}/immutable/p"},
    # shell: a quoted & in a find, a folder named +, a quoted & beside a file
    lambda r: {"action": "shell", "input": {"command": "find . -name '&' -exec rm {} \\;"}, "cwd": f"{r}/immutable/p"},
    lambda r: {"action": "shell", "input": {"command": "find + -delete"}, "cwd": f"{r}/append_only/p/e"},
    lambda r: {"action": "shell", "input": {"command": "rm '&' x.csv"}, "cwd": f"{r}/immutable/p"},
    # shell: a file whose name is punctuation
    lambda r: {"action": "shell", "input": {"command": "rm '{}'"}, "cwd": f"{r}/immutable/p"},
    lambda r: {"action": "shell", "input": {"command": "rm @"}, "cwd": f"{r}/immutable/p"},
    lambda r: {"action": "shell", "input": {"command": "rm \\ "}, "cwd": f"{r}/immutable/p"},
    # shell: an arithmetic shift is not a here-document, so the lines after it are read
    lambda r: {"action": "shell", "cwd": f"{r}/immutable/p",
               "input": {"command": "x=$((1<<2))\nrm x.csv && git commit -m \"a\nb\""}},
    lambda r: {"action": "shell", "cwd": f"{r}/append_only/p/e",
               "input": {"command": "bash <<'EOF'\nrm -f out.csv && echo \"done\nnow\"\nEOF"}},
    # shell: a line that cannot be read in full; the part that can be is still judged
    lambda r: {"action": "shell", "cwd": f"{r}/append_only/p/e",
               "input": {"command": "rm out.csv  # old\ncat > /tmp/note.txt <<EOF\ndon't use it\nEOF"}},
])
def test_refused(root, make):
    assert judge(make(root)) == "deny"


@pytest.mark.parametrize("make", [
    lambda r: {"action": "edit", "resources": ["new.csv"], "cwd": f"{r}/append_only/p/e",
               "metadata": {"files": [{"file": "new.csv", "status": "added"}]}},
    lambda r: {"action": "shell", "input": {"command": "echo hi > new.txt && ls -la"}, "cwd": f"{r}/append_only/p/e"},
    lambda r: {"action": "shell", "input": {"command": "echo hi"}, "cwd": "/tmp"},
    lambda r: {"action": "edit", "input": {"path": "notes.md"}, "cwd": "/tmp"},
    # shell: reading through a pipe, and a find that moves new files in
    lambda r: {"action": "shell", "input": {"command": "cat out.csv | wc -l"}, "cwd": f"{r}/append_only/p/e"},
    lambda r: {"action": "shell", "input": {"command": "find . -name '*.csv' | xargs wc -l"}, "cwd": f"{r}/immutable/p"},
    lambda r: {"action": "shell", "input": {"command": f"find /tmp/zz -name '*.csv' -exec mv {{}} {r}/append_only/p/e/ \\;"},
               "cwd": "/tmp"},
    lambda r: {"action": "shell", "input": {"command": "cat > /tmp/note.txt <<EOF\nit's fine\nEOF"},
               "cwd": f"{r}/append_only/p/e"},
    # shell: a find with no folder that only lists
    lambda r: {"action": "shell", "input": {"command": "find -name '*.csv' | xargs wc -l"}, "cwd": f"{r}/immutable/p"},
    # shell: a pipe that hands over only paths written in full, from inside a governed folder
    lambda r: {"action": "shell", "input": {"command": "find /tmp/zz -type f | xargs rm"}, "cwd": f"{r}/immutable/p"},
    lambda r: {"action": "shell", "input": {"command": "find /tmp/zz -type f | sort | head -5 | xargs -I{} rm {}"},
               "cwd": f"{r}/immutable/p"},
    lambda r: {"action": "shell", "input": {"command": "echo /tmp/zz/a /tmp/zz/b | xargs rm"}, "cwd": f"{r}/append_only/p/e"},
    lambda r: {"action": "shell", "input": {"command": "find /tmp/zz -exec rm {} \\;"}, "cwd": f"{r}/immutable/p"},
    # shell: a copy out of a governed folder, and a new file next to each in append_only
    lambda r: {"action": "shell", "input": {"command": "find . -name '*.csv' -exec cp {} /tmp/out/ \\;"}, "cwd": f"{r}/immutable/p"},
    lambda r: {"action": "shell", "input": {"command": "find . -name '*.csv' -exec cp -t /tmp/out {} +"}, "cwd": f"{r}/immutable/p"},
    lambda r: {"action": "shell", "input": {"command": "find . -name '*.csv' | xargs -I{} cp {} /tmp/out/"}, "cwd": f"{r}/immutable/p"},
    lambda r: {"action": "shell", "input": {"command": "find . -name '*.csv' -exec cp {} {}.bak \\;"}, "cwd": f"{r}/append_only/p/e"},
    # shell: bare names, where the command only reads them or the working folder is not governed
    lambda r: {"action": "shell", "input": {"command": "ls | xargs wc -l"}, "cwd": f"{r}/immutable/p"},
    lambda r: {"action": "shell", "input": {"command": "ls | xargs rm"}, "cwd": "/tmp"},
    # shell: names from a governed folder used to delete somewhere else
    lambda r: {"action": "shell", "input": {"command": "ls . | xargs -I{} rm -f /tmp/scratch/{}"},
               "cwd": f"{r}/immutable/p"},
])
def test_allowed(root, make):
    assert judge(make(root)) == "allow"


def test_absolute_command_follows_cd():
    assert absolute_command("cd sub && rm a.txt", "/w") == "cd /w/sub ; rm /w/sub/a.txt"
    assert absolute_command("echo x > out.csv", "/w") == "echo /w/x > /w/out.csv"
    assert absolute_command("ls -la $HOME", "/w") == "ls -la '$HOME'"


def test_absolute_command_keeps_the_shape_of_the_line():
    # a pipe stays a pipe and a bracket a bracket: the guards see which command feeds which
    assert absolute_command("find . -name a | xargs rm", "/w") == "find /w -name /w/a | xargs /w/rm"
    assert absolute_command("(cd sub && ls) | xargs rm", "/w") == "( cd /w/sub ; ls ) | echo /w/sub | xargs /w/sub/rm"
    assert absolute_command("find sub -type f |\n  xargs rm", "/w") == "find /w/sub -type /w/f | xargs /w/rm"
    # the ; that ends a find -exec is a word of the find, not the end of the command
    assert absolute_command("find sub -exec rm {} \\; -print", "/w") == "find /w/sub -exec /w/rm '{}' ';' -print"
    # the text that xargs replaces with each path is no file name; a path built around it is one
    assert absolute_command("find . | xargs -I % rm %", "/w") == "find /w | xargs -I % /w/rm %"
    assert absolute_command("find . | xargs -I{} rm sub/{}", "/w") == "find /w | xargs '-I{}' /w/rm '/w/sub/{}'"
    assert absolute_command("find . | parallel rm {.}.tmp", "/w") == "find /w | parallel /w/rm '{.}.tmp'"
    # where {} stands for nothing it is a file name like any other
    assert absolute_command("rm '{}'", "/w") == "rm '/w/{}'"
    # a find with no folder searches the folder it runs in, so that folder is written in
    assert absolute_command("find -name a -exec rm {} \\;", "/w") == "find /w -name /w/a -exec /w/rm '{}' ';'"
    assert absolute_command("cd sub && find -L -type f -delete", "/w") == "cd /w/sub ; find -L /w/sub -type /w/sub/f -delete"
    # a name that starts with a digit is a file; a number alone is not
    assert absolute_command("rm -rf 3_qc", "/w") == "rm -rf /w/3_qc"
    assert absolute_command("rm 2024_data.csv 1.csv", "/w") == "rm /w/2024_data.csv /w/1.csv"
    assert absolute_command("find 3_qc -type f -exec rm {} \\;", "/w") == "find /w/3_qc -type /w/f -exec /w/rm '{}' ';'"
    assert absolute_command("head -n 5 a", "/w") == "head -n 5 /w/a"
    assert absolute_command("chmod 600 a", "/w") == "chmod 600 /w/a"
    assert absolute_command("timeout 30s truncate -s 10M a", "/w") == "timeout 30s /w/truncate -s 10M /w/a"
    # xargs replaces {} only when -I names it; without -I it is a file named {}
    assert absolute_command("cat /t/list | xargs rm {}", "/w") == "cat /t/list | echo /w | xargs /w/rm '/w/{}'"
    assert absolute_command("cat /t/list | xargs -I{} rm {}", "/w") == "cat /t/list | echo /w | xargs '-I{}' /w/rm '{}'"
    # what stands where a find's folders stand is a folder, whatever it looks like
    assert absolute_command("find 2024 -delete", "/w") == "find /w/2024 -delete"
    assert absolute_command("find '&' -exec rm {} +", "/w") == "find '/w/&' -exec /w/rm '{}' +"
    assert absolute_command("find '>' -delete", "/w") == "find '/w/>' -delete"
    # a + ends an -exec only after {}; anywhere else it is a file named +
    assert absolute_command("find /t -exec rm + \\;", "/w") == "find /t -exec /w/rm /w/+ ';'"
    assert absolute_command("find /t -exec rm {} + -name +", "/w") == "find /t -exec /w/rm '{}' + -name /w/+"
    # a + is the end of an -exec only after one; before it, it is a folder
    assert absolute_command("find + -delete", "/w") == "find /w/+ -delete"
    assert absolute_command("find . -exec rm {} +", "/w") == "find /w -exec /w/rm '{}' +"
    # a quoted & or | is a word, and goes back quoted; a redirect goes back as typed
    assert absolute_command("find . -name '&' -delete", "/w") == "find /w -name '/w/&' -delete"
    assert absolute_command("rm '|' a", "/w") == "rm '/w/|' /w/a"
    assert absolute_command("ls a > out.txt 2>&1", "/w") == "ls /w/a > /w/out.txt 2 >& 1"
    # a file whose name is punctuation is still a file
    assert absolute_command("rm @ + ';'", "/w") == "rm /w/@ /w/+ '/w/;'"
    # several lines and trailing separators
    assert absolute_command("ls a\nls b;", "/w") == "ls /w/a ; ls /w/b"


def test_absolute_command_writes_in_the_folder_that_bare_names_are_looked_for_in():
    # a name a pipe hands to xargs or parallel may be a bare one, looked for where the command runs
    assert absolute_command("ls | xargs rm", "/w") == "ls | echo /w | xargs /w/rm"
    assert absolute_command("ls /a | sudo xargs -I % rm %", "/w") == "ls /a | echo /w | sudo /w/xargs -I % /w/rm %"
    assert absolute_command("cat /a/list | parallel rm", "/w") == "cat /a/list | echo /w | parallel /w/rm"
    assert absolute_command("cd sub && ls | xargs rm", "/w") == "cd /w/sub ; ls | echo /w/sub | xargs /w/sub/rm"
    assert absolute_command("echo $F | xargs rm", "/w") == "echo '$F' | echo /w | xargs /w/rm"
    assert (absolute_command("find /a -printf '%f' | xargs rm", "/w")
            == "find /a -printf /w/%f | echo /w | xargs /w/rm")
    assert (absolute_command("find /a | xargs -n1 basename | xargs rm", "/w")
            == "find /a | xargs -n1 /w/basename | echo /w | xargs /w/rm")
    # not when the pipe hands over only paths written in full
    assert absolute_command("find /a -type f | xargs rm", "/w") == "find /a -type /w/f | xargs /w/rm"
    assert absolute_command("find /a | sort | head -5 | xargs rm", "/w") == "find /a | sort | head -5 | xargs /w/rm"
    assert absolute_command("echo /a/x /a/y | xargs rm", "/w") == "echo /a/x /a/y | xargs /w/rm"
    assert absolute_command("printf '%s' /a/x | xargs rm", "/w") == "printf /w/%s /a/x | xargs /w/rm"
    # names from a file, or from a pipe into a group, may be bare ones as well
    assert absolute_command("xargs -a /a/list rm", "/w") == "echo /w | xargs -a /a/list /w/rm"
    assert absolute_command("xargs rm < /a/list", "/w") == "echo /w | xargs /w/rm < /a/list"
    assert absolute_command("find /a | (xargs rm)", "/w") == "find /a | ( echo /w | xargs /w/rm )"
    # an echo of one word with a space in it hands over two names
    assert absolute_command("echo '/a/x y' | xargs rm", "/w") == "echo '/a/x y' | echo /w | xargs /w/rm"


def test_absolute_command_keeps_the_line_as_typed_when_part_of_it_cannot_be_read():
    line = "rm a.txt\necho \"oops"
    assert absolute_command(line, "/w") == "rm /w/a.txt\n" + line
    assert absolute_command("echo 'oops", "/w") == "\necho 'oops"


def test_install(tmp_path, root):
    commons = Path(__file__).resolve().parents[1]
    report = OpenCodeProfile().install(tmp_path, commons)
    cfg = tmp_path / ".config" / "opencode"
    assert MARKER in (cfg / "AGENTS.md").read_text()
    assert (cfg / "agents" / "blacksmith.md").read_text().startswith("---\ndescription:")
    plugin = (cfg / "plugins" / "murmurent-governance" / "index.js").read_text()
    assert str(root) in plugin and "__MURMURENT" not in plugin
    assert OpenCodeProfile().installed(tmp_path).yes
    assert report.written


def test_install_leaves_own_agents_md(tmp_path, root):
    cfg = tmp_path / ".config" / "opencode"
    cfg.mkdir(parents=True)
    (cfg / "AGENTS.md").write_text("mine")
    report = OpenCodeProfile().install(tmp_path, Path(__file__).resolve().parents[1])
    assert (cfg / "AGENTS.md").read_text() == "mine"
    assert any("your own" in s for s in report.skipped)


def test_install_writes_mcp_servers_and_keeps_the_rest(tmp_path, root):
    import json
    from murmurent.core.harness_claude_code import MCP_REGISTRATIONS
    cfg = tmp_path / ".config" / "opencode"
    cfg.mkdir(parents=True)
    (cfg / "opencode.json").write_text(json.dumps(
        {"model": "local/inkling", "mcp": {"servers": {"mine": {"type": "local", "command": ["x"]}}}}))
    OpenCodeProfile().install(tmp_path, Path(__file__).resolve().parents[1])
    data = json.loads((cfg / "opencode.json").read_text())
    assert data["model"] == "local/inkling"
    servers = data["mcp"]["servers"]
    assert servers["mine"] == {"type": "local", "command": ["x"]}
    for name, spec in MCP_REGISTRATIONS.items():
        assert servers[name]["type"] == "local"
        assert servers[name]["command"] == [spec["command"], *spec["args"]]
        assert "env" not in servers[name]


def test_install_leaves_jsonc_and_bad_json_alone(tmp_path, root):
    cfg = tmp_path / ".config" / "opencode"
    cfg.mkdir(parents=True)
    (cfg / "opencode.jsonc").write_text("// mine\n{}")
    report = OpenCodeProfile().install(tmp_path, Path(__file__).resolve().parents[1])
    assert not (cfg / "opencode.json").exists()
    assert any(s.startswith("mcp:") and "jsonc" in s for s in report.skipped)

    other = tmp_path / "b"
    (other / ".config" / "opencode").mkdir(parents=True)
    (other / ".config" / "opencode" / "opencode.json").write_text("{not json")
    report = OpenCodeProfile().install(other, Path(__file__).resolve().parents[1])
    assert (other / ".config" / "opencode" / "opencode.json").read_text() == "{not json"
    assert any("not valid JSON" in s for s in report.skipped)
    assert not OpenCodeProfile().installed(other).yes


@pytest.fixture
def rest_of_root(root):
    for tier in ("mothballed", "cottage"):
        (root / tier / "p").mkdir(parents=True)
        (root / tier / "p" / "x.csv").write_text("a")
    return root


@pytest.mark.parametrize("command, tier, decision", [
    # a copy over a file that exists, written in brackets
    ("( cp /tmp/o.csv x.csv )", "mothballed", "deny"),
    ("(cp /tmp/o.csv x.csv)", "cottage", "deny"),
    ("( cp /tmp/o.csv ./x.csv )", "mothballed", "deny"),
    ("cp /tmp/o.csv x.csv && echo ok", "cottage", "deny"),
    # a new file is still placed freely
    ("( cp /tmp/o.csv new.csv )", "mothballed", "allow"),
    ("( cp x.csv /tmp/out.csv )", "cottage", "allow"),
])
def test_a_copy_in_brackets_in_the_rest_of_the_root(rest_of_root, command, tier, decision):
    payload = {"action": "shell", "input": {"command": command}, "cwd": f"{rest_of_root}/{tier}/p"}
    assert judge(payload) == decision
