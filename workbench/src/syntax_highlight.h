// Pure syntax tokenizer + line helpers for the RM Workbench highlighted preview.
//
// No ImGui / SDL / filesystem dependencies: `--self-test` asserts language
// detection, line splitting, tab expansion / UTF-8-safe clipping and the
// per-token classification; the Files / Manifest tabs feed the spans into
// `draw_highlighted_preview()` in main.cpp which picks per-theme colors and
// draws the read-only code view with a line-number gutter and horizontal
// scrolling.
//
// Supported languages (line-oriented; comments/strings spanning multiple lines
// are not tracked across lines):
//   * Lua   - keywords, `true`/`false`/`nil` literals, strings ('...', "...",
//             [[...]]/[[=[...]=]] long brackets on one line), `--` and `--[[ ]]`
//             comments, numbers (decimal/hex/exponent);
//   * JSON  - keys (`"..."` followed by `:`), strings, numbers, true/false/null
//             literals, plus `//` and `/* */` comments (jsonc-friendly);
//   * INI   - `[section]` headers, `key = value` pairs, `#`/`;` full-line and
//             inline (`\s[#;]`, matching rmtool's parser) comments;
//   * Plain - everything else falls back to a single plain-text span.
//
// Token spans are contiguous, non-overlapping and cover the whole line; their
// concatenation always equals the input line (asserted in `--self-test`).
#pragma once

#include <cstddef>
#include <string>
#include <vector>

namespace editor {

enum class Lang { Plain, Lua, Json, Ini };

enum class TokenKind { Text, Keyword, String, Comment, Number, Literal, Section, Key, Value };

struct TokenSpan {
    std::size_t start = 0;
    std::size_t length = 0;
    TokenKind kind = TokenKind::Text;
};

inline const char* lang_name(Lang lang) {
    switch (lang) {
        case Lang::Lua: return "lua";
        case Lang::Json: return "json";
        case Lang::Ini: return "ini";
        case Lang::Plain: return "plain";
    }
    return "plain";
}

inline const char* token_kind_name(TokenKind kind) {
    switch (kind) {
        case TokenKind::Text: return "text";
        case TokenKind::Keyword: return "keyword";
        case TokenKind::String: return "string";
        case TokenKind::Comment: return "comment";
        case TokenKind::Number: return "number";
        case TokenKind::Literal: return "literal";
        case TokenKind::Section: return "section";
        case TokenKind::Key: return "key";
        case TokenKind::Value: return "value";
    }
    return "text";
}

namespace detail {

inline bool is_digit(unsigned char c) { return c >= '0' && c <= '9'; }
inline bool is_ident_start(unsigned char c) { return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || c == '_'; }
inline bool is_ident_cont(unsigned char c) { return is_ident_start(c) || is_digit(c); }

// Byte offset just past the UTF-8 sequence starting at `i` (clamped to size;
// invalid/truncated sequences advance one byte so the tokenizer always makes
// progress and spans never split a well-formed sequence).
inline std::size_t utf8_step(const std::string& text, std::size_t i) {
    const unsigned char c = static_cast<unsigned char>(text[i]);
    std::size_t n = 1;
    if ((c & 0xE0) == 0xC0) n = 2;
    else if ((c & 0xF0) == 0xE0) n = 3;
    else if ((c & 0xF8) == 0xF0) n = 4;
    if (i + n > text.size()) n = 1;
    return i + n;
}

struct SpanBuilder {
    const std::string& line;
    std::vector<TokenSpan>& spans;

