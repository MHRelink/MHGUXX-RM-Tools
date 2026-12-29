#pragma once

#include <array>
#include <iterator>
#include <string>

#include "rmtool_bridge.h"

namespace rmwb {

// The CLI owns parsing, validation, and all file changes. A panel belongs to
// one selected mod. Discard its results on a rescan, file edit or mod change.
class LocalePanel {
public:
    using Translator = const char* (*)(const char*, const char*);
    bool report(const BridgeOptions& bridge, const std::string& mod);
    bool self_test(const BridgeOptions& bridge, const std::string& mod);
    // True after a successful write. The caller should refresh its file list.
    bool draw(const BridgeOptions& bridge, const std::string& mod,
              bool unsaved_locale, Translator tr);
    std::string log;

private:
    enum class Action { Report, Preview, Write };
    static constexpr const char* codes[] = {"en", "es", "zh", "ko", "ja", "fr", "de", "ru"};
    int reference = 0;
    std::array<bool, std::size(codes)> selected{};
    bool create = false;
    bool replace_empty = false;
    nlohmann::json findings;
    nlohmann::json plan;
    std::string error;

    std::string targets() const;
    bool query(const BridgeOptions& bridge, const std::string& mod, Action action);
    bool apply(const BridgeOptions& bridge, const std::string& mod, Translator tr);
    size_t change_count() const;
    void draw_findings(Translator tr) const;
    void draw_plan(Translator tr) const;
};

}  // namespace rmwb
