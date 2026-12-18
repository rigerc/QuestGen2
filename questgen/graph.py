"""Export an FTB Quests book as a deterministic, agent-friendly graph."""
import glob
import json
import os

import config
import snbt


def _plain(value):
    if isinstance(value, snbt.Num):
        return value.v
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    return value


def build_graph(chapters):
    """Build a graph from {chapter_filename: parsed_chapter}."""
    nodes, edges = [], []
    quest_locations = {}

    def add_node(node_id, kind, **attrs):
        clean = _plain(attrs)
        # Keep the graph's discriminator stable while retaining FTB's own
        # task/reward type under a separate, unambiguous attribute.
        if "type" in clean:
            clean["source_type"] = clean.pop("type")
        nodes.append({"id": node_id, "type": kind, **clean})

    def add_edge(source, target, kind):
        edges.append({"id": f"{kind}:{source}->{target}",
                      "source": source, "target": target, "type": kind})

    for filename in sorted(chapters):
        chapter = chapters[filename]
        chapter_id = f"chapter:{filename}"
        add_node(chapter_id, "chapter", source=filename,
                 title=chapter.get("title", filename),
                 group=chapter.get("group"),
                 order_index=chapter.get("order_index"),
                 icon=chapter.get("icon"))
        for quest in chapter.get("quests", []):
            raw_id = str(quest.get("id", ""))
            if not raw_id:
                continue
            quest_id = f"quest:{raw_id}"
            quest_locations.setdefault(raw_id, []).append(quest_id)
            attrs = {k: v for k, v in quest.items()
                     if k not in ("id", "tasks", "rewards", "dependencies")}
            add_node(quest_id, "quest", **attrs, chapter=chapter_id)
            add_edge(chapter_id, quest_id, "contains")
            for task in quest.get("tasks", []):
                task_raw_id = str(task.get("id", ""))
                if task_raw_id:
                    add_node(f"task:{task_raw_id}", "task",
                             **{k: v for k, v in task.items() if k != "id"})
                    add_edge(quest_id, f"task:{task_raw_id}", "has_task")
            for reward in quest.get("rewards", []):
                reward_raw_id = str(reward.get("id", ""))
                if reward_raw_id:
                    add_node(f"reward:{reward_raw_id}", "reward",
                             **{k: v for k, v in reward.items() if k != "id"})
                    add_edge(quest_id, f"reward:{reward_raw_id}", "has_reward")

    for filename in sorted(chapters):
        for quest in chapters[filename].get("quests", []):
            raw_id = str(quest.get("id", ""))
            if not raw_id:
                continue
            target = f"quest:{raw_id}"
            for dependency in quest.get("dependencies", []):
                source = f"quest:{dependency}"
                if source in quest_locations.get(str(dependency), []):
                    add_edge(source, target, "prerequisite")

    nodes.sort(key=lambda n: (n["type"], n["id"]))
    edges.sort(key=lambda e: (e["type"], e["source"], e["target"]))
    return {"schema_version": 1, "graph_type": "ftb_quests",
            "nodes": nodes, "edges": edges}


def export(pack=None, output=None):
    """Read the selected pack's chapters and write graph JSON."""
    pack = pack or config.pack()
    if not pack.has_book():
        raise config.PackError(f"no quest book at {pack.quests}")
    chapters = {}
    for path in sorted(glob.glob(os.path.join(pack.chapters, "*.snbt"))):
        name = os.path.basename(path)[:-5]
        with open(path, encoding="utf-8") as handle:
            chapters[name] = snbt.loads(handle.read())
    graph = build_graph(chapters)
    destination = output or pack.state_path("quest_graph.json")
    os.makedirs(os.path.dirname(os.path.abspath(destination)), exist_ok=True)
    with open(destination, "w", encoding="utf-8") as handle:
        json.dump(graph, handle, ensure_ascii=False, indent=2, sort_keys=True)
        handle.write("\n")
    print(f"wrote {len(graph['nodes'])} nodes and {len(graph['edges'])} edges")
    print(f"  {destination}")
    return graph


def main(args):
    output = None
    if "--output" in args:
        index = args.index("--output")
        if index + 1 >= len(args):
            raise SystemExit("--output requires a path")
        output = args[index + 1]
    export(output=output)