    // Append [start, end) as `kind`, merging with the previous span when the
    // kinds match and the ranges touch (fewer draw calls, same rendering).
    void push(std::size_t start, std::size_t end, TokenKind kind) {
        if (start >= end) return;
        if (!spans.empty() && spans.back().kind == kind && spans.back().start + spans.back().length == start) {
            spans.back().length = end - spans.back().start;
            return;
        }
        spans.push_back(TokenSpan{start, end - start, kind});
    }
};

inline bool is_lua_keyword(const std::string& word) {
    static const char* kKeywords[] = {"and", "break", "do", "else", "elseif", "end", "for", "function", "goto", "if", "in",
                                      "local", "not", "or", "repeat", "return", "then", "until", "while"};
    for (const char* keyword : kKeywords) {
        if (word == keyword) return true;
    }
    return false;
}

// `[` `=`* `[` at `i`: returns the level (number of '=') and sets `open_len`
// to the opener length, or returns -1 when this is not a long bracket.
inline int lua_long_open(const std::string& line, std::size_t i, std::size_t& open_len) {
    if (i >= line.size() || line[i] != '[') return -1;
    std::size_t j = i + 1;
    int level = 0;
    while (j < line.size() && line[j] == '=') {
        ++j;
        ++level;
    }
    if (j < line.size() && line[j] == '[') {
        open_len = j - i + 1;
        return level;
    }
    return -1;
}

// End offset (exclusive) of a long bracket closer matching `level`, searching
// from `from`; returns line.size() when the closer is not on this line.
inline std::size_t lua_long_close(const std::string& line, std::size_t from, int level) {
    for (std::size_t i = from; i < line.size(); ++i) {
        if (line[i] != ']') continue;
        std::size_t j = i + 1;
        int eq = 0;
        while (j < line.size() && line[j] == '=') {
            ++j;
            ++eq;
        }
        if (eq == level && j < line.size() && line[j] == ']') return j + 1;
    }
    return line.size();
}

// Scan a '...' / "..." string starting at the opening quote; returns the offset
// just past the closing quote, or line.size() when unterminated on this line.
// Backslash escapes skip the next byte; UTF-8 continuation bytes are >= 0x80
// and can never be mistaken for the ASCII quote/backslash.
inline std::size_t scan_quoted(const std::string& line, std::size_t i, char quote) {
    const std::size_t n = line.size();
    std::size_t j = i + 1;
    while (j < n) {
        if (line[j] == '\\' && j + 1 < n) {
            j += 2;
            continue;
        }
        if (line[j] == quote) return j + 1;
        ++j;
    }
    return n;
}

inline std::size_t scan_lua_number(const std::string& line, std::size_t i) {
    const std::size_t n = line.size();
    if (line[i] == '0' && i + 1 < n && (line[i + 1] == 'x' || line[i + 1] == 'X')) {
        std::size_t j = i + 2;
        while (j < n && (is_digit(static_cast<unsigned char>(line[j])) || (line[j] >= 'a' && line[j] <= 'f') ||
                         (line[j] >= 'A' && line[j] <= 'F'))) {
            ++j;
        }
        return j;
    }
    std::size_t j = i;
    while (j < n && is_digit(static_cast<unsigned char>(line[j]))) ++j;
    if (j < n && line[j] == '.') {
        // Only consume '.' when a digit follows or when the number started with
        // '.'; `1..2` in Lua is concatenation, not `1.` + `.2`.
        if (j + 1 < n && is_digit(static_cast<unsigned char>(line[j + 1]))) {
            ++j;
            while (j < n && is_digit(static_cast<unsigned char>(line[j]))) ++j;
        }
    }
    if (j < n && (line[j] == 'e' || line[j] == 'E')) {
        std::size_t k = j + 1;
        if (k < n && (line[k] == '+' || line[k] == '-')) ++k;
        if (k < n && is_digit(static_cast<unsigned char>(line[k]))) {
            j = k;
            while (j < n && is_digit(static_cast<unsigned char>(line[j]))) ++j;
        }
    }
    return j;
}

inline void tokenize_lua(const std::string& line, std::vector<TokenSpan>& spans) {
    SpanBuilder b{line, spans};
    const std::size_t n = line.size();
    std::size_t i = 0;
    while (i < n) {
        const unsigned char c = static_cast<unsigned char>(line[i]);
        // `--` comment, possibly `--[[ long ]]` / `--[=[ long ]=]` on this line.
        if (c == '-' && i + 1 < n && line[i + 1] == '-') {
            std::size_t open_len = 0;
            const int level = lua_long_open(line, i + 2, open_len);
            const std::size_t end = level >= 0 ? lua_long_close(line, i + 2 + open_len, level) : n;
            b.push(i, end, TokenKind::Comment);
            i = end;
            continue;
        }
        if (c == '"' || c == '\'') {
            const std::size_t end = scan_quoted(line, i, static_cast<char>(c));
            b.push(i, end, TokenKind::String);
            i = end;
            continue;
        }
        if (c == '[') {
            std::size_t open_len = 0;
            const int level = lua_long_open(line, i, open_len);
            if (level >= 0) {
                const std::size_t end = lua_long_close(line, i + open_len, level);
                b.push(i, end, TokenKind::String);
                i = end;
                continue;
            }
        }
        if (is_digit(c) || (c == '.' && i + 1 < n && is_digit(static_cast<unsigned char>(line[i + 1])) &&
                            (i == 0 || !is_ident_cont(static_cast<unsigned char>(line[i - 1]))))) {
            const std::size_t end = scan_lua_number(line, i);
            b.push(i, end, TokenKind::Number);
            i = end;
            continue;
        }
        if (is_ident_start(c)) {
            std::size_t j = i + 1;
            while (j < n && is_ident_cont(static_cast<unsigned char>(line[j]))) ++j;
            const std::string word = line.substr(i, j - i);
            TokenKind kind = TokenKind::Text;
            if (word == "true" || word == "false" || word == "nil") kind = TokenKind::Literal;
            else if (is_lua_keyword(word)) kind = TokenKind::Keyword;
            b.push(i, j, kind);
            i = j;
            continue;
        }
        if (c >= 0x80) {
            // Non-ASCII identifier/character: consume one UTF-8 sequence and let
            // adjacent plain text merge into one span.
            const std::size_t j = utf8_step(line, i);
            b.push(i, j, TokenKind::Text);
            i = j;
            continue;
        }
        b.push(i, i + 1, TokenKind::Text);
        ++i;
    }
}

inline void tokenize_json(const std::string& line, std::vector<TokenSpan>& spans) {
    SpanBuilder b{line, spans};
    const std::size_t n = line.size();
    std::size_t i = 0;
    while (i < n) {
        const unsigned char c = static_cast<unsigned char>(line[i]);
        if (c == '/' && i + 1 < n && line[i + 1] == '/') {
            b.push(i, n, TokenKind::Comment);
            i = n;
            continue;
        }
        if (c == '/' && i + 1 < n && line[i + 1] == '*') {
            const std::size_t close = line.find("*/", i + 2);
            const std::size_t end = close == std::string::npos ? n : close + 2;
            b.push(i, end, TokenKind::Comment);
            i = end;
            continue;
        }
        if (c == '"') {
            std::size_t j = i + 1;
            bool closed = false;
            while (j < n) {
                if (line[j] == '\\' && j + 1 < n) {
                    j += 2;
                    continue;
                }
                if (line[j] == '"') {
                    ++j;
                    closed = true;
                    break;
                }
                ++j;
            }
            bool key = false;
            if (closed) {
                std::size_t k = j;
                while (k < n && (line[k] == ' ' || line[k] == '\t')) ++k;
                if (k < n && line[k] == ':') key = true;
            }
            b.push(i, j, key ? TokenKind::Key : TokenKind::String);
            i = j;
            continue;
        }
        if (c == '-' || is_digit(c)) {
            // A lone '-' (not followed by a digit) is plain text, not a number.
            if (c == '-' && !(i + 1 < n && is_digit(static_cast<unsigned char>(line[i + 1])))) {
                b.push(i, i + 1, TokenKind::Text);
                ++i;
                continue;
            }
            std::size_t j = i;
            if (line[j] == '-') ++j;
            while (j < n && is_digit(static_cast<unsigned char>(line[j]))) ++j;
            if (j < n && line[j] == '.' && j + 1 < n && is_digit(static_cast<unsigned char>(line[j + 1]))) {
                ++j;
                while (j < n && is_digit(static_cast<unsigned char>(line[j]))) ++j;
            }
            if (j < n && (line[j] == 'e' || line[j] == 'E')) {
                std::size_t k = j + 1;
                if (k < n && (line[k] == '+' || line[k] == '-')) ++k;
                if (k < n && is_digit(static_cast<unsigned char>(line[k]))) {
                    j = k;
                    while (j < n && is_digit(static_cast<unsigned char>(line[j]))) ++j;
                }
            }
            b.push(i, j, TokenKind::Number);
            i = j;
            continue;
        }
        if (is_ident_start(c)) {
            std::size_t j = i + 1;
            while (j < n && is_ident_cont(static_cast<unsigned char>(line[j]))) ++j;
            const std::string word = line.substr(i, j - i);
            const TokenKind kind = (word == "true" || word == "false" || word == "null") ? TokenKind::Literal : TokenKind::Text;
            b.push(i, j, kind);
            i = j;
            continue;
        }
        if (c >= 0x80) {
            const std::size_t j = utf8_step(line, i);
            b.push(i, j, TokenKind::Text);
            i = j;
            continue;
        }
        b.push(i, i + 1, TokenKind::Text);
        ++i;
    }
}

// Index of an inline INI comment marker (`#` or `;` preceded by whitespace,
// matching rmtool's `_INLINE_COMMENT = re.compile(r"\s[#;]")`), or npos.
inline std::size_t ini_inline_comment(const std::string& line, std::size_t from) {
    for (std::size_t i = from; i < line.size(); ++i) {
        if ((line[i] == '#' || line[i] == ';') && i > 0 && (line[i - 1] == ' ' || line[i - 1] == '\t')) return i;
    }
    return std::string::npos;
}

inline void tokenize_ini(const std::string& line, std::vector<TokenSpan>& spans) {
    SpanBuilder b{line, spans};
    const std::size_t n = line.size();
    std::size_t i = 0;
    while (i < n && (line[i] == ' ' || line[i] == '\t')) ++i;
    if (i >= n) {
        b.push(0, n, TokenKind::Text);
        return;
    }
    const unsigned char c = static_cast<unsigned char>(line[i]);
    if (c == '#' || c == ';') {
        b.push(0, i, TokenKind::Text);
        b.push(i, n, TokenKind::Comment);
        return;
    }
    if (c == '[') {
        b.push(0, i, TokenKind::Text);
        const std::size_t close = line.find(']', i + 1);
        if (close == std::string::npos) {
            // Malformed section header: color the rest as a section.
            b.push(i, n, TokenKind::Section);
            return;
        }
        b.push(i, close + 1, TokenKind::Section);
        const std::size_t comment = ini_inline_comment(line, close + 1);
        if (comment != std::string::npos) {
            b.push(close + 1, comment, TokenKind::Text);
            b.push(comment, n, TokenKind::Comment);
        } else {
            b.push(close + 1, n, TokenKind::Text);
        }
        return;
    }
    const std::size_t eq = line.find('=', i);
    if (eq == std::string::npos) {
        b.push(0, n, TokenKind::Text);
        return;
    }
    std::size_t key_end = eq;
    while (key_end > i && (line[key_end - 1] == ' ' || line[key_end - 1] == '\t')) --key_end;
    b.push(0, i, TokenKind::Text);          // leading indentation
    b.push(i, key_end, TokenKind::Key);
    b.push(key_end, eq + 1, TokenKind::Text);  // spaces before '=' + '='
    std::size_t v = eq + 1;
    while (v < n && (line[v] == ' ' || line[v] == '\t')) ++v;
    const std::size_t comment = ini_inline_comment(line, v);
    const std::size_t comment_at = comment == std::string::npos ? n : comment;
    std::size_t value_end = comment_at;
    while (value_end > v && (line[value_end - 1] == ' ' || line[value_end - 1] == '\t')) --value_end;
    b.push(eq + 1, v, TokenKind::Text);  // spaces after '='
    b.push(v, value_end, TokenKind::Value);
    b.push(value_end, comment_at, TokenKind::Text);  // trailing spaces before a comment
    if (comment != std::string::npos) b.push(comment, n, TokenKind::Comment);
}

inline void tokenize_plain(const std::string& line, std::vector<TokenSpan>& spans) {
    SpanBuilder b{line, spans};
    b.push(0, line.size(), TokenKind::Text);
}

}  // namespace detail

// Detect the preview language from the file path/name (case-insensitive
// extension; '/' and '\\' both accepted as separators). Unknown extensions ->
// Plain (the highlighted view then renders a plain, line-numbered text view).
inline Lang detect_language(const std::string& path) {
    std::size_t slash = path.find_last_of("/\\");
    const std::size_t dot = path.find_last_of('.');
    if (dot == std::string::npos || (slash != std::string::npos && dot < slash)) return Lang::Plain;
    std::string ext = path.substr(dot);
    for (char& ch : ext) {
        if (ch >= 'A' && ch <= 'Z') ch = static_cast<char>(ch - 'A' + 'a');
    }
    if (ext == ".lua") return Lang::Lua;
    if (ext == ".json" || ext == ".jsonc") return Lang::Json;
    if (ext == ".ini" || ext == ".toml") return Lang::Ini;
    return Lang::Plain;
}

// Split text into display lines: split on '\n', strip one trailing '\r' per
// line (CRLF). An empty text is one empty line; a trailing newline yields a
// final empty line (so "a\n" shows line numbers 1..2, like a text editor).
inline std::vector<std::string> split_lines(const std::string& text) {
    std::vector<std::string> lines;
    std::size_t start = 0;
    for (;;) {
        const std::size_t nl = text.find('\n', start);
        std::string line = text.substr(start, nl == std::string::npos ? std::string::npos : nl - start);
        if (!line.empty() && line.back() == '\r') line.pop_back();
        lines.push_back(std::move(line));
        if (nl == std::string::npos) break;
        start = nl + 1;
    }
    return lines;
}

// Expand tabs to spaces at fixed column stops (tab_width columns; UTF-8
// codepoints count as one column each). Tabs are expanded before tokenizing /
// drawing so the preview has no tab-width ambiguity and the gutter stays
// aligned. '\r' is not expected (split_lines strips line-ending CR).
inline std::string expand_tabs(const std::string& line, int tab_width = 4) {
    if (tab_width < 1) tab_width = 1;
    std::string out;
    out.reserve(line.size() + 8);
    int col = 0;
    for (std::size_t i = 0; i < line.size();) {
        if (line[i] == '\t') {
            const int spaces = tab_width - (col % tab_width);
            out.append(static_cast<std::size_t>(spaces), ' ');
            col += spaces;
            ++i;
        } else {
            const std::size_t next = detail::utf8_step(line, i);
            out.append(line, i, next - i);
            ++col;
            i = next;
        }
    }
    return out;
}

// Longest prefix of `text` of at most `max_bytes` bytes that does not split a
// UTF-8 sequence (used to bound the rendered width of pathologically long
// single lines; the editable/plain views still expose the full text).
inline std::string clip_utf8_prefix(const std::string& text, std::size_t max_bytes) {
    if (text.size() <= max_bytes) return text;
    std::size_t i = 0;
    while (i < text.size()) {
        const std::size_t next = detail::utf8_step(text, i);
        if (next > max_bytes) break;
        i = next;
    }
    return text.substr(0, i);
}

inline bool has_non_ascii(const std::string& text) {
    for (const unsigned char c : text) {
        if (c >= 0x80) return true;
    }
    return false;
}

// Tokenize one line (no newline) into contiguous spans covering the whole line.
inline std::vector<TokenSpan> tokenize_line(Lang lang, const std::string& line) {
    std::vector<TokenSpan> spans;
    switch (lang) {
        case Lang::Lua: detail::tokenize_lua(line, spans); break;
        case Lang::Json: detail::tokenize_json(line, spans); break;
        case Lang::Ini: detail::tokenize_ini(line, spans); break;
        case Lang::Plain:
        default: detail::tokenize_plain(line, spans); break;
    }
    return spans;
}

}  // namespace editor
