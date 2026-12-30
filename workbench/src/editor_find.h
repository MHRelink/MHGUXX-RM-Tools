// Pure find / jump-to-line / copy-plan helpers for the RM Workbench editors.
//
// No ImGui / SDL / filesystem dependencies: `--self-test` asserts line offsets,
// match finding (ASCII case folding, UTF-8 safe), tab-expansion mapping, line
// number parsing/clamping, the shared `FindState` transitions and the copy
// guard; the Files / Manifest tabs in main.cpp feed the results into the find
// bar, the highlighted/plain preview overlay and the editable InputText.
//
// Model:
//   * `find_matches(text, query, case_sensitive)` scans the buffer as bytes.
//     Case folding is ASCII-only ("A"-"Z", matching the workbench's existing
//     `lower()`): bytes >= 0x80 are never modified, so UTF-8 sequences are
//     never split or mis-compared; non-ASCII letters compare byte-exact.
//   * Matches are non-overlapping, left to right ("aa" in "aaaa" -> 0, 2).
//   * `line_offsets(text)` mirrors `split_lines()`: empty text has one line,
//     each '\n' starts a new line (a trailing '\n' therefore yields a final
//     empty line). Offsets are byte offsets into `text`.
//   * `FindState` holds the UI-agnostic find bar / jump / copy-feedback state:
//     query + case flag, current match index, cached matches, jump target line
//     and one-shot scroll/selection requests consumed by the UI.
#pragma once

#include <algorithm>
#include <cstddef>
#include <string>
#include <vector>

#include "syntax_highlight.h"  // editor::detail::utf8_step

