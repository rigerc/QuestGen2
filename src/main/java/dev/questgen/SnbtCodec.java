package dev.questgen;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * Parser and writer for the FTB Quests SNBT dialect. Values are represented
 * with Java maps/lists/scalars; typed NBT numbers and arrays retain their suffix.
 */
public final class SnbtCodec {
    private SnbtCodec() {}

    public record TypedNumber(String value, char suffix) {}
    public record TypedArray(char kind, List<Object> values) {
        public TypedArray { values = List.copyOf(values); }
    }

    public static Object parse(String source) {
        Parser parser = new Parser(source);
        Object value = parser.value();
        parser.whitespace();
        if (!parser.end()) throw parser.error("Trailing content");
        return value;
    }

    public static String write(Object value) { return write(value, 0, false, null); }

    private static String write(Object value, int depth, boolean inline, String key) {
        String pad = "\t".repeat(depth);
        if (value instanceof Map<?, ?> map) {
            if (map.isEmpty()) return "{ }";
            if (inline) {
                List<String> entries = new ArrayList<>();
                map.forEach((k, v) -> entries.add(writeKey(String.valueOf(k)) + ": "
                    + write(v, 0, true, String.valueOf(k))));
                return "{ " + String.join(" ", entries) + " }";
            }
            StringBuilder out = new StringBuilder("{\n");
            map.forEach((k, v) -> out.append("\t".repeat(depth + 1))
                .append(writeKey(String.valueOf(k))).append(": ")
                .append(write(v, depth + 1, false, String.valueOf(k))).append('\n'));
            return out.append(pad).append('}').toString();
        }
        if (value instanceof TypedArray array) {
            return "[" + array.kind() + "; " + String.join(", ",
                array.values().stream().map(v -> write(v, 0, true, null)).toList()) + "]";
        }
        if (value instanceof List<?> list) {
            if (list.isEmpty()) return "[ ]";
            if (("dependencies".equals(key) || "hide_dependency_lines".equals(key)
                    || "values".equals(key)) && list.stream().allMatch(String.class::isInstance)) {
                return "[" + String.join(" ", list.stream()
                    .map(v -> quote((String) v)).toList()) + "]";
            }
            StringBuilder out = new StringBuilder("[\n");
            for (Object element : list) {
                boolean shortCompound = element instanceof Map<?, ?> m && isShort(m);
                out.append("\t".repeat(depth + 1))
                    .append(write(element, depth + 1, shortCompound, null)).append('\n');
            }
            return out.append(pad).append(']').toString();
        }
        if (value instanceof String string) return quote(string);
        if (value instanceof Boolean bool) return bool.toString();
        if (value instanceof TypedNumber number) return number.value() + number.suffix();
        if (value instanceof Number number) return number.toString();
        if (value == null) throw new IllegalArgumentException("SNBT does not support null values");
        return quote(value.toString());
    }

    private static boolean isShort(Map<?, ?> map) {
        if (map.size() > 6) return false;
        return map.values().stream().noneMatch(v -> v instanceof Map<?, ?> || v instanceof List<?> || v instanceof TypedArray);
    }

    private static String writeKey(String key) {
        return key.matches("[A-Za-z0-9_\\-.+:]+") ? key : quote(key);
    }

    private static String quote(String value) {
        return "\"" + value.replace("\\", "\\\\").replace("\"", "\\\"")
            .replace("\n", "\\n").replace("\t", "\\t").replace("\r", "\\r") + "\"";
    }

