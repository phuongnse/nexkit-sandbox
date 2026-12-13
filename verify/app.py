#!/usr/bin/env python3
"""verify app: NexKit's engine in an application host of the sandbox's own.

The application is a café's menu. SQLite holds its records (products and categories), its
requests and each request's state document. Agents read and change records only through the
application's MCP server (`verify/app/mcp_server.py`), on a draft that the application
publishes when the engine accepts it. The host reaches the engine only as a program,
`nexkit-engine serve` from the candidate's checkout, and carries out the actions the engine
asks for. Its runner is Claude Code allowed only the MCP server's tools: the "model with
tools" kind of docs/engine-hosts.md#runners.

  python3 verify/app.py run --kit ~/repos/nexkit            # real agents, a cheap model
  python3 verify/app.py run --kit ~/repos/nexkit --stub     # the conformance fixtures, no agent

Prints a pass/fail table. Standard library only.
"""

import argparse
import copy
import http.client
import json
import sqlite3
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
SERVER = HERE / "app" / "mcp_server.py"
TIME = "%Y-%m-%dT%H:%M:%SZ"
FINAL = ("accepted", "noChange", "dropped")
PERSON = {"id": "owner", "role": "decides"}
STEPS = 300  # the most events one run sends, so that a scenario cannot loop

# The published menu the requests start from.
SEED = [
    ("c1", "category", {"name": "coffee"}),
    ("c2", "category", {"name": "tea"}),
    ("c3", "category", {"name": "seasonal"}),
    ("p1", "product", {"name": "Espresso", "price": 2.5, "category": "coffee"}),
    ("p2", "product", {"name": "Latte", "price": 3.5, "category": "coffee"}),
    ("p3", "product", {"name": "Green tea", "price": 3.0, "category": "tea"}),
    ("p4", "product", {"name": "Chai", "price": 3.5, "category": "tea"}),
]

# R1 goes from its plan to the accept, with a person who approves the plan.
R1 = (
    "R1",
    "Rename the tea category",
    "Rename the category `tea` to `teas`, and move every product of `tea` to `teas`. Change "
    "nothing else.",
)
# R2's plan must ask a question, which the engine answers with its recommended option. Its
# change then fails a validation rule that no prompt names, and a fix round follows.
R2 = (
    "R2",
    "Add a mocha",
    "Add a product `Mocha` to the category `coffee`.\n\nOne decision is the owner's, and this "
    "text does not settle it: its price, either 4.0 or 4.5. Until the owner answers it in the "
    "discussion, the plan asks it as a question with both options and recommends 4.5.",
)

# R3 needs the one protected record, so it waits for a person to make the change by hand.
R3 = (
    "R3",
    "Rename the seasonal category",
    "Rename the category `seasonal` to `specials`. Change nothing else.",
)
# R4's checks never pass: the validation fails for a cause outside the menu, which no agent can
# change, so the fix rounds run out and the request waits for a person, never accepted.
R4 = (
    "R4",
    "Add a flat white",
    "Add a product `Flat white` priced 3.8 to the category `coffee`.",
)
# R5's first plan run stops on a transient error, which the engine runs again after its wait;
# then the person who sent it drops it.
R5 = (
    "R5",
    "Add an iced tea",
    "Add a product `Iced tea` priced 3.5 to the category `tea`.",
)
PROTECTED = ["category seasonal"]
OUTSIDE = (
    "the price list service did not answer, so the menu's validation could not finish; "
    "it fails until that service is back"
)

