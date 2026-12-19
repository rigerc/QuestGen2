package dev.questgen.data;

import com.google.gson.*;
import java.util.*;

/**
 * Thread-confined collector for normalized records. Callers must submit detached
 * JSON values, never live Minecraft objects. Dataset keys are stable schema names.
 */
public final class QuestDataCollector {
    private final Map<String, NavigableMap<String, JsonObject>> datasets = new TreeMap<>();
    private final List<JsonObject> relationships = new ArrayList<>();
    private final Map<String, List<String>> diagnostics = new TreeMap<>();
    private volatile boolean frozen;

    public void addRecord(String dataset, JsonObject record) {
        ensureMutable();
        Objects.requireNonNull(dataset, "dataset");
        Objects.requireNonNull(record, "record");
        String id = requiredString(record, "id");
        NavigableMap<String, JsonObject> records = datasets.computeIfAbsent(dataset, ignored -> new TreeMap<>());
        if (records.putIfAbsent(id, record.deepCopy()) != null)
            diagnostic(dataset, "Duplicate record identifier: " + id);
    }

    public void addRelationship(String source, String target, String type, DataProvenance provenance) {
        ensureMutable();
        JsonObject edge = new JsonObject();
        edge.addProperty("source", Objects.requireNonNull(source));
        edge.addProperty("target", Objects.requireNonNull(target));
        edge.addProperty("relationship", Objects.requireNonNull(type));
        JsonObject evidence = new JsonObject();
        evidence.addProperty("source", provenance.source());
        evidence.addProperty("confidence", provenance.confidence().name().toLowerCase(Locale.ROOT));
        evidence.addProperty("details", provenance.details());
        edge.add("provenance", evidence);
        relationships.add(edge);
    }

    public void diagnostic(String dataset, String message) {
        ensureMutable();
        diagnostics.computeIfAbsent(dataset, ignored -> new ArrayList<>()).add(message);
    }

    /** Freeze this detached JSON collector before handing it to a background serializer. */
    public QuestDataCollector freeze() {
        frozen = true;
        return this;
    }

    private void ensureMutable() {
        if (frozen) throw new IllegalStateException("Quest data collector is frozen");
    }

    /** Deep detached copy suitable for independent processing. */
    public QuestDataCollector detachedCopy() {
        QuestDataCollector copy = new QuestDataCollector();
        datasets.forEach((name, records) -> {
            NavigableMap<String, JsonObject> cloned = new TreeMap<>();
            records.forEach((id, record) -> cloned.put(id, record.deepCopy()));
            copy.datasets.put(name, cloned);
        });
        relationships.forEach(edge -> copy.relationships.add(edge.deepCopy()));
        diagnostics.forEach((name, messages) -> copy.diagnostics.put(name, new ArrayList<>(messages)));
        return copy;
    }

    public Map<String, JsonElement> datasets() {
        Map<String, JsonElement> copy = new TreeMap<>();
        datasets.forEach((name, records) -> {
            JsonArray array = new JsonArray();
            records.values().forEach(record -> array.add(record.deepCopy()));
            copy.put(name, array);
        });
        return Collections.unmodifiableMap(copy);
    }

    public JsonArray relationships() {
        JsonArray result = new JsonArray();
        relationships.forEach(edge -> result.add(edge.deepCopy()));
        return result;
    }

    public Map<String, List<String>> diagnostics() {
        Map<String, List<String>> copy = new TreeMap<>();
        diagnostics.forEach((key, value) -> copy.put(key, List.copyOf(value)));
        return Collections.unmodifiableMap(copy);
    }

    public void ensureDataset(String dataset) {
        ensureMutable();
        datasets.computeIfAbsent(Objects.requireNonNull(dataset), ignored -> new TreeMap<>());
    }

    public int count(String dataset) {
        return datasets.getOrDefault(dataset, Collections.emptyNavigableMap()).size();
    }

    private static String requiredString(JsonObject object, String field) {
        JsonElement value = object.get(field);
        if (value == null || !value.isJsonPrimitive() || value.getAsString().isBlank())
            throw new IllegalArgumentException("Record requires non-empty " + field);
        return value.getAsString();
    }
}
