#pragma once

#include <cstddef>
#include <string>
#include <vector>

#include "rmtool_bridge.h"

namespace rmwb {

// One snapshot for the workspace, independent of the selected mod.
class DepsPanel {
public:
    using Translator = const char* (*)(const char*, const char*);
    bool report(const BridgeOptions& bridge, const std::vector<std::string>& mods);
    bool self_test(const BridgeOptions& bridge, const std::vector<std::string>& mods);
    // Counts from the last successful report()/self_test(), used by the
    // `--self-test-authoring` summary line.
    std::size_t mod_count() const;
    std::size_t ready_count() const;
    std::size_t edge_count() const;
    std::size_t problem_count() const;
    // True after a report()/self_test() loaded workspace data (used for the
    // Load plan tab badge only; does not change panel behavior).
    bool loaded() const { return data.is_object(); }
    void draw(const BridgeOptions& bridge, const std::vector<std::string>& mods, Translator tr);
    std::string log;

private:
    nlohmann::json data;
    std::vector<std::string> paths;
    std::string error, filter;
    std::vector<std::size_t> rows;
    std::size_t disabled = 0;
    double copied_until = 0.0;

    void draw_mods(float height, Translator tr) const;
    void draw_edges(float height, Translator tr) const;
};

}  // namespace rmwb
