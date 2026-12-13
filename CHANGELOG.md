# Changelog

All notable changes to bplens are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.2.0] - 2026-12-13

### Added
- Animation Blueprints: the AnimGraph is printed as a pose tree, with every state machine inline: entry state, states and their poses, conduits, aliases (with their source states) and transitions with their conditions, blend time and priority. Cached poses, slots, blend lists, layered blends and Control Rig nodes are included. State and transition graphs no longer show up as empty "Collapsed Graph" sections.
- PaperZD (2D animation plugin) Animation Blueprints, including their state machines.
- Blueprints last saved with older engines, such as the StarterContent Blueprints that come with every project (tested back to UE 4.11).
- Clear messages for Git LFS pointer files (`git lfs pull` hint, also in `scan` and folder output) and for redirectors left behind by renames.

### Changed
- `Select` on a bool reads as `(cond ? a : b)`, other selects as `select(index, ...)`.
- Split struct pins read as fields: `GetActorRotation().Yaw`, `SetActorRotation(NewRotation.Yaw=...)`, and `BreakVector(InVec=v).X` becomes `v.X`.
- Function names as the editor shows them (`GetActorLocation` instead of `K2_GetActorLocation`).
- Component events read `on Box.OnComponentBeginOverlap(...)`; delegate bindings name their target and event: `Bind Box.OnComponentHit(Event=OnHit)`.
- Typed titles for `SpawnActor<BP_Enemy>`, `CreateWidget<WBP_HUD>`, `AddComponent<...>`, `Get <Subsystem>`, widget animation events and anim getters.
- Collapsed graphs and macros get a proper header (`collapsed Name(params):`) and the exit node no longer prints as `Tunnel()`.
- Enum comparisons read `(A == B)`; each comment box is named once per event instead of every time the flow comes back to it.
- Tested on over 500 Blueprints (about 19,000 nodes) from 18 open-source Unreal projects.

### Fixed
- Crash on Blueprints whose variable list could not be decoded; such parts now become a warning.
- Engine version shown for old packages.

## [0.1.0] - 2026-12-11

First public release.

### Added
- Reads editor `.uasset` Blueprints from Unreal Engine 4.19 to 5.8 without Unreal installed and without dependencies.
- Text output with execution flow, branches, sequences, switches, loops, comment boxes, components and variables.
- `bplens show`, `diff`, `scan`, `demo`, `git-setup` (readable `git diff`), `textconv`, `changed` (Markdown report).
- JSON output with nodes, pins and wires.
- `bplens search <folder> <text>` finds where a function, variable or event is used; `--graph` shows a single graph.
- MCP server so AI coding agents can read, list, search and diff Blueprints.
- GitHub Action that comments Blueprint changes on pull requests.
- Tested on 326 Blueprints (about 11,800 nodes) from 10 public Unreal projects.

[Unreleased]: https://github.com/Momik-jpg/bplens/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/Momik-jpg/bplens/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/Momik-jpg/bplens/releases/tag/v0.1.0
