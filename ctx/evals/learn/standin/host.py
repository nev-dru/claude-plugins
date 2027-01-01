"""A stand-in for GitLab and GitHub that answers API reads from a description of invented projects.

It is called the way ctx calls the real programs: `gh api --hostname HOST PATH` and
`glab api --hostname HOST PATH`, through the two wrappers beside this file. It answers with the fields the
real hosts give, and with a message and a failing exit for anything it does not hold. LEARN_STANDIN names the
description; LEARN_STANDIN_LOG, when set, receives one line per call. With LEARN_STANDIN_SIGNED_OUT set, GitLab
refuses a request's comments the way gitlab.com refuses them to a reader who is not signed in.

    python3 host.py serve PORT    serves the GitLab answers over HTTP on the loopback address, for a real glab
"""

import base64
import hashlib
import json
import os
import sys
import urllib.parse
from pathlib import Path

HERE = Path(__file__).resolve().parent
PER_PAGE = 100


class NotFound(Exception):
    pass


def load():
    file = Path(os.environ.get("LEARN_STANDIN") or HERE.parent / "merged" / "projects.json")
    world = json.loads(file.read_text(encoding="utf-8"))
    for project in world["projects"]:
        project["_base"] = file.parent
    return world


def sha(short):
    """A full commit id from the short name a description gives a commit."""
    return hashlib.sha1(short.encode()).hexdigest()


def find_project(world, kind, host, path):
    for project in world["projects"]:
        if (project["kind"], project["host"], project["path"]) == (kind, host, path):
            return project
    raise NotFound("404 Project Not Found" if kind == "gitlab" else "Not Found")


def find_request(project, number):
    for request in project["requests"]:
        if str(request["number"]) == str(number):
            return request
    raise NotFound("404 Not found" if project["kind"] == "gitlab" else "Not Found")


def page_of(items, query):
    page = int(query.get("page", ["1"])[0])
    per = int(query.get("per_page", [str(PER_PAGE)])[0])
    return items[(page - 1) * per : page * per]


def between(request, start, end):
    """The files that differ between two of a request's commits: those of every commit after start through end."""
    ids = [sha(c["sha"]) for c in request["commits"]]
    if start not in ids or end not in ids:
        raise NotFound("404 Commit Not Found")
    files = {}
    for commit in request["commits"][ids.index(start) + 1 : ids.index(end) + 1]:
        for f in commit.get("files", []):
            files.setdefault(f["path"], f.get("status", "modified"))
    return [{"path": p, "status": s} for p, s in files.items()]


def file_text(project, path):
    if "tree" not in project:
        raise NotFound("404 File Not Found")
    file = (project["_base"] / project["tree"] / path).resolve()
    if not file.is_file():
        raise NotFound("404 File Not Found")
    return file.read_bytes()


def person(project, login):
    info = project.get("people", {}).get(login, {})
    return {"login": login, "name": info.get("name", login), "bot": bool(info.get("bot"))}


# ---- GitHub ----


def gh_user(project, login):
    who = person(project, login)
    return {"login": login, "type": "Bot" if who["bot"] else "User"}


def github(world, host, path, query):
    parts = path.split("/")
    if len(parts) < 4 or parts[0] != "repos":
        raise NotFound("Not Found")
    project = find_project(world, "github", host, parts[1] + "/" + parts[2])
    base = f"https://{host}/{project['path']}"
    rest = parts[3:]
    if rest == ["pulls"]:
        if query.get("state") != ["closed"]:
            raise NotFound("this stand-in lists closed pull requests only")
        pulls = sorted(project["requests"], key=lambda r: r["updated"], reverse=True)
        return page_of(
            [
                {
                    "number": r["number"],
                    "title": r["title"],
                    "body": r.get("description"),
                    "html_url": f"{base}/pull/{r['number']}",
                    "state": "closed",
                    "merged_at": r.get("merged"),
                    "updated_at": r["updated"],
                    "user": gh_user(project, r["author"]),
                    "head": {"sha": sha(r["commits"][-1]["sha"]), "ref": r.get("branch", "change")},
                    "base": {"ref": r.get("target", "main")},
                }
                for r in pulls
            ],
            query,
        )
    if rest[0] == "pulls" and len(rest) == 3:
        request = find_request(project, rest[1])
        if rest[2] == "comments":
            return page_of(
                [
                    {"body": c["body"], "path": c["path"], "user": gh_user(project, c["who"])}
                    for c in request.get("comments", [])
                    if c.get("path") and not c.get("review")
                ],
                query,
            )
        if rest[2] == "reviews":
            return page_of(
                [
                    {"body": c["body"], "state": c["review"], "user": gh_user(project, c["who"])}
                    for c in request.get("comments", [])
                    if c.get("review")
                ],
                query,
            )
        if rest[2] == "commits":
            return page_of(
                [
                    {
                        "sha": sha(c["sha"]),
                        "commit": {"message": c["title"], "author": {"name": person(project, c.get("author", request["author"]))["name"]}},
                        "author": gh_user(project, c.get("author", request["author"])),
                    }
                    for c in request["commits"]
                ],
                query,
            )
        if rest[2] == "files":
            return page_of(
                [{"filename": f["path"], "status": f.get("status", "modified"), "patch": f.get("patch", "")} for f in request.get("files", [])],
                query,
            )
    if rest[0] == "issues" and len(rest) == 3 and rest[2] == "comments":
        request = find_request(project, rest[1])
        return page_of(
            [
                {"body": c["body"], "user": gh_user(project, c["who"])}
                for c in request.get("comments", [])
                if not c.get("path") and not c.get("review")
            ],
            query,
        )
    if rest[0] == "commits" and len(rest) == 3 and rest[2] == "check-runs":
        runs = [
            {
                "name": run["check"],
                "status": "completed",
                "conclusion": {"passed": "success", "failed": "failure"}.get(run["result"], run["result"]),
                "completed_at": run["at"],
                "head_sha": rest[1],
            }
            for request in project["requests"]
            for run in request.get("runs", [])
            if sha(run["commit"]) == rest[1]
        ]
        return {"total_count": len(runs), "check_runs": runs}
    if rest[0] == "compare" and len(rest) == 2 and "..." in rest[1]:
        start, end = rest[1].split("...")
        for request in project["requests"]:
            try:
                files = between(request, start, end)
            except NotFound:
                continue
            return {"files": [{"filename": f["path"], "status": f["status"]} for f in files]}
        raise NotFound("Not Found")
    if rest[0] == "contents":
        text = file_text(project, "/".join(rest[1:]))
        return {"encoding": "base64", "content": base64.encodebytes(text).decode()}
    raise NotFound("Not Found")


