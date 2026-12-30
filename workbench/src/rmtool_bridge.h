// Bridge from the C++ RM Workbench to the Python `rmtool` CLI.
//
// The workbench never duplicates SDK/catalog rules: it invokes `python -m rmtool`
// with `--json` and parses the result.  Commands are captured through a pipe
// (popen on POSIX, CreateProcessW on Windows); no temporary files are used.
#pragma once

#include <atomic>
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

// Cancellable variant of `run_rmtool` for the Workbench's background Release
// actions.  Same command/environment construction as `run_rmtool`, but the
// child can be stopped from another thread by setting `cancel`:
//   * POSIX: the child runs in its own process group (`setpgid`) so the whole
//     tree (python + upstream rmod_pack.py/etc. children) is signalled with
//     SIGTERM, then SIGKILL after a short grace period;
//   * Windows: the child is created suspended, assigned to a Job Object
//     (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`) and the job is terminated with
//     TerminateJobObject, which kills the whole process tree.
// The helper notices `cancel` within ~50 ms, reaps the child and returns true
// with `cancelled=true` and whatever merged output was captured so far
// (`exit_code` is the reaped status: 128+signal on POSIX, the job exit code
// on Windows).  Returns false only for setup/spawn/pipe failures (nothing was
// run or captured; `error` explains).  A run that was not cancelled behaves
// exactly like `run_rmtool`.
bool run_rmtool_cancellable(const BridgeOptions& opt, const std::vector<std::string>& args,
                            const std::atomic<bool>& cancel, std::string& output,
                            int& exit_code, bool& cancelled, std::string& error);

// Cancellable `run_rmtool_json`: identical `--ports`/`--relink` prefix and
// JSON parsing.  Returns false on spawn failure, cancellation (with
// `cancelled=true`, `out` left null) or invalid JSON (`error` explains).
bool run_rmtool_json_cancellable(const BridgeOptions& opt, const std::vector<std::string>& args,
                                 const std::atomic<bool>& cancel, nlohmann::json& out,
                                 int& exit_code, bool& cancelled, std::string& error);

// Launch an executable detached with stdout/stderr redirected to log_path.
// relative exe paths are resolved against cwd.  Returns false on spawn failure.
bool launch_detached(const std::string& exe, const std::vector<std::string>& args,
                     const std::string& cwd, const std::string& log_path, std::string& error);

// Read the last max_bytes of a log file (empty if unreadable).
std::string read_file_tail(const std::string& path, size_t max_bytes);

}  // namespace rmwb
