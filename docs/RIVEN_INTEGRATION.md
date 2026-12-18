# Riven launcher integration

QuestGen2 supports both installed Riven launcher instances and Riven pack-authoring projects. These are separate workflows: installed instances contain the game directory; a project workspace contains riven.json and is used by Riven's authoring CLI.

## Discover installed instances

Riven stores launcher data in these platform locations:

| Platform | Data directory |
| --- | --- |
| Linux | ~/.local/share/riven (or $XDG_DATA_HOME/riven) |
| Windows | %APPDATA%/Riven |
| macOS | ~/Library/Application Support/Riven |

Instances are stored under data/instances/<id>/. Each has instance.json and a minecraft/ game directory. QuestGen2 detects this layout and reads the Minecraft version from instance.json.

List instances:

```bash
python3 scripts/riven.py list
```

Register one with QuestGen2 (either its Riven instance ID or the full instance directory):

```bash
python3 scripts/riven.py use <instance-id>
```

You can also pass the Riven instance directory directly to QuestGen2:

```bash
python3 questgen.py info --pack <path-to-riven-instance>
python3 questgen.py index --pack <path-to-riven-instance>
```

The path may be the instance folder (containing instance.json and minecraft/) or the minecraft/ directory itself. QuestGen2 reads mods, configs, FTB chapters, and the NeoForge registry snapshot from the minecraft/ game directory. It does not modify Riven's instance.json.

## Full QuestGen2 AI pipeline

Run the end-to-end pipeline against an installed Riven instance:

```bash
python3 scripts/riven.py pipeline <instance-id>
```

Pass additional options after the instance ID:

```bash
python3 scripts/riven.py pipeline <instance-id> --no-generate
python3 scripts/riven.py pipeline <instance-id> --dry-run
```

The default pipeline collects the NeoForge mod's live registry exports, rebuilds the evidence index, generates/updates FTB Quests, builds the provenance-rich AI progression graph, and validates it. The default generation stage writes quest content. Back up the questbook first; use --no-generate to graph the current book without regenerating it.

Install the QuestGen2 NeoForge 1.21.1 mod into the Riven instance. Let its automatic export finish after launch, or run /questgen dump as an operator. The compatibility JSON files are written below minecraft/kubejs/exported/ for the existing Python collector; KubeJS itself is not required. The recipe snapshot is stored at minecraft/config/questgen/registry-1.21.1.json.

## Riven pack-authoring projects

A Riven project is identified by riven.json at its repository root. Riven's CLI discovers this file in the current directory or a parent directory. Do not treat this project directory as a game instance and do not pass it to questgen.py --pack.

The helper runs Riven's documented project commands from the directory containing riven.json:

```bash
python3 scripts/riven.py project check --project-dir /path/to/riven-pack
python3 scripts/riven.py project test --project-dir /path/to/riven-pack
python3 scripts/riven.py project pull --project-dir /path/to/riven-pack
python3 scripts/riven.py project pull-new --project-dir /path/to/riven-pack
```

These map to riven check, riven test, riven pull, and riven pull --new. check validates the manifest and mod compatibility. test builds the current project into a dedicated _dev-<pack-id> test instance and launches the game; it requires a usable Riven account and Java/game setup. After testing, pull copies changed configs back into overrides; pull-new also takes newly created config files.

To run Riven's own launcher UI:

```bash
python3 scripts/riven.py open
```

This opens the launcher; Riven does not document a CLI command to directly open a specific installed instance. Select the instance in the launcher UI.

## Riven project lifecycle

Riven owns riven.json and its deterministic updates. Use its CLI rather than editing the manifest by hand:

```bash
cd /path/to/riven-pack
riven check
riven list --tree
riven test
riven pull
```

For content changes, use riven add/remove/update and review with riven check. The Riven project workflow is independent of QuestGen2's generated questbook workflow: Riven manages pack contents and overrides, while QuestGen2 manages quests and its derived graph data.

## CLI availability and safety

Install Riven's command-line component and ensure riven is on PATH. On Windows the installer has an optional command-line component; pass --riven-bin to the helper if the executable is elsewhere. The helper does not install or update Riven, change accounts, or bypass Riven's trust/signature checks.

Riven's documented default data locations and instance layout are described in the [Riven CLI overview](https://bxteam.org/docs/riven/cli/overview); project commands are documented in [Riven authoring](https://bxteam.org/docs/riven/cli/authoring), and the test-instance workflow in [Riven's source](https://github.com/BX-Team/Riven/blob/master/src/cli/test.rs).
