"""
Purpose: Pin ``murmurent integrity kept`` (lookout report #460, item 7): the
         check that a rewrite of a text kept every number, name that holds a
         digit, citation, link, code span, label and reference. Each case is a
         small made-up passage and a rewrite of it with one thing changed, or
         with only the wording changed.
Author:  Eliseos Mucaki (with Claude Code)
Date:    2026-12-25
Input:   Strings, and ``tmp_path`` files for the command.
Output:  pytest cases.
"""

from __future__ import annotations

import json
import time

import pytest
from click.testing import CliRunner

from murmurent.cli import cli
from murmurent.core import rewrite_kept as rk


def _pairs(diffs):
    return sorted((d.kind, d.value) for d in diffs)


def _values(text, kind, **kw):
    return [i.value for i in rk.items(text, **kw) if i.kind == kind]


# ------------------------------------------------------------- what is found

@pytest.mark.parametrize("text, expected", [
    ("AUC 0.81 in 1,204 patients", ["0.81", "1204"]),
    ("p < .05 and p<0.050", ["0.05", "0.050"]),                 # precision is kept as written
    ("a change of -0.3 and of \u22120.3", ["-0.3", "-0.3"]),     # the minus sign in either spelling
    ("ages 5-10, 2010--2015, pages 3\u20137", ["5", "10", "2010", "2015", "3", "7"]),   # ranges are not signs
    ("$10^{-4}$ and 1.5e-4 and 2E+3", ["10", "-4", "1.5e-4", "2e3"]),
    ("5mg, 10th, 3D, 2.1.354", ["5mg", "10th", "2.1.354"]),      # letters against a number are part of the item
    ("IL-6 and COVID-19", ["6", "19"]),
    ("95\\% of 1,234,567.5", ["95", "1234567.5"]),
    ("a - 3 and b -4 and (-2)", ["3", "-4", "-2"]),
    ("no digits here", []),
])
def test_numbers_as_they_are_compared(text, expected):
    assert _values(text, "number") == expected


def test_a_name_that_holds_a_digit_is_its_own_kind_and_not_a_number():
    text = "BRCA1, p53, H3K27me3 and GRCh38.p14 in sample_1."
    assert _values(text, "name") == ["BRCA1", "p53", "H3K27me3", "GRCh38.p14"]
    assert _values(text, "number") == ["1"]


def test_latex_items_and_what_they_hide_from_the_numbers():
    text = ("\\citep[p.~5]{smith2020, lee2019} and \\cite{a1}; see \\ref{fig:2}, \\cref{tab:1,tab:2} "
            "\\label{sec:3} \\url{https://example.org/v2/data} \\href{https://a.b/c1}{text 7} "
            "\\texttt{run\\_qc --n 4} \\verb|x=9| $1.5\\times10^{-4}$ % a comment with 0.79\n")
    assert _values(text, "citation", tex=True) == ["smith2020", "lee2019", "a1"]
    assert _values(text, "reference", tex=True) == ["fig:2", "tab:1", "tab:2"]
    assert _values(text, "label", tex=True) == ["sec:3"]
    assert _values(text, "link", tex=True) == ["https://example.org/v2/data", "https://a.b/c1"]
    assert _values(text, "code", tex=True) == ["run\\_qc --n 4", "x=9"]
    # The page in the citation's note and the 7 of the link's text are numbers;
    # the digits of keys, links, code and the comment are not.
    assert _values(text, "number", tex=True) == ["5", "7", "1.5", "10", "-4"]
    assert _values(text, "name", tex=True) == []


def test_markdown_items():
    text = ("See [@smith2020; @lee2019, p. 4] and @doe21. DOI 10.1000/XYZ.123, PMID: 12345.\n"
            "Run `murmurent cite check 3` or:\n\n```bash\nnice -n 19 python run_2.py\n```\n"
            "[the page](https://example.org/a_(b)) and mail a@b.org\n")
    assert _values(text, "citation") == ["smith2020", "lee2019", "doe21", "doi:10.1000/xyz.123", "pmid:12345"]
    assert _values(text, "code") == ["murmurent cite check 3", "nice -n 19 python run_2.py"]
    assert _values(text, "link") == ["https://example.org/a_(b"]
    assert _values(text, "number") == ["4"]