# ---- GitLab ----


def gl_user(project, login):
    who = person(project, login)
    return {"username": login, "name": who["name"], "bot": who["bot"]}


def pipelines(request):
    """A request's pipelines, oldest first: its runs grouped by the pipeline each names."""
    found = {}
    for run in request.get("runs", []):
        p = found.setdefault(
            run["pipeline"],
            {"id": run["pipeline"], "commit": sha(run["commit"]), "merged": bool(run.get("merged_results")), "fork": bool(run.get("fork")), "jobs": []},
        )
        p["jobs"].append(run)
    return [found[k] for k in sorted(found)]


def merge_commit(pipeline):
    """The commit a merged results pipeline runs on, which GitLab makes for it."""
    return sha(f"merged-results-{pipeline['id']}")


FIRST_ID, FORK_IDS = 34000001, 500000


def project_by_id(world, host, number):
    """A project by its number, as a pipeline names it. A request from a fork runs its pipelines in the fork,
    which has a number of its own."""
    own = [p for p in world["projects"] if (p["kind"], p["host"]) == ("gitlab", host)]
    fork = number >= FIRST_ID + FORK_IDS
    at = number - FIRST_ID - (FORK_IDS if fork else 0)
    if not 0 <= at < len(own):
        raise NotFound("404 Project Not Found")
    return own[at], fork


