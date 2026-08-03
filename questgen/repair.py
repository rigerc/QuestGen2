"""Repair generated quests in place: unregistered items, and titles that
were never names.

This edits `config/ftbquests/quests/chapters/` rather than regenerating it.
Quest ids, task ids, reward ids, positions and dependencies survive, so
anyone mid-playthrough keeps their progress - only `item`, `icon`, `title`
and `description` move.

What it fixes

  items    an id with no evidence of being registered is a lang key that was
           mistaken for an item. It is recovered to the real sibling it was
           standing in for where one exists - growth_totem_tooltip ->
           growth_totem, powah:blazing_crystal -> powah:crystal_blazing,
           colossalchests:chest_wall -> chest_wall_wood - and otherwise
           replaced with an unclaimed item from the chapter's own mods. A
           quest left with nothing real to ask for is removed and anything
           depending on it is rewired past it. An id that *is* registered but
           that no player can obtain - an example item, a debug wand, a JEI
           tab icon - is swapped out the same way.

  titles   a generated title is a pure function of the item names, so a
           title that still matches what the old code would have produced
           can be safely recomputed. That clears "Alchemical Sulfur %s",
           tooltips-as-titles and "Terracotta Brickses" without touching the
           titles someone chose - the small-mod quests named after their mod
           do not match, so they are left alone.

  names    four chapters and the odd quest are titled with a raw mod id,
           because those mods' mods.toml repeats the id where a display name
           belongs. The mod's creative tab name is used instead.

Hand-written quests (present in chapters_pristine/) keep their titles and
descriptions; only an unregistered item is touched, and only when a real
replacement is certain.

Run with --write to apply. Without it, prints what it would change.
"""
import snbt, classify, phrasing, names, config, modmap
import glob, os, sys, re, collections

# Lang-key tails that mark a phantom id; stripping one often lands on the
# real item the quest was reaching for.
TAILS = ["_entity_block_effect", "_block_effect", "_brew_desc", "_tooltip",
         "_description", "_separator", "_subtitle", "_effect", "_message",
         "_usage", "_desc", "_info", "_hint", "_lore", "_text", "_note"]

NUMTAIL = re.compile(r"_\d+$")
IDLIKE = re.compile(r"[a-z0-9_]+")
CODE = re.compile(r"[§&][0-9a-fk-orA-FK-OR]")


def load_pristine():
    """Quest ids that were hand-written, so repair leaves their text alone.

    A pack questgen has never generated for has no snapshot; every quest in
    the book then counts as hand-written, which is the right default - it
    means repair fixes broken item ids and touches nothing else.
    """
    orig = config.pack().pristine
    if not os.path.isdir(orig):
        return None                     # no snapshot: assume nothing generated
    ids = set()
    for f in glob.glob(orig + "*.snbt"):
        c = snbt.loads(open(f, encoding="utf-8").read())
        for q in c["quests"]:
            ids.add(q["id"])
    return ids


def item_id(v):
    """The registry id, whether the field is a bare string or a full stack.

    Loading the book once makes FTB Quests rewrite any item that carries NBT
    as { Count: 1, id: "...", tag: {...} }, so both shapes are in the file.
    """
    if isinstance(v, str):
        return v
    if isinstance(v, dict):
        i = v.get("id")
        return i if isinstance(i, str) else None
    return None


def raw_display(iid):
    """The name the first pass used: whatever en_us.json said, unchecked."""
    return names._load()["lang"].get(iid) or names.pretty(iid)


