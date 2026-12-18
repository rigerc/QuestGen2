#!/usr/bin/env python3
"""questgen - build an FTB Quests book from whatever a modpack has installed.

    python3 questgen.py use ~/.../Instances/My Pack     # point it at a pack
    python3 questgen.py use riven:<instance-id>          # select a Riven instance
    python3 questgen.py index                           # read the jars
    python3 questgen.py all --write                     # build the book

Every command takes `--pack <path-or-slug>`; without one it uses the pack set
by `use`, or works it out from the current directory. `questgen.py packs`
lists what it knows about.
"""
import os, shutil, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "questgen"))

import config  # noqa: E402

_OUTPUT_FORMAT = "ftb"


def _take_format_flag():
    global _OUTPUT_FORMAT
    i = 1
    while i < len(sys.argv):
        arg = sys.argv[i]
        if arg == "--format":
            if i + 1 >= len(sys.argv):
                sys.exit("--format requires ftb or boundless")
            value = sys.argv[i + 1].lower()
            del sys.argv[i:i + 2]
        elif arg.startswith("--format="):
            value = arg.split("=", 1)[1].lower()
            del sys.argv[i]
        else:
            i += 1
            continue
        if value not in ("ftb", "boundless"):
            sys.exit(f"unknown output format {value!r}; choose ftb or boundless")
        _OUTPUT_FORMAT = value


def _flag(name):
    return name in sys.argv


# --- pack management ------------------------------------------------------

def cmd_use(args):
    """Register a modpack and make it the default for later commands."""
    if not args:
        sys.exit("usage: questgen.py use <path to instance|riven:<instance-id>>")
    p = config.use(args[0])
    print(f"default pack is now {p.slug}")
    print(p.describe())


def cmd_riven(args):
    """List Riven Launcher instances discovered on this machine."""
    instances = config.riven_instances()
    if not instances:
        print("no Riven instances found")
        print("looked under", os.path.join(config.riven_data_dir() or "", "instances"))
        return
    selected = args[0] if args else None
    if selected:
        found = instances.get(selected)
        if not found:
            sys.exit(f"no Riven instance {selected!r}; run questgen.py riven")
        instances = {selected: found}
    for instance_id, found in instances.items():
        meta = found["metadata"]
        loader = meta.get("loader") or {}
        loader_text = loader.get("type", "vanilla")
        if loader.get("version"):
            loader_text += " " + loader["version"]
        print(f"{instance_id:24s} {meta.get('name', instance_id)}")
        print(f"  Minecraft {meta.get('minecraft', 'unknown')} | {loader_text}")
        print(f"  {found['root']}")
        print(f"  select: questgen.py use riven:{instance_id}")

def cmd_packs(args):
    reg = config.registered()
    if not reg:
        print("no packs registered yet - questgen.py use <path to instance>")
        return
    default = config._load_settings().get("default")
    for slug, root in sorted(reg.items()):
        mark = "*" if slug == default else " "
        gone = "" if config.looks_like_pack(root) else "   (missing)"
        print(f" {mark} {slug:28s} {root}{gone}")


def cmd_info(args):
    print(config.pack().describe())


def cmd_forget(args):
    """Drop questgen's state for a pack. Never touches the instance."""
    p = config.pack()
    if not _flag("--yes"):
        sys.exit(f"would delete {p.state}\n"
                 f"  (the pack itself is untouched)\n"
                 f"  pass --yes to go ahead")
    shutil.rmtree(p.state, ignore_errors=True)
    print(f"removed {p.state}")


# --- the pack's own files -------------------------------------------------

MIN_DATA = """{
	progression_mode: "flexible"
}
"""


