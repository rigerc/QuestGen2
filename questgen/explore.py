"""Chapters for the places a pack adds: dimensions to reach, biomes to find.

`dimensions` is one quest per dimension the server registered, in the order a
player meets them - overworld, nether, end, then everything a mod added.
`biomes` is the long one: every biome a chunk generator can actually place,
grouped by dimension and then by what kind of place it is, three to a quest.

Both are paged. A worldgen pack has hundreds of biomes, and a chapter that
long is a scroll bar rather than a chapter, so each page is a chapter of its
own and the next one opens only when the last is finished - see pages.py.

Biomes nothing can place are left out. Mods ship them - a leftover, or one
behind a config the pack turned off - and a quest asking a player to stand in
a biome that does not generate is a quest that cannot be completed.

Run with --write to create the files. Without it, prints the plan.
"""
import snbt, phrasing, generate, themes, config, worlds, pages
import names as itemnames
import glob, os, collections, sys

BIOME_FILES = "biomes"
DIMENSION_FILES = "dimensions"

DIMENSION_ICON = "minecraft:compass"
BIOME_ICON = "minecraft:filled_map"
QUEST_ICON = "minecraft:map"

# Icons for the dimensions everyone has, so the three that matter most are not
# all the same compass.
DIM_ICONS = {
    "minecraft:overworld": "minecraft:grass_block",
    "minecraft:the_nether": "minecraft:netherrack",
    "minecraft:the_end": "minecraft:end_stone",
}

BIOME_INTRO = [
    "The pack does not stop at the biomes Minecraft ships with. This is the "
    "rest of them - go and stand in each one.",
    "Somewhere to go, sorted by where it is. Bring a map and something to "
    "sleep in.",
    "Every biome the world can actually generate, which is not the same list "
    "as every biome installed.",
]

DIMENSION_INTRO = [
    "Every world the pack can send you to, in roughly the order you will "
    "manage it.",
    "The dimensions, from the one you woke up in to the ones that took a "
    "portal and a plan.",
]

BIOME_LINES = [
    "Find {list}.",
    "{list} - stand in each of them.",
    "Somewhere {temp}: {list}.",
    "Travel until you have seen {list}.",
]


def _pick(lines, seed, **kw):
    return lines[phrasing._h(seed, len(lines))].format(**kw)


def pretty_place(rid):
    """`biomesoplenty:redwood_forest` -> `Redwood Forest`."""
    return itemnames.pretty(rid)


def biome_task(bid, seed, taken):
    t = collections.OrderedDict()
    t["id"] = generate.hexid(seed, taken)
    t["biome"] = bid
    t["type"] = "biome"
    return t


def dimension_task(did, seed, taken):
    t = collections.OrderedDict()
    t["id"] = generate.hexid(seed, taken)
    t["dimension"] = did
    t["type"] = "dimension"
    return t


def rewards_for(seed, depth, taken, generous=False):
    xp = min(30 + depth * 20, 400) if generous else min(20 + depth * 15, 300)
    out = [collections.OrderedDict(
        [("id", generate.hexid(seed + "|rx", taken)), ("type", "xp"), ("xp", xp)])]
    if generous or depth % 3 == 2:
        item, count = generate.LOOT[min(depth + (2 if generous else 0),
                                        len(generate.LOOT) - 1)]
        r = collections.OrderedDict(
            [("id", generate.hexid(seed + "|ri", taken)), ("item", item)])
        if count > 1:
            r["count"] = count
        r["type"] = "item"
        out.append(r)
    return out


def plan_biomes():
    """Biomes grouped into quest-sized runs: by dimension, then by family.

    The order out of here is the order they appear in the book, so it is the
    order of the whole chapter: the overworld first, and inside it forests
    before mountains before oceans, rather than whatever order the registry
    happened to hand over.
    """
    table = worlds.biomes()
    bydim = collections.defaultdict(lambda: collections.defaultdict(list))
    unplaced = []
    for bid, rec in sorted(table.items()):
        if not worlds.placed(bid, rec):
            unplaced.append(bid)
            continue
        dim = worlds.dimension_of(bid, rec) or "minecraft:overworld"
        bydim[dim][worlds.family(bid, rec)].append((bid, rec))

    groups = []
    dim_order = [d for d, _ in worlds.ordered_dimensions()]
    for dim in dim_order + [d for d in sorted(bydim) if d not in dim_order]:
        fams = bydim.get(dim)
        if not fams:
            continue
        for label, _ in worlds.FAMILIES + [("Elsewhere", ())]:
            entries = fams.get(label)
            if not entries:
                continue
            for i in range(0, len(entries), 3):
                groups.append((dim, label, entries[i:i + 3]))
    return groups, unplaced


