"""Export QuestGen's generated FTB intermediate book as a Boundless questpack.

Boundless stores packs as data/<namespace>/quests/{categories,sub-category,*.json}
plus boundless/pack.json. This exporter targets that current editor-managed
questpack layout; it does not create legacy datapacks/resource packs.
"""
import collections
import json
import os
import re
import shutil
import tempfile

import snbt
import themes


def _plain(value):
    if not isinstance(value, str):
        return ""
    # Strip FTB's section-sign formatting while retaining the visible text.
    value = re.sub(r"§.", "", value)
    return value.replace("\\&", "&").strip()


def _slug(value, fallback="entry"):
    value = _plain(str(value or "")).lower()
    value = re.sub(r"[^a-z0-9]+", "-", value).strip("-")
    return value or fallback


def _number(value, default=1):
    if isinstance(value, snbt.Num):
        value = value.v
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return default


def _identifier(value):
    if isinstance(value, dict):
        value = value.get("id", value.get("item", value.get("entity", "")))
    if not isinstance(value, str):
        return ""
    return value.strip()


def _target(task):
    """Translate one FTB task into Boundless' current completion target."""
    kind = str(task.get("type", "")).lower()
    count = max(1, _number(task.get("count", 1)))
    fields = {
        "item": ("collect", "item"),
        "kill": ("kill", "entity"),
        "entity": ("kill", "entity"),
        "biome": ("biome", "biome"),
        "dimension": ("dimension", "dimension"),
        "advancement": ("advancement", "advancement"),
        "effect": ("effect", "effect"),
        "observe": ("observe", "observe"),
    }
    if kind == "checkmark":
        return {"check": _plain(task.get("title") or "Complete this step")}
    if kind == "xp":
        amount = max(1, _number(task.get("xp", task.get("count", 1))))
        return {"xp": "points", "count": amount}
    if kind == "levelup_level":
        return {"levelup_level": _number(task.get("level", task.get("count", 1)))}
    mapping = fields.get(kind)
    if not mapping:
        return None
    target_key, source_key = mapping
    identifier = _identifier(task.get(source_key))
    if not identifier:
        return None
    target = {target_key: identifier}
    if target_key in ("collect", "kill"):
        target["count"] = count
    return target


def _reward(rewards):
    out = {}
    items, commands, functions, loot_tables, advancements = [], [], [], [], []
    exp_type, exp_amount = "", 0
    for reward in rewards or []:
        if not isinstance(reward, dict):
            continue
        kind = str(reward.get("type", "")).lower()
        if kind == "item":
            item = _identifier(reward.get("item"))
            if item:
                items.append({"item": item, "count": max(1, _number(reward.get("count", 1)))})
        elif kind == "xp":
            exp_type = "points"
            exp_amount += max(0, _number(reward.get("xp", reward.get("count", 0)), 0))
        elif kind == "command":
            command = reward.get("command")
            if isinstance(command, str) and command.strip():
                commands.append(command.strip())
        elif kind == "function":
            function = reward.get("function")
            if isinstance(function, str) and function.strip():
                functions.append(function.strip())
        elif kind in ("loot_table", "loot"):
            loot = reward.get("loot_table", reward.get("lootTable"))
            if isinstance(loot, str) and loot.strip():
                loot_tables.append(loot.strip())
        elif kind == "advancement":
            advancement = reward.get("advancement")
            if isinstance(advancement, str) and advancement.strip():
                advancements.append(advancement.strip())
    if items:
        out["items"] = items
    if commands:
        out["commands"] = commands
    if functions:
        out["functions"] = functions
    if loot_tables:
        out["lootTables"] = loot_tables
    if advancements:
        out["advancements"] = advancements
    if exp_type and exp_amount:
        out["exp"] = exp_type
        out["count"] = exp_amount
    return out


def _load_chapters(pack):
    chapters = []
    for filename in sorted(os.listdir(pack.chapters)) if os.path.isdir(pack.chapters) else []:
        if not filename.endswith(".snbt"):
            continue
        path = os.path.join(pack.chapters, filename)
        try:
            with open(path, encoding="utf-8") as handle:
                chapter = snbt.loads(handle.read())
        except (OSError, ValueError, AssertionError, IndexError) as exc:
            raise ValueError(f"cannot read FTB chapter {path}: {exc}") from exc
        if isinstance(chapter, dict) and isinstance(chapter.get("quests"), list):
            chapters.append((filename[:-5], chapter))
    return chapters


