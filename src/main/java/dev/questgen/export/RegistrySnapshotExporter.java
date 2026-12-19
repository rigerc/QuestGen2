package dev.questgen.export;

import com.google.gson.*;
import com.mojang.serialization.JsonOps;
import dev.questgen.adapter.AdapterRegistry;
import dev.questgen.data.*;
import dev.questgen.graph.ProgressionGraphBuilder;
import dev.questgen.QuestRepository;
import dev.questgen.SnbtCodec;
import net.minecraft.core.Holder;
import net.minecraft.core.Registry;
import net.minecraft.tags.TagKey;
import net.minecraft.core.registries.Registries;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.resources.ResourceLocation;
import net.minecraft.resources.ResourceKey;
import net.minecraft.resources.RegistryOps;
import net.minecraft.SharedConstants;
import net.minecraft.server.MinecraftServer;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.item.crafting.Ingredient;
import net.minecraft.world.level.levelgen.structure.Structure;
import net.minecraft.world.level.levelgen.structure.StructureSet;
import net.minecraft.world.level.levelgen.feature.ConfiguredFeature;
import net.minecraft.world.level.levelgen.placement.PlacedFeature;
import net.minecraft.world.level.storage.loot.LootTable;
import net.minecraft.world.level.storage.loot.LootDataType;
import net.minecraft.world.item.Items;
import net.minecraft.world.item.BucketItem;
import net.neoforged.fml.ModList;
import net.neoforged.neoforge.fluids.FluidType;

import java.io.IOException;
import java.nio.file.Path;
import java.util.*;
import java.util.concurrent.CompletableFuture;
import java.util.function.Function;

/**
 * Converts runtime registry data into detached, normalized records and publishes
 * a snapshot. Extraction runs on the server thread; ExportManager only receives
 * immutable JSON copies and never retains live game objects.
 */
public final class RegistrySnapshotExporter {
    private static final AdapterRegistry ADAPTERS = new AdapterRegistry();
    private RegistrySnapshotExporter() {}

    /** Registration hook for optional integration mods. */
    public static void registerAdapter(dev.questgen.adapter.QuestDataAdapter adapter) {
        ADAPTERS.register(adapter);
    }

    private record Collected(QuestDataCollector collector, Map<String, String> runtime) {}

    public static ExportManager.PublishedSnapshot export(MinecraftServer server,
            JsonObject items, JsonObject itemTags, JsonObject entities,
            JsonObject dimensions, JsonObject biomes) throws IOException {
        Collected collected = collect(server, items, itemTags, entities, dimensions, biomes);
        return ExportManager.publish(server.getServerDirectory(), collected.collector(), 3, collected.runtime());
    }

    public static CompletableFuture<ExportManager.PublishedSnapshot> exportAsync(MinecraftServer server,
            JsonObject items, JsonObject itemTags, JsonObject entities,
            JsonObject dimensions, JsonObject biomes) {
        Collected collected = collect(server, items, itemTags, entities, dimensions, biomes);
        return ExportManager.publishAsync(server.getServerDirectory(), collected.collector(), 3, collected.runtime());
    }

    private static Collected collect(MinecraftServer server, JsonObject items, JsonObject itemTags,
            JsonObject entities, JsonObject dimensions, JsonObject biomes) {
        QuestDataCollector collector = new QuestDataCollector();
        addItems(collector, items);
        addTags(collector, itemTags);
        addRegistryTags(collector, BuiltInRegistries.BLOCK, BuiltInRegistries.BLOCK::getKey, "block", "minecraft:block");
        addRegistryTags(collector, BuiltInRegistries.ENTITY_TYPE, BuiltInRegistries.ENTITY_TYPE::getKey, "entity", "minecraft:entity_type");
        addRegistryTags(collector, BuiltInRegistries.FLUID, BuiltInRegistries.FLUID::getKey, "fluid", "minecraft:fluid");
        var biomeRegistry = server.registryAccess().registryOrThrow(Registries.BIOME);
        addRegistryTags(collector, biomeRegistry, biomeRegistry::getKey, "biome", "minecraft:worldgen/biome");
        Set<String> seenLootTables = new HashSet<>();
        addEntities(collector, entities, seenLootTables, server);
        addMods(collector);
        addRawRegistry(collector, "dimensions", "dimension", "minecraft:dimension_type", dimensions);
        addRawRegistry(collector, "biomes", "biome", "minecraft:worldgen/biome", biomes);
        addSpawns(collector, server, seenLootTables);
        addStructures(collector, server);
        addStructureSets(collector, server);
        addWorldgenFeatures(collector, server);
        addDerivedWorldRelationships(collector);
        addBlocks(collector, seenLootTables, server);
        addAllLootTables(collector, server, seenLootTables);
        addFluids(collector);
        addRecipes(collector, server);
        addQuestbook(collector, server);

        collector.ensureDataset("loot_tables");
        collector.ensureDataset("structures");
        collector.ensureDataset("structure_sets");
        collector.ensureDataset("placed_features");
        collector.ensureDataset("configured_features");
        collector.ensureDataset("machines");
        collector.ensureDataset("spawn_entries");
        collector.diagnostic("loot_tables", "Runtime loot table definitions are preserved; global loot modifiers and context-dependent dynamic drops are not resolved into guaranteed item outcomes.");
        collector.diagnostic("structures", "Structure biome allowlists and spawn overrides are exported; dimension associations are derived and actual generated locations are not observed.");
        collector.diagnostic("placed_features", "Placed feature registry definitions and biome associations are exported; only ore target block states are normalized as generated resources.");
        collector.diagnostic("configured_features", "Configured feature definitions are exported; custom feature configurations may require mod-specific interpretation.");
        collector.diagnostic("machines", "Machine capabilities require mod-specific adapters.");
        collector.diagnostic("entities", "Living entity default attributes and default loot-table IDs are exported; spawn placement predicates and non-biome spawn overrides are not included.");
        collector.diagnostic("blocks", "Block registry identities, item forms, default loot table IDs and default-state descriptions are exported; hardness and harvest requirements are not yet extracted.");
        collector.diagnostic("spawn_entries", "Biome spawn weights and pack sizes are exported; spawn placement predicates and structure-specific spawn overrides are not yet extracted.");
        collector.diagnostic("dimensions", "Dimension records describe currently loaded levels; unloaded dimension stems are not included.");
        collector.diagnostic("biomes", "Biome registry records do not establish actual generated locations or structure placement.");
        collector.diagnostic("recipes", "Ingredient codec predicates and serializer IDs are preserved; serializer conditions, machine requirements, processing duration, energy, and secondary outputs need adapter-specific extraction.");

        ADAPTERS.extractAvailable(server.registryAccess(), collector);
        ProgressionGraphBuilder.addRecipeRelationships(collector);

        Map<String, String> runtime = new TreeMap<>();
        runtime.put("minecraft_version", SharedConstants.getCurrentVersion().getName());
        runtime.put("neoforge_version", ModList.get().getModContainerById("neoforge")
            .map(container -> container.getModInfo().getVersion().toString()).orElse("unknown"));
        runtime.put("mod_count", Integer.toString(ModList.get().size()));
        runtime.put("adapter_count", Integer.toString(ADAPTERS.versions().size()));
        runtime.put("adapter_versions", String.join(",", ADAPTERS.versions()));
        return new Collected(collector, Map.copyOf(runtime));
    }

