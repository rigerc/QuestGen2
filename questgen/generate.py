"""Expand every quest chapter to the target size.

Existing quests are never touched - their ids, positions, tasks and rewards
survive verbatim so player progress and the hand-authored opening of each
chapter stay intact. New quests are appended below, wired into the existing
graph so the chapter reads as one connected tree.

Item ids come from the KubeJS registry dump when that exists (the real
registry) and fall back to the static jar index otherwise.

Nothing here is specific to a pack. Sizes, the chapters to leave alone, the
namespaces a chapter may widen into and the titles that go with widening all
come from `packs/<slug>/pack.json`; see `config.DEFAULTS`.
"""
import snbt, classify, phrasing, config
import names as itemnames
import glob, os, json, pickle, hashlib, collections, sys, re


def cfg(key):
    return config.pack()[key]


def chapters_dir():
    return config.pack().chapters


def pristine_dir():
    return config.pack().pristine


def load_registry():
    """id -> display name, for ids a quest can actually be built around.

    The first pass took en_us.json at its word, which invented items out of
    tooltip keys (betterarcheology:growth_totem_tooltip) and titled quests
    after format strings ("Alchemical Sulfur %s"). Everything now goes
    through names.py, which requires evidence beyond a lang entry and
    refuses a lang value that cannot be a name.

    Being registered is still not enough. A mod's example scroll, its debug
    wand and the icon it registers for JEI to draw on a tab are all real
    items the game will hand you in creative and no player can ever obtain,
    so `names.obtainable` drops them here - the one door every generated
    quest's item comes through.
    """
    path = itemnames.dump_path()
    if path:
        with open(path, encoding="utf-8") as f:
            dump = json.load(f)
        ids = dump if isinstance(dump, list) else list(dump)
        where = f"live registry dump ({path})"
        live = True
    else:
        ids = [i for i in itemnames.real_set(holdable=True)
               if "/" not in i.split(":", 1)[-1]]
        where = "jar evidence index (NO DUMP)"
        live = False
    keep = [i for i in ids if itemnames.obtainable(i)]
    dropped = len(ids) - len(keep)
    print(f"using {where}: {len(keep)} items", file=sys.stderr)
    if dropped:
        print(f"  {dropped} unobtainable ids left out (example items, debug "
              f"tools, JEI icons)", file=sys.stderr)
    return {i: itemnames.display(i) for i in keep}, live


def hexid(seed, taken):
    """A 16-hex-digit id FTB Quests will actually accept.

    FTB parses these as a *signed* Java long, so anything from
    8000000000000000 up overflows and it silently assigns a fresh id
    instead. Half of md5's output starts with a high bit set, so half of
    every id this generator produced - 8062 of 16102 quests, and six of the
    twelve chapter groups - was thrown away the first time the pack loaded
    the book. Chapters pointing at a discarded group id lost their group,
    which is what emptied six groups in the quest screen.

    Clearing the top bit keeps the id inside Long.MAX_VALUE and costs one
    bit of a 64-bit space.
    """
    n = 0
    while True:
        h = hashlib.md5(f"{seed}#{n}".encode()).hexdigest()[:16]
        h = f"{int(h, 16) & 0x7FFFFFFFFFFFFFFF:016X}"
        if h not in taken:
            taken.add(h)
            return h
        n += 1


def num(v, suf):
    return snbt.Num(v, suf)


def chunk_family(fam, width):
    """Split a family into quest-sized groups of item ids.

    `width` is the most items one quest may ask for. A small pool gets a
    small width so the chapter still reaches target length instead of
    lumping thirty items into eight quests.
    """
    items = fam["items"]
    tiers = [classify.tier(i) for i in items]
    if len({t for t in tiers if t is not None}) > 1:
        # Tiered families split by tier so the progression stays visible.
        width = min(width, 2)
    if len(items) <= width:
        return [items]
    return [items[i:i + width] for i in range(0, len(items), width)]


COUNTS = {"ore": 8, "material": 6, "storage_block": 2, "storage": 1, "transfer": 8,
          "machine": 1, "tool": 1, "armor": 1, "arcane": 2, "farming": 4,
          "food": 4, "mobdrop": 4, "item": 1}

