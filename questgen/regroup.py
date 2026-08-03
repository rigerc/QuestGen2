"""Move a chapter into a different chapter group, keeping order_index sane.

newchapters.py picked each chapter's group from its name and its item mix,
which mostly works and sometimes does not: "Nature's Spirit" matched the word
`spirit` in the magic rule and landed in Magic & Ritual despite being a
51-biome worldgen mod.

Only `group` and `order_index` change. Quest ids, tasks and progress are not
involved - a chapter can move groups mid-playthrough with no effect on what
anyone has completed.

Chapter group *ids* are not stable. FTB Quests parses them as signed Java
longs, so any id from 8000000000000000 up overflows and it quietly mints a
replacement on first load - which is what emptied six of the twelve groups
and left 158 chapters ungrouped. `chapter_groups.json` therefore records each
chapter's group by **title**, which FTB never rewrites, and `--restore`
re-points every chapter at whatever id the group currently has.

    python3 regroup.py                 # show every chapter's group
    python3 regroup.py --check         # chapters whose mod adds worldgen but
                                       # are filed outside Worlds & Exploration
    python3 regroup.py --save          # record the current grouping
    python3 regroup.py --restore       # re-apply the record, by title
    python3 regroup.py --write         # apply `group_moves` from pack.json

The moves themselves are a per-pack judgement - "Nature's Spirit" is a
worldgen mod whatever the rules think - so they live in `group_moves` in
packs/<slug>/pack.json rather than here.
"""
import snbt, config, themes
import glob, json, os, re, sys, zipfile, collections

GROUP_KEY = themes.LABEL

WORLDGEN = re.compile(r"data/([a-z0-9_.-]+)/(worldgen/biome|dimension)/.*\.json$")


def load():
    pack = config.pack()
    groups = (snbt.loads(open(pack.groups_file, encoding="utf-8").read())
              if os.path.exists(pack.groups_file) else {"chapter_groups": []})
    chapters = {}
    for f in sorted(glob.glob(pack.chapters + "*.snbt")):
        chapters[os.path.basename(f)[:-5]] = snbt.loads(open(f, encoding="utf-8").read())
    return groups, chapters


def unamp(s):
    """Compare titles without caring how the ampersand is escaped."""
    return re.sub(r"\\&", "&", s)


def group_ids(groups):
    """key -> group id, matched on the group's title."""
    out = {}
    for key in themes.KEYS:
        g = themes.find(groups["chapter_groups"], key)
        if g:
            out[key] = g["id"]
    return out


def renumber(chapters):
    """Contiguous order_index inside each group, current order preserved."""
    by = collections.defaultdict(list)
    for name, c in chapters.items():
        by[c.get("group", "")].append((c.get("order_index", 0), name))
    for entries in by.values():
        for slot, (_, name) in enumerate(sorted(entries)):
            chapters[name]["order_index"] = slot


def main_namespace(c):
    ns = collections.Counter()
    for q in c["quests"]:
        for t in q.get("tasks", []):
            i = t.get("item")
            if isinstance(i, str) and ":" in i and not i.startswith("minecraft:"):
                ns[i.split(":")[0]] += 1
    return ns.most_common(1)[0][0] if ns else None


def worldgen_counts():
    mods = config.pack().mods
    counts = collections.Counter()
    for f in sorted(os.listdir(mods)):
        if not f.endswith(".jar"):
            continue
        try:
            z = zipfile.ZipFile(os.path.join(mods, f))
        except Exception:
            continue
        with z:
            for n in z.namelist():
                m = WORLDGEN.match(n)
                if m:
                    counts[m.group(1)] += 1
    return counts