def cmd_init(args):
    """Create an empty quest book, for a pack that has none.

    Only the two files FTB Quests will not start without are written, and
    only when they are missing - anything already there is left alone. The
    rest of `data.snbt` FTB fills in with its own defaults on first load.
    """
    p = config.pack()
    made = []
    if not os.path.isdir(p.chapters):
        os.makedirs(p.chapters)
        made.append(p.chapters)
    if not os.path.exists(p.groups_file):
        with open(p.groups_file, "w", encoding="utf-8") as f:
            f.write("{\n\tchapter_groups: [ ]\n}\n")
        made.append(p.groups_file)
    if not os.path.exists(p.data_file):
        with open(p.data_file, "w", encoding="utf-8") as f:
            f.write(MIN_DATA)
        made.append(p.data_file)
    p.save()
    for m in made:
        print("created", m)
    if not made:
        print("quest book already in place:", p.quests)


def cmd_index(args):
    """Read every jar: which mod owns which namespace, and what is real."""
    import modmap, evidence
    p = config.pack()
    print(f"indexing {p.slug} ({p.root})", file=sys.stderr)
    modmap.build(p)
    evidence.build(p)
    p.save()


DUMP_SCRIPT = "questgen_dump.js"


def cmd_dump(args):
    """Install, or collect, the KubeJS registry dump.

    Static analysis of the jars cannot tell a registered item from a leftover
    model or lang entry. The game can. This installs a throwaway script that
    writes the item registry out, and collects the result afterwards.
    """
    p = config.pack()
    src = os.path.join(HERE, "questgen", "resources", "dump_registry.js")
    dst = os.path.join(p.kubejs, "server_scripts", DUMP_SCRIPT)

    if _flag("--collect"):
        found = next((c for c in p.dump_candidates()[1:]  # skip our own copy
                      if os.path.exists(c)), None)
        if not found:
            sys.exit("no dump written yet. Launch the pack, load a "
                     "single-player world, wait for the '[quest dump] wrote N "
                     "items' line in chat, then quit and try again.")
        shutil.copy2(found, p.state_path("registry.json"))
        print(f"collected {found}\n       -> {p.state_path('registry.json')}")

        # Everything else the script writes lands beside the items and is
        # worth having, but none of it is worth failing the collection over:
        # every earlier dump predates these files, and the item list is what
        # the existing checks actually need.
        import names, mobs, worlds
        for which, label, reader in (
                ("item_tags", "item tags",
                 lambda: (names.tags.cache_clear(), names.tags())[1]),
                ("entities", "mobs",
                 lambda: (mobs.load.cache_clear(), mobs.load())[1]),
                ("biomes", "biomes",
                 lambda: (worlds.biomes.cache_clear(), worlds.biomes())[1]),
                ("dimensions", "dimensions",
                 lambda: (worlds.dimensions.cache_clear(),
                          worlds.dimensions())[1])):
            state_name = p.DUMPS[which][0]
            src2 = next((c for c in p.dump_candidates(which)[1:]
                         if os.path.exists(c)), None)
            if not src2:
                print(f"no {state_name} alongside it - an older dump script, "
                      f"or that walk\n  failed. Re-run `questgen.py dump` to "
                      f"install the current one.")
                continue
            shutil.copy2(src2, p.state_path(state_name))
            print(f"collected {src2}\n       -> {p.state_path(state_name)}")
            n = len(reader())
            if n:
                print(f"       {n} {label}")
            else:
                print(f"       WARNING: the {label} dump is empty. Check the "
                      f"'[quest dump]' lines in\n"
                      f"       logs/kubejs/server.log for why.")

        if os.path.exists(dst):
            os.remove(dst)
            print(f"removed {dst}")
        return

    if not os.path.isdir(p.kubejs):
        sys.exit(f"{p.slug} has no {p.kubejs} - without KubeJS, questgen "
                 f"falls back to the jar evidence index, which is inference "
                 f"rather than fact but works.")
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copy2(src, dst)
    print(f"installed {dst}\n"
          f"\n"
          f"  1. launch the pack and load a SINGLE-PLAYER world - "
          f"ServerEvents.loaded\n"
          f"     fires on the machine hosting the world, so joining a server "
          f"runs\n"
          f"     that server's scripts, not this one\n"
          f"  2. wait for '[quest dump] wrote N items' in chat, then quit\n"
          f"  3. python3 questgen.py dump --collect")


