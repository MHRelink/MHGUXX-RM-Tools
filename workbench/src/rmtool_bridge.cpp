// Cross-platform subprocess bridge to the Python `rmtool` CLI.
#include "rmtool_bridge.h"

#include <cstdio>
#include <cstdlib>
#include <filesystem>
#include <string>
#include <vector>

#ifdef _WIN32
#include <process.h>
#define RM_POPEN _popen
#define RM_PCLOSE _pclose
#else
#include <sys/wait.h>
#include <unistd.h>
#define RM_POPEN popen
#define RM_PCLOSE pclose
#endif

namespace rmwb {
namespace {

std::string env_value(const char* name) {
    const char* value = std::getenv(name);
    return value ? std::string(value) : std::string();
}

void set_env(const char* name, const std::string& value) {
#ifdef _WIN32
    _putenv_s(name, value.c_str());
#else
    setenv(name, value.c_str(), 1);
#endif
}

std::string shell_quote(const std::string& arg) {
#ifdef _WIN32
    if (arg.empty()) return "\"\"";
    bool needs_quotes = arg.find_first_of(" \t\"&|<>^()%!") != std::string::npos;
    if (!needs_quotes) return arg;
    std::string out = "\"";
    for (char c : arg) {
        if (c == '"') out += "\\\"";
        else out += c;
    }
    out += '"';
    return out;
#else
    std::string out = "'";
    for (char c : arg) {
        if (c == '\'') out += "'\\''";
        else out += c;
    }
    out += '\'';
    return out;
#endif
}

std::string find_existing_root(const std::string& candidate) {
    if (candidate.empty()) return {};
    std::error_code ec;
    std::filesystem::path root(candidate);
    if (std::filesystem::is_regular_file(root / "rmtool" / "__main__.py", ec)) {
        return root.string();
    }
    return {};
}

}  // namespace

std::string default_rmtool_root() {
    for (const char* name : {"RMTOOL_HOME", "RMTOOL_ROOT"}) {
        std::string found = find_existing_root(env_value(name));
        if (!found.empty()) return found;
    }
#ifdef RMTOOL_SOURCE_DIR
    {
        std::string found = find_existing_root(RMTOOL_SOURCE_DIR);
        if (!found.empty()) return found;
    }
#endif
    std::error_code ec;
    std::filesystem::path cwd = std::filesystem::current_path(ec);
    if (!ec) {
        for (std::filesystem::path p = cwd; !p.empty(); p = p.parent_path()) {
            std::string found = find_existing_root(p.string());
            if (!found.empty()) return found;
            if (p == p.root_path()) break;
        }
    }
    return {};
}

std::string default_python() {
    std::string override_python = env_value("RMTOOL_PYTHON");
    if (!override_python.empty()) return override_python;
#ifdef _WIN32
    return "python";
#else
    return "python3";
#endif
}

bool run_rmtool(const BridgeOptions& opt, const std::vector<std::string>& args,
                std::string& output, int& exit_code, std::string& error) {
    output.clear();
    exit_code = -1;
    error.clear();

    std::string root = find_existing_root(opt.rmtool_root);
    if (root.empty()) {
        error = "cannot locate rmtool package root (use --rmtool-root or RMTOOL_HOME)";
        return false;
    }
    std::string python = opt.python.empty() ? default_python() : opt.python;

    std::string pythonpath = root;
    std::string existing = env_value("PYTHONPATH");
    if (!existing.empty()) {
#ifdef _WIN32
        pythonpath += ";" + existing;
#else
        pythonpath += ":" + existing;
#endif
    }
    set_env("PYTHONPATH", pythonpath);
    set_env("PYTHONUTF8", "1");
    set_env("PYTHONDONTWRITEBYTECODE", "1");

    std::string command = shell_quote(python) + " -m rmtool";
    for (const std::string& arg : args) {
        command += " " + shell_quote(arg);
    }
#ifdef _WIN32
    command += " 2>&1";
#else
    command += " 2>&1";
#endif

    FILE* pipe = RM_POPEN(command.c_str(), "r");
    if (!pipe) {
        error = "failed to start: " + command;
        return false;
    }
    char buffer[4096];
    while (std::fgets(buffer, sizeof buffer, pipe)) {
        output += buffer;
    }
    int status = RM_PCLOSE(pipe);
#ifdef _WIN32
    exit_code = status;
#else
    if (status == -1) {
        exit_code = -1;
    } else if (WIFEXITED(status)) {
        exit_code = WEXITSTATUS(status);
    } else if (WIFSIGNALED(status)) {
        exit_code = 128 + WTERMSIG(status);
    }
#endif
    return true;
}

bool run_rmtool_json(const BridgeOptions& opt, const std::vector<std::string>& args,
                     nlohmann::json& out, int& exit_code, std::string& error) {
    out = nlohmann::json();
    error.clear();
    std::vector<std::string> full;
    if (!opt.ports.empty()) {
        full.push_back("--ports");
        full.push_back(opt.ports);
    }
    if (!opt.relink.empty()) {
        full.push_back("--relink");
        full.push_back(opt.relink);
    }
    for (const std::string& arg : args) full.push_back(arg);

    std::string output;
    if (!run_rmtool(opt, full, output, exit_code, error)) return false;
    try {
        out = nlohmann::json::parse(output);
    } catch (const std::exception& exc) {
        error = std::string("invalid JSON from `rmtool ") + (args.empty() ? "" : args[0]) + "`: " + exc.what();
        if (!output.empty()) error += "\n--- output ---\n" + output.substr(0, 2000);
        return false;
    }
    return true;
}

}  // namespace rmwb
