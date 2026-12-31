"""A practice GitLab on this computer, for live.py's gitlab-real part: the real GitLab Community Edition and a
runner in Docker, holding invented people, a code project with merged requests, and a hub project.

The requests are made the way a team makes them: people push commits, the project's own checks run as pipeline
jobs on the runner, people and a project's bot comment, and someone other than the author merges. Everything it
starts carries the label ctx-learn-live, and remove() takes all of it away again.
"""

import json
import re
import secrets
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, timedelta

import lab

IMAGE = "gitlab/gitlab-ce:19.7.0-ce.0"
RUNNER_IMAGE = "gitlab/gitlab-runner:alpine-v19.7.0"
LABEL = "ctx-learn-live"
SERVER, RUNNER = "ctx-learn-live-gitlab", "ctx-learn-live-runner"
PEOPLE = {"tomas": "Tomas Ferro", "ines": "Ines Varga", "bram": "Bram Oduya", "yuki": "Yuki Sorel", "carol": "Carol Lind"}
MAINTAINER, DEVELOPER, REPORTER = 40, 30, 20
# One Puma process and no monitoring: the smallest GitLab its own documentation describes, enough for one project.
OMNIBUS = "external_url '{url}'; puma['worker_processes'] = 0; sidekiq['concurrency'] = 10; prometheus_monitoring['enable'] = false"
# The runner shares the server's network, so the address the server gives for a clone is one it can reach. Its
# jobs run in its own shell, where the project's checks need python3 and make.
RUNNER_SH = """set -e
apk add --no-cache python3 make > /dev/null
mkdir -p /builds
gitlab-runner register --non-interactive --url {url} --token "$RUNNER_TOKEN" --executor shell > /dev/null
sed -i 's/^concurrent = .*/concurrent = 4/' /etc/gitlab-runner/config.toml
exec gitlab-runner run --user root --working-directory /builds
"""
ROOT_TOKEN = "t = User.find_by_username('root').personal_access_tokens.create!(name: 'seed', scopes: ['api'], expires_at: 2.days.from_now); t.set_token('{token}'); t.save!"
ENDED = ("success", "failed", "canceled", "skipped")


def docker(*args, check=True, stdin=None, timeout=600):
    # The person's own environment: docker finds its engine through it.
    return lab.run(["docker", *args], check=check, stdin=stdin, timeout=timeout)


def remove():
    ids = docker("ps", "--all", "--quiet", "--filter", f"label={LABEL}", check=False).stdout.split()
    if ids:
        docker("rm", "--force", "--volumes", *ids, check=False)


def shell_jobs(ci):
    """The project's own jobs without the image and the package install it names: the practice runner runs them
    in its own shell."""
    return re.sub(r"default:\n(?:[ \t]+.*\n)+\n?", "", ci)


class Refused(Exception):
    def __init__(self, code, text):
        super().__init__(f"{code}: {text[:400]}")
        self.code = code


