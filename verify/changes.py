#!/usr/bin/env python3
"""verify changes: NexKit follows a writer's changes to an issue, its plan and its split.

It opens a milestone `verify changes <time>` with two issues, which autopilot carries, and steps
in as the owner, a writer, at fixed points (phuongnse/nexkit#1359):

- *Median absolute deviation* asks a question with no recommended option, so its plan waits
  for a person. The owner answers by editing the issue's text, which plans the issue again. As
  soon as its pull request opens, the owner comments a new requirement on the issue and ticks a
  box of the plan; as soon as the round that carries it begins, the owner asks a question on the pull
  request that asks for no change. Both reach NexKit before the merge.
- *Sums of cubes, fourth and fifth powers* asks for a split into three parts. Once autopilot has
  filed them, the owner edits the issue: one part changes and one is no longer needed. The
  issue is planned again, its split is revised, and the parts follow it.

  python3 verify/changes.py run     # start, watch, check
  python3 verify/changes.py watch MILESTONE
  python3 verify/changes.py check MILESTONE

Needs the GitHub CLI signed in as a writer of the sandbox, and the sandbox's workflow to pass
edits of plan comments (`issue_comment: types: [created, edited]`, as `nexkit init` writes it).
Standard library only.
"""

import argparse
import json
import re
import sys
import threading
import time
from datetime import datetime, timezone

import github as g

TITLE = "verify changes "
NOTE = re.compile(r"changes: #(\d+), #(\d+)")
OPEN_NOTE = re.compile(r"open: #(\d+)")
PLAN = "<!-- nexkit:plan -->"
MENTION = "a person is needed"
QUIET_MINUTES = 45

# --- The changed issue ----------------------------------------------------------------------

MED_TITLE = "Median absolute deviation"
MED_TEXT = """\
Add `median_absolute_deviation(values)` to `stats.py`: the median of the absolute differences \
between each value and the median of the values (any iterable), using `median`. Raise \
`ValueError` if `values` is empty. Add unit tests in `tests/test_stats.py` and a one-line entry \
in the README's list of functions.
"""
MED_QUESTION = """
One decision is the owner's, and this text does not settle it: whether the result is rounded to \
6 decimal places or returned exactly. Neither option is better than the other, and nothing in \
the code or the docs prefers one. The plan asks it as a question with both options and \
recommends neither: its recommended option is 0.
"""
MED_ANSWER = """
The owner decided: the result is returned exactly, never rounded.
"""
MED_BODY = MED_TEXT + MED_QUESTION
MED_EDITED = MED_TEXT + MED_ANSWER
NEW_REQUIREMENT = (
    "One more requirement: `median_absolute_deviation` also raises `TypeError` when any value is "
    "a string, with a unit test for it."
)
NO_CHANGE = (
    "A question only, nothing to change: does `median_absolute_deviation` take a generator as "
    "well as a list?"
)
# The owner steps in between a pull request's opening and its merge, which can be a minute.
FAST_POLL = 5

# --- The revised split ----------------------------------------------------------------------

SPLIT_TITLE = "Sums of cubes, fourth and fifth powers"
SPLIT_BODY = """\
Add three functions to `stats.py`, each with unit tests in `tests/test_stats.py` and a one-line \
entry in the README's list of functions:

1. `sum_of_cubes(values)`: the sum of `v ** 3` over the values (any iterable). Raises \
`ValueError` if `values` is empty.
2. `sum_of_fourth_powers(values)`: the sum of `v ** 4` over the values (any iterable). Raises \
`ValueError` if `values` is empty.
3. `sum_of_fifth_powers(values)`: the sum of `v ** 5` over the values (any iterable). Raises \
`ValueError` if `values` is empty.

Each function must be reviewed and merged on its own pull request, so this is too large for one \
session: split it into three parts, one per function. No part needs another, so they can run at \
the same time.
"""
SPLIT_EDITED = """\
Add two functions to `stats.py`, each with unit tests in `tests/test_stats.py` and a one-line \
entry in the README's list of functions:

1. `sum_of_cubes(values)`: the sum of `v ** 3` over the values (any iterable). Raises \
`ValueError` if `values` is empty, and `TypeError` if any value is a `bool`.
2. `sum_of_fourth_powers(values)`: the sum of `v ** 4` over the values (any iterable). Raises \
`ValueError` if `values` is empty.

`sum_of_fifth_powers` is no longer needed: drop its part, and keep the other two parts, one per \
function. The first part changes: it raises `TypeError` for a `bool` too. No part needs \
another, so they can run at the same time.
"""
REWROTE = "NexKit autopilot rewrote the"