namespace editor {

struct Match {
    std::size_t start = 0;   // byte offset into the searched text
    std::size_t length = 0;  // match length in bytes (== query.size())
    std::size_t line = 0;    // 0-based line index containing `start`
};

// Start byte offset of each display line (at least {0}; ascending; <= text.size()).
inline std::vector<std::size_t> line_offsets(const std::string& text) {
    std::vector<std::size_t> offsets{0};
    for (std::size_t i = 0; i < text.size(); ++i) {
        if (text[i] == '\n') offsets.push_back(i + 1);
    }
    return offsets;
}

// Number of display lines (>= 1), matching split_lines(text).size().
inline std::size_t line_count(const std::string& text) { return line_offsets(text).size(); }

// 0-based line index containing byte `offset` (clamped to the last line when
// `offset` is beyond the text; an empty `offsets` vector maps to line 0).
inline std::size_t line_of_offset(const std::vector<std::size_t>& offsets, std::size_t offset) {
    if (offsets.empty()) return 0;
    std::size_t lo = 0;
    std::size_t hi = offsets.size();
    while (lo < hi) {
        const std::size_t mid = lo + (hi - lo) / 2;
        if (offsets[mid] <= offset) lo = mid + 1;
        else hi = mid;
    }
    return lo == 0 ? 0 : lo - 1;
}

// ASCII-only case fold. Bytes >= 0x80 are untouched, so this is UTF-8 safe.
inline unsigned char fold_ascii(unsigned char c) {
    return (c >= 'A' && c <= 'Z') ? static_cast<unsigned char>(c - 'A' + 'a') : c;
}

// True when `query` matches `text` starting at byte `pos`.
inline bool match_at(const std::string& text, std::size_t pos, const std::string& query, bool case_sensitive) {
    if (query.empty() || pos > text.size() || query.size() > text.size() - pos) return false;
    if (case_sensitive) return text.compare(pos, query.size(), query) == 0;
    for (std::size_t i = 0; i < query.size(); ++i) {
        if (fold_ascii(static_cast<unsigned char>(text[pos + i])) != fold_ascii(static_cast<unsigned char>(query[i]))) return false;
    }
    return true;
}

// All non-overlapping matches left to right. Empty query or query longer than
// text -> no matches. `line` is the line containing the match start; queries
// containing '\n' are matched over the whole text (the UI's single-line query
// input cannot contain one, but the helper is general).
inline std::vector<Match> find_matches(const std::string& text, const std::string& query, bool case_sensitive) {
    std::vector<Match> matches;
    if (query.empty() || query.size() > text.size()) return matches;
    const std::vector<std::size_t> offsets = line_offsets(text);
    std::size_t line = 0;
    for (std::size_t pos = 0; pos + query.size() <= text.size();) {
        if (!match_at(text, pos, query, case_sensitive)) {
            ++pos;
            continue;
        }
        while (line + 1 < offsets.size() && offsets[line + 1] <= pos) ++line;
        matches.push_back(Match{pos, query.size(), line});
        pos += query.size();
    }
    return matches;
}

// Same tab expansion as editor::expand_tabs (tab_width-column stops, UTF-8
// codepoints count as one column), additionally recording for every raw byte
// offset 0..line.size() the byte offset in the expanded string. `map` is
// monotonic (non-decreasing), map.front()==0 and map.back()==expanded.size();
// offsets inside a multi-byte sequence map to that sequence's start. Used by
// the preview to project raw-buffer match offsets onto the tab-expanded line.
inline std::string expand_tabs_mapped(const std::string& line, int tab_width, std::vector<std::size_t>& map) {
    if (tab_width < 1) tab_width = 1;
    map.assign(line.size() + 1, 0);
    std::string out;
    out.reserve(line.size() + 8);
    int col = 0;
    std::size_t i = 0;
    while (i < line.size()) {
        map[i] = out.size();
        if (line[i] == '\t') {
            const int spaces = tab_width - (col % tab_width);
            out.append(static_cast<std::size_t>(spaces), ' ');
            col += spaces;
            ++i;
        } else {
            const std::size_t next = detail::utf8_step(line, i);
            const std::size_t start = out.size();
            for (std::size_t k = i; k < next; ++k) map[k] = start;
            out.append(line, i, next - i);
            ++col;
            i = next;
        }
    }
    map[line.size()] = out.size();
    return out;
}

// --------------------------------------------------------------------------- jump-to-line

enum class JumpStatus { Empty, Invalid, Ok, Clamped };

struct LineJump {
    JumpStatus status = JumpStatus::Empty;
    std::size_t line = 0;       // 0-based target line (valid for Ok / Clamped)
    std::size_t requested = 0;  // parsed 1-based line (Ok) or saturated marker (Clamped overflow)
    std::size_t total = 0;      // number of lines in the text
};

// Parse `input` as a 1-based line number: optional surrounding spaces/tabs, an
// optional leading ':' (the `:123` shorthand), then decimal digits. Empty
// (or whitespace-only) input -> Empty. Missing digits, a bare ':', a sign,
// trailing junk, 0 or a value overflowing size_t -> Invalid. A value larger
// than the line count clamps to the last line (Clamped); the preview/editor
// still jump there and the UI reports the clamping.
inline LineJump resolve_jump_line(const std::string& text, const std::string& input) {
    LineJump jump;
    jump.total = line_count(text);
    std::size_t i = 0;
    auto skip_ws = [&] {
        while (i < input.size() && (input[i] == ' ' || input[i] == '\t')) ++i;
    };
    skip_ws();
    if (i >= input.size()) return jump;  // Empty
    if (input[i] == ':') {
        ++i;
        skip_ws();
    }
    if (i >= input.size()) {
        jump.status = JumpStatus::Invalid;  // ":" alone
        return jump;
    }
    const std::size_t digits_start = i;
    std::size_t value = 0;
    bool overflow = false;
    const std::size_t kMaxSize = static_cast<std::size_t>(-1);
    while (i < input.size() && input[i] >= '0' && input[i] <= '9') {
        const unsigned digit = static_cast<unsigned>(input[i] - '0');
        if (value > (kMaxSize - digit) / 10) overflow = true;
        else value = value * 10 + digit;
        ++i;
    }
    if (i == digits_start) {
        jump.status = JumpStatus::Invalid;  // no digits (e.g. "-1", "abc", ":x")
        return jump;
    }
    skip_ws();
    if (i != input.size()) {
        jump.status = JumpStatus::Invalid;  // trailing junk (e.g. "12x", "1 2")
        return jump;
    }
    if (overflow || value > jump.total) {
        jump.status = JumpStatus::Clamped;
        jump.line = jump.total - 1;
        jump.requested = overflow ? jump.total + 1 : value;
        return jump;
    }
    if (value == 0) {
        jump.status = JumpStatus::Invalid;  // lines are 1-based
        return jump;
    }
    jump.status = JumpStatus::Ok;
    jump.line = value - 1;
    jump.requested = value;
    return jump;
}

// --------------------------------------------------------------------------- copy guard

enum class CopyStatus { Empty, RefusedBinary, Ok };

struct CopyPlan {
    CopyStatus status = CopyStatus::Empty;
    std::size_t bytes = 0;  // bytes that would be copied (Ok only)
};

// Decide whether `content` may be put on the clipboard: never copy empty
// content and never copy binary content containing an embedded NUL byte (the
// `file_preview` placeholder for binary/unreadable files is never passed here;
// callers pass the actual buffer/loaded text). UTF-8 text (including CJK) is
// fine: only NUL is rejected.
inline CopyPlan plan_copy(const std::string& content) {
    if (content.empty()) return CopyPlan{};
    if (content.find('\0') != std::string::npos) return CopyPlan{CopyStatus::RefusedBinary, 0};
    return CopyPlan{CopyStatus::Ok, content.size()};
}

// --------------------------------------------------------------------------- shared UI state

// UI-agnostic find / jump / copy-feedback state for one editor context (the
// Files pane and the Manifest pane each own one). `matches` is derived from
// (text, query, case_sensitive) by refresh_find(); the UI calls that every
// frame before drawing the bar/preview and after any query edit.
struct FindState {
    bool open = false;           // find bar visible
    bool focus_query = false;    // one-shot: focus + select the query input
    std::string query;
    bool case_sensitive = false;
    int current = -1;            // index into `matches`; -1 = none / cleared by jump
    std::vector<Match> matches;  // cached by refresh_find()
    std::string applied_query;   // query/case the cached matches were built for
    bool applied_case = false;

