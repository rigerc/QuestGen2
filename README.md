# questgen

Builds an FTB Quests book out of whatever a modpack has installed. Point it at
an instance, let it read the jars, and it writes chapters for the mods that are
there - expanding a hand-written book, or creating one from nothing.

It works on any pack. Nothing about a particular one is compiled in: paths,
sizes and the handful of editorial decisions a rule cannot make all live in
`packs/<slug>/pack.json`, and one checkout drives as many packs as you like.

```
py questgen.py use ~/…/Instances/My Pack     # point it at a pack
py questgen.py index                         # read the jars
py questgen.py dump			     # install / `--collect` the KubeJS registry dump - (run singleplayer right after this)
py questgen.py all --write                   # build the book
```

Every command takes `--pack <path-or-slug>`; without one it uses the pack set
by `use`, or the instance the current directory is inside.

## Commands

| command | what it does |
| --- | --- |
| `use <path>` | register a pack and make it the default |
| `packs` | list the packs questgen knows about |
| `info` | every path resolved for the current pack |
| `init` | create an empty quest book, for a pack with none |
| `index` | read the jars: mod map and item evidence |
| `dump` | install / `--collect` the KubeJS registry dump |
| `tags` | read the item tag dump: a tag, an item, or a search |
| `mobs` | read the entity dump (`--bosses` for the boss list) |
| `challenges` | kill-quota and boss chapters (`--write --all`) |
| `worlds` | read the biome and dimension dumps |
| `explore` | biome and dimension chapters (`--write --all`) |
| `generate` | expand existing chapters to target size |
| `newchapters` | add chapters for mods that have none |
| `repair` | fix an existing book in place, ids unmoved |
| `audit` | structural check: ids, groups, links, layout |
| `check` | quest items with no evidence of existing, or no way to get them |
| `lint` | titles that are not titles (`--desc` for descriptions) |
| `regroup` | chapter groups: `--check --save --restore --write` |
| `relink <snap>` | rebuild dependencies from a snapshot, by position |
| `all` | generate, newchapters, challenges, explore, repair, audit |
| `forget` | delete questgen's state for a pack |

Nothing writes until you pass `--write`; without it every stage prints what it
would do. Each module still runs on its own (`python3 generate.py --write`) if
you would rather drive it that way.

## What lives where

The instance is only ever read from and written to under
`config/ftbquests/quests/`. Everything questgen derives about a pack lives
beside this package:

```
packs/<slug>/
    pack.json            paths and tuning; the only file you edit by hand
    modmap.pkl           jar -> mod id -> owned namespaces
    evidence.pkl         what the jars prove is a real item
    registry.json        the live registry dump, once collected
    item_tags.json       every item tag and its members, from the same dump
    entities.json        every mob: health, category, tags, from the same dump
    biomes.json          every biome: climate, tags, which dimensions place it
    dimensions.json      every dimension: its type flags, and its biome list
    chapters_pristine/   the book as it was before the first run
    chapter_groups.json  each chapter's group, recorded by title
```

`questgen.json` at the top records which pack is the default.

## Two stages

`generate` expands the chapters that already exist. `newchapters` creates
chapters for installed mods that had none. They run in that order:

```
python3 questgen.py generate --write      # existing chapters -> target size
python3 questgen.py newchapters --write   # + a chapter per uncovered mod
```

Existing quests are never touched - ids, positions, tasks and rewards survive
verbatim, which is what preserves player progress and the hand-authored
opening of each chapter. New quests are appended below and wired into the
existing graph.

`generate` always builds from `chapters_pristine/`, snapshotted on the first
run, so re-running replaces the generated quests rather than stacking a second
set on top of them. `newchapters` only adds files and appends to
`chapter_groups.snbt`; it never edits an existing chapter, and running it twice
adds nothing the second time.

A pack with no book at all snapshots nothing, has nothing to expand, and gets
its whole book from `newchapters` after `init`.

## What an item id has to prove