# Item reward by row depth - vanilla staples only, so nothing here can point
# at an id that turns out not to exist.
LOOT = [
    ("minecraft:iron_ingot", 4),
    ("minecraft:gold_ingot", 4),
    ("minecraft:lapis_lazuli", 8),
    ("minecraft:diamond", 2),
    ("minecraft:diamond", 4),
    ("minecraft:emerald", 6),
    ("minecraft:netherite_scrap", 1),
    ("minecraft:netherite_ingot", 1),
]


def plan_groups(pool_ids, names, want):
    """Chunk the pool into `want` quest-sized groups, narrowing if short.

    Two dials, tried in order of preference: how many items a quest asks for,
    and whether decoration blocks count at all. A decoration mod has nothing
    but decoration, so without the second dial its chapter comes out empty.
    """
    best = []
    for allow_decor in (False, True):
        fams = classify.sort_families(
            classify.families(pool_ids, names, allow_decor=allow_decor))
        for width in (4, 3, 2, 1):
            groups = []
            for f in fams:
                for grp in chunk_family(f, width):
                    grp = [i for i in grp if i in names]
                    if grp:
                        groups.append((f["cat"], grp))
            if len(groups) > len(best):
                best = groups
            if len(groups) >= want:
                return groups
    return best


def build_quests(chapter_name, pool_ids, names, taken, start_y, anchor, want):
    groups = plan_groups(pool_ids, names, want)
    phrasing.reset_recent()

    quests = []
    made = 0
    prev_head = anchor
    row_prev = None
    row_len, col_step, row_step = cfg("row"), cfg("col_step"), cfg("row_step")
    for idx, (cat, grp) in enumerate(groups):
        if made >= cfg("target_max"):
            break
        disp = [names[i] for i in grp]
        seed = f"{chapter_name}|{grp[0]}|{idx}"
        # An item named "Bricks & Mortar" carries its ampersand into the
        # title, and FTB rejects a bare one outright - escape at the source
        # rather than leaving it for the repair pass.
        title = phrasing.escape_amp(phrasing.title_for(disp, cat, seed))
        desc = phrasing.escape_amp(phrasing.describe(disp, cat, seed))

        row, col = divmod(made, row_len)
        q = collections.OrderedDict()
        q["description"] = phrasing.wrap(desc)
        if col == 0:
            deps = [prev_head] if prev_head else []
        else:
            deps = [row_prev]
        if deps:
            q["dependencies"] = deps
        q["icon"] = grp[0]
        q["id"] = hexid(seed + "|q", taken)

        depth = row + 1
        xp = min(20 + depth * 15, 300)
        rewards = [collections.OrderedDict(
            [("id", hexid(seed + "|rx", taken)), ("type", "xp"), ("xp", xp)])]
        # Every third quest also pays out, scaling with how deep it sits, so
        # the generated stretch is not a wall of XP-only rewards.
        if made % 3 == 2:
            item, count = LOOT[min(depth - 1, len(LOOT) - 1)]
            r = collections.OrderedDict([("id", hexid(seed + "|ri", taken)), ("item", item)])
            if count > 1:
                r["count"] = count
            r["type"] = "item"
            rewards.append(r)
        quests.append(None)  # placeholder, replaced below

        tasks = []
        per = COUNTS.get(cat, 1)
        for i in grp:
            t = collections.OrderedDict([("id", hexid(seed + "|t" + i, taken)), ("item", i)])
            if per > 1:
                t["count"] = num(per, "L")
            t["type"] = "item"
            tasks.append(t)
        q["rewards"] = rewards
        q["tasks"] = tasks
        q["title"] = title
        q["x"] = num(round(col * col_step, 1), "d")
        q["y"] = num(round(start_y + row * row_step, 1), "d")
        quests[-1] = q

        row_prev = q["id"]
        if col == 0:
            prev_head = q["id"]
        made += 1
    return quests


