# QuestGen2 skill scripts

Run from any working directory with Python 3:

```bash
python .agents/skills/questgen/scripts/questgen_toolkit.py inspect
python .agents/skills/questgen/scripts/questgen_toolkit.py validate-pack
python .agents/skills/questgen/scripts/questgen_toolkit.py preview --format boundless
python .agents/skills/questgen/scripts/questgen_toolkit.py check-boundless
python .agents/skills/questgen/scripts/questgen_toolkit.py qa
python .agents/skills/questgen/scripts/questgen_toolkit.py riven --mode auto
python .agents/skills/questgen/scripts/questgen_toolkit.py riven --mode instance
python .agents/skills/questgen/scripts/questgen_toolkit.py riven --mode test --directory ./my-riven-pack
```

Commands:

- `inspect`: lists registered packs and resolves the selected pack's paths.
- `validate-pack`: parses every `packs/*/pack.json`, checks common field types, and warns when an instance's mods directory is missing.
- `preview`: runs the full QuestGen pipeline without `--write`; supports `--format ftb|boundless` and optional `--pack`.
- `check-boundless`: parses generated JSON and checks ownership metadata plus category, sub-category, and dependency references. It is not a substitute for in-game/schema validation.
- `qa`: runs unittest discovery, Python bytecode compilation, and `git diff --check`. Select individual checks with `--tests`, `--syntax`, or `--diff`.
- `riven`: integrates with the BX-Team Minecraft launcher. `--mode auto` runs `riven test` when a nearby `riven.json` project is found, otherwise opens the desktop launcher; `--mode open` always opens the launcher; `--mode instance` opens it and tells the user to select an installed instance; `--mode test` runs the documented pack-development test workflow from the nearest Riven project. Use `--directory` to choose where project discovery starts.

The QuestGen helpers never invoke generation with `--write`, modify pack configuration, or export/replace a Boundless pack. The Riven helper intentionally starts the launcher or its documented development test workflow; it does not install, update, or modify a modpack. Python may create normal `__pycache__` files during compilation.
