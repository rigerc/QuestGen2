"""Tolerant reader/writer for the FTB Quests SNBT dialect used by this pack.

The files are JSON-like but use bare keys, no commas, and typed number
suffixes (0.0d, 8L, 3b). Values we care about are strings, numbers, bools,
lists and compounds - that is the whole dialect FTB Quests emits.
"""
import re


class P:
    def __init__(self, s):
        self.s = s
        self.i = 0

    def ws(self):
        while self.i < len(self.s) and self.s[self.i] in " \t\r\n":
            self.i += 1

    def parse(self):
        self.ws()
        c = self.s[self.i]
        if c == "{":
            return self.compound()
        if c == "[":
            return self.list()
        if c == '"':
            return self.string()
        return self.scalar()

    def compound(self):
        assert self.s[self.i] == "{"
        self.i += 1
        out = {}
        while True:
            self.ws()
            if self.s[self.i] == "}":
                self.i += 1
                return out
            if self.s[self.i] == ",":
                self.i += 1
                continue
            key, eaten = self.key()
            if not eaten:
                self.ws()
                assert self.s[self.i] == ":", f"expected : at {self.i}"
                self.i += 1
            out[key] = self.parse()

    ARRAY = re.compile(r"\s*([IBL]);")

    def list(self):
        assert self.s[self.i] == "["
        self.i += 1
        # [I; 1, 2, 3] is an int array, not a list whose first element is the
        # token "I;". Reading it as the latter and writing it back put a
        # quoted "I;" into an item's UUID and broke the tag.
        m = self.ARRAY.match(self.s, self.i)
        kind = None
        if m:
            kind = m.group(1)
            self.i = m.end()
        out = []
        while True:
            self.ws()
            if self.s[self.i] == "]":
                self.i += 1
                return Array(kind, out) if kind else out
            if self.s[self.i] == ",":
                self.i += 1
                continue
            out.append(self.parse())

    # Mods namespace their NBT keys - theurgy:divination.setting.range - so a
    # bare key can hold the same character that separates it from its value.
    KEY = re.compile(r"[A-Za-z0-9_\-.+:]+")

    def key(self):
        """(key, separator_already_consumed)"""
        self.ws()
        if self.s[self.i] == '"':
            return self.string(), False
        m = self.KEY.match(self.s, self.i)
        self.i = m.end()
        t = m.group()
        if t.endswith(":"):
            return t[:-1], True
        return t, False

    def string(self):
        assert self.s[self.i] == '"'
        self.i += 1
        buf = []
        while True:
            c = self.s[self.i]
            if c == "\\":
                nxt = self.s[self.i + 1]
                buf.append({"n": "\n", "t": "\t", '"': '"', "\\": "\\"}.get(nxt, nxt))
                self.i += 2
                continue
            if c == '"':
                self.i += 1
                return "".join(buf)
            buf.append(c)
            self.i += 1

    def scalar(self):
        m = re.compile(r"[^,\]\}\s]+").match(self.s, self.i)
        self.i = m.end()
        t = m.group()
        if t == "true":
            return True
        if t == "false":
            return False
        if re.fullmatch(r"-?\d+[bBsSlL]", t):
            return Num(int(t[:-1]), t[-1])
        if re.fullmatch(r"-?[\d.]+[dDfF]", t):
            return Num(float(t[:-1]), t[-1])
        if re.fullmatch(r"-?\d+", t):
            return int(t)
        if re.fullmatch(r"-?[\d.]+", t):
            return float(t)
        return t


class Array(list):
    """An NBT typed array - [I; ...], [B; ...], [L; ...]."""

    def __init__(self, kind, values):
        super().__init__(values)
        self.kind = kind

    def __eq__(self, o):
        return isinstance(o, Array) and self.kind == o.kind and list(self) == list(o)

    __hash__ = None


class Num:
    """A number that remembers its SNBT type suffix so writing round-trips."""

    def __init__(self, v, suf):
        self.v = v
        self.suf = suf

    def __repr__(self):
        if self.suf in "dDfF":
            return f"{self.v}{self.suf}"
        return f"{self.v}{self.suf}"

    def __eq__(self, o):
        return isinstance(o, Num) and self.v == o.v and self.suf == o.suf

    def __hash__(self):
        return hash((self.v, self.suf))


def loads(s):
    return P(s).parse()


BARE = re.compile(r"[A-Za-z0-9_\-.+]+")


def esc(s):
    return s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


# Lists FTB Quests keeps on one line, space separated rather than comma'd.
INLINE_LISTS = {"dependencies", "hide_dependency_lines", "values"}


def dumps(v, indent=0, inline=False, key=None):
    pad = "\t" * indent
    if isinstance(v, dict):
        if not v:
            return "{ }"
        if inline:
            return "{ " + " ".join(f"{k}: {dumps(x, 0, True, k)}" for k, x in v.items()) + " }"
        body = "".join(f"{pad}\t{k}: {dumps(x, indent + 1, False, k)}\n" for k, x in v.items())
        return "{\n" + body + pad + "}"
    if isinstance(v, Array):
        return "[" + v.kind + "; " + ", ".join(dumps(x) for x in v) + "]"
    if isinstance(v, list):
        if not v:
            return "[ ]"
        if key in INLINE_LISTS and all(isinstance(x, str) for x in v):
            return "[" + " ".join(f'"{esc(x)}"' for x in v) + "]"
        parts = []
        for x in v:
            if isinstance(x, dict) and _short(x):
                parts.append(f"{pad}\t{dumps(x, indent + 1, True)}\n")
            else:
                parts.append(f"{pad}\t{dumps(x, indent + 1)}\n")
        return "[\n" + "".join(parts) + pad + "]"
    if isinstance(v, str):
        return f'"{esc(v)}"'
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, Num):
        return repr(v)
    return str(v)


def _short(d):
    """Rewards/tasks render on one line, the way FTB Quests writes them."""
    return not any(isinstance(x, (dict, list)) for x in d.values()) and len(d) <= 6
