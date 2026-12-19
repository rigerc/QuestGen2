package dev.questgen.export;

import com.google.gson.*;
import dev.questgen.data.*;
import dev.questgen.graph.GraphValidator;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.security.*;
import java.time.Instant;
import java.util.*;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionException;
import java.util.stream.Stream;
import java.util.logging.Logger;

/**
 * Publishes immutable, checksummed JSON snapshots. All records must already be
 * detached from live Minecraft objects before this class is called.
 */
public final class ExportManager {
    private static final Gson JSON = new GsonBuilder().setPrettyPrinting().disableHtmlEscaping().create();
    private static final Logger LOGGER = Logger.getLogger(ExportManager.class.getName());
    private static final int DEFAULT_RETENTION = 3;
    private ExportManager() {}

    public record PublishedSnapshot(String id, Path directory, JsonObject manifest) {}

    /**
     * Freeze the collector on the caller thread, then validate, serialize, hash,
     * and publish the detached snapshot on a background worker.
     */
    public static CompletableFuture<PublishedSnapshot> publishAsync(Path instanceRoot,
            QuestDataCollector collector, int retention, Map<String, String> runtime) {
        QuestDataCollector frozen = collector.freeze();
        Map<String, String> runtimeCopy = Map.copyOf(runtime);
        return CompletableFuture.supplyAsync(() -> {
            try { return publish(instanceRoot, frozen, retention, runtimeCopy); }
            catch (IOException exception) { throw new CompletionException(exception); }
        });
    }

    public static synchronized PublishedSnapshot publish(Path instanceRoot, QuestDataCollector collector)
            throws IOException {
        return publish(instanceRoot, collector, DEFAULT_RETENTION, Map.of());
    }

    public static synchronized PublishedSnapshot publish(Path instanceRoot, QuestDataCollector collector,
            int retention, Map<String, String> runtime) throws IOException {
        if (retention < 1 || retention > 100) throw new IllegalArgumentException("Retention must be 1..100");
        QuestDataValidator.Report validation = QuestDataValidator.validate(collector);
        if (!validation.valid()) throw new IOException("Quest data validation failed: " + String.join("; ", validation.errors()));

        Path root = instanceRoot.toAbsolutePath().normalize().resolve("config/questgen/exports").normalize();
        Path snapshots = root.resolve("snapshots");
        if (!snapshots.startsWith(instanceRoot.toAbsolutePath().normalize()))
            throw new IOException("Export path escapes instance root");
        rejectSymlink(root);
        rejectSymlink(snapshots);
        Files.createDirectories(snapshots);

        String id = Instant.now().toEpochMilli() + "-" + UUID.randomUUID().toString().substring(0, 8);
        Path staging = snapshots.resolve(".tmp-" + id);
        Path destination = snapshots.resolve(id);
        Files.createDirectory(staging);
        boolean published = false;
        try {
            JsonObject manifest = new JsonObject();
            manifest.addProperty("schema_version", 1);
            manifest.addProperty("export_id", id);
            manifest.addProperty("generated_at", Instant.now().toString());
            manifest.addProperty("data_version", 1);
            JsonObject versions = new JsonObject();
            runtime.forEach(versions::addProperty);
            manifest.add("runtime", versions);
            manifest.addProperty("minecraft_version", runtime.getOrDefault("minecraft_version", "unknown"));
            manifest.addProperty("neoforge_version", runtime.getOrDefault("neoforge_version", "unknown"));
            try { manifest.addProperty("mod_count", Integer.parseInt(runtime.getOrDefault("mod_count", "0"))); }
            catch (NumberFormatException ignored) { manifest.addProperty("mod_count", 0); }

            JsonObject datasetManifest = new JsonObject();
            Map<String, JsonElement> datasets = collector.datasets();
            for (Map.Entry<String, JsonElement> entry : datasets.entrySet()) {
                String name = safeName(entry.getKey());
                String encoded = JSON.toJson(entry.getValue()) + System.lineSeparator();
                Files.writeString(staging.resolve(name + ".json"), encoded, StandardCharsets.UTF_8,
                    StandardOpenOption.CREATE_NEW, StandardOpenOption.WRITE);
                JsonObject details = new JsonObject();
                int total = entry.getValue().isJsonArray() ? entry.getValue().getAsJsonArray().size() : 1;
                int extracted = 0, partiallyExtracted = 0, failed = 0, unsupported = 0;
                if (entry.getValue().isJsonArray()) for (JsonElement value : entry.getValue().getAsJsonArray()) {
                    String status = value.isJsonObject() && value.getAsJsonObject().has("extraction_status")
                        ? value.getAsJsonObject().get("extraction_status").getAsString() : "complete";
                    switch (status) {
                        case "partial" -> partiallyExtracted++;
                        case "failed" -> failed++;
                        case "unsupported" -> unsupported++;
                        default -> extracted++;
                    }
                }
                boolean partial = collector.diagnostics().containsKey(name)
                    || partiallyExtracted > 0 || failed > 0 || unsupported > 0;
                details.addProperty("status", partial ? "partial" : "complete");
                details.addProperty("count", total);
                details.addProperty("extracted_count", extracted);
                details.addProperty("partially_extracted_count", partiallyExtracted);
                details.addProperty("failed_count", failed);
                details.addProperty("unsupported_count", unsupported);
                details.addProperty("extraction_timestamp", Instant.now().toString());
                if (collector.diagnostics().containsKey(name))
                    details.add("diagnostics", strings(collector.diagnostics().get(name)));
                details.addProperty("sha256", sha256(encoded));
                datasetManifest.add(name, details);
            }

            JsonArray relationships = collector.relationships();
            String graph = JSON.toJson(relationships) + System.lineSeparator();
            Files.writeString(staging.resolve("progression_graph.json"), graph, StandardCharsets.UTF_8,
                StandardOpenOption.CREATE_NEW, StandardOpenOption.WRITE);
            JsonObject graphDetails = new JsonObject();
            graphDetails.addProperty("status", "complete");
            graphDetails.addProperty("count", relationships.size());
            graphDetails.addProperty("sha256", sha256(graph));
            datasetManifest.add("progression_graph", graphDetails);
            manifest.add("datasets", datasetManifest);

            JsonObject quality = new JsonObject();
            quality.addProperty("records", validation.records());
            quality.addProperty("relationships", validation.relationships());
            quality.addProperty("error_count", validation.errors().size());
            quality.addProperty("warning_count", validation.warnings().size());
            quality.add("errors", strings(validation.errors()));
            quality.add("warnings", strings(validation.warnings()));
            GraphValidator.Report graphReport = GraphValidator.validate(datasets);
            quality.addProperty("recipe_cycle_count", graphReport.cycles().size());
            quality.addProperty("graph_analysis_truncated", graphReport.analysisTruncated());
            JsonArray cycleSamples = new JsonArray();
            graphReport.cycles().stream().limit(100).forEach(cycle -> cycleSamples.add(strings(cycle)));
            quality.add("recipe_cycle_samples", cycleSamples);
            quality.addProperty("items_without_recipe_output_count", graphReport.itemsWithoutRecipeOutput().size());
            JsonArray unproducedSamples = new JsonArray();
            graphReport.itemsWithoutRecipeOutput().stream().limit(100).forEach(unproducedSamples::add);
            quality.add("items_without_recipe_output_sample", unproducedSamples);
            quality.addProperty("unproduced_interpretation",
                "No registered recipe output was found; this does not imply the item is unobtainable.");
            manifest.add("quality", quality);

            String manifestText = JSON.toJson(manifest) + System.lineSeparator();
            Files.writeString(staging.resolve("manifest.json"), manifestText, StandardCharsets.UTF_8,
                StandardOpenOption.CREATE_NEW, StandardOpenOption.WRITE);
            moveAtomically(staging, destination);
            published = true;

            JsonObject latest = new JsonObject();
            latest.addProperty("export_id", id);
            latest.addProperty("manifest", "snapshots/" + id + "/manifest.json");
            Path latestTmp = root.resolve("latest.json.tmp");
            if (Files.isSymbolicLink(latestTmp))
                throw new IOException("Latest snapshot pointer temporary file may not be a symbolic link");
            Files.writeString(latestTmp, JSON.toJson(latest) + System.lineSeparator(), StandardCharsets.UTF_8);
            try { Files.move(latestTmp, root.resolve("latest.json"), StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING); }
            catch (AtomicMoveNotSupportedException ignored) {
                Files.move(latestTmp, root.resolve("latest.json"), StandardCopyOption.REPLACE_EXISTING);
            }
            try { prune(snapshots, retention, id); }
            catch (IOException cleanupFailure) {
                LOGGER.warning("Snapshot published but retention cleanup failed: " + cleanupFailure.getMessage());
            }
            return new PublishedSnapshot(id, destination, manifest);
        } finally {
            if (!published) deleteTree(staging);
        }
    }

