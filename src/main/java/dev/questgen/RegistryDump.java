package dev.questgen;

import dev.questgen.export.ExportManager;
import dev.questgen.export.RegistrySnapshotExporter;

import com.google.gson.Gson;
import com.google.gson.GsonBuilder;
import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import com.mojang.brigadier.Command;
import net.minecraft.commands.Commands;
import net.minecraft.core.Holder;
import net.minecraft.core.Registry;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.core.registries.Registries;
import net.minecraft.network.chat.Component;
import net.minecraft.resources.ResourceLocation;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.level.ServerBossEvent;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.world.BossEvent;
import net.minecraft.world.entity.EntityType;
import net.minecraft.world.entity.LivingEntity;
import net.minecraft.world.entity.ai.attributes.AttributeSupplier;
import net.minecraft.world.entity.ai.attributes.Attributes;
import net.minecraft.world.entity.ai.attributes.DefaultAttributes;
import net.minecraft.world.item.Item;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.level.biome.Biome;
import net.minecraft.world.level.dimension.LevelStem;
import net.minecraft.world.level.dimension.DimensionType;
import net.neoforged.bus.api.SubscribeEvent;
import net.neoforged.neoforge.event.entity.player.PlayerEvent;
import net.neoforged.neoforge.event.server.ServerStartedEvent;
import net.neoforged.neoforge.event.server.ServerStoppingEvent;
import net.neoforged.neoforge.event.tick.ServerTickEvent;
import net.neoforged.neoforge.common.NeoForge;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.Set;
import java.util.TreeMap;
import java.util.TreeSet;
import java.util.function.Consumer;
import java.util.stream.Stream;

public final class RegistryDump {
    private static final String MOD_ID = "questgen";
    private static final Gson GSON = new GsonBuilder().setPrettyPrinting().disableHtmlEscaping().create();
    private static volatile DumpProgress activeProgress;
    private static volatile MinecraftServer pendingStartupServer;
    private static int startupDelayTicks;
    private static volatile String exportState = "idle";
    private static volatile String exportMessage = "";
    private static volatile String exportSnapshotId = "";
    private static volatile String exportStartedAt = "";
    private static volatile String exportFinishedAt = "";
    private static volatile float exportProgress = 0.0f;
    private static volatile boolean exportQueued;

    public RegistryDump() {
        NeoForge.EVENT_BUS.register(this);
    }

    public static int runCommand(MinecraftServer server, Consumer<Component> success,
            Consumer<Component> failure) {
        if (activeProgress != null || exportQueued || "running".equals(exportState)) {
            if (failure != null) failure.accept(Component.literal("A QuestGen registry dump is already running."));
            return 0;
        }
        runDump(server, success, failure);
        return Command.SINGLE_SUCCESS;
    }

    /** Queue a dump from an MCP worker without blocking that HTTP request. */
    public static synchronized boolean requestDump(MinecraftServer server) {
        if (server == null || !server.isRunning() || activeProgress != null || exportQueued
                || "running".equals(exportState)) return false;
        exportQueued = true;
        pendingStartupServer = null;
        exportState = "queued";
        exportMessage = "Registry export queued";
        exportStartedAt = "";
        exportFinishedAt = "";
        exportProgress = 0.0f;
        server.execute(() -> {
            synchronized (RegistryDump.class) {
                exportQueued = false;
                if (!"queued".equals(exportState)) return;
            }
            runDump(server, null, null);
        });
        return true;
    }

    public static com.google.gson.JsonObject exportStatus() {
        com.google.gson.JsonObject status = new com.google.gson.JsonObject();
        status.addProperty("state", exportState);
        status.addProperty("message", exportMessage);
        status.addProperty("snapshot_id", exportSnapshotId);
        status.addProperty("started_at", exportStartedAt);
        status.addProperty("finished_at", exportFinishedAt);
        status.addProperty("progress", exportProgress);
        return status;
    }

    @SubscribeEvent
    public void onServerStarted(ServerStartedEvent event) {
        // Give the integrated-server player time to connect so the boss bar is
        // visible during the automatic export. Dedicated servers still export
        // after a short bounded delay even if nobody is online.
        pendingStartupServer = event.getServer();
        startupDelayTicks = 40;
    }

    @SubscribeEvent
    public void onServerTick(ServerTickEvent.Post event) {
        if (pendingStartupServer == event.getServer() && --startupDelayTicks <= 0) {
            MinecraftServer server = pendingStartupServer;
            pendingStartupServer = null;
            runDump(server, null, null);
        }
    }

