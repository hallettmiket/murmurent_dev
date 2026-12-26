"""
Purpose: The three data guards follow a short path to the file it means: a
         bare name after a ``cd``, in a session already inside a governed
         folder, behind a variable, or through a link. And ordinary work near
         the data is left alone.
Author:  Mike Hallett (with Claude Code)
Date:    2026-12-25
Input:   Synthetic tool calls against a temporary data root. No command here
         is ever run, only judged.
Output:  pytest cases.
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from murmurent.hooks import _follow, data_root_guard, protected_paths, raw_guard, remote_paths

RANK = {"allow": 0, "ask": 1, "deny": 2}


@pytest.fixture
def lab(tmp_path, monkeypatch):
    """A data root with a file in each tier, and a project beside it whose
    ``data`` is a link into ``append_only/``."""
    root = tmp_path / "lab"
    for d in ("immutable/p", "append_only/p/2024", "append_only/p/year=2024", "modifiable/p", "mothballed/p", "cottage/me"):
        (root / d).mkdir(parents=True)
        (root / d / "old.csv").write_text("x")
    (root / "append_only/p/old.csv").write_text("x")
    proj = tmp_path / "proj"
    (proj / "out").mkdir(parents=True)
    (proj / "old.csv").write_text("x")
    (proj / "data").symlink_to(root / "append_only/p")
    (proj / "one.csv").symlink_to(root / "append_only/p/old.csv")
    for name in ("MURMURENT_LAB_VM_ROOT", "MURMURENT_NOTEBOOK_ROOT", "MURMURENT_REMOTE_DATA_ROOTS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("MURMURENT_DATA_ROOT", str(root))
    monkeypatch.setenv("USER", "old")
    monkeypatch.setenv("PROJECT", "p")
    monkeypatch.setattr(remote_paths, "remote_roots", lambda: {})
    return {"R": str(root), "A": f"{root}/append_only/p", "I": f"{root}/immutable/p", "M": f"{root}/modifiable/p",
            "B": f"{root}/mothballed/p", "C": f"{root}/cottage/me", "P": str(proj)}


def fill(text: str, lab: dict[str, str]) -> str:
    for key, path in lab.items():
        text = text.replace(f"<{key}>", path)
    return text


def verdict(command: str, cwd: str, tool: str = "Bash") -> str:
    args = {"command": command} if tool == "Bash" else {"file_path": command, "content": "y"}
    call = {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": args, "cwd": cwd}
    return max((g.evaluate(call)["decision"] for g in (raw_guard, protected_paths, data_root_guard)), key=RANK.get)


REFUSED = [
    # a bare name after a cd
    ("cd <A> && rm old.csv", "<P>"), ("cd <A>; rm old.csv", "<P>"), ("cd <A>\nrm old.csv", "<P>"),
    ("(cd <A> && rm old.csv)", "<P>"), ("{ cd <A>; rm old.csv; }", "<P>"), ("cd '<A>' && rm ./old.csv", "<P>"),
    ("cd -- <A> && rm old.csv", "<P>"), ("cd -P <A> && rm old.csv", "<P>"), ("command cd <A> && rm old.csv", "<P>"),
    ("cd <A> 2>/dev/null && rm old.csv", "<P>"), ("cd <A> || exit 1; rm old.csv", "<P>"),
    ("if cd <A>; then rm old.csv; fi", "<P>"), ("cd <R> && rm append_only/p/old.csv", "<P>"),
    ("cd <R> && cd append_only/p && rm old.csv", "<P>"), ("cd <M> && rm ../../append_only/p/old.csv", "<P>"),
    ("pushd <A> && rm old.csv", "<P>"), ("pushd <A> && pushd /tmp && popd && rm old.csv", "<P>"),
    ("cd <A> && cd /tmp && cd - && rm old.csv", "<P>"), ("cd <A> && ls | wc -l; rm old.csv", "<P>"),
    # each way of changing a file
    ("cd <A> && rm -rf .", "<P>"), ("cd <A> && rm *", "<P>"), ("cd <A> && echo hi > old.csv", "<P>"),
    ("cd <A> && echo hi >> old.csv", "<P>"), ("cd <A> && echo hi | tee old.csv", "<P>"),
    ("cd <A> && mv old.csv /tmp/", "<P>"), ("cd <A> && cp /tmp/new.csv old.csv", "<P>"),
    ("cd <A> && sed -i s/a/b/ old.csv", "<P>"), ("cd <A> && find . -name '*.csv' -delete", "<P>"),
    ("cd <A> && find -name '*.csv' -exec rm {} \\;", "<P>"), ("cd <A> && ls | xargs rm", "<P>"),
    # what the second review found: settings, loops, and words that only look like something else
    ("rm $MURMURENT_DATA_ROOT/append_only/p/$USER.csv", "<P>"), ("cd <A> && echo x > $USER.csv", "<P>"),
    ("cd $MURMURENT_DATA_ROOT/append_only/$PROJECT && rm old.csv", "<P>"),
    ("for s in 1 2 3 4 5 6 7 8 2024; do cd <A>/$s && echo x > old.csv; done", "<P>"),
    ("for f in a b c d e f g h old; do o=<A>/$f.csv; echo x > $o; done", "<P>"),
    ("cat > /tmp/job.sh <<EOF\ncd /tmp\nls\nEOF\nrm old.csv", "<A>"), ("cd <A> && chmod -w old.csv", "<P>"),
    ("cd <A> && conda run -n env rm old.csv", "<P>"), ("cd <A> && uv run rm old.csv", "<P>"),
    ("(cd <A>; case x in x) rm old.csv;; esac)", "<P>"), ("rm d*/old.csv", "<P>"),
    ("cd <A>; for f in *.csv; do rm ${f%.csv}.csv; done", "<P>"), ("F=<A>/old.txt; echo x > ${F%.*}.csv", "<P>"),
    # what the third review found
    ("D=$(date +%F); cd <A>; rm old.csv", "<P>"), ("echo $(date) && cd <A> && rm old.csv", "<P>"),
    ("N=$(wc -l < run.sh)\ncd <A>\necho $N > old.csv", "<P>"),
    ("cd <A> && cp -f /tmp/x old.csv", "<P>"), ("cp -P /tmp/x old.csv", "<A>"), ("rsync -a -P /tmp/x old.csv", "<A>"),
    ("cp -f /tmp/x data/old.csv", "<P>"), ("sed -i -e's/a/b/' old.csv", "<A>"), ("perl -i -pe's/a/b/' old.csv", "<A>"),
    ("perl -0pi -e 's/a/b/' old.csv", "<A>"), ("sudo -u me rm old.csv", "<A>"), ("timeout -s KILL 5 rm old.csv", "<A>"),
    ("flock /tmp/l rm old.csv", "<A>"), ("time -p rm old.csv", "<A>"), ("git rm -f old.csv", "<A>"), ("git mv old.csv x.csv", "<A>"),
    ("bash -euo pipefail <<EOF\ncd <A>\nrm old.csv\nEOF", "<P>"), ("sbatch <<'EOF'\n#!/bin/bash\ncd <A>\nrm old.csv\nEOF", "<P>"),
    ("grep read /tmp/log > old.csv", "<A>"), ("(cd <A> && diff <(sort old.csv) <(sort b); rm old.csv)", "<P>"),
    ("cd <A>; for s in " + " ".join(f"n{i}" for i in range(200)) + "; do echo x > a_$s; echo x > b_$s; echo x > c_$s; done; rm old.csv", "<P>"),
    ("for i in $(seq 9); do ls; done; "
     + "; ".join(["echo x"] * 150) + "; for s in " + " ".join(f"x{i}" for i in range(60)) + " p; do cd <R>/append_only/$s && echo x > old.csv; done", "<P>"),
    ("rm $(ls /tmp/a) $(ls /tmp/b) old.csv", "<A>"), ("rm -rf $(ls /tmp/a) ../p", "<A>"), ("mv $(ls -t /tmp/w | head -1) .", "<I>"),
    ("cp `ls /tmp/w/a.csv` old.csv", "<A>"), ("cd /tmp; test -f q || cd <A>; rm old.csv", "<P>"),
    ("grep -F '[[' /tmp/n; rm old.csv", "<A>"),
    ("for s in " + " ".join(f"S{i}" for i in range(120)) + " p; do cd <R>/append_only/$s; ls $s > $s.log; rm old.csv; cd ..; done", "<P>"),
    ("for d in x <A>; do cd $d; for f in a b old; do rm $f.csv; done; done", "<P>"),
    ("scp srv:/x/new.csv old.csv", "<A>"), ("scp srv:/x/new.csv <A>/old.csv", "<P>"), ("scp srv:/x/new.csv <I>/", "<P>"),
    ("cd <A> && chmod 600 old.csv", "<P>"), ("cd <A> && truncate -s 0 old.csv", "<P>"),
    ("cd <A> && sudo rm old.csv", "<P>"), ("cd <A> && rm -rf 2024", "<P>"), ("cd <A> && rm -r year=2024", "<P>"),
    ("cd <A> && rm old.csv 2>/dev/null", "<P>"), ("cd <I> && echo a > new.csv", "<P>"),
    ("cd <I> && cp /tmp/a.csv new.csv", "<P>"), ("cd <B> && rm old.csv", "<P>"),
    # a session that is already there, or above it
    ("rm old.csv", "<A>"), ("rm append_only/p/old.csv", "<R>"), ("rm ../../append_only/p/old.csv", "<M>"),
    ("rm -rf append_only", "<R>"), ("rm -rf lab", "<R>/.."), ("cd nosuchfolder; rm old.csv", "<A>"),
    # a command text handed to a shell
    ("bash -c 'cd <A> && rm old.csv'", "<P>"), ("cd <A> && bash -c 'rm old.csv'", "<P>"),
    ("cd <A> && echo 'rm old.csv' | bash", "<P>"), ("cd <A> && eval 'rm old.csv'", "<P>"),
    ("bash <<EOF\ncd <A>\nrm old.csv\nEOF", "<P>"),
    # a variable
    ("rm $MURMURENT_DATA_ROOT/append_only/p/old.csv", "<P>"), ("rm \"${MURMURENT_DATA_ROOT}/append_only/p/old.csv\"", "<P>"),
    ("cd $MURMURENT_DATA_ROOT/append_only/p && rm old.csv", "<P>"), ("D=<A>; cd $D && rm old.csv", "<P>"),
    ("export D=<A> && rm $D/old.csv", "<P>"), ("D=<R>; E=$D/append_only; rm $E/p/old.csv", "<P>"),
    ("rm ${NOT_SET_ANYWHERE:-<A>}/old.csv", "<P>"), ("rm $(pwd)/old.csv", "<A>"), ("rm $PWD/old.csv", "<A>"),
    ("cd <A> && rm \"$(pwd)/old.csv\"", "<P>"), ("F='<A>/old.csv /tmp/x'; rm $F", "<P>"),
    ("for f in a.csv old.csv; do rm <A>/$f; done", "<P>"), ("cd <A>; for f in *.csv; do rm \"$f\"; done", "<P>"),
    ("for d in /tmp <A>; do cd $d && rm old.csv; done", "<P>"),
    ("for f in one two <A>/old.csv; do echo > $f; done", "<P>"),
    ("rm $NOT_SET_ANYWHERE<A>/old.csv", "<P>"), ("F=<A>/old.csv; rm $NOT_SET_ANYWHERE$F", "<P>"),
    # what the independent review found (25 December 2026)
    ("echo hi >& old.csv", "<A>"), ("truncate -s0 year=2024/old.csv", "<A>"), ("echo x | tee year=2024/old.csv", "<A>"),
    ("echo x | sudo tee year=2024/old.csv", "<A>"), ("chmod 600 year=2024/old.csv", "<A>"),
    ("rm old.csv ssh", "<A>"), ("rm old.csv install", "<A>"), ("rm ./install", "<A>"), ("mv old.csv install", "<A>"),
    ("D=<A> bash -c 'rm $D/old.csv'", "<P>"), ("env D=<A> bash -c 'rm $D/old.csv'", "<P>"),
    ("OUT=<A>/; rm ${OUT%/}/old.csv", "<P>"),
    ("for f in a b old.csv; do cp /tmp/$f <A>/$f; done", "<P>"),
    ("for f in a b old; do o=<A>/$f.csv; echo > $o; done", "<P>"),
    ("for f in a b old.csv; do echo x | tee <A>/$f | wc -l; done", "<P>"),
    # after a $(...)
    ("cd <A> && rm $(cat /tmp/list) old.csv", "<P>"), ("cd <A> && echo $(date) > old.csv", "<P>"),
    ("cd <A> && X=$(date) && rm old.csv", "<P>"),
    # a link in the project
    ("rm data/old.csv", "<P>"), ("rm <P>/data/old.csv", "/tmp"), ("cd data && rm old.csv", "<P>"),
    ("echo x > one.csv", "<P>"), ("sed -i s/a/b/ one.csv", "<P>"), ("find data/ -name '*.csv' -delete", "<P>"),
    ("find -L data -delete", "<P>"), ("mv data/old.csv /tmp/", "<P>"), ("rm -rf data/*", "<P>"),
]

ALLOWED = [
    # reading, and new files, in append_only/
    ("cd <A> && ls -la && head old.csv", "<P>"), ("cd <A> && head old.csv > /tmp/x.txt", "<P>"),
    ("cd <A> && echo a > new_2.csv", "<P>"), ("cd <A> && mkdir -p 3_new && cp /tmp/a.csv 3_new/a.csv", "<P>"),
    ("cd <A> && cp old.csv old_2.csv", "<P>"), ("python fit.py --out fit_3.csv > fit_3.log 2>&1", "<A>"),
    ("cd <A> && wc -l *.csv | sort -n", "<P>"), ("cd <A> && find . -name '*.csv' | xargs wc -l", "<P>"),
    ("grep -rn rm . | head", "<A>"), ("grep -c '>' old.csv", "<A>"), ("cd <I> && awk '$3 > 5' old.csv | head", "<P>"),
    ("cd <I> && awk -F, '{print $1}' old.csv > /tmp/one.txt", "<P>"), ("zcat old.fa.gz | grep -c '^>'", "<I>"), ("grep rm old.csv", "<C>"), ("cd <I> && md5sum * > /tmp/sums.txt", "<P>"),
    ("cd <I> && cp old.csv <M>/", "<P>"), ("cd <I> && rsync -av ./ <M>/copy/", "<P>"), ("git log -3 -- old.csv", "<A>"),
    # work elsewhere from a session inside the data
    ("rm /tmp/x.csv", "<A>"), ("chmod 600 /tmp/x.csv", "<A>"), ("chmod u+x /tmp/run.sh", "<A>"),
    ("chown me /tmp/x.csv", "<A>"), ("rm /tmp/x.csv 2>/dev/null", "<A>"), ("cd /tmp && rm -rf build", "<A>"),
    ("cd <P> && rm old.csv", "<A>"), ("cp old.csv /tmp/", "<A>"), ("sudo -u me rm /tmp/x", "<A>"),
    ("truncate -s 10 /tmp/x", "<A>"), ("make install 2>&1 | tail", "<A>"), ("cd <C> && (time chown -R me /tmp/x) 2>&1 | tail -3", "<P>"),
    ("rm -rf /tmp/x 2>&1", "<C>"), ("rm /tmp/x >&2", "<C>"), ("ls 2>&1 | head", "<I>"),
    ("for f in a b c; do cp old.csv /tmp/$f; echo $f > /tmp/$f.log 2>&1; done", "<A>"),
    ("sed -i 's/a/b/' /tmp/run.sh", "<A>"), ("perl -pi -e 's/a/b/' /tmp/run.sh", "<I>"),
    ("cat > run.sh <<'EOF'\ncd <A>\npython fit.py > new.log\nEOF\nchmod +x run.sh", "<P>"),
    ("python - <<'EOF'\nprint(d[d.score > 5])\nEOF", "<I>"), ("if (( n > 5 )); then ls; fi", "<I>"),
    ("[[ $f > b ]] && ls", "<I>"), ("cp /tmp/a.csv new.csv && python fit.py", "<C>"), ("docker rm my_box", "<A>"),
    ("rsync -av ./ /tmp/copy/ --exclude '*.bam'", "<I>"), ("cp -t /tmp old.csv", "<I>"), ("micromamba install -y numpy", "<I>"),
    ("mkdir -p /tmp/n_1; cd /tmp/n_1; rm -f x.tmp", "<A>"), ("ls /tmp/*.txt | xargs rm", "<A>"), ("rm $TMP_FILE_X", "<A>"),
    ("T=$(mktemp -d); cd $T; rm -f x.csv", "<A>"), ("T=$(mktemp -d)\ncd $T\nrm -f x.csv", "<A>"),
    ("rm -f $(find /tmp/w -name a); cat old.csv", "<A>"), ("cp old.csv $(mktemp -d); python fit.py", "<A>"),
    ("rm -f `find /tmp/w -name a`", "<A>"), ("rsync -av ./ /tmp/x/ --bwlimit 1000", "<I>"),
    ("rsync -avz -e 'ssh -p 22' ./ core:/x/ --timeout 60", "<I>"), ("docker ps -aq | xargs docker rm", "<A>"),
    ("find /tmp/w -name '*.bam' | grep -v sorted | xargs rm", "<A>"), ("ls -t /tmp/w/*.log | tail -n +5 | xargs rm", "<A>"),
    ("if [[ $a > 3 && $b > 2 ]]; then ls; fi", "<I>"), ("[[ ( a > b ) ]] && ls", "<I>"),
    ("ssh core bash -c 'rm old.csv'", "<A>"), ("docker exec box sh -c 'rm -f old.csv'", "<A>"),
    ("(cd /tmp && diff <(sort a) <(sort b); rm -f x.csv)", "<A>"), ("zcat old.csv | tee >(md5sum > /tmp/m) | wc -l", "<I>"),
    ("grep -rn rm . | head", "<I>"), ("truncate -cs 0 /tmp/x", "<I>"),
    ("for s in " + " ".join(f"S{i}" for i in range(200)) + "; do mkdir -p out/$s; cd out/$s; "
     "fastqc ../../raw/$s.fq > $s.log; multiqc . -n $s; cd ../..; done", "<P>"),
    ("cd <A>; ls foo || cd /tmp; rm -f x_1.csv", "<P>"),
    ("scp old.csv srv:/x/", "<I>"), ("scp srv:/x/new.csv new.csv", "<A>"), ("scp <A>/old.csv /tmp/", "<P>"),
    ("pip install numpy", "<I>"), ("conda install -y numpy", "<I>"), ("python -m pip install numpy", "<I>"),
    ("T=$(mktemp -d) && rm -rf $T", "<A>"), ("ssh other 'rm old.csv'", "<A>"), ("find /tmp/b -name x | xargs rm", "<A>"),
    ("N=$(wc -l < old.csv); echo $N > /tmp/n", "<A>"), ("wc -l $(ls old.csv)", "<C>"),
    ("source env.sh && rm -rf $NOT_SET_ANYWHERE/build", "<P>"), ("rm -rf \"$NOT_SET_ANYWHERE/\"", "<P>"),
    ("cd $(mktemp -d) && rm old.csv", "<A>"), ("cd \"$(git rev-parse --show-toplevel)\" && rm old.csv", "<A>"),
    # modifiable/ is free
    ("cd <M> && rm old.csv", "<P>"), ("rm -rf *", "<M>"), ("cd <M> && sed -i s/a/b/ old.csv", "<P>"),
    # the folder is left again
    ("cd <A> && ls && cd <P> && rm old.csv", "<P>"), ("(cd <A> && ls); rm old.csv", "<P>"),
    ("cd <A> && ls | wc -l; cd - && rm old.csv", "<P>"), ("pushd <A> && ls && popd && rm old.csv", "<P>"),
    ("bash -c 'cd <A> && ls'; rm old.csv", "<P>"), ("cat x | (cd <A> && ls); rm old.csv", "<P>"),
    # a project, and a link itself
    ("rm old.csv", "<P>"), ("rm -rf out && mkdir out", "<P>"), ("rm data", "<P>"), ("rm one.csv", "<P>"),
    ("rm -rf <P>", "/tmp"), ("mv data data_link", "<P>"), ("find data -delete", "<P>"), ("find . -name '*.pyc' -delete", "<P>"),
    ("for f in a b c; do rm $f.txt; done", "<P>"), ("ls *.tmp | xargs rm", "<P>"), ("git rm old.csv", "<P>"),
    ("ls | while read f; do rm \"$f\"; done", "<P>"),
    # nothing to follow
    ("", "<P>"), ("ls", ""), ("rm old.csv", ""), ("cd", "<A>"), ("echo 'oops", "<P>"), ("popd", "<P>"),
]


@pytest.mark.parametrize("command,cwd", REFUSED)
def test_a_short_path_to_a_governed_file_is_refused(lab, command, cwd):
    assert verdict(fill(command, lab), fill(cwd, lab)) == "deny"


@pytest.mark.parametrize("command,cwd", ALLOWED)
def test_ordinary_work_is_left_alone(lab, command, cwd):
    assert verdict(fill(command, lab), fill(cwd, lab)) == "allow"


def test_a_delete_elsewhere_under_the_root_still_asks(lab):
    assert verdict(f"cd {lab['C']} && rm old.csv", lab["P"]) == "ask"


def test_file_tools_follow_links_and_short_paths(lab):
    assert verdict("old.csv", lab["A"], "Write") == "deny"
    assert verdict(lab["P"] + "/data/old.csv", "/tmp", "Write") == "deny"
    assert verdict(lab["P"] + "/one.csv", "/tmp", "Edit") == "deny"
    assert verdict(lab["P"] + "/data/new.csv", "/tmp", "Write") == "allow"
    assert verdict(lab["P"] + "/old.csv", "/tmp", "Write") == "allow"


def test_a_data_root_reached_through_a_link(lab, tmp_path, monkeypatch):
    """The session's folder is given as it really lies on disk, the root by its link."""
    (tmp_path / "short").symlink_to(lab["R"])
    monkeypatch.setenv("MURMURENT_DATA_ROOT", str(tmp_path / "short"))
    assert verdict("rm old.csv", lab["A"]) == "deny"
    assert verdict(f"rm {lab['A']}/old.csv", "/tmp") == "deny"