# --- Reading --------------------------------------------------------------------------------


def log(text):
    print(f"{datetime.now():%H:%M} {text}", flush=True)


def comments(number):
    # One page holds every comment of these issues; it needs no `gh api --slurp`.
    return g.api(f"issues/{number}/comments?per_page=100") or []


def plans(said):
    return [c for c in said if c["user"]["login"] == g.APP and c["body"].startswith(PLAN)]


def runs(said):
    return [r for kind, r, _ in g.markers(said) if kind == "run"]


def mentioned(said, after=""):
    return any(
        c["user"]["login"] == g.APP and MENTION in c["body"] and c["created_at"] >= after
        for c in said
    )


def pull_of(issue):
    pulls = g.api(f"pulls?state=all&head=phuongnse:nexkit/issue-{issue}") or []
    return pulls[0] if pulls else None


def review_status(sha):
    """The description of the newest `nexkit/review` status of a commit, or ""."""
    for status in g.api(f"commits/{sha}/statuses?per_page=100") or []:
        if status["context"] == "nexkit/review":
            return status.get("description") or ""
    return ""


def sub_issues(parent):
    return g.api(f"issues/{parent}/sub_issues?per_page=100") or []


def own(said, text):
    """The owner's comment that is exactly `text`, or None."""
    return next((c for c in said if c["body"].strip() == text), None)


def edited_at(number):
    """When the issue's text was last edited, from its edit history: "" when never."""
    query = """query($owner: String!, $name: String!, $number: Int!) {
      repository(owner: $owner, name: $name) { issue(number: $number) {
        userContentEdits(first: 50) { nodes { editedAt } } } } }"""
    owner, name = g.REPO.split("/")
    out = g.gh("api", "graphql", "-f", f"query={query}", "-f", f"owner={owner}",
               "-f", f"name={name}", "-F", f"number={number}")
    nodes = json.loads(out)["data"]["repository"]["issue"]["userContentEdits"]["nodes"]
    return max((n["editedAt"] for n in nodes), default="")


def plan_editors(comment_id):
    """The logins that edited a comment, from its edit history."""
    query = """query($id: ID!) { node(id: $id) { ... on IssueComment {
      userContentEdits(first: 50) { nodes { editor { login } } } } } }"""
    node = g.api(f"issues/comments/{comment_id}")["node_id"]
    out = g.gh("api", "graphql", "-f", f"query={query}", "-f", f"id={node}")
    nodes = json.loads(out)["data"]["node"]["userContentEdits"]["nodes"]
    return {(n.get("editor") or {}).get("login") for n in nodes} - {None}


# --- Start ----------------------------------------------------------------------------------


def start(milestone=None):
    """Open the two issues in a new milestone, or in `milestone`, an open one whose other
    issues autopilot carries at the same time: autopilot works one milestone at a time."""
    for m in g.api("milestones?state=open") or []:
        if m["number"] == milestone:
            continue
        issues = g.milestone_issues(m["number"])
        open_issues = [i for i in issues if i["state"] == "open"]
        if m["title"].startswith(TITLE):
            for i in open_issues:
                g.api(f"issues/{i['number']}", "PATCH",
                      {"state": "closed", "state_reason": "not_planned"})
            g.api(f"milestones/{m['number']}", "PATCH", {"state": "closed"})
        elif open_issues:
            raise SystemExit(f"open issues in milestone {m['title']} would come first: "
                             + ", ".join(f"#{i['number']}" for i in open_issues))
        elif issues:
            # Autopilot stays on a milestone whose issues are all closed until it closes.
            g.api(f"milestones/{m['number']}", "PATCH", {"state": "closed"})
    print(f"baseline: {'pushed' if g.reset_to_baseline() else 'main already holds it'}")
    if milestone is None:
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
        milestone = g.api("milestones", "POST", {"title": f"{TITLE}{stamp}"})["number"]
    mad = g.api("issues", "POST", {"title": MED_TITLE, "body": MED_BODY, "milestone": milestone})
    split = g.api("issues", "POST", {
        "title": SPLIT_TITLE, "body": SPLIT_BODY, "milestone": milestone,
    })
    description = g.api(f"milestones/{milestone}")["description"] or ""
    g.api(f"milestones/{milestone}", "PATCH", {"description": NOTE.sub("", description).strip()
          + f"\nchanges: #{mad['number']}, #{split['number']}"})
    log(f"milestone {milestone}: #{mad['number']} (changes), #{split['number']} (revised split)")
    return milestone


