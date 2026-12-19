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
