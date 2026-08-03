"""What an item is called, and whether it exists at all.

Two problems the first generation pass hit, both traceable to treating an
en_us.json entry as proof of an item:

  * `item.betterarcheology.growth_totem_tooltip` is a tooltip line, not an
    item. Mods keep tooltips, descriptions and GUI strings under item-shaped
    keys, so the lang file alone invents items that were never registered.
  * a lang value is not always a name. `theurgy:alchemical_sulfur_aluminum`
    is a real item whose lang entry is the format string "Alchemical Sulfur
    %s" - the material gets substituted at runtime.

`real()` answers the first from evidence.pkl: an id counts only if the pack
ships a model, a blockstate, a recipe, a tag membership, a loot entry or an
advancement mentioning it. `display()` answers the second by rejecting
values that cannot be a name and falling back to the id.
"""
import os, re, pickle, string, zipfile, json, glob, functools
import config

_ev = None


def _pack():
    return config.pack()


def dump_path():
    """The registry dump, if the game has written one."""
    return _pack().dump_path()


def tag_dump_path():
    """The item tag dump, if the game has written one."""
    return _pack().tag_dump_path()


@functools.lru_cache(maxsize=None)
def tags():
    """tag id -> the items in it, as the running game had them bound.

    Empty when no dump has been collected. The jars carry tag *files*, which
    evidence.py already reads for its own purpose, but a tag file is a
    fragment: forge:ingots/iron is assembled from every mod that adds to it,
    minus whatever a datapack or a KubeJS script removed. This is the result.
    """
    path = tag_dump_path()
    if not path:
        return {}
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    if not isinstance(raw, dict):
        return {}
    return {t: tuple(sorted(set(members))) for t, members in raw.items()
            if members}


@functools.lru_cache(maxsize=None)
def tags_of():
    """item id -> the tags it belongs to. The dump inverted."""
    out = {}
    for t, members in tags().items():
        for i in members:
            out.setdefault(i, []).append(t)
    return {i: tuple(sorted(ts)) for i, ts in out.items()}


def tag_members(tag):
    """The items in a tag, given `forge:ingots/iron` or `#forge:ingots/iron`."""
    return tags().get(tag.lstrip("#"), ())


# Items a script registers at runtime are in no jar and no static index. The
# two sources are the pack's own KubeJS startup scripts, which say so in
# plain text, and whatever `extra_items` in pack.json names for the rest.
_CREATE = re.compile(r"""\.create\(\s*['"]([a-z0-9_.:-]+(?:/[a-z0-9_.-]+)*)['"]""")


@functools.lru_cache(maxsize=None)
def runtime_items():
    """Ids registered by the pack's scripts rather than by a mod jar."""
    p = _pack()
    out = set(p.get("extra_items") or [])
    if not p.get("runtime_registries", True):
        return out
    for js in glob.glob(os.path.join(p.kubejs, "startup_scripts", "**", "*.js"),
                        recursive=True):
        try:
            with open(js, encoding="utf-8", errors="replace") as f:
                src = f.read()
        except OSError:
            continue
        for m in _CREATE.finditer(src):
            iid = m.group(1)
            out.add(iid if ":" in iid else "kubejs:" + iid)
    return out


CODE = re.compile(r"[§&][0-9a-fk-orA-FK-OR]")
BAD_CHAR = re.compile(r"[%{}$|\n\t]")

# Lang-key suffixes that mark a string as something other than the name.
NOT_A_NAME = (
    "_tooltip", "_desc", "_description", "_info", "_hint", "_lore", "_text",
    "_effect", "_message", "_subtitle", "_note", "_usage", "_separator",
)


def _load():
    global _ev
    if _ev is None:
        p = _pack().evidence_pkl
        if not os.path.exists(p):
            raise SystemExit(
                f"no evidence index for {_pack().slug}.\n"
                f"    python3 questgen.py index --pack {_pack().root}")
        with open(p, "rb") as f:
            _ev = pickle.load(f)
    return _ev


def _gtceu_materials():
    """GTCEu builds its material items at runtime, so no jar mentions them.

    The material list does ship, as `material.gtceu.<name>` lang keys, and
    every material item id is one of those names wrapped in a TagPrefix
    template (`small_%s_dust`, `crushed_%s_ore`). Reading the templates off
    the ids GTCEu *does* prove it registers keeps this honest - it accepts
    gtceu:steel_ingot without accepting anything gtceu-shaped.

    Nothing here fires for a pack without GTCEu: no jar, no materials, no
    synthesised ids.
    """
    mods = _pack().mods
    jar = None
    if os.path.isdir(mods):
        for f in sorted(os.listdir(mods)):
            if f.startswith("gtceu") and f.endswith(".jar"):
                jar = os.path.join(mods, f)
                break
    if not jar:
        return set(), set()
    with zipfile.ZipFile(jar) as z:
        try:
            d = json.loads(z.read("assets/gtceu/lang/en_us.json").decode("utf-8", "replace"))
        except Exception:
            return set(), set()
    mats = {k.split("material.gtceu.", 1)[1] for k in d if k.startswith("material.gtceu.")}
    mats = {m for m in mats if m and "." not in m}
    return mats, set()


