# QuestGen2 graph output for AI agents

The agent graph is a read-only JSON sidecar for AI coding agents, pack-maintenance
agents and external validators. FTB Quests and Boundless remain player-facing
formats; this graph is the interchange representation.

## Generate

For the full automated workflow (collect live registry exports, rebuild the Python index, generate FTB quests, create this graph, and validate it), use [the end-to-end pipeline](AI_AGENT_PIPELINE.md):

    python3 scripts/ai_agent_pipeline.py --pack /path/to/instance

The low-level graph-only command remains available. After the NeoForge 1.21.1 server has exported its recipe snapshot and the FTB chapters exist, run from the repository root:

    python questgen/agent_graph.py --snapshot config/questgen/registry-1.21.1.json --chapters config/ftbquests/quests/chapters --output config/questgen/agent/questgen-graph.json

Adjust the chapters path to match the server's FTB Quests directory. The script
does not edit FTB Quests or Boundless files; it writes the sidecar only.

## Contract

- Nodes are generated FTB quests with stable IDs and item task targets.
- Edges are directed prerequisites: from must complete before to.
- Recipe edges connect a quest collecting an ingredient to a quest collecting
  the recipe output. This permits branches, cross-namespace dependencies and merges.
- Provenance records the recipe ID, ingredient and output supporting each edge.
- Authored FTB dependency edges are retained.
- Confidence is a heuristic evidence score, not a probability or obtainability proof.
- topological_order gives a progression order when the graph is acyclic.
- validation.findings reports cycles.

The JSON Schema is schemas/questgen-agent-graph.schema.json.

## Agent rules

1. Preserve node IDs unless deliberately creating or deleting quests.
2. Never invent registry IDs; validate targets against the registry snapshot.
3. Treat recipe edges as evidence, not guaranteed progression locks. Machines,
   dimensions, loot, tags, fluids, custom recipes and world conditions can change obtainability.
4. Surface cycles; do not silently drop edges.
5. Keep graph changes separate from FTB/Boundless serialization.
6. Regenerate and validate after changing quest tasks or recipes.

## Scope limitations

This sidecar infers item-task recipe edges. It does not infer boss, dimension,
advancement or other non-item gates, optional quest semantics, or a proven
cross-mod survival route. It does not rewrite FTB or Boundless dependencies.
Those are not claimed as completed integration.