    @SubscribeEvent
    public void onPlayerLogin(PlayerEvent.PlayerLoggedInEvent event) {
        if (event.getEntity() instanceof ServerPlayer player) {
            if (activeProgress != null) activeProgress.addPlayer(player);
            if (pendingStartupServer == player.getServer()) {
                pendingStartupServer = null;
                runDump(player.getServer(), null, null);
            }
        }
    }

    @SubscribeEvent
    public void onServerStopping(ServerStoppingEvent event) {
        if (pendingStartupServer == event.getServer()) pendingStartupServer = null;
        if (exportQueued || "queued".equals(exportState)) {
            exportQueued = false;
            exportState = "cancelled";
            exportMessage = "Server stopped before queued export started";
            exportFinishedAt = java.time.Instant.now().toString();
        }
        if (activeProgress != null) {
            activeProgress.close();
            activeProgress = null;
            if ("running".equals(exportState)) {
                exportState = "cancelled";
                exportMessage = "Server stopped during registry export";
                exportFinishedAt = java.time.Instant.now().toString();
            }
        }
    }

    private static void runDump(MinecraftServer server, Consumer<Component> commandFeedback, Consumer<Component> commandFailure) {
        if (activeProgress != null) {
            if (commandFailure != null) commandFailure.accept(Component.literal("QuestGen dump already running."));
            return;
        }
        DumpProgress progress = new DumpProgress(server);
        activeProgress = progress;
        exportState = "running";
        exportMessage = "Registry extraction and snapshot publication in progress";
        exportStartedAt = java.time.Instant.now().toString();
        exportFinishedAt = "";
        exportProgress = 0.0f;
        exportSnapshotId = "";
        long started = System.nanoTime();
        Path output = server.getServerDirectory().resolve("config").resolve("questgen").resolve("registry-export");
        boolean captureMode = Boolean.getBoolean("questgen.capture.exit");
        boolean succeeded = false;
        boolean asyncPending = false;
        String summary = "";
        try {
            Files.createDirectories(output);
            Files.deleteIfExists(output.resolve("questgen-capture.json"));

            progress.stage("Exporting registered items", 0.03f);
            JsonObject items = dumpItems(progress);
            write(output, "items.json", items);
            progress.stage("Exporting item tags", 0.24f);
            JsonObject itemTags = dumpTags(BuiltInRegistries.ITEM, BuiltInRegistries.ITEM::getKey);
            write(output, "item_tags.json", itemTags);

            progress.stage("Exporting living entities", 0.43f);
            JsonObject entities = dumpEntities();
            write(output, "entities.json", entities);

            progress.stage("Exporting dimensions and biome placement", 0.63f);
            DimensionAndBiomeData worldData = dumpDimensionsAndBiomes(server);
            write(output, "dimensions.json", worldData.dimensions());
            progress.stage("Exporting biome registry and tags", 0.84f);
            write(output, "biomes.json", worldData.biomes());

            progress.stage("Serializing and publishing normalized quest intelligence snapshot", 0.94f);
            var snapshotFuture = RegistrySnapshotExporter.exportAsync(server,
                items, itemTags, entities, worldData.dimensions(), worldData.biomes());
            asyncPending = true;
            snapshotFuture.whenComplete((snapshot, failure) -> {
                try {
                    server.execute(() -> {
                        if (failure != null) {
                            Throwable cause = failure instanceof java.util.concurrent.CompletionException
                                && failure.getCause() != null ? failure.getCause() : failure;
                            String failedSummary = "QuestGen registry snapshot failed: " + cause.getMessage();
                            LOGGER.error("QuestGen registry snapshot publication failed", cause);
                            exportState = "failed";
                            exportProgress = 0.0f;
                            exportMessage = failedSummary;
                            exportFinishedAt = java.time.Instant.now().toString();
                            if (commandFailure != null) commandFailure.accept(Component.literal(failedSummary));
                            progress.fail("QuestGen registry dump failed");
                            try { writeCaptureMarker(output, false, failedSummary); }
                            catch (IOException markerException) {
                                LOGGER.error("Could not write QuestGen capture failure marker", markerException);
                            }
                        } else {
                            exportSnapshotId = snapshot.id();
                            long seconds = (System.nanoTime() - started) / 1_000_000_000L;
                            String completedSummary = "QuestGen dump complete: " + items.size() + " items, "
                                + itemTags.size() + " item tags, " + entities.size() + " mobs, "
                                + worldData.biomes().size() + " biomes, " + worldData.dimensions().size()
                                + " dimensions. Snapshot: " + snapshot.id() + ". Files: " + output
                                + " (" + seconds + "s)";
                            LOGGER.info(completedSummary);
                            if (commandFeedback != null) commandFeedback.accept(Component.literal(completedSummary));
                            progress.complete("QuestGen registry dump complete");
                            exportState = "complete";
                            exportProgress = 1.0f;
                            exportMessage = completedSummary;
                            exportFinishedAt = java.time.Instant.now().toString();
                            try { writeCaptureMarker(output, true, completedSummary); }
                            catch (IOException markerException) {
                                LOGGER.error("Could not write QuestGen capture success marker", markerException);
                            }
                        }
                        progress.close();
                        activeProgress = null;
                        if (captureMode) {
                            LOGGER.info("QuestGen headless capture finished (state={}); stopping dedicated server.", exportState);
                            server.halt(false);
                        }
                    });
                } catch (RuntimeException schedulingFailure) {
                    LOGGER.error("Could not schedule QuestGen export completion on the server thread", schedulingFailure);
                }
            });
            return;
        } catch (Exception exception) {
            LOGGER.error("QuestGen registry dump failed", exception);
            summary = "QuestGen registry dump failed: " + exception.getMessage();
            exportState = "failed";
            exportProgress = 0.0f;
            exportMessage = summary;
            exportFinishedAt = java.time.Instant.now().toString();
            if (commandFailure != null) commandFailure.accept(Component.literal(summary));
            progress.fail("QuestGen registry dump failed");
            try {
                writeCaptureMarker(output, false, summary);
            } catch (IOException markerException) {
                LOGGER.error("Could not write QuestGen capture failure marker", markerException);
            }
        } finally {
            if (!asyncPending) {
                progress.close();
                activeProgress = null;
            }
        }
        // Capture mode is opt-in and intended for an externally supervised
        // dedicated server. Normal integrated and dedicated servers keep running.
        if (captureMode) {
            LOGGER.info("QuestGen headless capture finished (success={}); stopping dedicated server.", succeeded);
            server.halt(false);
        }
    }

