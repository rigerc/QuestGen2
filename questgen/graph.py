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


def build_boundless_graph(categories, subcategories, quests):
    """Build the same typed graph schema from Boundless JSON documents."""
    nodes, edges = [], []
    category_ids = {str(x.get("id")) for x in categories if x.get("id") is not None}
    subcategory_ids = {str(x.get("id")) for x in subcategories if x.get("id") is not None}
    quest_ids = {str(x.get("id")) for x in quests if x.get("id") is not None}

    def add_node(node_id, kind, attrs):
        clean = _plain(attrs)
        if "type" in clean:
            clean["source_type"] = clean.pop("type")
        nodes.append({"id": node_id, "type": kind, **clean})

    def add_edge(source, target, kind):
        edges.append({"id": f"{kind}:{source}->{target}",
                      "source": source, "target": target, "type": kind})

    for category in categories:
        raw_id = str(category.get("id", "")).strip()
        if raw_id:
            add_node(f"category:{raw_id}", "category", category)
    for subcategory in subcategories:
        raw_id = str(subcategory.get("id", "")).strip()
        if not raw_id:
            continue
        add_node(f"subcategory:{raw_id}", "subcategory", subcategory)
        parent = str(subcategory.get("category", "")).strip()
        if parent in category_ids:
            add_edge(f"category:{parent}", f"subcategory:{raw_id}", "contains")

    for quest in quests:
        raw_id = str(quest.get("id", "")).strip()
        if not raw_id:
            continue
        quest_id = f"quest:{raw_id}"
        attrs = {k: v for k, v in quest.items()
                 if k not in ("completion", "dependencies", "incompatible_dependencies", "reward")}
        add_node(quest_id, "quest", attrs)
        subcategory = str(quest.get("sub-category", "")).strip()
        if subcategory in subcategory_ids:
            add_edge(f"subcategory:{subcategory}", quest_id, "contains")
        category = str(quest.get("category", "")).strip()
        if category in category_ids:
            add_edge(f"category:{category}", quest_id, "contains")

        completion = quest.get("completion", {})
        targets = completion.get("complete", []) if isinstance(completion, dict) else []
        if isinstance(targets, list):
            for index, target in enumerate(targets):
                if not isinstance(target, dict):
                    continue
                objective_id = f"objective:{raw_id}:{index}"
                add_node(objective_id, "objective", {
                    "quest": quest_id, "index": index, "target": target,
                    "source_type": next(iter(target), "unknown"),
                })
                add_edge(quest_id, objective_id, "has_objective")

        reward = quest.get("reward")
        if isinstance(reward, dict) and reward:
            reward_id = f"reward:{raw_id}"
            add_node(reward_id, "reward", {"quest": quest_id, **reward})
            add_edge(quest_id, reward_id, "has_reward")

    for quest in quests:
        raw_id = str(quest.get("id", "")).strip()
        if not raw_id:
            continue
        target = f"quest:{raw_id}"
        for dependency in quest.get("dependencies", []) or []:
            source = str(dependency)
            if source in quest_ids:
                add_edge(f"quest:{source}", target, "prerequisite")
        for incompatible in quest.get("incompatible_dependencies", []) or []:
            source = str(incompatible)
            if source in quest_ids:
                add_edge(f"quest:{source}", target, "incompatible")

    nodes.sort(key=lambda n: (n["type"], n["id"]))
    edges.sort(key=lambda e: (e["type"], e["source"], e["target"]))
    return {"schema_version": 1, "graph_type": "boundless",
            "nodes": nodes, "edges": edges}


def load_boundless_graph(root):
    """Load current Boundless category, subcategory and quest JSON files."""
    quests_root = os.path.join(root, "data")
    categories, subcategories, quests = [], [], []
    if not os.path.isdir(quests_root):
        raise FileNotFoundError(f"Boundless data directory not found: {quests_root}")
    for namespace in sorted(os.listdir(quests_root)):
        base = os.path.join(quests_root, namespace, "quests")
        if not os.path.isdir(base):
            continue
        for directory, destination in (("categories", categories),
                                        ("sub-category", subcategories)):
            for path in sorted(glob.glob(os.path.join(base, directory, "*.json"))):
                with open(path, encoding="utf-8") as handle:
                    value = json.load(handle)
                if isinstance(value, dict):
                    destination.append(value)
        for path in sorted(glob.glob(os.path.join(base, "*.json"))):
            with open(path, encoding="utf-8") as handle:
                value = json.load(handle)
            if isinstance(value, dict):
                quests.append(value)
    if not categories and not subcategories and not quests:
        raise FileNotFoundError(f"no Boundless quest JSON found under {quests_root}")
    return build_boundless_graph(categories, subcategories, quests)


def export_boundless(pack=None, output=None, root=None):
    """Export a generated Boundless questpack as the agent graph."""
    pack = pack or config.pack()
    if root is None:
        from boundless import output_root
        root = output_root(pack)
    graph = load_boundless_graph(root)
    destination = output or pack.state_path("quest_graph.json")
    os.makedirs(os.path.dirname(os.path.abspath(destination)), exist_ok=True)
    with open(destination, "w", encoding="utf-8") as handle:
        json.dump(graph, handle, ensure_ascii=False, indent=2, sort_keys=True)
        handle.write("\n")
    print(f"wrote {len(graph['nodes'])} nodes and {len(graph['edges'])} edges")
    print(f"  {destination}")
    return graph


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


def main(args, output_format="ftb"):
    output = None
    if "--output" in args:
        index = args.index("--output")
        if index + 1 >= len(args):
            raise SystemExit("--output requires a path")
        output = args[index + 1]
    if output_format == "boundless":
        export_boundless(output=output)
    else:
        export(output=output)
