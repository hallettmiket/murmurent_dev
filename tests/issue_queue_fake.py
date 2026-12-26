"""A stand-in for GitHub, for the issue queue's tests. No network: every ``gh``
command the queue runs is answered from the small state kept here, and every
command is recorded in ``calls``. ``git`` commands go to the real ``git``, in
whatever temporary repository the test made, except the question "where does
origin point", which is answered as if the remote were on GitHub."""
from __future__ import annotations

import base64
import datetime as dt
import email.utils
import json
import os
import subprocess
import urllib.parse
from pathlib import Path
from types import SimpleNamespace

from murmurent.core import issue_queue as q
from murmurent.core import queue_text as qt

#: Kept from before any test swaps ``subprocess.run`` for a stand-in.
_REAL_RUN = subprocess.run
BASE = dt.datetime(2026, 12, 25, 10, 0, 0, tzinfo=dt.timezone.utc)
MARKER_ON = "murmurent: 1\nlab: mh\nqueue: on\n"
REVIEW_RULE = {"type": "pull_request", "parameters": {"required_approving_review_count": 1}}


def at(minutes: float = 0) -> dt.datetime:
    return BASE + dt.timedelta(minutes=minutes)


def when(minutes: float = 0) -> str:
    return at(minutes).strftime("%Y-%m-%dT%H:%M:%SZ")


