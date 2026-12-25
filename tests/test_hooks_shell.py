"""
Purpose: Pin :mod:`murmurent.hooks._shell`, the command parsing the three
         data guards share: splitting a command into pipelines and simple
         commands, reading the paths a pipe hands to ``xargs``, and saying
         how a target relates to a folder (in it, or holding it).
Author: Eliseos Mucaki (with Claude Code)
Date: 2026-12-22
Input: command strings; no file system access, no network.
Output: pytest cases.
"""

from __future__ import annotations

import pytest

from murmurent.hooks import _shell


# ---------------------------------------------------------------- splitting


def test_segments_split_on_every_operator():
    assert _shell.segments("mv a b; ls c && cat d || echo e | wc -l & true") == [
        ["mv", "a", "b"], ["ls", "c"], ["cat", "d"], ["echo", "e"], ["wc", "-l"], ["true"],
    ]


def test_pipelines_keep_piped_commands_together():
    assert _shell.pipelines("find a -type f | sort | xargs rm; ls b") == [
        [["find", "a", "-type", "f"], ["sort"], ["xargs", "rm"]],
        [["ls", "b"]],
    ]


def test_pipelines_without_spaces_around_the_pipe():
    assert _shell.pipelines("find a|xargs rm") == [[["find", "a"], ["xargs", "rm"]]]


def test_or_and_background_are_not_pipes():
    assert _shell.pipelines("ls a || rm b & rm c") == [[["ls", "a"]], [["rm", "b"]], [["rm", "c"]]]


def test_unbalanced_quotes_cannot_be_parsed():
    assert _shell.pipelines("echo 'oops") is None
    assert _shell.segments("echo 'oops") is None


def test_empty_command():
    assert _shell.pipelines("") == []
    assert _shell.segments("   ") == []


# A command of several lines. Before 2026-12-22 a comment swallowed every
# line after it, and a line continuation cut a command off from its
# arguments, so neither guard saw the delete.

def test_a_comment_line_does_not_swallow_the_lines_after_it():
    assert _shell.segments("# tidy up\nrm /x/a.txt") == [["rm", "/x/a.txt"]]


def test_a_trailing_comment_ends_at_its_own_line():
    assert _shell.segments("ls /tmp  # look first\nrm /x/a.txt") == [["ls", "/tmp"], ["rm", "/x/a.txt"]]


def test_a_hash_inside_quotes_is_not_a_comment():
    assert _shell.segments("echo '# not a comment'\nrm /x/a.txt") == [
        ["echo", "# not a comment"], ["rm", "/x/a.txt"],
    ]


def test_an_apostrophe_in_a_comment_is_harmless():
    assert _shell.segments("# don't keep these\nrm /x/a.txt") == [["rm", "/x/a.txt"]]


def test_a_line_continuation_joins_the_lines():
    assert _shell.segments("rm -f \\\n  /x/a.txt \\\n  /x/b.txt") == [["rm", "-f", "/x/a.txt", "/x/b.txt"]]


def test_each_line_is_its_own_command():
    assert _shell.segments("mv a b\ncat /x/a.txt") == [["mv", "a", "b"], ["cat", "/x/a.txt"]]


def test_an_escaped_backslash_before_a_newline_does_not_join_the_lines():
    """``echo a\\\\`` ends in a backslash that is itself escaped: the next
    line is a command of its own, and bash runs it."""
    assert _shell.segments("echo a\\\\\nrm /x/a.txt") == [["echo", "a\\"], ["rm", "/x/a.txt"]]


def test_a_comment_that_ends_in_a_backslash_does_not_continue():
    assert _shell.segments("# note \\\nrm /x/a.txt") == [["rm", "/x/a.txt"]]


def test_a_hash_inside_a_word_is_not_a_comment():
    assert _shell.segments("rm /x/a#1.txt /x/b.txt") == [["rm", "/x/a#1.txt", "/x/b.txt"]]
    assert _shell.segments("echo a #b\nrm /x/a.txt") == [["echo", "a"], ["rm", "/x/a.txt"]]


def test_a_line_that_ends_in_a_pipe_goes_on_with_the_next_line():
    for command in ("find /x/p -type f |\n  xargs rm",
                    "find /x/p -type f |\n\n  xargs rm",
                    "find /x/p -type f | # every file\n  xargs rm"):
        (pipeline,) = _shell.pipelines(command)
        assert pipeline == [["find", "/x/p", "-type", "f"], ["xargs", "rm"]], command
        assert _shell.piped_words(pipeline[1]) == ["/x/p"], command


# Punctuation that is quoted or escaped is text, not an operator. Before
# 2026-12-22 an escaped bracket or semicolon cut a find into pieces, so its
# -delete was read as a command of its own.

def test_escaped_brackets_and_semicolon_stay_in_the_find():
    seg = ["find", "/x/p", "(", "-name", "*.csv", "-o", "-name", "*.tmp", ")", "-delete"]
    assert _shell.segments("find /x/p \\( -name '*.csv' -o -name '*.tmp' \\) -delete") == [seg]
    assert _shell.find_mutation_targets(seg) == ["/x/p"]
    (seg,) = _shell.segments("find /x/p -exec ls {} \\; -delete")
    assert seg == ["find", "/x/p", "-exec", "ls", "{}", ";", "-delete"]
    assert _shell.find_action(seg) == "delete"
    (seg,) = _shell.segments("find /x/p -exec rm {} ';'")
    assert seg[-1] == ";" and _shell.find_action(seg) == "delete"


def test_quoted_punctuation_is_text():
    assert _shell.segments("grep 'a|b' /x/f; echo \"x;y\" '(z)'") == [
        ["grep", "a|b", "/x/f"], ["echo", "x;y", "(z)"],
    ]


def test_operators_written_without_spaces():
    assert _shell.segments("(find /x/p)|xargs rm") == [["find", "/x/p"], ["xargs", "rm"]]
    assert _shell.segments("a&&b||c;d") == [["a"], ["b"], ["c"], ["d"]]


# ---------------------------------------------------------------- in-place edits and find


def test_in_place_edit():
    seg = ["sed", "-i", "s/a/b/", "/x/a.txt"]
    assert _shell.edits_in_place(seg)
    assert _shell.in_place_targets(seg) == ["s/a/b/", "/x/a.txt"]
    assert not _shell.edits_in_place(["sed", "s/a/b/", "/x/a.txt"])
    assert _shell.in_place_targets(["sed", "s/a/b/", "/x/a.txt"]) == []


@pytest.mark.parametrize("seg, action", [
    (["find", "/x", "-name", "*.tmp", "-delete"], "delete"),
    (["find", "/x", "-exec", "rm", "{}", "+"], "delete"),
    (["find", "/x", "-exec", "mv", "{}", "/y", ";"], "delete"),
    (["find", "/x", "-exec", "chmod", "g-w", "{}", "+"], "change"),
    (["find", "/x", "-exec", "sed", "-i", "s/a/b/", "{}", "+"], "change"),
    (["find", "/x", "-exec", "cat", "{}", "+"], ""),
    (["find", "/x", "-name", "*.tmp"], ""),
    (["ls", "/x"], ""),
])
def test_find_action(seg, action):
    assert _shell.find_action(seg) == action
    assert _shell.find_mutation_targets(seg) == (["/x"] if action else [])


def test_find_with_several_roots_and_none():
    assert _shell.find_mutation_targets(["find", "/x", "/y", "-delete"]) == ["/x", "/y"]
    assert _shell.find_mutation_targets(["find", "-name", "*.tmp", "-delete"]) == []


@pytest.mark.parametrize("command, roots", [
    ("find -L /x/p -delete", ["/x/p"]),
    ("find -H /x /y -name '*.tmp' -delete", ["/x", "/y"]),
    ("find -P -O3 /x -delete", ["/x"]),
    ("find -D tree /x -delete", ["/x"]),
    ("find /x ! -name keep -delete", ["/x"]),
    ("find /x \\( -name a \\) -delete", ["/x"]),
])
def test_find_roots_after_its_leading_options(command, roots):
    (seg,) = _shell.segments(command)
    assert _shell.find_mutation_targets(seg) == roots


