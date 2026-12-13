"""Convenience functions shared by the CLI and the MCP server."""

from __future__ import annotations

import difflib
import os
import subprocess

from .blueprint import Blueprint, NotABlueprint, load
from .reader import ParseError
from .render import GraphRenderer, node_title, pin_label, render_blueprint, type_str

ASSET_EXTENSIONS = (".uasset",)


class BlueprintError(Exception):
    pass


def load_blueprint(path: str, data: bytes | None = None) -> Blueprint:
    try:
        return load(path, data)
    except NotABlueprint as e:
        raise BlueprintError(f"{path}: {e}") from e
    except ParseError as e:
        raise BlueprintError(f"{path}: {e}") from e
    except OSError as e:
        raise BlueprintError(f"{path}: {e.strerror or e}") from e


def to_text(path: str, data: bytes | None = None, graph: str | None = None) -> str:
    """Render a Blueprint as text. `graph` keeps only graphs whose name contains it."""
    return render_blueprint(load_blueprint(path, data), graph)


def search(root: str, query: str, limit: int = 200) -> list[tuple[str, str, str]]:
    """Find lines containing `query` (case-insensitive) in the text of every Blueprint under `root`.

    Returns (path, graph, line) tuples; graph is "" for the header (variables, components)."""
    q = query.lower()
    hits: list[tuple[str, str, str]] = []
    for path in find_blueprints(root):
        try:
            text = to_text(path)
        except BlueprintError:
            continue
        graph = ""
        for line in text.splitlines():
            if line.startswith("=== "):
                graph = line.strip("= ")
                continue
            if q in line.lower():
                hits.append((path, graph, line.strip()))
                if len(hits) >= limit:
                    return hits
    return hits


def find_assets(root: str) -> list[str]:
    if os.path.isfile(root):
        return [root]
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith(".") and d not in (
            "Intermediate", "Saved", "DerivedDataCache", "Binaries"))
        for f in sorted(filenames):
            if f.lower().endswith(ASSET_EXTENSIONS):
                out.append(os.path.join(dirpath, f))
    return out


LFS_POINTER = b"version https://git-lfs.github.com/spec/"


def lfs_pointers(root: str) -> list[str]:
    """Asset files that are Git LFS pointers (the real file was never downloaded)."""
    out = []
    for path in find_assets(root):
        try:
            with open(path, "rb") as fh:
                if fh.read(len(LFS_POINTER)) == LFS_POINTER:
                    out.append(path)
        except OSError:
            continue
    return out


def find_blueprints(root: str) -> list[str]:
    """Asset files that look like Blueprints (cheap check on the name table)."""
    out = []
    for path in find_assets(root):
        try:
            with open(path, "rb") as fh:
                head = fh.read(1 << 20)
        except OSError:
            continue
        if b"BlueprintGeneratedClass" in head and b"EdGraph" in head:
            out.append(path)
    return out


def unified_diff(old_text: str, new_text: str, old_name: str, new_name: str, context: int = 3) -> str:
    lines = difflib.unified_diff(
        old_text.splitlines(keepends=True),
        new_text.splitlines(keepends=True),
        fromfile=old_name,
        tofile=new_name,
        n=context,
    )
    return "".join(lines)


def git_show(rev: str, path: str, cwd: str | None = None) -> bytes | None:
    """Bytes of a file at a git revision, or None when it does not exist there."""
    top = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=cwd or os.path.dirname(os.path.abspath(path)) or None,
                         capture_output=True, text=True)
    if top.returncode != 0:
        raise BlueprintError("not inside a git repository")
    root = top.stdout.strip()
    rel = os.path.relpath(os.path.abspath(path), root).replace(os.sep, "/")
    res = subprocess.run(["git", "show", f"{rev}:{rel}"], cwd=root, capture_output=True)
    if res.returncode != 0:
        return None
    data = res.stdout
    if data.startswith(b"version https://git-lfs"):
        lfs = subprocess.run(["git", "lfs", "smudge"], cwd=root, input=data, capture_output=True)
        if lfs.returncode == 0:
            data = lfs.stdout
    return data


def to_dict(bp: Blueprint) -> dict:
    graphs = []
    for g in bp.graphs:
        r = GraphRenderer(bp, g)
        text = r.render()
        nodes = []
        for n in g.nodes:
            if n.cls == "EdGraphNode_Comment":
                continue
            pins = []
            for p in n.pins:
                if p.hidden:
                    continue
                entry = {
                    "name": pin_label(p),
                    "dir": "in" if p.is_input else "out",
                    "type": type_str(bp, p.type),
                }
                if p.default_value:
                    entry["default"] = p.default_value
                links = []
                for owner, pid in p.linked_to:
                    target = bp.nodes_by_index.get(owner)
                    tp = target.pin(pid) if target else None
                    if target is not None:
                        links.append(f"{target.name}.{pin_label(tp) if tp else '?'}")
                if links:
                    entry["links"] = links
                pins.append(entry)
            node = {"id": n.name, "class": n.cls, "title": node_title(n, bp), "pins": pins}
            if n.comment:
                node["comment"] = n.comment
            nodes.append(node)
        graphs.append({"name": g.name, "kind": g.kind, "text": "\n".join(text), "nodes": nodes})
    return {
        "name": bp.name,
        "path": bp.path,
        "asset_class": bp.asset_class,
        "parent": bp.parent,
        "engine": bp.engine,
        "interfaces": bp.interfaces,
        "components": [_comp(c) for c in bp.components],
        "variables": [
            {
                "name": v.name,
                "type": type_str(bp, v.type),
                "default": v.default,
                "category": v.category,
            }
            for v in bp.variables
        ],
        "graphs": graphs,
        "warnings": bp.warnings,
    }


def _comp(c) -> dict:
    return {"name": c.name, "class": c.cls, "children": [_comp(x) for x in c.children]}