    private static void writeCaptureMarker(Path output, boolean success, String summary) throws IOException {
        JsonObject marker = new JsonObject();
        marker.addProperty("success", success);
        marker.addProperty("completed_at", java.time.Instant.now().toString());
        marker.addProperty("summary", summary);
        marker.addProperty("items_file", "items.json");
        marker.addProperty("item_tags_file", "item_tags.json");
        marker.addProperty("entities_file", "entities.json");
        marker.addProperty("dimensions_file", "dimensions.json");
        marker.addProperty("biomes_file", "biomes.json");
        Path target = output.resolve("questgen-capture.json");
        Path temporary = output.resolve("questgen-capture.json.tmp");
        Files.writeString(temporary, GSON.toJson(marker) + System.lineSeparator(), StandardCharsets.UTF_8);
        try {
            Files.move(temporary, target, java.nio.file.StandardCopyOption.REPLACE_EXISTING,
                java.nio.file.StandardCopyOption.ATOMIC_MOVE);
        } catch (java.nio.file.AtomicMoveNotSupportedException ignored) {
            Files.move(temporary, target, java.nio.file.StandardCopyOption.REPLACE_EXISTING);
        }
    }

    private static final org.slf4j.Logger LOGGER =
        org.slf4j.LoggerFactory.getLogger(MOD_ID);

    private static JsonObject dumpItems(DumpProgress progress) {
        JsonObject result = new JsonObject();
        List<ResourceLocation> keys = new ArrayList<>(BuiltInRegistries.ITEM.keySet());
        keys.sort(Comparator.comparing(ResourceLocation::toString));
        int total = Math.max(1, keys.size());
        for (int i = 0; i < keys.size(); i++) {
            ResourceLocation key = keys.get(i);
            Item item = BuiltInRegistries.ITEM.get(key);
            String name;
            try {
                name = new ItemStack(item).getHoverName().getString();
            } catch (RuntimeException exception) {
                name = key.toString();
            }
            result.addProperty(key.toString(), name);
            if ((i & 2047) == 0) progress.fraction(0.03f, 0.21f, (float) (i + 1) / total,
                "Exporting items " + (i + 1) + "/" + total);
        }
        return result;
    }

