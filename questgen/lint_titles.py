"""Scan every title in the quest book for text that is not a title.

Titles are the one field a player always sees, and the ways they go wrong are
mostly mechanical: a lang value that was a format string rather than a name,
a colour code that never got closed, a translation key that was never
resolved, mojibake from a mis-decoded lang file.

Covers chapter group titles, chapter titles and subtitles, and quest titles
and subtitles. Pass --desc to include quest descriptions.
"""
import snbt, config
import glob, os, re, sys, unicodedata, collections

Q = config.pack().quests

# Minecraft's own formatting codes: 0-9, a-f (colours), k-o (styles), r (reset).
VALID_CODE = "0123456789abcdefklmnorABCDEFKLMNOR"

CHECKS = [
    # --- format strings ------------------------------------------------
    ("java format specifier",
     re.compile(r"%(?:\d+\$)?[-+ #0,(]*\d*(?:\.\d+)?[a-zA-Z]")),
    ("bare % placeholder",
     re.compile(r"%(?:\d+\$)?[sdfc]?(?![a-zA-Z0-9%])(?<!\d%)")),
    ("brace placeholder",
     re.compile(r"\{\s*\w*\s*\}|\$\{[^}]*\}")),
    ("angle placeholder",
     re.compile(r"<\s*(?:name|player|item|amount|count|value|x|y|z)\s*>", re.I)),

    # --- unresolved translation keys ------------------------------------
    ("untranslated lang key",
     re.compile(r"\b(?:item|block|entity|fluid|gui|tooltip|itemGroup|"
                r"advancements|death|effect|enchantment|key|container)"
                r"\.[a-z0-9_]+\.[a-z0-9_.]+\b")),

    # --- formatting codes -----------------------------------------------
    # Only § is a formatting code here. A bare "&" is the English word - a
    # title like "Power & Store" is fine and must not be flagged.
    ("malformed formatting code",
     re.compile(r"§(?![" + VALID_CODE + r"])|§$")),
    # FTB rejects a bare "&" with "Invalid formatting! You must escape
    # whitespace after & with \&", so every literal ampersand needs one.
    ("unescaped ampersand",
     re.compile(r"(?<!\\)&")),
    ("escaped section sign",
     re.compile(r"\\u00a7|\\247|&sect;|&#167;", re.I)),

    # --- encoding damage -------------------------------------------------
    ("mojibake",
     re.compile(r"Ã.|â€.|Â.|ï¿½|�")),
    ("literal escape sequence",
     re.compile(r"\\n|\\t|\\r|\\u[0-9a-fA-F]{4}")),
    ("control character",
     re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")),

    # --- leftovers from development --------------------------------------
    ("placeholder wording",
     re.compile(r"\b(?:WIP|TODO|FIXME|PLACEHOLDER|Example (?:Item|Block)|"
                r"Test (?:Item|Block)|Unnamed|Untitled|null|undefined)\b", re.I)),

    # --- shape ------------------------------------------------------------
    ("raw registry id",
     re.compile(r"^[a-z0-9_]+(?::[a-z0-9_/]+)?$")),
    ("stray whitespace",
     re.compile(r"^\s|\s$|\s\s")),
    ("unbalanced bracket", None),      # handled in code
    ("empty", None),
]

BRACKETS = {"(": ")", "[": "]", "{": "}"}


def strip_codes(s):
    return re.sub(r"§[" + VALID_CODE + r"]", "", s)


def unbalanced(s):
    stack = []
    for ch in s:
        if ch in BRACKETS:
            stack.append(BRACKETS[ch])
        elif ch in BRACKETS.values():
            if not stack or stack.pop() != ch:
                return True
    return bool(stack)


def problems(raw):
    """Every check `raw` trips, as (label, matched text)."""
    out = []
    if not raw or not raw.strip():
        return [("empty", "")]
    bare = strip_codes(raw)
    for label, rx in CHECKS:
        if rx is None:
            continue
        target = raw if label in ("malformed formatting code", "stray whitespace",
                                  "escaped section sign",
                                  "unescaped ampersand") else bare
        m = rx.search(target)
        if m:
            out.append((label, m.group(0)))
    if unbalanced(bare):
        out.append(("unbalanced bracket", ""))
    return out


def odd_chars(s):
    """Characters outside plain Latin text, so a human can judge them."""
    out = collections.Counter()
    for ch in strip_codes(s):
        if ch in "\n\t" or ord(ch) < 32:
            out[ch] += 1
        elif ord(ch) > 127 and unicodedata.category(ch) not in ("Ll", "Lu", "Lt", "Lo"):
            out[ch] += 1
    return out


def walk():
    """(where, kind, text) for every title-ish string in the book."""
    g = Q + "chapter_groups.snbt"
    if os.path.exists(g):
        for grp in snbt.loads(open(g, encoding="utf-8").read()).get("chapter_groups", []):
            yield ("chapter_groups", "group title", grp.get("title", ""))
    for f in sorted(glob.glob(Q + "chapters/*.snbt")):
        ch = os.path.basename(f)[:-5]
        c = snbt.loads(open(f, encoding="utf-8").read())
        yield (ch, "chapter title", c.get("title", ""))
        if c.get("subtitle"):
            yield (ch, "chapter subtitle", c["subtitle"])
        for q in c["quests"]:
            yield (ch, "quest title", q.get("title", ""))
            for key in ("subtitle",):
                v = q.get(key)
                if isinstance(v, str) and v:
                    yield (ch, "quest " + key, v)
                elif isinstance(v, list):
                    for line in v:
                        yield (ch, "quest " + key, line)
            if "--desc" in sys.argv:
                d = q.get("description")
                if isinstance(d, list):
                    for line in d:
                        yield (ch, "description", line)


def main():
    found = collections.defaultdict(list)
    chars = collections.Counter()
    total = 0
    for where, kind, text in walk():
        if not isinstance(text, str):
            continue
        total += 1
        for label, hit in problems(text):
            found[label].append((where, kind, text, hit))
        chars.update(odd_chars(text))

    print(f"scanned {total} title strings\n")
    if not found:
        print("no formatting problems found")
    for label, rows in sorted(found.items(), key=lambda kv: -len(kv[1])):
        print(f"{label.upper()}  ({len(rows)})")
        seen = set()
        for where, kind, text, hit in rows:
            key = (text, hit)
            if key in seen:
                continue
            seen.add(key)
            if len(seen) > 12:
                print(f"    ... {len(rows) - 12} more")
                break
            extra = f"   <- {hit!r}" if hit else ""
            print(f"    {where:26s} {kind:16s} {text[:58]!r}{extra}")
        print()

    print("NON-ASCII / SYMBOL CHARACTERS USED")
    for ch, n in chars.most_common():
        print(f"    {ch!r:10s} U+{ord(ch):04X}  {unicodedata.name(ch, '?'):38s} {n}")


if __name__ == "__main__":
    main()
