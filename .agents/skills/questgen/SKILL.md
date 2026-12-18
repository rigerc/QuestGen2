---
name: questgen
description: Operate QuestGen2 to inspect modpacks, generate and maintain FTB Quests books, and export current-format Boundless questpacks safely.
---

# QuestGen2 agent skill

Use this skill when working in this repository or when asked to create, inspect, repair, audit, or export Minecraft modpack quests with QuestGen2.

## Repository model

QuestGen2 is a Python command-line tool that reads a Minecraft modpack instance and generates quest progression from installed mods and collected game data.

- Entry point: `questgen.py`.
- Supporting implementation: `questgen/` plus top-level stage modules.
- Per-pack configuration and derived state: `packs/<slug>/`.
- Instance quest data is under `<instance>/config/ftbquests/quests/`.
- Boundless output is under `<instance>/config/boundless/questpacks/questgen2-<pack-slug>/`.
- FTB Quests is the default output format. Boundless is an additional backend, not a replacement.

Read the relevant command implementation and pack configuration before changing behavior. Treat the repository README and tests as the operational reference, but verify details against code when they disagree.

## Operating procedure

1. Identify the target instance. Use `questgen.py packs` and `questgen.py info` to confirm which pack is selected and inspect resolved paths. If no pack is selected, ask for the instance path rather than guessing.
2. Inspect existing quest files and pack configuration before generating. Preserve hand-authored quests and player-progress-sensitive IDs.
3. Prefer a dry run first. QuestGen commands do not write unless `--write` is supplied.
4. Explain the target and expected output before any destructive or broad write. Do not delete pack state, replace an existing questpack, or alter the instance without explicit authorization.
5. After a write, run the relevant audit/check commands and report what was changed, what was skipped, and any warnings. Do not claim tests or in-game validation were performed unless they actually were.

## Common CLI workflows

Run commands from the repository root. Use `py` on Windows or `python3` where appropriate.

### Select and inspect a pack

```bash
py questgen.py use "<path-to-instance>"
py questgen.py packs
py questgen.py info
```

All commands accept `--pack <path-or-slug>`. If omitted, QuestGen2 uses the configured default or infers the instance from the current directory.

### Index and collect evidence

```bash
py questgen.py index
py questgen.py dump
```

The live registry dump is provided by the native QuestGen2 NeoForge 1.21.1 mod; do not install or run a KubeJS dump script. Install the mod on the target server, start the world/server, and let its automatic startup export complete. An operator can trigger or refresh it with:

```text
/questgen dump
```

The mod displays export progress in a boss bar and writes the five compatibility JSON files to `<instance>/kubejs/exported/`. The `kubejs/exported` directory is retained as a hand-off path for the existing Python collector; it does not mean KubeJS is required. Collect the mod-produced files into QuestGen pack state with:

```bash
py questgen.py dump --collect
```

Do not describe static jar evidence as equivalent to a live registry dump. The dump is runtime evidence; the jar index is inference.

### Generate FTB Quests

```bash
py questgen.py all
py questgen.py all --write
py questgen.py audit
py questgen.py check
```

The first command previews. The second writes. FTB remains the default format. Existing hand-authored quest content and IDs are important: understand the generation stage's pristine snapshot behavior before recommending regeneration.

Individual stages include `generate`, `newchapters`, `challenges`, `explore`, `repair`, `audit`, `check`, `lint`, and `regroup`. Consult `questgen.py --help` or the command dispatch in source for exact flags.

### Generate Boundless

Generate a Boundless pack using the isolated FTB intermediate pipeline:

```bash
py questgen.py all --format boundless
py questgen.py all --format boundless --write
```

Export an already-generated FTB book without running generation again:

```bash
py questgen.py boundless
py questgen.py boundless --write
```

The no-`--write` form previews. The Boundless backend writes the current editor-managed questpack format, including `boundless/pack.json` and `data/<namespace>/quests/` category, sub-category, and quest JSON files. Do not generate the retired legacy datapack/resource-pack layout.

The exporter groups FTB chapter groups into Boundless categories and FTB chapters into sub-categories. It maps supported FTB tasks and rewards; unsupported task types are reported and omitted rather than guessed. The exporter uses list layout and does not preserve FTB graph coordinates, chapter backgrounds, or editor-only styling.

The target is `config/boundless/questpacks/questgen2-<pack-slug>/`. The exporter is designed to replace only a pack whose metadata identifies it as QuestGen2-managed. Preserve that ownership check and backup/restore behavior. Never bypass it to overwrite an unrelated pack.

After installation, Boundless must be present on the client and server. If the pack is already open in-game, reload with `/boundless reload`.

## Full AI-agent pipeline

For an end-to-end run that connects live NeoForge data, Python pack indexing,
quest generation, and the AI-agent progression DAG, use the repository
orchestrator:

