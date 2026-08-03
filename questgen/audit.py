"""Structural check on a quest book: ids, groups, links, layout, size.

None of this looks at whether an item exists - that is `check_items.py`. This
is about the shapes FTB Quests needs to be able to load the book at all:
globally unique ids, dependencies that resolve, chapters that point at a
group that is really there, and quests that do not sit on top of each other.
"""
import snbt, config
import glob, os, collections, sys


def main():
    pack = config.pack()
    if not pack.has_book():
        print(f"no quest book at {pack.quests}")
        return
    gfile = pack.groups_file
    groups = (snbt.loads(open(gfile, encoding="utf-8").read())
              if os.path.exists(gfile) else {"chapter_groups": []})
    gids = {g["id"] for g in groups["chapter_groups"]}
    gtitle = {g["id"]: g["title"] for g in groups["chapter_groups"]}

    chapters = {}
    for f in sorted(glob.glob(pack.chapters + "*.snbt")):
        chapters[os.path.basename(f)[:-5]] = snbt.loads(open(f, encoding="utf-8").read())
    if not chapters:
        print(f"no chapters in {pack.chapters}")
        return

    allq = {}
    for name, c in chapters.items():
        for q in c["quests"]:
            allq.setdefault(q["id"], []).append(name)

    print("=" * 70)
    print(f"{pack.slug}: {len(chapters)} chapters, {len(allq)} quests")
    print("=" * 70)
    print("1. CHAPTER GROUPS")
    bygroup = collections.Counter()
    nogroup = []
    badgroup = []
    for name, c in chapters.items():
        g = c.get("group", "")
        if not g:
            nogroup.append(name)
        elif g not in gids:
            badgroup.append((name, g))
        else:
            bygroup[g] += 1
    for g in groups["chapter_groups"]:
        print(f'  {bygroup[g["id"]]:3d} chapters  {g["title"]}')
    print(f"  {len(nogroup):3d} chapters  <no group / uncategorised>")
    if nogroup:
        print("      ", ", ".join(sorted(nogroup)[:20]))
    if badgroup:
        print(f"  CHAPTERS POINTING AT A GROUP THAT IS NOT THERE: {len(badgroup)}")
        for name, g in badgroup[:15]:
            print(f"    {name:26s} {g}")

    print()
    print("2. ORDER_INDEX COLLISIONS (within a group)")
    oi = collections.defaultdict(list)
    for name, c in chapters.items():
        oi[(c.get("group", ""), c.get("order_index"))].append(name)
    coll = {k: v for k, v in oi.items() if len(v) > 1}
    print(f"  {len(coll)} colliding slots covering {sum(len(v) for v in coll.values())} chapters")
    for (g, o), v in sorted(coll.items(), key=lambda kv: str(kv[0])):
        print(f'    {gtitle.get(g,"?")[:22]:24s} order_index {o}: {", ".join(sorted(v))}')

    print()
    print("3. DUPLICATE IDS (FTB requires globally unique)")
    dupq = {k: v for k, v in allq.items() if len(v) > 1}
    print(f"  quest ids reused: {len(dupq)}")
    for k, v in list(dupq.items())[:15]:
        print("   ", k, v)
    seen = collections.Counter()
    for name, c in chapters.items():
        for q in c["quests"]:
            for t in q.get("tasks", []):
                seen[t["id"]] += 1
            for r in q.get("rewards", []):
                seen[r["id"]] += 1
    dups = [k for k, v in seen.items() if v > 1]
    print(f"  task/reward ids reused: {len(dups)}")

    # FTB parses every id as a signed Java long; anything with the top bit set
    # overflows and is silently replaced on first load, taking every
    # dependency that named it with it.
    over = [k for k in list(allq) + list(seen) + list(gids)
            if isinstance(k, str) and len(k) == 16 and k[0].upper() in "89ABCDEF"]
    print(f"  ids that overflow a signed long (FTB will renumber): {len(over)}")
    for k in over[:8]:
        print("   ", k)

    print()
    print("4. BROKEN DEPENDENCY LINKS")
    # A dependency naming an id no chapter has is broken. One naming a quest
    # in *another* chapter is not: FTB resolves dependencies by id across the
    # whole book, and a paged chapter uses that deliberately - page two opens
    # when page one is finished. The two are counted apart so a real break
    # cannot hide behind a pile of intentional links.
    broken, crossing = [], []
    for name, c in chapters.items():
        ids = {q["id"] for q in c["quests"]}
        for q in c["quests"]:
            for dep in q.get("dependencies", []):
                if dep not in allq:
                    broken.append((name, q.get("title", q["id"]), dep, "missing"))
                elif dep not in ids:
                    crossing.append((name, allq[dep][0]))
    print(f"  {len(broken)} broken dependency references")
    for b in broken[:25]:
        print("   ", b)
    pairs = collections.Counter(crossing)
    print(f"  {len(crossing)} cross-chapter references (legal; "
          f"{len(pairs)} chapter pairs)")
    for (src, dst), n in pairs.most_common(8):
        print(f"    {src:26s} -> {dst:26s} {n}")

    print()
    print("5. ORPHANS (no dependencies and not the chapter root)")
    orph = collections.Counter()
    detail = {}
    for name, c in chapters.items():
        roots = [q for q in c["quests"] if not q.get("dependencies")]
        if len(roots) > 1:
            orph[name] = len(roots)
            detail[name] = [q.get("title", q["id"]) for q in roots]
    print(f"  {len(orph)} chapters have more than one root quest (disconnected islands)")
    for name, n in orph.most_common(20):
        print(f"    {name:24s} {n} roots: {detail[name][:6]}")

    print()
    print("6. COORDINATE OVERLAPS")
    ov = 0
    ovc = []
    for name, c in chapters.items():
        pos = collections.Counter()
        for q in c["quests"]:
            pos[(str(q.get("x")), str(q.get("y")))] += 1
        n = sum(v - 1 for v in pos.values() if v > 1)
        if n:
            ov += n
            ovc.append((name, n))
    print(f"  {ov} overlapping quest positions across {len(ovc)} chapters")
    for n, k in sorted(ovc, key=lambda t: -t[1])[:15]:
        print(f"    {n:24s} {k}")

    print()
    print("7. SIZE")
    lo, hi = pack["target_min"], pack["target_max"]
    sizes = sorted((len(c["quests"]), n) for n, c in chapters.items())
    print(f"  total quests {sum(s for s, _ in sizes)} across {len(sizes)} chapters")
    print(f"  chapters under {lo}:  {sum(1 for s, _ in sizes if s < lo)}")
    print(f"  chapters {lo}-{hi}:     {sum(1 for s, _ in sizes if lo <= s <= hi)}")
    print(f"  chapters over {hi}:   {sum(1 for s, _ in sizes if s > hi)}")
    need = sum(max(0, lo - s) for s, _ in sizes)
    print(f"  quests needed to bring every chapter to {lo}: {need}")


if __name__ == "__main__":
    main()