def gitlab(world, host, path, query):
    parts = path.split("/")
    if len(parts) < 3 or parts[0] != "projects":
        raise NotFound("404 Not Found")
    name, in_fork = urllib.parse.unquote(parts[1]), False
    if name.isdigit():
        project, in_fork = project_by_id(world, host, int(name))
    else:
        project = find_project(world, "gitlab", host, name)
    number = FIRST_ID + [p for p in world["projects"] if (p["kind"], p["host"]) == ("gitlab", host)].index(project)
    base = f"https://{host}/{project['path']}"
    rest = parts[2:]
    if rest == ["merge_requests"]:
        if query.get("state") != ["merged"]:
            raise NotFound("this stand-in lists merged merge requests only")
        after = query.get("updated_after", [""])[0]
        merged = [r for r in project["requests"] if r.get("merged") and r["updated"] >= after]
        merged.sort(key=lambda r: r["updated"], reverse=True)
        return page_of(
            [
                {
                    "iid": r["number"],
                    "title": r["title"],
                    "description": r.get("description"),
                    "web_url": f"{base}/-/merge_requests/{r['number']}",
                    "state": "merged",
                    "merged_at": r["merged"],
                    "updated_at": r["updated"],
                    "sha": sha(r["commits"][-1]["sha"]),
                    "target_branch": r.get("target", "main"),
                    "author": gl_user(project, r["author"]),
                }
                for r in merged
            ],
            query,
        )
    if rest[0] == "merge_requests" and len(rest) == 3:
        request = find_request(project, rest[1])
        if rest[2] == "notes":
            if os.environ.get("LEARN_STANDIN_SIGNED_OUT"):
                raise NotFound("401 Unauthorized")
            return page_of(
                [
                    {
                        "body": c["body"],
                        "system": bool(c.get("system")),
                        "type": "DiffNote" if c.get("path") else None,
                        "author": gl_user(project, c["who"]),
                        "position": {"new_path": c["path"], "old_path": c["path"]} if c.get("path") else None,
                    }
                    for c in request.get("comments", [])
                ],
                query,
            )
        if rest[2] == "commits":
            return page_of(
                [
                    {"id": sha(c["sha"]), "short_id": sha(c["sha"])[:8], "title": c["title"], "author_name": person(project, c.get("author", request["author"]))["name"]}
                    for c in reversed(request["commits"])
                ],
                query,
            )
        if rest[2] == "diffs":
            return page_of(
                [
                    {
                        "new_path": f["path"],
                        "old_path": f["path"],
                        "new_file": f.get("status") == "added",
                        "deleted_file": f.get("status") == "removed",
                        "renamed_file": f.get("status") == "renamed",
                        "diff": f.get("patch", ""),
                    }
                    for f in request.get("files", [])
                ],
                query,
            )
        if rest[2] == "pipelines":
            return page_of(
                [
                    {
                        "id": p["id"],
                        "project_id": number + (FORK_IDS if p["fork"] else 0),
                        "sha": merge_commit(p) if p["merged"] else p["commit"],
                        "ref": f"refs/merge-requests/{request['number']}/{'merge' if p['merged'] else 'head'}",
                        "status": "failed" if any(j["result"] == "failed" for j in p["jobs"]) else "success",
                    }
                    for p in reversed(pipelines(request))
                ],
                query,
            )
    if rest[0] == "pipelines" and len(rest) == 3 and rest[2] == "jobs":
        for request in project["requests"]:
            for p in pipelines(request):
                if str(p["id"]) == rest[1] and p["fork"] == in_fork:
                    return page_of(
                        [
                            {
                                "name": j["check"],
                                "status": {"passed": "success"}.get(j["result"], j["result"]),
                                "finished_at": j["at"],
                                "allow_failure": bool(j.get("allow_failure")),
                            }
                            for j in p["jobs"]
                        ],
                        query,
                    )
        raise NotFound("404 Not found")
    if rest[:2] == ["repository", "commits"] and len(rest) == 3:
        for request in project["requests"]:
            for p in pipelines(request):
                if p["merged"] and merge_commit(p) == rest[2]:
                    return {"id": rest[2], "parent_ids": [sha("target-" + str(p["id"])), p["commit"]]}
            for i, c in enumerate(request["commits"]):
                if sha(c["sha"]) == rest[2]:
                    return {"id": rest[2], "parent_ids": [sha(request["commits"][i - 1]["sha"]) if i else sha("target")]}
        raise NotFound("404 Commit Not Found")
    if rest[:2] == ["repository", "compare"]:
        start, end = query.get("from", [""])[0], query.get("to", [""])[0]
        for request in project["requests"]:
            try:
                files = between(request, start, end)
            except NotFound:
                continue
            return {
                "diffs": [
                    {"new_path": f["path"], "old_path": f["path"], "new_file": f["status"] == "added", "deleted_file": f["status"] == "removed", "renamed_file": f["status"] == "renamed"}
                    for f in files
                ]
            }
        raise NotFound("404 Commit Not Found")
    if rest[:2] == ["repository", "files"] and len(rest) == 3:
        text = file_text(project, urllib.parse.unquote(rest[2]))
        return {"file_path": urllib.parse.unquote(rest[2]), "encoding": "base64", "content": base64.b64encode(text).decode()}
    raise NotFound("404 Not Found")


def answer(kind, host, target):
    """The JSON a host gives for one GET, and whether it is a refusal."""
    path, _, raw = target.partition("?")
    query = urllib.parse.parse_qs(raw)
    log = os.environ.get("LEARN_STANDIN_LOG")
    if log:
        with open(log, "a", encoding="utf-8") as out:
            out.write(f"{kind} {host} {target}\n")
    try:
        return (github if kind == "github" else gitlab)(load(), host, path.strip("/"), query), True
    except NotFound as refusal:
        return {"message": str(refusal)}, False


def serve(port):
    from http.server import BaseHTTPRequestHandler, HTTPServer

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            prefix = "/api/v4/"
            if not self.path.startswith(prefix):
                self.send_error(404)
                return
            body, ok = answer("gitlab", os.environ.get("LEARN_STANDIN_HOST", "gitlab.example.test"), self.path[len(prefix) :])
            data = json.dumps(body).encode()
            self.send_response(200 if ok else int(body["message"][:3]))
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    HTTPServer(("127.0.0.1", port), Handler).serve_forever()


def main(argv):
    if len(argv) == 3 and argv[1] == "serve":
        serve(int(argv[2]))
        return 0
    if len(argv) != 6 or argv[2:4] != ["api", "--hostname"]:
        print(f"stand-in host: it answers only `api --hostname HOST PATH`, not: {' '.join(argv[2:])}", file=sys.stderr)
        return 2
    body, ok = answer(argv[1], argv[4], argv[5])
    print(json.dumps(body))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
