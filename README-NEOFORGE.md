# QuestGen2 NeoForge mod (Minecraft 1.21.1)

This branch adds an in-game quest-generation runtime for NeoForge 1.21.1. It is an incremental Java implementation; the Python QuestGen2 authoring, evidence, repair, and audit pipeline remains in the repository.

## Build

- Minecraft 1.21.1
- NeoForge 21.1.172
- Java 21

Run `gradle build`; the jar is written to `build/libs/`.

## Generate

Install the mod on the server and run as an operator:

```text
/questgen generate
```

`/questgen export` remains as an alias.

On first run, QuestGen creates `config/questgen/questgen.json`. Defaults use **guided** mode, which writes reviewable draft files without replacing the active questbook:

- `config/questgen/draft/ftbquests/quests/chapters/`
- `config/questgen/draft/boundless/questpacks/questgen-registry/`

To use automatic mode, change `"mode"` to `"automatic"`; generated FTB Quests chapters are then written to `config/ftbquests/quests/chapters/`, and Boundless data to `config/boundless/questpacks/questgen-registry/`. Back up existing quest data before using automatic mode. The configuration is read each time `/questgen generate` runs; no restart is required after editing it. Regeneration replaces only generated FTB chapter files prefixed `questgen_` and rebuilds the dedicated `questgen-registry` Boundless pack folder. Do not store hand-authored files in that Boundless output folder.

## Configuration

- `mode`: `guided` or `automatic`.
- `includeMinecraft`: include vanilla Minecraft items as a chapter.
- `ftbQuests`, `boundless`: enable each output target independently.
- `minimumItemsPerMod`: skip namespaces with fewer matching items.
- `maxQuestsPerMod`: cap generated quests per mod chapter; `0` means unlimited.
- `excludedMods`: namespace IDs to omit, e.g. `["examplemod", "anothermod"]`.

## Generation behavior

Items are grouped by registry namespace, producing one chapter/category per mod namespace. The runtime classifies item IDs into broad families (ores, materials, farming, food, storage, transport, machines, tools, armor, and general items). It groups up to three related items into a quest, applies family-based collection counts, and creates a linear dependency chain within each mod chapter. Quests receive progressively scaled XP rewards. Both FTB Quests SNBT and Boundless JSON receive the same objective, dependency, and XP intent.

Classification is deliberately heuristic: it uses registry path tokens, not semantic mod knowledge. The generator now scans the live RecipeManager and includes each recipe's result, output count, and ingredient alternatives in `config/questgen/registry-1.21.1.json`; generated item quests also note how many recipes produce each target. This is recipe evidence, not proof that a player can obtain the item in survival: custom recipe logic, machines, world conditions, and progression locks are not fully modeled. Boss detection and cross-mod progression are also not implemented. Registered does not mean obtainable. Review guided output and validate the generated FTB Quests SNBT and Boundless JSON against the exact versions in the target modpack before production use.

The Python pipeline continues to provide more advanced evidence-based classification, recipe/evidence indexing, repair, and audit features.


## Live registry dump

The mod also exports the live server registries automatically shortly after startup. A boss bar shows export progress. Operators can request a fresh export with:

```text
/questgen dump
```

The five compatibility files are written to `config/questgen/registry-export/`: `items.json`, `item_tags.json`, `entities.json`, `dimensions.json`, and `biomes.json`. A separate normalized snapshot is atomically published under `config/questgen/exports/snapshots/`, with a manifest, checksums, progression relationships and retention of the last three successful snapshots. From the QuestGen2 repository, collect the compatibility files into the selected Python pack state with:

```bash
python3 questgen.py dump --collect
```

The automatic registry export does not automatically run quest generation. See [docs/NEOFORGE_REGISTRY_DUMP.md](docs/NEOFORGE_REGISTRY_DUMP.md) for the compatibility dump fields and collector workflow, and [docs/REGISTRY_EXPORT.md](docs/REGISTRY_EXPORT.md) for normalized snapshot datasets, coverage and limitations.


## Full AI-agent workflow

To collect the registry exports, rebuild the Python evidence index, generate/update FTB quests, create the provenance-rich progression DAG, and validate the output in one run:

```bash
python3 scripts/ai_agent_pipeline.py --pack /path/to/instance
```

This full pipeline updates generated FTB quest content. To build the agent graph from the current questbook without regeneration, add `--no-generate`. See [docs/AI_AGENT_PIPELINE.md](docs/AI_AGENT_PIPELINE.md) for all stages, switches, outputs, and graph limitations.


## Headless registry capture

For automated data collection, run QuestGen2 on a NeoForge dedicated server instead of opening a Minecraft client. The server creates a world on its first normal start; subsequent capture runs load and reuse that same world. Do not delete the server's world directory between captures.

Set the JVM property `-Dquestgen.capture.exit=true` (the Riven-packs capture helper sets it through `JAVA_TOOL_OPTIONS`). QuestGen2 waits for server startup, exports the five registry files under `config/questgen/registry-export/`, writes `config/questgen/registry-export/questgen-capture.json` atomically, and then stops the server. The marker contains `success`, completion time, summary and export filenames. A failed export writes a failure marker and also stops the server in capture mode. Without the property, the mod retains its normal behavior and never shuts down the server automatically.