def recover(iid, real, claimed, allow_claimed=False):
    """The real item a phantom id was standing in for, or None."""
    ns, path = iid.split(":", 1)

    def ok(cand):
        return (cand != iid and cand in real and names.obtainable(cand)
                and (allow_claimed or cand not in claimed))

    # 1. a lang-key tail glued onto a real item's name
    seen = path
    for _ in range(3):
        cut = None
        for t in TAILS:
            if seen.endswith(t) and len(seen) > len(t):
                cut = seen[: -len(t)]
                break
        if cut is None:
            cut = NUMTAIL.sub("", seen)
            if cut == seen:
                break
        seen = cut
        if ok(f"{ns}:{seen}"):
            return f"{ns}:{seen}"

    # 2. the mod names its variants the other way round
    #    (powah:blazing_crystal is registered as powah:crystal_blazing)
    toks = path.split("_")
    if 2 <= len(toks) <= 3:
        cands = ["_".join(toks[::-1])]
        if len(toks) == 3:
            cands += ["_".join([toks[1], toks[2], toks[0]]),
                      "_".join([toks[2], toks[0], toks[1]])]
        for c in cands:
            if ok(f"{ns}:{c}"):
                return f"{ns}:{c}"

    # 3. the id names the family, not a member of it: colossalchests:chest_wall
    #    only ever exists as chest_wall_wood, chest_wall_copper and so on.
    kids = [x for x in real
            if x.startswith(f"{ns}:{path}") and x != iid and "/" not in x
            and x in names.real_set(holdable=True) and names.obtainable(x)]
    if kids:
        kids.sort(key=lambda x: (classify.tier(x) if classify.tier(x) is not None else 99,
                                 not names.named(x), len(x), x))
        for k in kids:
            if ok(k):
                return k
        if allow_claimed:
            return kids[0]
    return None


def chapter_namespaces(c):
    ns = collections.Counter()
    for q in c["quests"]:
        for t in q.get("tasks", []):
            i = item_id(t.get("item"))
            if i and ":" in i and not i.startswith("minecraft:"):
                ns[i.split(":")[0]] += 1
    return [n for n, _ in ns.most_common()]


def build_pool(c, pickable, claimed):
    """Unclaimed real items from the mods this chapter already draws on.

    Items the pack ships no name for, and junk ids, are held back in a second
    tier rather than dropped: a chapter for a mod with thirty items runs the
    good pool dry long before it runs out of quests to fill.
    """
    good = collections.defaultdict(list)
    spare = []
    seen_names = set()
    for ns in chapter_namespaces(c):
        for i in sorted(pickable):
            if not i.startswith(ns + ":") or i in claimed:
                continue
            path = i.split(":", 1)[1]
            # An id with a slash is a model file under a subfolder
            # (tetra:blocks/hammer_break), never an item.
            if "/" in path:
                continue
            # Not even the second tier: a short chapter is better than one
            # asking for a debug wand nobody can get.
            if not names.obtainable(i):
                continue
            if classify.SKIP_ID.search(path) or not names.named(i):
                spare.append(i)
                continue
            d = names.display(i)
            if d in seen_names:
                spare.append(i)
                continue
            seen_names.add(d)
            good[classify.category(i, path)].append(i)
    return good, spare


def take(pool, cat):
    good, spare = pool
    for key in (cat, "item", "material", "decor"):
        if good.get(key):
            return good[key].pop(0)
    for key in list(good):
        if good[key]:
            return good[key].pop(0)
    if spare:
        return spare.pop(0)
    return None


TEXT_FIELDS = ("title", "subtitle", "description")


def escape_text(node):
    """Escape ampersands in every player-visible string in a chapter."""
    n = 0
    if isinstance(node, dict):
        for k, v in node.items():
            if k in TEXT_FIELDS:
                if isinstance(v, str):
                    e = phrasing.escape_amp(v)
                    if e != v:
                        node[k] = e
                        n += 1
                elif isinstance(v, list):
                    for i, line in enumerate(v):
                        if isinstance(line, str):
                            e = phrasing.escape_amp(line)
                            if e != line:
                                v[i] = e
                                n += 1
            elif isinstance(v, (dict, list)):
                n += escape_text(v)
    elif isinstance(node, list):
        for v in node:
            if isinstance(v, (dict, list)):
                n += escape_text(v)
    return n


