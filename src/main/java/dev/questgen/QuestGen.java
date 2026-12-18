package dev.questgen;

import com.google.gson.Gson;
import com.google.gson.GsonBuilder;
import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import net.minecraft.commands.Commands;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.resources.ResourceLocation;
import net.minecraft.server.MinecraftServer;
import net.minecraft.world.entity.EntityType;
import net.minecraft.world.item.Item;
import net.minecraft.world.level.Level;
import net.minecraft.world.level.biome.Biome;
import net.minecraft.world.level.block.Block;
import net.neoforged.bus.api.IEventBus;
import net.neoforged.fml.common.Mod;
import net.neoforged.neoforge.event.RegisterCommandsEvent;
import net.neoforged.neoforge.common.NeoForge;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;

/**
 * Minimal in-game core of QuestGen2 for NeoForge 1.21.1.
 *
 * The original Python application remains the advanced offline authoring and
 * repair tool. This mod replaces its KubeJS registry-dump dependency with
 * authoritative live registry enumeration and exports a basic quest for each
 * registered item into both supported quest formats.
 */
@Mod(QuestGen.MOD_ID)
public final class QuestGen {
    public static final String MOD_ID = "questgen";
    private static final Gson GSON = new GsonBuilder().setPrettyPrinting().disableHtmlEscaping().create();

    public QuestGen(IEventBus modBus) {
        NeoForge.EVENT_BUS.addListener(this::registerCommands);
    }

    private void registerCommands(RegisterCommandsEvent event) {
        event.getDispatcher().register(Commands.literal("questgen")
            .requires(source -> source.hasPermission(2))
            .then(Commands.literal("export")
                .executes(context -> {
                    MinecraftServer server = context.getSource().getServer();
                    try {
                        ExportSummary summary = export(server);
                        context.getSource().sendSuccess(() -> net.minecraft.network.chat.Component.literal(
                            "QuestGen exported " + summary.items + " item quests across "
                                + summary.namespaces + " namespaces.\nFTB Quests: " + summary.ftb
                                + "\nBoundless: " + summary.boundless
                                + "\nRegistry snapshot: " + summary.snapshot), false);
                        return 1;
                    } catch (IOException exception) {
                        context.getSource().sendFailure(net.minecraft.network.chat.Component.literal(
                            "QuestGen export failed: " + exception.getMessage()));
                        return 0;
                    }
                })));
    }

