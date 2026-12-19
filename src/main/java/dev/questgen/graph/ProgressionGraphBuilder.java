package dev.questgen.graph;

import com.google.gson.*;
import dev.questgen.data.*;
import java.util.*;

/** Builds explicit production and consumption edges from normalized recipe records. */
public final class ProgressionGraphBuilder {
    private ProgressionGraphBuilder() {}

    public static void addRecipeRelationships(QuestDataCollector collector) {
        JsonElement dataset = collector.datasets().get("recipes");
        if (dataset == null || !dataset.isJsonArray()) return;
        for (JsonElement value : dataset.getAsJsonArray()) {
            if (!value.isJsonObject()) continue;
            JsonObject recipe = value.getAsJsonObject();
            String recipeId = string(recipe, "id");
            JsonArray outputs = array(recipe, "outputs");
            JsonArray inputs = array(recipe, "inputs");
            for (JsonElement output : outputs) {
                String item = itemId(output);
                if (item != null) collector.addRelationship(recipeId, item, "PRODUCES",
                    new DataProvenance(recipeId, DataProvenance.Confidence.CONFIRMED, "Recipe output"));
            }
            for (JsonElement input : inputs) {
                if (!input.isJsonObject()) continue;
                JsonObject ingredient = input.getAsJsonObject();
                JsonArray alternatives = array(ingredient, "alternatives");
                for (int i = 0; i < alternatives.size(); i++) {
                    String item = itemId(alternatives.get(i));
                    if (item != null) collector.addRelationship(item, recipeId,
                        i == 0 ? "CONSUMES" : "ALTERNATIVE_INPUT",
                        new DataProvenance(recipeId, DataProvenance.Confidence.CONFIRMED,
                            i == 0 ? "First expanded recipe ingredient alternative" : "Alternative accepted by the same ingredient predicate"));
                }
                Set<String> tags = new TreeSet<>();
                String tag = string(ingredient, "tag");
                if (tag != null) tags.add(tag);
                for (JsonElement tagValue : array(ingredient, "tags"))
                    if (tagValue.isJsonPrimitive()) tags.add(tagValue.getAsString());
                for (String tagId : tags) collector.addRelationship("tag:" + tagId, recipeId, "CONSUMES",
                    new DataProvenance(recipeId, DataProvenance.Confidence.CONFIRMED, "Ingredient tag predicate"));
            }
        }
    }

    private static String itemId(JsonElement value) {
        if (value == null || value.isJsonNull()) return null;
        if (value.isJsonPrimitive()) return value.getAsString();
        if (value.isJsonObject() && value.getAsJsonObject().has("id"))
            return value.getAsJsonObject().get("id").getAsString();
        return null;
    }
    private static String string(JsonObject object, String key) {
        return object.has(key) && object.get(key).isJsonPrimitive() ? object.get(key).getAsString() : null;
    }
    private static JsonArray array(JsonObject object, String key) {
        return object.has(key) && object.get(key).isJsonArray() ? object.getAsJsonArray(key) : new JsonArray();
    }
}
