package dev.questgen;

import com.google.gson.*;
import com.google.gson.stream.JsonReader;
import com.google.gson.stream.JsonToken;
import com.sun.net.httpserver.*;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.server.MinecraftServer;
import net.neoforged.neoforge.event.server.ServerStartedEvent;
import net.neoforged.neoforge.event.server.ServerStoppingEvent;

import java.io.IOException;
import java.io.InputStreamReader;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.nio.file.attribute.PosixFilePermission;
import java.security.*;
import java.time.Duration;
import java.util.Base64;
import java.util.Set;
import java.util.List;
import java.util.Map;
import java.util.HexFormat;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicReference;

/** Localhost-only, stateless MCP Streamable HTTP endpoint. */
public final class McpServer {
    private static final Gson JSON = new GsonBuilder().disableHtmlEscaping().create();
    private static final String VERSION = "2025-03-26";
    private static final AtomicReference<HttpServer> INSTANCE = new AtomicReference<>();
    private static volatile MinecraftServer server;
    private static volatile String token;

    private McpServer() {}

    public static void onServerStarted(ServerStartedEvent event) {
        try { start(event.getServer()); }
        catch (IOException e) {
            System.getLogger(McpServer.class.getName()).log(System.Logger.Level.ERROR,
                "QuestGen MCP failed to start: " + e.getMessage());
        }
    }

    public static void onServerStopping(ServerStoppingEvent event) { stop(); }

    private static synchronized void start(MinecraftServer minecraft) throws IOException {
        if (INSTANCE.get() != null) return;
        Path dir = minecraft.getServerDirectory().resolve("config").resolve("questgen");
        Files.createDirectories(dir);
        Path file = dir.resolve("mcp.json");
        JsonObject cfg = Files.exists(file) ? JSON.fromJson(Files.readString(file), JsonObject.class) : new JsonObject();
        if (cfg == null) cfg = new JsonObject();
        if (cfg.has("enabled") && !cfg.get("enabled").getAsBoolean()) return;
        int port = cfg.has("port") ? cfg.get("port").getAsInt() : 8765;
        if (port < 1 || port > 65535) throw new IOException("Invalid MCP port");
        String secret = cfg.has("token") ? cfg.get("token").getAsString() : "";
        if (secret.isBlank()) {
            byte[] bytes = new byte[32];
            new SecureRandom().nextBytes(bytes);
            secret = Base64.getUrlEncoder().withoutPadding().encodeToString(bytes);
            cfg.addProperty("enabled", true);
            cfg.addProperty("port", port);
            cfg.addProperty("token", secret);
            Path tmp = file.resolveSibling("mcp.json.tmp");
            Files.writeString(tmp, JSON.toJson(cfg) + System.lineSeparator(), StandardCharsets.UTF_8);
            try { Files.move(tmp, file, StandardCopyOption.ATOMIC_MOVE); }
            catch (AtomicMoveNotSupportedException e) {
                Files.move(tmp, file, StandardCopyOption.REPLACE_EXISTING);
            }
            try { Files.setPosixFilePermissions(file, Set.of(PosixFilePermission.OWNER_READ, PosixFilePermission.OWNER_WRITE)); }
            catch (UnsupportedOperationException ignored) { /* Native ACLs on non-POSIX filesystems. */ }
        }
        HttpServer http = HttpServer.create(new InetSocketAddress(InetAddress.getByName("127.0.0.1"), port), 0);
        http.createContext("/mcp", McpServer::handle);
        http.setExecutor(Executors.newCachedThreadPool(r -> {
            Thread t = new Thread(r, "QuestGen-MCP"); t.setDaemon(true); return t;
        }));
        server = minecraft;
        token = secret;
        INSTANCE.set(http);
        http.start();
        System.getLogger(McpServer.class.getName()).log(System.Logger.Level.INFO,
            "QuestGen MCP listening at http://127.0.0.1:" + port + "/mcp; token: " + file);
    }

    private static synchronized void stop() {
        HttpServer http = INSTANCE.getAndSet(null);
        server = null; token = null;
        if (http != null) http.stop(1);
    }

    private static void handle(HttpExchange x) throws IOException {
        try {
            if (!"POST".equals(x.getRequestMethod())) {
                x.getResponseHeaders().set("Allow", "POST"); x.sendResponseHeaders(405, -1); return;
            }
            if (x.getRequestHeaders().getFirst("Origin") != null) {
                x.sendResponseHeaders(403, -1); return;
            }
            if (!"application/json".equalsIgnoreCase(x.getRequestHeaders().getFirst("Content-Type"))) {
                x.sendResponseHeaders(415, -1); return;
            }
            String auth = x.getRequestHeaders().getFirst("Authorization");
            if (token == null || auth == null || !MessageDigest.isEqual(
                    ("Bearer " + token).getBytes(StandardCharsets.UTF_8), auth.getBytes(StandardCharsets.UTF_8))) {
                x.getResponseHeaders().set("WWW-Authenticate", "Bearer");
                x.sendResponseHeaders(401, -1); return;
            }
            byte[] raw = x.getRequestBody().readNBytes(1_048_577);
            if (raw.length > 1_048_576) { x.sendResponseHeaders(413, -1); return; }
            JsonObject req = JSON.fromJson(new String(raw, StandardCharsets.UTF_8), JsonObject.class);
            if (req == null || !req.has("method")) { error(x, null, -32600, "Invalid Request"); return; }
            JsonElement id = req.get("id");
            String method = req.get("method").getAsString();
            if (id == null || id.isJsonNull()) { x.sendResponseHeaders(202, -1); return; }
            JsonObject params = req.has("params") && req.get("params").isJsonObject()
                ? req.getAsJsonObject("params") : new JsonObject();
            JsonObject result;
            try {
                result = switch (method) {
                    case "initialize" -> initialize();
                    case "ping" -> new JsonObject();
                    case "tools/list" -> listTools();
                    case "tools/call" -> callTool(params);
                    default -> throw new McpError(-32601, "Method not found");
                };
            } catch (McpError e) { error(x, id, e.code, e.getMessage()); return; }
            JsonObject response = new JsonObject();
            response.addProperty("jsonrpc", "2.0"); response.add("id", id); response.add("result", result);
            send(x, response);
        } catch (Exception e) {
            error(x, null, -32603, "Internal error");
        } finally { x.close(); }
    }

    private static JsonObject initialize() {
        JsonObject r = new JsonObject(); r.addProperty("protocolVersion", VERSION);
        JsonObject caps = new JsonObject(); caps.add("tools", new JsonObject()); r.add("capabilities", caps);
        JsonObject info = new JsonObject(); info.addProperty("name", "questgen2-neoforge");
        info.addProperty("version", "0.1.0"); r.add("serverInfo", info); return r;
    }

