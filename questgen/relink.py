"""Rebuild dependency links the game dropped when it renumbered quest ids.

FTB Quests parses a quest id as a *signed* Java long. generate.py minted ids
from raw md5, so half of them were >= 8000000000000000, overflowed, and were
silently replaced with fresh ids the first time the pack loaded the book. The
replacement is not propagated into other quests' `dependencies` lists, so
every link that pointed at a renumbered quest simply vanished - `biomes` went
from one root quest to ninety-three, and 339 chapters became piles of
disconnected islands.

The ids are gone but the layout is not: a quest's (chapter, x, y) is
untouched, and no two quests in a chapter share a position. That is enough to
match every current quest to its counterpart in a pre-damage snapshot and
copy the dependency list across, translating old ids to new ones.

Where a dependency pointed at a quest that has since been removed, the link
is walked further up the old graph until it reaches a quest that still
exists, so the chain closes over the gap instead of breaking.

    python3 relink.py <snapshot_dir>            # report
    python3 relink.py <snapshot_dir> --write    # apply
"""
import snbt, config
import glob, os, sys, collections


def num(v):
    return v.v if isinstance(v, snbt.Num) else v


def pos(q):
    return (round(float(num(q.get("x", 0))), 3), round(float(num(q.get("y", 0))), 3))


def load(d):
    out = {}
    for f in sorted(glob.glob(os.path.join(d, "*.snbt"))):
        out[os.path.basename(f)[:-5]] = snbt.loads(open(f, encoding="utf-8").read())
    return out


def main(snap, write=False):
    CH = config.pack().chapters
    old = load(snap)
    new = load(CH)

    # old quest id -> where it sat; and where -> the id it has now
    old_at = {}
    old_by_id = {}
    for ch, c in old.items():
        for q in c["quests"]:
            old_at[q["id"]] = (ch, pos(q))
            old_by_id[q["id"]] = q
    now_at = {}
    for ch, c in new.items():
        for q in c["quests"]:
            now_at[(ch, pos(q))] = q["id"]

    def translate(dep, seen=()):
        """The current id for an old dependency, hopping over deleted quests."""
        where = old_at.get(dep)
        if where is None or dep in seen:
            return None
        if where in now_at:
            return now_at[where]
        q = old_by_id.get(dep)
        for up in (q.get("dependencies") or []) if q else []:
            got = translate(up, seen + (dep,))
            if got:
                return got
        return None

    restored = dropped = bridged = 0
    touched = set()
    for ch, c in new.items():
        if ch not in old:
            continue
        oldpos = {pos(q): q for q in old[ch]["quests"]}
        for q in c["quests"]:
            src = oldpos.get(pos(q))
            if src is None:
                continue
            want = []
            for dep in src.get("dependencies") or []:
                got = translate(dep)
                if got is None:
                    dropped += 1
                    continue
                if got != q["id"] and got not in want:
                    if old_at.get(dep) not in now_at:
                        bridged += 1
                    want.append(got)
            have = list(q.get("dependencies") or [])
            if want != have:
                if want:
                    q["dependencies"] = want
                else:
                    q.pop("dependencies", None)
                restored += len(want) - len(have)
                touched.add(ch)

    roots = sum(1 for c in new.values()
                if sum(1 for q in c["quests"] if not q.get("dependencies")) > 1)
    print(f"  chapters rewritten     {len(touched)}")
    print(f"  dependency links added {restored}")
    print(f"  links routed around a deleted quest {bridged}")
    print(f"  links with nothing left to point at {dropped}")
    print(f"  chapters still holding more than one root quest: {roots}")

    if write:
        for ch in touched:
            with open(os.path.join(CH, ch + ".snbt"), "w", encoding="utf-8") as f:
                f.write(snbt.dumps(new[ch]) + "\n")
        print("\nwritten")
    else:
        print("\n(report only - pass --write to apply)")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        sys.exit("usage: relink.py <snapshot_dir> [--write]")
    main(args[0], write="--write" in sys.argv)
