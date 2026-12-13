"""bplens command line interface."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

from . import __version__
from . import color as colors
from .api import (
    BlueprintError,
    find_assets,
    find_blueprints,
    lfs_pointers,
    git_show,
    load_blueprint,
    search,
    to_dict,
    to_text,
    unified_diff,
)


def _out(text: str) -> None:
    try:
        sys.stdout.write(text)
    except UnicodeEncodeError:
        sys.stdout.buffer.write(text.encode("utf-8", errors="replace"))


def cmd_show(args) -> int:
    paths = []
    for p in args.paths:
        if os.path.isdir(p):
            paths += find_blueprints(p)
        else:
            paths.append(p)
    if not paths:
        print("bplens: no Blueprint assets found", file=sys.stderr)
        for p in args.paths:
            _lfs_hint(p)
        return 2
    status = 0
    results = []
    for i, path in enumerate(paths):
        try:
            if args.json:
                results.append(to_dict(load_blueprint(path)))
            else:
                text = to_text(path, graph=args.graph)
                if len(paths) > 1:
                    text = ("\n" if i else "") + f"##### {path}\n" + text
                _out(colors.highlight(text) if colors.enabled(args.color) else text)
        except BlueprintError as e:
            print(f"bplens: {e}", file=sys.stderr)
            status = 2
    if args.json:
        _out(json.dumps(results[0] if len(results) == 1 else results, indent=2, ensure_ascii=False) + "\n")
    return status


def cmd_textconv(args) -> int:
    """Used by git: always prints something, never fails the diff."""
    try:
        _out(to_text(args.path))
    except BlueprintError as e:
        msg = str(e).split(": ", 1)[-1]
        size = os.path.getsize(args.path) if os.path.exists(args.path) else 0
        _out(f"(binary asset, {size} bytes: {msg})\n")
    return 0


def _text_or_empty(path: str, data: bytes | None) -> str:
    if data is None:
        return ""
    try:
        return to_text(path, data)
    except BlueprintError as e:
        return f"(could not read: {e})\n"


def cmd_diff(args) -> int:
    if args.rev:
        # bplens diff --rev HEAD~1 path/to/BP.uasset  (compare a revision with the working tree or --to)
        path = args.a
        old = _text_or_empty(path, git_show(args.rev, path))
        if args.to:
            new = _text_or_empty(path, git_show(args.to, path))
        else:
            new = _text_or_empty(path, open(path, "rb").read() if os.path.exists(path) else None)
        a_name, b_name = f"{path}@{args.rev}", f"{path}@{args.to or 'working tree'}"
    else:
        if not args.b:
            print("bplens diff: give two files, or one file with --rev", file=sys.stderr)
            return 2
        try:
            old, new = to_text(args.a), to_text(args.b)
        except BlueprintError as e:
            print(f"bplens: {e}", file=sys.stderr)
            return 2
        a_name, b_name = args.a, args.b
    d = unified_diff(old, new, a_name, b_name, args.context)
    if d:
        _out(colors.diff(d) if colors.enabled(args.color) else d)
        return 1
    print("No logic changes.", file=sys.stderr)
    return 0


def cmd_demo(args) -> int:
    """Show what bplens does using the example Blueprint shipped with the package."""
    here = os.path.join(os.path.dirname(os.path.abspath(__file__)), "examples")
    a = os.path.join(here, "BP_DecoderTest.uasset")
    b = os.path.join(here, "BP_DecoderTest_changed.uasset")
    use = colors.enabled(args.color)
    hl = colors.highlight if use else (lambda t: t)
    title = (lambda t: f"{colors.BOLD}{t}{colors.RESET}") if use else (lambda t: t)
    text = to_text(a)
    part = text[text.index("on Latent_OneDelay"):].split("\n\n")[0]
    head = text.split("\n=== ")[0]
    _out(title("1. bplens reads a Blueprint (.uasset) without Unreal and prints it as text:") + "\n\n")
    _out(hl(head.split("\nvariables:")[0]) + "\n" + hl("=== Event Graph: EventGraph ===\n...\n" + part) + "\n...\n\n")
    _out(title("2. Someone changes the Blueprint in the editor. bplens shows exactly what changed:") + "\n\n")
    d = unified_diff(text, to_text(b), "BP_DecoderTest.uasset (before)", "BP_DecoderTest.uasset (after)")
    _out(colors.diff(d) if use else d)
    _out("\n" + title("3. Try it on your own project:") + "\n\n"
         "  bplens Content/Blueprints/BP_Player.uasset   print a Blueprint\n"
         "  bplens git-setup                             make git diff show Blueprints\n"
         "  bplens diff --rev HEAD~1 BP_Player.uasset    what changed since the last commit\n"
         "  bplens mcp                                   let AI agents read your Blueprints\n")
    return 0


def cmd_git_setup(args) -> int:
    scope = ["--global"] if args.glob else []
    exe = "bplens textconv"
    r = subprocess.run(["git", "config", *scope, "diff.bplens.textconv", exe])
    if r.returncode != 0:
        print("bplens: git config failed (are you inside a git repository?)", file=sys.stderr)
        return 2
    subprocess.run(["git", "config", *scope, "diff.bplens.cachetextconv", "true"])
    print(f"git config {' '.join(scope) or '(this repository)'}: diff.bplens.textconv = {exe}")
    if args.glob:
        print("Now add this line to .gitattributes in each Unreal project:\n  *.uasset diff=bplens")
        return 0
    top = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    root = top.stdout.strip() or "."
    attr = os.path.join(root, ".gitattributes")
    line = "*.uasset diff=bplens"
    existing = open(attr, encoding="utf-8").read() if os.path.exists(attr) else ""
    if line in existing:
        print(f"{os.path.relpath(attr)} already contains '{line}'")
    else:
        with open(attr, "a", encoding="utf-8") as fh:
            if existing and not existing.endswith("\n"):
                fh.write("\n")
            fh.write(line + "\n")
        print(f"added '{line}' to {os.path.relpath(attr)}")
    if "filter=lfs" in existing and "diff=lfs" in existing:
        print("note: your .gitattributes sets diff=lfs for .uasset; put the bplens line after it so it wins")
    print("Done. Try: git log -p -- '*.uasset'   or   git diff HEAD~1 -- Content/")
    return 0


def cmd_changed(args) -> int:
    """Markdown report of Blueprint changes between two git revisions (used by the GitHub Action)."""
    r = subprocess.run(["git", "diff", "--name-only", "--diff-filter=ACMRD", f"{args.base}...{args.head}"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        r = subprocess.run(["git", "diff", "--name-only", args.base, args.head], capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stderr, file=sys.stderr)
        return 2
    files = [f for f in r.stdout.splitlines() if f.lower().endswith(".uasset")]
    sections = []
    for f in files:
        old_data, new_data = git_show(args.base, f), git_show(args.head, f)
        old, new = _text_or_empty(f, old_data), _text_or_empty(f, new_data)
        if old.startswith("(could not read") and new.startswith("(could not read"):
            continue  # not a Blueprint (mesh, texture, ...)
        d = unified_diff(old, new, f"a/{f}", f"b/{f}", 3)
        if not d:
            continue
        status = "added" if old_data is None else "deleted" if new_data is None else "modified"
        sections.append(f"<details open><summary><code>{f}</code> ({status})</summary>\n\n```diff\n{d}```\n</details>\n")
    if not sections:
        _out("" if args.quiet_empty else "No Blueprint logic changes.\n")
        return 0
    head = f"### Blueprint changes ({len(sections)} file{'s' if len(sections) != 1 else ''})\n\n"
    _out(head + "\n".join(sections) + "\n<sub>Generated by bplens</sub>\n")
    return 0


def cmd_search(args) -> int:
    hits = search(args.path, args.text, limit=args.limit)
    use = colors.enabled(args.color)
    for path, graph, line in hits:
        where = os.path.relpath(path, args.path) if os.path.isdir(args.path) else path
        loc = f"{where} [{graph or 'header'}]"
        if use:
            i = line.lower().find(args.text.lower())
            line = line[:i] + "\033[1;33m" + line[i:i + len(args.text)] + "\033[0m" + line[i + len(args.text):]
            loc = f"\033[36m{loc}\033[0m"
        _out(f"{loc}: {line}\n")
    if not hits:
        print(f"no matches for '{args.text}'", file=sys.stderr)
        return 1
    if len(hits) >= args.limit:
        print(f"(stopped after {args.limit} matches, use --limit to see more)", file=sys.stderr)
    return 0


def cmd_scan(args) -> int:
    ok = bad = 0
    for path in find_assets(args.path):
        try:
            bp = load_blueprint(path)
        except BlueprintError:
            continue
        nodes = sum(len(g.nodes) for g in bp.graphs)
        state = "ok" if not bp.warnings else f"{len(bp.warnings)} warnings"
        print(f"{bp.engine:8} {nodes:5} nodes  {state:12} {path}")
        ok += 1 if not bp.warnings else 0
        bad += 1 if bp.warnings else 0
    print(f"\n{ok + bad} Blueprints, {ok} fully decoded")
    _lfs_hint(args.path)
    return 0


def _lfs_hint(path: str) -> None:
    if not os.path.isdir(path):
        return
    n = len(lfs_pointers(path))
    if n:
        print(f"bplens: {n} .uasset file(s) are Git LFS pointers, not the assets. "
              "Run `git lfs pull` to download them.", file=sys.stderr)


QUICKSTART = """bplens {version}: read Unreal Engine Blueprints as text

  bplens demo                          see it in action (no Unreal project needed)
  bplens <file.uasset | folder>        print Blueprints as text
  bplens <file> --graph EventGraph     only one graph of a big Blueprint
  bplens search <folder> "Print"       find where something is used
  bplens diff A.uasset B.uasset        compare two Blueprints
  bplens diff --rev HEAD~1 <file>      what changed since the last commit
  bplens git-setup                     make `git diff` show Blueprints as text
  bplens scan <folder>                 check which Blueprints can be read
  bplens mcp                           MCP server for AI coding agents

