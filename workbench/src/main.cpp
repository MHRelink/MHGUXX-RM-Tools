// RM Workbench - desktop authoring shell for MHGUXX-Relink Runtime Mods (RM API).
//
// M2/M3/M4: project/mod list, mod.ini editor, Check/Inspect/Audit diagnostics,
// API catalog browser (copy + insert pasteable snippets into editable code
// files), content builder, pack/install/run loop, Monster-Ports helper (registry
// + build-port/menu/map-port forms), the Diagnostics tab (explain --check,
// locale report/fill, deps) and the Release tab (release --report-only readiness
// review: checks, audit hits, locale/deps, manual checklist).  All SDK/catalog
// logic is delegated to the Python `rmtool` CLI (JSON); the workbench itself
// never copies game data or executes mod code.

#include <algorithm>
#include <cctype>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <filesystem>
#include <fstream>
#include <map>
#include <sstream>
#include <mutex>
#include <string>
#include <vector>

#ifdef _WIN32
#include <windows.h>
#include <shellapi.h>
#else
#include <unistd.h>
#endif

#include <nlohmann/json.hpp>

#define SDL_MAIN_HANDLED
#include <SDL3/SDL.h>

#include "imgui.h"
#include "imgui_stdlib.h"
#include "backends/imgui_impl_sdl3.h"
#include "backends/imgui_impl_sdlrenderer3.h"

#include "rmtool_bridge.h"
#include "locale_panel.h"
#include "deps_panel.h"
#include "create_panel.h"
#include "install.h"

namespace fs = std::filesystem;
using nlohmann::json;

namespace {

bool g_cjk = false;
const char* tr(const char* en, const char* zh) { return g_cjk ? zh : en; }

std::string pick_cjk_font() {
    if (const auto env = rmwb::env_value("RM_WORKBENCH_FONT"); !env.empty()) {
        std::error_code ec;
        if (fs::is_regular_file(fs::u8path(env), ec)) return env;
    }
    static const char* candidates[] = {
#ifdef _WIN32
        "C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/msyhbd.ttc", "C:/Windows/Fonts/simhei.ttf",
        "C:/Windows/Fonts/simsun.ttc", "C:/Windows/Fonts/Deng.ttf",
#elif defined(__APPLE__)
        "/System/Library/Fonts/PingFang.ttc", "/System/Library/Fonts/STHeiti Medium.ttc",
#else
        "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
        "/usr/share/fonts/google-noto-cjk/NotoSansCJK-Regular.ttc",
#endif
        nullptr,
    };
    for (const char** path = candidates; *path; ++path) {
        std::error_code ec;
        if (fs::is_regular_file(*path, ec)) return *path;
    }
    return {};
}

// Detail-tab IDs in visual order.  The numeric value is both the internal tab
// id and the visual position in the tab bar, so `--tab N`, the docs and the
// rendered tab order always agree.  Keep this in sync with draw_ui().
enum TabId : int {
    TabManifest = 0,
    TabCheck = 1,
    TabLoadPlan = 2,
    TabAudit = 3,
    TabInspect = 4,
    TabFiles = 5,
    TabLocales = 6,
    TabBuilder = 7,
    TabPack = 8,
    TabApiCatalog = 9,
    TabPorts = 10,
    TabRun = 11,
    TabDiagnostics = 12,
    TabRelease = 13,
    kTabCount = 14,
};

struct AppState {
    rmwb::BridgeOptions bridge;
    std::string workspace;
    std::string cjk_font;
    std::vector<std::string> mods;
    int selected = -1;
    std::string manifest_text;
    std::string catalog_search;
    int catalog_section = 0;
    json catalog;
    bool catalog_loaded = false;
    json inspect_result;
    bool inspect_ran = false;
    json check_result;
    bool check_ran = false;
    json audit_result;
    bool audit_ran = false;
    std::string pack_out;
    std::string pack_output;
    bool pack_ran = false;
    json ports_result;
    bool ports_loaded = false;
    std::string ports_output;
    std::string catalog_selected;
    std::string catalog_selected_section;
    json api_result;
    bool api_ran = false;
    std::string api_error;
    json explain_result;
    bool explain_ran = false;
    std::string explain_error;
    json locale_report;
    bool locale_ran = false;
    std::string locale_error;
    json locale_fill_result;
    bool locale_fill_ran = false;
    bool locale_fill_write = false;
    std::string locale_fill_error;
    json deps_result;
    bool deps_ran = false;
    bool deps_available = true;
    std::string deps_error;
    json release_result;
    bool release_ran = false;
    bool release_available = true;
    std::string release_error;
    std::string release_mod;
    int release_exit_code = -1;
    // Release-tab distribution (index / install from index) and Author CI.
    // Checkboxes and text fields persist across mod switches; transient results
    // are cleared by reset_release() on a mod switch/reload/save.
    bool release_index_force = false;
    bool release_index_ran = false;
    bool release_index_ok = false;
    std::string release_index_dir;
    std::string release_index_path;
    // Optional signing options (editable; persist across mod switches):
    // `--sign-key` (empty = unsigned) and `--sig-out` (empty = CLI default
    // <out>/index.json.sig).  The Pack tab's pack_key is copied explicitly via
    // the "Use Pack key" button, never reused implicitly.
    std::string release_index_sign_key;
    std::string release_index_sig_out;
    std::string release_index_output;
    std::string release_index_log;
    bool release_install_force = false;
    bool release_install_ran = false;
    bool release_install_ok = false;
    bool release_install_dry_run = true;
    std::string release_install_index;
    // Optional `--index-sig` (empty = use an existing sibling <index>.sig
    // automatically only when Pack public key is set; otherwise no flag).
    std::string release_install_sig;
    // Last signature path copied into release_install_sig after a signed index
    // build, so a later unsigned rebuild (--force removes the stale signature)
    // can clear the auto-filled value without touching user-typed input.
    std::string release_install_sig_prefill;
    std::string release_install_target;
    std::string release_install_output;
    std::string release_install_log;
    std::string release_ci_repo;
    std::string release_ci_ref = "master";
    bool release_ci_force = false;
    bool release_ci_ran = false;
    bool release_ci_written = false;
    std::string release_ci_path;
    std::string release_ci_workflow;
    std::string release_ci_output;
    std::string release_ci_log;
    std::string release_ci_error;
    std::map<std::string, json> explain_topic_cache;
    std::string diag_mod;
    std::string relink_exe;
    std::string game_dir;
    bool overwrite_installed = false;
    std::string install_backup;
    std::string run_log;
    std::string run_log_path;
    bool run_ran = false;
    std::string editor;
    std::vector<std::string> mod_files;
    std::string selected_file;
    std::string file_preview;
    std::string file_edit;
    bool file_editable = false;
    bool file_modified = false;
    rmwb::LocalePanel locale;
    bool open_locale = false;
    rmwb::DepsPanel deps;
    rmwb::CreatePanel create;
    bool open_deps = false;
    bool open_check = false;
    std::string open_builder;
    int active_tab = TabManifest;
    int pending_tab = -1;
    bool light_theme = false;
    std::string ports_mods;
    std::string ports_hunts_out;
    std::string ports_command;
    std::string ports_build_module;
    std::string ports_build_root;
    std::string ports_build_sdk;
    std::string ports_build_cc;
    std::string ports_build_ndk;
    std::string ports_build_out;
    std::string ports_menu_sdk;
    std::string ports_menu_cc;
    std::string ports_menu_ndk;
    std::string ports_menu_out;
    std::string ports_menu_zip;
    std::string ports_menu_notes;
    std::string ports_map_source;
    std::string ports_map_template;
    std::string ports_map_quest;
    std::string ports_map_species;
    std::string ports_map_map;
    std::string ports_map_out;
    std::string builder_type = "item";
    std::string builder_mod_id = "my-item";
    std::string builder_native_id = "5301";
    std::string builder_name = "My Item";
    std::string builder_description;
    std::string builder_dest = "rmtool-out";
    std::string builder_content_key;
    std::string builder_icon_type = "20";
    std::string builder_rarity = "1";
    std::string builder_sell_price = "1";
    std::string builder_max_carry = "10";
    std::string builder_part = "0";
    std::string builder_model_id = "1";
    std::string builder_price = "180";
    std::string builder_defense = "12";
    std::string builder_weapon_kind = "gs";
    std::string builder_attack = "82";
    std::string builder_kire_type = "1";
    std::string builder_output;
    bool auto_refresh_log = true;
    double last_log_refresh = 0.0;
    std::string pack_key;
    std::string pack_pub;
    std::string pack_keygen_dir = "keys";
    std::string log;
    std::string status = "ready";
    bool scroll_log = false;
};

const char* kCatalogSections[] = {"All", "hooks", "events", "exports", "wasm_imports", "lua_api", "manifest", "content_fields"};

void append_log(AppState& state, const std::string& text);
std::string timestamp_now();
std::string trim_copy(const std::string& value);
void reset_diagnostics(AppState& state);
void reset_release(AppState& state);
std::string release_summary(const AppState& state);  // defined with the Release tab UI

enum class DialogTarget {
    Relink = 0,
    Workspace = 1,
    Ports = 2,
    Executable = 3,
    GameDir = 4,
    Editor = 5,
    PackKey = 6,
    PackPub = 7,
    BuilderDest,
    BatchSpec,
    CiRepo,
    ReleaseSignKey,
    ReleaseIndexSig,
    ReleaseSigOut,
};
SDL_Window* g_window = nullptr;

// SDL may deliver native file selections from a worker thread. Apply them
// between frames so an ImGui input buffer never changes during editing.
std::mutex dialog_mutex;
std::vector<std::pair<DialogTarget, std::string>> dialog_results;

void SDLCALL folder_dialog_cb(void* userdata, const char* const* filelist, int) {
    const auto target = static_cast<DialogTarget>(reinterpret_cast<intptr_t>(userdata));
    std::lock_guard<std::mutex> guard(dialog_mutex);
    dialog_results.emplace_back(target, filelist && filelist[0] ? filelist[0] : "");
}

void apply_selection(AppState& state, DialogTarget target, const std::string& chosen) {
    if (chosen.empty()) {
        append_log(state, "[dialog] cancelled or unavailable");
        return;
    }
    if (target == DialogTarget::BuilderDest) state.builder_dest = chosen;
    else if (target == DialogTarget::BatchSpec) state.create.spec = chosen;
    else if (target == DialogTarget::Relink) state.bridge.relink = chosen;
    else if (target == DialogTarget::Workspace) state.workspace = chosen;
    else if (target == DialogTarget::Ports) state.bridge.ports = chosen;
    else if (target == DialogTarget::Executable) state.relink_exe = chosen;
    else if (target == DialogTarget::GameDir) {
        state.game_dir = chosen;
        state.overwrite_installed = false;
        state.install_backup.clear();
    }
    else if (target == DialogTarget::Editor) state.editor = chosen;
    else if (target == DialogTarget::PackKey) state.pack_key = chosen;
    else if (target == DialogTarget::PackPub) state.pack_pub = chosen;
    else if (target == DialogTarget::CiRepo) state.release_ci_repo = chosen;
    else if (target == DialogTarget::ReleaseSignKey) state.release_index_sign_key = chosen;
    else if (target == DialogTarget::ReleaseIndexSig) state.release_install_sig = chosen;
    else if (target == DialogTarget::ReleaseSigOut) state.release_index_sig_out = chosen;
    state.status = "path selected";
}

void pick_folder(AppState& state, DialogTarget target) {
    if (!g_window) return;
    std::string initial;
    if (target == DialogTarget::Relink) initial = state.bridge.relink;
    else if (target == DialogTarget::Workspace) initial = state.workspace;
    else if (target == DialogTarget::Ports) initial = state.bridge.ports;
    else if (target == DialogTarget::GameDir) initial = state.game_dir;
    else if (target == DialogTarget::BuilderDest) initial = state.builder_dest;
    else if (target == DialogTarget::CiRepo) initial = state.release_ci_repo;
    SDL_ShowOpenFolderDialog(folder_dialog_cb, reinterpret_cast<void*>(static_cast<intptr_t>(target)), g_window,
                             initial.empty() ? nullptr : initial.c_str(), false);
}

void pick_file_target(AppState&, DialogTarget target, const std::string& initial) {
    if (!g_window) return;
    SDL_ShowOpenFileDialog(folder_dialog_cb, reinterpret_cast<void*>(static_cast<intptr_t>(target)), g_window,
                           nullptr, 0, initial.empty() ? nullptr : initial.c_str(), false);
}

void pick_save_target(AppState&, DialogTarget target, const std::string& initial) {
    if (!g_window) return;
    SDL_ShowSaveFileDialog(folder_dialog_cb, reinterpret_cast<void*>(static_cast<intptr_t>(target)), g_window,
                           nullptr, 0, initial.empty() ? nullptr : initial.c_str());
}

void pick_executable(AppState& state) {
    pick_file_target(state, DialogTarget::Executable, state.relink_exe);
}

bool split_command_line(const std::string& line, std::vector<std::string>& out) {
    out.clear();
    std::string current;
    char quote = 0;
    bool escaped = false;
    bool has_token = false;
    for (char c : line) {
        if (escaped) {
            current += c;
            escaped = false;
            has_token = true;
        } else if (c == '\\' && quote != '\'') {
            escaped = true;
            has_token = true;
        } else if (quote) {
            if (c == quote) quote = 0;
            else current += c;
            has_token = true;
        } else if (c == '"' || c == '\'') {
            quote = c;
            has_token = true;
        } else if (c == ' ' || c == '\t') {
            if (has_token) {
                out.push_back(current);
                current.clear();
                has_token = false;
            }
        } else {
            current += c;
            has_token = true;
        }
    }
    if (escaped || quote) return false;
    if (has_token) out.push_back(current);
    return true;
}

void open_path(AppState& state, const fs::path& path, const std::string& what) {
    auto encode = [](const std::string& raw) {
        static const char* hex = "0123456789ABCDEF";
        std::string out;
        for (unsigned char c : raw) {
            if ((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') ||
                c == '/' || c == ':' || c == '.' || c == '_' || c == '-' || c == '~') {
                out += static_cast<char>(c);
            } else {
                out += '%';
                out += hex[c >> 4];
                out += hex[c & 15];
            }
        }
        return out;
    };
    std::string generic = path.lexically_normal().generic_u8string();
    std::string url = (generic.rfind("/", 0) == 0 ? "file://" : "file:///") + encode(generic);
    if (!SDL_OpenURL(url.c_str())) {
        append_log(state, "[open] " + what + ": " + SDL_GetError());
        state.status = "open failed";
        return;
    }
    append_log(state, "[open] " + what + ": " + path.u8string());
    state.status = "opened " + what;
}

void open_editor(AppState& state, const fs::path& path) {
    if (state.editor.empty()) {
        open_path(state, path, path.filename().u8string());
        return;
    }
    std::error_code ec;
    const fs::path log_dir = fs::current_path(ec) / ".work" / "workbench-logs";
    fs::create_directories(log_dir, ec);
    const fs::path log_path = log_dir / ("editor-" + timestamp_now() + ".log");
    std::string error;
    if (!rmwb::launch_detached(state.editor, {path.u8string()}, path.parent_path().u8string(), log_path.u8string(), error)) {
        state.status = "editor launch failed";
        append_log(state, "[editor] " + error);
        return;
    }
    state.status = "editor launched";
    append_log(state, "[editor] " + state.editor + " " + path.u8string());
}

std::string read_text_file(const fs::path& path) {
    std::ifstream in(path, std::ios::binary);
    if (!in) return {};
    std::ostringstream ss;
    ss << in.rdbuf();
    return ss.str();
}

bool write_text_file(const fs::path& path, const std::string& text) {
    std::ofstream out(path, std::ios::binary | std::ios::trunc);
    if (!out) return false;
    out << text;
    return static_cast<bool>(out);
}

std::string timestamp_now() {
    std::time_t now = std::time(nullptr);
    std::tm tm_value{};
#ifdef _WIN32
    localtime_s(&tm_value, &now);
#else
    localtime_r(&now, &tm_value);
#endif
    char stamp[32];
    std::strftime(stamp, sizeof stamp, "%Y%m%d-%H%M%S", &tm_value);
    return stamp;
}

fs::path abs_from_cwd(const std::string& raw) {
    std::error_code ec;
    fs::path p = fs::u8path(raw);
    if (p.is_relative()) p = fs::current_path(ec) / p;
    return p.lexically_normal();
}

std::string lower(std::string value) {
    std::transform(value.begin(), value.end(), value.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
    return value;
}

void append_log(AppState& state, const std::string& text) {
    if (!state.log.empty() && state.log.back() != '\n') state.log += '\n';
    state.log += text;
    if (state.log.size() > 32000) state.log.erase(0, state.log.size() - 24000);
    state.scroll_log = true;
}

std::string clip_output(const std::string& text, size_t limit = 1200) {
    if (text.size() <= limit) return text;
    return text.substr(0, limit) + "\n... (truncated)";
}

// --------------------------------------------------------------------------- mod scanning / commands

std::string mod_display_name(const std::string& path) {
    fs::path dir = fs::u8path(path);
    std::string text = read_text_file(dir / "mod.ini");
    std::string id, kind, name;
    std::istringstream in(text);
    std::string line;
    while (std::getline(in, line)) {
        auto hash = line.find('#');
        if (hash != std::string::npos) line.erase(hash);
        auto eq = line.find('=');
        if (eq == std::string::npos) continue;
        std::string key = line.substr(0, eq);
        std::string value = line.substr(eq + 1);
        auto trim = [](std::string& s) {
            while (!s.empty() && (s.back() == ' ' || s.back() == '\t' || s.back() == '\r')) s.pop_back();
            size_t i = 0;
            while (i < s.size() && (s[i] == ' ' || s[i] == '\t')) ++i;
            s.erase(0, i);
        };
        trim(key);
        trim(value);
        if (key == "id") id = value;
        else if (key == "kind") kind = value;
        else if (key == "name") name = value;
    }
    if (id.empty()) id = dir.filename().u8string();
    std::string label = id;
    if (!kind.empty()) label += " [" + kind + "]";
    if (!name.empty() && name != id) label += " - " + name;
    return label;
}

void scan_mod_files(AppState& state, bool preserve_selection = false);

void load_file_preview(AppState& state) {
    state.file_preview.clear();
    if (state.selected < 0 || state.selected >= static_cast<int>(state.mods.size()) || state.selected_file.empty()) return;
    fs::path path = fs::u8path(state.mods[state.selected]) / fs::u8path(state.selected_file);
    std::ifstream in(path, std::ios::binary);
    if (!in) {
        state.file_preview = "(cannot read file)";
        // Never keep a previous file's editable buffer/flag around: Save would
        // otherwise write stale content into the unreadable path.
        state.file_edit.clear();
        state.file_editable = false;
        state.file_modified = false;
        return;
    }
    std::string data;
    char buffer[4096];
    while (in && data.size() < 96 * 1024) {
        in.read(buffer, sizeof buffer);
        data.append(buffer, static_cast<size_t>(in.gcount()));
    }
    const bool truncated = static_cast<bool>(in);
    // Avoid dumping obvious binary files into the text view/editor.
    for (unsigned char c : data) {
        if (c == 0) {
            state.file_preview = "(binary file; open with default app or external editor)";
            state.file_edit.clear();
            state.file_editable = false;
            state.file_modified = false;
            return;
        }
    }
    state.file_editable = !truncated;
    state.file_modified = false;
    state.file_edit = data;
    state.file_preview = truncated ? data + "\n... (truncated at 96 KB; read-only)" : data;
}

void save_file(AppState& state) {
    if (state.selected < 0 || state.selected_file.empty() || !state.file_editable) {
        state.status = "no editable file selected";
        return;
    }
    const fs::path path = fs::u8path(state.mods[state.selected]) / fs::u8path(state.selected_file);
    if (!write_text_file(path, state.file_edit)) {
        state.status = "file save failed";
        append_log(state, "[save file] failed: " + path.u8string());
        return;
    }
    state.file_modified = false;
    state.file_preview = state.file_edit;
    state.check_ran = false;
    if (state.selected_file == "mod.ini" || state.selected_file == "enabled.txt") state.deps = {};
    if (state.selected_file.rfind("locales/", 0) == 0) state.locale = {};
    reset_diagnostics(state);
    reset_release(state);
    state.status = "saved " + state.selected_file;
    append_log(state, "[save file] " + path.u8string());
}

void scan_mod_files(AppState& state, bool preserve_selection) {
    state.mod_files.clear();
    if (!preserve_selection) {
        state.selected_file.clear();
        state.file_preview.clear();
        state.file_modified = false;
    }
    if (state.selected < 0 || state.selected >= static_cast<int>(state.mods.size())) return;
    const fs::path root = fs::u8path(state.mods[state.selected]);
    static const char* extensions[] = {".lua", ".ini", ".json", ".md", ".c", ".h", ".hpp", ".rs", ".toml", ".txt", ".jsonc", ".xml"};
    std::error_code ec;
    for (fs::recursive_directory_iterator it(root, fs::directory_options::skip_permission_denied, ec), end; it != end && !ec; it.increment(ec)) {
        if (it->is_directory(ec)) {
            const std::string name = it->path().filename().u8string();
            if (name == ".git" || name == "target" || name == "build" || name == "__pycache__" || name == "node_modules" || name == "data") {
                it.disable_recursion_pending();
            }
            continue;
        }
        if (!it->is_regular_file(ec)) continue;
        if (it.depth() > 2) continue;
        const std::string ext = it->path().extension().u8string();
        bool wanted = false;
        for (const char* candidate : extensions) {
            if (ext == candidate) {
                wanted = true;
                break;
            }
        }
        if (!wanted) continue;
        state.mod_files.push_back(fs::relative(it->path(), root, ec).generic_u8string());
    }
    std::sort(state.mod_files.begin(), state.mod_files.end());
    if (preserve_selection) {
        if (!state.file_modified && state.selected_file.rfind("locales/", 0) == 0)
            load_file_preview(state);
        return;
    }
    for (const std::string& file : state.mod_files) {
        if (file == "mod.ini") {
            state.selected_file = file;
            break;
        }
    }
    if (state.selected_file.empty() && !state.mod_files.empty()) state.selected_file = state.mod_files.front();
    load_file_preview(state);
}

void load_manifest(AppState& state) {
    state.locale = {};
    state.overwrite_installed = false;
    state.install_backup.clear();
    state.manifest_text.clear();
    state.inspect_ran = false;
    state.check_ran = false;
    state.audit_ran = false;
    state.pack_ran = false;
    reset_diagnostics(state);
    reset_release(state);
    state.inspect_result = json();
    state.check_result = json();
    state.audit_result = json();
    state.pack_output.clear();
    if (state.selected < 0 || state.selected >= static_cast<int>(state.mods.size())) {
        state.pack_out.clear();
        return;
    }
    const fs::path mod_dir = fs::u8path(state.mods[state.selected]);
    state.manifest_text = read_text_file(mod_dir / "mod.ini");
    state.pack_out = "rmtool-out/" + mod_dir.filename().u8string() + ".rmod";
    scan_mod_files(state);
}

void scan_mods(AppState& state) {
    state.deps = {};
    state.mods.clear();
    state.selected = -1;
    std::error_code ec;
    fs::path root = fs::u8path(state.workspace);
    if (state.workspace.empty() || !fs::is_directory(root, ec)) {
        state.status = "workspace not found: " + state.workspace;
        load_manifest(state);
        return;
    }
    if (fs::is_regular_file(root / "mod.ini", ec)) {
        state.mods.push_back(root.u8string());
    } else {
        for (fs::recursive_directory_iterator it(root, fs::directory_options::skip_permission_denied, ec), end; it != end && !ec; it.increment(ec)) {
            if (!it->is_directory(ec)) continue;
            const std::string name = it->path().filename().u8string();
            if (name == ".git" || name == "target" || name == "build" || name == "__pycache__" ||
                name == "node_modules" || name.rfind(".rmworkbench-install-", 0) == 0) {
                it.disable_recursion_pending();
                continue;
            }
            if (it.depth() > 3) {
                it.disable_recursion_pending();
                continue;
            }
            if (fs::is_regular_file(it->path() / "mod.ini", ec)) {
                state.mods.push_back(it->path().u8string());
                it.disable_recursion_pending();
            }
        }
    }
    std::sort(state.mods.begin(), state.mods.end());
    state.mods.erase(std::unique(state.mods.begin(), state.mods.end()), state.mods.end());
    if (!state.mods.empty()) state.selected = 0;
    load_manifest(state);
    state.status = "scanned " + std::to_string(state.mods.size()) + " mod(s)";
}

bool ensure_catalog(AppState& state) {
    std::string error;
    int code = 0;
    json result;
    if (!rmwb::run_rmtool_json(state.bridge, {"catalog", "--json"}, result, code, error)) {
        state.catalog_loaded = false;
        state.status = "catalog failed";
        append_log(state, "[catalog] " + error);
        return false;
    }
    state.catalog = result;
    state.catalog_loaded = true;
    state.status = "catalog loaded";
    append_log(state, "[catalog] loaded from " + state.bridge.relink);
    return true;
}

bool run_catalog(AppState& state, bool force) {
    if (state.catalog_loaded && !force) return true;
    return ensure_catalog(state);
}

void run_check(AppState& state) {
    if (state.selected < 0) {
        state.status = "no mod selected";
        return;
    }
    std::string error;
    int code = 0;
    json result;
    const std::string mod = state.mods[state.selected];
    if (!rmwb::run_rmtool_json(state.bridge, {"check", "--json", mod}, result, code, error)) {
        state.check_ran = true;
        state.check_result = json();
        state.status = "check failed";
        append_log(state, "[check] " + error);
        return;
    }
    state.check_result = result;
    state.check_ran = true;
    bool ok = result.value("ok", false);
    state.status = ok ? "check OK" : "check reported errors";
    append_log(state, "[check] " + fs::u8path(mod).filename().u8string() + (ok ? ": OK" : ": errors"));
}

void run_inspect(AppState& state) {
    if (state.selected < 0) {
        state.status = "no mod selected";
        return;
    }
    std::string error;
    int code = 0;
    json result;
    const std::string mod = state.mods[state.selected];
    if (!rmwb::run_rmtool_json(state.bridge, {"inspect", "--json", mod}, result, code, error)) {
        state.inspect_ran = true;
        state.inspect_result = json();
        state.status = "inspect failed";
        append_log(state, "[inspect] " + error);
        return;
    }
    state.inspect_result = result;
    state.inspect_ran = true;
    bool ok = result.value("ok", false);
    state.status = ok ? "inspect OK" : "inspect reported errors";
    append_log(state, "[inspect] " + fs::u8path(mod).filename().u8string() + (ok ? ": OK" : ": errors"));
}

void run_audit(AppState& state) {
    if (state.selected < 0) {
        state.status = "no mod selected";
        return;
    }
    std::string error;
    int code = 0;
    json result;
    const std::string mod = state.mods[state.selected];
    if (!rmwb::run_rmtool_json(state.bridge, {"audit", "--json", mod}, result, code, error)) {
        state.audit_ran = true;
        state.audit_result = json();
        state.status = "audit failed";
        append_log(state, "[audit] " + error);
        return;
    }
    state.audit_result = result;
    state.audit_ran = true;
    state.status = "audit complete";
    append_log(state, "[audit] " + fs::u8path(mod).filename().u8string() + " (rmod_audit --json)");
}

void run_ports_list(AppState& state) {
    if (state.bridge.ports.empty()) {
        state.ports_loaded = false;
        state.status = "ports path not set";
        append_log(state, "[ports] set the MHGUXX-Monster-Ports path first");
        return;
    }
    std::string error;
    int code = 0;
    json result;
    if (!rmwb::run_rmtool_json(state.bridge, {"ports", "list", "--json"}, result, code, error)) {
        state.ports_loaded = false;
        state.ports_result = json();
        state.status = "ports list failed";
        append_log(state, "[ports] " + error);
        return;
    }
    state.ports_result = result;
    state.ports_loaded = true;
    const size_t count = result.contains("modules") && result["modules"].is_array() ? result["modules"].size() : 0;
    if (state.ports_build_module.empty() && result.contains("modules") && result["modules"].is_array()) {
        std::string fallback;
        std::error_code ec;
        for (const auto& row : result["modules"]) {
            if (!row.is_object()) continue;
            const std::string name = row.value("module", "");
            if (name.empty()) continue;
            if (fallback.empty()) fallback = name;
            // Prefer a module that Monster-Ports can actually build (tools/build_port.py
            // discovers ports/<module>/recipe.py); registry-only entries would be rejected.
            if (!state.bridge.ports.empty() && fs::is_regular_file(fs::u8path(state.bridge.ports) / "ports" / name / "recipe.py", ec)) {
                state.ports_build_module = name;
                break;
            }
        }
        if (state.ports_build_module.empty()) state.ports_build_module = fallback;
    }
    if (state.ports_build_sdk.empty() && !state.bridge.relink.empty()) {
        std::error_code ec;
        const fs::path runtime = fs::u8path(state.bridge.relink) / "runtime";
        if (fs::is_regular_file(runtime / "mod_native.h", ec)) {
            state.ports_build_sdk = runtime.lexically_normal().u8string();
        }
    }
    // Menu form defaults: reuse the resolved Build SDK (or <relink>/runtime when
    // the Build form has none) and copy the Build form's CC/NDK while the Menu
    // fields are still empty.  Both forms stay independently editable afterwards.
    if (trim_copy(state.ports_menu_sdk).empty()) {
        const std::string build_sdk = trim_copy(state.ports_build_sdk);
        if (!build_sdk.empty()) {
            state.ports_menu_sdk = build_sdk;
        } else if (!state.bridge.relink.empty()) {
            std::error_code ec;
            const fs::path runtime = fs::u8path(state.bridge.relink) / "runtime";
            if (fs::is_regular_file(runtime / "mod_native.h", ec)) state.ports_menu_sdk = runtime.lexically_normal().u8string();
        }
    }
    if (trim_copy(state.ports_menu_cc).empty() && !trim_copy(state.ports_build_cc).empty()) state.ports_menu_cc = trim_copy(state.ports_build_cc);
    if (trim_copy(state.ports_menu_ndk).empty() && !trim_copy(state.ports_build_ndk).empty()) state.ports_menu_ndk = trim_copy(state.ports_build_ndk);
    // Map-port default source: the built module directory relative to the
    // Monster-Ports root (map_port.py runs with cwd = checkout root).
    if (trim_copy(state.ports_map_source).empty() && !trim_copy(state.ports_build_module).empty()) {
        state.ports_map_source = "runtime_mods/" + trim_copy(state.ports_build_module);
    }
    state.status = "ports modules: " + std::to_string(count);
    append_log(state, "[ports] loaded " + std::to_string(count) + " module(s) from " + state.bridge.ports);
}

void run_api_search(AppState& state, const std::string& query) {
    state.api_ran = true;
    state.api_error.clear();
    state.api_result = json();
    if (query.empty()) return;
    std::string error;
    int code = 0;
    json result;
    if (!rmwb::run_rmtool_json(state.bridge, {"api", "--json", "--limit", "12", query}, result, code, error)) {
        state.api_error = error;
        state.status = "api search failed";
        append_log(state, "[api] " + error);
        return;
    }
    state.api_result = result;
    const size_t count = result.contains("matches") && result["matches"].is_array() ? result["matches"].size() : 0;
    state.status = "api matches: " + std::to_string(count);
    append_log(state, "[api] \"" + query + "\" -> " + std::to_string(count) + " match(es)");
}

// --------------------------------------------------------------------------- M3 diagnostics helpers (explain / locale / deps / snippet)

std::string trim_copy(const std::string& value) {
    size_t begin = 0;
    size_t end = value.size();
    while (begin < end && (value[begin] == ' ' || value[begin] == '\t' || value[begin] == '\r' || value[begin] == '\n')) ++begin;
    while (end > begin && (value[end - 1] == ' ' || value[end - 1] == '\t' || value[end - 1] == '\r' || value[end - 1] == '\n')) --end;
    return value.substr(begin, end - begin);
}

// The rmtool JSON contract occasionally uses null for absent optional strings
// (e.g. deps edges[].issue / installed_version), so read strings/bools safely.
std::string json_string(const json& object, const char* key, const std::string& fallback = std::string()) {
    if (!object.is_object() || !object.contains(key)) return fallback;
    const json& value = object[key];
    return value.is_string() ? value.get<std::string>() : fallback;
}

bool json_bool(const json& object, const char* key, bool fallback) {
    if (!object.is_object() || !object.contains(key)) return fallback;
    const json& value = object[key];
    return value.is_boolean() ? value.get<bool>() : fallback;
}

// Read a JSON member without asserting on a missing key (reports from an older
// or partial CLI must never crash the UI).  Missing keys fall back to an empty
// object; callers check is_object()/is_array() before reading contents.
const json& json_field(const json& object, const char* key) {
    static const json empty = json::object();
    if (!object.is_object() || !object.contains(key)) return empty;
    return object[key];
}

size_t json_array_size(const json& object, const char* key) {
    const json& value = json_field(object, key);
    return value.is_array() ? value.size() : 0;
}

// run_rmtool_json() reports invalid JSON as "invalid JSON from ...: <exception>
// --- output --- <merged stdout/stderr>"; for the UI show the CLI's own friendly
// error line (e.g. "rmtool: error: argument COMMAND: invalid choice: 'deps'")
// instead of the JSON parse exception.
std::string cli_error_summary(const std::string& error) {
    std::string text = error;
    const std::string marker = "--- output ---";
    const size_t marker_pos = text.find(marker);
    if (marker_pos != std::string::npos) text = text.substr(marker_pos + marker.size());
    std::vector<std::string> lines;
    std::istringstream stream(text);
    std::string line;
    while (std::getline(stream, line)) {
        const std::string trimmed = trim_copy(line);
        if (!trimmed.empty()) lines.push_back(trimmed);
    }
    for (const std::string& item : lines) {
        if (item.rfind("rmtool: error:", 0) == 0) return clip_output(item, 600);
    }
    for (const std::string& item : lines) {
        if (item.rfind("rmtool:", 0) == 0) return clip_output(item, 600);
    }
    if (!lines.empty()) {
        if (lines.front().rfind("Traceback", 0) == 0) return clip_output(lines.back(), 600);
        if (lines.front().rfind("usage:", 0) != 0) return clip_output(lines.front(), 600);
    }
    return clip_output(trim_copy(error), 600);
}

// True when the CLI itself does not know the subcommand (e.g. `rmtool deps`
// before it is wired); argparse exits 2 with usage + "invalid choice" on stderr.
bool cli_command_missing(const std::string& error) {
    return error.find("invalid choice") != std::string::npos || error.find("unrecognized arguments") != std::string::npos ||
           error.find("No module named") != std::string::npos || error.find("unknown command") != std::string::npos;
}

// Quote one value for the workbench's custom ports command line so that
// split_command_line() returns it unchanged (handles spaces, quotes and
// Windows-style backslashes; paths with backslashes are single-quoted because
// the splitter keeps backslashes literal inside single quotes).
std::string quote_port_arg(const std::string& value) {
    bool needs_quotes = false;
    for (char c : value) {
        if (c == ' ' || c == '\t' || c == '"' || c == '\'' || c == '\\') {
            needs_quotes = true;
            break;
        }
    }
    if (!needs_quotes) return value;
    if (value.find('\\') != std::string::npos && value.find('\'') == std::string::npos) {
        return "'" + value + "'";
    }
    std::string out = "\"";
    for (char c : value) {
        if (c == '"' || c == '\\') out += '\\';
        out += c;
    }
    out += '"';
    return out;
}

// Build the `build <module> [--root ...]` command from the Ports form fields.
// Only non-empty fields are appended; the command is placed in ports_command
// for review/edit before Run build.  Flags match Monster-Ports tools/build_port.py:
//   build MODULE --root DIR --sdk DIR --cc PATH --ndk DIR --out DIR
bool build_ports_command(AppState& state) {
    const std::string module = trim_copy(state.ports_build_module);
    if (module.empty()) {
        state.status = "build module required";
        append_log(state, "[ports build] enter a module (e.g. pink-rathian); modules come from Monster-Ports ports/*/recipe.py");
        return false;
    }
    std::string command = "build " + quote_port_arg(module);
    auto append_field = [&](const char* flag, const std::string& raw) {
        const std::string value = trim_copy(raw);
        if (value.empty()) return;
        command += " ";
        command += flag;
        command += " ";
        command += quote_port_arg(value);
    };
    append_field("--root", state.ports_build_root);
    append_field("--sdk", state.ports_build_sdk);
    append_field("--cc", state.ports_build_cc);
    append_field("--ndk", state.ports_build_ndk);
    append_field("--out", state.ports_build_out);
    state.ports_command = command;
    return true;
}

// First tokens accepted by run_ports_custom(): Monster-Ports actions forwarded
// through `rmtool --ports <dir> ports <action> ...`.
bool is_known_ports_action(const std::string& token) {
    static const char* known[] = {"info", "list", "check", "render", "reserve", "build", "menu", "map-port", "run"};
    for (const char* name : known) {
        if (token == name) return true;
    }
    return false;
}

// Turn a form-generated ports command into its preflight variant by inserting
// `--dry-run` right after the action token: `build --dry-run ...`,
// `menu --dry-run ...`, `map-port --dry-run ...`.  rmtool ports consumes
// --dry-run anywhere after the action and validates without running the
// Monster-Ports script or creating output.  The rest of the command text (and
// its quoting) is kept verbatim.  Returns an empty string for an empty command,
// unbalanced quotes, or anything other than build/menu/map-port; returns the
// command unchanged when it already contains a --dry-run token.
std::string ports_validate_command(const std::string& command_line) {
    const std::string line = trim_copy(command_line);
    if (line.empty()) return {};
    std::vector<std::string> tokens;
    if (!split_command_line(line, tokens) || tokens.empty()) return {};
    const std::string& action = tokens[0];
    if (action != "build" && action != "menu" && action != "map-port") return {};
    if (std::find(tokens.begin(), tokens.end(), "--dry-run") != tokens.end()) return line;
    // The form builders always emit the action as a bare first token.
    if (line.rfind(action, 0) != 0) return {};
    size_t pos = action.size();
    if (pos < line.size() && line[pos] != ' ' && line[pos] != '\t') return {};
    if (pos >= line.size()) return line + " --dry-run";
    return line.substr(0, pos) + " --dry-run" + line.substr(pos);
}

// Join required-field labels for a compact validation status ("SDK/CC/NDK").
std::string join_field_labels(const std::vector<std::string>& labels) {
    std::string out;
    for (const std::string& label : labels) {
        if (!out.empty()) out += "/";
        out += label;
    }
    return out;
}

// True for an optionally signed decimal integer literal.  map_port.py declares
// --quest/--species/--map with argparse type=int, so non-integers are rejected
// here before Fill/Run; range and semantic checks stay in map_port.py.
bool is_integer_literal(const std::string& raw) {
    const std::string value = trim_copy(raw);
    if (value.empty()) return false;
    size_t index = 0;
    if (value[0] == '+' || value[0] == '-') index = 1;
    if (index >= value.size()) return false;
    for (; index < value.size(); ++index) {
        if (!std::isdigit(static_cast<unsigned char>(value[index]))) return false;
    }
    return true;
}

// Build the `menu --sdk ... --cc ... --ndk ... --out ... [--zip ...] [--notes ...]`
// command from the Menu form fields.  Flags match Monster-Ports tools/build_menu.py:
// --sdk/--cc/--ndk/--out are required; --zip and --notes are optional but must be
// supplied together (build_menu.py: "Use --zip and --notes together").  On a
// validation error the command is left untouched so Fill/Run cannot execute a
// partial command.
bool build_menu_command(AppState& state) {
    const std::string sdk = trim_copy(state.ports_menu_sdk);
    const std::string cc = trim_copy(state.ports_menu_cc);
    const std::string ndk = trim_copy(state.ports_menu_ndk);
    const std::string out = trim_copy(state.ports_menu_out);
    const std::string zip = trim_copy(state.ports_menu_zip);
    const std::string notes = trim_copy(state.ports_menu_notes);
    std::vector<std::string> missing;
    if (sdk.empty()) missing.push_back("SDK");
    if (cc.empty()) missing.push_back("CC");
    if (ndk.empty()) missing.push_back("NDK");
    if (out.empty()) missing.push_back("Out");
    if (!missing.empty()) {
        const std::string labels = join_field_labels(missing);
        state.status = "menu requires " + labels;
        append_log(state, "[ports menu] required field(s) missing: " + labels + " (--sdk/--cc/--ndk/--out; flags match tools/build_menu.py)");
        return false;
    }
    if (zip.empty() != notes.empty()) {
        state.status = "menu --zip and --notes must be used together";
        append_log(state, "[ports menu] --zip and --notes must be used together (tools/build_menu.py rejects one without the other)");
        return false;
    }
    std::string command = "menu --sdk " + quote_port_arg(sdk) + " --cc " + quote_port_arg(cc) + " --ndk " + quote_port_arg(ndk) +
                          " --out " + quote_port_arg(out);
    if (!zip.empty()) command += " --zip " + quote_port_arg(zip) + " --notes " + quote_port_arg(notes);
    state.ports_command = command;
    return true;
}

// Build the `map-port --source ... --template ... --quest ... --species ... --map ... --out ...`
// command from the Map-port form fields.  Flags match Monster-Ports
// tools/map_port.py, where all six arguments are required and --quest/--species/
// --map are integers.  On a validation error the command is left untouched.
bool build_map_port_command(AppState& state) {
    const std::string source = trim_copy(state.ports_map_source);
    const std::string tmpl = trim_copy(state.ports_map_template);
    const std::string quest = trim_copy(state.ports_map_quest);
    const std::string species = trim_copy(state.ports_map_species);
    const std::string map = trim_copy(state.ports_map_map);
    const std::string out = trim_copy(state.ports_map_out);
    std::vector<std::string> missing;
    if (source.empty()) missing.push_back("Source");
    if (tmpl.empty()) missing.push_back("Template");
    if (quest.empty()) missing.push_back("Quest");
    if (species.empty()) missing.push_back("Species");
    if (map.empty()) missing.push_back("Map");
    if (out.empty()) missing.push_back("Out");
    if (!missing.empty()) {
        const std::string labels = join_field_labels(missing);
        state.status = "map-port requires " + labels;
        append_log(state, "[ports map-port] required field(s) missing: " + labels +
                              " (all of --source/--template/--quest/--species/--map/--out; flags match tools/map_port.py)");
        return false;
    }
    std::vector<std::string> non_integer;
    if (!is_integer_literal(quest)) non_integer.push_back("Quest");
    if (!is_integer_literal(species)) non_integer.push_back("Species");
    if (!is_integer_literal(map)) non_integer.push_back("Map");
    if (!non_integer.empty()) {
        const std::string labels = join_field_labels(non_integer);
        state.status = "map-port " + labels + (non_integer.size() == 1 ? " must be an integer" : " must be integers");
        append_log(state, "[ports map-port] " + labels + " must be integers (--quest/--species/--map are type=int in tools/map_port.py)");
        return false;
    }
    state.ports_command = "map-port --source " + quote_port_arg(source) + " --template " + quote_port_arg(tmpl) + " --quest " + quest +
                          " --species " + species + " --map " + map + " --out " + quote_port_arg(out);
    return true;
}

// Build the pasteable snippet for the selected API catalog entry.  The section
// is recorded when the entry is selected in the list; catalog list text that
// combines fields (wasm declaration, manifest sample) is split back out.
std::string catalog_snippet(const std::string& section, const std::string& selected) {
    if (section == "hooks") {
        return "rm.hook(\"" + selected + "\", rm.BEFORE, 0, function(call)\n  -- TODO\n  rm.call_next(call)\nend)";
    }
    if (section == "events") {
        return "rm.event(\"" + selected + "\", 0, function(kind)\n  -- TODO\nend)";
    }
    if (section == "lua_api") {
        if (selected.rfind("rm.", 0) == 0) return selected;
        return "-- TODO: rm support for " + selected;
    }
    if (section == "wasm_imports") {
        const std::string sep = "  -  ";
        const size_t pos = selected.find(sep);
        return pos == std::string::npos ? selected : selected.substr(pos + sep.size());
    }
    if (section == "manifest") {
        const size_t pos = selected.find(" = ");
        if (pos == std::string::npos) return selected;
        std::string sample = selected.substr(pos + 3);
        static const std::string required_suffix = "   (required)";
        if (sample.size() > required_suffix.size() &&
            sample.compare(sample.size() - required_suffix.size(), required_suffix.size(), required_suffix) == 0) {
            sample.erase(sample.size() - required_suffix.size());
        }
        return sample;
    }
    return selected;  // exports, content_fields, and unknown/default sections
}

// --------------------------------------------------------------------------- catalog snippet insertion

// Code files that can receive an inserted snippet: .lua uses `--` comments and
// .c/.h/.hpp/.rs use `//`.  Data files (.ini/.json/.txt/...) are not snippet
// targets; an unsaved edit there is never discarded to make room for a snippet.
bool is_snippet_code_file(const std::string& file) {
    const std::string ext = lower(fs::u8path(file).extension().u8string());
    return ext == ".lua" || ext == ".c" || ext == ".h" || ext == ".hpp" || ext == ".rs";
}

bool is_snippet_lua_file(const std::string& file) {
    return lower(fs::u8path(file).extension().u8string()) == ".lua";
}

std::string snippet_comment_prefix(const std::string& file) {
    const std::string ext = lower(fs::u8path(file).extension().u8string());
    if (ext == ".lua") return "--";
    if (ext == ".c" || ext == ".h" || ext == ".hpp" || ext == ".rs") return "//";
    return {};
}

// Comment header inserted above each pasted snippet, e.g.
//   -- rmtool catalog snippet: hooks/game.actor.draw
//   // rmtool catalog snippet: wasm_imports/rm_log  -  extern void rm_log(...)
// Newlines/tabs in the selected entry are flattened so the header is one line.
std::string catalog_snippet_header(const std::string& section, const std::string& selected, const std::string& file) {
    const std::string prefix = snippet_comment_prefix(file);
    if (prefix.empty()) return {};
    std::string entry = selected;
    for (char& c : entry) {
        if (c == '\r' || c == '\n' || c == '\t') c = ' ';
    }
    entry = trim_copy(entry);
    return prefix + " rmtool catalog snippet: " + (section.empty() ? "raw" : section) + "/" + entry;
}

// Append one snippet block to an existing buffer: a single blank line separates
// existing content from the header (no leading blank line in an empty file) and
// the result always ends with a newline.  Pure helper (no I/O).
std::string append_catalog_snippet_text(const std::string& existing, const std::string& snippet, const std::string& header) {
    std::string out = existing;
    if (!out.empty()) {
        if (out.back() != '\n') out += '\n';
        if (!(out.size() >= 2 && out[out.size() - 2] == '\n')) out += '\n';
    }
    if (!header.empty()) {
        out += header;
        out += '\n';
    }
    out += snippet;
    if (out.empty() || out.back() != '\n') out += '\n';
    return out;
}

struct SnippetInsertPlan {
    bool ok = false;
    bool switch_file = false;  // target is not the currently loaded file; load it first
    std::string file;
    std::string header;
    std::string snippet;
    std::string error;
};

// Decide where Insert snippet writes (pure: never touches disk or state):
//  1. the current file when it is editable and has a code extension;
//  2. otherwise the first .lua in state.mod_files (insert_catalog_snippet loads
//     it first); refused when the current file has unsaved edits so those edits
//     are never discarded;
//  3. otherwise refused with an actionable error.
SnippetInsertPlan plan_catalog_snippet_insert(const AppState& state) {
    SnippetInsertPlan plan;
    if (state.selected < 0 || state.selected >= static_cast<int>(state.mods.size())) {
        plan.error = "select a mod first";
        return plan;
    }
    if (state.catalog_selected.empty()) {
        plan.error = "select a catalog entry first";
        return plan;
    }
    const std::string section = state.catalog_selected_section;
    plan.snippet = catalog_snippet(section, state.catalog_selected);
    auto assign = [&](const std::string& file, bool switch_file) {
        plan.ok = true;
        plan.switch_file = switch_file;
        plan.file = file;
        plan.header = catalog_snippet_header(section, state.catalog_selected, file);
    };
    if (state.file_editable && is_snippet_code_file(state.selected_file)) {
        assign(state.selected_file, false);
        return plan;
    }
    if (state.file_modified) {
        plan.error = "save or open a .lua file in Files tab first";
        return plan;
    }
    for (const std::string& file : state.mod_files) {
        if (!is_snippet_lua_file(file)) continue;
        assign(file, file != state.selected_file);
        return plan;
    }
    plan.error = "no .lua file in this mod; open a .lua file in Files tab first";
    return plan;
}

// Insert the selected catalog snippet into the target chosen by
// plan_catalog_snippet_insert().  Never writes to disk: the target buffer is
// marked modified and must be saved explicitly in the Files tab.
bool insert_catalog_snippet(AppState& state) {
    const SnippetInsertPlan plan = plan_catalog_snippet_insert(state);
    if (!plan.ok) {
        if (plan.error == "save or open a .lua file in Files tab first" && state.file_modified && !state.selected_file.empty()) {
            append_log(state, "[catalog] unsaved edits to " + state.selected_file + " would be discarded");
        }
        state.status = "insert failed: " + plan.error;
        append_log(state, "[catalog] insert refused: " + plan.error);
        return false;
    }
    if (plan.switch_file) {
        state.selected_file = plan.file;
        load_file_preview(state);
    }
    if (!state.file_editable) {
        const std::string error = plan.file + " is not editable (binary, unreadable or >96KB); open another code file in Files tab first";
        state.status = "insert failed: " + error;
        append_log(state, "[catalog] insert refused: " + error);
        return false;
    }
    const std::string updated = append_catalog_snippet_text(state.file_edit, plan.snippet, plan.header);
    state.file_edit = updated;
    state.file_preview = updated;
    state.file_modified = true;
    const std::string section_label = state.catalog_selected_section.empty() ? "raw" : state.catalog_selected_section;
    state.status = "inserted into " + plan.file + " (unsaved)";
    append_log(state, "[catalog] inserted snippet [" + section_label + "] into " + plan.file +
                          (plan.switch_file ? " (loaded first .lua)" : "") + "; unsaved; Save in Files tab");
    return true;
}

void reset_diagnostics(AppState& state) {
    state.explain_ran = false;
    state.explain_result = json();
    state.explain_error.clear();
    state.locale_ran = false;
    state.locale_report = json();
    state.locale_error.clear();
    state.locale_fill_ran = false;
    state.locale_fill_write = false;
    state.locale_fill_result = json();
    state.locale_fill_error.clear();
    state.deps_ran = false;
    state.deps_result = json();
    state.deps_available = true;
    state.deps_error.clear();
    state.diag_mod.clear();
}

// Release review is read-only and independent of the diagnostics cache: reset it
// only when the selected mod or its files change, so switching between tabs does
// not re-run `rmtool release`, while a mod switch / reload / save refreshes it on
// the next visit (same lazy pattern as Diagnostics' diag_mod).
void reset_release(AppState& state) {
    state.release_ran = false;
    state.release_result = json();
    state.release_available = true;
    state.release_error.clear();
    state.release_mod.clear();
    state.release_exit_code = -1;
    // Distribution/CI results are tied to the current pack_out/mod/game root;
    // drop them on a mod switch, reload or save.  Editable fields (force
    // checkboxes, index override, signing key/sig-out/index-sig, CI repo/ref)
    // and the "last preview" CI YAML stay so the user does not lose typed input;
    // the signature-prefill tracker also stays so a signed index's auto-filled
    // Index signature can still be cleared by a later unsigned rebuild.
    state.release_index_ran = false;
    state.release_index_ok = false;
    state.release_index_dir.clear();
    state.release_index_path.clear();
    state.release_index_output.clear();
    state.release_index_log.clear();
    state.release_install_ran = false;
    state.release_install_ok = false;
    state.release_install_dry_run = true;
    state.release_install_target.clear();
    state.release_install_output.clear();
    state.release_install_log.clear();
}

json fetch_explain_topic(AppState& state, const std::string& id) {
    auto cached = state.explain_topic_cache.find(id);
    if (cached != state.explain_topic_cache.end()) return cached->second;
    json picked = nullptr;
    if (!id.empty()) {
        json result;
        int code = 0;
        std::string error;
        if (rmwb::run_rmtool_json(state.bridge, {"explain", id, "--json"}, result, code, error) &&
            result.is_object() && result.contains("matches") && result["matches"].is_array() && !result["matches"].empty()) {
            picked = result["matches"][0];
        } else {
            append_log(state, "[explain] fallback lookup for topic '" + id + "' failed" + (error.empty() ? "" : ": " + clip_output(error, 300)));
        }
    }
    state.explain_topic_cache[id] = picked;
    return picked;
}

// explain --check normally includes cause/fix/see per topic; if a topic lacks
// them, fall back to `rmtool explain <id> --json` and fill the missing fields.
void enrich_explain_topics(AppState& state, json& result) {
    if (!result.is_object() || !result.contains("results") || !result["results"].is_array()) return;
    for (auto& entry : result["results"]) {
        if (!entry.is_object()) continue;
        for (const char* kind : {"errors", "warnings"}) {
            if (!entry.contains(kind) || !entry[kind].is_array()) continue;
            for (auto& item : entry[kind]) {
                if (!item.is_object() || !item.contains("topics") || !item["topics"].is_array()) continue;
                for (auto& topic : item["topics"]) {
                    if (!topic.is_object()) continue;
                    const bool has_cause = topic.contains("cause") && topic["cause"].is_string() && !topic["cause"].get<std::string>().empty();
                    const bool has_fix = topic.contains("fix") && topic["fix"].is_string() && !topic["fix"].get<std::string>().empty();
                    if (has_cause && has_fix) continue;
                    const std::string id = topic.value("id", "");
                    if (id.empty()) continue;
                    const json detail = fetch_explain_topic(state, id);
                    if (!detail.is_object()) continue;
                    for (const char* field : {"title", "cause", "fix", "see"}) {
                        const bool missing = !topic.contains(field) ||
                                             (topic[field].is_string() && topic[field].get<std::string>().empty()) ||
                                             (topic[field].is_array() && topic[field].empty());
                        if (missing && detail.contains(field)) topic[field] = detail[field];
                    }
                }
            }
        }
    }
}

// `rmtool explain --check MOD --json` returns exit 1 when errors are found but
// still emits valid JSON.  rmwb::run_rmtool_json() returns true whenever stdout
// parses as JSON (exit code is reported separately), so non-zero exits with
// valid JSON are handled here rather than treated as failures.
bool fetch_explain_check(AppState& state, const std::string& mod, json& result, int& exit_code, std::string& error) {
    result = json();
    error.clear();
    exit_code = 0;
    if (!rmwb::run_rmtool_json(state.bridge, {"explain", "--check", mod, "--json"}, result, exit_code, error)) {
        result = json();
        return false;
    }
    enrich_explain_topics(state, result);
    return true;
}

bool run_explain_check(AppState& state) {
    state.explain_ran = true;
    state.explain_result = json();
    state.explain_error.clear();
    if (state.selected < 0 || state.selected >= static_cast<int>(state.mods.size())) {
        state.explain_error = "no mod selected";
        state.status = "no mod selected";
        return false;
    }
    const std::string mod = state.mods[state.selected];
    json result;
    int code = 0;
    std::string error;
    if (!fetch_explain_check(state, mod, result, code, error)) {
        state.explain_error = error;
        state.status = "explain failed";
        append_log(state, "[explain] " + error);
        return false;
    }
    state.explain_result = result;
    const bool ok = result.value("ok", false);
    state.status = ok ? "explain check OK" : "explain reported errors";
    append_log(state, "[explain] " + fs::u8path(mod).filename().u8string() + (ok ? ": OK" : ": errors (rc=" + std::to_string(code) + ")"));
    return true;
}

bool fetch_locale_report(AppState& state, const std::string& mod, json& result, int& exit_code, std::string& error) {
    result = json();
    error.clear();
    exit_code = 0;
    if (!rmwb::run_rmtool_json(state.bridge, {"locale", "report", mod, "--json"}, result, exit_code, error)) {
        result = json();
        return false;
    }
    return true;
}

bool run_locale_report(AppState& state) {
    state.locale_ran = true;
    state.locale_report = json();
    state.locale_error.clear();
    if (state.selected < 0 || state.selected >= static_cast<int>(state.mods.size())) {
        state.locale_error = "no mod selected";
        state.status = "no mod selected";
        return false;
    }
    const std::string mod = state.mods[state.selected];
    json result;
    int code = 0;
    std::string error;
    if (!fetch_locale_report(state, mod, result, code, error)) {
        state.locale_error = error;
        state.status = "locale report failed";
        append_log(state, "[locale report] " + error);
        return false;
    }
    state.locale_report = result;
    const bool ok = result.value("ok", false);
    state.status = ok ? "locale report OK" : "locale report found issues";
    append_log(state, "[locale report] " + fs::u8path(mod).filename().u8string() + (ok ? ": OK" : ": issues (rc=" + std::to_string(code) + ")"));
    return true;
}

bool fetch_locale_fill(AppState& state, const std::string& mod, bool write, json& result, int& exit_code, std::string& error) {
    result = json();
    error.clear();
    exit_code = 0;
    std::vector<std::string> args = {"locale", "fill", mod};
    if (write) args.push_back("--write");
    args.push_back("--json");
    if (!rmwb::run_rmtool_json(state.bridge, args, result, exit_code, error) ||
        exit_code != 0 || !result.is_object() || !result.value("ok", false) ||
        result["write"] != write || !result["changes"].is_object()) {
        if (error.empty()) error = result.contains("errors") ? result["errors"].dump() : result.dump();
        result = json();
        return false;
    }
    return true;
}

size_t diagnostic_additions(const AppState& state) {
    const auto& plan = state.locale_fill_result;
    if (state.locale_fill_write || !plan.is_object() || !plan.contains("changes")) return 0;
    size_t count = 0;
    for (const auto& change : plan.at("changes")) {
        if (change.contains("added")) count += change.at("added").size();
    }
    return count;
}

bool run_locale_fill(AppState& state, bool write) {
    if (write) {
        if (!diagnostic_additions(state) ||
            (state.file_modified && state.selected_file.rfind("locales/", 0) == 0)) return false;
        const auto approved = state.locale_fill_result;
        if (!run_locale_fill(state, false)) return false;
        if (approved != state.locale_fill_result) {
            state.status = tr("Preview changed. Review before writing.", "预览已变化，请重新核对后再写入。");
            append_log(state, "[locale fill] " + state.status);
            return false;
        }
    }
    state.locale_fill_ran = true;
    state.locale_fill_write = write;
    state.locale_fill_result = json();
    state.locale_fill_error.clear();
    if (state.selected < 0 || state.selected >= static_cast<int>(state.mods.size())) {
        state.locale_fill_error = "no mod selected";
        state.status = "no mod selected";
        return false;
    }
    const std::string mod = state.mods[state.selected];
    json result;
    int code = 0;
    std::string error;
    if (!fetch_locale_fill(state, mod, write, result, code, error)) {
        state.locale_fill_error = error;
        state.status = write ? "locale fill (write) failed" : "locale fill (dry-run) failed";
        append_log(state, std::string("[locale fill ") + (write ? "write" : "dry-run") + "] " + error);
        return false;
    }
    state.locale_fill_result = result;
    const bool changed = result.value("changed", false);
    append_log(state, std::string("[locale fill ") + (write ? "write" : "dry-run") + "] " + fs::u8path(mod).filename().u8string() +
                           (changed ? ": files updated" : (write ? ": nothing to do" : ": dry-run, nothing written")));
    if (write) {
        state.locale = {};
        scan_mod_files(state, true);
        reset_release(state);
        state.check_ran = state.audit_ran = state.inspect_ran = state.pack_ran = false;
        const bool refreshed = run_locale_report(state);
        if (refreshed) {
            state.status = changed ? "locale filled; report refreshed" : "locale fill: nothing to do; report refreshed";
            append_log(state, "[locale fill] report re-run after write");
        }
    } else {
        state.status = "locale fill dry-run complete";
    }
    return true;
}

bool run_deps_check(AppState& state) {
    state.deps_ran = true;
    state.deps_result = json();
    state.deps_error.clear();
    state.deps_available = true;
    if (state.selected < 0 || state.selected >= static_cast<int>(state.mods.size())) {
        state.deps_error = "no mod selected";
        state.deps_available = false;
        state.status = "no mod selected";
        return false;
    }
    const std::string mod = state.mods[state.selected];
    json result;
    int code = 0;
    std::string error;
    // `rmtool deps MOD --json`: exit 0 when ok, 1 when dependency issues are
    // found, still valid JSON; exit 2 / stderr when the command is unavailable.
    if (!rmwb::run_rmtool_json(state.bridge, {"deps", mod, "--json"}, result, code, error)) {
        state.deps_available = !cli_command_missing(error);
        state.deps_error = error;
        state.status = state.deps_available ? "deps failed" : "deps unavailable";
        append_log(state, "[deps] " + error);
        return false;
    }
    state.deps_result = result;
    const bool ok = result.value("ok", false);
    state.status = ok ? "deps OK" : "deps reported issues";
    append_log(state, "[deps] " + fs::u8path(mod).filename().u8string() + (ok ? ": OK" : ": issues (rc=" + std::to_string(code) + ")"));
    return true;
}

void run_all_diagnostics(AppState& state) {
    reset_diagnostics(state);
    if (state.selected < 0 || state.selected >= static_cast<int>(state.mods.size())) {
        state.status = "no mod selected";
        return;
    }
    state.diag_mod = state.mods[state.selected];
    run_explain_check(state);
    run_locale_report(state);
    run_deps_check(state);
    state.status = "diagnostics refreshed";
    append_log(state, "[diagnostics] refreshed for " + fs::u8path(state.mods[state.selected]).filename().u8string());
}

// `rmtool release MOD --report-only --json`: exit 0 when ready, exit 1 when
// validation fails; both still emit valid JSON.  Exit 2 / stderr only means the
// command is unavailable or fatal.  rmwb::run_rmtool_json() returns true
// whenever stdout parses as JSON, so non-zero exits with valid JSON are handled
// here instead of being treated as failures.
bool fetch_release_report(AppState& state, const std::string& mod, json& result, int& exit_code, std::string& error) {
    result = json();
    error.clear();
    exit_code = 0;
    if (!rmwb::run_rmtool_json(state.bridge, {"release", mod, "--report-only", "--json"}, result, exit_code, error)) {
        result = json();
        return false;
    }
    return true;
}

bool run_release_review(AppState& state) {
    state.release_ran = true;
    state.release_result = json();
    state.release_error.clear();
    state.release_available = true;
    state.release_exit_code = -1;
    if (state.selected < 0 || state.selected >= static_cast<int>(state.mods.size())) {
        state.release_error = "no mod selected";
        state.release_available = false;
        state.status = "no mod selected";
        return false;
    }
    const std::string mod = state.mods[state.selected];
    state.release_mod = mod;
    json result;
    int code = 0;
    std::string error;
    if (!fetch_release_report(state, mod, result, code, error)) {
        state.release_available = !cli_command_missing(error);
        state.release_error = error;
        state.status = state.release_available ? "release review failed" : "release unavailable";
        append_log(state, std::string("[release] ") + (state.release_available ? "" : "command unavailable: ") + cli_error_summary(error));
        return false;
    }
    // The contract guarantees a report object with `ok` + `checks`; keep the
    // panel usable (and self-test strict) if an old/incomplete CLI returns
    // something else as valid JSON.
    if (!result.is_object() || !result.contains("checks") || !result["checks"].is_object()) {
        state.release_error = "invalid release report from `rmtool release`: missing ok/checks object\n" + result.dump();
        state.release_exit_code = code;
        state.status = "release review failed";
        append_log(state, "[release] invalid report (rc=" + std::to_string(code) + "): missing ok/checks object");
        return false;
    }
    state.release_result = result;
    state.release_exit_code = code;
    const bool ok = result.value("ok", false);
    state.status = ok ? "release review OK" : "release review found issues";
    append_log(state, "[release] " + fs::u8path(mod).filename().u8string() + (ok ? ": READY" : ": NOT READY") +
                           " (report-only, rc=" + std::to_string(code) + ")");
    return true;
}

// --------------------------------------------------------------------------- M4 distribution / author CI
//
// The Release tab's Index, Install-from-index and Author-CI sections delegate
// to `rmtool index`, `rmtool install` and `rmtool ci init` (all `--json`).
// Every action is an explicit button click; nothing here runs on tab entry.
// Command construction and path derivation are pure helpers so `--self-test`
// can assert them without writing an index, installing a mod or writing a
// workflow.

std::string current_cwd() {
    std::error_code ec;
    const fs::path cwd = fs::current_path(ec);
    return ec ? std::string(".") : cwd.u8string();
}

// Absolute directory containing the Pack output archives: the parent of
// pack_out resolved against `cwd`.  With no pack_out, default to <cwd>/rmtool-out
// (load_manifest() pre-fills rmtool-out/<mod dir>.rmod for the selected mod).
// `cwd` is explicit so the helper is pure and testable.
std::string resolve_pack_output_dir(const std::string& pack_out, const std::string& cwd) {
    const fs::path base = fs::u8path(cwd);
    const std::string raw = trim_copy(pack_out);
    if (raw.empty()) return (base / "rmtool-out").lexically_normal().u8string();
    fs::path out = fs::u8path(raw);
    if (out.is_relative()) out = base / out;
    out = out.lexically_normal();
    const fs::path parent = out.parent_path();
    return (parent.empty() ? base : parent).lexically_normal().u8string();
}

std::string pack_output_dir(const AppState& state) {
    return resolve_pack_output_dir(state.pack_out, current_cwd());
}

std::string derived_index_path(const std::string& out_dir) {
    return (fs::u8path(out_dir) / "index.json").lexically_normal().u8string();
}

// Install index path: the editable field when non-empty (relative paths resolve
// against cwd), otherwise <pack output dir>/index.json.
std::string resolve_install_index(const std::string& index_field, const std::string& out_dir, const std::string& cwd) {
    const std::string raw = trim_copy(index_field);
    if (raw.empty()) return derived_index_path(out_dir);
    fs::path p = fs::u8path(raw);
    if (p.is_relative()) p = fs::u8path(cwd) / p;
    return p.lexically_normal().u8string();
}

// Destination mods directory for install-from-index: <game_root>/runtime_mods
// (empty until the Run tab's Game root is set).
std::string install_dest_dir(const std::string& game_dir, const std::string& cwd) {
    const std::string raw = trim_copy(game_dir);
    if (raw.empty()) return {};
    fs::path game = fs::u8path(raw);
    if (game.is_relative()) game = fs::u8path(cwd) / game;
    return (game / "runtime_mods").lexically_normal().u8string();
}

// rmtool install writes <dest>/<mod id>; show that exact target before running.
std::string install_target_dir(const std::string& dest_dir, const std::string& mod_id) {
    if (dest_dir.empty() || mod_id.empty()) return {};
    return (fs::u8path(dest_dir) / mod_id).lexically_normal().u8string();
}

// Parse the mod id from mod.ini: prefer `id =` inside the `[mod]` section, then
// a bare top-level `id =`, then `fallback` (the mod directory name).
std::string manifest_mod_id(const std::string& text, const std::string& fallback) {
    std::string section;
    std::string loose_id;
    std::istringstream in(text);
    std::string line;
    while (std::getline(in, line)) {
        const auto hash = line.find('#');
        if (hash != std::string::npos) line.erase(hash);
        line = trim_copy(line);
        if (line.empty()) continue;
        if (line.front() == '[' && line.back() == ']') {
            section = lower(trim_copy(line.substr(1, line.size() - 2)));
            continue;
        }
        const auto eq = line.find('=');
        if (eq == std::string::npos) continue;
        const std::string key = lower(trim_copy(line.substr(0, eq)));
        const std::string value = trim_copy(line.substr(eq + 1));
        if (key != "id" || value.empty()) continue;
        if (section == "mod") return value;
        if (section.empty() && loose_id.empty()) loose_id = value;
    }
    return loose_id.empty() ? fallback : loose_id;
}

// Current mod id for install-from-index: the release report's mod.id when it
// belongs to the selected mod, otherwise mod.ini (fallback: directory name).
std::string current_mod_id(const AppState& state) {
    if (state.selected < 0 || state.selected >= static_cast<int>(state.mods.size())) return {};
    const fs::path dir = fs::u8path(state.mods[state.selected]);
    const std::string fallback = dir.filename().u8string();
    if (state.release_result.is_object() && state.release_mod == state.mods[state.selected]) {
        const std::string id = json_string(json_field(state.release_result, "mod"), "id");
        if (!id.empty()) return id;
    }
    std::string text = state.manifest_text;
    if (text.empty()) text = read_text_file(dir / "mod.ini");
    return manifest_mod_id(text, fallback);
}

// Join argv for log/command-preview lines.  Execution passes argv directly
// (never through a shell); quoting here only needs to round-trip through
// split_command_line so users can copy a logged command safely.
std::string format_command_line(const std::vector<std::string>& args) {
    std::string out;
    for (const std::string& arg : args) {
        if (!out.empty()) out += " ";
        out += quote_port_arg(arg);
    }
    return out;
}

// Parse the JSON payload out of merged CLI output.  `index` / `install` /
// `ci init` fatal errors (exit 2) print `rmtool: error: ...` to stderr *and* a
// structured JSON report to stdout; the bridge merges both streams, so output
// can be pure JSON, "error line + JSON", or "JSON + error line".  Parse the
// whole text first, then fall back to the first balanced {...} block (string
// and escape aware).  Returns false when no JSON object is present.
bool parse_cli_json(const std::string& output, json& out) {
    out = json();
    const std::string text = trim_copy(output);
    if (text.empty()) return false;
    auto try_parse = [&](const std::string& candidate) {
        try {
            const json value = json::parse(candidate);
            if (value.is_object()) {
                out = value;
                return true;
            }
        } catch (const std::exception&) {
        }
        return false;
    };
    if (try_parse(text)) return true;
    for (size_t start = text.find('{'); start != std::string::npos; start = text.find('{', start + 1)) {
        int depth = 0;
        bool in_string = false;
        bool escaped = false;
        for (size_t i = start; i < text.size(); ++i) {
            const char c = text[i];
            if (in_string) {
                if (escaped) escaped = false;
                else if (c == '\\') escaped = true;
                else if (c == '"') in_string = false;
            } else if (c == '"') {
                in_string = true;
            } else if (c == '{') {
                ++depth;
            } else if (c == '}') {
                --depth;
                if (depth == 0) {
                    if (try_parse(text.substr(start, i - start + 1))) return true;
                    break;
                }
            }
        }
    }
    return false;
}

// Best human error from a parsed --json payload, falling back to the CLI's
// "rmtool: error: ..." line and then to the caller's fallback text.
std::string cli_json_error(const json& payload, const std::string& output, const std::string& fallback) {
    if (payload.is_object()) {
        const std::string error = json_string(payload, "error");
        if (!error.empty()) return error;
        if (payload.contains("errors") && payload["errors"].is_array()) {
            for (const auto& item : payload["errors"]) {
                if (item.is_string() && !item.get<std::string>().empty()) return item.get<std::string>();
            }
        }
    }
    const std::string summary = cli_error_summary(output);
    return summary.empty() ? fallback : summary;
}

// Default detached Ed25519 index signature path for an index file: <index>.sig
// (same as the CLI's --sig-out default; also what `install --index-sig` expects).
std::string derived_signature_path(const std::string& index_path) {
    const std::string raw = trim_copy(index_path);
    if (raw.empty()) return {};
    return fs::u8path(raw + ".sig").lexically_normal().u8string();
}

// Index-section default signature output: <out dir>/index.json.sig, shown as
// the placeholder of the empty "Signature output" field.
std::string derived_index_sig_path(const std::string& out_dir) {
    return derived_signature_path(derived_index_path(out_dir));
}

// Effective `--index-sig` for install-from-index.  An explicit field wins and
// resolves relative to cwd.  When the field is empty, an existing sibling
// <index>.sig is used only if a public key is set to verify it (the CLI rejects
// `--index-sig` without `--pub`); otherwise no flag is passed (unsigned index).
std::string resolve_install_sig(const std::string& sig_field, const std::string& index_path, const std::string& pub,
                                bool sibling_exists, const std::string& cwd) {
    const std::string raw = trim_copy(sig_field);
    if (!raw.empty()) {
        fs::path p = fs::u8path(raw);
        if (p.is_relative()) p = fs::u8path(cwd) / p;
        return p.lexically_normal().u8string();
    }
    if (sibling_exists && !trim_copy(pub).empty() && !trim_copy(index_path).empty()) {
        return derived_signature_path(index_path);
    }
    return {};
}

// Client-side guard mirroring the CLI's `--sig-out requires --sign-key` fatal:
// reject before spawning when a signature output is set without a signing key.
std::string index_sign_options_error(const std::string& sign_key, const std::string& sig_out) {
    if (trim_copy(sig_out).empty()) return {};
    if (trim_copy(sign_key).empty()) {
        return "--sig-out requires --sign-key: enter a Signing key (ed25519.key PEM) or clear Signature output";
    }
    return {};
}

// Client-side guard mirroring the CLI's `--index-sig requires --pub` fatal:
// never spawn `rmtool install --index-sig ...` when the Pack public key is empty.
std::string install_sig_validation_error(const std::string& sig_path, const std::string& pub) {
    if (trim_copy(sig_path).empty()) return {};
    if (!trim_copy(pub).empty()) return {};
    return "--index-sig requires --pub: set the Pack public key (Public key for verify) to verify the index signature, or clear Index signature";
}

// After a successful `rmtool index` run, sync the Install section's
// `Index signature` field from the reported signature path.  Prefill when the
// field is empty or still holds our previous auto-fill; clear our auto-fill when
// the index was built unsigned (with --force the CLI removes the stale sibling
// signature); never overwrite a path the user typed themselves.
void apply_index_signature_prefill(std::string& install_sig, std::string& prefill, const std::string& sig_path) {
    const std::string current = trim_copy(install_sig);
    if (!sig_path.empty()) {
        if (current.empty() || current == prefill) {
            install_sig = sig_path;
            prefill = sig_path;
        } else {
            prefill.clear();  // user-typed value wins; stop tracking the old auto-fill
        }
    } else {
        if (!prefill.empty() && current == prefill) install_sig.clear();
        prefill.clear();
    }
}

// Format an optional signature object from an index/install --json payload:
// "none" when absent/null, otherwise "<path> (<alg>, <state>)" (matches the CLI
// human summaries: "signed" for index, "verified" for install).
std::string signature_display(const json& payload, const char* key, const char* state_word) {
    // json_field() returns an empty *object* for a missing key, so check
    // contains() first: an older CLI without the field must display "none".
    if (!payload.is_object() || !payload.contains(key)) return "none";
    const json& signature = payload[key];
    if (!signature.is_object()) return "none";
    const std::string path = json_string(signature, "path");
    const std::string alg = json_string(signature, "alg", "ed25519");
    return (path.empty() ? std::string("?") : path) + " (" + (alg.empty() ? std::string("ed25519") : alg) + ", " + state_word + ")";
}

std::string index_signature_display(const json& payload) {
    return signature_display(payload, "signature", "signed");
}

std::string install_index_signature_display(const json& payload) {
    return signature_display(payload, "index_signature", "verified");
}

// Success line for `rmtool index --json`; pure so --self-test can assert the
// `signature` formatting without writing an index.
std::string index_ok_log_line(const json& payload) {
    const long long count =
        payload.is_object() && payload.contains("count") && payload["count"].is_number_integer() ? payload["count"].get<long long>() : 0;
    const long long skipped =
        payload.is_object() && payload.contains("skipped") && payload["skipped"].is_number_integer() ? payload["skipped"].get<long long>() : 0;
    return "index OK: count=" + std::to_string(count) + ", skipped=" + std::to_string(skipped) + ", out=" + json_string(payload, "out") +
           ", signature: " + index_signature_display(payload);
}

// Success line for `rmtool install --json`; includes the JSON `index_signature`
// state (verified path/alg or "none") so signature verification is visible
// without opening the raw JSON output.
std::string install_result_log_line(const json& payload, const std::string& mod_id, const std::string& target, bool dry_run) {
    const std::string mode = json_string(payload, "mode", dry_run ? "dry-run" : "install");
    const bool installed = json_bool(payload, "installed", false);
    const bool verified = json_bool(payload, "verified", false);
    const bool already = json_bool(payload, "already_exists", false);
    bool check_ok = true;
    if (payload.is_object() && payload.contains("check") && payload["check"].is_object()) {
        check_ok = json_bool(payload["check"], "ok", false);
    }
    std::string out = std::string("install ") + (dry_run ? "dry-run " : "") + "OK: " + mod_id + " -> " + target;
    out += " [mode=" + mode + ", verified=" + (verified ? "true" : "false");
    out += ", index_signature: " + install_index_signature_display(payload);
    if (!dry_run) {
        out += ", installed=" + std::string(installed ? "true" : "false") + ", check=" + (check_ok ? "OK" : "failed");
    }
    if (already) out += ", already_exists=true";
    out += "]";
    return out;
}

// Append the pip hint when a failure text mentions cryptography but does not
// already carry the install command (older CLI / upstream errors); the current
// CLI's missing-crypto errors already include "python -m pip install cryptography".
std::string ed25519_crypto_hint(const std::string& text) {
    if (text.find("cryptography") == std::string::npos) return {};
    if (text.find("pip install") != std::string::npos) return {};
    return "\n[hint] Ed25519 signing/verification needs the Python 'cryptography' package: python -m pip install cryptography";
}

// `rmtool index <out dir> --relink <relink> [--sign-key PRIVATE.pem]
//  [--sig-out FILE] [--pub PUB] [--force] --json`
std::vector<std::string> build_index_args(const std::string& out_dir, const std::string& relink, const std::string& pub, bool force,
                                          const std::string& sign_key = {}, const std::string& sig_out = {}) {
    std::vector<std::string> args = {"index", out_dir};
    if (!relink.empty()) {
        args.push_back("--relink");
        args.push_back(relink);
    }
    if (!sign_key.empty()) {
        args.push_back("--sign-key");
        args.push_back(sign_key);
    }
    if (!sig_out.empty()) {
        args.push_back("--sig-out");
        args.push_back(sig_out);
    }
    if (!pub.empty()) {
        args.push_back("--pub");
        args.push_back(pub);
    }
    if (force) args.push_back("--force");
    args.push_back("--json");
    return args;
}

// `rmtool install <index> <id> --relink <relink> --dest <dest> [--index-sig FILE]
//  [--pub PUB] [--force] [--dry-run] --json`
std::vector<std::string> build_install_args(const std::string& index_path, const std::string& mod_id, const std::string& relink,
                                            const std::string& dest_dir, const std::string& pub, bool force, bool dry_run,
                                            const std::string& index_sig = {}) {
    std::vector<std::string> args = {"install", index_path, mod_id};
    if (!relink.empty()) {
        args.push_back("--relink");
        args.push_back(relink);
    }
    args.push_back("--dest");
    args.push_back(dest_dir);
    if (!index_sig.empty()) {
        args.push_back("--index-sig");
        args.push_back(index_sig);
    }
    if (!pub.empty()) {
        args.push_back("--pub");
        args.push_back(pub);
    }
    if (force) args.push_back("--force");
    if (dry_run) args.push_back("--dry-run");
    args.push_back("--json");
    return args;
}

// `rmtool ci init <repo> [extra...] --relink-ref <ref> [--force] [--dry-run]
//  --json`.  `extra` is only used by --self-test to pass `--mod-path`/`--out`
//  for a non-git fixture; the UI passes an empty extra list and relies on the
//  CLI's git-root/workflow defaults.
std::vector<std::string> build_ci_args(const std::string& repo, const std::string& ref, bool force, bool dry_run,
                                       const std::vector<std::string>& extra = {}) {
    std::vector<std::string> args = {"ci", "init", repo};
    for (const std::string& item : extra) args.push_back(item);
    const std::string clean_ref = trim_copy(ref);
    if (!clean_ref.empty()) {
        args.push_back("--relink-ref");
        args.push_back(clean_ref);
    }
    if (force) args.push_back("--force");
    if (dry_run) args.push_back("--dry-run");
    args.push_back("--json");
    return args;
}

void open_pack_output_folder(AppState& state) {
    const fs::path dir = fs::u8path(pack_output_dir(state));
    std::error_code ec;
    fs::create_directories(dir, ec);
    open_path(state, dir, "pack output folder");
}

// Build index.json for the current Pack output directory.  Explicit click only;
// an existing index (or signature) is refused by the CLI unless the --force
// checkbox is set.  Optional `--sign-key`/`--sig-out` are passed only when
// non-empty; an existing --sig-out without a signing key is rejected before
// spawning the CLI.
bool run_release_index(AppState& state) {
    state.release_index_ran = true;
    state.release_index_ok = false;
    state.release_index_output.clear();
    state.release_index_log.clear();
    const std::string out_dir = pack_output_dir(state);
    state.release_index_dir = out_dir;
    state.release_index_path = derived_index_path(out_dir);
    const std::string relink = trim_copy(state.bridge.relink);
    const std::string pub_raw = trim_copy(state.pack_pub);
    const std::string pub = pub_raw.empty() ? std::string() : abs_from_cwd(pub_raw).u8string();
    const std::string sign_raw = trim_copy(state.release_index_sign_key);
    const std::string sig_out_raw = trim_copy(state.release_index_sig_out);
    const std::string sign_key = sign_raw.empty() ? std::string() : abs_from_cwd(sign_raw).u8string();
    const std::string sig_out = sig_out_raw.empty() ? std::string() : abs_from_cwd(sig_out_raw).u8string();
    const std::string options_error = index_sign_options_error(sign_raw, sig_out_raw);
    if (!options_error.empty()) {
        state.release_index_log = "index failed: " + options_error;
        state.status = "index options invalid";
        append_log(state, "[index] " + state.release_index_log);
        return false;
    }
    const std::vector<std::string> args = build_index_args(out_dir, relink, pub, state.release_index_force, sign_key, sig_out);
    std::string output;
    int code = -1;
    std::string error;
    if (!rmwb::run_rmtool(state.bridge, args, output, code, error)) {
        state.release_index_output = error;
        state.release_index_log = "index failed to start: " + error + ed25519_crypto_hint(error);
        state.status = "index failed";
        append_log(state, "[index] " + state.release_index_log + "\n[index] command: " + format_command_line(args));
        return false;
    }
    state.release_index_output = output;
    json payload;
    if (parse_cli_json(output, payload)) {
        const std::string out = json_string(payload, "out");
        if (!out.empty()) state.release_index_path = out;
        if (json_bool(payload, "ok", false) && code == 0) {
            state.release_index_ok = true;
            state.release_index_log = index_ok_log_line(payload);
            // A signed index build reports the exact signature path (default
            // <out>/index.json.sig or a custom --sig-out).  Sync the
            // Install-from-index field so the next click verifies it (see
            // apply_index_signature_prefill for the user-input/unsigned rules).
            const std::string sig_path = json_string(json_field(payload, "signature"), "path");
            apply_index_signature_prefill(state.release_install_sig, state.release_install_sig_prefill, sig_path);
        } else {
            const std::string message = cli_json_error(payload, output, "see output");
            state.release_index_log =
                "index failed (rc=" + std::to_string(code) + "): " + message + ed25519_crypto_hint(message + "\n" + output);
        }
    } else {
        const std::string message = cli_json_error(payload, output, "invalid JSON output");
        state.release_index_log =
            "index failed (rc=" + std::to_string(code) + "): " + message + ed25519_crypto_hint(output);
    }
    state.status = state.release_index_ok ? "index OK" : "index failed";
    append_log(state, "[index] " + state.release_index_log + "\n[index] command: " + format_command_line(args) + "\n" + clip_output(output, 1200));
    return state.release_index_ok;
}

// Install the current mod id from index.json into <game root>/runtime_mods.
// `dry_run` verifies only (CLI --dry-run; no writes).  Requires the Run tab's
// Game root; an existing target is refused by the CLI unless --force is set.
// Optional `--index-sig`: explicit field wins; empty auto-derives an existing
// sibling <index>.sig when the Pack public key is set; `--index-sig` without a
// public key is rejected before spawning the CLI.
bool run_release_install(AppState& state, bool dry_run) {
    state.release_install_ran = true;
    state.release_install_ok = false;
    state.release_install_dry_run = dry_run;
    state.release_install_output.clear();
    state.release_install_log.clear();
    state.release_install_target.clear();
    const std::string mod_id = current_mod_id(state);
    if (mod_id.empty()) {
        state.release_install_log = "install failed: select a mod first";
        state.status = "install failed";
        append_log(state, "[install] " + state.release_install_log);
        return false;
    }
    const std::string cwd = current_cwd();
    const std::string index_path = resolve_install_index(state.release_install_index, pack_output_dir(state), cwd);
    const std::string relink = trim_copy(state.bridge.relink);
    const std::string pub_raw = trim_copy(state.pack_pub);
    const std::string pub = pub_raw.empty() ? std::string() : abs_from_cwd(pub_raw).u8string();
    const std::string sibling_sig = derived_signature_path(index_path);
    std::error_code sig_ec;
    const bool sibling_exists = !sibling_sig.empty() && fs::is_regular_file(fs::u8path(sibling_sig), sig_ec);
    const std::string index_sig = resolve_install_sig(state.release_install_sig, index_path, pub, sibling_exists, cwd);
    const std::string sig_error = install_sig_validation_error(index_sig, pub);
    if (!sig_error.empty()) {
        state.release_install_log = "install failed: " + sig_error;
        state.status = "index signature requires --pub";
        append_log(state, "[install] " + state.release_install_log);
        return false;
    }
    const std::string dest_dir = install_dest_dir(state.game_dir, cwd);
    if (dest_dir.empty()) {
        state.release_install_log = "install failed: set the Game root in the Run tab first";
        state.status = "game dir not set";
        append_log(state, "[install] " + state.release_install_log + " (Run tab -> Game root / --game-dir; target <game>/runtime_mods/<mod id>)");
        return false;
    }
    state.release_install_target = install_target_dir(dest_dir, mod_id);
    const std::vector<std::string> args = build_install_args(index_path, mod_id, relink, dest_dir, pub, state.release_install_force,
                                                             dry_run, index_sig);
    std::string output;
    int code = -1;
    std::string error;
    if (!rmwb::run_rmtool(state.bridge, args, output, code, error)) {
        state.release_install_output = error;
        state.release_install_log =
            std::string("install ") + (dry_run ? "dry-run " : "") + "failed to start: " + error + ed25519_crypto_hint(error);
        state.status = "install failed";
        append_log(state, "[install] " + state.release_install_log + "\n[install] command: " + format_command_line(args));
        return false;
    }
    state.release_install_output = output;
    const std::string prefix = std::string("install ") + (dry_run ? "dry-run " : "");
    json payload;
    if (parse_cli_json(output, payload)) {
        const std::string target = json_string(payload, "target");
        if (!target.empty()) state.release_install_target = target;
        if (json_bool(payload, "ok", false) && code == 0) {
            state.release_install_ok = true;
            state.release_install_log = install_result_log_line(payload, mod_id, state.release_install_target, dry_run);
        } else {
            const std::string message = cli_json_error(payload, output, "see output");
            state.release_install_log =
                prefix + "failed (rc=" + std::to_string(code) + "): " + message + ed25519_crypto_hint(message + "\n" + output);
        }
    } else {
        const std::string message = cli_json_error(payload, output, "invalid JSON output");
        state.release_install_log = prefix + "failed (rc=" + std::to_string(code) + "): " + message + ed25519_crypto_hint(output);
    }
    state.status = state.release_install_ok ? (dry_run ? "install dry-run OK" : "install OK") : "install failed";
    append_log(state, "[install] " + state.release_install_log + "\n[install] command: " + format_command_line(args) + "\n" +
                           clip_output(output, 1200));
    return state.release_install_ok;
}

// Author CI: preview (`--dry-run`) or write `<repo>/.github/workflows/rm-mod.yml`
// for a mod repository.  A non-empty Repo path is required before running;
// other errors (not a git repo, invalid relink ref, existing workflow without
// --force) come from the CLI's JSON payload and are shown in the panel/log.
bool run_author_ci(AppState& state, bool dry_run) {
    state.release_ci_ran = true;
    state.release_ci_written = false;
    state.release_ci_error.clear();
    state.release_ci_log.clear();
    state.release_ci_output.clear();
    state.release_ci_workflow.clear();
    state.release_ci_path.clear();
    const std::string repo = trim_copy(state.release_ci_repo);
    if (repo.empty()) {
        state.release_ci_error = "repo path required";
        state.release_ci_log = "ci failed: enter the mod repository path first (Repo)";
        state.status = "ci repo required";
        append_log(state, "[ci] " + state.release_ci_log);
        return false;
    }
    const std::string repo_abs = abs_from_cwd(repo).u8string();
    const std::string ref = trim_copy(state.release_ci_ref);
    const std::vector<std::string> args = build_ci_args(repo_abs, ref, dry_run ? false : state.release_ci_force, dry_run);
    std::string output;
    int code = -1;
    std::string error;
    const std::string prefix = std::string("ci ") + (dry_run ? "preview " : "write ");
    if (!rmwb::run_rmtool(state.bridge, args, output, code, error)) {
        state.release_ci_output = error;
        state.release_ci_error = "failed to start: " + error;
        state.release_ci_log = prefix + "failed to start: " + error;
        state.status = "ci failed";
        append_log(state, "[ci] " + state.release_ci_log + "\n[ci] command: " + format_command_line(args));
        return false;
    }
    state.release_ci_output = output;
    json payload;
    if (parse_cli_json(output, payload)) {
        const std::string workflow = json_string(payload, "workflow");
        const std::string path = json_string(payload, "path");
        if (!path.empty()) state.release_ci_path = path;
        if (json_bool(payload, "ok", false) && code == 0) {
            state.release_ci_workflow = workflow;
            state.release_ci_written = json_bool(payload, "written", false);
            const std::string mod_path = json_string(payload, "mod_path", ".");
            const std::string used_ref = json_string(payload, "relink_ref", ref.empty() ? "master" : ref);
            state.release_ci_log = std::string("ci ") + (state.release_ci_written ? "wrote workflow" : "preview OK (dry-run, not written)") + ": " +
                                  (path.empty() ? std::string("(path unknown)") : path) + " | mod_path=" + mod_path + " | relink_ref=" + used_ref;
            state.status = state.release_ci_written ? "ci workflow written" : "ci preview OK";
        } else {
            state.release_ci_error = cli_json_error(payload, output, "see output");
            state.release_ci_log = prefix + "failed (rc=" + std::to_string(code) + "): " + state.release_ci_error;
            state.status = "ci failed";
        }
    } else {
        state.release_ci_error = cli_json_error(payload, output, "invalid JSON output");
        state.release_ci_log = prefix + "failed (rc=" + std::to_string(code) + "): " + state.release_ci_error;
        state.status = "ci failed";
    }
    append_log(state, "[ci] " + state.release_ci_log + "\n[ci] command: " + format_command_line(args) + "\n" + clip_output(output, 1200));
    return state.release_ci_error.empty() && !state.release_ci_workflow.empty();
}

void run_keygen(AppState& state) {
    std::string dir = state.pack_keygen_dir.empty() ? "keys" : state.pack_keygen_dir;
    const fs::path abs_dir = abs_from_cwd(dir);
    std::error_code ec;
    fs::create_directories(abs_dir, ec);
    std::vector<std::string> args;
    if (!state.bridge.relink.empty()) {
        args.push_back("--relink");
        args.push_back(state.bridge.relink);
    }
    args.push_back("pack");
    args.push_back("keygen");
    args.push_back("--out");
    args.push_back(abs_dir.u8string());
    std::string output;
    int code = -1;
    std::string error;
    if (!rmwb::run_rmtool(state.bridge, args, output, code, error)) {
        state.status = "keygen failed to start";
        state.pack_output = error;
        state.pack_ran = true;
        append_log(state, "[keygen] " + error);
        return;
    }
    state.pack_output = output;
    state.pack_ran = true;
    if (code == 0) {
        state.pack_key = (abs_dir / "ed25519.key").u8string();
        state.pack_pub = (abs_dir / "ed25519.pub").u8string();
        state.status = "keygen OK";
        append_log(state, "[keygen] " + output + "\n[keygen] private key: " + state.pack_key + " (back it up; do not share)");
    } else {
        state.status = "keygen failed";
        std::string hint;
        if (output.find("cryptography") != std::string::npos || error.find("cryptography") != std::string::npos) {
            hint = "\n[hint] ed25519 keygen/sign needs the Python 'cryptography' package: python -m pip install cryptography";
        }
        append_log(state, "[keygen] rc=" + std::to_string(code) + "\n" + clip_output(output, 800) + hint);
    }
}

void run_ports_action(AppState& state, const std::string& action) {
    if (state.bridge.ports.empty()) {
        state.status = "ports path not set";
        append_log(state, "[ports] set the MHGUXX-Monster-Ports path first");
        return;
    }
    std::vector<std::string> args = {"--ports", state.bridge.ports};
    if (!state.bridge.relink.empty()) {
        args.push_back("--relink");
        args.push_back(state.bridge.relink);
    }
    args.push_back("ports");
    args.push_back(action);
    if (action == "check") {
        if (!state.ports_mods.empty()) {
            args.push_back("--mods");
            args.push_back(abs_from_cwd(state.ports_mods).u8string());
        }
    } else if (action == "render") {
        std::string out = state.ports_hunts_out.empty() ? "rmtool-out/hunts.tsv" : state.ports_hunts_out;
        const fs::path abs_out = abs_from_cwd(out);
        std::error_code ec;
        fs::create_directories(abs_out.parent_path(), ec);
        args.push_back("--out");
        args.push_back(abs_out.u8string());
        state.ports_hunts_out = abs_out.u8string();
    }
    std::string output;
    int code = -1;
    std::string error;
    if (!rmwb::run_rmtool(state.bridge, args, output, code, error)) {
        state.status = "ports " + action + " failed to start";
        state.ports_output = error;
        append_log(state, "[ports " + action + "] " + error);
        return;
    }
    state.ports_output = output;
    state.status = code == 0 ? ("ports " + action + " OK") : ("ports " + action + " failed");
    append_log(state, "[ports " + action + "] rc=" + std::to_string(code) + "\n" + clip_output(output, 1200));
}

void run_ports_custom(AppState& state) {
    if (state.bridge.ports.empty()) {
        state.status = "ports path not set";
        append_log(state, "[ports] set the MHGUXX-Monster-Ports path first");
        return;
    }
    std::vector<std::string> tokens;
    if (!split_command_line(state.ports_command, tokens)) {
        state.status = "ports command parse error";
        append_log(state, "[ports cmd] unbalanced quote or trailing escape");
        return;
    }
    if (tokens.empty()) {
        state.status = "ports command empty";
        append_log(state, "[ports cmd] enter e.g. build pink-rathian --root ... --out ..., menu --sdk ... --out ..., or map-port --source ... --out ...");
        return;
    }
    if (!is_known_ports_action(tokens[0])) {
        state.status = "ports command rejected";
        append_log(state, "[ports cmd] unsupported first token '" + tokens[0] + "'; use info/list/check/render/reserve/build/menu/map-port/run");
        return;
    }
    std::vector<std::string> args = {"--ports", state.bridge.ports};
    if (!state.bridge.relink.empty()) {
        args.push_back("--relink");
        args.push_back(state.bridge.relink);
    }
    args.push_back("ports");
    for (const std::string& token : tokens) args.push_back(token);
    std::string output;
    int code = -1;
    std::string error;
    if (!rmwb::run_rmtool(state.bridge, args, output, code, error)) {
        state.status = "ports command failed to start";
        state.ports_output = error;
        append_log(state, "[ports cmd] " + error);
        return;
    }
    state.ports_output = output;
    state.status = code == 0 ? "ports command OK" : "ports command failed";
    append_log(state, "[ports cmd] rc=" + std::to_string(code) + "\n" + clip_output(output, 1200));
}

// Validate button for a Ports form: replace ports_command with the generated
// command plus `--dry-run` inserted after the action and run it through
// run_ports_custom (preflight only; no Monster-Ports script run, no output
// written).  The caller only invokes this after build_*_command() accepted the
// form fields; a malformed/unsupported command is reported without running.
void run_ports_form_validate(AppState& state, const char* action) {
    const std::string validation = ports_validate_command(state.ports_command);
    if (validation.empty()) {
        state.status = std::string("ports ") + action + " validation unavailable";
        append_log(state, std::string("[ports ") + action + "] cannot build a --dry-run validation command from: '" +
                                      clip_output(state.ports_command, 160) + "'");
        return;
    }
    state.ports_command = validation;
    state.status = std::string("ports ") + action + " validate (dry-run)";
    append_log(state, std::string("[ports ") + action + "] validate (dry-run): " + state.ports_command);
    run_ports_custom(state);
}

void run_content_builder(AppState& state) {
    if (state.bridge.relink.empty()) {
        state.status = "relink path not set";
        append_log(state, "[builder] set the Relink path first");
        return;
    }
    if (state.builder_mod_id.empty() || state.builder_native_id.empty() || state.builder_name.empty()) {
        state.status = "builder fields missing";
        append_log(state, "[builder] mod id, native id and name are required");
        return;
    }
    std::vector<std::string> args = {"--relink", state.bridge.relink, "content", "new", state.builder_mod_id,
                                     "--type", state.builder_type, "--id", state.builder_native_id,
                                     "--name", state.builder_name, "--dest", abs_from_cwd(state.builder_dest).u8string(),
                                     "--icon-type", state.builder_icon_type, "--rarity", state.builder_rarity,
                                     "--sell-price", state.builder_sell_price, "--max-carry", state.builder_max_carry,
                                     "--part", state.builder_part, "--model-id", state.builder_model_id,
                                     "--price", state.builder_price, "--defense", state.builder_defense,
                                     "--weapon-kind", state.builder_weapon_kind, "--attack", state.builder_attack,
                                     "--kire-type", state.builder_kire_type};
    if (!state.builder_description.empty()) {
        args.push_back("--description");
        args.push_back(state.builder_description);
    }
    if (!state.builder_content_key.empty()) {
        args.push_back("--content-key");
        args.push_back(state.builder_content_key);
    }
    std::string output;
    int code = -1;
    std::string error;
    if (!rmwb::run_rmtool(state.bridge, args, output, code, error)) {
        state.status = "builder failed to start";
        state.builder_output = error;
        append_log(state, "[builder] " + error);
        return;
    }
    state.builder_output = output;
    state.status = code == 0 ? "content builder OK" : "content builder failed";
    append_log(state, "[builder] rc=" + std::to_string(code) + "\n" + clip_output(output, 1200));
}

void run_pack(AppState& state, bool verify_only) {
    if (state.selected < 0) {
        state.status = "no mod selected";
        return;
    }
    if (state.pack_out.empty()) {
        state.pack_out = "rmtool-out/" + fs::u8path(state.mods[state.selected]).filename().u8string() + ".rmod";
    }
    fs::path out = fs::u8path(state.pack_out);
    if (out.is_relative()) out = fs::current_path() / out;
    if (!verify_only) {
        std::error_code ec;
        if (out.has_parent_path()) fs::create_directories(out.parent_path(), ec);
    }
    std::vector<std::string> args;
    if (!state.bridge.relink.empty()) {
        args.push_back("--relink");
        args.push_back(state.bridge.relink);
    }
    args.push_back("pack");
    if (verify_only) {
        args.push_back("verify");
        args.push_back(out.u8string());
        if (!state.pack_pub.empty()) {
            args.push_back("--ed25519-pub");
            args.push_back(abs_from_cwd(state.pack_pub).u8string());
        }
    } else {
        args.push_back("pack");
        args.push_back(state.mods[state.selected]);
        args.push_back("-o");
        args.push_back(out.u8string());
        if (!state.pack_key.empty()) {
            args.push_back("--ed25519-key");
            args.push_back(abs_from_cwd(state.pack_key).u8string());
        }
    }
    std::string output;
    int code = -1;
    std::string error;
    if (!rmwb::run_rmtool(state.bridge, args, output, code, error)) {
        state.status = "pack failed to start";
        state.pack_output = error;
        state.pack_ran = true;
        append_log(state, "[pack] " + error);
        return;
    }
    state.pack_output = output;
    state.pack_ran = true;
    state.status = code == 0 ? (verify_only ? "verify OK" : "pack OK") : "pack/verify failed";
    std::string hint;
    if (code != 0 && (output.find("cryptography") != std::string::npos || error.find("cryptography") != std::string::npos)) {
        hint = "\n[hint] ed25519 signing/verify needs the Python 'cryptography' package: python -m pip install cryptography";
    }
    append_log(state, std::string("[pack") + (verify_only ? " verify" : "") + "] rc=" + std::to_string(code) + "\n" + clip_output(output, 800) + hint);
}

void save_manifest(AppState& state) {
    if (state.selected < 0) {
        state.status = "no mod selected";
        return;
    }
    const fs::path path = fs::u8path(state.mods[state.selected]) / "mod.ini";
    if (!write_text_file(path, state.manifest_text)) {
        state.status = "failed to write mod.ini";
        append_log(state, "[save] failed: " + path.u8string());
        return;
    }
    state.deps = {};
    state.check_ran = false;
    reset_release(state);
    state.status = "saved mod.ini";
    append_log(state, "[save] " + path.u8string());
}

void install_mod(AppState& state) {
    if (state.selected < 0) {
        state.status = "no mod selected";
        return;
    }
    if (state.game_dir.empty()) {
        state.status = "game dir not set";
        append_log(state, "[install] set the game root directory first");
        return;
    }
    const auto result = rmwb::install(fs::u8path(state.mods[state.selected]),
                                      fs::u8path(state.game_dir), state.overwrite_installed);
    state.overwrite_installed = false;
    if (!result.error.empty()) {
        state.status = "install failed";
        append_log(state, "[install] " + result.error);
        return;
    }
    state.status = "installed to runtime_mods";
    append_log(state, "[install] " + result.target.u8string() + " (restart Relink to load)");
    state.install_backup = result.backup.u8string();
    if (!state.install_backup.empty()) append_log(state, "[install] previous mod: " + state.install_backup);
}

void refresh_run_log(AppState& state) {
    state.run_ran = true;
    if (state.run_log_path.empty()) {
        state.run_log = "";
        return;
    }
    state.run_log = rmwb::read_file_tail(state.run_log_path, 16000);
}

void launch_relink(AppState& state) {
    if (state.relink_exe.empty()) {
        state.status = "relink exe not set";
        append_log(state, "[run] set the Relink executable path first");
        return;
    }
    std::string game = state.game_dir;
    if (game.empty()) {
        std::error_code ec;
        game = fs::u8path(state.relink_exe).parent_path().u8string();
        if (game.empty() || !fs::is_directory(fs::u8path(game), ec)) {
            state.status = "game dir not set";
            append_log(state, "[run] set the game root directory first");
            return;
        }
        state.game_dir = game;
    }
    std::error_code ec;
    fs::path cwd = fs::current_path(ec);
    fs::path log_dir = cwd / ".work" / "workbench-logs";
    fs::create_directories(log_dir, ec);
    std::time_t now = std::time(nullptr);
    std::tm tm_value{};
#ifdef _WIN32
    localtime_s(&tm_value, &now);
#else
    localtime_r(&now, &tm_value);
#endif
    char stamp[32];
    std::strftime(stamp, sizeof stamp, "%Y%m%d-%H%M%S", &tm_value);
    fs::path log_path = log_dir / (std::string("relink-") + stamp + ".log");
    std::string error;
    if (!rmwb::launch_detached(state.relink_exe, {}, game, log_path.u8string(), error)) {
        state.status = "launch failed";
        append_log(state, "[run] " + error);
        return;
    }
    state.run_log_path = log_path.u8string();
    state.run_log.clear();
    state.run_ran = true;
    state.status = "Relink launched";
    append_log(state, "[run] launched " + state.relink_exe + " (cwd " + game + ")\n[run] log: " + log_path.u8string());
}

void auto_detect_launch_paths(AppState& state) {
    if (!state.relink_exe.empty() || state.bridge.relink.empty()) return;
    std::error_code ec;
    const fs::path root = fs::u8path(state.bridge.relink);
#ifdef _WIN32
    const char* names[] = {"build/mhguxx-relink.exe", "mhguxx-relink.exe"};
#else
    const char* names[] = {"build/mhguxx-relink", "mhguxx-relink"};
#endif
    for (const char* name : names) {
        fs::path candidate = root / name;
        if (fs::is_regular_file(candidate, ec)) {
            state.relink_exe = candidate.lexically_normal().u8string();
            if (state.game_dir.empty()) state.game_dir = candidate.parent_path().lexically_normal().u8string();
            return;
        }
    }
}

std::string relative_label(const AppState& state, const std::string& path) {
    std::error_code ec;
    fs::path rel = fs::relative(fs::u8path(path), fs::u8path(state.workspace), ec);
    if (ec || rel.empty()) return fs::u8path(path).filename().u8string();
    return rel.generic_u8string();
}

// --------------------------------------------------------------------------- self-test (headless)

void select_locale_mod(AppState& state) {
    // Prefer the upstream localized example when given the entire examples tree.
    int candidate = -1;
    std::error_code ec;
    for (size_t i = 0; i < state.mods.size(); ++i) {
        const auto dir = fs::u8path(state.mods[i]);
        if (!fs::is_regular_file(dir / "locales" / "en.ini", ec)) continue;
        if (candidate < 0 || dir.filename() == "hello-f1") candidate = static_cast<int>(i);
        if (dir.filename() == "hello-f1") break;
    }
    if (candidate >= 0 && candidate != state.selected) {
        state.selected = candidate;
        load_manifest(state);
    }
}

int self_test(AppState& state) {
    if (state.bridge.relink.empty() || !fs::is_directory(fs::u8path(state.bridge.relink))) {
        std::fprintf(stderr, "self-test: --relink must point at a MHGUXX-Relink checkout\n");
        return 1;
    }
    scan_mods(state);
    if (state.mods.empty()) {
        std::fprintf(stderr, "self-test: no mod.ini found under workspace: %s\n", state.workspace.c_str());
        return 1;
    }
    if (!ensure_catalog(state)) {
        std::fprintf(stderr, "self-test: catalog failed: %s\n", state.status.c_str());
        return 1;
    }
    for (const char* section : {"hooks", "events", "exports", "wasm_imports", "lua_api", "manifest", "content_fields"}) {
        if (!state.catalog.contains(section) || !state.catalog[section].is_array() || state.catalog[section].empty()) {
            std::fprintf(stderr, "self-test: catalog section '%s' missing/empty\n", section);
            return 1;
        }
    }
    // Prefer the simple upstream hello-f1 example when present; otherwise use the first mod.
    int chosen = 0;
    for (size_t i = 0; i < state.mods.size(); ++i) {
        if (fs::u8path(state.mods[i]).filename() == "hello-f1") {
            chosen = static_cast<int>(i);
            break;
        }
    }
    state.selected = chosen;
    load_manifest(state);
    if (state.manifest_text.empty()) {
        std::fprintf(stderr, "self-test: selected mod has no readable mod.ini: %s\n", state.mods[chosen].c_str());
        return 1;
    }
    if (fs::is_regular_file(fs::u8path(state.mods[chosen]) / "locales" / "en.ini") &&
        !state.locale.self_test(state.bridge, state.mods[chosen])) return 1;
    // Scratch space for self-test artifacts (always under .work; never /tmp).
    std::error_code ec;
    const fs::path selftest_dir = fs::current_path(ec) / ".work" / "workbench-selftest";
    if (ec) {
        std::fprintf(stderr, "self-test: cannot resolve cwd for scratch output\n");
        return 1;
    }
    fs::create_directories(selftest_dir, ec);
    run_inspect(state);
    if (!state.inspect_ran || !state.inspect_result.is_object() || !state.inspect_result.value("ok", false)) {
        std::fprintf(stderr, "self-test: inspect failed for %s\n", state.mods[chosen].c_str());
        return 1;
    }
    run_check(state);
    if (!state.check_ran || !state.check_result.is_object() || !state.check_result.value("ok", false)) {
        std::fprintf(stderr, "self-test: check failed for %s\n", state.mods[chosen].c_str());
        return 1;
    }
    run_audit(state);
    if (!state.audit_ran || !state.audit_result.is_array() || state.audit_result.empty()) {
        std::fprintf(stderr, "self-test: audit failed for %s\n", state.mods[chosen].c_str());
        return 1;
    }
    run_api_search(state, "rm.hook");
    if (!state.api_ran || !state.api_result.is_object() || !state.api_result.contains("matches") ||
        !state.api_result["matches"].is_array() || state.api_result["matches"].empty()) {
        std::fprintf(stderr, "self-test: api search failed%s\n", state.api_error.empty() ? "" : (": " + state.api_error).c_str());
        return 1;
    }
    // M3 helpers: pasteable catalog snippets + Ports build-form command (pure, no subprocess).
    {
        struct SnippetCase {
            const char* section;
            const char* selected;
            const char* expected;
        };
        const SnippetCase snippet_cases[] = {
            {"hooks", "game.actor.draw",
             "rm.hook(\"game.actor.draw\", rm.BEFORE, 0, function(call)\n  -- TODO\n  rm.call_next(call)\nend)"},
            {"events", "game.actor.draw", "rm.event(\"game.actor.draw\", 0, function(kind)\n  -- TODO\nend)"},
            {"lua_api", "AFTER", "-- TODO: rm support for AFTER"},
            {"lua_api", "rm.call_next", "rm.call_next"},
            {"wasm_imports", "rm_log  -  extern void rm_log(int level, const char *msg, int len)",
             "extern void rm_log(int level, const char *msg, int len)"},
            {"manifest", "[mod] id = my-mod   (required)", "my-mod"},
            {"manifest", "[mod] name = My Mod", "My Mod"},
            {"exports", "runtime_mods_init", "runtime_mods_init"},
            {"content_fields", "items", "items"},
            {"", "fallback text", "fallback text"},
        };
        for (const SnippetCase& item : snippet_cases) {
            const std::string actual = catalog_snippet(item.section, item.selected);
            if (actual != item.expected) {
                std::fprintf(stderr, "self-test: catalog snippet mismatch for [%s] %s: got '%s'\n", item.section, item.selected, actual.c_str());
                return 1;
            }
        }
        state.ports_build_module = "pink-rathian";
        state.ports_build_root = "/assets";
        state.ports_build_sdk = "/relink/runtime";
        state.ports_build_cc = "x86_64-w64-mingw32-gcc";
        state.ports_build_ndk = "/ndk";
        state.ports_build_out = "/out/pink";
        if (!build_ports_command(state) ||
            state.ports_command != "build pink-rathian --root /assets --sdk /relink/runtime --cc x86_64-w64-mingw32-gcc --ndk /ndk --out /out/pink") {
            std::fprintf(stderr, "self-test: ports build form command mismatch: %s\n", state.ports_command.c_str());
            return 1;
        }
        // Validate = generated command with --dry-run inserted after the action;
        // the token stream must round-trip and --dry-run must be the second token.
        {
            const std::string validation = ports_validate_command(state.ports_command);
            std::vector<std::string> tokens;
            if (validation != "build --dry-run pink-rathian --root /assets --sdk /relink/runtime --cc x86_64-w64-mingw32-gcc --ndk /ndk --out /out/pink" ||
                !split_command_line(validation, tokens) || tokens.size() != 13 || tokens[0] != "build" || tokens[1] != "--dry-run" ||
                tokens[2] != "pink-rathian" || tokens[12] != "/out/pink" || ports_validate_command(validation) != validation) {
                std::fprintf(stderr, "self-test: ports build validation command mismatch: %s\n", validation.c_str());
                return 1;
            }
        }
        state.ports_build_root = "C:\\assets root";
        state.ports_build_sdk.clear();
        state.ports_build_cc.clear();
        state.ports_build_ndk.clear();
        state.ports_build_out.clear();
        if (!build_ports_command(state) || state.ports_command != "build pink-rathian --root 'C:\\assets root'") {
            std::fprintf(stderr, "self-test: ports build form quoting mismatch: %s\n", state.ports_command.c_str());
            return 1;
        }
        {
            const std::string validation = ports_validate_command(state.ports_command);
            std::vector<std::string> tokens;
            if (validation != "build --dry-run pink-rathian --root 'C:\\assets root'" || !split_command_line(validation, tokens) ||
                tokens.size() != 5 || tokens[0] != "build" || tokens[1] != "--dry-run" || tokens[2] != "pink-rathian" ||
                tokens[3] != "--root" || tokens[4] != "C:\\assets root") {
                std::fprintf(stderr, "self-test: ports build validation quoting mismatch: %s\n", validation.c_str());
                return 1;
            }
        }
        state.ports_build_module.clear();
        state.ports_build_root.clear();
        state.ports_command = "sentinel";
        if (build_ports_command(state) || state.ports_command != "sentinel") {
            std::fprintf(stderr, "self-test: ports build form accepted an empty module or clobbered the command\n");
            return 1;
        }
        // Validate helper refuses commands it cannot preflight (empty, unsupported
        // action, unbalanced quote) so it never runs anything unexpected.
        if (!ports_validate_command("").empty() || !ports_validate_command("list --json").empty() ||
            !ports_validate_command("run build").empty() || !ports_validate_command("build pink-rathian \"--out").empty() ||
            ports_validate_command("build --dry-run pink-rathian").empty()) {
            std::fprintf(stderr, "self-test: ports validation command refusal/idempotency check failed\n");
            return 1;
        }
        state.ports_command.clear();
    }
    // Ports Menu / Map-port forms: command builders, required-field validation,
    // integer checks and quoting round-trips (pure; no Monster-Ports build runs).
    {
        if (!is_known_ports_action("menu") || !is_known_ports_action("map-port") || !is_known_ports_action("build") ||
            is_known_ports_action("rm") || is_known_ports_action("")) {
            std::fprintf(stderr, "self-test: ports allowed-action check failed\n");
            return 1;
        }

        // ---- Menu (tools/build_menu.py: --sdk/--cc/--ndk/--out required; --zip/--notes paired) ----
        state.ports_menu_sdk = "/relink/runtime";
        state.ports_menu_cc = "x86_64-w64-mingw32-gcc";
        state.ports_menu_ndk = "/ndk";
        state.ports_menu_out = "/out/menu";
        state.ports_menu_zip.clear();
        state.ports_menu_notes.clear();
        if (!build_menu_command(state) ||
            state.ports_command != "menu --sdk /relink/runtime --cc x86_64-w64-mingw32-gcc --ndk /ndk --out /out/menu") {
            std::fprintf(stderr, "self-test: ports menu form command mismatch: %s\n", state.ports_command.c_str());
            return 1;
        }
        {
            const std::string validation = ports_validate_command(state.ports_command);
            std::vector<std::string> tokens;
            if (validation != "menu --dry-run --sdk /relink/runtime --cc x86_64-w64-mingw32-gcc --ndk /ndk --out /out/menu" ||
                !split_command_line(validation, tokens) || tokens.size() != 10 || tokens[0] != "menu" || tokens[1] != "--dry-run" ||
                tokens[2] != "--sdk" || tokens[9] != "/out/menu" || ports_validate_command(validation) != validation) {
                std::fprintf(stderr, "self-test: ports menu validation command mismatch: %s\n", validation.c_str());
                return 1;
            }
        }
        state.ports_menu_zip = "/out/menu.zip";
        state.ports_menu_notes = "/out/notes.md";
        if (!build_menu_command(state) ||
            state.ports_command != "menu --sdk /relink/runtime --cc x86_64-w64-mingw32-gcc --ndk /ndk --out /out/menu --zip /out/menu.zip --notes /out/notes.md") {
            std::fprintf(stderr, "self-test: ports menu form optional flags mismatch: %s\n", state.ports_command.c_str());
            return 1;
        }
        {
            const std::string validation = ports_validate_command(state.ports_command);
            std::vector<std::string> tokens;
            if (validation != "menu --dry-run --sdk /relink/runtime --cc x86_64-w64-mingw32-gcc --ndk /ndk --out /out/menu "
                                      "--zip /out/menu.zip --notes /out/notes.md" ||
                !split_command_line(validation, tokens) || tokens.size() != 14 || tokens[0] != "menu" || tokens[1] != "--dry-run" ||
                tokens[2] != "--sdk" || tokens[11] != "/out/menu.zip" || tokens[13] != "/out/notes.md") {
                std::fprintf(stderr, "self-test: ports menu validation optional-flags mismatch: %s\n", validation.c_str());
                return 1;
            }
        }
        // Quoting: spaces + Windows backslashes -> single-quoted; round-trips through the splitter.
        state.ports_menu_sdk = "C:\\Program Files\\Relink runtime";
        state.ports_menu_cc = "C:\\mingw bin\\gcc.exe";
        state.ports_menu_ndk = "C:\\Android NDK";
        state.ports_menu_out = "C:\\out dir\\menu";
        state.ports_menu_zip = "C:\\out dir\\menu.zip";
        state.ports_menu_notes = "C:\\out dir\\notes.md";
        {
            std::vector<std::string> tokens;
            if (!build_menu_command(state) ||
                state.ports_command != "menu --sdk 'C:\\Program Files\\Relink runtime' --cc 'C:\\mingw bin\\gcc.exe' --ndk 'C:\\Android NDK' "
                                       "--out 'C:\\out dir\\menu' --zip 'C:\\out dir\\menu.zip' --notes 'C:\\out dir\\notes.md'") {
                std::fprintf(stderr, "self-test: ports menu form quoting mismatch: %s\n", state.ports_command.c_str());
                return 1;
            }
            if (!split_command_line(state.ports_command, tokens) || tokens.size() != 13 || tokens[0] != "menu" || tokens[1] != "--sdk" ||
                tokens[2] != "C:\\Program Files\\Relink runtime" || tokens[4] != "C:\\mingw bin\\gcc.exe" || tokens[6] != "C:\\Android NDK" ||
                tokens[8] != "C:\\out dir\\menu" || tokens[10] != "C:\\out dir\\menu.zip" || tokens[12] != "C:\\out dir\\notes.md") {
                std::fprintf(stderr, "self-test: ports menu quoting round-trip failed: %s\n", state.ports_command.c_str());
                return 1;
            }
            const std::string validation = ports_validate_command(state.ports_command);
            if (validation != "menu --dry-run --sdk 'C:\\Program Files\\Relink runtime' --cc 'C:\\mingw bin\\gcc.exe' --ndk 'C:\\Android NDK' "
                                      "--out 'C:\\out dir\\menu' --zip 'C:\\out dir\\menu.zip' --notes 'C:\\out dir\\notes.md'" ||
                !split_command_line(validation, tokens) || tokens.size() != 14 || tokens[0] != "menu" || tokens[1] != "--dry-run" ||
                tokens[2] != "--sdk" || tokens[3] != "C:\\Program Files\\Relink runtime" || tokens[13] != "C:\\out dir\\notes.md") {
                std::fprintf(stderr, "self-test: ports menu validation quoting mismatch: %s\n", validation.c_str());
                return 1;
            }
        }
        // Value mixing double quotes, a single quote and backslashes.
        state.ports_menu_sdk = "/relink/runtime";
        state.ports_menu_cc = "C:\\my \"gcc\" it's";
        state.ports_menu_ndk = "/ndk";
        state.ports_menu_out = "/out";
        state.ports_menu_zip.clear();
        state.ports_menu_notes.clear();
        {
            std::vector<std::string> tokens;
            if (!build_menu_command(state) || !split_command_line(state.ports_command, tokens) || tokens.size() != 9 ||
                tokens[0] != "menu" || tokens[4] != "C:\\my \"gcc\" it's" || tokens[8] != "/out") {
                std::fprintf(stderr, "self-test: ports menu quote/escape round-trip failed: %s\n", state.ports_command.c_str());
                return 1;
            }
        }
        // Missing required fields refuse and leave the command untouched.
        state.ports_menu_sdk.clear();
        state.ports_menu_cc = "gcc";
        state.ports_menu_ndk = "/ndk";
        state.ports_menu_out = "/out";
        state.ports_menu_zip.clear();
        state.ports_menu_notes.clear();
        state.ports_command = "sentinel";
        if (build_menu_command(state) || state.ports_command != "sentinel" || state.status != "menu requires SDK") {
            std::fprintf(stderr, "self-test: ports menu missing-SDK validation failed (status '%s')\n", state.status.c_str());
            return 1;
        }
        state.ports_menu_cc.clear();
        state.ports_menu_ndk.clear();
        state.ports_menu_out.clear();
        state.ports_command = "sentinel";
        if (build_menu_command(state) || state.ports_command != "sentinel" || state.status != "menu requires SDK/CC/NDK/Out") {
            std::fprintf(stderr, "self-test: ports menu missing-fields validation failed (status '%s')\n", state.status.c_str());
            return 1;
        }
        state.ports_menu_sdk = "/relink/runtime";
        state.ports_menu_cc = "gcc";
        state.ports_menu_ndk.clear();
        state.ports_menu_out = "/out";
        state.ports_command = "sentinel";
        if (build_menu_command(state) || state.ports_command != "sentinel" || state.status != "menu requires NDK") {
            std::fprintf(stderr, "self-test: ports menu partial-missing validation failed (status '%s')\n", state.status.c_str());
            return 1;
        }
        // --zip and --notes must be supplied together (build_menu.py rule).
        state.ports_menu_sdk = "/relink/runtime";
        state.ports_menu_cc = "x86_64-w64-mingw32-gcc";
        state.ports_menu_ndk = "/ndk";
        state.ports_menu_out = "/out/menu";
        state.ports_menu_zip = "/out/menu.zip";
        state.ports_menu_notes.clear();
        state.ports_command = "sentinel";
        if (build_menu_command(state) || state.ports_command != "sentinel" || state.status != "menu --zip and --notes must be used together") {
            std::fprintf(stderr, "self-test: ports menu zip-without-notes validation failed (status '%s')\n", state.status.c_str());
            return 1;
        }
        state.ports_menu_zip.clear();
        state.ports_menu_notes = "/out/notes.md";
        state.ports_command = "sentinel";
        if (build_menu_command(state) || state.ports_command != "sentinel" || state.status != "menu --zip and --notes must be used together") {
            std::fprintf(stderr, "self-test: ports menu notes-without-zip validation failed (status '%s')\n", state.status.c_str());
            return 1;
        }
        state.ports_menu_sdk.clear();
        state.ports_menu_cc.clear();
        state.ports_menu_ndk.clear();
        state.ports_menu_out.clear();
        state.ports_menu_zip.clear();
        state.ports_menu_notes.clear();

        // ---- Map-port (tools/map_port.py: all six required; --quest/--species/--map ints) ----
        auto reset_map_fields = [&]() {
            state.ports_map_source = "runtime_mods/pink-rathian";
            state.ports_map_template = "nativeNX/loc/arc/quest/q0011210.arc";
            state.ports_map_quest = "12000257";
            state.ports_map_species = "257";
            state.ports_map_map = "23";
            state.ports_map_out = "new-build/runtime_mods";
        };
        reset_map_fields();
        if (!build_map_port_command(state) ||
            state.ports_command != "map-port --source runtime_mods/pink-rathian --template nativeNX/loc/arc/quest/q0011210.arc "
                                   "--quest 12000257 --species 257 --map 23 --out new-build/runtime_mods") {
            std::fprintf(stderr, "self-test: ports map-port form command mismatch: %s\n", state.ports_command.c_str());
            return 1;
        }
        {
            const std::string validation = ports_validate_command(state.ports_command);
            std::vector<std::string> tokens;
            if (validation != "map-port --dry-run --source runtime_mods/pink-rathian --template nativeNX/loc/arc/quest/q0011210.arc "
                                      "--quest 12000257 --species 257 --map 23 --out new-build/runtime_mods" ||
                !split_command_line(validation, tokens) || tokens.size() != 14 || tokens[0] != "map-port" || tokens[1] != "--dry-run" ||
                tokens[2] != "--source" || tokens[3] != "runtime_mods/pink-rathian" || tokens[13] != "new-build/runtime_mods" ||
                ports_validate_command(validation) != validation) {
                std::fprintf(stderr, "self-test: ports map-port validation command mismatch: %s\n", validation.c_str());
                return 1;
            }
        }
        const std::pair<const char*, std::string AppState::*> map_required[] = {
            {"Source", &AppState::ports_map_source},     {"Template", &AppState::ports_map_template}, {"Quest", &AppState::ports_map_quest},
            {"Species", &AppState::ports_map_species},   {"Map", &AppState::ports_map_map},           {"Out", &AppState::ports_map_out},
        };
        for (const auto& item : map_required) {
            reset_map_fields();
            (state.*(item.second)).clear();
            state.ports_command = "sentinel";
            const std::string expected_status = std::string("map-port requires ") + item.first;
            if (build_map_port_command(state) || state.ports_command != "sentinel" || state.status != expected_status) {
                std::fprintf(stderr, "self-test: ports map-port required-field validation failed for %s (status '%s')\n", item.first,
                             state.status.c_str());
                return 1;
            }
        }
        state.ports_map_source.clear();
        state.ports_map_template.clear();
        state.ports_map_quest.clear();
        state.ports_map_species.clear();
        state.ports_map_map.clear();
        state.ports_map_out.clear();
        state.ports_command = "sentinel";
        if (build_map_port_command(state) || state.ports_command != "sentinel" ||
            state.status != "map-port requires Source/Template/Quest/Species/Map/Out") {
            std::fprintf(stderr, "self-test: ports map-port all-missing validation failed (status '%s')\n", state.status.c_str());
            return 1;
        }
        // argparse type=int fields: non-integers are refused before running.
        reset_map_fields();
        state.ports_map_quest = "abc";
        state.ports_command = "sentinel";
        if (build_map_port_command(state) || state.ports_command != "sentinel" || state.status != "map-port Quest must be an integer") {
            std::fprintf(stderr, "self-test: ports map-port non-integer quest validation failed (status '%s')\n", state.status.c_str());
            return 1;
        }
        reset_map_fields();
        state.ports_map_species = "2 57";
        state.ports_command = "sentinel";
        if (build_map_port_command(state) || state.ports_command != "sentinel" || state.status != "map-port Species must be an integer") {
            std::fprintf(stderr, "self-test: ports map-port non-integer species validation failed (status '%s')\n", state.status.c_str());
            return 1;
        }
        reset_map_fields();
        state.ports_map_map = "23.0";
        state.ports_command = "sentinel";
        if (build_map_port_command(state) || state.ports_command != "sentinel" || state.status != "map-port Map must be an integer") {
            std::fprintf(stderr, "self-test: ports map-port non-integer map validation failed (status '%s')\n", state.status.c_str());
            return 1;
        }
        reset_map_fields();
        state.ports_map_quest = "12x";
        state.ports_map_map = "twenty-three";
        state.ports_command = "sentinel";
        if (build_map_port_command(state) || state.ports_command != "sentinel" || state.status != "map-port Quest/Map must be integers") {
            std::fprintf(stderr, "self-test: ports map-port multi non-integer validation failed (status '%s')\n", state.status.c_str());
            return 1;
        }
        // Quoting + splitter round-trip for spaces and Windows backslashes.
        state.ports_map_source = "C:\\My Mods\\pink rathian";
        state.ports_map_template = "nativeNX/loc/arc/quest/q0011210.arc";
        state.ports_map_quest = "12000257";
        state.ports_map_species = "257";
        state.ports_map_map = "23";
        state.ports_map_out = "C:\\new build\\out";
        {
            std::vector<std::string> tokens;
            if (!build_map_port_command(state) ||
                state.ports_command != "map-port --source 'C:\\My Mods\\pink rathian' --template nativeNX/loc/arc/quest/q0011210.arc "
                                       "--quest 12000257 --species 257 --map 23 --out 'C:\\new build\\out'") {
                std::fprintf(stderr, "self-test: ports map-port quoting mismatch: %s\n", state.ports_command.c_str());
                return 1;
            }
            if (!split_command_line(state.ports_command, tokens) || tokens.size() != 13 || tokens[0] != "map-port" || tokens[1] != "--source" ||
                tokens[2] != "C:\\My Mods\\pink rathian" || tokens[4] != "nativeNX/loc/arc/quest/q0011210.arc" || tokens[10] != "23" ||
                tokens[12] != "C:\\new build\\out") {
                std::fprintf(stderr, "self-test: ports map-port quoting round-trip failed: %s\n", state.ports_command.c_str());
                return 1;
            }
            const std::string validation = ports_validate_command(state.ports_command);
            if (validation != "map-port --dry-run --source 'C:\\My Mods\\pink rathian' --template nativeNX/loc/arc/quest/q0011210.arc "
                                      "--quest 12000257 --species 257 --map 23 --out 'C:\\new build\\out'" ||
                !split_command_line(validation, tokens) || tokens.size() != 14 || tokens[0] != "map-port" || tokens[1] != "--dry-run" ||
                tokens[2] != "--source" || tokens[3] != "C:\\My Mods\\pink rathian" || tokens[13] != "C:\\new build\\out") {
                std::fprintf(stderr, "self-test: ports map-port validation quoting mismatch: %s\n", validation.c_str());
                return 1;
            }
        }
        state.ports_map_source = "C:\\mods\\it's pink";
        state.ports_map_template = "nativeNX/loc/arc/quest/q \"0011210\".arc";
        state.ports_map_out = "C:\\out dir\\runtime mods";
        {
            std::vector<std::string> tokens;
            if (!build_map_port_command(state) || !split_command_line(state.ports_command, tokens) || tokens.size() != 13 ||
                tokens[0] != "map-port" || tokens[2] != "C:\\mods\\it's pink" || tokens[4] != "nativeNX/loc/arc/quest/q \"0011210\".arc" ||
                tokens[12] != "C:\\out dir\\runtime mods") {
                std::fprintf(stderr, "self-test: ports map-port quote/escape round-trip failed: %s\n", state.ports_command.c_str());
                return 1;
            }
            const std::string validation = ports_validate_command(state.ports_command);
            if (!split_command_line(validation, tokens) || tokens.size() != 14 || tokens[0] != "map-port" || tokens[1] != "--dry-run" ||
                tokens[3] != "C:\\mods\\it's pink" || tokens[5] != "nativeNX/loc/arc/quest/q \"0011210\".arc" ||
                tokens[13] != "C:\\out dir\\runtime mods") {
                std::fprintf(stderr, "self-test: ports map-port validation quote/escape mismatch: %s\n", validation.c_str());
                return 1;
            }
        }
        // Leave form/command state clean for the --ports block below.
        state.ports_map_source.clear();
        state.ports_map_template.clear();
        state.ports_map_quest.clear();
        state.ports_map_species.clear();
        state.ports_map_map.clear();
        state.ports_map_out.clear();
        state.ports_command.clear();
    }
    // API Catalog Insert snippet: pure header/append/target rules + in-memory
    // insertion into a scratch mod under .work/workbench-selftest (never saved).
    {
        // Comment prefixes: .lua -> --, .c/.h/.hpp/.rs -> //, data files -> none.
        if (snippet_comment_prefix("main.lua") != "--" || snippet_comment_prefix("lib/mhgu.lua") != "--" ||
            snippet_comment_prefix("src/plugin.c") != "//" || snippet_comment_prefix("include/a.h") != "//" ||
            snippet_comment_prefix("include/a.hpp") != "//" || snippet_comment_prefix("src/lib.rs") != "//") {
            std::fprintf(stderr, "self-test: snippet comment prefix mismatch\n");
            return 1;
        }
        if (!snippet_comment_prefix("mod.ini").empty() || !snippet_comment_prefix("notes.txt").empty() ||
            !snippet_comment_prefix("data.json").empty() || is_snippet_code_file("mod.ini") || !is_snippet_code_file("src/lib.rs") ||
            !is_snippet_lua_file("main.lua") || is_snippet_lua_file("main.luau")) {
            std::fprintf(stderr, "self-test: snippet code-extension classification mismatch\n");
            return 1;
        }
        const std::string hook = catalog_snippet("hooks", "game.actor.draw");
        const std::string lua_header = "-- rmtool catalog snippet: hooks/game.actor.draw";
        if (catalog_snippet_header("hooks", "game.actor.draw", "main.lua") != lua_header ||
            catalog_snippet_header("hooks", "game.actor.draw", "src/lib.rs") != "// rmtool catalog snippet: hooks/game.actor.draw" ||
            !catalog_snippet_header("hooks", "game.actor.draw", "mod.ini").empty() ||
            catalog_snippet_header("", "raw entry", "main.lua") != "-- rmtool catalog snippet: raw/raw entry" ||
            catalog_snippet_header("hooks", "line one\nline\ttwo", "main.lua") != "-- rmtool catalog snippet: hooks/line one line two") {
            std::fprintf(stderr, "self-test: snippet header formatting mismatch\n");
            return 1;
        }
        const std::string empty_expected = lua_header + "\n" + hook + "\n";
        const std::string one_expected = "local x = 1\n\n" + empty_expected;
        if (append_catalog_snippet_text("", hook, lua_header) != empty_expected ||
            append_catalog_snippet_text("local x = 1", hook, lua_header) != one_expected ||
            append_catalog_snippet_text("local x = 1\n", hook, lua_header) != one_expected ||
            append_catalog_snippet_text("local x = 1\n\n", hook, lua_header) != one_expected) {
            std::fprintf(stderr, "self-test: snippet append newline/header layout mismatch\n");
            return 1;
        }
        // Pure target-selection rules.
        AppState probe;
        probe.selected = 0;
        probe.mods = {"mod"};
        probe.catalog_selected = "game.actor.draw";
        probe.catalog_selected_section = "hooks";
        probe.file_editable = true;
        probe.file_modified = false;
        probe.selected_file = "src/plugin.c";
        probe.mod_files = {"main.lua", "mod.ini", "src/plugin.c"};
        SnippetInsertPlan plan = plan_catalog_snippet_insert(probe);
        if (!plan.ok || plan.switch_file || plan.file != "src/plugin.c" || plan.snippet != hook ||
            plan.header != "// rmtool catalog snippet: hooks/game.actor.draw") {
            std::fprintf(stderr, "self-test: snippet target (current editable code file) mismatch\n");
            return 1;
        }
        // Unsaved edits in the current code file are kept: append to it in place.
        probe.file_modified = true;
        plan = plan_catalog_snippet_insert(probe);
        if (!plan.ok || plan.switch_file || plan.file != "src/plugin.c") {
            std::fprintf(stderr, "self-test: snippet target (current modified code file) mismatch\n");
            return 1;
        }
        // Editable non-code file without unsaved edits -> first .lua in mod_files.
        probe.file_modified = false;
        probe.selected_file = "mod.ini";
        probe.mod_files = {"lib/helper.lua", "main.lua", "mod.ini"};
        plan = plan_catalog_snippet_insert(probe);
        if (!plan.ok || !plan.switch_file || plan.file != "lib/helper.lua" || plan.header != lua_header || plan.snippet != hook) {
            std::fprintf(stderr, "self-test: snippet target (first .lua fallback) mismatch\n");
            return 1;
        }
        // Unsaved edits in a non-code file are never discarded.
        probe.file_modified = true;
        plan = plan_catalog_snippet_insert(probe);
        if (plan.ok || plan.switch_file || plan.error != "save or open a .lua file in Files tab first") {
            std::fprintf(stderr, "self-test: snippet target (unsaved non-code refusal) mismatch\n");
            return 1;
        }
        // Read-only/binary current file without unsaved edits still falls back.
        probe.file_editable = false;
        probe.file_modified = false;
        probe.selected_file = "mod.ini";
        plan = plan_catalog_snippet_insert(probe);
        if (!plan.ok || !plan.switch_file || plan.file != "lib/helper.lua") {
            std::fprintf(stderr, "self-test: snippet target (read-only current file fallback) mismatch\n");
            return 1;
        }
        // No .lua target at all.
        probe.mod_files = {"mod.ini", "notes.txt"};
        plan = plan_catalog_snippet_insert(probe);
        if (plan.ok || plan.switch_file || plan.error != "no .lua file in this mod; open a .lua file in Files tab first") {
            std::fprintf(stderr, "self-test: snippet target (no .lua refusal) mismatch\n");
            return 1;
        }
        // No selected catalog entry / no selected mod.
        probe.catalog_selected.clear();
        plan = plan_catalog_snippet_insert(probe);
        if (plan.ok || plan.error != "select a catalog entry first") {
            std::fprintf(stderr, "self-test: snippet target (no catalog entry refusal) mismatch\n");
            return 1;
        }
        probe.catalog_selected = "game.actor.draw";
        probe.selected = -1;
        plan = plan_catalog_snippet_insert(probe);
        if (plan.ok || plan.error != "select a mod first") {
            std::fprintf(stderr, "self-test: snippet target (no mod refusal) mismatch\n");
            return 1;
        }

        // Full insertion path against a scratch mod (in-memory only; disk stays untouched).
        const fs::path snippet_mod = selftest_dir / "snippet-mod";
        fs::remove_all(snippet_mod, ec);
        fs::create_directories(snippet_mod / "lib", ec);
        fs::create_directories(snippet_mod / "src", ec);
        const std::string mod_ini = "[mod]\nid = snippet-mod\nname = Snippet Test\nversion = 1.0.0\nkind = lua\napi = 1\ngame = 1.4.0\nlua = main.lua\n";
        const std::string helper_original = "-- helper\nlocal helper = true\n";
        const std::string main_original = "-- main\nlocal main = true\n";
        const std::string rust_original = "fn main() {}\n";
        write_text_file(snippet_mod / "mod.ini", mod_ini);
        write_text_file(snippet_mod / "lib" / "helper.lua", helper_original);
        write_text_file(snippet_mod / "main.lua", main_original);
        write_text_file(snippet_mod / "src" / "lib.rs", rust_original);
        if (!fs::is_regular_file(snippet_mod / "main.lua", ec) || !fs::is_regular_file(snippet_mod / "src" / "lib.rs", ec)) {
            std::fprintf(stderr, "self-test: could not create snippet scratch fixture under .work/workbench-selftest\n");
            return 1;
        }
        const int saved_selected = state.selected;
        const std::vector<std::string> saved_mods = state.mods;
        const std::vector<std::string> saved_mod_files = state.mod_files;
        const std::string saved_selected_file = state.selected_file;
        const std::string saved_file_edit = state.file_edit;
        const std::string saved_file_preview = state.file_preview;
        const bool saved_file_editable = state.file_editable;
        const bool saved_file_modified = state.file_modified;
        const std::string saved_catalog_selected = state.catalog_selected;
        const std::string saved_catalog_section = state.catalog_selected_section;
        state.mods = {snippet_mod.u8string()};
        state.selected = 0;
        scan_mod_files(state);
        state.catalog_selected = "game.actor.draw";
        state.catalog_selected_section = "hooks";
        if (state.selected_file != "mod.ini" || !state.file_editable || state.file_modified) {
            std::fprintf(stderr, "self-test: snippet fixture did not load mod.ini as editable/unmodified (selected '%s')\n",
                         state.selected_file.c_str());
            return 1;
        }
        // From non-code mod.ini -> first .lua (lib/helper.lua in sorted mod_files) is loaded and marked unsaved.
        const std::string expected_helper = append_catalog_snippet_text(helper_original, hook, lua_header);
        if (!insert_catalog_snippet(state) || state.selected_file != "lib/helper.lua" || !state.file_modified ||
            state.file_edit != expected_helper || state.file_preview != expected_helper ||
            state.status != "inserted into lib/helper.lua (unsaved)" || state.log.find("unsaved; Save in Files tab") == std::string::npos) {
            std::fprintf(stderr, "self-test: snippet insertion into first .lua failed (status '%s', file '%s')\n", state.status.c_str(),
                         state.selected_file.c_str());
            return 1;
        }
        if (read_text_file(snippet_mod / "lib" / "helper.lua") != helper_original || read_text_file(snippet_mod / "main.lua") != main_original ||
            read_text_file(snippet_mod / "mod.ini") != mod_ini) {
            std::fprintf(stderr, "self-test: snippet insertion wrote to disk (must stay unsaved)\n");
            return 1;
        }
        // A second insertion appends to the current .lua even though it is already modified.
        const std::string before_second = state.file_edit;
        const std::string event_snippet = catalog_snippet("events", "game.actor.draw");
        const std::string event_header = "-- rmtool catalog snippet: events/game.actor.draw";
        state.catalog_selected = "game.actor.draw";
        state.catalog_selected_section = "events";
        if (!insert_catalog_snippet(state) || state.selected_file != "lib/helper.lua" || !state.file_modified ||
            state.file_edit != append_catalog_snippet_text(before_second, event_snippet, event_header) ||
            state.status != "inserted into lib/helper.lua (unsaved)") {
            std::fprintf(stderr, "self-test: second snippet insertion into current .lua failed (status '%s')\n", state.status.c_str());
            return 1;
        }
        // Current editable .rs gets the // header in place.
        state.selected_file = "src/lib.rs";
        load_file_preview(state);
        const std::string wasm_selected = "rm_log  -  extern void rm_log(int level, const char *msg, int len)";
        const std::string wasm_snippet = catalog_snippet("wasm_imports", wasm_selected);
        const std::string rust_header = "// rmtool catalog snippet: wasm_imports/" + wasm_selected;
        const std::string expected_rust = append_catalog_snippet_text(rust_original, wasm_snippet, rust_header);
        state.catalog_selected = wasm_selected;
        state.catalog_selected_section = "wasm_imports";
        if (!insert_catalog_snippet(state) || state.selected_file != "src/lib.rs" || !state.file_modified || state.file_edit != expected_rust ||
            state.status != "inserted into src/lib.rs (unsaved)" ||
            state.file_edit.find("// rmtool catalog snippet: wasm_imports/rm_log") == std::string::npos ||
            state.file_edit.find("-- rmtool catalog snippet:") != std::string::npos) {
            std::fprintf(stderr, "self-test: snippet insertion into current .rs file failed (status '%s')\n", state.status.c_str());
            return 1;
        }
        if (read_text_file(snippet_mod / "src" / "lib.rs") != rust_original) {
            std::fprintf(stderr, "self-test: snippet insertion wrote to src/lib.rs on disk (must stay unsaved)\n");
            return 1;
        }
        // Unsaved non-code edits are never discarded, and disk is untouched.
        state.selected_file = "mod.ini";
        load_file_preview(state);
        state.file_edit += "# local note\n";
        state.file_modified = true;
        const std::string pending_mod_ini = state.file_edit;
        state.catalog_selected = "game.actor.draw";
        state.catalog_selected_section = "hooks";
        if (insert_catalog_snippet(state) || state.selected_file != "mod.ini" || !state.file_modified || state.file_edit != pending_mod_ini ||
            state.status != "insert failed: save or open a .lua file in Files tab first" ||
            state.log.find("insert refused: save or open a .lua file in Files tab first") == std::string::npos ||
            state.log.find("unsaved edits to mod.ini would be discarded") == std::string::npos) {
            std::fprintf(stderr, "self-test: snippet insertion did not refuse unsaved non-code edits cleanly (status '%s')\n", state.status.c_str());
            return 1;
        }
        if (read_text_file(snippet_mod / "mod.ini") != mod_ini) {
            std::fprintf(stderr, "self-test: refused snippet insertion modified mod.ini on disk\n");
            return 1;
        }
        // No .lua target at all: clear refusal with status/log, no state loss.
        load_file_preview(state);
        state.mod_files = {"mod.ini"};
        state.catalog_selected = "game.actor.draw";
        state.catalog_selected_section = "hooks";
        if (insert_catalog_snippet(state) || state.selected_file != "mod.ini" || state.file_modified ||
            state.status != "insert failed: no .lua file in this mod; open a .lua file in Files tab first" ||
            state.log.find("insert refused: no .lua file in this mod") == std::string::npos) {
            std::fprintf(stderr, "self-test: snippet insertion did not refuse missing .lua target cleanly (status '%s')\n", state.status.c_str());
            return 1;
        }
        // Unreadable/vanished fallback target is refused as non-editable: the old
        // mod.ini buffer must not be written into it or kept as editable state.
        state.mod_files = {"missing.lua", "mod.ini"};
        state.catalog_selected = "game.actor.draw";
        state.catalog_selected_section = "hooks";
        if (insert_catalog_snippet(state) || state.selected_file != "missing.lua" || state.file_editable || state.file_modified ||
            !state.file_edit.empty() || state.file_preview != "(cannot read file)" ||
            state.status.find("insert failed: missing.lua is not editable") != 0 ||
            state.log.find("insert refused: missing.lua is not editable") == std::string::npos) {
            std::fprintf(stderr, "self-test: snippet insertion did not refuse unreadable fallback target cleanly (status '%s')\n",
                         state.status.c_str());
            return 1;
        }
        // Restore the real selected mod/state and clean the scratch fixture.
        state.mods = saved_mods;
        state.selected = saved_selected;
        state.mod_files = saved_mod_files;
        state.selected_file = saved_selected_file;
        state.file_edit = saved_file_edit;
        state.file_preview = saved_file_preview;
        state.file_editable = saved_file_editable;
        state.file_modified = saved_file_modified;
        state.catalog_selected = saved_catalog_selected;
        state.catalog_selected_section = saved_catalog_section;
        fs::remove_all(snippet_mod, ec);
    }
    // Explain: clean check (hello-f1) + error path with non-zero exit and valid JSON.
    run_explain_check(state);
    if (!state.explain_ran || !state.explain_result.is_object() || !state.explain_result.value("ok", false) ||
        !state.explain_result.contains("results") || !state.explain_result["results"].is_array() ||
        state.explain_result["results"].empty()) {
        std::fprintf(stderr, "self-test: explain check failed: %s\n", state.explain_error.empty() ? "unexpected result" : state.explain_error.c_str());
        return 1;
    }
    {
        const fs::path bad_mod = selftest_dir / "explain-bad";
        fs::remove_all(bad_mod, ec);
        fs::create_directories(bad_mod, ec);
        write_text_file(bad_mod / "mod.ini",
                        "[mod]\nid = wrong-name\nname = Broken\nversion = 1.0.0\nkind = lua\napi = 1\ngame = 1.4.0\nlua = main.lua\n");
        write_text_file(bad_mod / "main.lua", "-- broken\n");
        json bad_result;
        int bad_code = 0;
        std::string bad_error;
        const bool fetched = fetch_explain_check(state, bad_mod.u8string(), bad_result, bad_code, bad_error);
        fs::remove_all(bad_mod, ec);
        if (!fetched) {
            std::fprintf(stderr, "self-test: explain --check error path failed: %s\n", bad_error.c_str());
            return 1;
        }
        if (bad_result.value("ok", true) || bad_code == 0) {
            std::fprintf(stderr, "self-test: explain --check error path did not report errors (rc=%d)\n", bad_code);
            return 1;
        }
        bool saw_topic = false;
        if (bad_result.contains("results") && bad_result["results"].is_array()) {
            for (const auto& entry : bad_result["results"]) {
                if (!entry.is_object()) continue;
                for (const char* kind : {"errors", "warnings"}) {
                    if (!entry.contains(kind) || !entry[kind].is_array()) continue;
                    for (const auto& item : entry[kind]) {
                        if (!item.is_object() || !item.contains("topics") || !item["topics"].is_array()) continue;
                        for (const auto& topic : item["topics"]) {
                            if (topic.is_object() && !topic.value("id", "").empty() && !topic.value("cause", "").empty() &&
                                !topic.value("fix", "").empty()) {
                                saw_topic = true;
                            }
                        }
                    }
                }
            }
        }
        if (!saw_topic) {
            std::fprintf(stderr, "self-test: explain --check error path produced no topic with cause/fix\n");
            return 1;
        }
    }
    // Locale: report on the selected example (hello-f1 ships en/zh) + report/fill
    // ((dry-run) and explicit write) against a temporary copy so upstream is untouched.
    run_locale_report(state);
    if (fs::is_directory(fs::u8path(state.mods[chosen]) / "locales", ec)) {
        if (!state.locale_ran || !state.locale_report.is_object() || !state.locale_report.value("ok", false) ||
            state.locale_report.value("key_count", 0) <= 0) {
            std::fprintf(stderr, "self-test: locale report failed: %s\n", state.locale_error.empty() ? "unexpected result" : state.locale_error.c_str());
            return 1;
        }
    }
    {
        const fs::path loc_mod = selftest_dir / "locale-mod";
        fs::remove_all(loc_mod, ec);
        fs::create_directories(loc_mod / "locales", ec);
        write_text_file(loc_mod / "mod.ini",
                        "[mod]\nid = locale-mod\nname = Locale Test\nversion = 1.0.0\nkind = lua\napi = 1\ngame = 1.4.0\nlua = main.lua\n");
        write_text_file(loc_mod / "main.lua", "-- locale test\n");
        write_text_file(loc_mod / "locales" / "en.ini", "name = Locale Test\nlabel.hello = Hello\nhelp.hello = Says hello\n");
        write_text_file(loc_mod / "locales" / "zh.ini", "name = Locale Test ZH\nlabel.hello = Hello ZH\n");
        const fs::path zh_path = loc_mod / "locales" / "zh.ini";
        const std::string before = read_text_file(zh_path);
        json bad_report;
        int bad_code = 0;
        std::string bad_error;
        if (!fetch_locale_report(state, loc_mod.u8string(), bad_report, bad_code, bad_error) ||
            bad_report.value("ok", true) || bad_code == 0) {
            std::fprintf(stderr, "self-test: locale report error path failed (rc=%d): %s\n", bad_code, bad_error.c_str());
            return 1;
        }
        json dry;
        int dry_code = 0;
        std::string dry_error;
        const bool dry_ok = fetch_locale_fill(state, loc_mod.u8string(), false, dry, dry_code, dry_error);
        const std::string after_dry = read_text_file(zh_path);
        if (!dry_ok || !dry.value("ok", false) || dry.value("changed", true) || dry.value("write", true) ||
            after_dry != before || !dry.contains("changes") || !dry["changes"].is_object() || !dry["changes"].contains("zh") ||
            dry["changes"]["zh"].value("status", "") != "would-update" || !dry["changes"]["zh"].contains("added") ||
            !dry["changes"]["zh"]["added"].is_array() || dry["changes"]["zh"]["added"].empty()) {
            std::fprintf(stderr, "self-test: locale fill dry-run failed: %s\n", dry_error.c_str());
            return 1;
        }
        json written;
        int write_code = 0;
        std::string write_error;
        const bool write_ok = fetch_locale_fill(state, loc_mod.u8string(), true, written, write_code, write_error);
        const std::string after_write = read_text_file(zh_path);
        if (!write_ok || !written.value("ok", false) || !written.value("changed", false) ||
            after_write == before || after_write.find("help.hello") == std::string::npos) {
            std::fprintf(stderr, "self-test: locale fill --write failed: %s\n", write_error.c_str());
            return 1;
        }
        json fixed;
        int fixed_code = 0;
        std::string fixed_error;
        const bool fixed_ok = fetch_locale_report(state, loc_mod.u8string(), fixed, fixed_code, fixed_error);
        fs::remove_all(loc_mod, ec);
        if (!fixed_ok || !fixed.value("ok", false)) {
            std::fprintf(stderr, "self-test: locale report after fill failed: %s\n", fixed_error.c_str());
            return 1;
        }
    }
    // Deps: wired by the CLI in parallel; when absent report deps=pending (do not
    // fail), once present require a clean report for the selected mod.
    run_deps_check(state);
    std::string deps_token = "deps=pending";
    if (state.deps_result.is_object()) {
        if (!state.deps_result.value("ok", false)) {
            std::fprintf(stderr, "self-test: deps reported issues for %s (`rmtool deps %s --json`)\n", state.mods[chosen].c_str(),
                         state.mods[chosen].c_str());
            return 1;
        }
        deps_token = "deps=ok";
    } else if (cli_command_missing(state.deps_error)) {
        std::fprintf(stderr, "self-test: note: `rmtool deps` is not wired in this CLI yet; reporting deps=pending\n");
    } else {
        std::fprintf(stderr, "self-test: deps failed: %s\n", cli_error_summary(state.deps_error).c_str());
        return 1;
    }
    // Release review: `rmtool release --report-only --json` (wired by the CLI in
    // parallel).  When the command is not in this CLI yet report release=pending
    // and do not fail; once available require ok=true, exit 0 and all five check
    // sections for the selected (hello-f1) example.
    run_release_review(state);
    std::string release_token = "release=pending";
    if (state.release_result.is_object()) {
        const json& checks = state.release_result.contains("checks") && state.release_result["checks"].is_object()
                                 ? state.release_result["checks"]
                                 : json::object();
        bool checks_present = true;
        for (const char* key : {"check", "audit", "inspect", "locale", "deps"}) {
            if (!checks.contains(key) || !checks[key].is_object()) {
                checks_present = false;
                break;
            }
        }
        const bool release_ok = state.release_result.value("ok", false);
        if (!release_ok || !checks_present || state.release_exit_code != 0) {
            std::fprintf(stderr, "self-test: release review failed for %s (ok=%s, checks=%s, rc=%d)\n", state.mods[chosen].c_str(),
                         release_ok ? "true" : "false", checks_present ? "present" : "missing", state.release_exit_code);
            if (state.release_result.contains("errors") && state.release_result["errors"].is_array()) {
                for (const auto& item : state.release_result["errors"]) {
                    if (item.is_string()) std::fprintf(stderr, "  %s\n", item.get<std::string>().c_str());
                }
            }
            return 1;
        }
        // Copy summary is pure formatting from the report; keep it buildable.
        const std::string summary = release_summary(state);
        if (summary.find("Release review:") == std::string::npos || summary.find("ready: yes") == std::string::npos ||
            summary.find("manual checklist:") == std::string::npos) {
            std::fprintf(stderr, "self-test: release summary formatting failed\n");
            return 1;
        }
        release_token = "release=ok";
    } else if (state.release_available) {
        // The command ran but did not produce a usable JSON report.
        std::fprintf(stderr, "self-test: release review failed: %s\n", cli_error_summary(state.release_error).c_str());
        return 1;
    } else {
        // run_release_review() only marks the command unavailable when the CLI
        // itself rejected `release` (argparse "invalid choice" etc.); don't fail.
        std::fprintf(stderr, "self-test: note: `rmtool release` is not wired in this CLI yet; reporting release=pending\n");
    }
    // M4 distribution + author CI: pure command/target/quoting helpers, the
    // merged-stream JSON parser, and live `ci init --dry-run` against a fixture
    // under .work/workbench-selftest.  index/install dispatch is exercised only
    // through fatal-error paths (nonexistent dir/index, missing signing key)
    // and client-side signature guards, so no index.json, signature,
    // runtime_mods target or workflow is written by the self-test.
    const std::string ci_token = "ci=ok";
    const std::string sign_token = "sign=ok";
    {
        const std::string cwd = current_cwd();
        const fs::path cwd_path = fs::u8path(cwd);
        const fs::path default_out = (cwd_path / "rmtool-out").lexically_normal();
        const std::string default_out_text = default_out.u8string();

        // ---- target derivation: pack_out parent -> index.json -> install dest/target ----
        if (resolve_pack_output_dir("", cwd) != default_out_text ||
            resolve_pack_output_dir("rmtool-out/hello-f1.rmod", cwd) != default_out_text ||
            resolve_pack_output_dir("dist/hello-f1-1.0.0.rmod", cwd) != (cwd_path / "dist").lexically_normal().u8string() ||
            resolve_pack_output_dir((cwd_path / "abs-out" / "hello-f1.rmod").u8string(), cwd) !=
                (cwd_path / "abs-out").lexically_normal().u8string() ||
            resolve_pack_output_dir("hello-f1.rmod", cwd) != cwd_path.lexically_normal().u8string() ||
            derived_index_path(default_out_text) != (default_out / "index.json").lexically_normal().u8string() ||
            resolve_install_index("", default_out_text, cwd) != derived_index_path(default_out_text) ||
            resolve_install_index("custom/index.json", default_out_text, cwd) != (cwd_path / "custom" / "index.json").lexically_normal().u8string() ||
            resolve_install_index((cwd_path / "abs-index.json").u8string(), default_out_text, cwd) !=
                (cwd_path / "abs-index.json").lexically_normal().u8string() ||
            !install_dest_dir("", cwd).empty() ||
            install_dest_dir("game-root", cwd) != (cwd_path / "game-root" / "runtime_mods").lexically_normal().u8string() ||
            install_dest_dir((cwd_path / "games" / "root").u8string(), cwd) !=
                (cwd_path / "games" / "root" / "runtime_mods").lexically_normal().u8string()) {
            std::fprintf(stderr, "self-test: distribution path derivation mismatch\n");
            return 1;
        }
        {
            const std::string dest = install_dest_dir("game-root", cwd);
            if (dest.empty() || install_target_dir(dest, "hello-f1") != (fs::u8path(dest) / "hello-f1").lexically_normal().u8string() ||
                !install_target_dir("", "hello-f1").empty() || !install_target_dir(dest, "").empty()) {
                std::fprintf(stderr, "self-test: install target derivation mismatch\n");
                return 1;
            }
        }
        // ---- signing path derivation, auto-derive rules and client-side guards ----
        {
            const std::string index_abs = (cwd_path / "dist" / "index.json").lexically_normal().u8string();
            const std::string sig_abs = (cwd_path / "dist" / "index.json.sig").lexically_normal().u8string();
            const std::string custom_sig = (cwd_path / "custom-sigs" / "manual.sig").lexically_normal().u8string();
            const std::string abs_sig = (cwd_path / "abs" / "manual.sig").lexically_normal().u8string();
            if (derived_signature_path(index_abs) != sig_abs ||
                derived_index_sig_path(default_out_text) != (default_out / "index.json.sig").lexically_normal().u8string() ||
                derived_index_sig_path((cwd_path / "dist").u8string()) != sig_abs ||
                derived_signature_path((cwd_path / "x" / "custom.json").u8string()) != (cwd_path / "x" / "custom.json.sig").lexically_normal().u8string() ||
                !derived_signature_path("").empty() || !derived_signature_path("   ").empty()) {
                std::fprintf(stderr, "self-test: index signature path derivation mismatch\n");
                return 1;
            }
            // Empty field: auto-derive an existing sibling <index>.sig only when
            // Pack public key is set (the CLI rejects --index-sig without --pub);
            // an explicit field wins and resolves relative to cwd.
            if (!resolve_install_sig("", index_abs, "", false, cwd).empty() ||
                !resolve_install_sig("", index_abs, "", true, cwd).empty() ||
                !resolve_install_sig("", index_abs, "/keys/pub.pem", false, cwd).empty() ||
                resolve_install_sig("", index_abs, "/keys/pub.pem", true, cwd) != sig_abs ||
                resolve_install_sig("", "", "/keys/pub.pem", true, cwd) != "" ||
                resolve_install_sig("custom-sigs/manual.sig", index_abs, "/keys/pub.pem", true, cwd) != custom_sig ||
                resolve_install_sig("  custom-sigs/manual.sig  ", index_abs, "", false, cwd) != custom_sig ||
                resolve_install_sig((cwd_path / "abs" / "manual.sig").u8string(), index_abs, "/keys/pub.pem", false, cwd) != abs_sig) {
                std::fprintf(stderr, "self-test: install index signature resolution mismatch\n");
                return 1;
            }
            // Client-side guards mirror the CLI fatals before spawning anything.
            if (!index_sign_options_error("", "").empty() || !index_sign_options_error("keys/ed25519.key", "").empty() ||
                !index_sign_options_error("keys/ed25519.key", "dist/index.json.sig").empty() ||
                !index_sign_options_error("  keys/ed25519.key ", " dist/index.json.sig ").empty() ||
                index_sign_options_error("", "dist/index.json.sig").find("--sig-out requires --sign-key") == std::string::npos ||
                index_sign_options_error("   ", "dist/index.json.sig").find("--sig-out requires --sign-key") == std::string::npos ||
                index_sign_options_error("keys/ed25519.key", "  ").find("--sig-out requires --sign-key") != std::string::npos) {
                std::fprintf(stderr, "self-test: index --sig-out/--sign-key validation mismatch\n");
                return 1;
            }
            if (!install_sig_validation_error("", "").empty() || !install_sig_validation_error("", "/keys/pub.pem").empty() ||
                !install_sig_validation_error("/dist/index.json.sig", "/keys/pub.pem").empty() ||
                install_sig_validation_error("/dist/index.json.sig", "").find("--index-sig requires --pub") == std::string::npos ||
                install_sig_validation_error("/dist/index.json.sig", "   ").find("--index-sig requires --pub") == std::string::npos) {
                std::fprintf(stderr, "self-test: install --index-sig/--pub validation mismatch\n");
                return 1;
            }
            // Index signature prefill/clear rules (signed build -> Install field;
            // never overwrite user input; unsigned rebuild clears our own prefill).
            {
                std::string field;
                std::string prefill;
                apply_index_signature_prefill(field, prefill, "/dist/index.json.sig");
                const bool first = field == "/dist/index.json.sig" && prefill == "/dist/index.json.sig";
                apply_index_signature_prefill(field, prefill, "/dist/other.sig");  // still our prefill -> follow new path
                const bool second = field == "/dist/other.sig" && prefill == "/dist/other.sig";
                apply_index_signature_prefill(field, prefill, "");  // unsigned rebuild clears our prefill
                const bool third = field.empty() && prefill.empty();
                std::string user_field = "/user/typed.sig";
                std::string user_prefill;
                apply_index_signature_prefill(user_field, user_prefill, "/dist/index.json.sig");  // user input wins
                apply_index_signature_prefill(user_field, user_prefill, "");  // unsigned rebuild keeps user input
                const bool fourth = user_field == "/user/typed.sig" && user_prefill.empty();
                std::string cleared;
                std::string old_prefill = "/dist/index.json.sig";
                apply_index_signature_prefill(cleared, old_prefill, "");  // user cleared the field; unsigned
                const bool fifth = cleared.empty() && old_prefill.empty();
                std::string typed_after_prefill = "/user/typed.sig";
                std::string old_prefill2 = "/dist/index.json.sig";
                apply_index_signature_prefill(typed_after_prefill, old_prefill2, "/dist/new.sig");  // user input wins
                const bool sixth = typed_after_prefill == "/user/typed.sig" && old_prefill2.empty();
                if (!first || !second || !third || !fourth || !fifth || !sixth) {
                    std::fprintf(stderr, "self-test: index signature prefill rules mismatch\n");
                    return 1;
                }
            }
        }
        // ---- mod id parsing (release report > [mod] id in mod.ini > bare id > dir name) ----
        if (manifest_mod_id("[mod]\nid = hello-f1\nname = Hello\n", "fallback") != "hello-f1" ||
            manifest_mod_id("[mod] # section\nname = X\nid = my-mod # trailing\n", "fallback") != "my-mod" ||
            manifest_mod_id("[other]\nid = wrong\n[mod]\nid = right\n", "fallback") != "right" ||
            manifest_mod_id("id = top\n", "fallback") != "top" ||
            manifest_mod_id("[other]\nid = wrong\n", "fallback") != "fallback" ||
            manifest_mod_id("[mod]\nname = no id\n", "fallback") != "fallback") {
            std::fprintf(stderr, "self-test: manifest mod id parsing mismatch\n");
            return 1;
        }
        {
            AppState id_probe;
            id_probe.selected = 0;
            id_probe.mods = {"dir-name"};
            id_probe.manifest_text = "[mod]\nid = probe-mod\nname = Probe\n";
            if (current_mod_id(id_probe) != "probe-mod") {
                std::fprintf(stderr, "self-test: current_mod_id (manifest) mismatch: got '%s'\n", current_mod_id(id_probe).c_str());
                return 1;
            }
            id_probe.manifest_text = "[mod]\nname = No Id\n";
            if (current_mod_id(id_probe) != "dir-name") {
                std::fprintf(stderr, "self-test: current_mod_id (dir fallback) mismatch: got '%s'\n", current_mod_id(id_probe).c_str());
                return 1;
            }
            id_probe.release_result = {{"mod", {{"id", "report-id"}}}};
            id_probe.release_mod = id_probe.mods[0];
            if (current_mod_id(id_probe) != "report-id") {
                std::fprintf(stderr, "self-test: current_mod_id (release report) mismatch: got '%s'\n", current_mod_id(id_probe).c_str());
                return 1;
            }
        }

        // ---- command construction: index / install / ci init argv and display quoting ----
        using Args = std::vector<std::string>;
        if (build_index_args("/out dir/rmtool-out", "/relink dir", "/keys/my pub.pem", true) !=
                Args{"index", "/out dir/rmtool-out", "--relink", "/relink dir", "--pub", "/keys/my pub.pem", "--force", "--json"} ||
            // --sign-key / --sig-out are emitted (in that order, before --pub)
            // only when non-empty; both omitted with empty args (defaults above).
            build_index_args("/out dir/rmtool-out", "/relink dir", "/keys/my pub.pem", true, "/keys/my key.pem", "/sigs/my sig.sig") !=
                Args{"index", "/out dir/rmtool-out", "--relink", "/relink dir", "--sign-key", "/keys/my key.pem", "--sig-out",
                     "/sigs/my sig.sig", "--pub", "/keys/my pub.pem", "--force", "--json"} ||
            build_index_args("/out", "/relink", "", false, "/keys/key.pem", "") !=
                Args{"index", "/out", "--relink", "/relink", "--sign-key", "/keys/key.pem", "--json"} ||
            build_index_args("/out", "/relink", "/keys/pub.pem", false, "", "/sigs/manual.sig") !=
                Args{"index", "/out", "--relink", "/relink", "--sig-out", "/sigs/manual.sig", "--pub", "/keys/pub.pem", "--json"} ||
            build_index_args("/out", "", "", false, "/keys/key.pem", "/sigs/manual.sig") !=
                Args{"index", "/out", "--sign-key", "/keys/key.pem", "--sig-out", "/sigs/manual.sig", "--json"} ||
            build_index_args("/out", "/relink", "", false) != Args{"index", "/out", "--relink", "/relink", "--json"} ||
            build_index_args("/out", "", "", false) != Args{"index", "/out", "--json"} ||
            build_install_args("/out dir/index.json", "hello-f1", "/relink dir", "/game/runtime_mods", "/keys/pub.pem", true, true) !=
                Args{"install", "/out dir/index.json", "hello-f1", "--relink", "/relink dir", "--dest", "/game/runtime_mods", "--pub",
                     "/keys/pub.pem", "--force", "--dry-run", "--json"} ||
            // --index-sig is emitted only when non-empty, after --dest and
            // before --pub; --force/--dry-run order is unchanged.
            build_install_args("/out dir/index.json", "hello-f1", "/relink dir", "/game/runtime_mods", "/keys/pub.pem", true, true,
                               "/out dir/index.json.sig") !=
                Args{"install", "/out dir/index.json", "hello-f1", "--relink", "/relink dir", "--dest", "/game/runtime_mods",
                     "--index-sig", "/out dir/index.json.sig", "--pub", "/keys/pub.pem", "--force", "--dry-run", "--json"} ||
            build_install_args("/out/index.json", "id", "", "/dest", "", false, false, "/sigs/manual.sig") !=
                Args{"install", "/out/index.json", "id", "--dest", "/dest", "--index-sig", "/sigs/manual.sig", "--json"} ||
            build_install_args("/out/index.json", "id", "", "/dest", "/keys/pub.pem", false, true, "/sigs/manual.sig") !=
                Args{"install", "/out/index.json", "id", "--dest", "/dest", "--index-sig", "/sigs/manual.sig", "--pub", "/keys/pub.pem",
                     "--dry-run", "--json"} ||
            build_install_args("/out/index.json", "id", "", "/dest", "", false, false, "") !=
                Args{"install", "/out/index.json", "id", "--dest", "/dest", "--json"} ||
            build_install_args("/out/index.json", "id", "", "/dest", "", false, false) !=
                Args{"install", "/out/index.json", "id", "--dest", "/dest", "--json"} ||
            build_ci_args("/repo dir", "master", false, true) !=
                Args{"ci", "init", "/repo dir", "--relink-ref", "master", "--dry-run", "--json"} ||
            build_ci_args("/repo", " v1.2.3 ", true, false) != Args{"ci", "init", "/repo", "--relink-ref", "v1.2.3", "--force", "--json"} ||
            build_ci_args("/repo", "", false, true) != Args{"ci", "init", "/repo", "--dry-run", "--json"} ||
            build_ci_args("/repo", "master", false, true, {"--mod-path", ".", "--out", "/selftest/ci.yml"}) !=
                Args{"ci", "init", "/repo", "--mod-path", ".", "--out", "/selftest/ci.yml", "--relink-ref", "master", "--dry-run", "--json"}) {
            std::fprintf(stderr, "self-test: distribution/ci command construction mismatch\n");
            return 1;
        }
        {
            // Display quoting round-trips through the command splitter (spaces,
            // Windows backslashes, and a value with both quotes and backslashes).
            const Args raw = {"install", "/out dir/index.json", "hello-f1", "--dest", "C:\\game root\\runtime_mods", "--pub",
                              "C:\\it's a key.pem", "--json"};
            const std::string display =
                "install \"/out dir/index.json\" hello-f1 --dest 'C:\\game root\\runtime_mods' --pub \"C:\\\\it's a key.pem\" --json";
            Args roundtrip;
            if (format_command_line(raw) != display || !split_command_line(display, roundtrip) || roundtrip != raw) {
                std::fprintf(stderr, "self-test: distribution command display quoting mismatch: %s\n", format_command_line(raw).c_str());
                return 1;
            }
        }

        // ---- merged-stream JSON parser (fatal `--json` prints JSON + stderr error) ----
        {
            json parsed;
            if (!parse_cli_json("{\"ok\": true, \"command\": \"index\"}", parsed) || !json_bool(parsed, "ok", false) ||
                parse_cli_json("", parsed) || parse_cli_json("no json here", parsed)) {
                std::fprintf(stderr, "self-test: CLI JSON parser basic cases failed\n");
                return 1;
            }
            const std::string error_first =
                "rmtool: error: output already exists: /x/index.json (pass --force to overwrite)\n"
                "{\n  \"ok\": false,\n  \"command\": \"index\",\n"
                "  \"errors\": [\"output already exists: /x/index.json (pass --force to overwrite)\"]\n}\n";
            if (!parse_cli_json(error_first, parsed) || json_bool(parsed, "ok", true) || json_string(parsed, "command") != "index" ||
                cli_json_error(parsed, error_first, "fallback").find("output already exists") == std::string::npos) {
                std::fprintf(stderr, "self-test: CLI JSON parser (error line before JSON) failed\n");
                return 1;
            }
            const std::string json_first = "{\"ok\": false, \"errors\": [\"bad \\\"thing\\\"\"]}\nrmtool: error: bad\n";
            if (!parse_cli_json(json_first, parsed) || json_bool(parsed, "ok", true) ||
                cli_json_error(parsed, json_first, "fallback") != "bad \"thing\"") {
                std::fprintf(stderr, "self-test: CLI JSON parser (JSON before error line) failed\n");
                return 1;
            }
            const std::string braces_in_string = "rmtool: error: warn\n{\"ok\": true, \"workflow\": \"echo } { ok\"}\n";
            if (!parse_cli_json(braces_in_string, parsed) || json_string(parsed, "workflow") != "echo } { ok" ||
                cli_json_error(json::object(), "rmtool: error: plain failure\n", "fallback") != "rmtool: error: plain failure") {
                std::fprintf(stderr, "self-test: CLI JSON parser (braces in string / fallback error) failed\n");
                return 1;
            }
        }

        // ---- signature display from index/install JSON payloads + crypto hint ----
        {
            json index_sig = json::object();
            index_sig["path"] = "/dist/index.json.sig";
            index_sig["alg"] = "ed25519";
            index_sig["signed"] = true;
            json signed_index = json::object();
            signed_index["command"] = "index";
            signed_index["ok"] = true;
            signed_index["out"] = "/dist/index.json";
            signed_index["count"] = 2;
            signed_index["skipped"] = 1;
            signed_index["signature"] = index_sig;
            json unsigned_index = json::object();
            unsigned_index["command"] = "index";
            unsigned_index["ok"] = true;
            unsigned_index["out"] = "/dist/index.json";
            unsigned_index["count"] = 0;
            unsigned_index["skipped"] = 0;
            unsigned_index["signature"] = nullptr;
            const std::string signed_index_line = index_ok_log_line(signed_index);
            if (index_signature_display(signed_index) != "/dist/index.json.sig (ed25519, signed)" ||
                signed_index_line !=
                    "index OK: count=2, skipped=1, out=/dist/index.json, signature: /dist/index.json.sig (ed25519, signed)" ||
                index_signature_display(unsigned_index) != "none" ||
                index_ok_log_line(unsigned_index) != "index OK: count=0, skipped=0, out=/dist/index.json, signature: none" ||
                index_signature_display(json::object()) != "none") {
                std::fprintf(stderr, "self-test: index signature display mismatch: %s\n", signed_index_line.c_str());
                return 1;
            }
            auto with_signature = [](const json& signature) {
                json payload = json::object();
                payload["signature"] = signature;
                return payload;
            };
            json default_alg_sig = json::object();
            default_alg_sig["path"] = "/x.sig";
            json empty_alg_sig = json::object();
            empty_alg_sig["path"] = "/x.sig";
            empty_alg_sig["alg"] = "";
            json no_path_sig = json::object();
            no_path_sig["signed"] = true;
            if (index_signature_display(with_signature(nullptr)) != "none" ||
                index_signature_display(with_signature(default_alg_sig)) != "/x.sig (ed25519, signed)" ||
                index_signature_display(with_signature(empty_alg_sig)) != "/x.sig (ed25519, signed)" ||
                index_signature_display(with_signature(no_path_sig)) != "? (ed25519, signed)") {
                std::fprintf(stderr, "self-test: index signature display fallbacks mismatch\n");
                return 1;
            }

            json install_sig = json::object();
            install_sig["path"] = "/dist/index.json.sig";
            install_sig["alg"] = "ed25519";
            install_sig["verified"] = true;
            json signed_install = json::object();
            signed_install["ok"] = true;
            signed_install["mode"] = "dry-run";
            signed_install["target"] = "/game/runtime_mods/hello-f1";
            signed_install["verified"] = true;
            signed_install["installed"] = false;
            signed_install["already_exists"] = false;
            signed_install["index_signature"] = install_sig;
            const std::string dry_line = install_result_log_line(signed_install, "hello-f1", "/game/runtime_mods/hello-f1", true);
            if (install_index_signature_display(signed_install) != "/dist/index.json.sig (ed25519, verified)" ||
                dry_line != "install dry-run OK: hello-f1 -> /game/runtime_mods/hello-f1 [mode=dry-run, verified=true, "
                            "index_signature: /dist/index.json.sig (ed25519, verified)]") {
                std::fprintf(stderr, "self-test: install index_signature dry-run display mismatch: %s\n", dry_line.c_str());
                return 1;
            }
            json failed_check = json::object();
            failed_check["ok"] = false;
            json unsigned_install = json::object();
            unsigned_install["ok"] = true;
            unsigned_install["mode"] = "install";
            unsigned_install["target"] = "/game/runtime_mods/hello-f1";
            unsigned_install["verified"] = true;
            unsigned_install["installed"] = true;
            unsigned_install["already_exists"] = true;
            unsigned_install["check"] = failed_check;
            unsigned_install["index_signature"] = nullptr;
            const std::string install_line = install_result_log_line(unsigned_install, "hello-f1", "/game/runtime_mods/hello-f1", false);
            if (install_index_signature_display(unsigned_install) != "none" ||
                install_line != "install OK: hello-f1 -> /game/runtime_mods/hello-f1 [mode=install, verified=true, "
                                "index_signature: none, installed=true, check=failed, already_exists=true]" ||
                install_index_signature_display(json::object()) != "none") {
                std::fprintf(stderr, "self-test: install index_signature install display mismatch: %s\n", install_line.c_str());
                return 1;
            }

            // CLI error payloads for missing signing key / missing cryptography
            // surface their message in cli_json_error (and a crypto hint is added
            // only when the CLI text lacks the pip install command).
            const std::string missing_key_output =
                "rmtool: error: signing key not found: /keys/missing.key\n"
                "{\"ok\": false, \"command\": \"index\", \"signature\": null, \"errors\": [\"signing key not found: /keys/missing.key\"]}\n";
            const std::string crypto_output =
                "rmtool: error: Ed25519 index signatures need the Python 'cryptography' package: python -m pip install cryptography\n"
                "{\"ok\": false, \"command\": \"install\", \"index_signature\": null, \"errors\": [\"Ed25519 index signatures need the Python "
                "'cryptography' package: python -m pip install cryptography\"]}\n";
            json key_payload;
            json crypto_payload;
            if (!parse_cli_json(missing_key_output, key_payload) ||
                cli_json_error(key_payload, missing_key_output, "fallback") != "signing key not found: /keys/missing.key" ||
                index_signature_display(key_payload) != "none" || !ed25519_crypto_hint("signing key not found: /keys/missing.key").empty() ||
                !parse_cli_json(crypto_output, crypto_payload) ||
                cli_json_error(crypto_payload, crypto_output, "fallback").find("python -m pip install cryptography") == std::string::npos ||
                install_index_signature_display(crypto_payload) != "none" ||
                !ed25519_crypto_hint(cli_json_error(crypto_payload, crypto_output, "fallback")).empty() ||
                ed25519_crypto_hint("Ed25519 signing needs the Python 'cryptography' package").find("pip install cryptography") ==
                    std::string::npos) {
                std::fprintf(stderr, "self-test: signing error payload / crypto hint mismatch\n");
                return 1;
            }
        }

        // ---- dispatch validation paths that must not spawn a subprocess ----
        {
            AppState probe;
            probe.mods = {(selftest_dir / "probe-mod").u8string()};
            probe.selected = 0;
            probe.game_dir.clear();
            if (run_release_install(probe, true) || probe.release_install_ok || probe.status != "game dir not set" ||
                probe.release_install_log.find("set the Game root in the Run tab first") == std::string::npos ||
                !probe.release_install_target.empty()) {
                std::fprintf(stderr, "self-test: install missing Game root validation failed (status '%s')\n", probe.status.c_str());
                return 1;
            }
            // `--index-sig` (explicit field) without a Pack public key is
            // rejected client-side before any CLI spawn, even without Game root.
            AppState sig_probe;
            sig_probe.mods = {(selftest_dir / "probe-mod").u8string()};
            sig_probe.selected = 0;
            sig_probe.manifest_text = "[mod]\nid = probe-mod\nname = Probe\n";
            sig_probe.release_install_sig = (selftest_dir / "probe-index.json.sig").u8string();
            sig_probe.pack_pub.clear();
            sig_probe.game_dir.clear();
            if (run_release_install(sig_probe, true) || sig_probe.release_install_ok ||
                sig_probe.status != "index signature requires --pub" ||
                sig_probe.release_install_log.find("install failed: --index-sig requires --pub") != 0 ||
                !sig_probe.release_install_output.empty() || !sig_probe.release_install_target.empty() ||
                fs::exists(selftest_dir / "probe-index.json.sig", ec)) {
                std::fprintf(stderr, "self-test: install --index-sig without --pub guard failed (status '%s', log '%s')\n",
                             sig_probe.status.c_str(), sig_probe.release_install_log.c_str());
                return 1;
            }
            // `--sig-out` without `--sign-key` is rejected client-side before
            // spawning `rmtool index` and creates nothing.
            AppState index_opt_probe;
            index_opt_probe.pack_out = (selftest_dir / "signing-opt-out" / "hello-f1.rmod").u8string();
            index_opt_probe.release_index_sig_out = (selftest_dir / "signing-opt-out" / "orphan.sig").u8string();
            if (run_release_index(index_opt_probe) || !index_opt_probe.release_index_ran || index_opt_probe.release_index_ok ||
                index_opt_probe.status != "index options invalid" ||
                index_opt_probe.release_index_log.find("index failed: --sig-out requires --sign-key") != 0 ||
                !index_opt_probe.release_index_output.empty() || fs::exists(selftest_dir / "signing-opt-out", ec)) {
                std::fprintf(stderr, "self-test: index --sig-out without --sign-key guard failed (status '%s', log '%s')\n",
                             index_opt_probe.status.c_str(), index_opt_probe.release_index_log.c_str());
                return 1;
            }
            AppState ci_probe;
            ci_probe.bridge = state.bridge;
            ci_probe.release_ci_repo.clear();
            if (run_author_ci(ci_probe, true) || ci_probe.release_ci_error != "repo path required" || ci_probe.status != "ci repo required" ||
                !ci_probe.release_ci_workflow.empty() || ci_probe.release_ci_written) {
                std::fprintf(stderr, "self-test: author CI empty-repo validation failed (status '%s', error '%s')\n", ci_probe.status.c_str(),
                             ci_probe.release_ci_error.c_str());
                return 1;
            }
            // Repo path present but missing: CLI fatal JSON (rc 2) must surface as a
            // shown error; nothing is written.
            AppState ci_missing;
            ci_missing.bridge = state.bridge;
            ci_missing.release_ci_repo = (selftest_dir / "no-such-ci-repo").u8string();
            json ci_err_payload;
            const bool ci_err_ok = !run_author_ci(ci_missing, true) && ci_missing.release_ci_workflow.empty() &&
                                   ci_missing.release_ci_error.find("mod directory not found") != std::string::npos &&
                                   ci_missing.release_ci_log.find("ci preview failed") == 0 && !ci_missing.release_ci_written &&
                                   parse_cli_json(ci_missing.release_ci_output, ci_err_payload) && !json_bool(ci_err_payload, "ok", true) &&
                                   json_string(ci_err_payload, "command") == "ci" &&
                                   !fs::exists(selftest_dir / "no-such-ci-repo", ec);
            if (!ci_err_ok) {
                std::fprintf(stderr, "self-test: author CI missing-repo error path failed (status '%s', error '%s', log '%s')\n",
                             ci_missing.status.c_str(), ci_missing.release_ci_error.c_str(), ci_missing.release_ci_log.c_str());
                return 1;
            }
        }

        // ---- live `ci init --dry-run --json` against a non-git fixture ----
        // Same command contract as Preview workflow plus `--mod-path . --out
        // <selftest>/ci.yml`; the workflow text must be returned and no file
        // may be written.  A bad relink ref then exercises fatal JSON (rc 2,
        // error line + JSON merged) and must still write nothing.
        const fs::path ci_mod = selftest_dir / "ci-mod";
        const fs::path ci_out = selftest_dir / "ci.yml";
        fs::remove_all(ci_mod, ec);
        fs::remove(ci_out, ec);
        fs::create_directories(ci_mod, ec);
        write_text_file(ci_mod / "mod.ini",
                        "[mod]\nid = ci-mod\nname = CI Self-Test\nversion = 1.0.0\nkind = lua\napi = 1\ngame = 1.4.0\nlua = main.lua\n");
        write_text_file(ci_mod / "main.lua", "-- ci self-test fixture\n");
        const Args ci_dry_args = build_ci_args(ci_mod.u8string(), "master", false, true, {"--mod-path", ".", "--out", ci_out.u8string()});
        std::string ci_output;
        int ci_code = -1;
        std::string ci_error;
        if (!rmwb::run_rmtool(state.bridge, ci_dry_args, ci_output, ci_code, ci_error)) {
            std::fprintf(stderr, "self-test: ci dry-run failed to start: %s\n", ci_error.c_str());
            return 1;
        }
        json ci_payload;
        const bool ci_parsed = parse_cli_json(ci_output, ci_payload);
        const std::string ci_workflow = ci_parsed ? json_string(ci_payload, "workflow") : std::string();
        const bool ci_dry_ok =
            ci_parsed && ci_code == 0 && json_bool(ci_payload, "ok", false) && !json_bool(ci_payload, "written", true) &&
            json_string(ci_payload, "mod_path") == "." && json_string(ci_payload, "relink_ref", "master") == "master" &&
            ci_workflow.find("MHGUXX-Relink") != std::string::npos && ci_workflow.find("rmod_check") != std::string::npos &&
            ci_workflow.find("rmod_audit") != std::string::npos && ci_workflow.find("rmod_pack") != std::string::npos &&
            ci_workflow.find("ubuntu-latest") != std::string::npos && ci_workflow.find("windows-latest") != std::string::npos &&
            ci_workflow.find("upload-artifact") != std::string::npos && ci_workflow.find("RELINK_REF: \"master\"") != std::string::npos &&
            !fs::exists(ci_out, ec);
        if (!ci_dry_ok) {
            std::fprintf(stderr, "self-test: ci dry-run failed (rc=%d, parsed=%d, written=%d, output: %s)\n", ci_code, ci_parsed ? 1 : 0,
                         ci_parsed && json_bool(ci_payload, "written", true) ? 1 : 0, clip_output(ci_output, 500).c_str());
            return 1;
        }
        const Args ci_bad_args = build_ci_args(ci_mod.u8string(), "bad ref", false, true, {"--mod-path", ".", "--out", ci_out.u8string()});
        std::string bad_output;
        int bad_code = -1;
        std::string bad_error;
        if (!rmwb::run_rmtool(state.bridge, ci_bad_args, bad_output, bad_code, bad_error)) {
            std::fprintf(stderr, "self-test: ci bad-ref probe failed to start: %s\n", bad_error.c_str());
            return 1;
        }
        json bad_payload;
        const bool bad_parsed = parse_cli_json(bad_output, bad_payload);
        const std::string bad_msg = cli_json_error(bad_payload, bad_output, "missing error");
        if (!bad_parsed || bad_code == 0 || json_bool(bad_payload, "ok", true) || json_bool(bad_payload, "written", true) ||
            bad_msg.find("invalid --relink-ref") == std::string::npos || fs::exists(ci_out, ec)) {
            std::fprintf(stderr, "self-test: ci fatal JSON error path failed (rc=%d, parsed=%d, msg='%s')\n", bad_code, bad_parsed ? 1 : 0,
                         bad_msg.c_str());
            return 1;
        }
        fs::remove_all(ci_mod, ec);
        fs::remove(ci_out, ec);

        // ---- index missing signing key: CLI fatal JSON (exit 2), no index/sig written ----
        {
            const fs::path missing_key_out = selftest_dir / "missing-key-out";
            fs::remove_all(missing_key_out, ec);
            fs::create_directories(missing_key_out, ec);
            AppState index_key_probe;
            index_key_probe.bridge = state.bridge;
            index_key_probe.pack_out = (missing_key_out / "hello-f1.rmod").u8string();
            index_key_probe.release_index_sign_key = (selftest_dir / "no-such-keys" / "ed25519.key").u8string();
            const bool key_ran = run_release_index(index_key_probe);
            json key_err_payload;
            const bool key_parsed = parse_cli_json(index_key_probe.release_index_output, key_err_payload);
            const bool key_ok = !key_ran && index_key_probe.release_index_ran && !index_key_probe.release_index_ok &&
                                index_key_probe.status == "index failed" && key_parsed && !json_bool(key_err_payload, "ok", true) &&
                                json_string(key_err_payload, "command") == "index" && index_signature_display(key_err_payload) == "none" &&
                                index_key_probe.release_index_log.find("index failed (rc=2):") == 0 &&
                                index_key_probe.release_index_log.find("signing key not found") != std::string::npos &&
                                !fs::exists(missing_key_out / "index.json", ec) &&
                                !fs::exists(missing_key_out / "index.json.sig", ec);
            fs::remove_all(missing_key_out, ec);
            if (!key_ok) {
                std::fprintf(stderr, "self-test: index missing signing key fatal path failed (status '%s', log '%s', parsed=%d, output: %s)\n",
                             index_key_probe.status.c_str(), index_key_probe.release_index_log.c_str(), key_parsed ? 1 : 0,
                             clip_output(index_key_probe.release_index_output, 400).c_str());
                return 1;
            }
        }

        // ---- index fatal JSON (nonexistent output dir): exit 2 + merged JSON, no writes ----
        const std::string saved_pack_out = state.pack_out;
        const std::string saved_install_index = state.release_install_index;
        const bool saved_install_force = state.release_install_force;
        const std::string saved_game_dir = state.game_dir;
        const std::string saved_status = state.status;
        const fs::path missing_out = selftest_dir / "missing-dist-out";
        fs::remove_all(missing_out, ec);
        state.pack_out = (missing_out / "hello-f1.rmod").u8string();
        state.release_index_force = false;
        run_release_index(state);
        json idx_payload;
        const bool idx_parsed = parse_cli_json(state.release_index_output, idx_payload);
        const bool idx_path_ok = state.release_index_path.size() >= 10 &&
                                 state.release_index_path.compare(state.release_index_path.size() - 10, 10, "index.json") == 0;
        if (state.release_index_ok || !state.release_index_ran || !idx_parsed || json_bool(idx_payload, "ok", true) ||
            json_string(idx_payload, "command") != "index" || state.release_index_log.find("index failed") != 0 ||
            state.release_index_log.find("directory not found") == std::string::npos || !idx_path_ok || fs::exists(missing_out, ec)) {
            std::fprintf(stderr, "self-test: index fatal-JSON path failed (status '%s', log '%s', parsed=%d, output: %s)\n",
                         state.status.c_str(), state.release_index_log.c_str(), idx_parsed ? 1 : 0,
                         clip_output(state.release_index_output, 400).c_str());
            state.pack_out = saved_pack_out;
            state.status = saved_status;
            return 1;
        }
        state.pack_out = saved_pack_out;
        state.status = saved_status;

        // ---- install fatal JSON (missing index): exit 2 + merged JSON, no dest/target ----
        const fs::path dist_game = selftest_dir / "dist-game";
        fs::remove_all(dist_game, ec);
        const std::string probe_mod_id = current_mod_id(state);
        const std::string expect_dest = install_dest_dir(dist_game.u8string(), cwd);
        const std::string expect_target = install_target_dir(expect_dest, probe_mod_id);
        state.game_dir = dist_game.u8string();
        state.release_install_force = false;
        state.release_install_index = (selftest_dir / "missing-index.json").u8string();
        run_release_install(state, true);
        json ins_payload;
        const bool ins_parsed = parse_cli_json(state.release_install_output, ins_payload);
        if (state.release_install_ok || !state.release_install_ran || !state.release_install_dry_run || !ins_parsed ||
            json_bool(ins_payload, "ok", true) || json_string(ins_payload, "command") != "install" ||
            state.release_install_log.find("install dry-run failed") != 0 ||
            state.release_install_log.find("index not found") == std::string::npos || probe_mod_id.empty() ||
            state.release_install_target != expect_target || fs::exists(dist_game / "runtime_mods", ec)) {
            std::fprintf(stderr, "self-test: install fatal-JSON path failed (status '%s', log '%s', parsed=%d, target '%s')\n",
                         state.status.c_str(), state.release_install_log.c_str(), ins_parsed ? 1 : 0,
                         state.release_install_target.c_str());
            state.game_dir = saved_game_dir;
            state.release_install_index = saved_install_index;
            state.release_install_force = saved_install_force;
            state.status = saved_status;
            fs::remove_all(dist_game, ec);
            return 1;
        }
        state.game_dir = saved_game_dir;
        state.release_install_index = saved_install_index;
        state.release_install_force = saved_install_force;
        state.status = saved_status;
        fs::remove_all(dist_game, ec);
    }
    const std::string id = state.audit_result[0].value("id", fs::u8path(state.mods[chosen]).filename().u8string());
    const std::string risk = state.audit_result[0].value("risk", "?");
    // Keygen + signed pack/verify through the Workbench bridge into .work (never /tmp).
    state.pack_keygen_dir = (selftest_dir / "keys").u8string();
    run_keygen(state);
    if (state.status != "keygen OK" || !fs::is_regular_file(selftest_dir / "keys" / "ed25519.key", ec) ||
        !fs::is_regular_file(selftest_dir / "keys" / "ed25519.pub", ec)) {
        std::fprintf(stderr, "self-test: keygen failed: %s\n", state.status.c_str());
        return 1;
    }
    const fs::path out = selftest_dir / (id + ".rmod");
    state.pack_out = out.u8string();
    run_pack(state, false);
    if (state.status != "pack OK" || !fs::is_regular_file(out, ec) || state.pack_output.find("signed=ed25519") == std::string::npos) {
        std::fprintf(stderr, "self-test: signed pack failed: %s\n", state.status.c_str());
        return 1;
    }
    run_pack(state, true);
    if (state.status != "verify OK") {
        std::fprintf(stderr, "self-test: signed verify failed: %s\n", state.status.c_str());
        return 1;
    }
    fs::remove(out, ec);
    fs::remove_all(selftest_dir / "keys", ec);
    // Install check into a fake game root under .work (cleaned up below).
    const fs::path fake_game = selftest_dir / "game";
    fs::create_directories(fake_game, ec);
    state.game_dir = fake_game.u8string();
    state.overwrite_installed = true;
    install_mod(state);
    if (state.status != "installed to runtime_mods" ||
        !fs::is_regular_file(fake_game / "runtime_mods" / fs::u8path(state.mods[chosen]).filename() / "mod.ini", ec)) {
        std::fprintf(stderr, "self-test: install failed: %s\n", state.status.c_str());
        return 1;
    }
    fs::remove_all(fake_game, ec);
    state.game_dir.clear();
    // Detached launch + stdout/stderr redirect check using the current Python interpreter.
    const fs::path launch_log = selftest_dir / "launch.log";
    fs::create_directories(launch_log.parent_path(), ec);
    std::string launch_error;
    if (!rmwb::launch_detached(rmwb::default_python(), {"-c", "print('workbench-launch-ok')"},
                               fs::current_path(ec).u8string(), launch_log.u8string(), launch_error)) {
        std::fprintf(stderr, "self-test: launch failed: %s\n", launch_error.c_str());
        return 1;
    }
    bool launched = false;
    for (int attempt = 0; attempt < 40 && !launched; ++attempt) {
        std::string tail = rmwb::read_file_tail(launch_log.u8string(), 4096);
        if (tail.find("workbench-launch-ok") != std::string::npos) launched = true;
#ifdef _WIN32
        Sleep(50);
#else
        usleep(50000);
#endif
    }
    fs::remove(launch_log, ec);
    if (!launched) {
        std::fprintf(stderr, "self-test: detached launch produced no log output\n");
        return 1;
    }
    // Content builder check: generate an item mod under .work and validate output (then clean up).
    state.builder_type = "item";
    state.builder_mod_id = "builder-item";
    state.builder_native_id = "5301";
    state.builder_name = "Builder Item";
    state.builder_description = "self-test item";
    state.builder_dest = (selftest_dir / "builder").u8string();
    state.builder_content_key.clear();
    state.builder_icon_type = "20";
    state.builder_rarity = "2";
    state.builder_sell_price = "3";
    state.builder_max_carry = "10";
    run_content_builder(state);
    if (state.status != "content builder OK" || !fs::is_regular_file(selftest_dir / "builder" / "builder-item" / "main.lua", ec) ||
        !fs::is_regular_file(selftest_dir / "builder" / "builder-item" / "lib" / "mhgu.lua", ec)) {
        std::fprintf(stderr, "self-test: content builder failed: %s\n", state.status.c_str());
        return 1;
    }
    fs::remove_all(selftest_dir / "builder", ec);
    size_t ports_count = 0;
    if (!state.bridge.ports.empty()) {
        run_ports_list(state);
        if (!state.ports_loaded || !state.ports_result.is_object() || !state.ports_result.contains("modules") ||
            !state.ports_result["modules"].is_array()) {
            std::fprintf(stderr, "self-test: ports list failed\n");
            return 1;
        }
        ports_count = state.ports_result["modules"].size();
        // Form defaults filled by run_ports_list(): Menu SDK copies the resolved
        // Build SDK (or <relink>/runtime) and Map-port Source follows the module.
        if (state.ports_menu_sdk != state.ports_build_sdk) {
            std::fprintf(stderr, "self-test: ports menu SDK prefill mismatch: menu='%s' build='%s'\n", state.ports_menu_sdk.c_str(),
                         state.ports_build_sdk.c_str());
            return 1;
        }
        const std::string expected_map_source =
            trim_copy(state.ports_build_module).empty() ? std::string() : "runtime_mods/" + trim_copy(state.ports_build_module);
        if (state.ports_map_source != expected_map_source) {
            std::fprintf(stderr, "self-test: ports map-port Source prefill mismatch: got '%s', expected '%s'\n", state.ports_map_source.c_str(),
                         expected_map_source.c_str());
            return 1;
        }
        run_ports_action(state, "check");
        if (state.status != "ports check OK") {
            std::fprintf(stderr, "self-test: ports check failed: %s\n", state.status.c_str());
            return 1;
        }
        state.ports_hunts_out = (selftest_dir / "hunts.tsv").u8string();
        run_ports_action(state, "render");
        if (state.status != "ports render OK" || !fs::is_regular_file(state.ports_hunts_out, ec)) {
            std::fprintf(stderr, "self-test: ports render failed: %s\n", state.status.c_str());
            return 1;
        }
        fs::remove(state.ports_hunts_out, ec);
        state.ports_command = "list";
        run_ports_custom(state);
        if (state.status != "ports command OK" || state.ports_output.find("anjanath") == std::string::npos) {
            std::fprintf(stderr, "self-test: ports custom command failed: %s\n", state.status.c_str());
            return 1;
        }
        // Validate button path: Build form -> generated command with --dry-run
        // inserted -> run_ports_custom -> `rmtool ports build --dry-run ...`
        // preflight.  Local checkout only; requires a module with recipe.py and
        // an unused --out under .work; the preflight must not create --out.
        {
            const std::string validate_module = trim_copy(state.ports_build_module);
            const bool has_recipe = !validate_module.empty() && !state.bridge.ports.empty() &&
                                    fs::is_regular_file(fs::u8path(state.bridge.ports) / "ports" / validate_module / "recipe.py", ec);
            if (has_recipe) {
                const std::string saved_build_out = state.ports_build_out;
                const std::string saved_status = state.status;
                const fs::path validate_out = selftest_dir / "ports-validate-out";
                fs::remove_all(validate_out, ec);
                state.ports_build_out = validate_out.u8string();
                if (!build_ports_command(state)) {
                    std::fprintf(stderr, "self-test: ports build form failed before live validation\n");
                    return 1;
                }
                const std::string validation = ports_validate_command(state.ports_command);
                if (validation.rfind("build --dry-run ", 0) != 0) {
                    std::fprintf(stderr, "self-test: ports live validation command mismatch: %s\n", validation.c_str());
                    return 1;
                }
                state.ports_command = validation;
                run_ports_custom(state);
                if (state.status != "ports command OK" || state.ports_output.find("dry-run: ports build") == std::string::npos ||
                    state.ports_output.find("validation: OK") == std::string::npos || fs::exists(validate_out, ec)) {
                    std::fprintf(stderr, "self-test: ports live build --dry-run validation failed (status '%s'): %s\n", state.status.c_str(),
                                 clip_output(state.ports_output, 500).c_str());
                    return 1;
                }
                state.ports_build_out = saved_build_out;
                state.status = saved_status;
            }
        }
    }
    fs::remove_all(selftest_dir, ec);
    const std::string ports_suffix = state.bridge.ports.empty()
        ? std::string()
        : (" ports=" + std::to_string(ports_count) + " ports_check=ok ports_render=ok ports_cmd=ok");
    std::printf(
        "workbench self-test OK: mods=%zu selected=%s hooks=%zu events=%zu exports=%zu wasm_imports=%zu lua_api=%zu manifest=%zu content_fields=%zu audit=%s pack=signed install=ok launch=ok builder=ok api_matches=%zu explain=ok locale=ok %s %s %s%s %s\n",
        state.mods.size(),
        relative_label(state, state.mods[chosen]).c_str(),
        state.catalog["hooks"].size(),
        state.catalog["events"].size(),
        state.catalog["exports"].size(),
        state.catalog["wasm_imports"].size(),
        state.catalog["lua_api"].size(),
        state.catalog["manifest"].size(),
        state.catalog["content_fields"].size(),
        risk.c_str(),
        state.api_result["matches"].size(),
        deps_token.c_str(),
        release_token.c_str(),
        ci_token.c_str(),
        ports_suffix.c_str(),
        sign_token.c_str());
    return 0;
}

// --------------------------------------------------------------------------- UI helpers

const char* item_text(const json& item, std::string& storage) {
    if (item.is_string()) return item.get_ref<const std::string&>().c_str();
    if (item.is_object()) {
        storage.clear();
        if (item.contains("name")) storage = item["name"].get<std::string>();
        if (item.contains("declaration")) storage += "  -  " + item["declaration"].get<std::string>();
        if (item.contains("section") && item.contains("key")) {
            storage = "[" + item["section"].get<std::string>() + "] " + item["key"].get<std::string>();
            if (item.contains("sample")) storage += " = " + item["sample"].get<std::string>();
            if (item.value("required", false)) storage += "   (required)";
        }
        return storage.c_str();
    }
    return "?";
}

void draw_catalog_items(AppState& state) {
    if (!run_catalog(state, false)) {
        ImGui::TextWrapped("%s", tr("Catalog unavailable. Set the Relink path and press Reload.", "目录不可用；请填写 Relink 路径并点击“重新加载”。"));
        return;
    }
    ImGui::SetNextItemWidth(240);
    ImGui::InputTextWithHint("##catalog-search", tr("search names/fields...", "搜索名称/字段..."), &state.catalog_search);
    ImGui::SameLine();
    ImGui::SetNextItemWidth(150);
    ImGui::Combo("##catalog-section", &state.catalog_section, kCatalogSections, IM_ARRAYSIZE(kCatalogSections));
    ImGui::SameLine();
    if (ImGui::Button(tr("Refresh catalog", "刷新目录"))) run_catalog(state, true);
    ImGui::SameLine();
    ImGui::TextDisabled(tr("hooks %zu | events %zu | exports %zu | imports %zu | lua %zu", "hooks %zu | events %zu | exports %zu | imports %zu | lua %zu"),
                        state.catalog["hooks"].size(), state.catalog["events"].size(), state.catalog["exports"].size(),
                        state.catalog["wasm_imports"].size(), state.catalog["lua_api"].size());

    const std::string needle = lower(state.catalog_search);
    const bool all = state.catalog_section == 0;
    const std::string section = all ? "" : kCatalogSections[state.catalog_section];
    int shown = 0;
    ImGui::BeginChild("catalog-scroll", ImVec2(0, -126), true);
    for (int i = 1; i < IM_ARRAYSIZE(kCatalogSections); ++i) {
        const std::string name = kCatalogSections[i];
        if (!all && name != section) continue;
        if (!state.catalog.contains(name) || !state.catalog[name].is_array()) continue;
        if (!all) ImGui::SeparatorText(name.c_str());
        for (const auto& item : state.catalog[name]) {
            std::string storage;
            const std::string text = item_text(item, storage);
            if (!needle.empty() && lower(text).find(needle) == std::string::npos) continue;
            if (shown < 600) {
                ImGui::PushID(shown);
                if (ImGui::Selectable(text.c_str(), state.catalog_selected == text)) {
                    state.catalog_selected = text;
                    state.catalog_selected_section = name;
                    state.api_ran = false;
                    state.api_result = json();
                    state.api_error.clear();
                    if (ImGui::GetIO().KeyCtrl) ImGui::SetClipboardText(text.c_str());
                }
                ImGui::PopID();
            }
            ++shown;
        }
    }
    if (shown == 0) ImGui::TextDisabled("%s", tr("No matching catalog entries.", "没有匹配的目录条目。"));
    else if (shown > 600) ImGui::TextDisabled(tr("... %d more (narrow the search/filter)", "... 还有 %d 条（请缩小搜索/过滤范围）"), shown - 600);
    ImGui::EndChild();

    ImGui::Separator();
    if (state.catalog_selected.empty()) {
        ImGui::TextDisabled("%s", tr("Select a catalog entry to copy it or its pasteable snippet, then press Search docs to locate its documentation.",
                                     "选择一条目录条目后可复制条目或可粘贴片段；点“检索文档”在 RM API 文档/SDK/示例中查找说明。"));
        return;
    }
    ImGui::TextWrapped("%s", state.catalog_selected.c_str());
    if (ImGui::SmallButton(tr("Copy", "复制"))) {
        ImGui::SetClipboardText(state.catalog_selected.c_str());
        append_log(state, "[catalog] copied raw entry: " + clip_output(state.catalog_selected, 160));
    }
    if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", tr("Copy the raw catalog entry", "复制原始目录条目"));
    ImGui::SameLine();
    if (ImGui::SmallButton(tr("Copy snippet", "复制片段"))) {
        const std::string snippet = catalog_snippet(state.catalog_selected_section, state.catalog_selected);
        ImGui::SetClipboardText(snippet.c_str());
        std::string flat = snippet;
        std::replace(flat.begin(), flat.end(), '\n', ' ');
        append_log(state, "[catalog] copied snippet [" + (state.catalog_selected_section.empty() ? std::string("raw") : state.catalog_selected_section) +
                               "]: " + clip_output(flat, 200));
        state.status = "snippet copied";
    }
    if (ImGui::IsItemHovered()) {
        ImGui::SetTooltip("%s",
                          tr("Copy a pasteable snippet for the selected catalog section: hooks/events -> rm.hook/rm.event template; "
                             "lua_api -> TODO comment (or raw entry if it starts with rm.); wasm_imports -> declaration; manifest -> sample; "
                             "exports/content_fields -> raw entry",
                             "按所选分节复制可粘贴片段：hooks/events 生成 rm.hook/rm.event 模板；lua_api 生成 TODO 注释（rm.* 开头则原样）；"
                             "wasm_imports 复制声明；manifest 复制样例；exports/content_fields 原样复制"));
    }
    ImGui::SameLine();
    if (ImGui::SmallButton(tr("Insert snippet", "插入片段"))) {
        insert_catalog_snippet(state);
    }
    if (ImGui::IsItemHovered()) {
        ImGui::SetTooltip("%s",
                          tr("Append the same snippet plus a comment header (-- for .lua, // for .c/.h/.hpp/.rs) to the current editable code file, "
                             "otherwise to the first .lua in this mod (loaded first); marks it unsaved (Save in Files tab). Unsaved edits to non-code "
                             "files are never discarded.",
                             "把与“复制片段”相同的片段加上注释头（.lua 用 --，.c/.h/.hpp/.rs 用 //）追加到当前可编辑代码文件；否则追加到本模组第一个 .lua（先加载）；"
                             "标记为未保存（到“源码”页保存）。不会丢弃非代码文件的未保存修改。"));
    }
    ImGui::SameLine();
    if (ImGui::SmallButton(tr("Search docs", "检索文档"))) {
        // Use the leading identifier/name for documentation lookup (declarations/samples contain extra text).
        std::string query = state.catalog_selected;
        auto cut = query.find_first_of(" =(\t");
        if (cut != std::string::npos && cut > 0) query.erase(cut);
        run_api_search(state, query);
    }
    ImGui::SameLine();
    if (ImGui::SmallButton(tr("Clear", "清除"))) {
        state.catalog_selected.clear();
        state.catalog_selected_section.clear();
        state.api_ran = false;
        state.api_result = json();
        state.api_error.clear();
    }
    if (state.api_ran) {
        ImGui::BeginChild("catalog-docs", ImVec2(0, 0), false);
        if (!state.api_error.empty()) {
            ImGui::TextColored(ImVec4(1.0f, 0.5f, 0.45f, 1.0f), "%s", state.api_error.c_str());
        } else if (state.api_result.contains("matches") && state.api_result["matches"].is_array()) {
            for (const auto& match : state.api_result["matches"]) {
                if (!match.is_object()) continue;
                ImGui::BulletText("%s:%lld  %s", match.value("file", "").c_str(), match.value("line", 0LL), match.value("text", "").c_str());
            }
        }
        ImGui::EndChild();
    }
}

// Compact framed section header for a Ports form: collapsible title on the left
// and Fill/Validate/Run buttons right-aligned on the same row, so Build + Menu +
// Map-port fit at 1360x860 while staying usable when collapsed.  Returns true
// when the form is expanded (the body is drawn by the caller; NoTreePushOnOpen
// means no TreePop is needed).  AllowOverlap lets the buttons take clicks over
// the header.
bool begin_ports_form(const char* id, const char* title, const char* fill_label, const char* validate_label, const char* run_label,
                      const char* fill_tip, const char* validate_tip, const char* run_tip, bool& fill_pressed, bool& validate_pressed,
                      bool& run_pressed) {
    ImGui::PushID(id);
    const ImGuiTreeNodeFlags flags = ImGuiTreeNodeFlags_DefaultOpen | ImGuiTreeNodeFlags_Framed | ImGuiTreeNodeFlags_AllowOverlap |
                                     ImGuiTreeNodeFlags_NoAutoOpenOnLog | ImGuiTreeNodeFlags_NoTreePushOnOpen;
    const bool open = ImGui::TreeNodeEx("##header", flags, "%s", title);
    const ImGuiStyle& style = ImGui::GetStyle();
    const float fill_width = ImGui::CalcTextSize(fill_label).x + style.FramePadding.x * 2.0f;
    const float validate_width = ImGui::CalcTextSize(validate_label).x + style.FramePadding.x * 2.0f;
    const float run_width = ImGui::CalcTextSize(run_label).x + style.FramePadding.x * 2.0f;
    const float total = fill_width + validate_width + run_width + style.ItemSpacing.x * 2.0f;
    ImGui::SameLine();
    const float avail = ImGui::GetContentRegionAvail().x;
    if (avail > total) ImGui::SetCursorPosX(ImGui::GetCursorPosX() + (avail - total));
    fill_pressed = ImGui::Button(fill_label);
    if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", fill_tip);
    ImGui::SameLine();
    validate_pressed = ImGui::Button(validate_label);
    if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", validate_tip);
    ImGui::SameLine();
    run_pressed = ImGui::Button(run_label);
    if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", run_tip);
    ImGui::PopID();
    return open;
}

void draw_ports_tab(AppState& state) {
    ImGui::SetNextItemWidth(400);
    ImGui::InputTextWithHint("##ports-path", tr("MHGUXX-Monster-Ports checkout", "MHGUXX-Monster-Ports 检出路径"), &state.bridge.ports);
    ImGui::SameLine();
    if (ImGui::Button("...##pick-ports")) pick_folder(state, DialogTarget::Ports);
    ImGui::SameLine();
    if (ImGui::Button(tr("Load ports (registry list --json)", "加载移植列表 (registry list --json)"))) run_ports_list(state);
    ImGui::SameLine();
    ImGui::TextDisabled("%s", tr("delegates to Monster-Ports via rmtool --ports", "通过 rmtool --ports 委托 Monster-Ports"));

    ImGui::SetNextItemWidth(300);
    ImGui::InputTextWithHint("##ports-mods", tr("runtime_mods for check --mods (optional)", "check --mods 的 runtime_mods（可选）"), &state.ports_mods);
    ImGui::SameLine();
    if (ImGui::Button(tr("Check registry", "检查 registry"))) run_ports_action(state, "check");
    ImGui::SameLine();
    ImGui::SetNextItemWidth(260);
    ImGui::InputTextWithHint("##ports-out", tr("hunts.tsv output path", "hunts.tsv 输出路径"), &state.ports_hunts_out);
    ImGui::SameLine();
    if (ImGui::Button(tr("Render hunts.tsv", "生成 hunts.tsv"))) run_ports_action(state, "render");

    bool fill_build = false;
    bool validate_build = false;
    bool run_build = false;
    const bool build_open = begin_ports_form(
        "build", tr("Build port (form)", "构建移植（表单）"), tr("Fill build command", "生成构建命令"), tr("Validate", "预检"),
        tr("Run build", "运行构建"),
        tr("Fill `build <module> [--root ... --sdk ... --cc ... --ndk ... --out ...]` into the custom command box below without running it (only non-empty fields are appended)",
           "根据表单生成 `build <module> [--root ... --sdk ... --cc ... --ndk ... --out ...]` 并填入下方自定义命令框，不执行（仅追加非空字段）"),
        tr("Generate the build command, insert --dry-run and run `rmtool ports build --dry-run ...` (preflight only: validates module/recipe, --out and provided --sdk/--root/--ndk; never runs build_port.py or creates output)",
           "生成构建命令并插入 --dry-run，通过 `rmtool ports build --dry-run ...` 预检（只校验模块/recipe、--out 及已填写的 --sdk/--root/--ndk；不运行 build_port.py、不创建输出）"),
        tr("Fill the command and execute it via rmtool ports build (Monster-Ports tools/build_port.py); needs local assets/toolchain",
           "生成命令并通过 rmtool ports build 执行（Monster-Ports tools/build_port.py）；需要本地资源与工具链"),
        fill_build, validate_build, run_build);
    if (build_open) {
        // Optional pick list from the loaded registry (module can always be typed).
        std::vector<std::string> module_names;
        std::vector<std::string> module_labels;
        if (state.ports_result.is_object() && state.ports_result.contains("modules") && state.ports_result["modules"].is_array()) {
            for (const auto& row : state.ports_result["modules"]) {
                if (!row.is_object()) continue;
                const std::string name = row.value("module", "");
                if (name.empty()) continue;
                module_names.push_back(name);
                std::error_code ec;
                const bool buildable = state.bridge.ports.empty() ||
                                       fs::is_regular_file(fs::u8path(state.bridge.ports) / "ports" / name / "recipe.py", ec);
                module_labels.push_back(buildable ? name : name + tr(" (no recipe)", "（无 recipe.py）"));
            }
        }
        if (ImGui::BeginTable("ports-build-form", 4, ImGuiTableFlags_SizingStretchProp)) {
            ImGui::TableSetupColumn("##build-label-1", ImGuiTableColumnFlags_WidthFixed, 86.0f);
            ImGui::TableSetupColumn("##build-input-1", ImGuiTableColumnFlags_WidthStretch, 1.0f);
            ImGui::TableSetupColumn("##build-label-2", ImGuiTableColumnFlags_WidthFixed, 86.0f);
            ImGui::TableSetupColumn("##build-input-2", ImGuiTableColumnFlags_WidthStretch, 1.0f);
            auto label_cell = [&](const char* text) {
                ImGui::TableNextColumn();
                ImGui::AlignTextToFramePadding();
                ImGui::TextUnformatted(text);
            };
            ImGui::TableNextRow();
            label_cell(tr("Module", "模块"));
            ImGui::TableNextColumn();
            ImGui::SetNextItemWidth(module_names.empty() ? -1.0f : 150.0f);
            ImGui::InputTextWithHint("##ports-build-module", tr("e.g. pink-rathian", "如 pink-rathian"), &state.ports_build_module);
            if (ImGui::IsItemHovered()) {
                ImGui::SetTooltip("%s", tr("Module directory under Monster-Ports ports/<module>/; build_port.py only accepts modules that have a recipe.py",
                                           "Monster-Ports ports/<module>/ 下的模块目录名；build_port.py 只接受带 recipe.py 的模块"));
            }
            if (!module_names.empty()) {
                int pick_index = -1;
                for (size_t i = 0; i < module_names.size(); ++i) {
                    if (module_names[i] == trim_copy(state.ports_build_module)) {
                        pick_index = static_cast<int>(i);
                        break;
                    }
                }
                std::vector<const char*> items;
                items.reserve(module_labels.size());
                for (const std::string& label : module_labels) items.push_back(label.c_str());
                ImGui::SameLine();
                ImGui::SetNextItemWidth(150.0f);
                if (ImGui::Combo("##ports-build-module-pick", &pick_index, items.data(), static_cast<int>(items.size()))) {
                    if (pick_index >= 0 && pick_index < static_cast<int>(module_names.size())) {
                        const std::string previous_source = trim_copy(state.ports_build_module).empty()
                                                                ? std::string()
                                                                : "runtime_mods/" + trim_copy(state.ports_build_module);
                        state.ports_build_module = module_names[static_cast<size_t>(pick_index)];
                        // Keep the Map-port Source prefill in sync while it still points at the old default.
                        if (trim_copy(state.ports_map_source).empty() || trim_copy(state.ports_map_source) == previous_source) {
                            state.ports_map_source = "runtime_mods/" + state.ports_build_module;
                        }
                    }
                }
                if (ImGui::IsItemHovered()) {
                    ImGui::SetTooltip("%s", tr("Pick a registry module; entries marked (no recipe) have no ports/<module>/recipe.py and cannot be built by build_port.py",
                                               "从登记列表选择模块；标注（无 recipe.py）的仅登记模块没有 ports/<module>/recipe.py，无法由 build_port.py 构建"));
                }
            }
            label_cell(tr("Root", "资源根"));
            ImGui::TableNextColumn();
            ImGui::SetNextItemWidth(-1.0f);
            ImGui::InputTextWithHint("##ports-build-root", tr("--root: parent of 04_assets", "--root：04_assets 的父目录"), &state.ports_build_root);

            ImGui::TableNextRow();
            label_cell("SDK");
            ImGui::TableNextColumn();
            ImGui::SetNextItemWidth(-1.0f);
            ImGui::InputTextWithHint("##ports-build-sdk", tr("--sdk: Relink runtime dir with mod_native.h", "--sdk：含 mod_native.h 的 Relink runtime 目录"), &state.ports_build_sdk);
            label_cell(tr("CC", "编译器"));
            ImGui::TableNextColumn();
            ImGui::SetNextItemWidth(-1.0f);
            ImGui::InputTextWithHint("##ports-build-cc", tr("--cc: MinGW-w64 x86_64 GCC path or command", "--cc：MinGW-w64 x86_64 GCC 路径或命令"), &state.ports_build_cc);

            ImGui::TableNextRow();
            label_cell("NDK");
            ImGui::TableNextColumn();
            ImGui::SetNextItemWidth(-1.0f);
            ImGui::InputTextWithHint("##ports-build-ndk", tr("--ndk: Android NDK root (r27c recommended)", "--ndk：Android NDK 根目录（建议 r27c）"), &state.ports_build_ndk);
            label_cell(tr("Out", "输出"));
            ImGui::TableNextColumn();
            ImGui::SetNextItemWidth(-1.0f);
            ImGui::InputTextWithHint("##ports-build-out", tr("--out: new output directory", "--out：新的输出目录"), &state.ports_build_out);
            ImGui::EndTable();
        }
    }
    if (fill_build) {
        if (build_ports_command(state)) {
            state.status = "build command filled";
            append_log(state, "[ports build] command ready (review/edit, then Run build): " + state.ports_command);
        }
    }
    if (validate_build) {
        if (build_ports_command(state)) run_ports_form_validate(state, "build");
    }
    if (run_build) {
        if (build_ports_command(state)) run_ports_custom(state);
    }

    bool fill_menu = false;
    bool validate_menu = false;
    bool run_menu = false;
    const bool menu_open = begin_ports_form(
        "menu", tr("Menu (form)", "菜单（表单）"), tr("Fill menu command", "生成菜单命令"), tr("Validate", "预检"),
        tr("Run menu", "运行菜单"),
        tr("Fill `menu --sdk ... --cc ... --ndk ... --out ... [--zip ... --notes ...]` into the custom command box below without running it; * fields are required; --zip and --notes must be paired",
           "根据表单生成 `menu --sdk ... --cc ... --ndk ... --out ... [--zip ... --notes ...]` 并填入下方自定义命令框，不执行；* 为必填；--zip 与 --notes 必须同时填写"),
        tr("Generate the menu command, insert --dry-run and run `rmtool ports menu --dry-run ...` (preflight only: required fields, --zip/--notes pairing and file checks, new --out/--zip; never runs build_menu.py or creates output)",
           "生成菜单命令并插入 --dry-run，通过 `rmtool ports menu --dry-run ...` 预检（只校验必填项、--zip/--notes 成对与文件、--out/--zip 为新路径；不运行 build_menu.py、不创建输出）"),
        tr("Fill and run via rmtool ports menu (Monster-Ports tools/build_menu.py); needs local 04_assets, MinGW-w64 and the Android NDK; Out and Zip must be new paths",
           "生成命令并通过 rmtool ports menu 执行（Monster-Ports tools/build_menu.py）；需要本地 04_assets、MinGW-w64 与 Android NDK；Out 与 Zip 必须是新路径"),
        fill_menu, validate_menu, run_menu);
    if (menu_open) {
        auto label_cell = [&](const char* text) {
            ImGui::TableNextColumn();
            ImGui::AlignTextToFramePadding();
            ImGui::TextUnformatted(text);
        };
        auto input_cell = [&](const char* id, const char* hint, std::string* value) {
            ImGui::TableNextColumn();
            ImGui::SetNextItemWidth(-1.0f);
            ImGui::InputTextWithHint(id, hint, value);
        };
        if (ImGui::BeginTable("ports-menu-form", 6, ImGuiTableFlags_SizingStretchProp)) {
            const char* label_names[] = {"##menu-label-0", "##menu-label-1", "##menu-label-2"};
            const char* input_names[] = {"##menu-input-0", "##menu-input-1", "##menu-input-2"};
            for (int pair = 0; pair < 3; ++pair) {
                ImGui::TableSetupColumn(label_names[pair], ImGuiTableColumnFlags_WidthFixed, 62.0f);
                ImGui::TableSetupColumn(input_names[pair], ImGuiTableColumnFlags_WidthStretch, 1.0f);
            }
            ImGui::TableNextRow();
            label_cell("SDK *");
            input_cell("##ports-menu-sdk", tr("--sdk: runtime (mod_native.h)", "--sdk：runtime（mod_native.h）"), &state.ports_menu_sdk);
            label_cell("CC *");
            input_cell("##ports-menu-cc", tr("--cc: MinGW-w64 GCC path/cmd", "--cc：MinGW-w64 GCC 路径/命令"), &state.ports_menu_cc);
            label_cell("NDK *");
            input_cell("##ports-menu-ndk", tr("--ndk: Android NDK root (r27c)", "--ndk：Android NDK 根目录"), &state.ports_menu_ndk);
            ImGui::TableNextRow();
            label_cell(tr("Out *", "输出 *"));
            input_cell("##ports-menu-out", tr("--out: new output dir", "--out：新的输出目录"), &state.ports_menu_out);
            label_cell("Zip");
            input_cell("##ports-menu-zip", tr("--zip: new Recomp .zip", "--zip：新的 Recomp .zip"), &state.ports_menu_zip);
            label_cell(tr("Notes", "说明"));
            input_cell("##ports-menu-notes", tr("--notes: .txt/.md notes", "--notes：.txt/.md 安装说明"), &state.ports_menu_notes);
            ImGui::EndTable();
        }
    }
    if (fill_menu) {
        if (build_menu_command(state)) {
            state.status = "menu command filled";
            append_log(state, "[ports menu] command ready (review/edit, then Run menu): " + state.ports_command);
        }
    }
    if (validate_menu) {
        if (build_menu_command(state)) run_ports_form_validate(state, "menu");
    }
    if (run_menu) {
        if (build_menu_command(state)) run_ports_custom(state);
    }

    bool fill_map = false;
    bool validate_map = false;
    bool run_map = false;
    const bool map_open = begin_ports_form(
        "map-port", tr("Map-port (form)", "地图移植（表单）"), tr("Fill map-port command", "生成地图移植命令"), tr("Validate", "预检"),
        tr("Run map-port", "运行地图移植"),
        tr("Fill `map-port --source ... --template ... --quest ... --species ... --map ... --out ...` into the custom command box below without running it; all six * fields are required (Quest/Species/Map integers)",
           "根据表单生成 `map-port --source ... --template ... --quest ... --species ... --map ... --out ...` 并填入下方自定义命令框，不执行；六项 * 均必填（Quest/Species/Map 为整数）"),
        tr("Generate the map-port command, insert --dry-run and run `rmtool ports map-port --dry-run ...` (preflight only: source structure + quest/species, local template, numeric ranges, new --out; never runs map_port.py or creates output)",
           "生成地图移植命令并插入 --dry-run，通过 `rmtool ports map-port --dry-run ...` 预检（只校验源模块结构与任务/物种、本地模板、数值范围、--out 为新目录；不运行 map_port.py、不创建输出）"),
        tr("Fill and run via rmtool ports map-port (Monster-Ports tools/map_port.py); needs the source module, template qNNNNNNN.arc and game data; never enable the old and new module together",
           "生成命令并通过 rmtool ports map-port 执行（Monster-Ports tools/map_port.py）；需要源模块、模板 qNNNNNNN.arc 与游戏数据；不要同时启用新旧模块"),
        fill_map, validate_map, run_map);
    if (map_open) {
        auto label_cell = [&](const char* text) {
            ImGui::TableNextColumn();
            ImGui::AlignTextToFramePadding();
            ImGui::TextUnformatted(text);
        };
        auto input_cell = [&](const char* id, const char* hint, std::string* value) {
            ImGui::TableNextColumn();
            ImGui::SetNextItemWidth(-1.0f);
            ImGui::InputTextWithHint(id, hint, value);
        };
        if (ImGui::BeginTable("ports-map-row1", 4, ImGuiTableFlags_SizingStretchProp)) {
            ImGui::TableSetupColumn("##map-label-source", ImGuiTableColumnFlags_WidthFixed, 98.0f);
            ImGui::TableSetupColumn("##map-input-source", ImGuiTableColumnFlags_WidthStretch, 1.0f);
            ImGui::TableSetupColumn("##map-label-template", ImGuiTableColumnFlags_WidthFixed, 98.0f);
            ImGui::TableSetupColumn("##map-input-template", ImGuiTableColumnFlags_WidthStretch, 1.0f);
            ImGui::TableNextRow();
            label_cell(tr("Source *", "源 *"));
            input_cell("##ports-map-source", tr("--source: e.g. runtime_mods/pink-rathian", "--source：如 runtime_mods/pink-rathian"), &state.ports_map_source);
            label_cell(tr("Template *", "模板 *"));
            input_cell("##ports-map-template", tr("--template: nativeNX/loc/arc/quest/q0011210.arc", "--template：nativeNX/loc/arc/quest/q0011210.arc"),
                       &state.ports_map_template);
            ImGui::EndTable();
        }
        if (ImGui::BeginTable("ports-map-row2", 8, ImGuiTableFlags_SizingStretchProp)) {
            const char* label_names[] = {"##map2-label-0", "##map2-label-1", "##map2-label-2", "##map2-label-3"};
            const char* input_names[] = {"##map2-input-0", "##map2-input-1", "##map2-input-2", "##map2-input-3"};
            for (int pair = 0; pair < 4; ++pair) {
                ImGui::TableSetupColumn(label_names[pair], ImGuiTableColumnFlags_WidthFixed, 84.0f);
                ImGui::TableSetupColumn(input_names[pair], ImGuiTableColumnFlags_WidthStretch, 1.0f);
            }
            ImGui::TableNextRow();
            label_cell(tr("Quest *", "任务 *"));
            input_cell("##ports-map-quest", tr("--quest: 12000257", "--quest：12000257"), &state.ports_map_quest);
            label_cell(tr("Species *", "物种 *"));
            input_cell("##ports-map-species", tr("--species: 257", "--species：257"), &state.ports_map_species);
            label_cell(tr("Map *", "地图 *"));
            input_cell("##ports-map-map", tr("--map: e.g. 23", "--map：如 23"), &state.ports_map_map);
            label_cell(tr("Out *", "输出 *"));
            input_cell("##ports-map-out", tr("--out: new folder", "--out：新的输出目录"), &state.ports_map_out);
            ImGui::EndTable();
        }
    }
    if (fill_map) {
        if (build_map_port_command(state)) {
            state.status = "map-port command filled";
            append_log(state, "[ports map-port] command ready (review/edit, then Run map-port): " + state.ports_command);
        }
    }
    if (validate_map) {
        if (build_map_port_command(state)) run_ports_form_validate(state, "map-port");
    }
    if (run_map) {
        if (build_map_port_command(state)) run_ports_custom(state);
    }

    ImGui::SetNextItemWidth(620);
    ImGui::InputTextWithHint("##ports-cmd", tr("custom ports command: build pink-rathian --root ... --sdk ... --cc ... --ndk ... --out ... | menu ... | map-port ...",
                                               "自定义移植命令：build pink-rathian --root ... --sdk ... --cc ... --ndk ... --out ... | menu ... | map-port ..."),
                             &state.ports_command);
    ImGui::SameLine();
    if (ImGui::Button(tr("Run command", "执行命令"))) run_ports_custom(state);
    ImGui::SameLine();
    ImGui::TextDisabled("%s", tr("args pass through as typed (relative paths resolve from Monster-Ports root)", "参数原样透传（相对路径相对 Monster-Ports 根目录）"));
    if (!state.ports_output.empty()) {
        ImGui::BeginChild("ports-output", ImVec2(0, 96), true);
        ImGui::TextUnformatted(state.ports_output.c_str());
        ImGui::EndChild();
    }
    ImGui::Separator();
    if (!state.ports_loaded) {
        ImGui::TextDisabled("%s", tr("Set the MHGUXX-Monster-Ports checkout path and press Load to list registry modules (and populate the module pick list). Use the forms above or the custom command to build.",
                                     "填写 MHGUXX-Monster-Ports 检出路径后点击“加载移植列表”显示登记模块（并填充模块下拉列表）；构建请用上方表单或自定义命令。"));
        return;
    }
    if (!state.ports_result.is_object() || !state.ports_result.contains("modules") || !state.ports_result["modules"].is_array()) {
        ImGui::TextColored(ImVec4(1.0f, 0.5f, 0.45f, 1.0f), "%s", tr("ports list returned no modules (see log).", "移植列表没有模块（见日志）。"));
        return;
    }
    const auto& modules = state.ports_result["modules"];
    if (ImGui::BeginTable("ports-table", 8, ImGuiTableFlags_Borders | ImGuiTableFlags_RowBg | ImGuiTableFlags_ScrollY | ImGuiTableFlags_Resizable)) {
        ImGui::TableSetupScrollFreeze(0, 1);
        ImGui::TableSetupColumn(tr("Module", "模块"));
        ImGui::TableSetupColumn(tr("State", "状态"));
        ImGui::TableSetupColumn(tr("Maintainer", "维护者"));
        ImGui::TableSetupColumn(tr("Species", "物种"));
        ImGui::TableSetupColumn(tr("Quest", "任务"));
        ImGui::TableSetupColumn(tr("Era", "时代"));
        ImGui::TableSetupColumn(tr("Map", "地图"));
        ImGui::TableSetupColumn(tr("Reward", "报酬"));
        ImGui::TableHeadersRow();
        for (const auto& row : modules) {
            if (!row.is_object()) continue;
            ImGui::TableNextRow();
            auto cell = [&](const char* key) {
                ImGui::TableNextColumn();
                const auto& value = row.contains(key) ? row[key] : json();
                if (value.is_string()) ImGui::TextUnformatted(value.get_ref<const std::string&>().c_str());
                else if (value.is_number_integer()) ImGui::Text("%lld", value.get<long long>());
                else ImGui::TextDisabled("-");
            };
            cell("module");
            cell("state");
            cell("maintainer");
            cell("species");
            cell("quest_id");
            cell("era");
            cell("map");
            cell("rem");
        }
        ImGui::EndTable();
    }
    ImGui::TextDisabled("%s", tr("Build / Menu / Map-port forms fill, validate (--dry-run preflight) or run the custom command; flags match tools/{build_port,build_menu,map_port}.py; registry check/render stay read-only.",
                                 "构建 / 菜单 / 地图移植表单生成、预检（--dry-run 校验，不执行不写输出）或运行自定义命令；参数与 tools/{build_port,build_menu,map_port}.py 一致；registry 检查与 hunts.tsv 生成为只读。"));
}



void draw_files_tab(AppState& state) {
    if (state.selected < 0) {
        ImGui::TextWrapped("%s", tr("Select a mod first.", "请先在左侧选择一个模组。"));
        return;
    }
    ImGui::SetNextItemWidth(380);
    ImGui::InputTextWithHint("##editor-exe", tr("External editor executable (empty = OS default app)", "外部编辑器可执行文件（留空=系统默认程序）"), &state.editor);
    ImGui::SameLine();
    if (ImGui::Button("...##pick-editor")) pick_file_target(state, DialogTarget::Editor, state.editor);
    ImGui::SameLine();
    if (ImGui::Button(tr("Open in editor", "用编辑器打开"))) {
        if (!state.selected_file.empty()) open_editor(state, fs::u8path(state.mods[state.selected]) / fs::u8path(state.selected_file));
    }
    ImGui::SameLine();
    if (ImGui::Button(tr("Refresh files", "刷新文件"))) scan_mod_files(state);
    ImGui::SameLine();
    if (ImGui::Button(tr("Open folder", "打开目录"))) open_path(state, fs::u8path(state.mods[state.selected]), "mod folder");
    ImGui::TextDisabled("%s", tr("built-in editor: edit/save text files (explicit Save only); external editor optional (--editor / RM_WORKBENCH_EDITOR)",
                                 "内置编辑器：可编辑/保存文本文件（仅点击保存才写文件）；外部编辑器可选（--editor / RM_WORKBENCH_EDITOR）"));
    ImGui::Separator();
    ImGui::BeginChild("files-list", ImVec2(240, 0), true);
    if (state.mod_files.empty()) ImGui::TextDisabled("%s", tr("no source/data files", "未找到源码/数据文件"));
    for (const std::string& file : state.mod_files) {
        if (ImGui::Selectable(file.c_str(), state.selected_file == file)) {
            if (state.file_modified) append_log(state, "[files] unsaved edits to " + state.selected_file + " discarded");
            state.selected_file = file;
            load_file_preview(state);
        }
    }
    ImGui::EndChild();
    ImGui::SameLine();
    ImGui::BeginChild("files-preview", ImVec2(0, 0), true);
    if (state.selected_file.empty()) {
        ImGui::TextDisabled("%s", tr("Select a file on the left.", "请在左侧选择文件。"));
    } else {
        ImGui::TextDisabled("%s%s", (fs::u8path(state.mods[state.selected]) / fs::u8path(state.selected_file)).u8string().c_str(),
                            state.file_modified ? tr("  [modified]", "  [已修改]") : "");
        ImGui::SameLine();
        if (state.file_editable) {
            if (ImGui::SmallButton(tr("Save file", "保存文件"))) save_file(state);
            ImGui::SameLine();
            if (ImGui::SmallButton(tr("Reload file", "重新读取"))) load_file_preview(state);
            ImGui::SameLine();
        }
        ImGui::TextDisabled("%s", state.file_editable ? tr("editable; Ctrl+S saves this file while this tab is active",
                                                           "可编辑；本页激活时 Ctrl+S 保存此文件")
                                                      : tr("read-only/binary or >96KB", "只读/二进制或超过 96KB"));
        ImGui::Separator();
        if (state.file_editable) {
            if (ImGui::InputTextMultiline("##file-edit", &state.file_edit,
                                          ImVec2(-1.0f, std::max(80.0f, ImGui::GetContentRegionAvail().y)), 0)) {
                state.file_modified = true;
            }
        } else {
            ImGui::TextUnformatted(state.file_preview.c_str());
        }
    }
    ImGui::EndChild();
}



void draw_manifest_tab(AppState& state) {
    if (state.selected < 0) {
        ImGui::TextWrapped("%s", tr("Select a mod in the left panel. Set the Workspace path above to a runtime_mods folder, a mod directory, or an examples directory.", "请在左侧选择模组；上方 Workspace 可填 runtime_mods、单个模组目录或 examples 目录。"));
        return;
    }
    ImGui::TextDisabled("%s", state.mods[state.selected].c_str());
    ImGui::SameLine();
    if (ImGui::Button(tr("Save mod.ini", "保存 mod.ini"))) save_manifest(state);
    ImGui::SameLine();
    if (ImGui::Button(tr("Reload file", "重新读取"))) load_manifest(state);
    ImGui::SameLine();
    if (ImGui::Button(tr("Open folder", "打开目录"))) open_path(state, fs::u8path(state.mods[state.selected]), "mod folder");
    ImGui::SameLine();
    ImGui::TextDisabled("%s", tr("edit mod.ini; Save writes file | F5 reload | Ctrl+S save | Ctrl+Enter check | Ctrl+Shift+Enter inspect | Ctrl+Shift+A audit",
                                 "编辑 mod.ini；保存才写文件 | F5 重载 | Ctrl+S 保存（源码页保存当前文件） | Ctrl+T 主题 | Ctrl+Enter 检查 | Ctrl+Shift+Enter 体检 | Ctrl+Shift+A 审计"));
    ImGui::Separator();
    const ImVec2 avail = ImGui::GetContentRegionAvail();
    ImGui::InputTextMultiline("##manifest", &state.manifest_text, ImVec2(-1.0f, std::max(120.0f, avail.y - 8.0f)));
}

void draw_check_tab(AppState& state) {
    if (state.selected < 0) {
        ImGui::TextWrapped("%s", tr("Select a mod first.", "请先选择一个模组。"));
        return;
    }
    if (ImGui::Button(tr("Run check (rmod_check.py)", "运行检查 (rmod_check.py)"))) run_check(state);
    ImGui::SameLine();
    ImGui::TextDisabled("%s", tr("per-target errors/warnings; exit code preserved", "按目标列出错误/警告；保留退出码"));
    ImGui::Separator();
    if (!state.check_ran) {
        ImGui::TextDisabled("%s", tr("Press Run check to validate manifest, API names, dependencies and files.", "点击“运行检查”校验清单、API 名称、依赖与文件。"));
        return;
    }
    if (!state.check_result.is_object()) {
        ImGui::TextColored(ImVec4(1.0f, 0.45f, 0.45f, 1.0f), "%s", tr("check failed to run; see log.", "检查运行失败，见日志。"));
        return;
    }
    const bool ok = state.check_result.value("ok", false);
    ImGui::TextColored(ok ? ImVec4(0.45f, 0.9f, 0.5f, 1.0f) : ImVec4(1.0f, 0.5f, 0.45f, 1.0f),
                       ok ? "check OK" : "check reported errors");
    ImGui::SameLine();
    ImGui::TextDisabled("returncode=%d", state.check_result.value("returncode", 0));
    ImGui::Separator();
    ImGui::BeginChild("check-scroll", ImVec2(0, 0), false);
    if (state.check_result.contains("results") && state.check_result["results"].is_array()) {
        for (const auto& entry : state.check_result["results"]) {
            if (!entry.is_object()) continue;
            ImGui::Text("Target: %s", entry.value("target", "").c_str());
            if (entry.contains("errors") && entry["errors"].is_array()) {
                for (const auto& err : entry["errors"]) ImGui::BulletText("error: %s", err.get<std::string>().c_str());
            }
            if (entry.contains("warnings") && entry["warnings"].is_array()) {
                for (const auto& warn : entry["warnings"]) ImGui::BulletText("warning: %s", warn.get<std::string>().c_str());
            }
            if (entry.contains("hints") && !entry["hints"].empty()) {
                ImGui::SeparatorText(tr("Suggested fixes", "修复建议"));
                for (const auto& hint : entry["hints"]) {
                    ImGui::TextWrapped("[%s] %s", hint.value("id", "").c_str(),
                                       hint.value(g_cjk ? "fix" : "fix_en", "").c_str());
                }
            }
        }
    }
    if (state.check_result.contains("stdout") && !state.check_result["stdout"].get<std::string>().empty()) {
        ImGui::SeparatorText("rmod_check output");
        ImGui::TextUnformatted(clip_output(state.check_result["stdout"].get<std::string>(), 4000).c_str());
    }
    ImGui::EndChild();
}

void draw_inspect_tab(AppState& state) {
    if (state.selected < 0) {
        ImGui::TextWrapped("Select a mod first.");
        return;
    }
    if (ImGui::Button(tr("Run inspect (manifest + artifacts)", "运行体检（清单 + 产物）"))) run_inspect(state);
    ImGui::SameLine();
    ImGui::TextDisabled("%s", tr("static only; never executes mod code", "纯静态检查；不执行 mod 代码"));
    ImGui::Separator();
    if (!state.inspect_ran) {
        ImGui::TextDisabled("Press Run inspect to check mod.ini, Lua entry, WASM imports/exports and Native format/symbols.");
        return;
    }
    if (!state.inspect_result.is_object()) {
        ImGui::TextColored(ImVec4(1.0f, 0.45f, 0.45f, 1.0f), "%s", tr("inspect failed to run; see log.", "体检运行失败，见日志。"));
        return;
    }
    const bool ok = state.inspect_result.value("ok", false);
    ImGui::TextColored(ok ? ImVec4(0.45f, 0.9f, 0.5f, 1.0f) : ImVec4(1.0f, 0.5f, 0.45f, 1.0f), ok ? "inspect OK" : "inspect reported errors");
    ImGui::Separator();
    ImGui::BeginChild("inspect-scroll", ImVec2(0, 0), false);
    if (state.inspect_result.contains("checks") && state.inspect_result["checks"].is_object()) {
        const auto& checks = state.inspect_result["checks"];
        for (auto it = checks.begin(); it != checks.end(); ++it) {
            const std::string kind = it.key();
            const json& info = it.value();
            if (!info.is_object()) continue;
            ImGui::SeparatorText(kind.c_str());
            if (kind == "wasm") {
                ImGui::Text("file: %s  size: %lld B", info.value("file", "").c_str(), info.value("size", 0LL));
                if (info.contains("imports") && info["imports"].is_array()) {
                    ImGui::Text("imports (%zu):", info["imports"].size());
                    for (const auto& imp : info["imports"]) {
                        ImGui::BulletText("%s.%s (%s)", imp.value("module", "").c_str(), imp.value("name", "").c_str(), imp.value("kind", "").c_str());
                    }
                }
                if (info.contains("exports") && info["exports"].is_array()) {
                    ImGui::Text("exports (%zu):", info["exports"].size());
                    std::string names;
                    for (const auto& exp : info["exports"]) names += (names.empty() ? "" : ", ") + exp.value("name", "");
                    ImGui::TextWrapped("%s", names.c_str());
                }
                const size_t unknown = info.contains("unknown_imports") && info["unknown_imports"].is_array() ? info["unknown_imports"].size() : 0;
                ImGui::TextDisabled("known_imports=%lld unknown_imports=%zu", info.value("known_imports", 0LL), unknown);
            } else if (kind == "native") {
                const json symbol = info.value("symbol_check", json::object());
                ImGui::Text("file: %s  size: %lld B  format: %s", info.value("file", "").c_str(), info.value("size", 0LL), info.value("format", "?").c_str());
                if (symbol.is_object()) {
                    ImGui::Text("symbol tool: %s  rmod_init: %s", symbol.value("tool", "none").empty() ? "none" : symbol.value("tool", "none").c_str(),
                                symbol.contains("rmod_init") && !symbol["rmod_init"].is_null() ? (symbol["rmod_init"].get<bool>() ? "found" : "not found") : "unchecked");
                }
            } else if (kind == "lua") {
                ImGui::Text("entry: %s  exists: %s", info.value("entry", "").c_str(), info.value("exists", false) ? "yes" : "no");
            } else {
                ImGui::TextUnformatted(info.dump(2).c_str());
            }
        }
    }
    if (state.inspect_result.contains("errors") && state.inspect_result["errors"].is_array()) {
        for (const auto& err : state.inspect_result["errors"]) ImGui::BulletText("error: %s", err.get<std::string>().c_str());
    }
    if (state.inspect_result.contains("warnings") && state.inspect_result["warnings"].is_array()) {
        for (const auto& warn : state.inspect_result["warnings"]) ImGui::BulletText("warning: %s", warn.get<std::string>().c_str());
    }
    ImGui::EndChild();
}

void draw_audit_tab(AppState& state) {
    if (state.selected < 0) {
        ImGui::TextWrapped("%s", tr("Select a mod first.", "请先在左侧选择一个模组。"));
        return;
    }
    if (ImGui::Button(tr("Run audit (rmod_audit.py)", "运行审计 (rmod_audit.py)"))) run_audit(state);
    ImGui::SameLine();
    ImGui::TextDisabled("%s", tr("Read-only risk report; audit never blocks loading", "只读风险审计；不阻止加载"));
    ImGui::Separator();
    if (!state.audit_ran) {
        ImGui::TextDisabled("%s", tr("Press Run audit to list risk levels and source locations (hooks/events/UI/native/patch).",
                                     "点击“运行审计”查看风险等级与源码位置（hooks/events/UI/native/patch）。"));
        return;
    }
    if (!state.audit_result.is_array()) {
        ImGui::TextColored(ImVec4(1.0f, 0.45f, 0.45f, 1.0f), "%s", tr("audit failed to run; see log.", "审计运行失败，见日志。"));
        return;
    }
    ImGui::BeginChild("audit-scroll", ImVec2(0, 0), false);
    for (const auto& entry : state.audit_result) {
        if (!entry.is_object()) continue;
        const std::string id = entry.value("id", "");
        const std::string version = entry.value("version", "");
        const std::string kind = entry.value("kind", "");
        const std::string api = entry.value("api", "");
        const std::string game = entry.value("game", "");
        ImGui::Text("%s %s  (%s, api %s, game %s)", id.c_str(), version.c_str(), kind.c_str(), api.c_str(), game.c_str());
        const std::string risk = entry.value("risk", "?");
        const ImVec4 risk_col = risk == "high" ? ImVec4(1.0f, 0.4f, 0.4f, 1.0f)
                               : risk == "medium" ? ImVec4(1.0f, 0.8f, 0.35f, 1.0f)
                               : ImVec4(0.5f, 0.9f, 0.55f, 1.0f);
        ImGui::TextColored(risk_col, "%s: %s", tr("risk", "风险"), risk.c_str());
        if (entry.contains("errors") && entry["errors"].is_array()) {
            for (const auto& err : entry["errors"]) ImGui::BulletText("%s: %s", tr("error", "错误"), err.get<std::string>().c_str());
        }
        if (entry.contains("warnings") && entry["warnings"].is_array()) {
            for (const auto& warn : entry["warnings"]) ImGui::BulletText("%s: %s", tr("warning", "警告"), warn.get<std::string>().c_str());
        }
        if (entry.contains("hits") && entry["hits"].is_object()) {
            for (auto sev = entry["hits"].begin(); sev != entry["hits"].end(); ++sev) {
                if (!sev.value().is_object()) continue;
                for (auto cat = sev.value().begin(); cat != sev.value().end(); ++cat) {
                    if (!cat.value().is_array()) continue;
                    std::string locs;
                    for (const auto& loc : cat.value()) locs += (locs.empty() ? "" : ", ") + loc.get<std::string>();
                    ImGui::BulletText("%s / %s: %s", sev.key().c_str(), cat.key().c_str(), locs.c_str());
                }
            }
        }
        if (entry.contains("files") && entry["files"].is_array()) {
            std::string files;
            for (const auto& f : entry["files"]) files += (files.empty() ? "" : ", ") + f.get<std::string>();
            ImGui::TextDisabled("%s: %s", tr("files", "文件"), files.c_str());
        }
        ImGui::Separator();
    }
    ImGui::EndChild();
}

void draw_pack_tab(AppState& state) {
    if (state.selected < 0) {
        ImGui::TextWrapped("%s", tr("Select a mod first.", "请先在左侧选择一个模组。"));
        return;
    }
    ImGui::SetNextItemWidth(460);
    ImGui::InputText(tr("Output .rmod", "输出 .rmod 路径"), &state.pack_out);
    ImGui::SameLine();
    if (ImGui::Button(tr("Pack (.rmod)", "打包 (.rmod)"))) run_pack(state, false);
    ImGui::SameLine();
    if (ImGui::Button(tr("Verify", "校验"))) run_pack(state, true);
    ImGui::SameLine();
    ImGui::TextDisabled("%s", tr("signed when a signing key is set", "设置签名私钥时为签名归档"));
    ImGui::Separator();

    ImGui::SetNextItemWidth(400);
    ImGui::InputTextWithHint("##pack-key", tr("Signing key (ed25519.key PEM; optional)", "签名私钥 (ed25519.key PEM；可选)"), &state.pack_key);
    ImGui::SameLine();
    if (ImGui::Button("...##pick-key")) pick_file_target(state, DialogTarget::PackKey, state.pack_key);
    ImGui::SameLine();
    ImGui::SetNextItemWidth(280);
    ImGui::InputTextWithHint("##pack-pub", tr("Public key for verify (optional)", "验签公钥（可选）"), &state.pack_pub);
    ImGui::SameLine();
    if (ImGui::Button("...##pick-pub")) pick_file_target(state, DialogTarget::PackPub, state.pack_pub);

    ImGui::SetNextItemWidth(280);
    ImGui::InputTextWithHint("##keygen-dir", tr("Keygen output directory", "密钥生成输出目录"), &state.pack_keygen_dir);
    ImGui::SameLine();
    if (ImGui::Button(tr("Keygen (ed25519)", "生成密钥 (ed25519)"))) run_keygen(state);
    ImGui::SameLine();
    ImGui::TextDisabled("%s", tr("writes ed25519.key (private, back up!) + ed25519.pub; key/pub paths are filled on success",
                                 "生成 ed25519.key（私钥，请备份！）+ ed25519.pub；成功后自动填入路径"));
    ImGui::Separator();
    if (state.pack_ran) {
        ImGui::BeginChild("pack-scroll", ImVec2(0, 0), true);
        ImGui::TextUnformatted(state.pack_output.c_str());
        ImGui::EndChild();
    } else {
        ImGui::TextDisabled("%s", tr("Pack creates an .rmod archive (pack + verify through rmtool); nothing is written until you press Pack/Keygen.",
                                     "打包会通过 rmtool 生成 .rmod 并校验；只有点击“打包/生成密钥”才会写文件。"));
    }
}



void draw_run_tab(AppState& state) {
    ImGui::SetNextItemWidth(520);
    ImGui::InputTextWithHint("##relink-exe", tr("Relink executable (mhguxx-relink / .exe)", "Relink 可执行文件 (mhguxx-relink / .exe)"), &state.relink_exe);
    ImGui::SameLine();
    if (ImGui::Button("...##pick-exe")) pick_executable(state);
    if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", tr("Choose Relink executable", "选择 Relink 可执行文件"));
    ImGui::SameLine();
    if (ImGui::Button(tr("Launch Relink", "启动 Relink"))) {
        launch_relink(state);
        refresh_run_log(state);
    }
    ImGui::SameLine();
    ImGui::TextDisabled("%s", tr("uses .work/workbench-logs/ (never /tmp); no save edits", "日志写 .work/workbench-logs/（不用 /tmp）；不改存档"));

    ImGui::SetNextItemWidth(520);
    if (ImGui::InputTextWithHint("##game-dir", tr("Game root (contains data/ and runtime_mods/)", "游戏根目录（含 data/ 与 runtime_mods/）"), &state.game_dir)) {
        state.overwrite_installed = false;
        state.install_backup.clear();
    }
    ImGui::SameLine();
    if (ImGui::Button("...##pick-game")) pick_folder(state, DialogTarget::GameDir);
    if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", tr("Choose game root folder", "选择游戏根目录"));
    ImGui::SameLine();
    if (ImGui::Button(tr("Open game folder", "打开游戏目录"))) open_path(state, fs::u8path(state.game_dir), "game folder");
    ImGui::Separator();

    ImGui::Checkbox(tr("Overwrite installed mod", "覆盖已安装模组"), &state.overwrite_installed);
    ImGui::SameLine();
    if (ImGui::Button(tr("Install selected mod -> runtime_mods", "安装当前模组到 runtime_mods"))) install_mod(state);
    ImGui::TextWrapped("%s", tr("Restart Relink to load. Replaced mods are kept outside runtime_mods.",
                                "重启 Relink 生效。覆盖安装会将旧目录保留在 runtime_mods 之外。"));
    if (!state.install_backup.empty())
        ImGui::TextWrapped("%s  %s", tr("Previous mod", "旧模组备份"), state.install_backup.c_str());
    ImGui::Separator();

    ImGui::TextDisabled("%s", tr("Last launch log:", "最近启动日志:"));
    ImGui::SameLine();
    ImGui::TextUnformatted(state.run_log_path.empty() ? tr("(none)", "（无）") : state.run_log_path.c_str());
    ImGui::SameLine();
    if (ImGui::Button(tr("Refresh log", "刷新日志"))) refresh_run_log(state);
    ImGui::SameLine();
    if (ImGui::Button(tr("Open log file", "打开日志文件")) && !state.run_log_path.empty()) open_path(state, fs::u8path(state.run_log_path), "log file");
    ImGui::SameLine();
    if (ImGui::Button(tr("Open mod folder", "打开模组目录")) && state.selected >= 0) open_path(state, fs::u8path(state.mods[state.selected]), "mod folder");
    ImGui::SameLine();
    ImGui::Checkbox(tr("Auto refresh (0.75s)", "自动刷新 (0.75s)"), &state.auto_refresh_log);
    if (state.auto_refresh_log && !state.run_log_path.empty() && ImGui::GetTime() - state.last_log_refresh > 0.75) {
        state.last_log_refresh = ImGui::GetTime();
        refresh_run_log(state);
    }
    ImGui::BeginChild("run-log", ImVec2(0, 0), true);
    if (!state.run_ran || state.run_log.empty()) {
        ImGui::TextDisabled("%s", tr("Launch Relink (or pick a log and press Refresh) to inspect its stdout/stderr here. Errors are highlighted.",
                                     "启动 Relink（或刷新日志）后在这里查看 stdout/stderr；错误行会高亮。"));
    } else {
        std::istringstream stream(state.run_log);
        std::string line;
        int lines = 0;
        while (std::getline(stream, line)) {
            ++lines;
            if (lines > 400) {
                ImGui::TextDisabled("... (%d more lines; see the log file)", 0);
                break;
            }
            if (!line.empty() && line.back() == '\r') line.pop_back();
            const std::string low = lower(line);
            const bool is_error = low.find("error") != std::string::npos || low.find("fatal") != std::string::npos ||
                                  low.find("failed") != std::string::npos || low.find("bad-") != std::string::npos ||
                                  low.find("crash") != std::string::npos || low.find("[rm] ") != std::string::npos && low.find("load") != std::string::npos;
            const bool is_warn = !is_error && (low.find("warn") != std::string::npos || low.find("hint") != std::string::npos);
            const ImVec4 color = is_error ? ImVec4(1.0f, 0.45f, 0.42f, 1.0f)
                               : is_warn ? ImVec4(1.0f, 0.82f, 0.4f, 1.0f)
                               : ImVec4(0.88f, 0.9f, 0.93f, 1.0f);
            ImGui::TextColored(color, "%s", line.c_str());
        }
    }
    ImGui::EndChild();
}

void draw_builder_tab(AppState& state) {
    ImGui::TextDisabled("%s", tr("M3 content builder: generate a Lua content mod (item/armor/weapon) via rmtool content new + rmod_check.",
                                 "M3 内容构建器：通过 rmtool content new 生成 Lua 内容模组（item/armor/weapon）并自动 rmod_check。"));
    ImGui::Separator();
    const char* types[] = {"item", "armor", "weapon"};
    int type_index = 0;
    for (int i = 0; i < 3; ++i) if (state.builder_type == types[i]) type_index = i;
    ImGui::SetNextItemWidth(160);
    if (ImGui::Combo(tr("Type", "类型"), &type_index, types, 3)) {
        state.builder_type = types[type_index];
        if (state.builder_type == "item") {
            state.builder_native_id = "5301";
            state.builder_name = "My Item";
        } else if (state.builder_type == "armor") {
            state.builder_native_id = "1401";
            state.builder_name = "My Armor";
        } else {
            state.builder_native_id = "31001";
            state.builder_name = "My Weapon";
        }
    }
    ImGui::SameLine();
    ImGui::SetNextItemWidth(180);
    ImGui::InputText(tr("Mod ID", "模组 ID"), &state.builder_mod_id);
    ImGui::SameLine();
    ImGui::SetNextItemWidth(140);
    ImGui::InputText(tr("Native ID", "游戏原生 ID"), &state.builder_native_id);
    ImGui::SameLine();
    ImGui::SetNextItemWidth(260);
    ImGui::InputText(tr("Display name", "显示名称"), &state.builder_name);

    ImGui::SetNextItemWidth(520);
    ImGui::InputTextWithHint("##builder-desc", tr("Description (optional)", "描述（可选）"), &state.builder_description);
    ImGui::SameLine();
    ImGui::SetNextItemWidth(240);
    ImGui::InputTextWithHint("##builder-key", tr("Content key (optional)", "内容键（可选）"), &state.builder_content_key);
    ImGui::SameLine();
    ImGui::SetNextItemWidth(240);
    ImGui::InputTextWithHint("##builder-dest", tr("Destination root", "输出目录"), &state.builder_dest);

    ImGui::SeparatorText(tr("Per-type fields", "按类型参数"));
    if (state.builder_type == "item") {
        ImGui::SetNextItemWidth(120);
        ImGui::InputText(tr("Icon type", "图标类型"), &state.builder_icon_type);
        ImGui::SameLine();
        ImGui::SetNextItemWidth(100);
        ImGui::InputText(tr("Rarity", "稀有度"), &state.builder_rarity);
        ImGui::SameLine();
        ImGui::SetNextItemWidth(120);
        ImGui::InputText(tr("Sell price", "售价"), &state.builder_sell_price);
        ImGui::SameLine();
        ImGui::SetNextItemWidth(120);
        ImGui::InputText(tr("Max carry", "最大携带"), &state.builder_max_carry);
    } else if (state.builder_type == "armor") {
        ImGui::SetNextItemWidth(120);
        ImGui::InputText(tr("Part (0..4)", "部位 (0..4)"), &state.builder_part);
        ImGui::SameLine();
        ImGui::SetNextItemWidth(120);
        ImGui::InputText(tr("Model ID", "模型 ID"), &state.builder_model_id);
        ImGui::SameLine();
        ImGui::SetNextItemWidth(120);
        ImGui::InputText(tr("Price", "价格"), &state.builder_price);
        ImGui::SameLine();
        ImGui::SetNextItemWidth(120);
        ImGui::InputText(tr("Defense (0..255)", "防御 (0..255)"), &state.builder_defense);
    } else {
        static const char* weapon_kinds[] = {"gs", "ls", "sns", "db", "hammer", "hh", "lance", "gl", "sa", "cb", "ig", "lbg", "hbg", "bow"};
        int kind_index = 0;
        for (int i = 0; i < 14; ++i) if (state.builder_weapon_kind == weapon_kinds[i]) kind_index = i;
        ImGui::SetNextItemWidth(120);
        if (ImGui::Combo(tr("Weapon kind", "武器种类"), &kind_index, weapon_kinds, 14)) state.builder_weapon_kind = weapon_kinds[kind_index];
        ImGui::SameLine();
        ImGui::SetNextItemWidth(120);
        ImGui::InputText(tr("Attack", "攻击"), &state.builder_attack);
        ImGui::SameLine();
        ImGui::SetNextItemWidth(120);
        ImGui::InputText(tr("Kire type (0..163)", "斩味类型 (0..163)"), &state.builder_kire_type);
        ImGui::SetNextItemWidth(110);
        ImGui::InputText(tr("Model ID", "模型 ID"), &state.builder_model_id);
        ImGui::SameLine();
        ImGui::SetNextItemWidth(110);
        ImGui::InputText(tr("Price", "价格"), &state.builder_price);
        ImGui::SameLine();
        ImGui::SetNextItemWidth(90);
        ImGui::InputText(tr("Rarity (1..11)", "稀有度 (1..11)"), &state.builder_rarity);
    }
    ImGui::Separator();
    if (ImGui::Button(tr("Generate content mod", "生成内容模组"))) run_content_builder(state);
    ImGui::SameLine();
    if (ImGui::Button(tr("Open output folder", "打开输出目录"))) open_path(state, abs_from_cwd(state.builder_dest), "output folder");
    ImGui::SameLine();
    ImGui::TextDisabled("%s", tr("native IDs must not collide with vanilla/other mods; back up saves before testing",
                                 "原生 ID 不得与原版/其他模组冲突；测试前备份存档"));
    ImGui::Separator();
    ImGui::BeginChild("builder-output", ImVec2(0, 0), true);
    if (state.builder_output.empty()) {
        ImGui::TextDisabled("%s", tr("Fill fields and press Generate. Output: <dest>/<mod-id>/ with mod.ini, main.lua, lib/ and README.",
                                     "填写参数后点击“生成内容模组”。输出：<dest>/<mod-id>/（mod.ini、main.lua、lib/、README）。"));
    } else {
        ImGui::TextUnformatted(state.builder_output.c_str());
    }
    ImGui::EndChild();
}

// --------------------------------------------------------------------------- diagnostics tab UI

ImVec4 diag_ok_color(const AppState& state) {
    return state.light_theme ? ImVec4(0.08f, 0.46f, 0.18f, 1.0f) : ImVec4(0.45f, 0.90f, 0.50f, 1.0f);
}

ImVec4 diag_error_color(const AppState& state) {
    return state.light_theme ? ImVec4(0.72f, 0.12f, 0.10f, 1.0f) : ImVec4(1.0f, 0.50f, 0.45f, 1.0f);
}

ImVec4 diag_warn_color(const AppState& state) {
    return state.light_theme ? ImVec4(0.58f, 0.38f, 0.02f, 1.0f) : ImVec4(1.0f, 0.82f, 0.40f, 1.0f);
}

ImVec4 diag_info_color(const AppState& state) {
    return state.light_theme ? ImVec4(0.08f, 0.30f, 0.55f, 1.0f) : ImVec4(0.60f, 0.84f, 1.0f, 1.0f);
}

std::string join_string_array(const json& value, const std::string& sep) {
    std::string out;
    if (!value.is_array()) return out;
    for (const auto& item : value) {
        if (!item.is_string()) continue;
        if (!out.empty()) out += sep;
        out += item.get<std::string>();
    }
    return out;
}

std::string fill_status_label(const std::string& status) {
    if (status == "clean") return tr("clean", "无缺失");
    if (status == "skipped-missing") return tr("skipped (missing file; CLI --create can create it)", "跳过（文件不存在；CLI 可用 --create 创建）");
    if (status == "would-update") return tr("would update", "将更新");
    if (status == "would-create") return tr("would create", "将创建");
    if (status == "updated") return tr("updated", "已更新");
    if (status == "created") return tr("created", "已创建");
    return status;
}

void draw_explain_topic(AppState& state, const json& topic) {
    const std::string id = topic.value("id", "");
    const std::string title = topic.value("title", "");
    if (id.empty() && title.empty()) return;
    ImGui::TextColored(diag_info_color(state), "%s [%s] %s", tr("topic", "主题"), id.c_str(), title.c_str());
    ImGui::Indent(14.0f);
    const std::string cause = topic.contains("cause") && topic["cause"].is_string() ? topic["cause"].get<std::string>() : std::string();
    const std::string fix = topic.contains("fix") && topic["fix"].is_string() ? topic["fix"].get<std::string>() : std::string();
    if (!cause.empty()) ImGui::TextWrapped("%s: %s", tr("cause", "原因"), cause.c_str());
    if (!fix.empty()) ImGui::TextWrapped("%s: %s", tr("fix", "修复"), fix.c_str());
    if (cause.empty() && fix.empty()) {
        ImGui::TextDisabled("%s", tr("(cause/fix unavailable; run `rmtool explain <id>`)", "（无 cause/fix 详情；可运行 rmtool explain <id>）"));
    }
    if (topic.contains("see") && topic["see"].is_array() && !topic["see"].empty()) {
        const std::string see = join_string_array(topic["see"], " | ");
        if (!see.empty()) ImGui::TextDisabled("%s: %s", tr("see", "参考"), see.c_str());
    }
    ImGui::Unindent(14.0f);
}

void draw_explain_message(AppState& state, const char* kind, const json& entry) {
    const bool is_error = std::string(kind) == "errors";
    const std::string message = entry.contains("message") && entry["message"].is_string() ? entry["message"].get<std::string>() : std::string();
    ImGui::PushStyleColor(ImGuiCol_Text, is_error ? diag_error_color(state) : diag_warn_color(state));
    ImGui::TextWrapped("%s: %s", is_error ? tr("error", "错误") : tr("warning", "警告"), message.c_str());
    ImGui::PopStyleColor();
    ImGui::Indent(14.0f);
    if (entry.contains("topics") && entry["topics"].is_array() && !entry["topics"].empty()) {
        for (const auto& topic : entry["topics"]) {
            if (topic.is_object()) draw_explain_topic(state, topic);
        }
    } else {
        ImGui::TextDisabled("%s", tr("(no topic match)", "（未匹配到主题）"));
    }
    ImGui::Unindent(14.0f);
}

void draw_diagnostics_tab(AppState& state) {
    if (state.selected < 0 || state.selected >= static_cast<int>(state.mods.size())) {
        ImGui::TextWrapped("%s", tr("Select a mod in the left panel to run diagnostics.", "请先在左侧选择一个模组，再运行诊断。"));
        return;
    }
    const std::string mod = state.mods[state.selected];
    // Clear + refresh on selection: load_manifest() resets the diagnostics state,
    // so opening/reopening this tab for a mod runs all three sections once.
    if (state.diag_mod != mod) run_all_diagnostics(state);

    if (ImGui::Button(tr("Refresh all diagnostics", "刷新全部诊断"))) run_all_diagnostics(state);
    if (ImGui::IsItemHovered()) {
        ImGui::SetTooltip("%s", tr("Re-run explain --check, locale report and deps for this mod (read-only; only the locale write button writes files)",
                                   "重新运行当前模组的 explain --check、locale report 与 deps（只读；只有本地化写入按钮会写文件）"));
    }
    ImGui::SameLine();
    ImGui::TextDisabled("%s", tr("read-only except Fill missing keys (write)", "除“补全缺失键（写入）”外均为只读"));
    ImGui::PushStyleColor(ImGuiCol_Text, ImGui::GetStyleColorVec4(ImGuiCol_TextDisabled));
    ImGui::TextWrapped("%s: %s", tr("selected mod", "当前模组"), mod.c_str());
    ImGui::PopStyleColor();
    ImGui::Separator();
    ImGui::BeginChild("diag-scroll", ImVec2(0, 0), false);

    // ---- Explain check -----------------------------------------------------
    ImGui::SeparatorText(tr("Explain check (rmtool explain --check)", "错误解释（explain --check）"));
    if (ImGui::Button(tr("Run explain check", "运行错误解释"))) run_explain_check(state);
    ImGui::SameLine();
    ImGui::TextDisabled("%s", tr("rmod_check errors/warnings -> topics with cause/fix/see", "rmod_check 错误/警告 -> 主题（cause/fix/see）"));
    if (!state.explain_ran) {
        ImGui::TextDisabled("%s", tr("Not run yet.", "尚未运行。"));
    } else if (!state.explain_result.is_object()) {
        ImGui::TextColored(diag_error_color(state), "%s", tr("explain failed to run; see log.", "explain 运行失败，见日志。"));
        if (!state.explain_error.empty()) ImGui::TextWrapped("%s", cli_error_summary(state.explain_error).c_str());
    } else {
        const bool ok = state.explain_result.value("ok", false);
        const int rc = state.explain_result.value("returncode", 0);
        ImGui::TextColored(ok ? diag_ok_color(state) : diag_error_color(state), "%s",
                           ok ? tr("explain check: OK (no errors)", "explain 检查：通过（无错误）") : tr("explain check: errors found", "explain 检查：发现错误"));
        ImGui::SameLine();
        ImGui::TextDisabled("returncode=%d", rc);
        if (state.explain_result.contains("results") && state.explain_result["results"].is_array()) {
            for (const auto& entry : state.explain_result["results"]) {
                if (!entry.is_object()) continue;
                ImGui::TextDisabled("%s: %s", tr("target", "目标"), entry.value("target", "").c_str());
                int n_errors = 0;
                int n_warnings = 0;
                for (const char* kind : {"errors", "warnings"}) {
                    if (!entry.contains(kind) || !entry[kind].is_array()) continue;
                    if (std::string(kind) == "errors") n_errors = static_cast<int>(entry[kind].size());
                    else n_warnings = static_cast<int>(entry[kind].size());
                    for (const auto& item : entry[kind]) {
                        if (item.is_object()) draw_explain_message(state, kind, item);
                    }
                }
                if (n_errors == 0 && n_warnings == 0) ImGui::TextDisabled("%s", tr("0 errors, 0 warnings", "0 个错误，0 个警告"));
            }
        }
    }

    // ---- Locale report + explicit fill ------------------------------------
    ImGui::SeparatorText(tr("Locale report (rmtool locale report / fill)", "本地化报告（locale report / fill）"));
    if (ImGui::Button(tr("Run locale report", "运行本地化报告"))) run_locale_report(state);
    ImGui::SameLine();
    if (ImGui::Button(tr("Fill dry-run", "补全预览（dry-run）"))) run_locale_fill(state, false);
    if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", tr("Plan missing locale keys from the reference language; writes nothing", "预览从参考语言补齐缺失键的计划；不写文件"));
    ImGui::SameLine();
    const size_t additions = diagnostic_additions(state);
    const bool dirty = state.file_modified && state.selected_file.rfind("locales/", 0) == 0;
    const char* popup = tr("Confirm missing keys", "确认补全缺失键");
    ImGui::BeginDisabled(!additions || dirty);
    if (ImGui::Button(tr("Fill missing keys (write)", "补全缺失键（写入）"))) ImGui::OpenPopup(popup);
    ImGui::EndDisabled();
    if (ImGui::BeginPopupModal(popup, nullptr, ImGuiWindowFlags_AlwaysAutoResize)) {
        ImGui::PushTextWrapPos(460);
        ImGui::TextWrapped("%s", mod.c_str());
        ImGui::TextWrapped(tr("Copy %zu missing value(s) from en.ini to existing languages? Review and translate them afterwards.",
                              "从 en.ini 向现有语言文件补齐 %zu 个值。写入后仍需翻译。"), additions);
        ImGui::PopTextWrapPos();
        if (ImGui::Button(tr("Cancel", "取消"))) ImGui::CloseCurrentPopup();
        ImGui::SameLine();
        ImGui::BeginDisabled(!additions || dirty);
        if (ImGui::Button(tr("Write files", "确认写入"))) {
            run_locale_fill(state, true);
            ImGui::CloseCurrentPopup();
        }
        ImGui::EndDisabled();
        ImGui::EndPopup();
    }
    ImGui::TextWrapped("%s", dirty
        ? tr("Save or reload your locale edits in Files first.", "请先在源码页保存或重读语言文件。")
        : tr("Preview before writing. Use Locales for other reference languages or new files.",
             "请先预览后再确认写入。切换参考语言或新建语言文件请使用本地化页。"));
    if (state.locale_fill_ran) {
        if (!state.locale_fill_result.is_object()) {
            ImGui::TextColored(diag_error_color(state), "%s", state.locale_fill_write ? tr("locale fill (write) failed; see log.", "本地化补全（写入）失败，见日志。")
                                                                                    : tr("locale fill (dry-run) failed; see log.", "本地化补全预览失败，见日志。"));
            if (!state.locale_fill_error.empty()) ImGui::TextWrapped("%s", cli_error_summary(state.locale_fill_error).c_str());
        } else {
            const bool write = state.locale_fill_write;
            const bool changed = state.locale_fill_result.value("changed", false);
            const char* summary = write
                ? (changed ? tr("locale fill (write): files updated", "本地化补全（写入）：文件已更新")
                           : tr("locale fill (write): nothing to write", "本地化补全（写入）：没有需要写入的键"))
                : tr("locale fill (dry-run): planned additions, nothing written", "本地化补全（dry-run）：仅预览，未写入");
            ImGui::TextColored(write ? (changed ? diag_ok_color(state) : diag_warn_color(state)) : diag_info_color(state), "%s", summary);
            const json* changes = state.locale_fill_result.contains("changes") && state.locale_fill_result["changes"].is_object()
                                      ? &state.locale_fill_result["changes"]
                                      : nullptr;
            if (state.locale_fill_result.contains("targets") && state.locale_fill_result["targets"].is_array()) {
                for (const auto& lang_value : state.locale_fill_result["targets"]) {
                    if (!lang_value.is_string()) continue;
                    const std::string lang = lang_value.get<std::string>();
                    std::string line = lang + ".ini: ";
                    if (changes && changes->contains(lang) && (*changes)[lang].is_object()) {
                        const json& change = (*changes)[lang];
                        const std::string status = change.value("status", "");
                        const std::string added = change.contains("added") ? join_string_array(change["added"], ", ") : std::string();
                        line += fill_status_label(status);
                        if (!added.empty()) line += " (+" + added + ")";
                    } else {
                        line += tr("(no change info)", "（无变更信息）");
                    }
                    ImGui::TextWrapped("%s", line.c_str());
                }
            }
        }
    }
    if (!state.locale_ran) {
        ImGui::TextDisabled("%s", tr("Not run yet.", "尚未运行。"));
    } else if (!state.locale_report.is_object()) {
        ImGui::TextColored(diag_error_color(state), "%s",
                           tr("locale report failed (no locales/ directory or CLI error); see log.", "本地化报告失败（缺少 locales/ 目录或 CLI 错误），见日志。"));
        if (!state.locale_error.empty()) ImGui::TextWrapped("%s", cli_error_summary(state.locale_error).c_str());
    } else {
        const bool ok = state.locale_report.value("ok", false);
        ImGui::TextColored(ok ? diag_ok_color(state) : diag_error_color(state), "%s", ok ? tr("locale report: OK", "本地化报告：通过") : tr("locale report: issues found", "本地化报告：发现问题"));
        const std::string reference = state.locale_report.value("reference", "en");
        const std::string langs = state.locale_report.contains("languages") ? join_string_array(state.locale_report["languages"], ", ") : std::string();
        ImGui::TextWrapped("%s: %s | %s: %s | %s: %lld", tr("reference", "参考语言"), reference.c_str(),
                           tr("languages", "已存在语言"), langs.empty() ? tr("(none)", "（无）") : langs.c_str(),
                           tr("keys", "键数"), state.locale_report.value("key_count", 0LL));
        if (state.locale_report.contains("files") && state.locale_report["files"].is_object()) {
            const json& files = state.locale_report["files"];
            std::vector<std::string> order;
            if (state.locale_report.contains("languages") && state.locale_report["languages"].is_array()) {
                for (const auto& lang : state.locale_report["languages"]) {
                    if (lang.is_string()) order.push_back(lang.get<std::string>());
                }
            }
            for (auto it = files.begin(); it != files.end(); ++it) {
                if (std::find(order.begin(), order.end(), it.key()) == order.end()) order.push_back(it.key());
            }
            for (const std::string& lang : order) {
                if (!files.contains(lang) || !files[lang].is_object()) continue;
                const json& info = files[lang];
                auto has_list = [&](const char* key) {
                    return info.contains(key) && info[key].is_array() && !info[key].empty();
                };
                const bool issues_here = has_list("missing") || has_list("extra") || has_list("empty") || has_list("duplicates") || has_list("parse_errors");
                ImGui::TextColored(issues_here ? diag_warn_color(state) : diag_ok_color(state), "%s.ini: %lld %s%s", lang.c_str(), info.value("keys", 0LL),
                                   tr("keys", "键"), issues_here ? "" : tr(" (clean)", "（无问题）"));
                auto list_field = [&](const char* key, const char* en_label, const char* zh_label) {
                    if (!has_list(key)) return;
                    ImGui::TextWrapped("%s.ini %s (%zu): %s", lang.c_str(), tr(en_label, zh_label), info[key].size(),
                                       join_string_array(info[key], ", ").c_str());
                };
                list_field("missing", "missing", "缺失");
                list_field("extra", "extra", "多余");
                list_field("empty", "empty", "空值");
                list_field("duplicates", "duplicates", "重复键");
                list_field("parse_errors", "parse errors", "解析错误");
            }
        }
        if (state.locale_report.contains("missing_languages") && state.locale_report["missing_languages"].is_array() && !state.locale_report["missing_languages"].empty()) {
            ImGui::TextWrapped("%s: %s", tr("missing expected language files", "缺失的预期语言文件"), join_string_array(state.locale_report["missing_languages"], ", ").c_str());
        }
        if (state.locale_report.contains("errors") && state.locale_report["errors"].is_array()) {
            for (const auto& item : state.locale_report["errors"]) {
                if (!item.is_string()) continue;
                ImGui::PushStyleColor(ImGuiCol_Text, diag_error_color(state));
                ImGui::TextWrapped("%s: %s", tr("error", "错误"), item.get<std::string>().c_str());
                ImGui::PopStyleColor();
            }
        }
        if (state.locale_report.contains("warnings") && state.locale_report["warnings"].is_array()) {
            for (const auto& item : state.locale_report["warnings"]) {
                if (!item.is_string()) continue;
                ImGui::PushStyleColor(ImGuiCol_Text, diag_warn_color(state));
                ImGui::TextWrapped("%s: %s", tr("warning", "警告"), item.get<std::string>().c_str());
                ImGui::PopStyleColor();
            }
        }
    }

    // ---- Deps --------------------------------------------------------------
    ImGui::SeparatorText(tr("Dependencies (rmtool deps)", "依赖分析（deps）"));
    if (ImGui::Button(tr("Run deps", "运行依赖分析"))) run_deps_check(state);
    ImGui::SameLine();
    ImGui::TextDisabled("%s", tr("mods, load order, edges, conflicts, issues (rmtool deps MOD --json)", "模组、加载顺序、依赖边、冲突、问题（rmtool deps MOD --json）"));
    if (!state.deps_ran) {
        ImGui::TextDisabled("%s", tr("Not run yet.", "尚未运行。"));
    } else if (!state.deps_result.is_object()) {
        ImGui::TextColored(diag_error_color(state), "%s",
                           state.deps_available ? tr("deps failed; see log.", "deps 运行失败，见日志。")
                                                : tr("deps command unavailable (rmtool deps is not wired in this CLI yet); see log.",
                                                     "deps 命令不可用（本 CLI 尚未接入 rmtool deps）；见日志。"));
        if (!state.deps_error.empty()) ImGui::TextWrapped("%s", cli_error_summary(state.deps_error).c_str());
    } else {
        const json& deps = state.deps_result;
        const bool ok = json_bool(deps, "ok", false);
        ImGui::TextColored(ok ? diag_ok_color(state) : diag_error_color(state), "%s", ok ? tr("deps: OK", "依赖：通过") : tr("deps: issues found", "依赖：发现问题"));
        const std::string target = json_string(deps, "target");
        if (!target.empty()) {
            ImGui::SameLine();
            ImGui::TextDisabled("%s: %s", tr("target", "目标"), target.c_str());
        }
        if (deps.contains("mods") && deps["mods"].is_array()) {
            std::string mod_list;
            for (const auto& mod_entry : deps["mods"]) {
                if (!mod_entry.is_object()) continue;
                const std::string mod_id = json_string(mod_entry, "id");
                if (mod_id.empty()) continue;
                const std::string version = json_string(mod_entry, "version");
                if (!mod_list.empty()) mod_list += ", ";
                mod_list += mod_id;
                if (!version.empty()) mod_list += "@" + version;
            }
            if (!mod_list.empty()) ImGui::TextWrapped("%s (%zu): %s", tr("mods", "模组"), deps["mods"].size(), mod_list.c_str());
        }
        const std::string order = deps.contains("order") ? join_string_array(deps["order"], " -> ") : std::string();
        ImGui::TextWrapped("%s: %s", tr("load order", "加载顺序"), order.empty() ? tr("(none)", "（无）") : order.c_str());
        if (deps.contains("load_order") && deps["load_order"].is_array() && !deps["load_order"].empty()) {
            std::string constraints;
            for (const auto& entry : deps["load_order"]) {
                if (!entry.is_object()) continue;
                const std::string mod_id = json_string(entry, "mod");
                if (mod_id.empty()) continue;
                const std::string after = entry.contains("after") ? join_string_array(entry["after"], ", ") : std::string();
                const std::string before = entry.contains("before") ? join_string_array(entry["before"], ", ") : std::string();
                if (!constraints.empty()) constraints += "; ";
                constraints += mod_id;
                if (!after.empty()) constraints += " " + std::string(tr("after", "后于")) + " " + after;
                if (!before.empty()) constraints += " " + std::string(tr("before", "先于")) + " " + before;
            }
            if (!constraints.empty()) ImGui::TextWrapped("%s: %s", tr("order constraints", "顺序约束"), constraints.c_str());
        }
        const bool no_edges = !deps.contains("edges") || !deps["edges"].is_array() || deps["edges"].empty();
        const bool no_conflicts = !deps.contains("conflicts") || !deps["conflicts"].is_array() || deps["conflicts"].empty();
        const bool no_issues = !deps.contains("issues") || !deps["issues"].is_array() || deps["issues"].empty();
        const bool no_errors = !deps.contains("errors") || !deps["errors"].is_array() || deps["errors"].empty();
        const bool no_warnings = !deps.contains("warnings") || !deps["warnings"].is_array() || deps["warnings"].empty();
        const bool no_cycles = !deps.contains("cycles") || !deps["cycles"].is_array() || deps["cycles"].empty();
        std::string empty_bits;
        auto add_empty_bit = [&](const char* en_text, const char* zh_text) {
            if (!empty_bits.empty()) empty_bits += " | ";
            empty_bits += tr(en_text, zh_text);
        };
        if (no_edges) add_empty_bit("edges: none", "依赖边：无");
        if (no_conflicts) add_empty_bit("conflicts: none", "冲突：无");
        if (no_issues && no_errors && no_warnings && no_cycles) add_empty_bit("issues: none", "问题：无");
        if (!empty_bits.empty()) ImGui::TextDisabled("%s", empty_bits.c_str());
        if (!no_edges) {
            ImGui::TextDisabled("%s:", tr("edges", "依赖边"));
            for (const auto& edge : deps["edges"]) {
                if (!edge.is_object()) continue;
                const std::string from = json_string(edge, "from");
                const std::string to = json_string(edge, "to");
                const std::string range = json_string(edge, "range");
                const bool optional = json_bool(edge, "optional", false);
                const bool installed = json_bool(edge, "installed", true);
                const bool satisfied = json_bool(edge, "satisfied", installed);
                const std::string installed_version = json_string(edge, "installed_version");
                const std::string issue = json_string(edge, "issue");
                const std::string tag = !installed ? "MISSING" : (satisfied ? "OK" : "UNSAT");
                const ImVec4 color = tag == "OK" ? diag_ok_color(state) : ((optional && tag == "MISSING") ? diag_warn_color(state) : diag_error_color(state));
                std::string line = "  " + from + " -> " + to;
                if (!range.empty()) line += " [" + range + "]";
                line += " " + tag;
                if (optional) line += tr(" (optional)", "（可选）");
                if (!installed_version.empty()) line += " @" + installed_version;
                if (!issue.empty()) line += " - " + issue;
                ImGui::PushStyleColor(ImGuiCol_Text, color);
                ImGui::TextWrapped("%s", line.c_str());
                ImGui::PopStyleColor();
            }
        }
        if (!no_conflicts) {
            ImGui::TextDisabled("%s:", tr("conflicts", "冲突"));
            for (const auto& conflict : deps["conflicts"]) {
                if (!conflict.is_object()) continue;
                const std::string from = json_string(conflict, "from");
                const std::string to = json_string(conflict, "to");
                const std::string range = json_string(conflict, "range");
                const bool installed = json_bool(conflict, "installed", false);
                const bool is_conflict = json_bool(conflict, "conflict", installed);
                std::string line = "  " + from + " vs " + to;
                if (!range.empty()) line += " [" + range + "]";
                line += is_conflict ? tr(" CONFLICT", " 冲突") : tr(" (not installed)", "（未安装）");
                if (installed) {
                    const std::string version = json_string(conflict, "installed_version");
                    if (!version.empty()) line += " @" + version;
                }
                ImGui::PushStyleColor(ImGuiCol_Text, is_conflict ? diag_error_color(state) : diag_warn_color(state));
                ImGui::TextWrapped("%s", line.c_str());
                ImGui::PopStyleColor();
            }
        }
        if (!no_issues) {
            ImGui::TextDisabled("%s:", tr("issues", "问题"));
            for (const auto& issue : deps["issues"]) {
                if (!issue.is_object()) continue;
                const std::string severity = json_string(issue, "severity", "error");
                const std::string code = json_string(issue, "code");
                const std::string message = json_string(issue, "message");
                const bool is_error = severity == "error";
                std::string line = "  [" + severity + "] ";
                if (!code.empty()) line += code + ": ";
                line += message;
                const std::string mod_field = json_string(issue, "mod");
                const std::string peer_field = json_string(issue, "peer");
                if (!mod_field.empty() && message.find(mod_field) == std::string::npos) line += " (mod=" + mod_field + ")";
                if (!peer_field.empty() && message.find(peer_field) == std::string::npos) line += " (peer=" + peer_field + ")";
                ImGui::PushStyleColor(ImGuiCol_Text, is_error ? diag_error_color(state) : diag_warn_color(state));
                ImGui::TextWrapped("%s", line.c_str());
                ImGui::PopStyleColor();
            }
        }
        if (!no_cycles) {
            for (const auto& cycle : deps["cycles"]) {
                std::string path;
                if (cycle.is_array()) path = join_string_array(cycle, " -> ");
                else if (cycle.is_string()) path = cycle.get<std::string>();
                if (path.empty()) continue;
                ImGui::PushStyleColor(ImGuiCol_Text, diag_error_color(state));
                ImGui::TextWrapped("%s: %s", tr("cycle", "循环依赖"), path.c_str());
                ImGui::PopStyleColor();
            }
        }
        // errors/warnings summary strings are derived from issues[] when present;
        // only fall back to them when the report has no structured issues.
        auto show_messages = [&](const char* key, const char* en_label, const char* zh_label, const ImVec4& color) {
            if (deps.contains("issues") && deps["issues"].is_array() && !deps["issues"].empty()) return;
            if (!deps.contains(key) || !deps[key].is_array() || deps[key].empty()) return;
            for (const auto& item : deps[key]) {
                if (!item.is_string()) continue;
                const std::string text = item.get<std::string>();
                ImGui::PushStyleColor(ImGuiCol_Text, color);
                ImGui::TextWrapped("%s: %s", tr(en_label, zh_label), text.c_str());
                ImGui::PopStyleColor();
            }
        };
        show_messages("errors", "error", "错误", diag_error_color(state));
        show_messages("warnings", "warning", "警告", diag_warn_color(state));
    }

    ImGui::EndChild();
}

// --------------------------------------------------------------------------- release review tab UI

// Join at most `limit` string items; `total` receives the full count so callers
// can append a "(+N more)" marker.
std::string join_limited(const json& value, const std::string& sep, size_t limit, size_t& total) {
    std::string out;
    total = 0;
    if (!value.is_array()) return out;
    for (const auto& item : value) {
        if (!item.is_string()) continue;
        ++total;
        if (total > limit) continue;
        if (!out.empty()) out += sep;
        out += item.get<std::string>();
    }
    return out;
}

ImVec4 release_risk_color(const AppState& state, const std::string& risk) {
    if (risk == "high") return diag_error_color(state);
    if (risk == "medium") return diag_warn_color(state);
    if (risk == "low") return diag_ok_color(state);
    return ImGui::GetStyleColorVec4(ImGuiCol_TextDisabled);
}

std::string release_mod_label(const json& mod, const std::string& fallback) {
    const std::string id = json_string(mod, "id", fallback);
    const std::string kind = json_string(mod, "kind");
    const std::string name = json_string(mod, "name");
    std::string label = id;
    if (!kind.empty()) label += " [" + kind + "]";
    if (!name.empty() && name != id) label += " - " + name;
    return label;
}

// Upstream `rmod_audit --json` hits shape: {risk: {category: ["file:line", ...]}}.
size_t audit_hit_count(const json& hits) {
    size_t count = 0;
    if (hits.is_object()) {
        for (auto risk = hits.begin(); risk != hits.end(); ++risk) {
            if (!risk.value().is_object()) continue;
            for (auto category = risk.value().begin(); category != risk.value().end(); ++category) {
                if (category.value().is_array()) count += category.value().size();
            }
        }
    } else if (hits.is_array()) {
        count = hits.size();
    }
    return count;
}

// Render audit hits high-risk first, capped so the Release tab stays readable;
// the full report is always available through `rmtool release` / Copy summary.
void draw_release_hits(AppState& state, const json& hits, size_t max_lines = 8, size_t max_locations = 6) {
    if (!hits.is_object()) return;
    std::vector<std::string> risk_order = {"high", "medium", "low"};
    for (auto it = hits.begin(); it != hits.end(); ++it) {
        if (std::find(risk_order.begin(), risk_order.end(), it.key()) == risk_order.end()) risk_order.push_back(it.key());
    }
    size_t lines = 0;
    size_t skipped_lines = 0;
    for (const std::string& risk : risk_order) {
        if (!hits.contains(risk) || !hits[risk].is_object()) continue;
        for (auto category = hits[risk].begin(); category != hits[risk].end(); ++category) {
            if (!category.value().is_array() || category.value().empty()) continue;
            if (lines >= max_lines) {
                ++skipped_lines;
                continue;
            }
            ++lines;
            size_t total = 0;
            const std::string locations = join_limited(category.value(), ", ", max_locations, total);
            std::string line = "  [" + risk + "] " + category.key() + ": " + locations;
            if (total > max_locations) line += " (+" + std::to_string(total - max_locations) + " " + tr("more", "条未显示") + ")";
            ImGui::PushStyleColor(ImGuiCol_Text, release_risk_color(state, risk));
            ImGui::TextWrapped("%s", line.c_str());
            ImGui::PopStyleColor();
        }
    }
    if (skipped_lines) {
        ImGui::TextDisabled("  (+%zu %s)", skipped_lines, tr("more category lines; see the CLI report", "个分类未显示；详见 CLI 报告"));
    }
}

void draw_release_messages(AppState& state, const char* en_label, const char* zh_label, const json& list, bool is_error, size_t limit = 12) {
    if (!list.is_array()) return;
    size_t shown = 0;
    size_t total = 0;
    for (const auto& item : list) {
        if (!item.is_string()) continue;
        ++total;
        if (shown >= limit) continue;
        ++shown;
        ImGui::PushStyleColor(ImGuiCol_Text, is_error ? diag_error_color(state) : diag_warn_color(state));
        ImGui::TextWrapped("%s: %s", tr(en_label, zh_label), item.get<std::string>().c_str());
        ImGui::PopStyleColor();
    }
    if (total > shown) ImGui::TextDisabled("  (+%zu %s)", total - shown, tr("more; see the CLI report", "条未显示；详见 CLI 报告"));
}

void draw_release_string_list(AppState& state, const char* en_label, const char* zh_label, const json& list, const ImVec4& color,
                              size_t limit = 10) {
    if (!list.is_array() || list.empty()) return;
    size_t total = 0;
    const std::string joined = join_limited(list, ", ", limit, total);
    if (joined.empty()) return;
    std::string line = std::string(tr(en_label, zh_label)) + " (" + std::to_string(total) + "): " + joined;
    if (total > limit) line += " (+" + std::to_string(total - limit) + " " + tr("more", "条未显示") + ")";
    ImGui::PushStyleColor(ImGuiCol_Text, color);
    ImGui::TextWrapped("%s", line.c_str());
    ImGui::PopStyleColor();
}

void draw_release_issue(AppState& state, const json& issue) {
    if (!issue.is_object()) return;
    const std::string severity = json_string(issue, "severity", "error");
    const std::string code = json_string(issue, "code");
    const std::string message = json_string(issue, "message");
    const std::string mod = json_string(issue, "mod");
    const std::string peer = json_string(issue, "peer");
    std::string line = "  [" + severity + "] ";
    if (!code.empty()) line += code + ": ";
    line += message;
    if (!mod.empty() && message.find(mod) == std::string::npos) line += " (mod=" + mod + ")";
    if (!peer.empty() && message.find(peer) == std::string::npos) line += " (peer=" + peer + ")";
    ImGui::PushStyleColor(ImGuiCol_Text, severity == "error" ? diag_error_color(state) : diag_warn_color(state));
    ImGui::TextWrapped("%s", line.c_str());
    ImGui::PopStyleColor();
}

// One-line section heading: blue label | colored status | gray counts.  Keeps
// the five checks compact on 1360x860 so the manual checklist stays visible.
void release_section_line(AppState& state, const char* label, const std::string& status, const ImVec4& status_color, const std::string& details) {
    ImGui::TextColored(diag_info_color(state), "%s", label);
    ImGui::SameLine();
    ImGui::TextDisabled("|");
    ImGui::SameLine();
    ImGui::TextColored(status_color, "%s", status.c_str());
    if (!details.empty()) {
        ImGui::SameLine();
        ImGui::TextDisabled("| %s", details.c_str());
    }
}

// Plain-text summary for the Copy summary button (English tokens so it can be
// pasted into issues/PRs regardless of the UI language).
std::string release_summary(const AppState& state) {
    const json& report = state.release_result;
    if (!report.is_object()) return {};
    const json& mod = json_field(report, "mod");
    const json& checks = json_field(report, "checks");
    const bool ok = json_bool(report, "ok", false);
    std::string out = "Release review: " + release_mod_label(mod, "(unknown mod)") + "\n";
    out += "ready: " + std::string(ok ? "yes" : "no") + " (ok=" + (ok ? "true" : "false") + ", mode=" + json_string(report, "mode", "report") +
           ", rc=" + std::to_string(state.release_exit_code) + ")\n";
    out += "version " + json_string(mod, "version", "?") + " | api " + json_string(mod, "api", "?") + " | game " +
           json_string(mod, "game", "?") + " | risk " + json_string(mod, "risk", "?") + "\n";
    const std::string dir = json_string(mod, "dir");
    if (!dir.empty()) out += "dir: " + dir + "\n";
    const json& check = json_field(checks, "check");
    out += std::string("check: ") + (json_bool(check, "ok", false) ? "OK" : "errors") + " (errors=" + std::to_string(json_array_size(check, "errors")) +
           ", warnings=" + std::to_string(json_array_size(check, "warnings")) + ")\n";
    const json& audit = json_field(checks, "audit");
    out += "audit: risk " + json_string(audit, "risk", json_string(mod, "risk", "?")) + " (hits=" + std::to_string(audit_hit_count(json_field(audit, "hits"))) +
           ", errors=" + std::to_string(json_array_size(audit, "errors")) + ", warnings=" + std::to_string(json_array_size(audit, "warnings")) + ")\n";
    const json& inspect = json_field(checks, "inspect");
    out += std::string("inspect: ") + (json_bool(inspect, "ok", false) ? "OK" : "errors") + " (errors=" + std::to_string(json_array_size(inspect, "errors")) +
           ", warnings=" + std::to_string(json_array_size(inspect, "warnings")) + ")\n";
    const json& locale = json_field(checks, "locale");
    if (json_bool(locale, "applicable", false)) {
        const std::string langs = join_string_array(json_field(locale, "languages"), ", ");
        out += std::string("locale: ") + (json_bool(locale, "ok", false) ? "OK" : "issues") + " (languages=" + (langs.empty() ? "(none)" : langs) +
               ", missing=" + std::to_string(json_array_size(locale, "missing")) + ", empty=" + std::to_string(json_array_size(locale, "empty")) +
               ", errors=" + std::to_string(json_array_size(locale, "errors")) + ", warnings=" + std::to_string(json_array_size(locale, "warnings")) + ")\n";
    } else {
        out += "locale: not applicable\n";
    }
    const json& deps = json_field(checks, "deps");
    const std::string order = join_string_array(json_field(deps, "order"), " -> ");
    out += std::string("deps: ") + (json_bool(deps, "ok", false) ? "OK" : "issues") + " (issues=" + std::to_string(json_array_size(deps, "issues")) +
           ", errors=" + std::to_string(json_array_size(deps, "errors")) + ", warnings=" + std::to_string(json_array_size(deps, "warnings")) +
           ", order=" + (order.empty() ? "(none)" : order) + ")\n";
    out += "errors: " + std::to_string(json_array_size(report, "errors")) + " | warnings: " + std::to_string(json_array_size(report, "warnings")) + "\n";
    auto append_items = [&out](const char* prefix, const json& list) {
        if (!list.is_array()) return;
        for (const auto& item : list) {
            if (item.is_string()) out += std::string(prefix) + item.get<std::string>() + "\n";
        }
    };
    append_items("  error: ", json_field(report, "errors"));
    append_items("  warning: ", json_field(report, "warnings"));
    const json& checklist = json_field(report, "manual_checklist");
    if (checklist.is_array() && !checklist.empty()) {
        out += "manual checklist:\n";
    append_items("  [ ] ", checklist);
    }
    return out;
}

// --------------------------------------------------------------------------- release distribution / CI UI

// Framed collapsible header for the Release tab's distribution/CI sections
// (same interaction pattern as the Ports forms).  Default open so the action
// buttons are visible at 1360x860; the parent `release-dist` child scrolls when
// results/YAML are shown.  NoTreePushOnOpen means no TreePop is needed.
bool release_section_header(const char* id, const char* title) {
    ImGui::PushID(id);
    const ImGuiTreeNodeFlags flags = ImGuiTreeNodeFlags_DefaultOpen | ImGuiTreeNodeFlags_Framed | ImGuiTreeNodeFlags_AllowOverlap |
                                     ImGuiTreeNodeFlags_NoAutoOpenOnLog | ImGuiTreeNodeFlags_NoTreePushOnOpen;
    const bool open = ImGui::TreeNodeEx("##header", flags, "%s", title);
    ImGui::PopID();
    return open;
}

// Right-align up to three action buttons (labels[i] == nullptr ends the list)
// plus an optional trailing checkbox on the current section header row.
// Returns a bitmask: bit 0..2 = button i pressed, bit 3 = checkbox changed.
// Controls stay clickable while the section is collapsed (AllowOverlap).
int release_header_controls(const char* const labels[3], const char* const tips[3], bool* checkbox_value, const char* checkbox_label,
                            const char* checkbox_tip) {
    const ImGuiStyle& style = ImGui::GetStyle();
    float total = 0.0f;
    int count = 0;
    for (int i = 0; i < 3 && labels[i]; ++i) {
        total += ImGui::CalcTextSize(labels[i]).x + style.FramePadding.x * 2.0f;
        if (count) total += style.ItemSpacing.x;
        ++count;
    }
    if (checkbox_label) {
        if (count) total += style.ItemSpacing.x;
        total += ImGui::GetFrameHeight() + style.ItemInnerSpacing.x + ImGui::CalcTextSize(checkbox_label).x;
    }
    ImGui::SameLine();
    const float avail = ImGui::GetContentRegionAvail().x;
    if (avail > total) ImGui::SetCursorPosX(ImGui::GetCursorPosX() + (avail - total));
    int pressed = 0;
    for (int i = 0; i < count; ++i) {
        if (i) ImGui::SameLine();
        if (ImGui::Button(labels[i])) pressed |= (1 << i);
        if (ImGui::IsItemHovered() && tips[i]) ImGui::SetTooltip("%s", tips[i]);
    }
    if (checkbox_label) {
        if (count) ImGui::SameLine();
        if (ImGui::Checkbox(checkbox_label, checkbox_value)) pressed |= (1 << 3);
        if (ImGui::IsItemHovered() && checkbox_tip) ImGui::SetTooltip("%s", checkbox_tip);
    }
    return pressed;
}

// ---- Index: build <pack_out parent>/index.json via `rmtool index --json` ----
void draw_release_index_section(AppState& state) {
    const bool open = release_section_header("release-index", tr("Index (rmtool index)", "索引（rmtool index）"));
    const char* labels[3] = {tr("Build index", "生成索引"), tr("Open output folder", "打开输出目录"), nullptr};
    const char* tips[3] = {
        tr("Run `rmtool index <pack_out parent dir> --relink ... [--sign-key KEY] [--sig-out FILE] [--pub ...] [--force] --json`; writes <out dir>/index.json and, with Signing key, a detached Ed25519 signature (default <out>/index.json.sig). Explicit click only; an existing index/signature is refused unless --force is checked.",
           "运行 `rmtool index <pack_out 父目录> --relink ... [--sign-key 私钥] [--sig-out 签名文件] [--pub ...] [--force] --json`；写入 <输出目录>/index.json，并在设置签名私钥时写入分离式 Ed25519 签名（默认 <out>/index.json.sig）。仅点击触发；已有索引/签名且未勾选 --force 时由 CLI 拒绝。"),
        tr("Open the Pack output folder (created if missing) in the system file manager",
           "在系统文件管理器中打开打包输出目录（不存在时创建）"),
        nullptr};
    const int pressed = release_header_controls(
        labels, tips, &state.release_index_force, tr("Overwrite existing index.json (--force)", "覆盖已有 index.json（--force）"),
        tr("Pass --force to `rmtool index`: overwrite an existing <out dir>/index.json and signature; without a Signing key a stale sibling <out>.sig is removed so an old signature cannot look valid for the new index (ignored for a new index)",
           "向 `rmtool index` 传 --force：覆盖已存在的 <输出目录>/index.json 与签名；未设置签名私钥时会删除旧的同目录 <out>.sig，避免旧签名被误认为对应新索引（新索引时无影响）"));
    if (pressed & 1) run_release_index(state);
    if (pressed & 2) open_pack_output_folder(state);
    if (!open) return;
    const std::string out_dir = pack_output_dir(state);
    const std::string index_path = derived_index_path(out_dir);
    const std::string derived_sig = derived_index_sig_path(out_dir);
    const std::string pub = trim_copy(state.pack_pub);
    const std::string sign_raw = trim_copy(state.release_index_sign_key);
    const std::string sig_out_raw = trim_copy(state.release_index_sig_out);
    const bool pack_key_available = !trim_copy(state.pack_key).empty();

    // Signing options (independent fields; empty Signing key = unsigned; empty
    // Signature output = CLI default <out>/index.json.sig).
    ImGui::TextUnformatted(tr("Signing key (--sign-key)", "签名私钥（--sign-key）"));
    ImGui::SameLine();
    ImGui::SetNextItemWidth(190);
    ImGui::InputTextWithHint("##release-index-sign-key", tr("ed25519.key PEM (empty = no signature)", "ed25519.key PEM（留空 = 不签名）"),
                             &state.release_index_sign_key);
    if (ImGui::IsItemHovered()) {
        ImGui::SetTooltip("%s",
                          tr("Optional Ed25519 private key PEM passed as `--sign-key` to `rmtool index` on Build index; empty = unsigned index (no --sign-key). The Pack key is not reused implicitly: click Use Pack key or browse. Signing needs the Python `cryptography` package.",
                             "可选的 Ed25519 私钥 PEM，点击“生成索引”时作为 `--sign-key` 传给 `rmtool index`；留空 = 不签名（不传 --sign-key）。不会自动复用打包页私钥：请点击“使用打包页私钥”或浏览选择。签名需要 Python `cryptography`。"));
    }
    ImGui::SameLine();
    if (ImGui::Button("...##release-index-sign-key-pick")) pick_file_target(state, DialogTarget::ReleaseSignKey, state.release_index_sign_key);
    if (ImGui::IsItemHovered()) {
        ImGui::SetTooltip("%s", tr("Choose the Ed25519 private key PEM for --sign-key", "选择用于 --sign-key 的 Ed25519 私钥 PEM"));
    }
    ImGui::SameLine();
    ImGui::BeginDisabled(!pack_key_available);
    if (ImGui::Button(tr("Use Pack key", "使用打包页私钥"))) {
        state.release_index_sign_key = state.pack_key;
        state.status = "signing key copied from Pack tab";
        append_log(state, "[index] signing key set from Pack tab: " + state.pack_key);
    }
    ImGui::EndDisabled();
    if (ImGui::IsItemHovered(ImGuiHoveredFlags_AllowWhenDisabled)) {
        ImGui::SetTooltip("%s", pack_key_available
                                  ? tr("Copy the Pack tab signing key path into Signing key (does not run anything; --sign-key is only passed on Build index)",
                                       "把“打包”页的签名私钥路径复制到签名私钥（不会执行；仅点击“生成索引”时才传 --sign-key）")
                                  : tr("Set a signing key in the Pack tab (Keygen or Signing key field) first",
                                       "请先在“打包”页设置签名私钥（生成密钥或填写签名私钥）"));
    }
    ImGui::SameLine(0.0f, 16.0f);
    ImGui::TextUnformatted(tr("Signature output (--sig-out)", "签名输出（--sig-out）"));
    ImGui::SameLine();
    ImGui::SetNextItemWidth(205);
    ImGui::InputTextWithHint("##release-index-sig-out", derived_sig.c_str(), &state.release_index_sig_out);
    if (ImGui::IsItemHovered()) {
        ImGui::SetTooltip("%s",
                          tr("Optional detached signature path passed as `--sig-out` to `rmtool index` only when non-empty (requires Signing key). Empty = CLI default <out>/index.json.sig (shown as the hint). Relative paths resolve from the current directory. `--sig-out` only overrides the path; signing needs Signing key.",
                             "可选的分离签名输出路径；仅非空时作为 `--sig-out` 传给 `rmtool index`（需同时设置签名私钥）。留空 = CLI 默认 <out>/index.json.sig（即占位提示）。相对路径按当前目录解析。`--sig-out` 只覆盖输出路径，签名仍需设置签名私钥。"));
    }
    ImGui::SameLine();
    if (ImGui::Button("...##release-index-sig-out-pick")) {
        pick_save_target(state, DialogTarget::ReleaseSigOut, sig_out_raw.empty() ? derived_sig : abs_from_cwd(sig_out_raw).u8string());
    }
    if (ImGui::IsItemHovered()) {
        ImGui::SetTooltip("%s", tr("Choose where the detached index signature is written (--sig-out)", "选择索引签名输出文件（--sig-out）"));
    }

    const bool orphan_sig_out = sign_raw.empty() && !sig_out_raw.empty();
    ImGui::PushStyleColor(ImGuiCol_Text, orphan_sig_out ? diag_warn_color(state) : ImGui::GetStyleColorVec4(ImGuiCol_TextDisabled));
    std::string info = std::string(tr("out dir", "输出目录")) + ": " + out_dir + "  |  " + tr("index", "索引") + ": " + index_path;
    if (!pub.empty()) info += "  |  --pub: " + pub;
    if (!sign_raw.empty()) {
        info += "  |  --sign-key: " + abs_from_cwd(sign_raw).u8string();
        info += "  |  --sig-out: " + (sig_out_raw.empty() ? derived_sig : abs_from_cwd(sig_out_raw).u8string());
    } else if (orphan_sig_out) {
        info += "  |  --sig-out requires --sign-key (set Signing key or clear Signature output)";
    }
    ImGui::TextWrapped("%s", info.c_str());
    ImGui::PopStyleColor();
    if (state.release_index_ran) {
        ImGui::TextColored(state.release_index_ok ? diag_ok_color(state) : diag_error_color(state), "%s", state.release_index_log.c_str());
        if (!state.release_index_output.empty()) {
            ImGui::BeginChild("release-index-output", ImVec2(0, 84), true);
            ImGui::TextUnformatted(state.release_index_output.c_str());
            ImGui::EndChild();
        }
    }
}

// ---- Install from index: `rmtool install ... --dest <game>/runtime_mods ----
void draw_release_install_section(AppState& state) {
    const bool open = release_section_header("release-install", tr("Install from index (rmtool install)", "从索引安装（rmtool install）"));
    const char* labels[3] = {tr("Install dry-run", "安装预检"), tr("Install", "安装"), nullptr};
    const char* tips[3] = {
        tr("Run `rmtool install <index> <mod id> --relink ... --dest <game>/runtime_mods [--index-sig FILE] [--pub ...] [--force] --dry-run --json`: validates index/archive/signature (including a signed index when --index-sig is passed) and reports the planned target; writes nothing.",
           "运行 `rmtool install <索引> <模组 ID> --relink ... --dest <游戏根>/runtime_mods [--index-sig 签名] [--pub ...] [--force] --dry-run --json`：校验索引/归档/签名（传入 --index-sig 时含索引签名）并报告目标，不写文件。"),
        tr("Run `rmtool install ... --dest <game>/runtime_mods [--index-sig FILE] [--pub ...] --json`: verifies, installs into runtime_mods and re-checks the installed target. Needs Game root (Run tab); an existing target needs --force. Explicit click only.",
           "运行 `rmtool install ... --dest <游戏根>/runtime_mods [--index-sig 签名] [--pub ...] --json`：校验后安装到 runtime_mods 并复检目标。需在“运行”页设置游戏根目录；已有目标需 --force。仅点击触发。"),
        nullptr};
    const int pressed = release_header_controls(
        labels, tips, &state.release_install_force, tr("Overwrite installed target (--force)", "覆盖已安装目标（--force）"),
        tr("Pass --force to `rmtool install` so an existing <game>/runtime_mods/<mod id> target is replaced (old files may be overwritten; see the CLI report for details)",
           "向 `rmtool install` 传 --force 以覆盖已存在的 <游戏根>/runtime_mods/<模组 ID> 目标（旧文件可能被覆盖；详见 CLI 报告）"));
    if (pressed & 1) run_release_install(state, true);
    if (pressed & 2) run_release_install(state, false);
    if (!open) return;
    const std::string cwd = current_cwd();
    const std::string mod_id = current_mod_id(state);
    const std::string out_dir = pack_output_dir(state);
    const std::string derived = derived_index_path(out_dir);
    const std::string index_path = resolve_install_index(state.release_install_index, out_dir, cwd);
    const std::string sibling_sig = derived_signature_path(index_path);
    const std::string pub_raw = trim_copy(state.pack_pub);
    std::error_code sig_ec;
    const bool sibling_exists = !sibling_sig.empty() && fs::is_regular_file(fs::u8path(sibling_sig), sig_ec);
    const std::string sig_field = trim_copy(state.release_install_sig);
    const std::string dest = install_dest_dir(state.game_dir, cwd);
    const std::string target = install_target_dir(dest, mod_id);
    ImGui::SetNextItemWidth(420);
    ImGui::InputTextWithHint("##release-install-index", derived.c_str(), &state.release_install_index);
    if (ImGui::IsItemHovered()) {
        ImGui::SetTooltip("%s", tr("Index path; empty = derived <pack out dir>/index.json. Relative paths resolve from the current directory. The CLI resolves and validates the file.",
                                   "索引路径；留空 = 派生的 <打包输出目录>/index.json。相对路径相对当前目录。文件由 CLI 解析并校验。"));
    }
    ImGui::SameLine();
    ImGui::TextDisabled("%s", tr("(empty = derived index.json)", "（留空 = 派生的 index.json）"));
    ImGui::TextUnformatted(tr("Index signature", "索引签名"));
    ImGui::SameLine();
    ImGui::SetNextItemWidth(340);
    ImGui::InputTextWithHint("##release-install-sig",
                             tr("<index>.sig (empty = auto when present + Pack pub)", "<index>.sig（留空 = 存在且已设 Pack 公钥时自动验证）"),
                             &state.release_install_sig);
    if (ImGui::IsItemHovered()) {
        ImGui::SetTooltip("%s",
                          tr("Optional detached Ed25519 index signature passed as `--index-sig` only when non-empty (requires the Pack public key `--pub`; the CLI verifies it over the exact INDEX bytes before parsing or writing). Empty = use an existing sibling <index>.sig automatically only when the Pack public key is set; otherwise no --index-sig is passed (index signature not verified). To skip an unwanted auto-verification, remove/rename the sibling .sig or clear the Pack public key. A signed index build prefills this field with the reported signature path; edit or clear it freely. Relative paths resolve from the current directory.",
                             "可选的分离式 Ed25519 索引签名；仅非空时作为 `--index-sig` 传入（需要 Pack 公钥 `--pub`；CLI 在解析/写入前按 INDEX 原始字节验证）。留空 = 仅当已设置 Pack 公钥且存在同目录 <index>.sig 时自动验证；否则不传 --index-sig（不验证索引签名）。如需跳过自动验证，可删除/重命名同目录 .sig 或清空 Pack 公钥。签名生成索引成功后会用报告中的签名路径自动填入此字段；可自由修改/清空。相对路径按当前目录解析。"));
    }
    ImGui::SameLine();
    if (ImGui::Button("...##release-install-sig-pick")) pick_file_target(state, DialogTarget::ReleaseIndexSig, state.release_install_sig);
    if (ImGui::IsItemHovered()) {
        ImGui::SetTooltip("%s", tr("Choose the detached index signature file (--index-sig)", "选择分离式索引签名文件（--index-sig）"));
    }
    ImGui::SameLine();
    std::string sig_hint;
    ImVec4 sig_hint_color = ImGui::GetStyleColorVec4(ImGuiCol_TextDisabled);
    if (!sig_field.empty()) {
        if (pub_raw.empty()) {
            sig_hint = tr("(explicit --index-sig; needs Pack public key --pub)", "（显式 --index-sig；需设置 Pack 公钥 --pub）");
            sig_hint_color = diag_warn_color(state);
        } else {
            sig_hint = tr("(explicit --index-sig)", "（显式 --index-sig）");
        }
    } else if (!pub_raw.empty() && sibling_exists) {
        sig_hint = tr("(empty = auto: <index>.sig)", "（留空 = 自动使用 <index>.sig）");
    } else if (!pub_raw.empty()) {
        sig_hint = tr("(empty = none; no <index>.sig found)", "（留空 = 不验证；未找到 <index>.sig）");
    } else if (sibling_exists) {
        sig_hint = tr("(empty = none; set Pack public key --pub to verify <index>.sig)", "（留空 = 不验证；设置 Pack 公钥 --pub 可验证 <index>.sig）");
        sig_hint_color = diag_warn_color(state);
    } else {
        sig_hint = tr("(empty = none; no --index-sig)", "（留空 = 不验证；不传 --index-sig）");
    }
    ImGui::PushStyleColor(ImGuiCol_Text, sig_hint_color);
    ImGui::TextUnformatted(sig_hint.c_str());
    ImGui::PopStyleColor();
    ImGui::PushStyleColor(ImGuiCol_Text, ImGui::GetStyleColorVec4(ImGuiCol_TextDisabled));
    if (mod_id.empty()) {
        ImGui::TextWrapped("%s: %s  |  %s", tr("index", "索引"), index_path.c_str(),
                           tr("select a mod in the left panel to install (mod id comes from mod.ini or the release report)",
                              "请先在左侧选择模组（模组 ID 来自 mod.ini 或发布报告）"));
    } else {
        if (target.empty()) {
            ImGui::TextWrapped("%s: %s  |  %s: %s  |  %s: %s", tr("mod", "模组"), mod_id.c_str(), tr("index", "索引"), index_path.c_str(),
                               tr("target", "目标"),
                               tr("(set Game root in the Run tab first; dest = <game>/runtime_mods)",
                                  "（请先在“运行”页设置游戏根目录；dest = <游戏根>/runtime_mods）"));
        } else {
            ImGui::TextWrapped("%s: %s  |  %s: %s  |  %s: %s  (%s)", tr("mod", "模组"), mod_id.c_str(), tr("index", "索引"),
                               index_path.c_str(), tr("target", "目标"), target.c_str(),
                               tr("dest = <game>/runtime_mods", "dest = <游戏根>/runtime_mods"));
        }
    }
    ImGui::PopStyleColor();
    if (state.release_install_ran) {
        ImGui::TextColored(state.release_install_ok ? diag_ok_color(state) : diag_error_color(state), "%s", state.release_install_log.c_str());
        if (!state.release_install_output.empty()) {
            ImGui::BeginChild("release-install-output", ImVec2(0, 96), true);
            ImGui::TextUnformatted(state.release_install_output.c_str());
            ImGui::EndChild();
        }
    }
}

// ---- Author CI: preview (--dry-run) / write workflow / copy YAML ----
void draw_release_ci_section(AppState& state) {
    const bool open = release_section_header("release-ci", tr("Author CI (rmtool ci init)", "作者 CI（rmtool ci init）"));
    const char* labels[3] = {tr("Preview workflow", "预览工作流"), tr("Write workflow", "写入工作流"), tr("Copy YAML", "复制 YAML")};
    const char* tips[3] = {
        tr("Run `rmtool ci init <repo> --relink-ref <ref> --dry-run --json` and show the generated GitHub Actions YAML without writing anything",
           "运行 `rmtool ci init <仓库> --relink-ref <ref> --dry-run --json`，只显示生成的 GitHub Actions YAML，不写文件"),
        tr("Run `rmtool ci init <repo> --relink-ref <ref> [--force] --json`: writes <repo>/.github/workflows/rm-mod.yml. Explicit click only; an existing workflow needs Force overwrite (--force).",
           "运行 `rmtool ci init <仓库> --relink-ref <ref> [--force] --json`：写入 <仓库>/.github/workflows/rm-mod.yml。仅点击触发；已有工作流需勾选“强制覆盖（--force）”。"),
        tr("Copy the previewed/written workflow YAML to the clipboard (run Preview workflow first)",
           "把预览/写入的工作流 YAML 复制到剪贴板（请先运行“预览工作流”）")};
    const int pressed = release_header_controls(labels, tips, nullptr, nullptr, nullptr);
    if (pressed & 1) run_author_ci(state, true);
    if (pressed & 2) run_author_ci(state, false);
    if (pressed & 4) {
        if (state.release_ci_workflow.empty()) {
            state.status = "ci nothing to copy";
            append_log(state, "[ci] no workflow YAML to copy; run Preview workflow first");
        } else {
            ImGui::SetClipboardText(state.release_ci_workflow.c_str());
            state.status = "ci YAML copied";
            append_log(state, "[ci] copied workflow YAML (" + std::to_string(state.release_ci_workflow.size()) + " chars, target " +
                                  (state.release_ci_path.empty() ? std::string("(unknown)") : state.release_ci_path) + ")");
        }
    }
    if (!open) return;
    ImGui::SetNextItemWidth(360);
    ImGui::InputTextWithHint("##release-ci-repo", tr("mod repository folder (git repo root or mod dir)", "模组仓库目录（git 仓库根或模组目录）"), &state.release_ci_repo);
    if (ImGui::IsItemHovered()) {
        ImGui::SetTooltip("%s", tr("Mod repository path passed to `rmtool ci init`: a git repository root (or a mod directory inside one) containing mod.ini; relative paths resolve from the current directory. Empty is rejected before running.",
                                   "传给 `rmtool ci init` 的模组仓库路径：含 mod.ini 的 git 仓库根（或其子目录模组）；相对路径相对当前目录。为空时在运行前拒绝。"));
    }
    ImGui::SameLine();
    if (ImGui::Button("...##release-ci-repo-pick")) pick_folder(state, DialogTarget::CiRepo);
    if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", tr("Choose the mod repository folder", "选择模组仓库目录"));
    ImGui::SameLine();
    ImGui::TextUnformatted(tr("Relink ref", "Relink ref"));
    ImGui::SameLine();
    ImGui::SetNextItemWidth(130);
    ImGui::InputTextWithHint("##release-ci-ref", "master", &state.release_ci_ref);
    if (ImGui::IsItemHovered()) {
        ImGui::SetTooltip("%s", tr("Branch, tag or commit of the public MHGUXX-Relink SDK cloned by the workflow (--relink-ref; default master when empty)",
                                   "工作流克隆公开 MHGUXX-Relink SDK 的分支/标签/提交（--relink-ref；留空时 CLI 默认 master）"));
    }
    ImGui::SameLine();
    ImGui::Checkbox(tr("Force overwrite (--force)", "强制覆盖（--force）"), &state.release_ci_force);
    if (ImGui::IsItemHovered()) {
        ImGui::SetTooltip("%s", tr("Pass --force when writing so an existing .github/workflows/rm-mod.yml is overwritten (not passed to Preview)",
                                   "写入时传 --force 以覆盖已存在的 .github/workflows/rm-mod.yml（预览不传）"));
    }
    if (!state.release_ci_log.empty() && state.release_ci_ran) {
        const bool ok = state.release_ci_error.empty() && !state.release_ci_workflow.empty();
        ImGui::TextColored(ok ? diag_ok_color(state) : diag_error_color(state), "%s", state.release_ci_log.c_str());
    }
    if (!state.release_ci_workflow.empty()) {
        ImGui::BeginChild("release-ci-yaml", ImVec2(0, 120), true);
        ImGui::TextUnformatted(state.release_ci_workflow.c_str());
        ImGui::EndChild();
    }
}

void draw_release_tab(AppState& state) {
    const bool has_mod = state.selected >= 0 && state.selected < static_cast<int>(state.mods.size());
    std::string mod;
    if (!has_mod) {
        ImGui::TextWrapped("%s", tr("Select a mod in the left panel to review its release readiness. The distribution and CI sections below still work (Install needs a mod id).",
                                    "请先在左侧选择一个模组，再运行发布检查。下方分发与 CI 分区仍可使用（安装需要模组 ID）。"));
    } else {
        mod = state.mods[state.selected];
        // load_manifest()/save reset release_mod; opening or switching to this tab
        // for a mod runs the read-only review once (same lazy pattern as Diagnostics).
        if (state.release_mod != mod) run_release_review(state);

        if (ImGui::Button(tr("Run release review", "运行发布检查"))) run_release_review(state);
        if (ImGui::IsItemHovered()) {
            ImGui::SetTooltip("%s", tr("Run `rmtool release <mod> --report-only --json` for this mod (read-only; no archive or files are written)",
                                       "对当前模组运行 `rmtool release <mod> --report-only --json`（只读；不生成归档或写入文件）"));
        }
        ImGui::SameLine();
        const bool has_report = state.release_result.is_object();
        ImGui::BeginDisabled(!has_report);
        if (ImGui::Button(tr("Copy summary", "复制摘要"))) {
            const std::string summary = release_summary(state);
            ImGui::SetClipboardText(summary.c_str());
            append_log(state, "[release] summary copied (" + std::to_string(summary.size()) + " chars)");
            state.status = "release summary copied";
        }
        ImGui::EndDisabled();
        if (ImGui::IsItemHovered(ImGuiHoveredFlags_AllowWhenDisabled)) {
            ImGui::SetTooltip("%s", tr("Copy the review result as plain text", "把检查结果复制为纯文本"));
        }
        ImGui::SameLine();
        ImGui::TextDisabled("%s", tr("report-only; packing stays in the Pack tab", "仅报告；打包仍在“打包”页"));
        ImGui::PushStyleColor(ImGuiCol_Text, ImGui::GetStyleColorVec4(ImGuiCol_TextDisabled));
        ImGui::TextWrapped("%s: %s", tr("selected mod", "当前模组"), mod.c_str());
        ImGui::PopStyleColor();
    }
    ImGui::Separator();
    // Upper region: existing read-only release review (scrolls).  Lower region:
    // distribution/CI sections (scrolls when command output or YAML is shown).
    // Both fit at 1360x860; the split keeps the action buttons on screen.  The
    // lower region is a little taller than before so the signing options row
    // (Signing key / Signature output) and the Index signature row stay visible
    // together with all three default-open sections at 1360x860; it scrolls when
    // results/YAML are shown.
    const ImGuiStyle& style = ImGui::GetStyle();
    const float avail_y = ImGui::GetContentRegionAvail().y;
    const float dist_h = std::min(340.0f, std::max(190.0f, avail_y * 0.455f));
    const float review_h = std::max(80.0f, avail_y - dist_h - 24.0f);
    if (has_mod) {
        ImGui::BeginChild("release-scroll", ImVec2(0, review_h), false);
    }

    if (!state.release_ran) {
        ImGui::TextDisabled("%s", tr("Not run yet.", "尚未运行。"));
    } else if (!state.release_result.is_object()) {
        ImGui::TextColored(diag_error_color(state), "%s",
                           state.release_available
                               ? tr("release review failed; see log.", "发布检查运行失败，见日志。")
                               : tr("release command unavailable (rmtool release is not wired in this CLI yet); see log.",
                                    "release 命令不可用（本 CLI 尚未接入 rmtool release）；见日志。"));
        if (!state.release_error.empty()) ImGui::TextWrapped("%s", cli_error_summary(state.release_error).c_str());
    } else {
        const json& report = state.release_result;
        const json& report_mod = json_field(report, "mod");
        const json& checks = json_field(report, "checks");
        const bool ok = json_bool(report, "ok", false);
        const std::string mode = json_string(report, "mode", "report");
        const std::string risk = json_string(report_mod, "risk", json_string(json_field(checks, "audit"), "risk"));
        const size_t aggregate_errors = json_array_size(report, "errors");
        const size_t aggregate_warnings = json_array_size(report, "warnings");

        // Overall readiness + identity/risk.
        ImGui::TextColored(ok ? diag_ok_color(state) : diag_error_color(state), "%s", ok ? tr("Release ready", "发布就绪") : tr("Release not ready", "发布未就绪"));
        ImGui::SameLine();
        ImGui::TextDisabled("ok=%s | mode=%s | rc=%d | %s=%zu %s=%zu", ok ? "true" : "false", mode.c_str(), state.release_exit_code,
                            tr("errors", "错误"), aggregate_errors, tr("warnings", "警告"), aggregate_warnings);
        ImGui::TextWrapped("%s: %s | %s %s | api %s | game %s", tr("mod", "模组"), release_mod_label(report_mod, fs::u8path(mod).filename().u8string()).c_str(),
                           tr("version", "版本"), json_string(report_mod, "version", "?").c_str(), json_string(report_mod, "api", "?").c_str(),
                           json_string(report_mod, "game", "?").c_str());
        ImGui::TextColored(release_risk_color(state, risk), "%s: %s", tr("risk", "风险"), risk.empty() ? "?" : risk.c_str());
        ImGui::SameLine();
        // The selected-mod line above already shows the path; keep the archive
        // state on the risk line instead of spending a row on it.
        const json& archive = json_field(report, "archive");
        ImGui::PushStyleColor(ImGuiCol_Text, ImGui::GetStyleColorVec4(ImGuiCol_TextDisabled));
        if (archive.is_object()) {
            std::string line = std::string("| ") + tr("archive", "归档") + ": " + json_string(archive, "path");
            if (archive.contains("size") && archive["size"].is_number_integer()) line += " (" + std::to_string(archive["size"].get<long long>()) + " bytes)";
            const std::string sha = json_string(archive, "sha256");
            if (!sha.empty()) line += " | sha256 " + sha;
            line += " | signed=" + std::string(json_bool(archive, "signed", false) ? "true" : "false") +
                    " verified=" + std::string(json_bool(archive, "verified", false) ? "true" : "false");
            ImGui::TextWrapped("%s", line.c_str());
        } else {
            ImGui::TextWrapped("| %s: %s", tr("archive", "归档"), tr("none (report-only; use Pack to build .rmod)", "无（仅报告；打包请用“打包”页）"));
        }
        ImGui::PopStyleColor();
        if (aggregate_errors) {
            ImGui::TextColored(diag_error_color(state), "%s (%zu)", tr("Errors", "错误"), aggregate_errors);
            draw_release_messages(state, "error", "错误", json_field(report, "errors"), true);
        }
        if (aggregate_warnings) {
            ImGui::TextColored(diag_warn_color(state), "%s (%zu)", tr("Warnings", "警告"), aggregate_warnings);
            draw_release_messages(state, "warning", "警告", json_field(report, "warnings"), false);
        }

        // ---- Check ---------------------------------------------------------
        {
            const json& check = json_field(checks, "check");
            if (!check.is_object()) {
                release_section_line(state, tr("Check (rmtool check)", "检查（rmtool check）"), tr("missing from report", "报告中缺少该分区"),
                                     diag_warn_color(state), "");
            } else {
                const bool section_ok = json_bool(check, "ok", false);
                char details[128];
                std::snprintf(details, sizeof details, "%s: %zu | %s: %zu", tr("errors", "错误"), json_array_size(check, "errors"), tr("warnings", "警告"),
                              json_array_size(check, "warnings"));
                release_section_line(state, tr("Check (rmtool check)", "检查（rmtool check）"), section_ok ? tr("OK", "通过") : tr("errors found", "发现错误"),
                                     section_ok ? diag_ok_color(state) : diag_error_color(state), details);
                draw_release_messages(state, "error", "错误", json_field(check, "errors"), true);
                draw_release_messages(state, "warning", "警告", json_field(check, "warnings"), false);
            }
        }

        // ---- Audit ---------------------------------------------------------
        {
            const json& audit = json_field(checks, "audit");
            if (!audit.is_object()) {
                release_section_line(state, tr("Audit (rmtool audit)", "审计（rmtool audit）"), tr("missing from report", "报告中缺少该分区"),
                                     diag_warn_color(state), "");
            } else {
                const std::string audit_risk = json_string(audit, "risk", risk);
                const json& hits = json_field(audit, "hits");
                char details[128];
                std::snprintf(details, sizeof details, "%s: %zu | %s: %zu | %s: %zu", tr("hits", "命中"), audit_hit_count(hits), tr("errors", "错误"),
                              json_array_size(audit, "errors"), tr("warnings", "警告"), json_array_size(audit, "warnings"));
                const std::string audit_status = std::string(tr("risk", "风险")) + ": " + (audit_risk.empty() ? "?" : audit_risk);
                release_section_line(state, tr("Audit (rmtool audit)", "审计（rmtool audit）"), audit_status, release_risk_color(state, audit_risk), details);
                draw_release_messages(state, "error", "错误", json_field(audit, "errors"), true);
                draw_release_messages(state, "warning", "警告", json_field(audit, "warnings"), false);
                draw_release_hits(state, hits);
            }
        }

        // ---- Inspect -------------------------------------------------------
        {
            const json& inspect = json_field(checks, "inspect");
            if (!inspect.is_object()) {
                release_section_line(state, tr("Inspect (rmtool inspect)", "体检（rmtool inspect）"), tr("missing from report", "报告中缺少该分区"),
                                     diag_warn_color(state), "");
            } else {
                const bool section_ok = json_bool(inspect, "ok", false);
                char details[128];
                std::snprintf(details, sizeof details, "%s: %zu | %s: %zu", tr("errors", "错误"), json_array_size(inspect, "errors"), tr("warnings", "警告"),
                              json_array_size(inspect, "warnings"));
                release_section_line(state, tr("Inspect (rmtool inspect)", "体检（rmtool inspect）"),
                                     section_ok ? tr("OK", "通过") : tr("errors found", "发现错误"),
                                     section_ok ? diag_ok_color(state) : diag_error_color(state), details);
                draw_release_messages(state, "error", "错误", json_field(inspect, "errors"), true);
                draw_release_messages(state, "warning", "警告", json_field(inspect, "warnings"), false);
            }
        }

        // ---- Locale --------------------------------------------------------
        {
            const json& locale = json_field(checks, "locale");
            if (!locale.is_object()) {
                release_section_line(state, tr("Locale (rmtool locale report)", "本地化（rmtool locale report）"),
                                     tr("missing from report", "报告中缺少该分区"), diag_warn_color(state), "");
            } else if (!json_bool(locale, "applicable", false)) {
                release_section_line(state, tr("Locale (rmtool locale report)", "本地化（rmtool locale report）"),
                                     tr("not applicable (no locales/ directory)", "不适用（无 locales/ 目录）"),
                                     ImGui::GetStyleColorVec4(ImGuiCol_TextDisabled), "");
            } else {
                const bool section_ok = json_bool(locale, "ok", false);
                const std::string langs = join_string_array(json_field(locale, "languages"), ", ");
                char details[256];
                std::snprintf(details, sizeof details, "%s: %s | %s: %zu | %s: %zu | %s: %zu | %s: %zu", tr("languages", "语言"),
                              langs.empty() ? tr("(none)", "（无）") : langs.c_str(), tr("missing", "缺失"), json_array_size(locale, "missing"),
                              tr("empty", "空值"), json_array_size(locale, "empty"), tr("errors", "错误"), json_array_size(locale, "errors"),
                              tr("warnings", "警告"), json_array_size(locale, "warnings"));
                release_section_line(state, tr("Locale (rmtool locale report)", "本地化（rmtool locale report）"),
                                     section_ok ? tr("OK", "通过") : tr("issues found", "发现问题"),
                                     section_ok ? diag_ok_color(state) : diag_error_color(state), details);
                draw_release_messages(state, "error", "错误", json_field(locale, "errors"), true);
                draw_release_messages(state, "warning", "警告", json_field(locale, "warnings"), false);
                draw_release_string_list(state, "missing", "缺失", json_field(locale, "missing"), diag_warn_color(state));
                draw_release_string_list(state, "empty", "空值", json_field(locale, "empty"), diag_warn_color(state));
            }
        }

        // ---- Deps ----------------------------------------------------------
        {
            const json& deps = json_field(checks, "deps");
            if (!deps.is_object()) {
                release_section_line(state, tr("Dependencies (rmtool deps)", "依赖（rmtool deps）"),
                                     tr("missing from report", "报告中缺少该分区"), diag_warn_color(state), "");
            } else {
                const bool section_ok = json_bool(deps, "ok", false);
                const json& issues = json_field(deps, "issues");
                const std::string order_text = join_string_array(json_field(deps, "order"), " -> ");
                char details[128];
                std::snprintf(details, sizeof details, "%s: %zu | %s: %zu | %s: %zu", tr("issues", "问题"), json_array_size(deps, "issues"),
                              tr("errors", "错误"), json_array_size(deps, "errors"), tr("warnings", "警告"), json_array_size(deps, "warnings"));
                release_section_line(state, tr("Dependencies (rmtool deps)", "依赖（rmtool deps）"),
                                     section_ok ? tr("OK", "通过") : tr("issues found", "发现问题"),
                                     section_ok ? diag_ok_color(state) : diag_error_color(state), details);
                ImGui::TextWrapped("%s: %s", tr("load order", "加载顺序"), order_text.empty() ? tr("(none)", "（无）") : order_text.c_str());
                if (issues.is_array() && !issues.empty()) {
                    for (const auto& issue : issues) {
                        if (issue.is_object()) {
                            draw_release_issue(state, issue);
                        } else if (issue.is_string()) {
                            ImGui::PushStyleColor(ImGuiCol_Text, diag_error_color(state));
                            ImGui::TextWrapped("  %s", issue.get<std::string>().c_str());
                            ImGui::PopStyleColor();
                        }
                    }
                } else {
                    draw_release_messages(state, "error", "错误", json_field(deps, "errors"), true);
                    draw_release_messages(state, "warning", "警告", json_field(deps, "warnings"), false);
                }
            }
        }

        // ---- Manual in-game checklist --------------------------------------
        ImGui::TextColored(diag_info_color(state), "%s", tr("Manual in-game checklist", "游戏内手动核对清单"));
        {
            const json& checklist = json_field(report, "manual_checklist");
            size_t shown = 0;
            ImGui::Indent(8.0f);
            for (const auto& item : checklist) {
                if (!item.is_string()) continue;
                ++shown;
                ImGui::TextWrapped("[ ] %s", item.get<std::string>().c_str());
            }
            if (!shown) ImGui::TextDisabled("%s", tr("(no checklist items in report)", "（报告中无手动核对项）"));
            ImGui::Unindent(8.0f);
        }
    }

    if (has_mod) {
        ImGui::EndChild();
        ImGui::Separator();
    }
    // Tighten vertical spacing inside the distribution/CI sections so the
    // signing option rows (and a wrapped --pub / --sign-key info line) still
    // fit with all three default-open sections at 1360x860.
    ImGui::PushStyleVar(ImGuiStyleVar_ItemSpacing, ImVec2(style.ItemSpacing.x, 2.0f));
    ImGui::BeginChild("release-dist", ImVec2(0, 0), false);
    draw_release_index_section(state);
    draw_release_install_section(state);
    draw_release_ci_section(state);
    ImGui::EndChild();
    ImGui::PopStyleVar();
}

void apply_theme(AppState& state) {
    ImGuiStyle& style = ImGui::GetStyle();
    if (state.light_theme) {
        ImGui::StyleColorsLight();
        style.Colors[ImGuiCol_Header] = ImVec4(0.76f, 0.85f, 0.94f, 1.0f);
        style.Colors[ImGuiCol_Button] = ImVec4(0.82f, 0.88f, 0.94f, 1.0f);
        style.Colors[ImGuiCol_ButtonHovered] = ImVec4(0.70f, 0.80f, 0.92f, 1.0f);
        style.Colors[ImGuiCol_TabSelected] = ImVec4(0.72f, 0.83f, 0.94f, 1.0f);
    } else {
        ImGui::StyleColorsDark();
        style.Colors[ImGuiCol_WindowBg] = ImVec4(0.075f, 0.085f, 0.105f, 1.0f);
        style.Colors[ImGuiCol_ChildBg] = ImVec4(0.095f, 0.105f, 0.128f, 1.0f);
        style.Colors[ImGuiCol_Header] = ImVec4(0.18f, 0.31f, 0.42f, 0.85f);
        style.Colors[ImGuiCol_Button] = ImVec4(0.16f, 0.27f, 0.36f, 0.90f);
        style.Colors[ImGuiCol_ButtonHovered] = ImVec4(0.22f, 0.38f, 0.50f, 1.0f);
        style.Colors[ImGuiCol_TabSelected] = ImVec4(0.20f, 0.34f, 0.46f, 1.0f);
    }
    style.WindowRounding = 4.0f;
    style.FrameRounding = 3.0f;
}

void draw_creation_pages(AppState& state) {
    if (!ImGui::BeginTabBar("builder-pages")) return;
    auto pick_dest = [&] { pick_folder(state, DialogTarget::BuilderDest); };
    auto pick_spec = [&] { pick_file_target(state, DialogTarget::BatchSpec, state.create.spec); };
    bool created = false;
    if (ImGui::BeginTabItem(tr("Single entry", "单条内容"))) {
        draw_builder_tab(state);
        ImGui::EndTabItem();
    }
    if (ImGui::BeginTabItem(tr("Templates", "模板"), nullptr,
                            state.open_builder == "templates" ? ImGuiTabItemFlags_SetSelected : 0)) {
        state.open_builder.clear();
        created = state.create.draw_templates(state.bridge, state.builder_dest, tr, pick_dest);
        ImGui::EndTabItem();
    }
    if (ImGui::BeginTabItem(tr("JSON batch", "JSON 批量构建"), nullptr,
                            state.open_builder == "batch" ? ImGuiTabItemFlags_SetSelected : 0)) {
        state.open_builder.clear();
        created = state.create.draw_batch(state.bridge, state.builder_dest, tr, pick_dest, pick_spec);
        ImGui::EndTabItem();
    }
    ImGui::EndTabBar();
    if (created) state.status = "created " + state.create.created;
    if (!state.create.created.empty() && ImGui::Button(tr("Open created folder", "打开新模组目录")))
        open_path(state, fs::u8path(state.create.created), "created mod");
    if (!state.create.log.empty()) {
        append_log(state, state.create.log);
        state.create.log.clear();
    }
}

void draw_ui(AppState& state) {
    ImGuiIO& io = ImGui::GetIO();
    if (ImGui::IsKeyPressed(ImGuiKey_F5, false)) {
        scan_mods(state);
        if (!state.bridge.relink.empty()) run_catalog(state, true);
    }
    if (io.KeyCtrl && !io.KeyShift && ImGui::IsKeyPressed(ImGuiKey_S, false) && state.selected >= 0) {
        if (state.active_tab == TabFiles && !state.selected_file.empty() && state.file_editable) save_file(state);
        else if (state.active_tab == TabManifest) save_manifest(state);
    }
    if (io.KeyCtrl && !io.KeyShift && ImGui::IsKeyPressed(ImGuiKey_T, false)) {
        state.light_theme = !state.light_theme;
        apply_theme(state);
    }
    if (io.KeyCtrl && !io.KeyShift && ImGui::IsKeyPressed(ImGuiKey_Enter, false) && state.selected >= 0) run_check(state);
    if (io.KeyCtrl && io.KeyShift && ImGui::IsKeyPressed(ImGuiKey_Enter, false) && state.selected >= 0) run_inspect(state);
    if (io.KeyCtrl && io.KeyShift && ImGui::IsKeyPressed(ImGuiKey_A, false) && state.selected >= 0) run_audit(state);
    const ImGuiViewport* viewport = ImGui::GetMainViewport();
    ImGui::SetNextWindowPos(viewport->WorkPos);
    ImGui::SetNextWindowSize(viewport->WorkSize);
    ImGui::Begin("##rmworkbench-root", nullptr,
                 ImGuiWindowFlags_NoDecoration | ImGuiWindowFlags_NoMove | ImGuiWindowFlags_NoSavedSettings | ImGuiWindowFlags_NoBringToFrontOnFocus);

    ImGui::BeginChild("topbar", ImVec2(0, 96), true);
    ImGui::TextUnformatted(g_cjk ? "RM Workbench - RM API 模组工作台" : "RM Workbench - MHGUXX-Relink Runtime Mods (RM API)");
    ImGui::SameLine();
    ImGui::TextDisabled("| %s", state.status.c_str());
    ImGui::SetNextItemWidth(300);
    ImGui::InputTextWithHint("##relink-path", "MHGUXX-Relink checkout", &state.bridge.relink);
    ImGui::SameLine();
    if (ImGui::Button("...##pick-relink")) pick_folder(state, DialogTarget::Relink);
    if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", tr("Choose MHGUXX-Relink folder", "选择 MHGUXX-Relink 目录"));
    ImGui::SameLine();
    ImGui::SetNextItemWidth(260);
    ImGui::InputTextWithHint("##workspace-path", tr("workspace / runtime_mods / mod folder", "工作区 / runtime_mods / 模组目录"), &state.workspace);
    ImGui::SameLine();
    if (ImGui::Button("...##pick-workspace")) pick_folder(state, DialogTarget::Workspace);
    if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", tr("Choose workspace folder", "选择工作区目录"));
    ImGui::SameLine();
    if (ImGui::Button(tr("Reload", "重新加载"))) {
        scan_mods(state);
        if (!state.bridge.relink.empty()) run_catalog(state, true);
    }
    ImGui::SameLine();
    if (ImGui::Button(tr("Catalog", "刷新目录"))) {
        if (ensure_catalog(state)) append_log(state, "[catalog] refreshed");
    }
    if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", tr("Load the RM API catalog from the Relink checkout (rmtool catalog --json)", "从 Relink 检出加载 RM API 目录（rmtool catalog --json）"));
    ImGui::SameLine();
    if (ImGui::Button(tr("Theme", "主题"))) {
        state.light_theme = !state.light_theme;
        apply_theme(state);
    }
    if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", tr("Toggle dark/light theme (Ctrl+T)", "切换深色/浅色主题（Ctrl+T）"));
    ImGui::EndChild();

    const ImVec2 avail = ImGui::GetContentRegionAvail();
    const float bottom_h = 124.0f;
    const float mid_h = std::max(160.0f, avail.y - bottom_h - 10.0f);

    ImGui::BeginChild("mods", ImVec2(310, mid_h), true);
    ImGui::SeparatorText(tr("Mods", "模组"));
    if (state.mods.empty()) {
        ImGui::TextWrapped("%s", tr("No mod.ini found. Enter a mod folder, runtime_mods folder or examples directory above and press Reload.", "未找到 mod.ini。请在上方填写模组目录、runtime_mods 或 examples 目录后点击“重新加载”。"));
    }
    for (int i = 0; i < static_cast<int>(state.mods.size()); ++i) {
        const std::string label = mod_display_name(state.mods[i]);
        ImGui::PushID(i);
        if (ImGui::Selectable(label.c_str(), state.selected == i)) {
            state.selected = i;
            load_manifest(state);
        }
        ImGui::PopID();
    }
    ImGui::EndChild();
    ImGui::SameLine();

    ImGui::BeginChild("detail", ImVec2(0, mid_h), true);
    if (ImGui::BeginTabBar("detail-tabs")) {
        auto tab_flags = [&](int index) -> ImGuiTabItemFlags {
            return state.pending_tab == index ? ImGuiTabItemFlags_SetSelected : ImGuiTabItemFlags_None;
        };
        // Tab order here is the visual order and matches enum TabId / `--tab N`.
        if (ImGui::BeginTabItem(tr("Manifest", "清单"), nullptr, tab_flags(TabManifest))) {
            state.active_tab = TabManifest;
            draw_manifest_tab(state);
            ImGui::EndTabItem();
        }
        if (ImGui::BeginTabItem(tr("Check", "检查"), nullptr, tab_flags(TabCheck))) {
            state.active_tab = TabCheck;
            draw_check_tab(state);
            ImGui::EndTabItem();
        }
        if (ImGui::BeginTabItem(tr("Load plan", "加载计划"), nullptr, tab_flags(TabLoadPlan))) {
            state.open_deps = false;
            state.active_tab = TabLoadPlan;
            state.deps.draw(state.bridge, state.mods, tr);
            if (!state.deps.log.empty()) {
                append_log(state, state.deps.log);
                state.deps.log.clear();
            }
            ImGui::EndTabItem();
        }
        if (ImGui::BeginTabItem(tr("Audit", "审计"), nullptr, tab_flags(TabAudit))) {
            state.active_tab = TabAudit;
            draw_audit_tab(state);
            ImGui::EndTabItem();
        }
        if (ImGui::BeginTabItem(tr("Inspect", "体检"), nullptr, tab_flags(TabInspect))) {
            state.active_tab = TabInspect;
            draw_inspect_tab(state);
            ImGui::EndTabItem();
        }
        if (ImGui::BeginTabItem(tr("Files", "源码"), nullptr, tab_flags(TabFiles))) {
            state.active_tab = TabFiles;
            draw_files_tab(state);
            ImGui::EndTabItem();
        }
        if (ImGui::BeginTabItem(tr("Locales", "本地化"), nullptr, tab_flags(TabLocales))) {
            state.active_tab = TabLocales;
            state.open_locale = false;
            if (state.selected < 0) {
                ImGui::TextWrapped("%s", tr("Select a mod first.", "请先选择一个模组。"));
            } else {
                const bool dirty = state.file_modified && state.selected_file.rfind("locales/", 0) == 0;
                if (state.locale.draw(state.bridge, state.mods[state.selected], dirty, tr)) {
                    reset_diagnostics(state);
                    reset_release(state);
                    scan_mod_files(state, true);
                    state.check_ran = state.audit_ran = state.inspect_ran = state.pack_ran = false;
                    state.status = tr("Languages updated", "语言文件已更新");
                }
                if (!state.locale.log.empty()) {
                    append_log(state, state.locale.log);
                    state.locale.log.clear();
                }
            }
            ImGui::EndTabItem();
        }
        if (ImGui::BeginTabItem(tr("Builder", "构建"), nullptr, tab_flags(TabBuilder))) {
            state.active_tab = TabBuilder;
            draw_creation_pages(state);
            ImGui::EndTabItem();
        }
        if (ImGui::BeginTabItem(tr("Pack", "打包"), nullptr, tab_flags(TabPack))) {
            state.active_tab = TabPack;
            draw_pack_tab(state);
            ImGui::EndTabItem();
        }
        if (ImGui::BeginTabItem(tr("API Catalog", "API 目录"), nullptr, tab_flags(TabApiCatalog))) {
            state.active_tab = TabApiCatalog;
            draw_catalog_items(state);
            ImGui::EndTabItem();
        }
        if (ImGui::BeginTabItem(tr("Ports", "移植工具"), nullptr, tab_flags(TabPorts))) {
            state.active_tab = TabPorts;
            draw_ports_tab(state);
            ImGui::EndTabItem();
        }
        if (ImGui::BeginTabItem(tr("Run", "运行"), nullptr, tab_flags(TabRun))) {
            state.active_tab = TabRun;
            draw_run_tab(state);
            ImGui::EndTabItem();
        }
        if (ImGui::BeginTabItem(tr("Diagnostics", "诊断"), nullptr, tab_flags(TabDiagnostics))) {
            state.active_tab = TabDiagnostics;
            draw_diagnostics_tab(state);
            ImGui::EndTabItem();
        }
        if (ImGui::BeginTabItem(tr("Release", "发布"), nullptr, tab_flags(TabRelease))) {
            state.active_tab = TabRelease;
            draw_release_tab(state);
            ImGui::EndTabItem();
        }
        ImGui::EndTabBar();
        state.pending_tab = -1;
    }
    ImGui::EndChild();

    ImGui::BeginChild("log", ImVec2(0, bottom_h), true);
    ImGui::TextUnformatted(tr("Log", "日志"));
    ImGui::SameLine();
    if (ImGui::SmallButton(tr("Clear", "清空"))) state.log.clear();
    ImGui::SameLine();
    ImGui::TextDisabled("rmtool: %s | relink: %s", state.bridge.rmtool_root.c_str(), state.bridge.relink.c_str());
    ImGui::Separator();
    ImGui::BeginChild("log-scroll", ImVec2(0, 0), false);
    ImGui::TextUnformatted(state.log.c_str());
    if (state.scroll_log) {
        ImGui::SetScrollHereY(1.0f);
        state.scroll_log = false;
    }
    ImGui::EndChild();
    ImGui::EndChild();

    ImGui::End();
}

void print_usage() {
    std::printf(
        "rmworkbench - RM Workbench for MHGUXX-Relink Runtime Mods (RM API)\n"
        "\n"
        "Usage: rmworkbench [options]\n"
        "  --relink PATH        MHGUXX-Relink checkout (default: MHGUXX_RELINK or sibling ../MHGUXX-Relink)\n"
        "  --ports PATH         optional MHGUXX-Monster-Ports checkout\n"
        "  --workspace PATH     mod dir / runtime_mods / examples dir\n"
        "  --rmtool-root PATH   directory containing the rmtool/ Python package\n"
        "  --python PATH        Python executable (default: python3 on Linux, python on Windows, or RMTOOL_PYTHON)\n"
        "  --relink-exe PATH    Relink executable for the Run tab (default: <relink>/build/mhguxx-relink[.exe])\n"
        "  --game-dir PATH      game root containing data/ and runtime_mods/ (default: exe directory)\n"
        "  --editor PATH        external editor executable for Files tab (or RM_WORKBENCH_EDITOR; empty = OS default app)\n"
        "  --theme dark|light   UI theme (default dark; Ctrl+T toggles)\n"
        "  --cjk-font PATH      TTF/OTF font for CJK glyphs (default: auto-detect Noto CJK / MS YaHei)\n"
        "  --no-cjk-font        keep the default ASCII font (English UI labels)\n"
        "  --select MOD|N       start with the given mod (directory name or 0-based index)\n"
        "  --tab NAME|N         start on a detail tab; N is the visual position 0..13 (0 manifest, 1 check, 2 load-plan, 3 audit, 4 inspect, 5 files, 6 locales, 7 builder, 8 pack, 9 catalog, 10 ports, 11 run, 12 diagnostics, 13 release)\n"
        "                       NAME: manifest check load-plan audit inspect files locales builder pack catalog ports run diagnostics release\n"
        "  --self-test          headless check of catalog + snippet insertion + checks/audit/diagnostics + release review + pack/install/launch/builder + ports forms (no window; for CI)\n"
        "  --self-test-authoring  read-only template and dependency checks; prints `authoring self-test OK: mods=... ready=... templates=... available=... edges=... problems=...`\n"
        "  --load-plan          check all scanned mods (alias: --deps-report)\n"
        "  --check-report       open Check and validate the selected mod\n"
        "  --templates          open the template gallery\n"
        "  --batch SPEC         preview a batch specification without writing a mod\n"
        "  --self-test-locale   headless read-only locale report + preview (requires locales/en.ini)\n"
        "  --self-test-install  exercise install guards and rollback in an isolated .work fixture\n"
        "  --locale-report      open Locales and run a read-only report on startup\n"
        "  --frames N           render N frames then exit (0 = until closed)\n"
        "  --screenshot PATH    save the last rendered frame as BMP (implies --frames 3 unless set)\n"
        "  --help               show this help\n");
}

}  // namespace

int main(int argc, char** argv) {
#ifdef _WIN32
    // main() receives ANSI argv on Windows, while SDL and rmtool use UTF-8.
    int wide_argc = 0;
    auto wide_args = CommandLineToArgvW(GetCommandLineW(), &wide_argc);
    if (!wide_args) return 2;
    std::vector<std::string> utf8_args;
    std::vector<char*> pointers;
    for (int i = 0; i < wide_argc; ++i) utf8_args.push_back(fs::path(wide_args[i]).u8string());
    LocalFree(wide_args);
    for (auto& value : utf8_args) pointers.push_back(value.data());
    argv = pointers.data();
    argc = wide_argc;
#endif
    AppState state;
    state.bridge.rmtool_root = rmwb::default_rmtool_root();
    state.bridge.python = rmwb::default_python();
    state.bridge.relink = rmwb::env_value("MHGUXX_RELINK");
    state.bridge.ports = rmwb::env_value("MHGUXX_MONSTER_PORTS");
    state.editor = rmwb::env_value("RM_WORKBENCH_EDITOR");
    if (state.bridge.relink.empty() && !state.bridge.rmtool_root.empty()) {
        fs::path sibling = fs::u8path(state.bridge.rmtool_root).parent_path() / "MHGUXX-Relink";
        std::error_code ec;
        if (fs::is_directory(sibling, ec)) state.bridge.relink = sibling.u8string();
    }
    state.workspace = fs::current_path().u8string();
    bool self_test_mode = false;
    bool test_locale = false;
    bool test_install = false;
    bool test_authoring = false;
    bool no_cjk_font = false;
    int frames = 0;
    std::string screenshot_path;
    std::string initial_select;
    for (int i = 1; i < argc; ++i) {
        std::string arg = argv[i];
        auto next = [&](std::string& target) {
            if (i + 1 < argc) {
                target = argv[++i];
                return true;
            }
            std::fprintf(stderr, "rmworkbench: %s requires a value\n", arg.c_str());
            return false;
        };
        if (arg == "--help" || arg == "-h") {
            print_usage();
            return 0;
        } else if (arg == "--self-test") {
            self_test_mode = true;
        } else if (arg == "--self-test-authoring") {
            test_authoring = true;
        } else if (arg == "--deps-report" || arg == "--load-plan") {
            state.open_deps = true;
            state.pending_tab = TabLoadPlan;
        } else if (arg == "--check-report") {
            state.open_check = true;
            state.pending_tab = TabCheck;
        } else if (arg == "--templates") {
            state.pending_tab = TabBuilder;
            state.open_builder = "templates";
        } else if (arg == "--batch") {
            if (!next(state.create.spec)) return 2;
            state.pending_tab = TabBuilder;
            state.open_builder = "batch";
        } else if (arg == "--self-test-locale") {
            test_locale = true;
        } else if (arg == "--self-test-install") {
            test_install = true;
        } else if (arg == "--locale-report") {
            state.open_locale = true;
            state.pending_tab = TabLocales;
        } else if (arg == "--relink") {
            if (!next(state.bridge.relink)) return 2;
        } else if (arg == "--ports") {
            if (!next(state.bridge.ports)) return 2;
        } else if (arg == "--workspace") {
            if (!next(state.workspace)) return 2;
        } else if (arg == "--rmtool-root") {
            if (!next(state.bridge.rmtool_root)) return 2;
        } else if (arg == "--python") {
            if (!next(state.bridge.python)) return 2;
        } else if (arg == "--cjk-font") {
            if (!next(state.cjk_font)) return 2;
        } else if (arg == "--no-cjk-font") {
            no_cjk_font = true;
        } else if (arg == "--relink-exe") {
            if (!next(state.relink_exe)) return 2;
        } else if (arg == "--game-dir") {
            if (!next(state.game_dir)) return 2;
        } else if (arg == "--editor") {
            if (!next(state.editor)) return 2;
        } else if (arg == "--theme") {
            std::string value;
            if (!next(value)) return 2;
            if (value == "light") state.light_theme = true;
            else if (value == "dark") state.light_theme = false;
            else {
                std::fprintf(stderr, "rmworkbench: --theme must be dark or light\n");
                return 2;
            }
        } else if (arg == "--select") {
            if (!next(initial_select)) return 2;
        } else if (arg == "--tab") {
            std::string value;
            if (!next(value)) return 2;
            const std::string key = lower(value);
            int index = -1;
            if (key == "manifest" || key == "清单") index = TabManifest;
            else if (key == "check" || key == "检查") index = TabCheck;
            else if (key == "load-plan" || key == "loadplan" || key == "dependencies" || key == "加载计划") index = TabLoadPlan;
            else if (key == "audit" || key == "审计") index = TabAudit;
            else if (key == "inspect" || key == "体检") index = TabInspect;
            else if (key == "files" || key == "源码") index = TabFiles;
            else if (key == "locales" || key == "locale" || key == "本地化") index = TabLocales;
            else if (key == "builder" || key == "build" || key == "构建") index = TabBuilder;
            else if (key == "pack" || key == "打包") index = TabPack;
            else if (key == "catalog" || key == "api" || key == "api-catalog" || key == "api 目录" || key == "api目录") index = TabApiCatalog;
            else if (key == "ports" || key == "移植工具") index = TabPorts;
            else if (key == "run" || key == "运行") index = TabRun;
            else if (key == "diagnostics" || key == "diag" || key == "诊断") index = TabDiagnostics;
            else if (key == "release" || key == "发布") index = TabRelease;
            else if (!key.empty() && std::all_of(key.begin(), key.end(), [](unsigned char c) { return std::isdigit(c); })) {
                const int parsed = std::atoi(key.c_str());
                // Numeric indices are visual positions (0..13), identical to the
                // TabId values and the rendered tab order.
                if (parsed >= 0 && parsed < kTabCount) index = parsed;
            }
            if (index < 0) {
                std::fprintf(stderr,
                             "rmworkbench: --tab expects 0..13 (visual order) or manifest/check/load-plan/audit/inspect/files/locales/builder/pack/catalog/ports/run/diagnostics/release\n");
                return 2;
            }
            state.active_tab = index;
            state.pending_tab = index;
        } else if (arg == "--frames") {
            std::string value;
            if (!next(value)) return 2;
            frames = std::atoi(value.c_str());
        } else if (arg == "--screenshot") {
            if (!next(screenshot_path)) return 2;
        } else {
            std::fprintf(stderr, "rmworkbench: unknown argument '%s' (try --help)\n", arg.c_str());
            return 2;
        }
    }

    if (test_install) return rmwb::test_install();
    auto_detect_launch_paths(state);
    if (test_authoring) {
        scan_mods(state);
        // Run both checks so a failure in either reports its own details; print a
        // single combined summary on success (templates used to be silent here).
        const bool templates_ok = state.create.self_test(state.bridge);
        const bool deps_ok = state.deps.self_test(state.bridge, state.mods);
        if (!templates_ok || !deps_ok) return 1;
        std::printf("authoring self-test OK: mods=%zu ready=%zu templates=%zu available=%zu edges=%zu problems=%zu\n",
                    state.deps.mod_count(), state.deps.ready_count(), state.create.template_count(),
                    state.create.available_template_count(), state.deps.edge_count(), state.deps.problem_count());
        return 0;
    }
    if (test_locale) {
        scan_mods(state);
        if (state.selected < 0) {
            std::fprintf(stderr, "locale self-test: no mod.ini under %s\n", state.workspace.c_str());
            return 1;
        }
        select_locale_mod(state);
        return state.locale.self_test(state.bridge, state.mods[state.selected]) ? 0 : 1;
    }
    if (self_test_mode) return self_test(state);
    if (!screenshot_path.empty() && frames <= 0) frames = 3;

    if (!SDL_Init(SDL_INIT_VIDEO)) {
        std::fprintf(stderr, "rmworkbench: SDL_Init failed: %s\n", SDL_GetError());
        return 1;
    }
    SDL_Window* window = SDL_CreateWindow("RM Workbench - MHGUXX-Relink Runtime Mods", 1360, 860, SDL_WINDOW_RESIZABLE | SDL_WINDOW_HIGH_PIXEL_DENSITY);
    if (!window) {
        std::fprintf(stderr, "rmworkbench: SDL_CreateWindow failed: %s\n", SDL_GetError());
        SDL_Quit();
        return 1;
    }
    g_window = window;
    SDL_Renderer* renderer = SDL_CreateRenderer(window, nullptr);
    if (!renderer) {
        std::fprintf(stderr, "rmworkbench: SDL_CreateRenderer failed: %s\n", SDL_GetError());
        SDL_DestroyWindow(window);
        SDL_Quit();
        return 1;
    }
    SDL_SetRenderVSync(renderer, 1);

    IMGUI_CHECKVERSION();
    ImGui::CreateContext();
    ImGuiIO& io = ImGui::GetIO();
    io.ConfigFlags |= ImGuiConfigFlags_NavEnableKeyboard;
    io.IniFilename = nullptr;  // never write imgui.ini into the workspace / temp dir
    apply_theme(state);
    {
        std::string font_path = state.cjk_font;
        std::error_code ec;
        if (!font_path.empty() && !fs::is_regular_file(fs::u8path(font_path), ec)) font_path.clear();
        if (font_path.empty() && !no_cjk_font) font_path = pick_cjk_font();
        if (!font_path.empty()) {
            if (io.Fonts->AddFontFromFileTTF(font_path.c_str(), 17.0f, nullptr, io.Fonts->GetGlyphRangesChineseFull()) != nullptr) {
                g_cjk = true;
                append_log(state, "[ui] CJK font: " + font_path);
            } else {
                append_log(state, "[ui] failed to load CJK font, using default: " + font_path);
            }
        }
        if (io.Fonts->Fonts.empty()) io.Fonts->AddFontDefault();
    }

    if (!ImGui_ImplSDL3_InitForSDLRenderer(window, renderer)) {
        std::fprintf(stderr, "rmworkbench: ImGui SDL3 backend init failed\n");
        SDL_DestroyRenderer(renderer);
        SDL_DestroyWindow(window);
        SDL_Quit();
        return 1;
    }
    if (!ImGui_ImplSDLRenderer3_Init(renderer)) {
        std::fprintf(stderr, "rmworkbench: ImGui SDLRenderer3 backend init failed\n");
        ImGui_ImplSDL3_Shutdown();
        SDL_DestroyRenderer(renderer);
        SDL_DestroyWindow(window);
        SDL_Quit();
        return 1;
    }

    scan_mods(state);
    if (!initial_select.empty()) {
        int match = -1;
        const bool numeric = std::all_of(initial_select.begin(), initial_select.end(), [](unsigned char c) { return std::isdigit(c); });
        if (numeric) {
            const int parsed = std::atoi(initial_select.c_str());
            if (parsed >= 0 && parsed < static_cast<int>(state.mods.size())) match = parsed;
        }
        if (match < 0) {
            for (int i = 0; i < static_cast<int>(state.mods.size()); ++i) {
                if (fs::u8path(state.mods[i]).filename().u8string() == initial_select || relative_label(state, state.mods[i]) == initial_select) {
                    match = i;
                    break;
                }
            }
        }
        if (match >= 0) {
            state.selected = match;
            load_manifest(state);
        } else {
            std::fprintf(stderr, "rmworkbench: --select '%s' did not match a mod\n", initial_select.c_str());
        }
    }
    if (!state.bridge.relink.empty()) {
        std::error_code ec;
        if (fs::is_directory(fs::u8path(state.bridge.relink), ec)) ensure_catalog(state);
    }
    if (state.open_deps) state.deps.report(state.bridge, state.mods);
    if (state.open_check && state.selected >= 0) run_check(state);
    if (state.open_locale && state.selected >= 0) {
        if (initial_select.empty()) select_locale_mod(state);
        state.locale.report(state.bridge, state.mods[state.selected]);
    }
    if (!state.bridge.ports.empty()) {
        std::error_code ec;
        if (fs::is_directory(fs::u8path(state.bridge.ports), ec)) run_ports_list(state);
    }

    bool done = false;
    int frame = 0;
    while (!done) {
        SDL_Event event;
        while (SDL_PollEvent(&event)) {
            ImGui_ImplSDL3_ProcessEvent(&event);
            if (event.type == SDL_EVENT_QUIT) done = true;
            if (event.type == SDL_EVENT_WINDOW_CLOSE_REQUESTED && event.window.windowID == SDL_GetWindowID(window)) done = true;
        }
        if (done || (frames > 0 && frame >= frames)) break;
        {
            std::lock_guard<std::mutex> guard(dialog_mutex);
            for (const auto& item : dialog_results) apply_selection(state, item.first, item.second);
            dialog_results.clear();
        }
        ImGui_ImplSDLRenderer3_NewFrame();
        ImGui_ImplSDL3_NewFrame();
        ImGui::NewFrame();
        draw_ui(state);
        ImGui::Render();
        SDL_SetRenderDrawColor(renderer, 18, 20, 26, 255);
        SDL_RenderClear(renderer);
        ImGui_ImplSDLRenderer3_RenderDrawData(ImGui::GetDrawData(), renderer);
        if (!screenshot_path.empty() && frame == (frames > 0 ? frames - 1 : 0)) {
            SDL_Surface* shot = SDL_RenderReadPixels(renderer, nullptr);
            if (shot) {
                if (!SDL_SaveBMP(shot, screenshot_path.c_str())) {
                    std::fprintf(stderr, "rmworkbench: screenshot save failed: %s\n", SDL_GetError());
                }
                SDL_DestroySurface(shot);
            } else {
                std::fprintf(stderr, "rmworkbench: screenshot read failed: %s\n", SDL_GetError());
            }
        }
        SDL_RenderPresent(renderer);
        ++frame;
    }

    ImGui_ImplSDLRenderer3_Shutdown();
    ImGui_ImplSDL3_Shutdown();
    ImGui::DestroyContext();
    SDL_DestroyRenderer(renderer);
    SDL_DestroyWindow(window);
    SDL_Quit();
    return 0;
}
