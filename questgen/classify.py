"""Turn a flat list of item ids into ordered families of quest-sized groups."""
import re
import names as itemnames

# Tier vocabularies, cheapest first. An item matching a later word sorts later.
TIERS = [
    "starter creative_placeholder",
    "basic simple crude rough small tier_1 tier1 t1 lv mk1 mk_1 i wood wooden stone copper tin lead",
    "hardened improved standard normal medium tier_2 tier2 t2 mv mk2 mk_2 ii iron bronze steel silver",
    "reinforced advanced blazing large tier_3 tier3 t3 hv mk3 mk_3 iii gold electrum invar signalum",
    "resonant niotic elite energetic tier_4 tier4 t4 ev mk4 mk_4 iv diamond enderium lumium",
    "spirited nitro ultimate supreme creative absolute tier_5 tier5 t5 iv2 mk5 mk_5 v netherite draconic awakened",
]
TIER_OF = {}
for lvl, words in enumerate(TIERS):
    for w in words.split():
        TIER_OF.setdefault(w, lvl)

CATEGORIES = [
    # "raw_" only counts when the whole id is raw_<material>; raw_gear_stamp
    # is a stamp, not an ore product.
    ("ore", r"(^|_)ore($|_)|^raw_[a-z]+$|^raw_[a-z]+_block$"),
    ("material", r"(^|_)(ingot|nugget|dust|plate|gear|rod|wire|foil|shard|crystal|gem|alloy|sheet|rivet|ring|bolt|clump|chunk|fragment|essence|powder)($|_)"),
    ("storage_block", r"(^|_)(block)$"),
    ("machine", r"(^|_)(furnace|crusher|smelter|pulverizer|generator|reactor|press|mixer|assembler|factory|centrifuge|refinery|extractor|infuser|compressor|separator|dynamo|turbine|boiler|forge|kiln|smeltery|fabricator|processor|macerator|electrolyzer|distiller|condenser|crystallizer|manufactory|workbench|altar|pedestal|table|station|controller|core|engine|pump|collector|harvester|planter|miner|drill|quarry|laser|charger|energizer|activator|crafter|automator)($|_)"),
    ("transfer", r"(^|_)(cable|pipe|conduit|duct|wire|channel|node|connector|relay|router|junction|bus|interface|import|export|terminal)($|_)"),
    ("storage", r"(^|_)(cell|tank|barrel|drum|chest|crate|box|bag|backpack|satchel|pouch|silo|vault|locker|container|reservoir|capacitor|battery|accumulator)($|_)"),
    ("tool", r"(^|_)(pickaxe|axe|shovel|spade|sword|hoe|shears|hammer|excavator|scythe|sickle|wrench|screwdriver|multitool|saw|knife|dagger|paxel|drill_head)($|_)"),
    ("armor", r"(^|_)(helmet|chestplate|leggings|boots|armor|shield|cap|tunic|pants|greaves|robe|mask|crown|hood)($|_)"),
    ("arcane", r"(^|_)(spell|rune|glyph|sigil|focus|wand|staff|scroll|tome|grimoire|charm|talisman|amulet|orb|totem|ritual|catalyst|reagent|sigil|phial|vial|elixir|brew|incense)($|_)"),
    ("farming", r"(^|_)(seed|seeds|sapling|crop|flower|bulb|spore|fertilizer|compost|soil|pot|planter)($|_)"),
    ("food", r"(^|_)(bread|stew|soup|pie|cake|cookie|sandwich|salad|roast|steak|jerky|juice|tea|coffee|meal|snack|dumpling|pasta|rice|curry)($|_)"),
    ("mobdrop", r"(^|_)(heart|eye|scale|hide|pelt|fang|claw|horn|bone|blood|soul|spirit|feather|wing|tail|skull)($|_)"),
    ("decor", r"(^|_)(slab|stairs|wall|fence|gate|door|trapdoor|pane|carpet|lamp|lantern|banner|pillar|column|tile|brick|bricks|planks|log|leaves|sign)($|_)"),
]
CATEGORY_RE = [(k, re.compile(v)) for k, v in CATEGORIES]

# Categories we do not want to build quests around - too numerous, too dull.
SKIP_CATS = {"decor"}

SKIP_ID = re.compile(
    r"(^|_)(spawn_egg|debug|test|dummy|placeholder|creative_tab|barrier|command|"
    r"structure_void|jigsaw|light_block|air|filled_map|written_book)($|_)"
)


def category(item_id, name):
    path = item_id.split(":", 1)[1]
    for key, rx in CATEGORY_RE:
        if rx.search(path):
            return key
    return "item"


def tier(item_id):
    path = item_id.split(":", 1)[1]
    best = None
    for tok in re.split(r"[_/]", path):
        if tok in TIER_OF:
            lvl = TIER_OF[tok]
            best = lvl if best is None else max(best, lvl)
    return best


TIER_TOKENS = set(TIER_OF)


# Worldgen and cosmetic variants of one thing. Stripping these keeps
# uraninite ore, its deepslate form and its dense/poor variants in a single
# family instead of scattering them across four near-identical quests.
VARIANTS = {
    "deepslate", "nether", "end", "dense", "poor", "rich", "sparse", "normal",
    "windswept", "waxed", "exposed", "weathered", "oxidized", "cut", "smooth",
    "polished", "chiseled", "cracked", "mossy", "inverted", "horizontal",
}


def stem(item_id):
    """Family key: the id with tier, colour and variant words stripped out."""
    path = item_id.split(":", 1)[1]
    toks = [t for t in re.split(r"[_/]", path)
            if t and t not in TIER_TOKENS and t not in COLOURS and t not in VARIANTS]
    return "_".join(toks) or path


COLOURS = {
    "white", "orange", "magenta", "light_blue", "yellow", "lime", "pink", "gray",
    "grey", "light_gray", "silver", "cyan", "purple", "blue", "brown", "green",
    "red", "black", "rainbow", "dark", "light",
}


def families(ids, names, allow_decor=False):
    """Group ids into families, each ordered cheapest-first.

    Decoration is normally skipped - forty stair variants make forty dull
    quests. A chapter *about* a decoration mod has nothing else to work with,
    so those pass allow_decor and get their slabs and lanterns back.
    """
    fam = {}
    for i in ids:
        path = i.split(":", 1)[1]
        if SKIP_ID.search(path) or not itemnames.obtainable(i):
            continue
        cat = category(i, names.get(i, path))
        if cat in SKIP_CATS and not allow_decor:
            continue
        fam.setdefault((stem(i), cat), []).append(i)
    out = []
    for (st, cat), members in fam.items():
        members.sort(key=lambda i: (tier(i) if tier(i) is not None else 99, len(i), i))
        out.append(dict(stem=st, cat=cat, items=members))
    return out


# Ordering of categories through a chapter: raw inputs first, endgame last.
CAT_ORDER = {
    "ore": 0, "material": 1, "farming": 2, "mobdrop": 3, "food": 4,
    "storage_block": 5, "storage": 6, "transfer": 7, "machine": 8,
    "tool": 9, "armor": 10, "arcane": 11, "item": 12,
}


def sort_families(fams):
    def key(f):
        t = min((tier(i) for i in f["items"] if tier(i) is not None), default=2)
        return (CAT_ORDER.get(f["cat"], 12), t, -len(f["items"]), f["stem"])
    return sorted(fams, key=key)
