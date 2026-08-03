"""Titles and descriptions for generated quests.

Everything here works off the real display names pulled from the pack, so a
quest reads as though someone looked at the item rather than at its id.
"""
import re, hashlib

PLURAL_OK = re.compile(r"[a-z]$")

# FTB Quests reads "&" as a colour-code prefix and rejects the string with
# "Invalid formatting! You must escape whitespace after & with \&". Every
# ampersand in this pack is the English word, so every one needs escaping.
_LOOSE_AMP = re.compile(r"(?<!\\)&")


def escape_amp(s):
    """Escape ampersands for FTB's text parser. Safe to run twice."""
    if not isinstance(s, str) or "&" not in s:
        return s
    return _LOOSE_AMP.sub(r"\\&", s)


def _h(seed, n):
    return int(hashlib.md5(seed.encode()).hexdigest(), 16) % n


def common_tail(names):
    """Longest shared trailing word run, e.g. ['Lead Plate','Iron Plate'] -> 'Plate'."""
    if len(names) < 2:
        return None
    split = [n.split() for n in names]
    tail = []
    for i in range(1, min(len(s) for s in split) + 1):
        word = split[0][-i]
        if all(s[-i] == word for s in split):
            tail.insert(0, word)
        else:
            break
    return " ".join(tail) if tail else None


def common_head(names):
    if len(names) < 2:
        return None
    split = [n.split() for n in names]
    head = []
    for i in range(min(len(s) for s in split)):
        word = split[0][i]
        if all(s[i] == word for s in split):
            head.append(word)
        else:
            break
    return " ".join(head) if head else None


def pluralise(word):
    # Most item names that end in "s" are already plural - Bricks, Seeds,
    # Stairs, Planks - and the rest are mass or Latin nouns where the -es
    # form reads worse than leaving it alone (Glass, Cactus, Lens). Either
    # way "Brickses" is never the answer.
    if word.endswith("s"):
        return word
    if word.endswith(("x", "ch", "sh")):
        return word + "es"
    if word.endswith("fe"):
        return word[:-2] + "ves"
    if word.endswith("f") and not word.endswith(("ff", "oof", "ief")):
        return word[:-1] + "ves"
    if word.endswith("y") and not word.endswith(("ay", "ey", "oy", "uy")):
        return word[:-1] + "ies"
    return word + "s"


def pluralise_legacy(word):
    """The pre-fix rule, kept so a repair pass can tell a title it generated
    ("Terracotta Brickses") from one someone wrote by hand."""
    if word.endswith(("s", "x", "ch", "sh")):
        return word + "es"
    if word.endswith("y") and not word.endswith(("ay", "ey", "oy", "uy")):
        return word[:-1] + "ies"
    return word + "s"


def title_for(names, cat=None, seed=None, plural=pluralise):
    """A short human title for a quest covering these item names."""
    if len(names) == 1:
        # Keep the qualifier - "Energizing Rod (Blazing)" is the only thing
        # telling this quest apart from the five other Energizing Rod quests.
        return names[0]
    tail = common_tail(names)
    if tail:
        last = tail.split()[-1]
        return " ".join(tail.split()[:-1] + [plural(last)]).strip()
    head = common_head(names)
    if head:
        return head.strip()
    base = strip_paren(names[0])
    return f"{base} & More"


def strip_paren(name):
    return re.sub(r"\s*\([^)]*\)\s*$", "", name).strip() or name