Treating an `item.<mod>.<thing>` line in `en_us.json` as proof of an item
invents items. Mods keep tooltips and GUI strings under keys of that shape, so
a lang-only pass produces quests asking for `betterarcheology:growth_totem_
tooltip` and whole chapters of `aestheticshelving:copper_ore`, titled after
whatever the lang value happened to say.

`evidence.pkl` (built by `index`) is the answer. An id counts as an item only
with a model, a recipe, an item tag, a loot drop or an advancement behind it; a
blockstate alone means a placed block, not something you can hold. `names.py`
wraps that, and also refuses a lang value that cannot be a name - a format
string (`"Alchemical Sulfur %s"`), a sentence, a tooltip - falling back to
unpicking the id.

Two kinds of item appear in no jar. Scripts that register items at runtime are
read out of `kubejs/startup_scripts/` directly; anything else goes in
`extra_items` in `pack.json`. GTCEu generates its material items from a lang
list crossed with TagPrefix templates, which `names.py` reconstructs - and
which costs nothing on a pack without GTCEu.

`repair` fixes an existing book in place against all of that, without moving a
single quest id. `check` reports.

## Registered, and still not something to ask for

Being in the registry is not the same as being obtainable. Mods ship an example
scroll to show what a spell looks like, a debug wand that spawns a djinni, an
icon registered only so JEI has something to draw on a category tab. The game
hands all of them over in creative and no player can ever get one, so a quest
asking for one cannot be finished.

`names.obtainable()` drops them, and `generate.load_registry()` is the single
door every generated quest's item comes through, so `generate` and
`newchapters` both see a pool with none in it. The rule is a list of words
looked for in the positions they actually turn up in - `example`, `debug`,
`dev`, `test`, `dummy`, `placeholder`, `icon`, `jei`, `missing`, `unused` -
with one way out: evidence that the pack ships a way to come by the thing.
`botania:placeholder` is craftable and stays; `ae2:debug_card` is not and goes.

The positions matter, and so does what is *not* on the list.
`forbidden_arcanus:blood_test_tube` is a real item and `avaritia:test_sword` is
not, so `test` only counts leading or trailing. `broken` and `null` are absent
entirely - `minecraft:broken_elytra` and `malum:null_slate` are things you can
hold. Nor is `creative` a rule: this pack's own KubeJS scripts put a recipe on
AE2's creative cells, which is exactly the kind of decision no rule can make
for a pack.

That is what `skip_items` in `pack.json` is for - ids, or ids with a `*` in
them:

```json
"skip_items": ["ae2:creative_*", "somemod:tutorial_sword"]
```

`repair` swaps an unobtainable item out of a generated quest the same way it
handles an id that was never registered, leaving hand-written quests alone -
whoever wrote one may be handing the item over themselves. `check` lists them
under **C**. Rewards are never touched: a reward gives the item to the player,
so an unobtainable one there is the point rather than a fault.

## The registry dump

For the native NeoForge exporter, its five output files, operator refresh command, and Python collection steps, see [NeoForge live registry dump documentation](docs/NEOFORGE_REGISTRY_DUMP.md).

The evidence index is inference. A dump of the live registry is not, so a pass
against it is what makes the item ids certain.

For NeoForge 1.21.1 servers using the native QuestGen mod, the live dump is
built in: it runs automatically shortly after startup, shows its current stage
in a boss bar, and can be refreshed by an operator with `/questgen dump`.
It writes the same five files to `kubejs/exported/` for compatibility with the
Python collector. After the automatic or manual export, run
`python3 questgen.py dump --collect` to copy the files into QuestGen's pack
state. KubeJS users can continue with the temporary-script flow below.

On a pack with KubeJS:

1. `python3 questgen.py dump` - installs a throwaway script into
   `kubejs/server_scripts/`.
2. Launch the pack and load a **single-player** world. `ServerEvents.loaded`
   only fires on the machine hosting the world, so joining a server runs the
   server's scripts, not this one.
3. Wait for `[quest dump] wrote N items …` in chat, then quit.
4. `python3 questgen.py dump --collect` - copies the result into the pack's
   state and removes the script again.

Every stage then prints `LIVE DUMP` instead of falling back to the evidence
index. Prefer `repair` over re-running `generate`: it corrects the book in
place against the dump, where regenerating rebuilds it from
`chapters_pristine/`.