def test_find_exec_behind_sudo_or_nice():
    assert _shell.find_action(["find", "/x", "-exec", "sudo", "rm", "{}", "+"]) == "delete"
    assert _shell.find_action(["find", "/x", "-exec", "nice", "-n", "19", "chmod", "g-w", "{}", "+"]) == "change"
    assert _shell.find_action(["find", "/x", "-exec", "sudo", "cat", "{}", "+"]) == ""


def test_prune_is_void_once_find_deletes():
    void = ["find", "/x", "-path", "*/keep", "-prune", "-o", "-name", "*.tmp", "-delete"]
    works = ["find", "/x", "-path", "*/keep", "-prune", "-o", "-name", "*.tmp", "-exec", "rm", "{}", "+"]
    assert _shell.find_prune_is_void(void)
    assert not _shell.find_prune_is_void(works)
    assert _shell.find_prune_is_void(["find", "/x", "-depth", "-name", "keep", "-prune", "-o", "-exec", "rm", "{}", "+"])
    assert not _shell.find_prune_is_void(["find", "/x", "-delete"])


# ---------------------------------------------------------------- paths handed over a pipe


def _last(command: str):
    return _shell.segments(command)[-1]


@pytest.mark.parametrize("command, words, roots", [
    # of a find, only the folders it searches, and they stand for all beneath them
    ("find /x/p -name '*.txt' | xargs rm", ["/x/p"], ["/x/p"]),
    ("find /x/p -print0 | xargs -0 rm -f", ["/x/p"], ["/x/p"]),
    ("find /x/p -type f | parallel rm", ["/x/p"], ["/x/p"]),
    ("find /x/p -type f | sort | sudo xargs rm", ["/x/p"], ["/x/p"]),
    ("find /tmp/q -newer /x/p/ref.csv | xargs rm", ["/tmp/q"], ["/tmp/q"]),
    ("find -L /x/p /x/q -type f | xargs rm", ["/x/p", "/x/q"], ["/x/p", "/x/q"]),
    ("sudo -u someone find /x/p -type f | xargs rm", ["find", "/x/p", "f"], ["/x/p"]),
    # the word "find" as an argument of another command hides nothing
    ("grep -l -e find /x/p/a.txt | xargs rm", ["find", "/x/p/a.txt"], ["/x/p/a.txt"]),
    # of any other command, every argument that is not an option
    ("ls /x/p/* | xargs -I{} rm {}", ["/x/p/*"], []),
    ("echo /x/p/a.txt | xargs rm -f", ["/x/p/a.txt"], []),
    ("grep -l 42 /x/p/a.csv | gxargs sed -i s/42/43/", ["42", "/x/p/a.csv"], []),
    ("ls -R /x/p | xargs rm", ["/x/p"], ["/x/p"]),
    ("du -a /x/p | cut -f 2 | xargs rm", ["/x/p", "2"], ["/x/p"]),
    # a separator character is not a path
    ("ls /tmp/q | cut -d / -f 1 | xargs rm", ["/tmp/q", "1"], []),
    ("ls /tmp/q | tr / ' ' | xargs rm", ["/tmp/q"], []),
    ("ls /tmp/q | awk -F / '{print $1}' | xargs rm", ["/tmp/q", "{print $1}", "{print", "$1}"], []),
    # xargs splits what it reads at spaces
    ("echo '/tmp/a.txt /x/p/b.txt' | xargs rm", ["/tmp/a.txt /x/p/b.txt", "/tmp/a.txt", "/x/p/b.txt"], []),
    # commands that print everything beneath the folders they are given
    ("grep -rl 42 /x/p | xargs rm", ["42", "/x/p"], ["42", "/x/p"]),
    ("grep -rlZ tmp /x/p | xargs -0 rm", ["tmp", "/x/p"], ["tmp", "/x/p"]),
    ("grep -l 42 /x/p/a.txt | xargs rm", ["42", "/x/p/a.txt"], []),
    ("rg -l 42 /x/p | xargs rm", ["42", "/x/p"], ["42", "/x/p"]),
    ("find -- /x/p -type f | xargs rm", ["/x/p"], ["/x/p"]),
    # a group in front of the pipe
    ("( find /x/p -type f ) | xargs rm", ["/x/p"], ["/x/p"]),
    ("(find /x/p -type f)|xargs rm", ["/x/p"], ["/x/p"]),
    ("{ find /x/p -type f; } | xargs rm", ["/x/p", "}"], ["/x/p"]),
    ("( cd /tmp; find /x/p -type f ) | xargs rm", ["/tmp", "/x/p"], ["/x/p"]),
    ("for d in /x/p /x/q; do find $d -type f; done | xargs rm",
     ["d", "in", "/x/p", "/x/q", "$d", "done"], ["$d"]),
    # a group behind the pipe
    ("find /x/p -type f | ( xargs rm )", ["/x/p"], ["/x/p"]),
    ("find /x/p -type f | { sort | xargs rm; }", ["/x/p"], ["/x/p"]),
])
def test_piped_words(command, words, roots):
    seg = _last(command) if not command.endswith(("}", ")")) else next(
        s for s in _shell.segments(command) if "xargs" in s)
    assert _shell.piped_words(seg) == words
    assert _shell.piped_roots(seg) == roots


@pytest.mark.parametrize("command", [
    "find /x/p -name '*.txt' | wc -l",       # the last command does not take its arguments from the pipe
    "xargs rm",                               # nothing feeds it
    "cat list.txt | grep -v keep",
])
def test_no_piped_words_without_xargs_or_a_feeder(command):
    assert _shell.piped_words(_last(command)) == []
    assert _shell.piped_roots(_last(command)) == []


def test_piped_words_do_not_cross_a_semicolon():
    assert _shell.piped_words(_last("find /x/p -type f; echo a | xargs rm")) == ["a"]
    assert _shell.piped_words(_last("find /x/p -type f && echo a | xargs rm")) == ["a"]
    assert _shell.piped_words(_last("( find /x/p -type f ); echo a | xargs rm")) == ["a"]


@pytest.mark.parametrize("command, name, args", [
    ("xargs rm -f", "rm", ["-f"]),
    ("xargs -0 -n 1 rm", "rm", []),
    ("xargs -I{} mv {} /tmp/out/", "mv", ["{}", "/tmp/out/"]),
    ("xargs -I % rm %", "rm", ["%"]),
    ("sudo xargs -P 4 sudo rm -rf", "rm", ["-rf"]),
    ("xargs nice -n 19 rm", "rm", []),
    ("parallel -j 4 rm", "rm", []),
    ("parallel 'rm -f {}'", "rm", ["-f", "{}"]),
    ("parallel --results /tmp/log rm", "rm", []),        # an option this module does not know
    # a command that only reads is not looked into
    ("xargs grep -n chmod", "", []),
    ("xargs grep rm", "", []),
    ("xargs cat", "", []),
    ("xargs wc -l", "", []),
    ("xargs -I{} cp {} /tmp/out/", "", []),
    ("xargs", "", []),
    ("wc -l", "", []),
])
def test_the_command_that_xargs_runs(command, name, args):
    (seg,) = _shell.segments(command)
    assert _shell.fed_command(seg, {"rm", "mv", "chmod"}) == (name, args)


@pytest.mark.parametrize("command, label, kind, targets", [
    ("find /x/p -type f | xargs rm", "rm", "delete", [("/x/p", True)]),
    ("echo /x/p | xargs rm", "rm", "delete", [("/x/p", False)]),
    ("echo /x/p | xargs rm -rf", "rm", "delete", [("/x/p", True)]),
    ("echo /x/p | xargs -I{} mv {} /tmp/", "mv", "delete", [("/x/p", True)]),
    ("echo /x/p | xargs chmod g-w", "chmod", "change", [("/x/p", False)]),
    ("echo /x/p | xargs chmod -R g-w", "chmod", "change", [("/x/p", True)]),
    ("echo /x/a.csv | xargs sed -i s/1/2/", "in-place edit", "change", [("/x/a.csv", False)]),
    ("echo /x | xargs -I{} find {} -name '*.tmp' -delete", "find that deletes or changes files", "delete", [("/x", True)]),
])
def test_what_a_fed_command_does(command, label, kind, targets):
    assert _shell.fed(_last(command), {"rm", "mv"}, {"chmod"}) == (label, kind, targets)


