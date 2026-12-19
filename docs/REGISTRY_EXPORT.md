# QuestGen2 normalized registry snapshots

## Runtime contract

QuestGen2 captures runtime data from the active NeoForge 1.21.1 / Minecraft 1.21.1 server. The existing five-file compatibility dump remains in `config/questgen/registry-export/`; normalized snapshots are published separately in `config/questgen/exports/`.

```text
config/questgen/exports/
  latest.json
  snapshots/
    <timestamp>-<random>/
      manifest.json
      mods.json
      items.json
      blocks.json
      tags.json
      recipes.json
      entities.json
      spawn_entries.json
      biomes.json
      dimensions.json
      fluids.json
      questbook.json
      quests.json
      loot_tables.json
      structures.json
      machines.json
      progression_graph.json
```

The snapshot directory is immutable after publication. Each dataset entry in the manifest includes a status, total count, complete/partial/failed/unsupported record counts, extraction timestamp, dataset-specific diagnostics and SHA-256 checksum. Publication writes to a staging directory and renames it into the snapshots directory; only after that succeeds is the latest pointer replaced. The last three snapshots are retained.

## Normalized records

Each record contains `id`, `type`, `source.mod_id`, `source.registry`, `data_version`, `extraction_status` and type-specific properties. Display names are descriptive and must not be used as registry identity.

Relationships contain `source`, `target`, `relationship` and provenance with a confidence value. Recipe relationships are emitted as confirmed only when they reflect a recipe's exposed inputs or output. A flattened ingredient alternatives list is not a substitute for the original ingredient predicate.

## MCP snapshot tools

- `get_export_manifest`: retrieve the latest manifest and coverage.
- `get_export_status`: retrieve validation and dataset status.
- `get_export_page`: read a dataset using a snapshot-bound opaque cursor.
- `export_quest_context`: assemble a first-page, profile-focused view of the latest snapshot.

Page size is limited to 200 records (100 for context profiles). A cursor encodes the immutable snapshot ID, dataset and next offset. The server verifies the dataset checksum before returning a page. A cursor cannot be reused with a different dataset or snapshot.

## Current coverage and limitations

The normalized exporter currently includes installed mod versions, item identities and basic stack/durability metadata, block identities and item forms, tags for item/block/entity/fluid/biome registries, living entity default attributes, biome spawn weights and pack sizes, structure biome allowlists and spawn overrides, weighted structure-set placement definitions, configured and placed world-generation features, ore target block-to-biome/dimension associations, biome/dimension associations, fluid identities, exposed FluidType physical properties and bucket associations, default block/entity loot-table references and encoded loot table definitions, generic recipe inputs/outputs, and full FTB chapter/quest SNBT definitions converted to JSON. Recipe serializer IDs and the original Ingredient codec predicate are preserved; expanded item alternatives are display aids and do not replace that predicate. Serializer conditions, machine requirements, processing time, energy and secondary outputs are not yet available through this generic path.

The following datasets are present but explicitly partial/empty until their extractors or adapters are implemented:

- Loot table definitions include pools, entries, conditions, weights and functions. Global loot modifiers and context-dependent dynamic drops are not resolved into guaranteed outcomes.
- Structure biome allowlists, spawn overrides and weighted structure-set placement definitions are exported; actual generated locations and dimension-specific placement are not observed.
- Machine capabilities and processing systems.
- Spawn placement predicates and runtime event-driven spawn changes. Biome spawn weights and pack sizes, plus potential item-to-entity/block loot relationships, are exported.
- Fluid physical properties, tags, containers and conversions.
- FTB Quests chapter and quest definitions are retained as complete structured SNBT-derived JSON; semantic interpretation of every custom task/reward type remains dependent on the installed FTB Quests schema.
- Actual generated structure locations and dimension-specific placement evidence; registry and biome configuration alone do not prove a structure generates in a particular world. Custom world-generation feature configurations may require adapters for semantic interpretation.

A partial dataset is not evidence that the modpack contains no such content. The manifest's status and warnings are authoritative coverage indicators. The existing live MCP registry and quest-authoring tools remain separate; this exporter does not read or write player progress.

## Adapter contract

Optional adapters implement `QuestDataAdapter`, report their mod ID and adapter version, check availability against runtime registry access, and submit detached normalized records to `QuestDataCollector`. They must not write JSON, communicate with MCP, retain live game objects, or make optional mod dependencies mandatory. Adapter exceptions are recorded as diagnostics rather than aborting generic extraction.

## Operational notes

The current registry capture is invoked by the existing startup dump, `/questgen dump`, or the MCP export job. Live registry and world extraction runs on the server thread and is converted into frozen detached JSON records. Validation, graph analysis, normalized JSON serialization, checksumming and atomic snapshot publication run asynchronously. The legacy compatibility-dump files are still written during server-thread extraction. Export cancellation and incremental/staged extraction remain future work; large-modpack extraction tick impact must be profiled.
