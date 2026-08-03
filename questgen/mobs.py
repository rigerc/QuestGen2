"""What the pack's mobs are, and which of them a quest can ask you to kill.

The entity dump is the only honest source here. A jar lists entity types the
way it lists items - a registry class, a lang key, a spawn egg - but nothing
in it says that `cataclysm:netherite_monstrosity` is a boss with 700 health
and `cataclysm:ignited_revenant` is a mob you meet in packs of six. Health
does say that, and health only exists at runtime.

So: no dump, no chapters. `challenges.py` says so rather than guessing.

The two questions asked of every mob:

  * is it a boss - kill it once, and the quest is the whole point
  * is it worth a quota - kill thirty, and the quest is a grind target

A boss is decided by health first, because that is the number the pack author
actually tuned. Names are a fallback for the mod that ships a 60-health boss,
and an entity tag naming it a boss beats both.
"""
import json, re, functools
import config


def _pack():
    return config.pack()


def dump_path():
    return _pack().entity_dump_path()


@functools.lru_cache(maxsize=None)
def load():
    """entity id -> {name, category, health, damage, tags, ...}.

    Empty when nothing has been collected. Records missing the fields this
    module reasons about are dropped rather than defaulted: a mob with no
    health is a mob the dump failed on, and inventing 20 for it would put it
    in the challenge chapter at a quota nobody chose.
    """
    path = dump_path()
    if not path:
        return {}
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    if not isinstance(raw, dict):
        return {}
    out = {}
    for eid, rec in raw.items():
        if not isinstance(rec, dict) or "health" not in rec:
            continue
        try:
            rec = dict(rec)
            rec["health"] = float(rec["health"])
            rec["damage"] = float(rec.get("damage") or 0)
        except (TypeError, ValueError):
            continue
        rec.setdefault("name", eid)
        rec.setdefault("category", "monster")
        rec.setdefault("tags", [])
        out[eid] = rec
    return out


# A tag that says "boss" outright. Mods that bother to declare one are right
# about their own mobs in a way a health threshold cannot be.
BOSS_TAG = re.compile(r"boss(es)?$|/boss(es)?$|:boss(es)?\b")

# Names that mean boss even at ordinary health, for the mod that ships a
# 60-health finale. Deliberately short: every word here is one that turns a
# regular mob into a boss quest if it appears by accident.
BOSS_WORD = re.compile(
    r"\b(boss|dragon|wither|warden|leviathan|titan|colossus|colossal|"
    r"harbinger|behemoth|monstrosity|overlord|archmage|elder guardian)\b")

# ...and names that mean *not* a boss however big it is. Iron golems and
# ravagers are heavy, common and not the point of anyone's quest chapter.
NOT_BOSS = re.compile(r"\b(golem|ravager|hoglin|villager|player|"
                      r"mannequin|dummy|target)\b")

BOSS_HEALTH = 100.0

# Mobs nobody should be sent to farm, whatever their category says.
SKIP = re.compile(r"\b(player|armor_stand|dummy|target|mannequin|npc|"
                  r"villager|wandering_trader|fake|test)\b")

HOSTILE_CATEGORIES = {"monster"}


_WORDS = re.compile(r"[^a-z0-9]+")


def _blob(eid, rec):
    """Id and name as plain words, so `\\b` in the patterns above works.

    `minecraft:ravager` is one word to a regex - `_` and `:` are word
    characters to Python, so `\\bravager\\b` never fires against
    `minecraft:ravager`. Everything that is not a letter or a digit becomes a
    space first.
    """
    return _WORDS.sub(" ", (eid + " " + str(rec.get("name", ""))).lower())


def is_boss(eid, rec):
    for t in rec.get("tags", []):
        if BOSS_TAG.search(t.lower()):
            return True
    blob = _blob(eid, rec)
    if NOT_BOSS.search(blob):
        return False
    if BOSS_WORD.search(blob):
        return True
    return rec["health"] >= BOSS_HEALTH


def is_killable(eid, rec):
    """Something a quest may reasonably point a player at."""
    return not SKIP.search(_blob(eid, rec)) and rec["health"] > 0


def bosses():
    d = load()
    return {e: r for e, r in d.items()
            if is_killable(e, r) and is_boss(e, r)}


def fodder():
    """Hostile, killable, and not a boss - the quota chapter's population."""
    d = load()
    return {e: r for e, r in d.items()
            if is_killable(e, r)
            and r.get("category") in HOSTILE_CATEGORIES
            and not is_boss(e, r)}


# Kill counts by how much the mob can take. A quest asking for 32 wardens is
# not a challenge, it is a refusal; one asking for 4 zombies is not a quest.
QUOTA = [(10, 48), (20, 32), (40, 16), (60, 10), (100, 6)]


def quota(rec):
    for hp, n in QUOTA:
        if rec["health"] <= hp:
            return n
    return 4


def boss_quota(rec):
    """Bosses are killed once. A weak one that only just qualifies, twice."""
    return 2 if rec["health"] < BOSS_HEALTH else 1


def spawn_egg(eid, items):
    """The mob's spawn egg, when the pack registers one - the natural icon.

    `items` is the item registry, so this never invents an id: a mod that
    ships no egg for a mob falls through to the caller's default.
    """
    ns, path = eid.split(":", 1)
    egg = f"{ns}:{path}_spawn_egg"
    return egg if egg in items else None


def namespace_counts(d):
    import collections
    return collections.Counter(e.split(":")[0] for e in d)