```bash
py scripts/ai_agent_pipeline.py --pack "<path-to-instance>"
```

Use `python3` instead of `py` on Linux/macOS. The script runs these stages
in order:

1. Collects the five registry compatibility files produced by the native
   NeoForge mod from `<instance>/kubejs/exported/` into the selected pack's
   QuestGen state. No KubeJS script or KubeJS installation is required.
2. Rebuilds the Python mod/item evidence index.
3. Runs `questgen.py all --write` to generate/update the FTB Quests book.
4. Runs `questgen/agent_graph.py` against the NeoForge recipe snapshot and
   FTB chapter SNBT files.
5. Validates graph IDs, edge references, provenance, confidence values,
   cycles, node/edge counts, and topological ordering.

### Preconditions and outputs

- The target instance must be registered or passed through `--pack`.
- Install the QuestGen2 NeoForge 1.21.1 mod on the target server and start the
  server/world. The mod automatically exports live registry data and displays
  progress in a boss bar. The recipe/registry snapshot is written to
  `<instance>/config/questgen/registry-1.21.1.json`.
- For a manual refresh, an operator runs `/questgen dump`.
- The mod itself writes the five compatibility exports to
  `<instance>/kubejs/exported/`: `items.json`, `item_tags.json`,
  `entities.json`, `biomes.json`, and `dimensions.json`. This is a legacy
  output directory used by the Python collector, not a KubeJS dependency.
- FTB Quests chapter files must exist under the pack's configured chapters
  directory.
- The graph output defaults to
  `packs/<pack-slug>/agent/questgen-graph.json`.

If registry exports are missing, do not fabricate them or silently substitute
the recipe snapshot for the five compatibility JSON files. Tell the user to
install/start the NeoForge mod, wait for its automatic export, or ask an
operator to run `/questgen dump`, then retry. Do not instruct the user to
install KubeJS or copy/run a KubeJS script.

### Safe modes and options

The default command is a write operation: it collects state and invokes the
generator with `--write`. Treat it like any other questbook mutation. Before
running it, confirm the user authorized generation and recommend a backup.

For an existing questbook, build and validate the graph without regenerating:

```bash
py scripts/ai_agent_pipeline.py --pack "<path-to-instance>" --no-generate
```

Other supported switches:

- `--dry-run`: print stages and paths without running them.
- `--no-collect`: skip copying the five mod-produced compatibility JSON exports into pack state.
- `--no-index`: skip rebuilding the Python evidence index.
- `--no-generate`: do not run `questgen.py all --write`; graph the current
  chapter files.
- `--snapshot <path>`: override the NeoForge recipe/registry snapshot path.
- `--chapters <path>`: override the FTB chapter directory.
- `--output <path>`: override the AI graph JSON destination.

Use `--no-collect` only when the NeoForge mod's compatibility dumps are
already collected or intentionally do not need refreshing. Use `--no-index` only when the
existing evidence index is known to be current. Do not combine assumptions
about freshness with a claim that the output reflects the latest modpack.

### Agent graph interpretation

The sidecar is a separate, read-only interchange artifact; it does not rewrite
FTB or Boundless quest data. Nodes represent FTB quests with item task targets.
Edges represent authored FTB dependencies or inferred recipe relationships.
Recipe edges link a quest collecting an ingredient to a quest collecting the
recipe output and carry recipe/ingredient/output provenance. Their confidence
score is heuristic, not a probability.

The builder omits inferred edges that would introduce cycles and records
warnings in `validation.findings`. Do not describe the result as a proven
survival-obtainability graph: machines, fluids, loot, advancements, dimensions,
world conditions, custom recipe logic, and optional quest semantics are not
fully modeled. Inspect warnings and graph validation before downstream agent
actions. The detailed contract and limitations are in
`docs/AI_AGENT_PIPELINE.md` and `docs/AI_AGENT_GRAPH.md`.

## Data integrity rules

- Never overwrite the source FTB quest book as a side effect of Boundless export. The Boundless `all --format boundless` pipeline uses a temporary FTB intermediate.
- Do not casually regenerate from scratch. FTB quest IDs, dependencies, and hand-authored content can affect saved player progress.
- Use `repair` when the goal is to correct an existing book in place; inspect its behavior before running it with `--write`.
- Treat `chapters_pristine/` as a generation baseline, not disposable cache.
- Do not delete `packs/<slug>/` or run `forget --yes` unless the user explicitly requests removal of that pack's QuestGen state.
- Distinguish item evidence from obtainability. A registered item may be creative-only, debug-only, or otherwise unobtainable. Respect `skip_items` and the evidence/obtainability logic.
- Do not invent item, entity, biome, dimension, advancement, or recipe identifiers. Prefer the live dump when available; otherwise state that the result relies on static evidence.
- Preserve unsupported source semantics as warnings or omissions. Never silently reinterpret an unsupported objective as a different one.
- Keep generated output deterministic where practical and add regression tests for conversion or generation changes.