    private static JsonObject listTools() {
        JsonArray tools = new JsonArray();
        tools.add(tool("questgen_status", "Get Minecraft and QuestGen server status.", schema(false)));
        JsonObject input = schema(false), props = new JsonObject();
        JsonObject q = new JsonObject(); q.addProperty("type", "string"); props.add("query", q);
        JsonObject l = new JsonObject(); l.addProperty("type", "integer");
        l.addProperty("minimum", 1); l.addProperty("maximum", 200); props.add("limit", l);
        input.add("properties", props);
        tools.add(tool("registry_search_items", "Search registered items by id or display name.", input));
        tools.add(tool("questbook_list_chapters", "List active FTB Quests chapter definitions.", schema(false)));
        JsonObject getSchema = schema(false);
        JsonObject getProperties = new JsonObject();
        JsonObject fileName = new JsonObject(); fileName.addProperty("type", "string");
        fileName.addProperty("description", "Chapter filename, ending in .snbt.");
        getProperties.add("file", fileName); getSchema.add("properties", getProperties);
        JsonArray required = new JsonArray(); required.add("file"); getSchema.add("required", required);
        tools.add(tool("questbook_get_chapter", "Read one chapter definition as lossless SNBT.", getSchema));

        JsonObject listQuestSchema = schema(false);
        JsonObject listQuestProps = new JsonObject();
        JsonObject chapterFilter = new JsonObject(); chapterFilter.addProperty("type", "string");
        chapterFilter.addProperty("description", "Optional chapter filename filter.");
        listQuestProps.add("chapter_file", chapterFilter);
        JsonObject questLimit = new JsonObject(); questLimit.addProperty("type", "integer");
        questLimit.addProperty("minimum", 1); questLimit.addProperty("maximum", 500);
        listQuestProps.add("limit", questLimit); listQuestSchema.add("properties", listQuestProps);
        tools.add(tool("questbook_list_quests", "List quest summaries across chapters, optionally filtered by chapter.", listQuestSchema));

        JsonObject getQuestSchema = schema(false), getQuestProps = new JsonObject();
        JsonObject questId = new JsonObject(); questId.addProperty("type", "string");
        getQuestProps.add("quest_id", questId); getQuestSchema.add("properties", getQuestProps);
        JsonArray getQuestRequired = new JsonArray(); getQuestRequired.add("quest_id");
        getQuestSchema.add("required", getQuestRequired);
        tools.add(tool("questbook_get_quest", "Get a quest by ID, including tasks, rewards, dependencies and raw definition fields.", getQuestSchema));

        JsonObject searchSchema = schema(false), searchProps = new JsonObject();
        JsonObject searchQuery = new JsonObject(); searchQuery.addProperty("type", "string");
        searchProps.add("query", searchQuery);
        JsonObject searchLimit = new JsonObject(); searchLimit.addProperty("type", "integer");
        searchLimit.addProperty("minimum", 1); searchLimit.addProperty("maximum", 200);
        searchProps.add("limit", searchLimit); searchSchema.add("properties", searchProps);
        JsonArray searchRequired = new JsonArray(); searchRequired.add("query"); searchSchema.add("required", searchRequired);
        tools.add(tool("questbook_search", "Search quest titles, descriptions, IDs, task and reward data.", searchSchema));


        JsonObject itemSchema = schema(false), itemProps = new JsonObject();
        JsonObject itemId = new JsonObject(); itemId.addProperty("type", "string");
        itemProps.add("item_id", itemId); itemSchema.add("properties", itemProps);
        JsonArray itemRequired = new JsonArray(); itemRequired.add("item_id"); itemSchema.add("required", itemRequired);
        tools.add(tool("registry_get_item", "Get item metadata, stack size, durability, and registry tags.", itemSchema));

        JsonObject entityListSchema = schema(false), entityListProps = new JsonObject();
        JsonObject entityQuery = new JsonObject(); entityQuery.addProperty("type", "string");
        entityListProps.add("query", entityQuery);
        JsonObject entityLimit = new JsonObject(); entityLimit.addProperty("type", "integer");
        entityLimit.addProperty("minimum", 1); entityLimit.addProperty("maximum", 500);
        entityListProps.add("limit", entityLimit); entityListSchema.add("properties", entityListProps);
        tools.add(tool("registry_list_entities", "List registered living entity types with base health, attack damage, armor, dimensions, and tags.", entityListSchema));

        JsonObject entityGetSchema = schema(false), entityGetProps = new JsonObject();
        JsonObject entityId = new JsonObject(); entityId.addProperty("type", "string");
        entityGetProps.add("entity_id", entityId); entityGetSchema.add("properties", entityGetProps);
        JsonArray entityRequired = new JsonArray(); entityRequired.add("entity_id"); entityGetSchema.add("required", entityRequired);
        tools.add(tool("registry_get_entity", "Get detailed base attributes and registry metadata for one living entity type.", entityGetSchema));

        JsonObject biomeSchema = schema(false), biomeProps = new JsonObject();
        JsonObject biomeQuery = new JsonObject(); biomeQuery.addProperty("type", "string");
        biomeProps.add("query", biomeQuery); biomeSchema.add("properties", biomeProps);
        tools.add(tool("world_list_biomes", "List biome registry entries with temperature, precipitation, and tags.", biomeSchema));
        tools.add(tool("world_list_dimensions", "List loaded server dimensions with dimension properties and possible biomes.", schema(false)));

        JsonObject createQuestSchema = schema(false), createQuestProps = new JsonObject();
        JsonObject chapterFileArg = new JsonObject(); chapterFileArg.addProperty("type", "string");
        JsonObject questSnbtArg = new JsonObject(); questSnbtArg.addProperty("type", "string");
        JsonObject revisionArg = new JsonObject(); revisionArg.addProperty("type", "string");
        createQuestProps.add("file", chapterFileArg); createQuestProps.add("quest_snbt", questSnbtArg); createQuestProps.add("expected_revision", revisionArg);
        createQuestSchema.add("properties", createQuestProps); JsonArray createRequired = new JsonArray();
        createRequired.add("file"); createRequired.add("quest_snbt"); createRequired.add("expected_revision"); createQuestSchema.add("required", createRequired);
        tools.add(tool("questbook_create_quest", "Append a complete quest SNBT compound to a chapter using revision-checked backup persistence.", createQuestSchema));
        JsonObject updateQuestSchema = schema(false), updateQuestProps = new JsonObject();
        updateQuestProps.add("file", chapterFileArg); JsonObject updateIdArg = new JsonObject(); updateIdArg.addProperty("type", "string"); updateQuestProps.add("quest_id", updateIdArg);
        JsonObject updateSnbtArg = new JsonObject(); updateSnbtArg.addProperty("type", "string");
        updateQuestProps.add("quest_snbt", updateSnbtArg); updateQuestProps.add("expected_revision", revisionArg); updateQuestSchema.add("properties", updateQuestProps);
        JsonArray updateRequired = new JsonArray(); updateRequired.add("file"); updateRequired.add("quest_id"); updateRequired.add("quest_snbt"); updateRequired.add("expected_revision"); updateQuestSchema.add("required", updateRequired);
        tools.add(tool("questbook_update_quest", "Replace a quest definition while preserving its ID and all other chapter content.", updateQuestSchema));
        JsonObject deleteQuestSchema = schema(false), deleteQuestProps = new JsonObject();
        deleteQuestProps.add("file", chapterFileArg); JsonObject deleteIdArg = new JsonObject(); deleteIdArg.addProperty("type", "string");
        deleteQuestProps.add("quest_id", deleteIdArg); deleteQuestProps.add("expected_revision", revisionArg); deleteQuestSchema.add("properties", deleteQuestProps);
        JsonArray deleteRequired = new JsonArray(); deleteRequired.add("file"); deleteRequired.add("quest_id"); deleteRequired.add("expected_revision"); deleteQuestSchema.add("required", deleteRequired);
        tools.add(tool("questbook_delete_quest", "Delete a quest by ID after revision checking; refuses deletion while other quests depend on it.", deleteQuestSchema));

        tools.add(tool("export_registry_snapshot", "Queue a complete live registry export and normalized snapshot publication.", schema(false)));
        tools.add(tool("get_export_manifest", "Get the latest immutable registry snapshot manifest and dataset coverage.", schema(false)));
        tools.add(tool("get_export_status", "Get the latest registry snapshot identifier, completeness and validation status.", schema(false)));
        JsonObject pageSchema = schema(false), pageProps = new JsonObject();
        JsonObject datasetArg = new JsonObject(); datasetArg.addProperty("type", "string");
        pageProps.add("dataset", datasetArg);
        JsonObject snapshotArg = new JsonObject(); snapshotArg.addProperty("type", "string");
        pageProps.add("snapshot_id", snapshotArg);
        JsonObject cursorArg = new JsonObject(); cursorArg.addProperty("type", "string");
        pageProps.add("cursor", cursorArg);
        JsonObject pageSizeArg = new JsonObject(); pageSizeArg.addProperty("type", "integer");
        pageSizeArg.addProperty("minimum", 1); pageSizeArg.addProperty("maximum", 200);
        pageProps.add("page_size", pageSizeArg); pageSchema.add("properties", pageProps);
        JsonArray pageRequired = new JsonArray(); pageRequired.add("dataset"); pageSchema.add("required", pageRequired);
        tools.add(tool("get_export_page", "Read a dataset page from one immutable snapshot using a snapshot-bound cursor.", pageSchema));

        JsonObject contextSchema = schema(false), contextProps = new JsonObject();
        JsonObject profileArg = new JsonObject(); profileArg.addProperty("type", "string");
        JsonArray profiles = new JsonArray();
        for (String profile : List.of("exploration", "combat", "technology", "resource_gathering", "magic", "automation", "complete"))
            profiles.add(profile);
        profileArg.add("enum", profiles); contextProps.add("profile", profileArg);
        JsonObject contextPageSizeArg = new JsonObject(); contextPageSizeArg.addProperty("type", "integer");
        contextPageSizeArg.addProperty("minimum", 1); contextPageSizeArg.addProperty("maximum", 100);
        contextProps.add("page_size", contextPageSizeArg); contextSchema.add("properties", contextProps);
        tools.add(tool("export_quest_context", "Assemble a focused, coverage-aware quest-design context from the latest snapshot.", contextSchema));
        JsonObject result = new JsonObject(); result.add("tools", tools); return result;
    }

