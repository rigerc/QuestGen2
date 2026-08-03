"""Third-pass evidence index: does this id name a real, registered item?

index2.py counts an id as solid when it is a recipe *result* or has both a
model and a blockstate. That misses two whole classes of real item - anything
obtained only from loot, and anything that exists purely to be consumed by a
recipe - while happily accepting lang keys that were never items at all
(betterarcheology:growth_totem_tooltip).

This pass reads the rest of the datapack: recipe ingredients, item tag
members, loot table drops and advancement criteria. An id that appears
nowhere in any of those, and has no model and no blockstate, is a lang key
that got mistaken for an item.

Model and blockstate are kept apart because they answer different questions.
An item model means someone can hold the thing; a blockstate on its own can
be a wall sign, a potted plant or a fluid - placed forms of something else,
with no item to put in a quest.

Writes evidence.pkl:
    model      ids with an item model
    state      ids with a blockstate
    result     recipe outputs
    ingredient recipe inputs
    tagged     members of an item tag
    loot       loot table drops
    advance    ids named by an advancement
    hard       union of all of the above
    holdable   the subset that can actually be an item in an inventory
    lang       id -> display name, for ids parsed out of en_us.json
"""
import zipfile, json, re, os, sys, pickle
from concurrent.futures import ProcessPoolExecutor

MODEL = re.compile(r"assets/([a-z0-9_.-]+)/models/item/([a-z0-9_./-]+)\.json$")
STATE = re.compile(r"assets/([a-z0-9_.-]+)/blockstates/([a-z0-9_./-]+)\.json$")
LANG = re.compile(r"assets/([a-z0-9_.-]+)/lang/en_us\.json$")
RECIPE = re.compile(r"data/([a-z0-9_.-]+)/recipes?/.*\.json$")
ITAG = re.compile(r"data/([a-z0-9_.-]+)/tags/items?/.*\.json$")
LOOT = re.compile(r"data/([a-z0-9_.-]+)/loot_tables?/.*\.json$")
ADV = re.compile(r"data/([a-z0-9_.-]+)/advancements?/.*\.json$")
KEY = re.compile(r"^(?:item|block)\.([a-z0-9_-]+)\.([a-z0-9_/.-]+)$")

ID = re.compile(r"^[a-z0-9_.-]+:[a-z0-9_./-]+$")


def walk_ids(node, keys, out):
    """Collect every string under any of `keys` anywhere in the tree."""
    stack = [node]
    while stack:
        v = stack.pop()
        if isinstance(v, dict):
            for k, x in v.items():
                if k in keys and isinstance(x, str) and ID.match(x):
                    out.add(x)
                elif k in keys and isinstance(x, list):
                    for e in x:
                        if isinstance(e, str) and ID.match(e):
                            out.add(e)
                        elif isinstance(e, (dict, list)):
                            stack.append(e)
                elif isinstance(x, (dict, list)):
                    stack.append(x)
        elif isinstance(v, list):
            stack.extend(v)


def results(d):
    out = set()
    stack = [d]
    while stack:
        v = stack.pop()
        if isinstance(v, dict):
            for k, x in v.items():
                if k in ("result", "output"):
                    if isinstance(x, str) and ID.match(x):
                        out.add(x)
                    elif isinstance(x, dict):
                        for kk in ("item", "id"):
                            if isinstance(x.get(kk), str) and ID.match(x[kk]):
                                out.add(x[kk])
                        stack.append(x)
                elif isinstance(x, (dict, list)):
                    stack.append(x)
        elif isinstance(v, list):
            stack.extend(v)
    return out


def scan(path):
    model, state, res, ing, tagged, loot, adv = (set() for _ in range(7))
    lang = {}
    try:
        z = zipfile.ZipFile(path)
    except Exception:
        return model, state, res, ing, tagged, loot, adv, lang
    with z:
        for n in z.namelist():
            m = MODEL.match(n)
            if m:
                model.add(f"{m.group(1)}:{m.group(2)}")
                continue
            m = STATE.match(n)
            if m:
                state.add(f"{m.group(1)}:{m.group(2)}")
                continue
            if LANG.match(n):
                try:
                    d = json.loads(z.read(n).decode("utf-8", "replace"))
                except Exception:
                    continue
                if isinstance(d, dict):
                    for k, v in d.items():
                        km = KEY.match(k)
                        if km and isinstance(v, str) and v:
                            lang.setdefault(f"{km.group(1)}:{km.group(2)}", v)
                continue
            for rx, sink, keys in ((RECIPE, None, None), (ITAG, tagged, {"values", "id"}),
                                   (LOOT, loot, {"name"}), (ADV, adv, {"item", "items"})):
                if not rx.match(n):
                    continue
                try:
                    d = json.loads(z.read(n).decode("utf-8", "replace"))
                except Exception:
                    break
                if rx is RECIPE:
                    res |= results(d)
                    walk_ids(d, {"item", "items"}, ing)
                else:
                    walk_ids(d, keys, sink)
                break
    return model, state, res, ing, tagged, loot, adv, lang


def build(pack=None):
    import config
    p = pack or config.pack()
    jars = [os.path.join(p.mods, f) for f in sorted(os.listdir(p.mods))
            if f.endswith(".jar")]
    vanilla = p.vanilla_jar()
    if vanilla:
        jars.append(vanilla)
    else:
        print("no vanilla jar found - minecraft: ids rest on the mods' own "
              "recipes and tags", file=sys.stderr)
    print(f"scanning {len(jars)} jars", file=sys.stderr)
    model, state, res, ing, tagged, loot, adv = (set() for _ in range(7))
    lang = {}
    with ProcessPoolExecutor(max_workers=min(8, (os.cpu_count() or 4))) as ex:
        for i, (a, s_, b, c, d, e, f, g) in enumerate(ex.map(scan, jars, chunksize=8)):
            model |= a; state |= s_; res |= b; ing |= c; tagged |= d; loot |= e; adv |= f
            for k, v in g.items():
                lang.setdefault(k, v)
            if i % 300 == 0:
                print(f"  {i}", file=sys.stderr)

    # Tag files list tag references too (#c:ingots); those are not item ids.
    tagged = {x for x in tagged if not x.startswith("#")}
    # A blockstate alone proves a block exists, not that it has an item.
    holdable = model | res | ing | tagged | loot | adv
    hard = holdable | state
    ev = dict(model=model, state=state, result=res, ingredient=ing, tagged=tagged,
              loot=loot, advance=adv, hard=hard, holdable=holdable, lang=lang)
    with open(p.state_path("evidence.pkl"), "wb") as f:
        pickle.dump(ev, f)
    for k in ("model", "state", "result", "ingredient", "tagged", "loot",
              "advance", "holdable", "hard"):
        print(f"{k:11s} {len(ev[k])}", file=sys.stderr)
    print(f"lang        {len(lang)}", file=sys.stderr)
    return ev


if __name__ == "__main__":
    build()