def cmd_mobs(args):
    """Read the collected entity dump.

        questgen.py mobs                    what was collected
        questgen.py mobs --bosses           what counts as a boss, and why
        questgen.py mobs minecraft:zombie   one mob's record
        questgen.py mobs zombie             mobs whose id contains this
    """
    import mobs as m
    p = config.pack()
    table = m.load()
    if not table:
        where = m.dump_path()
        if where:
            sys.exit(f"{where} has no mobs in it.\n"
                     f"    See the '[quest dump]' lines in "
                     f"{os.path.join(p.root, 'logs', 'kubejs', 'server.log')}")
        sys.exit(f"no entity dump for {p.slug}.\n"
                 f"    python3 questgen.py dump          # install the script\n"
                 f"    (load a world, then)\n"
                 f"    python3 questgen.py dump --collect")

    def line(eid, rec):
        return (f"  {eid:46s} {rec['health']:7.1f} hp  "
                f"{rec['damage']:5.1f} dmg  {rec.get('category',''):9s} "
                f"{rec.get('name','')}")

    if _flag("--bosses"):
        boss = m.bosses()
        print(f"{len(boss)} bosses of {len(table)} mobs "
              f"(health >= {m.BOSS_HEALTH:.0f}, a boss tag, or a name that "
              f"says so)\n")
        for eid, rec in sorted(boss.items(), key=lambda kv: -kv[1]["health"]):
            why = "tag" if any(m.BOSS_TAG.search(t.lower())
                               for t in rec.get("tags", [])) else \
                  "name" if m.BOSS_WORD.search(m._blob(eid, rec)) else "health"
            print(line(eid, rec) + f"   [{why}]")
        return

    if not args:
        import collections
        byns = collections.Counter(e.split(":")[0] for e in table)
        print(f"{m.dump_path()}\n")
        print(f"{len(table)} mobs   bosses {len(m.bosses())}   "
              f"hostile fodder {len(m.fodder())}")
        print("\nby namespace")
        for ns, n in byns.most_common(15):
            print(f"  {ns:28s} {n}")
        print("\ntoughest")
        for eid, rec in sorted(table.items(),
                               key=lambda kv: -kv[1]["health"])[:15]:
            print(line(eid, rec))
        return

    q = args[0]
    if q in table:
        rec = table[q]
        print(f"{q}   {rec.get('name','')}")
        for k in ("category", "health", "damage", "armor", "width", "height",
                  "summonable", "fire_immune"):
            if k in rec:
                print(f"  {k:14s} {rec[k]}")
        print(f"  {'boss':14s} {m.is_boss(q, rec)}")
        print(f"  {'kill quota':14s} "
              f"{m.boss_quota(rec) if m.is_boss(q, rec) else m.quota(rec)}")
        for t in rec.get("tags", []):
            print(f"  {'tag':14s} {t}")
        return

    hits = sorted(e for e in table if q.lower() in e.lower())
    if not hits:
        sys.exit(f"no mob matching {q!r}")
    print(f"{len(hits)} mobs matching {q!r}")
    for eid in hits[:60]:
        print(line(eid, table[eid]))


def cmd_challenges(args):
    import challenges
    challenges.main(write=_flag("--write"), write_all=_flag("--all"))