def biome_quest(grp, seed, k, pack, taken):
    placenames = [pretty_place(b) for b, _ in grp]
    warm = worlds.temperature_word(grp[0][1])
    q = collections.OrderedDict()
    q["description"] = phrasing.wrap(phrasing.escape_amp(
        _pick(BIOME_LINES, seed, list=phrasing.listing(placenames), temp=warm)))
    q["dependencies"] = []               # filled in by pages.wire
    q["icon"] = QUEST_ICON
    q["id"] = generate.hexid(seed + "|q", taken)
    q["rewards"] = rewards_for(seed, k // pages.cols(pack) + 1, taken)
    q["tasks"] = [biome_task(b, f"{seed}|t{b}", taken) for b, _ in grp]
    # Biomes in a quest share a family, so their names usually share words -
    # "Redwood Forest" and "Fir Forest" title as "Forests". The family label
    # is not used here: it groups and orders them, and a title taken from the
    # biomes themselves says more than the bucket they fell into.
    q["title"] = phrasing.escape_amp(
        phrasing.title_for(placenames) if len(grp) > 1 else placenames[0])
    x, y = pages.position(k, pack)
    q["x"] = snbt.Num(x, "d")
    q["y"] = snbt.Num(y, "d")
    return q


def dimension_quest(did, rec, seed, k, pack, taken):
    name = pretty_place(did)
    notes = worlds.travel_note(rec)
    text = f"{name} is {worlds.dimension_word(rec)}."
    if notes:
        text += " Worth knowing before you go: " + phrasing.listing(notes) + "."
    q = collections.OrderedDict()
    q["description"] = phrasing.wrap(phrasing.escape_amp(text))
    q["dependencies"] = []               # filled in by pages.wire
    q["icon"] = DIM_ICONS.get(did, DIMENSION_ICON)
    q["id"] = generate.hexid(seed + "|q", taken)
    q["rewards"] = rewards_for(seed, k // pages.cols(pack) + 1, taken,
                               generous=True)
    q["shape"] = "diamond"
    q["tasks"] = [dimension_task(did, seed + "|t", taken)]
    q["title"] = "§b" + phrasing.escape_amp(name)
    x, y = pages.position(k, pack)
    q["x"] = snbt.Num(x, "d")
    q["y"] = snbt.Num(y, "d")
    return q


def intro_quest(title, blurb, icon, seed, taken, opens_after):
    """The quest at the top of a page.

    On page two and later `opens_after` is the previous page's row ends, so
    the chapter does not open until that one is finished.
    """
    q = collections.OrderedDict()
    q["description"] = phrasing.wrap(phrasing.escape_amp(blurb))
    if opens_after:
        q["dependencies"] = list(opens_after)
    q["icon"] = icon
    q["id"] = generate.hexid(seed + "|intro", taken)
    q["shape"] = "gear"
    q["size"] = snbt.Num(1.5, "d")
    q["rewards"] = [collections.OrderedDict(
        [("id", generate.hexid(seed + "|introrx", taken)),
         ("type", "xp"), ("xp", 50)])]
    q["tasks"] = [collections.OrderedDict(
        [("id", generate.hexid(seed + "|introt", taken)),
         ("title", phrasing.escape_amp("Set out: " + title)),
         ("type", "checkmark")])]
    q["title"] = "§6" + phrasing.escape_amp(title)
    q["x"] = snbt.Num(0.0, "d")
    q["y"] = snbt.Num(0.0, "d")
    return q


def build_pages(pack, kind, entries, taken, gid, items, all_pages):
    """One chapter per page, each depending on the page before it."""
    base = BIOME_FILES if kind == "biome" else DIMENSION_FILES
    label = "Biomes" if kind == "biome" else "Dimensions"
    icon = BIOME_ICON if kind == "biome" else DIMENSION_ICON
    if icon not in items:
        icon = "minecraft:book"

    chunks = pages.paginate(entries, pages.capacity(pack))
    total = len(chunks)
    if not all_pages:
        chunks = chunks[:1]

    made, opens_after = [], None
    for n, chunk in enumerate(chunks, 1):
        fn = pages.filename_for(base, n, total)
        title = pages.title_for(label, n, total)
        seedbase = f"{kind}|{n}"

        quests = []
        for k, entry in enumerate(chunk):
            if kind == "biome":
                _dim, _fam, grp = entry
                quests.append(biome_quest(grp, f"{seedbase}|{grp[0][0]}",
                                          k, pack, taken))
            else:
                did, rec = entry
                quests.append(dimension_quest(did, rec, f"{seedbase}|{did}",
                                              k, pack, taken))

        blurb = _pick(BIOME_INTRO if kind == "biome" else DIMENSION_INTRO,
                      seedbase)
        if n > 1:
            blurb = (f"{label} continued. The page before this one is "
                     f"finished; here is the rest.")
        intro = intro_quest(title, blurb, icon, seedbase, taken, opens_after)
        pages.wire(quests, intro["id"], pack)
        opens_after = pages.leaves(quests, pack)

        c = collections.OrderedDict()
        c["default_hide_dependency_lines"] = False
        c["default_quest_shape"] = ""
        c["filename"] = fn
        c["group"] = gid
        c["icon"] = icon
        c["id"] = generate.hexid("chapter|" + fn, taken)
        c["images"] = []
        c["order_index"] = 0
        c["quest_links"] = []
        c["quests"] = [intro] + quests
        c["title"] = phrasing.escape_amp(title)
        made.append(c)
    return made, total


def owned(stem):
    for base in (BIOME_FILES, DIMENSION_FILES):
        if stem == base or stem.startswith(base + "_"):
            return True
    return False


def main(write=False, all_pages=False):
    pack = config.pack()
    CH = pack.chapters

    biome_table, dim_table = worlds.biomes(), worlds.dimensions()
    if not biome_table and not dim_table:
        where = worlds.biome_dump_path() or worlds.dimension_dump_path()
        if where:
            sys.exit(f"{where} is empty.\n"
                     f"    See the '[quest dump]' lines in "
                     f"{os.path.join(pack.root, 'logs', 'kubejs', 'server.log')}")
        sys.exit(f"no biome or dimension dump for {pack.slug} - biomes are a\n"
                 f"    datapack registry, so there is nothing in the jars to "
                 f"fall back to.\n"
                 f"        python3 questgen.py dump\n"
                 f"        (load a single-player world, then)\n"
                 f"        python3 questgen.py dump --collect")

    # Which dimension a biome is in comes out of the same walk that lists the
    # dimensions, so a dump with none in it has no biome anything can place
    # either, and both chapters would come out empty. Say so and change
    # nothing, rather than writing two empty chapters or deleting the ones
    # already there.
    if biome_table and not dim_table:
        print(f"{worlds.dimension_dump_path()} has no dimensions in it, so no "
              f"biome has\n  one either and there is nothing to build. See the "
              f"'[quest dump]' lines in\n"
              f"  {os.path.join(pack.root, 'logs', 'kubejs', 'server.log')}, "
              f"then re-run `questgen.py dump`\n"
              f"  and collect it again.")
        return

    items, live = generate.load_registry()

    ours, taken = set(), set()
    for f in sorted(glob.glob(CH + "*.snbt")):
        stem = os.path.basename(f)[:-5]
        c = snbt.loads(open(f, encoding="utf-8").read())
        if owned(stem):
            ours.add(stem)
            continue
        taken.add(c.get("id"))
        for q in c["quests"]:
            taken.add(q["id"])
            for t in q.get("tasks", []):
                taken.add(t["id"])
            for r in q.get("rewards", []):
                taken.add(r["id"])
    taken.discard(None)

    if os.path.exists(pack.groups_file):
        with open(pack.groups_file, encoding="utf-8") as f:
            groups = snbt.loads(f.read())
    else:
        groups = collections.OrderedDict([("chapter_groups", [])])
    gid = themes.ensure(groups, themes.KEYS,
                        lambda seed: generate.hexid(seed, taken))["exploration"]

    dim_entries = worlds.ordered_dimensions()
    biome_groups, unplaced = plan_biomes()

    made, dim_total = build_pages(pack, "dimension", dim_entries, taken, gid,
                                  items, all_pages)
    biome_made, biome_total = build_pages(pack, "biome", biome_groups, taken,
                                          gid, items, all_pages)
    made += biome_made

    base = 0
    for f in sorted(glob.glob(CH + "*.snbt")):
        c = snbt.loads(open(f, encoding="utf-8").read())
        if c.get("group") == gid and not owned(os.path.basename(f)[:-5]):
            base = max(base, int(c.get("order_index") or 0) + 1)
    for i, c in enumerate(made):
        c["order_index"] = base + i

    if write:
        os.makedirs(CH, exist_ok=True)
        for c in made:
            with open(CH + c["filename"] + ".snbt", "w", encoding="utf-8") as f:
                f.write(snbt.dumps(c) + "\n")
        for stem in sorted(ours - {c["filename"] for c in made}):
            os.remove(CH + stem + ".snbt")
            print(f"removed superseded {stem}.snbt")
        with open(pack.groups_file, "w", encoding="utf-8") as f:
            f.write(snbt.dumps(groups) + "\n")

    # --- report -----------------------------------------------------------

    per = pages.capacity(pack)
    print(f"dimensions: {len(dim_table)}   biomes: {len(biome_table)}   "
          f"placed: {len(biome_table) - len(unplaced)}   "
          f"page holds {per} ({pages.cols(pack)} x {pages.rows(pack)})")
    print(f"biome quests: {len(biome_groups)} groups over {biome_total} pages   "
          f"dimension quests: {len(dim_entries)} over {dim_total} pages")
    if not all_pages and (biome_total > 1 or dim_total > 1):
        print("  (first page only - pass --all for every page)")
    for c in made:
        print(f"  {c['filename']:20s} {len(c['quests']):4d} quests  {c['title']}")
    if unplaced:
        print(f"skipped {len(unplaced)} biomes no generator places, e.g. "
              f"{', '.join(unplaced[:4])}")
    print(f"registry source: {'LIVE DUMP' if live else 'static index'}")
    if not write:
        print("\ndry run - pass --write to create the files")


if __name__ == "__main__":
    main(write="--write" in sys.argv, all_pages="--all" in sys.argv)