    private static void addItems(QuestDataCollector collector, JsonObject source) {
        for (Map.Entry<String, JsonElement> entry : source.entrySet()) {
            JsonObject record = base(entry.getKey(), "item", "minecraft:item");
            record.addProperty("display_name", entry.getValue().getAsString());
            JsonObject properties = new JsonObject();
            var item = BuiltInRegistries.ITEM.get(ResourceLocation.parse(entry.getKey()));
            ItemStack defaultStack = new ItemStack(item);
            properties.addProperty("max_stack_size", item.getMaxStackSize(defaultStack));
            properties.addProperty("max_durability", item.getMaxDamage(defaultStack));
            record.add("properties", properties);
            collector.addRecord("items", record);
        }
    }

    private static void addTags(QuestDataCollector collector, JsonObject source) {
        for (Map.Entry<String, JsonElement> entry : source.entrySet()) {
            String tagId = "tag:" + entry.getKey();
            JsonObject record = base(tagId, "tag", "minecraft:item", namespaceOf(entry.getKey()));
            record.addProperty("display_name", "#" + entry.getKey());
            record.add("members", entry.getValue().deepCopy());
            collector.addRecord("tags", record);
            if (entry.getValue().isJsonArray()) for (JsonElement member : entry.getValue().getAsJsonArray())
                collector.addRelationship(member.getAsString(), tagId, "MEMBER_OF",
                    new DataProvenance(entry.getKey(), DataProvenance.Confidence.CONFIRMED, "Runtime item tag membership"));
        }
    }

    private static <T> void addRegistryTags(QuestDataCollector collector, Registry<T> registry,
            Function<T, ResourceLocation> idFunction, String kind, String registryId) {
        try (var stream = registry.getTags()) {
            stream.forEach(pair -> {
                String tag = pair.getFirst().location().toString();
                String tagId = kind + "_tag:" + tag;
                JsonObject record = base(tagId, "tag", registryId, namespaceOf(tag));
                record.addProperty("display_name", "#" + tag);
                JsonArray members = new JsonArray();
                for (Holder<T> holder : pair.getSecond()) {
                    String member = idFunction.apply(holder.value()).toString();
                    members.add(member);
                    collector.addRelationship(member, tagId, "MEMBER_OF",
                        new DataProvenance(tag, DataProvenance.Confidence.CONFIRMED,
                            "Runtime " + kind + " tag membership"));
                }
                record.add("members", members);
                collector.addRecord("tags", record);
            });
        } catch (RuntimeException exception) {
            collector.diagnostic("tags", kind + " tag extraction failed: " + exception.getMessage());
        }
    }

    private static void addMods(QuestDataCollector collector) {
        for (var mod : ModList.get().getMods()) {
            String id = mod.getModId();
            JsonObject record = base(id, "mod", "neoforge:mod_list", id);
            record.addProperty("display_name", id);
            JsonObject properties = new JsonObject();
            properties.addProperty("version", mod.getVersion().toString());
            record.add("properties", properties);
            collector.addRecord("mods", record);
        }
    }

    private static void addEntities(QuestDataCollector collector, JsonObject source, Set<String> seenLootTables,
            MinecraftServer server) {
        for (Map.Entry<String, JsonElement> entry : source.entrySet()) {
            JsonObject record = base(entry.getKey(), "entity", "minecraft:entity_type");
            JsonObject properties = entry.getValue().isJsonObject()
                ? entry.getValue().getAsJsonObject().deepCopy() : new JsonObject();
            record.addProperty("display_name", properties.has("name") ? properties.get("name").getAsString() : entry.getKey());
            try {
                var entityType = BuiltInRegistries.ENTITY_TYPE.get(ResourceLocation.parse(entry.getKey()));
                var lootKey = entityType.getDefaultLootTable();
                if (lootKey != null) {
                    String lootId = lootKey.location().toString();
                    properties.addProperty("loot_table_id", lootId);
                    addLootTableReference(collector, server, lootId, entry.getKey(), "entity", seenLootTables);
                }
            } catch (RuntimeException exception) {
                collector.diagnostic("loot_tables", entry.getKey() + ": entity loot table reference unavailable: " + exception.getMessage());
            }
            record.add("properties", properties);
            collector.addRecord("entities", record);
        }
    }

    private static void addLootTableReference(QuestDataCollector collector, MinecraftServer server,
            String lootId, String ownerId, String ownerType, Set<String> seenLootTables) {
        addLootTableDefinition(collector, server, lootId, ownerId, ownerType, seenLootTables);
        collector.addRelationship(ownerId, lootId, "HAS_LOOT_TABLE",
            new DataProvenance(ownerId, DataProvenance.Confidence.CONFIRMED,
                ownerType + " default loot table reference"));
    }

