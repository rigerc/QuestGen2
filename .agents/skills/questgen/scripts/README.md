# QuestGen2 skill scripts

Run from any working directory with Python 3:

```bash
python .agents/skills/questgen/scripts/questgen_toolkit.py inspect
python .agents/skills/questgen/scripts/questgen_toolkit.py validate-pack
python .agents/skills/questgen/scripts/questgen_toolkit.py preview --format boundless
python .agents/skills/questgen/scripts/questgen_toolkit.py check-boundless
python .agents/skills/questgen/scripts/questgen_toolkit.py qa
```

Commands:

- `inspect`: lists registered packs and resolves the selected pack's paths.
- `validate-pack`: parses every `packs/*/pack.json`, checks common field types, and warns when an instance's mods directory is missing.
- `preview`: runs the full QuestGen pipeline without `--write`; supports `--format ftb|boundless` and optional `--pack`.
- `check-boundless`: parses generated JSON and checks ownership metadata plus category, sub-category, and dependency references. It is not a substitute for in-game/schema validation.
- `qa`: runs unittest discovery, Python bytecode compilation, and `git diff --check`. Select individual checks with `--tests`, `--syntax`, or `--diff`.

The toolkit never invokes a generation command with `--write`, never modifies pack configuration, and never exports or replaces a Boundless pack. It is intentionally read-only except that Python may create normal `__pycache__` files during compilation.
