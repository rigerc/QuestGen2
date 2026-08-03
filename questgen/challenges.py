"""Two chapters built from the mob dump: kill quotas, and bosses.

`challenges` asks for numbers - thirty of this, sixteen of that - drawn from
the hostile mobs the pack actually registers, ordered so the easy ones come
first. `bosses` asks for one of each thing the pack considers a boss.

Neither can be built from the jars. Whether a mob is a boss is a question
about its health, and health is a runtime attribute; see mobs.py. Without a
collected entity dump this stage says so and stops rather than shipping a
chapter of guesses.

Both chapters are regenerated in place on every run: they own their filenames,
so re-running after a new mod is installed rewrites them rather than stacking
a second copy alongside. Hand edits to either file will not survive that -
everything else in the book is left alone.

Run with --write to create the files. Without it, prints the plan.
"""
import snbt, phrasing, generate, themes, config, mobs, pages
import names as itemnames
import glob, os, collections, sys

# The chapters this stage owns. Anything matching is rewritten, and its ids
# are freed before generation so a re-run reproduces them exactly.
CHALLENGE_FILES = "challenges"
BOSS_FILES = "bosses"

# Icons for a mob with no spawn egg, and for the chapters themselves.
FALLBACK_ICON = "minecraft:iron_sword"
CHALLENGE_ICON = "minecraft:diamond_sword"
BOSS_ICON = "minecraft:nether_star"

MOBS_PER_QUEST = 3

QUOTA_INTRO = [
    "Everything in this chapter wants you dead. The chapter is about "
    "reversing that, at scale.",
    "A tally of the pack's hostile mobs, easiest first. Bring something "
    "with reach.",
    "The pack installs more things that bite than anyone reads the changelog "
    "for. Here they are, counted.",
]

BOSS_INTRO = [
    "One of each. The pack's bosses, in rough order of how much they can "
    "take before they stop.",
    "Everything here has a health bar worth the name. Prepare properly - "
    "these are not fights you walk into.",
    "The end of somebody's mod, once per entry. Bring the best gear the "
    "chapter above earned you.",
]

QUOTA_LINES = [
    "{list} - {n} of them, however you find them.",
    "Hunt down {n}: {list}.",
    "{n} kills, spread across {list}.",
    "Thin them out. {n} of {list}.",
]

BOSS_LINES = [
    "{name} has {hp} health and hits for {dmg}. Kill it.",
    "{hp} health, {dmg} damage a swing. {name} is not a fight to improvise.",
    "Put {name} down. {hp} health, and it does not fight fair.",
]

BOSS_LINES_NODMG = [
    "{name} carries {hp} health. Kill it.",
    "{hp} health of {name}. End it.",
]


def _pick(lines, seed, **kw):
    return lines[phrasing._h(seed, len(lines))].format(**kw)


def mob_name(eid, rec):
    """The mob's display name, falling back to something readable."""
    n = rec.get("name") or ""
    if n and not n.startswith("entity."):
        return n
    return itemnames.pretty(eid)


def kill_task(eid, count, seed, taken):
    t = collections.OrderedDict()
    t["id"] = generate.hexid(seed, taken)
    t["entity"] = eid
    t["type"] = "kill"
    t["value"] = snbt.Num(count, "L")
    return t


def rewards_for(seed, depth, taken, generous=False):
    """XP always, loot on the deeper rows - richer for a boss."""
    xp = min(40 + depth * 25, 500) if generous else min(20 + depth * 15, 300)
    out = [collections.OrderedDict(
        [("id", generate.hexid(seed + "|rx", taken)), ("type", "xp"), ("xp", xp)])]
    if generous or depth % 3 == 2:
        item, count = generate.LOOT[min(depth + (3 if generous else 0),
                                        len(generate.LOOT) - 1)]
        r = collections.OrderedDict(
            [("id", generate.hexid(seed + "|ri", taken)), ("item", item)])
        if count > 1:
            r["count"] = count
        r["type"] = "item"
        out.append(r)
    return out


def icon_for(eid, items):
    return mobs.spawn_egg(eid, items) or FALLBACK_ICON


def spread(byns):
    """One mod at a time, round robin, so a chapter is not all one mod.

    A pack with three mob mods and one that adds ninety hostiles would
    otherwise produce a chapter that is ninety per cent that one mod. Taking
    turns keeps the first chapter representative of what is installed.
    """
    queues = [list(v) for _, v in sorted(byns.items())]
    out = []
    while any(queues):
        for q in queues:
            if q:
                out.append(q.pop(0))
    return out