def scenario(milestone):
    found = NOTE.search(g.api(f"milestones/{milestone}")["description"] or "")
    if not found:
        raise SystemExit(f"milestone {milestone} is not a verify changes milestone")
    return int(found.group(1)), int(found.group(2))


# --- Watch ----------------------------------------------------------------------------------


def step_changes(number):
    """Answers the question of the changed issue's plan by editing the issue, once the plan
    waits for a person. Returns a line for the log, or None."""
    issue = g.api(f"issues/{number}")
    if issue["state"] != "open" or issue["body"].strip() == MED_EDITED.strip():
        return None
    said = comments(number)
    latest = plans(said)
    if latest and "### Questions" in latest[-1]["body"] and mentioned(said):
        g.api(f"issues/{number}", "PATCH", {"body": MED_EDITED})
        return f"#{number}: the owner answered the question by editing the issue"
    return None


def tick(number):
    """Ticks the first open box of the latest plan comment, as a writer: an edit of its
    checkboxes alone. Returns the comment's id, or None."""
    for plan in reversed(plans(comments(number))):
        lines = plan["body"].split("\n")
        box = next((i for i, line in enumerate(lines) if line.lstrip().startswith("- [ ]")), None)
        if box is None:
            continue
        lines[box] = lines[box].replace("- [ ]", "- [x]", 1)
        g.api(f"issues/comments/{plan['id']}", "PATCH", {"body": "\n".join(lines)})
        return plan["id"]
    return None


def carrying(pull):
    """True once the fix round that autopilot starts to carry a change on has begun on the pull
    request. A question asked before it would ride on that round with the requirement."""
    return any(
        kind == "run" and r.get("trigger") == "fix (autopilot)"
        for kind, r, _ in g.markers(comments(pull))
    )


def while_open(number, hours):
    """In a thread of its own, steps in while the changed issue's pull request is open: as soon
    as it opens, the owner comments a new requirement on the issue and ticks a box of the plan;
    as soon as the round that carries it has begun, the owner asks a question that asks for no
    change on the pull request, which the next round must find asks for none. Both must reach
    NexKit before the merge, which waits for a round that carries each change."""

    def watch():
        deadline = time.time() + hours * 3600
        head = None
        while time.time() < deadline:
            try:
                if g.api(f"issues/{number}")["state"] != "open":
                    return
                pull = pull_of(number)
                if pull and pull["state"] == "open":
                    said = comments(number)
                    if not own(said, NEW_REQUIREMENT):
                        head = pull["head"]["sha"]
                        g.api(f"issues/{number}/comments", "POST", {"body": NEW_REQUIREMENT})
                        log(f"#{number}: the owner commented a new requirement while "
                            f"#{pull['number']} is open on {head[:7]}")
                        if tick(number):
                            log(f"#{number}: the owner ticked a box of the plan")
                    elif head and carrying(pull["number"]) and not own(
                        comments(pull["number"]), NO_CHANGE
                    ):
                        g.api(f"issues/{pull['number']}/comments", "POST", {"body": NO_CHANGE})
                        log(f"#{pull['number']}: the owner asked a question on "
                            f"{pull['head']['sha'][:7]}")
                        return
            except SystemExit as exc:  # a transient API error: look again
                log(f"#{number}: {exc}")
            time.sleep(FAST_POLL)

    thread = threading.Thread(target=watch, daemon=True)
    thread.start()
    return thread


