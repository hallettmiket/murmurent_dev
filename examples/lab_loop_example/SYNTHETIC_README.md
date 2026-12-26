# SYNTHETIC worked example: one cycle of a lab-in-the-loop project

**Everything in this folder is invented.** Every file name and every row says
SYNTHETIC. No compound, cell line, instrument, person or number here is real.
The example exists so that you can run one whole cycle and see what each
command writes. The guide is
[`docs/lab_loop.md`](https://github.com/hallettmiket/murmurent/blob/main/docs/lab_loop.md).

| File | What it stands for |
|---|---|
| `SYNTHETIC_reference_set.csv` | the samples run in every test memo |
| `SYNTHETIC_design_cycle_01.md` | a finished design for cycle 1 |
| `SYNTHETIC_audit_report.md` | the adversary's audit of that design |
| `SYNTHETIC_protocol.md` | the protocol the memo points at |
| `SYNTHETIC_memo_text.md` | the five lines of the memo |
| `SYNTHETIC_samples_to_add.csv` | the samples added to the memo's list |
| `SYNTHETIC_result.csv` | the table the researcher returns (`OK WITH FLAGS`: one well flagged at the bench) |
| `SYNTHETIC_reader_export.txt` | the original instrument file |
| `SYNTHETIC_report.md` | the researcher's report, in its two parts |
| `SYNTHETIC_analysis_primary.md`, `SYNTHETIC_analysis_comparison.md` | the analysis, and the section added after the second pack |

## Set up a place to try it

Use a **temporary** project record and a **temporary** data root. Never point
this example at your lab's data root or at a real project.

```bash
export EXAMPLE=<path to murmurent>/examples/lab_loop_example
export TRY=$(mktemp -d)
mkdir -p $TRY/lab_records/cert_projects $TRY/data_root/immutable $TRY/data_root/append_only $TRY/project_a
export MURMURENT_LAB_MGMT_REPO=$TRY/lab_records
export MURMURENT_DATA_ROOT=$TRY/data_root
export MURMURENT_LOOP_SLACK=off
printf 'lab: synthetic\n' > $TRY/project_a/.murmurent.yaml
printf -- "---\nproject: project_a\nlab: synthetic\nstatus: active\nlead: '@lead'\nsensitivity: standard\nmembers: ['@lead', '@member', '@bench']\nrepos:\n  - {name: project_a, role: code}\n---\n" > $TRY/lab_records/cert_projects/project_a.md
cd $TRY/project_a
```

You play three people in turn: `@lead` (the project's lead), `@member` (a
designated member) and `@bench` (who does the bench work). `MURMURENT_USER`
says which one you are for a command. The commands marked **terminal** sign a
record: they ask you to confirm, and they refuse when nobody is at the
terminal to answer.

## The cycle

<!-- walkthrough: the test tests/test_lab_loop_example.py runs every line below -->

Start the loop, fill in its record and its reference set, and sign it
(**terminal**, as the lead):

```bash
MURMURENT_USER=lead murmurent loop new compound_viability --designated @lead --designated @member --question "Does SYNTHETIC compound class X reduce viability more than vehicle at 10 uM?"
sed -i "s/^budget: ''/budget: 4000 CAD, SYNTHETIC/; s/^stopping_rule: ''/stopping_rule: Stop after 3 cycles, or earlier under the decision rule of the design./" loops/compound_viability/loop.md
cp $EXAMPLE/SYNTHETIC_reference_set.csv loops/compound_viability/reference_set.csv
MURMURENT_USER=lead murmurent loop approve compound_viability
```

Write the design, record its audit, and sign it (**terminal**, as a designated
member):

```bash
MURMURENT_USER=member murmurent loop design compound_viability
cp $EXAMPLE/SYNTHETIC_design_cycle_01.md loops/compound_viability/cycle_01/design.md
MURMURENT_USER=member murmurent loop audited compound_viability --verdict "Questions: SYNTHETIC audit; one culture only, so the cycle can show an effect on this plate and no more" --report $EXAMPLE/SYNTHETIC_audit_report.md
MURMURENT_USER=member murmurent loop approve compound_viability --design
```

Write a memo, fill in its lines and its sample list, sign it (**terminal**)
and send it:

```bash
mkdir -p protocols
cp $EXAMPLE/SYNTHETIC_protocol.md protocols/SYNTHETIC_protocol.md
MURMURENT_USER=member murmurent loop memo new compound_viability --stage test --assay plate_viability --assign @bench --due 2027-01-15 --protocol protocols/SYNTHETIC_protocol.md
sed -i '/^Why:/,$d' loops/compound_viability/cycle_01/memos/C01-T1.md
cat $EXAMPLE/SYNTHETIC_memo_text.md >> loops/compound_viability/cycle_01/memos/C01-T1.md
cat $EXAMPLE/SYNTHETIC_samples_to_add.csv >> loops/compound_viability/cycle_01/memos/C01-T1_samples.csv
MURMURENT_USER=member murmurent loop approve compound_viability --memo C01-T1
MURMURENT_USER=member murmurent loop memo send C01-T1
```

The person at the bench reads it, agrees, starts, and returns the result:

```bash
MURMURENT_USER=bench murmurent loop memo show C01-T1
MURMURENT_USER=bench murmurent loop memo agree C01-T1
MURMURENT_USER=bench murmurent loop memo start C01-T1
MURMURENT_USER=bench murmurent loop return C01-T1 $EXAMPLE/SYNTHETIC_result.csv --original $EXAMPLE/SYNTHETIC_reader_export.txt --report $EXAMPLE/SYNTHETIC_report.md
```

The table comes back `OK WITH FLAGS`. A designated member who did not do the
work accepts it (**terminal**):

```bash
MURMURENT_USER=member murmurent loop memo accept C01-T1
```

Build the first context pack, write the primary analysis, build the second
pack, and add the comparison with the researcher's reading:

```bash
MURMURENT_USER=member murmurent loop analyze compound_viability
sed -i "s/^exclusions: .*/exclusions: none/; /^# Analysis of cycle 1/,\$d" loops/compound_viability/cycle_01/analysis.md
cat $EXAMPLE/SYNTHETIC_analysis_primary.md >> loops/compound_viability/cycle_01/analysis.md
MURMURENT_USER=member murmurent loop analyze compound_viability --with-reading
cat $EXAMPLE/SYNTHETIC_analysis_comparison.md >> loops/compound_viability/cycle_01/analysis.md
```

Decide (**terminal**), then look at what was recorded:

```bash
MURMURENT_USER=member murmurent loop decide compound_viability --next --reason "SYNTHETIC: one compound met the rule on this plate; a second culture is needed before any claim."
MURMURENT_USER=member murmurent loop status compound_viability
MURMURENT_USER=member murmurent loop check compound_viability
```

`loop check` should report no problem. Look under `$TRY/data_root` for the
return and the two packs, and under `loops/compound_viability/` for the
records. When you are done, the whole of `$TRY` can be deleted.