def test_a_backtick_in_latex_is_a_quotation_mark_not_code():
    text = "``quoted 5'' and `single 6'"
    assert _values(text, "code", tex=True) == [] and _values(text, "number", tex=True) == ["5", "6"]


def test_every_item_knows_its_line():
    found = rk.items("one line\nAUC 0.81\n\n\\ref{x} and 7\n", tex=True)
    assert [(i.kind, i.value, i.line) for i in found] == [("number", "0.81", 2), ("reference", "x", 4),
                                                         ("number", "7", 4)]


# ------------------------------------------------------------ the comparison

def test_a_rewrite_that_changes_only_the_wording_is_clean():
    before = "It is important to note that the AUC was 0.81 \\citep{smith2020}, which is high (Figure~\\ref{f})."
    after = "The AUC was 0.81 \\citep{smith2020} (Figure~\\ref{f})."
    r = rk.compare_texts(before, after, tex=True)
    assert r.clean and r.kept == {"number": 1, "name": 0, "citation": 1, "link": 0, "code": 0, "label": 0,
                                  "reference": 1}
    assert "Nothing is missing and nothing is new." in rk.format_result(r)


@pytest.mark.parametrize("before, after, missing, new", [
    ("AUC 0.81", "AUC 0.83", [("number", "0.81")], [("number", "0.83")]),
    ("AUC 0.810", "AUC 0.81", [("number", "0.810")], [("number", "0.81")]),          # precision dropped
    ("a fall of -0.3", "a fall of 0.3", [("number", "-0.3")], [("number", "0.3")]),  # the sign went
    ("in BRCA1 carriers", "in BRCA2 carriers", [("name", "BRCA1")], [("name", "BRCA2")]),
    ("\\cite{a,b}", "\\cite{a}", [("citation", "b")], []),
    ("\\ref{fig:1}", "\\ref{fig:2}", [("reference", "fig:1")], [("reference", "fig:2")]),
    ("\\label{sec:a} text", "text", [("label", "sec:a")], []),
    ("see https://example.org/a.", "see the site.", [("link", "https://example.org/a")], []),
    ("run \\texttt{qc --strict}", "run \\texttt{qc}", [("code", "qc --strict")], [("code", "qc")]),
    ("n = 40", "n = 40 (17.5\\%)", [], [("number", "17.5")]),                        # a number nobody gave
    ("0.81, then 0.81 again", "0.81", [("number", "0.81")], []),                     # one of two went
])
def test_each_kind_of_loss_and_addition_is_listed(before, after, missing, new):
    r = rk.compare_texts(before, after, tex=True)
    assert _pairs(r.missing) == missing and _pairs(r.new) == new and not r.clean


def test_repeats_are_counted_and_every_place_is_given():
    r = rk.compare_texts("0.81\nx\n0.81\n0.81\n", "0.81\n")
    (d,) = r.missing
    assert (d.before, d.after, d.lines) == (3, 1, [1, 3, 4]) and r.kept["number"] == 1
    assert "3 times in the original, once in the rewrite; lines 1, 3, 4" in rk.format_result(r)


def test_a_small_number_spelled_as_a_word_on_one_side_is_the_same_number():
    r = rk.compare_texts("in three cohorts of 12 mice", "in 3 cohorts of twelve mice")
    assert r.clean and r.respelled == ['3 and "three"', '12 and "twelve"']
    shown = rk.format_result(r)
    assert 'Taken as the same (a word for a digit, a space before a unit): 3 and "three", 12 and "twelve".' in shown
    assert "Nothing is missing and nothing is new." in shown and "holds no number" not in shown
    # Only as many as changed places: a second 3 that appears is still new.
    r = rk.compare_texts("three cohorts", "3 cohorts of 3 mice")
    assert _pairs(r.new) == [("number", "3")] and r.new[0].after == 2


def test_the_pronoun_one_never_excuses_a_missing_1():
    r = rk.compare_texts("in 1 cohort", "as one can see, in a cohort")
    assert _pairs(r.missing) == [("number", "1")]
    assert _pairs(rk.compare_texts("one cohort", "1 cohort").new) == [("number", "1")]


