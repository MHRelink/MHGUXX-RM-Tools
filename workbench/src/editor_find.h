// Pure find / replace / jump-to-line / copy-plan helpers for the RM Workbench
// editors.
//
// No ImGui / SDL / filesystem dependencies: `--self-test` asserts line offsets,
// match finding (ASCII case folding, UTF-8 safe), regex matching / replacement
// expansion / replace-current / replace-all, tab-expansion mapping, line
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
//   * Regex mode (the `正则` toggle) uses ECMAScript `std::regex` over the raw
//     UTF-8 bytes: no multiline/dotall flags (`^`/`$` anchor the whole text,
//     `.` matches one byte, `\w`/`\d`/`\b` are ASCII), `icase` when the case
//     toggle is off (ASCII folding; non-ASCII bytes compare exactly).  Invalid
//     patterns never throw out of the helpers: `ok=false` + `error`/`code`.
//   * Matches are capped at `kMaxFindMatches` (5000) in literal and regex
//     mode; `truncated`/`matches_truncated` reports that more matches exist.
//     Replace-all refuses to run when the capped match set is truncated so a
//     partial replacement can never happen.
//   * Replacement: literal mode inserts the text verbatim (no `$` expansion).
//     Regex mode expands `$1`..`$9` (single-digit capture groups), `$&` (whole
//     match) and `$$` (literal `$`); any other `$` sequence (`$0`, `$x`,
//     dangling `$`, `$n` past the capture count) is rejected before editing.
//     An empty replacement is valid (deletion); zero-width regex matches are
//     handled safely (insert at the match position, advance past the inserted
//     text / one byte) and never loop.
//   * `FindState` holds the UI-agnostic find bar / replace / jump /
//     copy-feedback state: query + case + regex flags, replacement text,
//     current match index, cached matches, regex error, replace feedback,
//     jump target line and one-shot scroll/selection requests consumed by the
//     UI.
#pragma once

#include <algorithm>
#include <cstddef>
#include <regex>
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

// All non-overlapping matches left to right, optionally capped: stops after
// `max_matches` items and sets `*truncated` when at least one further match
// exists. Empty query or query longer than text -> no matches. `line` is the
// line containing the match start; queries containing '\n' are matched over
// the whole text (the UI's single-line query input cannot contain one, but the
// helper is general).
inline std::vector<Match> find_matches_capped(const std::string& text, const std::string& query, bool case_sensitive,
                                              std::size_t max_matches, bool* truncated = nullptr) {
    std::vector<Match> matches;
    if (truncated) *truncated = false;
    if (query.empty() || query.size() > text.size()) return matches;
    const std::vector<std::size_t> offsets = line_offsets(text);
    std::size_t line = 0;
    for (std::size_t pos = 0; pos + query.size() <= text.size();) {
        if (!match_at(text, pos, query, case_sensitive)) {
            ++pos;
            continue;
        }
        if (matches.size() >= max_matches) {
            if (truncated) *truncated = true;
            break;
        }
        while (line + 1 < offsets.size() && offsets[line + 1] <= pos) ++line;
        matches.push_back(Match{pos, query.size(), line});
        pos += query.size();
    }
    return matches;
}

