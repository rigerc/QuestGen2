// TEMPORARY - registry dump for quest authoring. Delete once the quest book
// work is finished; it does nothing at runtime except write the files below.
//
// Static analysis of the mod jars cannot tell a registered item from a
// leftover model or lang entry - thermal:flux_pump has both and does not
// exist. This writes what the game actually registered, which is the only
// list a quest can safely point at.
//
// Output:
//   kubejs/exported/items.json      every registered item id + its name
//   kubejs/exported/item_tags.json  every item tag id + its members
//   kubejs/exported/entities.json   every mob: name, category, health, tags
//   kubejs/exported/biomes.json     every biome: climate, tags, dimensions
//   kubejs/exported/dimensions.json every dimension: its type, and its biomes
//
// JsonIO.write resolves against the instance root, not the kubejs folder, and
// it will not create the directory it is writing into - "exported/items.json"
// aimed at <instance>/exported/ and threw NoSuchFileException. Hence the full
// path, and the fallback below for the case where kubejs/exported/ is missing.
//
// To run: launch the pack, load any world (a fresh creative flat world is
// fine), wait for the chat line "[quest dump] wrote N items", then quit.

var DIR = 'kubejs/exported/';
var FALLBACK = 'kubejs/';

// The item dump takes the long way round - getName() on 138k stacks - so it
// is worth turning off when only the tags are being re-collected.
var DUMP_ITEMS = true;

function writeJson(name, data) {
    try {
        JsonIO.write(DIR + name, data);
        return DIR + name;
    } catch (err) {
        JsonIO.write(FALLBACK + name, data);
        return FALLBACK + name;
    }
}

// Rhino does not always hand a zero-argument Java method back as a function.
// ServerLevel#dimension() arrives as a plain object - "Cannot call property
// dimension in object ServerLevel. It is not a function, it is 'object'" -
// and that throw took the whole dimension walk with it, which is what left
// dimensions.json at {} and every biome with no dimension to be placed in.
// So: ask for the member, and only call it if calling is a thing that can be
// done to it.
function read(obj, name) {
    if (obj === null || obj === undefined) {
        return null;
    }
    var m = obj[name];
    if (m === undefined || m === null) {
        return null;
    }
    // Called as obj[name](), not m.apply(obj) - a Java method reached through
    // Rhino wants its receiver from the call, the same way the rest of this
    // script gets one.
    return typeof m === 'function' ? obj[name]() : m;
}

// The same member under any of the names it might answer to, since which
// spelling survives depends on the mapping - getChunkSource() or chunkSource.
function readAny(obj, names) {
    for (var i = 0; i < names.length; i++) {
        try {
            var v = read(obj, names[i]);
            if (v !== null && v !== undefined) {
                return v;
            }
        } catch (err) {
            // wrong name for this mapping - try the next one
        }
    }
    return null;
}

// Java streams and JS functions do not mix. Rhino will not reliably coerce a
// script function into the Consumer that Stream#forEach wants, which is how
// the first version of this script silently produced zero tags: every call
// threw, and the catch inside the loop ate all 138k exceptions. Everything
// below walks iterators by hand instead.
function each(javaThing, fn) {
    var it = read(javaThing, 'iterator');
    if (it === null) {
        return;
    }
    while (it.hasNext()) {
        fn(it.next());
    }
}