def test_a_number_moved_into_a_latex_comment_is_missing():
    r = rk.compare_texts("The AUC was 0.81.", "The AUC was high. % 0.81", tex=True)
    assert _pairs(r.missing) == [("number", "0.81")]


def test_an_empty_rewrite_loses_everything_and_an_empty_original_keeps_nothing():
    r = rk.compare_texts("AUC 0.81 \\cite{a}", "", tex=True)
    assert _pairs(r.missing) == [("citation", "a"), ("number", "0.81")] and not r.clean
    r = rk.compare_texts("", "")
    assert r.clean and "holds no number" in rk.format_result(r)
    assert _pairs(rk.compare_texts("words only", "AUC 0.81").new) == [("number", "0.81")]


def test_the_context_is_the_line_shortened_around_the_item():
    line = "word " * 40 + "the value 0.81 here " + "tail " * 40
    r = rk.compare_texts(line, "nothing")
    (d,) = r.missing
    assert "0.81" in d.context and len(d.context) <= 112 and d.context.startswith("\u2026")


def test_a_very_long_text_is_refused_and_a_long_one_is_read_in_good_time():
    with pytest.raises(rk.KeptError, match="longer than"):
        rk.compare_texts("x" * (rk.SIZE_LIMIT + 1), "x")
    before = "".join(f"value {i} and \\cite{{k{i}}} `` ` {{ \\texttt{{ \\verb| @ 10.1/ http:// - \n" for i in range(20000))
    after = "".join(f"value {i + 1} \\ref{{r{i}}}\n" for i in range(20000))
    start = time.monotonic()
    r = rk.compare_texts(before, after, tex=True)
    assert time.monotonic() - start < 20
    assert len(r.missing) > 20000 and len(r.new) > 20000


# ---------------------------------------------------------------- the command

def test_the_command(tmp_path):
    before, after = tmp_path / "before.tex", tmp_path / "after.tex"
    before.write_text("The AUC was 0.81 \\citep{smith2020} in BRCA1 carriers.\n", encoding="utf-8")
    after.write_text("The AUC was 0.83 in BRCA1 carriers.\n", encoding="utf-8")
    run = CliRunner()
    res = run.invoke(cli, ["integrity", "kept", str(before), str(after)])
    assert res.exit_code == 1
    assert "Missing from the rewrite: 2" in res.output and "New in the rewrite: 1" in res.output
    assert f"line 1 of {before}" in res.output and "Kept: 1 name with a digit." in res.output
    data = json.loads(run.invoke(cli, ["integrity", "kept", str(before), str(after), "--json"]).output)
    assert data["clean"] is False and [d["value"] for d in data["new"]] == ["0.83"]
    assert sorted(d["value"] for d in data["missing"]) == ["0.81", "smith2020"]

    same = run.invoke(cli, ["integrity", "kept", str(before), str(before)])
    assert same.exit_code == 0 and "Nothing is missing and nothing is new." in same.output


def test_a_file_that_cannot_be_read_is_never_reported_as_clean(tmp_path, monkeypatch):
    here = tmp_path / "a.md"
    here.write_text("AUC 0.81\n", encoding="utf-8")
    run = CliRunner()
    for args in ([str(here), str(tmp_path / "missing.md")], [str(tmp_path / "missing.md"), str(here)],
                 [str(here), str(tmp_path)]):
        res = run.invoke(cli, ["integrity", "kept", *args])
        assert res.exit_code == 2 and "integrity kept:" in res.output and "Nothing is missing" not in res.output
    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(b"%PDF-1.4 not really")
    monkeypatch.setattr(rk._ic.shutil, "which", lambda _name: None)
    res = run.invoke(cli, ["integrity", "kept", str(pdf), str(here)])
    assert res.exit_code == 2 and "pdftotext is not installed" in res.output


