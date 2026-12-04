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
| blocked round's question and its answer | after the milestone, an issue outside autopilot's scope that the owner starts with `/nexkit go` and no plan stops as blocked with the owner's question; the owner answers with `/nexkit go <answer>`, and its pull request merges (phuongnse/nexkit#1219) |
| person's pull request reviewed after a push | after the blocked round, a person's pull request is reviewed, pushed to and reviewed again: the second round is stored on the new head, `nexkit/checks` passes there, and nobody is asked to act (phuongnse/nexkit#1246) |
| a protected path waits for a person | an issue whose change is in `.github/` gets a plan that needs a hand-made change, no pull request, and a mention |
| a question with no recommendation waits for a person | an issue whose plan asks a question with no recommended option: autopilot answers nothing and mentions a person |
| an issue closed during its round publishes nothing | the script closes an issue while its implement round runs: the round ends as `issue_closed`, with no branch and no pull request |
| an issue on hold starts nothing | an issue with `on-hold` gets no run, no plan and no pull request |
| an untrusted issue starts nothing | an issue that `untrusted.yml` opens as the Actions bot gets no run, no plan and no pull request |
| checkouts fetch only what they read | no job of those runs fetched the `verify` branch or the tag `verify-decoy`, which a checkout of every ref would (phuongnse/nexkit#1198) |
| hand split: parts a writer names | after the others, with no agent: a parent and two sub-issues in no milestone; the owner comments `/nexkit split`, NexKit replies with the parts, and closes the parent as completed when the owner closes both parts (phuongnse/nexkit#1277). `python3 verify/hand_split.py run` runs it alone |

`python3 verify/github.py watch MILESTONE` watches a milestone that `run` started, such as after the script stopped, and `check MILESTONE` prints its table again.

It costs about 16 agent sessions and an hour and a half.

## `verify app`

It checks NexKit's engine in an application host of the sandbox's own, at the candidate that
`--kit` names (a checkout of NexKit):

```sh
python3 verify/app.py run --kit ~/repos/nexkit            # Claude Code, Haiku
python3 verify/app.py run --kit ~/repos/nexkit --stub     # the conformance fixtures, no agent
```

The application is a café's menu. SQLite holds its records (products and categories), its
requests and each request's state document. Agents reach the records only through the
application's MCP server (`verify/app/mcp_server.py`), on a draft that the application publishes
when the engine accepts it. The host runs `nexkit-engine serve` from `--kit` and calls it over
HTTP. Its runner is Claude Code with no built-in tool, allowed only the MCP tools.

| Scenario | Passes when |
|---|---|
| request from plan to accept | R1 (rename a category): a person approves its plan, and it goes through implement and review to the accept |
| question and its answer | R2's plan asks the owner's question, the engine answers it with the recommended option, and the next plan asks nothing |
| failing check and its fix round | R2's change fails a validation rule that no prompt names, a fix round makes it pass, and it is accepted |
| the accepted menu | the published menu holds R2's product at the recommended price and keeps the rules |
| a protected record waits for a person | R3 renames the one protected record: its plan waits for a hand-made change (`handMadeChange`), and the record stays |
| failing checks never accept | R4's validation fails for a cause outside the menu: its one fix round runs out, it waits for a person, and its product never reaches the menu |
| a transient stop runs again, and a drop ends the request | R5's first plan run stops on a transient error, which the engine runs again after its wait; then the person drops it |

The validation runs in the host and no session can run it, so the host marks it `hostOnly`:
the prompts then say that the application runs it after the round. It costs about 8 agent sessions
and ten minutes.