The same run writes `item_tags.json` beside the items, collected into the
pack's state alongside `registry.json`. The jars carry tag *files*, which the
evidence index already reads, but a tag file is only a fragment:
`forge:ingots/iron` is assembled from every mod that contributes to it, minus
whatever a datapack or a KubeJS script took back out. The dump is the
assembled result. `questgen.py tags` reads it:

```
questgen.py tags                       what was collected, and the biggest tags
questgen.py tags forge:ingots/iron     the items in a tag
questgen.py tags minecraft:iron_ingot  the tags an item is in
questgen.py tags ingots                tags whose id contains this
```

In code it is `names.tags()` (tag -> members), `names.tags_of()` (the
inverse) and `names.tag_members("#forge:ingots/iron")`, all of which return
empty rather than failing when no dump has been collected.

Tags are read off the item registry, not by asking each of 138k stacks what it
belongs to. That reverse lookup is what the first version did, and it produced
an empty file: `ItemStack#getTags()` hands back a Java `Stream`, `.forEach` on
one needs Rhino to coerce a script function into a `Consumer`, and it will
not - so every iteration threw into the `catch` that was there to tolerate a
single bad stack. Nothing in this script calls `.forEach` on a Java stream
now; it walks `.iterator()` by hand.

## Mobs, and the two chapters built from them

The same run writes `entities.json`: every mob the game registered, with its
health, attack damage, spawn category and entity tags. Only mobs - the dump
keeps an entity if it has a default attribute supplier, which is true of
everything that lives and false of arrows, boats and item frames, so the file
needs no list of things to exclude.

That file is the reason `challenges` and `bosses` can exist. No jar says which
of a mod's entities is a boss: it registers `netherite_monstrosity` and
`ignited_revenant` the same way, and only their health tells you that one is
the end of the mod and the other comes in packs of six. Health is a runtime
attribute, so without a collected dump this stage stops rather than guessing.

```
questgen.py mobs                     what was collected, and the toughest
questgen.py mobs --bosses            the boss list, and why each one qualified
questgen.py mobs minecraft:zombie    one mob's record, with its kill quota
questgen.py challenges --write       build the two chapters
questgen.py challenges --write --all as many chapters as the mob list needs
```

A mob is a boss if an entity tag says so, or its name does, or it has 100+
health - in that order, because a mod that ships a `bosses` tag is right about
its own mobs in a way a threshold is not. `golem`, `ravager` and `villager`
are excluded by name however heavy they get. `challenges` takes what is left
that is hostile, groups it three mobs to a quest by mod, and sets one quota per
quest from the toughest thing in it: 48 kills for something with 10 health,
down to 4 for something with 90. Bosses are killed once, or twice if they only
just qualified.

Both chapters are ordered easiest-first and filed under Adventure & Combat.
`challenges` fills one chapter of each kind by default, taking mods in turn so
the first chapter is representative rather than ninety per cent of whichever
mod added the most mobs; `--all` emits as many as it takes. The two filenames
belong to this stage - a re-run rewrites them, and a run that splits
differently removes the chapters it superseded - so hand edits to
`challenges.snbt` or `bosses.snbt` will not survive. Everything else in the
book is left alone, and `repair` skips quests with no item tasks, so it never
touches a kill quest.

`all` runs this stage too, but only for a pack that has an entity dump; there
is nothing to skip for a pack that has not collected one.

## Biomes and dimensions

The dump writes these two as well, and they are the same argument as the mobs
only more so. Biomes are a *datapack* registry: a datapack can add one, a
config can switch a worldgen mod's whole set off, and the jar looks identical
either way, so the only honest list is the one hanging off the running server.
Nor does any jar say which dimension a biome is in - that is a property of the
chunk generator that can place it, so the script asks every loaded level's
biome source what it can generate and inverts the answer.

That inversion is also the filter. A biome no generator claims is one a quest
must never ask for; mods ship them, as leftovers or behind a config the pack
turned off, and `explore` counts them out and says how many.

