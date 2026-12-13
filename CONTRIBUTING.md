# Contributing to bplens

Thanks for helping! The most useful contributions are:

1. **Blueprints that don't read correctly.** Run `bplens scan Content/` in your project. If a file shows warnings or the text doesn't match the editor, [open an issue](https://github.com/Momik-jpg/bplens/issues/new/choose) with the engine version and, if you can share it, the `.uasset` file.
2. **Test files from more engine versions.** Small Blueprints saved with an engine version that is not in `tests/fixtures/` yet. Only add files you are allowed to share under an open license, and list them in `tests/fixtures/NOTICE.md`.
3. **Better text output.** If a node type prints in a confusing way, show the current output and what you would expect.

## Setup

```sh
git clone https://github.com/Momik-jpg/bplens
cd bplens
python -m venv .venv && . .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e . pytest
pytest
```

bplens has no runtime dependencies and should stay that way. Python 3.10 or newer.

## Where things are

| File | What it does |
|---|---|
| `src/bplens/package.py` | Reads the package: summary, names, imports, exports |
| `src/bplens/properties.py` | Reads tagged properties |
| `src/bplens/pins.py` | Reads the pins (and wires) stored after each node |
| `src/bplens/blueprint.py` | Builds the Blueprint: variables, components, graphs, nodes |
| `src/bplens/render.py` | Turns graphs into text |
| `src/bplens/anim.py` | Anim graphs: pose trees, state machines and transitions |
| `src/bplens/cli.py` | Command line |
| `src/bplens/mcp_server.py` | MCP server for AI agents |

## Snapshot tests

`tests/expected/*.txt` holds the expected text for every fixture. If you change the output on purpose, update them:

```sh
for f in tests/fixtures/*.uasset; do bplens show --color never "$f" > "tests/expected/$(basename "${f%.uasset}").txt"; done
```

Check the diff of those files before you commit: it shows exactly how the output changed.

## Pull requests

- One topic per pull request.
- Add or update a test.
- Add a line under `Unreleased` in `CHANGELOG.md`.
