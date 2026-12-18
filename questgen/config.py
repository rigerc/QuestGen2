"""Which modpack are we working on, and where is everything inside it.

Every path the generator touches comes from here, so the same checkout drives
any number of packs. A pack is identified by its **root** - the directory
holding `mods/` and `config/` - and everything the generator produces about
it lives in `packs/<slug>/` beside this package, never inside the instance.

Resolution order, first hit wins:

  1. `--pack <path-or-slug>` on the command line of whatever script is running
  2. the `QUESTGEN_PACK` environment variable
  3. the default recorded in `questgen.json` by `questgen use`
  4. an ancestor of the current directory that looks like an instance
  5. an ancestor of this checkout, for a questgen dropped inside a pack
  6. the only registered pack, if there is exactly one

A launcher may put the game files a level below what it calls the instance -
Prism and MultiMC use `<instance>/.minecraft` - so a path that has no `mods/`
of its own is checked for one there before being rejected.
"""
import json, os, re, sys, glob

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
PACKS_DIR = os.path.join(REPO, "packs")
SETTINGS = os.path.join(REPO, "questgen.json")

# Tuning, per pack. Everything here can be overridden in packs/<slug>/pack.json;
# the values are the defaults a pack gets when it says nothing.
DEFAULTS = {
    # --- layout inside the instance -------------------------------------
    "mods_dir": "mods",
    "quests_dir": "config/ftbquests/quests",
    "kubejs_dir": "kubejs",
    "vanilla_jar": None,          # auto-detected when null

    # --- chapter sizing --------------------------------------------------
    "target_min": 42,             # a chapter under this is worth expanding
    "target_max": 50,             # and is never grown past this
    "row": 6,                     # quests per row in a generated block
    "page_rows": 7,               # rows before a generated chapter starts a
                                  # new page; the next page's opening quest
                                  # depends on this one being finished
    "col_step": 2.0,
    "row_step": 2.0,

    # --- new chapters ----------------------------------------------------
    "big_mod_items": 40,          # items before a mod earns its own chapter
    "chapter_target": 46,         # quests in a generated chapter
    "min_chapter": 20,            # below this, bundle the mod instead

    # --- per-pack editorial decisions ------------------------------------
    "skip_chapters": [],          # chapters generate.py must not touch
    "extra_namespaces": {},       # chapter -> extra namespaces it may draw on
    "retitle": {},                # chapter -> title, when its scope widened
    "merge": {},                  # chapter -> chapter it should be folded into
    "group_moves": {},            # chapter -> theme key, overriding the guess
    "extra_items": [],            # ids registered at runtime (KubeJS, scripts)
    "runtime_registries": True,   # scan kubejs scripts for registered items
    "skip_items": [],             # ids no quest may ask for; `*` allowed
}


