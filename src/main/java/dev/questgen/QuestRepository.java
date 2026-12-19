package dev.questgen;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.time.Instant;
import java.time.format.DateTimeFormatter;
import java.util.*;
import java.util.concurrent.locks.ReentrantReadWriteLock;
import java.util.stream.Stream;

/**
 * Definition-only repository for the active FTB Quests chapter files.
 * Player progress files are intentionally outside this repository.
 */
public final class QuestRepository {
    private static final long MAX_CHAPTER_BYTES = 8L * 1024 * 1024;
    private static final ReentrantReadWriteLock LOCK = new ReentrantReadWriteLock();
    private final Path instanceRoot;
    private final Path chaptersDirectory;
    private final Path backupDirectory;

    public QuestRepository(Path instanceRoot) {
        this.instanceRoot = instanceRoot.toAbsolutePath().normalize();
        this.chaptersDirectory = this.instanceRoot.resolve("config/ftbquests/quests/chapters").normalize();
        this.backupDirectory = this.instanceRoot.resolve("config/questgen/backups").normalize();
        if (!chaptersDirectory.startsWith(this.instanceRoot) || !backupDirectory.startsWith(this.instanceRoot)) {
            throw new IllegalArgumentException("Repository paths escape the Minecraft instance");
        }
    }

    public record ChapterSummary(String file, String title, String id, int quests, String revision) {}
    public record ChapterDocument(String file, Map<String, Object> data, String revision) {}

    public List<ChapterSummary> listChapters() throws IOException {
        LOCK.readLock().lock();
        try {
            ensureNoSymlinkAncestors(chaptersDirectory);
            if (!Files.isDirectory(chaptersDirectory)) return List.of();
            List<ChapterSummary> summaries = new ArrayList<>();
            try (Stream<Path> files = Files.list(chaptersDirectory)) {
                for (Path file : files.filter(p -> p.getFileName().toString().endsWith(".snbt"))
                        .sorted().toList()) {
                    ensureRegularContainedFile(file);
                    String raw = readLimited(file);
                    Object parsed = SnbtCodec.parse(raw);
                    if (!(parsed instanceof Map<?, ?> map)) continue;
                    String filename = file.getFileName().toString();
                    String title = map.get("title") instanceof String s ? s : filename;
                    String id = scalarString(map.get("id"));
                    int count = map.get("quests") instanceof List<?> quests ? quests.size() : 0;
                    summaries.add(new ChapterSummary(filename, title, id, count, sha256(raw)));
                }
            }
            return List.copyOf(summaries);
        } finally { LOCK.readLock().unlock(); }
    }

    public ChapterDocument readChapter(String fileName) throws IOException {
        Path file = resolveChapter(fileName);
        LOCK.readLock().lock();
        try {
            ensureNoSymlinkAncestors(chaptersDirectory);
            ensureRegularContainedFile(file);
            String raw = readLimited(file);
            Object parsed = SnbtCodec.parse(raw);
            if (!(parsed instanceof Map<?, ?> map)) throw new IOException("Chapter root must be an SNBT compound");
            @SuppressWarnings("unchecked") Map<String, Object> chapter = (Map<String, Object>) map;
            return new ChapterDocument(fileName, deepCopy(chapter), sha256(raw));
        } finally { LOCK.readLock().unlock(); }
    }

    /**
     * Persist a chapter only if its on-disk revision still matches the revision
     * observed by the caller. A timestamped backup is made before replacement.
     */
    public String writeChapter(String fileName, Map<String, Object> chapter, String expectedRevision)
            throws IOException {
        Path target = resolveChapter(fileName);
        LOCK.writeLock().lock();
        try {
            ensureNoSymlinkAncestors(chaptersDirectory);
            Files.createDirectories(chaptersDirectory);
            if (Files.isSymbolicLink(target)) throw new IOException("Chapter file may not be a symbolic link");
            if (Files.exists(target, LinkOption.NOFOLLOW_LINKS) && !Files.isRegularFile(target, LinkOption.NOFOLLOW_LINKS)) {
                throw new IOException("Chapter target is not a regular file");
            }
            String current = Files.exists(target, LinkOption.NOFOLLOW_LINKS) ? sha256(readLimited(target)) : null;
            if (!Objects.equals(current, expectedRevision)) {
                throw new IOException("Questbook changed since it was read; reload before writing");
            }
            validateChapter(chapter);
            String encoded = SnbtCodec.write(chapter) + System.lineSeparator();
            byte[] bytes = encoded.getBytes(StandardCharsets.UTF_8);
            if (bytes.length > MAX_CHAPTER_BYTES) throw new IOException("Chapter exceeds size limit");
            if (Files.exists(target)) createBackup(target);
            Path temporary = Files.createTempFile(chaptersDirectory, ".questgen-", ".tmp");
            try {
                Files.write(temporary, bytes, StandardOpenOption.WRITE, StandardOpenOption.TRUNCATE_EXISTING);
                try {
                    Files.move(temporary, target, StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING);
                } catch (AtomicMoveNotSupportedException ignored) {
                    Files.move(temporary, target, StandardCopyOption.REPLACE_EXISTING);
                }
            } finally { Files.deleteIfExists(temporary); }
            return sha256(encoded);
        } finally { LOCK.writeLock().unlock(); }
    }