def _group_titles(pack):
    titles, order = {}, {}
    if not os.path.exists(pack.groups_file):
        return titles, order
    try:
        with open(pack.groups_file, encoding="utf-8") as handle:
            doc = snbt.loads(handle.read())
    except (OSError, ValueError, AssertionError, IndexError):
        return titles, order
    for index, group in enumerate(doc.get("chapter_groups", [])):
        if not isinstance(group, dict):
            continue
        gid = str(group.get("id", ""))
        if gid:
            titles[gid] = themes.plain(group.get("title", "")) or "Quests"
            order[gid] = index
    return titles, order


def _chapter_group(chapter):
    value = chapter.get("group", "")
    return str(value) if value is not None else ""


def _build(pack):
    chapters = _load_chapters(pack)
    if not chapters:
        raise ValueError(
            "no FTB intermediate chapters were generated; run "
            "`questgen.py all --format boundless --write`"
        )
    group_titles, group_order = _group_titles(pack)
    groups = collections.OrderedDict()
    for filename, chapter in chapters:
        gid = _chapter_group(chapter)
        title = group_titles.get(gid, "Quests")
        if gid not in groups:
            groups[gid] = {"title": title, "chapters": []}
        groups[gid]["chapters"].append((filename, chapter))

    categories, subcategories, quests = [], [], []
    category_ids, sub_ids = {}, set()
    unsupported = collections.Counter()
    all_quest_ids = {
        str(q.get("id", ""))
        for _, chapter in chapters
        for q in chapter.get("quests", [])
        if isinstance(q, dict) and q.get("id") is not None
    }

    for group_index, (gid, group) in enumerate(
            sorted(groups.items(), key=lambda pair: (group_order.get(pair[0], 999999), pair[1]["title"].lower()))):
        base = _slug(group["title"], "quests")
        category_id = base
        suffix = 2
        while category_id in category_ids.values():
            category_id = f"{base}-{suffix}"
            suffix += 1
        category_ids[gid] = category_id
        first_chapter = group["chapters"][0][1]
        categories.append({
            "id": category_id,
            "name": group["title"],
            "icon": _identifier(first_chapter.get("icon")) or "minecraft:book",
            "order": group_index,
            "auto_complete": False,
            "layout": "list",
        })

        for chapter_index, (filename, chapter) in enumerate(
                sorted(group["chapters"], key=lambda pair: (
                    _number(pair[1].get("order_index", 999999), 999999),
                    _plain(pair[1].get("title", pair[0])).lower(),
                    pair[0].lower()))):
            chapter_title = _plain(chapter.get("title", filename)) or filename
            sub_base = _slug(filename, "chapter")
            sub_id = sub_base
            suffix = 2
            while sub_id in sub_ids:
                sub_id = f"{sub_base}-{suffix}"
                suffix += 1
            sub_ids.add(sub_id)
            chapter_icon = _identifier(chapter.get("icon")) or "minecraft:book"
            subcategories.append({
                "id": sub_id,
                "category": category_id,
                "name": chapter_title,
                "icon": chapter_icon,
                "order": chapter_index,
                "default_open": chapter_index == 0,
            })

            for quest_index, quest in enumerate(chapter.get("quests", [])):
                if not isinstance(quest, dict):
                    continue
                qid = str(quest.get("id", "")).strip()
                if not qid:
                    qid = f"{sub_id}-{quest_index + 1:04d}"
                title = _plain(quest.get("title", qid)) or qid
                icon = _identifier(quest.get("icon")) or chapter_icon
                description = quest.get("description", "")
                if isinstance(description, list):
                    description = "\n".join(str(line) for line in description)
                elif not isinstance(description, str):
                    description = str(description or "")
                description = description.replace("\\&", "&")
                entry = {
                    "id": qid,
                    "name": title,
                    "icon": icon,
                    "description": description,
                    "category": category_id,
                    "sub-category": sub_id,
                    "optional": bool(quest.get("optional", False)),
                    "repeatable": bool(quest.get("repeatable", False)),
                    "auto_complete": bool(quest.get("auto_complete", False)),
                    "hiddenUnderDependency": bool(quest.get("hide", False)),
                    "lock_after_dependency": bool(quest.get("lock_after_dependency", False)),
                }
                dependencies = quest.get("dependencies", [])
                if isinstance(dependencies, str):
                    dependencies = [dependencies]
                if isinstance(dependencies, list):
                    valid = [str(dep) for dep in dependencies
                             if str(dep).strip() and str(dep) in all_quest_ids]
                    if valid:
                        entry["dependencies"] = valid

                targets = []
                for task in quest.get("tasks", []):
                    if not isinstance(task, dict):
                        continue
                    converted = _target(task)
                    if converted:
                        targets.append(converted)
                    else:
                        unsupported[str(task.get("type", "unknown"))] += 1
                if targets:
                    entry["completion"] = {"complete": targets}
                incompatible = quest.get("incompatible_dependencies", [])
                if isinstance(incompatible, str):
                    incompatible = [incompatible]
                if isinstance(incompatible, list):
                    incompatible = [str(dep) for dep in incompatible if str(dep).strip() and str(dep) in all_quest_ids]
                    if incompatible:
                        entry["incompatible_dependencies"] = incompatible
                reward = _reward(quest.get("rewards", []))
                if reward:
                    entry["reward"] = reward
                quests.append((sub_id, quest_index, entry))
    return categories, subcategories, quests, unsupported