def test_each_file_is_read_by_the_rules_of_its_own_kind(tmp_path):
    tex, txt = tmp_path / "a.tex", tmp_path / "b.txt"
    tex.write_text("``quoted'' 5 % 9\n", encoding="utf-8")
    txt.write_text("``quoted'' 5\n", encoding="utf-8")
    assert rk.compare_files(tex, txt).clean and rk.compare_files(txt, tex).clean
    # A percent sign is a comment in the LaTeX file and a percent sign in the other.
    tex.write_text("right for 95\\% of patients.\n", encoding="utf-8")
    txt.write_text("right for 95% of patients, AUC 0.5 in 130.\n", encoding="utf-8")
    assert _pairs(rk.compare_files(tex, txt).new) == [("number", "0.5"), ("number", "130")]


# ------------------------------------- what an independent tester found unlisted

@pytest.mark.parametrize("before, after, tex", [
    # a name that starts with a digit, or carries a letter after it, is one name
    ("53BP1 foci", "53BP2 foci", False), ("4T1 cells", "4T7 cells", False), ("at 5q31", "at 5q32", False),
    ("IL-17A", "IL-17F", False), ("miR-200a", "miR-200c", False), ("Figure 2A", "Figure 2B", False),
    ("C57BL/6J", "C57BL/6N", False), ("1,204 cells", "1,2045 cells", False),
    # raised and lowered digits, fraction signs, digits of another script
    ("p < 10\u207b\u2074", "p < 10\u207b\u2076", False), ("per m\u00b2", "per m\u00b3", False),
    ("CO\u2082", "CO\u2083", False), ("\u00bd dose", "\u00bc dose", False),
    ("\u0663 mice", "\u0664 mice", False), ("3 mice", "\uff13 mice", False),
    # a minus sign, however it is written and whatever stands before it
    ("r = \u20130.3", "r = 0.3", False), ("r =\u00a0\u22120.3", "r =\u00a00.3", False), ("|-0.3|", "|0.3|", False),
    ("$-$0.3", "0.3", True), ("\\textminus 0.3", "0.3", True), ("A&-0.3&B", "A&0.3&B", True),
    ("\u22120.5\u2013\u22120.1", "\u22120.5\u20130.1", False),
    # citations, references and labels in their ordinary LaTeX forms
    ("\\citep{scanpy,\n  seurat}", "\\citep{scanpy,\n  harmony}", True), ("\\cite\n{knuth}", "\\cite\n{lamport}", True),
    ("\\Citet{knuth}", "\\Citet{lamport}", True), ("\\cites{a}{knuth}", "\\cites{a}{lamport}", True),
    ("\\citep[{[sic]}]{knuth}", "\\citep[{[sic]}]{lamport}", True),
    ("\\crefrange{fig:a}{fig:c}", "\\crefrange{fig:a}{fig:d}", True),
    ("\\hyperref[sec:methods]{here}", "\\hyperref[sec:results]{here}", True),
    ("\\cref{fig:a,\n  fig:b}", "\\cref{fig:a,\n  fig:c}", True), ("\\label {sec:a}", "\\label {sec:b}", True),
    ("@2020smith says", "@2020jones says", False), ("@{knuth.} says", "@{lamport.} says", False),
    # links and DOIs past an escaped character
    ("\\url{https://github.com/lab/my\\_repo}", "\\url{https://github.com/lab/my\\_fork}", True),
    ("see 10.1000/ab\\_cd", "see 10.1000/ab\\_ce", True), ("doi.org/10.1000/abc", "doi.org/10.1000/abd", False),
    # code
    ("\\lstinline[language=C]|x+y|", "\\lstinline[language=C]|x+z|", True),
    ("\\texttt{a{b{c}}}", "\\texttt{a{b{d}}}", True),
    ("- item\n\n   ```\n   x = a\n   ```\n", "- item\n\n   ```\n   x = b\n   ```\n", False),
    # a percent sign inside a link or code is not a comment, and what follows it is still read
    ("See \\url{https://example.org/a%20b}; the AUC was 0.81 \\cite{a}.",
     "See \\url{https://example.org/a%20b}; the AUC was 0.83 \\cite{a}.", True),
    ("\\verb|printf(\"%d\", 5)| gave 7", "\\verb|printf(\"%d\", 5)| gave 8", True),
    ("\\begin{lstlisting}\ny = x % 7\n\\end{lstlisting}\nn = 5", "\\begin{lstlisting}\ny = x % 7\n\\end{lstlisting}\nn = 6", True),
    # a number moved into a comment is gone
    ("A & 0.81 \\\\", "A & high \\\\% 0.81", True),
    ("The AUC was 0.81.", "The AUC was high.\n\\begin{comment}\n0.81\n\\end{comment}", True),
    ("The AUC was 0.81.", "The AUC was high. <!-- 0.81 -->", False),
    # ...and a number word in a comment excuses nothing
    ("We used 3 cohorts.", "We used cohorts. % three sentences cut", True),
])
def test_a_change_that_once_went_unlisted_is_listed(before, after, tex):
    assert not rk.compare_texts(before, after, tex=tex).clean