def any_real_icon(c, real):
    """Something registered that this chapter already asks for.

    Chapters for a mod that turned out to register almost nothing run their
    replacement pool dry, and an icon still has to point at a real item, so
    fall back to the chapter's own content and then to a vanilla staple.
    """
    for q in c["quests"]:
        for t in q.get("tasks", []):
            i = item_id(t.get("item"))
            if i and i in real:
                return i
    return "minecraft:book"


def majority_cat(ids):
    if not ids:
        return "item"
    cats = collections.Counter(classify.category(i, i.split(":", 1)[1]) for i in ids)
    return cats.most_common(1)[0][0]


def is_generated_title(title, items):
    """True when `title` is exactly what the generator would have produced.

    A small-mod quest is titled after its mod ("Structure Gel API"), a
    hand-written one after whatever its author picked; neither matches, so
    neither gets rewritten.
    """
    if not title:
        return True
    raw = [raw_display(i) for i in items]
    cands = [phrasing.title_for(raw, plural=phrasing.pluralise_legacy),
             phrasing.title_for(raw)]
    return title in cands or title in [phrasing.escape_amp(c) for c in cands]


def drop_quest(c, qid):
    """Remove a quest and wire anything that depended on it past the gap."""
    q = next((x for x in c["quests"] if x["id"] == qid), None)
    if q is None:
        return
    parents = list(q.get("dependencies", []))
    c["quests"] = [x for x in c["quests"] if x["id"] != qid]
    for x in c["quests"]:
        deps = x.get("dependencies")
        if not deps or qid not in deps:
            continue
        new = [d for d in deps if d != qid]
        for p in parents:
            if p not in new and p != x["id"]:
                new.append(p)
        if new:
            x["dependencies"] = new
        else:
            x.pop("dependencies", None)


