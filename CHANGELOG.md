# Changelog

All notable changes to bplens are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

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

[Unreleased]: https://github.com/Momik-jpg/bplens/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/Momik-jpg/bplens/releases/tag/v0.1.0
