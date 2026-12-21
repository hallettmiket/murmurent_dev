#!/usr/bin/env python3
"""
Purpose: Where the lookout's reports live (`murmurent lookout report`, and
         scripts/lookout_reports.py where murmurent is not installed). A report is a GitHub Discussion in the repository's
         "Lookout" category when the repository has Discussions turned on and that category
         exists; otherwise it is an issue labelled `lookout`, as before. Reading lists both, so
         older reports filed as issues stay part of the lookout's memory. Only the `gh` command
         is needed, so the scheduled cloud run (which has no `murmurent` command) can use it.
         Discussions are created through GraphQL, one of GitHub's two programming interfaces.
         Some machines are refused it (a Claude Code cloud session is one). There the report
         is read through the other interface (REST) and filed as an issue labelled `lookout`,
         with a line saying so; `move-issues`, run from a member's own computer, then turns it
         into a discussion.
Author: Mike Hallett (with Claude Code)
Date: 2026-12-16
Input: the repository (from --repo, or the current folder's GitHub remote), a signed-in `gh`.
Output: `where`: "discussion <category url>" or "issue <label url>".
        `list [--limit N] [--json]`: the newest reports first, one per line: date, kind,
        number, title, url. `--json` prints them as a list.
        `view <url>`: the report's title, body and comments.
        `post --title T --body-file F`: files the report and prints its url.
        `comment <url> --body-file F`: adds a comment to that report and prints its url.
        `move-issues [--dry-run]`: copies each open issue labelled `lookout` into a new
        discussion (title, body, comments, a link back), comments on the issue with the new
        address and closes it. Needs the Lookout category.
Usage: murmurent lookout report list --limit 5
       murmurent lookout report post --title "Lookout: 2026-12-18: ..." --body-file r.md
       This module uses only the standard library, so scripts/lookout_reports.py can load it
       by path on a machine without murmurent.
       GitHub has no command for creating a discussion category: a maintainer adds "Lookout"
       once, in the repository's Discussions page (docs/lookout.md, "Where the reports go").
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

CATEGORY = "Lookout"
LABEL = "lookout"
_REMOTE = re.compile(r"github\.com[:/]+([^/\s]+)/([^/\s]+?)(?:\.git)?/?$")


class ReportError(RuntimeError):
    pass


class GraphqlRefused(ReportError):
    """This machine may not use GitHub's GraphQL interface at all."""


def _gh(args: list[str], runner=None) -> str:
    runner = runner or subprocess.run
    try:
        r = runner(["gh", *args], capture_output=True, text=True, timeout=60)
    except FileNotFoundError:
        raise ReportError("the gh command is not installed")
    if r.returncode != 0:
        msg = (r.stderr or "").strip().splitlines()
        raise ReportError("gh failed: " + (msg[-1] if msg else "no message"))
    return r.stdout or ""


def _graphql(query: str, variables: dict, runner=None) -> dict:
    args = ["api", "graphql", "-f", f"query={query}"]
    for k, v in variables.items():
        args += ["-F" if isinstance(v, int) else "-f", f"{k}={v}"]
    try:
        data = json.loads(_gh(args, runner) or "{}")
    except ReportError as exc:
        if "graphql is not available" in str(exc).lower():
            raise GraphqlRefused(str(exc)) from None
        raise
    if data.get("errors"):
        raise ReportError("GitHub said: " + data["errors"][0].get("message", "error"))
    return data.get("data") or {}


def repo_slug(repo: str | None = None, runner=None,
              cwd: str | None = None) -> tuple[str, str]:
    if repo:
        owner, _, name = repo.partition("/")
        if owner and name:
            return owner, name
        raise ReportError(f"--repo must look like owner/name, not {repo!r}")
    runner = runner or subprocess.run
    try:
        url = runner(["git", "remote", "get-url", "origin"], capture_output=True,
                     text=True, timeout=10, cwd=cwd).stdout.strip()
    except FileNotFoundError:
        url = ""
    m = _REMOTE.search(url)
    if not m:
        raise ReportError("this folder has no GitHub remote; pass --repo owner/name")
    return m.group(1), m.group(2)


def _rest(path: str, runner=None, fields: dict | None = None):
    args = ["api", path]
    for k, v in (fields or {}).items():
        args += ["-f", f"{k}={v}"]
    return json.loads(_gh(args, runner) or "null")


def _note(text: str) -> None:
    print(f"lookout_reports: {text}", file=sys.stderr)


def _rest_list(owner: str, name: str, limit: int, runner=None) -> list[dict]:
    """The reports, read without GraphQL: discussions in the Lookout category
    (REST can read them, not create them) and issues labelled lookout."""
    out: list[dict] = []
    try:
        found = _rest(f"repos/{owner}/{name}/discussions?per_page=100", runner) or []
    except ReportError:
        found = []      # Discussions turned off, or not readable here: the issues still are
    for d in found:
        if ((d.get("category") or {}).get("name") or "").strip().lower() == CATEGORY.lower():
            out.append({"number": d["number"], "title": d["title"], "url": d["html_url"],
                        "createdAt": d["created_at"], "kind": "discussion"})
    issues = _rest(f"repos/{owner}/{name}/issues?labels={LABEL}&state=all&per_page={min(limit, 100)}",
                   runner) or []
    out += [{"number": i["number"], "title": i["title"], "url": i["html_url"],
             "createdAt": i["created_at"], "kind": "issue"}
            for i in issues if "pull_request" not in i]
    out.sort(key=lambda r: r.get("createdAt") or "", reverse=True)
    return out[:limit]