def cmd_worlds(args):
    """Read the collected biome and dimension dumps.

        questgen.py worlds                       what was collected
        questgen.py worlds minecraft:the_nether  one dimension, and its biomes
        questgen.py worlds minecraft:plains      one biome
        questgen.py worlds forest                anything matching
    """
    import worlds, collections
    p = config.pack()
    bio, dim = worlds.biomes(), worlds.dimensions()
    if not bio and not dim:
        sys.exit(f"no biome or dimension dump for {p.slug}.\n"
                 f"    python3 questgen.py dump          # install the script\n"
                 f"    (load a world, then)\n"
                 f"    python3 questgen.py dump --collect")

    if not args:
        placed = [b for b, r in bio.items() if worlds.placed(b, r)]
        print(f"{worlds.dimension_dump_path()}\n"
              f"{worlds.biome_dump_path()}\n")
        print(f"{len(dim)} dimensions   {len(bio)} biomes   "
              f"{len(placed)} of them placed by a generator")
        if bio and not dim:
            print("  the dimension walk found nothing, which is also why no "
                  "biome is placed -\n  the two come out of the same walk. See "
                  "the '[quest dump]' lines in\n  "
                  f"{os.path.join(p.root, 'logs', 'kubejs', 'server.log')}")
        print("\ndimensions")
        for did, rec in worlds.ordered_dimensions():
            print(f"  {did:44s} {len(rec.get('biomes', [])):4d} biomes  "
                  f"{worlds.dimension_word(rec)}")
        fam = collections.Counter(worlds.family(b, bio[b]) for b in placed)
        print("\nbiomes by kind")
        for label, n in fam.most_common():
            print(f"  {label:28s} {n}")
        byns = collections.Counter(b.split(":")[0] for b in bio)
        print("\nbiomes by mod")
        for ns, n in byns.most_common(12):
            print(f"  {ns:28s} {n}")
        return

    q = args[0]
    if q in dim:
        rec = dim[q]
        print(f"{q}   {worlds.dimension_word(rec)}")
        for k in ("has_ceiling", "has_skylight", "ultrawarm", "natural",
                  "bed_works", "respawn_anchor_works", "piglin_safe",
                  "min_y", "height", "coordinate_scale"):
            if k in rec:
                print(f"  {k:22s} {rec[k]}")
        for note in worlds.travel_note(rec):
            print(f"  {'note':22s} {note}")
        biomes = rec.get("biomes", [])
        print(f"  {'biomes':22s} {len(biomes)}")
        for b in biomes[:40]:
            print(f"      {b}")
        return

    if q in bio:
        rec = bio[q]
        print(f"{q}   {worlds.family(q, rec)}")
        print(f"  {'temperature':22s} {rec.get('temperature')} "
              f"({worlds.temperature_word(rec)})")
        print(f"  {'precipitation':22s} {rec.get('precipitation')}")
        print(f"  {'generates in':22s} "
              f"{', '.join(rec.get('dimensions') or ['nothing places it'])}")
        for t in rec.get("tags", []):
            print(f"  {'tag':22s} {t}")
        return

    hits = sorted([x for x in dim if q.lower() in x.lower()] +
                  [x for x in bio if q.lower() in x.lower()])
    if not hits:
        sys.exit(f"no biome or dimension matching {q!r}")
    print(f"{len(hits)} matching {q!r}")
    for x in hits[:60]:
        if x in dim:
            print(f"  {x:46s} dimension")
        else:
            where = ", ".join(bio[x].get("dimensions") or ["unplaced"])
            print(f"  {x:46s} {worlds.family(x, bio[x])}  ({where})")


def cmd_explore(args):
    import explore
    explore.main(write=_flag("--write"), all_pages=_flag("--all"))