Which makes the dimension walk load-bearing twice over: a dump with no
dimensions in it has no *placed* biome either, so both chapters come out empty.
`explore` and `worlds` both say so rather than quietly building nothing.

The walk is also where Rhino's second trap lives. It does not always hand a
zero-argument Java method back as a function - `ServerLevel#dimension()`
arrives as a plain object, and `level.dimension()` throws *"Cannot call
property dimension … it is not a function, it is 'object'"*, which took the
whole walk with it and left `dimensions.json` at `{}`. Every member in that
section is read through a helper that calls what is callable and takes what is
not, tries both spellings where a mapping might have changed one
(`getChunkSource` / `chunkSource`), and falls back to the level stem registry
if no level answers at all.

```
questgen.py worlds                       dimensions, biomes by kind and by mod
questgen.py worlds minecraft:the_nether  one dimension, its flags and biomes
questgen.py worlds minecraft:plains      one biome
questgen.py explore --write              build the chapters
```

`dimensions` is one `dimension` task per world, overworld-nether-end first and
then whatever the mods added, with the practical warning in the description -
beds explode, one block here is 8 out there. `biomes` is one `biome` task per
biome, three to a quest, grouped by dimension and then by what kind of place
it is: the `is_forest` / `is_ocean` / `is_peak` tags sort 400 biomes into
forests, oceans and mountains, which is the difference between a chapter and a
list. Both are filed under Worlds & Exploration.

## Pages

A generated chapter is exactly the kind that runs long - 400 biomes, and no
editorial hand deciding which of them matter. FTB will accept a chapter three
hundred quests tall and show it as one endless scroll.

So generated chapters are paged: `row` across, `page_rows` down, and the
overflow starts a new chapter instead of a longer one. The new page's opening
quest depends on the last quest of every row of the page before it, which is
what "the previous chapter has been completed" means once the page is wired as
rows - each row is a left-to-right chain, so its last quest implies the whole
row, and seven ids cover a full page where depending on everything would write
forty-two.

FTB resolves dependencies by quest id across the whole book, so this needs no
chapter-level link - which the format does not have. `audit` counts those
cross-chapter references separately from broken ones, so a real break cannot
hide behind a pile of intentional links.

`challenges`, `bosses`, `biomes` and `dimensions` all page this way. Each
stage owns its filenames: a re-run rewrites them, and a run that pages
differently removes the chapters it superseded.


Two things `JsonIO.write` does that cost an evening if you do not know them:
paths resolve against the **instance root**, not `kubejs/`, and it will not
create a missing directory - `"exported/items.json"` aimed at
`<instance>/exported/` and threw `NoSuchFileException`. The script writes the
full `kubejs/exported/items.json` and falls back to `kubejs/` if that directory
has gone missing; `--collect` accepts either.

## Tuning a pack

Everything in `config.DEFAULTS` can be overridden per pack in
`packs/<slug>/pack.json`. The ones worth knowing:

| key | default | what it does |
| --- | --- | --- |
| `target_min` / `target_max` | 42 / 50 | chapter size band |
| `row` | 6 | quests per row in a generated block |
| `page_rows` | 7 | rows before a generated chapter starts a new page |
| `big_mod_items` | 40 | items before a mod earns its own chapter |
| `chapter_target` | 46 | quests in a generated chapter |
| `skip_chapters` | `[]` | chapters `generate` must leave alone |
| `extra_namespaces` | `{}` | chapter -> namespaces it may widen into |
| `retitle` | `{}` | chapter -> title, when its scope widened |
| `merge` | `{}` | chapter -> chapter it should be folded into |
| `group_moves` | `{}` | chapter -> theme, overriding the guess |
| `extra_items` | `[]` | ids registered by something questgen cannot read |
| `skip_items` | `[]` | ids no quest may ask for; `*` allowed |
| `vanilla_jar` | auto | the client jar, if it is somewhere unusual |

`extra_namespaces` is only needed for editorial choices. Two cases are found
without being told: the other namespaces belonging to a mod a chapter already
draws on, and namespaces that extend the chapter's own name - a `sophisticated`
chapter finds sophisticatedbackpacks, sophisticatedstorage and
sophisticatedcore by itself.