@pytest.mark.parametrize("command", [
    "find /x/p -type f | xargs wc -l",
    "find /x/p -type f | xargs grep -n chmod",
    "find /x/p -type f | xargs -I{} cp {} /tmp/out/",
    "echo /x/a.csv | xargs sed -n p",                 # sed without -i only reads
    "echo /x | xargs -I{} find {} -name '*.tmp'",     # a find that only lists
    "xargs rm",                                       # nothing feeds it
    "find /x/p -type f | rm -rf /tmp/scratch",        # rm does not read a pipe
])
def test_a_fed_command_that_changes_nothing(command):
    assert _shell.fed(_last(command), {"rm", "mv"}, {"chmod"}) is None


# ---------------------------------------------------------------- what a command acts on in depth


@pytest.mark.parametrize("name, args, deep", [
    ("rm", ["-rf", "/x"], ["/x"]),
    ("rm", ["-fr", "/x", "/y"], ["/x", "/y"]),
    ("rm", ["-R", "/x"], ["/x"]),
    ("rm", ["--recursive", "/x"], ["/x"]),
    ("rm", ["--recurs", "/x"], ["/x"]),      # GNU commands take a long option cut short
    ("rm", ["--r", "/x"], ["/x"]),
    ("chmod", ["--rec", "g-w", "/x"], ["g-w", "/x"]),
    ("rm", ["-f", "/x"], []),
    ("rm", ["--force", "/x"], []),
    ("rm", ["/x"], []),
    ("chmod", ["-R", "g-w", "/x"], ["g-w", "/x"]),
    ("chmod", ["g-w", "/x"], []),
    ("chmod", ["-r", "/x"], []),             # "-r" is a mode here (take away read), not "recursive"
    ("chown", ["-R", "someone", "/x"], ["someone", "/x"]),
    ("chgrp", ["--recursive", "lab", "/x"], ["lab", "/x"]),
    ("mv", ["/x", "/y"], ["/x"]),
    ("mv", ["/a", "/b", "/dest"], ["/a", "/b"]),
    ("mv", ["-t", "/dest", "/a", "/b"], ["/a", "/b"]),
    ("mv", ["--target-directory=/dest", "/a"], ["/a"]),
    ("mv", ["/only"], []),
    ("rmdir", ["/x"], []),
    ("truncate", ["-s", "0", "/x"], []),
])
def test_deep_targets(name, args, deep):
    assert _shell.deep_targets(name, args) == deep


# ---------------------------------------------------------------- here-documents, and lines that cannot be read


def _all(command: str) -> list[list[str]]:
    found, _complete = _shell.read(command)
    return [list(seg) for pipeline in found for seg in pipeline]


def test_a_here_document_body_cannot_swallow_the_commands_around_it():
    """The apostrophe in the body is text. Read with the rest it would open a
    quote that runs to the end of the command and hide both deletes."""
    command = "rm /x/a.csv  # old\ncat > /tmp/n.txt <<EOF\ndon't use it\nEOF\nrm /x/b.csv"
    found, complete = _shell.read(command)
    assert complete is False            # the body line itself could not be read
    assert _all(command) == [["rm", "/x/a.csv"], ["cat", ">", "/tmp/n.txt", "<<", "EOF"], ["rm", "/x/b.csv"]]
    assert _shell.pipelines(command) is None and _shell.segments(command) is None


def test_a_here_document_body_is_read_as_commands():
    """A here-document may feed a shell (bash <<EOF), so its lines are judged
    like any other line."""
    assert _shell.segments("bash <<EOF\nrm /x/a.csv\nEOF\nls /tmp") == [
        ["bash", "<<", "EOF"], ["rm", "/x/a.csv"], ["ls", "/tmp"]]


@pytest.mark.parametrize("opening", ["<<EOF", "<< EOF", "<<'EOF'", '<<"EOF"', "<<\\EOF", "<<-EOF"])
def test_the_word_that_ends_a_here_document(opening):
    end = "\tEOF" if opening == "<<-EOF" else "EOF"
    assert _all(f"cat {opening}\nit's text\n{end}\nrm /x/a.csv")[-1] == ["rm", "/x/a.csv"]


def test_a_here_document_with_no_end_runs_to_the_end_of_the_command():
    assert _all("cat <<EOF\nrm /x/a.csv\nit's text") == [["cat", "<<", "EOF"], ["rm", "/x/a.csv"]]


def test_a_continued_line_in_a_here_document_stays_one_command():
    assert ["rm", "-f", "/x/a.csv"] in _shell.segments("bash <<EOF\nrm -f \\\n  /x/a.csv\nEOF")


def test_a_here_string_is_not_a_here_document():
    assert _shell.segments("grep a <<< 'some text'\nrm /x/a.csv") == [
        ["grep", "a", "<<<", "some text"], ["rm", "/x/a.csv"]]


def test_two_here_documents_on_one_line():
    command = "diff <(cat <<A\none\nA\n) /dev/null; cat <<B <<C\nit's b\nB\nit's c\nC\nrm /x/a.csv"
    assert _all(command)[-1] == ["rm", "/x/a.csv"]


def test_a_line_with_a_quote_that_never_closes_is_left_out_and_the_rest_is_read():
    assert _shell.read('rm /x/a.csv\necho "it is gone') == ([[["rm", "/x/a.csv"]]], False)
    assert _shell.read('echo "it is gone\nrm /x/a.csv') == ([[["rm", "/x/a.csv"]]], False)
    assert _shell.read("echo 'one\nrm /x/a.csv\necho \"two\nrm /x/b.csv") == (
        [[["rm", "/x/a.csv"]], [["rm", "/x/b.csv"]]], False)


def test_a_quote_that_spans_lines_is_one_word():
    assert _shell.read('echo "a\nb"; rm /x/c') == ([[["echo", "a\nb"]], [["rm", "/x/c"]]], True)


def test_words_keeps_the_shape_of_a_command():
    assert _shell.words("( find a | sort ) | xargs rm && ls b") == ([
        (True, "("), (False, "find"), (False, "a"), (True, "|"), (False, "sort"), (True, ")"), (True, "|"),
        (False, "xargs"), (False, "rm"), (True, "&&"), (False, "ls"), (False, "b"), (True, ";")], True)
    assert _shell.words("find a -exec rm {} \\;")[0][-2:] == [(False, ";"), (True, ";")]
    assert _shell.words("echo 'oops") == ([], False)


# ---------------------------------------------------------------- a command behind wrappers, or inside a quoted string


@pytest.mark.parametrize("command", [
    "find /x -type f -exec sudo -u me rm {} +",
    "find /x -type f -exec timeout -s KILL 10 rm {} +",
    "find /x -type f -exec env -u LD_PRELOAD rm {} +",
    "find /x -type f -exec taskset -c 0-3 rm {} +",
    "find /x -type f -exec sh -c 'rm \"$1\"' _ {} \\;",
    "find /x -type f -exec bash -c 'echo \"$1\"; rm \"$1\"' _ {} \\;",
    "find -- /x -type f -delete",
    "find -L -- /x -type f -exec rm {} +",
    "find /x -type f -exec cp {} /tmp/out/ \\; -exec rm {} \\;",
])
def test_a_deleting_find_behind_wrappers_and_after_a_double_dash(command):
    (seg,) = _shell.segments(command)
    assert _shell.find_action(seg) == "delete"
    assert _shell.find_mutation_targets(seg) == ["/x"]


@pytest.mark.parametrize("command", [
    "find /x -type f -exec grep -l rm {} +",
    "find /x -type f -exec cp {} /tmp/out/ \\;",
    "find /x -type f -exec sh -c 'wc -l \"$1\"' _ {} \\;",
    "find /x -type f -exec sudo -u me cat {} +",
    "find /x -type f -exec cat {} \\; -name rm",        # the command ends at its own ;
])
def test_a_find_that_only_reads_behind_the_same_wrappers(command):
    (seg,) = _shell.segments(command)
    assert _shell.find_action(seg) == ""


