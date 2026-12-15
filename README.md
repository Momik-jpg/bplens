<p align="center">
  <img src="docs/banner.svg" alt="bplens: Unreal Engine Blueprints as readable text" width="900">
</p>

<p align="center">
  <a href="https://github.com/Momik-jpg/bplens/actions/workflows/ci.yml"><img src="https://github.com/Momik-jpg/bplens/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <img src="https://img.shields.io/badge/python-3.10%2B-blue" alt="Python 3.10+">
  <img src="https://img.shields.io/badge/Unreal%20Engine-4.19%20to%205.8-black" alt="Unreal Engine 4.19 to 5.8">
  <img src="https://img.shields.io/badge/dependencies-none-brightgreen" alt="No dependencies">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Project-lightgrey" alt="Project license"></a>
</p>

**bplens reads Unreal Engine Blueprints (`.uasset`) and prints them as text.** So `git diff`, pull request reviews and AI coding agents finally see what is inside your Blueprints, without opening the editor.

<p align="center">
  <img src="docs/demo.gif" alt="Demo: installing bplens, git diff before and after bplens git-setup, and reading a Blueprint" width="900">
</p>

## Try it in 30 seconds

```sh
pip install bplens
bplens demo
```

`bplens demo` runs on an example Blueprint that ships with the package, so you don't need an Unreal project to see it work. Then point it at your own project:

```sh
cd MyUnrealProject
bplens scan Content/                              # which Blueprints can bplens read?
bplens Content/Blueprints/BP_Player.uasset        # print one as text
bplens git-setup                                  # from now on, git diff shows Blueprints as text
```

## Why

Blueprints are binary files. `git diff` only says `Binary files differ`, pull requests can't be reviewed, and AI coding agents are blind to half your game logic. bplens reads the Blueprint graph straight from the file and writes it out as a short script you can read, diff, search and paste anywhere.

| | |
|---|---|
| **No Unreal Editor needed** | Pure Python, zero dependencies. Windows, macOS, Linux and CI. Read-only: your files are never changed. |
| **Real diffs** | Works as a git `textconv` driver, so `git diff`, `git log -p` and most git GUIs show Blueprint changes line by line. |
| **Only logic shows up** | Moving nodes around in the editor changes nothing in the output. Changing a value, a wire or a node does. |
| **Pull request comments** | A GitHub Action posts the Blueprint diff on every pull request. |
| **AI agents** | A built-in MCP server lets Claude Code, Cursor, Codex and others read, search and diff your Blueprints. |
| **UE 4.19 to 5.8** | Tested on over 500 real Blueprints (about 19,000 nodes) from 18 open-source Unreal projects. Older StarterContent Blueprints (back to 4.11) work too. |
| **Animation Blueprints** | State machines, states, transitions with their conditions, and the pose graph, as readable text. |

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

### Animation Blueprints

The AnimGraph is printed as a pose tree with every state machine inline (from an open-source third person project):

```text
=== Anim Graph: AnimGraph ===
cached pose 'Locomotion' =
  state machine Locomotion:
    entry -> Idle
    state Idle:
      SequencePlayer(Sequence=A_Idle)
    state Walk / Run:
      BlendSpacePlayer(BlendSpace=BS_WalkRun, Speed=GroundSpeed)
    alias To Injured (from Walk / Run, Idle)
    Idle -> Walk / Run when ShouldMove
    Walk / Run -> Idle when !ShouldMove  [blend=0.3s]
    Jump -> Fall Loop when animation finishes  [blend=0.3s]

output pose:
  Slot(SlotName=DefaultSlot)
  LayeredBoneBlend()
    Base Pose:
      cached pose 'Locomotion'
    Blend Poses 0:
      Slot(SlotName=UpperBody)
      cached pose 'Locomotion'
```

A node with one pose input takes it from the line below it. A node with several inputs lists each one under its pin name.

## Install

You need Python 3.10 or newer.

```sh
pip install bplens
```