    private static JsonObject schema(boolean required) {
        JsonObject s = new JsonObject(); s.addProperty("type", "object");
        s.add("properties", new JsonObject()); return s;
    }

    private static JsonObject tool(String name, String description, JsonObject schema) {
        JsonObject t = new JsonObject(); t.addProperty("name", name);
        t.addProperty("description", description); t.add("inputSchema", schema); return t;
    }

    private static JsonObject callTool(JsonObject params) throws McpError {
        if (!params.has("name")) throw new McpError(-32602, "Missing tool name");
        String name = params.get("name").getAsString();
        JsonObject args = params.has("arguments") && params.get("arguments").isJsonObject()
            ? params.getAsJsonObject("arguments") : new JsonObject();
        JsonObject data;
        if ("questgen_status".equals(name)) {
            data = onServerThread(s -> {
                JsonObject d = new JsonObject(); d.addProperty("minecraft_version", "1.21.1");
                d.addProperty("loader", "neoforge"); d.addProperty("server_running", true);
                d.addProperty("online_players", s.getPlayerList().getPlayerCount());
                d.addProperty("max_players", s.getMaxPlayers());
                d.addProperty("registered_items", BuiltInRegistries.ITEM.size()); return d;
            });
        } else if ("registry_search_items".equals(name)) {
            String query = args.has("query") ? args.get("query").getAsString().toLowerCase() : "";
            int limit = args.has("limit") ? args.get("limit").getAsInt() : 50;
            if (limit < 1 || limit > 200) throw new McpError(-32602, "limit must be between 1 and 200");
            data = onServerThread(s -> {
                JsonArray items = new JsonArray();
                for (var entry : BuiltInRegistries.ITEM.entrySet()) {
                    String id = entry.getKey().location().toString();
                    String display = entry.getValue().getDescription().getString();
                    if (id.toLowerCase().contains(query) || display.toLowerCase().contains(query)) {
                        JsonObject item = new JsonObject(); item.addProperty("id", id);
                        item.addProperty("name", display); items.add(item);
                        if (items.size() >= limit) break;
                    }
                }
                JsonObject d = new JsonObject(); d.add("items", items);
                d.addProperty("returned", items.size()); return d;
            });
        } else if ("questbook_list_chapters".equals(name)) {
            try {
                QuestRepository repository = new QuestRepository(server.getServerDirectory());
                data = new JsonObject();
                JsonArray chapters = new JsonArray();
                for (QuestRepository.ChapterSummary chapter : repository.listChapters()) {
                    JsonObject entry = new JsonObject();
                    entry.addProperty("file", chapter.file());
                    entry.addProperty("title", chapter.title());
                    if (chapter.id() != null) entry.addProperty("id", chapter.id());
                    entry.addProperty("quest_count", chapter.quests());
                    entry.addProperty("revision", chapter.revision());
                    chapters.add(entry);
                }
                data.add("chapters", chapters);
                data.addProperty("count", chapters.size());
            } catch (java.io.IOException e) {
                throw new McpError(-32010, "Could not read quest definitions: " + e.getMessage());
            }
        } else if ("questbook_get_chapter".equals(name)) {
            if (!args.has("file")) throw new McpError(-32602, "Missing file argument");
            try {
                QuestRepository repository = new QuestRepository(server.getServerDirectory());
                QuestRepository.ChapterDocument chapter = repository.readChapter(args.get("file").getAsString());
                data = new JsonObject();
                data.addProperty("file", chapter.file());
                data.addProperty("revision", chapter.revision());
                data.addProperty("snbt", SnbtCodec.write(chapter.data()));
            } catch (java.io.IOException | IllegalArgumentException e) {
                throw new McpError(-32010, "Could not read chapter: " + e.getMessage());
            }
        } else if ("questbook_list_quests".equals(name) || "questbook_get_quest".equals(name)
                || "questbook_search".equals(name)) {
            try {
                QuestRepository repository = new QuestRepository(server.getServerDirectory());
                List<QuestRepository.ChapterDocument> chapters = new java.util.ArrayList<>();
                if ("questbook_list_quests".equals(name) && args.has("chapter_file")) {
                    chapters.add(repository.readChapter(args.get("chapter_file").getAsString()));
                } else {
                    for (QuestRepository.ChapterSummary summary : repository.listChapters()) {
                        chapters.add(repository.readChapter(summary.file()));
                    }
                }
                data = new JsonObject();
                JsonArray results = new JsonArray();
                String requestedId = args.has("quest_id") ? args.get("quest_id").getAsString() : "";
                String query = args.has("query") ? args.get("query").getAsString().toLowerCase(java.util.Locale.ROOT) : "";
                int limit = args.has("limit") ? args.get("limit").getAsInt()
                    : ("questbook_search".equals(name) ? 50 : 200);
                int max = "questbook_search".equals(name) ? 200 : 500;
                if (limit < 1 || limit > max) throw new McpError(-32602, "limit is outside the allowed range");
                boolean found = false;
                for (QuestRepository.ChapterDocument chapter : chapters) {
                    Object rawQuests = chapter.data().get("quests");
                    if (!(rawQuests instanceof List<?> questList)) continue;
                    String chapterTitle = chapter.data().get("title") instanceof String s ? s : chapter.file();
                    for (Object rawQuest : questList) {
                        if (!(rawQuest instanceof Map<?, ?> quest)) continue;
                        String id = scalar(quest.get("id"));
                        String title = scalar(quest.get("title"));
                        String description = scalar(quest.get("description"));
                        if ("questbook_get_quest".equals(name) && !requestedId.equals(id)) continue;
                        if ("questbook_search".equals(name)) {
                            String haystack = (id + " " + title + " " + description + " " + JSON.toJson(quest))
                                .toLowerCase(java.util.Locale.ROOT);
                            if (!haystack.contains(query)) continue;
                        }
                        if ("questbook_get_quest".equals(name)) {
                            JsonObject item = new JsonObject();
                            item.addProperty("chapter_file", chapter.file());
                            item.addProperty("chapter_title", chapterTitle);
                            item.add("quest", toJson(quest));
                            data.add("result", item);
                            found = true; break;
                        }
                        JsonObject item = new JsonObject();
                        item.addProperty("id", id == null ? "" : id);
                        if (title != null) item.addProperty("title", title);
                        if (description != null) item.addProperty("description", description);
                        item.addProperty("chapter_file", chapter.file());
                        item.addProperty("chapter_title", chapterTitle);
                        item.addProperty("task_count", quest.get("tasks") instanceof List<?> tasks ? tasks.size() : 0);
                        item.addProperty("reward_count", quest.get("rewards") instanceof List<?> rewards ? rewards.size() : 0);
                        item.add("dependencies", toJson(quest.get("dependencies")));
                        results.add(item);
                        if (results.size() >= limit) break;
                    }
                    if (found || results.size() >= limit) break;
                }
                if ("questbook_get_quest".equals(name)) {
                    if (!found) throw new McpError(-32004, "Quest not found: " + requestedId);
                } else {
                    data.add("results", results);
                    data.addProperty("returned", results.size());
                    data.addProperty("limit", limit);
                }
            } catch (McpError e) { throw e; }
            catch (java.io.IOException | IllegalArgumentException e) {
                throw new McpError(-32010, "Could not query quest definitions: " + e.getMessage());
            }

        } else if ("questbook_create_quest".equals(name) || "questbook_update_quest".equals(name)
                || "questbook_delete_quest".equals(name)) {
            String file = args.has("file") ? args.get("file").getAsString() : "";
            String expected = args.has("expected_revision") ? args.get("expected_revision").getAsString() : "";
            if (file.isBlank() || expected.isBlank()) throw new McpError(-32602, "file and expected_revision are required");
            try {
                QuestRepository repository = new QuestRepository(server.getServerDirectory());
                QuestRepository.ChapterDocument chapter = repository.readChapter(file);
                if (!expected.equals(chapter.revision())) throw new McpError(-32009, "Chapter revision mismatch; reload before writing");
                Object raw = chapter.data().get("quests");
                List<Object> quests = raw instanceof List<?> list ? new java.util.ArrayList<>(list) : new java.util.ArrayList<>();
                String questId = args.has("quest_id") ? args.get("quest_id").getAsString() : "";
                if ("questbook_create_quest".equals(name)) {
                    Object parsed = SnbtCodec.parse(args.get("quest_snbt").getAsString());
                    if (!(parsed instanceof java.util.Map<?, ?> map)) throw new McpError(-32602, "quest_snbt must be one SNBT compound");
                    @SuppressWarnings("unchecked") java.util.Map<String,Object> quest = (java.util.Map<String,Object>) map;
                    String newId = scalar(quest.get("id"));
                    if (newId == null || newId.isBlank()) throw new McpError(-32602, "Quest compound must include id");
                    for (QuestRepository.ChapterSummary summary : repository.listChapters()) {
                        QuestRepository.ChapterDocument other = repository.readChapter(summary.file());
                        Object otherRaw = other.data().get("quests");
                        if (otherRaw instanceof List<?> otherQuests) for (Object item : otherQuests)
                            if (item instanceof java.util.Map<?, ?> existing && newId.equals(scalar(existing.get("id"))))
                                throw new McpError(-32009, "Quest ID already exists: " + newId);
                    }
                    quests.add(quest); questId = newId;
                } else if ("questbook_update_quest".equals(name)) {
                    Object parsed = SnbtCodec.parse(args.get("quest_snbt").getAsString());
                    if (!(parsed instanceof java.util.Map<?, ?> map)) throw new McpError(-32602, "quest_snbt must be one SNBT compound");
                    if (questId.isBlank() || !questId.equals(scalar(map.get("id")))) throw new McpError(-32602, "Replacement quest must preserve quest_id");
                    boolean replaced = false;
                    for (int i=0;i<quests.size();i++) if (quests.get(i) instanceof java.util.Map<?, ?> existing && questId.equals(scalar(existing.get("id")))) {
                        @SuppressWarnings("unchecked") java.util.Map<String,Object> replacement = (java.util.Map<String,Object>) map;
                        quests.set(i, replacement); replaced = true; break;
                    }
                    if (!replaced) throw new McpError(-32004, "Quest not found: " + questId);
                } else {
                    if (questId.isBlank()) throw new McpError(-32602, "quest_id is required");
                    final String deletingQuestId = questId;
                    boolean dependedOn = false;
                    for (QuestRepository.ChapterSummary summary : repository.listChapters()) {
                        QuestRepository.ChapterDocument other = repository.readChapter(summary.file());
                        Object otherRaw = other.data().get("quests");
                        if (otherRaw instanceof List<?> otherQuests) for (Object item : otherQuests)
                            if (item instanceof java.util.Map<?, ?> existing && !deletingQuestId.equals(scalar(existing.get("id")))
                                    && existing.get("dependencies") instanceof List<?> deps
                                    && deps.stream().anyMatch(dep -> deletingQuestId.equals(scalar(dep)))) dependedOn = true;
                    }
                    if (dependedOn) throw new McpError(-32009, "Cannot delete quest while another quest in any chapter depends on it");
                    boolean removed = quests.removeIf(item -> item instanceof java.util.Map<?, ?> existing && deletingQuestId.equals(scalar(existing.get("id"))));
                    if (!removed) throw new McpError(-32004, "Quest not found: " + questId);
                }
                chapter.data().put("quests", quests);
                String revision = repository.writeChapter(file, chapter.data(), expected);
                data = new JsonObject(); data.addProperty("file", file); data.addProperty("quest_id", questId);
                data.addProperty("revision", revision); data.addProperty("operation", name); data.addProperty("backup_created", true);
            } catch (McpError e) { throw e; }
            catch (java.io.IOException | IllegalArgumentException e) { throw new McpError(-32010, "Quest mutation failed: " + e.getMessage()); }
        } else if ("export_registry_snapshot".equals(name)) {
            MinecraftServer current = server;
            if (current == null || !current.isRunning()) throw new McpError(-32000, "Minecraft server is not running");
            boolean accepted = RegistryDump.requestDump(current);
            data = new JsonObject();
            data.addProperty("accepted", accepted);
            data.add("job", RegistryDump.exportStatus());
            if (!accepted) data.addProperty("message", "An export is already queued or running.");
        } else if ("get_export_manifest".equals(name) || "get_export_status".equals(name)) {
            data = new JsonObject();
            if ("get_export_status".equals(name)) {
                data.add("job", RegistryDump.exportStatus());
                try {
                    JsonObject manifest = readLatestManifest();
                    data.addProperty("snapshot_id", manifest.get("export_id").getAsString());
                    data.add("manifest", manifest);
                    JsonObject status = new JsonObject();
                    status.add("quality", manifest.has("quality") ? manifest.get("quality").deepCopy() : new JsonObject());
                    status.add("datasets", manifest.has("datasets") ? manifest.get("datasets").deepCopy() : new JsonObject());
                    data.add("status", status);
                } catch (McpError unavailable) {
                    data.addProperty("snapshot_available", false);
                }
            } else {
                JsonObject manifest = readLatestManifest();
                data.addProperty("snapshot_id", manifest.get("export_id").getAsString());
                data.add("manifest", manifest);
            }
        } else if ("get_export_page".equals(name)) {
            String dataset = args.has("dataset") ? args.get("dataset").getAsString() : "";
            int pageSize = args.has("page_size") ? args.get("page_size").getAsInt() : 100;
            if (dataset.isBlank() || !dataset.matches("[a-z][a-z0-9_]{0,63}"))
                throw new McpError(-32602, "dataset must be a valid dataset identifier");
            if (pageSize < 1 || pageSize > 200) throw new McpError(-32602, "page_size must be between 1 and 200");
            String snapshotId = args.has("snapshot_id") ? args.get("snapshot_id").getAsString() : null;
            int offset = 0;
            if (args.has("cursor") && !args.get("cursor").isJsonNull()
                    && !args.get("cursor").getAsString().isBlank()) {
                try {
                    String[] cursor = new String(Base64.getUrlDecoder().decode(args.get("cursor").getAsString()),
                        StandardCharsets.UTF_8).split(":", 3);
                    if (cursor.length != 3 || !cursor[1].equals(dataset))
                        throw new IllegalArgumentException("Cursor dataset mismatch");
                    if (snapshotId != null && !snapshotId.equals(cursor[0]))
                        throw new IllegalArgumentException("Cursor snapshot mismatch");
                    snapshotId = cursor[0]; offset = Integer.parseInt(cursor[2]);
                } catch (RuntimeException e) { throw new McpError(-32602, "Invalid export cursor"); }
            }
            data = readExportPage(dataset, snapshotId, offset, pageSize);
        } else if ("export_quest_context".equals(name)) {
            String profile = args.has("profile") ? args.get("profile").getAsString() : "complete";
            int pageSize = args.has("page_size") ? args.get("page_size").getAsInt() : 50;
            if (pageSize < 1 || pageSize > 100) throw new McpError(-32602, "page_size must be between 1 and 100");
            Map<String, List<String>> profiles = Map.of(
                "exploration", List.of("entities", "spawn_entries", "biomes", "dimensions", "structures", "structure_sets", "placed_features", "loot_tables", "quests"),
                "combat", List.of("entities", "spawn_entries", "loot_tables", "items", "quests"),
                "technology", List.of("mods", "items", "blocks", "recipes", "fluids", "machines", "quests", "progression_graph"),
                "resource_gathering", List.of("items", "blocks", "entities", "spawn_entries", "biomes", "dimensions", "placed_features", "configured_features", "recipes", "loot_tables"),
                "magic", List.of("mods", "items", "blocks", "recipes", "machines", "fluids", "quests"),
                "automation", List.of("mods", "items", "blocks", "recipes", "machines", "fluids"),
                "complete", List.of("mods", "items", "blocks", "tags", "recipes", "entities", "spawn_entries", "loot_tables", "biomes", "dimensions",
                    "structures", "structure_sets", "placed_features", "configured_features", "fluids", "machines", "questbook", "quests", "progression_graph"));
            if (!profiles.containsKey(profile)) throw new McpError(-32602, "Unknown quest context profile");
            JsonObject manifest = readLatestManifest();
            String snapshotId = manifest.get("export_id").getAsString();
            JsonObject datasets = new JsonObject();
            JsonObject coverage = manifest.has("datasets") ? manifest.getAsJsonObject("datasets") : new JsonObject();
            for (String dataset : profiles.get(profile)) {
                if (!coverage.has(dataset)) continue;
                JsonObject page = readExportPage(dataset, snapshotId, 0, pageSize);
                JsonObject entry = new JsonObject();
                entry.add("records", page.get("records"));
                entry.addProperty("total", page.get("total").getAsInt());
                entry.addProperty("truncated", page.get("has_more").getAsBoolean());
                entry.add("next_cursor", page.get("next_cursor").deepCopy());
                entry.add("coverage", coverage.get(dataset).deepCopy());
                datasets.add(dataset, entry);
            }
            data = new JsonObject();
            data.addProperty("snapshot_id", snapshotId);
            data.addProperty("profile", profile);
            data.add("datasets", datasets);
            data.add("quality", manifest.has("quality") ? manifest.get("quality").deepCopy() : new JsonObject());
        } else if ("registry_get_item".equals(name)) {
            String id = args.has("item_id") ? args.get("item_id").getAsString() : "";
            if (id.isBlank()) throw new McpError(-32602, "Missing item_id argument");
            data = onServerThread(s -> {
                net.minecraft.resources.ResourceLocation key = net.minecraft.resources.ResourceLocation.tryParse(id);
                net.minecraft.world.item.Item item = key == null ? null : BuiltInRegistries.ITEM.get(key);
                if (item == null || item == net.minecraft.world.item.Items.AIR && !"minecraft:air".equals(id)) {
                    throw new IllegalArgumentException("Unknown item: " + id);
                }
                net.minecraft.world.item.ItemStack stack = new net.minecraft.world.item.ItemStack(item);
                JsonObject d = new JsonObject();
                d.addProperty("id", BuiltInRegistries.ITEM.getKey(item).toString());
                d.addProperty("name", stack.getHoverName().getString());
                d.addProperty("description_id", item.getDescriptionId());
                d.addProperty("max_stack_size", item.getMaxStackSize(stack));
                d.addProperty("max_damage", item.getMaxDamage(stack));
                d.addProperty("rarity", stack.getRarity().toString());
                JsonArray tags = new JsonArray();
                try (var stream = BuiltInRegistries.ITEM.getTags()) {
                    stream.forEach(pair -> {
                        for (var holder : pair.getSecond()) if (holder.value() == item) {
                            tags.add(pair.getFirst().location().toString()); break;
                        }
                    });
                }
                d.add("tags", tags);
                return d;
            });
        } else if ("registry_list_entities".equals(name) || "registry_get_entity".equals(name)) {
            String query = args.has("query") ? args.get("query").getAsString().toLowerCase(java.util.Locale.ROOT) : "";
            String requested = args.has("entity_id") ? args.get("entity_id").getAsString() : "";
            int limit = args.has("limit") ? args.get("limit").getAsInt() : 200;
            if ("registry_list_entities".equals(name) && (limit < 1 || limit > 500))
                throw new McpError(-32602, "limit must be between 1 and 500");
            data = onServerThread(s -> {
                JsonArray entities = new JsonArray();
                net.minecraft.core.Registry<net.minecraft.world.entity.EntityType<?>> registry = BuiltInRegistries.ENTITY_TYPE;
                for (var key : registry.keySet().stream().sorted(java.util.Comparator.comparing(net.minecraft.resources.ResourceLocation::toString)).toList()) {
                    var type = registry.get(key);
                    if (!net.minecraft.world.entity.ai.attributes.DefaultAttributes.hasSupplier(type)) continue;
                    String id = key.toString(), display = type.getDescription().getString();
                    if ("registry_get_entity".equals(name) && !requested.equals(id)) continue;
                    if ("registry_list_entities".equals(name) && !id.toLowerCase(java.util.Locale.ROOT).contains(query)
                            && !display.toLowerCase(java.util.Locale.ROOT).contains(query)) continue;
                    @SuppressWarnings("unchecked")
                    var livingType = (net.minecraft.world.entity.EntityType<? extends net.minecraft.world.entity.LivingEntity>) type;
                    var attrs = net.minecraft.world.entity.ai.attributes.DefaultAttributes.getSupplier(livingType);
                    JsonObject entry = new JsonObject();
                    entry.addProperty("id", id); entry.addProperty("name", display);
                    entry.addProperty("category", type.getCategory().getName());
                    entry.addProperty("base_health", attrs.hasAttribute(net.minecraft.world.entity.ai.attributes.Attributes.MAX_HEALTH)
                        ? attrs.getValue(net.minecraft.world.entity.ai.attributes.Attributes.MAX_HEALTH) : 0);
                    entry.addProperty("base_attack_damage", attrs.hasAttribute(net.minecraft.world.entity.ai.attributes.Attributes.ATTACK_DAMAGE)
                        ? attrs.getValue(net.minecraft.world.entity.ai.attributes.Attributes.ATTACK_DAMAGE) : 0);
                    entry.addProperty("base_armor", attrs.hasAttribute(net.minecraft.world.entity.ai.attributes.Attributes.ARMOR)
                        ? attrs.getValue(net.minecraft.world.entity.ai.attributes.Attributes.ARMOR) : 0);
                    entry.addProperty("width", type.getWidth()); entry.addProperty("height", type.getHeight());
                    entry.addProperty("summonable", type.canSummon()); entry.addProperty("fire_immune", type.fireImmune());
                    JsonArray tags = new JsonArray();
                    try (var tagStream = registry.getTags()) {
                        tagStream.forEach(pair -> {
                            for (var holder : pair.getSecond()) if (holder.value() == type) {
                                tags.add(pair.getFirst().location().toString()); break;
                            }
                        });
                    }
                    entry.add("tags", tags); entities.add(entry);
                    if ("registry_get_entity".equals(name) || entities.size() >= limit) break;
                }
                if ("registry_get_entity".equals(name)) {
                    if (entities.isEmpty()) throw new IllegalArgumentException("Unknown living entity: " + requested);
                    return entities.get(0).getAsJsonObject();
                }
                JsonObject d = new JsonObject(); d.add("entities", entities); d.addProperty("returned", entities.size());
                d.addProperty("limit", limit); return d;
            });
        } else if ("world_list_biomes".equals(name)) {
            String query = args.has("query") ? args.get("query").getAsString().toLowerCase(java.util.Locale.ROOT) : "";
            data = onServerThread(s -> {
                var registry = s.registryAccess().registryOrThrow(net.minecraft.core.registries.Registries.BIOME);
                JsonArray biomes = new JsonArray();
                for (var key : registry.keySet().stream().sorted(java.util.Comparator.comparing(net.minecraft.resources.ResourceLocation::toString)).toList()) {
                    var biome = registry.get(key); String id = key.toString();
                    if (!id.toLowerCase(java.util.Locale.ROOT).contains(query)) continue;
                    JsonObject entry = new JsonObject(); entry.addProperty("id", id);
                    entry.addProperty("temperature", biome.getBaseTemperature());
                    entry.addProperty("precipitation", biome.hasPrecipitation());
                    JsonArray tags = new JsonArray();
                    try (var stream = registry.getTags()) {
                        stream.forEach(pair -> {
                            for (var holder : pair.getSecond()) if (holder.value() == biome) {
                                tags.add(pair.getFirst().location().toString()); break;
                            }
                        });
                    }
                    entry.add("tags", tags); biomes.add(entry);
                }
                JsonObject d = new JsonObject(); d.add("biomes", biomes); d.addProperty("returned", biomes.size());
                return d;
            });
        } else if ("world_list_dimensions".equals(name)) {
            data = onServerThread(s -> {
                JsonArray dimensions = new JsonArray();
                for (var level : s.getAllLevels()) {
                    JsonObject entry = new JsonObject(); String id = level.dimension().location().toString();
                    entry.addProperty("id", id);
                    var type = level.dimensionType();
                    entry.addProperty("has_ceiling", type.hasCeiling());
                    entry.addProperty("has_skylight", type.hasSkyLight());
                    entry.addProperty("ultrawarm", type.ultraWarm());
                    entry.addProperty("natural", type.natural());
                    entry.addProperty("bed_works", type.bedWorks());
                    entry.addProperty("respawn_anchor_works", type.respawnAnchorWorks());
                    entry.addProperty("piglin_safe", type.piglinSafe());
                    entry.addProperty("min_y", type.minY()); entry.addProperty("height", type.height());
                    entry.addProperty("coordinate_scale", type.coordinateScale());
                    JsonArray biomes = new JsonArray();
                    level.getChunkSource().getGenerator().getBiomeSource().possibleBiomes().stream()
                        .map(net.minecraft.core.Holder::unwrapKey).flatMap(java.util.Optional::stream)
                        .map(k -> k.location().toString()).sorted().forEach(biomes::add);
                    entry.add("possible_biomes", biomes); dimensions.add(entry);
                }
                JsonObject d = new JsonObject(); d.add("dimensions", dimensions);
                d.addProperty("returned", dimensions.size()); return d;
            });
        } else throw new McpError(-32602, "Unknown tool: " + name);
        JsonObject result = new JsonObject(), text = new JsonObject();
        JsonArray content = new JsonArray(); text.addProperty("type", "text");
        text.addProperty("text", JSON.toJson(data)); content.add(text);
        result.add("content", content); result.add("structuredContent", data);
        result.addProperty("isError", false); return result;
    }