# GTCEu's TagPrefix id templates. Ingots are the case that forces this list
# to be written out: no jar in the pack mentions a single gtceu:*_ingot, so
# there is nothing to infer the template from, yet the pack's own configs
# name gtceu:steel_ingot and gtceu:bronze_ingot.
GTCEU_TEMPLATES = [
    ("", "_ingot"), ("hot_", "_ingot"), ("", "_nugget"), ("", "_block"),
    ("", "_dust"), ("small_", "_dust"), ("tiny_", "_dust"),
    ("impure_", "_dust"), ("pure_", "_dust"), ("dirty_", "_dust"),
    ("", "_plate"), ("dense_", "_plate"), ("double_", "_plate"),
    ("", "_foil"), ("", "_rod"), ("long_", "_rod"), ("", "_bolt"),
    ("", "_screw"), ("", "_ring"), ("", "_round"), ("", "_spring"),
    ("small_", "_spring"), ("", "_gear"), ("small_", "_gear"),
    ("", "_rotor"), ("", "_turbine_blade"), ("fine_", "_wire"),
    ("", "_gem"), ("flawed_", "_gem"), ("chipped_", "_gem"),
    ("flawless_", "_gem"), ("exquisite_", "_gem"),
    ("", "_ore"), ("raw_", ""), ("raw_", "_block"),
    ("crushed_", "_ore"), ("purified_", "_ore"), ("refined_", "_ore"),
    ("", "_shard"), ("", "_clump"), ("", "_crystal"), ("", "_frame"),
]


def _gtceu_templates(hard, lang, mats):
    """Explicit TagPrefix list, plus any template the pack demonstrably uses."""
    seen = {}
    for i in list(hard) + list(lang):
        if not i.startswith("gtceu:"):
            continue
        p = i.split(":", 1)[1]
        for m in mats:
            k = p.find(m)
            while k != -1:
                pre, post = p[:k], p[k + len(m):]
                if (not pre or pre.endswith("_")) and (not post or post.startswith("_")):
                    seen[(pre, post)] = seen.get((pre, post), 0) + 1
                k = p.find(m, k + 1)
    # A template GTCEu only produced once or twice is coincidence, not a prefix.
    return set(GTCEU_TEMPLATES) | {t for t, n in seen.items() if n >= 20}


_real = {}


def real_set(holdable=False):
    """Ids with hard evidence of being registered.

    A live registry dump ends the argument: it is the item registry, so every
    id in it is real and holdable and nothing outside it is. The jar evidence
    below is only the fallback, and it is a generous one - it cannot see that
    Connected Glass v3 registers no blocks at all, or that Ultimate Unicorn
    gates all but eight of its items behind a config.

    `holdable` (evidence mode only) drops ids known just from a blockstate - a
    wall sign, a potted plant, a fluid - things that exist in the world but
    never in a hand.
    """
    key = bool(holdable)
    if key in _real:
        return _real[key]
    path = dump_path()
    if path:
        with open(path, encoding="utf-8") as f:
            dump = json.load(f)
        s = set(dump if isinstance(dump, list) else dump) | runtime_items()
        _real[key] = s
        return s
    ev = _load()
    s = set(ev["holdable" if holdable else "hard"]) | runtime_items()
    mats, _ = _gtceu_materials()
    tmpl = _gtceu_templates(ev["hard"], ev["lang"], mats)
    for pre, post in tmpl:
        for m in mats:
            s.add(f"gtceu:{pre}{m}{post}")
    # GTCEu ships lang overrides only for material items it really registers
    # (crushed_talc_ore_ore -> "Ground Talc"), so its own lang file is
    # evidence in a way no other mod's is.
    s |= {i for i in ev["lang"] if i.startswith("gtceu:") and "." not in i}
    _real[key] = s
    return s


def real(iid):
    return iid in real_set()


# --- registered, and still not something to build a quest around -----------
#
# The registry is full of ids a player can never hold: irons_spellbooks'
# example scroll, AE2's debug cards, the icons a mod registers so JEI has
# something to draw on a category tab. They are real items by every test
# above - the game registered them - and a quest asking for one cannot be
# finished.
#
# Each word is looked for in the positions it actually turns up in.
# `test` leads or trails, because forbidden_arcanus:blood_test_tube is a real
# item and avaritia:test_sword is not; `broken` and `null` are not here at
# all, since broken_elytra and malum:null_slate are things you can hold.

JUNK_HEAD = ("example", "debug", "dev", "test", "dummy", "placeholder",
             "icon", "jei", "missing", "wip", "todo", "unused")
JUNK_TAIL = ("example", "debug", "test", "dummy", "placeholder", "icon",
             "unused", "wip", "todo")
