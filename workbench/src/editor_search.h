// Multi-file workspace search helpers for the RM Workbench Files tab.
//
// Pure C++17 (std::filesystem + std::ifstream + std::regex, no ImGui/SDL):
// `--self-test` asserts the extension/skip filters, snippet construction,
// binary/NUL and size caps, workspace confinement, literal/regex matching,
// hit/file/mod summaries, truncation and the shared `SearchState`; the Files
// tab in main.cpp renders the panel and opens a result through the real
// Files/Manifest editor state.
//
// Scope and caps (all read-only, never writes):
//   * Mods: the directories passed in (`state.mods`, discovered under the
//     workspace) that live inside `workspace`; mods outside the workspace
//     (differing root, `..` escape) are skipped and counted in
//     `skipped_outside`; symlinks are never followed.
//   * Extensions: .lua .ini .json .c .h .cpp .md .txt (case-insensitive).
//   * Skipped directory names: .git .svn .hg .work build obj node_modules
//     target __pycache__ dist (case-insensitive).
//   * Binary/NUL: files containing a NUL byte are skipped (`skipped_binary`).
//   * Caps (`SearchCaps`): per file 512 KiB, total 32 MiB, 5000 files, 1000
//     hits; a file larger than the per-file cap, unreadable file, total/file
//     cap or a hit beyond 1000 sets `truncated` (result incomplete) and
//     `skipped_large`/`skipped_unreadable` count those files.
//   * Matching uses the same literal (ASCII case fold) and ECMAScript regex
//     engines as the find bar (editor_find.h): `case_sensitive` false folds
//     ASCII; regex is byte-oriented with `icase` when case is off; invalid
//     regex is reported (`ok=false`, `error`, `error_code`) before any scan.
//   * Results are one hit per match: mod label (relative to workspace),
//     file path (relative to the mod, '/'), 0-based line, 0-based byte column
//     within the line, match byte length (0 for zero-width regex matches) and
//     a single-line snippet (tabs -> spaces, <=180 bytes, centred around the
//     match when the line is longer, UTF-8 boundaries respected, '…' markers).
#pragma once

#include <algorithm>
#include <cctype>
#include <cstddef>
#include <filesystem>
#include <fstream>
#include <string>
#include <utility>
#include <vector>

#include "editor_find.h"

