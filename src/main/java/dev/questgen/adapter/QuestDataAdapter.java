package dev.questgen.adapter;

import dev.questgen.data.QuestDataCollector;
import net.minecraft.core.RegistryAccess;

/** Optional mod adapter. Implementations must submit normalized detached data only. */
public interface QuestDataAdapter {
    String getModId();
    String getAdapterVersion();
    boolean isAvailable(RegistryAccess registries);
    void extract(RegistryAccess registries, QuestDataCollector collector) throws Exception;
}