JUNK_ANY = ("example", "placeholder", "creative_tab", "creativetab")

JUNK_ID = re.compile(
    r"^(?:%s)(?:_|$)" % "|".join(JUNK_HEAD) +
    r"|(?:^|_)(?:%s)(?:_\d+)?$" % "|".join(JUNK_TAIL) +
    r"|(?:^|_)(?:%s)(?:_|$)" % "|".join(JUNK_ANY))


def _obtain_patterns():
    """`skip_items` from pack.json, as compiled patterns.

    Ids, or ids with a `*` in them - `ae2:debug_*`, `*:creative_*`. This is
    the editorial half: which of a pack's items are out of reach is
    sometimes a decision the pack made, and this pack's own KubeJS scripts
    put a recipe on AE2's creative cells, so no rule here can assume that
    "creative" means unobtainable.
    """
    import fnmatch
    pats = _pack().get("skip_items") or []
    return [re.compile(fnmatch.translate(p)) for p in pats]


@functools.lru_cache(maxsize=None)
def _skips():
    return tuple(_obtain_patterns())


@functools.lru_cache(maxsize=None)
def obtainable(iid):
    """Could a player ever get this, or is it a developer's leftover?

    A junk-shaped id is given one way out: evidence that the pack ships a
    way to come by it. A recipe result, a loot drop or an advancement naming
    it all say someone meant this to be had - botania:placeholder is
    craftable and stays, ae2:debug_card is not and goes.
    """
    if any(p.match(iid) for p in _skips()):
        return False
    path = iid.split(":", 1)[-1]
    if not JUNK_ID.search(path):
        return True
    ev = _load()
    return (iid in ev["result"] or iid in ev["loot"] or iid in ev["advance"])


def unobtainable(ids):
    """The subset of `ids` no quest should ever ask for."""
    return {i for i in ids if not obtainable(i)}


def is_name(v):
    """Could this string be an item's display name?"""
    if not v:
        return False
    if BAD_CHAR.search(v):
        return False
    if len(v) > 56 or len(v.split()) > 7:
        return False
    if v[-1] in ".!?,:;":
        return False
    if not (v[0].isupper() or v[0].isdigit()):
        return False
    return True


ACRONYM = {
    "ae": "AE", "ae2": "AE2", "rf": "RF", "fe": "FE", "tnt": "TNT",
    "hv": "HV", "mv": "MV", "lv": "LV", "ev": "EV", "iv": "IV",
    "ii": "II", "iii": "III", "iv2": "IV", "snt": "SNT", "xp": "XP",
    "aiot": "AIOT", "gui": "GUI", "id": "ID", "np": "NP",
}


def pretty(iid):
    path = iid.split(":", 1)[-1].replace("/", " ").replace("_", " ")
    words = [ACRONYM.get(w, w.capitalize()) for w in path.split()]
    return " ".join(words)


def display(iid):
    """The item's name - never a format string, never a tooltip."""
    ev = _load()
    path = iid.split(":", 1)[-1]
    if not path.endswith(NOT_A_NAME):
        v = ev["lang"].get(iid)
        if v:
            v = CODE.sub("", v).strip()
            if is_name(v):
                return v
    return pretty(iid)


def named(iid):
    """True when the pack actually ships a name for this item.

    Without one `display` falls back to unpicking the id, which turns
    xnet:advancedcableitem into "Advancedcableitem" - readable enough to keep
    if a quest already asks for it, not good enough to choose on purpose.
    """
    return display(iid) != pretty(iid)


def names_for(ids):
    return {i: display(i) for i in ids}


# --- mod display names ---------------------------------------------------

_TAB = re.compile(r"^(?:itemgroup|creativetab|item_group|creative_tab)[._]", re.I)


def mod_display(mod, jars_of_mod, fallback=None):
    """A readable name for a mod whose mods.toml just repeats its id."""
    if fallback and fallback.lower() != mod.lower():
        return fallback
    best = None
    for jar in jars_of_mod:
        p = os.path.join(_pack().mods, jar)
        if not os.path.exists(p):
            continue
        try:
            z = zipfile.ZipFile(p)
        except Exception:
            continue
        with z:
            for n in z.namelist():
                if not n.endswith("lang/en_us.json"):
                    continue
                try:
                    d = json.loads(z.read(n).decode("utf-8", "replace"))
                except Exception:
                    continue
                if not isinstance(d, dict):
                    continue
                for k, v in d.items():
                    if not _TAB.match(k) or not isinstance(v, str) or not v:
                        continue
                    v = CODE.sub("", v).strip()
                    if not is_name(v) or v.lower() == mod:
                        continue
                    # Prefer the shortest tab name: "Cataclysm Items" and
                    # "Cataclysm Blocks" both point at "Cataclysm".
                    if best is None or len(v) < len(best):
                        best = v
    if best:
        return re.sub(r"\s+(Items|Blocks|Tab)$", "", best).strip() or best
    return pretty("x:" + mod)