def cmd_tags(args):
    """Read the collected item tag dump.

        questgen.py tags                      what was collected
        questgen.py tags forge:ingots/iron    the items in a tag
        questgen.py tags minecraft:iron_ingot the tags an item is in
        questgen.py tags ingots               tags whose id contains this

    One argument, three meanings, resolved in that order - a tag id and an
    item id cannot collide, and anything matching neither is a search.
    """
    import names, collections
    p = config.pack()
    table = names.tags()
    if not table:
        where = names.tag_dump_path()
        if where:
            sys.exit(f"{where} has no tags in it.\n"
                     f"    The dump script ran but its tag walk found "
                     f"nothing - see the\n"
                     f"    '[quest dump]' lines in "
                     f"{os.path.join(p.root, 'logs', 'kubejs', 'server.log')}")
        sys.exit(f"no item tag dump for {p.slug}.\n"
                 f"    python3 questgen.py dump          # install the script\n"
                 f"    (load a world, then)\n"
                 f"    python3 questgen.py dump --collect")

    def label(iid):
        try:
            return names.display(iid)
        except SystemExit:                 # no evidence index; ids will do
            return ""

    if not args:
        path = names.tag_dump_path()
        members = sum(len(v) for v in table.values())
        byns = collections.Counter(t.split(":")[0] for t in table)
        print(f"{path}\n")
        print(f"{len(table)} item tags, {members} memberships")
        print("\nby namespace")
        for ns, n in byns.most_common(15):
            print(f"  {ns:28s} {n}")
        print("\nlargest")
        for t, m in sorted(table.items(), key=lambda kv: -len(kv[1]))[:15]:
            print(f"  {t:52s} {len(m)}")
        return

    q = args[0].lstrip("#")

    if q in table:
        m = table[q]
        print(f"{q}  ({len(m)} items)")
        for i in m:
            print(f"  {i:52s} {label(i)}")
        return

    owner = names.tags_of().get(q)
    if owner:
        print(f"{q}  ({len(owner)} tags)")
        for t in owner:
            print(f"  {t:52s} {len(table[t])} items")
        return

    hits = sorted(t for t in table if q.lower() in t.lower())
    if not hits:
        sys.exit(f"no tag, item or tag id matching {q!r}")
    print(f"{len(hits)} tags matching {q!r}")
    for t in hits[:60]:
        print(f"  {t:52s} {len(table[t])} items")


# --- generation -----------------------------------------------------------

def cmd_generate(args):
    import generate
    generate.main(write=_flag("--write"))


def cmd_newchapters(args):
    import newchapters
    newchapters.main(write=_flag("--write"))


def cmd_repair(args):
    import repair
    repair.main(write=_flag("--write"))


def cmd_audit(args):
    import audit
    audit.main()


def cmd_check(args):
    import check_items  # noqa: F401  - reports on import


def cmd_lint(args):
    import lint_titles
    lint_titles.main()


def cmd_regroup(args):
    import regroup
    regroup.main()


def cmd_relink(args):
    import relink
    if not args:
        sys.exit("usage: questgen.py relink <snapshot dir> [--write]")
    relink.main(args[0], write=_flag("--write"))


def _run_all_steps(args):
    """Run the existing FTB generation pipeline in the active pack workspace."""
    p = config.pack()
    write = _flag("--write")
    steps = []
    if not os.path.exists(p.evidence_pkl) or not os.path.exists(p.modmap_pkl):
        print("no index for this pack yet - building one first")
        steps.append(("index", cmd_index))
    steps += [("generate", cmd_generate), ("newchapters", cmd_newchapters)]
    if p.entity_dump_path():
        steps.append(("challenges", cmd_challenges))
    if p.biome_dump_path() or p.dimension_dump_path():
        steps.append(("explore", cmd_explore))
    steps += [("repair", cmd_repair), ("audit", cmd_audit)]
    for name, fn in steps:
        dry = not write and name not in ("index", "audit")
        print("\n" + "=" * 70)
        print(f"== {name}" + ("   (dry run - pass --write to apply)" if dry else ""))
        print("=" * 70)
        fn(args)