def asked_none(run, comment):
    """True for a round that found its comments ask for no change. Its outcome is
    `no_change_asked`, or what its merge or review that followed ended as, such as
    `merge_refused`, so its comment says it too."""
    return run.get("outcome") == "no_change_asked" or any(
        words in comment["body"]
        for words in ("The comment asked for no change", "found that the comment asks for no change")
    )


def rounds(said):
    """(run record, its comment) for each run comment that ended, oldest first."""
    return [
        (r, c) for kind, r, c in g.markers(said)
        if kind == "run" and (r.get("outcome") or r.get("status") not in (None, "running"))
    ]


def step_split(number):
    """Edits the split issue once autopilot filed its three parts, and closes a dropped part
    that waits for a person. Returns a line for the log, or None."""
    issue = g.api(f"issues/{number}")
    if issue["state"] != "open":
        return None
    parts = sub_issues(number)
    if issue["body"].strip() != SPLIT_EDITED.strip():
        if len(parts) == 3:
            g.api(f"issues/{number}", "PATCH", {"body": SPLIT_EDITED})
            return f"#{number}: the owner edited the split issue: one part changes, one goes"
        return None
    said = comments(number)
    fifth = next((p for p in parts if "fifth" in p["title"]), None)
    if fifth and fifth["state"] == "open" and mentioned(said) and f"#{fifth['number']}" in "".join(
        c["body"] for c in said if c["user"]["login"] == g.APP and MENTION in c["body"]
    ):
        pull = pull_of(fifth["number"])
        if pull and pull["state"] == "open":
            g.api(f"pulls/{pull['number']}", "PATCH", {"state": "closed"})
        g.api(f"issues/{fifth['number']}", "PATCH",
              {"state": "closed", "state_reason": "not_planned"})
        return f"#{fifth['number']}: the owner closed the dropped part, which waited for a person"
    return None


def watch(milestone, hours):
    mad, split = scenario(milestone)
    while_open(mad, hours)
    deadline = time.time() + hours * 3600
    last_seen, last_change = None, time.time()
    while time.time() < deadline:
        for step in (lambda: step_changes(mad), lambda: step_split(split)):
            try:
                line = step()
            except SystemExit as exc:  # a transient API error: look again
                line = f"look again: {exc}"
            if line:
                log(line)
                last_change = time.time()
        # Its own issues only: other scenarios may share the milestone.
        own_issues = {mad, split} | {p["number"] for p in sub_issues(split)}
        issues = [i for i in g.milestone_issues(milestone) if i["number"] in own_issues]
        seen = sorted((i["number"], i["state"], i["comments"], i["updated_at"]) for i in issues)
        if seen != last_seen:
            last_seen, last_change = seen, time.time()
            log(", ".join(f"#{n} {s}" for n, s, _, _ in seen))
        if all(i["state"] == "closed" for i in issues):
            return "done"
        if time.time() - last_change > QUIET_MINUTES * 60:
            return f"nothing changed for {QUIET_MINUTES} minutes"
        time.sleep(g.POLL)
    return f"not done after {hours} hours"


# --- Check ----------------------------------------------------------------------------------