    private static ExportSummary export(MinecraftServer server) throws IOException {
        Path gameDir = server.getServerDirectory();
        Path configDir = gameDir.resolve("config");
        Path ftbDir = configDir.resolve("ftbquests/quests/chapters");
        Path boundlessDir = configDir.resolve("boundless/questpacks/questgen-registry");
        Path snapshot = configDir.resolve("questgen/registry-1.21.1.json");

        Map<String, List<ItemEntry>> itemsByNamespace = new TreeMap<>();
        JsonObject registry = new JsonObject();
        JsonArray items = new JsonArray();
        JsonArray blocks = new JsonArray();
        JsonArray entities = new JsonArray();
        JsonArray biomes = new JsonArray();
        JsonArray dimensions = new JsonArray();

        for (Map.Entry<ResourceLocation, Item> entry : BuiltInRegistries.ITEM.entrySet()) {
            String id = entry.getKey().toString();
            String namespace = entry.getKey().getNamespace();
            String display = entry.getValue().getDescription().getString();
            items.add(id);
            itemsByNamespace.computeIfAbsent(namespace, ignored -> new ArrayList<>())
                .add(new ItemEntry(id, display));
        }
        for (Map.Entry<ResourceLocation, Block> entry : BuiltInRegistries.BLOCK.entrySet()) {
            blocks.add(entry.getKey().toString());
        }
        for (Map.Entry<ResourceLocation, EntityType<?>> entry : BuiltInRegistries.ENTITY_TYPE.entrySet()) {
            entities.add(entry.getKey().toString());
        }
        for (Map.Entry<ResourceLocation, Biome> entry : BuiltInRegistries.BIOME.entrySet()) {
            biomes.add(entry.getKey().toString());
        }
        for (var level : server.getAllLevels()) {
            dimensions.add(level.dimension().location().toString());
        }

        registry.addProperty("minecraft", "1.21.1");
        registry.addProperty("loader", "neoforge");
        registry.add("items", items);
        registry.add("blocks", blocks);
        registry.add("entities", entities);
        registry.add("biomes", biomes);
        registry.add("dimensions", dimensions);
        Files.createDirectories(snapshot.getParent());
        Files.writeString(snapshot, GSON.toJson(registry), StandardCharsets.UTF_8);

        Files.createDirectories(ftbDir);
        Files.createDirectories(boundlessDir);
        JsonObject boundlessMetadata = new JsonObject();
        JsonObject pack = new JsonObject();
        pack.addProperty("pack_format", 0);
        pack.addProperty("description", "Generated by QuestGen2 NeoForge core. Registry-derived quests.");
        boundlessMetadata.add("pack", pack);
        JsonObject boundless = new JsonObject();
        boundless.addProperty("enabled", true);
        boundlessMetadata.add("boundless", boundless);
        writeJson(boundlessDir.resolve("boundless/pack.json"), boundlessMetadata);

        int questCount = 0;
        int namespaceCount = 0;
        for (Map.Entry<String, List<ItemEntry>> group : itemsByNamespace.entrySet()) {
            String namespace = group.getKey();
            List<ItemEntry> entries = group.getValue();
            entries.sort(Comparator.comparing(ItemEntry::id));
            String categoryId = safe(namespace);
            String subcategoryId = "registered-items-" + categoryId;

            JsonObject category = new JsonObject();
            category.addProperty("id", categoryId);
            category.addProperty("name", namespace);
            category.addProperty("icon", entries.isEmpty() ? "minecraft:book" : entries.get(0).id());
            category.addProperty("order", namespaceCount);
            category.addProperty("auto_complete", false);
            category.addProperty("layout", "list");
            writeJson(boundlessDir.resolve("data/" + safe(namespace) + "/quests/categories/" + categoryId + ".json"), category);

            JsonObject subcategory = new JsonObject();
            subcategory.addProperty("id", subcategoryId);
            subcategory.addProperty("category", categoryId);
            subcategory.addProperty("name", "Registered Items");
            subcategory.addProperty("icon", entries.isEmpty() ? "minecraft:book" : entries.get(0).id());
            subcategory.addProperty("order", 0);
            subcategory.addProperty("default_open", true);
            writeJson(boundlessDir.resolve("data/" + safe(namespace) + "/quests/sub-category/" + subcategoryId + ".json"), subcategory);

            StringBuilder ftbChapter = new StringBuilder();
            ftbChapter.append("{\n  title: ").append(snbt(namespace)).append("\n  icon: ")
                .append(snbt(entries.isEmpty() ? "minecraft:book" : entries.get(0).id()))
                .append("\n  quests: [\n");
            int index = 0;
            for (ItemEntry item : entries) {
                String questId = id(namespace + "|" + item.id() + "|quest");
                String taskId = id(namespace + "|" + item.id() + "|task");
                String title = item.display().isBlank() ? item.id() : item.display();
                JsonObject quest = new JsonObject();
                quest.addProperty("id", questId);
                quest.addProperty("name", title);
                quest.addProperty("icon", item.id());
                quest.addProperty("description", "Collect " + title + ".");
                quest.addProperty("category", categoryId);
                quest.addProperty("sub-category", subcategoryId);
                quest.addProperty("optional", false);
                quest.addProperty("repeatable", false);
                quest.addProperty("auto_complete", false);
                JsonObject target = new JsonObject();
                target.addProperty("collect", item.id());
                target.addProperty("count", 1);
                JsonArray targets = new JsonArray();
                targets.add(target);
                JsonObject completion = new JsonObject();
                completion.add("complete", targets);
                quest.add("completion", completion);
                writeJson(boundlessDir.resolve("data/" + safe(namespace) + "/quests/"
                    + subcategoryId + "-" + String.format("%05d", index) + "-" + safe(item.id()) + ".json"), quest);

                if (index > 0) ftbChapter.append(",\n");
                ftbChapter.append("    {\n      id: ").append(snbt(questId))
                    .append("\n      title: ").append(snbt(title))
                    .append("\n      icon: ").append(snbt(item.id()))
                    .append("\n      description: ").append(snbt("Collect " + title + "."))
                    .append("\n      tasks: [{ id: ").append(snbt(taskId))
                    .append(" item: ").append(snbt(item.id()))
                    .append(" type: \"item\" }]\n    }");
                index++;
                questCount++;
            }
            ftbChapter.append("\n  ]\n}\n");
            Files.writeString(ftbDir.resolve("questgen_" + categoryId + ".snbt"), ftbChapter, StandardCharsets.UTF_8);
            namespaceCount++;
        }
        return new ExportSummary(questCount, namespaceCount, ftbDir, boundlessDir, snapshot);
    }

    private static void writeJson(Path path, JsonObject json) throws IOException {
        Files.createDirectories(path.getParent());
        Files.writeString(path, GSON.toJson(json) + System.lineSeparator(), StandardCharsets.UTF_8);
    }

    private static String safe(String value) {
        return value.toLowerCase().replaceAll("[^a-z0-9_-]+", "-").replaceAll("^-|-$", "");
    }

    private static String id(String seed) {
        long value = Integer.toUnsignedLong(seed.hashCode()) & 0x7fffffffL;
        return String.format("%016X", value);
    }

    private static String snbt(String value) {
        return "\"" + value.replace("\\", "\\\\").replace("\"", "\\\"")
            .replace("\n", "\\n").replace("\r", "") + "\"";
    }

    private record ItemEntry(String id, String display) {}
    private record ExportSummary(int items, int namespaces, Path ftb, Path boundless, Path snapshot) {}
}
