"""Create chapters for every installed mod that does not have one yet.

Mods rich enough to carry a chapter get their own. The long tail - mods
shipping a handful of items - is collected into themed chapters, one quest
per mod, so every installed mod is represented somewhere in the book.

Run with --write to actually create the files. Without it, prints the plan.
"""
import snbt, classify, phrasing, generate, themes, config, modmap
import names as itemnames
import glob, os, collections, sys

theme_for = themes.theme_for


def pick_icon(ids, names, solid):
    """A recognisable item for the chapter icon."""
    def score(i):
        path = i.split(":", 1)[1]
        cat = classify.category(i, names.get(i, path))
        return (
            0 if i in solid else 1,
            {"machine": 0, "tool": 1, "arcane": 1, "armor": 2, "material": 3,
             "ore": 3, "storage": 4, "food": 4, "farming": 4}.get(cat, 5),
            path.count("_"),
            len(path),
        )
    return min(ids, key=score)


def make_chapter(filename, title, icon, group, quests, taken):
    c = collections.OrderedDict()
    c["default_hide_dependency_lines"] = False
    c["default_quest_shape"] = ""
    c["filename"] = filename
    c["group"] = group
    c["icon"] = icon
    c["id"] = generate.hexid("chapter|" + filename, taken)
    c["images"] = []
    c["order_index"] = 0
    c["quest_links"] = []
    c["quests"] = quests
    # A mod called "Tools & Armor" fails FTB's text parser unless the
    # ampersand is escaped, and a chapter that fails to parse takes its
    # group down with it.
    c["title"] = phrasing.escape_amp(title)
    return c


def intro_quest(title, blurb, icon, taken, seed):
    q = collections.OrderedDict()
    q["description"] = phrasing.wrap(phrasing.escape_amp(blurb))
    q["icon"] = icon
    q["id"] = generate.hexid(seed + "|intro", taken)
    q["shape"] = "gear"
    q["size"] = snbt.Num(1.5, "d")
    q["rewards"] = [collections.OrderedDict(
        [("id", generate.hexid(seed + "|introrx", taken)), ("type", "xp"), ("xp", 25)])]
    q["tasks"] = [collections.OrderedDict(
        [("id", generate.hexid(seed + "|introt", taken)),
         ("title", phrasing.escape_amp("Start on " + title)),
         ("type", "checkmark")])]
    q["title"] = "§6" + phrasing.escape_amp(title)
    q["x"] = snbt.Num(0.0, "d")
    q["y"] = snbt.Num(0.0, "d")
    return q


