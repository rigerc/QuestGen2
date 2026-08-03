"""The pack's biomes and dimensions, as the running game had them.

Biomes are a datapack registry. Nothing static knows what a pack's biome list
is - a datapack can add one, a config can switch a worldgen mod's whole set
off, and the jar looks identical either way. Neither does any jar say which
dimension a biome is in: that is a property of the chunk generator that can
place it, not of the biome, so the dump reads it off each loaded level's biome
source and hands the answer over already inverted.

What this module adds on top is grouping. A visit-every-biome chapter that
lists 400 biomes in registry order is unreadable; grouped by dimension and
then by what kind of place it is - forests, mountains, oceans - it reads like
a travel guide, and the `is_*` biome tags say which is which.
"""
import json, functools
import config


def _pack():
    return config.pack()


def biome_dump_path():
    return _pack().biome_dump_path()


def dimension_dump_path():
    return _pack().dimension_dump_path()


@functools.lru_cache(maxsize=None)
def biomes():
    """biome id -> {temperature, precipitation, tags, dimensions}."""
    path = biome_dump_path()
    if not path:
        return {}
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    if not isinstance(raw, dict):
        return {}
    out = {}
    for bid, rec in raw.items():
        if not isinstance(rec, dict):
            continue
        rec = dict(rec)
        rec.setdefault("tags", [])
        rec.setdefault("dimensions", [])
        try:
            rec["temperature"] = float(rec.get("temperature") or 0)
        except (TypeError, ValueError):
            rec["temperature"] = 0.0
        out[bid] = rec
    return out


@functools.lru_cache(maxsize=None)
def dimensions():
    """dimension id -> {has_ceiling, has_skylight, ..., biomes}."""
    path = dimension_dump_path()
    if not path:
        return {}
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    if not isinstance(raw, dict):
        return {}
    return {d: dict(rec) for d, rec in raw.items() if isinstance(rec, dict)}


# --- where a biome is -----------------------------------------------------

# When no generator claims a biome, its tags are the next best answer. These
# are the vanilla and Forge conventions, in the order a biome would carry
# them.
DIM_TAGS = [
    ("minecraft:the_nether", ("is_nether", "in_nether")),
    ("minecraft:the_end", ("is_end", "in_the_end")),
    ("minecraft:overworld", ("is_overworld", "in_overworld")),
]


def dimension_of(bid, rec):
    """The dimension a biome generates in, or None if nothing places it.

    A biome can be reachable from more than one dimension; the first is the
    one the quest is filed under, because a quest saying "go to the Nether and
    find this" only needs to name somewhere it is.
    """
    dims = rec.get("dimensions") or []
    if dims:
        # Prefer the overworld when a biome is in several - it is the one a
        # player can reach without a portal.
        for d in dims:
            if d.endswith(":overworld"):
                return d
        return dims[0]
    tags = [t.split("/")[-1].split(":")[-1] for t in rec.get("tags", [])]
    for dim, hints in DIM_TAGS:
        if any(h in tags for h in hints):
            return dim
    return None


def placed(bid, rec):
    """Can a player actually stand in this biome?

    A biome no generator can place is a biome a quest must not ask for. Mods
    ship them - a leftover, or one gated behind a config the pack turned off -
    and `is_overworld` on such a biome is a claim about intent, not about
    where it is.
    """
    return bool(rec.get("dimensions"))


# --- what kind of place it is ----------------------------------------------

# Read off the `is_*` biome tags, most specific first: a biome is tagged both
# `is_forest` and `is_overworld`, and only the first says anything about what
# it looks like. Ordered so the more evocative grouping wins where a biome
# carries several - a mushroom island is an island before it is rare.
FAMILIES = [
    ("Oceans", ("is_ocean", "is_deep_ocean", "is_beach", "is_coast")),
    ("Rivers and Swamps", ("is_river", "is_swamp", "is_wet")),
    ("Mountains and Peaks", ("is_mountain", "is_peak", "is_slope", "is_hill")),
    ("Caves", ("is_cave", "is_underground")),
    ("Forests", ("is_forest", "is_jungle", "is_lush", "is_woods")),
    ("Deserts and Wastes", ("is_desert", "is_badlands", "is_wasteland",
                            "is_sandy", "is_dry", "is_barren")),
    ("Snow and Ice", ("is_snowy", "is_icy", "is_cold", "is_frozen")),
    ("Plains and Meadows", ("is_plains", "is_meadow", "is_savanna",
                            "is_grassland", "is_sparse")),
    ("Mushrooms and Oddities", ("is_mushroom", "is_rare", "is_magical",
                                "is_spooky", "is_dead")),
    ("The Nether", ("is_nether", "in_nether")),
    ("The End", ("is_end", "in_the_end")),
]


def family(bid, rec):
    """A readable grouping for a biome, from its tags then its name."""
    tags = {t.split("/")[-1].split(":")[-1] for t in rec.get("tags", [])}
    for label, keys in FAMILIES:
        if tags & set(keys):
            return label
    # No usable tag - fall back to the id, which is usually descriptive.
    path = bid.split(":", 1)[-1]
    for label, keys in FAMILIES:
        if any(k[3:] in path for k in keys):
            return label
    return "Elsewhere"


def temperature_word(rec):
    t = rec.get("temperature", 0.0)
    if t <= 0.0:
        return "freezing"
    if t < 0.4:
        return "cold"
    if t < 0.9:
        return "temperate"
    if t < 1.5:
        return "warm"
    return "scorching"


# --- dimensions -----------------------------------------------------------

def dimension_word(rec):
    """One phrase describing a dimension, from its type flags."""
    if rec.get("has_ceiling") and rec.get("ultrawarm"):
        return "a roofed, burning place where water boils"
    if rec.get("has_ceiling"):
        return "a closed world with a roof over it"
    if not rec.get("has_skylight"):
        return "a sunless place"
    if rec.get("ultrawarm"):
        return "hot enough that water will not stay put"
    if not rec.get("natural"):
        return "somewhere the usual rules do not hold"
    return "a world of its own"


def travel_note(rec):
    """The practical warning worth putting in a quest description."""
    notes = []
    if rec.get("bed_works") is False:
        notes.append("beds explode")
    if rec.get("respawn_anchor_works") is False and rec.get("bed_works") is False:
        notes.append("there is no respawn point to set")
    if rec.get("piglin_safe") is False:
        notes.append("piglins will turn on you without gold")
    scale = rec.get("coordinate_scale")
    if isinstance(scale, (int, float)) and scale and scale != 1:
        notes.append(f"one block here is {scale:g} out there")
    return notes


VANILLA_ORDER = ["minecraft:overworld", "minecraft:the_nether",
                 "minecraft:the_end"]


def ordered_dimensions():
    """Dimensions in the order a player meets them, vanilla first."""
    d = dimensions()
    first = [x for x in VANILLA_ORDER if x in d]
    rest = sorted(x for x in d if x not in first)
    return [(x, d[x]) for x in first + rest]