    private static <T> JsonObject dumpTags(Registry<T> registry,
                                            java.util.function.Function<T, ResourceLocation> idFunction) {
        JsonObject result = new JsonObject();
        try (Stream<com.mojang.datafixers.util.Pair<net.minecraft.tags.TagKey<T>, net.minecraft.core.HolderSet.Named<T>>> stream = registry.getTags()) {
            stream.forEach(pair -> {
                JsonArray members = new JsonArray();
                for (Holder<T> holder : pair.getSecond()) {
                    members.add(idFunction.apply(holder.value()).toString());
                }
                if (!members.isEmpty()) result.add(pair.getFirst().location().toString(), members);
            });
        }
        return result;
    }

    private static JsonObject dumpEntities() {
        Registry<EntityType<?>> registry = BuiltInRegistries.ENTITY_TYPE;
        Map<String, Set<String>> tagsByEntity = invertTags(registry, type -> registry.getKey(type));
        JsonObject result = new JsonObject();
        for (ResourceLocation key : registry.keySet().stream().sorted(Comparator.comparing(ResourceLocation::toString)).toList()) {
            EntityType<?> type = registry.get(key);
            if (!DefaultAttributes.hasSupplier(type)) continue;
            @SuppressWarnings("unchecked")
            EntityType<? extends LivingEntity> livingType = (EntityType<? extends LivingEntity>) type;
            AttributeSupplier attributes = DefaultAttributes.getSupplier(livingType);
            JsonObject record = new JsonObject();
            record.addProperty("name", type.getDescription().getString());
            record.addProperty("category", type.getCategory().getName());
            record.addProperty("health", rounded(attribute(attributes, Attributes.MAX_HEALTH), 1));
            record.addProperty("damage", rounded(attribute(attributes, Attributes.ATTACK_DAMAGE), 1));
            record.addProperty("armor", rounded(attribute(attributes, Attributes.ARMOR), 1));
            record.addProperty("width", rounded(type.getWidth(), 2));
            record.addProperty("height", rounded(type.getHeight(), 2));
            record.addProperty("summonable", type.canSummon());
            record.addProperty("fire_immune", type.fireImmune());
            record.add("tags", strings(tagsByEntity.getOrDefault(key.toString(), Set.of())));
            result.add(key.toString(), record);
        }
        return result;
    }

    private static <T> Map<String, Set<String>> invertTags(Registry<T> registry,
            java.util.function.Function<T, ResourceLocation> idFunction) {
        Map<String, Set<String>> inverted = new HashMap<>();
        try (Stream<com.mojang.datafixers.util.Pair<net.minecraft.tags.TagKey<T>, net.minecraft.core.HolderSet.Named<T>>> stream = registry.getTags()) {
            stream.forEach(pair -> {
                String tag = pair.getFirst().location().toString();
                for (Holder<T> holder : pair.getSecond()) {
                    inverted.computeIfAbsent(idFunction.apply(holder.value()).toString(), ignored -> new TreeSet<>()).add(tag);
                }
            });
        }
        return inverted;
    }

    private static double attribute(AttributeSupplier supplier,
            net.minecraft.core.Holder<net.minecraft.world.entity.ai.attributes.Attribute> attribute) {
        return supplier.hasAttribute(attribute) ? supplier.getValue(attribute) : 0.0;
    }

    private static double rounded(double value, int places) {
        double scale = Math.pow(10, places);
        return Math.round(value * scale) / scale;
    }

