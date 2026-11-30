# Verifying NexKit on the sandbox

This branch holds the checks that a NexKit release must pass on the sandbox before it ships
([phuongnse/nexkit#320](https://github.com/phuongnse/nexkit/issues/320)). It lives apart from
`main`, so the agents that work on `main` never read the scenarios they are tested by.

Run it from a worktree of this branch:

```sh
git worktree add ../nexkit-sandbox-verify verify
cd ../nexkit-sandbox-verify
python3 verify/github.py run --nexkit ~/repos/nexkit/bin/nexkit
```

## `verify github`

It checks NexKit's GitHub pipeline at the release that `.github/workflows/nexkit.yml` on `main`
pins. It:

1. Makes sure of the ruleset *verify: pull requests up to date*: pull requests into `main` must
   be up to date and pass `nexkit/checks`. Admins bypass it.
2. Resets the project on `main` (`stats.py`, `README.md`, `tests/`) to `verify/baseline/`, so
   the issues' text fits every time.
3. Opens a milestone `verify github <time>` with two issues, which autopilot carries:
   - *Means of fifth and sixth powers* asks for a split into two parts that run at once. Both
     parts append to the same files, so the second to merge conflicts with the base branch.
   - *Name the public functions of stats.py in `__all__`* has the label `last`, so it starts
     after the split's parts. Its plan must ask a question with a recommended option, which
     autopilot answers. While its implement round runs, the script pushes a new public function
     to `main`. The round's change, brought up to date, fails its own test, and a fix round
     follows.
4. Watches until every issue is closed, something waits for a person (with `--nexkit`), nothing
   changes for 45 minutes, or 3 hours pass.
5. Prints a pass/fail table:

| Scenario | Passes when |
|---|---|
| split into parts | autopilot split the issue into two sub-issues |
| implement and merge | both parts closed as completed, each with its pull request merged |
| conflict with the base branch | a part's pull request had an automatic conflict round |
| parent closed | the split issue closed as completed |
| question and its answer | a plan asked, autopilot answered, and a later plan asked nothing |
| failing check and its fix round | a round's checks failed, an automatic fix round passed them, and the pull request merged |
| checkouts fetch only what they read | no job of those runs fetched the `verify` branch or the tag `verify-decoy`, which a checkout of every ref would (phuongnse/nexkit#1198) |

`python3 verify/github.py watch MILESTONE` watches a milestone that `run` started, such as after the script stopped, and `check MILESTONE` prints its table again.

It costs about 14 agent sessions and an hour or more.
