# The integrity command: the detective's deterministic half

`murmurent integrity check` runs, on a manuscript, every check whose answer
comes from a registry rather than from a reader, and prints the findings in
four tiers. `murmurent integrity report` turns those findings into the
manuscript's own text with each one highlighted where it sits. The
[detective](https://github.com/hallettmiket/murmurent/blob/main/agents/detective.md)
runs both and adds the reading in between; a person can run them alone. No
AI is involved in either command: the same file gives the same answer every
time, which is what makes a finding a proof. Issue #341 holds the discussion
that led here.

## `murmurent integrity check <manuscript> [--journal NAME | --issn ISSN] [--json]`

The manuscript is a `.tex` (its `\bibliography{}` files are followed and
only the cited entries checked), a `.md`, a `.txt`, a `.bib`, or a `.pdf`
(read through `pdftotext`, which Homebrew's `poppler` provides; without it
the PDF is reported as not read).

| Check | What is sent out | Where it goes | What comes back |
|---|---|---|---|
| citations | each DOI, PMID and arXiv ID | Crossref (with Retraction Watch), PubMed, DataCite, doi.org | not found; a different paper from the one the bibliography claims; retracted; an expression of concern; exists |
| data | each accession: GEO (`GSE`, `GSM`, `GDS`, `GPL`), BioProject (`PRJNA`, `PRJEB`, `PRJDB`), SRA and ENA runs and studies (`SRP`, `SRR`, `ERP`, ...), EGA (`EGAS`, `EGAD`, ...), PRIDE (`PXD`), ArrayExpress and BioStudies (`E-MTAB-`, ...), dbGaP (`phs`) | the archive's own record | not found; held but not public; public |
| availability | nothing | the text itself | "on request", "will be deposited", a placeholder where an accession should be, no statement at all |
| ai_residue | nothing | the text itself | a phrase a language model writes to its user and a person does not leave in a paper |
| journal | the ISSN or the name | DOAJ, and the journal registry [`docs/journals.md`](journals.md) | listed or not, and the registry's row |

**Nothing of the manuscript's sentences leaves the machine.** Identifiers,
the ISSN and the journal's name are the only things sent, and each goes to
the service that issued it.

### The four tiers

| Tier | Meaning | Exit |
|---|---|---|
| `PROVEN` | the registry's own answer is the proof, and it is quoted in the finding | exit status 1 |
| `SUSPECTED` | the facts point at a problem and do not settle it; the finding names what would | 0 |
| `NOTED` | a fact with no verdict: a deferral, a leftover phrase, a journal DOAJ does not list, a check that could not run | 0 |
| `CLEAN` | checked, nothing found; the row says by what | 0 |

The command does not know intent, so it never writes about a person; every
finding is about the manuscript. A retracted citation is `PROVEN` as a fact
about the record, and the finding says in the same breath that citing a
retracted paper is not in itself a violation. "Data available on request" is
`NOTED`, because whether that is allowed is the journal's policy, which the
detective reads and the command does not.

Each finding carries the line it anchors to (`where: paper.tex:212`) and the
exact text matched (`snippet`), which is what `report` highlights. A phrase
that wraps across a line break is found and anchored to the line it starts
on.

### What it does not check

The command prints these under **Not checked** every time, so the absence of
a finding is never read as a clean result:

- figure panels for duplication or splicing, which needs an image tool
  (the detective names Imagetwin, Proofig and the open research code);
- whether a cited paper supports the sentence that cites it, which needs a
  reader (the detective, then the adversary);
- the journal, when none was named.

## `murmurent integrity report <findings.json> [--out page.html] [--pdf-out copy.pdf] [--title ...]`

Reads the JSON that `check --json` printed, with any findings the detective
appended in the same shape, and writes:

- an HTML page: the findings table, worst first, each linked to its line;
  a **Not checked** list; then the manuscript's whole text, numbered, with
  every finding's snippet marked in its tier's colour and the finding's
  evidence as a note under the line. Plain HTML with no scripts, readable
  offline, and a banner that the manuscript is confidential and the page
  stays inside the review;
- with `--pdf-out`, for a PDF manuscript, a copy of the PDF with the same
  findings as highlight annotations carrying the evidence as their note, so
  any PDF viewer shows them. This needs PyMuPDF (`pip install pymupdf`);
  the HTML needs nothing.

The JSON's shape, one object per finding:

```json
{"tier": "PROVEN", "check": "data", "ident": "GSE99999999",
 "where": "paper.md:9", "line": 9, "snippet": "GSE99999999",
 "detail": "GEO has no record of GSE99999999: its own page answers that the accession could not be found",
 "source": "GEO", "link": "https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE99999999"}
```

The detective appends its own findings (a citation that is a real paper
about something else, a number the source does not contain, a policy the
availability statement does not meet, what the adversary found) with
`check` set to what it did, and renders once.

## `murmurent integrity kept <before> <after> [--json]`

A check that a rewrite changed the wording and nothing else. Give it a text
as it was and the same text after someone, or an agent, revised it:

```bash
murmurent integrity kept methods_before.tex methods.tex
```

It reads both files and lists two things: what is in the original and not in
the rewrite, and what is in the rewrite and not in the original. It looks for
seven kinds of item:

| Kind | Examples |
|---|---|
| numbers | `0.81`, `1,204`, `-0.3`, `1.5e-4`, the `5` of `5 mg`, `5mg`, the `2` of `m²`, a count written as a word (`three`) |
| names that hold a digit | `BRCA1`, `p53`, `GRCh38.p14`, `53BP1`, the `17A` of `IL-17A`, the `2B` of `Figure 2B` |
| citations | the keys of `\cite{...}` and its relatives (`\citep`, `\Citet`, `\cites`), of `[@key]`, a DOI, a PMID |
| links | `https://...`, `\url{...}`, `\href{...}` |
| code spans | `` `code` ``, a fenced block, `\texttt{...}`, `\verb|...|`, `\lstinline`, `\mintinline`, a `verbatim` or `lstlisting` block |
| labels | `\label{...}` |
| references | `\ref{...}`, `\cref{...}`, `\eqref{...}`, `\crefrange{...}{...}`, `\hyperref[...]` |

Letters written straight against a number belong to the item, sign and
all: `5mg`, `-80C`, `53BP1`, the `1g` of `Fig. 1g`. No list of units can tell
one gram from panel g of Figure 1, so the check does not try: `Fig. 1g` made
`Fig. 1h` is listed, and so is `5mg` made `5g`. The report calls such an item
a number when its letters are a common unit and a name otherwise; that is
only its label.

Each line of the report gives the item, the line it is on, and that line, so
it can be found. Repeats are counted: a number written three times in the
original and once in the rewrite is listed as missing. Below the two lists it
says how many items of each kind were kept. The command exits 0 when nothing
is listed, 1 when something is, and 2 when a file could not be read, so a
script or an agent can stop on it. Either file may be `.tex`, `.md`, `.txt`,
or a `.pdf` when `pdftotext` is installed. Each file is read by the rules of
its own kind: in a `.tex` file a percent sign starts a comment, and what is in
a comment is not text; in any other file it is a percent sign. A file it
cannot read as text ends the command with 2 and never with "nothing is
missing": a Word file, a PDF with no text in it (a scan), a file that is not
text at all. A text file in the older Windows encoding, which Word and Excel
still write, is read as what it says.

**How a number is compared.** As it is written. `0.50` and `0.5` are two
numbers, because the second claims less precision. Five things are taken as
the same:

- a thousands separator: `1,204`, `1204` and LaTeX's `1\,204`;
- a leading zero before the point: `.05` and `0.05`;
- the way a minus sign is written: a hyphen, a true minus sign, an en dash,
  `$-$`, LaTeX's `--`;
- a whole number from zero to twelve written as a word on one side and a
  digit on the other: `three cohorts` and `3 cohorts`;
- a space put between a number and its unit: `32GB` and `32 GB`.

The report names each use of the last two under "Taken as the same", and that
line is worth a look: the words are counted across the whole text, so a "two"
added in one sentence can stand in for a `2` dropped from another.

A count written as a word is a number in its own right, so `three cohorts`
made `four cohorts` is listed. This holds for zero and for two to twelve. The
word "one" is left out, because it is more often a pronoun than a count, and
so are the words above twelve.

A dash before a number is its minus sign unless what stands straight before
it shows it is a hyphen or the dash of a range: a letter, a digit, a closing
bracket, or the ending of another number (`20%-30%`, `5'-3'`). So `-0.3`,
`(-0.3` and `&-0.3` are negative, and the `10` of `5-10` and the `6` of `IL-6`
are not. One spelling cannot be told apart: `-0.5--0.1` in plain text is read
as the range from -0.5 to -0.1.

**What is text and what is not.** In a `.tex` file, a comment, a `comment`
block and what stands between `\iffalse` and `\fi` are not text: a number
moved into one is listed as missing. In Markdown the same holds for
`<!-- ... -->`. What stands after the opening marks of a fenced block, such as
the caption of an R Markdown chunk, is text and is read. A fence that is
never closed is text too.

**What it does not do.** It compares items, not meaning. A number that is
still there may now sit in a sentence that says something else, a "not" may
have gone, and two numbers may have swapped places; none of that is listed.
It does not list a unit that stands after a space (`5 mg` to `5 g`), a
comparison sign (`p < 0.05` to `p > 0.05`), a `±` or a `%`, a roman numeral
(`Table II`), a panel letter after a reference (`\ref{fig:roc}A`), or the
file named in `\includegraphics{...}` or `\input{...}`. A restyled number is
listed, not excused: `13` made `Thirteen` at the start of a sentence,
`10-fold` made `tenfold`, `the two groups` made `both groups`, `CO2` made
`CO$_2$`. Each shows as an item missing or new, for a person to wave through.
It is a check on one promise, that nothing a rewrite must leave alone was
touched, and not a review of the rewrite.

**Who uses it.** The [scribe](https://github.com/hallettmiket/murmurent/blob/main/agents/scribe.md) runs it on every revision
before it replies and reports what it said. Anyone can run it by hand on two
versions of a section, for example the one sent to a co-author and the one
that came back.

## Trying it

```bash
murmurent integrity check paper.tex --journal "Nature Methods" --json > findings.json
murmurent integrity report findings.json --out paper.integrity.html
```

A planted manuscript with a retracted citation, a DOI nobody issued, a GEO
series GEO cannot find and "available upon reasonable request" gives, on
2026-11-21, four `PROVEN` findings each quoting the registry, two `NOTED`
deferrals, the leftover phrase as `NOTED`, and `CLEAN` rows for the real
citation, the public series, the EGA study and the PRIDE project. The tests
in `tests/test_integrity_check.py` pin that with canned registry answers.
