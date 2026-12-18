# QuestGen2 NeoForge core (Minecraft 1.21.1)

This patch adds an in-game registry discovery and basic quest export module. It is a **core integration**, not a line-for-line Java port of the Python authoring pipeline.

## Build

- Minecraft 1.21.1
- NeoForge 21.1.172
- Java 21
- Gradle with the NeoForge ModDev plugin

Run `gradle build` (or use a Gradle 8.8+ installation). The output jar is in `build/libs/`.

## Use

Install the mod on the dedicated server. As an operator, run:

```text
/questgen export
```

The command enumerates the live Minecraft registries for items, blocks, entity types and biomes, plus dimensions loaded by the server. It writes:

- `config/questgen/registry-1.21.1.json`: authoritative registry snapshot.
- `config/ftbquests/quests/chapters/questgen_<namespace>.snbt`: FTB Quests chapter files.
- `config/boundless/questpacks/questgen-registry/`: current editor-managed Boundless questpack layout.

Each registered item gets one simple collection objective. The initial core deliberately does not infer obtainability, recipes, boss tiers, dependency graphs, chapter grouping policy, or sophisticated rewards. Registered does not mean obtainable.

## Integration boundaries

- FTB Quests and Boundless are output formats, not required runtime dependencies. The mod can generate their data without either mod being loaded.
- Existing QuestGen2 Python workflows remain available for deep indexing, classification, repair, audit, and progression generation.
- Registry-derived FTB files use a `questgen_` prefix to avoid overwriting hand-authored chapters. Review the generated files before loading them in a world.
- The Boundless output path is QuestGen2-managed. Back up or remove a previous `questgen-registry` export before regenerating; this minimal core writes files into that directory and does not yet implement transactional replacement.

## Limitations

This patch is the runtime bridge and live registry backend. It does not yet port Python's jar-evidence classifier, KubeJS dump enrichment, recipe analysis, or complete quest-generation heuristics. The Boundless JSON mapping is intentionally limited to item collection objectives. Test the exported files against the exact FTB Quests and Boundless versions in the target modpack before production use.