BASE = {
    "planApproval": "person",
    "answers": "never",
    "reviewAfterFailingChecks": "onlyAfterPassing",
    "accept": "autoWhenPassed",
    "fixRounds": 2,
    "whenRoundsRunOut": "person",
    "conflicts": "person",
    "conflictRounds": 1,
    "splits": False,
    "parentEnd": "whenPartAccepted",
    "afterFailure": "person",
    "retryWaits": [1, 2],
    "budgets": {
        "plan": {"seconds": 600},
        "implement": {"seconds": 900},
        "fix": {"seconds": 900},
        "review": {"seconds": 600},
        "item": {"tokens": 3000000, "seconds": 5400},
    },
}
POLICIES = {
    "R1": BASE,
    "R2": {**BASE, "planApproval": "autoWhenClean", "answers": "recommended"},
    "R3": {**BASE, "planApproval": "autoWhenClean"},
    "R4": {**BASE, "planApproval": "autoWhenClean", "fixRounds": 1},
    "R5": BASE,
}
NO_CHANGE = [
    "The menu's records already hold what the request asks for.",
    "The request asks for what the menu's own rules forbid, and no record could change that.",
]
WORDS = {
    "itemKind": "request",
    "itemKinds": "requests",
    "changeKind": "draft",
    "source": "in the menu application",
    "readers": "in the menu application",
    "approve": "*Approve*",
    "fixRound": "*Request changes*",
    "commands": "the application's actions",
    "systemName": "Menu",
    "idMark": "",
    "projectKind": "menu",
}
WORKSPACE_TEXT = {
    "location": "reading and editing the menu's records with the application's tools",
    "reviewLocation": "The review sees the draft as it is now, through the application's tools.",
    "candidate": "the candidate draft",
    "instructions": "its record kinds: products (name, price, category) and categories (name)",
    "saving": "Do not publish the draft. The application saves each edit.",
    "leftovers": "Leave no scratch records in the draft.",
    "summaryUse": "the draft's note",
    "checksOn": "run on this exact draft",
    "diffHeading": "Changes against",
    "pipeline": "the application's validation rules",
    "pipelineFiles": "validation rules",
    "pipelineFile": "a validation rule",
    "protectedExample": "`category coffee`",
    "protectedKind": "record",
    "protectedKinds": "records",
    "personChange": "in this draft",
    "fixLocation": "reading and editing, with the application's tools, the records of",
    "earlierWork": "The draft already holds earlier edits.",
    "mergeRule": "Do not take in the published menu yourself. The application does that.",
    "versionKind": "revision",
    "baseKind": "published menu",
    "mergeInto": "into the draft, without saving it",
    "lastMerged": "this draft last took it in",
    "mergeUndo": "do not discard or publish it.",
    "sideHistory": "The draft's history shows what each side changed.",
    "sideNote": "A side's note is not an answer.",
    "conflictRule": "Leave each conflicted field with one value.",
    "otherVersions": "Any later revisions were saved without a fix round.",
    "workspaceName": "this draft's history",
    "locationForm": "the record and its field, such as `p2 › price`, or an empty string",
}


def now():
    return datetime.now(timezone.utc).strftime(TIME)


# --- The engine -----------------------------------------------------------------------------