    private static void addAllLootTables(QuestDataCollector collector, MinecraftServer server,
            Set<String> seenLootTables) {
        try {
            for (ResourceLocation id : server.reloadableRegistries().getKeys(LootDataType.TABLE.registryKey()))
                addLootTableDefinition(collector, server, id.toString(), null, null, seenLootTables);
        } catch (RuntimeException exception) {
            collector.diagnostic("loot_tables", "Could not enumerate all runtime loot tables: " + exception.getMessage());
        }
    }

    private static void addLootTableDefinition(QuestDataCollector collector, MinecraftServer server,
            String lootId, String ownerId, String ownerType, Set<String> seenLootTables) {
        boolean firstReference = seenLootTables.add(lootId);
        if (!firstReference && ownerId == null) return;
        JsonObject loot = null;
        JsonObject properties = new JsonObject();
        try {
            ResourceKey<LootTable> key = ResourceKey.create(Registries.LOOT_TABLE, ResourceLocation.parse(lootId));
            LootTable table = server.reloadableRegistries().getLootTable(key);
            var ops = RegistryOps.create(JsonOps.INSTANCE, server.registryAccess());
            var encoded = LootTable.DIRECT_CODEC.encodeStart(ops, table);
            if (encoded.result().isPresent()) {
                properties.addProperty("definition_status", table == LootTable.EMPTY ? "empty_or_missing" : "complete");
                JsonElement definition = encoded.result().get();
                properties.add("definition", definition);
                if ("entity".equals(ownerType) || "block".equals(ownerType)) {
                    Set<String> possibleDrops = new TreeSet<>();
                    Set<String> nestedTables = new TreeSet<>();
                    collectLootItems(definition, possibleDrops, nestedTables, collector, lootId);
                    Set<String> visitedTables = new HashSet<>();
                    visitedTables.add(lootId);
                    for (String nestedId : nestedTables) {
                        collector.addRelationship(lootId, nestedId, "REFERENCES_LOOT_TABLE",
                            new DataProvenance(lootId, DataProvenance.Confidence.CONFIRMED, "Nested loot table reference"));
                        collectNestedLootItems(server, nestedId, visitedTables, possibleDrops, collector, 1);
                    }
                    for (String itemId : possibleDrops)
                        if (BuiltInRegistries.ITEM.containsKey(ResourceLocation.parse(itemId)))
                            collector.addRelationship(itemId, ownerId, "DROPPED_BY",
                                new DataProvenance(lootId, DataProvenance.Confidence.CONFIRMED,
                                    "Item entry in " + ownerType + " loot table; conditions and weights determine actual drop chance"));
                }
            } else {
                properties.addProperty("definition_status", "partial");
                properties.add("definition", JsonNull.INSTANCE);
                collector.diagnostic("loot_tables", lootId + ": loot table codec serialization failed: " + encoded);
            }
        } catch (RuntimeException exception) {
            properties.addProperty("definition_status", "partial");
            properties.add("definition", JsonNull.INSTANCE);
            collector.diagnostic("loot_tables", lootId + ": loot table extraction failed: " + exception.getMessage());
        }
        if (firstReference) {
            loot = base(lootId, "loot_table", "minecraft:loot_table");
            loot.addProperty("display_name", lootId);
            loot.add("properties", properties);
            collector.addRecord("loot_tables", loot);
        }
    }

    private static void collectIngredientTags(JsonElement element, Set<String> tags) {
        if (element == null || element.isJsonNull()) return;
        if (element.isJsonObject()) {
            JsonObject object = element.getAsJsonObject();
            JsonElement tag = object.get("tag");
            if (tag != null && tag.isJsonPrimitive()) {
                String tagId = tag.getAsString();
                tags.add(tagId.startsWith("#") ? tagId.substring(1) : tagId);
            }
            object.entrySet().forEach(entry -> collectIngredientTags(entry.getValue(), tags));
        } else if (element.isJsonArray()) {
            for (JsonElement child : element.getAsJsonArray()) collectIngredientTags(child, tags);
        }
    }

    private static void collectLootItems(JsonElement element, Set<String> itemIds,
            Set<String> nestedTables, QuestDataCollector collector, String lootTableId) {
        if (element == null || element.isJsonNull()) return;
        if (element.isJsonObject()) {
            JsonObject object = element.getAsJsonObject();
            if (object.has("type") && object.has("name") && object.get("name").isJsonPrimitive()) {
                String type = object.get("type").getAsString();
                String name = object.get("name").getAsString();
                if ("minecraft:item".equals(type)) itemIds.add(name);
                else if ("minecraft:loot_table".equals(type)) nestedTables.add(name);
                else if ("minecraft:tag".equals(type)) {
                    try {
                        TagKey<net.minecraft.world.item.Item> tag = TagKey.create(Registries.ITEM, ResourceLocation.parse(name));
                        var members = BuiltInRegistries.ITEM.getTag(tag);
                        if (members.isPresent())
                            members.get().forEach(holder -> itemIds.add(BuiltInRegistries.ITEM.getKey(holder.value()).toString()));
                        else collector.diagnostic("loot_tables", lootTableId + ": unresolved item tag in loot table: " + name);
                    } catch (RuntimeException exception) {
                        collector.diagnostic("loot_tables", lootTableId + ": could not resolve loot item tag " + name
                            + ": " + exception.getMessage());
                    }
                }
            }
            for (Map.Entry<String, JsonElement> entry : object.entrySet())
                collectLootItems(entry.getValue(), itemIds, nestedTables, collector, lootTableId);
        } else if (element.isJsonArray()) {
            for (JsonElement child : element.getAsJsonArray())
                collectLootItems(child, itemIds, nestedTables, collector, lootTableId);
        }
    }