// Uncapped convenience wrapper (matches the pre-replace API/behavior exactly).
inline std::vector<Match> find_matches(const std::string& text, const std::string& query, bool case_sensitive) {
    return find_matches_capped(text, query, case_sensitive, static_cast<std::size_t>(-1));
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

// --------------------------------------------------------------------------- regex + replace
//
// Regex mode uses ECMAScript `std::regex` (the same grammar as JavaScript)
// over the raw UTF-8 bytes: no multiline / dotall flags, so `^` / `$` anchor
// the whole buffer, `.` matches one byte (a CJK character is three bytes),
// and `\w` / `\d` / `\b` are ASCII.  `icase` (case toggle off) folds ASCII
// letters only; non-ASCII bytes compare exactly, like the literal finder.
// Literal UTF-8 patterns (e.g. `中文`, `[一-龥]` byte sequences) match their
// exact bytes.  Invalid patterns and match-time `std::regex_error`s (e.g.
// error_complexity) are caught and reported, never thrown to the UI; the
// buffer is left untouched on any error.  Note: std::regex has no timeout, so
// a catastrophically backtracking pattern can still stall a frame; see the
// workbench README limits.

inline constexpr std::size_t kMaxFindMatches = 5000;

// Symbolic name for a std::regex error code (stable token for logs/self-test;
// the human message from what() is platform-specific).
inline std::string regex_error_code(const std::regex_error& e) {
    switch (e.code()) {
        case std::regex_constants::error_collate: return "error_collate";
        case std::regex_constants::error_ctype: return "error_ctype";
        case std::regex_constants::error_escape: return "error_escape";
        case std::regex_constants::error_backref: return "error_backref";
        case std::regex_constants::error_brack: return "error_brack";
        case std::regex_constants::error_paren: return "error_paren";
        case std::regex_constants::error_brace: return "error_brace";
        case std::regex_constants::error_badbrace: return "error_badbrace";
        case std::regex_constants::error_range: return "error_range";
        case std::regex_constants::error_space: return "error_space";
        case std::regex_constants::error_badrepeat: return "error_badrepeat";
        case std::regex_constants::error_complexity: return "error_complexity";
        case std::regex_constants::error_stack: return "error_stack";
        default: return "error_unknown";
    }
}

// "<code>: <what()>" (or just the code when what() is empty).
inline std::string regex_error_message(const std::regex_error& e) {
    const std::string code = regex_error_code(e);
    const char* what = e.what();
    if (what && *what) return code + ": " + what;
    return code;
}

inline std::regex_constants::syntax_option_type regex_flags(bool case_sensitive) {
    std::regex_constants::syntax_option_type flags = std::regex_constants::ECMAScript;
    if (!case_sensitive) flags |= std::regex_constants::icase;
    return flags;
}

struct RegexMatches {
    bool ok = true;
    bool truncated = false;  // more than max_matches matches exist
    std::string error;
    std::string error_code;
    std::vector<Match> matches;
};

// Regex matches (non-overlapping, left to right) as Match{start,length,line}.
// Empty pattern -> no matches (same as literal empty query).  Zero-width
// matches (e.g. `^`, `a*`, `\b`) are included with length 0; iteration is
// driven by std::regex_iterator, which advances one byte after an empty match,
// so it always terminates.  `truncated` is set only when a (max_matches+1)-th
// match exists.
inline RegexMatches regex_find_matches(const std::string& text, const std::string& pattern, bool case_sensitive,
                                       std::size_t max_matches = kMaxFindMatches) {
    RegexMatches result;
    if (pattern.empty()) return result;
    try {
        const std::regex re(pattern, regex_flags(case_sensitive));
        const std::vector<std::size_t> offsets = line_offsets(text);
        std::regex_iterator<std::string::const_iterator> it(text.begin(), text.end(), re);
        const std::regex_iterator<std::string::const_iterator> end;
        for (; it != end; ++it) {
            if (result.matches.size() >= max_matches) {
                result.truncated = true;
                break;
            }
            const std::match_results<std::string::const_iterator>& m = *it;
            Match match;
            match.start = static_cast<std::size_t>(m.position(0));
            match.length = static_cast<std::size_t>(m.length(0));
            match.line = line_of_offset(offsets, match.start);
            result.matches.push_back(match);
        }
    } catch (const std::regex_error& e) {
        result.ok = false;
        result.truncated = false;
        result.error = regex_error_message(e);
        result.error_code = regex_error_code(e);
        result.matches.clear();
    }
    return result;
}

// One regex match with its capture texts: groups[0] = whole match, groups[g] =
// capture group g (1-based).  Used by replacement expansion.
struct RegexHit {
    Match match;
    std::vector<std::string> groups;
};

struct RegexHits {
    bool ok = true;
    bool truncated = false;
    std::string error;
    std::string error_code;
    std::vector<RegexHit> hits;
};

inline RegexHits regex_find_hits(const std::string& text, const std::string& pattern, bool case_sensitive,
                                 std::size_t max_hits) {
    RegexHits result;
    if (pattern.empty()) return result;
    try {
        const std::regex re(pattern, regex_flags(case_sensitive));
        const std::vector<std::size_t> offsets = line_offsets(text);
        std::regex_iterator<std::string::const_iterator> it(text.begin(), text.end(), re);
        const std::regex_iterator<std::string::const_iterator> end;
        for (; it != end; ++it) {
            if (result.hits.size() >= max_hits) {
                result.truncated = true;
                break;
            }
            const std::match_results<std::string::const_iterator>& m = *it;
            RegexHit hit;
            hit.match.start = static_cast<std::size_t>(m.position(0));
            hit.match.length = static_cast<std::size_t>(m.length(0));
            hit.match.line = line_of_offset(offsets, hit.match.start);
            hit.groups.reserve(m.size());
            for (std::size_t g = 0; g < m.size(); ++g) hit.groups.push_back(m.str(g));
            result.hits.push_back(std::move(hit));
        }
    } catch (const std::regex_error& e) {
        result.ok = false;
        result.truncated = false;
        result.error = regex_error_message(e);
        result.error_code = regex_error_code(e);
        result.hits.clear();
    }
    return result;
}

// Replacement templates in regex mode: `$1`..`$9` (single-digit capture
// groups), `$&` (whole match) and `$$` (literal '$').  Everything else is
// literal.  Any other `$` sequence is rejected before any edit: a dangling
// '$', `$0`, `$x`, or `$n` with n larger than the pattern's capture count.
// `groups` is the capture-group count (std::regex::mark_count()).
inline bool validate_replacement(const std::string& tmpl, std::size_t groups, std::string& error) {
    for (std::size_t i = 0; i < tmpl.size(); ++i) {
        if (tmpl[i] != '$') continue;
        if (i + 1 >= tmpl.size()) {
            error = "dangling '$' at end of replacement";
            return false;
        }
        const char c = tmpl[i + 1];
        if (c == '$' || c == '&') {
            ++i;
            continue;
        }
        if (c >= '1' && c <= '9') {
            const std::size_t g = static_cast<std::size_t>(c - '0');
            if (g > groups) {
                error = "group $" + std::to_string(g) + " exceeds the pattern's " + std::to_string(groups) + " capture group(s)";
                return false;
            }
            ++i;
            continue;
        }
        error = "unsupported '$" + std::string(1, c) + "' (use $1-$9, $& or $$)";
        return false;
    }
    return true;
}

// Expand an already-validated replacement template against one match's groups
// (groups[0] = whole match).  Out-of-range group references expand to nothing
// (validate_replacement prevents them for regex mode).
inline std::string expand_replacement(const std::string& tmpl, const std::vector<std::string>& groups) {
    std::string out;
    out.reserve(tmpl.size() + 16);
    for (std::size_t i = 0; i < tmpl.size(); ++i) {
        if (tmpl[i] != '$' || i + 1 >= tmpl.size()) {
            out += tmpl[i];
            continue;
        }
        const char c = tmpl[i + 1];
        if (c == '$') {
            out += '$';
            ++i;
        } else if (c == '&') {
            if (!groups.empty()) out += groups[0];
            ++i;
        } else if (c >= '1' && c <= '9') {
            const std::size_t index = static_cast<std::size_t>(c - '0');
            if (index < groups.size()) out += groups[index];
            ++i;
        } else {
            out += tmpl[i];
        }
    }
    return out;
}

// Result of a replace-current / replace-all action.  On failure `ok=false`,
// `text` is the unchanged original, `count=0` and `error` explains why.
struct ReplaceOutcome {
    bool ok = false;
    std::string text;                 // resulting text (unchanged original on failure)
    std::size_t count = 0;            // replacements performed
    long next_current = -1;           // index into the matches of `text` (-1 = no current match)
    bool matches_truncated = false;   // matches of `text` exceed kMaxFindMatches
    bool truncated = false;           // replace-all refused: > max_matches matches
    std::string error;
};

// Match set for a query in literal or regex mode, capped at max_matches.
struct MatchSet {
    bool ok = true;
    bool truncated = false;
    std::string error;
    std::string error_code;
    std::vector<Match> matches;
};

inline MatchSet match_set(const std::string& text, const std::string& query, bool case_sensitive, bool regex_mode,
                          std::size_t max_matches = kMaxFindMatches) {
    MatchSet set;
    if (query.empty()) return set;
    if (regex_mode) {
        RegexMatches rm = regex_find_matches(text, query, case_sensitive, max_matches);
        set.ok = rm.ok;
        set.truncated = rm.truncated;
        set.error = std::move(rm.error);
        set.error_code = std::move(rm.error_code);
        set.matches = std::move(rm.matches);
    } else {
        set.matches = find_matches_capped(text, query, case_sensitive, max_matches, &set.truncated);
    }
    return set;
}

// Replace the current match (`current` is a 0-based index into the match list;
// < 0 means the first match) with `replacement` and report the next current
// match in the edited text, so `替换` advances:
//   * non-empty match: the next match starting at/after `start + repl.size()`;
//   * zero-width match: the next match starting at/after
//     `start + max(repl.size(), 1)` (so an identical/empty replacement cannot
//     stick on the same position, and `^`/`a*` can never loop).
// `next_current` is -1 when no match remains at/after that position; the
// caller can then reset/show 0/N (wrapping on the next explicit step).
// Literal mode inserts `replacement` verbatim (`$` has no special meaning);
// regex mode validates/expands the template and rejects invalid templates
// before touching the text.  UTF-8 is preserved: edits happen at byte offsets
// of complete matches/capture groups; literal UTF-8 patterns match whole
// bytes.  Regex `.` is byte-oriented (see the header comment).
inline ReplaceOutcome replace_current_match(const std::string& text, const std::string& query, bool case_sensitive, bool regex_mode,
                                            const std::string& replacement, long current,
                                            std::size_t max_matches = kMaxFindMatches) {
    ReplaceOutcome out;
    out.text = text;
    if (query.empty()) {
        out.error = "empty query";
        return out;
    }
    std::size_t start = 0;
    std::size_t length = 0;
    std::string repl;
    if (regex_mode) {
        try {
            const std::regex re(query, regex_flags(case_sensitive));
            std::string tpl_error;
            if (!validate_replacement(replacement, re.mark_count(), tpl_error)) {
                out.error = "invalid replacement template: " + tpl_error;
                return out;
            }
        } catch (const std::regex_error& e) {
            out.error = regex_error_message(e);
            return out;
        }
        RegexHits hits = regex_find_hits(text, query, case_sensitive, max_matches);
        if (!hits.ok) {
            out.error = hits.error;
            return out;
        }
        if (hits.hits.empty()) {
            out.error = "no matches";
            return out;
        }
        const std::size_t index = current < 0 ? 0 : static_cast<std::size_t>(current);
        if (index >= hits.hits.size()) {
            out.error = "current match out of range";
            return out;
        }
        start = hits.hits[index].match.start;
        length = hits.hits[index].match.length;
        repl = expand_replacement(replacement, hits.hits[index].groups);
    } else {
        bool truncated = false;
        const std::vector<Match> matches = find_matches_capped(text, query, case_sensitive, max_matches, &truncated);
        if (matches.empty()) {
            out.error = "no matches";
            return out;
        }
        const std::size_t index = current < 0 ? 0 : static_cast<std::size_t>(current);
        if (index >= matches.size()) {
            out.error = "current match out of range";
            return out;
        }
        start = matches[index].start;
        length = matches[index].length;
        repl = replacement;
    }
    out.text = text.substr(0, start) + repl + text.substr(start + length);
    out.count = 1;
    const MatchSet after = match_set(out.text, query, case_sensitive, regex_mode, max_matches);
    out.matches_truncated = after.truncated;
    out.next_current = -1;
    if (after.ok) {
        const std::size_t new_pos = start + (length == 0 ? std::max<std::size_t>(repl.size(), 1) : repl.size());
        for (std::size_t k = 0; k < after.matches.size(); ++k) {
            if (after.matches[k].start >= new_pos) {
                out.next_current = static_cast<long>(k);
                break;
            }
        }
    }
    out.ok = true;
    return out;
}

// Replace every match in one step.  Literal and regex replacement are built
// from the original text + match list (no re-scanning of inserted text), so
// zero-width matches cannot loop and an inserted replacement is never matched
// again in the same pass.  When more than `max_matches` matches exist the
// whole action is refused (`truncated=true`, error, text unchanged) instead of
// applying a partial replacement.  Invalid regex/template and no-match cases
// also fail without changing the text.
inline ReplaceOutcome replace_all_matches(const std::string& text, const std::string& query, bool case_sensitive, bool regex_mode,
                                          const std::string& replacement, std::size_t max_matches = kMaxFindMatches) {
    ReplaceOutcome out;
    out.text = text;
    if (query.empty()) {
        out.error = "empty query";
        return out;
    }
    std::string output;
    output.reserve(text.size());
    std::size_t count = 0;
    if (regex_mode) {
        try {
            const std::regex re(query, regex_flags(case_sensitive));
            std::string tpl_error;
            if (!validate_replacement(replacement, re.mark_count(), tpl_error)) {
                out.error = "invalid replacement template: " + tpl_error;
                return out;
            }
        } catch (const std::regex_error& e) {
            out.error = regex_error_message(e);
            return out;
        }
        RegexHits hits = regex_find_hits(text, query, case_sensitive, max_matches);
        if (!hits.ok) {
            out.error = hits.error;
            return out;
        }
        if (hits.truncated) {
            out.truncated = true;
            out.error = "too many matches (limit " + std::to_string(max_matches) + ")";
            return out;
        }
        if (hits.hits.empty()) {
            out.error = "no matches";
            return out;
        }
        std::size_t cursor = 0;
        for (const RegexHit& hit : hits.hits) {
            output.append(text, cursor, hit.match.start - cursor);
            output += expand_replacement(replacement, hit.groups);
            cursor = hit.match.start + hit.match.length;
        }
        output.append(text, cursor, text.size() - cursor);
        count = hits.hits.size();
    } else {
        bool truncated = false;
        const std::vector<Match> matches = find_matches_capped(text, query, case_sensitive, max_matches, &truncated);
        if (truncated) {
            out.truncated = true;
            out.error = "too many matches (limit " + std::to_string(max_matches) + ")";
            return out;
        }
        if (matches.empty()) {
            out.error = "no matches";
            return out;
        }
        std::size_t cursor = 0;
        for (const Match& match : matches) {
            output.append(text, cursor, match.start - cursor);
            output += replacement;
            cursor = match.start + match.length;
        }
        output.append(text, cursor, text.size() - cursor);
        count = matches.size();
    }
    out.text = std::move(output);
    out.count = count;
    out.next_current = -1;
    const MatchSet after = match_set(out.text, query, case_sensitive, regex_mode, max_matches);
    out.matches_truncated = after.truncated;
    if (after.ok && !after.matches.empty()) out.next_current = 0;
    out.ok = true;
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

    // Regex + replace state (2026-12-31).  `regex_mode` switches both find and
    // replace to ECMAScript std::regex; `replace_text` is the replacement input
    // (literal in literal mode, `$1`/`$&`/`$$` template in regex mode).  An
    // invalid regex sets `regex_error`/`regex_error_code` and empties matches
    // (no edit is ever made); `matches_truncated` means the 5000-match cap was
    // hit; `replace_notice` is the replace-row feedback (green success / red
    // error, e.g. invalid template / read-only refusal / too many matches).
    bool regex_mode = false;
    std::string replace_text;
    bool applied_regex = false;
    std::string regex_error;
    std::string regex_error_code;
    bool matches_truncated = false;
    std::string replace_notice;
    bool replace_notice_error = false;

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
    find.replace_notice.clear();
    find.replace_notice_error = false;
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
    find.replace_notice.clear();
    find.replace_notice_error = false;
}

// Recompute matches for `text`; returns the match count.
//   * query or case flag changed: current resets to the first match (or -1),
//     the jump highlight/feedback clears and (when open and matches exist) the
//     preview is asked to scroll to the new current match.
//   * only the text changed: the current index is kept when still valid (or
//     stays -1 when a jump cleared it); it is never forced to 0, so jump
//     targets survive edits that do not change the query.
inline std::size_t refresh_find(FindState& find, const std::string& text) {
    const bool query_changed = find.query != find.applied_query || find.case_sensitive != find.applied_case ||
                               find.regex_mode != find.applied_regex;
    find.applied_query = find.query;
    find.applied_case = find.case_sensitive;
    find.applied_regex = find.regex_mode;
    MatchSet set = match_set(text, find.query, find.case_sensitive, find.regex_mode);
    find.matches = std::move(set.matches);
    find.matches_truncated = set.truncated;
    find.regex_error = std::move(set.error);
    find.regex_error_code = std::move(set.error_code);
    if (query_changed) {
        find.current = find.matches.empty() ? -1 : 0;
        find.highlight_line = -1;
        find.scroll_line = -1;
        find.scroll_to_match = find.open && !find.matches.empty();
        find.jump_message.clear();
        find.jump_level = 0;
        find.select_start = -1;
        find.select_end = -1;
        find.replace_notice.clear();
        find.replace_notice_error = false;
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
    const std::string plus = find.matches_truncated ? "+" : "";
    if (total == 0) return "0/0";
    if (find.current < 0 || static_cast<std::size_t>(find.current) >= total) return "0/" + std::to_string(total) + plus;
    return std::to_string(find.current + 1) + "/" + std::to_string(total) + plus;
}

}  // namespace editor
