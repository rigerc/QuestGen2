"""Map jars -> mods -> namespaces, so one mod gets one chapter.

Several of the unclaimed namespaces belong to a mod that already has a
chapter (an addon shipping under its own id) or to a mod that ships two or
three namespaces of its own. Chaptering by namespace would produce
duplicates; chaptering by mod id does not.
"""
import zipfile, os, re, json, sys, pickle
from concurrent.futures import ProcessPoolExecutor

ASSET = re.compile(r"assets/([a-z0-9_.-]+)/")
MODID = re.compile(r'^\s*modId\s*=\s*"([^"]+)"', re.M)
DISPLAY = re.compile(r'^\s*displayName\s*=\s*"([^"]+)"', re.M)


def scan(path):
    """-> (jar, [mod ids], display name, {namespaces with assets})"""
    ids, display, ns = [], None, set()
    try:
        z = zipfile.ZipFile(path)
    except Exception:
        return os.path.basename(path), ids, display, ns
    with z:
        names = z.namelist()
        for n in names:
            m = ASSET.match(n)
            if m:
                ns.add(m.group(1))
        for cand in ("META-INF/mods.toml", "META-INF/neoforge.mods.toml"):
            if cand in names:
                try:
                    txt = z.read(cand).decode("utf-8", "replace")
                except Exception:
                    continue
                ids = MODID.findall(txt)
                d = DISPLAY.findall(txt)
                display = d[0] if d else None
                break
        for meta in ("fabric.mod.json", "quilt.mod.json"):
            if ids or meta not in names:
                continue
            try:
                d = json.loads(z.read(meta))
            except Exception:
                continue
            # Quilt nests the same fields under quilt_loader/metadata.
            q = d.get("quilt_loader", {})
            ids = [q.get("id") or d.get("id")] if (q.get("id") or d.get("id")) else []
            display = q.get("metadata", {}).get("name") or d.get("name")
    return os.path.basename(path), ids, display, ns


def build(pack=None):
    import config
    p = pack or config.pack()
    jars = [os.path.join(p.mods, f) for f in sorted(os.listdir(p.mods))
            if f.endswith(".jar")]
    rows = []
    with ProcessPoolExecutor(max_workers=min(8, (os.cpu_count() or 4))) as ex:
        for r in ex.map(scan, jars, chunksize=8):
            rows.append(r)
    # namespace -> owning mod id. A mod always owns the namespace matching
    # its own id; addons and resource jars that merely ship assets under
    # someone else's namespace must not steal it (that is how `botania` ended
    # up owned by an addon jar that happened to sort first).
    owner, display_of, ns_of_mod = {}, {}, {}
    declared = set()
    for _, ids, _, _ in rows:
        declared.update(ids)
    for jar, ids, display, ns in rows:
        primary = ids[0] if ids else None
        if not primary:
            continue
        display_of.setdefault(primary, display or primary)
        ns_of_mod.setdefault(primary, set())
        for mid in ids:
            owner[mid] = mid          # self-ownership always wins
            ns_of_mod[primary].add(mid)
        for n in ns:
            ns_of_mod[primary].add(n)
            # only claim a namespace nobody declares as their own mod id
            if n not in declared:
                owner.setdefault(n, primary)
    out = dict(owner=owner, display=display_of, ns_of_mod=ns_of_mod,
               jars={r[0]: r[1] for r in rows})
    with open(p.state_path("modmap.pkl"), "wb") as f:
        pickle.dump(out, f)
    print(f"jars {len(rows)}  mods {len(ns_of_mod)}  namespaces {len(owner)}",
          file=sys.stderr)
    return out


def load(pack=None):
    import config
    p = pack or config.pack()
    if not os.path.exists(p.modmap_pkl):
        raise SystemExit(f"no mod map for {p.slug}.\n"
                         f"    python3 questgen.py index --pack {p.root}")
    with open(p.modmap_pkl, "rb") as f:
        return pickle.load(f)


if __name__ == "__main__":
    build()