@pytest.mark.parametrize("command, name", [
    ("ls /x | xargs sudo -u me nice -n 19 rm", "rm"),
    ("ls /x | xargs timeout 10s rm -f", "rm"),
    ("ls /x | parallel 'echo {}; rm {}'", "rm"),
    ("ls /x | parallel \"echo removing {} && rm {}\"", "rm"),
    ("ls /x | parallel 'cd {//} && rm {/}'", "rm"),
    ("ls /x | xargs -I{} sh -c 'rm \"$1\"' _ {}", "rm"),
    ("ls /x | parallel 'echo {}; wc -l {}'", ""),
    ("ls /x | xargs sh -c 'wc -l \"$1\"' _", ""),
    ("ls /x | xargs grep -n rm", ""),
    ("ls /x | xargs sudo -u me grep -n rm", ""),
    # directly after an option, a word that names a reader may be its value
    ("ls /x | xargs sudo -u test rm", "rm"),
])
def test_the_command_xargs_runs_behind_wrappers_or_in_a_quoted_string(command, name):
    assert _shell.fed_command(_last(command), {"rm", "mv"})[0] == name


@pytest.mark.parametrize("flags", ["-pi", "-0pi", "-0777pi", "-p0i", "-0pi.bak", "-i -pe"])
def test_perl_in_place_with_a_record_separator(flags):
    (seg,) = _shell.segments(f"perl {flags} 's/a/b/' /x/a.txt")
    assert _shell.in_place_targets(seg) == ["s/a/b/", "/x/a.txt"]


def test_perl_that_only_prints_is_not_an_in_place_edit():
    (seg,) = _shell.segments("perl -0ne 'print' /x/a.txt")
    assert not _shell.edits_in_place(seg)


def test_copy_destinations():
    assert _shell.copy_destinations(["-a", "/a", "/b"]) == ["/b"]
    assert _shell.copy_destinations(["{}", "/b/", ";"]) == [";", "/b/"]        # run by a find -exec
    assert _shell.copy_destinations(["{}", "/b/", ";", "-print"]) == [";", "/b/"]
    assert _shell.copy_destinations(["-v"]) == []


def test_mv_sources_end_at_the_semicolon_of_a_find_exec():
    assert _shell.mv_sources(["{}", "/b/", ";"]) == ["{}"]
    assert _shell.mv_sources(["-t", "/b/", "{}", "+"]) == ["{}", "+"]


# ---------------------------------------------------------------- how a target relates to a folder


@pytest.mark.parametrize("target, how", [
    ("/data/lab/immutable", "inside"),
    ("/data/lab/immutable/", "inside"),
    ("/data/lab/immutable/p/a.txt", "inside"),
    ("/data/lab/modifiable/../immutable/p", "inside"),
    ("/data/lab//immutable/p", "inside"),
    ("/data/lab/*", "inside"),
    ("/data/lab/imm*", "inside"),
    ("/data/lab/imm*/p/a.txt", "inside"),
    ("/data/*/immutable/p", "inside"),
    ("/data/lab/?mmutable", "inside"),
    ("/data/lab", "holds"),
    ("/data/lab/", "holds"),
    ("/data", "holds"),
    ("/", "holds"),
    ("/data/*", "holds"),
    ("/data/lab/immutable/..", "holds"),
    ("/data/lab/modifiable", ""),
    ("/data/lab/modifiable/*", ""),
    ("/data/lab/mod*", ""),
    ("/data/lab/immutable_old", ""),
    ("/data/laboratory", ""),
    ("/elsewhere", ""),
    ("immutable", ""),                        # a relative path is not resolved
    ("*", ""),
    ("./data/lab", ""),
    ("", ""),
    # wildcards the shell knows and Python's file matching does not
    ("/data/lab/[^m]*", "inside"),
    ("/data/lab/[!m]*", "inside"),
    ("/data/lab/[^i]*", ""),
    ("/data/lab/[[:alpha:]]*", "inside"),
    ("/data/**/x.csv", "inside"),              # with globstar on, ** is folders to any depth
    ("/data/lab/**", "inside"),
    ("/elsewhere/**", ""),
])
def test_reach(target, how):
    assert _shell.reach(target, "/data/lab/immutable") == how


def test_reach_a_folder_whose_own_name_has_a_bracket():
    assert _shell.reach("/data/lab[1]/immutable/p", "/data/lab[1]/immutable") == "inside"
    assert _shell.reach("/data/lab[1]", "/data/lab[1]/immutable") == "holds"


# ---------------------------------------------------------------- a group inside a group


@pytest.mark.parametrize("command", [
    "for a in 1; do for b in 1; do find /x/p; done; done | xargs rm",
    "if true; then if true; then find /x/p; fi; fi | xargs rm",
    "if true; then for b in 1; do find /x/p; done; fi | xargs rm",
    "if false; then :; else if true; then find /x/p; fi; fi | xargs rm",
    "{ { find /x/p; }; } | xargs rm",
    "for a in 1; do while true; do { find /x/p; }; break; done; done | xargs rm",
])
def test_a_group_inside_a_group_still_feeds_the_pipe(command):
    """The closing word of the inner group must not end the outer one, or
    the folder is forgotten at the next semicolon."""
    assert "/x/p" in _shell.piped_roots(_last(command))


def test_a_group_inside_a_group_does_not_feed_what_follows_it():
    command = "for a in 1; do for b in 1; do find /x/p; done; done; ls /y | xargs rm"
    assert _shell.piped_words(_last(command)) == ["/y"]


# ---------------------------------------------------------------- which option asks for an in-place edit


@pytest.mark.parametrize("command", [
    "perl -pi -e s/a/b/ /x/a.txt",
    "perl -lpi -e s/a/b/ /x/a.txt",
    "perl -0x1FFpi -e s/a/b/ /x/a.txt",
    "perl -pie s/a/b/ /x/a.txt",                # -i with the extension "e"
    "perl -MFoo -pi -e s/a/b/ /x/a.txt",
    "perl -ni.bak -e print /x/a.txt",
    "sed -i s/a/b/ /x/a.txt",
    "sed -ni /a/p /x/a.txt",
    "sed -Ei s/a/b/ /x/a.txt",
    "sed -i.bak s/a/b/ /x/a.txt",
    "sed --in-place=.bak s/a/b/ /x/a.txt",
    "sed -e s/a/b/ -i /x/a.txt",
    "ruby -pi -e 'gsub(/a/, \"b\")' /x/a.txt",
])
def test_options_that_ask_for_an_in_place_edit(command):
    (seg,) = _shell.segments(command)
    assert _shell.edits_in_place(seg)


@pytest.mark.parametrize("command", [
    "perl -Mbigint -ne print /x/a.txt",         # the i belongs to the module's name
    "perl -MList::Util=sum -lane print /x/a.txt",
    "perl -Ilib -ne print /x/a.txt",
    "perl -F: -lane print /x/a.txt",
    "perl -e 'print 1' /x/a.txt",
    "perl -eprint /x/a.txt",
    "sed -n 1,5p /x/a.txt",
    "sed -finit.sed /x/a.txt",
    "sed -es/i/j/ /x/a.txt",
    "ruby -rirb -ne print /x/a.txt",
])
def test_an_i_in_the_value_of_another_option_is_not_an_in_place_edit(command):
    (seg,) = _shell.segments(command)
    assert not _shell.edits_in_place(seg)


# ---------------------------------------------------------------- where xargs -I puts the word


