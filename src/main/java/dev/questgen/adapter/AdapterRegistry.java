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
        adapters.sort(Comparator.comparing(QuestDataAdapter::getModId));
        for (QuestDataAdapter adapter : adapters) {
            try {
                if (!adapter.isAvailable(registries)) {
                    collector.diagnostic("adapters", adapter.getModId() + ": unavailable");
                    continue;
                }
                adapter.extract(registries, collector);
            } catch (Exception exception) {
                collector.diagnostic("adapters", adapter.getModId() + ": extraction failed: " + exception.getMessage());
            }
        }
    }

    public List<String> versions() {
        return adapters.stream().sorted(Comparator.comparing(QuestDataAdapter::getModId))
            .map(a -> a.getModId() + "@" + a.getAdapterVersion()).toList();
    }
}