    private static void collectNestedLootItems(MinecraftServer server, String lootId, Set<String> visited,
            Set<String> itemIds, QuestDataCollector collector, int depth) {
        if (depth > 64) {
            collector.diagnostic("loot_tables", lootId + ": nested loot table traversal exceeded depth limit");
            return;
        }
        if (!visited.add(lootId)) return;
        try {
            ResourceKey<LootTable> key = ResourceKey.create(Registries.LOOT_TABLE, ResourceLocation.parse(lootId));
            LootTable table = server.reloadableRegistries().getLootTable(key);
            var ops = RegistryOps.create(JsonOps.INSTANCE, server.registryAccess());
            var encoded = LootTable.DIRECT_CODEC.encodeStart(ops, table);
            if (encoded.result().isEmpty()) {
                collector.diagnostic("loot_tables", lootId + ": nested loot table codec serialization failed: " + encoded);
                return;
            }
            Set<String> nested = new TreeSet<>();
            collectLootItems(encoded.result().get(), itemIds, nested, collector, lootId);
            for (String nestedId : nested) {
                collector.addRelationship(lootId, nestedId, "REFERENCES_LOOT_TABLE",
                    new DataProvenance(lootId, DataProvenance.Confidence.CONFIRMED, "Nested loot table reference"));
                collectNestedLootItems(server, nestedId, visited, itemIds, collector, depth + 1);
            }
        } catch (RuntimeException exception) {
            collector.diagnostic("loot_tables", lootId + ": nested loot table extraction failed: " + exception.getMessage());
        }
    }

    private static void addRawRegistry(QuestDataCollector collector, String dataset, String type,
            String registry, JsonObject source) {
        for (Map.Entry<String, JsonElement> entry : source.entrySet()) {
            JsonObject record = base(entry.getKey(), type, registry);
            record.addProperty("display_name", entry.getKey());
            record.add("properties", entry.getValue().deepCopy());
            collector.addRecord(dataset, record);
            if ("dimensions".equals(dataset) && entry.getValue().isJsonObject()) {
                JsonElement possible = entry.getValue().getAsJsonObject().get("biomes");
                if (possible != null && possible.isJsonArray()) for (JsonElement biome : possible.getAsJsonArray())
                    collector.addRelationship(biome.getAsString(), entry.getKey(), "GENERATES_IN",
                        new DataProvenance(entry.getKey(), DataProvenance.Confidence.CONFIRMED,
                            "Biome source possibleBiomes association"));
            }
        }
    }

    private static void addSpawns(QuestDataCollector collector, MinecraftServer server,
            Set<String> seenLootTables) {
        var biomeRegistry = server.registryAccess().registryOrThrow(Registries.BIOME);
        Set<String> knownEntities = new HashSet<>();
        JsonElement existing = collector.datasets().get("entities");
        if (existing != null && existing.isJsonArray())
            for (JsonElement value : existing.getAsJsonArray())
                if (value.isJsonObject() && value.getAsJsonObject().has("id"))
                    knownEntities.add(value.getAsJsonObject().get("id").getAsString());
        Set<String> relationships = new HashSet<>();
        for (ResourceLocation biomeId : biomeRegistry.keySet()) {
            var biome = biomeRegistry.get(biomeId);
            try {
                var spawnSettings = biome.modifiableBiomeInfo().get().mobSpawnSettings();
                for (var category : spawnSettings.getSpawnerTypes()) {
                    for (var spawn : spawnSettings.getMobs(category).unwrap()) {
                        String entityId = BuiltInRegistries.ENTITY_TYPE.getKey(spawn.type).toString();
                        String relationKey = entityId + "|" + biomeId;
                        if (relationships.add(relationKey))
                            collector.addRelationship(entityId, biomeId.toString(), "SPAWNS_IN",
                                new DataProvenance(biomeId.toString(), DataProvenance.Confidence.CONFIRMED,
                                    "Runtime biome mob spawn settings"));
                        JsonObject record = base(biomeId + "|" + entityId + "|" + category.getName(),
                            "spawn_entry", "minecraft:worldgen/biome");
                        record.addProperty("display_name", entityId + " in " + biomeId);
                        JsonObject properties = new JsonObject();
                        properties.addProperty("biome_id", biomeId.toString());
                        properties.addProperty("entity_id", entityId);
                        properties.addProperty("category", category.getName());
                        properties.addProperty("weight", spawn.getWeight().asInt());
                        properties.addProperty("min_count", spawn.minCount);
                        properties.addProperty("max_count", spawn.maxCount);
                        record.add("properties", properties);
                        collector.addRecord("spawn_entries", record);
                        if (knownEntities.add(entityId)) {
                            var entityType = spawn.type;
                            JsonObject entity = base(entityId, "entity", "minecraft:entity_type");
                            entity.addProperty("display_name", entityType.getDescription().getString());
                            JsonObject entityProperties = new JsonObject();
                            entityProperties.addProperty("spawn_metadata_only", true);
                            entity.add("properties", entityProperties);
                            collector.addRecord("entities", entity);
                            var lootKey = entityType.getDefaultLootTable();
                            if (lootKey != null) addLootTableReference(collector, server, lootKey.location().toString(),
                                entityId, "entity", seenLootTables);
                        }
                    }
                }
            } catch (RuntimeException exception) {
                collector.diagnostic("spawn_entries", biomeId + ": spawn extraction failed: " + exception.getMessage());
            }
        }
    }

