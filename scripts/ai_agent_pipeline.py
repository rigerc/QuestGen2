#!/usr/bin/env python3
"""Run the end-to-end QuestGen2 data -> questbook -> AI graph pipeline.

Typical use:
    python3 scripts/ai_agent_pipeline.py --pack /path/to/instance

The script expects the NeoForge registry snapshot produced by the mod and,
unless --no-collect is passed, the JSON registry exports in kubejs/exported/.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from collections import defaultdict, deque

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "questgen"))
import config  # noqa: E402


def run(label: str, command: list[str], dry_run: bool = False) -> None:
    print(f"\n== {label} ==")
    print(" ".join(str(part) for part in command))
    if not dry_run:
        subprocess.run(command, cwd=ROOT, check=True)


def validate_graph(document: dict) -> list[str]:
    """Validate graph invariants without requiring third-party packages."""
    errors: list[str] = []
    if not isinstance(document, dict):
        return ["Graph root must be a JSON object."]
    if document.get("schema_version") != "1.0.0":
        errors.append("schema_version must be '1.0.0'.")
    graph = document.get("graph")
    validation = document.get("validation")
    if not isinstance(graph, dict) or not isinstance(validation, dict):
        return errors + ["Missing graph or validation object."]

    nodes = graph.get("nodes")
    edges = graph.get("edges")
    if not isinstance(nodes, list) or not isinstance(edges, list):
        return errors + ["graph.nodes and graph.edges must be arrays."]

    ids = [node.get("id") for node in nodes if isinstance(node, dict)]
    if len(ids) != len(nodes):
        errors.append("Every node must be an object.")
    if len(ids) != len(set(ids)):
        errors.append("Node IDs must be unique.")
    node_ids = set(ids)
    if graph.get("node_count") != len(nodes):
        errors.append("graph.node_count does not match graph.nodes.")
    if graph.get("edge_count") != len(edges):
        errors.append("graph.edge_count does not match graph.edges.")

    adjacency: dict[str, set[str]] = defaultdict(set)
    indegree = {node_id: 0 for node_id in node_ids}
    for index, edge in enumerate(edges):
        if not isinstance(edge, dict):
            errors.append(f"Edge {index} must be an object.")
            continue
        source, target = edge.get("from"), edge.get("to")
        if source not in node_ids or target not in node_ids:
            errors.append(f"Edge {index} references an unknown node.")
            continue
        if source == target:
            errors.append(f"Edge {index} is a self-loop.")
            continue
        if edge.get("relation") != "prerequisite":
            errors.append(f"Edge {index} has an unsupported relation.")
        confidence = edge.get("confidence")
        if not isinstance(confidence, (int, float)) or not 0 <= confidence <= 1:
            errors.append(f"Edge {index} has invalid confidence.")
        if not isinstance(edge.get("provenance"), list) or not edge["provenance"]:
            errors.append(f"Edge {index} is missing provenance.")
        adjacency[source].add(target)
        indegree[target] += 1

    ready = deque(sorted(node_id for node_id, degree in indegree.items() if degree == 0))
    order = []
    while ready:
        current = ready.popleft()
        order.append(current)
        for target in sorted(adjacency[current]):
            indegree[target] -= 1
            if indegree[target] == 0:
                ready.append(target)
    if len(order) != len(node_ids):
        errors.append("Graph contains a directed cycle.")
    if graph.get("acyclic") is not True:
        errors.append("Graph metadata does not declare an acyclic graph.")
    if validation.get("valid") is not True:
        errors.append("Graph's own validation result is not valid.")
    declared_order = graph.get("topological_order")
    if not isinstance(declared_order, list) or set(declared_order) != node_ids:
        errors.append("topological_order must contain every node exactly once.")
    else:
        positions = {node_id: index for index, node_id in enumerate(declared_order)}
        for source, targets in adjacency.items():
            for target in targets:
                if positions[source] >= positions[target]:
                    errors.append("topological_order violates an edge.")
                    return errors
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pack", help="modpack instance path or registered pack slug")
    parser.add_argument("--snapshot", type=Path,
                        help="NeoForge recipe/registry snapshot (default: <instance>/config/questgen/registry-1.21.1.json)")
    parser.add_argument("--chapters", type=Path,
                        help="FTB chapter directory (default: selected pack's configured chapters directory)")
    parser.add_argument("--output", type=Path,
                        help="graph JSON destination (default: packs/<slug>/agent/questgen-graph.json)")
    parser.add_argument("--no-collect", action="store_true",
                        help="skip collecting the NeoForge mod registry JSON exports into QuestGen state")
    parser.add_argument("--no-generate", action="store_true",
                        help="do not run the FTB generation pipeline; graph the current questbook")
    parser.add_argument("--no-index", action="store_true",
                        help="skip rebuilding the Python evidence index")
    parser.add_argument("--dry-run", action="store_true",
                        help="print the stages without changing files")
    args = parser.parse_args()

    if args.pack:
        config.take_flag(["questgen.py", "--pack", args.pack])
    pack = config.pack()
    snapshot = (args.snapshot or Path(pack.root) / "config/questgen/registry-1.21.1.json").expanduser().resolve()
    chapters = (args.chapters or Path(pack.chapters)).expanduser().resolve()
    output = (args.output or Path(pack.state_path("agent", "questgen-graph.json"))).expanduser().resolve()
    python = sys.executable
    cli = ROOT / "questgen.py"

    print(f"Pack: {pack.slug} ({pack.root})")
    print(f"Recipe snapshot: {snapshot}")
    print(f"FTB chapters: {chapters}")
    print(f"Agent graph: {output}")

    if not args.no_collect:
        dump_dir = Path(pack.kubejs) / "exported"
        required = ["items.json", "item_tags.json", "entities.json", "biomes.json", "dimensions.json"]
        missing = [name for name in required if not (dump_dir / name).is_file()]
        if missing:
            raise SystemExit(
                "Missing registry exports: " + ", ".join(missing) + "\n"
                f"Start the NeoForge server and run /questgen dump; expected files in {dump_dir}. "
                "Then rerun this pipeline (or use --no-collect if you already collected them)."
            )
        run("Collect live registry exports",
            [python, str(cli), "--pack", pack.root, "dump", "--collect"], args.dry_run)

    if not args.no_index:
        run("Rebuild Python item/evidence index",
            [python, str(cli), "--pack", pack.root, "index"], args.dry_run)

    if not args.no_generate:
        run("Generate/update the FTB questbook",
            [python, str(cli), "--pack", pack.root, "all", "--write"], args.dry_run)

    if not snapshot.is_file() and not args.dry_run:
        raise SystemExit(
            f"Recipe snapshot not found: {snapshot}\n"
            "Install the QuestGen2 NeoForge 1.21.1 mod, start the target server, "
            "and allow its registry/recipe snapshot export to complete."
        )
    if not chapters.is_dir() and not args.dry_run:
        raise SystemExit(f"FTB chapter directory not found: {chapters}")

    run("Build AI-agent progression DAG",
        [python, str(ROOT / "questgen" / "agent_graph.py"),
         "--snapshot", str(snapshot), "--chapters", str(chapters), "--output", str(output)],
        args.dry_run)

    if args.dry_run:
        print("\nDry run complete; no files were changed.")
        return 0
    document = json.loads(output.read_text(encoding="utf-8"))
    errors = validate_graph(document)
    if errors:
        print("\nGraph validation failed:", file=sys.stderr)
        for error in errors:
            print(f"  - {error}", file=sys.stderr)
        return 2
    print(f"\nValidated AI-agent graph: {len(document['graph']['nodes'])} nodes, "
          f"{len(document['graph']['edges'])} edges")
    print(f"Output: {output}")
    if document.get("validation", {}).get("findings"):
        print(f"Warnings/findings: {len(document['validation']['findings'])} "
              "(see validation.findings in the JSON)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
