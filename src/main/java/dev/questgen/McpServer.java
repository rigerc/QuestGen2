package dev.questgen;

import com.google.gson.*;
import com.sun.net.httpserver.*;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.server.MinecraftServer;
import net.neoforged.neoforge.event.server.ServerStartedEvent;
import net.neoforged.neoforge.event.server.ServerStoppingEvent;

import java.io.IOException;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.nio.file.attribute.PosixFilePermission;
import java.security.*;
import java.time.Duration;
import java.util.Base64;
import java.util.Set;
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
        } else throw new McpError(-32602, "Unknown tool: " + name);
        JsonObject result = new JsonObject(), text = new JsonObject();
        JsonArray content = new JsonArray(); text.addProperty("type", "text");
        text.addProperty("text", JSON.toJson(data)); content.add(text);
        result.add("content", content); result.add("structuredContent", data);
        result.addProperty("isError", false); return result;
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
