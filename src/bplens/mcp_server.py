"""Minimal MCP (Model Context Protocol) server over stdio, no dependencies.

Lets AI coding agents such as Claude Code, Cursor or Codex read Unreal
Blueprints. Register it with, for example:

    claude mcp add bplens -- bplens mcp
"""

from __future__ import annotations

import json
import os
import sys

from . import __version__
from .api import BlueprintError, find_blueprints, git_show, load_blueprint, to_dict, to_text, unified_diff

PROTOCOL_VERSION = "2025-06-18"

TOOLS = [
    {
        "name": "read_blueprint",
        "description": "Read an Unreal Engine Blueprint .uasset file and return its logic as readable "
                       "text: parent class, components, variables, and every event graph and function "
                       "as pseudocode that follows the execution wires.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Path to the .uasset file"},
                "format": {"type": "string", "enum": ["text", "json"], "default": "text",
                           "description": "json also lists every node, pin and wire"},
            },
            "required": ["path"],
        },
    },
    {
        "name": "list_blueprints",
        "description": "List Blueprint .uasset files under a folder (for example the project's Content folder).",
        "inputSchema": {
            "type": "object",
            "properties": {"directory": {"type": "string"}},
            "required": ["directory"],
        },
    },
    {
        "name": "search_blueprints",
        "description": "Search all Blueprints under a folder for a function, variable, event or text "
                       "and return the matching lines with their Blueprint and graph.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "directory": {"type": "string"},
                "query": {"type": "string", "description": "case-insensitive text to look for"},
            },
            "required": ["directory", "query"],
        },
    },
    {
        "name": "diff_blueprint",
        "description": "Show what changed in a Blueprint: against a git revision (default HEAD) or "
                       "against a second .uasset file.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "other_path": {"type": "string", "description": "second .uasset to compare with"},
                "revision": {"type": "string", "description": "git revision, default HEAD"},
            },
            "required": ["path"],
        },
    },
]


def _call(name: str, args: dict) -> str:
    if name == "read_blueprint":
        path = args["path"]
        if args.get("format") == "json":
            return json.dumps(to_dict(load_blueprint(path)), indent=1, ensure_ascii=False)
        return to_text(path)
    if name == "list_blueprints":
        files = find_blueprints(args["directory"])
        return "\n".join(files) if files else "No Blueprints found."
    if name == "search_blueprints":
        q = args["query"].lower()
        hits = []
        for path in find_blueprints(args["directory"]):
            try:
                text = to_text(path)
            except BlueprintError:
                continue
            graph = ""
            for line in text.splitlines():
                if line.startswith("=== "):
                    graph = line.strip("= ")
                if q in line.lower():
                    hits.append(f"{os.path.basename(path)} [{graph or 'header'}]: {line.strip()}")
                    if len(hits) >= 200:
                        break
        return "\n".join(hits) if hits else f"No matches for '{args['query']}'."
    if name == "diff_blueprint":
        path = args["path"]
        if args.get("other_path"):
            old, new = to_text(path), to_text(args["other_path"])
            d = unified_diff(old, new, path, args["other_path"])
        else:
            rev = args.get("revision") or "HEAD"
            data = git_show(rev, path)
            old = to_text(path, data) if data else ""
            new = to_text(path) if os.path.exists(path) else ""
            d = unified_diff(old, new, f"{path}@{rev}", f"{path}@working tree")
        return d or "No logic changes."
    raise BlueprintError(f"unknown tool {name}")


def _handle(msg: dict) -> dict | None:
    method = msg.get("method")
    mid = msg.get("id")
    if mid is None:
        return None  # notification
    if method == "initialize":
        result = {
            "protocolVersion": msg.get("params", {}).get("protocolVersion", PROTOCOL_VERSION),
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "bplens", "version": __version__},
            "instructions": "Use read_blueprint to read Unreal Blueprint .uasset files as text. "
                            "Blueprints are binary, so never try to open them as text yourself.",
        }
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        params = msg.get("params", {})
        try:
            text = _call(params.get("name", ""), params.get("arguments", {}) or {})
            result = {"content": [{"type": "text", "text": text}], "isError": False}
        except (BlueprintError, KeyError, OSError) as e:
            result = {"content": [{"type": "text", "text": f"Error: {e}"}], "isError": True}
    else:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"Method not found: {method}"}}
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def serve() -> int:
    stdin = sys.stdin.buffer if hasattr(sys.stdin, "buffer") else sys.stdin
    out = sys.stdout.buffer if hasattr(sys.stdout, "buffer") else sys.stdout
    for raw in stdin:
        line = raw.decode("utf-8", errors="replace").strip() if isinstance(raw, bytes) else raw.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        else:
            resp = _handle(msg) if isinstance(msg, dict) else None
        if resp is not None:
            out.write((json.dumps(resp, ensure_ascii=False) + "\n").encode("utf-8"))
            out.flush()
    return 0