    private static DimensionAndBiomeData dumpDimensionsAndBiomes(MinecraftServer server) {
        Registry<Biome> biomeRegistry = server.registryAccess().registryOrThrow(Registries.BIOME);
        Map<String, Set<String>> biomeTags = new HashMap<>();
        // Registry tag members are holders, so use the key on each holder for biomes.
        try (Stream<com.mojang.datafixers.util.Pair<net.minecraft.tags.TagKey<Biome>, net.minecraft.core.HolderSet.Named<Biome>>> stream = biomeRegistry.getTags()) {
            stream.forEach(pair -> {
                String tag = pair.getFirst().location().toString();
                for (Holder<Biome> holder : pair.getSecond()) {
                    holder.unwrapKey().ifPresent(key -> biomeTags.computeIfAbsent(key.location().toString(), ignored -> new TreeSet<>()).add(tag));
                }
            });
        }

        JsonObject dimensions = new JsonObject();
        Map<String, Set<String>> biomeDimensions = new HashMap<>();
        for (ServerLevel level : server.getAllLevels()) {
            String id = level.dimension().location().toString();
            JsonObject record = dimensionType(level.dimensionType());
            JsonArray possible = new JsonArray();
            level.getChunkSource().getGenerator().getBiomeSource().possibleBiomes().stream()
                .map(Holder::unwrapKey).flatMap(Optional::stream)
                .map(key -> key.location().toString()).sorted()
                .forEach(biome -> {
                    possible.add(biome);
                    biomeDimensions.computeIfAbsent(biome, ignored -> new TreeSet<>()).add(id);
                });
            record.add("biomes", possible);
            dimensions.add(id, record);
        }

        if (dimensions.size() == 0) {
            Registry<LevelStem> stems = server.registryAccess().registryOrThrow(Registries.LEVEL_STEM);
            for (ResourceLocation key : stems.keySet()) {
                LevelStem stem = stems.get(key);
                JsonObject record = dimensionType(stem.type().value());
                JsonArray possible = new JsonArray();
                stem.generator().getBiomeSource().possibleBiomes().stream()
                    .map(Holder::unwrapKey).flatMap(Optional::stream)
                    .map(resourceKey -> resourceKey.location().toString()).sorted()
                    .forEach(biome -> {
                        possible.add(biome);
                        biomeDimensions.computeIfAbsent(biome, ignored -> new TreeSet<>()).add(key.toString());
                    });
                record.add("biomes", possible);
                dimensions.add(key.toString(), record);
            }
        }

        JsonObject biomes = new JsonObject();
        for (ResourceLocation key : biomeRegistry.keySet().stream().sorted(Comparator.comparing(ResourceLocation::toString)).toList()) {
            Biome biome = biomeRegistry.get(key);
            JsonObject record = new JsonObject();
            record.addProperty("temperature", rounded(biome.getBaseTemperature(), 2));
            record.addProperty("precipitation", biome.hasPrecipitation());
            record.add("tags", strings(biomeTags.getOrDefault(key.toString(), Set.of())));
            record.add("dimensions", strings(biomeDimensions.getOrDefault(key.toString(), Set.of())));
            biomes.add(key.toString(), record);
        }
        return new DimensionAndBiomeData(dimensions, biomes);
    }

    private static JsonObject dimensionType(DimensionType type) {
        JsonObject record = new JsonObject();
        record.addProperty("has_ceiling", type.hasCeiling());
        record.addProperty("has_skylight", type.hasSkyLight());
        record.addProperty("ultrawarm", type.ultraWarm());
        record.addProperty("natural", type.natural());
        record.addProperty("bed_works", type.bedWorks());
        record.addProperty("respawn_anchor_works", type.respawnAnchorWorks());
        record.addProperty("piglin_safe", type.piglinSafe());
        record.addProperty("min_y", type.minY());
        record.addProperty("height", type.height());
        record.addProperty("coordinate_scale", type.coordinateScale());
        return record;
    }

    private static JsonArray strings(Iterable<String> values) {
        JsonArray array = new JsonArray();
        values.forEach(array::add);
        return array;
    }

    private static void write(Path directory, String file, JsonObject data) throws IOException {
        Files.writeString(directory.resolve(file), GSON.toJson(data) + System.lineSeparator(),
            StandardCharsets.UTF_8);
    }

    private record DimensionAndBiomeData(JsonObject dimensions, JsonObject biomes) {}

    private static final class DumpProgress {
        private final ServerBossEvent bar = new ServerBossEvent(
            Component.literal("QuestGen: preparing registry export"),
            BossEvent.BossBarColor.BLUE, BossEvent.BossBarOverlay.PROGRESS);

        private DumpProgress(MinecraftServer server) {
            for (ServerPlayer player : server.getPlayerList().getPlayers()) addPlayer(player);
            bar.setProgress(0.01f);
        }

        private void addPlayer(ServerPlayer player) {
            bar.addPlayer(player);
        }

        private void stage(String label, float progress) {
            exportMessage = label;
            exportProgress = progress;
            bar.setName(Component.literal("QuestGen: " + label));
            bar.setProgress(progress);
        }

        private void fraction(float start, float end, float fraction, String label) {
            exportMessage = label;
            exportProgress = Math.min(0.99f, start + (end - start) * fraction);
            bar.setName(Component.literal("QuestGen: " + label));
            bar.setProgress(exportProgress);
        }

        private void complete(String label) {
            exportMessage = label;
            exportProgress = 1.0f;
            bar.setName(Component.literal(label));
            bar.setProgress(1.0f);
        }

        private void fail(String label) {
            bar.setName(Component.literal(label));
            bar.setColor(BossEvent.BossBarColor.RED);
        }

        private void close() {
            bar.removeAllPlayers();
        }
    }
}
