# NeoForge 1.21.1 runtime and live registry dump

QuestGen2 includes a native NeoForge mod for Minecraft 1.21.1. It provides in-game quest generation and exports live server registry data for the Python QuestGen2 pipeline.

## Requirements and build

- Minecraft 1.21.1
- NeoForge 21.1.172
- Java 21

Build from the repository root:

```bash
gradle build
```

The mod JAR is written to `build/libs/`. Install it on the target server (and clients as required by the modpack's mod policy).

## Live registry dump

The mod automatically starts a registry dump shortly after the server starts. It displays the current stage and progress in a boss bar. Players who join while the dump is running are added to that bar.

An operator can request a fresh dump at any time:

```text
/questgen dump
```

The command requires the same permission level as the other `/questgen` commands (permission level 2). A second dump is rejected while one is already running.

Files are written beneath the server's working directory:

```text
kubejs/exported/
    items.json
    item_tags.json
    entities.json
    dimensions.json
    biomes.json
```

The export is deliberately compatible with the Python collector. From the QuestGen2 checkout, collect the files into the selected pack's state:

```bash
python3 questgen.py dump --collect
```

Use `--pack <path-or-slug>` when you need to select a pack explicitly. The Python collector expects the exported files in the instance's `kubejs/exported/` directory.

### Export contents

| File | Contents |
| --- | --- |
| `items.json` | Item registry IDs mapped to their in-game display names. |
| `item_tags.json` | Item tag IDs mapped to the item IDs in each tag. |
| `entities.json` | Living entity IDs, display name, spawn category, default health/damage/armor, dimensions, summonability, fire immunity, and entity tags. |
| `dimensions.json` | Dimension IDs, dimension-type flags and values, and the biome IDs the dimension's biome source can generate. |
| `biomes.json` | Biome IDs, base temperature, precipitation flag, biome tags, and dimensions whose biome sources include that biome. |

The entity export filters to entity types with default living-entity attributes; it does not export projectiles, boats, or other non-living entity types as mobs.

## Use the collected data

After collection, the Python commands can inspect the live registry:

```bash
python3 questgen.py tags
python3 questgen.py mobs
python3 questgen.py mobs --bosses
python3 questgen.py worlds
```

The collected data also feeds the Python quest-generation, repair, and audit workflows. Prefer `repair` when correcting an existing questbook against a refreshed registry: generation may rebuild generated content from the pristine chapter snapshot.

## Quest generation commands

The mod also provides:

- `/questgen generate` — generate quest content using the mod's configuration.
- `/questgen export` — backwards-compatible alias for `generate`.
- `/questgen dump` — refresh the five live registry exports described above.

The generation configuration is created at `config/questgen/questgen.json`. Its default mode is `guided`, which writes reviewable drafts rather than replacing the active questbook. Read [README-NEOFORGE.md](../README-NEOFORGE.md) for generation modes, configuration keys, output paths, and regeneration behavior.

## Operational notes and limitations

- The dump runs against the live server registries and loaded world levels; it is more authoritative than inferring registry contents from mod JARs.
- Biome-to-dimension membership is derived from each level's biome source. It describes possible biomes, not a guarantee that every biome can be reached or generated at a particular location.
- The dump writes to `kubejs/exported/` even when KubeJS is not installed; the directory is simply used as a stable hand-off location for the Python collector.
- The registry dump and quest generation are separate operations. Startup automatically refreshes registry JSON; it does not automatically run quest generation.
- No claim is made that every registered item is obtainable in survival. The NeoForge generator's item classification is heuristic, and recipe records are evidence rather than a complete model of machine logic, world conditions, or progression locks.
- Back up existing quest data before using automatic quest-generation mode. Review generated FTB Quests and Boundless output against the exact mod versions in the target pack.


## Headless dedicated-server capture

QuestGen2 supports a supervised headless capture mode for dedicated servers. Normal server startup creates the world if it does not exist; later capture runs load the configured existing world. To opt in to automatic shutdown after export, start the server JVM with:

```bash
JAVA_TOOL_OPTIONS="-Dquestgen.capture.exit=true" ./run.sh --nogui
```

After the startup registry dump, the mod writes `kubejs/exported/questgen-capture.json`. Its `success` field is the machine-readable completion signal. The mod then stops the server. On failure it writes a failure marker and also stops, so automation must inspect the marker rather than trusting only the process exit code. The marker is removed at the start of each dump to prevent stale success from being mistaken for a new run.

This mode is opt-in. Without the JVM property, dedicated servers and integrated servers continue running after export. Stop the server cleanly before invoking capture; never start a second server process against a world that is already open. The capture workflow requires an existing save and reuses it; it does not reset or delete world data.