def check(milestone):
    mad, split = scenario(milestone)
    results = []

    def result(name, ok, detail):
        results.append((name, bool(ok), detail))

    # The changed issue.
    issue = g.api(f"issues/{mad}")
    said = comments(mad)
    issue_plans = plans(said)
    edit = edited_at(mad)
    asked = [p for p in issue_plans if "### Questions" in p["body"]]
    after = [p for p in issue_plans if edit and p["created_at"] > edit]
    whys = [c["body"] for c in said if c["user"]["login"] == g.APP and "**Why:**" in c["body"]]
    replanned_why = [w for w in whys if "edited the issue" in w]
    result("an edit of the issue plans it again",
           asked and after and not any("### Questions" in p["body"] for p in after)
           and any("Since the last plan" in p["body"] for p in after) and replanned_why,
           f"#{mad}: {len(issue_plans)} plans, {len(asked)} with questions, "
           f"{len(after)} after the edit; Why lines naming the edit: {len(replanned_why)}")
    pull = pull_of(mad)
    pull_said = comments(pull["number"]) if pull else []
    done = rounds(pull_said)
    required = own(said, NEW_REQUIREMENT)
    fixes = [
        r for r, c in done
        if required and c["created_at"] > required["created_at"] and r.get("action") == "fix"
        and r.get("outcome") not in (None, "no_change_asked", "carry_on")
    ]
    revised = bool(issue_plans) and "TypeError" in issue_plans[-1]["body"]
    eyes = required and any(
        r["content"] == "eyes" and r["user"]["login"] == g.APP
        for r in g.api(f"issues/comments/{required['id']}/reactions") or []
    )
    merged_at = (pull or {}).get("merged_at") or ""
    before = bool(required and merged_at and required["created_at"] < merged_at)
    result("a change while the pull request is open is carried on before the merge",
           before and fixes and revised and eyes,
           f"#{mad}: requirement {'commented' if required else 'not commented'}, before the "
           f"merge: {before}, {len(fixes)} fix rounds after it, criteria revised: {revised}, "
           f"👀: {bool(eyes)}")
    carries = [
        r for r, c in done
        if required and c["created_at"] > required["created_at"]
        and r.get("trigger") == "fix (autopilot)" and not asked_none(r, c)
    ]
    failed = [f"round {r.get('round')} {r.get('outcome')}" for r, c in done
              if r.get("status") == "failure"]
    outcomes = ", ".join(str(r.get("outcome")) for r in carries) or "-"
    result("each change is carried by one round, and no round fails",
           len(carries) == 1 and not failed,
           f"#{pull['number'] if pull else '-'}: {len(carries)} autopilot fix rounds carried "
           f"a change ({outcomes}); failed rounds: {', '.join(failed) or 'none'}")
    question = own(pull_said, NO_CHANGE)
    no_change = [r for r, c in done if asked_none(r, c)]
    result("a comment that asks for no change starts no fix agent",
           question and no_change,
           f"#{pull['number'] if pull else '-'}: question "
           f"{'asked' if question else 'not asked'}"
           f"{' before the merge' if question and merged_at and question['created_at'] < merged_at else ''}, "
           f"{len(no_change)} rounds no_change_asked")
    ticked_by_app = bool(issue_plans) and re.search(r"^\s*- \[x\]", issue_plans[-1]["body"], re.M)
    result("the App ticks the criteria the review verified", ticked_by_app,
           f"#{mad}: the latest plan has {'a' if ticked_by_app else 'no'} ticked criterion")
    owner_edits = [p for p in issue_plans if plan_editors(p["id"]) - {g.APP.removesuffix("[bot]")}]
    result("a writer's tick leaves the plan NexKit's, and the item goes on",
           owner_edits and merged_at and issue["state_reason"] == "completed"
           and after and not mentioned(said, after[0]["created_at"]),
           f"#{mad}: plans the owner ticked: {len(owner_edits)}; pull request "
           f"{'merged' if merged_at else 'not merged'}; asked a person after the plan: "
           f"{mentioned(said, after[0]['created_at']) if after else '-'}")
    run_comments = [c for c in pull_said + said
                    if c["user"]["login"] == g.APP and "<!-- nexkit:run " in c["body"]]
    result("every run comment says why it started",
           run_comments and all("**Why:**" in c["body"] for c in run_comments),
           f"#{mad}: {sum('**Why:**' in c['body'] for c in run_comments)} of "
           f"{len(run_comments)} run comments have a Why line")

    # The revised split.
    parent = g.api(f"issues/{split}")
    parent_said = comments(split)
    parts = sub_issues(split)
    edit = edited_at(split)
    replans = [p for p in plans(parent_said) if edit and p["created_at"] > edit]
    result("an edit of a split issue plans it again", replans,
           f"#{split}: {len(plans(parent_said))} plans, {len(replans)} after the edit")
    cubes = next((p for p in parts if "cubes" in p["title"]), None)
    cubes_said = comments(cubes["number"]) if cubes else []
    rewrote = [c for c in cubes_said
               if c["user"]["login"] == g.APP and c["body"].startswith(REWROTE)]
    followed = rewrote and (
        any(p["created_at"] > rewrote[0]["created_at"] for p in plans(cubes_said))
        or any(r.get("action") == "fix" for r in runs(comments(pull_of(cubes["number"])["number"]))
               if pull_of(cubes["number"]))
    )
    result("a changed part follows the change",
           cubes and rewrote and "bool" in (cubes.get("body") or "") and followed,
           f"#{cubes['number'] if cubes else '-'}: rewritten: {bool(rewrote)}, "
           f"planned again or fixed after it: {bool(followed)}")
    fifth = next((p for p in parts if "fifth" in p["title"]), None)
    by = ((g.api(f"issues/{fifth['number']}") if fifth else {}).get("closed_by") or {}).get("login")
    waited = fifth and mentioned(parent_said) and f"#{fifth['number']}" in "".join(
        c["body"] for c in parent_said if c["user"]["login"] == g.APP and MENTION in c["body"])
    result("a dropped part closes, or waits for a person while its work is under way",
           fifth and fifth["state"] == "closed" and fifth["state_reason"] == "not_planned"
           and (by == g.APP or waited),
           f"#{fifth['number'] if fifth else '-'}: {fifth['state'] if fifth else '-'} "
           f"by {by}, waited for a person: {bool(waited)}")
    kept = [p for p in parts if p is not fifth]
    merged = [p for p in kept if p["state_reason"] == "completed"
              and (pull_of(p["number"]) or {}).get("merged_at")]
    waits = [r for p in kept for r in runs(comments((pull_of(p["number"]) or {}).get("number", p["number"])))
             if r.get("outcome") == "split_waiting"]
    result("the kept parts merge and the parent closes",
           len(merged) == 2 and parent["state"] == "closed"
           and parent["state_reason"] == "completed",
           f"#{split}: {len(merged)} of 2 kept parts merged, parent {parent['state']}; "
           f"merges that waited for the re-plan: {len(waits)}")
    return results


