#pragma once

#include <filesystem>
#include <string>

namespace rmwb {

struct InstallResult {
    std::filesystem::path target;
    std::filesystem::path backup;
    std::string error;
};

// Stage a complete copy before switching directories. Preserve a previous
// install outside runtime_mods, including after a successful replacement.
InstallResult install(const std::filesystem::path& mod, const std::filesystem::path& game, bool overwrite);

int test_install();

}  // namespace rmwb