The capture property is intended for a supervised, disposable or maintenance-window dedicated server. The server must be stopped before capture starts. Back up the world and stop all other server processes first; the capture script refuses to run unless the configured `level-name` world already contains `level.dat`. It reuses that save and does not create, reset or delete worlds. See [docs/HEADLESS_CAPTURE.md](docs/HEADLESS_CAPTURE.md) for the complete installation and orchestration workflow.


## Embedded MCP server

QuestGen2 starts a local MCP Streamable HTTP endpoint when the Minecraft server reaches the started state and stops it during server shutdown.

- Bind address: `127.0.0.1` only
- Default port: `8765`
- Endpoint: `http://127.0.0.1:8765/mcp`
- Authentication: bearer token stored in `config/questgen/mcp.json`
- Disable with `"enabled": false` in that file and restart the server.

On first startup, QuestGen creates `config/questgen/mcp.json` with a randomly generated 256-bit bearer token. Keep this file private. The endpoint rejects requests with an HTTP Origin header and requires authentication on every POST.

The endpoint exposes server status, live registry/world inspection, read-only questbook inspection, and revision-checked quest authoring. It also exposes normalized registry snapshot jobs and data retrieval:
- `export_registry_snapshot`: queue a complete runtime registry capture.
- `get_export_status` and `get_export_manifest`: inspect job progress and snapshot coverage.
- `get_export_page`: retrieve snapshot-bound pages with checksummed datasets.
- `export_quest_context`: assemble a focused context for exploration, combat, technology, resource gathering, magic, automation or complete questline design.

The normalized export includes registries, tags, recipe predicates and outputs, entity spawn/loot associations, world-generation structures and features, fluids, FTB quest definitions, and provenance-aware progression relationships. Incomplete capabilities are explicitly marked in the manifest; see [docs/REGISTRY_EXPORT.md](docs/REGISTRY_EXPORT.md) and [docs/MCP_SERVER.md](docs/MCP_SERVER.md).

The endpoint currently uses stateless JSON responses for Streamable HTTP and does not implement server-sent event streaming or resumable sessions.


### Quest-definition repository

The MCP implementation includes an SNBT codec and a definition-only repository for
`config/ftbquests/quests/chapters/*.snbt`. The read-only tools
`questbook_list_chapters` and `questbook_get_chapter` expose chapter metadata and
lossless SNBT text. Writes are not yet exposed as MCP tools.

The repository uses SHA-256 revisions for optimistic concurrency, validates chapter
structure and unique quest IDs, rejects path traversal and symlink chapter files,
limits chapter files to 8 MiB, and creates a timestamped backup before replacing
an existing chapter. The MCP endpoint exposes create, update and delete operations
with revision checks. Player-progress files are not accessed.


### Read-only quest inspection tools

The embedded MCP endpoint now also exposes:
- `questbook_list_quests`: paginated quest summaries, optionally scoped to a chapter file.
- `questbook_get_quest`: retrieve a complete quest definition by quest ID, including task, reward, dependency, and other raw fields.
- `questbook_search`: case-insensitive search across quest IDs, titles, descriptions, tasks, rewards, and serialized definition content.

These tools only read chapter SNBT. They do not modify quest files or player progress. The chapter filename and quest ID are returned with results so clients can resolve context. SNBT typed numeric values and typed arrays are represented explicitly in the structured JSON response.


### Read-only registry and world inspection

The MCP endpoint also exposes live server registry queries:
- `registry_get_item`: item display name, description key, stack limit, durability, rarity, and item tags.
- `registry_list_entities`: filter living entity types by registry ID or display name; returns base health, attack damage, armor, dimensions, summonability, fire immunity, and tags.
- `registry_get_entity`: retrieve the same metadata for one entity ID.
- `world_list_biomes`: list biome IDs, base temperature, precipitation, and tags, optionally filtered by ID.
- `world_list_dimensions`: list loaded dimensions, dimension-type properties, and biome-source possibilities.

These queries execute on the Minecraft server thread and read the active registries. Entity attributes are default/base attributes, not runtime attributes of spawned entities. Biome lists describe the active biome registry; dimension biome lists describe the loaded dimension generators.


## Quest authoring tools

Quest authoring is exposed as explicit, revision-checked mutations:
- `questbook_create_quest`: append one complete quest SNBT compound to an existing chapter.
- `questbook_update_quest`: replace a complete quest SNBT compound while preserving its quest ID.
- `questbook_delete_quest`: delete by quest ID; deletion is refused if another quest in that chapter lists it as a dependency.

Every mutation requires `file` and the `expected_revision` returned by chapter reads. Create and update also require `quest_snbt`, containing one complete SNBT compound with an `id`. Mutations use the repository's backup-before-write and atomic replacement path. Stale revisions are rejected; callers must reload and reconcile rather than retrying blindly. These tools change chapter definition files only; they do not edit player progress. Quest structure beyond unique IDs and basic dependency sanity is caller-supplied SNBT, so use `questbook_get_chapter` as the source of valid schema examples for the installed FTB Quests version.