@pytest.mark.parametrize("command, targets", [
    # the word stands as a path of its own
    ("echo /x/p | xargs -I{} rm {}", [("/x/p", False)]),
    ("echo /x/p | xargs -I {} rm -- {}", [("/x/p", False)]),
    ("echo /x/p | xargs -I % rm %", [("/x/p", False)]),
    ("echo /x/p | xargs -i rm {}", [("/x/p", False)]),
    ("echo /x/p | xargs --replace=@ rm @", [("/x/p", False)]),
    ("echo /x/p | xargs -I{} rm {}.bak", [("/x/p", False)]),
    ("echo /x/p | xargs -I{} rm /{}", [("/x/p", False)]),
    ("echo /x/p | xargs -I{} dd if=/dev/zero of={}", [("/x/p", False)]),
    ("echo /x/p | xargs -I{} sh -c 'rm \"{}\"'", [("/x/p", False)]),
    ("echo /x/p | parallel rm {}", [("/x/p", False)]),
    ("echo /x/p | parallel rm", [("/x/p", False)]),             # no braces: added to the end
    ("echo /x/p | parallel 'gzip {} && rm {}'", [("/x/p", False)]),
    ("echo /x/p | parallel 'cd {//} && rm {/}'", [("/x/p", False)]),
    ("echo /x/p | parallel -I@ rm @", [("/x/p", False)]),
    # the command builds another path around the word: that path, the word as *
    ("echo /x/p | xargs -I{} rm -rf /tmp/work/{}", [("/tmp/work/*", True)]),
    ("echo /x/p | xargs -I{} rm /tmp/in/{}.bam", [("/tmp/in/*.bam", False)]),
    ("echo /x/p | xargs -I{} sh -c 'rm -f \"/tmp/work/{}\"'", [("/tmp/work/*", False)]),
    ("echo /x/p | parallel rm /tmp/work/{/}", [("/tmp/work/*", False)]),
    ("echo /x/p | xargs -I{} dd if=/dev/zero of=/tmp/out/{}", [("/tmp/out/*", False)]),
    # both at once
    ("echo /x/p | xargs -I{} mv {} /tmp/out/{}", [("/x/p", True), ("/tmp/out/*", True)]),
])
def test_where_a_replacement_text_puts_the_piped_word(command, targets):
    assert _shell.fed(_last(command), {"rm", "mv", "dd"}).targets == targets


@pytest.mark.parametrize("command", [
    "echo /x/p | xargs -I{} rm -f /tmp/copy.txt",       # the replacement text is never used
    "echo /x/p | xargs -I{} dd if={} of=/dev/null",     # the word is only read
])
def test_a_piped_word_the_command_does_not_act_on(command):
    assert _shell.fed(_last(command), {"rm", "mv", "dd"}) is None


# ---------------------------------------------------------------- found by the security review


@pytest.mark.parametrize("space", ["\u00a0", "\u202f", "\x0b", "\x0c", "\u3000"])
def test_a_space_the_shell_does_not_split_at_stays_inside_its_word(space):
    """A no-break space is an ordinary paste error. The shell reads
    ``gzip<nbsp>-9`` as one word, so there is no command line inside it to
    look into; looking anyway never ended."""
    assert _shell.fed_command(_last(f"ls /x | xargs gzip{space}-9"), {"rm"}) == ("", [])
    (seg,) = _shell.segments(f"find /x -exec gzip{space}-9 {{}} \\;")
    assert _shell.find_action(seg) == ""


def test_a_quote_in_a_here_document_may_close_on_a_later_line():
    """Fed to a shell, the text of a here-document is commands, and a quote
    in it runs over lines as anywhere else."""
    command = "bash <<'EOF'\nrm -f /x/a.csv && echo \"done\nnow\"\nEOF\nls /y"
    found, complete = _shell.read(command)
    assert complete
    assert [list(seg) for pipeline in found for seg in pipeline] == [
        ["bash", "<<", "EOF"], ["rm", "-f", "/x/a.csv"], ["echo", "done\nnow"], ["ls", "/y"]]


def test_a_quote_in_a_here_document_does_not_reach_past_its_end_word():
    command = "cat > /tmp/n.txt <<EOF\nit's here\nEOF\nrm /x/a.csv\necho 'done'"
    assert ["rm", "/x/a.csv"] in _all(command)


def test_a_here_document_inside_a_here_document():
    command = "bash <<OUTER\ncat > /tmp/n.txt <<INNER\nit's text\nINNER\nrm /x/a.csv\nOUTER\nrm /x/b.csv"
    assert ["rm", "/x/a.csv"] in _all(command) and ["rm", "/x/b.csv"] in _all(command)


@pytest.mark.parametrize("first", ["x=$((1<<2))", "(( m = 1 << 3 ))", "let n=1<<3", "echo $(( 1<<4 )) > /tmp/n"])
def test_an_arithmetic_shift_is_not_a_here_document(first):
    found, complete = _shell.read(first + "\nrm -f /x/a.csv && git commit -m \"one\ntwo\"")
    assert complete
    assert ["rm", "-f", "/x/a.csv"] in [list(seg) for pipeline in found for seg in pipeline]


def test_a_here_document_on_a_line_that_also_shifts():
    command = "x=$((1<<2)); cat > /tmp/n.txt <<EOF\ndon't worry\nEOF\nrm /x/a.csv"
    assert ["rm", "/x/a.csv"] in _all(command)


def test_many_continued_lines_before_a_quote_that_never_closes_are_read_once():
    import time
    started = time.perf_counter()
    found, complete = _shell.read("echo \\\n" * 5000 + "'\nrm /x/a.csv")
    assert time.perf_counter() - started < 3      # read from every line it took far longer
    assert not complete
    assert [list(seg) for pipeline in found for seg in pipeline] == [["rm", "/x/a.csv"]]


def test_many_here_documents_with_no_end_word():
    found, complete = _shell.read("cat <<A\n" * 3000 + "rm /x/a.csv")
    assert complete and ["rm", "/x/a.csv"] in [list(seg) for pipeline in found for seg in pipeline]


@pytest.mark.parametrize("command, action, roots", [
    # a find that another find runs
    ("find /a -exec ls {} \\; -exec find /x/p -delete \\;", "delete", ["/x/p"]),
    ("find /a -maxdepth 0 -exec find /x/p -type f -delete \\;", "delete", ["/x/p"]),
    ("find /x/p -type d -exec find {} -name '*.tmp' -delete \\;", "delete", ["/x/p"]),
    ("find /a -exec sudo find /x/p -exec rm {} + \\;", "delete", ["/x/p"]),
    ("find /a -delete -exec find /x/p -delete \\;", "delete", ["/a", "/x/p"]),
    # the outer find's own -delete, written after an -exec
    ("find /x/p -exec echo {} \\; -delete", "delete", ["/x/p"]),
    # a -delete between -exec and its ; belongs to the command run there
    ("find /a -exec find /x/p -type f \\;", "", []),
    ("find /a -exec echo -delete \\;", "", []),
    ("find /a -exec grep -l find {} \\;", "", []),
])
def test_every_find_of_a_command_is_judged(command, action, roots):
    (seg,) = _shell.segments(command)
    assert (_shell.find_action(seg), _shell.find_mutation_targets(seg)) == (action, roots)


def test_a_find_nested_too_deep_to_follow_does_not_fail():
    (seg,) = _shell.segments("find /a " + "-exec find /a " * 600 + "-delete")
    assert _shell.find_action(seg) in ("", "delete")


@pytest.mark.parametrize("command, text", [
    ("ls | xargs -I{} rm {}", "{}"),
    ("ls | xargs -I % rm %", "%"),
    ("ls | xargs -i rm {}", "{}"),
    ("ls | xargs --replace=@ rm @", "@"),
    ("ls | parallel rm {.}.tmp", "{.}"),
    ("ls | parallel -I@ rm @", "@"),
])
def test_replacement_text(command, text):
    assert _shell.replacement_text(_last(command)).match(text)


@pytest.mark.parametrize("command", ["ls | xargs rm", "ls | xargs -n 1 rm", "rm {}"])
def test_no_replacement_text(command):
    assert _shell.replacement_text(_last(command)) is None