    private static void addStructures(QuestDataCollector collector, MinecraftServer server) {
        var registry = server.registryAccess().registryOrThrow(Registries.STRUCTURE);
        for (ResourceLocation id : registry.keySet().stream()
                .sorted(Comparator.comparing(ResourceLocation::toString)).toList()) {
            try {
                Structure structure = registry.get(id);
                var settings = structure.getModifiedStructureSettings();
                JsonObject record = base(id.toString(), "structure", "minecraft:worldgen/structure");
                record.addProperty("display_name", id.toString());
                JsonObject properties = new JsonObject();
                ResourceLocation typeId = BuiltInRegistries.STRUCTURE_TYPE.getKey(structure.type());
                properties.addProperty("structure_type", typeId == null ? "unresolved" : typeId.toString());
                properties.addProperty("generation_step", settings.step().toString());
                properties.addProperty("terrain_adaptation", settings.terrainAdaptation().toString());
                JsonArray biomes = new JsonArray();
                for (Holder<net.minecraft.world.level.biome.Biome> holder : settings.biomes()) {
                    holder.unwrapKey().ifPresent(key -> {
                        String biomeId = key.location().toString();
                        biomes.add(biomeId);
                        collector.addRelationship(id.toString(), biomeId, "GENERATES_IN",
                            new DataProvenance(id.toString(), DataProvenance.Confidence.CONFIRMED,
                                "Structure biome allowlist; actual placement also requires a matching structure set"));
                    });
                }
                properties.add("allowed_biomes", biomes);
                JsonObject overrides = new JsonObject();
                settings.spawnOverrides().forEach((category, override) -> {
                    JsonObject value = new JsonObject();
                    value.addProperty("bounding_box", override.boundingBox().toString());
                    JsonArray spawns = new JsonArray();
                    for (var spawn : override.spawns().unwrap()) {
                        JsonObject entry = new JsonObject();
                        entry.addProperty("entity_id", BuiltInRegistries.ENTITY_TYPE.getKey(spawn.type).toString());
                        entry.addProperty("weight", spawn.getWeight().asInt());
                        entry.addProperty("min_count", spawn.minCount);
                        entry.addProperty("max_count", spawn.maxCount);
                        spawns.add(entry);
                    }
                    value.add("spawns", spawns);
                    overrides.add(category.getName(), value);
                });
                properties.add("spawn_overrides", overrides);
                record.add("properties", properties);
                collector.addRecord("structures", record);
            } catch (RuntimeException exception) {
                collector.diagnostic("structures", id + ": structure extraction failed: " + exception.getMessage());
            }
        }
    }

    private static void addStructureSets(QuestDataCollector collector, MinecraftServer server) {
        var registry = server.registryAccess().registryOrThrow(Registries.STRUCTURE_SET);
        var ops = RegistryOps.create(JsonOps.INSTANCE, server.registryAccess());
        for (ResourceLocation id : registry.keySet().stream()
                .sorted(Comparator.comparing(ResourceLocation::toString)).toList()) {
            try {
                StructureSet structureSet = registry.get(id);
                JsonObject record = base(id.toString(), "structure_set", "minecraft:worldgen/structure_set");
                record.addProperty("display_name", id.toString());
                JsonObject properties = new JsonObject();
                JsonArray structures = new JsonArray();
                for (StructureSet.StructureSelectionEntry entry : structureSet.structures()) {
                    entry.structure().unwrapKey().ifPresent(key -> {
                        String structureId = key.location().toString();
                        JsonObject selected = new JsonObject();
                        selected.addProperty("id", structureId);
                        selected.addProperty("weight", entry.weight());
                        structures.add(selected);
                        collector.addRelationship(structureId, id.toString(), "IN_STRUCTURE_SET",
                            new DataProvenance(id.toString(), DataProvenance.Confidence.CONFIRMED,
                                "Structure set weighted selection entry"));
                    });
                }
                properties.add("structures", structures);
                var encoded = StructureSet.DIRECT_CODEC.encodeStart(ops, structureSet);
                if (encoded.result().isPresent()) properties.add("placement_definition", encoded.result().get());
                else {
                    properties.add("placement_definition", JsonNull.INSTANCE);
                    collector.diagnostic("structure_sets", id + ": structure set codec serialization failed: " + encoded);
                }
                record.add("properties", properties);
                collector.addRecord("structure_sets", record);
            } catch (RuntimeException exception) {
                collector.diagnostic("structure_sets", id + ": structure set extraction failed: " + exception.getMessage());
            }
        }
    }

    private static void addWorldgenFeatures(QuestDataCollector collector, MinecraftServer server) {
        var ops = RegistryOps.create(JsonOps.INSTANCE, server.registryAccess());
        var configuredRegistry = server.registryAccess().registryOrThrow(Registries.CONFIGURED_FEATURE);
        Map<String, Set<String>> configuredOreBlocks = new TreeMap<>();
        for (ResourceLocation id : configuredRegistry.keySet().stream()
                .sorted(Comparator.comparing(ResourceLocation::toString)).toList()) {
            ConfiguredFeature<?, ?> configured = configuredRegistry.get(id);
            JsonObject record = base(id.toString(), "configured_feature", "minecraft:worldgen/configured_feature");
            record.addProperty("display_name", id.toString());
            JsonObject properties = new JsonObject();
            try {
                var encoded = ConfiguredFeature.DIRECT_CODEC.encodeStart(ops, configured);
                if (encoded.result().isPresent()) {
                    JsonElement definition = encoded.result().get();
                    properties.add("definition", definition);
                    Set<String> oreBlocks = extractOreTargetBlocks(definition);
                    if (!oreBlocks.isEmpty()) configuredOreBlocks.put(id.toString(), oreBlocks);
                } else {
                    properties.add("definition", JsonNull.INSTANCE);
                    collector.diagnostic("configured_features", id + ": configured feature codec failed: " + encoded);
                }
            } catch (RuntimeException exception) {
                properties.add("definition", JsonNull.INSTANCE);
                collector.diagnostic("configured_features", id + ": configured feature extraction failed: " + exception.getMessage());
            }
            record.add("properties", properties);
            collector.addRecord("configured_features", record);
        }

        var placedRegistry = server.registryAccess().registryOrThrow(Registries.PLACED_FEATURE);
        Map<String, String> placedToConfigured = new TreeMap<>();
        for (ResourceLocation id : placedRegistry.keySet().stream()
                .sorted(Comparator.comparing(ResourceLocation::toString)).toList()) {
            PlacedFeature placed = placedRegistry.get(id);
            JsonObject record = base(id.toString(), "placed_feature", "minecraft:worldgen/placed_feature");
            record.addProperty("display_name", id.toString());
            JsonObject properties = new JsonObject();
            String configuredId = placed.feature().unwrapKey()
                .map(key -> key.location().toString()).orElse(null);
            if (configuredId != null) {
                properties.addProperty("configured_feature_id", configuredId);
                placedToConfigured.put(id.toString(), configuredId);
                collector.addRelationship(configuredId, id.toString(), "PLACED_AS",
                    new DataProvenance(id.toString(), DataProvenance.Confidence.CONFIRMED,
                        "Placed feature references configured feature"));
            }
            try {
                var encoded = PlacedFeature.DIRECT_CODEC.encodeStart(ops, placed);
                if (encoded.result().isPresent()) properties.add("definition", encoded.result().get());
                else {
                    properties.add("definition", JsonNull.INSTANCE);
                    collector.diagnostic("placed_features", id + ": placed feature codec failed: " + encoded);
                }
            } catch (RuntimeException exception) {
                properties.add("definition", JsonNull.INSTANCE);
                collector.diagnostic("placed_features", id + ": placed feature extraction failed: " + exception.getMessage());
            }
            record.add("properties", properties);
            collector.addRecord("placed_features", record);
        }

        var biomeRegistry = server.registryAccess().registryOrThrow(Registries.BIOME);
        for (ResourceLocation biomeId : biomeRegistry.keySet()) {
            try {
                var settings = biomeRegistry.get(biomeId).modifiableBiomeInfo().get().generationSettings();
                for (var step : settings.features()) {
                    for (Holder<PlacedFeature> holder : step) {
                        var key = holder.unwrapKey();
                        if (key.isEmpty()) continue;
                        String placedId = key.get().location().toString();
                        collector.addRelationship(placedId, biomeId.toString(), "GENERATES_IN",
                            new DataProvenance(biomeId.toString(), DataProvenance.Confidence.CONFIRMED,
                                "Placed feature listed in modified biome generation settings"));
                        String configuredId = placedToConfigured.get(placedId);
                        if (configuredId == null) continue;
                        for (String blockId : configuredOreBlocks.getOrDefault(configuredId, Set.of()))
                            if (BuiltInRegistries.BLOCK.containsKey(ResourceLocation.parse(blockId)))
                                collector.addRelationship(blockId, biomeId.toString(), "GENERATES_IN",
                                    new DataProvenance(placedId, DataProvenance.Confidence.CONFIRMED,
                                        "Ore target block state in configured feature placed in biome"));
                    }
                }
            } catch (RuntimeException exception) {
                collector.diagnostic("placed_features", biomeId + ": biome feature association extraction failed: " + exception.getMessage());
            }
        }
    }

