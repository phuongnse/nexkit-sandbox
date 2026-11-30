#!/usr/bin/env python3
"""The application's MCP server: the only way an agent reads or changes its records.

It speaks MCP over standard input and output, one JSON-RPC message a line. The environment
names the database (`APP_DB`), the draft the session works on (`APP_DRAFT`, empty for the
published records) and its access (`APP_ACCESS`: `read` or `write`). A write saves the draft at
a new revision, as the application does for each edit. Standard library only.
"""

import json
import os
import sqlite3
import sys

PROTOCOL = "2025-06-18"
DB = os.environ.get("APP_DB", "")
DRAFT = os.environ.get("APP_DRAFT", "")
WRITE = os.environ.get("APP_ACCESS") == "write"

RECORD = {
    "type": "object",
    "properties": {
        "id": {"type": "string", "description": "The record's id, such as p4"},
        "kind": {"type": "string", "enum": ["product", "category"]},
        "data": {"type": "object", "description": "The record's fields"},
    },
    "required": ["id", "kind", "data"],
}
TOOLS = [
    {
        "name": "list_records",
        "description": "List the records of the draft (or of the published menu), "
        "optionally of one kind, with their fields.",
        "inputSchema": {
            "type": "object",
            "properties": {"kind": {"type": "string", "enum": ["product", "category"]}},
        },
    },
    {
        "name": "get_record",
        "description": "Read one record by its id.",
        "inputSchema": {
            "type": "object",
            "properties": {"id": {"type": "string"}},
            "required": ["id"],
        },
    },
]
WRITE_TOOLS = [
    {
        "name": "put_record",
        "description": "Create a record, or replace every field of the record with this id. "
        "The draft is saved at a new revision.",
        "inputSchema": RECORD,
    },
    {
        "name": "delete_record",
        "description": "Delete the record with this id from the draft. The draft is saved at a "
        "new revision.",
        "inputSchema": {
            "type": "object",
            "properties": {"id": {"type": "string"}},
            "required": ["id"],
        },
    },
]


def db():
    connection = sqlite3.connect(DB, timeout=30)
    connection.row_factory = sqlite3.Row
    return connection


def records(connection, kind=None):
    rows = connection.execute(
        "SELECT id, kind, data FROM records WHERE draft = ? ORDER BY id", (DRAFT,)
    ).fetchall()
    return [
        {"id": r["id"], "kind": r["kind"], "data": json.loads(r["data"])}
        for r in rows
        if kind is None or r["kind"] == kind
    ]


def saved(connection):
    connection.execute("UPDATE drafts SET revision = revision + 1 WHERE id = ?", (DRAFT,))
    return connection.execute("SELECT revision FROM drafts WHERE id = ?", (DRAFT,)).fetchone()[0]


def call(name, args):
    with db() as connection:
        if name == "list_records":
            return records(connection, args.get("kind"))
        if name == "get_record":
            found = [r for r in records(connection) if r["id"] == args["id"]]
            if not found:
                raise ValueError(f"no record {args['id']}")
            return found[0]
        if not WRITE or not DRAFT:
            raise ValueError("this session may not change records")
        if name == "put_record":
            if not isinstance(args.get("data"), dict):
                raise ValueError("data must be an object")
            connection.execute(
                "INSERT OR REPLACE INTO records (id, draft, kind, data) VALUES (?, ?, ?, ?)",
                (args["id"], DRAFT, args["kind"], json.dumps(args["data"], sort_keys=True)),
            )
            return {"saved": args["id"], "revision": saved(connection)}
        if name == "delete_record":
            gone = connection.execute(
                "DELETE FROM records WHERE id = ? AND draft = ?", (args["id"], DRAFT)
            ).rowcount
            if not gone:
                raise ValueError(f"no record {args['id']}")
            return {"deleted": args["id"], "revision": saved(connection)}
    raise ValueError(f"no tool {name}")


def answer(message):
    method, ident = message.get("method"), message.get("id")
    if ident is None:
        return None  # a notification
    if method == "initialize":
        result = {
            "protocolVersion": message.get("params", {}).get("protocolVersion", PROTOCOL),
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "menu", "version": "1"},
        }
    elif method == "tools/list":
        result = {"tools": TOOLS + (WRITE_TOOLS if WRITE and DRAFT else [])}
    elif method == "tools/call":
        params = message.get("params", {})
        try:
            value = call(params.get("name"), params.get("arguments") or {})
            result = {"content": [{"type": "text", "text": json.dumps(value)}]}
        except (ValueError, KeyError) as error:
            result = {"content": [{"type": "text", "text": str(error)}], "isError": True}
    elif method == "ping":
        result = {}
    else:
        return {"jsonrpc": "2.0", "id": ident,
                "error": {"code": -32601, "message": f"no method {method}"}}
    return {"jsonrpc": "2.0", "id": ident, "result": result}


def main():
    for line in sys.stdin:
        if not line.strip():
            continue
        reply = answer(json.loads(line))
        if reply is not None:
            sys.stdout.write(json.dumps(reply) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