def output_root(pack):
    name = f"questgen2-{_slug(pack.slug, 'pack')}"
    return os.path.join(pack.root, "config", "boundless", "questpacks", name)


def export(pack, write=False):
    """Convert the current FTB chapter directory to a Boundless questpack."""
    categories, subcategories, quests, unsupported = _build(pack)
    target = output_root(pack)
    pack_name = os.path.basename(target)
    description = f"Generated by QuestGen2 for {pack.slug}. Regenerate with QuestGen2."
    files = {}

    for category in categories:
        files[f"data/{_slug(pack.slug, 'questgen2')}/quests/categories/{category['id']}.json"] = category
    for sub in subcategories:
        files[f"data/{_slug(pack.slug, 'questgen2')}/quests/sub-category/{sub['id']}.json"] = sub
    for sub_id, index, quest in quests:
        stem = f"{sub_id}-{index:05d}-{_slug(quest['name'], 'quest')}-{_slug(quest['id'], 'id')}"
        files[f"data/{_slug(pack.slug, 'questgen2')}/quests/{stem}.json"] = quest

    metadata = {
        "pack": {"pack_format": 0, "description": description},
        "boundless": {"enabled": True},
    }
    if not write:
        print(f"Boundless questpack: {target}")
        print(f"  categories: {len(categories)}")
        print(f"  subcategories: {len(subcategories)}")
        print(f"  quests: {len(quests)}")
        if unsupported:
            print("  unsupported FTB task types: " + ", ".join(
                f"{kind} ({count})" for kind, count in sorted(unsupported.items())))
        print("dry run - pass --write to create or replace this QuestGen2-managed pack")
        return target

    parent = os.path.dirname(target)
    os.makedirs(parent, exist_ok=True)
    stage = tempfile.mkdtemp(prefix=f".{pack_name}.", dir=parent)
    try:
        for relative, value in files.items():
            path = os.path.join(stage, *relative.split("/"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(value, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
        meta_path = os.path.join(stage, "boundless", "pack.json")
        os.makedirs(os.path.dirname(meta_path), exist_ok=True)
        with open(meta_path, "w", encoding="utf-8") as handle:
            json.dump(metadata, handle, ensure_ascii=False, indent=2)
            handle.write("\n")

        backup = None
        if os.path.exists(target):
            old_meta = os.path.join(target, "boundless", "pack.json")
            try:
                with open(old_meta, encoding="utf-8") as handle:
                    old = json.load(handle)
                old_description = old.get("pack", {}).get("description", "")
            except (OSError, ValueError, AttributeError):
                old_description = ""
            if not str(old_description).startswith("Generated by QuestGen2 "):
                raise FileExistsError(
                    f"refusing to overwrite an unmanaged Boundless questpack: {target}"
                )
            backup = tempfile.mkdtemp(prefix=f".{pack_name}.backup-", dir=parent)
            os.rmdir(backup)
            os.replace(target, backup)
        try:
            os.replace(stage, target)
        except OSError:
            if backup and os.path.exists(backup) and not os.path.exists(target):
                os.replace(backup, target)
            raise
        if backup and os.path.exists(backup):
            shutil.rmtree(backup)
    finally:
        if os.path.isdir(stage):
            shutil.rmtree(stage, ignore_errors=True)

    print(f"wrote Boundless questpack: {target}")
    print(f"  categories: {len(categories)}")
    print(f"  subcategories: {len(subcategories)}")
    print(f"  quests: {len(quests)}")
    if unsupported:
        print("  WARNING - unsupported FTB task types were omitted: " + ", ".join(
            f"{kind} ({count})" for kind, count in sorted(unsupported.items())))
    return target
