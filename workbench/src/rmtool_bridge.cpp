// Cross-platform subprocess bridge to the Python `rmtool` CLI.
#include "rmtool_bridge.h"

#include <cstdio>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <string>
#include <vector>

#ifdef _WIN32
#include <process.h>
#include <windows.h>
#define RM_POPEN _popen
#define RM_PCLOSE _pclose
#else
#include <fcntl.h>
#include <sys/stat.h>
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


namespace {

std::filesystem::path resolve_executable(const std::string& exe, const std::string& cwd) {
    std::error_code ec;
    std::filesystem::path raw(exe);
    if (raw.has_parent_path()) {
        std::filesystem::path candidate = raw.is_relative() ? std::filesystem::path(cwd) / raw : raw;
        candidate = candidate.lexically_normal();
        return std::filesystem::is_regular_file(candidate, ec) ? candidate : std::filesystem::path();
    }
    const char* path_env = std::getenv("PATH");
    if (!path_env) return {};
    const std::string paths(path_env);
#ifdef _WIN32
    const char sep = ';';
#else
    const char sep = ':';
#endif
    size_t start = 0;
    while (start <= paths.size()) {
        size_t end = paths.find(sep, start);
        std::string dir = paths.substr(start, end == std::string::npos ? std::string::npos : end - start);
        if (!dir.empty()) {
            std::filesystem::path base = std::filesystem::path(dir) / raw;
            if (std::filesystem::is_regular_file(base, ec)) return base.lexically_normal();
#ifdef _WIN32
            if (!raw.has_extension()) {
                base += L".exe";
                if (std::filesystem::is_regular_file(base, ec)) return base.lexically_normal();
            }
#endif
        }
        if (end == std::string::npos) break;
        start = end + 1;
    }
    return {};
}

}  // namespace

bool launch_detached(const std::string& exe, const std::vector<std::string>& args,
                     const std::string& cwd, const std::string& log_path, std::string& error) {
    error.clear();
    std::error_code ec;
    std::filesystem::path exe_path = resolve_executable(exe, cwd);
    if (exe_path.empty()) {
        error = "executable not found: " + exe;
        return false;
    }
    if (!std::filesystem::is_directory(cwd, ec)) {
        error = "working directory not found: " + cwd;
        return false;
    }
    if (auto parent = std::filesystem::path(log_path).parent_path(); !parent.empty()) {
        std::filesystem::create_directories(parent, ec);
    }
#ifdef _WIN32
    std::wstring wexe = exe_path.wstring();
    std::wstring wcwd = std::filesystem::path(cwd).wstring();
    std::wstring wlog = std::filesystem::path(log_path).wstring();
    std::wstring command = L"\"" + wexe + L"\"";
    for (const std::string& arg : args) {
        int n = MultiByteToWideChar(CP_UTF8, 0, arg.c_str(), -1, nullptr, 0);
        std::wstring warg(n > 0 ? n - 1 : 0, L'\0');
        if (n > 1) MultiByteToWideChar(CP_UTF8, 0, arg.c_str(), -1, &warg[0], n);
        command += L" \"" + warg + L"\"";
    }
    SECURITY_ATTRIBUTES sa{};
    sa.nLength = sizeof(sa);
    sa.bInheritHandle = TRUE;
    HANDLE log_handle = CreateFileW(wlog.c_str(), GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE, &sa, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (log_handle == INVALID_HANDLE_VALUE) {
        error = "cannot open log file: " + log_path;
        return false;
    }
    STARTUPINFOW si{};
    si.cb = sizeof(si);
    si.dwFlags = STARTF_USESTDHANDLES;
    si.hStdOutput = log_handle;
    si.hStdError = log_handle;
    si.hStdInput = GetStdHandle(STD_INPUT_HANDLE);
    PROCESS_INFORMATION pi{};
    std::vector<wchar_t> cmdline(command.begin(), command.end());
    cmdline.push_back(L'\0');
    BOOL ok = CreateProcessW(wexe.c_str(), cmdline.data(), nullptr, nullptr, TRUE,
                             CREATE_NEW_PROCESS_GROUP | DETACHED_PROCESS, nullptr, wcwd.c_str(), &si, &pi);
    CloseHandle(log_handle);
    if (!ok) {
        error = "CreateProcess failed for " + exe_path.string();
        return false;
    }
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    return true;
#else
    std::vector<std::string> argv;
    argv.push_back(exe_path.string());
    for (const std::string& arg : args) argv.push_back(arg);
    std::vector<char*> cargv;
    for (std::string& arg : argv) cargv.push_back(arg.data());
    cargv.push_back(nullptr);
    pid_t pid = fork();
    if (pid < 0) {
        error = "fork failed";
        return false;
    }
    if (pid > 0) {
        int status = 0;
        waitpid(pid, &status, 0);
        return true;
    }
    setsid();
    pid_t grandchild = fork();
    if (grandchild < 0) _exit(1);
    if (grandchild > 0) _exit(0);
    int fd = open(log_path.c_str(), O_WRONLY | O_CREAT | O_TRUNC, 0644);
    if (fd >= 0) {
        dup2(fd, STDOUT_FILENO);
        dup2(fd, STDERR_FILENO);
        if (fd > 2) close(fd);
    }
    int devnull = open("/dev/null", O_RDONLY);
    if (devnull >= 0) {
        dup2(devnull, STDIN_FILENO);
        if (devnull > 2) close(devnull);
    }
    if (chdir(cwd.c_str()) != 0) _exit(127);
    execv(exe_path.c_str(), cargv.data());
    _exit(127);
#endif
}

std::string read_file_tail(const std::string& path, size_t max_bytes) {
    std::ifstream in(path, std::ios::binary | std::ios::ate);
    if (!in) return {};
    std::streamoff size = in.tellg();
    if (size <= 0) return {};
    std::streamoff start = size > static_cast<std::streamoff>(max_bytes) ? size - static_cast<std::streamoff>(max_bytes) : 0;
    in.seekg(start);
    std::string data(static_cast<size_t>(size - start), '\0');
    in.read(data.data(), static_cast<std::streamsize>(data.size()));
    data.resize(static_cast<size_t>(in.gcount()));
    return data;
}

}  // namespace rmwb
