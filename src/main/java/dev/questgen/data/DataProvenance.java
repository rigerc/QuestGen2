package dev.questgen.data;

/** Evidence attached to every extracted or inferred relationship. */
public record DataProvenance(String source, Confidence confidence, String details) {
    public enum Confidence { CONFIRMED, DERIVED, SUGGESTED }
    public DataProvenance {
        source = source == null ? "unknown" : source;
        confidence = confidence == null ? Confidence.CONFIRMED : confidence;
        details = details == null ? "" : details;
    }
}