class FakeHub:
    """``runner`` for ``gh`` (answered here) and ``git`` (the real one).
    ``minute`` is GitHub's clock, in minutes after ``BASE``."""

    def __init__(self, login: str = "tim"):
        self.calls: list[list[str]] = []
        self.inputs: list[str | None] = []
        self.envs: list[dict | None] = []
        self.login = login
        self.permissions = {"tim": "write", "pi": "admin", "bob": "write", "eve": "read"}
        self.repo = {"default_branch": "main", "private": True, "permissions": {"push": True}}
        self.files: dict[str, str] = {".murmurent.yaml": MARKER_ON, ".gitignore": "*.log\n"}
        self.rules: list[dict] = [REVIEW_RULE]
        self.protection: dict | None = None      # a branch protection rule, when readable
        self.branch_protected = False
        self.labels: set[str] = set(q.QUEUE_LABELS)
        self.issues: dict[int, dict] = {}
        self.remote_branches: set[str] = set()
        self.pulls: list[dict] = []
        self.drafts_supported = True
        self.remote_url = "git@github.com:o/n.git"   # where git says a push would go
        self.minute = 200.0
        self.next_id = 5000
        self.rival_on_claim: dict | None = None  # a comment that got in first
        self.no_gh = False
        self.fail: dict[str, str] = {}           # part of a path -> the error gh prints
        self.raw: dict[str, str] = {}            # part of a path -> exactly this answer
        self.hide_newest_for = 0                 # this many reads miss the newest comment
        self.page_size = 100                     # comments per page (several pages are joined)

    # ---- building the state ---------------------------------------------------------------
    def add(self, number, title="Add a QC table", body="Please add it.", labels=(q.LABEL_READY,),
            state="open", pull_request=False):
        self.issues[number] = {"number": number, "title": title, "body": body,
                               "labels": list(labels), "comments": [], "state": state,
                               "pull_request": pull_request}
        return self.issues[number]

    def comment(self, number, body, minutes, login="pi", edited=False):
        self.next_id += 1
        c = {"id": self.next_id, "created_at": when(minutes),
             "updated_at": when(minutes + (5 if edited else 0)), "login": login, "body": body}
        self.issues[number]["comments"].append(c)
        return c

    def stamp(self, number, minutes=1, login="pi", edited=False, fingerprint=None):
        i = self.issues[number]
        mark = q.marker(q.KIND_READY, date="2026-12-25",
                        sha256=fingerprint or qt.fingerprint(i["title"], i["body"]))
        return self.comment(number, f"Marked ready.\n\n{mark}", minutes, login, edited)

    def claim(self, number, minutes, login="bob", claim_id="rival", lease_min=240, edited=False,
              renews=""):
        extra = {"renews": renews} if renews else {}
        return self.comment(number, "Claimed.\n\n" + q.marker(
            q.KIND_CLAIM, id=claim_id, lease_min=lease_min, **extra), minutes, login, edited)

    def release(self, number, minutes, login="bob", claim_id="rival"):
        return self.comment(number, q.marker(q.KIND_RELEASE, id=claim_id), minutes, login)

    def result(self, number, minutes, result=q.RESULT_REVIEW, login="bob", claim_id="rival"):
        """A result, with the claim it ends just before it when the issue has
        none of that id: a result counts only from the account whose claim
        it names."""
        if not any(m.get("id") == claim_id for m in self.marks(number, q.KIND_CLAIM)):
            self.claim(number, minutes - 0.01, login=login, claim_id=claim_id)
        return self.comment(number, q.marker(q.KIND_RESULT, id=claim_id, result=result),
                            minutes, login)

    # ---- answers --------------------------------------------------------------------------
    @staticmethod
    def _ok(out=""):
        return SimpleNamespace(returncode=0, stdout=out, stderr="")

    @staticmethod
    def _fail(msg, code=1, out=""):
        return SimpleNamespace(returncode=code, stdout=out, stderr=msg)

    def _json(self, value):
        return self._ok(json.dumps(value))

    def _not_found(self, what="Not Found"):
        return self._fail(f"gh: {what} (HTTP 404)", out=json.dumps({"message": what}))

    def __call__(self, cmd, **kw):
        self.calls.append(list(cmd))
        self.inputs.append(kw.get("input"))
        self.envs.append(kw.get("env"))
        if cmd[0] == "git":
            if cmd[1:3] == ["remote", "get-url"]:
                return self._ok(self.remote_url + "\n")
            kept = {k: v for k, v in kw.items() if k in (
                "capture_output", "text", "timeout", "cwd", "input", "env")}
            if cmd[1] == "fetch":
                # The queue fetches from GitHub's own address, written out.
                # Here that is the folder the clone was made from.
                done = _REAL_RUN(["git", "config", "--local", "--get-all", "remote.origin.url"],
                                 capture_output=True, text=True, cwd=kw.get("cwd"), env=_plain())
                where = (done.stdout.strip().splitlines() or [""])[0]
                if not where or not Path(where).is_dir():
                    return self._fail("fatal: the stand-in for GitHub was not found")
                cmd = [where if q.github_address(part) else part for part in cmd]
            if cmd[1] == "push":
                # The queue pushes from a new repository whose one address is
                # GitHub's. Here GitHub is the folder the clone was made from,
                # and nothing may reach the real one.
                where = _local_origin(kw.get("cwd"))
                if not where or q.PUSH_REMOTE not in cmd:
                    return self._fail("fatal: the stand-in for GitHub was not found")
                cmd = [where if part == q.PUSH_REMOTE else part for part in cmd]
            return _REAL_RUN(cmd, **kept)
        if self.no_gh:
            raise FileNotFoundError("gh")
        args = list(cmd[1:])
        if args[0] != "api":
            return self._fail("unexpected gh command")
        args = args[1:]
        headers = "-i" in args
        method = args[args.index("--method") + 1] if "--method" in args else "GET"
        body = json.loads(kw["input"]) if "--input" in args and kw.get("input") else None
        path = next(a for a in args if not a.startswith("-") and a not in (method,))
        for part, message in self.fail.items():      # "POST issues/42" or just "issues/42"
            verb, _, rest = part.partition(" ")
            if (rest in path and verb == method) if rest else part in path:
                return self._fail(message)
        for part, text in self.raw.items():
            if part in path:
                return self._ok(text)
        answer = self._rest(path, method, body)
        if headers and answer.returncode == 0:
            stamp = email.utils.format_datetime(at(self.minute), usegmt=True)
            answer.stdout = (f"HTTP/2.0 200 OK\r\nContent-Type: application/json\r\n"
                             f"Date: {stamp}\r\n\r\n{answer.stdout}")
        return answer

    def _issue_json(self, i):
        d = {"number": i["number"], "title": i["title"], "body": i["body"], "state": i["state"],
             "html_url": f"https://github.com/o/n/issues/{i['number']}",
             "labels": [{"name": x} for x in i["labels"]]}
        if i["pull_request"]:
            d["pull_request"] = {"url": "x"}
        return d

    def _comment_json(self, number, c):
        return {"id": c["id"], "created_at": c["created_at"], "updated_at": c["updated_at"],
                "author_association": "NONE", "user": {"login": c["login"]}, "body": c["body"],
                "html_url": f"https://github.com/o/n/issues/{number}#issuecomment-{c['id']}"}

    def _rest(self, path, method, body):
        path, _, query = path.partition("?")
        if path == "user":
            return self._json({"login": self.login})
        parts = path.split("/")          # repos o n ...
        tail = parts[3:]
        if not tail:
            return self._json(self.repo)
        if tail[0] == "contents":
            name = "/".join(tail[1:])
            if name not in self.files:
                return self._not_found()
            return self._json({"type": "file", "encoding": "base64",
                               "content": base64.encodebytes(
                                   self.files[name].encode()).decode()})
        if tail[:2] == ["rules", "branches"]:
            return self._json(self.rules)
        if tail[0] == "branches":
            if tail[-1] == "protection":
                return self._json(self.protection) if self.protection is not None \
                    else self._not_found()
            return self._json({"name": tail[1], "protected": self.branch_protected})
        if tail[0] == "collaborators":
            level = self.permissions.get(tail[1])
            if level is None:
                return self._not_found()
            return self._json({"permission": level, "user": {"login": tail[1]}})
        if tail[0] == "labels":
            if method == "POST":
                if body["name"] in self.labels:
                    return self._fail("gh: Validation Failed (HTTP 422)")
                self.labels.add(body["name"])
                return self._json(body)
            return self._json([{"name": x} for x in sorted(self.labels)])
        if tail[:3] == ["git", "ref", "heads"]:
            branch = "/".join(tail[3:])
            return self._json({"ref": f"refs/heads/{branch}"}) \
                if branch in self.remote_branches else self._not_found()
        if tail[0] == "pulls":
            return self._pulls(query, method, body)
        if tail == ["issues", "comments"]:         # the repository's comments, all issues
            since = urllib.parse.unquote(dict(
                pair.split("=", 1) for pair in query.split("&") if "=" in pair).get("since", ""))
            rows = []
            for number, issue in sorted(self.issues.items()):
                for c in issue["comments"]:
                    if c["updated_at"] >= since:
                        row = self._comment_json(number, c)
                        row["issue_url"] = f"https://api.github.com/repos/o/n/issues/{number}"
                        rows.append(row)
            return self._json(rows)
        if tail == ["issues"]:
            return self._json([self._issue_json(i) for _, i in sorted(self.issues.items())
                               if i["state"] == "open"])
        number = int(tail[1])
        issue = self.issues.get(number)
        if issue is None:
            return self._not_found()
        if len(tail) == 2:
            return self._json(self._issue_json(issue))
        what = tail[2]
        if what == "comments":
            if method == "POST":
                return self._post_comment(number, issue, body)
            shown = issue["comments"]
            if self.hide_newest_for > 0:            # GitHub's list lags behind a write
                self.hide_newest_for -= 1
                shown = shown[:-1]
            rows = [self._comment_json(number, c) for c in shown]
            pages = [rows[n:n + self.page_size] for n in range(0, len(rows), self.page_size)]
            return self._ok("".join(json.dumps(p) for p in pages) or "[]")
        if what == "labels":
            if method == "DELETE":
                label = tail[3]
                if label not in issue["labels"]:
                    return self._not_found("Label does not exist")
                issue["labels"].remove(label)
                return self._ok("[]")
            for label in body["labels"]:
                self.labels.add(label)
                if label not in issue["labels"]:
                    issue["labels"].append(label)
            return self._json([{"name": x} for x in issue["labels"]])
        return self._fail("unexpected path")

    def _post_comment(self, number, issue, body):
        text = body["body"]
        mark = q.read_marker_line(text)
        if self.rival_on_claim and mark and mark["kind"] == q.KIND_CLAIM:
            rival, self.rival_on_claim = self.rival_on_claim, None
            self.claim(number, self.minute - 0.5, **rival)
        c = self.comment(number, text, self.minute, self.login)
        self.minute += 0.5
        return self._json(self._comment_json(number, c))

    def _pulls(self, query, method, body):
        if method == "POST":
            if body.get("draft") and not self.drafts_supported:
                return self._fail("gh: Validation Failed (HTTP 422)", out=json.dumps({
                    "message": "Validation Failed", "errors": [
                        {"message": "Draft pull requests are not supported in this repository."}]}))
            number = 57 + len(self.pulls)
            pull = {"number": number, "html_url": f"https://github.com/o/n/pull/{number}",
                    "state": "open", **body, "head": {"ref": body["head"]}}
            self.pulls.append(pull)
            self.issues[number] = {"number": number, "title": body["title"], "body": "",
                                   "labels": [], "comments": [], "state": "open",
                                   "pull_request": True}
            return self._json(pull)
        return self._json([p for p in self.pulls if f":{p['head']['ref']}" in query
                           or "head=" not in query])

    # ---- what the tests ask ---------------------------------------------------------------
    def writes(self):
        """Every command that changed something on GitHub or pushed."""
        out = []
        for c in self.calls:
            if c[0] == "git" and c[1] == "push":
                out.append(c)
            elif c[0] == "gh" and "--method" in c:
                out.append(c)
        return out

    def marks(self, number, kind=None):
        found = [q.read_marker_line(c["body"]) for c in self.issues[number]["comments"]]
        return [m for m in found if m and (kind is None or m["kind"] == kind)]


