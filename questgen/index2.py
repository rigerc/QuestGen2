"""Second-pass index: ids -> display name, plus hard-evidence sets.

Adds over index_items.py:
  names   id -> English display name (from every lang file, vanilla included)
  solid   ids with hard evidence of being a real registered item
          (appears as a recipe result, or has both a blockstate and a model)
  soft    ids with only a lang key or only a model - the flux_pump class
"""
import zipfile, json, re, os, sys, pickle
from concurrent.futures import ProcessPoolExecutor

LANG = re.compile(r"assets/([a-z0-9_.-]+)/lang/en_us\.json$")
MODEL = re.compile(r"assets/([a-z0-9_.-]+)/models/item/([a-z0-9_./-]+)\.json$")
STATE = re.compile(r"assets/([a-z0-9_.-]+)/blockstates/([a-z0-9_./-]+)\.json$")
RECIPE = re.compile(r"data/([a-z0-9_.-]+)/recipes?/.*\.json$")
KEY = re.compile(r"^(?:item|block)\.([a-z0-9_.-]+)\.([a-z0-9_/-]+)$")


def results(d):
    out, stack = [], [d]
    while stack:
        v = stack.pop()
        if isinstance(v, dict):
            for k, x in v.items():
                if k in ("result", "output"):
                    if isinstance(x, str) and ":" in x:
                        out.append(x)
                    elif isinstance(x, dict):
                        for kk in ("item", "id"):
                            if isinstance(x.get(kk), str) and ":" in x[kk]:
                                out.append(x[kk])
                        stack.append(x)
                elif isinstance(x, (dict, list)):
                    stack.append(x)
        elif isinstance(v, list):
            stack.extend(v)
    return out


def scan(path):
    names, model, state, recipe = {}, set(), set(), set()
    try:
        z = zipfile.ZipFile(path)
    except Exception:
        return names, model, state, recipe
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
                if not isinstance(d, dict):
                    continue
                for k, v in d.items():
                    km = KEY.match(k)
                    if km and isinstance(v, str) and v:
                        names.setdefault(f"{km.group(1)}:{km.group(2)}", v)
                continue
            if RECIPE.match(n):
                try:
                    recipe.update(results(json.loads(z.read(n))))
                except Exception:
                    pass
    return names, model, state, recipe


def build(pack=None):
    import config
    p = pack or config.pack()
    jars = [os.path.join(p.mods, f) for f in sorted(os.listdir(p.mods))
            if f.endswith(".jar")]
    vanilla = p.vanilla_jar()
    if vanilla:
        jars.append(vanilla)
    print(f"scanning {len(jars)} jars", file=sys.stderr)
    names, model, state, recipe = {}, set(), set(), set()
    with ProcessPoolExecutor(max_workers=8) as ex:
        for i, (a, b, c, d) in enumerate(ex.map(scan, jars, chunksize=8)):
            for k, v in a.items():
                names.setdefault(k, v)
            model |= b
            state |= c
            recipe |= d
            if i % 300 == 0:
                print(f"  {i}", file=sys.stderr)

    solid = set(recipe) | (model & state)
    allids = set(names) | model | state | set(recipe)
    soft = allids - solid
    ix = dict(names=names, model=model, state=state, recipe=set(recipe),
              solid=solid, soft=soft, all=allids)
    with open(p.state_path("index2.pkl"), "wb") as f:
        pickle.dump(ix, f)
    print(f"ids {len(allids)}  named {len(names)}  solid {len(solid)}  soft {len(soft)}",
          file=sys.stderr)
    return ix


if __name__ == "__main__":
    build()