ServerEvents.loaded(function (event) {

    var BuiltIn = Java.loadClass('net.minecraft.core.registries.BuiltInRegistries');
    var ITEM = BuiltIn.ITEM;

    function idOf(holder) {
        return ITEM.getKey(holder.value()).toString();
    }

    // --- items ----------------------------------------------------------

    var items = {};
    var count = 0;

    if (DUMP_ITEMS) {
        Item.getTypeList().forEach(function (id) {
            var name = id;
            try {
                // Resolves through the loaded language file on an integrated
                // server; on a dedicated server it falls back to the raw key,
                // which is still usable.
                name = Item.of(id).getName().getString();
            } catch (err) {
                // A broken item stack should not abort the whole dump.
            }
            items[id] = name;
            count++;
        });
    }

    // --- tags -----------------------------------------------------------
    //
    // Read straight off the registry rather than inverting the item list.
    // Registry#getTags() hands back (TagKey, HolderSet) pairs already bound
    // for this server, so this is a few thousand iterations instead of a
    // reverse lookup on every stack in the game - and it keeps empty tags
    // out of the file, same as before.

    var tags = {};
    var tagCount = 0;
    var how = 'registry pairs';

    try {
        each(ITEM.getTags(), function (pair) {
            var key = pair.getFirst().location().toString();
            var members = [];
            each(pair.getSecond(), function (holder) {
                members.push(idOf(holder));
            });
            if (members.length > 0) {
                tags[key] = members;
                tagCount++;
            }
        });
    } catch (err) {
        console.error('[quest dump] registry pair walk failed: ' + err);
    }

    // Fallback: name the tags first, then resolve each one. Costs an extra
    // lookup per tag but survives getTags() being shaped differently.
    if (tagCount === 0) {
        how = 'tag names';
        try {
            each(ITEM.getTagNames(), function (tagKey) {
                var key = tagKey.location().toString();
                var holders = ITEM.getTag(tagKey);
                if (!holders.isPresent()) {
                    return;
                }
                var members = [];
                each(holders.get(), function (holder) {
                    members.push(idOf(holder));
                });
                if (members.length > 0) {
                    tags[key] = members;
                    tagCount++;
                }
            });
        } catch (err) {
            console.error('[quest dump] tag name walk failed: ' + err);
        }
    }

    // Last resort: the original reverse lookup, with the iterator fix and
    // with the first failure actually reported instead of swallowed.
    if (tagCount === 0) {
        how = 'reverse lookup';
        var reported = false;
        Item.getTypeList().forEach(function (id) {
            try {
                each(Item.of(id).getTags(), function (tag) {
                    var key = tag.location().toString();
                    if (tags[key] === undefined) {
                        tags[key] = [];
                        tagCount++;
                    }
                    tags[key].push(id);
                });
            } catch (err) {
                if (!reported) {
                    reported = true;
                    console.error('[quest dump] ' + id + ' tag lookup failed: ' + err);
                }
            }
        });
    }

    // --- entities ---------------------------------------------------------
    //
    // A kill task names an entity type, so the quest book needs the same
    // certainty about mobs that items.json gives it about items. Health is
    // what decides whether something is a boss or a thing you kill fifty of,
    // and it comes from DefaultAttributes rather than from spawning anything:
    // the attribute supplier is registered per type, so it can be read on a
    // loaded server without putting a mob in the world.
    //
    // hasSupplier is also the honest test for "is this a mob at all" - only
    // LivingEntity types have one, which leaves out arrows, boats and item
    // frames without needing a list of them.

    var ENTITY = BuiltIn.ENTITY_TYPE;
    var DefaultAttributes = Java.loadClass('net.minecraft.world.entity.ai.attributes.DefaultAttributes');
    var Attributes = Java.loadClass('net.minecraft.world.entity.ai.attributes.Attributes');

    var entities = {};
    var mobCount = 0;

    // tag -> members, inverted below onto each entity, so the Python side
    // gets one file rather than two that have to be joined.
    var entityTags = {};
    try {
        each(ENTITY.getTags(), function (pair) {
            var key = pair.getFirst().location().toString();
            each(pair.getSecond(), function (holder) {
                var id = ENTITY.getKey(holder.value()).toString();
                if (entityTags[id] === undefined) {
                    entityTags[id] = [];
                }
                entityTags[id].push(key);
            });
        });
    } catch (err) {
        console.error('[quest dump] entity tag walk failed: ' + err);
    }

    function attr(supplier, attribute) {
        if (supplier === null || !supplier.hasAttribute(attribute)) {
            return 0;
        }
        return Math.round(supplier.getValue(attribute) * 10) / 10;
    }

    try {
        each(ENTITY.keySet(), function (rl) {
            var id = rl.toString();
            var type = ENTITY.get(rl);
            if (type === null || !DefaultAttributes.hasSupplier(type)) {
                return;
            }
            var supplier = DefaultAttributes.getSupplier(type);
            var rec = {};
            try {
                rec.name = type.getDescription().getString();
            } catch (err) {
                rec.name = id;
            }
            rec.category = type.getCategory().getName();
            rec.health = attr(supplier, Attributes.MAX_HEALTH);
            rec.damage = attr(supplier, Attributes.ATTACK_DAMAGE);
            rec.armor = attr(supplier, Attributes.ARMOR);
            rec.width = Math.round(type.getWidth() * 100) / 100;
            rec.height = Math.round(type.getHeight() * 100) / 100;
            rec.summonable = type.canSummon();
            rec.fire_immune = type.fireImmune();
            rec.tags = entityTags[id] === undefined ? [] : entityTags[id].sort();
            entities[id] = rec;
            mobCount++;
        });
    } catch (err) {
        console.error('[quest dump] entity walk failed: ' + err);
    }

    // --- dimensions and biomes ---------------------------------------------
    //
    // Neither of these lives in BuiltInRegistries. Biomes are a datapack
    // registry, so the only copy that has the pack's own biomes in it is the
    // one hanging off the running server - registryAccess(), not the static
    // one the items came from.
    //
    // Which dimension a biome belongs to is not a property of the biome. It
    // is a property of the chunk generator that can place it, so it is read
    // the other way round: ask every loaded level's biome source what it can
    // generate, and invert that. A biome no generator claims (a mod ships it,
    // nothing places it) comes out with an empty list, which is worth
    // knowing before a quest asks a player to stand in one.

    // The key holder class, not the static registries above - different class,
    // one letter apart in the package.
    var RegistryKeys = Java.loadClass('net.minecraft.core.registries.Registries');
    var biomeReg = null;
    try {
        biomeReg = event.server.registryAccess().registryOrThrow(RegistryKeys.BIOME);
    } catch (err) {
        console.error('[quest dump] no biome registry: ' + err);
    }

    var dimensions = {};
    var biomeDims = {};
    var dimCount = 0;
    var dimHow = 'loaded levels';

    // The record the Python side reads, keyed by the name it reads it under.
    var TYPE_FLAGS = [
        ['has_ceiling', 'hasCeiling'],
        ['has_skylight', 'hasSkyLight'],
        ['ultrawarm', 'ultraWarm'],
        ['natural', 'natural'],
        ['bed_works', 'bedWorks'],
        ['respawn_anchor_works', 'respawnAnchorWorks'],
        ['piglin_safe', 'piglinSafe'],
        ['min_y', 'minY'],
        ['height', 'height'],
        ['coordinate_scale', 'coordinateScale']
    ];

    function typeRecord(type) {
        var rec = {};
        for (var i = 0; i < TYPE_FLAGS.length; i++) {
            try {
                var v = read(type, TYPE_FLAGS[i][1]);
                if (v !== null) {
                    rec[TYPE_FLAGS[i][0]] = v;
                }
            } catch (err) {
                // one flag missing is not worth losing the dimension over
            }
        }
        return rec;
    }

    // Every biome this generator can place, recorded both on the dimension
    // and, inverted, on the biome.
    function biomesOf(generator, id) {
        var mine = [];
        var source = readAny(generator, ['getBiomeSource', 'biomeSource']);
        if (source === null) {
            return mine;
        }
        each(readAny(source, ['possibleBiomes']), function (holder) {
            var key = readAny(holder, ['unwrapKey']);
            if (key === null || !key.isPresent()) {
                return;
            }
            var b = key.get().location().toString();
            mine.push(b);
            if (biomeDims[b] === undefined) {
                biomeDims[b] = [];
            }
            biomeDims[b].push(id);
        });
        return mine.sort();
    }

    try {
        each(readAny(event.server, ['getAllLevels', 'allLevels']),
             function (level) {
            var id = '?';
            try {
                id = String(readAny(readAny(level, ['dimension']), ['location']));
                if (id.indexOf(':') < 0) {
                    // Not a resource location: something further up gave way,
                    // and recording it under "null" would be worse than the
                    // fallback below.
                    throw 'dimension key read back as ' + id;
                }
                var rec = typeRecord(readAny(level, ['dimensionType']));
                rec.biomes = biomesOf(
                    readAny(readAny(level, ['getChunkSource', 'chunkSource']),
                            ['getGenerator', 'generator']), id);
                dimensions[id] = rec;
                dimCount++;
            } catch (err) {
                console.error('[quest dump] level ' + id + ': ' + err);
            }
        });
    } catch (err) {
        console.error('[quest dump] dimension walk failed: ' + err);
    }

    // Fallback: the level stem registry, which is what the levels were built
    // from. It needs no level to be loaded, so it also answers for a pack
    // whose dimensions the server had not opened yet.
    if (dimCount === 0) {
        dimHow = 'level stems';
        try {
            var stems = event.server.registryAccess()
                             .registryOrThrow(RegistryKeys.LEVEL_STEM);
            each(stems.keySet(), function (rl) {
                var id = rl.toString();
                try {
                    var stem = stems.get(rl);
                    var holder = readAny(stem, ['type']);
                    var rec = typeRecord(readAny(holder, ['value']) || holder);
                    rec.biomes = biomesOf(readAny(stem, ['generator']), id);
                    dimensions[id] = rec;
                    dimCount++;
                } catch (err) {
                    console.error('[quest dump] level stem ' + id + ': ' + err);
                }
            });
        } catch (err) {
            console.error('[quest dump] level stem walk failed: ' + err);
        }
    }

    var biomes = {};
    var biomeCount = 0;

    if (biomeReg !== null) {
        var biomeTags = {};
        try {
            each(biomeReg.getTags(), function (pair) {
                var key = pair.getFirst().location().toString();
                each(pair.getSecond(), function (holder) {
                    var k = holder.unwrapKey();
                    if (!k.isPresent()) {
                        return;
                    }
                    var b = k.get().location().toString();
                    if (biomeTags[b] === undefined) {
                        biomeTags[b] = [];
                    }
                    biomeTags[b].push(key);
                });
            });
        } catch (err) {
            console.error('[quest dump] biome tag walk failed: ' + err);
        }

        try {
            each(biomeReg.keySet(), function (rl) {
                var id = rl.toString();
                var biome = biomeReg.get(rl);
                var rec = {};
                try {
                    rec.temperature = Math.round(biome.getBaseTemperature() * 100) / 100;
                    rec.precipitation = biome.hasPrecipitation();
                } catch (err) {
                    rec.temperature = 0;
                    rec.precipitation = false;
                }
                rec.tags = biomeTags[id] === undefined ? [] : biomeTags[id].sort();
                rec.dimensions = biomeDims[id] === undefined ? [] : biomeDims[id].sort();
                biomes[id] = rec;
                biomeCount++;
            });
        } catch (err) {
            console.error('[quest dump] biome walk failed: ' + err);
        }
    }

    // --- write ------------------------------------------------------------

    var itemPath = DUMP_ITEMS ? writeJson('items.json', items) : '(skipped)';
    var tagPath = writeJson('item_tags.json', tags);
    var mobPath = writeJson('entities.json', entities);
    var biomePath = writeJson('biomes.json', biomes);
    var dimPath = writeJson('dimensions.json', dimensions);

    var msg = "[quest dump] wrote " + count + " items to " + itemPath +
              " and " + tagCount + " item tags (" + how + ") to " + tagPath +
              " and " + mobCount + " mobs to " + mobPath +
              " and " + biomeCount + " biomes, " + dimCount +
              " dimensions (" + dimHow + ")";
    console.info(msg);
    event.server.tell(msg);

    if (tagCount === 0) {
        console.error('[quest dump] no item tags found by any route - check ' +
                      'the errors above before collecting the dump.');
    }
    if (dimCount === 0) {
        // Worth saying twice: which dimension a biome is in comes out of this
        // walk, so a dump with no dimensions in it also has no biome anything
        // can place, and the whole `explore` stage has nothing to build from.
        var dimErr = '[quest dump] no dimensions found by any route - biomes ' +
                     'will have no dimension either. Check the errors above ' +
                     'before collecting the dump.';
        console.error(dimErr);
        event.server.tell(dimErr);
    }
});