def report(milestone, results, stopped=None):
    print(f"\nverify changes: milestone {milestone}")
    if stopped:
        print(f"stopped: {stopped}")
    width = max(len(name) for name, _, _ in results)
    for name, ok, detail in results:
        print(f"{'PASS' if ok else 'FAIL'}  {name.ljust(width)}  {detail}")
    return all(ok for _, ok, _ in results)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="Start the scenarios, watch them, check them")
    resume = sub.add_parser("watch", help="Watch a milestone that `run` started, then check it")
    resume.add_argument("milestone", type=int)
    changed = sub.add_parser("changed", help="Open the changed issue again in a milestone, "
                             "which `watch` then carries on")
    changed.add_argument("milestone", type=int)
    again = sub.add_parser("check", help="Check a milestone's scenarios")
    again.add_argument("milestone", type=int)
    run.add_argument("--milestone", type=int,
                     help="An open milestone to share, whose issues autopilot carries too")
    for command in (run, resume):
        command.add_argument("--hours", type=float, default=3)
    args = parser.parse_args()
    if args.command == "changed":
        _, split = scenario(args.milestone)
        mad = g.api("issues", "POST", {"title": MED_TITLE, "body": MED_BODY,
                                       "milestone": args.milestone})
        description = g.api(f"milestones/{args.milestone}")["description"] or ""
        g.api(f"milestones/{args.milestone}", "PATCH", {"description": NOTE.sub(
            f"changes: #{mad['number']}, #{split}", description)})
        log(f"milestone {args.milestone}: #{mad['number']} (changes)")
        return
    milestone = start(args.milestone) if args.command == "run" else args.milestone
    stopped = None
    if args.command in ("run", "watch"):
        outcome = watch(milestone, args.hours)
        stopped = None if outcome == "done" else outcome
    ok = report(milestone, check(milestone), stopped)
    sys.exit(0 if ok and not stopped else 1)


if __name__ == "__main__":
    main()