# ---- a real temporary repository ----------------------------------------------------------

WHO = ["-c", "user.name=Test", "-c", "user.email=test@example.invalid"]


def _plain():
    """The surroundings without any ``GIT_`` variable a test has set."""
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def _local_origin(folder):
    """The folder that stands for GitHub, found from the repository a push is
    made from: that repository borrows the clone's files, and the clone's
    own ``origin`` is the folder."""
    try:
        store = (Path(folder) / "objects" / "info" / "alternates").read_text().strip()
    except (OSError, TypeError):
        return ""
    done = _REAL_RUN(["git", "--git-dir", str(Path(store).parent), "config", "--local",
                      "--get-all", "remote.origin.url"], capture_output=True, text=True,
                     env=_plain())
    where = (done.stdout.strip().splitlines() or [""])[0]
    return where if where and Path(where).is_dir() else ""


def git(cwd, *args, ok=True):
    """Run the real git, whatever a test has put in place of ``subprocess.run``."""
    done = _REAL_RUN(["git", *WHO, *args], cwd=str(cwd), capture_output=True, text=True)
    if ok:
        assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def commit(folder, name, text, message):
    target = folder / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text)
    git(folder, "add", "-A")
    git(folder, "commit", "-q", "-m", message)
    return git(folder, "rev-parse", "HEAD")


def make_clone(tmp_path, ignore=True):
    """A clone named ``repo`` with one commit on main, and a bare origin
    beside it that stands for the repository on GitHub."""
    origin = tmp_path / "origin.git"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    folder = tmp_path / "repo"
    git(tmp_path, "init", "-q", "-b", "main", str(folder))
    (folder / ".murmurent.yaml").write_text("# the marker\nmurmurent: 1\nlab: mh\n")
    (folder / ".gitignore").write_text("*.log\n" + (".claude/worktrees/\n" if ignore else ""))
    (folder / "README.md").write_text("# repo\n")
    git(folder, "add", "-A")
    git(folder, "commit", "-q", "-m", "first")
    git(folder, "remote", "add", "origin", str(origin))
    git(folder, "push", "-q", "-u", "origin", "main")
    return folder
