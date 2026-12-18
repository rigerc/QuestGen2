# QuestGen Registry Dump (NeoForge 1.21.1)

A server-side NeoForge replacement for `questgen/resources/dump_registry.js`.
It exports the live registries after server startup and retains the JSON
structure consumed by QuestGen.

## Build

Requires JDK 21 and Gradle 8.8 or newer.

```sh
cd neoforge-dump
gradle build
```

The mod jar is written to `build/libs/`.

## Install and use

1. Install the jar on the NeoForge 1.21.1 server (or in a single-player client).
2. Start a world. QuestGen automatically writes the dump after the server has
   started.
3. To refresh it later, run `/questgen dump` as an operator (permission level 2).

The files are written to `<server-root>/kubejs/exported/` for compatibility
with QuestGen's existing dump collector:

- `items.json`
- `item_tags.json`
- `entities.json`
- `biomes.json`
- `dimensions.json`

The boss bar reports the current export stage and advances through item
collection, tags, living entities, dimensions, and biomes. The command is
server-side and permission-gated; it can be used on dedicated servers without
KubeJS installed.

## Notes

- Item display names use Minecraft's translated item hover name; a registry id
  is used if name lookup fails.
- Entity records include only types with default living-entity attributes,
  matching the previous script's mob filter.
- Biome placement is derived from each loaded level's biome source. If no
  levels are loaded, the level-stem registry is used as a fallback.
- This module is a standalone Gradle project under this directory and does not
  change QuestGen's Python dependencies.
