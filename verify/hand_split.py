#!/usr/bin/env python3
"""verify github's hand split: a parent split by hand, whose parts a writer names.

A person files a parent and two sub-issues outside every milestone, so autopilot takes none of
them and no agent runs. The owner comments `/nexkit split` on the parent, then closes both parts
as completed. NexKit must reply with the parts it took, and close the parent as completed when
the last part closes (`close_parent_issues`), as phuongnse/nexkit#1277 says. Before it, such a
parent always waited for a person.

  python3 verify/hand_split.py run     # open, comment, close, check
  python3 verify/hand_split.py check PARENT

`python3 verify/github.py run` runs it too, beside its other scenarios.
Standard library only.
"""

import argparse
import sys
import time

import github as g

TITLE = "verify hand split: a parent whose parts a person filed"
PART_TITLES = ("verify hand split: first part", "verify hand split: second part")
BODY = "A scenario of verify github. NexKit's autopilot does not take it: it is in no milestone."
POLL = 20


def wait(what, minutes, test):
    """The first truthy value of `test()`, polled every POLL seconds, or None after `minutes`."""
    end = time.time() + minutes * 60
    while True:
        value = test()
        if value or time.time() > end:
            return value
        print(f"  waiting: {what}")
        time.sleep(POLL)


def sub_issues(parent):
    return g.api(f"issues/{parent}/sub_issues?per_page=100") or []


def comments(number):
    # One page holds every comment of these issues; it needs no `gh api --slurp`.
    return g.api(f"issues/{number}/comments?per_page=100") or []


def replies(number, after):
    """The App's replies to a command on the issue since `after`: not its state comment, which
    it writes on the same run, nor its comment that closes the parent."""
    return [
        c for c in comments(number)
        if c["user"]["login"] == g.APP and c["created_at"] >= after
        and "nexkit:item-state" not in c["body"] and "nexkit:parent-closed" not in c["body"]
    ]


def start():
    """Open the parent and its two parts, link the parts, and comment `/nexkit split`."""
    for issue in g.api("issues?state=open&milestone=none&per_page=100") or []:
        if issue["title"] in (TITLE, *PART_TITLES) and "pull_request" not in issue:
            g.api(f"issues/{issue['number']}", "PATCH",
                  {"state": "closed", "state_reason": "not_planned"})
    parent = g.api("issues", "POST", {"title": TITLE, "body": BODY})
    for title in PART_TITLES:
        part = g.api("issues", "POST", {"title": title, "body": BODY})
        g.api(f"issues/{parent['number']}/sub_issues", "POST", {"sub_issue_id": part["id"]})
    print(f"hand split: #{parent['number']}, parts "
          + ", ".join(f"#{p['number']}" for p in sub_issues(parent["number"])))
    return parent["number"]


def run():
    parent = start()
    command = g.api(f"issues/{parent}/comments", "POST", {"body": "/nexkit split"})
    reply = wait("NexKit's reply to /nexkit split", 15,
                 lambda: replies(parent, command["created_at"]))
    if reply:
        for part in sub_issues(parent):
            g.api(f"issues/{part['number']}", "PATCH",
                  {"state": "closed", "state_reason": "completed"})
        wait("the parent to close", 20,
             lambda: g.api(f"issues/{parent}")["state"] == "closed")
    return parent


def check(parent):
    """(name, passed, detail) for each check of the scenario."""
    issue = g.api(f"issues/{parent}")
    parts = [p["number"] for p in sub_issues(parent)]
    split = next((c for c in comments(parent) if c["body"].strip() == "/nexkit split"), None)
    answers = replies(parent, split["created_at"]) if split else []
    named = bool(answers) and all(f"#{n}" in answers[0]["body"] for n in parts)
    closed = issue["state"] == "closed" and issue.get("state_reason") == "completed"
    by = (issue.get("closed_by") or {}).get("login")
    return [
        ("hand split: the reply names the parts", named,
         f"#{parent}: {'replied' if answers else 'no reply'}, parts {parts}"),
        ("hand split: NexKit closes the parent as completed", closed and by == g.APP,
         f"#{parent}: {issue['state']} ({issue.get('state_reason')}) by {by}"),
    ]


def report(parent):
    results = check(parent)
    width = max(len(name) for name, _, _ in results)
    for name, ok, detail in results:
        print(f"{'PASS' if ok else 'FAIL'}  {name.ljust(width)}  {detail}")
    return all(ok for _, ok, _ in results)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("run", help="Open the issues, comment, close the parts, check")
    again = sub.add_parser("check", help="Check a hand split's parent again")
    again.add_argument("parent", type=int)
    args = parser.parse_args()
    parent = run() if args.command == "run" else args.parent
    sys.exit(0 if report(parent) else 1)


if __name__ == "__main__":
    main()