def deepest(quests):
    """Id of the quest furthest along the existing dependency chain."""
    by = {q["id"]: q for q in quests}
    memo = {}

    def depth(qid, seen=()):
        if qid in memo:
            return memo[qid]
        if qid in seen:
            return 0
        q = by.get(qid)
        if not q or not q.get("dependencies"):
            memo[qid] = 0
            return 0
        d = 1 + max(depth(x, seen + (qid,)) for x in q["dependencies"])
        memo[qid] = d
        return d

    return max(quests, key=lambda q: (depth(q["id"]), q["id"]))["id"] if quests else None


def source_dir():
    """Always build from the pristine pre-generation chapters.

    The first run snapshots the hand-written chapters into the pack's state;
    every run after that reads from the snapshot, so re-running once the live
    registry dump exists rebuilds cleanly instead of layering a second set of
    generated quests on top of the first.

    A pack whose book is empty - or which has none at all - snapshots nothing
    and gets an empty source. There is then nothing for this stage to expand;
    `newchapters` builds the book from the mod list instead.
    """
    orig, ch = pristine_dir(), chapters_dir()
    if not os.path.isdir(orig):
        os.makedirs(orig)
        n = 0
        for f in glob.glob(ch + "*.snbt"):
            with open(f, "rb") as a, open(orig + os.path.basename(f), "wb") as b:
                b.write(a.read())
            n += 1
        print(f"snapshotted {n} pristine chapters -> {orig}", file=sys.stderr)
    return orig


def related_namespaces(chapter, used, mm):
    """Namespaces a chapter may draw on beyond the ones it already uses.

    Three sources, none of which needs a pack to be configured:

      * `extra_namespaces` in pack.json, for editorial choices a rule cannot
        make - folding waystones and railways into a "Travel" chapter.
      * the rest of the namespaces belonging to a mod the chapter already
        draws on, since one jar shipping two namespaces is common and the
        second is never a separate chapter's worth of content.
      * namespaces that extend the chapter's own name. Add-ons name
        themselves after what they add to, so a `sophisticated` chapter finds
        sophisticatedbackpacks, sophisticatedstorage and sophisticatedcore
        without being told they exist.
    """
    out = set(used)
    out |= set(config.pack()["extra_namespaces"].get(chapter, []))
    owner, ns_of_mod = mm.get("owner", {}), mm.get("ns_of_mod", {})
    for ns in list(used):
        mod = owner.get(ns)
        if mod:
            out |= set(ns_of_mod.get(mod, ()))
    if len(chapter) >= 5:
        for ns in owner:
            if ns.startswith(chapter) or chapter.startswith(ns) and len(ns) >= 5:
                out.add(ns)
    out.discard("minecraft")
    return out


