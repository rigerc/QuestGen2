#!/usr/bin/env python3
"""Riven launcher integration for QuestGen2.

Discover Riven instances, register one with QuestGen2, run the AI pipeline,
and drive Riven's project check/test/pull workflow.
"""
from __future__ import annotations
import argparse, json, os, shutil, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "questgen"))
import config  # noqa: E402

def riven_data_dir() -> Path:
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA", Path.home() / "AppData/Roaming")) / "Riven"
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/Riven"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "riven"

def find_riven() -> str:
    binary = shutil.which("riven")
    if not binary:
        raise SystemExit("Riven CLI not found on PATH. Install its command-line component or pass --riven-bin.")
    return binary

def instances():
    root = riven_data_dir() / "instances"
    found = []
    if not root.is_dir():
        return found
    for folder in sorted(root.iterdir()):
        meta, game = folder / "instance.json", folder / "minecraft"
        if not meta.is_file() or not (game / "mods").is_dir():
            continue
        try:
            data = json.loads(meta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        found.append((folder.name, data, folder, game))
    return found

def run(cmd, cwd=None):
    print("+", " ".join(map(str, cmd)), flush=True)
    subprocess.run(list(map(str, cmd)), cwd=cwd, check=True)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--riven-bin", help="Riven executable; defaults to PATH lookup")
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("list", help="list installed Riven launcher instances")
    use = sub.add_parser("use", help="register a Riven instance with QuestGen2")
    use.add_argument("instance", help="Riven instance id or instance directory")
    pipeline = sub.add_parser("pipeline", help="run QuestGen2 AI pipeline for a Riven instance")
    pipeline.add_argument("instance", help="Riven instance id or instance directory")
    pipeline.add_argument("pipeline_args", nargs=argparse.REMAINDER, help="extra options passed to ai_agent_pipeline.py")
    project = sub.add_parser("project", help="run Riven commands in a riven.json project")
    project.add_argument("command", choices=["check", "test", "pull", "pull-new"])
    project.add_argument("--project-dir", type=Path, default=Path.cwd())
    project.add_argument("args", nargs=argparse.REMAINDER)
    sub.add_parser("open", help="open the Riven launcher UI")
    args = parser.parse_args()

    if args.action == "list":
        rows = instances()
        if not rows:
            print(f"No Riven instances found under {riven_data_dir() / 'instances'}")
            return 0
        for ident, data, folder, game in rows:
            loader = data.get("loader") or {}
            loader_text = loader.get("type", "vanilla")
            if loader.get("version"):
                loader_text += "@" + loader["version"]
            print(f"{ident}\t{data.get('name', ident)}\tMinecraft {data.get('minecraft', '?')}\t{loader_text}\t{game}")
        return 0

    if args.action in ("use", "pipeline"):
        candidates = instances()
        target = Path(args.instance).expanduser()
        match = next((x for x in candidates if x[0] == args.instance), None)
        if match is None and target.exists():
            resolved = target.resolve()
            match = next((x for x in candidates if resolved in (x[2].resolve(), x[3].resolve())), None)
            if match is None and (target / "instance.json").is_file() and (target / "minecraft" / "mods").is_dir():
                meta = json.loads((target / "instance.json").read_text(encoding="utf-8"))
                match = (target.name, meta, target, target / "minecraft")
        if match is None:
            raise SystemExit(f"Riven instance {args.instance!r} not found. Run python scripts/riven.py list.")
        ident, data, folder, game = match
        if args.action == "use":
            pack = config.use(str(game))
            print(f"Registered Riven instance {ident!r} as QuestGen2 pack {pack.slug}.")
            print(pack.describe())
            return 0
        run([sys.executable, str(ROOT / "scripts/ai_agent_pipeline.py"),
             "--pack", str(game), *args.pipeline_args])
        return 0

    binary = args.riven_bin or find_riven()
    if args.action == "open":
        run([binary])
        return 0
    project_dir = args.project_dir.expanduser().resolve()
    if not (project_dir / "riven.json").is_file():
        raise SystemExit(f"No riven.json found in {project_dir}. Pass the Riven pack project directory.")
    commands = {"check": ["check"], "test": ["test"], "pull": ["pull"], "pull-new": ["pull", "--new"]}
    run([binary, *commands[args.command], *args.args], cwd=project_dir)
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