def test_a_link_out_of_a_governed_folder_does_not_loosen_the_rule(lab):
    (Path(lab["A"]) / "elsewhere").symlink_to(lab["M"])
    assert verdict("rm elsewhere/old.csv", lab["A"]) == "deny"


def test_the_reason_names_the_file_in_full(lab):
    call = {"tool_name": "Bash", "tool_input": {"command": f"cd {lab['A']} && rm old.csv"}, "cwd": lab["P"]}
    reason = protected_paths.evaluate(call)["reason"]
    assert f"{lab['A']}/old.csv" in reason and "in full" in reason


def test_a_command_for_another_machine_is_followed_there(lab, monkeypatch):
    monkeypatch.setattr(remote_paths, "remote_roots", lambda: {"srv": "/data/lab"})
    monkeypatch.setattr(remote_paths, "REMOTE_EXISTS", lambda host, path: True)
    assert verdict("ssh srv 'cd /data/lab/append_only/p && rm old.csv'", lab["P"]) == "deny"
    assert verdict("ssh srv 'rm $MURMURENT_DATA_ROOT/append_only/p/old.csv'", lab["P"]) == "deny"
    assert verdict("ssh srv 'cd /tmp && rm old.csv'", lab["A"]) == "allow"


def test_a_long_command_is_judged_quickly(lab):
    names = " ".join(f"f{i}.csv" for i in range(1000))
    started = time.monotonic()
    assert verdict(f"for f in {names}; do rm $f; done", lab["P"]) == "allow"
    assert verdict(f"cd {lab['P']}; rm {names}", lab["P"]) == "allow"
    assert verdict("; ".join(["cd /nosuch", "ls"] * 200), lab["P"]) == "allow"
    assert time.monotonic() - started < 15