    private static Set<String> extractOreTargetBlocks(JsonElement definition) {
        Set<String> result = new TreeSet<>();
        if (definition == null || !definition.isJsonObject()) return result;
        JsonElement configElement = definition.getAsJsonObject().get("config");
        if (configElement == null || !configElement.isJsonObject()) return result;
        JsonElement targets = configElement.getAsJsonObject().get("targets");
        if (targets == null || !targets.isJsonArray()) return result;
        for (JsonElement target : targets.getAsJsonArray()) {
            if (!target.isJsonObject()) continue;
            JsonElement state = target.getAsJsonObject().get("state");
            if (state == null || !state.isJsonObject()) continue;
            JsonElement name = state.getAsJsonObject().get("Name");
            if (name != null && name.isJsonPrimitive()) result.add(name.getAsString());
        }
        return result;
    }

    private static void addDerivedWorldRelationships(QuestDataCollector collector) {
        Map<String, Set<String>> biomeDimensions = new TreeMap<>();
        Map<String, Set<String>> structureBiomes = new TreeMap<>();
        Map<String, Set<String>> entityBiomes = new TreeMap<>();
        Map<String, Set<String>> blockBiomes = new TreeMap<>();
        JsonArray edges = collector.relationships();
        for (JsonElement element : edges) {
            if (!element.isJsonObject()) continue;
            JsonObject edge = element.getAsJsonObject();
            String source = edge.get("source").getAsString();
            String target = edge.get("target").getAsString();
            String type = edge.get("relationship").getAsString();
            if ("GENERATES_IN".equals(type)) {
                if (source.startsWith("minecraft:") || source.contains(":")) {
                    // Distinguish structure->biome from biome->dimension by the
                    // known records and evidence strings, not by namespace.
                    JsonObject evidence = edge.has("provenance") ? edge.getAsJsonObject("provenance") : new JsonObject();
                    String details = evidence.has("details") ? evidence.get("details").getAsString() : "";
                    if (details.startsWith("Structure biome allowlist"))
                        structureBiomes.computeIfAbsent(source, ignored -> new TreeSet<>()).add(target);
                    else if (details.startsWith("Biome source possibleBiomes"))
                        biomeDimensions.computeIfAbsent(source, ignored -> new TreeSet<>()).add(target);
                    else if (details.startsWith("Ore target block state"))
                        blockBiomes.computeIfAbsent(source, ignored -> new TreeSet<>()).add(target);
                }
            } else if ("SPAWNS_IN".equals(type)) {
                entityBiomes.computeIfAbsent(source, ignored -> new TreeSet<>()).add(target);
            }
        }
        Set<String> derived = new HashSet<>();
        structureBiomes.forEach((structure, biomes) -> biomes.forEach(biome ->
            biomeDimensions.getOrDefault(biome, Set.of()).forEach(dimension -> {
                if (derived.add("structure|" + structure + "|" + dimension))
                    collector.addRelationship(structure, dimension, "GENERATES_IN",
                        new DataProvenance("structure/biome/dimension graph",
                            DataProvenance.Confidence.DERIVED,
                            "Structure biome allowlist intersected with dimension biome source; not proof of actual placement"));
            })));
        entityBiomes.forEach((entity, biomes) -> biomes.forEach(biome ->
            biomeDimensions.getOrDefault(biome, Set.of()).forEach(dimension -> {
                if (derived.add("entity|" + entity + "|" + dimension))
                    collector.addRelationship(entity, dimension, "SPAWNS_IN",
                        new DataProvenance("entity/biome/dimension graph",
                            DataProvenance.Confidence.DERIVED,
                            "Biome spawn association intersected with dimension biome source"));
            })));
        blockBiomes.forEach((block, biomes) -> biomes.forEach(biome ->
            biomeDimensions.getOrDefault(biome, Set.of()).forEach(dimension -> {
                if (derived.add("block|" + block + "|" + dimension))
                    collector.addRelationship(block, dimension, "GENERATES_IN",
                        new DataProvenance("ore-feature/biome/dimension graph",
                            DataProvenance.Confidence.DERIVED,
                            "Ore configured feature target state intersected with placed-feature biome and dimension biome-source associations"));
            })));
    }