    private static void verifyNoSymlinkAncestors(Path path) throws IOException {
        Path current = path.getRoot();
        for (Path part : path) {
            current = current.resolve(part);
            if (Files.isSymbolicLink(current))
                throw new IOException("Snapshot path contains a symbolic link");
        }
    }

    private static JsonObject readLatestManifest() throws McpError {
        MinecraftServer current = server;
        if (current == null) throw new McpError(-32000, "Minecraft server is not running");
        try {
            Path root = current.getServerDirectory().resolve("config/questgen/exports").toAbsolutePath().normalize();
            verifyNoSymlinkAncestors(root);
            Path latest = root.resolve("latest.json").normalize();
            if (!latest.startsWith(root) || Files.isSymbolicLink(latest) || !Files.isRegularFile(latest))
                throw new java.io.IOException("No published registry snapshot is available");
            JsonObject pointer = JSON.fromJson(Files.readString(latest, StandardCharsets.UTF_8), JsonObject.class);
            String id = pointer.get("export_id").getAsString();
            if (!id.matches("[0-9]+-[a-f0-9]{8}")) throw new java.io.IOException("Invalid snapshot pointer");
            Path snapshots = root.resolve("snapshots").normalize();
            Path directory = snapshots.resolve(id).normalize();
            Path manifestPath = directory.resolve("manifest.json").normalize();
            if (Files.isSymbolicLink(snapshots) || !manifestPath.startsWith(directory) || Files.isSymbolicLink(directory)
                    || Files.isSymbolicLink(manifestPath) || !Files.isRegularFile(manifestPath))
                throw new java.io.IOException("Snapshot manifest is unavailable");
            JsonObject manifest = JSON.fromJson(Files.readString(manifestPath, StandardCharsets.UTF_8), JsonObject.class);
            if (manifest == null || !id.equals(manifest.get("export_id").getAsString()))
                throw new java.io.IOException("Snapshot manifest identity mismatch");
            return manifest;
        } catch (Exception e) { throw new McpError(-32011, "Could not read registry snapshot: " + e.getMessage()); }
    }