def test_a_setting_that_is_no_folder_is_never_shown(lab, monkeypatch):
    monkeypatch.setenv("SOME_SETTING", "xoxb-sentinel")
    monkeypatch.setenv("SOME_TOKEN", "/xoxb-sentinel")
    for name in ("SOME_SETTING", "SOME_TOKEN"):
        for command in (f"cd {lab['A']} && rm ${name}", f"rm $MURMURENT_DATA_ROOT/append_only/p/${name}",
                        f"rm $MURMURENT_DATA_ROOT/cottage/${name}"):
            call = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": lab["P"]}
            for guard in (raw_guard, protected_paths, data_root_guard):
                assert "sentinel" not in str(guard.evaluate(call))


def test_what_follows_an_ssh_runs_here(lab, monkeypatch):
    monkeypatch.setattr(remote_paths, "remote_roots", lambda: {"srv": "/data/lab"})
    monkeypatch.setattr(remote_paths, "REMOTE_EXISTS", lambda host, path: True)
    assert verdict("ssh srv 'cd /data/lab/immutable/p && md5sum *' > sums.txt", lab["P"]) == "allow"
    assert verdict("ssh srv 'cd /data/lab/append_only/p && ls' > l.txt && rm l.txt", lab["P"]) == "allow"


def test_a_long_loop_and_a_long_text_are_judged_quickly(lab):
    steps = "; ".join(f"step{i} --in raw/${{s}}.fq.gz --out out/${{s}}.{i}.bam 2> logs/${{s}}.{i}.log" for i in range(30))
    names = " ".join(f"s{i}" for i in range(64))
    started = time.process_time()
    for cwd in (lab["A"], lab["P"]):
        for guard in (raw_guard, protected_paths, data_root_guard):
            guard.evaluate({"tool_name": "Bash", "tool_input": {"command": f"for s in {names}; do {steps}; done"}, "cwd": cwd})
    assert time.process_time() - started < 20


