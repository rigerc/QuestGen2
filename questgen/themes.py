"""The themes generated chapters are filed under, and the groups they live in.

A pack that already has chapter groups keeps them: new ones are appended and
numbered on from whatever is there, so the hand-curated spine at the top of
the quest screen stays at the top. A pack with no groups at all gets these
seven and nothing else.

Group *titles* are the only stable handle. FTB Quests parses a group id as a
signed Java long and quietly mints a replacement for anything that overflows,
so matching a group by id across a reload is unreliable in a way matching it
by title is not - and the numeric prefix and colour code are cosmetic, so the
match is on the label alone.
"""
import re, collections
import classify

# key, label, Minecraft colour code
THEMES = [
    ("tech",        "Tech & Machines",       "b"),
    ("magic",       "Magic & Ritual",        "d"),
    ("adventure",   "Adventure & Combat",    "2"),
    ("exploration", "Worlds & Exploration",  "3"),
    ("food",        "Food & Farming",        "a"),
    ("building",    "Building & Decoration", "e"),
    ("misc",        "Odds & Ends",           "7"),
]

KEYS = [k for k, _, _ in THEMES]
LABEL = {k: l for k, l, _ in THEMES}
COLOUR = {k: c for k, _, c in THEMES}

# Name hints run first - a mod called "Nether Descent" is an exploration mod
# whatever its item mix says.
NAME_HINTS = [
    ("exploration", r"biome|dimension|world|wild|overworld|nether|end_|_end$|aether|"
                    r"cave|structure|ruin|dungeon|island|realm|expansion|explor|"
                    r"terrain|region|atmospher|tropic|environment|prehistor|starlight"),
    ("food", r"delight|food|crop|farm|kitchen|cook|brew|drink|tea|coffee|fruit|"
             r"veggie|pam|culinar|bake|harvest|cuisine"),
    ("building", r"deco|furnit|chisel|wallpaper|lantern|shelv|carved|aesthetic|"
                 r"redeco|cozy|vintage|architect|paint|roof|handcraft|building|bbb"),
    ("magic", r"magic|arcane|spell|rune|ritual|witch|sorcer|eldritch|occult|astral|"
              r"soul|spirit|enchant|alchem|hex|goety|mystic"),
    ("tech", r"tech|machine|energy|power|reactor|automat|logistic|pipe|cable|"
             r"industrial|factory|engineer|mekanism|create|solar|car$|vehicle"),
    ("adventure", r"mob|boss|combat|weapon|sword|gun|monster|beast|creature|hunt|"
                  r"arrow|bow|armor|shield|dino|security|valhelsia"),
]

# Category mix -> theme, as a share of the items we could actually classify.
# The generic "item" bucket is excluded from the denominator, otherwise every
# mod looks like 70% unclassified and no rule ever fires.
THEME_RULES = [
    ("building", {"decor", "storage_block"}, 0.55),
    ("food", {"food", "farming"}, 0.35),
    ("adventure", {"armor", "tool", "mobdrop"}, 0.40),
    ("magic", {"arcane"}, 0.15),
    ("tech", {"machine", "transfer", "storage"}, 0.30),
    ("building", {"decor"}, 0.35),
]


def theme_for(mod, display, ids, names):
    """Which group a mod's chapter belongs in."""
    blob = f"{mod} {display}".lower()
    for theme, rx in NAME_HINTS:
        if re.search(rx, blob):
            return theme
    cats = collections.Counter()
    for i in ids:
        cats[classify.category(i, names.get(i, i))] += 1
    total = sum(v for k, v in cats.items() if k != "item") or 1
    for theme, keys, frac in THEME_RULES:
        if sum(cats[k] for k in keys) / total >= frac:
            return theme
    return "misc"


# --- group titles ---------------------------------------------------------

_CODE = re.compile(r"§.")
_NUM = re.compile(r"^\s*\d+\s*[▪.:|-]?\s*")


def plain(title):
    """A group title with the decoration taken off, for comparing.

    Strips colour codes, the numeric prefix that orders the list, and the
    backslash FTB requires in front of a literal ampersand.
    """
    if not isinstance(title, str):
        return ""
    return _NUM.sub("", _CODE.sub("", title).replace("\\&", "&")).strip()


def title_for(key, position):
    """`§b6 ▪ Tech \\& Machines` - coloured, numbered, ampersand escaped.

    The escape is not decoration. FTB's text parser reads `&` as a colour-code
    prefix and rejects the string with "Invalid formatting! You must escape
    whitespace after & with \\&"; a chapter group that fails to parse takes
    every chapter pointing at it with it.
    """
    return f"§{COLOUR[key]}{position} ▪ {LABEL[key].replace('&', chr(92) + '&')}"


def find(groups, key):
    """The existing group for a theme, matched on its label."""
    want = LABEL[key].lower()
    for g in groups:
        if plain(g.get("title", "")).lower() == want:
            return g
    for g in groups:
        if want in plain(g.get("title", "")).lower():
            return g
    return None


def ensure(doc, keys, mint_id):
    """key -> group id, creating any group the pack does not have yet.

    `doc` is the parsed chapter_groups.snbt, edited in place. `mint_id` makes
    an id FTB will accept. Groups already present keep their title untouched,
    including whatever numbering and colours the pack author chose.
    """
    groups = doc.setdefault("chapter_groups", [])
    out = {}
    for key in keys:
        g = find(groups, key)
        if g is None:
            g = collections.OrderedDict(
                [("id", mint_id("group|" + key)),
                 ("title", title_for(key, len(groups) + 1))])
            groups.append(g)
        out[key] = g["id"]
    return out


def key_of(title):
    """Theme key for an existing group title, or None."""
    p = plain(title).lower()
    for key, label, _ in THEMES:
        if label.lower() in p:
            return key
    return None
