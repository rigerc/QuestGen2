package dev.questgen.graph;

import com.google.gson.*;
import java.util.*;

/** Detects recipe cycles and reports items without a known recipe output. */
public final class GraphValidator {
    private GraphValidator() {}

    public record Report(List<List<String>> cycles, List<String> itemsWithoutRecipeOutput, boolean analysisTruncated) {
        public Report {
            cycles = cycles.stream().map(List::copyOf).toList();
            itemsWithoutRecipeOutput = List.copyOf(itemsWithoutRecipeOutput);
        }
    }

    public static Report validate(Map<String, JsonElement> datasets) {
        Map<String, Set<String>> graph = new TreeMap<>();
        Set<String> allItems = ids(datasets.get("items"));
        Set<String> produced = new TreeSet<>();
        JsonElement recipes = datasets.get("recipes");
        if (recipes != null && recipes.isJsonArray()) {
            for (JsonElement element : recipes.getAsJsonArray()) {
                if (!element.isJsonObject()) continue;
                JsonObject recipe = element.getAsJsonObject();
                JsonArray outputs = array(recipe, "outputs");
                JsonArray inputs = array(recipe, "inputs");
                for (JsonElement output : outputs) {
                    String target = itemId(output);
                    if (target == null) continue;
                    produced.add(target);
                    for (JsonElement input : inputs) {
                        if (!input.isJsonObject()) continue;
                        for (JsonElement alternative : array(input.getAsJsonObject(), "alternatives")) {
                            String source = itemId(alternative);
                            if (source != null) graph.computeIfAbsent(source, ignored -> new TreeSet<>()).add(target);
                        }
                    }
                }
            }
        }
        boolean[] truncated = {false};
        List<List<String>> cycles = findCycles(graph, truncated);
        Set<String> unproduced = new TreeSet<>(allItems);
        unproduced.removeAll(produced);
        return new Report(cycles, new ArrayList<>(unproduced), truncated[0]);
    }

    private static List<List<String>> findCycles(Map<String, Set<String>> graph, boolean[] truncated) {
        Set<String> visited = new HashSet<>(), active = new HashSet<>();
        Deque<String> path = new ArrayDeque<>();
        Set<String> unique = new TreeSet<>();
        List<List<String>> cycles = new ArrayList<>();
        for (String node : graph.keySet()) visit(node, graph, visited, active, path, unique, cycles, truncated);
        return cycles;
    }

    private static void visit(String node, Map<String, Set<String>> graph, Set<String> visited,
            Set<String> active, Deque<String> path, Set<String> unique, List<List<String>> cycles,
            boolean[] truncated) {
        if (active.contains(node)) {
            List<String> cycle = new ArrayList<>();
            boolean capture = false;
            for (String item : path) {
                if (item.equals(node)) capture = true;
                if (capture) cycle.add(item);
            }
            cycle.add(node);
            String key = String.join("->", new TreeSet<>(cycle));
            if (unique.add(key)) cycles.add(cycle);
            return;
        }
        if (path.size() >= 512) { truncated[0] = true; return; }
        if (!visited.add(node)) return;
        active.add(node);
        path.addLast(node);
        for (String next : graph.getOrDefault(node, Set.of()))
            visit(next, graph, visited, active, path, unique, cycles, truncated);
        path.removeLast();
        active.remove(node);
    }

    private static Set<String> ids(JsonElement dataset) {
        Set<String> result = new TreeSet<>();
        if (dataset != null && dataset.isJsonArray()) for (JsonElement element : dataset.getAsJsonArray())
            if (element.isJsonObject() && element.getAsJsonObject().has("id"))
                result.add(element.getAsJsonObject().get("id").getAsString());
        return result;
    }
    private static String itemId(JsonElement value) {
        if (value == null || value.isJsonNull()) return null;
        if (value.isJsonPrimitive()) return value.getAsString();
        if (value.isJsonObject() && value.getAsJsonObject().has("id"))
            return value.getAsJsonObject().get("id").getAsString();
        return null;
    }
    private static JsonArray array(JsonObject object, String key) {
        return object.has(key) && object.get(key).isJsonArray() ? object.getAsJsonArray(key) : new JsonArray();
    }
}