@pytest.mark.parametrize("command", [
    "ruby -Wpi -e x /x/a.txt",              # -W takes a digit at most
    "ruby -W0pi -e x /x/a.txt",
    "ruby -Kupi -e x /x/a.txt",             # -K takes one letter
    "ruby -Kei -e x /x/a.txt",
    "ruby -wKni.bak -e x /x/a.txt",
    "perl -dpi -e s/a/b/ /x/a.txt",         # -d takes nothing unless a colon follows
])
def test_an_option_letter_that_takes_one_character_does_not_hide_the_i(command):
    (seg,) = _shell.segments(command)
    assert _shell.edits_in_place(seg)


@pytest.mark.parametrize("command", [
    "ruby -W:no-deprecated -ne print /x/a.txt",
    "ruby -Ku -ne print /x/a.txt",
    "perl -d:Trace -ne print /x/a.txt",
])
def test_the_same_letters_without_an_i(command):
    (seg,) = _shell.segments(command)
    assert not _shell.edits_in_place(seg)


@pytest.mark.parametrize("command", [
    "echo /x/p | xargs -I{} -n 2 rm",
    "echo /x/p | xargs -I{} -n2 rm",
    "echo /x/p | xargs -I{} --max-args=2 rm",
    "echo /x/p | xargs -I{} -L 2 rm",
    "echo /x/p | xargs -I{} -L1 rm",
    "echo /x/p | xargs -I{} -l rm",
    "echo /x/p | xargs -I{} --max-lines rm",            # no value unless written --max-lines=2
    "echo /x/p | xargs -I{} -n 2 rm /tmp/work/{}",      # {} is plain text here; the words follow it
])
def test_a_later_n_or_L_switches_the_replacement_of_xargs_off(command):
    """GNU xargs takes the last of -I, -L and -n, so the piped words are
    added to the end of the command and are its targets."""
    assert _shell.replacement_text(_last(command)) is None
    assert ("/x/p", False) in _shell.fed(_last(command), {"rm"}).targets


@pytest.mark.parametrize("command", [
    "echo /x/p | xargs -n 2 -I{} rm /tmp/work/{}",      # -I comes last and wins
    "echo /x/p | xargs -I{} -n 1 rm /tmp/work/{}",      # -n 1 leaves -I as it is
    "echo /x/p | xargs -I{} -n1 rm /tmp/work/{}",
    "echo /x/p | parallel -n 2 rm /tmp/work/{}",        # parallel has no such rule
])
def test_the_replacement_stays_on(command):
    assert _shell.fed(_last(command), {"rm"}).targets == [("/tmp/work/*", False)]


@pytest.mark.parametrize("command, roots", [
    # an inner find with a relative folder, none, or one built on {} acts on what the outer one searches
    ("find /x/p -type d -execdir find . -name '*.csv' -delete \\;", ["/x/p", "."]),
    ("find /x/p -type d -execdir find -name '*.csv' -delete \\;", ["/x/p"]),
    ("find /x/p -type d -exec find {}/ -name '*.csv' -delete \\;", ["/x/p"]),
    ("find /x/p -type d -exec find {}/sub -delete \\;", ["/x/p"]),
    ("find /x/p -type d -exec find . -name x -exec rm {} \\; \\;", ["/x/p", "."]),
    ("find /x/p /x/q -type d -exec find {} sub -delete \\;", ["/x/p", "/x/q", "sub"]),
    # an inner find with a folder of its own does not touch the outer one's
    ("find /a -type d -exec find /x/p -delete \\;", ["/x/p"]),
])
def test_an_inner_find_with_no_folder_of_its_own(command, roots):
    (seg,) = _shell.segments(command)
    assert (_shell.find_action(seg), _shell.find_mutation_targets(seg)) == ("delete", roots)


@pytest.mark.parametrize("command, place, folders", [
    ("find /x -name a", 1, ["/x"]),
    ("find -name a", 1, []),
    ("sudo find -L -name a", 3, []),
    ("find -L /x /y -delete", 2, ["/x", "/y"]),
])
def test_find_folders(command, place, folders):
    (seg,) = _shell.segments(command)
    assert _shell.find_folders(seg) == (place, folders)


def test_find_folders_without_a_find():
    (seg,) = _shell.segments("ls /x")
    assert _shell.find_folders(seg) is None


def test_many_shifts_on_one_line_are_read_quickly():
    import time
    started = time.perf_counter()
    _shell.read("a<<b " * 5000)
    assert time.perf_counter() - started < 3


@pytest.mark.parametrize("command, runs", [
    ("find /a -exec cp {} /x/p \\;", [("cp", ["{}", "/x/p"])]),
    ("find /a -type f -exec cp -p {} /x/p +", [("cp", ["-p", "{}", "/x/p"])]),
    ("find /a -exec cp {} /x/p \\; -o -execdir mv {} /x/q \\;", [("cp", ["{}", "/x/p"]), ("mv", ["{}", "/x/q"])]),
    ("find /a -exec sudo cp {} /x/p \\;", [("cp", ["{}", "/x/p"])]),
    ("find /a -exec find {} -exec cp /b {} \\; \\;", [("cp", ["/b", "{}"])]),
    ("find /a -exec cp {} /x/p", [("cp", ["{}", "/x/p"])]),              # no ; yet
    ("find /a -exec ls {} \\;", []),
    ("find /a -name cp", []),
    ("ls /a", []),
])
def test_find_runs(command, runs):
    (seg,) = _shell.segments(command)
    assert _shell.find_runs(seg, {"cp", "mv"}) == runs


@pytest.mark.parametrize("command, beside, expected", [
    # a copy that a find runs onto what it found
    ("find /x/p -type f -exec cp /a {} \\;", False, [("/x/p", True)]),
    ("find /x/p /x/q -exec install -m 644 /a {} \\;", False, [("/x/p", True), ("/x/q", True)]),
    ("find /x/p -exec rsync -t /a {} \\;", False, [("/x/p", True)]),          # rsync's -t keeps times
    ("find /x/p -exec sudo cp /a {} +", False, [("/x/p", True)]),
    # a copy that names where it writes
    ("find /x/p -exec cp {} /out/ \\;", True, []),
    ("find /x/p -exec cp -t /out {} +", True, []),
    ("find /x/p -exec cp -vt /out {} +", True, []),
    ("find /x/p -exec cp --target-directory=/out {} +", True, []),
    ("find /x/p -exec ls {} \\;", True, []),
    # a new file next to each: counted only when asked for
    ("find /x/p -exec cp {} {}.bak \\;", False, []),
    ("find /x/p -exec cp {} {}.bak \\;", True, [("/x/p", True)]),
    # a copy that xargs or parallel runs onto each word of the pipe
    ("echo /x/f | xargs -I{} cp /a {}", False, [("/x/f", False)]),
    ("find /x/p | xargs -I % cp /a %", False, [("/x/p", True)]),
    ("find /x/p | parallel cp /a {}", False, [("/x/p", True)]),
    ("find /x/p | xargs -I{} sh -c 'cp /a {}'", False, [("/x/p", True)]),
    ("find /x/p | xargs -I{} cp {} {}.bak", True, [("/x/p", True)]),
    ("find /x/p | xargs -I{} cp {} {}.bak", False, []),
    ("find /x/p | xargs -I{} cp {} /out/", True, []),
    ("find /x/p | xargs -I{} cp -t /out {}", True, []),
    ("find /x/p | xargs cp -t /out", True, []),
    ("find /x/p | xargs wc -l", True, []),
])
def test_copied_onto(command, beside, expected):
    assert _shell.copied_onto(_last(command), {"cp", "rsync", "install"}, beside=beside) == expected


@pytest.mark.parametrize("command, expected", [
    ("find /x/p | xargs -I{} cp /a {} 2>/dev/null", [("/x/p", True)]),
    ("find /x/p | xargs -I{} cp /a {} > /tmp/log", [("/x/p", True)]),
    ("find /x/p | xargs -I{} cp /a {} >>/tmp/log 2>&1", [("/x/p", True)]),
    ("find /x/p -exec cp /a {} \\; 2>/dev/null", [("/x/p", True)]),
    ("find /x/p | xargs -I{} cp {} /out/ 2>/dev/null", []),
    ("find /x/p | xargs -I{} cp {} /out/ > {}", []),          # a redirect is no destination of the copy
])
def test_copied_onto_passes_over_redirects(command, expected):
    assert _shell.copied_onto(_last(command), {"cp", "rsync", "install"}) == expected