    // Preview overlay state.
    long highlight_line = -1;    // jump target line (0-based) or -1
    long scroll_line = -1;       // one-shot: preview scrolls to this line (0-based)
    bool scroll_to_match = false;  // one-shot: preview scrolls to matches[current]

    // Editable InputText selection request (bytes; -1 = none). Set by
    // step_find / jump_find; consumed (and cleared) by the editor pane.
    long select_start = -1;
    long select_end = -1;

    // Jump input + feedback. jump_level: 0 ok, 1 clamped/warning, 2 error.
    std::string jump_input;
    std::string jump_message;
    int jump_level = 0;

    // Copy feedback: "已复制全部 · N 字节" / "已复制路径" / refusal message.
    std::string copy_notice;
    bool copy_notice_error = false;
};

// Forget everything (file switch / reload / mod switch / workspace rescan).
inline void reset_find(FindState& find) { find = FindState{}; }

// Open the find bar and request keyboard focus on the query input. The query
// and current match are kept so Ctrl+F resumes the previous search; a jump
// highlight/feedback from before is replaced by the search mode.
inline void open_find(FindState& find) {
    find.open = true;
    find.focus_query = true;
    find.highlight_line = -1;
    find.scroll_line = -1;
    find.scroll_to_match = !find.query.empty();
    find.jump_message.clear();
    find.jump_level = 0;
    find.select_start = -1;
    find.select_end = -1;
}

// Close the find bar (Esc / close button): match highlights and jump
// highlight/feedback clear; query and current index are kept for the next
// Ctrl+F. Copy feedback is left untouched.
inline void close_find(FindState& find) {
    find.open = false;
    find.focus_query = false;
    find.highlight_line = -1;
    find.scroll_line = -1;
    find.scroll_to_match = false;
    find.jump_message.clear();
    find.jump_level = 0;
    find.select_start = -1;
    find.select_end = -1;
}

// Recompute matches for `text`; returns the match count.
//   * query or case flag changed: current resets to the first match (or -1),
//     the jump highlight/feedback clears and (when open and matches exist) the
//     preview is asked to scroll to the new current match.
//   * only the text changed: the current index is kept when still valid (or
//     stays -1 when a jump cleared it); it is never forced to 0, so jump
//     targets survive edits that do not change the query.
inline std::size_t refresh_find(FindState& find, const std::string& text) {
    const bool query_changed = find.query != find.applied_query || find.case_sensitive != find.applied_case;
    find.applied_query = find.query;
    find.applied_case = find.case_sensitive;
    find.matches = find_matches(text, find.query, find.case_sensitive);
    if (query_changed) {
        find.current = find.matches.empty() ? -1 : 0;
        find.highlight_line = -1;
        find.scroll_line = -1;
        find.scroll_to_match = find.open && !find.matches.empty();
        find.jump_message.clear();
        find.jump_level = 0;
        find.select_start = -1;
        find.select_end = -1;
    } else if (find.matches.empty()) {
        find.current = -1;
    } else if (find.current >= static_cast<int>(find.matches.size())) {
        find.current = 0;
    }
    return find.matches.size();
}

// Move to the next (delta > 0) or previous (delta < 0) match, wrapping around;
// from a cleared current (-1) next picks the first match and previous the last.
// Refreshes matches first. Sets scroll_to_match, clears jump highlight/scroll,
// and queues the editable-editor selection (select_start/select_end) for the
// match. Returns false (current = -1, nothing queued) when there are no matches.
inline bool step_find(FindState& find, const std::string& text, int delta) {
    const std::size_t count = refresh_find(find, text);
    if (count == 0) {
        find.current = -1;
        find.select_start = -1;
        find.select_end = -1;
        return false;
    }
    const int n = static_cast<int>(count);
    int cur = find.current;
    if (cur < 0 || cur >= n) cur = delta > 0 ? 0 : n - 1;
    else if (delta > 0) cur = (cur + 1) % n;
    else cur = (cur - 1 + n) % n;
    find.current = cur;
    find.scroll_to_match = true;
    find.highlight_line = -1;
    find.scroll_line = -1;
    find.jump_message.clear();
    find.jump_level = 0;
    const Match& match = find.matches[static_cast<std::size_t>(cur)];
    find.select_start = static_cast<long>(match.start);
    find.select_end = static_cast<long>(match.start + match.length);
    return true;
}

// Jump to the line described by `input` (":123" or "123"). On Ok / Clamped:
// the line is highlighted and scrolled to in the preview, the current match
// selection clears (matches/query are kept), and the editable-editor selection
// is queued at the line start. Empty/Invalid input changes neither highlight
// nor current match; the returned status lets the UI report the error.
inline LineJump jump_find(FindState& find, const std::string& text, const std::string& input) {
    find.jump_input = input;
    const LineJump jump = resolve_jump_line(text, input);
    if (jump.status == JumpStatus::Ok || jump.status == JumpStatus::Clamped) {
        find.highlight_line = static_cast<long>(jump.line);
        find.scroll_line = static_cast<long>(jump.line);
        find.scroll_to_match = false;
        find.current = -1;  // jump clears the current-match selection, keeps the matches
        const std::vector<std::size_t> offsets = line_offsets(text);
        const std::size_t at = offsets.empty() ? 0 : offsets[std::min(jump.line, offsets.size() - 1)];
        find.select_start = static_cast<long>(at);
        find.select_end = static_cast<long>(at);
    } else {
        find.select_start = -1;
        find.select_end = -1;
    }
    return jump;
}

// Find-bar count label "n/m": 1-based current match / total matches. Empty
// query or zero matches -> "0/0"; when a jump cleared the current selection
// while matches still exist -> "0/m" (no current match selected).
inline std::string count_label(const FindState& find) {
    const std::size_t total = find.matches.size();
    if (total == 0) return "0/0";
    if (find.current < 0 || static_cast<std::size_t>(find.current) >= total) return "0/" + std::to_string(total);
    return std::to_string(find.current + 1) + "/" + std::to_string(total);
}

}  // namespace editor
