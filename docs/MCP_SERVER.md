# QuestGen2 embedded MCP server

## Endpoint

The NeoForge server hosts MCP at `http://127.0.0.1:8765/mcp`, bound exclusively to IPv4 loopback. The server creates `config/questgen/mcp.json` on first start:

```json
{
  "enabled": true,
  "port": 8765,
  "token": "<generated secret>"
}
```

Set `enabled` to `false` to disable MCP. Treat the token as a password. Do not commit or share the generated config file.

## Client configuration

Configure an MCP client that supports Streamable HTTP with:
- URL: `http://127.0.0.1:8765/mcp`
- Header: `Authorization: Bearer <token-from-config>`

The endpoint is local-only and rejects browser-originated requests.

## Questbook inspection and authoring

Read-only tools:
- `questbook_list_chapters`
- `questbook_get_chapter` (required `file`; returns revision and SNBT)
- `questbook_list_quests` (optional `chapter_file`, optional `limit` 1–500)
- `questbook_get_quest` (required `quest_id`)
- `questbook_search` (required `query`, optional `limit` 1–200)

Revision-checked authoring tools:
- `questbook_create_quest`
- `questbook_update_quest`
- `questbook_delete_quest`

Mutations require the chapter filename and `expected_revision` from a fresh chapter read. Create and update also require one complete `quest_snbt` compound. Mutations use backup-before-write and atomic replacement. Stale revisions are rejected. Quest definitions are read from `config/ftbquests/quests/chapters`; player progress, inventories and player data are not accessed.

## Live registry queries

- `questgen_status`
- `registry_search_items`
- `registry_get_item`
- `registry_list_entities`
- `registry_get_entity`
- `world_list_biomes`
- `world_list_dimensions`

These tools read the active server registries. Entity attributes are default/base attributes, not runtime attributes of spawned entities. Biome lists describe the active biome registry; dimension biome lists describe the loaded dimension generators.

## Registry snapshots and quest context

The normalized exporter publishes immutable snapshots beneath `config/questgen/exports/snapshots/<snapshot-id>/`. `latest.json` points to the latest successfully published manifest. Each dataset is a JSON array with total/extracted/partial/failed/unsupported counts, coverage status, extraction timestamp, diagnostics and SHA-256 checksum. Publication uses a staging directory and atomic rename; the last three successful snapshots are retained.

MCP tools:
- `export_registry_snapshot`: queue a complete registry capture. The existing startup capture and `/questgen dump` command also publish snapshots.
- `get_export_status`: return export job state and latest manifest coverage, when available.
- `get_export_manifest`: retrieve the latest manifest.
- `get_export_page`: retrieve a dataset page with `dataset`, optional `snapshot_id`, optional opaque `cursor`, and `page_size` (1–200).
- `export_quest_context`: return a first-page, profile-focused view. Profiles: `exploration`, `combat`, `technology`, `resource_gathering`, `magic`, `automation`, `complete`.

Cursors are bound to a snapshot ID and dataset. The server verifies the dataset SHA-256 checksum before returning records. Page reads never switch snapshots mid-pagination.

## Snapshot coverage

The generic runtime exporter currently includes item and block identities and item forms, item/block/entity/fluid/biome tags, mod inventory, living-entity default attributes, biome spawn weights and pack sizes, structure spawn overrides, structure biome allowlists and weighted structure-set placements, configured/placed world-generation features and ore block-to-biome/dimension associations, loaded-dimension biome associations, fluid identities, default entity/block loot-table references and encoded loot-table definitions, generic recipe inputs/outputs and ingredient predicates, and complete FTB chapter/quest SNBT definitions converted to JSON. It also emits potential item-to-entity/block drop relationships, recipe relationships, quest dependencies, and derived mob/structure dimension relationships with provenance. The manifest contains validation warnings, unresolved relationship references, recipe cycle diagnostics and a sample of items without a registered recipe output.

Some capabilities remain explicitly partial:
- Recipe serializer IDs and original Ingredient codec predicates are preserved. Expanded item alternatives are display aids, not a replacement for the predicate. Recipe conditions, machine requirements, processing duration, energy and secondary outputs still require serializer- or mod-specific adapters.
- Spawn placement predicates, structure-specific spawn override application at runtime, and event-driven dynamic spawn changes are not fully represented. Loot table definitions preserve pools, conditions, weights and functions; global loot modifiers and context-dependent dynamic drops are not resolved into guaranteed item outcomes.
- Structure biome allowlists, spawn overrides, weighted structure-set placement definitions, and configured/placed world-generation features are extracted. Ore target states are associated with biomes and dimensions through derived relationships. Actual generated locations and dimension-specific placement are not observed; custom feature configs may require adapters.
- Machine capabilities and processing systems require optional mod adapters.
- FluidType physical properties and registered bucket associations are extracted. Non-bucket containers and machine processing conversions still require adapters.
- Block hardness and harvest requirements are not yet extracted.
- Dimension records describe the active dimension data available to the exporter; structure and biome relationships are configuration evidence, not proof that a location has generated in a particular world.

A partial or empty dataset is not evidence that the modpack contains no such content. Consult the manifest status and warnings. No player progress data is included.

## Runtime and threading limitations

HTTP request handling uses daemon worker threads. Live registry reads and extraction run on the Minecraft server thread. The MCP export request is queued and returns immediately. Runtime registry extraction and compatibility-dump writes execute on the Minecraft server thread; after all live objects have been converted to frozen detached JSON records, validation, graph analysis, JSON serialization, checksumming and normalized snapshot publication run on a background worker. Large-modpack extraction and compatibility-write tick impact must still be profiled. Export cancellation and incremental/staged extraction remain future work.

The MCP endpoint currently uses stateless JSON responses to POST requests. SSE streaming and resumable sessions are not implemented.