# One line of flavour per category, varied so a chapter does not read as a
# single sentence repeated forty times.
TEMPLATES = {
    "ore": [
        "{first} is the raw form - dig it before anything else here works.",
        "Everything downstream starts as {first} in the ground.",
        "Ore first. {first} feeds the whole chain below.",
        "Bring a decent pickaxe. {listing} do not come easily.",
        "Prospecting work: {listing}.",
        "The vein is the bottleneck. Get {first} out of the ground.",
        "{listing} - worth stripmining a layer for.",
    ],
    "material": [
        "{listing} - the parts every recipe in this chapter asks for.",
        "Stock up on {listing}; you will burn through them.",
        "{first} is a component, not a goal. Make plenty.",
        "Intermediate stock. {listing}, in quantity.",
        "Nothing here is exciting on its own, but {first} gates the rest.",
        "Feed the crafting grid: {listing}.",
        "{listing}. Keep a chest of these near the workbench.",
    ],
    "storage_block": [
        "Compressed storage. {listing} keep a chest tidy.",
        "Nine into one: {first} is the compact way to hold a stack.",
        "{listing} - the same resource, in a form that stacks.",
        "Block form is how you move {first} in bulk.",
    ],
    "storage": [
        "{listing} hold what the machines produce.",
        "Buffer the output. {first} is where it goes.",
        "Production without storage just backs up. Build {first}.",
        "{listing} - somewhere to put all of it.",
    ],
    "transfer": [
        "{listing} move it from where it is made to where it is used.",
        "Getting resources across the base is its own problem. {first} solves it.",
        "{listing}. Wiring the base together is half the build.",
        "Throughput matters more than you think. {first} handles it.",
    ],
    "machine": [
        "{first} is where the work actually happens.",
        "{listing} - the working end of this mod.",
        "Build {first} and the chapter opens up.",
        "{first}. Automation starts the moment this is running.",
        "Set up {listing} and stop doing it by hand.",
        "{first} pays for itself within an hour of running.",
    ],
    "tool": [
        "{listing} in hand. Mining gets faster from here.",
        "{first} is the upgrade you feel immediately.",
        "{listing} - better than what you are swinging now.",
        "Stop making do. {first} is the right tool.",
    ],
    "armor": [
        "{listing}. Survivability is a resource like any other.",
        "Wear {first} before you go looking for trouble.",
        "{listing} - the difference between a trip and a death.",
        "Armour up. {first} earns its cost the first time you need it.",
    ],
    "arcane": [
        "{listing} - the mod's magic vocabulary.",
        "{first} is where the arcane side of this chapter begins.",
        "{listing}. Read the book before you start improvising.",
        "Ritual work needs components. {first} is one of them.",
    ],
    "farming": [
        "{listing}. Grow the inputs instead of hunting for them.",
        "Farming beats mining once {first} is planted.",
        "{listing} - renewable, once you get the first one.",
        "Plant it, walk away, come back richer. Start with {first}.",
    ],
    "food": [
        "{listing}. Hunger is a solvable problem.",
        "Cook {first} and stop eating raw porkchops.",
        "{listing} - saturation you can rely on.",
        "Good food is cheap once the farm is running. Make {first}.",
    ],
    "mobdrop": [
        "{listing} come off things that would rather you did not have them.",
        "{first} drops from a fight, not a furnace.",
        "{listing}. Bring weapons, not a pickaxe.",
        "Hunt for it. {first} has no recipe.",
    ],
    "item": [
        "Track down {listing}.",
        "{first} - one more piece of the set.",
        "{listing}. Collect them as you go.",
        "Add {first} to the collection.",
        "{listing} - easy to miss, worth having.",
        "One more for the shelf: {listing}.",
    ],
}

_recent = []


def describe(names, cat, seed):
    """Pick a template, avoiding whatever the last two quests used."""
    tpl = TEMPLATES.get(cat, TEMPLATES["item"])
    # "Stock up on Energizing Rod; you will burn through them" reads wrong for
    # one item and right for four, so match the template to the count.
    plural = [t for t in tpl if "{listing}" in t]
    single = [t for t in tpl if "{listing}" not in t]
    if len(names) > 1 and plural:
        tpl = plural
    elif len(names) == 1 and single:
        tpl = single
    start = _h(seed, len(tpl))
    choice = tpl[start]
    for off in range(len(tpl)):
        cand = tpl[(start + off) % len(tpl)]
        if cand not in _recent:
            choice = cand
            break
    _recent.append(choice)
    del _recent[:-2]
    return choice.format(first=strip_paren(names[0]), listing=listing(names))


def reset_recent():
    _recent.clear()


def listing(names):
    names = [strip_paren(n) for n in names]
    seen, out = set(), []
    for n in names:
        if n not in seen:
            seen.add(n)
            out.append(n)
    if len(out) == 1:
        return out[0]
    if len(out) == 2:
        return f"{out[0]} and {out[1]}"
    return ", ".join(out[:-1]) + f" and {out[-1]}"


def wrap(text, width=64):
    """FTB Quests descriptions are a list of lines; keep them readable."""
    words, lines, cur = text.split(), [], ""
    for w in words:
        if cur and len(cur) + 1 + len(w) > width:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    if cur:
        lines.append(cur)
    return lines