Run `bplens <command> --help` for details, or `bplens --help` for all commands."""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="bplens",
        description="Read Unreal Engine Blueprints (.uasset) as text: for git diffs, code review and AI agents.",
    )
    ap.add_argument("--version", action="version", version=f"bplens {__version__}")
    sub = ap.add_subparsers(dest="cmd")

    p = sub.add_parser("show", help="print a Blueprint (or a folder of them) as text")
    p.add_argument("paths", nargs="+")
    p.add_argument("--json", action="store_true", help="structured JSON with nodes and wires")
    p.add_argument("-g", "--graph", help="only show graphs whose name contains this text")
    p.add_argument("--color", choices=["auto", "always", "never"], default="auto")
    p.set_defaults(func=cmd_show)

    p = sub.add_parser("search", help="find text (a function, variable, event...) in all Blueprints of a folder")
    p.add_argument("path", help="folder (e.g. Content) or file")
    p.add_argument("text", help="what to look for, case-insensitive")
    p.add_argument("--limit", type=int, default=200)
    p.add_argument("--color", choices=["auto", "always", "never"], default="auto")
    p.set_defaults(func=cmd_search)

    p = sub.add_parser("diff", help="diff two Blueprints, or one against a git revision")
    p.add_argument("a")
    p.add_argument("b", nargs="?")
    p.add_argument("--rev", help="compare file A at this git revision (e.g. HEAD~1) ...")
    p.add_argument("--to", help="... with this revision instead of the working tree")
    p.add_argument("-U", "--context", type=int, default=3)
    p.add_argument("--color", choices=["auto", "always", "never"], default="auto")
    p.set_defaults(func=cmd_diff)

    p = sub.add_parser("demo", help="see bplens in action on an example Blueprint")
    p.add_argument("--color", choices=["auto", "always", "never"], default="auto")
    p.set_defaults(func=cmd_demo)

    p = sub.add_parser("git-setup", help="make `git diff` show .uasset Blueprints as text")
    p.add_argument("--global", dest="glob", action="store_true", help="configure git globally")
    p.set_defaults(func=cmd_git_setup)

    p = sub.add_parser("textconv", help="git textconv driver (used by git-setup)")
    p.add_argument("path")
    p.set_defaults(func=cmd_textconv)

    p = sub.add_parser("changed", help="Markdown report of Blueprint changes between two git revisions")
    p.add_argument("--base", required=True)
    p.add_argument("--head", default="HEAD")
    p.add_argument("--quiet-empty", action="store_true")
    p.set_defaults(func=cmd_changed)

    p = sub.add_parser("scan", help="check which Blueprints in a folder bplens can read")
    p.add_argument("path")
    p.set_defaults(func=cmd_scan)

    p = sub.add_parser("mcp", help="run as an MCP server for AI agents (Claude Code, Cursor, ...)")
    p.set_defaults(func=lambda a: __import__("bplens.mcp_server", fromlist=["serve"]).serve())

    argv = list(sys.argv[1:] if argv is None else argv)
    # accept `bplens --color never <file>` as well as `bplens <file> --color never`
    if len(argv) >= 2 and argv[0] == "--color":
        argv = argv[2:] + argv[:2]
    elif argv and argv[0].startswith("--color="):
        argv = argv[1:] + argv[:1]
    # `bplens Foo.uasset` is short for `bplens show Foo.uasset`
    if argv and argv[0] not in sub.choices and not argv[0].startswith("-"):
        argv.insert(0, "show")
    args = ap.parse_args(argv)
    if not getattr(args, "cmd", None):
        print(QUICKSTART.format(version=__version__))
        return 0
    try:
        return args.func(args)
    except BrokenPipeError:  # e.g. `bplens Foo.uasset | head`
        try:
            sys.stdout = open(os.devnull, "w")
        except OSError:
            pass
        return 0
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