Or with [pipx](https://pipx.pypa.io) / [uv](https://docs.astral.sh/uv/), which keep it in its own environment:

```sh
pipx install bplens
uv tool install bplens
```

Check it works:

```sh
bplens --version
bplens demo
```

If your shell says `bplens: command not found`, use `python -m bplens` instead, or run `pipx ensurepath` and open a new terminal.

## Commands

| Command | What it does |
|---|---|
| `bplens demo` | Shows bplens on a bundled example Blueprint |
| `bplens <file or folder>` | Prints Blueprints as text (colored in a terminal) |
| `bplens <file> --graph EventGraph` | Only one graph of a big Blueprint |
| `bplens search <folder> "Print"` | Finds where a function, variable or event is used |
| `bplens show <file> --json` | Nodes, pins and wires as JSON |
| `bplens diff A.uasset B.uasset` | Compares two Blueprints (exit code 1 if they differ) |
| `bplens diff --rev HEAD~1 <file>` | What changed since a git revision |
| `bplens git-setup` | Makes `git diff` show Blueprints as text |
| `bplens scan <folder>` | Lists the Blueprints in a folder and whether they decode cleanly |
| `bplens changed --base main` | Markdown report of Blueprint changes between two revisions |
| `bplens mcp` | Runs the MCP server for AI agents |

```sh
bplens BP_Player.uasset                 # print one Blueprint
bplens Content/                         # every Blueprint in a folder
bplens BP_Player.uasset -g EventGraph   # only the event graph
bplens search Content/ "ApplyDamage"    # where is ApplyDamage called?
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

![git diff of a Blueprint with bplens](docs/diff.svg)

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
      - uses: actions/checkout@v7
        with:
          fetch-depth: 0
          lfs: true
      - uses: Momik-jpg/bplens@main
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
| Asset types | Blueprint classes, Widget Blueprints, Animation Blueprints (event graph, anim graph and state machines), PaperZD Animation Blueprints, Blueprint Function Libraries, Interfaces |
| Shown | Parent class, interfaces, components, variables with defaults and flags, event graphs, functions with parameters, return values and local variables, macros, collapsed graphs, event dispatchers, comments, pose graphs, states and transitions |
| Not supported | Cooked or packaged game files (`.uasset` + `.uexp` from a build), Material graphs, Control Rig and Niagara graphs |

Tested on over 500 Blueprints (about 19,000 nodes) from 18 public Unreal projects on GitHub, UE 4.11 to 5.8, including a large sky/weather Blueprint with over 8,000 lines of output, full Animation Blueprints with several state machines, and the StarterContent Blueprints every new project gets. Every one of them decodes without errors. UE 4.19 and newer is the main target; older assets are read on a best-effort basis.

If a node can't be fully decoded, bplens still prints the rest and adds a note at the end. Please [open an issue](https://github.com/Momik-jpg/bplens/issues) with the engine version, and if you can, the `.uasset` file.

## FAQ

**Does bplens change my assets?** No. It only reads files.

**Do I need Unreal installed?** No. It reads the `.uasset` bytes directly.

**My repo uses Git LFS.** That works. Git hands bplens the real file. In the GitHub Action, check out with `lfs: true`. If you cloned without LFS, the `.uasset` files are only small pointer files: bplens tells you so, and `git lfs pull` fetches the real ones.

**Packaged game files don't work.** Correct. Cooked files from a build have the editor graph stripped out. bplens reads the assets in your project's `Content` folder.

**A Blueprint shows a warning or looks wrong.** Run `bplens scan Content/` and [open an issue](https://github.com/Momik-jpg/bplens/issues/new) with the output and your engine version. Attaching the `.uasset` helps the most.

## How it works

bplens parses the package format directly: the summary, name table, imports and exports, then each node's tagged properties and the pin list that Unreal stores after them. Pins carry the wires between nodes, so the graph can be rebuilt exactly as you see it in the editor. The renderer then walks the execution wires and writes them out as text. It does not use the compiled bytecode, so names, comments and structure match what you built.

## Development

```sh
git clone https://github.com/Momik-jpg/bplens
cd bplens
pip install -e . pytest
pytest
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for how the code is laid out and how to update the snapshot tests. Changes are listed in [CHANGELOG.md](CHANGELOG.md).

The tests use real `.uasset` files from other open-source projects, listed in [tests/fixtures/NOTICE.md](tests/fixtures/NOTICE.md). New fixtures from more engine versions are very welcome.

## Related projects

- [UAssetAPI](https://github.com/atenfyr/UAssetAPI): C# library for reading and writing `.uasset` files.
- [uasset-reader-js](https://github.com/blueprintue/uasset-reader-js): `.uasset` header reader in JavaScript.
- [UnrealBPInspect](https://github.com/MarcedForLife/UnrealBPInspect): Rust tool that decompiles Blueprint bytecode into pseudocode.

## License

The [project license](LICENSE) covers the original project material. You may use, modify, redistribute and sell the software, including commercially. The first CHF 10,000 of revenue from the software per provider, project and calendar year is royalty-free. A 5% royalty is due on the portion above that amount. CHF 12,000 in revenue therefore results in a CHF 100 royalty. When redistributing, retain credit to Andrin Maag (Momik-jpg), other copyright notices and the license text. Use must comply with applicable law. The material is provided without warranty or liability to the extent permitted by law. Test fixtures and bundled examples keep the terms stated in their NOTICE files.

Unreal and Unreal Engine are trademarks of Epic Games, Inc. This project is not affiliated with Epic Games.
