# End-to-end AI-agent pipeline

The AI-agent pipeline connects live NeoForge data, QuestGen2's Python evidence
and quest generation stages, and a provenance-rich progression DAG. It writes
an additional JSON sidecar; it does not replace the FTB Quests player-facing
questbook with an agent-specific format.

## Prerequisites

1. Minecraft 1.21.1 with the QuestGen2 NeoForge mod installed.
2. FTB Quests installed and a modpack instance registered with QuestGen2.
3. Java 21 and Python 3.10+.
4. The server has started and completed its registry export. The mod writes
   `config/questgen/registry-1.21.1.json` and the five compatibility files
   under `kubejs/exported/`.

The server-side export can be refreshed by an operator with
`/questgen dump`. See [NeoForge registry dump](NEOFORGE_REGISTRY_DUMP.md).

## One-command full pipeline

From the repository root:

```bash
python3 scripts/ai_agent_pipeline.py --pack /path/to/modpack-instance
```

On Windows, use `py` or the Python launcher:

```powershell
py scripts/ai_agent_pipeline.py --pack "C:\Games\Instances\My Modpack"
```

The script executes these stages in order:

1. **Collect** the five JSON files from the instance's `kubejs/exported/`
   directory into QuestGen2's per-pack state.
2. **Index** the mod jars and rebuild the Python item/evidence index.
3. **Generate** the FTB Quests book using the existing `all --write` pipeline.
4. **Build the agent DAG** from the NeoForge recipe/registry snapshot and the
   generated FTB chapter SNBT files.
5. **Validate** graph node IDs, edge references, provenance, confidence scores,
   cycle-freedom, counts, and topological ordering.

The generated sidecar defaults to:

```text
packs/<pack-slug>/agent/questgen-graph.json
```

The pipeline intentionally uses `all --write`: it updates generated quest
content. Back up your questbook and review generated output before using this
on a production instance. The existing generator preserves hand-authored
content according to its normal pristine-snapshot rules; read the main README
for those semantics.

## Useful variants

Build a graph from the current questbook without collecting or regenerating:

```bash
python3 scripts/ai_agent_pipeline.py --pack /path/to/instance --no-collect --no-index --no-generate
```

Collect and re-index, but leave the questbook unchanged:

```bash
python3 scripts/ai_agent_pipeline.py --pack /path/to/instance --no-generate
```

Preview the commands and paths without writing files:

```bash
python3 scripts/ai_agent_pipeline.py --pack /path/to/instance --dry-run
```

Override paths when the server stores its snapshot or FTB chapters elsewhere:

```bash
python3 scripts/ai_agent_pipeline.py --pack /path/to/instance \
  --snapshot /path/to/instance/config/questgen/registry-1.21.1.json \
  --chapters /path/to/instance/config/ftbquests/quests/chapters \
  --output ./agent-output/questgen-graph.json
```

Use `--no-collect` only when the compatibility dumps have already been
collected or you do not need to refresh them. Use `--no-index` only when the
existing evidence index is intentionally current. `--no-generate` is the
safest option when you want to analyze an existing questbook without changing
it.

## Graph semantics and trust boundaries

The graph contains generated FTB quests as nodes. Directed prerequisite edges
are supported by two evidence sources:

- Authored FTB dependency links, retained with confidence `1.0`.
- Recipe evidence linking a quest that collects an ingredient to a quest that
  collects the recipe output, assigned heuristic confidence `0.85`.

Each edge records provenance. Recipe edges are inserted only when they do not
create a directed cycle; omitted cycle-forming inferred edges appear as
warnings in `validation.findings`. Authored dependencies are prioritized.
The graph includes a topological progression order when it is acyclic.

**Do not interpret the graph as a proof of survival obtainability.** The current
sidecar focuses on item-task recipe relationships and authored FTB dependencies.
It does not fully model machines, fluids, loot, tags, advancements, dimensions,
world conditions, custom recipe logic, optional quest semantics, or every
cross-mod progression gate. Confidence is an evidence heuristic, not a
probability. Review findings and validate the graph against the actual modpack.

## Outputs and related formats

- `questgen-graph.json`: AI-agent DAG with schema version, graph metadata,
  nodes, edges, topological order, validation findings, and provenance.
- `python3 questgen.py graph`: separate structural export of an existing FTB
  questbook (chapters, quests, tasks, rewards, and authored dependencies).
- `python3 questgen.py graph --format boundless`: structural export of an
  existing generated Boundless questpack.

The two structural exporters are documented in
[Quest graph JSON export](QUEST_GRAPH_EXPORT.md). The AI-agent DAG schema is
[schemas/questgen-agent-graph.schema.json](../schemas/questgen-agent-graph.schema.json).


## Using a Riven launcher instance

Riven-managed game instances are supported by the QuestGen2 Riven adapter. See [Riven launcher integration](RIVEN_INTEGRATION.md) for platform-specific discovery, registration, project workflows, and safety notes.

```bash
python3 scripts/riven.py list
python3 scripts/riven.py use <instance-id>
python3 scripts/riven.py pipeline <instance-id> --no-generate
```

The adapter resolves an installed Riven instance to its minecraft/ game directory and then invokes this same pipeline. A Riven project directory containing riven.json is not itself a game instance; use the adapter's project check/test/pull commands for that workspace.