def where(owner: str, name: str, runner=None) -> dict:
    """The repository's id, and the Lookout category's id when Discussions has one."""
    q = ("query($o:String!,$n:String!){repository(owner:$o,name:$n){id url "
         "hasDiscussionsEnabled discussionCategories(first:50){nodes{id name slug}}}}")
    r = _graphql(q, {"o": owner, "n": name}, runner).get("repository") or {}
    if not r:
        raise ReportError(f"GitHub does not show the repository {owner}/{name}")
    cat = None
    if r.get("hasDiscussionsEnabled"):
        for c in (r.get("discussionCategories") or {}).get("nodes") or []:
            if (c.get("name") or "").strip().lower() == CATEGORY.lower():
                cat = c
                break
    return {"repo_id": r["id"], "url": r.get("url") or f"https://github.com/{owner}/{name}",
            "discussions": bool(r.get("hasDiscussionsEnabled")), "category": cat}


def list_reports(owner: str, name: str, limit: int = 10, runner=None) -> list[dict]:
    """Discussions in the Lookout category and issues labelled lookout, newest first."""
    try:
        w = where(owner, name, runner)
    except GraphqlRefused:
        return _rest_list(owner, name, limit, runner)
    out: list[dict] = []
    if w["category"]:
        q = ("query($o:String!,$n:String!,$c:ID!,$k:Int!){repository(owner:$o,name:$n){"
             "discussions(first:$k,categoryId:$c,orderBy:{field:CREATED_AT,direction:DESC}){"
             "nodes{number title url createdAt}}}}")
        d = _graphql(q, {"o": owner, "n": name, "c": w["category"]["id"], "k": limit}, runner)
        for n in ((d.get("repository") or {}).get("discussions") or {}).get("nodes") or []:
            out.append({**n, "kind": "discussion"})
    issues = json.loads(_gh(["issue", "list", "--repo", f"{owner}/{name}", "--label", LABEL,
                             "--state", "all", "--limit", str(limit),
                             "--json", "number,title,url,createdAt"], runner) or "[]")
    out += [{**i, "kind": "issue"} for i in issues]
    out.sort(key=lambda r: r.get("createdAt") or "", reverse=True)
    return out[:limit]


def _discussion_number(url: str) -> int | None:
    m = re.search(r"/discussions/(\d+)", url)
    return int(m.group(1)) if m else None


def view(owner: str, name: str, url: str, runner=None) -> str:
    num = _discussion_number(url)
    if num is None:
        return _gh(["issue", "view", url, "--comments"], runner)
    q = ("query($o:String!,$n:String!,$k:Int!){repository(owner:$o,name:$n){discussion(number:$k){"
         "title url createdAt body comments(first:100){nodes{createdAt body}}}}}")
    try:
        d = (_graphql(q, {"o": owner, "n": name, "k": num}, runner).get("repository") or {}
             ).get("discussion")
    except GraphqlRefused:
        r = _rest(f"repos/{owner}/{name}/discussions/{num}", runner) or {}
        notes = _rest(f"repos/{owner}/{name}/discussions/{num}/comments?per_page=100", runner) or []
        d = r and {"title": r["title"], "url": r["html_url"], "createdAt": r["created_at"],
                   "body": r.get("body"),
                   "comments": {"nodes": [{"createdAt": c["created_at"], "body": c.get("body")}
                                          for c in notes]}}
    if not d:
        raise ReportError(f"no discussion at {url}")
    parts = [f"title: {d['title']}", f"url: {d['url']}", f"created: {d['createdAt']}", "",
             d.get("body") or ""]
    for c in (d.get("comments") or {}).get("nodes") or []:
        parts += ["", f"--- comment, {c['createdAt']}", c.get("body") or ""]
    return "\n".join(parts) + "\n"


def post(owner: str, name: str, title: str, body: str, runner=None) -> str:
    try:
        w = where(owner, name, runner)
    except GraphqlRefused:
        # A discussion cannot be created without GraphQL. An issue can, and the
        # report is worth more filed than lost.
        _note(f"this machine may not create a discussion, so the report is filed as an issue "
              f"labelled {LABEL}; from your own computer, 'murmurent lookout report move-issues' "
              "turns it into a discussion")
        made = _rest(f"repos/{owner}/{name}/issues", runner,
                     {"title": title, "body": body, "labels[]": LABEL}) or {}
        if not made.get("html_url"):
            raise ReportError("GitHub did not say where the issue is")
        return made["html_url"]
    if w["category"]:
        m = ("mutation($r:ID!,$c:ID!,$t:String!,$b:String!){createDiscussion(input:"
             "{repositoryId:$r,categoryId:$c,title:$t,body:$b}){discussion{url}}}")
        d = _graphql(m, {"r": w["repo_id"], "c": w["category"]["id"], "t": title, "b": body},
                     runner)
        return d["createDiscussion"]["discussion"]["url"]
    return _gh(["issue", "create", "--repo", f"{owner}/{name}", "--label", LABEL,
                "--title", title, "--body", body], runner).strip()