@pytest.mark.parametrize("before, after, tex", [
    ("CI \u22120.5\u2013\u22120.1", "CI \u22120.5 to \u22120.1", False),      # the house way to write a range of negatives
    ("CI -0.5--0.1", "CI -0.5 to -0.1", False),
    ("A & -0.3 \\\\", "A &-0.3 \\\\", True),
    ("of \u20130.3 and \u22120.4", "of -0.3 and -0.4", False),               # one minus sign, three spellings
    ("10\\,000 cells and 1{,}204", "10,000 cells and 1204", True),
    ("2010--2015, 5--10 mg, 3\u20137 days, IL-6", "2010 to 2015, 5 to 10 mg, 3 to 7 days, IL-6", True),
    ("5mg twice, the 10th", "5 mg twice, the 10th", False),
])
def test_a_respelling_that_changes_no_number_is_clean(before, after, tex):
    result = rk.compare_texts(before, after, tex=tex)
    assert result.clean, (_pairs(result.missing), _pairs(result.new))


def test_a_file_that_is_not_plain_text_is_refused_not_read_as_garble(tmp_path, monkeypatch):
    run = CliRunner()
    plain = tmp_path / "plain.txt"
    plain.write_text("The AUC was 0.81 [@knuth].\n", encoding="utf-8")

    # UTF-16 with its mark is read as the text it is...
    wide, changed = tmp_path / "wide.txt", tmp_path / "changed.txt"
    wide.write_bytes("The AUC was 0.81 [@knuth].\n".encode("utf-16"))
    changed.write_bytes("The AUC was 8.01 [@lamport].\n".encode("utf-16"))
    assert rk.compare_files(plain, wide).clean
    res = run.invoke(cli, ["integrity", "kept", str(wide), str(changed)])
    assert res.exit_code == 1 and "0.81" in res.output and "lamport" in res.output

    # ...and everything else that is not text ends with 2, never with "nothing is missing".
    unmarked, word, packed, scan = (tmp_path / n for n in ("unmarked.txt", "a.docx", "zip.txt", "scan.pdf"))
    unmarked.write_bytes("The AUC was 0.81.\n".encode("utf-16-le"))
    word.write_bytes(b"PK\x03\x04 a word file")
    packed.write_bytes(b"PK\x03\x04 a packed file under a text name")
    scan.write_bytes(b"%PDF-1.4")
    monkeypatch.setattr(rk._ic, "read_source", lambda _path: ("  \n", []))     # a PDF that holds no text
    for odd in (unmarked, word, packed, scan):
        for args in ([str(odd), str(plain)], [str(plain), str(odd)], [str(odd), str(odd)]):
            res = run.invoke(cli, ["integrity", "kept", *args])
            assert res.exit_code == 2 and "integrity kept:" in res.output, (odd.name, res.output)
            assert "Nothing is missing" not in res.output and "holds no number" not in res.output


# ------------------------------------- what a second independent pass found

