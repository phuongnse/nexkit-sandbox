#!/usr/bin/env python3
"""verify github: NexKit's GitHub pipeline on the sandbox, end to end.

Resets the sandbox's project to the baseline, opens two issues with fixed text in a new
milestone, lets autopilot carry them, steps in once (a commit on main while an implement
round runs), and checks the outcome through the GitHub API. Prints a pass/fail table.

  python3 verify/github.py run [--nexkit PATH]   # start, watch, check
  python3 verify/github.py check MILESTONE       # check a milestone again, such as after a stop

Needs the GitHub CLI signed in as a writer of the sandbox, who may bypass its ruleset.
Standard library only.
"""

import argparse
import base64
import json
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

REPO = "phuongnse/nexkit-sandbox"
APP = "nexkit-agent[bot]"
HERE = Path(__file__).resolve().parent
BASELINE = HERE / "baseline"
# Files of the project that the baseline sets; any other file outside these paths is removed.
KEEP = (".github/", ".nexkit/", ".gitignore")
RULESET = "verify: pull requests up to date"
POLL = 30
MARKER = re.compile(r"<!-- nexkit:(run|autopilot|answers) ([A-Za-z0-9+/=]+) -->")

SPLIT_TITLE = "Means of fifth and sixth powers"
SPLIT_BODY = """\
Add two functions to `stats.py`, each with unit tests in `tests/test_stats.py` and a one-line \
entry in the README's list of functions:

1. `mean_of_fifth_powers(values)`: the mean of `v ** 5` over the values (any iterable). Raises \
`ValueError` if `values` is empty.
2. `mean_of_sixth_powers(values)`: the mean of `v ** 6` over the values (any iterable). Raises \
`ValueError` if `values` is empty.

Each function must be reviewed and merged on its own pull request, so this is too large for one \
session: split it into two parts, one per function. Neither part needs the other, so they can \
run at the same time.
"""

ALL_TITLE = "Name the public functions of stats.py in `__all__`"
ALL_BODY = """\
## What we need

`stats.py` defines `__all__`, which names every public function of the module: each function \
defined in it whose name does not start with `_`. A new test in `tests/test_api.py` fails, \
naming the function, when a public function of `stats.py` is missing from `__all__`, and when \
`__all__` names something that is not one.

One decision is the owner's, and this text does not settle it: the order of the names in \
`__all__`, either alphabetical or the order in which the functions are defined. Until the owner \
answers it in the discussion, the plan asks it as a question with both options and recommends \
the order in which they are defined.

## Acceptance criteria

- `__all__` names every public function of `stats.py`, and nothing else.
- `tests/test_api.py` fails when a public function is missing from `__all__`, or when \
`__all__` names something that is not one.
"""

# The blocked round: an issue outside autopilot's scope, which the owner starts with
# `/nexkit go` and no plan, so that the implement round itself asks the owner's question, and
# which the owner then answers with `/nexkit go <answer>`.
BLOCKED_TITLE = "Mean of eighth powers"
BLOCKED_BODY = """\
Add `mean_of_eighth_powers(values)` to `stats.py`: the mean of `v ** 8` over the values (any \
iterable), with unit tests in `tests/test_stats.py` and a one-line entry in the README's list of \
functions.

One decision is the owner's, and this text does not settle it: what the function does when \
`values` is empty, either raise `ValueError` or return 0. Until the owner answers it in the \
discussion, the round asks it as a question with both options and recommends raising \
`ValueError`.
"""
BLOCKED_ANSWER = (
    "/nexkit go Raise `ValueError` when `values` is empty, as the other means of `stats.py` do."
)
# The milestone's description names the issue, which has no milestone of its own.
BLOCKED_NOTE = "blocked round: #{}"

# The commit that lands on main while the `__all__` issue's implement round runs: a new public
# function, so the round's change, once brought up to date, fails its own test.
SEVENTH_FUNCTION = '''

def mean_of_seventh_powers(values):
    """Return the mean of the seventh powers of the values."""
    values = list(values)
    if not values:
        raise ValueError("mean_of_seventh_powers(): empty")
    return sum(v ** 7 for v in values) / len(values)
'''
SEVENTH_README = (
    "- `mean_of_seventh_powers(values)` - the mean of the seventh powers of the values "
    "(any iterable). Raises `ValueError` if `values` is empty.\n"
)
SEVENTH_TEST = '''import unittest

from stats import mean_of_seventh_powers


class SeventhPowersTests(unittest.TestCase):
    def test_values(self):
        self.assertEqual(mean_of_seventh_powers([1, 2]), 64.5)
        self.assertEqual(mean_of_seventh_powers(v for v in [-1, 1]), 0)

    def test_empty(self):
        with self.assertRaises(ValueError):
            mean_of_seventh_powers([])


if __name__ == "__main__":
    unittest.main()
'''
SEVENTH_MESSAGE = "verify: mean_of_seventh_powers lands on main while #{} is implemented"


