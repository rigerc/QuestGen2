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

## Initial tools

- `questgen_status`
- `registry_search_items` (optional `query`, optional `limit` from 1 to 200)
- `questbook_list_chapters`
- `questbook_get_chapter` (required `file`, returns revision and SNBT text)

Minecraft registry reads are dispatched onto the Minecraft server thread. HTTP request handling runs on daemon worker threads. A server-thread operation times out after ten seconds.

## Current limitations

This is the first transport and registry increment, not the full MCP roadmap. It currently provides stateless JSON responses to MCP POST requests. SSE streaming, resumable sessions, quest CRUD writes, generation, validation, progression, and export are not implemented yet. The Java SNBT codec and definition repository are present; the first two chapter-read tools are available. Repository writes are implemented internally with revision checks and backups but are not yet exposed over MCP.


## Read-only quest inspection

Additional tools:
- `questbook_list_quests`: optional `chapter_file`, optional `limit` (1–500; default 200).
- `questbook_get_quest`: required `quest_id`; returns the full structured quest definition and chapter metadata.
- `questbook_search`: required `query`, optional `limit` (1–200; default 50); searches IDs, titles, descriptions, tasks, rewards, and other serialized quest fields.

All questbook tools are read-only. They inspect chapter SNBT under `config/ftbquests/quests/chapters`; player progress data is not accessed.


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
