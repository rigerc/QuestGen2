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

To use automatic mode, change `"mode"` to `"automatic"`; generated FTB Quests chapters are then written to `config/ftbquests/quests/chapters/`, and Boundless data to `config/boundless/questpacks/questgen-registry/`. Back up existing quest data before using automatic mode. The configuration is read each time `/questgen generate` runs; no restart is required after editing it.

## Configuration

- `mode`: `guided` or `automatic`.
- `includeMinecraft`: include vanilla Minecraft items as a chapter.
- `ftbQuests`, `boundless`: enable each output target independently.
- `minimumItemsPerMod`: skip namespaces with fewer matching items.
- `maxQuestsPerMod`: cap each chapter; `0` means unlimited.
- `excludedMods`: namespace IDs to omit, e.g. `["examplemod", "anothermod"]`.

## Current generation behavior and limitations

Items are grouped by registry namespace, producing one chapter/category per mod namespace. Each selected registered item becomes a simple one-item collection quest. This establishes mod-based chapter organization and supports a guided draft or automatic export workflow.

The current Java generator does **not** yet infer whether an item is obtainable, analyze recipes, create meaningful progression dependencies, classify boss or endgame tiers, or generate sophisticated rewards. Registered does not mean obtainable. The exported FTB Quests SNBT and Boundless JSON must be validated against the exact versions in the target modpack before production use. The Python pipeline continues to provide the more advanced authoring and validation features.