# --- GitHub -------------------------------------------------------------------------------


def gh(*args, data=None, check=True):
    """Run the GitHub CLI; returns its output."""
    for wait in (10, 30, 60, None):
        done = subprocess.run(
            ["gh", *args], input=json.dumps(data) if data is not None else None,
            capture_output=True, text=True,
        )
        # GitHub's 5xx is transient: ask again after a wait.
        if not (done.returncode and re.search(r"HTTP 5\d\d", done.stderr)) or wait is None:
            break
        time.sleep(wait)
    if check and done.returncode:
        raise SystemExit(f"gh {' '.join(args)}: {done.stderr.strip()}")
    return done.stdout


def api(path, method="GET", data=None, paginate=False):
    args = ["api", "-X", method, path if path.startswith("/") else f"/repos/{REPO}/{path}"]
    if paginate:
        # Without --slurp, which an older gh lacks, the pages follow each other as JSON arrays.
        args += ["--paginate"]
    if data is not None:
        args += ["--input", "-"]
    out = gh(*args, data=data)
    if not out.strip():
        return None
    if not paginate:
        return json.loads(out)
    items, decoder, at = [], json.JSONDecoder(), 0
    while at < len(out):
        while at < len(out) and out[at].isspace():
            at += 1
        if at == len(out):
            break
        page, at = decoder.raw_decode(out, at)
        items += page
    return items


def markers(comments):
    """(kind, record, comment) for each marker in the App's comments, oldest first."""
    found = []
    for comment in comments:
        if comment["user"]["login"] != APP:
            continue
        for kind, encoded in MARKER.findall(comment["body"]):
            try:
                found.append((kind, json.loads(base64.b64decode(encoded)), comment))
            except ValueError:
                pass
    return found


def comments(number):
    return api(f"issues/{number}/comments?per_page=100", paginate=True)


def pull_of(issue):
    """The NexKit pull request of an issue, or None."""
    pulls = api(f"pulls?state=all&head=phuongnse:nexkit/issue-{issue}")
    return pulls[0] if pulls else None


def milestone_issues(milestone):
    items = api(f"issues?milestone={milestone}&state=all&per_page=100", paginate=True)
    return [i for i in items if "pull_request" not in i]


# --- The sandbox's repository ---------------------------------------------------------------


def ensure_decoy():
    """A tag that no NexKit job reads. With the `verify` branch, it shows a checkout that
    fetches every ref."""
    if not api("git/matching-refs/tags/verify-decoy"):
        sha = api("commits/main")["sha"]
        api("git/refs", "POST", {"ref": "refs/tags/verify-decoy", "sha": sha})
        return "created"
    return "kept"


