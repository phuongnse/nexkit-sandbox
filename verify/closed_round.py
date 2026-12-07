#!/usr/bin/env python3
"""verify github's closed-round scenario on its own: an issue closed while its implement
round's agent runs, which must publish nothing.

`python3 verify/github.py run` runs it among its failure scenarios. This runs it alone, in a
milestone of its own, for a run whose scenario missed its moment or failed.

  python3 verify/closed_round.py run [--hours 1]
  python3 verify/closed_round.py check ISSUE

Standard library only.
"""

import argparse
import sys
import time
from datetime import datetime

import github as g
import failures as f

# Not the failure scenarios' own issue: a run of them may have merged it, as one that missed
# its moment does.
TITLE = "Mean of twelfth powers"
BODY = f.CLOSED_BODY.replace("ninth", "twelfth").replace("** 9", "** 12")


def run(hours):
    for m in g.api("milestones?state=open") or []:
        if all(i["state"] == "closed" for i in g.milestone_issues(m["number"])):
            # Autopilot stays on a milestone whose issues are all closed until it closes.
            g.api(f"milestones/{m['number']}", "PATCH", {"state": "closed"})
        else:
            raise SystemExit(f"open milestone {m['title']} would come first")
    title = f"verify github {datetime.now():%Y-%m-%d %H:%M} closed round"
    milestone = g.api("milestones", "POST", {"title": title})["number"]
    number = g.api("issues", "POST", {
        "title": TITLE, "body": BODY, "milestone": milestone,
    })["number"]
    print(f"{datetime.now():%H:%M} milestone {milestone}: closed round #{number}", flush=True)
    f.close_while_implemented(number, hours)
    ok = check(number, hours)
    g.api(f"milestones/{milestone}", "PATCH", {"state": "closed"})
    return ok


def settled(number):
    """Whether the issue is closed and every round on it has ended."""
    rows = f.runs(number)
    return (g.api(f"issues/{number}")["state"] == "closed" and bool(rows)
            and all(r.get("status") != "running" for r in rows))


def check(number, hours=1):
    deadline = time.time() + hours * 3600
    while not settled(number):
        if time.time() > deadline:
            print(f"#{number}: not done after {hours} hours")
            break
        time.sleep(g.POLL)
    rows = f.runs(number)
    outcomes = [r.get("outcome") for r in rows if r.get("outcome")]
    branch = g.api(f"git/matching-refs/heads/nexkit/issue-{number}")
    pull = g.pull_of(number)
    ok = "issue_closed" in outcomes and pull is None and not branch
    print(f"{'PASS' if ok else 'FAIL'}  an issue closed during its round publishes nothing  "
          f"#{number}: outcomes {outcomes or '-'}, pull request "
          f"{'none' if pull is None else 'opened'}, branch {'none' if not branch else 'pushed'}")
    return ok


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("run", help="Open the issue, close it while it is implemented, check it") \
        .add_argument("--hours", type=float, default=1)
    sub.add_parser("check", help="Check an issue that `run` opened, once its rounds end") \
        .add_argument("issue", type=int)
    args = parser.parse_args()
    ok = run(args.hours) if args.command == "run" else check(args.issue)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
