# bplens

**Read Unreal Engine Blueprints as text.** Git diffs, code review and AI agents finally see what is inside your `.uasset` files, without opening the editor.

![git diff of a Blueprint with bplens](docs/diff.svg)

Blueprints are binary files. `git diff` says `Binary files differ`, pull requests can't be reviewed, and AI coding agents like Claude Code or Cursor are blind to half your game logic. bplens reads the Blueprint graph straight from the `.uasset` file and prints it as a short, readable script.

- **No Unreal Editor needed.** Pure Python, zero dependencies, runs on Windows, macOS, Linux and in CI.
- **Real diffs.** Works as a git `textconv` driver: `git diff`, `git log -p` and GUI clients show Blueprint changes line by line.
- **Diffs only show logic.** Moving nodes around in the editor changes nothing in the output. Changing a value, a wire or a node does.
- **Pull request comments.** A GitHub Action posts the Blueprint diff on every PR.
- **AI agents.** A built-in MCP server lets Claude Code, Cursor, Codex and others read, search and diff your Blueprints.
- **UE 4.19 to 5.8.** Tested on 67 real Blueprints from engine templates and open-source projects.

## What the output looks like

![bplens output for an input event](docs/show.svg)

bplens follows the execution wires from every event and function, and inlines pure nodes as expressions. Shortened output for the combat character from a UE 5.8 combat template project:

```text
Blueprint BP_CombatCharacter : Character
implements BPI_Attacker, BPI_Damageable

components:
  Life Bar: WidgetComponent
  Camera Boom: SpringArmComponent
    Camera: CameraComponent

variables:
  Current HP: float  [category=Damage]
  Max HP: float  [category=Damage, instance-editable]

=== Event Graph: EventGraph ===
on AnyDamage(Damage: float, DamageType: DamageType, InstigatedBy: Controller, DamageCauser: Actor):
  // Decrease our HP by the amount of damage given.
  Current HP = (Current HP - Damage)
  // If we've depleted all of our HP, die.
  if Current HP <= 0:
    Handle Death()
  else:
    // Update the life bar
    Life Bar Widget.Set Life Percentage(Percent=(Current HP / Max HP))
```

- `// text` lines are your comment boxes and node comments.
- `if`, `else`, `sequence`, `switch`, loops and `on <pin>:` blocks mirror the exec pins.
- When two wires merge into one node, the node gets a label (`@DoOnce#4`) and later paths say `goto DoOnce#4`.
- Inputs that still have their default value are left out, so the text stays short.

## Install

You need Python 3.9 or newer.

```sh
pip install git+https://github.com/Momik-jpg/bplens
```

Or with [pipx](https://pipx.pypa.io) / [uv](https://docs.astral.sh/uv/), which keep it in its own environment:

```sh
pipx install git+https://github.com/Momik-jpg/bplens
uv tool install git+https://github.com/Momik-jpg/bplens
```

Check it works:

```sh
bplens --version
bplens Content/Blueprints/BP_Player.uasset
```

## Use it

```sh
bplens BP_Player.uasset                 # print one Blueprint
bplens Content/                         # every Blueprint in a folder
bplens show BP_Player.uasset --json     # nodes, pins and wires as JSON
bplens diff Old.uasset New.uasset       # diff two files (exit code 1 if they differ)
bplens diff --rev HEAD~1 BP_Player.uasset   # what changed since the last commit
bplens scan Content/                    # check which Blueprints bplens can read
```

### git diff

Run this once inside your Unreal project's git repository:

```sh
bplens git-setup
```

It sets `diff.bplens.textconv` in your git config and adds `*.uasset diff=bplens` to `.gitattributes`. From then on `git diff`, `git log -p`, `git show` and most git GUIs show Blueprints as text. Meshes, textures and other non-Blueprint assets show a one-line placeholder.

Use `bplens git-setup --global` to configure git for all repositories, then add the `.gitattributes` line per project. Git LFS works too: git converts LFS files before calling bplens.

### Pull request comments (GitHub Action)

Add `.github/workflows/blueprint-diff.yml` to your project:

```yaml
name: Blueprint diff
on:
  pull_request:
    paths: ["**.uasset"]
permissions:
  contents: read
  pull-requests: write
jobs:
  bplens:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0
          lfs: true
      - uses: Momik-jpg/bplens@v0.1.0
```

The action posts one comment per pull request with a diff for each changed Blueprint and updates it on every push. The same report goes to the job summary.

### AI agents (MCP server)

bplens ships an [MCP](https://modelcontextprotocol.io) server with four tools: `read_blueprint`, `list_blueprints`, `search_blueprints` and `diff_blueprint`.

Claude Code:

```sh
claude mcp add bplens -- bplens mcp
```

Cursor, Windsurf, Claude Desktop and other clients (`mcp.json` or `claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "bplens": { "command": "bplens", "args": ["mcp"] }
  }
}
```

Then ask things like *"Explain what BP_Player does when it takes damage"*, *"Which Blueprints call SpawnActor?"* or *"Review the Blueprint changes on this branch"*.

## What is supported

| | |
|---|---|
| Engine versions | UE 4.19 to 5.8 editor assets (the files in your `Content` folder) |
| Asset types | Blueprint classes, Widget Blueprints, Animation Blueprints (event graph), Blueprint Function Libraries, Interfaces |
| Shown | Parent class, interfaces, components, variables with defaults and flags, event graphs, functions with parameters, return values and local variables, macros, collapsed graphs, event dispatchers, comments |
| Not supported | Cooked or packaged game files (`.uasset` + `.uexp` from a build), UE 4.18 and older, anim state machines and Material graphs as flow text |

If a node can't be fully decoded, bplens still prints the rest and adds a note at the end. Please [open an issue](https://github.com/Momik-jpg/bplens/issues) with the engine version, and if you can, the `.uasset` file.

## How it works

bplens parses the package format directly: the summary, name table, imports and exports, then each node's tagged properties and the pin list that Unreal stores after them. Pins carry the wires between nodes, so the graph can be rebuilt exactly as you see it in the editor. The renderer then walks the execution wires and writes them out as text. It does not use the compiled bytecode, so names, comments and structure match what you built.

## Development

```sh
git clone https://github.com/Momik-jpg/bplens
cd bplens
pip install -e . pytest
pytest
```

The tests use real `.uasset` files from other open-source projects, listed in [tests/fixtures/NOTICE.md](tests/fixtures/NOTICE.md). New fixtures from more engine versions are very welcome.

## Related projects

- [UAssetAPI](https://github.com/atenfyr/UAssetAPI): C# library for reading and writing `.uasset` files.
- [uasset-reader-js](https://github.com/blueprintue/uasset-reader-js): `.uasset` header reader in JavaScript.
- [UnrealBPInspect](https://github.com/MarcedForLife/UnrealBPInspect): Rust tool that decompiles Blueprint bytecode into pseudocode.

## License

MIT. Unreal and Unreal Engine are trademarks of Epic Games, Inc. This project is not affiliated with Epic Games.
