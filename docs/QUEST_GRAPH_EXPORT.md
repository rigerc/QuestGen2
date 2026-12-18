# Quest graph JSON export

QuestGen2 can serialize an existing FTB Quests book or a generated Boundless questpack as a deterministic, versioned JSON graph. This is a read-only export for AI agents, validators, and other tooling; it does not edit the player-facing quest files.

## Export an FTB Quests book

From the repository root, with the selected pack configured and its questbook present:

```bash
python3 questgen.py graph
```

The command reads the selected pack's FTB chapter SNBT files and writes `quest_graph.json` into that pack's QuestGen2 state directory by default. Choose another destination with:

```bash
python3 questgen.py graph --output ./quest_graph.json
```

## Export a Boundless questpack

If QuestGen2 has generated the Boundless output for the selected pack, export that pack instead:

```bash
python3 questgen.py graph --format boundless
python3 questgen.py graph --format boundless --output ./boundless_graph.json
```

The Boundless exporter reads the generated pack under the configured Boundless questpack output root. It does not convert an arbitrary FTB book on the fly; use the Boundless generation/export workflow first if the generated pack does not exist.

## Shared schema

Both formats use the same top-level envelope:

```json
{
  "schema_version": 1,
  "graph_type": "ftb_quests",
  "nodes": [],
  "edges": []
}
```

For Boundless, `graph_type` is `boundless`. Every node has a stable, type-prefixed `id` and a `type` discriminator. Every edge has an `id`, `source`, `target`, and `type`.

### FTB Quests graph

Node types:

- `chapter` — chapter metadata and source filename.
- `quest` — quest metadata, including its chapter.
- `task` — task data retained from the source quest.
- `reward` — reward data retained from the source quest.

Edge types:

- `contains` — chapter to quest.
- `has_task` — quest to task.
- `has_reward` — quest to reward.
- `prerequisite` — prerequisite quest to the quest it unlocks.

### Boundless graph

Node types:

- `category` and `subcategory` — Boundless hierarchy.
- `quest` — quest metadata.
- `objective` — each supported completion target represented in the quest's `completion.complete` list.
- `reward` — the quest reward object.

Edge types:

- `contains` — category/subcategory containment.
- `has_objective` — quest to completion objective.
- `has_reward` — quest to reward.
- `prerequisite` — prerequisite quest to dependent quest.
- `incompatible` — incompatible quest relationship.

Nodes and edges are sorted before serialization, and JSON is written with stable key ordering, making repeated exports suitable for diffs and cache keys. Source IDs are retained with node-type prefixes to avoid collisions between different node kinds.

## Agent integration guidance

1. Read `schema_version` and `graph_type` before interpreting node and edge attributes.
2. Treat edges as directed. For `prerequisite`, `source` is the prerequisite and `target` is the quest it unlocks.
3. Preserve source identifiers when proposing edits; do not treat graph IDs as permission to rewrite the underlying quest files.
4. Validate referenced IDs and graph consistency before applying changes to FTB Quests or Boundless.
5. Treat the graph as a structural representation, not proof of survival obtainability. It captures the relationships present in the source quest data; it does not infer every recipe, machine, dimension, loot, or world-condition gate.

## Related graph tooling

The repository also contains `questgen/agent_graph.py`, a separate recipe-evidence sidecar generator documented in [AI_AGENT_GRAPH.md](AI_AGENT_GRAPH.md). That tool builds an inferred progression graph from a NeoForge registry snapshot and FTB chapter data. It is distinct from `python3 questgen.py graph`, which serializes existing FTB/Boundless quest structure.