def main(write=False):
    names, live = load_registry()
    ch_dir = chapters_dir()
    target_min, target_max = cfg("target_min"), cfg("target_max")
    row_len, col_step, row_step = cfg("row"), cfg("col_step"), cfg("row_step")
    merge_map, retitle, skip = cfg("merge"), cfg("retitle"), set(cfg("skip_chapters"))
    try:
        mm = __import__("modmap").load()
    except SystemExit:
        mm = {}
    src = source_dir()
    chapters = {}
    for f in sorted(glob.glob(src + "*.snbt")):
        chapters[os.path.basename(f)[:-5]] = snbt.loads(open(f, encoding="utf-8").read())

    taken = set()
    for c in chapters.values():
        for q in c["quests"]:
            taken.add(q["id"])
            for t in q.get("tasks", []):
                taken.add(t["id"])
            for r in q.get("rewards", []):
                taken.add(r["id"])

    # --- fold stub chapters into their target -----------------------------
    merged = []
    for src, dst in merge_map.items():
        if src not in chapters or dst not in chapters:
            continue
        s, d = chapters[src], chapters[dst]
        anchor = deepest(d["quests"])
        ymax = max((q["y"].v if isinstance(q["y"], snbt.Num) else q["y"])
                   for q in d["quests"])
        for i, q in enumerate(s["quests"]):
            # Re-seat below the host chapter's content, keeping the id so
            # anyone mid-progress keeps their completion.
            q["y"] = num(round(ymax + row_step + row_step * (i // row_len), 1), "d")
            q["x"] = num(round(col_step * (i % row_len), 1), "d")
            if not q.get("dependencies") and anchor:
                q["dependencies"] = [anchor]
            d["quests"].append(q)
        del chapters[src]
        merged.append((src, dst, len(s["quests"])))

    # Every item any hand-written quest already asks for is off the table, so
    # generated quests never duplicate existing ones.
    claimed = set()
    for c in chapters.values():
        for q in c["quests"]:
            for t in q.get("tasks", []):
                if isinstance(t.get("item"), str):
                    claimed.add(t["item"])

    def pool_for(name, c):
        ns = collections.Counter()
        for q in c["quests"]:
            for t in q.get("tasks", []):
                it = t.get("item")
                if isinstance(it, str) and ":" in it:
                    ns[it.split(":")[0]] += 1
        used = {n for n, _ in ns.most_common(6) if n != "minecraft"}
        # A chapter with no item tasks at all still names a mod: its filename.
        if not used:
            used = {name}
        return related_namespaces(name, used, mm)

    todo = [(n, c) for n, c in chapters.items()
            if n not in skip and len(c["quests"]) < target_min]
    # Smallest pool first: a threadbare mod gets first claim on its own items
    # before a neighbouring chapter that shares a namespace takes them.
    sized = []
    for n, c in todo:
        w = pool_for(n, c)
        sized.append((sum(1 for i in names if i.split(":")[0] in w), n, c, w))
    sized.sort()

    report = []
    for _, name, c, wanted in sized:
        pool = [i for i in names if i.split(":")[0] in wanted and i not in claimed]
        ymax = max((q["y"].v if isinstance(q["y"], snbt.Num) else q["y"])
                   for q in c["quests"]) if c["quests"] else 0
        anchor = deepest(c["quests"])
        want = target_max - len(c["quests"])
        new = build_quests(name, pool, names, taken, ymax + 3.0, anchor, want)
        new = new[:want]
        for q in new:
            for t in q["tasks"]:
                claimed.add(t["item"])
        before = len(c["quests"])
        c["quests"].extend(new)
        if name in retitle:
            c["title"] = phrasing.escape_amp(retitle[name])
        report.append((name, before, len(c["quests"]), f"pool {len(pool)}"))

    for name, c in chapters.items():
        if not any(r[0] == name for r in report):
            report.append((name, len(c["quests"]), len(c["quests"]), "already at target"))

    # --- renumber order_index contiguously inside each group --------------
    bygroup = collections.defaultdict(list)
    for name, c in chapters.items():
        bygroup[c.get("group", "")].append((c.get("order_index", 0), name))
    for g, entries in bygroup.items():
        for slot, (_, name) in enumerate(sorted(entries)):
            chapters[name]["order_index"] = slot

    if write:
        os.makedirs(ch_dir, exist_ok=True)
        for src, _, _ in merged:
            p = ch_dir + src + ".snbt"
            if os.path.exists(p):
                os.remove(p)
        for name, c in chapters.items():
            with open(ch_dir + name + ".snbt", "w", encoding="utf-8") as f:
                f.write(snbt.dumps(c) + "\n")
    for src, dst, n in merged:
        print(f"merged {src} -> {dst} ({n} quests moved, {src}.snbt deleted)")

    if not chapters:
        print("no existing chapters to expand - run `questgen newchapters` to "
              "build the book from the mod list")
        return

    report.sort()
    print(f"{'chapter':26s} {'was':>4s} {'now':>4s}   note")
    short = 0
    for n, a, b, note in report:
        flag = "" if b >= target_min or note == "skipped" else "  <-- SHORT"
        if flag:
            short += 1
        print(f"{n:26s} {a:4d} {b:4d}   {note}{flag}")
    print(f"\n{short} chapters still short of {target_min}")
    print(f"registry source: {'LIVE DUMP' if live else 'static index'}")


if __name__ == "__main__":
    main(write="--write" in sys.argv)