def main():
    pack = config.pack()
    MOVES = pack["group_moves"]
    groups, chapters = load()
    gid = group_ids(groups)
    title = {g["id"]: unamp(re.sub(r"§.", "", g["title"])) for g in groups["chapter_groups"]}

    if "--save" in sys.argv:
        # Group ids do not survive a reload; titles do. Recording the map by
        # title is what makes --restore able to put 158 chapters back after
        # FTB renumbers the groups out from under them.
        want = {name: unamp(title.get(c.get("group"), ""))
                for name, c in chapters.items() if c.get("group")}
        with open(pack.state_path("chapter_groups.json"), "w", encoding="utf-8") as f:
            json.dump(want, f, indent=1, sort_keys=True)
            f.write("\n")
        print(f"  recorded the group of {len(want)} chapters -> {pack.group_map}")
        return

    if "--check" in sys.argv:
        counts = worldgen_counts()
        # Groups that are not one of the generated themes are the pack's own
        # hand-curated spine; a chapter is in one of those because someone put
        # it there, not because a rule fired.
        curated = {g["id"] for g in groups["chapter_groups"]
                   if themes.key_of(g.get("title", "")) is None}
        skip = curated | {gid.get("exploration"), None}
        for name in sorted(chapters):
            c = chapters[name]
            if c.get("group") in skip:
                continue
            ns = main_namespace(c)
            if ns and counts[ns] >= 8:
                print(f"  {name:24s} {ns:24s} {counts[ns]:3d} worldgen files"
                      f"   now in {title.get(c.get('group'), '?')}")
        return

    if "--restore" in sys.argv:
        if not os.path.exists(pack.group_map):
            sys.exit(f"no record of this pack's grouping at {pack.group_map}\n"
                     f"    python3 questgen.py regroup --save")
        want = json.load(open(pack.group_map, encoding="utf-8"))
        by_title = {unamp(re.sub(r"§.", "", g["title"])).strip(): g["id"]
                    for g in groups["chapter_groups"]}
        by_title.update({unamp(g["title"]): g["id"] for g in groups["chapter_groups"]})
        fixed = missing = 0
        for name, c in chapters.items():
            t = want.get(name)
            if t is None:
                print(f"  ? {name}: not in the recorded grouping")
                missing += 1
                continue
            gid_now = by_title.get(unamp(t))
            if gid_now is None:
                print(f"  ? {name}: no group titled {t!r}")
                missing += 1
                continue
            if c.get("group") != gid_now:
                c["group"] = gid_now
                fixed += 1
        renumber(chapters)
        for name, c in chapters.items():
            with open(pack.chapters + name + ".snbt", "w", encoding="utf-8") as f:
                f.write(snbt.dumps(c) + "\n")
        print(f"  re-grouped {fixed} chapters, {missing} unresolved")
        counts = collections.Counter(c.get("group", "") for c in chapters.values())
        for g in groups["chapter_groups"]:
            print(f"  {counts[g['id']]:4d}  {title[g['id']]}")
        print(f"  {counts['']:4d}  <ungrouped>")
        return

    if "--write" not in sys.argv:
        by = collections.Counter(c.get("group", "") for c in chapters.values())
        for g in groups["chapter_groups"]:
            print(f"  {by[g['id']]:4d}  {title[g['id']]}")
        print(f"  {by['']:4d}  <ungrouped>")
        if not MOVES:
            print("\nno group_moves set for this pack "
                  "(add them to packs/%s/pack.json)" % pack.slug)
            return
        print("\nplanned moves:")
        for name, key in MOVES.items():
            c = chapters.get(name)
            now = title.get(c.get("group"), "?") if c else "no such chapter"
            print(f"  {name:20s} {now}  ->  {GROUP_KEY.get(key, key)}")
        print("\n(pass --write to apply)")
        return

    for name, key in MOVES.items():
        c = chapters.get(name)
        if c is None:
            print(f"  ? no chapter {name}")
            continue
        if key not in gid:
            print(f"  ? {name}: this pack has no {GROUP_KEY.get(key, key)!r} group")
            continue
        was = title.get(c.get("group"), "?")
        c["group"] = gid[key]
        # Sort in at the end of the target group; renumber fixes the rest.
        c["order_index"] = 999
        print(f"  {name:20s} {was}  ->  {GROUP_KEY[key]}")
    renumber(chapters)
    for name, c in chapters.items():
        with open(pack.chapters + name + ".snbt", "w", encoding="utf-8") as f:
            f.write(snbt.dumps(c) + "\n")
    print("\nwritten")


if __name__ == "__main__":
    main()
