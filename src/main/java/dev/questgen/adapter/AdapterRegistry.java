package dev.questgen.adapter;

import dev.questgen.data.QuestDataCollector;
import net.minecraft.core.RegistryAccess;
import java.util.*;

/** Isolates optional adapter failures so one integration cannot abort a snapshot. */
public final class AdapterRegistry {
    private final List<QuestDataAdapter> adapters = new ArrayList<>();

    public void register(QuestDataAdapter adapter) {
        Objects.requireNonNull(adapter);
        if (adapters.stream().anyMatch(a -> a.getModId().equals(adapter.getModId())))
            throw new IllegalArgumentException("Duplicate QuestGen adapter for " + adapter.getModId());
        adapters.add(adapter);
    }

    public void extractAvailable(RegistryAccess registries, QuestDataCollector collector) {
        List<QuestDataAdapter> ordered = new ArrayList<>(adapters);
        ordered.sort(Comparator.comparing(AdapterRegistry::safeModId));
        for (QuestDataAdapter adapter : ordered) {
            String modId = safeModId(adapter);
            try {
                if (!adapter.isAvailable(registries)) {
                    collector.diagnostic("adapters", modId + ": unavailable");
                    continue;
                }
                adapter.extract(registries, collector);
            } catch (Exception | LinkageError exception) {
                collector.diagnostic("adapters", modId + ": extraction failed: " + exception.getMessage());
            }
        }
    }

    public List<String> versions() {
        return adapters.stream().sorted(Comparator.comparing(AdapterRegistry::safeModId))
            .map(a -> safeModId(a) + "@" + safeVersion(a)).toList();
    }

    private static String safeModId(QuestDataAdapter adapter) {
        try { return adapter.getModId(); }
        catch (LinkageError error) { return "unavailable-adapter"; }
    }

    private static String safeVersion(QuestDataAdapter adapter) {
        try { return adapter.getAdapterVersion(); }
        catch (LinkageError error) { return "unavailable"; }
    }
}
