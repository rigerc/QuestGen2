# Headless QuestGen2 registry capture

QuestGen2 can export live modpack registries from a NeoForge dedicated server without opening a Minecraft client. The server loads the configured existing world, exports registry data, writes a completion marker, and shuts down when capture mode is enabled.

## Requirements

- Minecraft 1.21.1, NeoForge 21.1.172 and Java 21.
- A dedicated-server installation for the target modpack, including its `mods/`, `run.sh`, `eula.txt`, and an existing world save.
- QuestGen2 built from this checkout.
- The server must be stopped before capture. Do not run a second process against an open world.

## Build and install

```bash
gradle build
cp build/libs/questgen-*.jar /path/to/server/mods/
```

Install the mod on the server only; the capture does not require a connected client. Preserve any pre-existing QuestGen2 JAR and ensure the installed JAR is the version built from this checkout.

## Run a headless capture

```bash
cd /path/to/server
JAVA_TOOL_OPTIONS="${JAVA_TOOL_OPTIONS:+$JAVA_TOOL_OPTIONS }-Dquestgen.capture.exit=true" ./run.sh --nogui
```

The mod automatically waits for server startup and exports:

- `config/questgen/registry-export/items.json`
- `config/questgen/registry-export/item_tags.json`
- `config/questgen/registry-export/entities.json`
- `config/questgen/registry-export/dimensions.json`
- `config/questgen/registry-export/biomes.json`
- `config/questgen/registry-export/questgen-capture.json` (completion marker)

The marker is written only after all five export files have been written. Check `success: true`; a process exit alone is not proof of success. In capture mode, QuestGen2 stops the server after success or failure. Without the JVM property, the server remains running as usual.

## World reuse semantics

Minecraft dedicated-server startup creates a world when the configured `level-name` save does not yet exist. QuestGen2 capture itself does not create or reset worlds. This workflow deliberately requires an existing save containing `level.dat` and reuses it for subsequent captures. It never deletes or renames the world. The capture helper checks the configured `level-name` in `server.properties` before launch and refuses to proceed if the save is missing.

Back up the world before running the capture. The server must be fully stopped; launching another process against the same save risks corruption.

## Riven-packs helper

From the riven-packs checkout, use the selected pack name and point to the already-provisioned dedicated-server directory for that pack:

```bash
python3 scripts/questgen2-capture.py <pack-name> \\
  --mode headless \\
  --server-dir /path/to/that-packs-dedicated-server \\
  --questgen2 /path/to/QuestGen2
```

The helper builds QuestGen2 unless `--skip-build` is supplied, temporarily installs its JAR in the server's `mods/`, starts the server with the capture property, verifies the completion marker and export files, restores any previous QuestGen2 JAR, then collects/indexes evidence and builds the agent graph with generation disabled. The `<pack-name>` identifies the selected Riven project in this workspace; `--server-dir` must point to the dedicated-server installation built from that same pack. This helper does not provision a dedicated-server installation from a Riven project and does not call `riven test`, which is a client test workflow.

The script requires the NeoForge `run.sh` launcher, an accepted EULA, an existing world, and a stopped server. It does not modify the source project's `riven.json`, overrides or local files. The temporary QuestGen2 JAR is removed after shutdown; any prior JAR is restored.

## Troubleshooting

- **No marker:** inspect `logs/latest.log`, verify the mod loaded and that the server used the JVM property. The helper deletes stale markers before launch.
- **Failure marker:** read its `summary` and server log. The helper stops rather than looping indefinitely.
- **No existing world:** start the server normally once to create the configured world, stop it cleanly, then retry capture.
- **Server does not stop:** verify the running JVM received `-Dquestgen.capture.exit=true`; the marker is the authoritative signal.
