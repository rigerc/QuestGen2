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
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;
import java.util.TreeSet;

/**
 * NeoForge 1.21.1 runtime entry point. Registry namespaces are treated as
 * mod identities, so each namespace receives its own generated chapter.
 */
@Mod(QuestGen.MOD_ID)
public final class QuestGen {
    public static final String MOD_ID = "questgen";
    private static final Gson GSON = new GsonBuilder().setPrettyPrinting().disableHtmlEscaping().create();

    public QuestGen(IEventBus modBus) {
        NeoForge.EVENT_BUS.addListener(this::registerCommands);
    }

    private void registerCommands(RegisterCommandsEvent event) {
        var root = Commands.literal("questgen").requires(source -> source.hasPermission(2));
        root.then(Commands.literal("generate").executes(context -> runGeneration(context.getSource().getServer(),
            context.getSource()::sendSuccess, context.getSource()::sendFailure)));
        root.then(Commands.literal("export").executes(context -> runGeneration(context.getSource().getServer(),
            context.getSource()::sendSuccess, context.getSource()::sendFailure)));
        event.getDispatcher().register(root);
    }

    private static int runGeneration(MinecraftServer server,
            java.util.function.BiConsumer<java.util.function.Supplier<net.minecraft.network.chat.Component>, Boolean> success,
            java.util.function.Consumer<net.minecraft.network.chat.Component> failure) {
        try {
            ExportSummary summary = generate(server);
            success.accept(() -> net.minecraft.network.chat.Component.literal(
                "QuestGen generated " + summary.items + " collection quests in " + summary.mods
                    + " mod chapters (" + summary.mode + " mode).\nFTB Quests: " + summary.ftb
                    + "\nBoundless: " + summary.boundless
                    + "\nRegistry snapshot: " + summary.snapshot), false);
            return 1;
        } catch (IOException exception) {
            failure.accept(net.minecraft.network.chat.Component.literal("QuestGen generation failed: " + exception.getMessage()));
            return 0;
        }
    }

    private static ExportSummary generate(MinecraftServer server) throws IOException {
        Path configDir = server.getServerDirectory().resolve("config");
        Path questgenDir = configDir.resolve("questgen");
        Path settingsPath = questgenDir.resolve("questgen.json");
        GeneratorConfig config = loadConfig(settingsPath);
        Path outputRoot = config.mode.equalsIgnoreCase("automatic")
            ? configDir
            : questgenDir.resolve("draft");
        Path ftbDir = outputRoot.resolve("ftbquests/quests/chapters");
        Path boundlessDir = outputRoot.resolve("boundless/questpacks/questgen-registry");
        Path snapshot = questgenDir.resolve("registry-1.21.1.json");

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
            items.add(id);
            if (config.excludedMods.contains(namespace)) continue;
            if (!config.includeMinecraft && namespace.equals("minecraft")) continue;
            itemsByNamespace.computeIfAbsent(namespace, ignored -> new ArrayList<>())
                .add(new ItemEntry(id, entry.getValue().getDescription().getString()));
        }
        for (Map.Entry<ResourceLocation, Block> entry : BuiltInRegistries.BLOCK.entrySet()) blocks.add(entry.getKey().toString());
        for (Map.Entry<ResourceLocation, EntityType<?>> entry : BuiltInRegistries.ENTITY_TYPE.entrySet()) entities.add(entry.getKey().toString());
        for (Map.Entry<ResourceLocation, Biome> entry : BuiltInRegistries.BIOME.entrySet()) biomes.add(entry.getKey().toString());
        for (var level : server.getAllLevels()) dimensions.add(level.dimension().location().toString());

        registry.addProperty("minecraft", "1.21.1");
        registry.addProperty("loader", "neoforge");
        registry.add("items", items);
        registry.add("blocks", blocks);
        registry.add("entities", entities);
        registry.add("biomes", biomes);
        registry.add("dimensions", dimensions);
        Files.createDirectories(snapshot.getParent());
        Files.writeString(snapshot, GSON.toJson(registry), StandardCharsets.UTF_8);

        int questCount = 0;
        int modCount = 0;
        if (config.ftbQuests) Files.createDirectories(ftbDir);
        if (config.boundless) Files.createDirectories(boundlessDir);
        if (config.boundless) {
            JsonObject metadata = new JsonObject();
            JsonObject pack = new JsonObject();
            pack.addProperty("pack_format", 0);
            pack.addProperty("description", "Generated by QuestGen2 NeoForge. Review before publishing.");
            metadata.add("pack", pack);
            JsonObject boundless = new JsonObject();
            boundless.addProperty("enabled", true);
            metadata.add("boundless", boundless);
            writeJson(boundlessDir.resolve("boundless/pack.json"), metadata);
        }