def comment(owner: str, name: str, url: str, body: str, runner=None) -> str:
    num = _discussion_number(url)
    if num is None:
        return _gh(["issue", "comment", url, "--body", body], runner).strip()
    q = "query($o:String!,$n:String!,$k:Int!){repository(owner:$o,name:$n){discussion(number:$k){id}}}"
    try:
        d = (_graphql(q, {"o": owner, "n": name, "k": num}, runner).get("repository") or {}
             ).get("discussion")
    except GraphqlRefused:
        raise ReportError("this machine may not comment on a discussion (GitHub's GraphQL "
                          "interface is refused here); add the comment from your own computer") from None
    if not d:
        raise ReportError(f"no discussion at {url}")
    m = ("mutation($d:ID!,$b:String!){addDiscussionComment(input:{discussionId:$d,body:$b})"
         "{comment{url}}}")
    return _graphql(m, {"d": d["id"], "b": body}, runner)["addDiscussionComment"]["comment"]["url"]


def move_issues(owner: str, name: str, dry_run: bool = False, runner=None) -> list[str]:
    """Copy each open lookout issue into a discussion, then close the issue with a link."""
    w = where(owner, name, runner)
    if not w["category"]:
        raise ReportError(f"{owner}/{name} has no Discussions category named {CATEGORY}; "
                          "add it on the repository's Discussions page first")
    issues = json.loads(_gh(["issue", "list", "--repo", f"{owner}/{name}", "--label", LABEL,
                             "--state", "open", "--limit", "100",
                             "--json", "number,title,url,createdAt,body,comments"], runner) or "[]")
    issues.sort(key=lambda i: i.get("createdAt") or "")
    done = []
    for i in issues:
        body = (f"*Moved from issue #{i['number']} ({i['url']}), filed "
                f"{(i.get('createdAt') or '')[:10]}.*\n\n{i.get('body') or ''}")
        for c in i.get("comments") or []:
            body += (f"\n\n---\n*Comment from the issue, "
                     f"{(c.get('createdAt') or '')[:10]}:*\n\n{c.get('body') or ''}")
        if dry_run:
            done.append(f"would move #{i['number']}: {i['title']}")
            continue
        new = post(owner, name, i["title"], body, runner)
        _gh(["issue", "comment", i["url"], "--body",
             f"Moved to Discussions: {new}. The lookout's reports now live there."], runner)
        _gh(["issue", "close", i["url"], "--reason", "not planned"], runner)
        done.append(f"moved #{i['number']} to {new}")
    return done


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Where the lookout's reports live.")
    p.add_argument("--repo", help="owner/name; default: this folder's GitHub remote")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("where")
    pl = sub.add_parser("list")
    pl.add_argument("--limit", type=int, default=10)
    pl.add_argument("--json", action="store_true")
    pv = sub.add_parser("view")
    pv.add_argument("url")
    pp = sub.add_parser("post")
    pp.add_argument("--title", required=True)
    pp.add_argument("--body-file", required=True)
    pc = sub.add_parser("comment")
    pc.add_argument("url")
    pc.add_argument("--body-file", required=True)
    pm = sub.add_parser("move-issues")
    pm.add_argument("--dry-run", action="store_true")
    a = p.parse_args(argv)
    try:
        owner, name = repo_slug(a.repo)
        if a.cmd == "where":
            try:
                w = where(owner, name)
            except GraphqlRefused:
                w = {"url": f"https://github.com/{owner}/{name}", "category": None}
                _note("this machine may not create discussions; reports are filed as issues here")
            print(f"discussion {w['url']}/discussions/categories/{w['category']['slug']}"
                  if w["category"] else f"issue {w['url']}/issues?q=label%3A{LABEL}")
        elif a.cmd == "list":
            rows = list_reports(owner, name, a.limit)
            if a.json:
                print(json.dumps(rows, indent=1))
            for r in [] if a.json else rows:
                print(f"{(r.get('createdAt') or '')[:10]}  {r['kind']:<10} #{r['number']:<5} "
                      f"{r['title']}  {r['url']}")
        elif a.cmd == "view":
            sys.stdout.write(view(owner, name, a.url))
        elif a.cmd == "post":
            print(post(owner, name, a.title, Path(a.body_file).read_text()))
        elif a.cmd == "comment":
            print(comment(owner, name, a.url, Path(a.body_file).read_text()))
        elif a.cmd == "move-issues":
            for line in move_issues(owner, name, a.dry_run):
                print(line)
    except ReportError as exc:
        print(f"lookout_reports: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