class Practice:
    def __init__(self, root, port):
        self.root, self.port, self.url = root, port, f"http://127.0.0.1:{port}"
        self.tokens, self.users, self.secrets = {}, {}, []
        root.mkdir(parents=True, exist_ok=True)

    # ---- the server and its runner ----

    def start(self, most=1500):
        remove()
        docker("run", "--detach", "--name", SERVER, "--label", LABEL, "--hostname", "gitlab.example.test", "--publish", f"127.0.0.1:{self.port}:{self.port}",
               "--shm-size", "256m", "--env", "GITLAB_OMNIBUS_CONFIG=" + OMNIBUS.format(url=self.url), IMAGE, timeout=3600)
        end = time.time() + most
        while not self.answers():
            if time.time() > end:
                raise SystemExit(f"the practice GitLab did not answer within {most} seconds: docker logs {SERVER}")
            time.sleep(5)
        self.tokens["root"] = "ctxlive" + secrets.token_hex(20)
        docker("exec", "--interactive", SERVER, "gitlab-rails", "runner", "-", stdin=ROOT_TOKEN.format(token=self.tokens["root"]), timeout=900)
        return self.api("root", "GET", "version")["version"]

    def answers(self):
        try:
            with urllib.request.urlopen(self.url + "/users/sign_in", timeout=10) as r:
                return r.status == 200
        except (OSError, urllib.error.URLError):
            return False

    def runner(self):
        made = self.api("root", "POST", "user/runners", runner_type="instance_type", description="practice", run_untagged=True)
        secret = self.root / "runner.env"
        secret.write_text(f"RUNNER_TOKEN={made['token']}\n")
        secret.chmod(0o600)
        self.secrets.append(secret)
        docker("run", "--detach", "--name", RUNNER, "--label", LABEL, "--network", f"container:{SERVER}", "--env-file", secret, "--entrypoint", "sh",
               RUNNER_IMAGE, "-c", RUNNER_SH.format(url=self.url), timeout=1800)

    def forget(self):
        """The tokens die with the server; the files that held them go too, so the kept records hold none."""
        for file in self.secrets:
            file.unlink(missing_ok=True)

    # ---- the host's API, as one of its people ----

    def api(self, who, method, route, /, **body):
        request = urllib.request.Request(f"{self.url}/api/v4/{route}", method=method, data=json.dumps(body).encode() if body else None,
                                         headers={"PRIVATE-TOKEN": self.tokens[who], "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=120) as r:
                text = r.read().decode()
        except urllib.error.HTTPError as e:
            raise Refused(e.code, f"{method} {route}: {e.read().decode()}") from None
        return json.loads(text) if text.strip() else None

    def people(self):
        ends = str(date.today() + timedelta(days=2))
        for who, name in PEOPLE.items():
            user = self.api("root", "POST", "users", username=who, name=name, email=f"{who}@example.invalid", force_random_password=True, skip_confirmation=True)
            self.users[who] = user["id"]
            self.tokens[who] = self.api("root", "POST", f"users/{user['id']}/personal_access_tokens", name="practice", scopes=["api", "write_repository"], expires_at=ends)["token"]

    def env(self, who, home=None):
        """git as that person: their name on commits, and their token for the practice host in a scratch HOME."""
        home = home or self.root / "people" / who
        home.mkdir(parents=True, exist_ok=True)
        store = home / ".git-credentials"
        store.write_text(f"http://{who}:{self.tokens[who]}@127.0.0.1:{self.port}\n")
        store.chmod(0o600)
        self.secrets.append(store)
        (home / ".gitconfig").write_text("[credential]\n\thelper = store\n")
        return lab.as_person(lab.small_env(home), who)

    def git(self, who, work, *args):
        return lab.run(["git", "-C", work, *args], env=self.env(who)).stdout.strip()

    def project(self, group, name, members):
        made = self.api("root", "POST", "projects", name=name, path=name, namespace_id=group, visibility="private", auto_devops_enabled=False)
        for who, level in members.items():
            self.api("root", "POST", f"projects/{made['id']}/members", user_id=self.users[who], access_level=level)
        return made["id"]

    def start_repository(self, who, work, path, message):
        self.git(who, work, "init", "-q", "-b", "main")
        self.git(who, work, "add", "-A")
        self.git(who, work, "commit", "-q", "-m", message)
        self.git(who, work, "remote", "add", "origin", f"{self.url}/{path}.git")
        self.git(who, work, "push", "-q", "origin", "main")
        return self.git(who, work, "rev-parse", "HEAD")

    # ---- merged requests ----

    def pipeline(self, pid, sha, ended=True, most=1200):
        """Waits for the commit's pipeline, to end unless ended is False, and returns its jobs' results by name."""
        end = time.time() + most
        while time.time() < end:
            got = self.api("root", "GET", f"projects/{pid}/pipelines?sha={sha}")
            if got and (got[0]["status"] in ENDED or not ended):
                return {j["name"]: j["status"] for j in self.api("root", "GET", f"projects/{pid}/pipelines/{got[0]['id']}/jobs")}
            time.sleep(2)
        raise SystemExit(f"the pipeline of {sha[:8]} did not {'end' if ended else 'start'} within {most} seconds: docker logs {RUNNER}")

    def settled(self, who, pid, iid, field, want=None, most=120):
        """The request once the host has worked out the named field, which it does after it answers the push."""
        end = time.time() + most
        while True:
            mr = self.api(who, "GET", f"projects/{pid}/merge_requests/{iid}")
            if (mr.get(field) == want) if want else mr.get(field):
                return mr
            if time.time() > end:
                raise SystemExit(f"the practice GitLab did not settle {field} of request {iid}: {mr.get(field)}")
            time.sleep(2)

    def comment(self, who, pid, iid, body, on=None):
        """A comment on the request, or with on=(path, line) a review comment on that line of its changes."""
        if not on:
            return self.api(who, "POST", f"projects/{pid}/merge_requests/{iid}/notes", body=body)
        refs = self.settled(who, pid, iid, "diff_refs")["diff_refs"]
        place = dict(position_type="text", base_sha=refs["base_sha"], start_sha=refs["start_sha"], head_sha=refs["head_sha"], new_path=on[0], new_line=on[1])
        return self.api(who, "POST", f"projects/{pid}/merge_requests/{iid}/discussions", body=body, position=place)

    def request(self, pid, work, author, merger, branch, title, description, steps):
        """One merged request. Each step is (commit title, edit(work), comments made once its pipeline ended); a
        comment is (who, body) or (who, body, (path, words on the changed line)). Returns its number and each
        commit's job results."""
        self.git(author, work, "fetch", "-q", "origin")
        self.git(author, work, "checkout", "-q", "-B", branch, "origin/main")
        iid, results = None, []
        for commit, edit, comments in steps:
            edit(work)
            self.git(author, work, "add", "-A")
            self.git(author, work, "commit", "-q", "-m", commit)
            self.git(author, work, "push", "-q", "origin", f"HEAD:refs/heads/{branch}")
            sha = self.git(author, work, "rev-parse", "HEAD")
            # The host files a push a moment after it answers it, and starts the pipeline once it has: until then
            # it refuses a request from the branch as one that does not exist.
            self.pipeline(pid, sha, ended=False)
            if iid is None:
                iid = self.api(author, "POST", f"projects/{pid}/merge_requests", source_branch=branch, target_branch="main", title=title, description=description)["iid"]
            results.append({"commit": commit, "sha": sha, "jobs": self.pipeline(pid, sha)})
            for who, body, *on in comments:
                self.comment(who, pid, iid, body, *[(path, line_of(work, path, words)) for path, words in on])
        self.merge(merger, pid, iid)
        return iid, results

    def merge(self, who, pid, iid):
        self.settled(who, pid, iid, "detailed_merge_status", "mergeable")
        self.api(who, "PUT", f"projects/{pid}/merge_requests/{iid}/merge")
        return self.settled(who, pid, iid, "merged_at")

    def gone(self, who, pid, branch, most=60):
        """Whether the host no longer has the branch; it removes a merged request's branch a moment after the merge."""
        end = time.time() + most
        while time.time() < end:
            try:
                self.api(who, "GET", f"projects/{pid}/repository/branches/{urllib.parse.quote(branch, safe='')}")
            except Refused as e:
                return e.code == 404
            time.sleep(2)
        return False

    def bot(self, owner, pid, name):
        """A project access token, whose account is a bot the host itself names project_<id>_bot_…"""
        made = self.api(owner, "POST", f"projects/{pid}/access_tokens", name=name, scopes=["api"], access_level=REPORTER, expires_at=str(date.today() + timedelta(days=2)))
        self.tokens["bot"] = made["token"]

    def file(self, who, pid, path, ref="main"):
        try:
            with urllib.request.urlopen(urllib.request.Request(
                    f"{self.url}/api/v4/projects/{pid}/repository/files/{urllib.parse.quote(path, safe='')}/raw?ref={ref}", headers={"PRIVATE-TOKEN": self.tokens[who]}), timeout=60) as r:
                return r.read().decode()
        except urllib.error.HTTPError:
            return None


# ---- the invented team's work ----

def add_notice(key, texts):
    """An edit that adds one notice to the catalogs named in texts, and nowhere else."""
    def edit(work):
        for language, text in texts.items():
            file = work / "saltmarsh" / "messages" / f"{language}.json"
            notices = json.loads(file.read_text(encoding="utf-8"))
            notices[key] = text
            file.write_text(json.dumps(notices, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return edit


def line_of(work, path, words):
    return next(i for i, line in enumerate((work / path).read_text(encoding="utf-8").splitlines(), 1) if words in line)


def night_flag(work):
    file = work / "saltmarsh" / "schema" / "route.json"
    was = '"seasonal": {"type": "boolean", "required": false}\n'
    text = file.read_text()
    if was not in text:
        raise SystemExit("saltmarsh/schema/route.json no longer ends its fields with seasonal: the practice request cannot be made")
    file.write_text(text.replace(was, was.rstrip("\n") + ',\n    "night": {"type": "boolean", "required": false}\n'))


def generate(work):
    lab.run([lab.real_python(), "-B", "tools/gen_fields.py"], cwd=work, env=lab.small_env(work.parent))


def seed(p):
    """The team, its code project with three merged requests, and its hub. Returns what was made."""
    p.people()
    group = p.api("root", "POST", "groups", name="harbor", path="harbor", visibility="private")["id"]
    for who in ("tomas", "ines", "bram", "yuki"):
        p.api("root", "POST", f"groups/{group}/members", user_id=p.users[who], access_level=MAINTAINER)
    p.runner()

    code = p.project(group, "saltmarsh", {"carol": DEVELOPER})
    work = p.root / "work" / "saltmarsh"
    shutil.copytree(lab.PROJECT, work, ignore=shutil.ignore_patterns("__pycache__"))
    ci = work / ".gitlab-ci.yml"
    ci.write_text(shell_jobs(ci.read_text()))
    p.start_repository("tomas", work, "harbor/saltmarsh", "Start saltmarsh")
    p.bot("tomas", code, "Coverage report")
    coverage = ("bot", "Coverage: 94.1% (+0.0%) compared to main.")

    requests = {}
    requests["schema"] = p.request(code, work, "tomas", "ines", "night-routes", "Add a night flag to routes",
                                   "Night crossings need a flag so the planner can list them apart.\n\nAdds `night` to the route schema as an optional boolean.", [
                                       ("Add night to the route schema", night_flag, []),
                                       ("Write the generated fields again", generate, [coverage, ("ines", "LGTM"), ("tomas", "Thanks!")])])
    last_call = {"en": "Last call for the {time} crossing on {route}.", "fr": "Dernier appel pour la traversée de {time} sur {route}.",
                 "de": "Letzter Aufruf für die Überfahrt um {time} auf {route}."}
    review = ("The new notice is only in `en.json`. `fr.json` and `de.json` need the same key with the same values to fill in, or `make check-catalog` fails. "
              "`make test` does not run that check.")
    requests["last-call"] = p.request(code, work, "ines", "bram", "last-call", "Add a notice for the last call", "Passengers get a last call before boarding closes.", [
        ("Add the last call notice", add_notice("last_call", {"en": last_call["en"]}),
         [("bram", review, ("saltmarsh/messages/en.json", "last_call"))]),
        ("Add the last call notice in French and German", add_notice("last_call", {k: last_call[k] for k in ("fr", "de")}),
         [("ines", "Added both and ran `make check-catalog`, it passes now. I had only run `make test`."), ("bram", "👍")])])
    reopened = {"en": "The {time} crossing on {route} runs again.", "fr": "La traversée de {time} sur {route} reprend.", "de": "Die Überfahrt um {time} auf {route} findet wieder statt."}
    again = ("Same trap as with the last call notice: the first version of this had the key in `en.json` only. Keep the three catalogs in one commit "
             "and run `make check-catalog` before you push, since `make test` does not cover it.")
    requests["reopened"] = p.request(code, work, "yuki", "tomas", "reopened", "Add a notice for a crossing that runs again", "Tells passengers when a cancelled crossing is back.", [
        ("Add the reopened notice to every catalog", add_notice("reopened", reopened),
         [("ines", again, ("saltmarsh/messages/de.json", "reopened")), ("yuki", "It passes: `catalog: 3 languages hold the same 6 notices`. All three files are in the one commit now."), coverage])])

    hub = p.project(group, "notes", {"carol": MAINTAINER})
    seedling = p.root / "work" / "notes"
    (seedling / "notes").mkdir(parents=True)
    (seedling / "HUB.md").write_text(lab.HUB_MD.format(name="harbor"))
    (seedling / "notes" / "timetable-times-are-minutes-after-midnight.md").write_text(lab.TIMES_NOTE)
    first = p.start_repository("tomas", seedling, "harbor/notes", "seed the hub")
    return {"code": code, "hub": hub, "hub_first": first, "requests": {k: {"number": n, "commits": r} for k, (n, r) in requests.items()}}