    private static String safeName(String value) {
        if (value == null || !value.matches("[a-z][a-z0-9_]{0,63}"))
            throw new IllegalArgumentException("Invalid dataset name: " + value);
        return value;
    }
    private static JsonArray strings(List<String> values) {
        JsonArray array = new JsonArray();
        values.forEach(array::add);
        return array;
    }
    private static String sha256(String value) throws IOException {
        try {
            return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256")
                .digest(value.getBytes(StandardCharsets.UTF_8)));
        } catch (NoSuchAlgorithmException e) { throw new IOException("SHA-256 unavailable", e); }
    }
    private static void moveAtomically(Path source, Path target) throws IOException {
        try { Files.move(source, target, StandardCopyOption.ATOMIC_MOVE); }
        catch (AtomicMoveNotSupportedException ignored) {
            Files.move(source, target, StandardCopyOption.REPLACE_EXISTING);
        }
    }
    private static void rejectSymlink(Path path) throws IOException {
        Path current = path.getRoot();
        for (Path part : path) {
            current = current.resolve(part);
            if (Files.isSymbolicLink(current)) throw new IOException("Export path contains a symbolic link");
        }
    }
    private static void prune(Path snapshots, int retention, String newest) throws IOException {
        try (Stream<Path> paths = Files.list(snapshots)) {
            List<Path> old = paths.filter(Files::isDirectory)
                .filter(p -> !p.getFileName().toString().startsWith(".tmp-"))
                .filter(p -> !p.getFileName().toString().equals(newest))
                .sorted(Comparator.comparingLong(ExportManager::modified).reversed()).toList();
            for (int i = Math.max(0, retention - 1); i < old.size(); i++) deleteTree(old.get(i));
        }
    }
    private static long modified(Path path) {
        try { return Files.getLastModifiedTime(path).toMillis(); }
        catch (IOException ignored) { return 0L; }
    }
    private static void deleteTree(Path path) throws IOException {
        if (!Files.exists(path, LinkOption.NOFOLLOW_LINKS)) return;
        if (Files.isSymbolicLink(path)) throw new IOException("Refusing to delete symlink in export directory");
        try (Stream<Path> walk = Files.walk(path)) {
            for (Path item : walk.sorted(Comparator.reverseOrder()).toList()) {
                if (Files.isSymbolicLink(item)) throw new IOException("Refusing to delete symlink in export snapshot");
                Files.deleteIfExists(item);
            }
        }
    }
}