    private void validateChapter(Map<String, Object> chapter) throws IOException {
        if (chapter == null) throw new IOException("Chapter cannot be null");
        Object id = chapter.get("id");
        if (!(id instanceof String) && !(id instanceof Number) && !(id instanceof SnbtCodec.TypedNumber)) {
            throw new IOException("Chapter must have an id");
        }
        Object quests = chapter.get("quests");
        if (quests != null && !(quests instanceof List<?>)) throw new IOException("Chapter quests must be a list");
        if (quests instanceof List<?> list) {
            Set<String> ids = new HashSet<>();
            for (Object value : list) {
                if (!(value instanceof Map<?, ?> quest)) throw new IOException("Each quest must be a compound");
                String questId = scalarString(quest.get("id"));
                if (questId == null || !ids.add(questId)) throw new IOException("Quest IDs must be present and unique");
                for (String relation : List.of("dependencies")) {
                    Object refs = quest.get(relation);
                    if (refs instanceof List<?> refsList) {
                        for (Object ref : refsList) {
                            String refId = scalarString(ref);
                            if (refId == null || refId.equals(questId)) throw new IOException("Invalid quest dependency reference");
                        }
                    }
                }
            }
        }
    }

    private void createBackup(Path source) throws IOException {
        ensureNoSymlinkAncestors(backupDirectory);
        Files.createDirectories(backupDirectory);
        if (Files.isSymbolicLink(backupDirectory)) throw new IOException("Backup directory may not be a symbolic link");
        String stamp = DateTimeFormatter.ofPattern("yyyyMMdd-HHmmss-SSS")
            .withZone(java.time.ZoneOffset.UTC).format(Instant.now()) + "-" + UUID.randomUUID().toString().substring(0, 8);
        Path destination = backupDirectory.resolve("chapters-" + stamp);
        Files.createDirectories(destination);
        Path backup = destination.resolve(source.getFileName().toString());
        Files.copy(source, backup, StandardCopyOption.COPY_ATTRIBUTES);
    }

    private Path resolveChapter(String fileName) throws IOException {
        if (fileName == null || !fileName.matches("[A-Za-z0-9_.-]+\\.snbt")
                || fileName.equals(".") || fileName.equals("..")) {
            throw new IOException("Invalid chapter filename");
        }
        Path path = chaptersDirectory.resolve(fileName).normalize();
        if (!path.getParent().equals(chaptersDirectory)) throw new IOException("Chapter path escapes repository");
        return path;
    }

    private void ensureNoSymlinkAncestors(Path path) throws IOException {
        Path current = instanceRoot;
        for (Path part : instanceRoot.relativize(path.normalize())) {
            current = current.resolve(part);
            if (Files.isSymbolicLink(current)) throw new IOException("Repository path contains a symbolic link");
        }
    }

    private void ensureRegularContainedFile(Path path) throws IOException {
        ensureNoSymlinkAncestors(chaptersDirectory);
        if (!path.normalize().startsWith(chaptersDirectory) || Files.isSymbolicLink(path)
                || !Files.isRegularFile(path, LinkOption.NOFOLLOW_LINKS)) {
            throw new IOException("Chapter is not a regular file inside the chapter directory");
        }
    }

    private String readLimited(Path path) throws IOException {
        long size = Files.size(path);
        if (size > MAX_CHAPTER_BYTES) throw new IOException("Chapter exceeds size limit: " + path.getFileName());
        return Files.readString(path, StandardCharsets.UTF_8);
    }

    private static String scalarString(Object value) {
        if (value == null) return null;
        if (value instanceof SnbtCodec.TypedNumber n) return n.value();
        return value.toString();
    }

    private static String sha256(String value) {
        try {
            return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256")
                .digest(value.getBytes(StandardCharsets.UTF_8)));
        } catch (NoSuchAlgorithmException e) { throw new IllegalStateException(e); }
    }

    @SuppressWarnings("unchecked")
    private static Map<String, Object> deepCopy(Map<String, Object> source) {
        Map<String, Object> copy = new LinkedHashMap<>();
        source.forEach((key, value) -> copy.put(key, deepCopyValue(value)));
        return copy;
    }
    private static Object deepCopyValue(Object value) {
        if (value instanceof Map<?, ?> map) {
            Map<String, Object> copy = new LinkedHashMap<>();
            map.forEach((k, v) -> copy.put(String.valueOf(k), deepCopyValue(v)));
            return copy;
        }
        if (value instanceof List<?> list) {
            List<Object> copy = new ArrayList<>(list.size());
            for (Object element : list) copy.add(deepCopyValue(element));
            return copy;
        }
        if (value instanceof SnbtCodec.TypedArray array) {
            return new SnbtCodec.TypedArray(array.kind(),
                array.values().stream().map(QuestRepository::deepCopyValue).toList());
        }
        return value;
    }
}