## Ids FTB Quests will accept

FTB parses every id - quest, task, reward, chapter group - as a **signed** Java
long, so anything from `8000000000000000` up overflows and it quietly mints a
replacement the first time it loads the book. Raw md5 lands there half the
time, which cost one pack, on first load:

* 8062 of 16102 quest ids renumbered,
* six of the twelve chapter group ids renumbered, so the 158 chapters pointing
  at them lost their group and six groups showed up empty,
* every dependency that named a renumbered quest silently dropped - 339
  chapters fell apart into disconnected islands.

`generate.hexid` masks the top bit; `audit` counts any id that would still
overflow. `relink` rebuilds lost dependencies by matching quests on
(chapter, x, y), which the renumbering does not touch, and `regroup --save` /
`--restore` re-point chapters at their group by **title** rather than by id,
since titles survive.

## Text FTB Quests will accept

`&` is a colour-code prefix to FTB's text parser, so a title reading
`Tech & Machines` fails validation with *"Invalid formatting! You must escape
whitespace after & with \\&"*. A chapter group in that state takes every
chapter pointing at it down with it, which is the likely reason groups have
gone missing before.

Every literal ampersand is written `\&` at the point the text is made -
`phrasing.escape_amp`, applied across titles, subtitles, descriptions and
chapter group titles. `lint` flags any that come back. Group and chapter
matching compares titles with the escape normalised away, so it works either
way.

## Editing files the game has written

Loading the book once rewrites every `.snbt`, and FTB writes two things a naive
SNBT reader cannot read back:

* NBT typed arrays - `provider_id: [I; -755533365, …]`. Parsed as a list whose
  first element is the string `"I;"`, and written back that way, which corrupts
  an item's UUID.
* namespaced NBT keys - `theurgy:divination.setting.range: 96`, where the key
  contains the same colon that separates it from its value.

Both are handled, and any item field may be either a bare id string or a full
`{ Count: 1, id: "…", tag: {…} }` stack - `repair.item_id()` reads either.

`snbt.py` round-trips a hand-written chapter byte-identically, so any diff a
run produces is a change the generator meant to make. `repair` is idempotent: a
second run reports nothing to do.

## Quest visibility

Nothing questgen writes hides a quest - no chapter or quest sets a `hide_*`
flag, and `default_hide_dependency_lines: false` is on every generated chapter,
so all dependency lines draw. Access is controlled by `progression_mode` in
`data.snbt`:

* `linear` - a quest cannot be *started* until its dependency is complete
* `flexible` - tasks in dependent quests can be progressed at any time; a quest
  still cannot be *completed* before its dependency is

`init` writes `flexible` for a new book.

## Files

| file | what it does |
| --- | --- |
| `config.py` | which pack, and where everything in it is |
| `themes.py` | the seven groups generated chapters are filed under |
| `generate.py` | expands existing chapters |
| `newchapters.py` | creates chapters for mods that had none |
| `challenges.py` | the kill-quota and boss chapters |
| `explore.py` | the biome and dimension chapters |
| `worlds.py` | the pack's biomes and dimensions, grouped into places |
| `pages.py` | page geometry, and chaining a full page to the next |
| `mobs.py` | what the pack's mobs are, and which of them are bosses |
| `modmap.py` | rebuilds `modmap.pkl`: jar -> mod id -> owned namespaces |
| `evidence.py` | rebuilds `evidence.pkl`: models, recipes, tags, loot, advancements |
| `classify.py` | groups items into families by tier, category and variant |
| `phrasing.py` | quest titles and description templates |
| `names.py` | is this id an item, and what is it called |
| `snbt.py` | reader/writer for the FTB Quests SNBT dialect |
| `graph.py` | exports chapters, quests, tasks and rewards as an agent-friendly graph |
| `repair.py` | fixes an existing book in place; ids and positions never move |
| `audit.py` | structural check: duplicate ids, broken deps, overlaps, layout |
| `check_items.py` | quest items with no evidence, and titles that are not names |
| `lint_titles.py` | format strings, bad colour codes, mojibake, lang keys |
| `relink.py` | rebuilds dependency links from a snapshot, matching by position |
| `regroup.py` | moves a chapter between groups; records and restores the map |
| `find_join_items.py` | config settings that hand a player items on first join |
| `index2.py` | the older, looser index; superseded by `evidence.py` |
| `resources/dump_registry.js` | the KubeJS script `questgen dump` installs |