        for (Map.Entry<String, List<ItemEntry>> group : itemsByNamespace.entrySet()) {
            String namespace = group.getKey();
            List<ItemEntry> entries = group.getValue();
            entries.sort(Comparator.comparing(ItemEntry::id));
            if (entries.size() < config.minimumItemsPerMod) continue;
            if (config.maxQuestsPerMod > 0 && entries.size() > config.maxQuestsPerMod)
                entries = new ArrayList<>(entries.subList(0, config.maxQuestsPerMod));
            String categoryId = safe(namespace);
            String subcategoryId = "registered-items-" + categoryId;
            String icon = entries.isEmpty() ? "minecraft:book" : entries.get(0).id();

            if (config.boundless) {
                JsonObject category = new JsonObject();
                category.addProperty("id", categoryId);
                category.addProperty("name", namespace);
                category.addProperty("icon", icon);
                category.addProperty("order", modCount);
                category.addProperty("auto_complete", false);
                category.addProperty("layout", "list");
                writeJson(boundlessDir.resolve("data/" + safe(namespace) + "/quests/categories/" + categoryId + ".json"), category);

                JsonObject subcategory = new JsonObject();
                subcategory.addProperty("id", subcategoryId);
                subcategory.addProperty("category", categoryId);
                subcategory.addProperty("name", "Items");
                subcategory.addProperty("icon", icon);
                subcategory.addProperty("order", 0);
                subcategory.addProperty("default_open", true);
                writeJson(boundlessDir.resolve("data/" + safe(namespace) + "/quests/sub-category/" + subcategoryId + ".json"), subcategory);
            }

            StringBuilder ftbChapter = new StringBuilder();
            ftbChapter.append("{\n  title: ").append(snbt(namespace)).append("\n  icon: ")
                .append(snbt(icon)).append("\n  quests: [\n");
            int index = 0;
            for (ItemEntry item : entries) {
                String questId = id(namespace + "|" + item.id() + "|quest");
                String taskId = id(namespace + "|" + item.id() + "|task");
                String title = item.display().isBlank() ? item.id() : item.display();

                if (config.boundless) {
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
                }

                if (config.ftbQuests) {
                    if (index > 0) ftbChapter.append(",\n");
                    ftbChapter.append("    {\n      id: ").append(snbt(questId))
                        .append("\n      title: ").append(snbt(title))
                        .append("\n      icon: ").append(snbt(item.id()))
                        .append("\n      description: ").append(snbt("Collect " + title + "."))
                        .append("\n      tasks: [{ id: ").append(snbt(taskId))
                        .append(" item: ").append(snbt(item.id()))
                        .append(" type: \"item\" }]\n    }");
                }
                index++;
                questCount++;
            }
            if (config.ftbQuests) {
                ftbChapter.append("\n  ]\n}\n");
                Files.writeString(ftbDir.resolve("questgen_" + categoryId + ".snbt"), ftbChapter, StandardCharsets.UTF_8);
            }
            modCount++;
        }
        return new ExportSummary(questCount, modCount, config.mode, ftbDir, boundlessDir, snapshot);
    }

    private static GeneratorConfig loadConfig(Path path) throws IOException {
        Files.createDirectories(path.getParent());
        if (!Files.exists(path)) {
            GeneratorConfig defaults = new GeneratorConfig();
            Files.writeString(path, GSON.toJson(defaults), StandardCharsets.UTF_8);
            return defaults;
        }
        GeneratorConfig loaded = GSON.fromJson(Files.readString(path), GeneratorConfig.class);
        return loaded == null ? new GeneratorConfig() : loaded.withDefaults();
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

    private static final class GeneratorConfig {
        String mode = "guided";
        boolean includeMinecraft = true;
        boolean ftbQuests = true;
        boolean boundless = true;
        int minimumItemsPerMod = 1;
        int maxQuestsPerMod = 0;
        Set<String> excludedMods = new TreeSet<>();

        GeneratorConfig withDefaults() {
            if (mode == null || (!mode.equalsIgnoreCase("guided") && !mode.equalsIgnoreCase("automatic"))) mode = "guided";
            if (excludedMods == null) excludedMods = new TreeSet<>();
            if (minimumItemsPerMod < 1) minimumItemsPerMod = 1;
            if (maxQuestsPerMod < 0) maxQuestsPerMod = 0;
            return this;
        }
    }

    private record ItemEntry(String id, String display) {}
    private record ExportSummary(int items, int mods, String mode, Path ftb, Path boundless, Path snapshot) {}
}
