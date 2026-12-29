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
    void draw(const BridgeOptions& bridge, const std::vector<std::string>& mods, Translator tr);
    std::string log;

private:
    nlohmann::json data;
    std::vector<std::string> paths;
    std::string sdk, error, filter;
    std::vector<std::size_t> rows;
    std::size_t disabled = 0;
    double copied_until = 0.0;

    void draw_mods(float height, Translator tr) const;
    void draw_edges(float height, Translator tr) const;
};

}  // namespace rmwb
