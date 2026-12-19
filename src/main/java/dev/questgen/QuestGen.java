package dev.questgen;

import com.google.gson.Gson;
import com.google.gson.GsonBuilder;
import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import net.minecraft.commands.Commands;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.core.registries.Registries;
import net.minecraft.resources.ResourceLocation;
import net.minecraft.server.MinecraftServer;
import net.minecraft.world.entity.EntityType;
import net.minecraft.world.item.Item;
import net.minecraft.world.item.ItemStack;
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
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HexFormat;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;
import java.util.TreeSet;
import java.util.stream.Stream;

/** Runtime quest generator for NeoForge 1.21.1. */
@Mod(QuestGen.MOD_ID)
public final class QuestGen {
    public static final String MOD_ID = "questgen";
    private static final Gson GSON = new GsonBuilder().setPrettyPrinting().disableHtmlEscaping().create();
    private static final int MAX_ITEMS_PER_QUEST = 3;

    public QuestGen(IEventBus modBus) {
        NeoForge.EVENT_BUS.addListener(this::registerCommands);
        NeoForge.EVENT_BUS.addListener(McpServer::onServerStarted);
        NeoForge.EVENT_BUS.addListener(McpServer::onServerStopping);
        new RegistryDump();
    }

    private void registerCommands(RegisterCommandsEvent event) {
        var root = Commands.literal("questgen").requires(source -> source.hasPermission(2));
        root.then(Commands.literal("generate").executes(context -> runGeneration(context.getSource().getServer(),
            context.getSource()::sendSuccess, context.getSource()::sendFailure)));
        root.then(Commands.literal("export").executes(context -> runGeneration(context.getSource().getServer(),
            context.getSource()::sendSuccess, context.getSource()::sendFailure)));
        root.then(Commands.literal("dump").executes(context -> RegistryDump.runCommand(
            context.getSource().getServer(),
            message -> context.getSource().sendSuccess(() -> message, false),
            context.getSource()::sendFailure)));
        event.getDispatcher().register(root);
    }