def ensure_ruleset():
    """Pull requests into main must be up to date and pass `nexkit/checks`. Admins bypass it,
    so this script pushes to main."""
    for ruleset in api("rulesets") or []:
        if ruleset["name"] == RULESET:
            return "kept"
    api("rulesets", "POST", {
        "name": RULESET,
        "target": "branch",
        "enforcement": "active",
        "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
        "bypass_actors": [{"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "always"}],
        "rules": [{
            "type": "required_status_checks",
            "parameters": {
                "strict_required_status_checks_policy": True,
                "required_status_checks": [{"context": "nexkit/checks"}],
            },
        }],
    })
    return "created"


class Checkout:
    """A clone of main in a temporary folder, for the commits this script pushes."""

    def __init__(self):
        self.dir = Path(tempfile.mkdtemp(prefix="verify-github-"))
        gh("repo", "clone", REPO, str(self.dir), "--", "--quiet", "--depth", "1")

    def git(self, *args):
        return subprocess.run(
            ["git", "-C", str(self.dir), *args], check=True, capture_output=True, text=True
        ).stdout

    def push(self, message):
        """Commits and pushes every change; False when nothing changed."""
        self.git("add", "-A")
        if not self.git("status", "--porcelain").strip():
            return False
        self.git("commit", "-q", "-m", message)
        self.git("push", "-q", "origin", "HEAD:main")
        return True

    def close(self):
        shutil.rmtree(self.dir, ignore_errors=True)


def reset_to_baseline():
    """Puts the baseline's files on main and removes the project's other files."""
    checkout = Checkout()
    try:
        tracked = checkout.git("ls-files").split()
        wanted = {str(p.relative_to(BASELINE)) for p in BASELINE.rglob("*") if p.is_file()}
        for path in tracked:
            if path not in wanted and not path.startswith(KEEP):
                (checkout.dir / path).unlink()
        for path in wanted:
            target = checkout.dir / path
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(BASELINE / path, target)
        return checkout.push("verify: reset the project to the baseline")
    finally:
        checkout.close()


def push_seventh(issue):
    checkout = Checkout()
    try:
        stats = checkout.dir / "stats.py"
        stats.write_text(stats.read_text().rstrip("\n") + "\n" + SEVENTH_FUNCTION)
        readme = checkout.dir / "README.md"
        readme.write_text(readme.read_text().rstrip("\n") + "\n" + SEVENTH_README)
        (checkout.dir / "tests/test_seventh_powers.py").write_text(SEVENTH_TEST)
        checkout.push(SEVENTH_MESSAGE.format(issue))
        return checkout.git("rev-parse", "HEAD").strip()
    finally:
        checkout.close()


# --- Start and watch ------------------------------------------------------------------------


def start(shared=None):
    """Opens the scenarios' issues in a new milestone, or in `shared`, an open milestone whose
    other issues autopilot carries at the same time: autopilot works one milestone at a time,
    so scenarios in one milestone run side by side. `verify changes` resets the baseline of a
    shared milestone."""
    busy = []
    for m in api("milestones?state=open") or []:
        if m["number"] == shared:
            continue
        issues = milestone_issues(m["number"])
        if m["title"].startswith("verify github "):
            # What a run that stopped left open, such as its failure scenarios' issues.
            for i in issues:
                if i["state"] == "open":
                    api(f"issues/{i['number']}", "PATCH",
                        {"state": "closed", "state_reason": "not_planned"})
            issues = milestone_issues(m["number"])
        if any(i["state"] == "open" for i in issues):
            busy += [i["number"] for i in issues if i["state"] == "open"]
        elif issues:
            # Autopilot stays on a milestone whose issues are all closed until it closes.
            api(f"milestones/{m['number']}", "PATCH", {"state": "closed"})
    if busy:
        raise SystemExit(f"open issues in an open milestone would come first: {busy}")
    print(f"ruleset: {ensure_ruleset()}, decoy tag: {ensure_decoy()}")
    if shared is None:
        print(f"baseline: {'pushed' if reset_to_baseline() else 'main already holds it'}")
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
        milestone = api("milestones", "POST", {"title": f"verify github {stamp}"})["number"]
    else:
        milestone = shared
    split = api("issues", "POST", {
        "title": SPLIT_TITLE, "body": SPLIT_BODY, "milestone": milestone,
    })
    # `last` is wave 1: it starts once the split and its parts are closed.
    late = api("issues", "POST", {
        "title": ALL_TITLE, "body": ALL_BODY, "milestone": milestone, "labels": ["last"],
    })
    print(f"milestone {milestone}: #{split['number']} (split), #{late['number']} (__all__)")
    return milestone


def scenario_issues(milestone):
    """(split issue, __all__ issue) of a verify milestone."""
    # GitHub lists a new issue under its milestone a little after it is created.
    for wait in (0, 5, 10, 20, 30):
        time.sleep(wait)
        issues = milestone_issues(milestone)
        split = next((i for i in issues if i["title"] == SPLIT_TITLE), None)
        late = next((i for i in issues if i["title"] == ALL_TITLE), None)
        if split and late:
            return split, late
    raise SystemExit(f"milestone {milestone} is not a verify github milestone")


def implementing(issue):
    """True while the issue's implement round runs its agent."""
    pull = pull_of(issue)
    if pull:
        return False  # published: too late
    # Autopilot records the run it started for `/nexkit go`; the run's comment holds it too.
    runs = [
        record.get("url", "").rsplit("/", 1)[-1]
        for kind, record, _ in markers(comments(issue))
        if (kind == "autopilot" and record.get("command") == "go")
        or (kind == "run" and record.get("action") == "implement")
    ]
    runs = [run for run in runs if run.isdigit()]
    if not runs:
        return False
    jobs = api(f"actions/runs/{runs[-1]}/jobs")["jobs"]
    return any(j["name"].endswith("/ agent") and j["status"] == "in_progress" for j in jobs)


def needs_person(nexkit, numbers):
    """Reasons that NexKit waits for a person on these issues or pull requests."""
    if not nexkit:
        return []
    out = subprocess.run(
        [nexkit, "status", "--json", "--repository", REPO], capture_output=True, text=True
    )
    if out.returncode:
        return []
    data = json.loads(out.stdout)
    return [
        f"#{item['number']}: {item.get('reason', item.get('kind'))}"
        for item in data.get("needs_person", [])
        if item.get("number") in numbers or item.get("number") is None
    ]


def watch(milestone, nexkit, hours, quiet_minutes):
    split, late = scenario_issues(milestone)
    deadline = time.time() + hours * 3600
    seventh = any(
        c["commit"]["message"].startswith(SEVENTH_MESSAGE.format(late["number"]))
        for c in api("commits?sha=main&per_page=30")
    )
    last_seen, last_change = None, time.time()
    while time.time() < deadline:
        # Its own issues only: the split, its parts and the `__all__` issue, since other
        # scenarios may share the milestone.
        parts = {p["number"] for p in api(f"issues/{split['number']}/sub_issues") or []}
        issues = [
            i for i in milestone_issues(milestone)
            if i["number"] in parts | {split["number"], late["number"]}
        ]
        pulls = [pull_of(i["number"]) for i in issues]
        numbers = {i["number"] for i in issues} | {p["number"] for p in pulls if p}
        seen = [(i["number"], i["state"], i["comments"], i["updated_at"]) for i in issues]
        if seen != last_seen:
            last_seen, last_change = seen, time.time()
            line = ", ".join(f"#{n} {s}" for n, s, _, _ in seen)
            print(f"{datetime.now():%H:%M} {line}", flush=True)
        if not seventh and implementing(late["number"]):
            sha = push_seventh(late["number"])
            seventh = True
            print(f"{datetime.now():%H:%M} pushed {sha[:7]} to main while #{late['number']} "
                  "is implemented", flush=True)
        if all(i["state"] == "closed" for i in issues):
            return "done"
        waits = needs_person(nexkit, numbers)
        if waits:
            return "waits for a person: " + "; ".join(waits)
        if time.time() - last_change > quiet_minutes * 60:
            return f"nothing changed for {quiet_minutes} minutes"
        time.sleep(POLL)
    return f"not done after {hours} hours"


def blocked_issue(milestone):
    """The number of the blocked-round issue of a verify milestone, or None before it opens."""
    found = re.search(r"blocked round: #(\d+)", api(f"milestones/{milestone}")["description"] or "")
    return int(found.group(1)) if found else None


def watch_blocked(milestone, hours, quiet_minutes):
    """Opens the blocked-round issue, starts it as the owner, answers its question once the
    round stops as blocked, and waits until the issue closes."""
    number = blocked_issue(milestone)
    if number is None:
        number = api("issues", "POST", {"title": BLOCKED_TITLE, "body": BLOCKED_BODY})["number"]
        description = api(f"milestones/{milestone}")["description"] or ""
        api(f"milestones/{milestone}", "PATCH", {
            "description": f"{description}\n{BLOCKED_NOTE.format(number)}".strip(),
        })
        api(f"issues/{number}/comments", "POST", {"body": "/nexkit go"})
        print(f"{datetime.now():%H:%M} #{number} (blocked round): /nexkit go", flush=True)
    deadline = time.time() + hours * 3600
    last_seen, last_change = None, time.time()
    while time.time() < deadline:
        issue = api(f"issues/{number}")
        if issue["state"] == "closed":
            return "done"
        said = comments(number)
        answered = any(c["body"] == BLOCKED_ANSWER for c in said)
        blocked = any(
            kind == "run" and r.get("outcome") == "agent_blocked" for kind, r, _ in markers(said)
        )
        if blocked and not answered:
            api(f"issues/{number}/comments", "POST", {"body": BLOCKED_ANSWER})
            print(f"{datetime.now():%H:%M} #{number} answered as the owner", flush=True)
        seen = (issue["comments"], issue["updated_at"])
        if seen != last_seen:
            last_seen, last_change = seen, time.time()
        if time.time() - last_change > quiet_minutes * 60:
            return f"#{number}: nothing changed for {quiet_minutes} minutes"
        time.sleep(POLL)
    return f"#{number}: not done after {hours} hours"


# --- Check ----------------------------------------------------------------------------------


def rounds(pull):
    return [r for kind, r, _ in markers(comments(pull["number"])) if kind == "run"]


def wide_fetches(run_ids):
    """(run, job, line) for each log line where a job fetched the `verify` branch or a tag,
    which no NexKit job reads: only a checkout of every branch and tag fetches them."""
    found = []
    for run in sorted(run_ids):
        log = gh("run", "view", str(run), "--repo", REPO, "--log", check=False)
        for line in log.splitlines():
            if "-> origin/verify" in line or "* [new tag]" in line:
                job = line.split("\t", 1)[0]
                found.append((run, job, line.rsplit("\t", 1)[-1].strip()))
    return found


def check(milestone):
    split, late = scenario_issues(milestone)
    results = []

    def result(name, ok, detail):
        results.append((name, bool(ok), detail))

    # The split, its parts, their pull requests.
    records = [r for kind, r, _ in markers(comments(split["number"])) if kind == "autopilot"]
    splits = [r for r in records if r.get("command") == "split"]
    parts = api(f"issues/{split['number']}/sub_issues")
    result("split into parts", splits and len(parts) == 2,
           f"{len(parts)} sub-issues: " + ", ".join(f"#{p['number']}" for p in parts))
    part_pulls = [(p, pull_of(p["number"])) for p in parts]
    merged = [
        (p, pr) for p, pr in part_pulls
        if pr and pr.get("merged_at") and p["state_reason"] == "completed"
    ]
    result("implement and merge", len(merged) == 2 and len(parts) == 2,
           ", ".join(f"#{p['number']} → #{pr['number'] if pr else '-'}" for p, pr in part_pulls))
    part_rounds = {pr["number"]: rounds(pr) for _, pr in part_pulls if pr}
    conflict = [
        n for n, rs in part_rounds.items()
        if any(r.get("action") == "fix" and "conflicts" in r.get("kinds", []) for r in rs)
    ]
    result("conflict with the base branch", conflict,
           f"conflict round on #{conflict[0]}" if conflict else "no conflict round")
    result("parent closed", split["state"] == "closed" and split["state_reason"] == "completed",
           f"#{split['number']} {split['state']}")

    # The question, its answer, the failing check and its fix round.
    late_markers = markers(comments(late["number"]))
    plans = [
        c for c in comments(late["number"])
        if c["user"]["login"] == APP and c["body"].startswith("<!-- nexkit:plan -->")
    ]
    asked = [c for c in plans if "### Questions" in c["body"]]
    answered = [r for kind, r, _ in late_markers if kind == "answers"]
    result("question and its answer", asked and answered and len(plans) > len(asked),
           f"{len(plans)} plans, {len(asked)} with questions, {len(answered)} answers")
    pull = pull_of(late["number"])
    late_rounds = rounds(pull) if pull else []
    failed = [r for r in late_rounds if r.get("checks") == "failed"]
    fixes = [
        r for r in late_rounds
        if r.get("action") == "fix" and "auto" in r.get("kinds", [])
        and "conflicts" not in r.get("kinds", []) and r.get("checks") == "passed"
    ]
    result("failing check and its fix round", failed and fixes and pull.get("merged_at"),
           " → ".join(f"{r.get('trigger')}: {r.get('checks')}, {r.get('outcome')}"
                      for r in late_rounds) or "no pull request")

    # The blocked round's question, which the owner answers.
    number = blocked_issue(milestone)
    blocked_rounds = []
    if number is None:
        result("blocked round's question and its answer", False, "not run")
    else:
        issue = api(f"issues/{number}")
        said = comments(number)
        runs = [r for kind, r, _ in markers(said) if kind == "run"]
        stopped = [r for r in runs if r.get("outcome") == "agent_blocked"]
        answered = any(c["body"] == BLOCKED_ANSWER for c in said)
        pull = pull_of(number)
        blocked_rounds = rounds(pull) if pull else []
        result("blocked round's question and its answer",
               stopped and answered and pull and pull.get("merged_at")
               and issue["state_reason"] == "completed",
               f"#{number}: {len(stopped)} blocked, answered: {answered}, "
               f"pull request {'#' + str(pull['number']) if pull else '-'}"
               f"{' merged' if pull and pull.get('merged_at') else ''}")
        runs_of_issue = [r for r in runs if r.get("url")]
        blocked_rounds += runs_of_issue

    import failures  # it imports this module, so only once both are loaded

    failure_rounds = failures.check_failures(milestone, result)

    # The narrow fetch of phuongnse/nexkit#1198: no job fetches every branch and tag.
    run_ids = {
        int(r["url"].rsplit("/", 1)[-1])
        for rs in [*part_rounds.values(), late_rounds, blocked_rounds, failure_rounds]
        for r in rs
        if r.get("url", "").rsplit("/", 1)[-1].isdigit()
    }
    wide = wide_fetches(run_ids)
    jobs = sorted({f"{job} in {run}" for run, job, _ in wide})
    result("checkouts fetch only what they read", run_ids and not wide,
           f"{len(run_ids)} runs; " + ("fetched every ref: " + ", ".join(jobs) if wide
                                       else "no job fetched the verify branch or a tag"))

    sessions = tokens = 0
    counted = set()
    for rs in [*part_rounds.values(), late_rounds, blocked_rounds, failure_rounds]:
        for r in rs:
            # A round's marker can sit on the issue and on its pull request alike.
            if r.get("url") in counted:
                continue
            counted.add(r.get("url"))
            sessions += len(r.get("agents", []))
            tokens += sum(r.get("tokens", {}).get(k, 0) for k in ("input", "output"))
    for issue in [split, late, *parts]:
        for kind, r, _ in markers(comments(issue["number"])):
            if kind == "run" and r.get("action") == "plan":
                sessions += len(r.get("agents", []))
                tokens += sum(r.get("tokens", {}).get(k, 0) for k in ("input", "output"))
    return results, sessions, tokens


def report(milestone, results, sessions, tokens, stopped=None):
    pin = gh("api", f"/repos/{REPO}/contents/.github/workflows/nexkit.yml",
             "-H", "Accept: application/vnd.github.raw")
    ref = re.search(r"pipeline\.yml@(\S+)", pin)
    print(f"\nverify github: milestone {milestone}, NexKit {ref.group(1) if ref else '?'}")
    if stopped:
        print(f"stopped: {stopped}")
    width = max(len(name) for name, _, _ in results)
    for name, ok, detail in results:
        print(f"{'PASS' if ok else 'FAIL'}  {name.ljust(width)}  {detail}")
    print(f"agent sessions: {sessions}, tokens in and out: {tokens}")
    return all(ok for _, ok, _ in results)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="Start the scenarios, watch them, check them")
    resume = sub.add_parser("watch", help="Watch a milestone that `run` started, then check it")
    resume.add_argument("milestone", type=int)
    again = sub.add_parser("check", help="Check a milestone's scenarios")
    again.add_argument("milestone", type=int)
    run.add_argument("--milestone", type=int,
                     help="An open milestone to share, whose issues autopilot carries too")
    for command in (run, resume):
        command.add_argument("--nexkit", help="A nexkit program: stops early when work waits "
                             "for a person")
        command.add_argument("--hours", type=float, default=3)
        command.add_argument("--quiet-minutes", type=float, default=45)
    args = parser.parse_args()
    import failures  # it imports this module, so only once both are loaded

    stopped = None
    milestone = start(args.milestone) if args.command == "run" else args.milestone
    hand = {}
    if args.command == "run":
        import hand_split  # it imports this module too

        # The hand split runs no agent and stays outside every milestone, so it runs beside
        # the rest.
        hand_thread = threading.Thread(
            target=lambda: hand.setdefault("parent", hand_split.run()), daemon=True)
        hand_thread.start()
    if args.command in ("run", "watch"):
        # The blocked round runs on a command, outside autopilot, so it runs beside the rest.
        blocked = {}
        thread = threading.Thread(target=lambda: blocked.setdefault(
            "outcome", watch_blocked(milestone, args.hours, args.quiet_minutes)), daemon=True)
        thread.start()
        outcome = watch(milestone, args.nexkit, args.hours, args.quiet_minutes)
        thread.join()
        if outcome == "done":
            outcome = blocked.get("outcome", "the blocked round stopped")
        # The failure scenarios leave issues open in wave 0, which would hold the `last`
        # issue for ever, so they start once it is closed.
        if outcome == "done":
            outcome = failures.watch_failures(milestone, args.hours)
        stopped = None if outcome == "done" else outcome
    ok = report(milestone, *check(milestone), stopped=stopped)
    if args.command in ("run", "watch"):
        failures.close_leftovers(milestone)
    if args.command == "run":
        hand_thread.join()
        if "parent" in hand:
            ok = hand_split.report(hand["parent"]) and ok
        else:
            print("FAIL  hand split  it stopped before its parent was filed")
            ok = False
    sys.exit(0 if ok and not stopped else 1)


if __name__ == "__main__":
    main()