    private static JsonObject readExportPage(String dataset, String snapshotId, int offset, int pageSize)
            throws McpError {
        MinecraftServer current = server;
        if (current == null) throw new McpError(-32000, "Minecraft server is not running");
        try {
            JsonObject manifest = snapshotId == null ? readLatestManifest() : null;
            String id = snapshotId == null ? manifest.get("export_id").getAsString() : snapshotId;
            if (!id.matches("[0-9]+-[a-f0-9]{8}")) throw new java.io.IOException("Invalid snapshot identifier");
            if (manifest == null) {
                Path root = current.getServerDirectory().resolve("config/questgen/exports").toAbsolutePath().normalize();
                verifyNoSymlinkAncestors(root);
                Path snapshots = root.resolve("snapshots").normalize();
                Path directory = snapshots.resolve(id).normalize();
                Path manifestPath = directory.resolve("manifest.json").normalize();
                if (Files.isSymbolicLink(snapshots) || Files.isSymbolicLink(directory)
                        || Files.isSymbolicLink(manifestPath) || !Files.isRegularFile(manifestPath))
                    throw new java.io.IOException("Snapshot not found");
                manifest = JSON.fromJson(Files.readString(manifestPath, StandardCharsets.UTF_8), JsonObject.class);
                if (!id.equals(manifest.get("export_id").getAsString())) throw new java.io.IOException("Snapshot identity mismatch");
            }
            JsonObject datasets = manifest.getAsJsonObject("datasets");
            if (datasets == null || !datasets.has(dataset)) throw new java.io.IOException("Dataset not present in snapshot: " + dataset);
            Path root = current.getServerDirectory().resolve("config/questgen/exports").toAbsolutePath().normalize();
            verifyNoSymlinkAncestors(root);
            Path snapshots = root.resolve("snapshots").normalize();
            Path directory = snapshots.resolve(id).normalize();
            Path file = directory.resolve(dataset + ".json").normalize();
            if (Files.isSymbolicLink(snapshots) || !file.startsWith(directory) || Files.isSymbolicLink(directory)
                    || Files.isSymbolicLink(file) || !Files.isRegularFile(file))
                throw new java.io.IOException("Dataset file is unavailable");
            JsonObject datasetDetails = manifest.getAsJsonObject("datasets").getAsJsonObject(dataset);
            String expectedHash = datasetDetails.get("sha256").getAsString();
            int expectedCount = datasetDetails.get("count").getAsInt();
            if (offset < 0 || offset > expectedCount) throw new java.io.IOException("Cursor offset is out of range");
            JsonArray page = new JsonArray();
            int total = 0;
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            try (DigestInputStream input = new DigestInputStream(Files.newInputStream(file), digest);
                 JsonReader reader = new JsonReader(new InputStreamReader(input, StandardCharsets.UTF_8))) {
                reader.beginArray();
                while (reader.hasNext()) {
                    JsonElement record = JsonParser.parseReader(reader);
                    if (total >= offset && total < offset + pageSize) page.add(record);
                    total++;
                }
                reader.endArray();
                if (reader.peek() != JsonToken.END_DOCUMENT)
                    throw new java.io.IOException("Trailing content after dataset array");
            }
            String actualHash = HexFormat.of().formatHex(digest.digest());
            if (total != expectedCount) throw new java.io.IOException("Dataset record count mismatch");
            if (!MessageDigest.isEqual(expectedHash.getBytes(StandardCharsets.UTF_8),
                    actualHash.getBytes(StandardCharsets.UTF_8)))
                throw new java.io.IOException("Dataset checksum mismatch");
            boolean more = offset + page.size() < total;
            JsonObject result = new JsonObject();
            result.addProperty("snapshot_id", id);
            result.addProperty("dataset", dataset);
            result.add("records", page);
            result.addProperty("offset", offset);
            result.addProperty("page_size", pageSize);
            result.addProperty("total", total);
            result.addProperty("has_more", more);
            if (more) result.addProperty("next_cursor", Base64.getUrlEncoder().withoutPadding()
                .encodeToString((id + ":" + dataset + ":" + (offset + page.size())).getBytes(StandardCharsets.UTF_8)));
            else result.add("next_cursor", JsonNull.INSTANCE);
            return result;
        } catch (McpError e) { throw e; }
        catch (Exception e) { throw new McpError(-32011, "Could not read registry dataset page: " + e.getMessage()); }
    }

