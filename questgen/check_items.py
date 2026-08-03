"""Flag quest items that are not registered, and titles that are not names.

Evidence comes from names.py, which wants more than a lang entry before it
believes an id: a model, a recipe, a tag, a loot drop or an advancement.
That is what separates thermal:flux_pump and
betterarcheology:growth_totem_tooltip - both of which ship a lang key and
neither of which is an item - from the real thing.

Once kubejs/exported/items.json exists this checks against the live registry
instead, which needs no inference at all.
"""
import snbt, names, config
import glob, os, json, collections, re

CH = config.pack().chapters

DUMP = names.dump_path()
if DUMP:
    dump = json.load(open(DUMP, encoding="utf-8"))
    known = set(dump if isinstance(dump, list) else dump) | names.runtime_items()
    live = True
else:
    known = names.real_set()
    live = False

used = collections.Counter()
where = collections.defaultdict(list)
asked = set()          # items a task requires, as opposed to icons and rewards
titles = []
for f in sorted(glob.glob(CH + "*.snbt")):
    ch = os.path.basename(f)[:-5]
    c = snbt.loads(open(f, encoding="utf-8").read())
    if re.fullmatch(r"[a-z0-9_]+", re.sub(r"§.", "", c.get("title", ""))):
        titles.append((ch, "chapter", c["title"]))
    for q in c["quests"]:
        t = q.get("title", "")
        if "%" in t or len(t) > 56 or re.fullmatch(r"[a-z0-9_]+", t or "X"):
            titles.append((ch, "quest", t))
        spots = [("icon", q.get("icon"))]
        spots += [("task", x.get("item")) for x in q.get("tasks", [])]
        spots += [("reward", x.get("item")) for x in q.get("rewards", [])]
        for kind, it in spots:
            if not isinstance(it, str) or ":" not in it:
                continue
            used[it] += 1
            where[it].append((ch, kind, q.get("title", "")))
            if kind == "task":
                asked.add(it)

ns_present = {x.split(":")[0] for x in known}
missing_ns = collections.defaultdict(list)
missing_item = []
for it in used:
    if it.split(":")[0] not in ns_present:
        missing_ns[it.split(":")[0]].append(it)
    elif it not in known:
        missing_item.append(it)

print(f"source: {'LIVE REGISTRY DUMP' if live else 'jar evidence index'}")
print(f"distinct item ids referenced by quests: {len(used)}")
print()
print(f"A. MOD NOT INSTALLED ({sum(len(v) for v in missing_ns.values())} ids)")
for ns, items in sorted(missing_ns.items(), key=lambda kv: -len(kv[1])):
    print(f"  {ns:30s} {len(items)} ids")
    for i in sorted(items)[:6]:
        ch, kind, title = where[i][0]
        print(f"       {i:48s} {ch}/{kind}  {title[:30]}")
print()
print(f"B. ID HAS NO EVIDENCE OF BEING REGISTERED ({len(missing_item)})")
bych = collections.defaultdict(list)
for i in missing_item:
    for ch, kind, title in where[i]:
        bych[ch].append((i, kind, title))
for ch in sorted(bych, key=lambda c: -len(bych[c]))[:40]:
    print(f"  --- {ch} ({len(bych[ch])}) ---")
    for i, kind, title in sorted(bych[ch])[:8]:
        print(f"       {i:48s} {kind:7s} {title[:30]}")
print()
# Registered, and still impossible: an example item, a debug tool, an icon a
# mod keeps for JEI to draw. Only tasks are counted - a reward hands the item
# over, so an unobtainable one there is the point rather than a fault.
unobtainable = sorted(i for i in asked if i in known and not names.obtainable(i))
print(f"C. QUEST ASKS FOR AN ITEM NO PLAYER CAN GET ({len(unobtainable)})")
for i in unobtainable[:40]:
    ch, kind, title = where[i][0]
    print(f"       {i:48s} {ch}/{kind}  {title[:30]}")
if unobtainable:
    print("     `questgen.py repair --write` swaps these out; add ids of your "
          "own to\n     skip_items in pack.json")
print()
print(f"D. TITLES THAT ARE NOT NAMES ({len(titles)})")
for ch, kind, t in titles[:40]:
    print(f"  {ch:26s} {kind:8s} {t[:60]!r}")
if not missing_ns and not missing_item and not unobtainable and not titles:
    print("\nnothing flagged")
