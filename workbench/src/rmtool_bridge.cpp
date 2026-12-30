// Cross-platform subprocess bridge to the Python `rmtool` CLI.
#include "rmtool_bridge.h"

#include <atomic>
#include <cerrno>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <string>
#include <vector>

#ifdef _WIN32
#include <process.h>
#include <windows.h>
#else
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>
#endif

namespace rmwb {

std::string env_value(const char* name) {
#ifdef _WIN32
    const auto* value = _wgetenv(std::filesystem::u8path(name).c_str());
    return value ? std::filesystem::path(value).u8string() : std::string();
#else
    const char* value = std::getenv(name);
    return value ? std::string(value) : std::string();
#endif
}

namespace {

void set_env(const char* name, const std::string& value) {
#ifdef _WIN32
    _wputenv_s(std::filesystem::u8path(name).c_str(), std::filesystem::u8path(value).c_str());
#else
    setenv(name, value.c_str(), 1);
#endif
}

#ifdef _WIN32
// Open an inheritable read handle to NUL for a child's stdin.  With
// STARTF_USESTDHANDLES and bInheritHandles=TRUE, CreateProcessW requires every
// standard handle to be valid and inheritable; GetStdHandle(STD_INPUT_HANDLE)
// can be NULL or non-inheritable when the parent has no console/redirected
// stdin (e.g. launched from a GUI or service), which makes CreateProcess fail.
// The caller closes the returned handle right after CreateProcessW.
HANDLE open_inheritable_nul_stdin() {
    SECURITY_ATTRIBUTES sa{};
    sa.nLength = sizeof(sa);
    sa.bInheritHandle = TRUE;
    return CreateFileW(L"NUL", GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE, &sa, OPEN_EXISTING, 0, nullptr);
}

// Quote for the Windows CRT argv parser, bypassing cmd.exe entirely. Double
// backslashes before quotes (including the closing quote of a directory).
std::wstring quote_argument(const std::string& arg) {
    std::wstring quoted = L"\"";
    size_t slashes = 0;
    for (wchar_t c : std::filesystem::u8path(arg).wstring()) {
        if (c == L'\\') {
            ++slashes;
            continue;
        }
        quoted.append(c == L'"' ? 2 * slashes + 1 : slashes, L'\\');
        quoted += c;
        slashes = 0;
    }
    quoted.append(2 * slashes, L'\\');
    return quoted + L'"';
}

bool capture_python(const std::string& python, const std::vector<std::string>& args,
                    std::string& output, int& exit_code, std::string& error) {
    std::wstring command = quote_argument(python) + L" -m rmtool";
    for (const auto& arg : args) command += L" " + quote_argument(arg);
    SECURITY_ATTRIBUTES sa{sizeof(SECURITY_ATTRIBUTES), nullptr, TRUE};
    HANDLE reader = nullptr, writer = nullptr;
    if (!CreatePipe(&reader, &writer, &sa, 0) || !SetHandleInformation(reader, HANDLE_FLAG_INHERIT, 0)) {
        error = "Cannot open Python output pipe: " + std::to_string(GetLastError());
        if (reader) CloseHandle(reader);
        if (writer) CloseHandle(writer);
        return false;
    }
    // Child stdin must be a valid, inheritable handle; NUL works even when the
    // parent has no console or its stdin is invalid/non-inheritable.
    HANDLE nul_stdin = open_inheritable_nul_stdin();
    if (nul_stdin == INVALID_HANDLE_VALUE) {
        const DWORD nul_error = GetLastError();
        CloseHandle(reader);
        CloseHandle(writer);
        error = "Cannot open NUL stdin handle: " + std::to_string(nul_error);
        return false;
    }
    STARTUPINFOW si{};
    si.cb = sizeof(si);
    si.dwFlags = STARTF_USESTDHANDLES;
    si.hStdInput = nul_stdin;
    si.hStdOutput = si.hStdError = writer;
    PROCESS_INFORMATION pi{};
    const BOOL started = CreateProcessW(nullptr, command.data(), nullptr, nullptr, TRUE, CREATE_NO_WINDOW,
                                         nullptr, nullptr, &si, &pi);
    const DWORD start_error = GetLastError();
    CloseHandle(nul_stdin);
    CloseHandle(writer);
    if (!started) {
        CloseHandle(reader);
        error = "Cannot launch " + python + " (Windows error " + std::to_string(start_error) + ")";
        return false;
    }
    CloseHandle(pi.hThread);
    char buffer[4096];
    DWORD count = 0;
    DWORD read_error = ERROR_SUCCESS;
    for (;;) {
        if (!ReadFile(reader, buffer, sizeof(buffer), &count, nullptr)) {
            read_error = GetLastError();
            break;
        }
        if (!count) break;
        output.append(buffer, count);
    }
    CloseHandle(reader);
    DWORD code = 0;
    const bool finished = WaitForSingleObject(pi.hProcess, INFINITE) == WAIT_OBJECT_0 &&
                          GetExitCodeProcess(pi.hProcess, &code);
    CloseHandle(pi.hProcess);
    if (!finished || (read_error != ERROR_BROKEN_PIPE && read_error != ERROR_SUCCESS)) {
        error = "Cannot capture output or exit status of " + python;
        return false;
    }
    exit_code = static_cast<int>(code);
    return true;
}

// Cancellable Windows capture: CreateProcessW in a Job Object, polled every
// ~20 ms so a `cancel` request from another thread terminates the whole
// process tree (python + upstream tools) with TerminateJobObject.  The child
// starts suspended so it is assigned to the job before it can spawn children.
bool capture_python_cancellable(const std::string& python, const std::vector<std::string>& args,
                                const std::atomic<bool>& cancel, std::string& output, int& exit_code,
                                bool& cancelled, std::string& error) {
    output.clear();
    exit_code = -1;
    cancelled = false;
    std::wstring command = quote_argument(python) + L" -m rmtool";
    for (const auto& arg : args) command += L" " + quote_argument(arg);
    SECURITY_ATTRIBUTES sa{sizeof(SECURITY_ATTRIBUTES), nullptr, TRUE};
    HANDLE reader = nullptr, writer = nullptr;
    if (!CreatePipe(&reader, &writer, &sa, 0) || !SetHandleInformation(reader, HANDLE_FLAG_INHERIT, 0)) {
        error = "Cannot open Python output pipe: " + std::to_string(GetLastError());
        if (reader) CloseHandle(reader);
        if (writer) CloseHandle(writer);
        return false;
    }
    HANDLE nul_stdin = open_inheritable_nul_stdin();
    if (nul_stdin == INVALID_HANDLE_VALUE) {
        const DWORD nul_error = GetLastError();
        CloseHandle(reader);
        CloseHandle(writer);
        error = "Cannot open NUL stdin handle: " + std::to_string(nul_error);
        return false;
    }
    // Job object: children inherit it; KILL_ON_JOB_CLOSE is a safety net and
    // TerminateJobObject is the explicit cancellation path.
    HANDLE job = CreateJobObjectW(nullptr, nullptr);
    if (job) {
        JOBOBJECT_EXTENDED_LIMIT_INFORMATION limits{};
        limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
        if (!SetInformationJobObject(job, JobObjectExtendedLimitInformation, &limits, sizeof(limits))) {
            CloseHandle(job);
            job = nullptr;
        }
    }
    STARTUPINFOW si{};
    si.cb = sizeof(si);
    si.dwFlags = STARTF_USESTDHANDLES;
    si.hStdInput = nul_stdin;
    si.hStdOutput = si.hStdError = writer;
    PROCESS_INFORMATION pi{};
    std::vector<wchar_t> cmdline(command.begin(), command.end());
    cmdline.push_back(L'\0');
    const BOOL started = CreateProcessW(nullptr, cmdline.data(), nullptr, nullptr, TRUE,
                                        CREATE_NO_WINDOW | CREATE_SUSPENDED, nullptr, nullptr, &si, &pi);
    const DWORD start_error = GetLastError();
    CloseHandle(nul_stdin);
    CloseHandle(writer);
    if (!started) {
        CloseHandle(reader);
        if (job) CloseHandle(job);
        error = "Cannot launch " + python + " (Windows error " + std::to_string(start_error) + ")";
        return false;
    }
    if (job) AssignProcessToJobObject(job, pi.hProcess);
    ResumeThread(pi.hThread);
    CloseHandle(pi.hThread);
    auto drain = [&]() {
        for (;;) {
            DWORD available = 0;
            if (!PeekNamedPipe(reader, nullptr, 0, nullptr, &available, nullptr) || available == 0) break;
            char buffer[8192];
            const DWORD want = available < sizeof(buffer) ? available : static_cast<DWORD>(sizeof(buffer));
            DWORD got = 0;
            if (!ReadFile(reader, buffer, want, &got, nullptr) || got == 0) break;
            output.append(buffer, got);
        }
    };
    bool terminating = false;
    ULONGLONG term_start = 0;
    for (;;) {
        if (!terminating && cancel.load(std::memory_order_relaxed)) {
            terminating = true;
            cancelled = true;
            term_start = GetTickCount64();
            if (job) {
                TerminateJobObject(job, 1);
            } else {
                TerminateProcess(pi.hProcess, 1);
            }
        }
        drain();
        if (WaitForSingleObject(pi.hProcess, 20) == WAIT_OBJECT_0) {
            drain();
            break;
        }
        if (terminating && GetTickCount64() - term_start > 2000) break;
    }
    if (cancelled) {
        if (job) {
            TerminateJobObject(job, 1);
        } else {
            TerminateProcess(pi.hProcess, 1);
        }
        WaitForSingleObject(pi.hProcess, 2000);
    }
    CloseHandle(reader);
    DWORD code = 0;
    if (WaitForSingleObject(pi.hProcess, 5000) != WAIT_OBJECT_0 || !GetExitCodeProcess(pi.hProcess, &code)) {
        code = cancelled ? 1 : static_cast<DWORD>(-1);
    }
    exit_code = static_cast<int>(code);
    CloseHandle(pi.hProcess);
    if (job) CloseHandle(job);
    return true;
}
#else
std::string shell_quote(const std::string& arg) {
    std::string out = "'";
    for (char c : arg) {
        if (c == '\'') out += "'\\''";
        else out += c;
    }
    out += '\'';
    return out;
}

// Cancellable POSIX capture: fork/exec (no shell) with the child in its own
// process group, merged stdout+stderr through a pipe, and a poll loop that
// notices `cancel` within ~50 ms.  On cancellation the whole process group
// gets SIGTERM and, after a short grace period, SIGKILL so upstream children
// (rmod_pack.py etc.) die with the python parent.  Output captured before
// termination is still returned.
bool capture_cancellable(const std::string& python, const std::vector<std::string>& args,
                         const std::atomic<bool>& cancel, std::string& output, int& exit_code,
                         bool& cancelled, std::string& error) {
    output.clear();
    exit_code = -1;
    cancelled = false;
    int fds[2] = {-1, -1};
    if (pipe(fds) != 0) {
        error = "failed to create output pipe";
        return false;
    }
    const pid_t pid = fork();
    if (pid < 0) {
        close(fds[0]);
        close(fds[1]);
        error = "fork failed";
        return false;
    }
    if (pid == 0) {
        // Own process group so `kill(-pid, ...)` reaches every descendant that
        // did not create a new group/session.
        setpgid(0, 0);
        const int devnull = open("/dev/null", O_RDONLY);
        if (devnull >= 0) {
            dup2(devnull, STDIN_FILENO);
            if (devnull > 2) close(devnull);
        }
        dup2(fds[1], STDOUT_FILENO);
        dup2(fds[1], STDERR_FILENO);
        close(fds[0]);
        close(fds[1]);
        std::vector<char*> argv;
        argv.push_back(const_cast<char*>(python.c_str()));
        argv.push_back(const_cast<char*>("-m"));
        argv.push_back(const_cast<char*>("rmtool"));
        for (const std::string& arg : args) argv.push_back(const_cast<char*>(arg.c_str()));
        argv.push_back(nullptr);
        execvp(python.c_str(), argv.data());
        _exit(127);
    }
    // Also set the group from the parent to avoid a race with the child's call.
    setpgid(pid, pid);
    close(fds[1]);
    bool terminating = false;
    bool escalated = false;
    std::chrono::steady_clock::time_point term_start;
    for (;;) {
        if (!terminating && cancel.load(std::memory_order_relaxed)) {
            terminating = true;
            cancelled = true;
            term_start = std::chrono::steady_clock::now();
            kill(-pid, SIGTERM);
            kill(pid, SIGTERM);
        }
        if (terminating) {
            const auto waited = std::chrono::steady_clock::now() - term_start;
            if (!escalated && waited > std::chrono::milliseconds(400)) {
                kill(-pid, SIGKILL);
                kill(pid, SIGKILL);
                escalated = true;
            }
            // Hard stop: never let a stuck descendant keep the UI waiting.
            if (waited > std::chrono::milliseconds(3000)) {
                kill(-pid, SIGKILL);
                kill(pid, SIGKILL);
                break;
            }
        }
        struct pollfd pfd {};
        pfd.fd = fds[0];
        pfd.events = POLLIN;
        const int ready = poll(&pfd, 1, 50);
        if (ready > 0) {
            char buffer[8192];
            const ssize_t got = read(fds[0], buffer, sizeof buffer);
            if (got > 0) {
                output.append(buffer, static_cast<size_t>(got));
            } else if (got == 0) {
                break;  // EOF: every writer closed the pipe
            } else if (errno != EINTR) {
                break;
            }
        } else if (ready < 0 && errno != EINTR) {
            break;
        }
    }
    close(fds[0]);
    int status = 0;
    while (waitpid(pid, &status, 0) < 0 && errno == EINTR) {
    }
    if (WIFEXITED(status)) {
        exit_code = WEXITSTATUS(status);
    } else if (WIFSIGNALED(status)) {
        exit_code = 128 + WTERMSIG(status);
    } else {
        exit_code = -1;
    }
    return true;
}
#endif

std::string find_existing_root(const std::string& candidate) {
    if (candidate.empty()) return {};
    std::error_code ec;
    const auto root = std::filesystem::u8path(candidate);
    if (std::filesystem::is_regular_file(root / "rmtool" / "__main__.py", ec)) {
        return root.u8string();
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
            std::string found = find_existing_root(p.u8string());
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

namespace {

// Resolve the rmtool package root and python executable, and export the child
// environment (PYTHONPATH, UTF-8, no bytecode).  Shared by the sync and
// cancellable runners so both build identical commands.
bool prepare_run_env(const BridgeOptions& opt, std::string& python, std::string& error) {
    std::string root = find_existing_root(opt.rmtool_root);
    if (root.empty()) {
        error = "cannot locate rmtool package root (use --rmtool-root or RMTOOL_HOME)";
        return false;
    }
    python = opt.python.empty() ? default_python() : opt.python;

    std::string pythonpath = root;
    static const std::string existing = env_value("PYTHONPATH");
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
    return true;
}

}  // namespace

bool run_rmtool(const BridgeOptions& opt, const std::vector<std::string>& args,
                std::string& output, int& exit_code, std::string& error) {
    output.clear();
    exit_code = -1;
    error.clear();

    std::string python;
    if (!prepare_run_env(opt, python, error)) return false;

#ifdef _WIN32
    return capture_python(python, args, output, exit_code, error);
#else
    std::string command = shell_quote(python) + " -m rmtool";
    for (const std::string& arg : args) {
        command += " " + shell_quote(arg);
    }
    command += " 2>&1";

    FILE* pipe = popen(command.c_str(), "r");
    if (!pipe) {
        error = "failed to start: " + command;
        return false;
    }
    char buffer[4096];
    while (std::fgets(buffer, sizeof buffer, pipe)) {
        output += buffer;
    }
    int status = pclose(pipe);
    if (status == -1) {
        exit_code = -1;
    } else if (WIFEXITED(status)) {
        exit_code = WEXITSTATUS(status);
    } else if (WIFSIGNALED(status)) {
        exit_code = 128 + WTERMSIG(status);
    }
    return true;
#endif
}

bool run_rmtool_cancellable(const BridgeOptions& opt, const std::vector<std::string>& args,
                            const std::atomic<bool>& cancel, std::string& output,
                            int& exit_code, bool& cancelled, std::string& error) {
    output.clear();
    exit_code = -1;
    cancelled = false;
    error.clear();
    std::string python;
    if (!prepare_run_env(opt, python, error)) return false;
#ifdef _WIN32
    return capture_python_cancellable(python, args, cancel, output, exit_code, cancelled, error);
#else
    return capture_cancellable(python, args, cancel, output, exit_code, cancelled, error);
#endif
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

bool run_rmtool_json_cancellable(const BridgeOptions& opt, const std::vector<std::string>& args,
                                 const std::atomic<bool>& cancel, nlohmann::json& out,
                                 int& exit_code, bool& cancelled, std::string& error) {
    out = nlohmann::json();
    error.clear();
    exit_code = -1;
    cancelled = false;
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
    if (!run_rmtool_cancellable(opt, full, cancel, output, exit_code, cancelled, error)) return false;
    if (cancelled) {
        error.clear();
        return false;
    }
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
    const auto raw = std::filesystem::u8path(exe);
    if (raw.has_parent_path()) {
        std::filesystem::path candidate = raw.is_relative() ? std::filesystem::u8path(cwd) / raw : raw;
        candidate = candidate.lexically_normal();
        return std::filesystem::is_regular_file(candidate, ec) ? candidate : std::filesystem::path();
    }
    const auto paths = env_value("PATH");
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
            std::filesystem::path base = std::filesystem::u8path(dir) / raw;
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
    if (!std::filesystem::is_directory(std::filesystem::u8path(cwd), ec)) {
        error = "working directory not found: " + cwd;
        return false;
    }
    if (auto parent = std::filesystem::u8path(log_path).parent_path(); !parent.empty()) {
        std::filesystem::create_directories(parent, ec);
    }
#ifdef _WIN32
    std::wstring wexe = exe_path.wstring();
    std::wstring wcwd = std::filesystem::u8path(cwd).wstring();
    std::wstring wlog = std::filesystem::u8path(log_path).wstring();
    std::wstring command = quote_argument(exe_path.u8string());
    for (const std::string& arg : args) command += L" " + quote_argument(arg);
    SECURITY_ATTRIBUTES sa{};
    sa.nLength = sizeof(sa);
    sa.bInheritHandle = TRUE;
    HANDLE log_handle = CreateFileW(wlog.c_str(), GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE, &sa, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (log_handle == INVALID_HANDLE_VALUE) {
        error = "cannot open log file: " + log_path;
        return false;
    }
    // Use an explicit inheritable NUL read handle instead of the parent's
    // STD_INPUT_HANDLE, which can be NULL/non-inheritable (e.g. GUI launch) and
    // would make CreateProcessW fail with STARTF_USESTDHANDLES.
    HANDLE nul_stdin = open_inheritable_nul_stdin();
    if (nul_stdin == INVALID_HANDLE_VALUE) {
        CloseHandle(log_handle);
        error = "cannot open NUL stdin handle: " + std::to_string(GetLastError());
        return false;
    }
    STARTUPINFOW si{};
    si.cb = sizeof(si);
    si.dwFlags = STARTF_USESTDHANDLES;
    si.hStdOutput = log_handle;
    si.hStdError = log_handle;
    si.hStdInput = nul_stdin;
    PROCESS_INFORMATION pi{};
    std::vector<wchar_t> cmdline(command.begin(), command.end());
    cmdline.push_back(L'\0');
    BOOL ok = CreateProcessW(wexe.c_str(), cmdline.data(), nullptr, nullptr, TRUE,
                             CREATE_NEW_PROCESS_GROUP | DETACHED_PROCESS, nullptr, wcwd.c_str(), &si, &pi);
    const DWORD create_error = GetLastError();
    CloseHandle(nul_stdin);
    CloseHandle(log_handle);
    if (!ok) {
        error = "CreateProcess failed for " + exe_path.u8string() + " (Windows error " + std::to_string(create_error) + ")";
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
    std::ifstream in(std::filesystem::u8path(path), std::ios::binary | std::ios::ate);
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