    private static void addBlocks(QuestDataCollector collector, Set<String> seenLootTables, MinecraftServer server) {
        for (ResourceLocation id : BuiltInRegistries.BLOCK.keySet().stream()
                .sorted(Comparator.comparing(ResourceLocation::toString)).toList()) {
            var block = BuiltInRegistries.BLOCK.get(id);
            JsonObject record = base(id.toString(), "block", "minecraft:block");
            record.addProperty("display_name", block.getName().getString());
            JsonObject properties = new JsonObject();
            properties.addProperty("default_state", block.defaultBlockState().toString());
            var blockItem = block.asItem();
            if (blockItem != Items.AIR) {
                String itemId = BuiltInRegistries.ITEM.getKey(blockItem).toString();
                properties.addProperty("item_form", itemId);
                collector.addRelationship(id.toString(), itemId, "HAS_ITEM_FORM",
                    new DataProvenance(id.toString(), DataProvenance.Confidence.CONFIRMED,
                        "Block's registered item form"));
            }
            try {
                var lootKey = block.getLootTable();
                if (lootKey != null) {
                    String lootId = lootKey.location().toString();
                    properties.addProperty("loot_table_id", lootId);
                    addLootTableReference(collector, server, lootId, id.toString(), "block", seenLootTables);
                }
            } catch (RuntimeException exception) {
                collector.diagnostic("loot_tables", id + ": block loot table reference unavailable: " + exception.getMessage());
            }
            record.add("properties", properties);
            collector.addRecord("blocks", record);
        }
    }

    private static void addFluids(QuestDataCollector collector) {
        Map<String, JsonArray> bucketItems = new TreeMap<>();
        for (ResourceLocation itemId : BuiltInRegistries.ITEM.keySet()) {
            var item = BuiltInRegistries.ITEM.get(itemId);
            if (item instanceof BucketItem bucket) {
                String fluidId = BuiltInRegistries.FLUID.getKey(bucket.content).toString();
                bucketItems.computeIfAbsent(fluidId, ignored -> new JsonArray()).add(itemId.toString());
                collector.addRelationship(itemId.toString(), fluidId, "CONTAINS_FLUID",
                    new DataProvenance(itemId.toString(), DataProvenance.Confidence.CONFIRMED,
                        "Registered bucket item fluid content"));
            }
        }
        for (ResourceLocation id : BuiltInRegistries.FLUID.keySet().stream()
                .sorted(Comparator.comparing(ResourceLocation::toString)).toList()) {
            var fluid = BuiltInRegistries.FLUID.get(id);
            FluidType type = fluid.getFluidType();
            JsonObject record = base(id.toString(), "fluid", "minecraft:fluid");
            record.addProperty("display_name", id.toString());
            JsonObject properties = new JsonObject();
            properties.addProperty("density", type.getDensity());
            properties.addProperty("temperature", type.getTemperature());
            properties.addProperty("viscosity", type.getViscosity());
            properties.addProperty("light_level", type.getLightLevel());
            properties.addProperty("rarity", type.getRarity().name().toLowerCase(Locale.ROOT));
            properties.add("bucket_items", bucketItems.getOrDefault(id.toString(), new JsonArray()));
            record.add("properties", properties);
            collector.addRecord("fluids", record);
        }
        collector.diagnostic("fluids", "Fluid registry identities, tags, exposed FluidType physical properties and bucket associations are exported; non-bucket containers and processing conversions require adapters.");
    }

    private static void addRecipes(QuestDataCollector collector, MinecraftServer server) {
        for (var holder : server.getRecipeManager().getRecipes()) {
            var recipe = holder.value();
            ItemStack result = recipe.getResultItem(server.registryAccess());
            boolean hasOutput = !result.isEmpty();
            if (!hasOutput)
                collector.diagnostic("recipes", holder.id() + ": recipe returned an empty result stack; recipe retained without a normalized output.");
            JsonObject record = base(holder.id().toString(), "recipe", "minecraft:recipe");
            record.addProperty("display_name", holder.id().toString());
            ResourceLocation serializerId = BuiltInRegistries.RECIPE_SERIALIZER.getKey(recipe.getSerializer());
            ResourceLocation typeId = BuiltInRegistries.RECIPE_TYPE.getKey(recipe.getType());
            record.addProperty("serializer_class", recipe.getClass().getName());
            record.addProperty("serializer_id", serializerId == null ? "unresolved" : serializerId.toString());
            record.addProperty("recipe_type", typeId == null ? "unresolved" : typeId.toString());
            record.addProperty("extraction_status", "partial");
            JsonArray outputs = new JsonArray();
            if (hasOutput) {
                JsonObject output = new JsonObject();
                output.addProperty("id", BuiltInRegistries.ITEM.getKey(result.getItem()).toString());
                output.addProperty("count", result.getCount());
                outputs.add(output);
            }
            record.add("outputs", outputs);

            JsonArray inputs = new JsonArray();
            for (var ingredient : recipe.getIngredients()) {
                JsonObject input = new JsonObject();
                var customIngredient = ingredient.getCustomIngredient();
                input.addProperty("representation", customIngredient == null
                    ? "vanilla_expanded_alternatives" : "custom_ingredient_display_items");
                input.addProperty("is_simple", ingredient.isSimple());
                input.addProperty("has_no_items", ingredient.hasNoItems());
                if (customIngredient != null)
                    input.addProperty("custom_ingredient_class", customIngredient.getClass().getName());
                try {
                    var encodedPredicate = Ingredient.CODEC.encodeStart(JsonOps.INSTANCE, ingredient);
                    if (encodedPredicate.result().isPresent()) {
                        JsonElement predicate = encodedPredicate.result().get();
                        input.add("predicate", predicate);
                        Set<String> ingredientTags = new TreeSet<>();
                        collectIngredientTags(predicate, ingredientTags);
                        if (ingredientTags.size() == 1) input.addProperty("tag", ingredientTags.iterator().next());
                        else if (!ingredientTags.isEmpty()) {
                            JsonArray tagArray = new JsonArray();
                            ingredientTags.forEach(tagArray::add);
                            input.add("tags", tagArray);
                        }
                    } else {
                        input.add("predicate", JsonNull.INSTANCE);
                        collector.diagnostic("recipes", holder.id() + ": ingredient predicate serialization failed: " + encodedPredicate);
                    }
                } catch (RuntimeException encodeFailure) {
                    input.add("predicate", JsonNull.INSTANCE);
                    collector.diagnostic("recipes", holder.id() + ": ingredient predicate serialization failed: " + encodeFailure.getMessage());
                }
                JsonArray alternatives = new JsonArray();
                for (ItemStack stack : ingredient.getItems()) {
                    if (!stack.isEmpty()) {
                        JsonObject alternative = new JsonObject();
                        alternative.addProperty("id", BuiltInRegistries.ITEM.getKey(stack.getItem()).toString());
                        alternatives.add(alternative);
                    }
                }
                input.add("alternatives", alternatives);
                inputs.add(input);
            }
            record.add("inputs", inputs);
            JsonObject properties = new JsonObject();
            properties.addProperty("serializer_class", recipe.getClass().getName());
            properties.addProperty("serializer_id", serializerId == null ? "unresolved" : serializerId.toString());
            properties.addProperty("recipe_type", typeId == null ? "unresolved" : typeId.toString());
            properties.addProperty("conditions_status", "not_exposed_by_generic_recipe_api");
            properties.addProperty("machine_requirements_status", "adapter_required");
            record.add("properties", properties);
            collector.addRecord("recipes", record);
        }
    }

