// Bounded snapshot undo/redo history for the RM Workbench source editors.
//
// Pure C++17 helper (no ImGui / SDL / filesystem): the Files tab editor
// (`##file-edit`) and the Manifest tab editor (`##manifest`) both own an
// `editor::UndoStack`, feed every buffer change into `commit()`, and expose
// `undo()` / `redo()` / `dirty()` to the toolbar, Ctrl+Z / Ctrl+Y key handling
// and `--self-test` assertions.
//
// Model: a linear list of text snapshots [0..N-1] with a cursor at the current
// snapshot. `reset(text)` starts a fresh history with `text` as current and
// saved baseline (file loaded / reloaded). `commit(text)` records an edit after
// the cursor and drops any redo branch. `undo()` / `redo()` move the cursor.
// `mark_saved()` moves the saved baseline to the current snapshot without
// touching the history, so Save keeps the undo history while `dirty()` still
// answers "current text != saved baseline".
//
// Bounds: at most `max_steps` snapshots and `max_bytes` of snapshot text. When
// a bound is exceeded the oldest snapshots are evicted (the current snapshot is
// always kept, even if it alone exceeds `max_bytes`). Defaults: 100 steps /
// 8 MiB; the editable buffer is capped at 96 KiB, so 100 steps stay well under
// the byte bound.
#pragma once

#include <cstddef>
#include <string>
#include <vector>

namespace editor {

class UndoStack {
public:
    static constexpr std::size_t kDefaultMaxSteps = 100;
    static constexpr std::size_t kDefaultMaxBytes = 8u * 1024u * 1024u;

    UndoStack() = default;
    UndoStack(std::size_t max_steps, std::size_t max_bytes) : max_steps_(max_steps), max_bytes_(max_bytes) {}

    // Discard all history and start from `text`; `text` becomes the saved baseline.
    void reset(const std::string& text) {
        snapshots_.clear();
        snapshots_.push_back(text);
        cursor_ = 0;
        bytes_ = text.size();
        baseline_ = text;
    }

    // Drop all history and the saved baseline (read-only / binary / unreadable state).
    void clear() {
        snapshots_.clear();
        cursor_ = 0;
        bytes_ = 0;
        baseline_.clear();
    }

    // Record `text` as the new current snapshot. An empty history is seeded
    // with `text` as both current snapshot and saved baseline, and true is
    // returned. Returns false (and changes nothing) when `text` equals the
    // current snapshot (deduplicated). Never edits the saved baseline: a new
    // edit therefore makes dirty() true.
    bool commit(const std::string& text) {
        if (snapshots_.empty()) {
            reset(text);
            return true;
        }
        if (text == snapshots_[cursor_]) return false;
        // Editing after an undo drops the redo branch.
        while (snapshots_.size() > cursor_ + 1) {
            bytes_ -= snapshots_.back().size();
            snapshots_.pop_back();
        }
        snapshots_.push_back(text);
        bytes_ += text.size();
        cursor_ = snapshots_.size() - 1;
        enforce_bounds();
        return true;
    }

    // Move the cursor back one snapshot and write it to `out`. Returns false
    // when there is nothing to undo (cursor is already at the oldest snapshot).
    bool undo(std::string& out) {
        if (!can_undo()) return false;
        --cursor_;
        out = snapshots_[cursor_];
        return true;
    }

    // Move the cursor forward one snapshot and write it to `out`. Returns false
    // when there is nothing to redo.
    bool redo(std::string& out) {
        if (!can_redo()) return false;
        ++cursor_;
        out = snapshots_[cursor_];
        return true;
    }

    // Move the saved baseline to the current snapshot (after a successful save).
    // The undo/redo history is kept.
    void mark_saved() {
        if (!snapshots_.empty()) baseline_ = snapshots_[cursor_];
        else baseline_.clear();
    }

    bool can_undo() const { return cursor_ > 0; }
    bool can_redo() const { return !snapshots_.empty() && cursor_ + 1 < snapshots_.size(); }
    bool dirty() const {
        if (snapshots_.empty()) return false;
        return snapshots_[cursor_] != baseline_;
    }
    bool empty() const { return snapshots_.empty(); }

    // Current snapshot text (empty string when the history is empty).
    const std::string& current() const {
        static const std::string kEmpty;
        return snapshots_.empty() ? kEmpty : snapshots_[cursor_];
    }
    // Saved baseline text (empty when nothing was loaded/saved).
    const std::string& baseline() const { return baseline_; }

    std::size_t undo_depth() const { return cursor_; }  // snapshots before the current one
    std::size_t redo_depth() const { return snapshots_.empty() ? 0 : snapshots_.size() - 1 - cursor_; }
    std::size_t size() const { return snapshots_.size(); }
    std::size_t bytes() const { return bytes_; }
    std::size_t max_steps() const { return max_steps_; }
    std::size_t max_bytes() const { return max_bytes_; }

private:
    // Evict the oldest snapshots until both bounds hold (always keep the
    // current snapshot, i.e. at least one snapshot).
    void enforce_bounds() {
        while (snapshots_.size() > 1 && (snapshots_.size() > max_steps_ || bytes_ > max_bytes_)) {
            bytes_ -= snapshots_.front().size();
            snapshots_.erase(snapshots_.begin());
            if (cursor_ > 0) --cursor_;
        }
    }

    std::vector<std::string> snapshots_;
    std::size_t cursor_ = 0;
    std::size_t bytes_ = 0;
    std::size_t max_steps_ = kDefaultMaxSteps;
    std::size_t max_bytes_ = kDefaultMaxBytes;
    std::string baseline_;
};

}  // namespace editor