@pytest.mark.parametrize("before, after, tex", [
    # letters against a number are part of the item, whatever they are: no list of units can tell
    # one gram from panel g of Figure 1
    ("as shown (Fig. 1g)", "as shown (Fig. 1h)", False), ("see Figure 2K", "see Figure 2L", False),
    ("we sequenced 10k cells", "we sequenced 10M cells", False), ("at 9am", "at 9pm", False),
    ("incubated for 24h", "incubated for 24d", False), ("a dose of 5mg", "a dose of 5 g", False),
    # ...and the sign belongs to it too
    ("stored at -80C until use", "stored at 80C until use", False), ("a gain of -10dB", "a gain of 10dB", False),
    ("more than \u22122SD below", "more than 2SD below", False),
    # a count written as a word is a number
    ("We enrolled three cohorts.", "We enrolled four cohorts.", False),
    ("in four of five sites", "in five of five sites", False),
    # LaTeX's en dash used as a minus sign
    ("a change of --0.3 units", "a change of 0.3 units", True), ("(--0.3)", "(0.3)", True),
    # code with a percent sign in it, in every way of writing code in a line
    ("\\lstinline{y = x % 7}", "\\lstinline{y = x % 9}", True),
    ("\\lstinline[language=C]{n % 2} in 120 patients", "\\lstinline[language=C]{n % 2} in 130 patients", True),
    ("\\mintinline{r}{df %>% head(5)} on 120 samples", "\\mintinline{r}{df %>% head(5)} on 130 samples", True),
    ("\\mintinline{python}|x+y|", "\\mintinline{python}|x+z|", True), ("\\Verb|a%b| 5", "\\Verb|a%b| 6", True),
    ("\\begin{alltt}\nx % 5\n\\end{alltt}", "\\begin{alltt}\nx % 6\n\\end{alltt}", True),
    ("AUC 0.81", "AUC high\n\\iffalse 0.81 \\fi", True),
    # what stands after the opening marks of a fence is text
    ('```{r roc, fig.cap="AUC 0.81"}\nplot(x)\n```\n', '```{r roc, fig.cap="AUC 0.95"}\nplot(x)\n```\n', False),
    ("```x``` is run first. The AUC was 0.81 here.\n", "```x``` is run first. The AUC was 0.95 here.\n", False),
    # a fence that is never closed is text: a heading underlined with tildes hides nothing
    ("Results\n~~~~~~~\nThe AUC was 0.81.\n", "Results\n~~~~~~~\nThe AUC was 0.95.\n", False),
    # a command inside the note of a citation, and the less common ways to write a key
    ("\\cite[see Fig.~\\ref{fig:roc}]{smith}", "\\cite[see Fig.~\\ref{fig:pr}]{smith}", True),
    ("\\citep[see also][and \\citealt{jones}]{smith}", "\\citep[see also][and \\citealt{brown}]{smith}", True),
    ("\\cite[\\texttt{abc}]{smith}", "\\cite[\\texttt{abd}]{smith}", True),
    ("\\cites(see)()[5]{knuth}[6]{lamport}", "\\cites(see)()[5]{knuth}[6]{dijkstra}", True),
    ("as _@knuth_ showed", "as _@lamport_ showed", False),
])
def test_a_change_the_second_pass_found_unlisted_is_listed(before, after, tex):
    assert not rk.compare_texts(before, after, tex=tex).clean


@pytest.mark.parametrize("before, after, tex", [
    # a space put before a unit, the usual house fix
    ("32GB of memory, a 3T scanner, held at 37C", "32 GB of memory, a 3 T scanner, held at 37 C", False),
    ("5mg twice and 100U/mL", "5~mg twice and 100\\,U/mL", True),
    # the dash of a range is not the sign of its upper bound
    ("between 20\\%-30\\% of cells", "between 20\\%--30\\% of cells", True),
    ("between 20%-30% of cells", "between 20% to 30% of cells", False),
    ("a 5'-3' exonuclease, 5\u00b0-10\u00b0, a 1.5\u00d7-2\u00d7 rise", "a 5' to 3' exonuclease, 5\u00b0 and 10\u00b0, a 1.5\u00d7 to 2\u00d7 rise", False),
    ("12.3 +/-1.2", "12.3 \u00b1 1.2", False), ("p = 1e-5", "p = 1e\u20135", False),
    # a word for a digit, either way
    ("in three cohorts, 12 sites", "in 3 cohorts, twelve sites", False),
])
def test_a_respelling_the_second_pass_found_listed_is_clean(before, after, tex):
    result = rk.compare_texts(before, after, tex=tex)
    assert result.clean, (_pairs(result.missing), _pairs(result.new))