def main(write=False):
    pack = config.pack()
    CH = pack.chapters
    BIG = pack["big_mod_items"]        # items before a mod earns its own chapter
    PER_CHAPTER = pack["chapter_target"]
    MIN_CHAPTER = pack["min_chapter"]  # below this a mod goes into a bundle
    ROW = pack["row"]

    names, live = generate.load_registry()
    mm = modmap.load(pack)
    # "solid" only ever meant "prefer this for an icon"; evidence.pkl
    # answers that better than index2.pkl did.
    solid = itemnames.real_set(holdable=True)
    owner, nsof, disp = mm["owner"], mm["ns_of_mod"], mm["display"]

    existing = {}
    for f in sorted(glob.glob(CH + "*.snbt")):
        existing[os.path.basename(f)[:-5]] = snbt.loads(open(f, encoding="utf-8").read())

    taken, claimed = set(), set()
    for c in existing.values():
        for q in c["quests"]:
            taken.add(q["id"])
            for t in q.get("tasks", []):
                taken.add(t["id"])
                if isinstance(t.get("item"), str):
                    claimed.add(t["item"])
            for r in q.get("rewards", []):
                taken.add(r["id"])
    covered_mods = {owner.get(i.split(":")[0], i.split(":")[0]) for i in claimed}

    byns = collections.defaultdict(list)
    for i in names:
        byns[i.split(":")[0]].append(i)

    mods = []
    for mod, nss in nsof.items():
        if mod in covered_mods or mod == "minecraft":
            continue
        ids = [i for n in nss if owner.get(n) == mod for i in byns.get(n, [])]
        ids = [i for i in ids if i not in claimed]
        if ids:
            mods.append((len(ids), mod, disp.get(mod, mod), ids))
    mods.sort(reverse=True)

    big = [m for m in mods if m[0] >= BIG]
    tail = [m for m in mods if m[0] < BIG]
    print(f"uncovered mods: {len(mods)}   own chapter: {len(big)}   bundled: {len(tail)}",
          file=sys.stderr)

    # Groups the pack already has keep their titles, numbering and colours;
    # only the themes it is missing get appended, numbered on from the end.
    if os.path.exists(pack.groups_file):
        with open(pack.groups_file, encoding="utf-8") as f:
            groups = snbt.loads(f.read())
    else:
        groups = collections.OrderedDict([("chapter_groups", [])])
    gid = themes.ensure(groups, themes.KEYS,
                        lambda seed: generate.hexid(seed, taken))

    made = []
    used_files = set(existing)

    # --- one chapter per rich mod ----------------------------------------
    for count, mod, display, ids in big:
        theme = theme_for(mod, display, ids, names)
        icon = pick_icon(ids, names, solid)
        qs = generate.build_quests(mod, ids, names, taken, 3.0, "PLACEHOLDER",
                                   PER_CHAPTER - 1)[:PER_CHAPTER - 1]
        if len(qs) + 1 < MIN_CHAPTER:
            # Item count promised a chapter, the item mix could not deliver
            # one. Send it to the bundles instead of shipping a stub.
            tail.append((len(ids), mod, display, ids))
            continue
        fn = mod if mod not in used_files else mod + "_mod"
        used_files.add(fn)
        intro = intro_quest(display, f"{display} adds {count} items to the pack. "
                                     f"This chapter walks through them.",
                            icon, taken, "new|" + mod)
        for q in qs:
            if q.get("dependencies") == ["PLACEHOLDER"]:
                q["dependencies"] = [intro["id"]]
            for t in q["tasks"]:
                claimed.add(t["item"])
        made.append((theme, make_chapter(fn, display, icon, gid[theme],
                                         [intro] + qs, taken), count))

    # --- themed bundles for everything else -------------------------------
    bythemetail = collections.defaultdict(list)
    for count, mod, display, ids in tail:
        bythemetail[theme_for(mod, display, ids, names)].append((mod, display, ids))

    for theme, entries in bythemetail.items():
        entries.sort(key=lambda e: -len(e[2]))
        per = PER_CHAPTER - 1
        # Split evenly rather than in fixed blocks, so a theme with 50 mods
        # gives two chapters of 25 instead of one of 45 and one of 5.
        total = max(1, (len(entries) + per - 1) // per)
        size = (len(entries) + total - 1) // total
        for n in range(1, total + 1):
            slice_ = entries[(n - 1) * size: n * size]
            if not slice_:
                continue
            label = phrasing.escape_amp(themes.LABEL[theme])
            title = f"{label}: Small Mods {n}" if total > 1 else f"{label}: Small Mods"
            fn = f"smallmods_{theme}_{n}"
            icon = pick_icon(slice_[0][2], names, solid)
            intro = intro_quest(title,
                                f"{len(slice_)} smaller mods gathered into one "
                                f"chapter, so everything installed shows up "
                                f"somewhere in the book.",
                                icon, taken, "bundle|" + fn)
            # One quest per mod is the floor. If that leaves the chapter short
            # of target, the mods with items to spare contribute a second and
            # third quest until it fills.
            plan = [(mod, display, sorted(ids, key=lambda i: (i not in solid, len(i)))[:3])
                    for mod, display, ids in slice_]
            spare = sorted(slice_, key=lambda e: -len(e[2]))
            round_ = 1
            while len(plan) < PER_CHAPTER - 1 and round_ < 6:
                added = False
                for mod, display, ids in spare:
                    extra = sorted(ids, key=lambda i: (i not in solid, len(i)))
                    extra = extra[round_ * 3: round_ * 3 + 3]
                    if not extra:
                        continue
                    plan.append((mod, display, extra))
                    added = True
                    if len(plan) >= PER_CHAPTER - 1:
                        break
                if not added:
                    break
                round_ += 1

            qs = []
            prev_head, row_prev = intro["id"], None
            for k, (mod, display, pick) in enumerate(plan):
                row, col = divmod(k, ROW)
                seed = f"{fn}|{mod}|{k}"
                q = collections.OrderedDict()
                q["description"] = phrasing.wrap(phrasing.escape_amp(
                    f"From {display}: {phrasing.listing([names[i] for i in pick])}."))
                q["dependencies"] = [prev_head if col == 0 else row_prev]
                q["icon"] = pick[0]
                q["id"] = generate.hexid(seed + "|q", taken)
                q["rewards"] = [collections.OrderedDict(
                    [("id", generate.hexid(seed + "|rx", taken)),
                     ("type", "xp"), ("xp", min(20 + (row + 1) * 15, 300))])]
                q["tasks"] = [collections.OrderedDict(
                    [("id", generate.hexid(seed + "|t" + i, taken)),
                     ("item", i), ("type", "item")]) for i in pick]
                q["title"] = phrasing.escape_amp(display)
                q["x"] = snbt.Num(round(col * pack["col_step"], 1), "d")
                q["y"] = snbt.Num(round(3.0 + row * pack["row_step"], 1), "d")
                qs.append(q)
                row_prev = q["id"]
                if col == 0:
                    prev_head = q["id"]
            made.append((theme, make_chapter(fn, title, icon, gid[theme],
                                             [intro] + qs, taken), len(slice_)))

    # --- order_index inside each new group --------------------------------
    bygroup = collections.defaultdict(list)
    for theme, c, _ in made:
        bygroup[c["group"]].append(c)
    for g, cs in bygroup.items():
        for i, c in enumerate(sorted(cs, key=lambda c: c["title"])):
            c["order_index"] = i

    if write:
        os.makedirs(CH, exist_ok=True)
        for _, c, _ in made:
            with open(CH + c["filename"] + ".snbt", "w", encoding="utf-8") as f:
                f.write(snbt.dumps(c) + "\n")
        with open(pack.groups_file, "w", encoding="utf-8") as f:
            f.write(snbt.dumps(groups) + "\n")

    for key in themes.KEYS:
        cs = [c for t, c, _ in made if t == key]
        print(f"{themes.LABEL[key]:24s} {len(cs):4d} chapters  "
              f"{sum(len(c['quests']) for c in cs):6d} quests")
    print(f"\nnew chapters {len(made)}  new quests {sum(len(c['quests']) for _, c, _ in made)}")
    print(f"registry source: {'LIVE DUMP' if live else 'static index'}")


if __name__ == "__main__":
    main(write="--write" in sys.argv)