namespace editor {

namespace search_fs = std::filesystem;

inline constexpr std::size_t kSearchMaxFileBytes = 512u * 1024u;
inline constexpr std::size_t kSearchMaxTotalBytes = 32u * 1024u * 1024u;
inline constexpr std::size_t kSearchMaxFiles = 5000;
inline constexpr std::size_t kSearchMaxHits = 1000;
inline constexpr std::size_t kSearchSnippetBytes = 180;

struct SearchCaps {
    std::size_t max_file_bytes = kSearchMaxFileBytes;
    std::size_t max_total_bytes = kSearchMaxTotalBytes;
    std::size_t max_files = kSearchMaxFiles;
    std::size_t max_hits = kSearchMaxHits;
};

struct SearchHit {
    std::string mod_path;   // mod directory as passed to run_workspace_search()
    std::string mod_label;  // relative to workspace (or the mod dir name)
    std::string file;       // path relative to the mod, '/'-separated
    std::size_t line = 0;   // 0-based line index
    std::size_t column = 0; // 0-based byte column of the match within the line
    std::size_t length = 0; // match length in bytes (0 for zero-width matches)
    std::string snippet;    // single-line snippet (see make_search_snippet)
};

struct WorkspaceSearchResult {
    bool ok = true;
    bool truncated = false;  // results are incomplete (caps / skipped oversized / unreadable)
    std::string error;
    std::string error_code;
    std::vector<SearchHit> hits;
    std::size_t files_scanned = 0;  // text files read and searched
    std::size_t files_matched = 0;  // distinct files with >= 1 hit
    std::size_t mods_matched = 0;   // distinct mods with >= 1 hit
    std::size_t bytes_scanned = 0;
    std::size_t skipped_large = 0;
    std::size_t skipped_binary = 0;
    std::size_t skipped_unreadable = 0;
    std::size_t skipped_outside = 0;
};

// True for the scanned text extensions (.lua .ini .json .c .h .cpp .md .txt,
// case-insensitive).
inline bool search_extension_allowed(const std::string& path) {
    std::string ext = search_fs::u8path(path).extension().u8string();
    std::transform(ext.begin(), ext.end(), ext.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
    static const char* kAllowed[] = {".lua", ".ini", ".json", ".c", ".h", ".cpp", ".md", ".txt"};
    for (const char* allowed : kAllowed) {
        if (ext == allowed) return true;
    }
    return false;
}

// True for directory names the scanner never descends into (case-insensitive).
inline bool search_dir_skipped(const std::string& name) {
    std::string lower = name;
    std::transform(lower.begin(), lower.end(), lower.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
    static const char* kSkipped[] = {".git", ".svn", ".hg", ".work", "build", "obj", "node_modules", "target", "__pycache__", "dist"};
    for (const char* skipped : kSkipped) {
        if (lower == skipped) return true;
    }
    return false;
}

// Move `pos` back to the leading byte of the UTF-8 sequence containing it
// (no-op at 0/size and at any lead/ASCII byte).
inline std::size_t search_utf8_floor(const std::string& text, std::size_t pos) {
    if (pos > text.size()) pos = text.size();
    while (pos > 0 && pos < text.size() && (static_cast<unsigned char>(text[pos]) & 0xC0) == 0x80) --pos;
    return pos;
}

// Single-line result snippet: strips a trailing '\r', maps tabs to spaces,
// returns the whole line when it fits in kSearchSnippetBytes, otherwise a
// UTF-8-safe window of <= kSearchSnippetBytes bytes around `column` with '…'
// markers where text was cut.  `column` is a byte offset in `line`.
inline std::string make_search_snippet(const std::string& line, std::size_t column) {
    std::string text = line;
    if (!text.empty() && text.back() == '\r') text.pop_back();
    for (char& c : text) {
        if (c == '\t') c = ' ';
    }
    if (text.size() <= kSearchSnippetBytes) return text;
    if (column > text.size()) column = text.size();
    std::size_t start = 0;
    if (column > 60) start = search_utf8_floor(text, std::min(column - 60, text.size()));
    const std::string window = clip_utf8_prefix(text.substr(start), kSearchSnippetBytes);
    std::string out;
    if (start > 0) out += "\xE2\x80\xA6";  // U+2026 …
    out += window;
    if (start + window.size() < text.size()) out += "\xE2\x80\xA6";
    return out;
}

struct SearchFileRead {
    bool ok = false;
    bool binary = false;
    bool too_large = false;
    std::string error;
    std::string text;
};

// Read a candidate file for search: reject files larger than `max_bytes`
// (`too_large`, no read), files containing a NUL byte (`binary`, text
// discarded) and unreadable files (`error` set, ok=false).  Read-only.
inline SearchFileRead read_search_text_file(const search_fs::path& path, std::size_t max_bytes) {
    SearchFileRead result;
    std::error_code ec;
    const auto size = search_fs::file_size(path, ec);
    if (ec) {
        result.error = "cannot stat file";
        return result;
    }
    if (size > max_bytes) {
        result.too_large = true;
        return result;
    }
    std::ifstream in(path, std::ios::binary);
    if (!in) {
        result.error = "cannot read file";
        return result;
    }
    result.text.resize(static_cast<std::size_t>(size));
    if (size > 0) in.read(result.text.data(), static_cast<std::streamsize>(size));
    const std::streamsize got = in.gcount();
    if (got < 0 || (static_cast<std::size_t>(got) != result.text.size() && !in.eof())) {
        result.error = "short read";
        result.text.clear();
        return result;
    }
    result.text.resize(static_cast<std::size_t>(got));
    if (result.text.find('\0') != std::string::npos) {
        result.binary = true;
        result.text.clear();
        return result;
    }
    result.ok = true;
    return result;
}

// Scan every text file of every mod inside `workspace` for `query` (literal
// or ECMAScript regex) and return up to `caps.max_hits` hits in scan order:
// mods in `mod_paths` order, files in recursive_directory_iterator order,
// matches left to right.  Read-only; never follows symlinks and never scans
// outside `workspace`.  See the header comment for scope/caps.
inline WorkspaceSearchResult run_workspace_search(const std::string& workspace, const std::vector<std::string>& mod_paths,
                                                  const std::string& query, bool regex_mode, bool case_sensitive,
                                                  const SearchCaps& caps = SearchCaps{}) {
    WorkspaceSearchResult result;
    if (query.empty()) {
        result.ok = false;
        result.error = "empty query";
        result.error_code = "empty_query";
        return result;
    }
    if (regex_mode) {
        try {
            const std::regex probe(query, regex_flags(case_sensitive));
            (void)probe;
        } catch (const std::regex_error& e) {
            result.ok = false;
            result.error = regex_error_message(e);
            result.error_code = regex_error_code(e);
            return result;
        }
    }
    std::error_code ec;
    const search_fs::path ws = search_fs::weakly_canonical(search_fs::u8path(workspace), ec);
    if (ec || !search_fs::is_directory(ws, ec)) {
        result.ok = false;
        result.error = "workspace not found";
        result.error_code = "workspace";
        return result;
    }
    bool stop_all = false;
    for (const std::string& mod_path : mod_paths) {
        if (stop_all) break;
        std::error_code mec;
        const search_fs::path mod = search_fs::weakly_canonical(search_fs::u8path(mod_path), mec);
        if (mec || !search_fs::is_directory(mod, mec)) continue;
        const search_fs::path rel_mod = mod.lexically_relative(ws);
        bool inside = !rel_mod.empty();
        if (inside && rel_mod != ".") {
            const std::string rel = rel_mod.generic_u8string();
            if (rel == ".." || rel.rfind("../", 0) == 0) inside = false;
        }
        if (!inside) {
            result.skipped_outside++;
            continue;
        }
        const std::string mod_label = rel_mod == "." ? mod.filename().u8string() : rel_mod.generic_u8string();
        bool mod_matched = false;
        std::error_code it_ec;
        for (search_fs::recursive_directory_iterator it(mod, search_fs::directory_options::skip_permission_denied, it_ec), end;
             it != end && !stop_all; it.increment(it_ec)) {
            if (it_ec) break;
            std::error_code entry_ec;
            if (it->is_symlink(entry_ec) || entry_ec) continue;
            if (it->is_directory(entry_ec)) {
                if (search_dir_skipped(it->path().filename().u8string())) it.disable_recursion_pending();
                continue;
            }
            if (!it->is_regular_file(entry_ec)) continue;
            if (!search_extension_allowed(it->path().generic_u8string())) continue;
            if (result.files_scanned >= caps.max_files) {
                result.truncated = true;
                stop_all = true;
                break;
            }
            SearchFileRead read = read_search_text_file(it->path(), caps.max_file_bytes);
            if (read.too_large) {
                result.skipped_large++;
                result.truncated = true;
                continue;
            }
            if (read.binary) {
                result.skipped_binary++;
                continue;
            }
            if (!read.ok) {
                result.skipped_unreadable++;
                result.truncated = true;
                continue;
            }
            if (result.bytes_scanned + read.text.size() > caps.max_total_bytes) {
                result.truncated = true;
                stop_all = true;
                break;
            }
            const std::size_t remaining = caps.max_hits - result.hits.size();
            const std::size_t want = remaining + 1;  // one extra detects an overflow
            std::vector<Match> matches;
            if (regex_mode) {
                RegexMatches rm = regex_find_matches(read.text, query, case_sensitive, want);
                if (!rm.ok) {
                    result.ok = false;
                    result.error = std::move(rm.error);
                    result.error_code = std::move(rm.error_code);
                    result.hits.clear();
                    result.files_matched = 0;
                    result.mods_matched = 0;
                    return result;
                }
                matches = std::move(rm.matches);
            } else {
                matches = find_matches_capped(read.text, query, case_sensitive, want, nullptr);
            }
            result.files_scanned++;
            result.bytes_scanned += read.text.size();
            if (matches.empty()) continue;
            const bool overflow = matches.size() > remaining;
            const std::size_t take = std::min(matches.size(), remaining);
            const std::vector<std::size_t> offsets = line_offsets(read.text);
            bool file_matched = false;
            for (std::size_t k = 0; k < take; ++k) {
                const Match& m = matches[k];
                const std::size_t line_start = m.line < offsets.size() ? offsets[m.line] : read.text.size();
                std::size_t line_end = m.line + 1 < offsets.size() ? offsets[m.line + 1] : read.text.size();
                if (line_end > line_start && read.text[line_end - 1] == '\n') --line_end;
                const std::string line = read.text.substr(line_start, line_end - line_start);
                SearchHit hit;
                hit.mod_path = mod_path;
                hit.mod_label = mod_label;
                std::error_code rel_ec;
                hit.file = search_fs::relative(it->path(), mod, rel_ec).generic_u8string();
                if (rel_ec || hit.file.empty()) hit.file = it->path().filename().u8string();
                hit.line = m.line;
                hit.column = m.start >= line_start ? m.start - line_start : 0;
                hit.length = m.length;
                hit.snippet = make_search_snippet(line, hit.column);
                result.hits.push_back(std::move(hit));
                if (!file_matched) {
                    file_matched = true;
                    result.files_matched++;
                }
                if (!mod_matched) {
                    mod_matched = true;
                    result.mods_matched++;
                }
            }
            if (overflow) {
                result.truncated = true;
                stop_all = true;
                break;
            }
        }
        if (it_ec) result.truncated = true;
    }
    return result;
}

// UI-agnostic multi-file search panel state for the Files tab.
// `ran` separates "not searched yet" from "searched with 0 hits"; `selected`
// is the clicked result row; `notice`/`notice_error`/`notice_warn` carry the
// action feedback shown next to the query row (empty query, invalid regex,
// truncated warning, ...).  `result` is replaced by each search; `reset_search`
// runs on workspace rescans.
struct SearchState {
    bool open = false;
    bool focus_query = false;  // one-shot: focus the query input
    std::string query;
    bool regex_mode = false;
    bool case_sensitive = false;
    bool ran = false;          // a search has completed (ok or error) since the last reset
    WorkspaceSearchResult result;
    int selected = -1;         // selected result row (visual index into result.hits)
    std::string notice;        // feedback for the query row
    bool notice_error = false;
    bool notice_warn = false;
};

inline void reset_search(SearchState& search) { search = SearchState{}; }

inline void open_search(SearchState& search) {
    search.open = true;
    search.focus_query = true;
}

// Close (collapse) the panel; query/toggles/results are kept so reopening
// shows the previous search, `focus_query` clears.  Workspace rescans call
// reset_search() instead.
inline void close_search(SearchState& search) {
    search.open = false;
    search.focus_query = false;
}

}  // namespace editor
