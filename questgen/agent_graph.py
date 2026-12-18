"""Build a provenance-rich quest DAG for external AI agents."""
from __future__ import annotations
import argparse, json
from pathlib import Path
from collections import defaultdict, deque
try:
    from . import snbt
except ImportError:
    import snbt

SCHEMA_VERSION = "1.0.0"

def _items(quest):
    return {t["item"] for t in quest.get("tasks", []) or []
            if isinstance(t, dict) and str(t.get("type", "")).lower() == "item"
            and isinstance(t.get("item"), str) and ":" in t["item"]}

def _topological(nodes, edges):
    indegree = {n: 0 for n in nodes}
    outgoing = defaultdict(list)
    for e in edges:
        a, b = e["from"], e["to"]
        if a != b and a in nodes and b in nodes:
            outgoing[a].append(b); indegree[b] += 1
    ready = deque(sorted(n for n, d in indegree.items() if d == 0))
    order = []
    while ready:
        n = ready.popleft(); order.append(n)
        for target in sorted(outgoing[n]):
            indegree[target] -= 1
            if indegree[target] == 0: ready.append(target)
    return order, [n for n, d in indegree.items() if d]

def build_graph(snapshot_path: Path, chapters_dir: Path):
    registry = json.loads(snapshot_path.read_text(encoding="utf-8"))
    nodes, item_owner = {}, defaultdict(set)
    chapter_files = sorted(chapters_dir.glob("*.snbt"))
    for path in chapter_files:
        chapter = snbt.loads(path.read_text(encoding="utf-8"))
        if not isinstance(chapter, dict): continue
        namespace = path.stem.removeprefix("questgen_")
        for index, q in enumerate(chapter.get("quests", []) or []):
            if not isinstance(q, dict) or not q.get("id"): continue
            qid = str(q["id"]); targets = sorted(_items(q))
            nodes[qid] = {"id": qid, "title": str(q.get("title", qid)),
                "chapter": path.stem, "namespace": namespace, "targets": targets,
                "optional": False, "metadata": {"source": "ftb_quests_snbt", "source_index": index}}
            for item in targets: item_owner[item].add(qid)

    edge_map = {}
    for recipe in registry.get("recipes", []):
        if not isinstance(recipe, dict): continue
        output = recipe.get("result")
        if not isinstance(output, str): continue
        for target in item_owner.get(output, set()):
            ingredients = {i for group in recipe.get("ingredients", []) or []
                           if isinstance(group, list) for i in group if isinstance(i, str)}
            for ingredient in ingredients:
                for source in item_owner.get(ingredient, set()):
                    if source == target: continue
                    key = (source, target)
                    edge = edge_map.setdefault(key, {"from": source, "to": target,
                        "relation": "prerequisite", "confidence": 0.85, "provenance": []})
                    evidence = {"kind": "recipe_ingredient", "recipe_id": str(recipe.get("id", "")),
                                "ingredient": ingredient, "output": output}
                    if evidence not in edge["provenance"]: edge["provenance"].append(evidence)

    for path in chapter_files:
        chapter = snbt.loads(path.read_text(encoding="utf-8"))
        if not isinstance(chapter, dict): continue
        for q in chapter.get("quests", []) or []:
            if not isinstance(q, dict) or not q.get("id"): continue
            target = str(q["id"])
            for source in q.get("dependencies", []) or []:
                source = str(source)
                if source in nodes and target in nodes and source != target:
                    key = (source, target)
                    edge = edge_map.setdefault(key, {"from": source, "to": target,
                        "relation": "prerequisite", "confidence": 1.0, "provenance": []})
                    edge["provenance"].append({"kind": "authored_ftb_dependency"})

    # Keep authored edges first, then add recipe evidence only when it preserves
    # acyclicity. This prevents a recipe discovered later in a linear chapter
    # from contradicting an authored prerequisite and corrupting the DAG.
    adjacency = defaultdict(set)
    edges, findings = [], []
    def reaches(start, goal):
        pending, seen = [start], set()
        while pending:
            current = pending.pop()
            if current == goal: return True
            if current in seen: continue
            seen.add(current); pending.extend(adjacency[current] - seen)
        return False
    candidates = sorted(edge_map.values(),
        key=lambda e: (0 if any(p.get("kind") == "authored_ftb_dependency" for p in e["provenance"]) else 1,
                       e["from"], e["to"]))
    for edge in candidates:
        source, target = edge["from"], edge["to"]
        if reaches(target, source):
            findings.append({"severity": "warning", "code": "cycle_edge_omitted",
                "message": "Omitted inferred edge because it would create a cycle.",
                "edge": {"from": source, "to": target},
                "provenance": edge["provenance"]})
            continue
        adjacency[source].add(target)
        edges.append(edge)
    order, cyclic = _topological(nodes, edges)
    if cyclic:
        findings.append({"severity": "error", "code": "cycle_detected",
            "message": "A cycle remains after cycle-safe edge insertion.",
            "node_ids": sorted(cyclic)})
    indegree, outdegree = defaultdict(int), defaultdict(int)
    for e in edges: outdegree[e["from"]] += 1; indegree[e["to"]] += 1
    for q in nodes.values():
        a, b = indegree[q["id"]], outdegree[q["id"]]
        q["graph_role"] = "merge" if a > 1 else "branch" if b > 1 else "root" if a == 0 else "leaf" if b == 0 else "linear"
    return {"schema_version": SCHEMA_VERSION,
        "graph": {"directed": True, "acyclic": not cyclic, "architecture": "hybrid_dag",
            "node_count": len(nodes), "edge_count": len(edges),
            "nodes": sorted(nodes.values(), key=lambda n: n["id"]), "edges": edges,
            "topological_order": order},
        "validation": {"valid": not cyclic, "findings": findings},
        "provenance": {"registry_snapshot": str(snapshot_path),
            "quest_chapters": [str(p) for p in chapter_files],
            "recipe_edge_policy": "ingredient quest -> output quest; exact registry recipe evidence",
            "confidence_scale": "heuristic evidence score, not proof of survival obtainability"}}

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--snapshot", type=Path, required=True)
    p.add_argument("--chapters", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    graph = build_graph(a.snapshot, a.chapters)
    a.output.parent.mkdir(parents=True, exist_ok=True)
    a.output.write_text(json.dumps(graph, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote {graph['graph']['node_count']} nodes and {graph['graph']['edge_count']} edges to {a.output}")
    if not graph["validation"]["valid"]: raise SystemExit(2)

if __name__ == "__main__": main()