def cmd_all(args):
    """Build the selected output format. Boundless uses an isolated FTB intermediate."""
    if _OUTPUT_FORMAT == "ftb":
        _run_all_steps(args)
        return

    p = config.pack()
    original_state, original_cfg = p.state, dict(p.cfg)
    os.makedirs(os.path.dirname(original_state), exist_ok=True)
    work_state = tempfile.mkdtemp(prefix=f".{p.slug}-boundless-", dir=os.path.dirname(original_state))
    # Reuse evidence and collected registries, but never FTB chapters or the
    # pristine snapshot. The intermediate book is discarded after export.
    for filename in ("pack.json", "evidence.pkl", "modmap.pkl", "registry.json",
                     "item_tags.json", "entities.json", "biomes.json", "dimensions.json"):
        source = os.path.join(original_state, filename)
        if os.path.isfile(source):
            shutil.copy2(source, os.path.join(work_state, filename))

    p.state = work_state
    p.cfg = dict(original_cfg)
    p.cfg["quests_dir"] = os.path.join(work_state, "ftbquests")
    preview = not _flag("--write")
    injected_write = preview and "--write" not in sys.argv
    if injected_write:
        # Materialize the intermediate in temporary storage for a useful
        # preview; only the final Boundless pack respects the user's --write.
        sys.argv.append("--write")
    try:
        _run_all_steps(args)
        # Keep the reusable static indexes in QuestGen's normal state folder;
        # only the generated FTB chapter workspace is disposable.
        os.makedirs(original_state, exist_ok=True)
        for filename in ("evidence.pkl", "modmap.pkl"):
            source = os.path.join(work_state, filename)
            if os.path.isfile(source):
                shutil.copy2(source, os.path.join(original_state, filename))
        import boundless
        boundless.export(p, write=not preview)
    finally:
        if injected_write:
            sys.argv.remove("--write")
        p.state, p.cfg = original_state, original_cfg
        shutil.rmtree(work_state, ignore_errors=True)


def cmd_boundless(args):
    """Export the current FTB Quests book without running generation."""
    import boundless
    boundless.export(config.pack(), write=_flag("--write"))

COMMANDS = [
    ("use", cmd_use, "point questgen at a modpack and make it the default"),
    ("packs", cmd_packs, "list the packs questgen knows about"),
    ("riven", cmd_riven, "list Riven Launcher instances (select with use riven:<id>)"),
    ("info", cmd_info, "show every path resolved for the current pack"),
    ("init", cmd_init, "create an empty quest book, for a pack with none"),
    ("index", cmd_index, "read the jars: mod map and item evidence"),
    ("dump", cmd_dump, "install / --collect the KubeJS registry dump"),
    ("tags", cmd_tags, "read the item tag dump: a tag, an item, or a search"),
    ("mobs", cmd_mobs, "read the entity dump (--bosses for the boss list)"),
    ("challenges", cmd_challenges, "kill-quota and boss chapters (--write --all)"),
    ("worlds", cmd_worlds, "read the biome and dimension dumps"),
    ("explore", cmd_explore, "biome and dimension chapters (--write --all)"),
    ("generate", cmd_generate, "expand existing chapters to target size"),
    ("newchapters", cmd_newchapters, "add chapters for mods that have none"),
    ("repair", cmd_repair, "fix an existing book in place, ids unmoved"),
    ("audit", cmd_audit, "structural check: ids, groups, links, layout"),
    ("check", cmd_check, "quest items with no evidence of existing"),
    ("lint", cmd_lint, "titles that are not titles (--desc for descriptions)"),
    ("regroup", cmd_regroup, "chapter groups: --check --save --restore --write"),
    ("relink", cmd_relink, "rebuild dependencies from a snapshot, by position"),
    ("all", cmd_all, "generate quests in FTB Quests or Boundless format (--format boundless)"),
    ("boundless", cmd_boundless, "export the current FTB Quests book as a Boundless questpack"),
    ("forget", cmd_forget, "delete questgen's state for a pack"),
]


def usage():
    print(__doc__.strip())
    print("\ncommands:")
    for name, _, help_ in COMMANDS:
        print(f"  {name:14s} {help_}")


def main():
    _take_format_flag()
    config.take_flag()                 # strip --pack before anything reads argv
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    if not args or sys.argv[1] in ("-h", "--help", "help"):
        usage()
        return 0
    cmd, rest = args[0], args[1:]
    for name, fn, _ in COMMANDS:
        if name == cmd:
            try:
                fn(rest)
            except config.PackError as e:
                sys.exit(str(e))
            return 0
    usage()
    return sys.exit(f"\nunknown command {cmd!r}")


if __name__ == "__main__":
    sys.exit(main())