@pytest.mark.parametrize("args, kept", [
    (["a", "b", "2", ">", "/dev/null"], ["a", "b"]),
    (["a", "b", ">>", "log", "2", ">&", "1"], ["a", "b"]),
    (["a", "<", "in", "b", "&>", "x"], ["a", "b"]),
    (["a", "2", "b"], ["a", "2", "b"]),
    ([">", "out"], []),
    ([], []),
])
def test_without_redirects(args, kept):
    assert _shell._without_redirects(args) == kept


# ------------------------------------------- files written without a command


@pytest.mark.parametrize("command, wanted", [
    ("echo x > /p", [(">", "/p")]),
    ("echo x >/p", [(">", "/p")]),                       # no space
    ("echo x >>/p", [(">>", "/p")]),
    ("ls 2>/p", [(">", "/p")]),                          # the stream's number is a word of its own
    ("ls 2>>/p|cat", [(">>", "/p")]),
    ("echo x >'/p q'", [(">", "/p q")]),                 # quoted, with a space in the name
    ('echo x >"/p"', [(">", "/p")]),
    ("echo x > /p; next", [(">", "/p")]),                # something written against the name
    ("echo x >/p;next", [(">", "/p")]),
    ("echo x > /p&& next", [(">", "/p")]),
    ("(echo x > /p)", [(">", "/p")]),
    ("echo a;>/p", [(">", "/p")]),                       # an operator written against the >
    ("echo x >| /p", [(">|", "/p")]),
    ("echo x &>/p", [("&>", "/p")]),
    ("echo x &>>/p", [("&>>", "/p")]),
    ("echo x >& /p", [(">&", "/p")]),
    ("exec 3<> /p", [("<>", "/p")]),
    ("echo x 2>&1 >/p", [(">", "/p")]),
    ("a > /p; b >> /q", [(">", "/p"), (">>", "/q")]),
    ("cat >/p<<'EOF'\nx\nEOF", [(">", "/p")]),
])
def test_redirect_targets_are_read_however_they_are_written(command, wanted):
    assert _shell.redirect_targets(command) == wanted


@pytest.mark.parametrize("command", [
    "grep -c '>' /p",               # a quoted > is text
    'grep ">" /p',
    "echo x \\> /p",                # so is an escaped one
    "echo x >&2", "echo x 2>&1", "exec 3>&-",            # a stream copied or closed opens no file
    "cat < /p", "wc -l <<< /p",     # reading
    "diff <(sort /p) <(sort /q)", "tee >(gzip -c) | wc",   # process substitution: no file follows
    "echo x >", "echo x > ;", "",   # nothing after it
    "echo 'x > /p'",                # inside a quoted sentence
])
def test_what_is_not_a_redirect_to_a_file(command):
    assert _shell.redirect_targets(command) == []


def test_redirect_targets_leave_out_a_line_that_cannot_be_read():
    assert _shell.redirect_targets("echo 'never closed > /p\necho x >/q") == [(">", "/q")]


@pytest.mark.parametrize("seg, wanted", [
    (["tee", "/p"], [("tee", "/p")]),
    (["tee", "/p", "/q"], [("tee", "/p"), ("tee", "/q")]),
    (["tee", "-a", "/p"], [("tee -a", "/p")]),
    (["tee", "--append", "/p"], [("tee -a", "/p")]),
    (["tee", "-ia", "/p"], [("tee -a", "/p")]),
    (["tee", "-i", "/p"], [("tee", "/p")]),
    (["tee", "--output-error=warn", "/p"], [("tee", "/p")]),
    (["sudo", "tee", "/p"], [("tee", "/p")]),
    (["sudo", "-u", "lab", "tee", "/p"], [("tee", "/p")]),
    (["nice", "-n", "19", "tee", "/p"], [("tee", "/p")]),
    (["/usr/bin/tee", "/p"], [("tee", "/p")]),
    (["tee", "/p", ">", "/dev/null"], [("tee", "/p")]),         # its own output sent elsewhere
    (["tee", "/p", "2", ">", "/dev/null"], [("tee", "/p")]),
    (["tee", "--", "-a"], [("tee", "-a")]),                     # a file named -a
    (["env", "A=b", "tee", "/p"], [("tee", "/p")]),
    (["xargs", "tee", "/p"], [("tee", "/p")]),
    (["xargs", "-n", "1", "tee", "-a", "/p"], [("tee -a", "/p")]),
    (["coproc", "tee", "/p"], [("tee", "/p")]),
    (["echo", "x", ">", ">(", "tee", "/p"], [("tee", "/p")]),              # > >(tee /p)
    (["cmd", "2", ">", ">(", "tee", "/p", ">&", "2"], [("tee", "/p")]),    # 2> >(tee /p >&2)
    (["echo", "(", "tee", "/p"], [("tee", "/p")]),
    (["tee", ">(", "grep", "-c", "x", "/p"], []),                          # tee >(grep -c x /p): /p is read
    (["tee", "/q", ">(", "grep", "x", "/p"], [("tee", "/q")]),
    (["tee", ">(", "tee", "/p"], [("tee", "/p")]),                         # the inner tee writes /p
    (["tee", "/q", ">(", "tee", "-a", "/p"], [("tee", "/q"), ("tee -a", "/p")]),
    (["tee", ">(", "sudo", "tee", "/p"], [("tee", "/p")]),                 # behind a wrapper inside the bracket
    (["echo", "x", ">", ">(", "sudo", "-u", "lab", "tee", "-a", "/p"], [("tee -a", "/p")]),
    (["tee", ">(", "grep", "tee", "/p"], []),                              # an argument of grep, bracket or not
    # Recorded, and named in the rule: the reader drops the closing bracket,
    # so a file after it (tee >(wc -l) /p) cannot be told from wc's own.
    (["tee", ">(", "wc", "-l", "/p"], []),
    (["timeout", "5", "tee", "/p"], [("tee", "/p")]),
    (["tee"], []), (["cat", "tee"], []), (["echo", "tee", "/p"], []), ([], []),
    (["grep", "tee", "/p"], []), (["grep", "-c", "tee", "/p"], []), (["man", "tee"], []),
])
def test_tee_targets(seg, wanted):
    assert _shell.tee_targets(seg) == wanted


def test_written_files_joins_redirects_and_tees():
    assert _shell.written_files("echo x | sudo tee -a /p /q; echo y >/r") == [
        (">", "/r"), ("tee -a", "/p"), ("tee -a", "/q")]


# --------------------------------------------- a command handed to a shell