class Engine:
    """`nexkit-engine serve` from the candidate's checkout, reached over HTTP."""

    def __init__(self, kit):
        # cli/ from NexKit 7.2.0, bin/ before it.
        program = next(
            (kit / folder / "nexkit-engine" for folder in ("cli", "bin")
             if (kit / folder / "nexkit-engine").is_file()),
            kit / "cli" / "nexkit-engine",
        )
        self.process = subprocess.Popen(
            [sys.executable, str(program), "serve", "--port", "0"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
        )
        line = self.process.stdout.readline()
        if not line.startswith("nexkit-engine serves http://127.0.0.1:"):
            raise SystemExit(f"the engine did not start: {line!r}")
        self.port = int(line.rsplit(":", 1)[1])
        self.describe = self.call("describe", {})

    def call(self, name, body):
        body = {"protocol": 1, "call": name, **body}
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        try:
            connection.request("POST", f"/{name}", body=json.dumps(body).encode())
            response = connection.getresponse()
            data = response.read()
        finally:
            connection.close()
        if response.status != 200:
            raise RuntimeError(f"the engine refused {name}: {data.decode()[:2000]}")
        return json.loads(data)

    def close(self):
        self.process.terminate()
        self.process.wait(timeout=10)


def plain(value):
    """A schema without the keys that only describe it: `$schema`, `$id`, and `x-since`, the
    protocol's minor version of a field, which a strict validator such as Claude Code's
    `--json-schema` refuses as an unknown keyword."""
    if isinstance(value, dict):
        return {k: plain(v) for k, v in value.items() if k not in ("$schema", "$id", "x-since")}
    if isinstance(value, list):
        return [plain(v) for v in value]
    return value


# --- Runners --------------------------------------------------------------------------------


class ClaudeRunner:
    """Claude Code with no built-in tool, allowed only the application's MCP tools."""

    def __init__(self, model, db):
        self.model, self.db = model, db

    def run(self, stage, prompt, schema, draft, access, seconds):
        tools = ["list_records", "get_record"] + (
            ["put_record", "delete_record"] if access == "write" else []
        )
        with tempfile.TemporaryDirectory(prefix="verify-app-") as folder:
            config = Path(folder) / "mcp.json"
            config.write_text(json.dumps({"mcpServers": {"menu": {
                "command": sys.executable,
                "args": [str(SERVER)],
                "env": {"APP_DB": str(self.db), "APP_DRAFT": draft or "", "APP_ACCESS": access},
            }}}))
            cmd = [
                "claude", "-p", "--output-format", "json", "--model", self.model,
                "--json-schema", json.dumps(schema), "--tools", "", "--strict-mcp-config",
                "--mcp-config", str(config), "--no-session-persistence",
                "--allowedTools", ",".join(f"mcp__menu__{t}" for t in tools),
            ]
            started = time.time()
            try:
                done = subprocess.run(
                    cmd, input=prompt, capture_output=True, text=True, cwd=folder,
                    timeout=seconds,
                )
            except subprocess.TimeoutExpired:
                return agent_result(timedOut=True, seconds=int(time.time() - started))
        spent = int(time.time() - started)
        try:
            answer = json.loads(done.stdout)
        except ValueError:
            return agent_result(transient=True, seconds=spent,
                                error=(done.stderr or done.stdout)[-500:] or "no answer")
        usage = answer.get("usage") or {}
        tokens = {
            "input": usage.get("input_tokens", 0) + usage.get("cache_creation_input_tokens", 0),
            "cached": usage.get("cache_read_input_tokens", 0),
            "output": usage.get("output_tokens", 0),
        }
        output = answer.get("structured_output")
        if output is None:
            return agent_result(tokens=tokens, seconds=spent, noResult=True,
                                error=str(answer.get("result") or answer.get("subtype"))[:500])
        return agent_result(output=output, tokens=tokens, seconds=spent)


class StubRunner:
    """The conformance suite's agent results, in a fixed order per stage: no agent runs."""

    def __init__(self, kit, db):
        self.fixtures = json.loads((kit / "tests/conformance/fixtures.json").read_text())
        self.db = db
        self.plans = {}

    def run(self, stage, prompt, schema, draft, access, seconds):
        if stage == "plan":
            request = next(
                (r for r, word in (("R3", "specials"), ("R4", "Flat white"), ("R5", "Iced tea"),
                                   ("R2", "Mocha")) if word in prompt),
                "R1",
            )
            count = self.plans[request] = self.plans.get(request, 0) + 1
            name = "planRecommended" if request == "R2" and count == 1 else "plan"
            if request == "R3":
                name = "planProtected"
        else:
            name = stage
        if access == "write" and draft:
            # The agent's edit: R1 renames the category, R2 adds the mocha, and its fix round
            # sets what the validation asked for.
            with sqlite3.connect(self.db) as connection:
                edits = {
                    "R1": [("c2", "category", {"name": "teas"}),
                           ("p3", "product", {"name": "Green tea", "price": 3.0,
                                              "category": "teas"}),
                           ("p4", "product", {"name": "Chai", "price": 3.5, "category": "teas"})],
                    "R2": [("p5", "product", {"name": "Mocha", "price": 4.5, "category": "coffee",
                                              **({"addedBy": "R2"} if stage == "fix" else {})})],
                    "R4": [("p6", "product", {"name": "Flat white", "price": 3.8,
                                              "category": "coffee", "addedBy": "R4"})],
                }[draft.split("-")[1]]
                for rid, kind, data in edits:
                    connection.execute(
                        "INSERT OR REPLACE INTO records VALUES (?, ?, ?, ?)",
                        (rid, draft, kind, json.dumps(data, sort_keys=True)),
                    )
                connection.execute(
                    "UPDATE drafts SET revision = revision + 1 WHERE id = ?", (draft,)
                )
        output = copy.deepcopy(self.fixtures[name])
        return agent_result(output=output, tokens={"input": 1000, "cached": 0, "output": 100},
                            seconds=1)


def agent_result(**given):
    return {
        "output": None, "tokens": None, "limit": None, "transient": False, "noResult": False,
        "error": None, "session": None, "changeVersion": None, "timedOut": False,
        "seconds": None, **given,
    }


# --- The application ------------------------------------------------------------------------


SCHEMA = """
CREATE TABLE records (id TEXT, draft TEXT, kind TEXT, data TEXT, PRIMARY KEY (id, draft));
CREATE TABLE drafts (id TEXT PRIMARY KEY, item TEXT, revision INTEGER, base INTEGER);
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE items (id TEXT PRIMARY KEY, title TEXT, body TEXT, state TEXT, draft TEXT,
                    checks TEXT, closed INTEGER DEFAULT 0);
CREATE TABLE events (seq INTEGER PRIMARY KEY AUTOINCREMENT, item TEXT, body TEXT);
CREATE TABLE texts (ref TEXT, item TEXT, name TEXT, body TEXT, PRIMARY KEY (item, name, ref));
CREATE TABLE discussion (seq INTEGER PRIMARY KEY AUTOINCREMENT, item TEXT, author TEXT,
                         at TEXT, kind TEXT, text TEXT);
CREATE TABLE log (seq INTEGER PRIMARY KEY AUTOINCREMENT, item TEXT, what TEXT, body TEXT);
"""


class App:
    def __init__(self, db, engine, runner):
        self.path, self.engine, self.runner = db, engine, runner
        self.db = sqlite3.connect(db, timeout=30, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self.db.execute("INSERT INTO meta VALUES ('release', '1')")
        for rid, kind, data in SEED:
            self.put("", rid, kind, data)
        self.timers = {}  # wait action id -> (item, action, until)
        self.counter = 0

    # Storage.

    def put(self, draft, rid, kind, data):
        self.db.execute("INSERT OR REPLACE INTO records VALUES (?, ?, ?, ?)",
                        (rid, draft, kind, json.dumps(data, sort_keys=True)))

    def records(self, draft=""):
        rows = self.db.execute(
            "SELECT id, kind, data FROM records WHERE draft = ? ORDER BY id", (draft,)
        )
        return {r["id"]: (r["kind"], json.loads(r["data"])) for r in rows}

    def item(self, item):
        return self.db.execute("SELECT * FROM items WHERE id = ?", (item,)).fetchone()

    def state(self, item):
        row = self.item(item)
        return json.loads(row["state"]) if row["state"] else None

    def log(self, item, what, body=None):
        self.db.execute("INSERT INTO log (item, what, body) VALUES (?, ?, ?)",
                        (item, what, json.dumps(body)))

    def logged(self, item, what):
        rows = self.db.execute("SELECT body FROM log WHERE item = ? AND what = ? ORDER BY seq",
                               (item, what))
        return [json.loads(r["body"]) for r in rows]

    def text(self, item, name, ref):
        row = self.db.execute("SELECT body FROM texts WHERE item = ? AND name = ? AND ref = ?",
                              (item, name, str(ref))).fetchone()
        return json.loads(row["body"]) if row else None

    def queue(self, item, event):
        self.db.execute("INSERT INTO events (item, body) VALUES (?, ?)",
                        (item, json.dumps(event)))

    def release(self):
        return int(self.db.execute("SELECT value FROM meta WHERE key = 'release'").fetchone()[0])

    # The engine's step, one event of a request at a time, oldest first.

    def send(self, item, event):
        self.counter += 1
        event = {"protocol": 1, "id": f"{item}:e{self.counter}", "item": item, "at": now(),
                 **event}
        old = self.state(item)
        answer = self.engine.call(
            "step", {"state": old, "event": event, "policies": copy.deepcopy(POLICIES[item])}
        )
        state = answer["state"]
        if answer["changed"]:
            expected = (old or {"revision": 0})["revision"] + 1
            assert state["revision"] == expected, f"{item}: revision {state['revision']}"
            # The compare-and-set: only the revision this step read is replaced.
            done = self.db.execute(
                "UPDATE items SET state = ? WHERE id = ? AND "
                "coalesce(json_extract(state, '$.revision'), 0) = ?",
                (json.dumps(state), item, expected - 1),
            ).rowcount
            assert done == 1, f"{item}: the state moved under the step"
        self.log(item, "event", {"kind": event["kind"], "state": state["state"]})
        self.check_rule(state)
        pending = {action["id"] for action in state["pending"]}
        for action in answer["actions"]:
            assert action["id"] in pending, f"{action['kind']} {action['id']} was not pending"
            self.log(item, "action", {"kind": action["kind"], "stage": action.get("stage")})
            print(f"  {item} {state['state']}: {action['kind']} {action.get('stage') or ''}",
                  flush=True)
            result = getattr(self, f"do_{action['kind']}")(item, action)
            if result is not None:
                self.queue(item, {"kind": "actionFinished", "action": action["id"],
                                  "changeVersion": action.get("changeVersion"),
                                  "result": result})

    @staticmethod
    def check_rule(state):
        """Each request that is not final has work, a wait, a hold or attention."""
        if state["state"] in FINAL:
            return
        work = any(a["kind"] not in ("show", "needPerson", "close") for a in state["pending"])
        assert work or state["waits"] or state["hold"] or state["attention"], (
            f"{state['item']} in {state['state']} has nothing to do"
        )

    def run(self, react):
        """Sends queued events until none is left and no wait is due; `react` plays the
        person when a request waits for one."""
        for _ in range(STEPS):
            row = self.db.execute("SELECT * FROM events ORDER BY seq LIMIT 1").fetchone()
            if row:
                self.db.execute("DELETE FROM events WHERE seq = ?", (row["seq"],))
                self.send(row["item"], json.loads(row["body"]))
                continue
            if react():
                continue
            if not self.timers:
                return
            wait_id = min(self.timers, key=lambda k: self.timers[k][2])
            item, action, until = self.timers.pop(wait_id)
            time.sleep(max(0, (until - datetime.now(timezone.utc)).total_seconds()))
            self.queue(item, {"kind": "tick", "wait": action["wait"]})
            self.queue(item, {"kind": "actionFinished", "action": action["id"],
                              "changeVersion": None, "result": {}})
        raise RuntimeError(f"more than {STEPS} events")

    # A person's side.

    def submit(self, item, title, body):
        self.db.execute("INSERT INTO items (id, title, body) VALUES (?, ?, ?)",
                        (item, title, body))
        self.queue(item, {
            "kind": "created", "itemKind": "change", "title": title,
            "text": {"name": "body", "ref": item},
            "actors": {"plan": "engine", "change": "engine", "review": "engine"},
            "plan": None, "change": None,
        })
        self.queue(item, {"kind": "requested", "what": "plan", "by": PERSON, "note": "",
                          "plan": None})

    def approve_plan(self, item):
        ref = self.state(item)["plan"]["text"]["ref"]
        self.log(item, "approved", ref)
        self.queue(item, {"kind": "planApproved", "by": PERSON, "plan": ref})

    # Inputs of a stage.

    def plan_text(self, item, ref):
        plan = self.text(item, "plan", ref) or {}
        lines = [plan.get("summary", "")]
        for title, key in (("What changes", "changes"), ("Acceptance criteria",
                                                         "acceptance_criteria")):
            if plan.get(key):
                lines += ["", f"### {title}", *[f"- {x}" for x in plan[key]]]
        if plan.get("decisions"):
            lines += ["", "### Decisions",
                      *[f"- {d['decision']}: {d['reason']}" for d in plan["decisions"]]]
        return "\n".join(lines)

    def diff(self, item):
        draft = self.item(item)["draft"]
        base, mine = self.records(), self.records(draft) if draft else {}
        lines = []
        for rid in sorted(set(base) | set(mine)):
            if base.get(rid) == mine.get(rid):
                continue
            if rid in base:
                lines.append(f"- {rid} {base[rid][0]} {json.dumps(base[rid][1], sort_keys=True)}")
            if rid in mine:
                lines.append(f"+ {rid} {mine[rid][0]} {json.dumps(mine[rid][1], sort_keys=True)}")
        return "\n".join(lines) or "(no difference)"

    def inputs(self, item, action):
        row, state = self.item(item), self.state(item)
        entries = [
            {"id": r["seq"], "author": r["author"], "at": r["at"], "text": r["text"],
             "kind": r["kind"]}
            for r in self.db.execute("SELECT * FROM discussion WHERE item = ? ORDER BY seq",
                                     (item,))
        ]
        plan = state.get("plan") or {}
        found = {
            "item": {"id": item, "title": row["title"], "body": row["body"],
                     "change": row["draft"], "person": False},
            "discussion": {"item": entries},
            "notes": "",
            "workspace": {
                # No session can run the validation, which only the application holds.
                "checks": [{"name": "validate", "run": "the menu's validation",
                            "hostOnly": True}],
                "protected": PROTECTED, "text": WORKSPACE_TEXT,
                # Its agents work through the menu's tools and cannot write tests (1.8).
                "reviewSees": "the draft's records, which the review reads through the "
                              "application's tools",
            },
            "checks": {"results": json.loads(row["checks"]) if row["checks"] else None},
            "diff": {"base": "the published menu", "text": self.diff(item)},
        }
        if plan.get("text"):
            ref = plan["text"]["ref"]
            text = self.plan_text(item, ref)
            found["plan"] = text if plan.get("approved") else None
            # How many entries of the discussion came before the latest plan.
            before = self.text(item, "before", ref)
            found["previousPlan"] = {"text": text, "before": before or 0, "profile": None}
        return {name: found[name] for name in action["inputs"] if name in found}

    # The actions.

    def do_runAgent(self, item, action):
        stage = action["stage"]
        row = self.item(item)
        draft = row["draft"]
        if stage == "implement" and not draft:
            draft = f"d-{item}-1"
            self.new_draft(item, draft)
        policies = copy.deepcopy(POLICIES[item])
        if stage in ("plan", "implement"):
            policies["noChange"] = NO_CHANGE
        words = {**WORDS, "item": f"request {item}", "itemHeading": f"Request {item}",
                 "change": f"draft {draft}" if draft else ""}
        prompt = self.engine.call("prompt", {
            "state": self.state(item), "stage": stage, "inputs": self.inputs(item, action),
            "policies": policies, "words": words, "texts": None,
        })["text"]
        self.log(item, "prompt", {"stage": stage, "text": prompt})
        schema = plain(json.loads((KIT / f"nexkit/protocol/v1/results/{stage}.schema.json")
                                  .read_text()))
        access = {"plan": "read", "review": "read"}.get(stage, "write")
        seconds = POLICIES[item]["budgets"][stage]["seconds"]
        if item == "R5" and stage == "plan" and not self.logged(item, "agent"):
            # The runner's first call stops before the model answers, as an overloaded API
            # does: the engine runs the stage again after its wait (`retryWaits`).
            result = agent_result(transient=True, seconds=0,
                                  error="the model's API was overloaded")
        else:
            result = self.runner.run(stage, prompt, schema, draft if stage != "plan" else "",
                                     access, seconds)
        if draft and stage != "plan":
            revision = self.db.execute("SELECT revision FROM drafts WHERE id = ?",
                                       (draft,)).fetchone()[0]
            result["changeVersion"] = f"r{revision}"
        if result["output"] is not None:
            self.db.execute("INSERT OR REPLACE INTO texts VALUES (?, ?, ?, ?)",
                            (action["id"], item, stage, json.dumps(result["output"])))
            count = self.db.execute("SELECT count(*) FROM discussion WHERE item = ?",
                                    (item,)).fetchone()[0]
            self.db.execute("INSERT OR REPLACE INTO texts VALUES (?, ?, 'before', ?)",
                            (action["id"], item, json.dumps(count)))
        self.log(item, "agent", {"stage": stage, "tokens": result["tokens"],
                                 "seconds": result["seconds"], "error": result["error"],
                                 "output": result["output"]})
        return result

    def new_draft(self, item, draft):
        self.db.execute("INSERT INTO drafts VALUES (?, ?, 1, ?)", (draft, item, self.release()))
        for rid, (kind, data) in self.records().items():
            self.put(draft, rid, kind, data)
        self.db.execute("UPDATE items SET draft = ? WHERE id = ?", (draft, item))

    def validate(self, item):
        """The menu's validation. Its last rule is one no prompt names: each product a draft
        adds says which request added it."""
        draft = self.item(item)["draft"]
        records, release = self.records(draft), self.records()
        categories = {d["name"] for k, d in records.values() if k == "category"}
        problems = [OUTSIDE] if item == "R4" else []
        for rid, (kind, data) in records.items():
            if kind != "product":
                continue
            if not isinstance(data.get("name"), str) or not data["name"].strip():
                problems.append(f"{rid}: a product needs a name")
            price = data.get("price")
            if isinstance(price, bool) or not isinstance(price, (int, float)) or price <= 0:
                problems.append(f"{rid}: the price must be a number above 0")
            if data.get("category") not in categories:
                problems.append(f"{rid}: category {data.get('category')!r} does not exist")
            if rid not in release and data.get("addedBy") != item:
                problems.append(f"{rid}: a product that a draft adds must have the field "
                                f"`addedBy` set to the request's id, {item!r}")
        return problems

    def do_runChecks(self, item, action):
        problems = self.validate(item)
        ok = not problems
        output = "validate: every rule holds" if ok else "validate:\n" + "\n".join(problems)
        results = [{"name": "validate", "run": "the menu's validation", "passed": ok,
                    "exitCode": 0 if ok else 1, "output": output}]
        self.db.execute("UPDATE items SET checks = ? WHERE id = ?", (json.dumps(results), item))
        self.log(item, "checks", {"passed": ok, "output": output})
        return {"checks": [{"name": "validate", "passed": ok, "skipped": False,
                            "signature": None if ok else "; ".join(problems)[:200],
                            "knownBaseFailure": False}]}

    def changed(self, item):
        draft = self.item(item)["draft"]
        revision = self.db.execute("SELECT revision FROM drafts WHERE id = ?",
                                   (draft,)).fetchone()[0]
        version = f"r{revision}"
        observed = {"changeId": draft, "version": version, "conflicts": False, "merged": False,
                    "empty": self.diff(item) == "(no difference)"}
        return {"change": {"id": draft, "version": version}, "refused": None,
                "observed": observed}

    def do_publish(self, item, action):
        return self.changed(item)

    def do_updateChange(self, item, action):
        return self.changed(item)

    def do_replaceChange(self, item, action):
        count = self.db.execute("SELECT count(*) FROM drafts WHERE item = ?", (item,)).fetchone()
        self.new_draft(item, f"d-{item}-{count[0] + 1}")
        result = self.changed(item)
        del result["refused"]
        return result

    def do_withdrawChange(self, item, action):
        self.db.execute("UPDATE items SET draft = NULL WHERE id = ?", (item,))
        return {}

    def do_wait(self, item, action):
        until = datetime.strptime(action["until"], TIME).replace(tzinfo=timezone.utc)
        self.timers[action["id"]] = (item, action, until)

    def do_accept(self, item, action):
        """Publishes the draft as the new menu."""
        draft = self.item(item)["draft"]
        self.db.execute("DELETE FROM records WHERE draft = ''")
        for rid, (kind, data) in self.records(draft).items():
            self.put("", rid, kind, data)
        self.db.execute("UPDATE meta SET value = ? WHERE key = 'release'",
                        (str(self.release() + 1),))
        self.log(item, "accepted", draft)
        return {"accepted": True, "refusal": None, "text": ""}

    def do_cancel(self, item, action):
        self.timers.pop(action["action"], None)
        return {"tokens": None, "seconds": None}

    def do_close(self, item, action):
        self.db.execute("UPDATE items SET closed = 1 WHERE id = ?", (item,))
        return {}

    def do_needPerson(self, item, action):
        self.log(item, "needPerson", {"reason": action["reason"], "text": action["text"]})
        return {}

    def do_show(self, item, action):
        text = action["text"]
        if action["what"] == "answers":
            plan = self.text(item, "plan", text["ref"]) or {}
            lines = ["Menu answers for the owner, with the option Menu recommended:", ""]
            for index, q in enumerate(plan.get("questions", []), 1):
                if q.get("recommended"):
                    lines += [f"{index}. {q['question']}",
                              f"   **{q['options'][q['recommended'] - 1]}**"]
            self.db.execute(
                "INSERT INTO discussion (item, author, at, kind, text) VALUES (?, ?, ?, ?, ?)",
                (item, "Menu", now(), "answers", "\n".join(lines)),
            )
        self.log(item, "show", {"what": action["what"], "text": text})
        return {}

    def do_createParts(self, item, action):
        raise RuntimeError("the menu's requests are never split")


# --- The scenarios and their check ----------------------------------------------------------


def scenarios(app):
    for request in (R1, R2, R3, R4, R5):
        app.submit(*request)

    def waits_for_approval(item):
        state = app.state(item)
        return (state and state["state"] == "awaitingApproval" and (state.get("plan") or {})
                and not state["plan"].get("approved"))

    def react():
        if waits_for_approval("R1") and not app.logged("R1", "approved"):
            app.approve_plan("R1")
            return True
        if waits_for_approval("R5") and not app.logged("R5", "dropped"):
            app.log("R5", "dropped", True)
            app.queue("R5", {"kind": "dropRequested", "by": PERSON, "reason": ""})
            return True
        return False

    app.run(react)


def check(app):
    results = []

    def result(name, ok, detail):
        results.append((name, bool(ok), detail))

    def stages(item):
        return [a["stage"] for a in app.logged(item, "agent")]

    r1, r2 = app.state("R1") or {"state": None}, app.state("R2") or {"state": None}
    menu = app.records()
    result("request from plan to accept",
           r1["state"] == "accepted" and app.logged("R1", "approved")
           and stages("R1") == ["plan", "implement", "review"]
           and menu["c2"][1]["name"] == "teas"
           and all(d["category"] != "tea" for k, d in menu.values() if k == "product"),
           f"R1 {r1['state']}: " + " → ".join(stages("R1")))
    plans = [a["output"] or {} for a in app.logged("R2", "agent") if a["stage"] == "plan"]
    answered = [s for s in app.logged("R2", "show") if s["what"] == "answers"]
    result("question and its answer",
           len(plans) >= 2 and plans[0].get("questions") and answered
           and not plans[-1].get("questions"),
           f"{len(plans)} plans, the first with {len(plans[0].get('questions', []))} questions"
           if plans else "no plan")
    checks = [c["passed"] for c in app.logged("R2", "checks")]
    mocha = [d for k, d in menu.values() if k == "product" and d.get("name") == "Mocha"]
    result("failing check and its fix round",
           r2["state"] == "accepted" and checks[:1] == [False] and checks[-1:] == [True]
           and "fix" in stages("R2") and mocha and mocha[0].get("addedBy") == "R2",
           f"R2 {r2['state']}: " + " → ".join(stages("R2")) + f"; checks {checks}")
    result("the accepted menu",
           mocha and mocha[0].get("price") == 4.5 and not app.validate_release(),
           f"{len(menu)} records; mocha {mocha[0] if mocha else 'missing'}")
    r3, r4, r5 = (app.state(i) or {"state": None} for i in ("R3", "R4", "R5"))
    reason = (r3.get("attention") or {}).get("reason")
    result("a protected record waits for a person",
           r3["state"] not in FINAL and reason == "handMadeChange"
           and stages("R3") == ["plan"] and menu["c3"][1]["name"] == "seasonal",
           f"R3 {r3['state']}, waits for {reason or '-'}: " + " → ".join(stages("R3")))
    checks = [c["passed"] for c in app.logged("R4", "checks")]
    flat = [d for k, d in menu.values() if k == "product" and d.get("name") == "Flat white"]
    reason = (r4.get("attention") or {}).get("reason")
    result("failing checks never accept",
           r4["state"] != "accepted" and checks and not any(checks) and not flat
           and (reason or r4["state"] == "failed"),
           f"R4 {r4['state']}, waits for {reason or '-'}: " + " → ".join(stages("R4"))
           + f"; checks {checks}; flat white on the menu: {bool(flat)}")
    runs = app.logged("R5", "agent")
    kinds = [e["kind"] for e in app.logged("R5", "event")]
    result("a transient stop runs again, and a drop ends the request",
           len(runs) >= 2 and runs[0]["output"] is None and runs[1]["output"] is not None
           and "tick" in kinds and r5["state"] == "dropped" and "implement" not in stages("R5"),
           f"R5 {r5['state']}: " + " → ".join(
               f"{a['stage']}{' (transient)' if a['output'] is None else ''}" for a in runs)
           + f"; waited: {'tick' in kinds}")
    items = ("R1", "R2", "R3", "R4", "R5")
    sessions = sum(
        1 for i in items for a in app.logged(i, "agent") if a["tokens"] or a["output"]
    )
    tokens = sum(
        sum((a["tokens"] or {}).get(k, 0) for k in ("input", "cached", "output"))
        for i in items for a in app.logged(i, "agent")
    )
    return results, sessions, tokens


def validate_release(app):
    """The published menu's problems, by the rules every product keeps."""
    records = app.records()
    categories = {d["name"] for k, d in records.values() if k == "category"}
    return [rid for rid, (k, d) in records.items()
            if k == "product" and (d.get("category") not in categories or d.get("price", 0) <= 0)]


App.validate_release = validate_release


def main():
    global KIT
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="Run the scenarios and check them")
    run.add_argument("--kit", required=True, type=Path, help="A checkout of the NexKit candidate")
    run.add_argument("--model", default="haiku")
    run.add_argument("--stub", action="store_true", help="The conformance fixtures, no agent")
    run.add_argument("--db", type=Path, help="Where to keep the database (default: a new file)")
    args = parser.parse_args()
    KIT = args.kit.resolve()
    db = args.db or Path(tempfile.mkdtemp(prefix="verify-app-")) / "menu.sqlite"
    if db.exists():
        raise SystemExit(f"{db} exists: name a new file")
    engine = Engine(KIT)
    try:
        runner = StubRunner(KIT, db) if args.stub else ClaudeRunner(args.model, db)
        app = App(db, engine, runner)
        error = None
        try:
            scenarios(app)
        except (RuntimeError, AssertionError) as caught:
            error = f"{type(caught).__name__}: {caught}"
        results, sessions, tokens = check(app)
    finally:
        engine.close()
    protocol = engine.describe.get("protocol")
    print(f"\nverify app: engine {KIT} (protocol {protocol}), "
          f"{'stub runner' if args.stub else 'Claude Code, ' + args.model}; database {db}")
    if error:
        print(f"stopped: {error}")
    width = max(len(name) for name, _, _ in results)
    for name, ok, detail in results:
        print(f"{'PASS' if ok else 'FAIL'}  {name.ljust(width)}  {detail}")
    print(f"agent sessions: {sessions}, tokens: {tokens}")
    sys.exit(0 if all(ok for _, ok, _ in results) and not error else 1)


KIT = None

if __name__ == "__main__":
    main()