    private static void addQuestbook(QuestDataCollector collector, MinecraftServer server) {
        QuestRepository repository = new QuestRepository(server.getServerDirectory());
        try {
            for (QuestRepository.ChapterSummary summary : repository.listChapters()) {
                QuestRepository.ChapterDocument document = repository.readChapter(summary.file());
                JsonObject record = base(summary.file(), "quest_chapter", "ftbquests:chapter_snbt", "ftbquests");
                record.addProperty("display_name", summary.title());
                record.addProperty("revision", summary.revision());
                JsonObject properties = new JsonObject();
                properties.addProperty("chapter_id", summary.id());
                properties.addProperty("quest_count", summary.quests());
                properties.add("definition", toJson(document.data()));
                record.add("properties", properties);
                collector.addRecord("questbook", record);
                Object raw = document.data().get("quests");
                if (raw instanceof List<?> quests) for (Object value : quests) {
                    if (!(value instanceof Map<?, ?> quest) || quest.get("id") == null) continue;
                    String id = scalar(quest.get("id"));
                    if (id == null || id.isBlank()) continue;
                    JsonObject questRecord = base(id, "quest", "ftbquests:quest", "ftbquests");
                    Object title = quest.get("title");
                    questRecord.addProperty("display_name", title == null ? id : scalar(title));
                    JsonObject questProperties = new JsonObject();
                    questProperties.addProperty("chapter_file", summary.file());
                    questProperties.addProperty("chapter_title", summary.title());
                    questProperties.add("definition", toJson(quest));
                    questRecord.add("properties", questProperties);
                    collector.addRecord("quests", questRecord);
                    if (quest.get("dependencies") instanceof List<?> dependencies)
                        for (Object dependency : dependencies) {
                            String dependencyId = scalar(dependency);
                            if (dependencyId != null) collector.addRelationship(id, dependencyId, "DEPENDS_ON",
                                new DataProvenance(summary.file(), DataProvenance.Confidence.CONFIRMED,
                                    "Dependency recorded in FTB Quests chapter definition"));
                        }
                }
            }
        } catch (Exception exception) {
            collector.diagnostic("questbook", "Questbook extraction failed: " + exception.getMessage());
        }
    }

    private static String scalar(Object value) {
        if (value == null) return null;
        if (value instanceof SnbtCodec.TypedNumber number) return number.value();
        return value.toString();
    }

    private static JsonElement toJson(Object value) {
        if (value == null) return JsonNull.INSTANCE;
        if (value instanceof Map<?, ?> map) {
            JsonObject object = new JsonObject();
            map.forEach((key, child) -> object.add(String.valueOf(key), toJson(child)));
            return object;
        }
        if (value instanceof List<?> list) {
            JsonArray array = new JsonArray();
            list.forEach(child -> array.add(toJson(child)));
            return array;
        }
        if (value instanceof SnbtCodec.TypedArray array) {
            JsonObject typed = new JsonObject();
            typed.addProperty("nbt_array_type", String.valueOf(array.kind()));
            JsonArray values = new JsonArray();
            array.values().forEach(child -> values.add(toJson(child)));
            typed.add("values", values);
            return typed;
        }
        if (value instanceof SnbtCodec.TypedNumber number) {
            JsonObject typed = new JsonObject();
            typed.addProperty("value", number.value());
            typed.addProperty("suffix", String.valueOf(number.suffix()));
            return typed;
        }
        if (value instanceof Boolean bool) return new JsonPrimitive(bool);
        if (value instanceof Number number) return new JsonPrimitive(number);
        return new JsonPrimitive(value.toString());
    }

    private static JsonObject base(String id, String type, String registry) {
        return base(id, type, registry, namespaceOf(id));
    }

    private static JsonObject base(String id, String type, String registry, String modId) {
        JsonObject record = new JsonObject();
        record.addProperty("id", id);
        record.addProperty("type", type);
        JsonObject source = new JsonObject();
        source.addProperty("mod_id", modId == null || modId.isBlank() ? "unknown" : modId);
        source.addProperty("registry", registry);
        record.add("source", source);
        JsonObject provenance = new JsonObject();
        provenance.addProperty("source", registry);
        provenance.addProperty("confidence", "confirmed");
        provenance.addProperty("details", "Directly extracted from active runtime registry or quest definition data");
        record.add("provenance", provenance);
        record.addProperty("data_version", 1);
        record.addProperty("extraction_status", "complete");
        return record;
    }

    private static String namespaceOf(String id) {
        if (id == null) return "unknown";
        int separator = id.indexOf(':');
        if (separator <= 0) return "unknown";
        return id.substring(0, separator);
    }
}