@pytest.mark.parametrize("command, wanted", [
    ("bash -c 'del /p'", ["del /p"]),
    ('sh -c "del /p"', ["del /p"]),
    ("zsh -c 'del /p'", ["del /p"]), ("dash -c 'del /p'", ["del /p"]), ("ksh -c 'del /p'", ["del /p"]),
    ("/bin/bash -c 'del /p'", ["del /p"]),
    ("bash -lc 'del /p'", ["del /p"]), ("bash -ec 'del /p'", ["del /p"]), ("bash -cx 'del /p'", ["del /p"]),
    ("bash -l -c 'del /p'", ["del /p"]),
    ("bash -c -x 'del /p'", ["del /p"]),                 # options may follow the -c
    ("bash -o pipefail -c 'del /p'", ["del /p"]),        # an option that takes a value
    ("bash -euo pipefail -c 'del /p'", ["del /p"]),      # the same, at the end of a run of options
    ("bash -eo pipefail -c 'del /p'", ["del /p"]),
    ("bash -co pipefail 'del /p'", ["del /p"]),          # the run holds the c as well
    ("bash +o history -c 'del /p'", ["del /p"]),
    ("bash -O extglob -c 'del /p'", ["del /p"]),
    ("su lab -c 'del /p'", ["del /p"]),                  # no shell, but runs the text in one
    ("su - lab -c 'del /p'", ["del /p"]),
    ("su -c 'del /p' lab", ["del /p"]),
    ("sudo su -c 'del /p'", ["del /p"]),
    ("su --command='del /p'", ["del /p"]),
    ("su --command 'del /p' lab", ["del /p"]),
    ("runuser -u lab -c 'del /p'", ["del /p"]),
    ("flock /tmp/x.lock -c 'del /p'", ["del /p"]),
    ("script -q -c 'del /p' /dev/null", ["del /p"]),
    ("bash -c $'del /p'", ["del /p"]),                   # $'...': the reader leaves a $ in front; it is taken off
    ('bash -c "$TOOL --in /p > /q"', ["TOOL --in /p > /q"]),   # a variable first: the same, and nothing is lost
    ('bash -c "${TOOL} /p"', ["${TOOL} /p"]), ('bash -c "$(which del) /p"', ["$(which del) /p"]),
    ('bash -c "$CMD"', ["$CMD"]),                        # a variable: handed over, and says nothing
    ("bash --rcfile /x -c 'del /p'", ["del /p"]),
    ("bash -c 'del /p' name arg", ["del /p"]),           # what follows the text is its arguments
    ("bash -c 'del /p' 2>/dev/null", ["del /p"]),
    ("bash 2>/dev/null -c 'del /p'", ["del /p"]),
    ("sudo bash -c 'del /p'", ["del /p"]),
    ("sudo -u lab nice -n 19 bash -c 'del /p'", ["del /p"]),
    ("timeout 5 bash -c 'del /p'", ["del /p"]),
    ("find . -name x -exec sh -c 'del \"$1\"' _ {} \\;", ['del "$1"']),
    ("ls | xargs -I{} sh -c 'del {}'", ["del {}"]),
    ("a && bash -c 'del /p'; b", ["del /p"]),
    ("bash -c 'cd /t && del /p'", ["cd /t && del /p"]),
    ("eval 'del /p'", ["del /p"]),
    ("eval del /p", ["del /p"]),                         # eval joins its words
    ("eval 'del /p' 2>/dev/null", ["del /p"]),
    ("sudo eval 'del /p'", ["del /p"]),
    ("bash <<< 'del /p'", ["del /p"]),
    ("sudo sh <<< 'del /p'", ["del /p"]),
    ("echo 'del /p' | bash", ["del /p"]),
    ("printf '%s\\n' 'del /p' | sudo sh", ["del /p"]),
    ("echo 'del /p' | bash -s", ["del /p"]),
    ("echo 'del /p' | bash -", ["del /p"]),              # - and /dev/stdin name the pipe, not a script
    ("echo 'del /p' | bash /dev/stdin", ["del /p"]),
    ("echo 'del /p' | sudo bash -", ["del /p"]),
    ("ash -c 'del /p'", ["del /p"]), ("mksh -c 'del /p'", ["del /p"]), ("fish -c 'del /p'", ["del /p"]),
    ("csh -c 'del /p'", ["del /p"]), ("tcsh -c 'del /p'", ["del /p"]),
])
def test_a_command_handed_to_a_shell_is_found(command, wanted):
    assert _shell.inner_commands(command) == wanted


def test_a_shell_in_a_shell_is_followed():
    assert _shell.inner_commands("bash -c \"sh -c 'del /p'\"") == ["sh -c 'del /p'", "del /p"]
    assert _shell.inner_commands("bash -c \"eval 'del /p'\"") == ["eval 'del /p'", "del /p"]


@pytest.mark.parametrize("command", [
    "bash script.sh", "bash script.sh -c 'not a command text'",     # a script file, and its arguments
    "bash", "bash -l", "bash -c", "bash -x script.sh",
    "cat script.sh | bash",                              # the pipe hands over a file's text, not known here
    "ls | bash",
    "grep -c bash file", "man bash", "which sh",         # a shell named, not run
    "evaluate 'del /p'", "./eval.sh 'del /p'",
    "python -c 'del /p'",                                # another language: not a shell's text
    "su lab", "su - lab", "flock /tmp/x.lock del /p", "script out.txt",     # no -c, no text
    "bash -euo pipefail script.sh",
    "",
])
def test_what_hands_nothing_to_a_shell(command):
    assert _shell.inner_commands(command) == []


def test_inner_commands_stop_at_a_fixed_depth_and_number():
    # eval joins its words, so a chain of them nests without any quoting.
    assert _shell.inner_commands("eval eval eval del /p") == ["eval eval del /p", "eval del /p", "del /p"]
    found = _shell.inner_commands("eval " * 40 + "del /p")
    assert len(found) == 8 and "del /p" not in found              # too deep to follow: the rule covers it
    many = "; ".join(f"bash -c 'del /p{i}'" for i in range(200))
    assert len(_shell.inner_commands(many)) == 64


@pytest.mark.parametrize("command", [None, 0, 7, [], {}, ["bash", "-c", "del /p"], b"bash -c 'del /p'", "", "   "])
def test_a_command_that_is_no_text_hands_nothing_over_and_does_not_raise(command):
    assert _shell.inner_commands_read(command) == ([], True)
    assert _shell.inner_commands(command) == []
    assert _shell.written_files(command) == [] and _shell.redirect_targets(command) == []


def test_a_text_is_counted_once_toward_the_limit():
    """Sixty-four texts means sixty-four ``bash -c`` lines, whether or not a
    text opens with a variable."""
    lines = "; ".join(f'bash -c "$TOOL summarise.py /p {i}"' for i in range(64))
    assert _shell.inner_commands_read(lines)[1] is True
    assert len(_shell.inner_commands(lines)) == 64


def test_a_text_is_looked_through_for_a_server_only_when_it_names_one():
    roots = {"biodatsci": "/srv/lab_data", "lab@biodatsci.example.org": "/srv/lab_data"}
    assert _shell.may_name("ssh BioDatSci 'ls /srv'", roots)
    assert _shell.may_name("rsync a.csv biodatsci:/srv/lab_data/x/", roots)
    assert not _shell.may_name("echo 3 >/tmp/f3", roots)
    assert not _shell.may_name("ssh otherhost 'ls'", roots)
    assert not _shell.may_name("ssh biodatsci ls", {}) and not _shell.may_name("", roots)
    # A shell takes quotes and backslashes out of a word; so does this.
    for spelled in ("ssh bio''datsci ls", 'ssh bio""datsci ls', "ssh bio\\datsci ls", "ssh 'bio'dat\"sci\" ls",
                    "ssh bio\\\ndatsci ls", "scp a.csv 'biodatsci':/srv/x"):
        assert _shell.may_name(spelled, roots), spelled


def test_one_reading_of_a_command_is_kept_and_not_shared():
    first = _shell.inner_commands("bash -c 'del /p'")
    first.append("changed by the caller")
    assert _shell.inner_commands("bash -c 'del /p'") == ["del /p"]


def test_reaching_a_limit_is_reported():
    """A guard refuses a command that names its place when a limit was
    reached, so padding a command past a limit is no way through."""
    assert _shell.inner_commands_read("bash -c 'del /p'") == (["del /p"], True)
    assert _shell.inner_commands_read("ls") == ([], True)
    assert _shell.inner_commands_read("eval " * 8 + "del /p")[1] is True       # just inside the depth
    assert _shell.inner_commands_read("eval " * 9 + "del /p")[1] is False
    just = "; ".join(f"bash -c 'del /p{i}'" for i in range(64))
    assert _shell.inner_commands_read(just)[1] is True
    assert _shell.inner_commands_read(just + "; bash -c 'del /p'")[1] is False
    # the same text again is no new text
    assert _shell.inner_commands_read(just + "; bash -c 'del /p3'")[1] is True


def test_inner_commands_are_quick_on_a_long_command():
    import time
    long = "; ".join(f"bash -c \"sh -c 'echo {i} > /tmp/x{i}'\"" for i in range(400))
    started = time.monotonic()
    _shell.inner_commands(long)
    _shell.written_files(long)
    assert time.monotonic() - started < 5


def test_the_same_text_is_listed_once():
    assert _shell.inner_commands("bash -c 'del /p'; sh -c 'del /p'") == ["del /p"]