## Development workflow

When modifying QuestGen2:

1. Trace the CLI dispatch, configuration/path resolution, and relevant generation stage before editing.
2. Keep the FTB backend as the default and avoid changing its behavior when adding or fixing Boundless functionality.
3. For Boundless schema changes, verify against the current Boundless source/schema rather than old tutorials or legacy pack examples.
4. Add focused `unittest` coverage for parsing, mappings, IDs, dependencies, rewards, and safety behavior.
5. Run the narrow test module first, then the full test suite if available. Also run Python syntax checks on changed files.
6. Review diffs for unintended writes, path assumptions, platform-specific behavior, and accidental changes to existing quest files.
7. Report exact validation performed. If the environment cannot run Minecraft or tests, state that limitation explicitly.

## Response expectations

For operational requests, provide the exact command, identify whether it is a preview or a write, and state the output path. For development requests, summarize changed files, behavior, tests run, and unverified runtime assumptions. Ask one focused clarification if the target instance, output format, or permission to write is genuinely ambiguous.


## Helper scripts

The skill includes a standard-library toolkit at `.agents/skills/questgen/scripts/questgen_toolkit.py`. Run it from any directory with Python 3; see the adjacent `scripts/README.md`.

- `inspect`: list registered packs and show resolved paths.
- `validate-pack`: parse pack configuration and check common field types.
- `preview --format ftb|boundless`: run the complete pipeline without `--write`.
- `check-boundless`: parse exported JSON and verify QuestGen2 ownership metadata and internal category, sub-category, and dependency references. This is structural validation only, not a live-game schema check.
- `qa`: run unit tests, Python syntax compilation, and `git diff --check`; individual checks can be selected.
- `riven`: start the BX-Team Riven launcher or its pack-development test workflow. `--mode auto` chooses `test` when a nearby `riven.json` project exists and otherwise opens the launcher. `--mode open` opens the desktop launcher; `--mode instance` opens it for manual selection of an existing instance; `--mode test` runs `riven test` from the discovered Riven pack project. Use `--directory <path>` to control project discovery.

QuestGen helper modes are deliberately non-destructive: they do not pass `--write`, mutate pack configuration, or replace exports. The Riven helper launches the installed application or invokes its documented `test` workflow; it does not install/update packs or directly launch arbitrary existing instances. Riven's documented CLI currently describes no general command for launching a selected installed client instance, so `instance` opens the GUI for manual selection. For actual QuestGen generation/export, use the documented QuestGen CLI commands and obtain explicit authorization before writing into an instance.


## Riven launcher integration

Use `scripts/riven.py` for BX-Team Riven launcher instances and pack-authoring projects. Do not confuse the two:

- Installed launcher instance: `<Riven data>/instances/<id>/instance.json` plus `minecraft/`. The QuestGen pack root is the `minecraft/` directory.
- Authoring workspace: a repository containing `riven.json`. This is not a game directory and must not be passed to `questgen.py --pack`.

Riven's platform data directories:
- Linux: `~/.local/share/riven` or `$XDG_DATA_HOME/riven`.
- Windows: `%APPDATA%/Riven`.
- macOS: `~/Library/Application Support/Riven`.

Commands:

```bash
python3 scripts/riven.py list
python3 scripts/riven.py use <instance-id>
python3 scripts/riven.py pipeline <instance-id> --no-generate
python3 scripts/riven.py pipeline <instance-id> --dry-run
python3 scripts/riven.py open
python3 scripts/riven.py project check --project-dir /path/to/project
python3 scripts/riven.py project test --project-dir /path/to/project
python3 scripts/riven.py project pull --project-dir /path/to/project
python3 scripts/riven.py project pull-new --project-dir /path/to/project
```

The pipeline command targets the Riven instance's minecraft/ directory and delegates to `scripts/ai_agent_pipeline.py`. Default pipeline behavior writes generated quest content; back up first or use `--no-generate` to analyze the current book. The project commands map to Riven's own `check`, `test`, `pull`, and `pull --new` commands. `riven test` builds and launches the project's dedicated development instance; after the game exits, `pull` brings config changes back into project overrides. Riven owns `riven.json`; never edit it directly.

The `open` command opens the Riven launcher UI. Riven does not document a CLI command to select and launch an arbitrary existing instance directly, so use the launcher UI for that action. Install Riven's CLI component and ensure `riven` is on PATH; use `--riven-bin` when it is elsewhere. See `docs/RIVEN_INTEGRATION.md` for full details.