def main(write=False):
    pack = config.pack()
    CH = pack.chapters
    real = names.real_set()
    pickable = names.real_set(holdable=True)
    pristine = load_pristine()

    files = sorted(glob.glob(CH + "*.snbt"))
    if not files:
        print(f"no chapters in {CH} - nothing to repair")
        return
    chapters = {os.path.basename(f)[:-5]: snbt.loads(open(f, encoding="utf-8").read())
                for f in files}

    claimed = set()
    for c in chapters.values():
        for q in c["quests"]:
            for t in q.get("tasks", []):
                i = item_id(t.get("item"))
                if i:
                    claimed.add(i)

    mm = modmap.load(pack)
    jars_of = collections.defaultdict(list)
    for jar, mods in mm["jars"].items():
        for m in mods:
            jars_of[m].append(jar)

    stats = collections.Counter()
    log = []

    def modname(raw):
        return names.mod_display(raw, jars_of.get(raw, []),
                                 mm["display"].get(raw))

    for name, c in sorted(chapters.items()):
        pool = None
        touched = False
        doomed = []

        # Leading and trailing space is invisible in game and comes from
        # whatever the mod put in its lang file or mods.toml ("Nether
        # Skeletons "). Internal spacing is left alone - the double space in
        # "Transcendent Charge  Spell Bullet" is how Psi Tweaks spells it,
        # and the quest should read the way the item does.
        for holder in [c] + list(c["quests"]):
            t = holder.get("title")
            if isinstance(t, str) and t != t.strip():
                log.append(f"{name}: trimmed whitespace in {t!r}")
                holder["title"] = t.strip()
                stats["trimmed"] += 1
                touched = True

        # A chapter's own icon is an item too, and an intro quest's icon
        # often copies it - neither is reachable from a task list.
        cur = item_id(c.get("icon"))
        if cur and cur not in real:
            if pool is None:
                pool = build_pool(c, pickable, claimed)
            fix = (recover(cur, real, claimed, allow_claimed=True)
                   or take(pool, "item") or any_real_icon(c, real))
            if fix:
                log.append(f"{name}: chapter icon {cur} -> {fix}")
                c["icon"] = fix
                stats["icons"] += 1
                touched = True

        title = c.get("title", "")
        if IDLIKE.fullmatch(CODE.sub("", title)):
            better = modname(CODE.sub("", title))
            if better and better != title:
                log.append(f"{name}: chapter title {title!r} -> {better!r}")
                c["title"] = better
                stats["chapter_titles"] += 1
                touched = True

        for q in c["quests"]:
            tasks = [t for t in q.get("tasks", []) if t.get("type") == "item"]

            # A quest can be named after its mod rather than after an item -
            # the intro quest of a chapter, and the one-quest-per-mod entries
            # in the Small Mods chapters. Those mods whose mods.toml just
            # repeats the id come through as "wizard_tower".
            t = q.get("title", "")
            if IDLIKE.fullmatch(CODE.sub("", t)):
                better = modname(CODE.sub("", t))
                if better and better != t:
                    log.append(f"{name}: quest title {t!r} -> {better!r}")
                    q["title"] = better
                    stats["quest_mod_titles"] += 1
                    touched = True

            # Rewards are items too, and an unregistered one is a reward the
            # player can never be handed.
            for r in q.get("rewards", []):
                iid = item_id(r.get("item"))
                if not iid or iid in real:
                    continue
                fix = recover(iid, real, claimed, allow_claimed=True)
                if fix is None:
                    if pool is None:
                        pool = build_pool(c, pickable, claimed)
                    fix = take(pool, classify.category(iid, iid.split(":", 1)[1]))
                if fix is None:
                    fix = "minecraft:diamond"
                log.append(f"{name}: reward {iid} -> {fix}")
                r["item"] = fix
                stats["rewards"] += 1
                touched = True

            if not tasks:
                cur = item_id(q.get("icon"))
                if cur and cur not in real:
                    icon = recover(cur, real, claimed, allow_claimed=True) \
                        or item_id(c.get("icon"))
                    if not (isinstance(icon, str) and icon in real):
                        if pool is None:
                            pool = build_pool(c, pickable, claimed)
                        icon = take(pool, "item") or any_real_icon(c, real)
                    if isinstance(icon, str) and icon in real and icon != cur:
                        log.append(f"{name}: icon {cur} -> {icon}")
                        q["icon"] = icon
                        stats["icons"] += 1
                        touched = True
                continue

            hand = pristine is None or q["id"] in pristine
            old_items = [i for i in (item_id(t.get("item")) for t in tasks) if i]
            changed = False

            for t in tasks:
                iid = item_id(t.get("item"))
                if not iid:
                    continue
                # A generated quest asking for an example item or a debug wand
                # is as unfinishable as one asking for an id that was never
                # registered, and gets the same treatment. A hand-written one
                # is left alone: whoever wrote it may be handing the item over
                # themselves.
                if iid in real and (hand or names.obtainable(iid)):
                    continue
                if iid in real:
                    stats["items_unobtainable"] += 1
                fix = recover(iid, real, claimed, allow_claimed=hand)
                how = "recovered"
                if fix is None and not hand:
                    if pool is None:
                        pool = build_pool(c, pickable, claimed)
                    fix = take(pool, classify.category(iid, iid.split(":", 1)[1]))
                    how = "replaced"
                if fix is None:
                    t["item"] = None
                    changed = True
                    stats["items_dropped"] += 1
                    log.append(f"{name}: dropped {iid} (nothing left to swap in)")
                    continue
                t["item"] = fix
                claimed.add(fix)
                changed = True
                stats["items_" + how] += 1
                stats["hand_items" if hand else "gen_items"] += 1
                log.append(f"{name}: {iid} -> {fix} ({how})")

            # Drop emptied tasks and any duplicate the swap introduced.
            seen, keep = set(), []
            for t in q["tasks"]:
                i = item_id(t.get("item"))
                if t.get("type") == "item":
                    if i is None or i in seen:
                        changed = True
                        continue
                    seen.add(i)
                keep.append(t)
            q["tasks"] = keep
            items = [i for i in (item_id(t.get("item")) for t in keep
                                 if t.get("type") == "item") if i]

            if not items:
                doomed.append(q["id"])
                log.append(f"{name}: removing quest {q.get('title')!r} - no real items")
                stats["quests_removed"] += 1
                touched = True
                continue

            if (item_id(q.get("icon")) or "") not in real and items:
                q["icon"] = items[0]
                changed = True

            if changed:
                touched = True
            if hand:
                continue

            disp = [names.display(i) for i in items]
            cat = majority_cat(items)

            if changed or is_generated_title(q.get("title"), old_items):
                # Escaped here rather than left to escape_text below, so a
                # title that is already correct compares equal and the run
                # stays idempotent instead of reporting a change every time.
                new = phrasing.escape_amp(phrasing.title_for(disp))
                if new and new != q.get("title"):
                    log.append(f"{name}: title {q.get('title')!r} -> {new!r}")
                    q["title"] = new
                    stats["titles"] += 1
                    touched = True

            if changed or stale_desc(q.get("description"), old_items, disp):
                phrasing.reset_recent()
                q["description"] = describe(q, disp, cat)
                stats["descriptions"] += 1
                touched = True

        for qid in doomed:
            drop_quest(c, qid)

        esc = escape_text(c)
        if esc:
            stats["ampersands"] += esc
            touched = True

        if touched:
            stats["chapters"] += 1
            if write:
                with open(CH + name + ".snbt", "w", encoding="utf-8") as f:
                    f.write(snbt.dumps(c) + "\n")

    gpath = pack.groups_file
    groups = (snbt.loads(open(gpath, encoding="utf-8").read())
              if os.path.exists(gpath) else {})
    gesc = 0
    for grp in groups.get("chapter_groups", []):
        e = phrasing.escape_amp(grp.get("title", ""))
        if e != grp.get("title"):
            log.append(f"chapter_groups: {grp['title']!r} -> {e!r}")
            grp["title"] = e
            gesc += 1
    if gesc:
        stats["ampersands"] += gesc
        if write:
            with open(gpath, "w", encoding="utf-8") as f:
                f.write(snbt.dumps(groups) + "\n")

    for line in log:
        print(line)
    print()
    for k in ("chapters", "chapter_titles", "quest_mod_titles", "items_recovered",
              "items_replaced", "items_dropped", "items_unobtainable",
              "hand_items", "gen_items",
              "rewards", "icons", "trimmed", "ampersands", "quests_removed", "titles", "descriptions"):
        print(f"  {k:18s} {stats[k]}")
    print("\n(dry run - pass --write to apply)" if not write else "\nwritten")


def describe(q, disp, cat):
    """Keep a small-mod quest's "From <mod>: ..." shape; otherwise a template."""
    old = q.get("description") or []
    first = old[0] if isinstance(old, list) and old else ""
    m = re.match(r"From ([^:]+):", first)
    if m:
        return phrasing.wrap(phrasing.escape_amp(
            f"From {m.group(1)}: {phrasing.listing(disp)}."))
    return phrasing.wrap(phrasing.escape_amp(phrasing.describe(disp, cat, q["id"])))


def stale_desc(desc, old_items, disp):
    """True when the description quotes a name the pack never actually shows."""
    if not desc:
        return True
    text = " ".join(desc) if isinstance(desc, list) else str(desc)
    if "%" in text or "§" in text:
        return True
    for i in old_items:
        # Compare the forms that actually reach the page. "Gene Sample (%s)"
        # and "Maple Sapling " both come out as the name already in the
        # description, so neither makes it stale.
        raw = _bare(raw_display(i))
        new = _bare(names.display(i))
        if raw and raw not in new and raw in text:
            return True
    return False


def _bare(s):
    return phrasing.strip_paren(s.strip().strip(".,;:!?")).strip()


if __name__ == "__main__":
    main(write="--write" in sys.argv)
