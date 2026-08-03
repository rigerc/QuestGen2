"""Find every config setting that hands a player items when they join a world.

Matches on the setting key or on the comment lines directly above it, since
mods name these things inconsistently (spawnWithLexicon, giveBookOnFirstJoin,
"Give Book on First Join", spawn_with_lexicon, ...).

--fix rewrites the enabled ones to disabled, in place.
"""
import os, re, sys
import config as questgen_config

CONFIG = questgen_config.pack().config_dir

# The thing being handed over.
THING = r"(book|lexicon|guide|manual|booklet|tome|codex|blueprint|starter|kit|" \
        r"loot|item|parachute|pouch|bag|note)"
# The moment it happens.
WHEN = r"(join|first|start|spawn|begin|initial|new world|enter)"

KEY_RE = re.compile(r"^(\s*)(?:#\s*)?([\"']?)([A-Za-z_][A-Za-z0-9_ .\"]*?)\2"
                    r"(\s*[:=]\s*)(true|false|B:\S+)\s*$")
# forge .cfg style: B:"Give Book on First Join"=false
CFG_RE = re.compile(r'^(\s*)(B:\"?[^\"=]+\"?)(\s*=\s*)(true|false)\s*$', re.I)

COMMENT = re.compile(r"^\s*(#|//)")


def relevant(text):
    t = text.lower()
    return bool(re.search(THING, t) and re.search(WHEN, t))


def scan(path):
    try:
        lines = open(path, encoding="utf-8", errors="replace").read().splitlines()
    except Exception:
        return []
    hits = []
    for i, line in enumerate(lines):
        m = CFG_RE.match(line)
        style = "cfg"
        if not m:
            m = KEY_RE.match(line)
            style = "toml"
            if not m:
                continue
        key = m.group(2) if style == "cfg" else m.group(3)
        val = m.group(4) if style == "cfg" else m.group(5)
        if val.lower() not in ("true", "false"):
            continue
        # comment block immediately above
        ctx = []
        j = i - 1
        while j >= 0 and COMMENT.match(lines[j]):
            ctx.append(lines[j])
            j -= 1
        blob = key + " " + " ".join(ctx)
        if relevant(blob):
            hits.append((i, key.strip(), val.lower(), style, " ".join(reversed(ctx)).strip()))
    return hits, lines


def main(fix=False):
    total = flipped = 0
    for root, _, files in os.walk(CONFIG):
        for fn in sorted(files):
            if not fn.lower().endswith((".toml", ".cfg", ".json", ".json5", ".conf",
                                        ".properties", ".yaml", ".yml")):
                continue
            path = os.path.join(root, fn)
            res = scan(path)
            if not res:
                continue
            hits, lines = res
            if not hits:
                continue
            rel = os.path.relpath(path, CONFIG)
            changed = False
            for i, key, val, style, ctx in hits:
                total += 1
                mark = "ON " if val == "true" else "off"
                print(f"  [{mark}] {rel}:{i+1}  {key} = {val}")
                if ctx:
                    print(f"          # {ctx[:96].lstrip('# ')}")
                if fix and val == "true":
                    lines[i] = re.sub(r"true\s*$", "false", lines[i])
                    changed = True
                    flipped += 1
            if fix and changed:
                with open(path, "w", encoding="utf-8") as f:
                    f.write("\n".join(lines) + "\n")
    print(f"\n{total} join-time item settings found; {flipped} switched off")


if __name__ == "__main__":
    main(fix="--fix" in sys.argv)