def test_a_space_before_a_unit_is_reported_and_excuses_only_its_own_number():
    r = rk.compare_texts("32GB and 32GB", "32 GB and 32 GB")
    assert r.clean and r.respelled == ['32GB and "32 GB" (2 times)']
    # Not another unit, and not a second number that happens to be the same.
    assert _pairs(rk.compare_texts("32GB", "32 MB").missing) == [("name", "32GB")]
    r = rk.compare_texts("32GB of 64", "32 GB of 32")
    assert _pairs(r.missing) == [("number", "64")] and _pairs(r.new) == [("number", "32")]


@pytest.mark.parametrize("word", ["s\u0131x", "f\u0131ve", "\u017feven"])
def test_a_look_alike_of_a_number_word_is_no_number_and_no_crash(word):
    assert rk.compare_texts(f"{word} mice", f"{word} mice").clean      # a dotless i, a long s
    assert [i.value for i in rk.items(f"{word} mice")] == []


def test_an_older_windows_file_is_read_as_what_it_says(tmp_path):
    for n, (before, after) in enumerate([(b"The change was \x960.3 units.\n", b"The change was 0.3 units.\n"),
                                         (b"an area of 5 m\xb2\n", b"an area of 5 m\xb3\n"),
                                         (b"\xbd of the dose\n", b"\xbc of the dose\n"),
                                         ("as @m\u00fcller showed\n".encode("latin-1"), "as @m\u00f6ller showed\n".encode("latin-1"))]):
        a, b = tmp_path / f"a{n}.md", tmp_path / f"b{n}.md"
        a.write_bytes(before)
        b.write_bytes(after)
        assert not rk.compare_files(a, b).clean and rk.compare_files(a, a).clean
    # The same words in the older encoding and in UTF-8 are the same text.
    a, b = tmp_path / "old.txt", tmp_path / "new.txt"
    a.write_bytes("r = \u22120.3 for M\u00fcller, 5 m\u00b2".encode("cp1252", "replace").replace(b"?", b"\x96"))
    b.write_text("r = \u22120.3 for M\u00fcller, 5 m\u00b2", encoding="utf-8")
    assert rk.compare_files(a, b).clean


def test_the_line_shown_holds_the_item_and_each_key_has_its_own_line():
    filler = "This sentence is here to make the line long and holds no item at all. " * 4
    for before, after, written in ((f"In 2015 we began. {filler}At the end 5 patients had died.",
                                    f"In 2015 we began. {filler}At the end 6 patients had died.", "5 patients"),
                                   (f"{filler}The change was \u22120.3 units.", f"{filler}The change was 0.3 units.", "\u22120.3"),
                                   (f"{filler}We enrolled 1,204 patients.", f"{filler}We enrolled 1,205 patients.", "1,204"),
                                   (f"{filler}This held (p = .05).", f"{filler}This held (p = .06).", ".05")):
        missing = rk.compare_texts(before, after).missing
        assert len(missing) == 1 and written in missing[0].context, missing[0].context
    r = rk.compare_texts("\\citep{a,\n  b,\n  c,\n  knuth}", "\\citep{a,\n  b,\n  c,\n  lamport}", tex=True)
    assert [(d.value, d.lines) for d in r.missing] == [("knuth", [4])]


def test_many_differences_on_one_long_line_take_time_that_grows_with_their_number():
    before = " ".join(f"{n}.5" for n in range(20_000))
    after = " ".join(f"{n}.7" for n in range(20_000))
    start = time.monotonic()
    assert len(rk.compare_texts(before, after).missing) == 20_000       # at the square this would take minutes
    assert time.monotonic() - start < 30


@pytest.mark.parametrize("unit, tex", [
    ("\\cite", True), ("\\begin{verbatim}", True), ("\\verb", True), ("\\url{", True), ("\\texttt{", True),
    ("```python\n", False), ("`", False), ("<!--", False), ("@a.", False), ("[", True),
    ("\\lstinline{", True), ("\\ref{", True), ("\\cite[", True), ("~~~~\n~~~\n", False),
])
def test_time_grows_with_the_length_and_no_faster(unit, tex):
    text = unit * (300_000 // len(unit))       # at the square of the length this would take minutes
    start = time.monotonic()
    rk.items(text, tex=tex)
    assert time.monotonic() - start < 30