def plan_quota_quests(pool, items, per_chapter):
    """Group fodder into quests of up to MOBS_PER_QUEST, easiest first.

    Mobs are grouped by mod first so a quest reads as one idea - three things
    from the same mod, usually the same family - and the groups are then
    ordered by health so the chapter ramps.
    """
    byns = collections.defaultdict(list)
    for eid, rec in sorted(pool.items(), key=lambda kv: (kv[1]["health"], kv[0])):
        byns[eid.split(":")[0]].append((eid, rec))

    groups = []
    for ns, entries in byns.items():
        for i in range(0, len(entries), MOBS_PER_QUEST):
            groups.append((ns, entries[i:i + MOBS_PER_QUEST]))

    bymod = collections.defaultdict(list)
    for ns, grp in groups:
        bymod[ns].append(grp)
    for ns in bymod:
        bymod[ns].sort(key=lambda g: min(r["health"] for _, r in g))
    return spread(bymod)


def quota_quest(grp, seed, k, pack, taken, items):
    mobnames = [mob_name(e, r) for e, r in grp]
    # One quota for the whole quest, set by the toughest thing in it - three
    # tasks asking for three different counts reads as an accident.
    n = min(mobs.quota(r) for _, r in grp)
    q = collections.OrderedDict()
    q["description"] = phrasing.wrap(phrasing.escape_amp(
        _pick(QUOTA_LINES, seed, n=n, list=phrasing.listing(mobnames))))
    q["dependencies"] = []            # filled in by pages.wire
    q["icon"] = icon_for(grp[0][0], items)
    q["id"] = generate.hexid(seed + "|q", taken)
    q["rewards"] = rewards_for(seed, k // pages.cols(pack) + 1, taken)
    q["tasks"] = [kill_task(e, n, f"{seed}|t{e}", taken) for e, _ in grp]
    q["title"] = phrasing.escape_amp(phrasing.title_for(mobnames))
    x, y = pages.position(k, pack)
    q["x"] = snbt.Num(x, "d")
    q["y"] = snbt.Num(y, "d")
    return q


def boss_quest(eid, rec, seed, k, pack, taken, items):
    name = mob_name(eid, rec)
    hp, dmg = int(rec["health"]), int(rec["damage"])
    lines = BOSS_LINES if dmg else BOSS_LINES_NODMG
    q = collections.OrderedDict()
    q["description"] = phrasing.wrap(phrasing.escape_amp(
        _pick(lines, seed, name=name, hp=hp, dmg=dmg)))
    q["dependencies"] = []            # filled in by pages.wire
    q["icon"] = icon_for(eid, items)
    q["id"] = generate.hexid(seed + "|q", taken)
    q["rewards"] = rewards_for(seed, k // pages.cols(pack) + 1, taken,
                               generous=True)
    q["shape"] = "hexagon"
    q["size"] = snbt.Num(1.25, "d")
    q["tasks"] = [kill_task(eid, mobs.boss_quota(rec), seed + "|t", taken)]
    q["title"] = "§c" + phrasing.escape_amp(name)
    x, y = pages.position(k, pack)
    q["x"] = snbt.Num(x, "d")
    q["y"] = snbt.Num(y, "d")
    return q


def build(pack, kind, entries, taken, items, gid, write_all):
    """One chapter per page, each opening when the one before it is done."""
    chunks = pages.paginate(entries, pages.capacity(pack))
    total = len(chunks)
    if not write_all:
        chunks = chunks[:1]
    made, opens_after = [], None
    for n, chunk in enumerate(chunks, 1):
        if not chunk:
            continue
        base = CHALLENGE_FILES if kind == "challenge" else BOSS_FILES
        fn = pages.filename_for(base, n, total)
        title = pages.title_for(
            "Challenges" if kind == "challenge" else "Bosses", n, total)
        seedbase = f"{kind}|{n}"

        quests = []
        for k, entry in enumerate(chunk):
            seed = f"{seedbase}|{k}"
            if kind == "challenge":
                quests.append(quota_quest(entry, seed, k, pack, taken, items))
            else:
                eid, rec = entry
                quests.append(boss_quest(eid, rec, f"{seedbase}|{eid}",
                                         k, pack, taken, items))

        icon = CHALLENGE_ICON if kind == "challenge" else BOSS_ICON
        if icon not in items:
            icon = quests[0]["icon"]
        blurb = _pick(QUOTA_INTRO if kind == "challenge" else BOSS_INTRO, seedbase)
        if n > 1:
            blurb = (f"{title} continued, and open because the page before "
                     f"it is finished.")
        intro = collections.OrderedDict()
        intro["description"] = phrasing.wrap(phrasing.escape_amp(blurb))
        if opens_after:
            intro["dependencies"] = list(opens_after)
        intro["icon"] = icon
        intro["id"] = generate.hexid(seedbase + "|intro", taken)
        intro["shape"] = "gear"
        intro["size"] = snbt.Num(1.5, "d")
        intro["rewards"] = [collections.OrderedDict(
            [("id", generate.hexid(seedbase + "|introrx", taken)),
             ("type", "xp"), ("xp", 50)])]
        intro["tasks"] = [collections.OrderedDict(
            [("id", generate.hexid(seedbase + "|introt", taken)),
             ("title", phrasing.escape_amp("Take up " + title)),
             ("type", "checkmark")])]
        intro["title"] = "§6" + phrasing.escape_amp(title)
        intro["x"] = snbt.Num(0.0, "d")
        intro["y"] = snbt.Num(0.0, "d")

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
    return made


def main(write=False, write_all=False):
    pack = config.pack()
    CH = pack.chapters

    table = mobs.load()
    if not table:
        where = mobs.dump_path()
        if where:
            sys.exit(f"{where} has no mobs in it.\n"
                     f"    See the '[quest dump]' lines in "
                     f"{os.path.join(pack.root, 'logs', 'kubejs', 'server.log')}")
        sys.exit(f"no entity dump for {pack.slug} - kill quotas cannot be\n"
                 f"    invented from the jars. Collect one first:\n"
                 f"        python3 questgen.py dump\n"
                 f"        (load a single-player world, then)\n"
                 f"        python3 questgen.py dump --collect")

    items, live = generate.load_registry()

    # Ids from every chapter except the two this stage owns. Freeing our own
    # keeps a re-run byte-identical instead of walking the ids forward.
    ours, taken = set(), set()
    for f in sorted(glob.glob(CH + "*.snbt")):
        stem = os.path.basename(f)[:-5]
        c = snbt.loads(open(f, encoding="utf-8").read())
        if stem == CHALLENGE_FILES or stem == BOSS_FILES or \
                stem.startswith(CHALLENGE_FILES + "_") or \
                stem.startswith(BOSS_FILES + "_"):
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
                        lambda seed: generate.hexid(seed, taken))["adventure"]

    boss_pool = mobs.bosses()
    fodder_pool = mobs.fodder()
    boss_entries = sorted(boss_pool.items(), key=lambda kv: (kv[1]["health"], kv[0]))
    quota_entries = plan_quota_quests(fodder_pool, items, pack["chapter_target"])

    made = build(pack, "challenge", quota_entries, taken, items, gid, write_all)
    made += build(pack, "boss", boss_entries, taken, items, gid, write_all)

    # New chapters go after whatever the adventure group already holds.
    base = 0
    for f in sorted(glob.glob(CH + "*.snbt")):
        c = snbt.loads(open(f, encoding="utf-8").read())
        if c.get("group") == gid and os.path.basename(f)[:-5] not in ours:
            base = max(base, int(c.get("order_index") or 0) + 1)
    for i, c in enumerate(made):
        c["order_index"] = base + i

    if write:
        os.makedirs(CH, exist_ok=True)
        for c in made:
            with open(CH + c["filename"] + ".snbt", "w", encoding="utf-8") as f:
                f.write(snbt.dumps(c) + "\n")
        # A run that splits differently from the last one - a new mob mod, or
        # --all after a capped run - would otherwise leave the previous
        # chapters behind for FTB to load alongside the new ones.
        for stem in sorted(ours - {c["filename"] for c in made}):
            os.remove(CH + stem + ".snbt")
            print(f"removed superseded {stem}.snbt")
        with open(pack.groups_file, "w", encoding="utf-8") as f:
            f.write(snbt.dumps(groups) + "\n")

    # --- report -----------------------------------------------------------

    print(f"mobs in the dump: {len(table)}   "
          f"bosses: {len(boss_pool)}   hostile fodder: {len(fodder_pool)}")
    covered_q = sum(len(c["quests"]) - 1 for c in made
                    if c["filename"].startswith(CHALLENGE_FILES))
    covered_b = sum(len(c["quests"]) - 1 for c in made
                    if c["filename"].startswith(BOSS_FILES))
    print(f"quota quests: {covered_q} of {len(quota_entries)} groups   "
          f"boss quests: {covered_b} of {len(boss_entries)}")
    if not write_all and (covered_q < len(quota_entries) or
                          covered_b < len(boss_entries)):
        print("  (one chapter each - pass --all for as many as it takes)")
    for c in made:
        print(f"  {c['filename']:20s} {len(c['quests']):4d} quests  "
              f"{c['title']}")
    top = mobs.namespace_counts(boss_pool).most_common(6)
    if top:
        print("bosses by mod: " +
              ", ".join(f"{ns} {n}" for ns, n in top))
    print(f"registry source: {'LIVE DUMP' if live else 'static index'}")
    if not write:
        print("\ndry run - pass --write to create the files")


if __name__ == "__main__":
    main(write="--write" in sys.argv, write_all="--all" in sys.argv)