    private static String scalar(Object value) {
        if (value == null) return null;
        if (value instanceof SnbtCodec.TypedNumber n) return n.value();
        return value.toString();
    }

    private static JsonElement toJson(Object value) {
        if (value == null) return JsonNull.INSTANCE;
        if (value instanceof Map<?, ?> map) {
            JsonObject object = new JsonObject();
            map.forEach((key, child) -> object.add(String.valueOf(key), toJson(child)));
            return object;
        }
        if (value instanceof List<?> list) {
            JsonArray array = new JsonArray();
            list.forEach(child -> array.add(toJson(child)));
            return array;
        }
        if (value instanceof SnbtCodec.TypedArray array) {
            JsonObject typed = new JsonObject();
            typed.addProperty("nbt_array_type", String.valueOf(array.kind()));
            JsonArray values = new JsonArray();
            array.values().forEach(child -> values.add(toJson(child)));
            typed.add("values", values);
            return typed;
        }
        if (value instanceof SnbtCodec.TypedNumber number) {
            JsonObject typed = new JsonObject();
            typed.addProperty("value", number.value());
            typed.addProperty("suffix", String.valueOf(number.suffix()));
            return typed;
        }
        if (value instanceof Boolean bool) return new JsonPrimitive(bool);
        if (value instanceof Number number) return new JsonPrimitive(number);
        return new JsonPrimitive(value.toString());
    }