## AI-agent graph export

Run the complete collect → index → generate → graph → validate workflow with one command: `py scripts/ai_agent_pipeline.py --pack <instance-path>`. It writes a provenance-rich DAG to `packs/<pack-slug>/agent/questgen-graph.json`. This full pipeline updates generated FTB quest content; use `--no-generate` to analyze the current book without regenerating it. See [Full AI-agent pipeline](docs/AI_AGENT_PIPELINE.md) for prerequisites, stages, options, and limitations.

For the full JSON contract, node/edge definitions, examples, and agent integration guidance, see [Quest graph export documentation](docs/QUEST_GRAPH_EXPORT.md).

Export the current FTB Quests book as a deterministic JSON graph for AI agents and other tooling:

```bash
py questgen.py graph

# Export the generated Boundless questpack instead
py questgen.py graph --format boundless
```

By default this writes `quest_graph.json` into the selected pack's QuestGen2 state directory. Use `--output <path>` to choose another destination. The source SNBT files are read-only. The versioned graph schema contains chapter, quest, task, and reward nodes, with `contains`, `prerequisite`, `has_task`, and `has_reward` edges. Node IDs retain the source FTB IDs (prefixed by node type); prerequisite edges point from the prerequisite quest to the quest it unlocks. Output nodes and edges are sorted for reproducible diffs.

Pass `--format boundless` to read the generated Boundless questpack at `config/boundless/questpacks/questgen2-<pack-slug>/`. That graph represents categories, subcategories, quests, completion objectives, rewards, prerequisite dependencies, and incompatible dependencies. Both formats use schema version 1 and the same `nodes` / `edges` envelope; `graph_type` identifies the source format.

## Boundless output

QuestGen2 can generate the same modpack progression as a Boundless questpack
without changing or overwriting the instance's FTB Quests book:

```bash
py questgen.py all --format boundless --write
```

The Boundless backend uses an isolated FTB intermediate under QuestGen2's
temporary pack state, then writes a current editor-managed questpack to
`config/boundless/questpacks/questgen2-<pack-slug>/`. The output contains
`boundless/pack.json` and the current Boundless data layout:

```
data/<namespace>/quests/
    categories/*.json
    sub-category/*.json
    *.json
```

Existing FTB generation remains the default:

```bash
py questgen.py all --write
```

To export an already-generated FTB book without running generation again:

```bash
py questgen.py boundless --write
```

The exporter carries over quest names, descriptions, icons, dependencies,
item collection, mob kills, biome and dimension objectives, advancement and
effect objectives, checkmark steps, XP objectives, item/XP rewards, and
supported command/function/loot-table/advancement rewards. Unsupported FTB
task types are reported and omitted rather than silently converted to a
different objective. The generated pack is replaced only when its metadata
identifies it as QuestGen2-managed; an unrelated pack with the same name is
never overwritten.

The exporter creates list-layout categories and maps each FTB chapter to a
Boundless sub-category. It preserves quest dependencies and supported
objectives/rewards, but does not carry over FTB's exact node coordinates,
chapter backgrounds, or editor-only visual styling. After generation, install
Boundless on the client and server and run `/boundless reload` if the pack is
already open in-game.


## Riven launcher support

QuestGen2 can discover and register BX-Team Riven instances, run the full AI-agent pipeline against an installed instance, and drive Riven's pack-project check/test/pull workflow. Start with:

```bash
python3 scripts/riven.py list
python3 scripts/riven.py use <instance-id>
python3 scripts/riven.py pipeline <instance-id> --no-generate
```

For Riven pack projects containing `riven.json`, use `python3 scripts/riven.py project check|test|pull`. See [Riven integration](docs/RIVEN_INTEGRATION.md).
