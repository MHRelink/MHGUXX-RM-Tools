#include "install.h"

#include <chrono>
#include <cstdio>
#include <fstream>
#include <stdexcept>

#ifdef _WIN32
#include <windows.h>
#endif

namespace rmwb {
namespace fs = std::filesystem;
namespace {

bool linked(const fs::path& path) {
    if (fs::is_symlink(fs::symlink_status(path))) return true;
#ifdef _WIN32
    // std::filesystem::is_symlink does not cover all directory junctions.
    const DWORD attrs = GetFileAttributesW(path.c_str());
    return attrs != INVALID_FILE_ATTRIBUTES && (attrs & FILE_ATTRIBUTE_REPARSE_POINT);
#else
    return false;
#endif
}

// Compare existing ancestors by identity, including aliases and Windows case
// variations. The leaf of a new target may not exist yet.
bool contains(const fs::path& parent, fs::path child) {
    if (!fs::exists(parent)) return false;
    while (!child.empty()) {
        if (fs::exists(child) && fs::equivalent(parent, child)) return true;
        if (child == child.root_path()) break;
        child = child.parent_path();
    }
    return false;
}

bool inspect_target(const fs::path& source, const fs::path& target, bool overwrite) {
    if (linked(target.parent_path()) || linked(target))
        throw std::runtime_error("refusing a linked runtime_mods directory or install target");
    if (contains(source, target) || contains(target, source))
        throw std::runtime_error("source and destination are the same or nested");
    if (!fs::exists(target)) return false;
    if (!overwrite)
        throw std::runtime_error("already installed; enable Overwrite to replace it");
    if (!fs::is_directory(target) || linked(target / "mod.ini") || !fs::is_regular_file(target / "mod.ini"))
        throw std::runtime_error("refusing to replace a target without a regular mod.ini");
    return true;
}

fs::path reserve_directory(const fs::path& parent) {
    const auto nonce = std::chrono::steady_clock::now().time_since_epoch().count();
    for (int i = 0; i < 32; ++i) {
        const auto path = parent / (".rmworkbench-install-" + std::to_string(nonce) + "-" + std::to_string(i));
        if (fs::create_directory(path)) return path;
    }
    throw std::runtime_error("could not reserve an install staging directory");
}

void stage_copy(const fs::path& source, const fs::path& staged) {
    fs::create_directory(staged);
    for (const auto& file : fs::recursive_directory_iterator(source)) {
        const auto& path = file.path();
        if (linked(path)) throw std::runtime_error("refusing linked mod file: " + path.u8string());
        const auto dest = staged / path.lexically_relative(source);
        if (file.is_directory()) fs::create_directory(dest);
        else if (file.is_regular_file()) fs::copy_file(path, dest);
        else throw std::runtime_error("unsupported mod file: " + path.u8string());
    }
    if (!fs::is_regular_file(staged / "mod.ini")) throw std::runtime_error("staged mod.ini missing");
}

void publish(const fs::path& staged, const fs::path& target, const fs::path& backup) {
    if (!backup.empty()) fs::rename(target, backup);
    std::error_code move_error;
    fs::rename(staged, target, move_error);
    if (!move_error) return;
    if (!backup.empty()) {
        std::error_code restore_error;
        fs::rename(backup, target, restore_error);
        if (restore_error) {
            throw std::runtime_error("install and rollback failed; previous files remain at " +
                                     backup.u8string() + " (" + restore_error.message() + ")");
        }
    }
    throw fs::filesystem_error("cannot move staged mod into place", target, move_error);
}

}  // namespace

InstallResult install(const fs::path& mod, const fs::path& game, bool overwrite) {
    InstallResult result;
    fs::path scratch;
    try {
        if (mod.empty() || game.empty() || !fs::is_directory(game) || linked(mod))
            throw std::runtime_error("invalid game root or linked source");
        auto source = fs::canonical(mod);
        if (source != source.root_path() && source.filename().empty()) source = source.parent_path();
        const auto root = fs::canonical(game);
        if (source.filename().empty() || !fs::is_regular_file(source / "mod.ini") || linked(source / "mod.ini"))
            throw std::runtime_error("source must be a mod folder with a regular mod.ini");
        result.target = root / "runtime_mods" / source.filename();
        const bool replace = inspect_target(source, result.target, overwrite);
        scratch = reserve_directory(root);
        const auto staged = scratch / "incoming";
        stage_copy(source, staged);
        // Don't switch a destination that appeared/disappeared during staging.
        if (inspect_target(source, result.target, overwrite) != replace)
            throw std::runtime_error("install target changed during copy");
        fs::create_directory(result.target.parent_path());
        if (replace) {
            fs::create_directory(scratch / "previous");
            result.backup = scratch / "previous" / source.filename();
        }
        publish(staged, result.target, result.backup);
    } catch (const std::exception& e) {
        result.error = e.what();
        result.backup.clear();
    }
    // Only remove our staging copy and an empty container, never recursively
    // remove a backup, a user's target, or any pre-existing directory.
    if (!scratch.empty()) {
        std::error_code ec;
        if (!result.error.empty()) {
            fs::remove_all(scratch / "incoming", ec);
            if (ec) result.error += "; staging remains at " + scratch.u8string();
            fs::remove(scratch / "previous", ec);  // only when empty
        }
        if (result.backup.empty()) fs::remove(scratch, ec);
    }
    return result;
}

int test_install() {
    fs::path fixture;
    try {
        const auto work = fs::current_path() / ".work";
        if (linked(work)) throw std::runtime_error("linked .work");
        fs::create_directory(work);
        fixture = reserve_directory(work);
        const auto source = fixture / "source" / "demo";
        const auto game = fixture / "game";
        const auto target = game / "runtime_mods" / "demo";
        fs::create_directories(source);
        fs::create_directory(game);
        std::ofstream(source / "mod.ini") << "id = demo\n";
        auto require = [](bool ok, const char* msg) {
            if (!ok) throw std::runtime_error(msg);
        };
        require(!install(source, source, true).error.empty(), "destination inside source");
        require(install(source / "", game, false).error.empty() &&
                fs::is_regular_file(target / "mod.ini"), "initial install");
        require(!install(target, game, true).error.empty() &&
                fs::is_regular_file(target / "mod.ini"), "same directory");
        const auto nested = target / "demo";
        fs::create_directory(nested);
        std::ofstream(nested / "mod.ini") << "id = demo\n";
        require(!install(nested, game, true).error.empty() &&
                fs::is_regular_file(nested / "mod.ini"), "source inside destination");
        require(!install(source, game, false).error.empty(), "overwrite without consent");
        std::ofstream(source / "new.txt") << "replacement\n";
        const auto replacement = install(source, game, true);
        require(replacement.error.empty() && fs::is_regular_file(target / "new.txt") &&
                fs::is_regular_file(replacement.backup / "demo" / "mod.ini"), "backup on overwrite");
        bool failed = false;
        try {
            publish(fixture / "missing", target, fixture / "rollback");
        } catch (const fs::filesystem_error&) {
            failed = true;
        }
        require(failed && fs::is_regular_file(target / "new.txt") &&
                !fs::exists(fixture / "rollback"), "restore previous mod after switch failure");
        fs::remove(target / "mod.ini");
        require(!install(source, game, true).error.empty() &&
                fs::is_regular_file(target / "new.txt"), "unrelated target");
        fs::remove_all(fixture);
        std::printf("install self-test OK: overlap=blocked overwrite=guarded backup=ok rollback=ok\n");
        return 0;
    } catch (const std::exception& e) {
        std::fprintf(stderr, "install self-test failed: %s (fixture %s)\n", e.what(), fixture.u8string().c_str());
        return 1;
    }
}

}  // namespace rmwb