    private static final class Parser {
        private final String source;
        private int index;
        Parser(String source) {
            if (source == null) throw new IllegalArgumentException("SNBT source is null");
            this.source = source;
        }
        boolean end() { return index >= source.length(); }
        IllegalArgumentException error(String message) {
            return new IllegalArgumentException(message + " at SNBT offset " + index);
        }
        void whitespace() {
            while (!end() && Character.isWhitespace(source.charAt(index))) index++;
        }
        char peek() { return end() ? '\0' : source.charAt(index); }
        Object value() {
            whitespace();
            return switch (peek()) {
                case '{' -> compound();
                case '[' -> list();
                case '"' -> string();
                case '\0' -> throw error("Unexpected end of input");
                default -> scalar();
            };
        }
        Map<String, Object> compound() {
            expect('{');
            Map<String, Object> result = new LinkedHashMap<>();
            while (true) {
                whitespace();
                if (peek() == '}') { index++; return result; }
                if (end()) throw error("Unterminated compound");
                if (peek() == ',') { index++; continue; }
                String key = key();
                whitespace();
                if (index == 0 || source.charAt(index - 1) != ':') {
                    if (peek() != ':') throw error("Expected ':' after compound key");
                    index++;
                }
                result.put(key, value());
            }
        }
        String key() {
            whitespace();
            if (peek() == '"') return string();
            int start = index;
            while (!end()) {
                char c = peek();
                if (Character.isWhitespace(c) || c == ',' || c == '}' || c == '{' || c == '[' || c == ']') break;
                index++;
            }
            if (start == index) throw error("Expected compound key");
            String key = source.substring(start, index);
            if (key.endsWith(":")) key = key.substring(0, key.length() - 1);
            if (key.isEmpty()) throw error("Empty compound key");
            return key;
        }
        Object list() {
            expect('[');
            whitespace();
            char kind = 0;
            if (index + 1 < source.length() && "IBL".indexOf(peek()) >= 0
                    && source.charAt(index + 1) == ';') {
                kind = peek(); index += 2;
            }
            List<Object> values = new ArrayList<>();
            while (true) {
                whitespace();
                if (peek() == ']') {
                    index++;
                    return kind == 0 ? values : new TypedArray(kind, values);
                }
                if (end()) throw error("Unterminated list");
                if (peek() == ',') { index++; continue; }
                values.add(value());
            }
        }
        String string() {
            expect('"');
            StringBuilder out = new StringBuilder();
            while (!end()) {
                char c = source.charAt(index++);
                if (c == '"') return out.toString();
                if (c == '\\') {
                    if (end()) throw error("Incomplete string escape");
                    char escaped = source.charAt(index++);
                    out.append(switch (escaped) {
                        case 'n' -> '\n'; case 't' -> '\t'; case 'r' -> '\r';
                        case '"' -> '"'; case '\\' -> '\\'; default -> escaped;
                    });
                } else out.append(c);
            }
            throw error("Unterminated string");
        }
        Object scalar() {
            int start = index;
            while (!end()) {
                char c = peek();
                if (c == ',' || c == ']' || c == '}' || Character.isWhitespace(c)) break;
                index++;
            }
            if (start == index) throw error("Expected scalar");
            String token = source.substring(start, index);
            if (token.equals("true")) return Boolean.TRUE;
            if (token.equals("false")) return Boolean.FALSE;
            if (token.matches("-?\\d+[bBsSlL]")) {
                return new TypedNumber(token.substring(0, token.length() - 1), token.charAt(token.length() - 1));
            }
            if (token.matches("-?(?:\\d+\\.?\\d*|\\.\\d+)[dDfF]")) {
                return new TypedNumber(token.substring(0, token.length() - 1), token.charAt(token.length() - 1));
            }
            if (token.matches("-?\\d+")) {
                try { return Long.parseLong(token); }
                catch (NumberFormatException ignored) { return new java.math.BigInteger(token); }
            }
            if (token.matches("-?(?:\\d+\\.\\d*|\\.\\d+)(?:[eE][+-]?\\d+)?")) {
                try { return Double.parseDouble(token); }
                catch (NumberFormatException ignored) { throw error("Invalid numeric scalar"); }
            }
            return token;
        }
        void expect(char expected) {
            if (peek() != expected) throw error("Expected '" + expected + "'");
            index++;
        }
    }
}
