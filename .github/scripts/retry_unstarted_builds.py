"""Re-run release build jobs that GitHub never started (PAD-2110).

GitHub has too few Apple Silicon (macos-latest) runners at times.  A job that
waits too long for one is dropped: it ends "cancelled" with no steps, and its
check run says "The job was not acquired by Runner of type hosted even after
multiple attempts".  Nothing was built, so that release simply had no Apple
Silicon DMG (v1.797.0, v1.799.0 and v1.803.0 on 2026-12-14), the download
link stayed on the release before it, and Mac users saw the Mac builds stall.

release-retry.yml runs this when a release build workflow finishes red.  It
re-runs the run's failed jobs only when ALL of these hold:

* every job that did not pass is one GitHub never started (its annotations
  say "not acquired"); a real build failure is for a person to read, and
  re-running it would only fail again;
* the run is on attempt MAX_ATTEMPTS - 1 or lower, so a long runner shortage
  costs two retries, not a loop;
* the tag's release still exists (a yanked release has none, and the attach
  step would re-create it);
* the tag is still the newest version release: once a newer one is out,
  every updater moves to that, and a late DMG of the older one would only
  take a scarce Mac runner from the newer release's build.

    retry_unstarted_builds.py RUN_ID      (GITHUB_REPOSITORY, GITHUB_TOKEN)
"""
import json
import os
import re
import sys
import urllib.error
import urllib.request

API = "https://api.github.com"
MAX_ATTEMPTS = 3
NOT_ACQUIRED = "not acquired by runner"
_VERSION_TAG = re.compile(r"^v(\d+(?:\.\d+)*)$")


def vkey(tag):
    m = _VERSION_TAG.match(tag or "")
    return tuple(int(x) for x in m.group(1).split(".")) if m else None


class GitHub:
    def __init__(self, repo, token):
        self.repo, self.token = repo, token

    def call(self, method, path):
        """JSON of the answer, or None for a 404."""
        url = API + path.replace("{repo}", self.repo)
        req = urllib.request.Request(url, method=method, headers={
            "Authorization": "Bearer " + self.token,
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28"})
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                body = resp.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return None
            raise
        return json.loads(body) if body else {}


def never_started(gh, job):
    """True for a job GitHub dropped before any runner took it."""
    if job.get("conclusion") != "cancelled" or job.get("runner_name"):
        return False
    if any(step.get("started_at") for step in job.get("steps") or []):
        return False
    check = (job.get("check_run_url") or "").rsplit("/", 1)[-1]
    if not check:
        return False
    notes = gh.call("GET", "/repos/{repo}/check-runs/%s/annotations" % check)
    return any(NOT_ACQUIRED in (n.get("message") or "").lower()
               for n in notes or [])


def newest_release_tag(gh):
    tags = [r.get("tag_name") for r in
            gh.call("GET", "/repos/{repo}/releases?per_page=20") or []
            if not r.get("draft") and not r.get("prerelease")]
    tags = [t for t in tags if vkey(t)]
    return max(tags, key=vkey) if tags else None


def decide(gh, run_id):
    """(rerun?, why) for one finished workflow run."""
    run = gh.call("GET", "/repos/{repo}/actions/runs/%s" % run_id)
    if not run:
        return False, "run %s not found" % run_id
    tag = run.get("head_branch") or ""
    if not vkey(tag):
        return False, "%s is not a release tag" % tag
    if run.get("conclusion") == "success":
        return False, "run passed"
    if (run.get("run_attempt") or 1) >= MAX_ATTEMPTS:
        return False, "already on attempt %s" % run.get("run_attempt")
    jobs = (gh.call("GET", "/repos/{repo}/actions/runs/%s/jobs?filter=latest"
                    "&per_page=100" % run_id) or {}).get("jobs") or []
    bad = [j for j in jobs if j.get("conclusion") not in
           ("success", "skipped", "neutral")]
    if not bad:
        return False, "no job to re-run"
    real = [j["name"] for j in bad if not never_started(gh, j)]
    if real:
        return False, "real failures, left for a person: %s" % ", ".join(real)
    if not gh.call("GET", "/repos/{repo}/releases/tags/%s" % tag):
        return False, "%s has no release (yanked?)" % tag
    newest = newest_release_tag(gh)
    if newest and vkey(newest) > vkey(tag):
        return False, "%s is out already; %s is not worth a runner" % (
            newest, tag)
    return True, "%s: GitHub never started %s" % (
        tag, ", ".join(j["name"] for j in bad))


def main(argv=None, environ=None, gh=None):
    argv = sys.argv[1:] if argv is None else argv
    env = os.environ if environ is None else environ
    gh = gh or GitHub(env["GITHUB_REPOSITORY"], env["GITHUB_TOKEN"])
    run_id = argv[0]
    rerun, why = decide(gh, run_id)
    print(("Re-running: " if rerun else "Not re-running: ") + why)
    if rerun:
        gh.call("POST", "/repos/{repo}/actions/runs/%s/rerun-failed-jobs"
                % run_id)
    return 0


if __name__ == "__main__":
    sys.exit(main())