    private static <T> T onServerThread(java.util.function.Function<MinecraftServer, T> action) throws McpError {
        MinecraftServer current = server;
        if (current == null || !current.isRunning()) throw new McpError(-32000, "Minecraft server is not running");
        if (current.isSameThread()) return action.apply(current);
        CompletableFuture<T> future = new CompletableFuture<>();
        current.execute(() -> {
            try { future.complete(action.apply(current)); }
            catch (Throwable t) { future.completeExceptionally(t); }
        });
        try { return future.get(Duration.ofSeconds(10).toMillis(), TimeUnit.MILLISECONDS); }
        catch (Exception e) { throw new McpError(-32001, "Minecraft server-thread operation timed out"); }
    }

    private static void error(HttpExchange x, JsonElement id, int code, String message) throws IOException {
        JsonObject e = new JsonObject(); e.addProperty("code", code); e.addProperty("message", message);
        JsonObject r = new JsonObject(); r.addProperty("jsonrpc", "2.0"); r.add("id", id); r.add("error", e);
        send(x, r);
    }

    private static void send(HttpExchange x, JsonObject body) throws IOException {
        byte[] bytes = JSON.toJson(body).getBytes(StandardCharsets.UTF_8);
        x.getResponseHeaders().set("Content-Type", "application/json");
        x.getResponseHeaders().set("Cache-Control", "no-store");
        x.sendResponseHeaders(200, bytes.length); x.getResponseBody().write(bytes);
    }

    private static final class McpError extends Exception {
        final int code; McpError(int code, String message) { super(message); this.code = code; }
    }
}
