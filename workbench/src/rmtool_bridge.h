// Bridge from the C++ RM Workbench to the Python `rmtool` CLI.
//
// The workbench never duplicates SDK/catalog rules: it invokes `python -m rmtool`
// with `--json` and parses the result.  Commands are captured through a pipe
// (popen on POSIX, CreateProcessW on Windows); no temporary files are used.
#pragma once

#include <string>
#include <vector>

#include <nlohmann/json.hpp>

namespace rmwb {

// Read an environment setting as UTF-8, including on Windows.
std::string env_value(const char* name);

struct BridgeOptions {
    std::string python;       // python executable (empty: auto)
    std::string rmtool_root;  // directory containing the `rmtool/` package
    std::string relink;       // MHGUXX-Relink checkout
    std::string ports;        // optional MHGUXX-Monster-Ports checkout
};

// Directory containing `rmtool/` (RMTOOL_HOME env, else compiled source dir, else cwd).
std::string default_rmtool_root();

// Python executable name: explicit -> RMTOOL_PYTHON -> platform default.
std::string default_python();

// Run `rmtool <args>` and capture merged output + exit code.
// Returns false on process or pipe failure, true for any captured exit code.
bool run_rmtool(const BridgeOptions& opt, const std::vector<std::string>& args,
                std::string& output, int& exit_code, std::string& error);

// Run `rmtool <args> --relink <relink> ... --json` and parse stdout as JSON.
// Returns false if the command failed to start or produced invalid JSON.
bool run_rmtool_json(const BridgeOptions& opt, const std::vector<std::string>& args,
                     nlohmann::json& out, int& exit_code, std::string& error);

// Launch an executable detached with stdout/stderr redirected to log_path.
// relative exe paths are resolved against cwd.  Returns false on spawn failure.
bool launch_detached(const std::string& exe, const std::vector<std::string>& args,
                     const std::string& cwd, const std::string& log_path, std::string& error);

// Read the last max_bytes of a log file (empty if unreadable).
std::string read_file_tail(const std::string& path, size_t max_bytes);

}  // namespace rmwb