def test_another_machine_is_asked_a_few_times(lab, monkeypatch):
    asked = []
    monkeypatch.setattr(remote_paths, "remote_roots", lambda: {"srv": "/data/lab"})
    monkeypatch.setattr(remote_paths, "REMOTE_EXISTS", lambda host, path: asked.append(path) or False)
    names = " ".join(f"a{i}" for i in range(40))
    assert verdict(f"ssh srv 'for f in {names}; do echo x > /data/lab/append_only/p/$f; done'", lab["P"]) == "allow"
    assert len(asked) <= 3 * (_follow.MAX_LOOP_NAMES_FAR + 2)


def test_a_variable_filled_in_before_a_command_is_sent(lab, monkeypatch):
    monkeypatch.setattr(remote_paths, "remote_roots", lambda: {"srv": "/data/lab"})
    monkeypatch.setattr(remote_paths, "REMOTE_EXISTS", lambda host, path: True)
    for command in ('D=/data/lab/append_only/p; ssh srv "rm $D/old.csv"', 'D=/data/lab/append_only/p; ssh srv "cd $D && rm old.csv"',
                    'D=/data/lab/append_only/p; ssh srv "rm $D/old.csv"; D=/tmp', "scp /tmp/a srv:/data/lab/append_only/p/old.csv 2>&1",
                    "for f in a b c d e old.csv; do scp /tmp/$f srv:/data/lab/append_only/p/$f; done",
                    'F=old.csv; ssh srv "cd /data/lab/append_only/p && rm $F"', "D=/data/lab/append_only/p; scp /tmp/a srv:$D/old.csv"):
        assert verdict(command, lab["P"]) == "deny", command