def _load_settings():
    try:
        with open(SETTINGS, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save_settings(d):
    with open(SETTINGS, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=2)
        f.write("\n")


def slugify(path):
    """A filesystem-safe key for a pack, taken from its directory name."""
    name = os.path.basename(os.path.normpath(path))
    if name in (".minecraft", "minecraft"):
        name = os.path.basename(os.path.dirname(os.path.normpath(path)))
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return s or "pack"


def game_dir(path):
    """The directory holding `mods/`, given a path that may be its parent.

    Prism and MultiMC call `<instance>` the instance but keep the game files
    in `<instance>/.minecraft`, so both spellings have to resolve.
    """
    if not path:
        return None
    path = os.path.abspath(os.path.expanduser(path))
    for cand in (path, os.path.join(path, ".minecraft"),
                 os.path.join(path, "minecraft")):
        if os.path.isdir(os.path.join(cand, "mods")):
            return cand

    # A newly-created Riven instance can have an empty game directory before
    # its first launch, so its mods/ directory may not exist yet. Its
    # instance.json is an unambiguous marker for this layout.
    if os.path.isdir(path):
        parent = os.path.dirname(path)
        if os.path.basename(path) == "minecraft" and os.path.isfile(
                os.path.join(parent, "instance.json")):
            return path
        if os.path.isfile(os.path.join(path, "instance.json")):
            game = os.path.join(path, "minecraft")
            if os.path.isdir(game):
                return game
    return None


def looks_like_pack(path):
    return game_dir(path) is not None

def riven_data_dir():
    """Riven's platform data directory, matching dirs::data_dir()/riven."""
    if sys.platform == "win32":
        base = os.environ.get("APPDATA")
        return os.path.join(base, "Riven") if base else None
    if sys.platform == "darwin":
        return os.path.join(os.path.expanduser("~/Library/Application Support"), "Riven")
    base = os.environ.get("XDG_DATA_HOME", os.path.expanduser("~/.local/share"))
    return os.path.join(base, "riven")


def riven_instances(instances_dir=None):
    """Return Riven instances keyed by id, with game roots and metadata."""
    data = riven_data_dir()
    base = instances_dir or (os.path.join(data, "instances") if data else None)
    out = {}
    if not base or not os.path.isdir(base):
        return out
    try:
        entries = sorted(os.scandir(base), key=lambda e: e.name.lower())
    except OSError:
        return out
    for entry in entries:
        if not entry.is_dir(follow_symlinks=False):
            continue
        instance_file = os.path.join(entry.path, "instance.json")
        game = game_dir(os.path.join(entry.path, "minecraft"))
        if not game or not os.path.isfile(instance_file):
            continue
        try:
            with open(instance_file, encoding="utf-8") as f:
                metadata = json.load(f)
        except (OSError, ValueError):
            continue
        if not isinstance(metadata, dict) or not metadata.get("minecraft"):
            continue
        out[entry.name] = {"root": game, "instance_dir": entry.path, "metadata": metadata}
    return out


def resolve_instance(spec):
    """Resolve an explicit `riven:<instance-id>` selector to its game directory."""
    if isinstance(spec, str) and spec.startswith("riven:"):
        instance_id = spec.split(":", 1)[1]
        found = riven_instances().get(instance_id)
        if not found:
            known = ", ".join(riven_instances()) or "none found"
            raise PackError(f"unknown Riven instance {instance_id!r}; known instances: {known}")
        return found["root"]
    return spec


def _ancestors(start):
    p = os.path.abspath(start)
    seen = []
    while True:
        seen.append(p)
        parent = os.path.dirname(p)
        if parent == p:
            return seen
        p = parent


def registered():
    """slug -> recorded pack root, for every pack with state on disk."""
    out = {}
    for d in sorted(glob.glob(os.path.join(PACKS_DIR, "*", "pack.json"))):
        try:
            with open(d, encoding="utf-8") as f:
                cfg = json.load(f)
        except (OSError, ValueError):
            continue
        if cfg.get("root"):
            out[os.path.basename(os.path.dirname(d))] = cfg["root"]
    return out


_pending = None


def take_flag(argv=None):
    """Pull `--pack X` / `--pack=X` out of argv and return its value.

    Removing it keeps the plain `"--write" in sys.argv` checks in each script
    working without every one of them having to learn argparse. The value is
    remembered as well as returned, so a caller that strips the flag early -
    the CLI does, before dispatching - does not have to hand it on to every
    `pack()` call downstream.
    """
    global _pending
    argv = sys.argv if argv is None else argv
    val = None
    i = 1
    while i < len(argv):
        a = argv[i]
        if a == "--pack" and i + 1 < len(argv):
            val = argv[i + 1]
            del argv[i:i + 2]
            continue
        if a.startswith("--pack="):
            val = a.split("=", 1)[1]
            del argv[i]
            continue
        i += 1
    if val:
        _pending = val
    return val


class Pack:
    """One modpack instance, and everything questgen keeps about it."""

    def __init__(self, root, slug=None):
        self.root = game_dir(root)
        if self.root is None:
            raise PackError(f"{root!r} has no mods/ - not a modpack instance")
        self.slug = slug or slugify(self.root)
        self.state = os.path.join(PACKS_DIR, self.slug)
        self.cfg = dict(DEFAULTS)
        self.cfg.update(self._read_cfg())
        self.cfg["root"] = self.root

    # --- persisted tuning ------------------------------------------------

    def _read_cfg(self):
        p = os.path.join(self.state, "pack.json")
        try:
            with open(p, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def save(self):
        os.makedirs(self.state, exist_ok=True)
        out = {"root": self.root}
        out.update({k: v for k, v in self.cfg.items()
                    if k != "root" and v != DEFAULTS.get(k, object())})
        with open(os.path.join(self.state, "pack.json"), "w", encoding="utf-8") as f:
            json.dump(out, f, indent=2, sort_keys=True)
            f.write("\n")
        return self

    def __getitem__(self, key):
        return self.cfg[key]

    def get(self, key, default=None):
        return self.cfg.get(key, default)

    # --- paths inside the instance ---------------------------------------

    def _in_root(self, key):
        return os.path.join(self.root, self.cfg[key]) + os.sep

    @property
    def mods(self):
        return self._in_root("mods_dir")

    @property
    def quests(self):
        return self._in_root("quests_dir")

    @property
    def chapters(self):
        return os.path.join(self.quests, "chapters") + os.sep

    @property
    def groups_file(self):
        return os.path.join(self.quests, "chapter_groups.snbt")

    @property
    def data_file(self):
        return os.path.join(self.quests, "data.snbt")

    @property
    def kubejs(self):
        return self._in_root("kubejs_dir")

    @property
    def config_dir(self):
        return os.path.join(self.root, "config") + os.sep

    def has_book(self):
        return os.path.isdir(self.chapters)

    # --- paths in the pack's own state -----------------------------------

    def state_path(self, *parts):
        os.makedirs(self.state, exist_ok=True)
        return os.path.join(self.state, *parts)

    @property
    def evidence_pkl(self):
        return os.path.join(self.state, "evidence.pkl")

    @property
    def modmap_pkl(self):
        return os.path.join(self.state, "modmap.pkl")

    @property
    def index2_pkl(self):
        return os.path.join(self.state, "index2.pkl")

    @property
    def pristine(self):
        """Chapters as they were before the first generation run."""
        return os.path.join(self.state, "chapters_pristine") + os.sep

    @property
    def group_map(self):
        """chapter -> group *title*, the only stable handle FTB leaves us."""
        return os.path.join(self.state, "chapter_groups.json")

    # The dump script writes one file per registry. Each is collected into the
    # pack's state under the name on the left; the game writes it under the
    # name on the right. The items file is called registry.json in the state
    # for historical reasons and it is not worth renaming - packs have one.
    DUMPS = {
        "items": ("registry.json", "items.json"),
        "item_tags": ("item_tags.json", "item_tags.json"),
        "entities": ("entities.json", "entities.json"),
        "biomes": ("biomes.json", "biomes.json"),
        "dimensions": ("dimensions.json", "dimensions.json"),
    }

    def dump_candidates(self, which="items"):
        """Where a given half of the KubeJS dump may have landed.

        `JsonIO.write` resolves against the instance root and will not create
        a missing directory, so the dump script falls back from
        `kubejs/exported/` to `kubejs/` and the reader has to accept either.
        The copy in the pack's own state comes first: it is the one questgen
        was told to keep, and it survives the instance being updated.
        """
        state_name, game_name = self.DUMPS[which]
        return [
            os.path.join(self.state, state_name),
            os.path.join(self.kubejs, "exported", game_name),
            os.path.join(self.kubejs, game_name),
            os.path.join(self.root, "exported", game_name),
        ]

    def dump_path(self, which="items"):
        for p in self.dump_candidates(which):
            if os.path.exists(p):
                return p
        return None

    # Named accessors, because "the mob dump" reads better at the call site
    # than a string key does.
    def tag_dump_path(self):
        return self.dump_path("item_tags")

    def entity_dump_path(self):
        return self.dump_path("entities")

    def biome_dump_path(self):
        return self.dump_path("biomes")

    def dimension_dump_path(self):
        return self.dump_path("dimensions")

    # --- the game's own files --------------------------------------------

    def mc_version(self):
        """The Minecraft version, read from whatever the launcher wrote."""
        p = os.path.join(self.root, "minecraftinstance.json")
        if os.path.exists(p):                       # CurseForge
            try:
                with open(p, encoding="utf-8") as f:
                    d = json.load(f)
                v = d.get("gameVersion") or \
                    d.get("baseModLoader", {}).get("minecraftVersion")
                if v:
                    return v
            except (OSError, ValueError):
                pass
        for up in (self.root, os.path.dirname(self.root)):
            p = os.path.join(up, "instance.json")    # Riven
            if os.path.exists(p):
                try:
                    with open(p, encoding="utf-8") as f:
                        d = json.load(f)
                    if d.get("minecraft"):
                        return d["minecraft"]
                except (OSError, ValueError):
                    pass
            p = os.path.join(up, "mmc-pack.json")    # Prism / MultiMC
            if os.path.exists(p):
                try:
                    with open(p, encoding="utf-8") as f:
                        d = json.load(f)
                    for c in d.get("components", []):
                        if c.get("uid") == "net.minecraft" and c.get("version"):
                            return c["version"]
                except (OSError, ValueError):
                    pass
            p = os.path.join(up, "instance.cfg")
            if os.path.exists(p):
                try:
                    with open(p, encoding="utf-8") as f:
                        m = re.search(r"^IntendedVersion=(.+)$", f.read(), re.M)
                    if m:
                        return m.group(1).strip()
                except OSError:
                    pass
        return None

    def vanilla_jar(self):
        """The client jar, so `minecraft:` ids get indexed alongside the mods.

        Optional - without it the index simply has no vanilla evidence, which
        costs nothing unless a quest asks for a vanilla item the pack's own
        recipes never mention.
        """
        explicit = self.cfg.get("vanilla_jar")
        if explicit:
            p = os.path.abspath(os.path.expanduser(explicit))
            return p if os.path.exists(p) else None
        ver = self.mc_version()
        pats = []
        for base in _ancestors(self.root)[:6]:
            if ver:
                pats += [
                    os.path.join(base, "**", "versions", ver, ver + ".jar"),
                    os.path.join(base, "**", "libraries", "com", "mojang",
                                 "minecraft", ver, f"minecraft-{ver}-client.jar"),
                ]
            else:
                pats.append(os.path.join(base, "**", "versions", "*", "*.jar"))
        pats.append(os.path.expanduser("~/.minecraft/versions/*/*.jar"))
        for pat in pats:
            hits = [h for h in glob.glob(pat, recursive=True)
                    if os.path.basename(h)[:-4] ==
                    os.path.basename(os.path.dirname(h))
                    or "minecraft-" in os.path.basename(h)]
            if hits:
                return max(hits, key=os.path.getmtime)
        return None

    def describe(self):
        rows = [
            ("slug", self.slug),
            ("pack root", self.root),
            ("mods", f"{self.mods}  ({_count(self.mods, '*.jar')} jars)"),
            ("quest book", self.quests + ("" if self.has_book() else "   (absent)")),
            ("chapters", f"{_count(self.chapters, '*.snbt')} files"),
            ("state", self.state),
            ("pristine", f"{_count(self.pristine, '*.snbt')} chapters"),
            ("minecraft", self.mc_version() or "unknown"),
            ("vanilla jar", self.vanilla_jar() or "not found (optional)"),
            ("registry dump", self.dump_path() or "none - using jar evidence"),
            ("evidence.pkl", _age(self.evidence_pkl)),
            ("modmap.pkl", _age(self.modmap_pkl)),
        ]
        return "\n".join(f"  {k:14s} {v}" for k, v in rows)


def _count(d, pat):
    return len(glob.glob(os.path.join(d, pat))) if os.path.isdir(d) else 0


def _age(p):
    if not os.path.exists(p):
        return "not built - run `questgen index`"
    import datetime
    t = datetime.datetime.fromtimestamp(os.path.getmtime(p))
    return t.strftime("%Y-%m-%d %H:%M")


class PackError(Exception):
    pass


_current = None


def pack(spec=None, argv=None):
    """The pack this run is about. Memoised - resolution happens once."""
    global _current
    if _current is not None and spec is None:
        return _current
    spec = (spec or _pending or take_flag(argv)
            or os.environ.get("QUESTGEN_PACK"))
    reg = registered()

    if spec:
        if spec in reg:                       # a registered slug
            _current = Pack(reg[spec], slug=spec)
            return _current
        spec = resolve_instance(spec)
        if not looks_like_pack(spec):
            raise PackError(f"--pack {spec!r}: not an instance and not a known "
                            f"pack ({', '.join(reg) or 'none registered'})")
        _current = Pack(spec)
        return _current

    settings = _load_settings()
    default = settings.get("default")
    if default and default in reg and looks_like_pack(reg[default]):
        _current = Pack(reg[default], slug=default)
        return _current

    for start in (os.getcwd(), HERE):
        for p in _ancestors(start):
            if looks_like_pack(p):
                _current = Pack(p)
                return _current

    discovered = riven_instances()
    if len(discovered) == 1 and not reg:
        instance_id, found = next(iter(discovered.items()))
        _current = Pack(found["root"], slug=instance_id)
        return _current
    if len(discovered) > 1 and not reg:
        raise PackError("several Riven instances found. Select one with "
                        "`python3 questgen.py use riven:<instance-id>`, or list "
                        "them with `python3 questgen.py riven`.")

    live = {s: r for s, r in reg.items() if looks_like_pack(r)}
    if len(live) == 1:
        slug, root = next(iter(live.items()))
        _current = Pack(root, slug=slug)
        return _current

    raise PackError(
        "no modpack selected. Point questgen at one:\n"
        "    python3 questgen.py use /path/to/instance\n"
        "or pass --pack /path/to/instance, or set QUESTGEN_PACK."
        + (f"\nknown packs: {', '.join(reg)}" if reg else ""))


def use(path):
    """Register a pack and make it the default."""
    path = resolve_instance(path)
    p = Pack(path).save()
    s = _load_settings()
    s["default"] = p.slug
    _save_settings(s)
    return p


def reset():
    """Forget the memoised pack (tests, and `questgen all` across packs)."""
    global _current, _pending
    _current = _pending = None
