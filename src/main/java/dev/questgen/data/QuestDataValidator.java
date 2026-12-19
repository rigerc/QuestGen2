package dev.questgen.data;

import com.google.gson.*;
import java.util.*;

/** Validates normalized records without treating unavailable data as absent. */
public final class QuestDataValidator {
    private QuestDataValidator() {}

    public record Report(int records, int relationships, List<String> errors, List<String> warnings) {
        public boolean valid() { return errors.isEmpty(); }
    }

    public static Report validate(QuestDataCollector collector) {
        List<String> errors = new ArrayList<>(), warnings = new ArrayList<>();
        Set<String> ids = new HashSet<>();
        Set<String> allRecordIds = new HashSet<>();
        int count = 0;
        for (Map.Entry<String, JsonElement> dataset : collector.datasets().entrySet()) {
            if (!dataset.getValue().isJsonArray()) {
                errors.add(dataset.getKey() + ": dataset is not an array");
                continue;
            }
            for (JsonElement value : dataset.getValue().getAsJsonArray()) {
                count++;
                if (!value.isJsonObject() || !value.getAsJsonObject().has("id")) {
                    errors.add(dataset.getKey() + ": record without id");
                    continue;
                }
                String id = value.getAsJsonObject().get("id").getAsString();
                if (!ids.add(dataset.getKey() + ":" + id))
                    errors.add(dataset.getKey() + ": duplicate id " + id);
                allRecordIds.add(id);
            }
        }
        JsonArray edges = collector.relationships();
        Set<String> edgeKeys = new HashSet<>();
        for (JsonElement value : edges) {
            JsonObject edge = value.getAsJsonObject();
            String source = edge.get("source").getAsString();
            String target = edge.get("target").getAsString();
            String type = edge.get("relationship").getAsString();
            if (source.equals(target)) warnings.add("Self relationship: " + source + " (" + type + ")");
            if (!allRecordIds.contains(source)) warnings.add("Relationship source is unresolved: " + source);
            if (!allRecordIds.contains(target)) warnings.add("Relationship target is unresolved: " + target);
            String key = source + "|" + type + "|" + target;
            if (!edgeKeys.add(key)) warnings.add("Duplicate relationship: " + key);
        }
        collector.diagnostics().forEach((dataset, messages) ->
            messages.forEach(message -> warnings.add(dataset + ": " + message)));
        return new Report(count, edges.size(), List.copyOf(errors), List.copyOf(warnings));
    }
}