def test_odd_text_is_never_let_through_by_a_crash(lab):
    grows = "A=xxxxxxxxxx; " + ("A=" + "$A" * 10 + "; ") * 9 + "rm $A"
    for tail in ("cd 'a\x00b'; rm x", "ssh h true; X='~a\x00b'", grows):
        assert verdict(f"rm {lab['C']}/old.csv; {tail}", lab["P"]) in ("ask", "deny")
        assert verdict(f"cd {lab['A']} && rm old.csv; {tail}", lab["P"]) == "deny"
        assert verdict(tail, lab["P"]) == "allow"


def test_a_command_too_long_to_follow_is_refused(lab, monkeypatch):
    monkeypatch.setattr(_follow, "MAX_COMMANDS", 3)
    many = "cd {}; for i in 1 2 3 4 5; do echo x > new_$i.csv; done"
    assert verdict(many.format(lab["C"]), lab["P"]) == "allow"          # new files are no reason to stop
    assert verdict(many.format(lab["A"]), lab["P"]) == "allow"
    assert verdict(f"cd {lab['A']}; ls a1 a2 | xargs rm; for i in 1 2 3 4 5; do rm n_$i; done", lab["P"]) == "deny"


def test_a_setting_that_may_be_a_secret_is_not_shown(lab, monkeypatch):
    monkeypatch.setenv("DATABASE_LINK", "postgres://me:hidden//word@host/db")
    monkeypatch.setenv("WEB_COOKIE", "zzhiddenword")
    for tail in ("$DATABASE_LINK", "$WEB_COOKIE", "${WEB_COOKIE#zz}"):
        for guard in (raw_guard, protected_paths, data_root_guard):
            answer = guard.evaluate({"tool_name": "Bash", "tool_input": {"command": f"rm {lab['A']}/{tail}"}, "cwd": lab["P"]})
            assert "hidden" not in answer.get("reason", "")


def test_a_data_root_with_a_space_in_its_path(tmp_path, monkeypatch):
    held = tmp_path / "lab data" / "append_only" / "p"
    held.mkdir(parents=True)
    (held / "old.csv").write_text("x")
    monkeypatch.setenv("MURMURENT_DATA_ROOT", str(tmp_path / "lab data"))
    assert verdict('rm "$MURMURENT_DATA_ROOT/append_only/p/old.csv"', str(tmp_path)) == "deny"


def test_a_failure_to_follow_refuses(lab, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError
    monkeypatch.setattr(_follow, "spelled_out", broken)
    assert verdict("ls", lab["P"]) == "deny"