    private static int runGeneration(MinecraftServer server,
            java.util.function.BiConsumer<java.util.function.Supplier<net.minecraft.network.chat.Component>, Boolean> success,
            java.util.function.Consumer<net.minecraft.network.chat.Component> failure) {
        try {
            ExportSummary summary = generate(server);
            success.accept(() -> net.minecraft.network.chat.Component.literal(
                "QuestGen generated " + summary.quests + " classified quests from " + summary.items
                    + " items across " + summary.mods + " mod chapters (" + summary.mode + " mode).\nFTB Quests: "
                    + summary.ftb + "\nBoundless: " + summary.boundless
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
        GeneratorConfig config = loadConfig(questgenDir.resolve("questgen.json"));
        Path outputRoot = config.mode.equalsIgnoreCase("automatic") ? configDir : questgenDir.resolve("draft");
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
        JsonArray recipes = new JsonArray();
        Map<String, Integer> recipeCounts = new TreeMap<>();

        for (Map.Entry<ResourceLocation, Item> entry : BuiltInRegistries.ITEM.entrySet()) {
            String itemId = entry.getKey().location().toString();
            String namespace = entry.getKey().location().getNamespace();
            items.add(itemId);
            if (config.excludedMods.contains(namespace)) continue;
            if (!config.includeMinecraft && namespace.equals("minecraft")) continue;
            itemsByNamespace.computeIfAbsent(namespace, ignored -> new ArrayList<>())
                .add(new ItemEntry(itemId, entry.getValue().getDescription().getString(), classify(itemId), 0));
        }
        for (var holder : server.getRecipeManager().getRecipes()) {
            var recipe = holder.value();
            ItemStack result = recipe.getResultItem(server.registryAccess());
            if (result.isEmpty()) continue;
            String resultId = BuiltInRegistries.ITEM.getKey(result.getItem()).toString();
            recipeCounts.merge(resultId, 1, Integer::sum);

            JsonObject recipeRecord = new JsonObject();
            recipeRecord.addProperty("id", holder.id().toString());
            recipeRecord.addProperty("result", resultId);
            recipeRecord.addProperty("result_count", result.getCount());
            JsonArray ingredients = new JsonArray();
            for (var ingredient : recipe.getIngredients()) {
                JsonArray alternatives = new JsonArray();
                for (ItemStack stack : ingredient.getItems()) {
                    if (!stack.isEmpty()) alternatives.add(BuiltInRegistries.ITEM.getKey(stack.getItem()).toString());
                }
                ingredients.add(alternatives);
            }
            recipeRecord.add("ingredients", ingredients);
            recipes.add(recipeRecord);
        }
        for (Map.Entry<String, List<ItemEntry>> group : itemsByNamespace.entrySet()) {
            List<ItemEntry> enriched = new ArrayList<>();
            for (ItemEntry item : group.getValue()) {
                enriched.add(new ItemEntry(item.id(), item.display(), item.kind(), recipeCounts.getOrDefault(item.id(), 0)));
            }
            group.setValue(enriched);
        }
        for (var entry : BuiltInRegistries.BLOCK.entrySet()) blocks.add(entry.getKey().location().toString());
        for (var entry : BuiltInRegistries.ENTITY_TYPE.entrySet()) entities.add(entry.getKey().location().toString());
        for (var entry : server.registryAccess().registryOrThrow(Registries.BIOME).entrySet()) biomes.add(entry.getKey().location().toString());
        for (var level : server.getAllLevels()) dimensions.add(level.dimension().location().toString());

        registry.addProperty("minecraft", "1.21.1");
        registry.addProperty("loader", "neoforge");
        registry.add("items", items);
        registry.add("blocks", blocks);
        registry.add("entities", entities);
        registry.add("biomes", biomes);
        registry.add("dimensions", dimensions);
        registry.add("recipes", recipes);
        Files.createDirectories(snapshot.getParent());
        Files.writeString(snapshot, GSON.toJson(registry), StandardCharsets.UTF_8);

        int questCount = 0;
        int itemCount = 0;
        int modCount = 0;
        if (config.ftbQuests) {
            Files.createDirectories(ftbDir);
            clearGeneratedChapters(ftbDir);
        }
        if (config.boundless) {
            clearDirectory(boundlessDir);
            Files.createDirectories(boundlessDir);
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

        for (Map.Entry<String, List<ItemEntry>> mod : itemsByNamespace.entrySet()) {
            String namespace = mod.getKey();
            List<ItemEntry> entries = mod.getValue();
            entries.sort(Comparator.comparingInt((ItemEntry item) -> item.kind().order).thenComparing(ItemEntry::id));
            if (entries.size() < config.minimumItemsPerMod) continue;

            List<QuestGroup> planned = groupItems(entries);
            if (config.maxQuestsPerMod > 0 && planned.size() > config.maxQuestsPerMod)
                planned = new ArrayList<>(planned.subList(0, config.maxQuestsPerMod));
            if (planned.isEmpty()) continue;

            String categoryId = safe(namespace);
            String subcategoryId = "items-" + categoryId;
            String icon = planned.get(0).items().get(0).id();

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
                subcategory.addProperty("name", "Progression");
                subcategory.addProperty("icon", icon);
                subcategory.addProperty("order", 0);
                subcategory.addProperty("default_open", true);
                writeJson(boundlessDir.resolve("data/" + safe(namespace) + "/quests/sub-category/" + subcategoryId + ".json"), subcategory);
            }

            StringBuilder ftbChapter = new StringBuilder();
            ftbChapter.append("{\n  title: ").append(snbt(namespace)).append("\n  icon: ")
                .append(snbt(icon)).append("\n  quests: [\n");
            String previousQuestId = null;

            for (int index = 0; index < planned.size(); index++) {
                QuestGroup group = planned.get(index);
                String seed = namespace + "|" + group.kind().name() + "|" + group.items().get(0).id() + "|" + index;
                String questId = id(seed + "|quest");
                String title = groupTitle(group);
                String description = groupDescription(group);
                String questIcon = group.items().get(0).id();
                int count = targetCount(group.kind());
                int xp = Math.min(20 + (index + 1) * 15, 300);

                if (config.boundless) {
                    JsonObject quest = new JsonObject();
                    quest.addProperty("id", questId);
                    quest.addProperty("name", title);
                    quest.addProperty("icon", questIcon);
                    quest.addProperty("description", description);
                    quest.addProperty("category", categoryId);
                    quest.addProperty("sub-category", subcategoryId);
                    quest.addProperty("optional", false);
                    quest.addProperty("repeatable", false);
                    quest.addProperty("auto_complete", false);
                    if (previousQuestId != null) {
                        JsonArray dependencies = new JsonArray();
                        dependencies.add(previousQuestId);
                        quest.add("dependencies", dependencies);
                    }
                    JsonArray targets = new JsonArray();
                    for (ItemEntry item : group.items()) {
                        JsonObject target = new JsonObject();
                        target.addProperty("collect", item.id());
                        target.addProperty("count", count);
                        targets.add(target);
                    }
                    JsonObject completion = new JsonObject();
                    completion.add("complete", targets);
                    quest.add("completion", completion);
                    JsonObject reward = new JsonObject();
                    reward.addProperty("exp", "points");
                    reward.addProperty("count", xp);
                    quest.add("reward", reward);
                    writeJson(boundlessDir.resolve("data/" + safe(namespace) + "/quests/"
                        + subcategoryId + "-" + String.format("%05d", index) + "-" + safe(group.items().get(0).id()) + ".json"), quest);
                }

                if (config.ftbQuests) {
                    if (index > 0) ftbChapter.append(",\n");
                    ftbChapter.append("    {\n      id: ").append(snbt(questId))
                        .append("\n      title: ").append(snbt(title))
                        .append("\n      icon: ").append(snbt(questIcon))
                        .append("\n      description: ").append(snbt(description))
                        .append("\n      x: ").append(index % 5).append(".0d")
                        .append("\n      y: ").append(index / 5).append(".0d");
                    if (previousQuestId != null) {
                        ftbChapter.append("\n      dependencies: [").append(snbt(previousQuestId)).append("]");
                    }
                    ftbChapter.append("\n      tasks: [");
                    for (int taskIndex = 0; taskIndex < group.items().size(); taskIndex++) {
                        if (taskIndex > 0) ftbChapter.append(", ");
                        ItemEntry item = group.items().get(taskIndex);
                        ftbChapter.append("{ id: ").append(snbt(id(seed + "|task|" + item.id())))
                            .append(" item: ").append(snbt(item.id()))
                            .append(" count: ").append(count).append("L type: \"item\" }");
                    }
                    ftbChapter.append("]\n      rewards: [{ id: ").append(snbt(id(seed + "|reward")))
                        .append(" type: \"xp\" xp: ").append(xp).append(" }]\n    }");
                }
                previousQuestId = questId;
                questCount++;
                itemCount += group.items().size();
            }

            if (config.ftbQuests) {
                ftbChapter.append("\n  ]\n}\n");
                Files.writeString(ftbDir.resolve("questgen_" + categoryId + ".snbt"), ftbChapter, StandardCharsets.UTF_8);
            }
            modCount++;
        }
        return new ExportSummary(questCount, itemCount, modCount, config.mode, ftbDir, boundlessDir, snapshot);
    }

    private static List<QuestGroup> groupItems(List<ItemEntry> items) {
        List<QuestGroup> groups = new ArrayList<>();
        List<ItemEntry> current = new ArrayList<>();
        ItemKind kind = null;
        for (ItemEntry item : items) {
            if (kind != item.kind() || current.size() >= MAX_ITEMS_PER_QUEST) {
                if (!current.isEmpty()) groups.add(new QuestGroup(kind, List.copyOf(current)));
                current.clear();
                kind = item.kind();
            }
            current.add(item);
        }
        if (!current.isEmpty()) groups.add(new QuestGroup(kind, List.copyOf(current)));
        return groups;
    }

    private static ItemKind classify(String id) {
        String path = id.substring(id.indexOf(':') + 1).toLowerCase();
        if (matches(path, "ore", "raw_", "_raw", "cluster")) return ItemKind.ORE;
        if (matches(path, "ingot", "nugget", "gem", "dust", "plate", "sheet", "crystal", "alloy")) return ItemKind.MATERIAL;
        if (matches(path, "machine", "generator", "furnace", "crusher", "press", "assembler", "smelter")) return ItemKind.MACHINE;
        if (matches(path, "sword", "pickaxe", "axe", "shovel", "hoe", "hammer", "drill", "bow", "crossbow")) return ItemKind.TOOL;
        if (matches(path, "helmet", "chestplate", "leggings", "boots", "armor")) return ItemKind.ARMOR;
        if (matches(path, "seed", "sapling", "crop", "fertilizer", "compost")) return ItemKind.FARMING;
        if (matches(path, "food", "bread", "stew", "pie", "sandwich", "meat", "fruit", "vegetable")) return ItemKind.FOOD;
        if (matches(path, "cable", "pipe", "conduit", "duct", "wire", "transport")) return ItemKind.TRANSFER;
        if (matches(path, "block", "crate", "barrel", "drawer", "chest")) return ItemKind.STORAGE;
        return ItemKind.GENERAL;
    }

    private static boolean matches(String path, String... tokens) {
        for (String token : tokens) if (path.contains(token)) return true;
        return false;
    }

    private static int targetCount(ItemKind kind) {
        return switch (kind) {
            case ORE, TRANSFER -> 8;
            case MATERIAL -> 6;
            case FARMING, FOOD -> 4;
            case STORAGE -> 2;
            default -> 1;
        };
    }

    private static String groupTitle(QuestGroup group) {
        String label = switch (group.kind()) {
            case ORE -> "Gather ores";
            case MATERIAL -> "Gather materials";
            case MACHINE -> "Build machines";
            case TOOL -> "Craft tools";
            case ARMOR -> "Craft equipment";
            case FARMING -> "Grow resources";
            case FOOD -> "Prepare provisions";
            case TRANSFER -> "Set up transport";
            case STORAGE -> "Build storage";
            case GENERAL -> "Collect items";
        };
        return label + " (" + group.items().size() + ")";
    }

    private static String groupDescription(QuestGroup group) {
        String names = String.join(", ", group.items().stream().map(item -> {
            String recipeNote = item.recipeCount() == 0 ? "" : " (" + item.recipeCount() + " recipe(s))";
            return item.display() + recipeNote;
        }).toList());
        return "Collect " + targetCount(group.kind()) + " of each: " + names + ".";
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

    private static void clearGeneratedChapters(Path directory) throws IOException {
        try (Stream<Path> files = Files.list(directory)) {
            for (Path file : files.filter(path -> path.getFileName().toString().startsWith("questgen_")
                    && path.getFileName().toString().endsWith(".snbt")).toList()) {
                Files.deleteIfExists(file);
            }
        }
    }

    private static void clearDirectory(Path directory) throws IOException {
        if (!Files.exists(directory)) return;
        try (Stream<Path> paths = Files.walk(directory)) {
            for (Path path : paths.sorted(Comparator.reverseOrder()).toList()) {
                Files.deleteIfExists(path);
            }
        }
    }

    private static void writeJson(Path path, JsonObject json) throws IOException {
        Files.createDirectories(path.getParent());
        Files.writeString(path, GSON.toJson(json) + System.lineSeparator(), StandardCharsets.UTF_8);
    }

    private static String safe(String value) {
        return value.toLowerCase().replaceAll("[^a-z0-9_-]+", "-").replaceAll("^-|-$", "");
    }

    private static String id(String seed) {
        try {
            byte[] digest = MessageDigest.getInstance("MD5").digest(seed.getBytes(StandardCharsets.UTF_8));
            long value = Long.parseUnsignedLong(HexFormat.of().formatHex(digest, 0, 8), 16) & Long.MAX_VALUE;
            return String.format("%016X", value);
        } catch (NoSuchAlgorithmException exception) {
            throw new IllegalStateException("MD5 is required by the Java runtime", exception);
        }
    }

    private static String snbt(String value) {
        return "\"" + value.replace("\\", "\\\\").replace("\"", "\\\"")
            .replace("&", "\\&").replace("\n", "\\n").replace("\r", "") + "\"";
    }

    private enum ItemKind {
        ORE(0), MATERIAL(1), FARMING(2), FOOD(3), STORAGE(4), TRANSFER(5),
        MACHINE(6), TOOL(7), ARMOR(8), GENERAL(9);
        private final int order;
        ItemKind(int order) { this.order = order; }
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

    private record ItemEntry(String id, String display, ItemKind kind, int recipeCount) {}
    private record QuestGroup(ItemKind kind, List<ItemEntry> items) {}
    private record ExportSummary(int quests, int items, int mods, String mode, Path ftb, Path boundless, Path snapshot) {}
}
