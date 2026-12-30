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
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <filesystem>
#include <fstream>
#include <iterator>
#include <map>
#include <sstream>
#include <mutex>
#include <string>
#include <utility>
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
#include "ui_theme.h"
#include "imgui_internal.h"  // ImGui::GetInputTextState() for reloading the editor buffer after undo/redo
#include "undo_stack.h"
#include "syntax_highlight.h"
#include "editor_find.h"
#include "dep_graph.h"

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

std::string pick_first_font(const char* env_name, std::initializer_list<const char*> candidates) {
    if (env_name) {
        if (const auto env = rmwb::env_value(env_name); !env.empty()) {
            std::error_code ec;
            if (fs::is_regular_file(fs::u8path(env), ec)) return env;
        }
    }
    for (const char* path : candidates) {
        std::error_code ec;
        if (fs::is_regular_file(path, ec)) return path;
    }
    return {};
}

std::string pick_bold_font() {
    return pick_first_font("RM_WORKBENCH_FONT_BOLD", {
#ifdef _WIN32
        "C:/Windows/Fonts/msyhbd.ttc", "C:/Windows/Fonts/segoeuib.ttf", "C:/Windows/Fonts/seguisb.ttf", "C:/Windows/Fonts/simhei.ttf",
#elif defined(__APPLE__)
        "/System/Library/Fonts/PingFang.ttc", "/System/Library/Fonts/STHeiti Medium.ttc",
#else
        "/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/noto-cjk/NotoSansCJK-Medium.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/liberation/LiberationSans-Bold.ttf",
#endif
    });
}

std::string pick_mono_font() {
    return pick_first_font("RM_WORKBENCH_FONT_MONO", {
#ifdef _WIN32
        "C:/Windows/Fonts/consola.ttf", "C:/Windows/Fonts/cour.ttf",
#elif defined(__APPLE__)
        "/System/Library/Fonts/Menlo.ttc", "/System/Library/Fonts/SFNSMono.ttf",
#else
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
        "/usr/share/fonts/dejavu/DejaVuSansMono.ttf",
        "/usr/share/fonts/liberation/LiberationMono-Regular.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
        "/usr/share/fonts/Adwaita/AdwaitaMono-Regular.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansMono-Regular.ttf",
#endif
    });
}

std::string pick_latin_font(bool bold) {
    return pick_first_font(bold ? "RM_WORKBENCH_FONT_BOLD" : "RM_WORKBENCH_FONT_LATIN", {
#ifdef _WIN32
        bold ? "C:/Windows/Fonts/segoeuib.ttf" : "C:/Windows/Fonts/segoeui.ttf",
#elif defined(__APPLE__)
        bold ? "/System/Library/Fonts/SFNS.ttf" : "/System/Library/Fonts/SFNS.ttf",
#else
        bold ? "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" : "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        bold ? "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf" : "/usr/share/fonts/dejavu/DejaVuSans.ttf",
        bold ? "/usr/share/fonts/liberation/LiberationSans-Bold.ttf" : "/usr/share/fonts/liberation/LiberationSans-Regular.ttf",
#endif
    });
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
    TabCoexist = 14,
    kTabCount = 15,
};

// Cross-mod workspace overview (Diagnostics > Workspace overview).  One row per
// `mod.ini` found by the workspace scan / `rmtool list --json`; each command
// source keeps its own ran/ok/error state so the UI can distinguish "clean"
// from "not checked" and "command failed" (truthful partial state).
struct OverviewRow {
    std::string path;
    std::string id;
    std::string kind;
    std::string name;
    bool check_ran = false;
    bool check_failed = false;
    int check_errors = 0;
    int check_warnings = 0;
    bool audit_ran = false;
    bool audit_failed = false;
    std::string audit_risk;
    int audit_errors = 0;
    int audit_warnings = 0;
    int audit_hits = 0;
    bool deps_ran = false;
    bool deps_failed = false;
    int deps_edges = 0;
    int deps_conflicts = 0;       // hard [conflicts]
    int deps_soft_conflicts = 0;  // [soft_conflicts], advisory only
    int deps_advisories = 0;      // [recommends] / [suggests]
    int deps_issues = 0;
    int deps_issue_errors = 0;
    int deps_issue_warnings = 0;
};

struct OverviewState {
    bool ran = false;
    bool partial = false;      // some source failed, rows were truncated or missed
    bool truncated = false;    // more mods than kOverviewMaxMods
    std::string root;
    std::string generated_at;
    int mods_total = 0;
    int mods_checked = 0;
    bool list_ok = false;
    bool check_ok = false;
    bool audit_ok = false;
    bool deps_ok = false;
    bool coexist_ok = false;
    bool check_skipped = false;
    bool audit_skipped = false;
    bool deps_skipped = false;
    int list_code = 0;
    int check_code = 0;
    int audit_code = 0;
    int deps_code = 0;
    int coexist_code = 0;
    std::string list_error;
    std::string check_error;
    std::string audit_error;
    std::string deps_error;
    std::string coexist_error;
    int check_errors = 0;
    int check_warnings = 0;
    int check_mod_errors = 0;
    int check_mod_warnings = 0;
    int audit_high = 0;
    int audit_medium = 0;
    int audit_low = 0;
    int audit_unknown = 0;
    int audit_errors = 0;
    int audit_warnings = 0;
    int audit_hits = 0;
    int deps_mods = 0;
    int deps_edges = 0;
    int deps_conflicts = 0;
    int deps_soft_conflicts = 0;
    int deps_advisories = 0;
    int deps_issues = 0;
    int deps_errors = 0;
    int deps_warnings = 0;
    int deps_unattributed = 0;
    bool deps_issue_ok = true;
    bool coexist_both_present = false;
    int coexist_rm = 0;
    int coexist_forge = 0;
    int coexist_legacy = 0;
    int coexist_warnings = 0;
    std::vector<OverviewRow> rows;
};

// Load plan > dependency graph state (TabLoadPlan; `依赖图` toggle / `--graph`).
// Cached per workspace: scan_mods() resets it; the run is lazy (one pending
// frame renders the loading state, then `rmtool deps --json <workspace>` runs
// synchronously).  `attempted` is true after success OR failure so the view can
// distinguish "not run yet" from the error state; `model.valid` is true when a
// graph was built.  UI-only view fields (pan/zoom/hover/press) never affect
// the CLI/JSON contract.
struct DepGraphState {
    bool attempted = false;
    bool pending = false;
    bool available = true;
    bool ok = false;
    int exit_code = -1;
    std::string workspace;
    std::string error;
    std::string output;
    json result;
    depgraph::Model model;
    depgraph::Layout layout;
    depgraph::View view;
    bool auto_fit = true;
    int hovered_node = -1;
    int hovered_edge = -1;
    int press_node = -1;
    bool press_active = false;
    bool dragged = false;
    float drag_distance = 0.0f;
    // Last canvas geometry (screen coordinates), used by the zoom buttons.
    float last_origin_x = 0.0f;
    float last_origin_y = 0.0f;
    float last_view_w = 0.0f;
    float last_view_h = 0.0f;
};

struct AppState {
    rmwb::BridgeOptions bridge;
    std::string workspace;
    std::string cjk_font;
    std::vector<std::string> mods;
    int selected = -1;
    std::string manifest_text;
    std::string catalog_search;
    std::string mod_filter;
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
    // Coexist read-only scan tab (TabCoexist; recommended root = workspace).
    json coexist_result;
    bool coexist_ran = false;
    bool coexist_available = true;
    std::string coexist_error;
    std::string coexist_output;
    std::string coexist_root;
    int coexist_exit_code = -1;
    // Cross-mod overview (Diagnostics > Workspace overview) and sub-page state:
    // 0 = workspace overview, 1 = selected mod diagnostics.
    OverviewState overview;
    int diag_page = 1;
    bool diag_overview_force = false;  // one-shot: select Diagnostics > Workspace overview (e.g. --overview)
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
    // Release archive (`rmtool release MOD --archive [--archive-name FILE]
    // [--out DIR] [--with-index] [--key PRIVATE.pem] [--pub PUBLIC.pem]
    // [--force]`) and read-only bundle verification (`rmtool release
    // --verify-archive FILE`).  Editable options (`release_archive`, archive
    // name/out/force, index/signing key paths, verify path) persist across
    // mod/workspace switches like the distribution options above; transient
    // results are cleared by reset_release() on a mod switch, reload, save or
    // workspace rescan.  The auto review on tab entry stays `--report-only`;
    // archive outputs are only written by an explicit archive action click
    // (or the documented `--release-archive-demo` startup flag).
    bool release_archive = false;
    std::string release_archive_name;
    std::string release_archive_out;
    bool release_archive_force = false;
    // `--with-index` (generate <out>/index.json; also signed when --key is
    // set) and the Ed25519 key paths for the archive action.  The key files
    // are only passed to the CLI by path: their contents are never read,
    // displayed, copied into the log or persisted.  Key without --pub signs
    // but cannot be independently verified (CLI warning); --pub without
    // --key is rejected before spawning the CLI (mirrors the CLI fatal).
    bool release_archive_with_index = false;
    std::string release_archive_key;
    std::string release_archive_pub;
    bool release_archive_ran = false;
    bool release_archive_ok = false;
    std::string release_archive_error;
    int release_archive_exit_code = -1;
    std::string release_archive_log;
    std::string release_verify_path;
    bool release_verify_ran = false;
    bool release_verify_ok = false;
    json release_verify_result;
    std::string release_verify_error;
    std::string release_verify_log;
    int release_verify_exit_code = -1;
    bool release_verify_open = false;  // one-shot: auto-open section after a run/startup flag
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
    // Built-in source editor (Files > ##file-edit): bounded snapshot undo/redo
    // history with a saved baseline, plus the highlighted-preview toggle.
    // `file_edit_active` / `file_edit_id` are refreshed each frame from the
    // InputTextMultiline item so Ctrl+Z/Y can reload the live in-widget state
    // after restoring a snapshot; `files_path_active` keeps Ctrl+Z/Y out of the
    // external-editor path input (that input keeps its own undo).
    editor::UndoStack file_history;
    bool file_highlight_view = false;  // editable: preview instead of editor; read-only text: default preview
    bool file_edit_active = false;
    ImGuiID file_edit_id = 0;
    bool files_path_active = false;
    // Manifest editor (Manifest > ##manifest): same undo/redo + INI preview.
    editor::UndoStack manifest_history;
    bool manifest_highlight_view = false;
    bool manifest_active = false;
    ImGuiID manifest_id = 0;
    // Find / jump-to-line / copy state for the Files and Manifest editors
    // (editor_find.h). Each pane owns one; reset on file/reload/mod switches.
    editor::FindState file_find;
    editor::FindState manifest_find;
    // True while a find/jump input in the Files / Manifest controls row is
    // focused (refreshed each frame), so Ctrl+Z/Y are not hijacked from them.
    bool file_controls_active = false;
    bool manifest_controls_active = false;
    rmwb::LocalePanel locale;
    bool open_locale = false;
    rmwb::DepsPanel deps;
    rmwb::CreatePanel create;
    bool open_deps = false;
    // Load plan view: false = existing tables (load-plan --json), true = the
    // dependency graph (`rmtool deps --json <workspace>`); `--graph` starts here.
    bool load_plan_graph = false;
    DepGraphState graph;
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
    // New single-form fields (CLI content new): localized name/description
    // (`LANG=TEXT` entries separated by ';'), optional weapon per-level lists,
    // and style fields.  Defaults match the CLI defaults / legacy behavior.
    std::string builder_name_locales;
    std::string builder_description_locales;
    std::string builder_kire_level;
    std::string builder_slots;
    std::string builder_affinity;
    std::string builder_style_base = "guild";
    std::string builder_style_kinds = "gs";
    std::string builder_style_art_slots;
    std::string builder_style_arts;
    std::string builder_style_id;
    std::string builder_output;
    bool auto_refresh_log = true;
    double last_log_refresh = 0.0;
    std::string pack_key;
    std::string pack_pub;
    std::string pack_keygen_dir = "keys";
    std::string log;
    std::string status = "ready";
    bool scroll_log = false;
    bool log_collapsed = false;
    // Transient UI-only state (never touches CLI/JSON semantics).
    int path_edit = 0;  // 0 none, 1 workspace, 2 Relink (topbar click-to-edit)
    bool path_focus = false;
    int sidebar_last_selected = -2;
    std::string sidebar_last_filter;
    bool scroll_mods = false;
    bool theme_pending = false;
};

const char* kCatalogSections[] = {"All", "hooks", "events", "exports", "wasm_imports", "lua_api", "manifest", "content_fields"};

void append_log(AppState& state, const std::string& text);
std::string timestamp_now();
std::string trim_copy(const std::string& value);
void reset_diagnostics(AppState& state);
void reset_release(AppState& state);
std::string release_summary(const AppState& state);  // defined with the Release tab UI
bool select_mod_by_path(AppState& state, const std::string& path);  // defined with the overview widgets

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
    VerifyArchive,
    ReleaseArchiveKey,
    ReleaseArchivePub,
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
    else if (target == DialogTarget::VerifyArchive) state.release_verify_path = chosen;
    else if (target == DialogTarget::ReleaseArchiveKey) state.release_archive_key = chosen;
    else if (target == DialogTarget::ReleaseArchivePub) state.release_archive_pub = chosen;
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

// Design-system typography: 17px CJK/Latin body, 19.5px bold headings, 15.5px
// medium labels/tabs, 13.5px captions and a 13.5px monospace font for log/path/
// raw code output (ASCII mono + common CJK merged when a CJK font is active).
// --no-cjk-font / missing CJK fonts fall back to Latin fonts or ImGui's
// built-in vector font, keeping the UI fully usable.
void load_ui_fonts(AppState& state, bool no_cjk_font) {
    ImGuiIO& io = ImGui::GetIO();
    const ImWchar* cjk_full = io.Fonts->GetGlyphRangesChineseFull();
    const ImWchar* cjk_common = io.Fonts->GetGlyphRangesChineseSimplifiedCommon();
    std::string cjk_path = state.cjk_font;
    std::error_code ec;
    if (!cjk_path.empty() && !fs::is_regular_file(fs::u8path(cjk_path), ec)) cjk_path.clear();
    if (cjk_path.empty() && !no_cjk_font) cjk_path = pick_cjk_font();

    if (!cjk_path.empty()) {
        ImFont* base = io.Fonts->AddFontFromFileTTF(cjk_path.c_str(), 17.0f, nullptr, cjk_full);
        if (base) {
            g_cjk = true;
            ui::g_font_base = base;
            append_log(state, "[ui] CJK font: " + cjk_path);
        } else {
            append_log(state, "[ui] failed to load CJK font, using default: " + cjk_path);
        }
    }
    std::string latin_regular;
    if (!ui::g_font_base) {
        latin_regular = pick_latin_font(false);
        if (!latin_regular.empty()) ui::g_font_base = io.Fonts->AddFontFromFileTTF(latin_regular.c_str(), 17.0f);
        if (!ui::g_font_base) ui::g_font_base = io.Fonts->AddFontDefaultVector();
        if (!ui::g_font_base) io.Fonts->AddFontDefault();
        if (!ui::g_font_base && !io.Fonts->Fonts.empty()) ui::g_font_base = io.Fonts->Fonts[0];
    }
    if (g_cjk) {
        // Bold headings only carry UI text (full range would add ~7M atlas px);
        // the common range covers every heading/label and keeps the atlas small.
        const std::string bold_path = pick_bold_font();
        if (!bold_path.empty())
            ui::g_font_bold = io.Fonts->AddFontFromFileTTF(bold_path.c_str(), 19.5f, nullptr, cjk_common);
        if (!ui::g_font_bold) ui::g_font_bold = ui::g_font_base;
        ui::g_font_tab = io.Fonts->AddFontFromFileTTF(cjk_path.c_str(), 15.5f, nullptr, cjk_common);
        if (!ui::g_font_tab) ui::g_font_tab = ui::g_font_base;
        ui::g_font_small = io.Fonts->AddFontFromFileTTF(cjk_path.c_str(), 13.5f, nullptr, cjk_common);
        if (!ui::g_font_small) ui::g_font_small = ui::g_font_base;
        const std::string mono_path = pick_mono_font();
        if (!mono_path.empty()) {
            ui::g_font_mono = io.Fonts->AddFontFromFileTTF(mono_path.c_str(), 13.5f);
            if (ui::g_font_mono) {
                ImFontConfig merge_cfg;
                merge_cfg.MergeMode = true;
                merge_cfg.GlyphMinAdvanceX = 0.0f;
                io.Fonts->AddFontFromFileTTF(cjk_path.c_str(), 13.5f, &merge_cfg, cjk_common);
            }
        }
        if (!ui::g_font_mono) ui::g_font_mono = ui::g_font_small;
    } else {
        const std::string bold_path = pick_latin_font(true);
        if (!bold_path.empty())
            ui::g_font_bold = io.Fonts->AddFontFromFileTTF(bold_path.c_str(), 19.5f);
        if (!ui::g_font_bold) ui::g_font_bold = ui::g_font_base;
        if (!latin_regular.empty())
            ui::g_font_tab = io.Fonts->AddFontFromFileTTF(latin_regular.c_str(), 15.5f);
        if (!ui::g_font_tab) ui::g_font_tab = ui::g_font_base;
        if (!latin_regular.empty())
            ui::g_font_small = io.Fonts->AddFontFromFileTTF(latin_regular.c_str(), 13.5f);
        if (!ui::g_font_small) ui::g_font_small = ui::g_font_base;
        const std::string mono_path = pick_mono_font();
        if (!mono_path.empty()) ui::g_font_mono = io.Fonts->AddFontFromFileTTF(mono_path.c_str(), 13.5f);
        if (!ui::g_font_mono) ui::g_font_mono = ui::g_font_small;
    }
    // Guarantee every typography handle is usable (the fallback chain above
    // keeps --no-cjk-font and missing-font hosts fully functional).
    if (!ui::g_font_bold) ui::g_font_bold = ui::g_font_base;
    if (!ui::g_font_tab) ui::g_font_tab = ui::g_font_base;
    if (!ui::g_font_small) ui::g_font_small = ui::g_font_base;
    if (!ui::g_font_mono) ui::g_font_mono = ui::g_font_small;
}

std::string clip_output(const std::string& text, size_t limit = 1200) {
    if (text.size() <= limit) return text;
    return text.substr(0, limit) + "\n... (truncated)";
}

// --------------------------------------------------------------------------- mod scanning / commands

struct ModRowInfo {
    std::string id;
    std::string kind;
    std::string name;
};

ModRowInfo mod_row_info(const std::string& path) {
    fs::path dir = fs::u8path(path);
    std::string text = read_text_file(dir / "mod.ini");
    ModRowInfo info;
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
        if (key == "id") info.id = value;
        else if (key == "kind") info.kind = value;
        else if (key == "name") info.name = value;
    }
    if (info.id.empty()) info.id = dir.filename().u8string();
    return info;
}

std::string mod_display_name(const std::string& path) {
    const ModRowInfo info = mod_row_info(path);
    std::string label = info.id;
    if (!info.kind.empty()) label += " [" + info.kind + "]";
    if (!info.name.empty() && info.name != info.id) label += " - " + info.name;
    return label;
}

void scan_mod_files(AppState& state, bool preserve_selection = false);

// True for a readable text file that is too large to edit (>96KB) and therefore
// offered as a read-only preview. Binary / unreadable files clear `file_edit`
// (their `file_preview` is a placeholder message) and get the plain box only;
// empty files are editable, so `!file_edit.empty()` distinguishes the cases.
bool file_preview_is_text(const AppState& state) {
    return !state.file_editable && !state.file_edit.empty();
}

// Push the current editor buffer onto the snapshot history, refresh the
// preview copy and the dirty flag (current text != saved baseline).
void file_commit_edit(AppState& state) {
    state.file_history.commit(state.file_edit);
    state.file_preview = state.file_edit;
    state.file_modified = state.file_history.dirty();
}

// Move the file undo/redo cursor and restore the snapshot into the buffer.
// Pure state helper (no ImGui calls) so `--self-test` can exercise it; the
// toolbar/key handlers additionally reload the live InputText state.
bool file_undo_state(AppState& state) {
    std::string restored;
    if (!state.file_editable || !state.file_history.undo(restored)) return false;
    state.file_edit = restored;
    state.file_preview = restored;
    state.file_modified = state.file_history.dirty();
    return true;
}

bool file_redo_state(AppState& state) {
    std::string restored;
    if (!state.file_editable || !state.file_history.redo(restored)) return false;
    state.file_edit = restored;
    state.file_preview = restored;
    state.file_modified = state.file_history.dirty();
    return true;
}

// Manifest (mod.ini) editor equivalents: snapshot history + baseline marker.
void manifest_commit_edit(AppState& state) {
    state.manifest_history.commit(state.manifest_text);
}

bool manifest_undo_state(AppState& state) {
    std::string restored;
    if (!state.manifest_history.undo(restored)) return false;
    state.manifest_text = restored;
    return true;
}

bool manifest_redo_state(AppState& state) {
    std::string restored;
    if (!state.manifest_history.redo(restored)) return false;
    state.manifest_text = restored;
    return true;
}

// After an undo/redo shortcut restored a snapshot while the editor InputText was
// focused, tell the live ImGui input state to reload the user buffer (the
// in-widget text has priority while active) and park the cursor at the end.
// No-op when the editor is not the active text input (e.g. preview mode, or the
// undo/redo toolbar buttons were clicked).
void reload_active_file_input(AppState& state) {
    if (!state.file_edit_active || state.file_edit_id == 0) return;
    if (ImGuiInputTextState* input = ImGui::GetInputTextState(state.file_edit_id)) input->ReloadUserBufAndMoveToEnd();
}

void reload_active_manifest_input(AppState& state) {
    if (!state.manifest_active || state.manifest_id == 0) return;
    if (ImGuiInputTextState* input = ImGui::GetInputTextState(state.manifest_id)) input->ReloadUserBufAndMoveToEnd();
}

// --------------------------------------------------------------------------- find / jump / copy state helpers

// Text searched by find: the editable buffer, or the preview text for
// read-only text files (>96KB, includes the synthetic truncation notice);
// empty for binary/unreadable files (their placeholder must not be searched).
const std::string& file_find_text(const AppState& state) {
    if (state.file_editable) return state.file_edit;
    if (file_preview_is_text(state)) return state.file_preview;
    static const std::string kEmpty;
    return kEmpty;
}

// Copyable content for "复制全部": the editable buffer, or the loaded bytes of
// a read-only text file WITHOUT the synthetic truncation notice; empty for
// binary/unreadable files (so hidden NUL/binary content can never be copied).
const std::string& file_copy_text(const AppState& state) {
    if (state.file_editable || file_preview_is_text(state)) return state.file_edit;
    static const std::string kEmpty;
    return kEmpty;
}

const std::string& manifest_find_text(const AppState& state) { return state.manifest_text; }
const std::string& manifest_copy_text(const AppState& state) { return state.manifest_text; }

// Open the find bar (Ctrl+F / toolbar button), refresh matches for `text` and
// mirror the result in the topbar status. Keeps an existing query/current
// match so Ctrl+F resumes the previous search; the preview scrolls to the
// current match.
void open_editor_find(AppState& state, editor::FindState& find, const std::string& text, const std::string& label) {
    editor::open_find(find);
    const std::size_t total = editor::refresh_find(find, text);
    if (total == 0) {
        state.status = find.query.empty() ? "find 0/0" : "find 0/0: " + find.query;
    } else {
        state.status = "find " + std::to_string(std::max(find.current, 0) + 1) + "/" + std::to_string(total) +
                       (find.query.empty() ? "" : ": " + find.query);
    }
    append_log(state, "[find] opened in " + label + (find.query.empty() ? std::string() : " (query '" + find.query + "')"));
}

// Close the find bar (Esc / close button), clearing highlights and jump
// feedback while keeping the query for the next Ctrl+F.
void close_editor_find(AppState& state, editor::FindState& find, const std::string& label) {
    editor::close_find(find);
    state.status = "find closed";
    append_log(state, "[find] closed (" + label + ")");
}

// Apply Enter / Shift+Enter / 上一个 / 下一个: move the current match and update
// status + log. In a preview body the overlay scrolls/highlights; in the
// editable editor the selection request is kept for apply_pending_editor_selection().
void apply_find_step(AppState& state, editor::FindState& find, const std::string& text, const std::string& label, int delta,
                     bool editor_visible) {
    find.copy_notice.clear();
    find.copy_notice_error = false;
    if (find.query.empty()) {
        state.status = "find 0/0";
        return;
    }
    const bool moved = editor::step_find(find, text, delta);
    const std::size_t total = find.matches.size();
    if (!moved || total == 0) {
        find.jump_message = tr("no matches", "无匹配");
        find.jump_level = 2;
        find.select_start = -1;
        find.select_end = -1;
        state.status = "find 0/0: " + find.query;
        append_log(state, "[find] no matches for '" + find.query + "' in " + label);
        return;
    }
    const int current = std::max(find.current, 0);
    state.status = "find " + std::to_string(current + 1) + "/" + std::to_string(total) + ": " + find.query;
    append_log(state, "[find] " + std::to_string(current + 1) + "/" + std::to_string(total) + " '" + find.query + "' in " + label);
    if (!editor_visible) {
        // Preview overlay consumes the scroll request; no InputText selection.
        find.select_start = -1;
        find.select_end = -1;
    }
}

// Apply the jump-to-line input (Go / Enter): jump, clamp or reject with a
// localized feedback message; mirror the result in status + log. Works with
// or without an open find bar (the query/matches are kept, the current match
// selection is cleared on success).
void apply_jump_line(AppState& state, editor::FindState& find, const std::string& text, const std::string& label, bool editor_visible) {
    const editor::LineJump jump = editor::jump_find(find, text, find.jump_input);
    find.copy_notice.clear();
    find.copy_notice_error = false;
    switch (jump.status) {
        case editor::JumpStatus::Empty:
            find.jump_message = tr("enter a line number", "请输入行号");
            find.jump_level = 2;
            state.status = "jump invalid";
            break;
        case editor::JumpStatus::Invalid:
            find.jump_message = tr("invalid line (1-", "行号无效（1–") + std::to_string(jump.total) + tr(")", "）");
            find.jump_level = 2;
            state.status = "jump invalid";
            append_log(state, "[jump] invalid line input '" + find.jump_input + "'");
            break;
        case editor::JumpStatus::Ok:
            find.jump_message = tr("jumped to line ", "已定位到第 ") + std::to_string(jump.line + 1) + tr("", " 行");
            find.jump_level = 0;
            state.status = "jump line " + std::to_string(jump.line + 1);
            append_log(state, "[jump] line " + std::to_string(jump.line + 1) + " in " + label);
            break;
        case editor::JumpStatus::Clamped:
            find.jump_message = tr("out of range; clamped to last line (", "超出范围，已定位到最后一行（第 ") + std::to_string(jump.line + 1) + tr(")", " 行）");
            find.jump_level = 1;
            state.status = "jump clamped " + std::to_string(jump.line + 1);
            append_log(state, "[jump] line " + std::to_string(jump.requested) + " out of range (" + std::to_string(jump.total) + " lines), clamped to " +
                                   std::to_string(jump.line + 1));
            break;
    }
    if (!editor_visible || jump.status == editor::JumpStatus::Empty || jump.status == editor::JumpStatus::Invalid) {
        find.select_start = -1;
        find.select_end = -1;
    }
}

// "复制全部": copy the full content (editable buffer / loaded read-only bytes /
// mod.ini buffer) to the clipboard. plan_copy() refuses empty content and any
// content with embedded NUL/binary (clipboard is never touched in that case).
void copy_content_action(AppState& state, editor::FindState& find, const std::string& content, const std::string& label) {
    const editor::CopyPlan plan = editor::plan_copy(content);
    find.jump_message.clear();
    find.jump_level = 0;
    if (plan.status == editor::CopyStatus::Empty) {
        find.copy_notice = tr("nothing to copy", "没有可复制的内容");
        find.copy_notice_error = true;
        state.status = "nothing to copy";
        append_log(state, "[copy] nothing to copy (" + label + ")");
        return;
    }
    if (plan.status == editor::CopyStatus::RefusedBinary) {
        find.copy_notice = tr("binary/NUL content not copied", "含二进制/NUL，未复制");
        find.copy_notice_error = true;
        state.status = "copy refused (binary/NUL)";
        append_log(state, "[copy] refused binary/NUL content in " + label);
        return;
    }
    ImGui::SetClipboardText(content.c_str());
    find.copy_notice = std::string(tr("copied all", "已复制全部")) + " · " + std::to_string(plan.bytes) + tr(" bytes", " 字节");
    find.copy_notice_error = false;
    state.status = "file content copied";
    append_log(state, "[copy] copied " + label + " (" + std::to_string(plan.bytes) + " bytes)");
}

// "复制路径": copy the absolute file path to the clipboard (same guard; NUL is
// impossible in a filesystem path, empty is rejected).
void copy_path_action(AppState& state, editor::FindState& find, const std::string& path, const std::string& label) {
    const editor::CopyPlan plan = editor::plan_copy(path);
    find.jump_message.clear();
    find.jump_level = 0;
    if (plan.status != editor::CopyStatus::Ok) {
        const bool refused = plan.status == editor::CopyStatus::RefusedBinary;
        find.copy_notice = refused ? tr("binary/NUL content not copied", "含二进制/NUL，未复制") : tr("nothing to copy", "没有可复制的内容");
        find.copy_notice_error = true;
        state.status = refused ? "copy refused (binary/NUL)" : "nothing to copy";
        append_log(state, "[copy] path not copied (" + label + ")");
        return;
    }
    ImGui::SetClipboardText(path.c_str());
    find.copy_notice = tr("path copied", "已复制路径");
    find.copy_notice_error = false;
    state.status = "file path copied";
    append_log(state, "[copy] copied path " + path);
}

void load_file_preview(AppState& state) {
    state.file_preview.clear();
    state.file_history.clear();
    state.file_modified = false;
    state.file_highlight_view = false;
    editor::reset_find(state.file_find);
    if (state.selected < 0 || state.selected >= static_cast<int>(state.mods.size()) || state.selected_file.empty()) return;
    fs::path path = fs::u8path(state.mods[state.selected]) / fs::u8path(state.selected_file);
    std::ifstream in(path, std::ios::binary);
    if (!in) {
        state.file_preview = "(cannot read file)";
        // Never keep a previous file's editable buffer/flag around: Save would
        // otherwise write stale content into the unreadable path.
        state.file_edit.clear();
        state.file_editable = false;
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
            return;
        }
    }
    state.file_editable = !truncated;
    state.file_edit = data;
    state.file_preview = truncated ? data + "\n... (truncated at 96 KB; read-only)" : data;
    // Fresh history per loaded file: switching files / Reload / mod changes all
    // go through load_file_preview(), so old snapshots never leak across files.
    state.file_history.reset(data);
    state.file_modified = false;
    // Read-only text defaults to the line-numbered highlighted preview;
    // editable text defaults to the plain InputTextMultiline editor.
    state.file_highlight_view = !state.file_editable;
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
    // Save keeps the undo/redo history: only the saved baseline moves to the
    // current snapshot, so undoing past the saved text becomes dirty again.
    file_commit_edit(state);
    state.file_history.mark_saved();
    state.file_modified = state.file_history.dirty();
    state.file_preview = state.file_edit;
    state.check_ran = false;
    if (state.selected_file == "mod.ini" || state.selected_file == "enabled.txt") state.deps = {};
    if (state.selected_file.rfind("locales/", 0) == 0) state.locale = {};
    reset_diagnostics(state);
    reset_release(state);
    state.status = "saved " + state.selected_file;
    append_log(state, "[save file] " + path.u8string());
}

// --editor-demo: append a language-appropriate demo edit twice, then undo once,
// so the buffer is unsaved/dirty while both Undo (back to the loaded baseline)
// and Redo (to the second demo edit) are enabled. Never writes to disk; used by
// screenshots/QA (like --builder-demo).
std::string editor_demo_suffix(const std::string& path) {
    switch (editor::detect_language(path)) {
        case editor::Lang::Lua: return "\n-- workbench editor demo: unsaved edit (not written to disk)\n";
        case editor::Lang::Ini: return "\n; workbench editor demo: unsaved edit (not written to disk)\n";
        case editor::Lang::Json:
        case editor::Lang::Plain:
        default: return "\n";  // trailing blank line: valid JSON/text whitespace
    }
}

void editor_demo_file(AppState& state) {
    if (!state.file_editable || state.selected_file.empty()) return;
    const std::string suffix = editor_demo_suffix(state.selected_file);
    state.file_edit += suffix;
    file_commit_edit(state);
    state.file_edit += suffix;
    file_commit_edit(state);
    file_undo_state(state);
}

void editor_demo_manifest(AppState& state) {
    if (state.selected < 0 || state.selected >= static_cast<int>(state.mods.size())) return;
    const std::string suffix = "\n; workbench editor demo: unsaved edit (not written to disk)\n";
    state.manifest_text += suffix;
    manifest_commit_edit(state);
    state.manifest_text += suffix;
    manifest_commit_edit(state);
    manifest_undo_state(state);
}

void scan_mod_files(AppState& state, bool preserve_selection) {
    state.mod_files.clear();
    if (!preserve_selection) {
        state.selected_file.clear();
        state.file_preview.clear();
        state.file_edit.clear();
        state.file_editable = false;
        state.file_modified = false;
        state.file_history.clear();
        state.file_highlight_view = false;
        editor::reset_find(state.file_find);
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
    // Switching/reloading a mod resets the manifest editor history and view
    // mode; load_file_preview() below does the same for the Files tab.
    state.manifest_history.clear();
    state.manifest_highlight_view = false;
    editor::reset_find(state.manifest_find);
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
        // No selected mod: drop any previous mod's Files-tab buffer/history so
        // stale text can never be edited/undone/saved into the new selection.
        state.selected_file.clear();
        state.file_preview.clear();
        state.file_edit.clear();
        state.file_editable = false;
        state.file_modified = false;
        state.file_history.clear();
        state.file_highlight_view = false;
        editor::reset_find(state.file_find);
        state.mod_files.clear();
        return;
    }
    const fs::path mod_dir = fs::u8path(state.mods[state.selected]);
    state.manifest_text = read_text_file(mod_dir / "mod.ini");
    state.manifest_history.reset(state.manifest_text);
    state.pack_out = "rmtool-out/" + mod_dir.filename().u8string() + ".rmod";
    scan_mod_files(state);
}

void scan_mods(AppState& state) {
    state.deps = {};
    // The dependency graph snapshot is tied to the workspace root/mods; a
    // rescan invalidates it (next graph visit auto-runs again).
    state.graph = DepGraphState{};
    // A workspace (re)scan invalidates the read-only coexist scan and the
    // cross-mod overview snapshot: both are tied to the workspace root/paths.
    state.coexist_ran = false;
    state.coexist_result = json();
    state.coexist_available = true;
    state.coexist_error.clear();
    state.coexist_output.clear();
    state.coexist_root.clear();
    state.coexist_exit_code = -1;
    state.overview = OverviewState{};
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

// Array field accessor that never throws: returns a shared empty array when the
// key is missing/not an array (used by the read-only coexist/overview renderers
// and self-test).
const json& json_array_field(const json& object, const char* key) {
    static const json empty = json::array();
    if (!object.is_object() || !object.contains(key) || !object[key].is_array()) return empty;
    return object[key];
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
    // Snippet insertion is a buffer edit like typing: record it in the undo
    // history so Ctrl+Z / Undo reverts the insert without touching the disk.
    file_commit_edit(state);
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
    // Release archive / verify results are tied to the previous mod/workspace
    // session: drop them on a mod switch, reload, save or workspace rescan so a
    // stale bundle or "verify OK" card can never survive the switch.  Options
    // (archive checkbox/name/out/force, --with-index and key/pub paths, verify
    // path) stay so typed input is not lost; the verify section's forced-open
    // flag is transient and resets.  Key paths are memory-only UI input and
    // are never logged/displayed beyond the command echo (same as --sign-key).
    state.release_archive_ran = false;
    state.release_archive_ok = false;
    state.release_archive_error.clear();
    state.release_archive_exit_code = -1;
    state.release_archive_log.clear();
    state.release_verify_ran = false;
    state.release_verify_ok = false;
    state.release_verify_result = json();
    state.release_verify_error.clear();
    state.release_verify_log.clear();
    state.release_verify_exit_code = -1;
    state.release_verify_open = false;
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

// --------------------------------------------------------------------------- release archive / verify helpers
//
// Pure command-composition and JSON-parsing helpers for the Release tab's
// archive option (`rmtool release MOD --archive [--archive-name FILE]
// [--out DIR] [--force] --json`) and the read-only bundle verification
// (`rmtool release --verify-archive FILE --json`).  No ImGui/SDL state is
// touched here so `--self-test` can assert the contract directly.

struct BundleSummary {
    bool valid = false;
    std::string path;
    std::string name;
    std::string format;
    std::string sha256;
    long long size = -1;
    std::vector<std::string> entries;
    std::string manifest;
    std::string manifest_sha256;
};

// Additive `index` record from a pack-mode release report (`--with-index`):
// `{path, count, entries, returncode, stdout, stderr, signature}` where
// `signature` is null (unsigned index) or `{path, alg: "ed25519", signed:
// true}`.  `requested` distinguishes "no --with-index" from "requested but
// index is null / failed"; `verified` is true only when the index signature
// was produced with a key whose public half was verified through the archive
// (`--key` + `--pub`).  Key-without-pub keeps `is_signed=true` with
// `verified=false` (matching the CLI warning and `archive.verified=false`).
struct ReleaseIndexSummary {
    bool requested = false;   // report carries an `index` key (object or null)
    bool present = false;     // `index` is an object (index.json was generated)
    bool is_signed = false;   // index.signature is an object with signed=true
    bool verified = false;    // is_signed + archive.verified (--pub was supplied and matched)
    std::string file;         // basename of index.path (fallback: index.json)
    std::string path;
    int count = 0;
    int returncode = -1;
    std::string alg;
    std::string signature_path;
    std::string signature_file;
    std::vector<std::string> entry_files;
};

// Result of validating the archive/index/signing option combination before
// spawning `rmtool release` (mirrors the CLI fatal/warning contract):
// `error` is a fatal option combination (CLI exits 2 without writing);
// `warning` is the non-fatal `--key` without `--pub` case (the CLI still signs
// and adds "signature not independently verified: ..." to `warnings`).
struct ReleaseSignCheck {
    std::string error;
    std::string warning;
};

struct VerifyArchiveSummary {
    bool valid = false;  // payload is a usable verify-archive report (has bundle + errors[])
    bool ok = false;     // valid + report ok=true + exit code 0
    int exit_code = -1;
    BundleSummary bundle;
    bool has_mod = false;
    std::string mod_id;
    std::string mod_version;
    bool has_archive = false;
    std::string archive_file;
    std::string archive_sha256;
    long long archive_size = -1;
    bool archive_signed = false;
    bool archive_verified = false;
    bool has_index = false;
    int index_count = 0;
    bool index_signed = false;
    std::string index_file;            // report index.file (fallback: index.json)
    std::string index_alg;             // "ed25519" when signed (format-only)
    std::string index_signature_file;  // report index.signature (null -> empty)
    std::vector<std::string> errors;
    std::vector<std::string> warnings;
};

std::string join_strings(const std::vector<std::string>& items, const std::string& sep) {
    std::string out;
    for (const std::string& item : items) {
        if (!out.empty()) out += sep;
        out += item;
    }
    return out;
}

// Reject option combinations the CLI treats as fatal before spawning anything.
// The Release tab never requests report-only + archive together (the auto
// review is report-only; the archive action is pack mode) and only shows the
// archive-name field while the archive option is checked, so these guards
// mirror the CLI contract (`--archive requires pack mode: it cannot be
// combined with --report-only`, `--archive-name requires --archive`) and let
// self-test/UI surface the same reason instead of a raw argparse error.
std::string release_archive_options_error(bool report_only, bool archive, const std::string& archive_name) {
    const std::string name = trim_copy(archive_name);
    if (report_only && archive) return "--archive requires pack mode: it cannot be combined with --report-only";
    if (!archive && !name.empty()) return "--archive-name requires --archive";
    return {};
}

// Validate the `--with-index` / `--key` / `--pub` combination for the archive
// flow.  Mirrors the CLI contract validated before any work starts:
//   * `--report-only` cannot be combined with `--with-index` (or `--archive`);
//   * `--pub` without `--key` is fatal (`--pub requires --key: ...`);
//   * `--key` without `--pub` is allowed: the CLI signs the archive/index but
//     warns that the signature was not independently verified.
// `--with-index` alone (pack mode, unsigned) and an orphan `--archive-name`
// keep their CLI semantics (`--archive-name` requires `--archive`).
ReleaseSignCheck release_sign_options_check(bool report_only, bool archive, bool with_index, const std::string& archive_name,
                                            const std::string& key, const std::string& pub) {
    ReleaseSignCheck out;
    const std::string clean_key = trim_copy(key);
    const std::string clean_pub = trim_copy(pub);
    out.error = release_archive_options_error(report_only, archive, archive_name);
    if (out.error.empty() && report_only && with_index) {
        out.error = "--with-index requires pack mode: it cannot be combined with --report-only";
    }
    if (out.error.empty() && !clean_pub.empty() && clean_key.empty()) {
        out.error = "--pub requires --key: provide the private key used to sign the archive";
    }
    if (out.error.empty() && !clean_key.empty() && clean_pub.empty() && !report_only) {
        out.warning = "signature not independently verified: the archive is signed with --key but no --pub was given";
    }
    return out;
}

// Compose the `rmtool release` argv (the bridge prepends --relink/--ports).
// `report_only` is the existing read-only review (`release MOD --report-only
// --json`); `archive` switches to pack mode and adds `--archive` plus the
// optional `--archive-name`, `--out` and `--force` only when set.  `--with-
// index`, `--key` and `--pub` are appended only when requested/non-empty, in
// that order (before `--force`); the existing report-only argv is byte-for-
// byte unchanged because the new defaults are false/empty.  `--json` always
// stays last so logs/self-test assertions match the CLI contract.
std::vector<std::string> build_release_args(const std::string& mod, bool report_only, bool archive, const std::string& archive_name,
                                            const std::string& out_dir, bool force, bool with_index = false,
                                            const std::string& key = {}, const std::string& pub = {}) {
    std::vector<std::string> args = {"release", mod};
    if (report_only) args.push_back("--report-only");
    if (archive) args.push_back("--archive");
    if (with_index) args.push_back("--with-index");
    const std::string clean_name = trim_copy(archive_name);
    if (archive && !clean_name.empty()) {
        args.push_back("--archive-name");
        args.push_back(clean_name);
    }
    const std::string clean_out = trim_copy(out_dir);
    if (!clean_out.empty()) {
        args.push_back("--out");
        args.push_back(clean_out);
    }
    const std::string clean_key = trim_copy(key);
    if (!clean_key.empty()) {
        args.push_back("--key");
        args.push_back(clean_key);
    }
    const std::string clean_pub = trim_copy(pub);
    if (!clean_pub.empty()) {
        args.push_back("--pub");
        args.push_back(clean_pub);
    }
    if (force) args.push_back("--force");
    args.push_back("--json");
    return args;
}

// Compose `rmtool release --verify-archive FILE --json`.  No MOD_DIR is passed
// (verification must also work for another mod's bundle while a mod is
// selected) and no --relink is required; the bridge only prepends --relink
// when one is configured, and the CLI ignores it in verify-archive mode.
std::vector<std::string> build_verify_archive_args(const std::string& file) {
    return {"release", "--verify-archive", trim_copy(file), "--json"};
}

// Parse the additive `bundle` record from a release (pack mode) or
// verify-archive report.  Verify reports may carry `manifest_sha256: null`, so
// missing/empty fields are tolerated; `valid` requires the fields the UI
// displays (path, sha256, size, at least one entry).
BundleSummary parse_bundle_summary(const json& report) {
    BundleSummary out;
    const json& bundle = json_field(report, "bundle");
    if (!bundle.is_object()) return out;
    out.path = json_string(bundle, "path");
    out.name = json_string(bundle, "name");
    out.format = json_string(bundle, "format");
    out.sha256 = json_string(bundle, "sha256");
    if (bundle.contains("size") && bundle["size"].is_number_integer()) out.size = bundle["size"].get<long long>();
    const json& entries = json_field(bundle, "entries");
    if (entries.is_array()) {
        for (const auto& item : entries) {
            if (item.is_string()) out.entries.push_back(item.get<std::string>());
        }
    }
    out.manifest = json_string(bundle, "manifest");
    out.manifest_sha256 = json_string(bundle, "manifest_sha256");
    out.valid = !out.path.empty() && !out.sha256.empty() && out.size >= 0 && !out.entries.empty();
    return out;
}

// Parse `rmtool release --verify-archive FILE --json` for the result card:
// bundle/archive/mod/index summaries plus errors[]/warnings[].  `exit_code`
// is the CLI exit code (0 valid, 1 verification failure with JSON, 2 fatal
// with no JSON).  `valid` means the payload is a usable verify-archive report;
// `ok` additionally requires ok=true, exit 0 and an empty errors list.
VerifyArchiveSummary parse_verify_archive_report(const json& report, int exit_code) {
    VerifyArchiveSummary out;
    out.exit_code = exit_code;
    if (!report.is_object() || json_string(report, "mode") != "verify-archive") return out;
    out.bundle = parse_bundle_summary(report);
    if (!out.bundle.valid) return out;
    if (!report.contains("errors") || !report["errors"].is_array()) return out;
    out.valid = true;
    out.errors.clear();
    for (const auto& item : report["errors"]) {
        if (item.is_string()) out.errors.push_back(item.get<std::string>());
    }
    for (const auto& item : json_field(report, "warnings")) {
        if (item.is_string()) out.warnings.push_back(item.get<std::string>());
    }
    out.ok = json_bool(report, "ok", false) && exit_code == 0 && out.errors.empty();
    const json& mod = json_field(report, "mod");
    if (mod.is_object()) {
        out.has_mod = true;
        out.mod_id = json_string(mod, "id");
        out.mod_version = json_string(mod, "version");
    }
    const json& archive = json_field(report, "archive");
    if (archive.is_object()) {
        out.has_archive = true;
        out.archive_file = json_string(archive, "file");
        out.archive_sha256 = json_string(archive, "sha256");
        if (archive.contains("size") && archive["size"].is_number_integer()) out.archive_size = archive["size"].get<long long>();
        out.archive_signed = json_bool(archive, "signed", false);
        out.archive_verified = json_bool(archive, "verified", false);
    }
    const json& index = json_field(report, "index");
    if (index.is_object()) {
        out.has_index = true;
        out.index_count = index.contains("count") && index["count"].is_number_integer() ? index["count"].get<int>() : 0;
        out.index_signed = json_bool(index, "signed", false);
        out.index_file = json_string(index, "file", "index.json");
        if (out.index_file.empty()) out.index_file = "index.json";
        out.index_signature_file = json_string(index, "signature");
        // The verify report's index record only carries file/count/signed/
        // signature; index signatures are ed25519-only in this CLI.
        out.index_alg = out.index_signed ? std::string("ed25519") : std::string();
    }
    return out;
}

// Basename that tolerates both POSIX and Windows separators (CLI JSON paths
// use the host separator; logs/tests compare short names like index.json.sig).
std::string release_path_basename(const std::string& path) {
    const size_t slash = path.find_last_of("/\\");
    return slash == std::string::npos ? path : path.substr(slash + 1);
}

// Parse the additive `index` record from a pack-mode release report
// (`--with-index`).  The key is present exactly when `--with-index` was
// requested; it is null until indexing actually runs (pack/verify failure).
// `entry_files` holds the indexed archive file names (for self-test/tooltip).
ReleaseIndexSummary parse_release_index_summary(const json& report) {
    ReleaseIndexSummary out;
    if (!report.is_object() || !report.contains("index")) return out;
    out.requested = true;
    const json& index = report["index"];
    if (!index.is_object()) return out;
    out.present = true;
    out.path = json_string(index, "path");
    out.file = release_path_basename(out.path);
    if (out.file.empty()) out.file = "index.json";
    if (index.contains("count") && index["count"].is_number_integer()) out.count = index["count"].get<int>();
    if (index.contains("returncode") && index["returncode"].is_number_integer()) out.returncode = index["returncode"].get<int>();
    for (const auto& item : json_field(index, "entries")) {
        if (!item.is_object()) continue;
        const std::string file = json_string(item, "file");
        if (!file.empty()) out.entry_files.push_back(file);
    }
    const json& signature = json_field(index, "signature");
    if (signature.is_object()) {
        out.is_signed = json_bool(signature, "signed", false);
        out.alg = json_string(signature, "alg", "ed25519");
        if (out.alg.empty()) out.alg = "ed25519";
        out.signature_path = json_string(signature, "path");
        out.signature_file = release_path_basename(out.signature_path);
    }
    // `release --with-index --key --pub` signs index.json with the same key
    // used for the archive and verifies the archive with --pub; it does not
    // separately verify index.json.sig.  `verified` therefore reflects that
    // the signing keypair was verified through the archive (--pub supplied and
    // matched).  Key-without-pub stays signed=true / verified=false; the CLI
    // warning surfaces the unverified signature.
    const json& archive = json_field(report, "archive");
    out.verified = out.is_signed && archive.is_object() && json_bool(archive, "verified", false);
    return out;
}

// Signed/unsigned/verified status tokens shared by the summary card, inline
// line, log and `Copy summary`:
//   1 mods, signed=true, ed25519, verified=true, signature=index.json.sig
//   1 mods, signed=false, verified=false
//   not generated  (--with-index requested but `index` is null / not recorded)
std::string index_status_detail(const ReleaseIndexSummary& index) {
    if (!index.present) return "not generated";
    std::string out = std::to_string(index.count) + " mods, signed=" + (index.is_signed ? "true" : "false");
    if (index.is_signed) {
        out += ", " + (index.alg.empty() ? std::string("ed25519") : index.alg);
        out += ", verified=" + std::string(index.verified ? "true" : "false");
        if (!index.signature_file.empty()) out += ", signature=" + index.signature_file;
    } else {
        out += ", verified=false";
    }
    if (index.returncode != 0) out += ", returncode=" + std::to_string(index.returncode);
    return out;
}

// `index.json (1 mods, signed=true, ed25519, verified=true, signature=index.json.sig)`
// or `not generated` when `--with-index` was requested but no index exists.
std::string index_summary_line(const ReleaseIndexSummary& index) {
    if (!index.requested) return {};
    if (!index.present) return "not generated";
    return (index.file.empty() ? std::string("index.json") : index.file) + " (" + index_status_detail(index) + ")";
}

// `[release] index: <path> (1 mods, signed=true, ed25519, verified=true, signature=index.json.sig)`
std::string release_index_log_line(const ReleaseIndexSummary& index) {
    if (!index.requested) return {};
    if (!index.present) return "index: not generated";
    return "index: " + index.path + " (" + index_status_detail(index) + ")";
}

// Verify-archive report index summary: `index.json (1 mods, signed=true,
// ed25519, signature=index.json.sig, format-only)` or `index.json (1 mods,
// signed=false)`; `none` when the bundle has no index.  The verify CLI only
// checks the index/signature format, never authenticates it (`format-only`).
std::string verify_index_summary_line(const VerifyArchiveSummary& summary) {
    if (!summary.has_index) return "none";
    const std::string file = summary.index_file.empty() ? std::string("index.json") : summary.index_file;
    std::string out = file + " (" + std::to_string(summary.index_count) + " mods, signed=" + (summary.index_signed ? "true" : "false");
    if (summary.index_signed) {
        out += ", " + (summary.index_alg.empty() ? std::string("ed25519") : summary.index_alg);
        if (!summary.index_signature_file.empty()) out += ", signature=" + summary.index_signature_file;
        out += ", format-only";
    }
    out += ")";
    return out;
}

// `[release] bundle: ...` log detail (path, sha256, size and entry names).
std::string bundle_log_line(const BundleSummary& bundle) {
    if (!bundle.valid) return {};
    return "bundle: " + bundle.path + " (sha256 " + bundle.sha256 + ", " + std::to_string(bundle.size) + " bytes, entries=" +
           std::to_string(bundle.entries.size()) + ": " + join_strings(bundle.entries, ", ") + ")";
}

// Inline/summary line for a successful `release --archive` action.  With
// `index.requested` the index summary is appended (`· index: index.json (...)`);
// the bundle-only form is unchanged for archives run without `--with-index`.
std::string release_archive_ok_log_line(const BundleSummary& bundle, const ReleaseIndexSummary& index = {}) {
    if (!bundle.valid) return "release archive OK";
    std::string out = "release archive OK: " + bundle.path + " (" + std::to_string(bundle.size) + " bytes, " +
                      std::to_string(bundle.entries.size()) + " entries, sha256 " + bundle.sha256 + ")";
    if (index.requested) out += " · index: " + index_summary_line(index);
    return out;
}

// Inline/summary line for the verify-archive action.  `path` is the verified
// bundle path (or the user input for fatal errors), `summary` is the parsed
// report (invalid when the CLI exited 2 / produced no JSON) and `error` is the
// fatal/launch message.
std::string verify_archive_log_line(const std::string& path, const VerifyArchiveSummary& summary, const std::string& error) {
    const std::string shown_path = summary.valid && !summary.bundle.path.empty() ? summary.bundle.path : path;
    if (summary.valid) {
        if (summary.ok) {
            return "verify-archive OK: " + shown_path + " (" + std::to_string(summary.bundle.size) + " bytes, " +
                   std::to_string(summary.bundle.entries.size()) + " entries, sha256 " + summary.bundle.sha256 + ")";
        }
        return "verify-archive FAILED (" + std::to_string(summary.errors.size()) + " error(s), rc=" + std::to_string(summary.exit_code) + "): " +
               shown_path;
    }
    const std::string reason = error.empty() ? "no JSON report" : error;
    return "verify-archive failed (rc=" + std::to_string(summary.exit_code) + "): " + reason;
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
    const std::vector<std::string> args = build_release_args(mod, true, false, {}, {}, false);
    if (!rmwb::run_rmtool_json(state.bridge, args, result, exit_code, error)) {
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
    // Switching back to the read-only review replaces the pack-mode report in
    // `release_result`, so drop the previous archive action's inline state
    // (the files on disk are untouched; re-run the archive action to refresh
    // the bundle info).
    state.release_archive_ran = false;
    state.release_archive_ok = false;
    state.release_archive_error.clear();
    state.release_archive_exit_code = -1;
    state.release_archive_log.clear();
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

// Explicit Release-tab archive action: `rmtool release MOD --archive
// [--archive-name FILE] [--out DIR] [--with-index] [--key PRIVATE.pem]
// [--pub PUBLIC.pem] [--force] --json`.  Writes the .rmod, release.json,
// RELEASE.md, optional index.json (+ signed index.json.sig when --key is set)
// and the deterministic release bundle under --out (CLI default: dist
// relative to the Workbench working directory).  The pack-mode report is
// stored in `release_result` so the existing review summary/checks render it;
// the additive `bundle` and `index` records are parsed for the summary/log.
// Option combinations the CLI treats as fatal (`--pub` without `--key`,
// `--report-only` + `--with-index`, ...) are rejected before spawning and
// reported in the archive row/log; `--key` without `--pub` is allowed and the
// CLI warning ("signature not independently verified: ...") is logged and
// shown in the card.  A fatal CLI error (exit 2 / no JSON) keeps the previous
// review report and surfaces the CLI's `rmtool: error: ...` line in the
// archive row.  Key files are only passed by path to the CLI: their contents
// are never read or logged (the command echo contains the path, like
// `--sign-key`).
bool run_release_archive(AppState& state) {
    state.release_archive_ran = true;
    state.release_archive_ok = false;
    state.release_archive_error.clear();
    state.release_archive_exit_code = -1;
    state.release_archive_log.clear();
    if (state.selected < 0 || state.selected >= static_cast<int>(state.mods.size())) {
        state.release_archive_error = "no mod selected";
        state.release_archive_log = "release archive failed: no mod selected";
        state.status = "release archive failed";
        append_log(state, "[release] " + state.release_archive_log);
        return false;
    }
    const std::string mod = state.mods[state.selected];
    const std::string mod_label = fs::u8path(mod).filename().u8string();
    const std::string name = trim_copy(state.release_archive_name);
    const std::string out = trim_copy(state.release_archive_out);
    const std::string key = trim_copy(state.release_archive_key);
    const std::string pub = trim_copy(state.release_archive_pub);
    const bool with_index = state.release_archive_with_index;
    const ReleaseSignCheck option_check = release_sign_options_check(false, true, with_index, name, key, pub);
    if (!option_check.error.empty()) {
        state.release_archive_error = option_check.error;
        state.release_archive_log = "release archive failed: " + option_check.error;
        state.status = "release archive failed";
        append_log(state, "[release] " + state.release_archive_log);
        return false;
    }
    const std::vector<std::string> args =
        build_release_args(mod, false, true, name, out, state.release_archive_force, with_index, key, pub);
    json result;
    int code = 0;
    std::string error;
    if (!rmwb::run_rmtool_json(state.bridge, args, result, code, error)) {
        state.release_archive_error = cli_error_summary(error);
        state.release_archive_exit_code = code;
        state.release_archive_log = "release archive failed (rc=" + std::to_string(code) + "): " + state.release_archive_error;
        state.status = "release archive failed";
        append_log(state, "[release] " + mod_label + ": NOT READY (pack+archive, rc=" + std::to_string(code) + ")\n[release] " +
                               state.release_archive_error + "\n[release] command: " + format_command_line(args));
        return false;
    }
    state.release_archive_exit_code = code;
    state.release_result = result;
    state.release_exit_code = code;
    state.release_mod = mod;
    state.release_ran = true;
    state.release_available = true;
    state.release_error.clear();
    const BundleSummary bundle = parse_bundle_summary(result);
    const ReleaseIndexSummary index = parse_release_index_summary(result);
    // A successful --with-index run additionally requires the index record
    // (count > 0, returncode 0); unsigned with-index is fine (signature null).
    const bool index_ok = !with_index || (index.present && index.returncode == 0 && index.count > 0);
    const bool ok = json_bool(result, "ok", false) && code == 0 && bundle.valid && index_ok;
    state.release_archive_ok = ok;
    if (ok) {
        state.release_archive_log = release_archive_ok_log_line(bundle, index);
    } else {
        const std::string fallback =
            with_index && !index_ok ? "index record missing or incomplete (--with-index)" : "release did not succeed";
        state.release_archive_log = "release archive failed (rc=" + std::to_string(code) + "): " + cli_json_error(result, "", fallback);
    }
    state.status = ok ? "release archive OK" : "release archive failed";
    std::string log = "[release] " + mod_label + (ok ? ": READY" : ": NOT READY") + " (pack+archive, rc=" + std::to_string(code) + ")";
    if (bundle.valid) log += "\n[release] " + bundle_log_line(bundle);
    if (index.requested) log += "\n[release] " + release_index_log_line(index);
    // Surface CLI warnings (audit risk, key-without-pub unverified signature,
    // multi-archive index/bundle mismatch) in the log as well as the card.
    for (const auto& item : json_field(result, "warnings")) {
        if (item.is_string()) log += "\n[release] warning: " + item.get<std::string>();
    }
    if (!ok) {
        for (const auto& item : json_field(result, "errors")) {
            if (item.is_string()) log += "\n[release] error: " + item.get<std::string>();
        }
    }
    append_log(state, log + "\n[release] command: " + format_command_line(args));
    return ok;
}

// Read-only `rmtool release --verify-archive FILE --json` action.  Needs no
// Relink checkout and no mod selection (no MOD_DIR is passed); the CLI writes
// nothing.  Exit 0 -> OK; exit 1 -> verification failure with JSON (errors are
// parsed for the card, and the bundle summary is still shown); exit 2 / no JSON
// -> fatal error line only (e.g. archive not found).
bool run_release_verify(AppState& state) {
    state.release_verify_ran = true;
    state.release_verify_ok = false;
    state.release_verify_result = json();
    state.release_verify_error.clear();
    state.release_verify_log.clear();
    state.release_verify_exit_code = -1;
    state.release_verify_open = true;
    const std::string path_raw = trim_copy(state.release_verify_path);
    if (path_raw.empty()) {
        state.release_verify_error = "archive path required";
        state.release_verify_log = "verify-archive failed: archive path required";
        state.status = "verify-archive failed";
        append_log(state, "[verify-archive] " + state.release_verify_log);
        return false;
    }
    // Resolve relative to the Workbench working directory (same as the CLI) so
    // the log/card show the concrete file being verified.
    const std::string path = abs_from_cwd(path_raw).u8string();
    const std::vector<std::string> args = build_verify_archive_args(path);
    json result;
    int code = 0;
    std::string error;
    if (!rmwb::run_rmtool_json(state.bridge, args, result, code, error)) {
        state.release_verify_exit_code = code;
        state.release_verify_error = cli_error_summary(error);
        VerifyArchiveSummary fatal;
        fatal.exit_code = code;
        state.release_verify_log = verify_archive_log_line(path, fatal, state.release_verify_error);
        state.status = "verify-archive failed";
        append_log(state, "[verify-archive] " + state.release_verify_log + "\n[verify-archive] command: " + format_command_line(args));
        return false;
    }
    state.release_verify_exit_code = code;
    state.release_verify_result = result;
    const VerifyArchiveSummary summary = parse_verify_archive_report(result, code);
    state.release_verify_ok = summary.valid && summary.ok;
    if (summary.valid && !summary.ok && !summary.errors.empty()) {
        state.release_verify_error = summary.errors.front();
    } else if (!summary.valid) {
        state.release_verify_error = "invalid verify-archive report (missing mode=verify-archive/bundle/errors)";
    }
    state.release_verify_log = verify_archive_log_line(path, summary, state.release_verify_error);
    state.status = state.release_verify_ok ? "verify-archive OK" : "verify-archive failed";
    std::string log = "[verify-archive] " + state.release_verify_log;
    for (const std::string& item : summary.errors) log += "\n[verify-archive] error: " + item;
    append_log(state, log + "\n[verify-archive] command: " + format_command_line(args));
    return state.release_verify_ok;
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

// --------------------------------------------------------------------------- builder fields (locale / multi-level / style)

// Parse `LANG=TEXT` entries separated by ';' for --name-locale /
// --description-locale.  The CLI validates the language key (en/es/zh/ko/ja/
// fr/de/ru) and non-empty text and reports its own errors; here we only split
// entries and reject entries without a non-empty `LANG=` prefix so malformed
// input surfaces a clear builder error before spawning the CLI.
bool parse_locale_list(const char* flag, const std::string& raw, std::vector<std::string>& out, std::string& error) {
    out.clear();
    error.clear();
    const std::string text = trim_copy(raw);
    if (text.empty()) return true;
    size_t start = 0;
    while (start <= text.size()) {
        const size_t sep = text.find(';', start);
        const std::string item = trim_copy(text.substr(start, sep == std::string::npos ? std::string::npos : sep - start));
        if (!item.empty()) {
            const size_t eq = item.find('=');
            if (eq == std::string::npos || trim_copy(item.substr(0, eq)).empty()) {
                error = std::string("--") + flag + " entry must be LANG=TEXT: '" + item + "'";
                out.clear();
                return false;
            }
            out.push_back(item);
        }
        if (sep == std::string::npos) break;
        start = sep + 1;
    }
    return true;
}

// Pure argv builder for `rmtool --relink R content new ...` (asserted by
// --self-test).  Legacy item/armor/weapon invocations keep the original flag
// order and defaults; new options are appended only when set:
//  - weapon: --kire-level, --slots, --affinity (comma lists; --attack /
//    --kire-type / --defense already accept comma lists and pass through)
//  - style: --base / --kinds (always passed so an explicit empty value keeps
//    the CLI's "omit base" / "all kinds" meaning), --art-slots, --arts,
//    --style-id; --id is omitted (styles have no native integer ID)
//  - localization: repeated --name-locale / --description-locale entries
bool build_content_builder_args(const AppState& state, const std::vector<std::string>& name_locales,
                                const std::vector<std::string>& description_locales, std::vector<std::string>& args,
                                std::string& error) {
    args.clear();
    error.clear();
    const std::string type = trim_copy(state.builder_type);
    if (state.bridge.relink.empty()) {
        error = "relink path not set";
        return false;
    }
    if (type != "item" && type != "armor" && type != "weapon" && type != "style") {
        error = "--type must be item, armor, weapon or style: '" + type + "'";
        return false;
    }
    const bool style = type == "style";
    const bool weapon = type == "weapon";
    const std::string mod_id = trim_copy(state.builder_mod_id);
    const std::string native_id = trim_copy(state.builder_native_id);
    if (mod_id.empty()) {
        error = "mod id is required";
        return false;
    }
    if (!style && native_id.empty()) {
        error = "native id is required for item/armor/weapon content";
        return false;
    }
    if (trim_copy(state.builder_name).empty() && name_locales.empty()) {
        error = "name (or at least one --name-locale entry) is required";
        return false;
    }
    args = {"--relink", state.bridge.relink, "content", "new", mod_id, "--type", type};
    if (!style) {
        args.push_back("--id");
        args.push_back(native_id);
    }
    if (!state.builder_name.empty()) {
        args.push_back("--name");
        args.push_back(state.builder_name);
    }
    args.push_back("--dest");
    args.push_back(abs_from_cwd(state.builder_dest).u8string());
    args.push_back("--icon-type");
    args.push_back(state.builder_icon_type);
    args.push_back("--rarity");
    args.push_back(state.builder_rarity);
    args.push_back("--sell-price");
    args.push_back(state.builder_sell_price);
    args.push_back("--max-carry");
    args.push_back(state.builder_max_carry);
    args.push_back("--part");
    args.push_back(state.builder_part);
    args.push_back("--model-id");
    args.push_back(state.builder_model_id);
    args.push_back("--price");
    args.push_back(state.builder_price);
    args.push_back("--defense");
    args.push_back(state.builder_defense);
    args.push_back("--weapon-kind");
    args.push_back(state.builder_weapon_kind);
    args.push_back("--attack");
    args.push_back(state.builder_attack);
    args.push_back("--kire-type");
    args.push_back(state.builder_kire_type);
    if (!state.builder_description.empty()) {
        args.push_back("--description");
        args.push_back(state.builder_description);
    }
    if (!state.builder_content_key.empty()) {
        args.push_back("--content-key");
        args.push_back(state.builder_content_key);
    }
    if (weapon) {
        const std::pair<const char*, const std::string*> optional[] = {
            {"--kire-level", &state.builder_kire_level},
            {"--slots", &state.builder_slots},
            {"--affinity", &state.builder_affinity},
        };
        for (const auto& [flag, value] : optional) {
            const std::string trimmed = trim_copy(*value);
            if (trimmed.empty()) continue;
            args.push_back(flag);
            args.push_back(trimmed);
        }
    }
    if (style) {
        // Always pass base/kinds: an empty base means "omit base" and empty
        // kinds means "all kinds" in the CLI; omitting them would silently
        // fall back to the CLI defaults (guild / gs).
        args.push_back("--base");
        args.push_back(trim_copy(state.builder_style_base));
        args.push_back("--kinds");
        args.push_back(trim_copy(state.builder_style_kinds));
        const std::pair<const char*, const std::string*> optional[] = {
            {"--art-slots", &state.builder_style_art_slots},
            {"--arts", &state.builder_style_arts},
            {"--style-id", &state.builder_style_id},
        };
        for (const auto& [flag, value] : optional) {
            const std::string trimmed = trim_copy(*value);
            if (trimmed.empty()) continue;
            args.push_back(flag);
            args.push_back(trimmed);
        }
    }
    for (const std::string& entry : name_locales) {
        args.push_back("--name-locale");
        args.push_back(entry);
    }
    for (const std::string& entry : description_locales) {
        args.push_back("--description-locale");
        args.push_back(entry);
    }
    return true;
}

bool run_content_builder(AppState& state) {
    if (state.bridge.relink.empty()) {
        state.status = "relink path not set";
        append_log(state, "[builder] set the Relink path first");
        return false;
    }
    std::vector<std::string> name_locales;
    std::vector<std::string> description_locales;
    std::string error;
    if (!parse_locale_list("name-locale", state.builder_name_locales, name_locales, error) ||
        !parse_locale_list("description-locale", state.builder_description_locales, description_locales, error)) {
        state.status = "builder fields invalid";
        state.builder_output = "builder validation failed: " + error;
        append_log(state, "[builder] " + error);
        return false;
    }
    const bool style = trim_copy(state.builder_type) == "style";
    if (trim_copy(state.builder_mod_id).empty() || (!style && trim_copy(state.builder_native_id).empty()) ||
        (trim_copy(state.builder_name).empty() && name_locales.empty())) {
        state.status = "builder fields missing";
        append_log(state, style ? "[builder] mod id and name (or --name-locale) are required"
                                : "[builder] mod id, native id and name (or --name-locale) are required");
        return false;
    }
    std::vector<std::string> args;
    if (!build_content_builder_args(state, name_locales, description_locales, args, error)) {
        state.status = "builder fields invalid";
        state.builder_output = "builder validation failed: " + error;
        append_log(state, "[builder] " + error);
        return false;
    }
    std::string output;
    int code = -1;
    std::string run_error;
    if (!rmwb::run_rmtool(state.bridge, args, output, code, run_error)) {
        state.status = "builder failed to start";
        state.builder_output = run_error;
        append_log(state, "[builder] " + run_error);
        return false;
    }
    state.builder_output = output;
    state.status = code == 0 ? "content builder OK" : "content builder failed";
    append_log(state, "[builder] rc=" + std::to_string(code) + "\n" + clip_output(output, 1200));
    return code == 0;
}

// Prefill the single-entry Builder with a demo entry for screenshots/demos
// (`--builder-demo item|armor|weapon|style`).  Pure UI state only: nothing is
// generated or written until the user clicks Generate content mod.
bool apply_builder_demo(AppState& state, const std::string& kind) {
    if (kind == "item") {
        state.builder_type = "item";
        state.builder_mod_id = "demo-item";
        state.builder_native_id = "5301";
        state.builder_name = "Demo Item";
        state.builder_name_locales = "zh=演示道具";
        state.builder_description = "Demo item generated from the Workbench builder";
        state.builder_description_locales = "zh=由工作台构建器生成的演示道具";
        state.builder_icon_type = "20";
        state.builder_rarity = "2";
        state.builder_sell_price = "3";
        state.builder_max_carry = "10";
    } else if (kind == "armor") {
        state.builder_type = "armor";
        state.builder_mod_id = "demo-armor";
        state.builder_native_id = "1401";
        state.builder_name = "Demo Armor";
        state.builder_name_locales = "zh=演示防具";
        state.builder_description = "Demo armor with three defense levels";
        state.builder_description_locales = "zh=带三级防御的演示防具";
        state.builder_part = "0";
        state.builder_model_id = "1";
        state.builder_price = "180";
        state.builder_defense = "12,20,30";
    } else if (kind == "weapon") {
        state.builder_type = "weapon";
        state.builder_mod_id = "demo-weapon";
        state.builder_native_id = "31001";
        state.builder_name = "Demo Weapon";
        state.builder_name_locales = "zh=演示武器";
        state.builder_description = "Demo weapon with two upgrade levels";
        state.builder_description_locales = "zh=带两级强化的演示武器";
        state.builder_weapon_kind = "gs";
        state.builder_attack = "82,100";
        state.builder_kire_type = "1,2";
        state.builder_kire_level = "0,1";
        state.builder_slots = "1,2";
        state.builder_affinity = "0,10";
        state.builder_defense = "12,20";
        state.builder_model_id = "1";
        state.builder_price = "180";
        state.builder_rarity = "2";
    } else if (kind == "style") {
        state.builder_type = "style";
        state.builder_mod_id = "demo-style";
        state.builder_native_id.clear();
        state.builder_name = "Demo Style";
        state.builder_name_locales = "zh=演示风格";
        state.builder_description = "Demo striker style for great sword and long sword";
        state.builder_description_locales = "zh=适用于大剑与太刀的演示勇者风格";
        state.builder_style_base = "striker";
        state.builder_style_kinds = "gs,ls";
        state.builder_style_art_slots = "2";
        state.builder_style_arts = "1,2";
        state.builder_style_id = "123";
    } else {
        return false;
    }
    state.pending_tab = TabBuilder;
    state.open_builder.clear();
    return true;
}

// --------------------------------------------------------------------------- coexist scan + cross-mod workspace overview

// Normalize a path for comparison (absolute, lexically normal, generic UTF-8).
// Workspace-scan paths and CLI JSON targets may be relative; resolve both
// against the same cwd so relative/absolute spellings still compare equal.
std::string comparison_path(const std::string& raw) {
    if (raw.empty()) return {};
    std::error_code ec;
    fs::path path = fs::u8path(raw);
    if (path.is_relative()) path = fs::current_path(ec) / path;
    return path.lexically_normal().generic_u8string();
}

bool same_path(const std::string& a, const std::string& b) {
    if (a.empty() || b.empty()) return false;
    if (a == b) return true;
    const std::string na = comparison_path(a);
    const std::string nb = comparison_path(b);
    return !na.empty() && na == nb;
}

// Known legacy mhgu-sdk content plugin NRO basenames (mirror of
// rmtool.coexist.LEGACY_SDK_NRO_NAMES).  The CLI already emits the advisory
// warning; this helper only flags the artifact row and picks the legacy card.
bool is_legacy_sdk_nro(const std::string& path) {
    std::string name = fs::u8path(path).filename().u8string();
    std::transform(name.begin(), name.end(), name.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
    return name == "mhgu-sdk.nro" || name == "mhgu_sdk_runtime.nro";
}

bool coexist_warning_is_legacy(const std::string& warning) {
    return warning.find("legacy mhgu-sdk") != std::string::npos || warning.find("mhgu-sdk.nro") != std::string::npos ||
           warning.find("mhgu_sdk_runtime.nro") != std::string::npos;
}

// Run `rmtool coexist --json <root>`.  Fatal errors (exit 2) print
// `rmtool: error: ...` on stderr *and* a JSON error report on stdout, and the
// bridge merges both streams; parse_cli_json() accepts either pure JSON or
// "error line + JSON".  Returns true when a JSON report was parsed (even if
// `ok` is false); `output` keeps the raw merged text for error display.
bool fetch_coexist_report(const rmwb::BridgeOptions& bridge, const std::string& root, json& result, int& exit_code,
                          std::string& output, std::string& error) {
    result = json();
    exit_code = 0;
    output.clear();
    error.clear();
    if (!rmwb::run_rmtool(bridge, {"coexist", "--json", root}, output, exit_code, error)) {
        error = error.empty() ? "failed to run rmtool coexist" : error;
        return false;
    }
    if (!parse_cli_json(output, result)) {
        error = "invalid JSON from rmtool coexist";
        if (!output.empty()) error += "\n--- output ---\n" + output;
        result = json();
        return false;
    }
    return true;
}

// Read-only workspace coexistence scan for the Coexist tab (no writes; the
// existing CLI only reports presence/warnings).
bool run_coexist_scan(AppState& state) {
    state.coexist_ran = true;
    state.coexist_result = json();
    state.coexist_error.clear();
    state.coexist_output.clear();
    state.coexist_available = true;
    state.coexist_exit_code = -1;
    state.coexist_root = state.workspace;
    const std::string root = trim_copy(state.workspace);
    json result;
    int code = 0;
    std::string output;
    std::string error;
    if (!fetch_coexist_report(state.bridge, root, result, code, output, error)) {
        state.coexist_available = !cli_command_missing(error);
        state.coexist_error = cli_error_summary(error);
        state.coexist_output = clip_output(output.empty() ? error : output, 4000);
        state.status = state.coexist_available ? "coexist scan failed" : "coexist unavailable";
        append_log(state, std::string("[coexist] ") + (state.coexist_available ? "" : "command unavailable: ") + clip_output(error, 800));
        return false;
    }
    state.coexist_result = result;
    state.coexist_exit_code = code;
    state.coexist_output = clip_output(output, 4000);
    const bool ok = json_bool(result, "ok", false);
    if (!ok) {
        state.coexist_error = cli_json_error(result, output, "coexist scan failed");
        state.status = "coexist scan failed";
        append_log(state, "[coexist] scan failed (rc=" + std::to_string(code) + "): " + state.coexist_error);
        return false;
    }
    const int rm_count = result.contains("rm") && result["rm"].is_object() ? static_cast<int>(json_array_size(result["rm"], "mods")) : 0;
    const int forge_count =
        result.contains("forge") && result["forge"].is_object() ? static_cast<int>(json_array_size(result["forge"], "artifacts")) : 0;
    const bool both = json_bool(result, "both_present", false);
    const size_t warnings = json_array_size(result, "warnings");
    state.status = "coexist scan OK";
    append_log(state, "[coexist] read-only scan root=" + root + " rm=" + std::to_string(rm_count) + " forge=" + std::to_string(forge_count) +
                           " both_present=" + (both ? "true" : "false") + " warnings=" + std::to_string(warnings));
    return true;
}

// Cross-mod overview (Diagnostics > Workspace overview).  Five existing CLI
// commands, one subprocess each regardless of mod count: `list --json` for
// id/kind/name (+ any mods beyond the bounded workspace scan), one batched
// `check --json MOD...`, one batched `audit --json MOD...`, one workspace
// `deps --json ROOT`, and one `coexist --json ROOT`.  `check`/`audit` are
// capped at kOverviewMaxMods mods (rows beyond the cap stay "not checked" and
// the summary is marked partial); per-source failures/missing results are
// tracked separately so the UI never reports a failed source as OK.
constexpr size_t kOverviewMaxMods = 250;

bool run_workspace_overview(AppState& state) {
    OverviewState& ov = state.overview;
    ov = OverviewState{};
    ov.ran = true;
    ov.root = state.workspace;
    ov.generated_at = timestamp_now();
    const std::string root = trim_copy(state.workspace);
    std::error_code ec;
    if (root.empty() || !fs::is_directory(fs::u8path(root), ec)) {
        const std::string missing = "workspace not found: " + state.workspace;
        ov.list_error = ov.check_error = ov.audit_error = ov.deps_error = ov.coexist_error = missing;
        ov.check_skipped = ov.audit_skipped = ov.deps_skipped = true;
        ov.partial = true;
        state.status = "overview failed";
        append_log(state, "[overview] " + missing);
        return false;
    }

    // --- rows: bounded workspace scan first (sidebar order), then `rmtool
    // list` overlays id/kind/name and contributes any mods the scan missed.
    std::map<std::string, size_t> row_by_path;
    auto add_row = [&](const std::string& path, const ModRowInfo& info) -> size_t {
        const std::string key = comparison_path(path);
        auto it = row_by_path.find(key);
        if (it != row_by_path.end()) return it->second;
        OverviewRow row;
        row.path = path;
        row.id = info.id;
        row.kind = info.kind;
        row.name = info.name;
        ov.rows.push_back(row);
        const size_t index = ov.rows.size() - 1;
        row_by_path[key] = index;
        return index;
    };
    for (const std::string& path : state.mods) add_row(path, mod_row_info(path));
    {
        json list_result;
        int code = 0;
        std::string error;
        bool ok = rmwb::run_rmtool_json(state.bridge, {"list", "--json", root}, list_result, code, error);
        if (ok && !(list_result.is_object() && list_result.contains("mods") && list_result["mods"].is_array())) {
            ok = false;
            error = "invalid list report: missing mods array";
        }
        ov.list_code = code;
        if (ok) {
            ov.list_ok = true;
            for (const auto& mod : list_result["mods"]) {
                if (!mod.is_object()) continue;
                std::string dir = json_string(mod, "directory");
                if (dir.empty()) dir = json_string(mod, "path");
                if (dir.empty()) continue;
                size_t index;
                auto it = row_by_path.find(comparison_path(dir));
                if (it == row_by_path.end()) {
                    ModRowInfo fallback;
                    fallback.id = json_string(mod, "id", fs::u8path(dir).filename().u8string());
                    fallback.kind = json_string(mod, "kind");
                    fallback.name = json_string(mod, "name");
                    index = add_row(dir, fallback);
                } else {
                    index = it->second;
                }
                OverviewRow& row = ov.rows[index];
                const std::string id = json_string(mod, "id");
                const std::string kind = json_string(mod, "kind");
                const std::string name = json_string(mod, "name");
                if (!id.empty()) row.id = id;
                if (!kind.empty()) row.kind = kind;
                if (!name.empty()) row.name = name;
            }
        } else {
            ov.list_error = cli_error_summary(error);
        }
    }

    ov.mods_total = static_cast<int>(ov.rows.size());
    std::vector<size_t> batch;
    for (size_t i = 0; i < ov.rows.size() && i < kOverviewMaxMods; ++i) batch.push_back(i);
    ov.mods_checked = static_cast<int>(batch.size());
    ov.truncated = ov.rows.size() > batch.size();
    std::vector<std::string> batch_paths;
    batch_paths.reserve(batch.size());
    for (size_t index : batch) batch_paths.push_back(ov.rows[index].path);
    auto find_row_for = [&](const std::string& path, const std::string& id, size_t& out) -> bool {
        if (!path.empty()) {
            auto it = row_by_path.find(comparison_path(path));
            if (it != row_by_path.end()) {
                out = it->second;
                return true;
            }
            for (size_t i = 0; i < ov.rows.size(); ++i) {
                if (same_path(ov.rows[i].path, path)) {
                    out = i;
                    return true;
                }
            }
        }
        if (!id.empty()) {
            for (size_t i = 0; i < ov.rows.size(); ++i) {
                if (ov.rows[i].id == id) {
                    out = i;
                    return true;
                }
            }
        }
        return false;
    };

    // --- check: one `rmtool check --json <mods...>` batch
    if (!batch_paths.empty()) {
        std::vector<std::string> args = {"check", "--json"};
        args.insert(args.end(), batch_paths.begin(), batch_paths.end());
        json result;
        int code = 0;
        std::string error;
        bool ok = rmwb::run_rmtool_json(state.bridge, args, result, code, error);
        if (ok && !(result.is_object() && result.contains("results") && result["results"].is_array())) {
            ok = false;
            error = "invalid check report: missing results array";
        }
        ov.check_code = code;
        if (ok) {
            ov.check_ok = true;
            std::vector<bool> matched(ov.rows.size(), false);
            for (const auto& entry : result["results"]) {
                if (!entry.is_object()) continue;
                size_t index = 0;
                if (!find_row_for(json_string(entry, "target"), std::string(), index)) continue;
                matched[index] = true;
                OverviewRow& row = ov.rows[index];
                row.check_ran = true;
                row.check_errors = static_cast<int>(json_array_size(entry, "errors"));
                row.check_warnings = static_cast<int>(json_array_size(entry, "warnings"));
            }
            for (size_t index : batch) {
                if (matched[index]) continue;
                ov.rows[index].check_failed = true;
                ov.partial = true;
            }
            for (const auto& row : ov.rows) {
                if (!row.check_ran) continue;
                ov.check_errors += row.check_errors;
                ov.check_warnings += row.check_warnings;
                if (row.check_errors > 0) ++ov.check_mod_errors;
                if (row.check_warnings > 0) ++ov.check_mod_warnings;
            }
        } else {
            ov.check_error = cli_error_summary(error);
            for (size_t index : batch) ov.rows[index].check_failed = true;
        }
    } else {
        ov.check_skipped = true;
    }

    // --- audit: one `rmtool audit --json <mods...>` batch (JSON array)
    if (!batch_paths.empty()) {
        std::vector<std::string> args = {"audit", "--json"};
        args.insert(args.end(), batch_paths.begin(), batch_paths.end());
        json result;
        int code = 0;
        std::string error;
        bool ok = rmwb::run_rmtool_json(state.bridge, args, result, code, error);
        if (ok && !result.is_array()) {
            ok = false;
            error = "invalid audit report: expected an array";
        }
        ov.audit_code = code;
        if (ok) {
            ov.audit_ok = true;
            std::vector<bool> matched(ov.rows.size(), false);
            for (const auto& entry : result) {
                if (!entry.is_object()) continue;
                size_t index = 0;
                if (!find_row_for(json_string(entry, "dir"), json_string(entry, "id"), index)) continue;
                matched[index] = true;
                OverviewRow& row = ov.rows[index];
                row.audit_ran = true;
                row.audit_risk = json_string(entry, "risk");
                row.audit_errors = static_cast<int>(json_array_size(entry, "errors"));
                row.audit_warnings = static_cast<int>(json_array_size(entry, "warnings"));
                int hits = 0;
                if (entry.contains("hits") && entry["hits"].is_object()) {
                    for (auto sev = entry["hits"].begin(); sev != entry["hits"].end(); ++sev) {
                        if (!sev.value().is_object()) continue;
                        for (auto cat = sev.value().begin(); cat != sev.value().end(); ++cat) {
                            if (cat.value().is_array()) hits += static_cast<int>(cat.value().size());
                        }
                    }
                }
                row.audit_hits = hits;
            }
            for (size_t index : batch) {
                if (matched[index]) continue;
                ov.rows[index].audit_failed = true;
                ov.partial = true;
            }
            for (const auto& row : ov.rows) {
                if (!row.audit_ran) continue;
                if (row.audit_risk == "high") ++ov.audit_high;
                else if (row.audit_risk == "medium") ++ov.audit_medium;
                else if (row.audit_risk == "low") ++ov.audit_low;
                else ++ov.audit_unknown;
                ov.audit_errors += row.audit_errors;
                ov.audit_warnings += row.audit_warnings;
                ov.audit_hits += row.audit_hits;
            }
        } else {
            ov.audit_error = cli_error_summary(error);
            for (size_t index : batch) ov.rows[index].audit_failed = true;
        }
    } else {
        ov.audit_skipped = true;
    }

    // --- deps: one `rmtool deps --json <workspace>` report; attribute
    // edges/conflicts/advisories/issues to every row they mention (from/to or
    // mod/peer).  Issues with no matching row are counted as unattributed.
    if (!batch_paths.empty()) {
        json result;
        int code = 0;
        std::string error;
        bool ok = rmwb::run_rmtool_json(state.bridge, {"deps", root, "--json"}, result, code, error);
        if (ok && !(result.is_object() && result.contains("mods") && result["mods"].is_array() && result.contains("edges") &&
                    result["edges"].is_array())) {
            ok = false;
            error = "invalid deps report: missing mods/edges arrays";
        }
        ov.deps_code = code;
        if (ok) {
            ov.deps_ok = true;
            ov.deps_issue_ok = json_bool(result, "ok", false);
            ov.deps_mods = static_cast<int>(json_array_size(result, "mods"));
            std::map<std::string, size_t> row_by_id;
            for (size_t i = 0; i < ov.rows.size(); ++i) {
                if (!ov.rows[i].id.empty()) row_by_id.emplace(ov.rows[i].id, i);
            }
            // Attribute one deps item to every distinct row it mentions; returns
            // false when none of from/to/mod/peer matches a known row.
            auto bump_rows = [&](const json& item, auto&& fn) -> bool {
                std::vector<size_t> seen;
                for (const char* key : {"from", "to", "mod", "peer"}) {
                    const std::string id = json_string(item, key);
                    if (id.empty()) continue;
                    auto it = row_by_id.find(id);
                    if (it == row_by_id.end()) continue;
                    if (std::find(seen.begin(), seen.end(), it->second) != seen.end()) continue;
                    seen.push_back(it->second);
                    fn(ov.rows[it->second]);
                }
                return !seen.empty();
            };
            auto each_object = [&](const char* key, auto&& fn) {
                if (!result.contains(key) || !result[key].is_array()) return;
                for (const auto& item : result[key]) {
                    if (item.is_object()) fn(item);
                }
            };
            each_object("edges", [&](const json& item) {
                ov.deps_edges += 1;
                bump_rows(item, [](OverviewRow& row) { row.deps_edges += 1; });
            });
            each_object("conflicts", [&](const json& item) {
                ov.deps_conflicts += 1;
                bump_rows(item, [](OverviewRow& row) { row.deps_conflicts += 1; });
            });
            each_object("soft_conflicts", [&](const json& item) {
                ov.deps_soft_conflicts += 1;
                bump_rows(item, [](OverviewRow& row) { row.deps_soft_conflicts += 1; });
            });
            each_object("advisories", [&](const json& item) {
                ov.deps_advisories += 1;
                bump_rows(item, [](OverviewRow& row) { row.deps_advisories += 1; });
            });
            each_object("issues", [&](const json& item) {
                ov.deps_issues += 1;
                const std::string severity = json_string(item, "severity", "error");
                if (severity == "error") ov.deps_errors += 1;
                else ov.deps_warnings += 1;
                const bool attributed = bump_rows(item, [&](OverviewRow& row) {
                    row.deps_issues += 1;
                    if (severity == "error") row.deps_issue_errors += 1;
                    else row.deps_issue_warnings += 1;
                });
                if (!attributed) ++ov.deps_unattributed;
            });
            for (auto& row : ov.rows) row.deps_ran = true;
        } else {
            ov.deps_error = cli_error_summary(error);
            for (size_t index : batch) ov.rows[index].deps_failed = true;
        }
    } else {
        ov.deps_skipped = true;
    }

    // --- coexist: read-only workspace scan summary
    {
        json result;
        int code = 0;
        std::string output;
        std::string error;
        if (fetch_coexist_report(state.bridge, root, result, code, output, error)) {
            ov.coexist_code = code;
            if (json_bool(result, "ok", false)) {
                ov.coexist_ok = true;
                ov.coexist_both_present = json_bool(result, "both_present", false);
                ov.coexist_rm = result.contains("rm") && result["rm"].is_object() ? static_cast<int>(json_array_size(result["rm"], "mods")) : 0;
                ov.coexist_forge =
                    result.contains("forge") && result["forge"].is_object() ? static_cast<int>(json_array_size(result["forge"], "artifacts")) : 0;
                ov.coexist_warnings = static_cast<int>(json_array_size(result, "warnings"));
                if (result.contains("forge") && result["forge"].is_object() && result["forge"].contains("artifacts") &&
                    result["forge"]["artifacts"].is_array()) {
                    for (const auto& artifact : result["forge"]["artifacts"]) {
                        if (artifact.is_object() && is_legacy_sdk_nro(json_string(artifact, "path"))) ++ov.coexist_legacy;
                    }
                }
            } else {
                ov.coexist_error = cli_json_error(result, output, "coexist scan failed");
            }
        } else {
            ov.coexist_error = cli_command_missing(error) ? "coexist command unavailable" : cli_error_summary(error);
        }
    }

    ov.partial = ov.partial || ov.truncated || !ov.list_ok || (!ov.check_ok && !ov.check_skipped) ||
                 (!ov.audit_ok && !ov.audit_skipped) || (!ov.deps_ok && !ov.deps_skipped) || !ov.coexist_ok;
    const int ok_sources = (ov.list_ok ? 1 : 0) + ((ov.check_ok || ov.check_skipped) ? 1 : 0) +
                           ((ov.audit_ok || ov.audit_skipped) ? 1 : 0) + ((ov.deps_ok || ov.deps_skipped) ? 1 : 0) +
                           (ov.coexist_ok ? 1 : 0);
    state.status = ov.partial ? (ok_sources > 0 ? "overview partial" : "overview failed") : "overview refreshed";
    append_log(state, "[overview] root=" + root + " mods=" + std::to_string(ov.mods_total) + " checked=" + std::to_string(ov.mods_checked) +
                           " list=" + (ov.list_ok ? "ok" : "FAILED") +
                           " check=" + (ov.check_skipped ? "skipped" : (ov.check_ok ? "ok" : "FAILED")) +
                           " audit=" + (ov.audit_skipped ? "skipped" : (ov.audit_ok ? "ok" : "FAILED")) +
                           " deps=" + (ov.deps_skipped ? "skipped" : (ov.deps_ok ? "ok" : "FAILED")) +
                           " coexist=" + (ov.coexist_ok ? "ok" : "FAILED"));
    auto log_failure = [&](const char* name, const std::string& message) {
        if (!message.empty()) append_log(state, std::string("[overview] ") + name + " failed: " + clip_output(message, 500));
    };
    log_failure("list", ov.list_error);
    log_failure("check", ov.check_error);
    log_failure("audit", ov.audit_error);
    log_failure("deps", ov.deps_error);
    log_failure("coexist", ov.coexist_error);
    if (ov.truncated) {
        append_log(state, "[overview] checked the first " + std::to_string(ov.mods_checked) + " of " + std::to_string(ov.mods_total) +
                              " mods (overview cap=" + std::to_string(kOverviewMaxMods) + "); remaining rows marked not checked");
    }
    return ok_sources > 0;
}

// --------------------------------------------------------------------------- dependency graph (Load plan > 依赖图)

// Run `rmtool deps --json <workspace>`.  `deps` exits 1 when dependency issues
// are found but still prints a valid report (chart data); fatal errors (missing
// target / no mods / CLI unavailable) exit 2 with only `rmtool: error: ...` on
// the merged stream.  Returns true only when a JSON report was parsed; `output`
// keeps the raw merged text for the error state.  No files are written and no
// mod code runs (same read-only contract as the CLI).
bool fetch_deps_graph_report(const rmwb::BridgeOptions& bridge, const std::string& root, json& result, int& exit_code,
                             std::string& output, std::string& error) {
    result = json();
    exit_code = 0;
    output.clear();
    error.clear();
    if (!rmwb::run_rmtool(bridge, {"deps", "--json", root}, output, exit_code, error)) {
        error = error.empty() ? "failed to run rmtool deps" : error;
        return false;
    }
    if (!parse_cli_json(output, result)) {
        error = cli_error_summary(output);
        if (error.empty()) error = "invalid JSON from rmtool deps";
        result = json();
        return false;
    }
    return true;
}

// Fetch + build the graph model/layout for the current workspace.  A failed run
// keeps `attempted=true`, `model.valid=false` and an error message so the UI can
// render the error state; a report whose `ok` is false (missing deps, conflicts,
// cycles...) is still a successful graph load (`model.valid=true`,
// `model.ok=false`, status `graph issues`).  Read-only.
bool run_deps_graph(AppState& state) {
    DepGraphState& graph = state.graph;
    graph.attempted = true;
    graph.pending = false;
    graph.workspace = state.workspace;
    graph.result = json();
    graph.model = depgraph::Model{};
    graph.layout = depgraph::Layout{};
    graph.error.clear();
    graph.output.clear();
    graph.available = true;
    graph.ok = false;
    graph.exit_code = -1;
    graph.hovered_node = graph.hovered_edge = graph.press_node = -1;
    graph.press_active = false;
    graph.dragged = false;
    graph.drag_distance = 0.0f;
    graph.auto_fit = true;
    graph.view = depgraph::View{};

    const std::string root = trim_copy(state.workspace);
    json result;
    int code = 0;
    std::string output;
    std::string error;
    if (!fetch_deps_graph_report(state.bridge, root, result, code, output, error)) {
        graph.available = !cli_command_missing(error);
        graph.error = error.empty() ? "rmtool deps failed" : error;
        graph.output = clip_output(output.empty() ? error : output, 4000);
        graph.exit_code = code;
        state.status = graph.available ? "graph failed" : "graph unavailable";
        append_log(state, std::string("[graph] ") + (graph.available ? "" : "command unavailable: ") + clip_output(graph.error, 800));
        return false;
    }
    depgraph::Model model = depgraph::build_model(result);
    if (!model.valid) {
        graph.error = model.error.empty() ? "invalid deps report" : model.error;
        graph.output = clip_output(output, 4000);
        graph.exit_code = code;
        state.status = "graph failed";
        append_log(state, "[graph] invalid deps report: " + graph.error);
        return false;
    }
    graph.result = result;
    graph.exit_code = code;
    graph.available = true;
    graph.ok = model.ok;
    graph.model = std::move(model);
    graph.layout = depgraph::compute_layout(graph.model);
    state.status = graph.ok ? "graph loaded" : "graph issues";
    char line[256];
    std::snprintf(line, sizeof line, "[graph] root=%s mods=%zu deps=%zu edges=%zu cycles=%d issues=%d/%d (rc=%d, ok=%s)",
                  root.c_str(), graph.model.nodes.size(), graph.model.dependency_edge_count, graph.model.edges.size(),
                  graph.model.cycle_count, graph.model.error_count, graph.model.warning_count, code, graph.ok ? "true" : "false");
    append_log(state, line);
    return true;
}

// Click a graph node: select the matching mod in the sidebar (by directory, so
// an id/folder mismatch such as `relink-town-demo` in `town/` still resolves).
// Unresolved targets and graph-only siblings (e.g. --workspace points at one mod
// dir while `deps` reads its parent siblings) cannot be selected; log instead.
bool graph_select_node(AppState& state, int node_index) {
    const depgraph::Model& model = state.graph.model;
    if (node_index < 0 || node_index >= static_cast<int>(model.nodes.size())) return false;
    const depgraph::Node& node = model.nodes[static_cast<size_t>(node_index)];
    if (node.unresolved || node.dir.empty()) {
        state.status = "graph node is not a workspace mod";
        append_log(state, "[graph] cannot select unresolved target '" + node.id + "' (not a mod in this workspace)");
        return false;
    }
    for (size_t i = 0; i < state.mods.size(); ++i) {
        if (same_path(state.mods[i], node.dir)) {
            if (state.selected != static_cast<int>(i)) {
                state.selected = static_cast<int>(i);
                load_manifest(state);
                state.sidebar_last_selected = -2;  // make the sidebar scroll to the selection
            }
            state.status = "graph selected " + node.id;
            return true;
        }
    }
    // Fallback: match by mod id parsed from mod.ini (covers symlinked/copied
    // workspaces whose scanned paths differ from the CLI's resolved `dir`).
    for (size_t i = 0; i < state.mods.size(); ++i) {
        if (mod_row_info(state.mods[i]).id == node.id) {
            if (state.selected != static_cast<int>(i)) {
                state.selected = static_cast<int>(i);
                load_manifest(state);
                state.sidebar_last_selected = -2;
            }
            state.status = "graph selected " + node.id;
            return true;
        }
    }
    state.status = "graph node is not in the scanned workspace";
    append_log(state, "[graph] mod '" + node.id + "' (" + node.dir + ") is not in the scanned workspace; nothing selected");
    return false;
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
    // Keep the history; only move the saved baseline to the current snapshot.
    manifest_commit_edit(state);
    state.manifest_history.mark_saved();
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

// --------------------------------------------------------------------------- self-test: editor helpers

#define SELF_TEST_CHECK(prefix, cond, ...)                                     \
    do {                                                                       \
        if (!(cond)) {                                                         \
            std::fprintf(stderr, "self-test: " prefix ": " __VA_ARGS__);       \
            std::fprintf(stderr, "\n");                                        \
            return false;                                                      \
        }                                                                      \
    } while (0)

// Pure UndoStack contract: reset / commit / undo / redo / dirty vs baseline /
// mark_saved / redo cleared on edit / step + byte eviction / oversized snapshot.
bool self_test_editor_pure() {
    editor::UndoStack empty_stack;
    SELF_TEST_CHECK("editor", empty_stack.empty() && !empty_stack.can_undo() && !empty_stack.can_redo() && !empty_stack.dirty(),
                    "empty stack state");
    SELF_TEST_CHECK("editor",
                    empty_stack.current().empty() && empty_stack.baseline().empty() && empty_stack.size() == 0 && empty_stack.bytes() == 0 &&
                        empty_stack.undo_depth() == 0 && empty_stack.redo_depth() == 0,
                    "empty stack content");
    std::string out;
    SELF_TEST_CHECK("editor", !empty_stack.undo(out) && !empty_stack.redo(out), "empty stack undo/redo must fail");
    SELF_TEST_CHECK("editor", empty_stack.max_steps() == 100 && empty_stack.max_bytes() == 8u * 1024u * 1024u, "default bounds");

    // reset -> baseline & current; identical commit is a no-op; commit -> dirty.
    editor::UndoStack stack;
    stack.reset("alpha");
    SELF_TEST_CHECK("editor", stack.size() == 1 && stack.bytes() == 5 && stack.undo_depth() == 0 && stack.redo_depth() == 0, "reset counters");
    SELF_TEST_CHECK("editor", stack.current() == "alpha" && stack.baseline() == "alpha" && !stack.dirty() && !stack.can_undo() && !stack.can_redo(),
                    "reset state");
    SELF_TEST_CHECK("editor", !stack.commit("alpha") && stack.size() == 1, "identical commit must be a no-op");
    SELF_TEST_CHECK("editor", stack.commit("alpha beta") && stack.size() == 2 && stack.bytes() == 15, "commit new text");
    SELF_TEST_CHECK("editor", stack.undo_depth() == 1 && stack.redo_depth() == 0 && stack.can_undo() && !stack.can_redo(), "commit depth");
    SELF_TEST_CHECK("editor", stack.dirty() && stack.current() == "alpha beta" && stack.baseline() == "alpha", "commit dirty vs baseline");
    SELF_TEST_CHECK("editor", stack.undo(out) && out == "alpha" && stack.current() == "alpha", "undo restores baseline");
    SELF_TEST_CHECK("editor", !stack.dirty() && !stack.can_undo() && stack.can_redo() && stack.undo_depth() == 0 && stack.redo_depth() == 1,
                    "undo state");
    SELF_TEST_CHECK("editor", !stack.undo(out), "undo at oldest must fail");
    SELF_TEST_CHECK("editor", stack.redo(out) && out == "alpha beta" && stack.current() == "alpha beta" && stack.dirty(), "redo restores edit");
    SELF_TEST_CHECK("editor", !stack.can_redo() && !stack.redo(out), "redo at newest must fail");

    // A new edit after undo drops the redo branch; baseline is unchanged.
    SELF_TEST_CHECK("editor", stack.undo(out), "undo before branch edit");
    SELF_TEST_CHECK("editor",
                    stack.commit("alpha gamma") && stack.size() == 2 && stack.current() == "alpha gamma" && !stack.can_redo() &&
                        stack.redo_depth() == 0 && stack.dirty() && stack.baseline() == "alpha",
                    "new edit after undo must clear redo");

    // Save moves the baseline only; history (and undo) is kept.
    stack.mark_saved();
    SELF_TEST_CHECK("editor", !stack.dirty() && stack.baseline() == "alpha gamma" && stack.can_undo() && stack.size() == 2 && stack.can_redo() == false,
                    "mark_saved keeps history and clears dirty");
    SELF_TEST_CHECK("editor", stack.undo(out) && out == "alpha" && stack.dirty() && stack.baseline() == "alpha gamma" && stack.can_redo(),
                    "undo past saved baseline must be dirty");
    stack.mark_saved();
    SELF_TEST_CHECK("editor", !stack.dirty() && stack.baseline() == "alpha" && stack.can_redo(), "saving an older snapshot keeps redo history");
    SELF_TEST_CHECK("editor", stack.redo(out) && out == "alpha gamma" && stack.dirty(), "redo after saving an older snapshot is dirty");

    // reset() after edits starts a fresh history; clear() drops everything.
    stack.reset("fresh");
    SELF_TEST_CHECK("editor", stack.size() == 1 && !stack.can_undo() && !stack.can_redo() && !stack.dirty() && stack.baseline() == "fresh",
                    "reset clears undo/redo");
    stack.commit("fresh edit");
    stack.clear();
    SELF_TEST_CHECK("editor", stack.empty() && !stack.can_undo() && !stack.can_redo() && !stack.dirty() && stack.size() == 0 && stack.bytes() == 0 &&
                                  stack.current().empty() && stack.baseline().empty(),
                    "clear drops history and baseline");
    // commit() on an empty history seeds current + baseline.
    editor::UndoStack seeded;
    SELF_TEST_CHECK("editor", seeded.commit("seed") && seeded.size() == 1 && seeded.current() == "seed" && seeded.baseline() == "seed" &&
                                  !seeded.dirty() && !seeded.can_undo(),
                    "commit on empty history seeds baseline");

    // Step bound (3): oldest snapshots are evicted, current snapshot is kept.
    {
        editor::UndoStack bounded(3, 1024);
        bounded.reset("s0");
        for (int i = 1; i <= 5; ++i) {
            const std::string text = "s" + std::to_string(i);
            SELF_TEST_CHECK("editor", bounded.commit(text), "bounded commit %d failed", i);
        }
        SELF_TEST_CHECK("editor", bounded.size() == 3 && bounded.bytes() == 6 && bounded.current() == "s5" && bounded.baseline() == "s0",
                        "step bound state (size=%zu bytes=%zu current='%s')", bounded.size(), bounded.bytes(), bounded.current().c_str());
        SELF_TEST_CHECK("editor", bounded.undo_depth() == 2 && bounded.redo_depth() == 0, "step bound depth");
        SELF_TEST_CHECK("editor", bounded.undo(out) && out == "s4" && bounded.undo(out) && out == "s3", "step bound undo");
        SELF_TEST_CHECK("editor", !bounded.undo(out) && !bounded.can_undo() && bounded.can_redo() && bounded.redo_depth() == 2,
                        "step bound oldest evicted");
        SELF_TEST_CHECK("editor", bounded.undo_depth() == 0 && bounded.current() == "s3" && bounded.dirty() && bounded.baseline() == "s0",
                        "step bound cursor/dirty vs original baseline");
        // Committing while at the oldest entry first drops the 2 redo snapshots,
        // then appends: [s3, s3x] -> size 2, bytes 5.
        SELF_TEST_CHECK("editor",
                        bounded.commit("s3x") && bounded.size() == 2 && bounded.current() == "s3x" && bounded.bytes() == 5 && !bounded.can_redo() &&
                            bounded.can_undo() && bounded.redo_depth() == 0,
                        "step bound redo truncation (size=%zu bytes=%zu)", bounded.size(), bounded.bytes());
        SELF_TEST_CHECK("editor", bounded.can_undo() && bounded.undo(out) && out == "s3", "step bound undo after branch edit");
    }

    // Byte bound (12): 4-byte snapshots, only 3 fit; oversized current kept.
    {
        editor::UndoStack bounded(100, 12);
        bounded.reset("aaaa");
        SELF_TEST_CHECK("editor", bounded.bytes() == 4 && bounded.size() == 1, "byte bound reset");
        SELF_TEST_CHECK("editor", bounded.commit("bbbb") && bounded.commit("cccc") && bounded.bytes() == 12 && bounded.size() == 3, "byte bound fill");
        SELF_TEST_CHECK("editor", bounded.commit("dddd") && bounded.bytes() == 12 && bounded.size() == 3 && bounded.current() == "dddd",
                        "byte bound evict");
        SELF_TEST_CHECK("editor", bounded.undo(out) && out == "cccc" && bounded.undo(out) && out == "bbbb", "byte bound undo");
        SELF_TEST_CHECK("editor", !bounded.undo(out) && !bounded.can_undo(), "byte bound oldest evicted");
        SELF_TEST_CHECK("editor",
                        bounded.commit("0123456789abcdef") && bounded.size() == 1 && bounded.bytes() == 16 &&
                            bounded.current() == "0123456789abcdef" && !bounded.can_undo() && !bounded.can_redo() && bounded.dirty(),
                        "oversized snapshot kept as current (size=%zu bytes=%zu)", bounded.size(), bounded.bytes());
    }

    // Degenerate bounds: max_steps=0 keeps only the current snapshot; max_bytes=0
    // still keeps the current snapshot (never evicts it).
    {
        editor::UndoStack zero_steps(0, 1024);
        zero_steps.reset("a");
        SELF_TEST_CHECK("editor", zero_steps.commit("b") && zero_steps.size() == 1 && zero_steps.current() == "b" && !zero_steps.can_undo() &&
                                      zero_steps.bytes() == 1 && zero_steps.dirty(),
                        "zero step bound keeps current only");
        editor::UndoStack zero_bytes(100, 0);
        zero_bytes.reset("a");
        SELF_TEST_CHECK("editor", zero_bytes.commit("b") && zero_bytes.size() == 1 && zero_bytes.current() == "b" && !zero_bytes.can_undo() &&
                                      zero_bytes.bytes() == 1,
                        "zero byte bound keeps current only");
    }
    return true;
}

// Pure syntax tokenizer: language detection, line splitting, tab expansion,
// UTF-8-safe clipping and per-language token classification + span invariants.
bool self_test_highlight_pure() {
    auto spans_ok = [](const std::string& line, editor::Lang lang) {
        const std::vector<editor::TokenSpan> spans = editor::tokenize_line(lang, line);
        std::size_t pos = 0;
        for (const editor::TokenSpan& span : spans) {
            if (span.length == 0 || span.start != pos || span.start + span.length > line.size()) return false;
            // Span boundaries must not split a UTF-8 sequence.
            const auto continuation = [](unsigned char c) { return (c & 0xC0) == 0x80; };
            if (span.start < line.size() && continuation(static_cast<unsigned char>(line[span.start]))) return false;
            const std::size_t end = span.start + span.length;
            if (end < line.size() && continuation(static_cast<unsigned char>(line[end]))) return false;
            pos = end;
        }
        return pos == line.size();
    };
    auto has = [](editor::Lang lang, const std::string& line, const std::string& token, editor::TokenKind kind) {
        for (const editor::TokenSpan& span : editor::tokenize_line(lang, line)) {
            if (span.kind != kind || span.length != token.size()) continue;
            if (line.compare(span.start, span.length, token) == 0) return true;
        }
        return false;
    };
    auto count_kind = [](editor::Lang lang, const std::string& line, editor::TokenKind kind) {
        std::size_t count = 0;
        for (const editor::TokenSpan& span : editor::tokenize_line(lang, line)) {
            if (span.kind == kind) ++count;
        }
        return count;
    };
    // Plain identifiers/operators/whitespace are merged into Text runs, so
    // check substring membership inside a Text span instead of exact equality.
    auto text_span_contains = [](editor::Lang lang, const std::string& line, const std::string& needle) {
        for (const editor::TokenSpan& span : editor::tokenize_line(lang, line)) {
            if (span.kind == editor::TokenKind::Text && line.substr(span.start, span.length).find(needle) != std::string::npos) return true;
        }
        return false;
    };
    using K = editor::TokenKind;
    constexpr editor::Lang kLua = editor::Lang::Lua;
    constexpr editor::Lang kJson = editor::Lang::Json;
    constexpr editor::Lang kIni = editor::Lang::Ini;
    constexpr editor::Lang kPlain = editor::Lang::Plain;

    // Language detection: case-insensitive extension, '/' and '\\' separators,
    // unknown / extension-less / dot-before-slash paths fall back to Plain.
    SELF_TEST_CHECK("highlight", editor::detect_language("main.lua") == kLua, "detect main.lua");
    SELF_TEST_CHECK("highlight", editor::detect_language("lib/helper.lua") == kLua, "detect lib/helper.lua");
    SELF_TEST_CHECK("highlight", editor::detect_language("MAIN.LUA") == kLua, "detect MAIN.LUA");
    SELF_TEST_CHECK("highlight", editor::detect_language("archive.tar.lua") == kLua, "detect archive.tar.lua");
    SELF_TEST_CHECK("highlight", editor::detect_language("mod.ini") == kIni, "detect mod.ini");
    SELF_TEST_CHECK("highlight", editor::detect_language("locales/zh.ini") == kIni, "detect locales/zh.ini");
    SELF_TEST_CHECK("highlight", editor::detect_language("C:\\mod\\mod.INI") == kIni, "detect Windows mod.INI");
    SELF_TEST_CHECK("highlight", editor::detect_language("config.toml") == kIni, "detect config.toml");
    SELF_TEST_CHECK("highlight", editor::detect_language("content.json") == kJson, "detect content.json");
    SELF_TEST_CHECK("highlight", editor::detect_language("data.jsonc") == kJson, "detect data.jsonc");
    SELF_TEST_CHECK("highlight", editor::detect_language("README.md") == kPlain, "detect README.md");
    SELF_TEST_CHECK("highlight", editor::detect_language("src/lib.rs") == kPlain, "detect src/lib.rs");
    SELF_TEST_CHECK("highlight", editor::detect_language("Makefile") == kPlain, "detect Makefile");
    SELF_TEST_CHECK("highlight", editor::detect_language("dir.lua/file") == kPlain, "dot before slash is not an extension");
    SELF_TEST_CHECK("highlight", std::string(editor::lang_name(kLua)) == "lua" && std::string(editor::token_kind_name(K::Key)) == "key" &&
                                  std::string(editor::token_kind_name(K::Comment)) == "comment",
                    "lang/token kind names");

    // split_lines: empty text -> one empty line; trailing newline -> final empty
    // line; CRLF stripped; blank lines preserved.
    {
        const auto empty = editor::split_lines("");
        SELF_TEST_CHECK("highlight", empty.size() == 1 && empty[0].empty(), "split_lines empty");
        const auto trailing = editor::split_lines("a\n");
        SELF_TEST_CHECK("highlight", trailing.size() == 2 && trailing[0] == "a" && trailing[1].empty(), "split_lines trailing newline");
        const auto crlf = editor::split_lines("a\r\nb\r\n");
        SELF_TEST_CHECK("highlight", crlf.size() == 3 && crlf[0] == "a" && crlf[1] == "b" && crlf[2].empty(), "split_lines CRLF");
        const auto basic = editor::split_lines("a\nb");
        SELF_TEST_CHECK("highlight", basic.size() == 2 && basic[0] == "a" && basic[1] == "b", "split_lines basic");
        const auto blank = editor::split_lines("a\n\nb");
        SELF_TEST_CHECK("highlight", blank.size() == 3 && blank[0] == "a" && blank[1].empty() && blank[2] == "b", "split_lines blank line");
        const auto only_nl = editor::split_lines("\n");
        SELF_TEST_CHECK("highlight", only_nl.size() == 2 && only_nl[0].empty() && only_nl[1].empty(), "split_lines single newline");
    }

    // expand_tabs: 4-column tab stops; UTF-8 codepoints count as one column.
    SELF_TEST_CHECK("highlight", editor::expand_tabs("") == "", "expand_tabs empty");
    SELF_TEST_CHECK("highlight", editor::expand_tabs("\t") == "    ", "expand_tabs one tab");
    SELF_TEST_CHECK("highlight", editor::expand_tabs("a\tb") == "a   b", "expand_tabs col 1");
    SELF_TEST_CHECK("highlight", editor::expand_tabs("ab\tc") == "ab  c", "expand_tabs col 2");
    SELF_TEST_CHECK("highlight", editor::expand_tabs("abc\td") == "abc d", "expand_tabs col 3");
    SELF_TEST_CHECK("highlight", editor::expand_tabs("abcd\te") == "abcd    e", "expand_tabs col 4");
    SELF_TEST_CHECK("highlight", editor::expand_tabs("\t\tx") == "        x", "expand_tabs consecutive tabs");
    SELF_TEST_CHECK("highlight", editor::expand_tabs("中\tx") == "中   x", "expand_tabs CJK column");
    SELF_TEST_CHECK("highlight", editor::expand_tabs("a\tb", 2) == "a b", "expand_tabs width 2");

    // clip_utf8_prefix: never splits a multi-byte sequence.
    SELF_TEST_CHECK("highlight", editor::clip_utf8_prefix("abcdef", 3) == "abc", "clip ascii");
    SELF_TEST_CHECK("highlight", editor::clip_utf8_prefix("abc", 10) == "abc", "clip shorter than cap");
    SELF_TEST_CHECK("highlight", editor::clip_utf8_prefix("abc中文", 4) == "abc", "clip 3-byte CJK boundary 4");
    SELF_TEST_CHECK("highlight", editor::clip_utf8_prefix("abc中文", 5) == "abc", "clip 3-byte CJK boundary 5");
    SELF_TEST_CHECK("highlight", editor::clip_utf8_prefix("abc中文", 6) == "abc中", "clip 3-byte CJK boundary 6");
    SELF_TEST_CHECK("highlight", editor::clip_utf8_prefix("abc中文", 8) == "abc中", "clip 3-byte CJK boundary 8");
    SELF_TEST_CHECK("highlight", editor::clip_utf8_prefix("abc中文", 9) == "abc中文", "clip 3-byte CJK full");
    SELF_TEST_CHECK("highlight", editor::clip_utf8_prefix("a\xF0\x9F\x98\x80" "b", 4) == "a", "clip 4-byte emoji boundary 4");
    SELF_TEST_CHECK("highlight", editor::clip_utf8_prefix("a\xF0\x9F\x98\x80" "b", 5) == "a\xF0\x9F\x98\x80", "clip 4-byte emoji fit");

    SELF_TEST_CHECK("highlight", !editor::has_non_ascii("") && !editor::has_non_ascii("plain ascii") && editor::has_non_ascii("a中") &&
                                  editor::has_non_ascii("\xE4\xB8\xAD"),
                    "has_non_ascii");

    // Lua: keywords / literals / strings / comments / numbers.
    {
        const std::string line = "local x = 42 -- count";
        SELF_TEST_CHECK("highlight", spans_ok(line, kLua), "lua assignment spans");
        SELF_TEST_CHECK("highlight", has(kLua, line, "local", K::Keyword) && has(kLua, line, "42", K::Number) &&
                                      has(kLua, line, "-- count", K::Comment) && text_span_contains(kLua, line, "x"),
                        "lua assignment tokens");
    }
    {
        const std::string line = "function f() return true end";
        SELF_TEST_CHECK("highlight", spans_ok(line, kLua), "lua function spans");
        SELF_TEST_CHECK("highlight", has(kLua, line, "function", K::Keyword) && has(kLua, line, "return", K::Keyword) &&
                                      has(kLua, line, "end", K::Keyword) && text_span_contains(kLua, line, "f"),
                        "lua keywords");
        SELF_TEST_CHECK("highlight", has(kLua, line, "true", K::Literal) && !has(kLua, line, "true", K::Keyword),
                        "lua literal true");
        SELF_TEST_CHECK("highlight", has(kLua, "if x then return false elseif y then return nil else return 1 until z", "nil", K::Literal),
                        "lua keyword/literal list");
    }
    {
        const std::string line = R"(local s = "a -- b")";
        SELF_TEST_CHECK("highlight", spans_ok(line, kLua), "lua string spans");
        SELF_TEST_CHECK("highlight", has(kLua, line, R"("a -- b")", K::String) && count_kind(kLua, line, K::Comment) == 0,
                        "lua -- inside string is not a comment");
        const std::string escaped = R"(local s = "a \" b" -- c)";
        SELF_TEST_CHECK("highlight", spans_ok(escaped, kLua), "lua escaped string spans");
        SELF_TEST_CHECK("highlight", has(kLua, escaped, R"("a \" b")", K::String) && has(kLua, escaped, "-- c", K::Comment),
                        "lua escaped string + comment");
        const std::string single = "local c = 'x' -- y";
        SELF_TEST_CHECK("highlight", has(kLua, single, "'x'", K::String) && has(kLua, single, "-- y", K::Comment), "lua single-quoted string");
        const std::string unterminated = "local s = \"oops";
        SELF_TEST_CHECK("highlight", spans_ok(unterminated, kLua) && has(kLua, unterminated, "\"oops", K::String) &&
                                      count_kind(kLua, unterminated, K::Comment) == 0,
                        "lua unterminated string runs to EOL");
    }
    {
        const std::string line = "local s = [[a -- b]] -- c";
        SELF_TEST_CHECK("highlight", spans_ok(line, kLua), "lua long string spans");
        SELF_TEST_CHECK("highlight", has(kLua, line, "[[a -- b]]", K::String) && has(kLua, line, "-- c", K::Comment),
                        "lua long bracket string");
        const std::string long_comment = "--[[ c ]] local x = 1";
        SELF_TEST_CHECK("highlight", spans_ok(long_comment, kLua), "lua long comment spans");
        SELF_TEST_CHECK("highlight", has(kLua, long_comment, "--[[ c ]]", K::Comment) && has(kLua, long_comment, "local", K::Keyword) &&
                                      has(kLua, long_comment, "1", K::Number) && count_kind(kLua, long_comment, K::Comment) == 1,
                        "lua long comment");
        const std::string level_comment = "--[=[ c ]=] x = 2";
        SELF_TEST_CHECK("highlight", spans_ok(level_comment, kLua) && has(kLua, level_comment, "--[=[ c ]=]", K::Comment),
                        "lua leveled long comment");
        const std::string only_comment = "-- comment only";
        SELF_TEST_CHECK("highlight", spans_ok(only_comment, kLua) && has(kLua, only_comment, "-- comment only", K::Comment) &&
                                      count_kind(kLua, only_comment, K::Comment) == 1,
                        "lua full-line comment");
    }
    {
        const std::string line = "local n = 0x1F + 3.14e-2 + .5";
        SELF_TEST_CHECK("highlight", spans_ok(line, kLua), "lua number spans");
        SELF_TEST_CHECK("highlight", has(kLua, line, "0x1F", K::Number) && has(kLua, line, "3.14e-2", K::Number) &&
                                      has(kLua, line, ".5", K::Number) && has(kLua, line, "local", K::Keyword),
                        "lua numbers");
        SELF_TEST_CHECK("highlight", count_kind(kLua, "local t = a.b", K::Number) == 0, "lua field access is not a number");
    }
    {
        const std::string line = "local 名字 = \"你好\" -- 中文注释";
        SELF_TEST_CHECK("highlight", spans_ok(line, kLua), "lua CJK spans");
        SELF_TEST_CHECK("highlight", has(kLua, line, "local", K::Keyword) && text_span_contains(kLua, line, "名字") &&
                                      has(kLua, line, "\"你好\"", K::String) && has(kLua, line, "-- 中文注释", K::Comment),
                        "lua CJK tokens");
    }

    // JSON: keys / strings / numbers / literals / comments.
    {
        const std::string line = R"(  {"name": "Iron Sword", "attack": 82, "ok": true, "x": null, "n": -1.5e+3},)";
        SELF_TEST_CHECK("highlight", spans_ok(line, kJson), "json spans");
        SELF_TEST_CHECK("highlight",
                        has(kJson, line, "\"name\"", K::Key) && has(kJson, line, "\"attack\"", K::Key) && has(kJson, line, "\"ok\"", K::Key) &&
                            has(kJson, line, "\"x\"", K::Key) && has(kJson, line, "\"n\"", K::Key) && has(kJson, line, "\"Iron Sword\"", K::String) &&
                            has(kJson, line, "82", K::Number) && has(kJson, line, "-1.5e+3", K::Number) && has(kJson, line, "true", K::Literal) &&
                            has(kJson, line, "null", K::Literal),
                        "json tokens");
        SELF_TEST_CHECK("highlight", count_kind(kJson, line, K::Key) == 5 && count_kind(kJson, line, K::Literal) == 2, "json key/literal counts");
    }
    {
        const std::string line = R"({"a:b": "c:d", "escaped \"q\"": "v"})";
        SELF_TEST_CHECK("highlight", spans_ok(line, kJson), "json escaped spans");
        SELF_TEST_CHECK("highlight", has(kJson, line, "\"a:b\"", K::Key) && has(kJson, line, "\"c:d\"", K::String) &&
                                      has(kJson, line, R"("escaped \"q\"")", K::Key) && has(kJson, line, "\"v\"", K::String),
                        "json colon/escape strings");
    }
    {
        const std::string line = R"(// note: "not a string")";
        SELF_TEST_CHECK("highlight", spans_ok(line, kJson) && count_kind(kJson, line, K::Comment) == 1 && count_kind(kJson, line, K::Key) == 0 &&
                                      count_kind(kJson, line, K::String) == 0,
                        "json line comment");
        const std::string block = "/* c */ 1";
        SELF_TEST_CHECK("highlight", spans_ok(block, kJson) && has(kJson, block, "/* c */", K::Comment) && has(kJson, block, "1", K::Number),
                        "json block comment");
        const std::string unterminated = R"({"unterminated: 1})";
        SELF_TEST_CHECK("highlight", spans_ok(unterminated, kJson) && has(kJson, unterminated, R"("unterminated: 1})", K::String) &&
                                      count_kind(kJson, unterminated, K::Key) == 0,
                        "json unterminated string is not a key");
    }
    {
        const std::string line = R"({"名称": "铁剑", "true": "true"})";
        SELF_TEST_CHECK("highlight", spans_ok(line, kJson), "json CJK spans");
        SELF_TEST_CHECK("highlight", has(kJson, line, "\"名称\"", K::Key) && has(kJson, line, "\"铁剑\"", K::String) &&
                                      has(kJson, line, "\"true\"", K::String) && count_kind(kJson, line, K::Literal) == 0,
                        "json CJK tokens + quoted true is a string");
        SELF_TEST_CHECK("highlight", has(kJson, "trueish", "trueish", K::Text) && !has(kJson, "trueish", "trueish", K::Literal),
                        "json identifier trueish is text");
    }

    // INI: sections / keys / values / comments (incl. rmtool's inline `\s[#;]`).
    {
        SELF_TEST_CHECK("highlight", spans_ok("[mod]", kIni) && has(kIni, "[mod]", "[mod]", K::Section) && count_kind(kIni, "[mod]", K::Key) == 0,
                        "ini section");
        const std::string kv = "id = hello-f1";
        SELF_TEST_CHECK("highlight", spans_ok(kv, kIni) && has(kIni, kv, "id", K::Key) && has(kIni, kv, "hello-f1", K::Value),
                        "ini key/value");
        const std::string indented = "  name = Hello F1";
        SELF_TEST_CHECK("highlight", spans_ok(indented, kIni) && has(kIni, indented, "name", K::Key) && has(kIni, indented, "Hello F1", K::Value),
                        "ini indented key/value");
    }
    {
        const std::string full = "; full line comment = ignored";
        SELF_TEST_CHECK("highlight", spans_ok(full, kIni) && has(kIni, full, "; full line comment = ignored", K::Comment) &&
                                      count_kind(kIni, full, K::Key) == 0,
                        "ini semicolon comment");
        const std::string hash = "   # indented comment";
        SELF_TEST_CHECK("highlight", spans_ok(hash, kIni) && has(kIni, hash, "# indented comment", K::Comment), "ini indented hash comment");
    }
    {
        const std::string line = "key = value # inline";
        SELF_TEST_CHECK("highlight", spans_ok(line, kIni) && has(kIni, line, "key", K::Key) && has(kIni, line, "value", K::Value) &&
                                      has(kIni, line, "# inline", K::Comment),
                        "ini inline hash comment");
        const std::string tight = "key = value;not-comment";
        SELF_TEST_CHECK("highlight", spans_ok(tight, kIni) && has(kIni, tight, "value;not-comment", K::Value) &&
                                      count_kind(kIni, tight, K::Comment) == 0,
                        "ini ';' without preceding space is not an inline comment");
        const std::string multi = "key = a ; b ; c";
        SELF_TEST_CHECK("highlight", spans_ok(multi, kIni) && has(kIni, multi, "a", K::Value) && has(kIni, multi, "; b ; c", K::Comment) &&
                                      count_kind(kIni, multi, K::Value) == 1,
                        "ini inline comment consumes the rest of the line");
        const std::string section_note = "[mod] # section note";
        SELF_TEST_CHECK("highlight", spans_ok(section_note, kIni) && has(kIni, section_note, "[mod]", K::Section) &&
                                      has(kIni, section_note, "# section note", K::Comment),
                        "ini section inline comment");
    }
    {
        const std::string malformed = "[malformed";
        SELF_TEST_CHECK("highlight", spans_ok(malformed, kIni) && has(kIni, malformed, "[malformed", K::Section), "ini malformed section");
        const std::string empty_value = "lua =";
        SELF_TEST_CHECK("highlight", spans_ok(empty_value, kIni) && has(kIni, empty_value, "lua", K::Key) && count_kind(kIni, empty_value, K::Value) == 0,
                        "ini empty value");
        const std::string cjk = "name = 中文 名字";
        SELF_TEST_CHECK("highlight", spans_ok(cjk, kIni) && has(kIni, cjk, "name", K::Key) && has(kIni, cjk, "中文 名字", K::Value),
                        "ini CJK value");
        const std::string quoted = R"(pattern = "a = b")";
        SELF_TEST_CHECK("highlight", spans_ok(quoted, kIni) && has(kIni, quoted, "pattern", K::Key) && has(kIni, quoted, R"("a = b")", K::Value),
                        "ini value splits on the first '='");
    }

    // Plain fallback: whole line is a single Text span, no syntax colors.
    {
        const std::string line = "local x = 1 -- not highlighted";
        SELF_TEST_CHECK("highlight",
                        spans_ok(line, kPlain) && count_kind(kPlain, line, K::Text) == 1 && count_kind(kPlain, line, K::Keyword) == 0 &&
                            count_kind(kPlain, line, K::Comment) == 0 && has(kPlain, line, line, K::Text),
                        "plain fallback");
        SELF_TEST_CHECK("highlight", spans_ok("", kPlain) && editor::tokenize_line(kPlain, "").empty(), "plain empty line");
        SELF_TEST_CHECK("highlight", spans_ok("中文 plain text", kPlain) && count_kind(kPlain, "中文 plain text", K::Text) == 1,
                        "plain CJK line");
    }

    // Span invariants over a mixed sample set (contiguous, full coverage,
    // UTF-8 boundaries, concatenation == input).
    {
        struct Sample {
            editor::Lang lang;
            const char* line;
        };
        const Sample samples[] = {
            {kLua, ""}, {kLua, "  "}, {kLua, R"(local s = "a -- b" -- real)"}, {kLua, "--[=[ 中文 ]=] local x = 0xFF"},
            {kJson, ""}, {kJson, R"({"k": [1, true, null, "v", -2.5e-1]})"}, {kJson, R"({"键": "值"})"},
            {kIni, ""}, {kIni, "[mod]"}, {kIni, "  key = value # c"}, {kIni, "键 = 值 ; 注释"}, {kIni, "[mod]"},
            {kPlain, ""}, {kPlain, "plain 中文 line"}, {kPlain, "local x = 1 -- plain"},
        };
        for (const Sample& sample : samples) {
            SELF_TEST_CHECK("highlight", spans_ok(sample.line, sample.lang), "span invariant failed for %s line '%s'",
                            editor::lang_name(sample.lang), sample.line);
            const std::vector<editor::TokenSpan> spans = editor::tokenize_line(sample.lang, sample.line);
            std::string rebuilt;
            for (const editor::TokenSpan& span : spans) rebuilt.append(sample.line + span.start, span.length);
            SELF_TEST_CHECK("highlight", rebuilt == sample.line, "span concatenation mismatch for %s line '%s'", editor::lang_name(sample.lang),
                            sample.line);
        }
    }
    return true;
}

// Pure find / jump-to-line / copy-plan contract (editor_find.h): line offsets,
// non-overlapping ASCII case-insensitive matches with UTF-8 safety, tab
// expansion mapping, line-number parsing/clamping, copy guard and the shared
// FindState transitions (open/close/refresh/step/jump).
bool self_test_find_pure() {
    // ---- line offsets / line_of_offset ----
    {
        const auto empty = editor::line_offsets("");
        SELF_TEST_CHECK("find", empty.size() == 1 && empty[0] == 0, "empty text should be one line at offset 0");
        const auto plain = editor::line_offsets("abc");
        SELF_TEST_CHECK("find", plain.size() == 1 && plain[0] == 0, "single line without newline");
        const auto trailing = editor::line_offsets("a\n");
        SELF_TEST_CHECK("find", trailing.size() == 2 && trailing[0] == 0 && trailing[1] == 2, "trailing newline yields final empty line");
        const auto two = editor::line_offsets("a\nb");
        SELF_TEST_CHECK("find", two.size() == 2 && two[1] == 2, "two lines");
        const auto nls = editor::line_offsets("\n\n");
        SELF_TEST_CHECK("find", nls.size() == 3 && nls[0] == 0 && nls[1] == 1 && nls[2] == 2, "consecutive newlines");
        const auto crlf = editor::line_offsets("a\r\nb\r\n");
        SELF_TEST_CHECK("find", crlf.size() == 3 && crlf[1] == 3 && crlf[2] == 6, "CRLF line offsets include the CR byte");
        SELF_TEST_CHECK("find", editor::line_count("a\nb\nc\n") == 4 && editor::line_count("") == 1, "line_count");
        const char* texts[] = {"", "a", "a\n", "a\nb", "\n", "\n\n", "a\r\nb\r\n", "a\n\nb\n", "x\ny\nz"};
        for (const char* t : texts) {
            const auto offs = editor::line_offsets(t);
            SELF_TEST_CHECK("find", offs.size() == editor::split_lines(t).size(), "line_offsets / split_lines count mismatch for '%s'", t);
            SELF_TEST_CHECK("find", offs.front() == 0 && offs.back() <= std::string(t).size(), "line_offsets bounds for '%s'", t);
        }
        const auto offs = editor::line_offsets("a\nb\nc");
        SELF_TEST_CHECK("find", editor::line_of_offset(offs, 0) == 0 && editor::line_of_offset(offs, 1) == 0 && editor::line_of_offset(offs, 2) == 1 &&
                                editor::line_of_offset(offs, 3) == 1 && editor::line_of_offset(offs, 4) == 2 && editor::line_of_offset(offs, 999) == 2,
                        "line_of_offset mapping/clamp");
        SELF_TEST_CHECK("find", editor::line_of_offset({}, 7) == 0, "empty offsets map to line 0");
    }

    // ---- find_matches: empty / overlap / ASCII case folding / UTF-8 / lines ----
    {
        const std::string text = "local a = 1\nlocal b = 2\nlocal c = 3\n";
        const auto matches = editor::find_matches(text, "local", true);
        SELF_TEST_CHECK("find", matches.size() == 3, "three local matches");
        SELF_TEST_CHECK("find", matches[0].start == 0 && matches[0].length == 5 && matches[0].line == 0, "match 0");
        SELF_TEST_CHECK("find", matches[1].start == 12 && matches[1].line == 1, "match 1");
        SELF_TEST_CHECK("find", matches[2].start == 24 && matches[2].line == 2, "match 2");
        SELF_TEST_CHECK("find", editor::find_matches(text, "", true).empty() && editor::find_matches(text, "local local local local", true).empty(),
                        "empty query / oversized query -> no matches");
        SELF_TEST_CHECK("find", editor::find_matches("aaa", "aa", true).size() == 1, "non-overlapping matches (aaa / aa)");
        const auto aa = editor::find_matches("aaaa", "aa", true);
        SELF_TEST_CHECK("find", aa.size() == 2 && aa[0].start == 0 && aa[1].start == 2, "aaaa / aa -> 0,2");
        const std::string mixed = "Greet greet GREET";
        const auto sensitive = editor::find_matches(mixed, "greet", true);
        const auto insensitive = editor::find_matches(mixed, "greet", false);
        SELF_TEST_CHECK("find", sensitive.size() == 1 && sensitive[0].start == 6, "case-sensitive single match");
        SELF_TEST_CHECK("find", insensitive.size() == 3 && insensitive[0].start == 0 && insensitive[1].start == 6 && insensitive[2].start == 12,
                        "case-insensitive three matches");
        SELF_TEST_CHECK("find", editor::find_matches("ABC abc", "aBc", true).empty(), "case-sensitive rejects folded");
        SELF_TEST_CHECK("find", editor::find_matches("ABC abc", "aBc", false).size() == 2, "case-insensitive folds both ways");
        const std::string cjk = "a中文b中文";
        const auto cjk_m = editor::find_matches(cjk, "中文", false);
        SELF_TEST_CHECK("find", cjk_m.size() == 2 && cjk_m[0].start == 1 && cjk_m[0].length == 6 && cjk_m[1].start == 8, "CJK byte offsets");
        SELF_TEST_CHECK("find", editor::find_matches("中文", "中", false).size() == 1, "single CJK char match");
        const auto umlaut = editor::find_matches("Ää", "ä", false);
        SELF_TEST_CHECK("find", umlaut.size() == 1 && umlaut[0].start == 2, "non-ASCII letters compare byte-exact (no Unicode folding)");
        SELF_TEST_CHECK("find", editor::find_matches("Ää", "Ä", true).size() == 1, "non-ASCII byte-exact match");
        const std::string sentence = "第一行： greet 中文\n第二行 no match\n第三行 greet again\n";
        const auto lines_m = editor::find_matches(sentence, "greet", false);
        SELF_TEST_CHECK("find", lines_m.size() == 2 && lines_m[0].line == 0 && lines_m[1].line == 2, "match line numbers across CJK lines");
        SELF_TEST_CHECK("find", sentence.substr(lines_m[0].start, lines_m[0].length) == "greet", "match spans the ASCII bytes inside a CJK line");
        const auto cross = editor::find_matches("x\na\nb", "\nb", true);
        SELF_TEST_CHECK("find", cross.size() == 1 && cross[0].start == 3 && cross[0].line == 1, "cross-line query");
        const auto crlf_m = editor::find_matches("local a\r\nlocal b", "local", true);
        SELF_TEST_CHECK("find", crlf_m.size() == 2 && crlf_m[0].start == 0 && crlf_m[1].start == 9 && crlf_m[1].line == 1, "CRLF match offsets");
    }

    // ---- expand_tabs_mapped (preview raw -> display mapping) ----
    {
        std::vector<std::size_t> map;
        std::string expanded = editor::expand_tabs_mapped("a\tb", 4, map);
        SELF_TEST_CHECK("find", expanded == "a   b" && map.size() == 4 && map[0] == 0 && map[1] == 1 && map[2] == 4 && map[3] == 5,
                        "raw->display map for a\\tb");
        expanded = editor::expand_tabs_mapped("\t\tx", 4, map);
        SELF_TEST_CHECK("find", expanded == "        x" && map.size() == 4 && map[0] == 0 && map[1] == 4 && map[2] == 8 && map[3] == 9,
                        "raw->display map for consecutive tabs");
        expanded = editor::expand_tabs_mapped("ab\tc", 4, map);
        SELF_TEST_CHECK("find", expanded == "ab  c" && map[3] == 4 && map[4] == 5, "raw->display map for a tab at column 2");
        expanded = editor::expand_tabs_mapped("中\tx", 4, map);
        SELF_TEST_CHECK("find", expanded == "中   x" && map.size() == 6 && map[0] == 0 && map[1] == 0 && map[2] == 0 && map[3] == 3 &&
                                    map[4] == 6 && map[5] == 7,
                        "raw->display map for a CJK line with a tab");
        const char* tab_samples[] = {"", "plain", "\tx", "a\tb\tc", "中\tx", "  \t  "};
        for (const char* line : tab_samples) {
            std::vector<std::size_t> m;
            const std::string mapped = editor::expand_tabs_mapped(line, 4, m);
            SELF_TEST_CHECK("find", mapped == editor::expand_tabs(line, 4), "mapped expansion differs from expand_tabs for '%s'", line);
            SELF_TEST_CHECK("find", m.size() == std::string(line).size() + 1 && m.front() == 0 && m.back() == mapped.size(), "map bounds for '%s'",
                            line);
            for (std::size_t k = 1; k < m.size(); ++k) SELF_TEST_CHECK("find", m[k] >= m[k - 1], "map must be monotonic for '%s'", line);
        }
    }

    // ---- resolve_jump_line: :N shorthand / spaces / clamp / errors ----
    {
        const std::string text = "a\nb\nc\n";  // 4 lines: a, b, c, empty
        SELF_TEST_CHECK("find", editor::line_count(text) == 4, "jump total lines");
        auto j = editor::resolve_jump_line(text, "1");
        SELF_TEST_CHECK("find", j.status == editor::JumpStatus::Ok && j.line == 0 && j.requested == 1 && j.total == 4, "jump 1");
        j = editor::resolve_jump_line(text, " 3 ");
        SELF_TEST_CHECK("find", j.status == editor::JumpStatus::Ok && j.line == 2 && j.requested == 3, "jump ' 3 '");
        j = editor::resolve_jump_line(text, ":2");
        SELF_TEST_CHECK("find", j.status == editor::JumpStatus::Ok && j.line == 1, "jump ':2' shorthand");
        j = editor::resolve_jump_line(text, " : 4 ");
        SELF_TEST_CHECK("find", j.status == editor::JumpStatus::Ok && j.line == 3, "jump ' : 4 '");
        j = editor::resolve_jump_line(text, "5");
        SELF_TEST_CHECK("find", j.status == editor::JumpStatus::Clamped && j.line == 3 && j.requested == 5 && j.total == 4, "jump 5 clamps to last line");
        j = editor::resolve_jump_line(text, ":999");
        SELF_TEST_CHECK("find", j.status == editor::JumpStatus::Clamped && j.line == 3 && j.requested == 999, "jump :999 clamps");
        j = editor::resolve_jump_line(text, "999999999999999999999999999999999999999");
        SELF_TEST_CHECK("find", j.status == editor::JumpStatus::Clamped && j.line == 3 && j.requested == 5, "overflow clamps with saturated marker");
        for (const char* bad : {"0", ":0", "-1", "abc", "12x", "1 2", ":", ":  ", "+3", "3.5"}) {
            j = editor::resolve_jump_line(text, bad);
            SELF_TEST_CHECK("find", j.status == editor::JumpStatus::Invalid, "invalid line input '%s'", bad);
        }
        for (const char* blank : {"", "   ", "\t "}) {
            j = editor::resolve_jump_line(text, blank);
            SELF_TEST_CHECK("find", j.status == editor::JumpStatus::Empty, "empty line input '%s'", blank);
        }
        const auto empty_ok = editor::resolve_jump_line("", "1");
        SELF_TEST_CHECK("find", empty_ok.status == editor::JumpStatus::Ok && empty_ok.line == 0 && empty_ok.total == 1, "jump 1 on empty text");
        const auto empty_clamp = editor::resolve_jump_line("", "2");
        SELF_TEST_CHECK("find", empty_clamp.status == editor::JumpStatus::Clamped && empty_clamp.line == 0, "jump 2 on empty text clamps to line 0");
    }

    // ---- FindState transitions (open/close/refresh/step/jump/reset) ----
    {
        const std::string text = "alpha one\nalpha two\nalpha three\n";
        editor::FindState find;
        SELF_TEST_CHECK("find", !find.open && find.current == -1 && find.matches.empty() && find.highlight_line == -1 && find.scroll_line == -1 &&
                                    find.select_start == -1 && find.select_end == -1 && find.jump_level == 0,
                        "default FindState");
        editor::open_find(find);
        SELF_TEST_CHECK("find", find.open && find.focus_query && find.highlight_line == -1 && !find.scroll_to_match, "open_find with empty query");
        find.query = "alpha";
        std::size_t total = editor::refresh_find(find, text);
        SELF_TEST_CHECK("find", total == 3 && find.current == 0 && find.matches[0].line == 0 && find.matches[2].line == 2,
                        "refresh after query change selects the first match");
        SELF_TEST_CHECK("find", editor::count_label(find) == "1/3", "count label 1/3");
        SELF_TEST_CHECK("find", find.scroll_to_match && find.highlight_line == -1 && find.select_start == -1, "query change requests overlay scroll only");
        SELF_TEST_CHECK("find", editor::refresh_find(find, text) == 3 && find.current == 0, "refresh without changes keeps current");
        SELF_TEST_CHECK("find", editor::step_find(find, text, 1) && find.current == 1 && find.scroll_to_match && find.highlight_line == -1, "step next");
        SELF_TEST_CHECK("find", editor::count_label(find) == "2/3", "count label 2/3");
        SELF_TEST_CHECK("find", find.select_start == static_cast<long>(find.matches[1].start) &&
                                    find.select_end == static_cast<long>(find.matches[1].start + find.matches[1].length),
                        "step next queues the editor selection for the match");
        SELF_TEST_CHECK("find", editor::step_find(find, text, 1) && find.current == 2, "step next 2");
        SELF_TEST_CHECK("find", editor::step_find(find, text, 1) && find.current == 0, "step next wraps to first");
        SELF_TEST_CHECK("find", editor::step_find(find, text, -1) && find.current == 2, "step prev wraps to last");
        SELF_TEST_CHECK("find", editor::step_find(find, text, -1) && find.current == 1, "step prev");
        const std::string edited = "alpha zero\nalpha one\nalpha two\nalpha three\n";
        SELF_TEST_CHECK("find", editor::refresh_find(find, edited) == 4 && find.current == 1, "text edit keeps the current match index");
        find.current = 3;
        SELF_TEST_CHECK("find", editor::refresh_find(find, "alpha zero\n") == 1 && find.current == 0, "out-of-range current clamps to 0");
        find.current = 2;
        find.query = "ALPHA";
        find.case_sensitive = true;
        SELF_TEST_CHECK("find", editor::refresh_find(find, text) == 0 && find.current == -1, "case-sensitive uppercase query -> no matches");
        find.case_sensitive = false;
        SELF_TEST_CHECK("find", editor::refresh_find(find, text) == 3 && find.current == 0, "case-insensitive query resets to first match");
        find.query = "zzz";
        SELF_TEST_CHECK("find", editor::refresh_find(find, text) == 0 && find.current == -1, "no matches -> current -1");
        SELF_TEST_CHECK("find", editor::count_label(find) == "0/0", "count label 0/0 when no matches");
        SELF_TEST_CHECK("find", !editor::step_find(find, text, 1) && find.current == -1, "step with no matches fails");
        find.query = "alpha";
        editor::refresh_find(find, text);
        find.current = 2;
        auto jump = editor::jump_find(find, text, "2");
        SELF_TEST_CHECK("find", jump.status == editor::JumpStatus::Ok && jump.line == 1, "jump_find ok");
        SELF_TEST_CHECK("find", find.highlight_line == 1 && find.scroll_line == 1 && !find.scroll_to_match && find.current == -1,
                        "jump sets highlight/scroll and clears the current match");
        SELF_TEST_CHECK("find", editor::count_label(find) == "0/3", "count label 0/3 after jump cleared the current match");
        SELF_TEST_CHECK("find", find.matches.size() == 3 && find.query == "alpha", "jump keeps query and matches");
        SELF_TEST_CHECK("find", find.select_start == 10 && find.select_end == 10, "jump queues the editor caret at line start");
        SELF_TEST_CHECK("find", editor::refresh_find(find, text) == 3 && find.current == -1 && find.highlight_line == 1,
                        "refresh after jump keeps the cleared current + highlight");
        SELF_TEST_CHECK("find", editor::step_find(find, text, 1) && find.current == 0 && find.highlight_line == -1 && find.scroll_line == -1 &&
                                    find.scroll_to_match,
                        "step after jump starts at first match and clears the jump overlay");
        SELF_TEST_CHECK("find", find.select_start == 0 && find.select_end == 5, "step after jump queues match selection");
        jump = editor::jump_find(find, text, ":999");
        SELF_TEST_CHECK("find", jump.status == editor::JumpStatus::Clamped && jump.line == 3 && find.highlight_line == 3 && find.scroll_line == 3 &&
                                    find.current == -1,
                        "clamped jump targets the last line");
        SELF_TEST_CHECK("find", find.select_start == 32 && find.select_end == 32, "clamped jump queues the last-line caret");
        jump = editor::jump_find(find, text, "abc");
        SELF_TEST_CHECK("find", jump.status == editor::JumpStatus::Invalid && find.highlight_line == 3 && find.current == -1 && find.select_start == -1,
                        "invalid jump leaves highlight/current untouched");
        jump = editor::jump_find(find, text, "  ");
        SELF_TEST_CHECK("find", jump.status == editor::JumpStatus::Empty && find.highlight_line == 3 && find.jump_input == "  ",
                        "empty jump leaves the highlight, records input");
        SELF_TEST_CHECK("find", editor::step_find(find, text, -1) && find.current == 2, "previous from cleared current picks the last match");
        SELF_TEST_CHECK("find", editor::step_find(find, text, 1) && find.current == 0, "next after wrap");
        SELF_TEST_CHECK("find", editor::step_find(find, text, 1) && find.current == 1, "current = 1 before close");
        find.jump_message = "x";
        find.jump_level = 2;
        find.copy_notice = "copied";
        editor::close_find(find);
        SELF_TEST_CHECK("find", !find.open && !find.focus_query && find.highlight_line == -1 && find.scroll_line == -1 && !find.scroll_to_match &&
                                    find.jump_message.empty() && find.jump_level == 0 && find.copy_notice == "copied" && find.query == "alpha" &&
                                    find.current == 1,
                        "close_find clears overlay/feedback, keeps query/current/copy notice");
        editor::open_find(find);
        SELF_TEST_CHECK("find", find.open && find.focus_query && find.scroll_to_match && find.current == 1 && find.query == "alpha" &&
                                    find.copy_notice == "copied",
                        "open_find resumes query/current and requests scroll");
        editor::reset_find(find);
        SELF_TEST_CHECK("find", !find.open && find.query.empty() && find.current == -1 && find.matches.empty() && find.highlight_line == -1 &&
                                    find.jump_input.empty() && find.copy_notice.empty() && find.select_start == -1 && find.jump_level == 0,
                        "reset_find clears all state");
    }

    // ---- copy guard: empty / NUL / text / UTF-8 ----
    {
        auto plan = editor::plan_copy("");
        SELF_TEST_CHECK("find", plan.status == editor::CopyStatus::Empty && plan.bytes == 0, "empty content is not copied");
        std::string with_nul = "abc";
        with_nul.push_back('\0');
        with_nul += "def";
        plan = editor::plan_copy(with_nul);
        SELF_TEST_CHECK("find", plan.status == editor::CopyStatus::RefusedBinary && plan.bytes == 0, "NUL content is refused");
        plan = editor::plan_copy("hello");
        SELF_TEST_CHECK("find", plan.status == editor::CopyStatus::Ok && plan.bytes == 5, "plain text copy plan");
        plan = editor::plan_copy("中文");
        SELF_TEST_CHECK("find", plan.status == editor::CopyStatus::Ok && plan.bytes == 6, "UTF-8 text copy plan");
        plan = editor::plan_copy("a\nb\n");
        SELF_TEST_CHECK("find", plan.status == editor::CopyStatus::Ok && plan.bytes == 4, "multiline text copy plan");
    }
    return true;
}

// State-level editor integration on a scratch fixture under
// .work/workbench-selftest/editor-mod: history reset on load/reload/file
// switch, dirty vs saved baseline, Save keeping history, snippet insert
// undo/redo, read-only (>96KB) and binary defaults, manifest undo/redo/backup.
bool self_test_editor(AppState& state, const fs::path& selftest_dir) {
    std::error_code ec;
    const fs::path editor_mod = selftest_dir / "editor-mod";
    fs::remove_all(editor_mod, ec);
    fs::create_directories(editor_mod, ec);
    const std::string mod_ini = "[mod]\nid = editor-mod\nname = Editor Test\nversion = 1.0.0\nkind = lua\napi = 1\ngame = 1.4.0\nlua = main.lua\n";
    const std::string main_original = "-- editor self-test fixture\nlocal answer = 42\nrm.log('info', 'fixture loaded')\n";
    const std::string json_original = "{\"name\": \"Editor\", \"attack\": 82, \"ok\": true}\n";
    std::string big;
    big.reserve(150 * 1024);
    for (int i = 0; i < 4300; ++i) {
        big += "-- big read-only fixture line ";
        big += std::to_string(i);
        big += "\n";
    }
    std::string binary = "-- binary\n";
    binary.push_back('\0');
    binary += "hidden";
    write_text_file(editor_mod / "mod.ini", mod_ini);
    write_text_file(editor_mod / "main.lua", main_original);
    write_text_file(editor_mod / "data.json", json_original);
    write_text_file(editor_mod / "big.lua", big);
    write_text_file(editor_mod / "blob.lua", binary);

    const std::vector<std::string> saved_mods = state.mods;
    const int saved_selected = state.selected;
    const std::string saved_catalog_selected = state.catalog_selected;
    const std::string saved_catalog_section = state.catalog_selected_section;
    state.mods.push_back(editor_mod.u8string());
    state.selected = static_cast<int>(state.mods.size()) - 1;
    state.selected_file = "mod.ini";
    load_manifest(state);

    // Initial load: history reset to the loaded text, clean vs baseline.
    SELF_TEST_CHECK("editor", state.manifest_text == mod_ini && state.selected_file == "mod.ini", "fixture manifest/selection");
    SELF_TEST_CHECK("editor",
                    state.file_editable && !state.file_modified && state.file_edit == mod_ini && state.file_preview == mod_ini &&
                        !state.file_history.can_undo() && !state.file_history.can_redo() && state.file_history.size() == 1 &&
                        state.file_history.baseline() == mod_ini && !state.file_highlight_view,
                    "initial Files load state");
    SELF_TEST_CHECK("editor",
                    !state.manifest_history.dirty() && !state.manifest_history.can_undo() && !state.manifest_history.can_redo() &&
                        state.manifest_history.size() == 1 && state.manifest_history.baseline() == mod_ini && !state.manifest_highlight_view,
                    "initial manifest load state");
    SELF_TEST_CHECK("editor", !file_preview_is_text(state), "editable file is not read-only text preview");

    // Edit -> commit -> dirty, redo empty; disk untouched.
    state.selected_file = "main.lua";
    load_file_preview(state);
    SELF_TEST_CHECK("editor", state.file_edit == main_original && state.file_editable && !state.file_modified && !state.file_history.can_undo() &&
                                  !state.file_history.can_redo() && !state.file_highlight_view,
                    "main.lua load state");
    state.file_edit += "-- typed edit\n";
    file_commit_edit(state);
    const std::string edited = main_original + "-- typed edit\n";
    SELF_TEST_CHECK("editor",
                    state.file_modified && state.file_history.dirty() && state.file_history.can_undo() && !state.file_history.can_redo() &&
                        state.file_history.size() == 2 && state.file_edit == edited && state.file_preview == edited &&
                        state.file_history.current() == edited && state.file_history.baseline() == main_original,
                    "commit edit state");
    SELF_TEST_CHECK("editor", read_text_file(editor_mod / "main.lua") == main_original, "editing wrote to disk");

    // Undo/redo state transitions and no-ops at the ends.
    SELF_TEST_CHECK("editor", file_undo_state(state), "file_undo_state failed");
    SELF_TEST_CHECK("editor",
                    state.file_edit == main_original && state.file_preview == main_original && !state.file_modified && !state.file_history.dirty() &&
                        !state.file_history.can_undo() && state.file_history.can_redo() && state.file_history.redo_depth() == 1,
                    "undo state");
    SELF_TEST_CHECK("editor", !file_undo_state(state) && state.file_edit == main_original, "undo at oldest must fail without change");
    SELF_TEST_CHECK("editor", file_redo_state(state), "file_redo_state failed");
    SELF_TEST_CHECK("editor",
                    state.file_edit == edited && state.file_modified && state.file_history.dirty() && !state.file_history.can_redo() &&
                        state.file_history.can_undo(),
                    "redo state");
    SELF_TEST_CHECK("editor", !file_redo_state(state) && state.file_edit == edited, "redo at newest must fail without change");

    // New edit after undo clears the redo branch.
    SELF_TEST_CHECK("editor", file_undo_state(state), "undo before branch edit");
    state.file_edit += "-- second edit\n";
    file_commit_edit(state);
    const std::string edited2 = main_original + "-- second edit\n";
    SELF_TEST_CHECK("editor",
                    state.file_edit == edited2 && state.file_modified && state.file_history.can_undo() && !state.file_history.can_redo() &&
                        state.file_history.size() == 2,
                    "new edit after undo must clear redo");

    // Save: writes disk, moves baseline, keeps history; undo past save is dirty.
    save_file(state);
    SELF_TEST_CHECK("editor",
                    state.status == "saved main.lua" && !state.file_modified && !state.file_history.dirty() && state.file_history.can_undo() &&
                        state.file_history.size() == 2 && state.file_history.baseline() == edited2 &&
                        read_text_file(editor_mod / "main.lua") == edited2,
                    "save keeps history and moves baseline");
    SELF_TEST_CHECK("editor", read_text_file(editor_mod / "main.lua") == edited2, "save_file did not write the buffer");
    SELF_TEST_CHECK("editor", file_undo_state(state), "undo after save");
    SELF_TEST_CHECK("editor",
                    state.file_edit == main_original && state.file_modified && state.file_history.dirty() &&
                        state.file_history.baseline() == edited2 && state.file_history.can_redo(),
                    "undo past saved baseline must be dirty");
    SELF_TEST_CHECK("editor", file_redo_state(state) && state.file_edit == edited2 && !state.file_modified && !state.file_history.dirty(),
                    "redo back to saved baseline must be clean");

    // Reload resets the history and dirty state to the on-disk content.
    state.file_edit += "-- after save\n";
    file_commit_edit(state);
    SELF_TEST_CHECK("editor", state.file_history.size() == 3 && state.file_history.can_undo(), "edit before reload");
    load_file_preview(state);
    SELF_TEST_CHECK("editor",
                    state.file_edit == edited2 && state.file_edit == state.file_preview && !state.file_modified && !state.file_history.can_undo() &&
                        !state.file_history.can_redo() && state.file_history.size() == 1 && state.file_history.baseline() == edited2,
                    "reload must reset history and dirty state");

    // Switching files resets the history (and discards unsaved edits).
    state.file_edit += "-- unsaved switch\n";
    file_commit_edit(state);
    SELF_TEST_CHECK("editor", state.file_modified && state.file_history.can_undo(), "edit before file switch");
    state.selected_file = "data.json";
    load_file_preview(state);
    SELF_TEST_CHECK("editor",
                    state.file_edit == json_original && state.file_editable && !state.file_modified && !state.file_history.can_undo() &&
                        !state.file_history.can_redo() && state.file_history.size() == 1 && !state.file_highlight_view &&
                        read_text_file(editor_mod / "main.lua") == edited2,
                    "file switch must reset history/dirty and leave disk untouched");

    // Snippet insertion is a committed buffer edit: undo/redo work, disk untouched.
    write_text_file(editor_mod / "main.lua", main_original);
    state.selected_file = "main.lua";
    load_file_preview(state);
    state.catalog_selected = "game.actor.draw";
    state.catalog_selected_section = "events";
    SELF_TEST_CHECK("editor", insert_catalog_snippet(state), "snippet insert on fixture failed");
    const std::string snippet = catalog_snippet("events", "game.actor.draw");
    const std::string inserted = append_catalog_snippet_text(main_original, snippet, "-- rmtool catalog snippet: events/game.actor.draw");
    SELF_TEST_CHECK("editor",
                    state.selected_file == "main.lua" && state.file_edit == inserted && state.file_modified && state.file_history.can_undo() &&
                        state.file_history.dirty() && state.file_history.size() == 2,
                    "snippet insert must be recorded in the undo history");
    SELF_TEST_CHECK("editor", file_undo_state(state) && state.file_edit == main_original && !state.file_modified && !state.file_history.can_undo() &&
                                  state.file_history.can_redo(),
                    "undo after snippet insert");
    SELF_TEST_CHECK("editor", file_redo_state(state) && state.file_edit == inserted && state.file_modified, "redo after snippet insert");
    SELF_TEST_CHECK("editor", read_text_file(editor_mod / "main.lua") == main_original, "snippet insert must not write to disk");
    state.catalog_selected = saved_catalog_selected;
    state.catalog_selected_section = saved_catalog_section;
    load_file_preview(state);

    // Read-only text (>96KB): defaults to the highlighted preview, no undo/redo.
    state.selected_file = "big.lua";
    load_file_preview(state);
    SELF_TEST_CHECK("editor",
                    !state.file_editable && file_preview_is_text(state) && state.file_highlight_view && !state.file_edit.empty() &&
                        state.file_preview.find("truncated at 96 KB; read-only") != std::string::npos && !state.file_modified &&
                        !state.file_history.can_undo() && !state.file_history.can_redo() && !state.file_history.dirty(),
                    "read-only >96KB must default to highlighted text preview with no history");
    SELF_TEST_CHECK("editor", !file_undo_state(state) && !file_redo_state(state), "read-only file must not undo/redo");
    SELF_TEST_CHECK("editor", state.file_preview.size() > 96 * 1024, "read-only preview keeps the truncated payload");
    // The preview tokenizer handles the real big text without crashing and
    // produces full-coverage spans on its first/last lines.
    {
        const auto lines = editor::split_lines(state.file_preview);
        SELF_TEST_CHECK("editor", lines.size() > 2500 && lines.front().find("-- big read-only fixture line 0") == 0,
                        "big preview lines (got %zu)", lines.size());
        std::size_t covered = 0;
        for (const editor::TokenSpan& span : editor::tokenize_line(editor::Lang::Lua, lines.front())) covered += span.length;
        SELF_TEST_CHECK("editor", covered == lines.front().size(), "big preview first line token coverage");
    }

    // Binary / unreadable files: placeholder only, no highlight toggle, no history.
    state.selected_file = "blob.lua";
    load_file_preview(state);
    SELF_TEST_CHECK("editor",
                    !state.file_editable && state.file_edit.empty() && !file_preview_is_text(state) && !state.file_highlight_view &&
                        state.file_history.empty() && !state.file_history.dirty() && !state.file_modified &&
                        state.file_preview.find("binary file") != std::string::npos,
                    "binary file must be plain placeholder with no highlight/history");
    state.selected_file = "missing.lua";
    load_file_preview(state);
    SELF_TEST_CHECK("editor",
                    !state.file_editable && state.file_edit.empty() && !file_preview_is_text(state) && !state.file_highlight_view &&
                        state.file_preview == "(cannot read file)" && state.file_history.empty() && !state.file_modified,
                    "unreadable file must clear buffer/history/highlight");

    // --editor-demo helper: unsaved dirty buffer with both undo + redo enabled.
    state.selected_file = "main.lua";
    load_file_preview(state);
    editor_demo_file(state);
    SELF_TEST_CHECK("editor",
                    state.file_modified && state.file_history.dirty() && state.file_history.can_undo() && state.file_history.can_redo() &&
                        state.file_history.size() == 3 && state.file_history.undo_depth() == 1 && state.file_edit != main_original &&
                        read_text_file(editor_mod / "main.lua") == main_original,
                    "editor_demo_file state must be dirty with undo+redo and no disk write");
    load_file_preview(state);

    // Manifest editor: undo/redo, Save moves baseline but keeps history, new
    // edit clears redo, reload/mod switch resets history.
    load_manifest(state);
    SELF_TEST_CHECK("editor", state.manifest_text == mod_ini && !state.manifest_history.dirty() && !state.manifest_history.can_undo() &&
                                  !state.manifest_highlight_view && state.selected_file == "mod.ini",
                    "manifest reload state");
    state.manifest_text += "\n# manifest edit\n";
    manifest_commit_edit(state);
    const std::string manifest_edited = state.manifest_text;
    SELF_TEST_CHECK("editor", state.manifest_history.dirty() && state.manifest_history.can_undo() && !state.manifest_history.can_redo() &&
                                  state.manifest_history.size() == 2,
                    "manifest edit state");
    save_manifest(state);
    SELF_TEST_CHECK("editor",
                    state.status == "saved mod.ini" && !state.manifest_history.dirty() && state.manifest_history.can_undo() &&
                        state.manifest_history.baseline() == manifest_edited && state.manifest_history.size() == 2 &&
                        read_text_file(editor_mod / "mod.ini") == manifest_edited,
                    "save_manifest keeps history and moves baseline");
    SELF_TEST_CHECK("editor", manifest_undo_state(state) && state.manifest_text == mod_ini && state.manifest_history.dirty() &&
                                  state.manifest_history.can_redo(),
                    "manifest undo past saved baseline");
    SELF_TEST_CHECK("editor", !manifest_undo_state(state) && state.manifest_text == mod_ini, "manifest undo at oldest must fail");
    SELF_TEST_CHECK("editor", manifest_redo_state(state) && state.manifest_text == manifest_edited && !state.manifest_history.dirty() &&
                                  state.manifest_history.can_undo() && !state.manifest_history.can_redo(),
                    "manifest redo back to saved baseline");
    SELF_TEST_CHECK("editor", manifest_undo_state(state), "manifest undo before branch edit");
    state.manifest_text += "\n# branch\n";
    manifest_commit_edit(state);
    SELF_TEST_CHECK("editor", !state.manifest_history.can_redo() && state.manifest_history.dirty() && state.manifest_history.size() == 2,
                    "manifest new edit after undo must clear redo");
    load_manifest(state);
    SELF_TEST_CHECK("editor",
                    state.manifest_text == manifest_edited && !state.manifest_history.dirty() && !state.manifest_history.can_undo() &&
                        !state.manifest_history.can_redo() && state.manifest_history.size() == 1 && !state.manifest_highlight_view,
                    "manifest reload must reset history");
    editor_demo_manifest(state);
    SELF_TEST_CHECK("editor", state.manifest_history.dirty() && state.manifest_history.can_undo() && state.manifest_history.can_redo() &&
                                  state.manifest_history.size() == 3 && read_text_file(editor_mod / "mod.ini") == manifest_edited,
                    "editor_demo_manifest state must be dirty with undo+redo and no disk write");
    load_manifest(state);

    // Cleanup + restore the real examples selection.
    fs::remove_all(editor_mod, ec);
    state.mods = saved_mods;
    state.selected = saved_selected;
    if (state.selected < 0 || state.selected >= static_cast<int>(state.mods.size())) state.selected = state.mods.empty() ? -1 : 0;
    state.catalog_selected = saved_catalog_selected;
    state.catalog_selected_section = saved_catalog_section;
    load_manifest(state);
    return true;
}

// State-level find / jump / copy-guard integration on .work/workbench-selftest/
// find-mod: editable Lua buffer (find + preview/editor step + jump selection
// requests), read-only >96KB preview (finds in the preview text, copies the
// loaded bytes without the synthetic truncation notice), binary (no searchable
// or copyable text), empty file, Manifest mod.ini find/jump and a NUL mod.ini
// copy refusal. Cleans up and restores the real examples selection.
bool self_test_find_state(AppState& state, const fs::path& selftest_dir) {
    std::error_code ec;
    const fs::path find_mod = selftest_dir / "find-mod";
    fs::remove_all(find_mod, ec);
    fs::create_directories(find_mod, ec);
    const std::string mod_ini =
        "[mod]\nid = find-mod\nname = Find Test\nversion = 1.0.0\napi = 1\ngame = 1.4.0\nkind = lua\nlua = main.lua\n\n[dependencies]\nfind-lib = >=1.0.0\n";
    const std::string main_lua =
        "-- find self-test fixture\nlocal alpha = 1\nlocal beta = 2\nlocal alpha = 3\nlocal 中文 = \"中文 alpha\"\n";
    std::string big;
    big.reserve(100 * 1024);
    for (int i = 0; i < 4300; ++i) {
        big += "-- big find fixture line ";
        big += std::to_string(i);
        big += "\n";
    }
    std::string binary = "-- binary find fixture\n";
    binary.push_back('\0');
    binary += "alpha hidden";
    write_text_file(find_mod / "mod.ini", mod_ini);
    write_text_file(find_mod / "main.lua", main_lua);
    write_text_file(find_mod / "big.lua", big);
    write_text_file(find_mod / "blob.lua", binary);
    write_text_file(find_mod / "empty.lua", "");

    const std::vector<std::string> saved_mods = state.mods;
    const int saved_selected = state.selected;
    const std::string saved_file = state.selected_file;
    const std::string saved_status = state.status;
    state.mods.push_back(find_mod.u8string());
    state.selected = static_cast<int>(state.mods.size()) - 1;
    state.selected_file = "mod.ini";
    load_manifest(state);
    SELF_TEST_CHECK("find", state.manifest_text == mod_ini && state.selected_file == "mod.ini", "find fixture manifest loaded");

    // ---- Manifest (mod.ini): find in editor/preview mode, jump, reload reset ----
    state.manifest_find.query = "find-";
    open_editor_find(state, state.manifest_find, manifest_find_text(state), "mod.ini");
    SELF_TEST_CHECK("find", state.manifest_find.open && state.manifest_find.focus_query && state.manifest_find.matches.size() == 2 &&
                                state.manifest_find.current == 0 && state.manifest_find.scroll_to_match,
                    "manifest find opens with 2 matches");
    SELF_TEST_CHECK("find", state.manifest_find.matches[0].line == 1 && state.manifest_find.matches[1].line == 10, "manifest match lines");
    SELF_TEST_CHECK("find", state.status == "find 1/2: find-", "manifest find status");
    apply_find_step(state, state.manifest_find, manifest_find_text(state), "mod.ini", 1, false);
    SELF_TEST_CHECK("find", state.manifest_find.current == 1 && state.manifest_find.select_start == -1 && state.manifest_find.scroll_to_match &&
                                state.status == "find 2/2: find-",
                    "manifest preview-mode step clears selection, requests scroll");
    apply_find_step(state, state.manifest_find, manifest_find_text(state), "mod.ini", 1, true);
    SELF_TEST_CHECK("find", state.manifest_find.current == 0 &&
                                state.manifest_find.select_start == static_cast<long>(state.manifest_find.matches[0].start) &&
                                state.manifest_find.select_end ==
                                    static_cast<long>(state.manifest_find.matches[0].start + state.manifest_find.matches[0].length),
                    "manifest editor-mode step queues selection for match 0");
    state.manifest_find.jump_input = "3";
    apply_jump_line(state, state.manifest_find, manifest_find_text(state), "mod.ini", true);
    SELF_TEST_CHECK("find", state.manifest_find.highlight_line == 2 && state.manifest_find.scroll_line == 2 && state.manifest_find.current == -1 &&
                                state.manifest_find.matches.size() == 2 && state.status == "jump line 3" &&
                                state.manifest_find.select_start == static_cast<long>(editor::line_offsets(state.manifest_text)[2]) &&
                                state.manifest_find.select_end == state.manifest_find.select_start,
                    "manifest jump keeps matches, clears current, queues line-start caret");
    state.manifest_find.jump_input = "999";
    apply_jump_line(state, state.manifest_find, manifest_find_text(state), "mod.ini", true);
    const long manifest_last = static_cast<long>(editor::line_count(state.manifest_text) - 1);
    SELF_TEST_CHECK("find", state.manifest_find.highlight_line == manifest_last && state.manifest_find.scroll_line == manifest_last &&
                                state.status == "jump clamped " + std::to_string(manifest_last + 1) && state.manifest_find.jump_level == 1 &&
                                state.manifest_find.select_start == static_cast<long>(editor::line_offsets(state.manifest_text).back()),
                    "manifest out-of-range jump clamps to the last line");
    state.manifest_find.jump_input = "abc";
    apply_jump_line(state, state.manifest_find, manifest_find_text(state), "mod.ini", true);
    SELF_TEST_CHECK("find", state.manifest_find.highlight_line == manifest_last && state.manifest_find.jump_level == 2 && state.status == "jump invalid" &&
                                state.manifest_find.select_start == -1 && !state.manifest_find.jump_message.empty(),
                    "manifest invalid jump reports error, keeps highlight, clears pending selection");
    SELF_TEST_CHECK("find", state.manifest_find.matches.size() == 2 && state.manifest_find.query == "find-", "jump keeps query/matches");
    load_manifest(state);
    SELF_TEST_CHECK("find", !state.manifest_find.open && state.manifest_find.query.empty() && state.manifest_find.matches.empty() &&
                                state.manifest_find.highlight_line == -1 && state.manifest_find.jump_message.empty() &&
                                state.manifest_find.copy_notice.empty(),
                    "manifest reload resets find/jump state");

    // ---- Files editable (main.lua): buffer search + edit/preview selection + jump ----
    state.selected_file = "main.lua";
    load_file_preview(state);
    SELF_TEST_CHECK("find", state.file_editable && !state.file_find.open && state.file_find.query.empty() && file_find_text(state) == main_lua &&
                                file_copy_text(state) == main_lua,
                    "file load resets find state; editable buffer is searched and copyable");
    state.file_find.query = "alpha";
    open_editor_find(state, state.file_find, file_find_text(state), "main.lua");
    SELF_TEST_CHECK("find", state.file_find.matches.size() == 3 && state.file_find.current == 0 && state.file_find.scroll_to_match &&
                                state.file_find.highlight_line == -1 && state.status == "find 1/3: alpha",
                    "editable Lua find: 3 alpha matches, first selected");
    apply_find_step(state, state.file_find, file_find_text(state), "main.lua", 1, false);
    SELF_TEST_CHECK("find", state.file_find.current == 1 && state.file_find.select_start == -1 && state.status == "find 2/3: alpha" &&
                                state.file_find.scroll_to_match,
                    "file preview-mode step requests scroll only");
    apply_find_step(state, state.file_find, file_find_text(state), "main.lua", 1, true);
    SELF_TEST_CHECK("find", state.file_find.current == 2 &&
                                state.file_find.select_start == static_cast<long>(state.file_find.matches[2].start) &&
                                state.file_find.select_end == static_cast<long>(state.file_find.matches[2].start + state.file_find.matches[2].length) &&
                                state.status == "find 3/3: alpha",
                    "file editor-mode step queues match selection");
    state.file_find.jump_input = ":4";
    apply_jump_line(state, state.file_find, file_find_text(state), "main.lua", true);
    SELF_TEST_CHECK("find", state.file_find.highlight_line == 3 && state.file_find.scroll_line == 3 && state.file_find.current == -1 &&
                                state.file_find.matches.size() == 3 && state.status == "jump line 4" &&
                                state.file_find.select_start == static_cast<long>(editor::line_offsets(main_lua)[3]) &&
                                state.file_find.select_end == state.file_find.select_start,
                    "file jump ':4' keeps matches, clears current, queues line-start caret");
    state.file_find.jump_input = "999";
    apply_jump_line(state, state.file_find, file_find_text(state), "main.lua", true);
    const long file_last = static_cast<long>(editor::line_count(main_lua) - 1);
    SELF_TEST_CHECK("find", state.file_find.highlight_line == file_last && state.status == "jump clamped " + std::to_string(file_last + 1) &&
                                state.file_find.jump_level == 1,
                    "file out-of-range jump clamps to the last line");
    state.file_find.jump_input = "";
    apply_jump_line(state, state.file_find, file_find_text(state), "main.lua", true);
    SELF_TEST_CHECK("find", state.file_find.jump_level == 2 && state.status == "jump invalid" && state.file_find.highlight_line == file_last,
                    "empty jump reports an error without moving");
    load_file_preview(state);
    SELF_TEST_CHECK("find", !state.file_find.open && state.file_find.query.empty() && state.file_find.matches.empty() &&
                                state.file_find.highlight_line == -1 && state.file_find.jump_input.empty() &&
                                state.file_find.jump_message.empty(),
                    "file reload resets find/jump state");

    // ---- Read-only text (>96KB): preview text searched, loaded bytes copied ----
    state.selected_file = "big.lua";
    load_file_preview(state);
    SELF_TEST_CHECK("find", !state.file_editable && file_preview_is_text(state) && state.file_highlight_view, "big file is a read-only text preview");
    SELF_TEST_CHECK("find", file_find_text(state).size() > 96 * 1024 && file_find_text(state) == state.file_preview &&
                                file_find_text(state) != file_copy_text(state) && file_copy_text(state) == state.file_edit &&
                                file_copy_text(state).size() <= 96 * 1024 && file_copy_text(state).size() > 64 * 1024,
                    "read-only find text includes the notice; copy text is the loaded bytes without the notice");
    state.file_find.query = "big find";
    open_editor_find(state, state.file_find, file_find_text(state), "big.lua");
    SELF_TEST_CHECK("find", state.file_find.matches.size() > 100 && state.file_find.current == 0 && state.file_find.scroll_to_match,
                    "read-only preview find finds matches in the preview text");
    apply_find_step(state, state.file_find, file_find_text(state), "big.lua", 1, false);
    SELF_TEST_CHECK("find", state.file_find.current == 1 && state.file_find.select_start == -1 &&
                                state.status == "find 2/" + std::to_string(state.file_find.matches.size()) + ": big find",
                    "read-only preview step");
    state.file_find.jump_input = ":99999";
    apply_jump_line(state, state.file_find, file_find_text(state), "big.lua", false);
    SELF_TEST_CHECK("find", state.file_find.highlight_line == static_cast<long>(editor::line_count(file_find_text(state)) - 1) &&
                                state.file_find.scroll_line == state.file_find.highlight_line && state.status.rfind("jump clamped ", 0) == 0 &&
                                state.file_find.current == -1 && state.file_find.matches.size() > 100,
                    "read-only clamped jump targets the last preview line, keeps matches");
    const editor::CopyPlan big_plan = editor::plan_copy(file_copy_text(state));
    SELF_TEST_CHECK("find", big_plan.status == editor::CopyStatus::Ok && big_plan.bytes == file_copy_text(state).size(),
                    "read-only loaded bytes are copy-safe");
    load_file_preview(state);

    // ---- Binary (embedded NUL): placeholder neither searched nor copied ----
    state.selected_file = "blob.lua";
    load_file_preview(state);
    SELF_TEST_CHECK("find", !state.file_editable && !file_preview_is_text(state) && !state.file_highlight_view && file_find_text(state).empty() &&
                                file_copy_text(state).empty() && state.file_preview.find("binary file") != std::string::npos,
                    "binary file has no find text / copy text (placeholder never searched or copied)");
    SELF_TEST_CHECK("find", editor::plan_copy(file_copy_text(state)).status == editor::CopyStatus::Empty, "binary copy plan is empty");

    // ---- Empty editable file: searchable (0 matches), nothing to copy ----
    state.selected_file = "empty.lua";
    load_file_preview(state);
    SELF_TEST_CHECK("find", state.file_editable && file_find_text(state).empty() && file_copy_text(state).empty(),
                    "empty file is editable but has nothing to copy");
    state.file_find.query = "";
    open_editor_find(state, state.file_find, file_find_text(state), "empty.lua");
    SELF_TEST_CHECK("find", state.file_find.open && state.file_find.matches.empty() && state.file_find.current == -1 && state.status == "find 0/0",
                    "empty query on empty file -> 0/0");
    state.file_find.query = "x";
    editor::refresh_find(state.file_find, file_find_text(state));
    SELF_TEST_CHECK("find", state.file_find.matches.empty() && state.file_find.current == -1, "no matches on empty file");
    apply_find_step(state, state.file_find, file_find_text(state), "empty.lua", 1, true);
    SELF_TEST_CHECK("find", state.status == "find 0/0: x" && state.file_find.jump_level == 2 && state.file_find.select_start == -1,
                    "step with no matches reports 0/0 and clears selection");
    state.file_find.jump_input = "1";
    apply_jump_line(state, state.file_find, file_find_text(state), "empty.lua", true);
    SELF_TEST_CHECK("find", state.file_find.highlight_line == 0 && state.file_find.scroll_line == 0 && state.status == "jump line 1" &&
                                state.file_find.select_start == 0 && state.file_find.select_end == 0,
                    "jump to line 1 on an empty file targets the single empty line");

    // ---- mod.ini with an embedded NUL: the copy guard refuses it ----
    std::string nul_ini = mod_ini;
    nul_ini.push_back('\0');
    nul_ini += "hidden";
    write_text_file(find_mod / "mod.ini", nul_ini);
    state.selected_file = "mod.ini";
    load_manifest(state);
    SELF_TEST_CHECK("find", state.manifest_text == nul_ini, "NUL mod.ini loaded as-is for the guard check");
    SELF_TEST_CHECK("find", editor::plan_copy(manifest_copy_text(state)).status == editor::CopyStatus::RefusedBinary,
                    "mod.ini with NUL is refused by the copy guard");
    write_text_file(find_mod / "mod.ini", mod_ini);

    // Cleanup + restore the real examples selection.
    fs::remove_all(find_mod, ec);
    state.mods = saved_mods;
    state.selected = saved_selected;
    if (state.selected < 0 || state.selected >= static_cast<int>(state.mods.size())) state.selected = state.mods.empty() ? -1 : 0;
    state.selected_file = saved_file;
    state.status = saved_status;
    load_manifest(state);
    return true;
}

#undef SELF_TEST_CHECK

// --------------------------------------------------------------------------- release archive / verify self-test helpers
//
// Pure command/JSON assertions first, then a live flow through the real
// `rmtool release --archive` / `--verify-archive` CLI under
// .work/workbench-selftest (nothing written outside it; the archive run uses an
// explicit --out there).  Verifies: default + custom archive name, --force and
// existing-output fatal handling, report-only+archive / orphan archive-name
// CLI fatals with no writes, bundle summary/copy-text/log details, verify OK
// (also without Relink/mod selection), tampered bundle failure (rc=1 with
// errors), missing-file fatal (rc=2, no JSON), and workspace rescan clearing
// transient results while keeping option fields.
bool self_test_release_archive_pure() {
#define RA_PURE(cond, msg)                                                                 \
    do {                                                                                   \
        if (!(cond)) {                                                                     \
            std::fprintf(stderr, "self-test: archive: %s\n", msg);                         \
            return false;                                                                  \
        }                                                                                  \
    } while (0)
    using Args = std::vector<std::string>;
    // Option-combination guards mirror the CLI fatal contract.
    RA_PURE(release_archive_options_error(false, true, "").empty(), "archive with default name must be allowed");
    RA_PURE(release_archive_options_error(false, true, "demo.zip").empty(), "archive with custom name must be allowed");
    RA_PURE(release_archive_options_error(true, false, "").empty(), "report-only review must be allowed");
    RA_PURE(release_archive_options_error(false, false, "  ").empty(), "blank archive name without archive must be ignored");
    {
        const std::string err = release_archive_options_error(true, true, "");
        RA_PURE(err.find("--archive requires pack mode") != std::string::npos && err.find("--report-only") != std::string::npos,
                "report-only + archive must be rejected like the CLI");
        const std::string err2 = release_archive_options_error(false, false, "demo.zip");
        RA_PURE(err2.find("--archive-name requires --archive") != std::string::npos, "archive-name without archive must be rejected");
    }
    // Command composition: existing report-only argv is byte-for-byte unchanged.
    RA_PURE(build_release_args("hello-f1", true, false, {}, {}, false) == Args({"release", "hello-f1", "--report-only", "--json"}),
            "report-only argv changed");
    RA_PURE(build_release_args("hello-f1", false, true, {}, {}, false) == Args({"release", "hello-f1", "--archive", "--json"}),
            "aggregate archive argv mismatch");
    RA_PURE(build_release_args("hello-f1", false, true, " demo.zip ", "dist", true) ==
                Args({"release", "hello-f1", "--archive", "--archive-name", "demo.zip", "--out", "dist", "--force", "--json"}),
            "custom archive argv mismatch");
    RA_PURE(build_release_args("hello-f1", false, true, "demo.zip", "  ", false) ==
                Args({"release", "hello-f1", "--archive", "--archive-name", "demo.zip", "--json"}),
            "empty --out must be omitted");
    RA_PURE(build_release_args("hello-f1", false, true, "", "/out", false) == Args({"release", "hello-f1", "--archive", "--out", "/out", "--json"}),
            "archive with --out only mismatch");
    {
        const Args archive_args = build_release_args("hello-f1", false, true, "", "", false);
        RA_PURE(std::find(archive_args.begin(), archive_args.end(), "--archive") != archive_args.end() &&
                    std::find(archive_args.begin(), archive_args.end(), "--report-only") == archive_args.end(),
                "archive argv must contain --archive and never --report-only");
    }
    // Verify argv: no MOD_DIR, no --relink/--archive flags, --json last.
    RA_PURE(build_verify_archive_args(" /bundle/demo.zip ") == Args({"release", "--verify-archive", "/bundle/demo.zip", "--json"}),
            "verify-archive argv mismatch");
    // Bundle record parsing (pack-mode release report).
    const json pack_report = json::parse(R"JSON({
      "ok": true, "mode": "pack",
      "archive": {"path": "/out/demo-1.0.0.rmod", "sha256": "rmodsha", "size": 100, "signed": false, "verified": false},
      "bundle": {"path": "/out/demo-release.zip", "name": "demo-release.zip", "format": "zip", "sha256": "zipsha", "size": 1234,
                 "entries": ["RELEASE.md", "SHA256SUMS", "demo-1.0.0.rmod", "release.json"],
                 "manifest": "SHA256SUMS", "manifest_sha256": "mansha"}
    })JSON");
    {
        const BundleSummary bundle = parse_bundle_summary(pack_report);
        RA_PURE(bundle.valid && bundle.path == "/out/demo-release.zip" && bundle.name == "demo-release.zip" && bundle.format == "zip" &&
                    bundle.sha256 == "zipsha" && bundle.size == 1234 && bundle.entries.size() == 4 && bundle.entries.front() == "RELEASE.md" &&
                    bundle.entries.back() == "release.json" && bundle.manifest == "SHA256SUMS" && bundle.manifest_sha256 == "mansha",
                "bundle summary parse mismatch");
        const std::string line = bundle_log_line(bundle);
        RA_PURE(line.find("bundle: /out/demo-release.zip") != std::string::npos && line.find("sha256 zipsha") != std::string::npos &&
                    line.find("1234 bytes") != std::string::npos && line.find("entries=4") != std::string::npos &&
                    line.find("SHA256SUMS") != std::string::npos,
                "bundle log line mismatch");
        const std::string ok_line = release_archive_ok_log_line(bundle);
        RA_PURE(ok_line.find("release archive OK: /out/demo-release.zip") != std::string::npos && ok_line.find("1234 bytes") != std::string::npos &&
                    ok_line.find("4 entries") != std::string::npos && ok_line.find("sha256 zipsha") != std::string::npos,
                "archive OK log line mismatch");
    }
    RA_PURE(!parse_bundle_summary(json::parse(R"({"mode":"report"})")).valid, "report without bundle must not be valid");
    RA_PURE(!parse_bundle_summary(json::parse(R"({"bundle":{"path":"x"}})")).valid, "incomplete bundle must not be valid");
    RA_PURE(!parse_bundle_summary(json::parse(R"({"bundle":{"path":"x","sha256":"s","size":1,"entries":[]}})")).valid,
            "empty bundle entries must not be valid");
    // Verify report parsing: OK (exit 0), tampered (exit 1), fatal (no JSON/exit 2), malformed.
    const json verify_ok = json::parse(R"JSON({
      "ok": true, "mode": "verify-archive",
      "bundle": {"path": "/out/demo-release.zip", "name": "demo-release.zip", "format": "zip", "sha256": "zipsha", "size": 1234,
                 "entries": ["RELEASE.md", "SHA256SUMS", "demo-1.0.0.rmod", "release.json"],
                 "manifest": "SHA256SUMS", "manifest_sha256": "mansha"},
      "mod": {"id": "demo", "version": "1.0.0"},
      "archive": {"file": "demo-1.0.0.rmod", "sha256": "rmodsha", "size": 100, "signed": false, "verified": false},
      "index": null, "errors": [], "warnings": []
    })JSON");
    {
        const VerifyArchiveSummary ok = parse_verify_archive_report(verify_ok, 0);
        RA_PURE(ok.valid && ok.ok && ok.exit_code == 0 && ok.bundle.valid && ok.bundle.entries.size() == 4, "verify OK parse mismatch");
        RA_PURE(ok.has_mod && ok.mod_id == "demo" && ok.mod_version == "1.0.0", "verify OK mod parse mismatch");
        RA_PURE(ok.has_archive && ok.archive_file == "demo-1.0.0.rmod" && ok.archive_sha256 == "rmodsha" && ok.archive_size == 100 &&
                    !ok.archive_signed && !ok.archive_verified,
                "verify OK archive parse mismatch");
        RA_PURE(!ok.has_index && ok.errors.empty() && ok.warnings.empty(), "verify OK index/errors/warnings mismatch");
        const std::string line = verify_archive_log_line("/fallback.zip", ok, "");
        RA_PURE(line.find("verify-archive OK: /out/demo-release.zip") != std::string::npos && line.find("1234 bytes") != std::string::npos &&
                    line.find("4 entries") != std::string::npos && line.find("sha256 zipsha") != std::string::npos,
                "verify OK log line mismatch");
    }
    const json verify_bad = json::parse(R"JSON({
      "ok": false, "mode": "verify-archive",
      "bundle": {"path": "/out/tampered.zip", "name": "tampered.zip", "format": "zip", "sha256": "badsha", "size": 1234,
                 "entries": ["RELEASE.md", "SHA256SUMS", "demo-1.0.0.rmod", "release.json"],
                 "manifest": "SHA256SUMS", "manifest_sha256": "mansha"},
      "mod": {"id": "demo", "version": "1.0.0"},
      "archive": {"file": "demo-1.0.0.rmod", "sha256": "rmodsha", "size": 100, "signed": true, "verified": true},
      "index": {"file": "index.json", "count": 2, "signed": true, "signature": "index.json.sig"},
      "errors": ["SHA256SUMS: sha256 mismatch for 'demo-1.0.0.rmod' (manifest rmodsha, actual bad)"],
      "warnings": ["archive is signed (ed25519); --verify-archive checks the manifest only, not the signature"]
    })JSON");
    {
        const VerifyArchiveSummary bad = parse_verify_archive_report(verify_bad, 1);
        RA_PURE(bad.valid && !bad.ok && bad.exit_code == 1 && bad.errors.size() == 1 && bad.warnings.size() == 1 && bad.bundle.valid,
                "verify failed parse mismatch");
        RA_PURE(bad.errors.front().find("sha256 mismatch") != std::string::npos, "verify failed error text mismatch");
        RA_PURE(bad.has_index && bad.index_count == 2 && bad.index_signed, "verify failed index parse mismatch");
        RA_PURE(bad.archive_signed && bad.archive_verified, "verify failed archive flags mismatch");
        const std::string line = verify_archive_log_line("/fallback.zip", bad, "");
        RA_PURE(line.find("verify-archive FAILED (1 error(s), rc=1): /out/tampered.zip") != std::string::npos, "verify failed log line mismatch");
        const VerifyArchiveSummary as_ok = parse_verify_archive_report(verify_bad, 0);
        RA_PURE(!as_ok.ok, "verify report with errors must never be ok even at exit 0");
    }
    {
        const VerifyArchiveSummary fatal = parse_verify_archive_report(json(), 2);
        RA_PURE(!fatal.valid && !fatal.ok && fatal.exit_code == 2, "fatal (no JSON) verify parse mismatch");
        const std::string line = verify_archive_log_line("/out/demo-release.zip", fatal, "archive not found: /out/demo-release.zip");
        RA_PURE(line.find("verify-archive failed (rc=2): archive not found") != std::string::npos, "fatal verify log line mismatch");
    }
    RA_PURE(!parse_verify_archive_report(json::parse(R"({"ok":true,"mode":"pack","bundle":{},"errors":[]})"), 0).valid,
            "non verify-archive mode must not parse as a verify report");
    RA_PURE(!parse_verify_archive_report(json::parse(R"({"ok":true,"mode":"verify-archive"})"), 0).valid,
            "verify report without bundle must not be valid");
    RA_PURE(!parse_verify_archive_report(json::parse(R"({"ok":true,"mode":"verify-archive","bundle":{"path":"p","sha256":"s","size":1,"entries":["a"]}})"), 0).valid,
            "verify report without errors[] must not be valid");
#undef RA_PURE
    return true;
}

bool self_test_release_archive(AppState& state, const fs::path& selftest_dir) {
    if (!self_test_release_archive_pure()) return false;
#define RA_CHECK(cond, msg)                                                            \
    do {                                                                               \
        if (!(cond)) {                                                                 \
            std::fprintf(stderr, "self-test: archive: %s\n", msg);                     \
            return false;                                                              \
        }                                                                              \
    } while (0)
    std::error_code ec;
    const fs::path out = selftest_dir / "release-archive-out";
    const fs::path tampered = selftest_dir / "tampered-release.zip";
    fs::remove_all(out, ec);
    fs::remove(tampered, ec);
    if (state.selected < 0 || state.selected >= static_cast<int>(state.mods.size())) {
        std::fprintf(stderr, "self-test: archive: no mod selected\n");
        return false;
    }
    const std::string saved_status = state.status;
    const std::string saved_relink = state.bridge.relink;
    const int saved_selected = state.selected;
    const bool saved_archive_opt = state.release_archive;
    const std::string saved_archive_name = state.release_archive_name;
    const std::string saved_archive_out = state.release_archive_out;
    const bool saved_archive_force = state.release_archive_force;
    const std::string saved_verify_path = state.release_verify_path;
    const std::string mod = state.mods[state.selected];

    // Baseline: the report-only review stays read-only and carries no bundle.
    run_release_review(state);
    RA_CHECK(state.release_result.is_object() && json_string(state.release_result, "mode") == "report", "report-only review baseline failed");
    RA_CHECK(release_summary(state).find("bundle:") == std::string::npos, "report-only summary must not contain bundle info");

    // 1) `release --archive` with the default archive name into a fresh --out.
    state.release_archive = true;
    state.release_archive_name.clear();
    state.release_archive_out = out.u8string();
    state.release_archive_force = false;
    state.release_verify_path.clear();
    if (!run_release_archive(state)) {
        std::fprintf(stderr, "self-test: archive: release --archive failed: %s\n", state.release_archive_log.c_str());
        state.bridge.relink = saved_relink;
        return false;
    }
    RA_CHECK(state.release_archive_ran && state.release_archive_ok && state.release_archive_exit_code == 0, "archive action not OK");
    RA_CHECK(state.status == "release archive OK", "archive status mismatch");
    RA_CHECK(state.release_result.is_object() && json_string(state.release_result, "mode") == "pack" && json_bool(state.release_result, "ok", false),
             "pack-mode report not stored in release_result");
    const BundleSummary first = parse_bundle_summary(state.release_result);
    const json& first_archive = json_field(state.release_result, "archive");
    const std::string mod_id = json_string(json_field(state.release_result, "mod"), "id");
    const std::string mod_version = json_string(json_field(state.release_result, "mod"), "version");
    RA_CHECK(!mod_id.empty() && !mod_version.empty(), "release report missing mod id/version");
    const std::string expected_rmod = json_string(first_archive, "path").empty() ? std::string() : fs::u8path(json_string(first_archive, "path")).filename().u8string();
    const std::string expected_zip = mod_id + "-" + mod_version + "-release.zip";
    RA_CHECK(first.valid && first.name == expected_zip && first.format == "zip" && first.size > 0 && first.entries.size() == 4,
             "default bundle summary mismatch");
    RA_CHECK(fs::u8path(first.path).parent_path().lexically_normal() == out.lexically_normal(), "bundle path is not under --out");
    RA_CHECK(fs::is_regular_file(fs::u8path(first.path), ec), "default bundle file missing");
    RA_CHECK(!expected_rmod.empty() && expected_rmod.size() > 5 && expected_rmod.compare(expected_rmod.size() - 5, 5, ".rmod") == 0,
             "archive (.rmod) record missing/invalid");
    RA_CHECK(std::find(first.entries.begin(), first.entries.end(), "RELEASE.md") != first.entries.end() &&
                 std::find(first.entries.begin(), first.entries.end(), "SHA256SUMS") != first.entries.end() &&
                 std::find(first.entries.begin(), first.entries.end(), "release.json") != first.entries.end() &&
                 std::find(first.entries.begin(), first.entries.end(), expected_rmod) != first.entries.end(),
             "bundle entries do not match the produced artifacts");
    RA_CHECK(first.manifest == "SHA256SUMS" && !first.manifest_sha256.empty(), "bundle manifest metadata mismatch");
    const std::string first_archive_sha = json_string(first_archive, "sha256");
    RA_CHECK(first_archive.is_object() && !first_archive_sha.empty(), "archive record sha256 missing");
    RA_CHECK(state.release_archive_log.find(first.path) != std::string::npos && state.release_archive_log.find(first.sha256) != std::string::npos &&
                 state.release_archive_log.find("4 entries") != std::string::npos,
             "archive log line missing bundle path/sha256/entries");
    RA_CHECK(state.log.find("[release] bundle: " + first.path) != std::string::npos, "log panel missing bundle path line");
    {
        const std::string summary = release_summary(state);
        RA_CHECK(summary.find("bundle: " + expected_zip) != std::string::npos && summary.find("bundle path: " + first.path) != std::string::npos &&
                     summary.find("bundle sha256: " + first.sha256) != std::string::npos && summary.find("bundle entries: ") != std::string::npos &&
                     summary.find("manual checklist:") != std::string::npos && summary.find("ready: yes") != std::string::npos,
                 "copy summary missing bundle info");
    }

    // 2) Custom --archive-name + --force overwrite of existing outputs.
    state.release_archive_name = "selftest-custom.zip";
    state.release_archive_force = true;
    if (!run_release_archive(state)) {
        std::fprintf(stderr, "self-test: archive: custom-name --force archive failed: %s\n", state.release_archive_log.c_str());
        state.bridge.relink = saved_relink;
        return false;
    }
    const BundleSummary custom = parse_bundle_summary(state.release_result);
    RA_CHECK(custom.valid && custom.name == "selftest-custom.zip", "custom archive name mismatch");
    RA_CHECK(fs::u8path(custom.path).lexically_normal() == (out / "selftest-custom.zip").lexically_normal(), "custom bundle path mismatch");
    RA_CHECK(fs::is_regular_file(out / "selftest-custom.zip", ec), "custom bundle file missing");
    RA_CHECK(custom.entries.size() == 4 && state.release_archive_ok && state.release_archive_log.find("selftest-custom.zip") != std::string::npos,
             "custom bundle entries/log mismatch");

    // 3) CLI-fatal archive combinations (mirroring the pure guards) write nothing.
    auto out_files = [&]() {
        std::vector<std::string> names;
        for (const auto& entry : fs::directory_iterator(out, ec)) names.push_back(entry.path().filename().u8string());
        std::sort(names.begin(), names.end());
        return names;
    };
    {
        const std::vector<std::string> before = out_files();
        json bad;
        int bad_code = 0;
        std::string bad_error;
        const bool parsed = rmwb::run_rmtool_json(state.bridge, build_release_args(mod, true, true, {}, {}, false), bad, bad_code, bad_error);
        const std::string err = cli_error_summary(bad_error);
        RA_CHECK(!parsed && bad_code == 2 && err.find("--archive requires pack mode") != std::string::npos &&
                     err.find("--report-only") != std::string::npos,
                 "CLI --report-only --archive fatal mismatch");
        json bad2;
        int bad2_code = 0;
        std::string bad2_error;
        const bool parsed2 = rmwb::run_rmtool_json(state.bridge, {"release", mod, "--archive-name", "orphan.zip", "--json"}, bad2, bad2_code, bad2_error);
        RA_CHECK(!parsed2 && bad2_code == 2 && cli_error_summary(bad2_error).find("--archive-name requires --archive") != std::string::npos,
                 "CLI --archive-name without --archive fatal mismatch");
        RA_CHECK(out_files() == before, "--report-only/--archive or orphan --archive-name wrote files");
    }

    // 4) Existing outputs without --force: fatal exit 2, previous pack report kept.
    state.release_archive_name.clear();
    state.release_archive_force = false;
    RA_CHECK(!run_release_archive(state), "archive without --force should fail on existing outputs");
    RA_CHECK(state.release_archive_ran && !state.release_archive_ok && state.release_archive_exit_code == 2 &&
                 state.status == "release archive failed" && state.release_archive_error.find("output already exists") != std::string::npos &&
                 state.release_archive_error.find("--force") != std::string::npos &&
                 state.release_archive_log.find("release archive failed (rc=2)") != std::string::npos,
             "archive existing-output fatal state mismatch");
    RA_CHECK(state.release_result.is_object() && json_string(state.release_result, "mode") == "pack" && state.release_result.value("ok", false),
             "archive fatal error must keep the previous pack report");

    // 5) Read-only verify OK on the custom bundle.
    state.release_verify_path = custom.path;
    if (!run_release_verify(state)) {
        std::fprintf(stderr, "self-test: archive: verify OK failed: %s\n", state.release_verify_log.c_str());
        state.bridge.relink = saved_relink;
        return false;
    }
    RA_CHECK(state.release_verify_ran && state.release_verify_ok && state.release_verify_exit_code == 0 && state.status == "verify-archive OK" &&
                 state.release_verify_open,
             "verify OK state mismatch");
    RA_CHECK(state.release_verify_result.is_object() && json_string(state.release_verify_result, "mode") == "verify-archive",
             "verify report not stored");
    {
        const VerifyArchiveSummary vs = parse_verify_archive_report(state.release_verify_result, state.release_verify_exit_code);
        RA_CHECK(vs.valid && vs.ok && vs.bundle.name == "selftest-custom.zip" && vs.bundle.sha256 == custom.sha256 && vs.bundle.size == custom.size &&
                     vs.bundle.entries == custom.entries,
                 "verify report bundle mismatch");
        RA_CHECK(vs.has_mod && vs.mod_id == mod_id && vs.mod_version == mod_version, "verify report mod mismatch");
        RA_CHECK(vs.has_archive && vs.archive_file == expected_rmod && vs.archive_sha256 == first_archive_sha,
                 "verify report archive mismatch");
        RA_CHECK(!vs.has_index && vs.errors.empty() && vs.warnings.empty(), "verify OK report index/errors/warnings mismatch");
        RA_CHECK(state.release_verify_log.find("verify-archive OK:") == 0 && state.release_verify_log.find(custom.path) != std::string::npos,
                 "verify OK log line mismatch");
        RA_CHECK(state.log.find("[verify-archive] verify-archive OK:") != std::string::npos, "verify OK log panel mismatch");
    }

    // 6) Verify works without a Relink checkout and without a selected mod: no
    // MOD_DIR is passed, the bridge omits --relink, and nothing is written.
    {
        const std::vector<std::string> before = out_files();
        state.release_verify_open = false;
        state.bridge.relink.clear();
        state.selected = -1;
        RA_CHECK(run_release_verify(state), "verify without Relink/mod selection failed");
        const VerifyArchiveSummary vs = parse_verify_archive_report(state.release_verify_result, state.release_verify_exit_code);
        RA_CHECK(state.release_verify_ok && state.release_verify_exit_code == 0 && state.status == "verify-archive OK" && vs.valid && vs.ok,
                 "verify without Relink/mod state mismatch");
        RA_CHECK(out_files() == before, "verify wrote files into the bundle directory");
        state.bridge.relink = saved_relink;
        state.selected = saved_selected;
    }

    // 7) Tampered bundle: flip one byte inside the stored .rmod payload; verify
    // fails with exit 1, ok=false, SHA256SUMS mismatch errors and the bundle
    // record still shown; nothing is written.
    {
        auto read_bytes = [](const fs::path& p) {
            std::ifstream in(p, std::ios::binary);
            return std::string((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
        };
        const std::string zip_bytes = read_bytes(out / "selftest-custom.zip");
        const std::string rmod_bytes = read_bytes(out / expected_rmod);
        const size_t rmod_pos = rmod_bytes.empty() ? std::string::npos : zip_bytes.find(rmod_bytes);
        RA_CHECK(!zip_bytes.empty() && !rmod_bytes.empty() && rmod_pos != std::string::npos && rmod_bytes.size() > 16,
                 "could not locate stored .rmod payload in the bundle for the tamper fixture");
        std::string bad_zip = zip_bytes;
        bad_zip[rmod_pos + rmod_bytes.size() / 2] = static_cast<char>(bad_zip[rmod_pos + rmod_bytes.size() / 2] ^ 0x5a);
        {
            std::ofstream sink(tampered, std::ios::binary | std::ios::trunc);
            sink.write(bad_zip.data(), static_cast<std::streamsize>(bad_zip.size()));
        }
        RA_CHECK(fs::is_regular_file(tampered, ec), "tampered fixture not written");
        state.release_verify_path = tampered.u8string();
        RA_CHECK(!run_release_verify(state), "tampered bundle should fail verification");
        RA_CHECK(state.release_verify_ran && !state.release_verify_ok && state.release_verify_exit_code == 1 &&
                     state.status == "verify-archive failed",
                 "tampered verify state mismatch");
        RA_CHECK(state.release_verify_result.is_object() && !json_bool(state.release_verify_result, "ok", true), "tampered verify report must be ok=false");
        const VerifyArchiveSummary bad_vs = parse_verify_archive_report(state.release_verify_result, state.release_verify_exit_code);
        RA_CHECK(bad_vs.valid && !bad_vs.ok && bad_vs.exit_code == 1 && bad_vs.bundle.valid && !bad_vs.errors.empty() &&
                     bad_vs.bundle.sha256 != custom.sha256,
                 "tampered verify report parse mismatch");
        // Flipping a stored payload byte makes the ZIP CRC fail first (the CLI
        // checks entry CRCs before SHA256SUMS); a self-consistent rewrite would
        // report the SHA256SUMS mismatch instead.  Both are accepted here.
        RA_CHECK(bad_vs.errors.front().find("Bad CRC-32") != std::string::npos || bad_vs.errors.front().find("sha256 mismatch") != std::string::npos,
                 "tampered verify errors missing CRC/sha256 mismatch");
        RA_CHECK(state.release_verify_log.find("verify-archive FAILED") != std::string::npos && state.release_verify_log.find("rc=1") != std::string::npos,
                 "tampered verify log line mismatch");
        RA_CHECK(state.log.find("[verify-archive] error:") != std::string::npos, "tampered verify errors missing from the log");
    }

    // 8) Missing archive: fatal exit 2, no JSON, error line only, nothing written.
    state.release_verify_path = (selftest_dir / "missing-release.zip").u8string();
    RA_CHECK(!run_release_verify(state), "missing archive should fail verification");
    RA_CHECK(state.release_verify_exit_code == 2 && !state.release_verify_result.is_object() &&
                 state.release_verify_error.find("archive not found") != std::string::npos && state.status == "verify-archive failed",
             "verify missing-file fatal state mismatch");
    RA_CHECK(state.release_verify_log.find("verify-archive failed (rc=2)") != std::string::npos &&
                 state.release_verify_log.find("archive not found") != std::string::npos,
             "verify missing-file log line mismatch");

    // 9) Workspace rescan (switch) clears transient archive/verify/review results
    // while keeping the editable option fields (checked flag, names, --out, path).
    state.release_archive = true;
    state.release_archive_name = "keep-option.zip";
    state.release_archive_out = out.u8string();
    state.release_archive_force = false;
    state.release_verify_path = custom.path;
    state.release_verify_open = false;
    scan_mods(state);
    RA_CHECK(!state.release_archive_ran && !state.release_archive_ok && state.release_archive_error.empty() &&
                 state.release_archive_log.empty() && state.release_archive_exit_code == -1,
             "workspace switch did not clear archive result state");
    RA_CHECK(!state.release_verify_ran && !state.release_verify_ok && !state.release_verify_result.is_object() &&
                 state.release_verify_error.empty() && state.release_verify_log.empty() && state.release_verify_exit_code == -1 &&
                 !state.release_verify_open,
             "workspace switch did not clear verify result state");
    RA_CHECK(!state.release_ran && !state.release_result.is_object() && state.release_mod.empty() && state.release_exit_code == -1,
             "workspace switch did not clear release review state");
    RA_CHECK(state.release_archive && state.release_archive_name == "keep-option.zip" && state.release_archive_out == out.u8string() &&
                 state.release_verify_path == custom.path,
             "workspace switch dropped editable archive/verify options");

    // Cleanup fixtures + restore the examples state for the remaining self-test
    // and the final token line.
    fs::remove_all(out, ec);
    fs::remove(tampered, ec);
    state.release_archive = saved_archive_opt;
    state.release_archive_name = saved_archive_name;
    state.release_archive_out = saved_archive_out;
    state.release_archive_force = saved_archive_force;
    state.release_verify_path = saved_verify_path;
    state.bridge.relink = saved_relink;
    state.selected = saved_selected;
    if (state.selected < 0 || state.selected >= static_cast<int>(state.mods.size())) state.selected = state.mods.empty() ? -1 : 0;
    load_manifest(state);
    state.status = saved_status;
#undef RA_CHECK
    return true;
}

// Pure helpers for the Release tab's archive index/signing options
// (`--with-index`, `--key`, `--pub`): option validation, argv composition,
// index-record parsing and summary/log/Copy-summary lines.  No CLI or UI
// state is touched here.
bool self_test_release_archive_sign_pure() {
#define RS_PURE(cond, msg)                                                                 \
    do {                                                                                   \
        if (!(cond)) {                                                                     \
            std::fprintf(stderr, "self-test: archive_sign: %s\n", msg);                    \
            return false;                                                                  \
        }                                                                                  \
    } while (0)
    using Args = std::vector<std::string>;
    const std::string K = "/keys/ed25519.key";
    const std::string P = "/keys/ed25519.pub";
    // Option validation mirrors the CLI fatal/warning contract.
    {
        const ReleaseSignCheck ok = release_sign_options_check(false, true, true, "", K, P);
        RS_PURE(ok.error.empty() && ok.warning.empty(), "archive+index+key+pub must be allowed");
        const ReleaseSignCheck unverified = release_sign_options_check(false, true, true, "", K, "");
        RS_PURE(unverified.error.empty() && unverified.warning.find("not independently verified") != std::string::npos,
                "key without pub must warn about unverified signature");
        const ReleaseSignCheck pub_only = release_sign_options_check(false, true, true, "", "", P);
        RS_PURE(pub_only.error.find("--pub requires --key") != std::string::npos && pub_only.warning.empty(),
                "pub without key must be rejected like the CLI");
        const ReleaseSignCheck index_report = release_sign_options_check(true, false, true, "", "", "");
        RS_PURE(index_report.error.find("--with-index requires pack mode") != std::string::npos &&
                    index_report.error.find("--report-only") != std::string::npos,
                "report-only + with-index must be rejected");
        const ReleaseSignCheck report_key = release_sign_options_check(true, false, false, "", K, "");
        RS_PURE(report_key.error.empty() && report_key.warning.empty(), "report-only review must ignore signing options");
        const ReleaseSignCheck orphan = release_sign_options_check(false, false, false, "demo.zip", "", "");
        RS_PURE(orphan.error.find("--archive-name requires --archive") != std::string::npos, "orphan archive name must be rejected");
        const ReleaseSignCheck archive_report = release_sign_options_check(true, true, false, "", "", "");
        RS_PURE(archive_report.error.find("--archive requires pack mode") != std::string::npos, "report-only + archive must be rejected");
        const ReleaseSignCheck unsigned_index = release_sign_options_check(false, true, true, "", "", "");
        RS_PURE(unsigned_index.error.empty() && unsigned_index.warning.empty(), "unsigned --with-index must be allowed");
        const ReleaseSignCheck pub_only_report = release_sign_options_check(true, false, false, "", "", P);
        RS_PURE(pub_only_report.error.find("--pub requires --key") != std::string::npos, "pub without key is fatal even with report-only");
    }
    // Argv composition: existing report-only / plain archive argv unchanged; new
    // flags appended in a stable order (--with-index, --key, --pub) before
    // --force/--json; empty values omitted.
    RS_PURE(build_release_args("hello-f1", true, false, {}, {}, false) == Args({"release", "hello-f1", "--report-only", "--json"}),
            "report-only argv changed");
    RS_PURE(build_release_args("hello-f1", false, true, {}, {}, false) == Args({"release", "hello-f1", "--archive", "--json"}),
            "plain archive argv changed");
    RS_PURE(build_release_args("hello-f1", false, true, "", "", false, true, K, P) ==
                Args({"release", "hello-f1", "--archive", "--with-index", "--key", K, "--pub", P, "--json"}),
            "signed archive+index argv mismatch");
    RS_PURE(build_release_args("hello-f1", false, true, " demo.zip ", "dist", true, true, " " + K + " ", P) ==
                Args({"release", "hello-f1", "--archive", "--with-index", "--archive-name", "demo.zip", "--out", "dist", "--key", K, "--pub", P, "--force",
                      "--json"}),
            "full signed archive argv mismatch");
    RS_PURE(build_release_args("hello-f1", false, true, "", "", false, true, "", "") ==
                Args({"release", "hello-f1", "--archive", "--with-index", "--json"}),
            "unsigned archive+index argv mismatch");
    RS_PURE(build_release_args("hello-f1", false, true, "", "", false, false, K, "") ==
                Args({"release", "hello-f1", "--archive", "--key", K, "--json"}),
            "key-only archive argv mismatch");
    RS_PURE(build_release_args("hello-f1", false, true, "", "", false, true, "", P) ==
                Args({"release", "hello-f1", "--archive", "--with-index", "--pub", P, "--json"}),
            "pub-only argv composition mismatch");
    {
        const Args report_args = build_release_args("hello-f1", true, false, {}, {}, false, false, K, P);
        RS_PURE(std::find(report_args.begin(), report_args.end(), "--report-only") != report_args.end() &&
                    std::find(report_args.begin(), report_args.end(), "--with-index") == report_args.end() &&
                    std::find(report_args.begin(), report_args.end(), "--archive") == report_args.end(),
                "report-only helper must not contain pack/index flags");
    }
    // Index record parsing: signed+verified (same key verified through the
    // archive), signed unverified (key without pub), unsigned, requested-but-
    // null, failed returncode and absent (report-only / plain --archive).
    const json signed_report = json::parse(R"JSON({
      "ok": true, "mode": "pack",
      "archive": {"path": "/out/demo-1.0.0.rmod", "sha256": "rmodsha", "size": 100, "signed": true, "verified": true},
      "index": {"path": "/out/index.json", "count": 1,
                "entries": [{"id": "demo", "file": "demo-1.0.0.rmod", "sha256": "rmodsha", "signed": true}],
                "returncode": 0, "stdout": "", "stderr": "",
                "signature": {"path": "/out/index.json.sig", "alg": "ed25519", "signed": true}},
      "bundle": {"path": "/out/demo-1.0.0-release.zip", "name": "demo-1.0.0-release.zip", "format": "zip", "sha256": "zipsha", "size": 1234,
                 "entries": ["RELEASE.md", "SHA256SUMS", "demo-1.0.0.rmod", "index.json", "index.json.sig", "release.json"],
                 "manifest": "SHA256SUMS", "manifest_sha256": "mansha"}
    })JSON");
    {
        const ReleaseIndexSummary idx = parse_release_index_summary(signed_report);
        RS_PURE(idx.requested && idx.present && idx.is_signed && idx.verified, "signed index parse flags mismatch");
        RS_PURE(idx.path == "/out/index.json" && idx.file == "index.json" && idx.count == 1 && idx.returncode == 0, "signed index path/count mismatch");
        RS_PURE(idx.alg == "ed25519" && idx.signature_path == "/out/index.json.sig" && idx.signature_file == "index.json.sig",
                "signed index signature parse mismatch");
        RS_PURE(idx.entry_files.size() == 1 && idx.entry_files.front() == "demo-1.0.0.rmod", "signed index entries mismatch");
        RS_PURE(index_summary_line(idx) == "index.json (1 mods, signed=true, ed25519, verified=true, signature=index.json.sig)",
                "signed index summary line mismatch");
        RS_PURE(release_index_log_line(idx) == "index: /out/index.json (1 mods, signed=true, ed25519, verified=true, signature=index.json.sig)",
                "signed index log line mismatch");
        const BundleSummary bundle = parse_bundle_summary(signed_report);
        const std::string ok_line = release_archive_ok_log_line(bundle, idx);
        RS_PURE(ok_line.find("release archive OK: /out/demo-1.0.0-release.zip") != std::string::npos && ok_line.find("6 entries") != std::string::npos &&
                    ok_line.find("index: index.json (1 mods, signed=true, ed25519, verified=true, signature=index.json.sig)") != std::string::npos,
                "archive OK line with index mismatch");
        const std::string plain_ok = release_archive_ok_log_line(bundle);
        RS_PURE(plain_ok.find("index:") == std::string::npos && plain_ok.find("6 entries") != std::string::npos,
                "bundle-only archive OK line must not mention index");
    }
    {
        // Key without pub: signed but not independently verified; the CLI
        // warning is what the card/log surface.
        json report = signed_report;
        report["archive"]["verified"] = false;
        report["warnings"] = json::array({"signature not independently verified: the archive is signed with --key but no --pub was given"});
        const ReleaseIndexSummary idx = parse_release_index_summary(report);
        RS_PURE(idx.requested && idx.present && idx.is_signed && !idx.verified, "unverified index flags mismatch");
        const std::string line = index_summary_line(idx);
        RS_PURE(line == "index.json (1 mods, signed=true, ed25519, verified=false, signature=index.json.sig)",
                "unverified index summary must keep signed=true/ed25519 with verified=false");
    }
    {
        // Unsigned --with-index: signature null; bundle has index.json only.
        json report = signed_report;
        report["archive"]["signed"] = false;
        report["archive"]["verified"] = false;
        report["index"]["signature"] = nullptr;
        report["bundle"]["entries"] = json::array({"RELEASE.md", "SHA256SUMS", "demo-1.0.0.rmod", "index.json", "release.json"});
        const ReleaseIndexSummary idx = parse_release_index_summary(report);
        RS_PURE(idx.requested && idx.present && !idx.is_signed && !idx.verified && idx.signature_file.empty(), "unsigned index flags mismatch");
        const std::string line = index_summary_line(idx);
        RS_PURE(line == "index.json (1 mods, signed=false, verified=false)", "unsigned index summary mismatch");
    }
    {
        // Requested but index=null (pack/verify failure): requested != present.
        json report = signed_report;
        report["index"] = nullptr;
        report["bundle"] = nullptr;
        report["archive"] = nullptr;
        const ReleaseIndexSummary idx = parse_release_index_summary(report);
        RS_PURE(idx.requested && !idx.present && !idx.is_signed && !idx.verified, "null index parse mismatch");
        RS_PURE(index_summary_line(idx) == "not generated" && release_index_log_line(idx) == "index: not generated",
                "null index summary/log mismatch");
    }
    {
        // Requested index record with a non-zero upstream returncode/count 0.
        json report = signed_report;
        report["archive"] = nullptr;
        report["index"]["signature"] = nullptr;
        report["index"]["returncode"] = 1;
        report["index"]["count"] = 0;
        report["index"]["entries"] = json::array();
        const ReleaseIndexSummary idx = parse_release_index_summary(report);
        RS_PURE(idx.present && idx.returncode == 1 && idx.count == 0 && !idx.is_signed && !idx.verified, "failed index record parse mismatch");
        RS_PURE(index_summary_line(idx) == "index.json (0 mods, signed=false, verified=false, returncode=1)",
                "failed index summary must include returncode");
    }
    {
        RS_PURE(!parse_release_index_summary(json::parse(R"({"mode":"report"})")).requested, "report report must not request index");
        RS_PURE(!parse_release_index_summary(json::parse(R"({"mode":"pack","bundle":{}})")).requested, "plain pack report must not request index");
        RS_PURE(index_summary_line(ReleaseIndexSummary{}).empty() && release_index_log_line(ReleaseIndexSummary{}).empty(),
                "absent index helpers must be empty");
    }
    // Verify report index summary (signed index is format-only, never
    // authenticated; unsigned index; bundle without index).
    {
        const json verify_signed = json::parse(R"JSON({
          "ok": true, "mode": "verify-archive",
          "bundle": {"path": "/out/demo-release.zip", "name": "demo-release.zip", "format": "zip", "sha256": "zipsha", "size": 1234,
                     "entries": ["RELEASE.md", "SHA256SUMS", "demo-1.0.0.rmod", "index.json", "index.json.sig", "release.json"],
                     "manifest": "SHA256SUMS", "manifest_sha256": "mansha"},
          "mod": {"id": "demo", "version": "1.0.0"},
          "archive": {"file": "demo-1.0.0.rmod", "sha256": "rmodsha", "size": 100, "signed": true, "verified": true},
          "index": {"file": "index.json", "count": 1, "signed": true, "signature": "index.json.sig"},
          "errors": [],
          "warnings": ["archive is signed (ed25519); --verify-archive checks the manifest only, not the signature",
                       "index signature (index.json.sig) is checked for format only; verify it with `rmtool install ...`"]
        })JSON");
        const VerifyArchiveSummary vs = parse_verify_archive_report(verify_signed, 0);
        RS_PURE(vs.valid && vs.ok && vs.has_index && vs.index_count == 1 && vs.index_signed, "verify signed-index parse mismatch");
        RS_PURE(vs.index_file == "index.json" && vs.index_alg == "ed25519" && vs.index_signature_file == "index.json.sig",
                "verify signed-index fields mismatch");
        RS_PURE(vs.bundle.entries.size() == 6 && vs.warnings.size() == 2, "verify signed-index bundle/warnings mismatch");
        RS_PURE(verify_index_summary_line(vs) == "index.json (1 mods, signed=true, ed25519, signature=index.json.sig, format-only)",
                "verify signed-index summary line mismatch");
        const std::string log = verify_archive_log_line("/fallback.zip", vs, "");
        RS_PURE(log.find("verify-archive OK: /out/demo-release.zip") != std::string::npos && log.find("6 entries") != std::string::npos,
                "verify signed-index log line mismatch");
    }
    {
        const VerifyArchiveSummary none = parse_verify_archive_report(
            json::parse(R"({"ok":true,"mode":"verify-archive","bundle":{"path":"p","sha256":"s","size":1,"entries":["a"]},"index":null,"errors":[],"warnings":[]})"), 0);
        RS_PURE(none.valid && !none.has_index && verify_index_summary_line(none) == "none", "verify no-index summary mismatch");
        const VerifyArchiveSummary unsigned_index = parse_verify_archive_report(
            json::parse(R"({"ok":true,"mode":"verify-archive","bundle":{"path":"p","sha256":"s","size":1,"entries":["a","index.json"]},"index":{"file":"index.json","count":2,"signed":false},"errors":[],"warnings":[]})"), 0);
        RS_PURE(unsigned_index.valid && unsigned_index.has_index && unsigned_index.index_count == 2 && !unsigned_index.index_signed &&
                    verify_index_summary_line(unsigned_index) == "index.json (2 mods, signed=false)",
                "verify unsigned-index summary mismatch");
        const VerifyArchiveSummary inferred = parse_verify_archive_report(
            json::parse(R"({"ok":true,"mode":"verify-archive","bundle":{"path":"p","sha256":"s","size":1,"entries":["a"]},"index":{"file":"index.json","count":1,"signed":true,"signature":"index.json.sig"},"errors":[],"warnings":[]})"), 0);
        RS_PURE(inferred.index_signed && inferred.index_alg == "ed25519" && inferred.index_signature_file == "index.json.sig",
                "verify report without explicit alg must infer ed25519");
    }
#undef RS_PURE
    return true;
}

// Real CLI flow for archive + index + Ed25519 signing under
// `.work/workbench-selftest/` (all fixtures/keys cleaned up; no /tmp, no writes
// outside it).  Signed cases need Python `cryptography`; when `rmtool pack
// keygen` reports it unavailable, the unsigned `--with-index` flow still runs
// and the signed assertions are skipped with an explicit note.  Covers:
//   * unsigned `--with-index` archive: index.json in the bundle, no
//     index.json.sig, signed=false/verified=false;
//   * CLI/UI fatal contract: `--pub` without `--key` (UI refuses before
//     spawning; real CLI exits 2) and `--report-only --with-index` (exit 2),
//     missing private key (exit 2), no outputs written;
//   * signed `--with-index --key --pub`: bundle 6 entries incl. index.json +
//     index.json.sig, archive signed=true/verified=true, index
//     signed=true/ed25519/verified=true/signature=index.json.sig, log/summary
//     lines, verify-archive OK (signed archive + signed index warnings are
//     format-only; verify never authenticates the signature);
//   * `--key` without `--pub`: exit 0, signed=true/verified=false, CLI warning
//     "signature not independently verified..." in report/card/log;
//   * private key material never appears in logs/inline/Copy summary (paths
//     only, like --sign-key);
//   * workspace rescan clears transient archive/index/verify results while
//     keeping the editable index/signing options.
bool self_test_release_archive_sign(AppState& state, const fs::path& selftest_dir) {
    if (!self_test_release_archive_sign_pure()) return false;
#define RS_CHECK(cond, msg)                                                            \
    do {                                                                               \
        if (!(cond)) {                                                                 \
            std::fprintf(stderr, "self-test: archive_sign: %s\n", msg);                \
            return false;                                                              \
        }                                                                              \
    } while (0)
    std::error_code ec;
    const fs::path key_dir = selftest_dir / "release-sign-keys";
    const fs::path signed_out = selftest_dir / "release-sign-out";
    const fs::path nopub_out = selftest_dir / "release-sign-nopub-out";
    const fs::path unsigned_out = selftest_dir / "release-sign-unsigned-out";
    const fs::path invalid_out = selftest_dir / "release-sign-invalid-out";
    for (const fs::path& dir : {key_dir, signed_out, nopub_out, unsigned_out, invalid_out}) fs::remove_all(dir, ec);
    if (state.selected < 0 || state.selected >= static_cast<int>(state.mods.size())) {
        std::fprintf(stderr, "self-test: archive_sign: no mod selected\n");
        return false;
    }
    const std::string saved_status = state.status;
    const std::string saved_relink = state.bridge.relink;
    const int saved_selected = state.selected;
    const bool saved_archive_opt = state.release_archive;
    const std::string saved_archive_name = state.release_archive_name;
    const std::string saved_archive_out = state.release_archive_out;
    const bool saved_archive_force = state.release_archive_force;
    const bool saved_with_index = state.release_archive_with_index;
    const std::string saved_key = state.release_archive_key;
    const std::string saved_pub = state.release_archive_pub;
    const std::string saved_verify_path = state.release_verify_path;
    const std::string mod = state.mods[state.selected];

    // Throwaway Ed25519 keypair via upstream `pack keygen` (same format as
    // `rmtool pack keygen`; needs Python cryptography).  The keygen command is
    // run with an explicit --relink because run_rmtool() does not prepend it.
    bool signed_available = false;
    {
        std::string output;
        int code = 0;
        std::string error;
        const std::vector<std::string> keygen_args = {"pack", "keygen", "--out", key_dir.u8string(), "--relink", state.bridge.relink};
        const bool ran = rmwb::run_rmtool(state.bridge, keygen_args, output, code, error);
        const bool files_ok = fs::is_regular_file(key_dir / "ed25519.key", ec) && fs::is_regular_file(key_dir / "ed25519.pub", ec);
        if (ran && code == 0 && files_ok) {
            signed_available = true;
        } else if (ran && code != 0 && output.find("cryptography") != std::string::npos) {
            std::fprintf(stderr,
                         "self-test: archive_sign: Python 'cryptography' unavailable; skipping signed archive/index checks and testing unsigned --with-index only\n");
        } else {
            std::fprintf(stderr, "self-test: archive_sign: rmtool pack keygen failed (rc=%d): %s\n", code,
                         output.empty() ? error.c_str() : output.c_str());
            return false;
        }
    }
    const fs::path key_path = key_dir / "ed25519.key";
    const fs::path pub_path = key_dir / "ed25519.pub";
    std::string private_pem;
    std::string private_body;
    if (signed_available) {
        std::ifstream in(key_path, std::ios::binary);
        private_pem.assign((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
        std::istringstream lines(private_pem);
        std::string line;
        while (std::getline(lines, line)) {
            const std::string trimmed = trim_copy(line);
            if (!trimmed.empty() && trimmed.find("-----") == std::string::npos) {
                private_body = trimmed;
                break;
            }
        }
        RS_CHECK(private_pem.find("PRIVATE KEY") != std::string::npos && private_body.size() >= 32, "throwaway private key PEM not readable");
    }
    auto leaks_key = [&](const std::string& text) {
        return text.find("PRIVATE KEY") != std::string::npos || (!private_body.empty() && text.find(private_body) != std::string::npos);
    };

    // 1) Unsigned `--with-index`: index.json is generated without a signature;
    // the bundle carries index.json but not index.json.sig (5 entries).
    state.release_archive = true;
    state.release_archive_name = "selftest-unsigned.zip";
    state.release_archive_out = unsigned_out.u8string();
    state.release_archive_force = false;
    state.release_archive_with_index = true;
    state.release_archive_key.clear();
    state.release_archive_pub.clear();
    state.release_verify_path.clear();
    state.release_verify_open = false;
    if (!run_release_archive(state)) {
        std::fprintf(stderr, "self-test: archive_sign: unsigned --with-index archive failed: %s\n", state.release_archive_log.c_str());
        return false;
    }
    RS_CHECK(state.release_archive_ran && state.release_archive_ok && state.release_archive_exit_code == 0 && state.status == "release archive OK",
             "unsigned index archive state mismatch");
    {
        const BundleSummary bundle = parse_bundle_summary(state.release_result);
        const ReleaseIndexSummary index = parse_release_index_summary(state.release_result);
        const json& archive = json_field(state.release_result, "archive");
        RS_CHECK(bundle.valid && bundle.name == "selftest-unsigned.zip" && bundle.entries.size() == 5, "unsigned index bundle summary mismatch");
        RS_CHECK(std::find(bundle.entries.begin(), bundle.entries.end(), "index.json") != bundle.entries.end() &&
                     std::find(bundle.entries.begin(), bundle.entries.end(), "index.json.sig") == bundle.entries.end(),
                 "unsigned index bundle entries mismatch");
        RS_CHECK(index.requested && index.present && !index.is_signed && !index.verified && index.count == 1 && index.returncode == 0 &&
                     index.entry_files.size() == 1 && index.signature_file.empty(),
                 "unsigned index parse mismatch");
        RS_CHECK(json_bool(archive, "signed", true) == false && json_bool(archive, "verified", true) == false, "unsigned archive flags mismatch");
        RS_CHECK(fs::is_regular_file(unsigned_out / "index.json", ec) && !fs::exists(unsigned_out / "index.json.sig", ec),
                 "unsigned index files mismatch");
        RS_CHECK(state.release_archive_log.find("5 entries") != std::string::npos &&
                     state.release_archive_log.find("index: index.json (1 mods, signed=false, verified=false)") != std::string::npos,
                 "unsigned index inline line mismatch");
        RS_CHECK(state.log.find("[release] index: " + (unsigned_out / "index.json").u8string()) != std::string::npos &&
                     state.log.find("(1 mods, signed=false, verified=false)") != std::string::npos,
                 "unsigned index log mismatch");
        const std::string summary = release_summary(state);
        RS_CHECK(summary.find("index: index.json (1 mods, signed=false, verified=false)") != std::string::npos &&
                     summary.find("index path: " + (unsigned_out / "index.json").u8string()) != std::string::npos &&
                     summary.find("index signature:") == std::string::npos,
                 "unsigned index copy-summary mismatch");
        bool unverified_warning = false;
        for (const auto& item : json_field(state.release_result, "warnings")) {
            if (item.is_string() && item.get<std::string>().find("not independently verified") != std::string::npos) unverified_warning = true;
        }
        RS_CHECK(!unverified_warning, "unsigned index must not carry an unverified-signature warning");
    }

    // 2) Fatal signing/index combinations: UI refuses `--pub` without `--key`
    // before spawning (previous pack report kept, nothing written); the real
    // CLI exits 2 for `--pub` without `--key`, `--report-only --with-index` and
    // a missing private key, also writing nothing.
    {
        const fs::path dummy_pub = key_dir / "ed25519.pub";  // need not exist: --pub-without-key is rejected first
        const fs::path missing_key = selftest_dir / "release-sign-missing.key";
        fs::remove_all(invalid_out, ec);
        state.release_archive_out = invalid_out.u8string();
        state.release_archive_name.clear();
        state.release_archive_force = false;
        state.release_archive_with_index = true;
        state.release_archive_key.clear();
        state.release_archive_pub = dummy_pub.u8string();
        const std::string log_before = state.log;
        const bool ui_ok = run_release_archive(state);
        RS_CHECK(!ui_ok && state.release_archive_ran && !state.release_archive_ok && state.release_archive_exit_code == -1 &&
                     state.release_archive_error.find("--pub requires --key") != std::string::npos &&
                     state.release_archive_log.find("release archive failed: --pub requires --key") != std::string::npos &&
                     state.status == "release archive failed",
                 "pub-only UI validation mismatch");
        RS_CHECK(!fs::exists(invalid_out, ec), "pub-only UI validation must not create outputs");
        RS_CHECK(state.log != log_before && state.log.find("[release] release archive failed: --pub requires --key") != std::string::npos,
                 "pub-only UI validation log mismatch");
        RS_CHECK(state.release_result.is_object() && json_string(state.release_result, "mode") == "pack",
                 "pub-only UI validation must keep the previous pack report");
        json bad;
        int bad_code = 0;
        std::string bad_error;
        const bool parsed = rmwb::run_rmtool_json(
            state.bridge, build_release_args(mod, false, true, "", invalid_out.u8string(), false, true, "", dummy_pub.u8string()), bad, bad_code, bad_error);
        RS_CHECK(!parsed && bad_code == 2 && cli_error_summary(bad_error).find("--pub requires --key") != std::string::npos,
                 "CLI --pub without --key fatal mismatch");
        json bad2;
        int bad2_code = 0;
        std::string bad2_error;
        const bool parsed2 = rmwb::run_rmtool_json(state.bridge, build_release_args(mod, true, false, "", "", false, true), bad2, bad2_code, bad2_error);
        RS_CHECK(!parsed2 && bad2_code == 2 && cli_error_summary(bad2_error).find("--with-index requires pack mode") != std::string::npos &&
                     cli_error_summary(bad2_error).find("--report-only") != std::string::npos,
                 "CLI --report-only --with-index fatal mismatch");
        json bad3;
        int bad3_code = 0;
        std::string bad3_error;
        const bool parsed3 = rmwb::run_rmtool_json(
            state.bridge, build_release_args(mod, false, true, "", invalid_out.u8string(), false, true, missing_key.u8string(), dummy_pub.u8string()),
            bad3, bad3_code, bad3_error);
        RS_CHECK(!parsed3 && bad3_code == 2 && cli_error_summary(bad3_error).find("private key not found") != std::string::npos,
                 "CLI missing private key fatal mismatch");
        RS_CHECK(!fs::exists(invalid_out, ec), "CLI fatal index/signing combinations wrote outputs");
    }

    // 3) Signed `--with-index --key --pub`, key-without-pub warning, and
    // read-only verify-archive on the signed-index bundle (only when a
    // throwaway keypair could be generated, i.e. cryptography is available).
    if (signed_available) {
        state.release_archive = true;
        state.release_archive_name = "selftest-signed.zip";
        state.release_archive_out = signed_out.u8string();
        state.release_archive_force = false;
        state.release_archive_with_index = true;
        state.release_archive_key = key_path.u8string();
        state.release_archive_pub = pub_path.u8string();
        state.release_verify_path.clear();
        state.release_verify_open = false;
        if (!run_release_archive(state)) {
            std::fprintf(stderr, "self-test: archive_sign: signed archive failed: %s\n", state.release_archive_log.c_str());
            return false;
        }
        RS_CHECK(state.release_archive_ran && state.release_archive_ok && state.release_archive_exit_code == 0 && state.status == "release archive OK",
                 "signed archive state mismatch");
        const BundleSummary bundle = parse_bundle_summary(state.release_result);
        const ReleaseIndexSummary index = parse_release_index_summary(state.release_result);
        const json& archive = json_field(state.release_result, "archive");
        const std::string mod_id = json_string(json_field(state.release_result, "mod"), "id");
        const std::string mod_version = json_string(json_field(state.release_result, "mod"), "version");
        const std::string expected_rmod = mod_id + "-" + mod_version + ".rmod";
        RS_CHECK(bundle.valid && bundle.name == "selftest-signed.zip" && bundle.entries.size() == 6, "signed bundle summary mismatch");
        RS_CHECK(std::find(bundle.entries.begin(), bundle.entries.end(), "index.json") != bundle.entries.end() &&
                     std::find(bundle.entries.begin(), bundle.entries.end(), "index.json.sig") != bundle.entries.end() &&
                     std::find(bundle.entries.begin(), bundle.entries.end(), "RELEASE.md") != bundle.entries.end() &&
                     std::find(bundle.entries.begin(), bundle.entries.end(), "SHA256SUMS") != bundle.entries.end() &&
                     std::find(bundle.entries.begin(), bundle.entries.end(), "release.json") != bundle.entries.end() &&
                     std::find(bundle.entries.begin(), bundle.entries.end(), expected_rmod) != bundle.entries.end(),
                 "signed bundle entries must include index.json/index.json.sig and the release artifacts");
        RS_CHECK(index.requested && index.present && index.is_signed && index.verified && index.count == 1 && index.returncode == 0 &&
                     index.alg == "ed25519" && index.signature_file == "index.json.sig" && index.signature_path == (signed_out / "index.json.sig").u8string() &&
                     index.entry_files.size() == 1 && index.entry_files.front() == expected_rmod,
                 "signed index parse mismatch");
        RS_CHECK(json_bool(archive, "signed", false) && json_bool(archive, "verified", false), "signed archive flags mismatch");
        RS_CHECK(fs::is_regular_file(signed_out / "index.json", ec) && fs::is_regular_file(signed_out / "index.json.sig", ec),
                 "signed index files missing");
        RS_CHECK(state.release_archive_log.find("6 entries") != std::string::npos &&
                     state.release_archive_log.find("index: index.json (1 mods, signed=true, ed25519, verified=true, signature=index.json.sig)") !=
                         std::string::npos,
                 "signed inline line mismatch");
        RS_CHECK(state.log.find("[release] index: " + (signed_out / "index.json").u8string() + " (1 mods, signed=true, ed25519, verified=true, signature=index.json.sig)") !=
                     std::string::npos,
                 "signed index log line mismatch");
        // Windows paths contain backslashes and quote_port_arg wraps them in
        // single quotes; compare against the same formatter used for the echo.
        const std::string key_flag = format_command_line({"--key", key_path.u8string()});
        const std::string pub_flag = format_command_line({"--pub", pub_path.u8string()});
        RS_CHECK(state.log.find("[release] command: release ") != std::string::npos && state.log.find("--with-index") != std::string::npos &&
                     state.log.find(key_flag) != std::string::npos && state.log.find(pub_flag) != std::string::npos,
                 "signed command echo mismatch");
        {
            const std::string summary = release_summary(state);
            RS_CHECK(summary.find("index: index.json (1 mods, signed=true, ed25519, verified=true, signature=index.json.sig)") != std::string::npos &&
                         summary.find("index path: " + (signed_out / "index.json").u8string()) != std::string::npos &&
                         summary.find("index signature: " + (signed_out / "index.json.sig").u8string() +
                                      " (ed25519, signed=true, verified=true)") != std::string::npos &&
                         summary.find("bundle entries: ") != std::string::npos && summary.find("index.json, index.json.sig") != std::string::npos,
                     "signed copy-summary index/signature mismatch");
        }
        RS_CHECK(!leaks_key(state.log) && !leaks_key(state.release_archive_log) && !leaks_key(release_summary(state)),
                 "private key material leaked into log/inline/Copy summary");
        RS_CHECK(state.log.find(key_path.u8string()) != std::string::npos, "key path should be visible only as the --key argument");

        // Read-only verify-archive on the signed-index bundle: OK, 6 entries,
        // index info shown; warnings state that archive + index signatures are
        // checked for format only (never authenticated).
        state.release_verify_path = bundle.path;
        state.release_verify_open = false;
        if (!run_release_verify(state)) {
            std::fprintf(stderr, "self-test: archive_sign: verify signed-index bundle failed: %s\n", state.release_verify_log.c_str());
            return false;
        }
        RS_CHECK(state.release_verify_ran && state.release_verify_ok && state.release_verify_exit_code == 0 && state.status == "verify-archive OK",
                 "verify signed-index state mismatch");
        {
            const VerifyArchiveSummary vs = parse_verify_archive_report(state.release_verify_result, state.release_verify_exit_code);
            RS_CHECK(vs.valid && vs.ok && vs.bundle.name == "selftest-signed.zip" && vs.bundle.sha256 == bundle.sha256 && vs.bundle.size == bundle.size &&
                         vs.bundle.entries == bundle.entries,
                     "verify signed-index bundle mismatch");
            RS_CHECK(vs.has_index && vs.index_count == 1 && vs.index_signed && vs.index_file == "index.json" && vs.index_alg == "ed25519" &&
                         vs.index_signature_file == "index.json.sig",
                     "verify signed-index index parse mismatch");
            RS_CHECK(vs.has_archive && vs.archive_file == expected_rmod && vs.archive_signed && vs.archive_verified, "verify signed-index archive parse mismatch");
            RS_CHECK(vs.errors.empty() && vs.warnings.size() == 2, "verify signed-index errors/warnings mismatch");
            bool archive_fmt = false;
            bool index_fmt = false;
            for (const std::string& warning : vs.warnings) {
                if (warning.find("archive is signed (ed25519)") != std::string::npos && warning.find("checks the manifest only") != std::string::npos) archive_fmt = true;
                if (warning.find("index signature") != std::string::npos && warning.find("format only") != std::string::npos) index_fmt = true;
            }
            RS_CHECK(archive_fmt && index_fmt, "verify signed-index warnings must state archive/index signatures are format-only");
            RS_CHECK(verify_index_summary_line(vs) == "index.json (1 mods, signed=true, ed25519, signature=index.json.sig, format-only)",
                     "verify signed-index summary line mismatch");
            RS_CHECK(state.release_verify_log.find("verify-archive OK:") == 0 && state.release_verify_log.find(bundle.path) != std::string::npos &&
                         state.release_verify_log.find("6 entries") != std::string::npos,
                     "verify signed-index log line mismatch");
            RS_CHECK(state.log.find("[verify-archive] verify-archive OK:") != std::string::npos, "verify signed-index log panel mismatch");
        }

        // Key without --pub: allowed (exit 0) but signed=true/verified=false;
        // the CLI warning appears in report/card, inline line and log.
        state.release_archive_name = "selftest-signed-nopub.zip";
        state.release_archive_out = nopub_out.u8string();
        state.release_archive_force = false;
        state.release_archive_with_index = true;
        state.release_archive_key = key_path.u8string();
        state.release_archive_pub.clear();
        if (!run_release_archive(state)) {
            std::fprintf(stderr, "self-test: archive_sign: key-without-pub archive failed: %s\n", state.release_archive_log.c_str());
            return false;
        }
        RS_CHECK(state.release_archive_ran && state.release_archive_ok && state.release_archive_exit_code == 0 && state.status == "release archive OK",
                 "key-without-pub archive state mismatch");
        {
            const BundleSummary nb = parse_bundle_summary(state.release_result);
            const ReleaseIndexSummary ni = parse_release_index_summary(state.release_result);
            const json& narchive = json_field(state.release_result, "archive");
            bool warning_present = false;
            for (const auto& item : json_field(state.release_result, "warnings")) {
                if (item.is_string() && item.get<std::string>() ==
                                            "signature not independently verified: the archive is signed with --key but no --pub was given")
                    warning_present = true;
            }
            RS_CHECK(nb.valid && nb.name == "selftest-signed-nopub.zip" && nb.entries.size() == 6 &&
                         std::find(nb.entries.begin(), nb.entries.end(), "index.json.sig") != nb.entries.end(),
                     "key-without-pub bundle mismatch");
            RS_CHECK(ni.requested && ni.present && ni.is_signed && !ni.verified && ni.count == 1 && ni.returncode == 0 &&
                         ni.signature_file == "index.json.sig",
                     "key-without-pub index parse mismatch");
            RS_CHECK(json_bool(narchive, "signed", false) && !json_bool(narchive, "verified", true), "key-without-pub archive flags mismatch");
            RS_CHECK(warning_present, "key-without-pub CLI warning missing from report");
            RS_CHECK(state.release_archive_log.find("6 entries") != std::string::npos &&
                         state.release_archive_log.find("index: index.json (1 mods, signed=true, ed25519, verified=false, signature=index.json.sig)") !=
                             std::string::npos,
                     "key-without-pub inline line mismatch");
            RS_CHECK(state.log.find("[release] warning: signature not independently verified: the archive is signed with --key but no --pub was given") !=
                         std::string::npos,
                     "key-without-pub warning missing from log");
            const std::string summary = release_summary(state);
            RS_CHECK(summary.find("warning: signature not independently verified: the archive is signed with --key but no --pub was given") != std::string::npos &&
                         summary.find("index: index.json (1 mods, signed=true, ed25519, verified=false, signature=index.json.sig)") != std::string::npos,
                     "key-without-pub warning/index missing from Copy summary");
            RS_CHECK(!leaks_key(state.release_archive_log) && !leaks_key(release_summary(state)), "key-without-pub run leaked key material");
        }
    }

    // 4) Workspace rescan (switch) clears transient archive/index/verify
    // results while keeping the editable index/signing options.
    state.release_archive = true;
    state.release_archive_name = "keep-sign.zip";
    state.release_archive_out = signed_out.u8string();
    state.release_archive_force = false;
    state.release_archive_with_index = true;
    state.release_archive_key = key_path.u8string();
    state.release_archive_pub = pub_path.u8string();
    state.release_verify_path = (signed_out / "selftest-signed.zip").u8string();
    state.release_verify_open = false;
    scan_mods(state);
    RS_CHECK(!state.release_archive_ran && !state.release_archive_ok && state.release_archive_error.empty() && state.release_archive_log.empty() &&
                 state.release_archive_exit_code == -1,
             "workspace switch did not clear archive/index result state");
    RS_CHECK(!state.release_verify_ran && !state.release_verify_ok && !state.release_verify_result.is_object() && state.release_verify_error.empty() &&
                 state.release_verify_log.empty() && state.release_verify_exit_code == -1 && !state.release_verify_open,
             "workspace switch did not clear verify result state");
    RS_CHECK(state.release_archive && state.release_archive_with_index && state.release_archive_key == key_path.u8string() &&
                 state.release_archive_pub == pub_path.u8string() && state.release_archive_name == "keep-sign.zip" &&
                 state.release_archive_out == signed_out.u8string() && state.release_verify_path == (signed_out / "selftest-signed.zip").u8string(),
             "workspace switch dropped index/signing options");

    // Cleanup fixtures/keys + restore the examples state for the remaining
    // self-test and the final token line.
    for (const fs::path& dir : {key_dir, signed_out, nopub_out, unsigned_out, invalid_out}) fs::remove_all(dir, ec);
    state.release_archive = saved_archive_opt;
    state.release_archive_name = saved_archive_name;
    state.release_archive_out = saved_archive_out;
    state.release_archive_force = saved_archive_force;
    state.release_archive_with_index = saved_with_index;
    state.release_archive_key = saved_key;
    state.release_archive_pub = saved_pub;
    state.release_verify_path = saved_verify_path;
    state.bridge.relink = saved_relink;
    state.selected = saved_selected;
    if (state.selected < 0 || state.selected >= static_cast<int>(state.mods.size())) state.selected = state.mods.empty() ? -1 : 0;
    load_manifest(state);
    state.status = saved_status;
#undef RS_CHECK
    return true;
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
    // Content builder: pure argv/locale assertions + real item (locales) /
    // multi-level weapon / style generations + invalid-input error paths (all
    // under .work; cleaned up below).
    {
        std::vector<std::string> locales;
        std::string parse_error;
        if (!parse_locale_list("name-locale", "en=Iron Sword; zh=铁剑", locales, parse_error) || locales.size() != 2 ||
            locales[0] != "en=Iron Sword" || locales[1] != "zh=铁剑") {
            std::fprintf(stderr, "self-test: builder locale list parsing mismatch (error='%s')\n", parse_error.c_str());
            return 1;
        }
        locales.clear();
        if (!parse_locale_list("name-locale", "  ;  ", locales, parse_error) || !locales.empty()) {
            std::fprintf(stderr, "self-test: builder empty locale list mismatch\n");
            return 1;
        }
        if (parse_locale_list("name-locale", "zh", locales, parse_error) || parse_error.find("LANG=TEXT") == std::string::npos) {
            std::fprintf(stderr, "self-test: builder malformed locale list was accepted or gave no error\n");
            return 1;
        }
        auto arg_value = [](const std::vector<std::string>& a, const std::string& flag) -> std::string {
            for (size_t i = 0; i + 1 < a.size(); ++i) {
                if (a[i] == flag) return a[i + 1];
            }
            return "<missing>";
        };
        auto has_arg = [](const std::vector<std::string>& a, const std::string& flag) {
            return std::find(a.begin(), a.end(), flag) != a.end();
        };
        AppState probe;
        probe.bridge.relink = state.bridge.relink;
        probe.builder_type = "item";
        probe.builder_mod_id = "probe-item";
        probe.builder_native_id = "5301";
        probe.builder_name = "Probe Item";
        probe.builder_dest = "rmtool-out";
        std::vector<std::string> args;
        std::string arg_error;
        // Legacy item argv: original order/flags preserved and no new flags leaked.
        if (!build_content_builder_args(probe, {}, {}, args, arg_error) || args.size() < 16 || args[0] != "--relink" ||
            args[1] != state.bridge.relink || args[2] != "content" || args[3] != "new" || args[4] != "probe-item" || args[5] != "--type" ||
            args[6] != "item" || args[7] != "--id" || args[8] != "5301" || args[9] != "--name" || args[10] != "Probe Item" ||
            args[11] != "--dest" || arg_value(args, "--attack") != "82" || arg_value(args, "--defense") != "12" ||
            arg_value(args, "--kire-type") != "1" || has_arg(args, "--name-locale") || has_arg(args, "--base") ||
            has_arg(args, "--kire-level") || has_arg(args, "--slots") || has_arg(args, "--affinity")) {
            std::fprintf(stderr, "self-test: builder legacy item argv mismatch: %s\n", format_command_line(args).c_str());
            return 1;
        }
        // Weapon argv: comma lists pass through; optional per-level flags only when set.
        probe.builder_type = "weapon";
        probe.builder_mod_id = "probe-weapon";
        probe.builder_native_id = "31001";
        probe.builder_name = "Probe Weapon";
        probe.builder_attack = "82,100";
        probe.builder_kire_type = "1,2";
        probe.builder_kire_level = "0,1";
        probe.builder_slots = "1,2";
        probe.builder_affinity = "0,10";
        probe.builder_defense = "12,20";
        probe.builder_name_locales = "zh=探针武器";
        if (!build_content_builder_args(probe, {"zh=探针武器"}, {"ja=説明"}, args, arg_error) || arg_value(args, "--attack") != "82,100" ||
            arg_value(args, "--kire-type") != "1,2" || arg_value(args, "--defense") != "12,20" || arg_value(args, "--kire-level") != "0,1" ||
            arg_value(args, "--slots") != "1,2" || arg_value(args, "--affinity") != "0,10" || arg_value(args, "--name-locale") != "zh=探针武器" ||
            arg_value(args, "--description-locale") != "ja=説明" || has_arg(args, "--base") || has_arg(args, "--style-id")) {
            std::fprintf(stderr, "self-test: builder weapon multi-level argv mismatch: %s\n", format_command_line(args).c_str());
            return 1;
        }
        // Style argv: no --id; base/kinds always sent (explicit empty keeps the
        // CLI "omit base" / "all kinds" meaning); weapon-only lists do not leak.
        probe.builder_type = "style";
        probe.builder_mod_id = "probe-style";
        probe.builder_native_id = "31001";
        probe.builder_name = "Probe Style";
        probe.builder_name_locales.clear();
        probe.builder_style_base.clear();
        probe.builder_style_kinds = "gs,ls";
        probe.builder_style_art_slots = "2";
        probe.builder_style_arts = "1,2";
        probe.builder_style_id = "123";
        if (!build_content_builder_args(probe, {}, {}, args, arg_error) || has_arg(args, "--id") || arg_value(args, "--base") != "" ||
            arg_value(args, "--kinds") != "gs,ls" || arg_value(args, "--art-slots") != "2" || arg_value(args, "--arts") != "1,2" ||
            arg_value(args, "--style-id") != "123" || has_arg(args, "--kire-level") || has_arg(args, "--slots") ||
            has_arg(args, "--affinity") || arg_value(args, "--type") != "style") {
            std::fprintf(stderr, "self-test: builder style argv mismatch: %s\n", format_command_line(args).c_str());
            return 1;
        }
        probe.builder_style_base = "guild";
        probe.builder_style_kinds = "gs";
        if (!build_content_builder_args(probe, {}, {}, args, arg_error) || arg_value(args, "--base") != "guild" || arg_value(args, "--kinds") != "gs") {
            std::fprintf(stderr, "self-test: builder style default base/kinds mismatch: %s\n", format_command_line(args).c_str());
            return 1;
        }
        // Validation errors: style needs name/name-locale; non-style needs native id.
        probe.builder_name.clear();
        if (build_content_builder_args(probe, {}, {}, args, arg_error) || arg_error.find("name") == std::string::npos) {
            std::fprintf(stderr, "self-test: builder style name validation failed\n");
            return 1;
        }
        probe.builder_type = "weapon";
        probe.builder_name = "Probe Weapon";
        probe.builder_native_id.clear();
        if (build_content_builder_args(probe, {}, {}, args, arg_error) || arg_error.find("native id") == std::string::npos) {
            std::fprintf(stderr, "self-test: builder native id validation failed\n");
            return 1;
        }

        // Real item generation with localized name/description.
        state.builder_type = "item";
        state.builder_mod_id = "builder-item";
        state.builder_native_id = "5301";
        state.builder_name = "Builder Item";
        state.builder_description = "self-test item";
        state.builder_name_locales = "zh=构建物品";
        state.builder_description_locales = "zh=自检描述";
        state.builder_dest = (selftest_dir / "builder").u8string();
        state.builder_content_key.clear();
        state.builder_icon_type = "20";
        state.builder_rarity = "2";
        state.builder_sell_price = "3";
        state.builder_max_carry = "10";
        run_content_builder(state);
        const std::string item_lua = read_text_file(selftest_dir / "builder" / "builder-item" / "main.lua");
        if (state.status != "content builder OK" || !fs::is_regular_file(selftest_dir / "builder" / "builder-item" / "lib" / "mhgu.lua", ec) ||
            item_lua.find("zh = \"构建物品\"") == std::string::npos || item_lua.find("en = \"Builder Item\"") == std::string::npos ||
            item_lua.find("zh = \"自检描述\"") == std::string::npos || item_lua.find("en = \"self-test item\"") == std::string::npos) {
            std::fprintf(stderr, "self-test: localized content builder failed: %s\n", state.status.c_str());
            return 1;
        }
        // Real multi-level weapon generation (attack/kire/slots/affinity/defense).
        state.builder_type = "weapon";
        state.builder_mod_id = "builder-weapon";
        state.builder_native_id = "31001";
        state.builder_name = "Builder Weapon";
        state.builder_description.clear();
        state.builder_name_locales.clear();
        state.builder_description_locales.clear();
        state.builder_weapon_kind = "gs";
        state.builder_attack = "82,100";
        state.builder_kire_type = "1,2";
        state.builder_kire_level = "0,1";
        state.builder_slots = "1,2";
        state.builder_affinity = "0,10";
        state.builder_defense = "12,20";
        state.builder_rarity = "2";
        state.builder_model_id = "1";
        state.builder_price = "180";
        run_content_builder(state);
        const std::string weapon_lua = read_text_file(selftest_dir / "builder" / "builder-weapon" / "main.lua");
        if (state.status != "content builder OK" || weapon_lua.find("{ attack = 82, kire_type = 1, kire_level = 0, slots = 1, affinity = 0, defense = 12 }") == std::string::npos ||
            weapon_lua.find("{ attack = 100, kire_type = 2, kire_level = 1, slots = 2, affinity = 10, defense = 20 }") == std::string::npos) {
            std::fprintf(stderr, "self-test: multi-level weapon builder failed: %s\n", state.status.c_str());
            return 1;
        }
        // Real style generation (no native ID; base/kinds/art-slots/arts/style-id).
        state.builder_type = "style";
        state.builder_mod_id = "builder-style";
        state.builder_native_id.clear();
        state.builder_name = "Builder Style";
        state.builder_style_base = "striker";
        state.builder_style_kinds = "gs,ls";
        state.builder_style_art_slots = "2";
        state.builder_style_arts = "1,2";
        state.builder_style_id = "123";
        state.builder_attack = "82";
        state.builder_kire_type = "1";
        state.builder_defense = "12";
        state.builder_kire_level.clear();
        state.builder_slots.clear();
        state.builder_affinity.clear();
        run_content_builder(state);
        const std::string style_lua = read_text_file(selftest_dir / "builder" / "builder-style" / "main.lua");
        if (state.status != "content builder OK" || style_lua.find("base = \"striker\"") == std::string::npos ||
            style_lua.find("kinds = { 7, 14 }") == std::string::npos || style_lua.find("art_slots = 2") == std::string::npos ||
            style_lua.find("arts = { 1, 2 }") == std::string::npos || style_lua.find("style_id = 123") == std::string::npos) {
            std::fprintf(stderr, "self-test: style content builder failed: %s\n", state.status.c_str());
            return 1;
        }
        // Invalid CLI value: non-integer attack list -> CLI error surfaced; no mod written.
        state.builder_type = "weapon";
        state.builder_mod_id = "builder-bad-weapon";
        state.builder_native_id = "31001";
        state.builder_name = "Builder Bad";
        state.builder_attack = "82,abc";
        state.builder_output.clear();
        run_content_builder(state);
        if (state.status != "content builder failed" || state.builder_output.find("--attack") == std::string::npos ||
            fs::exists(selftest_dir / "builder" / "builder-bad-weapon", ec)) {
            std::fprintf(stderr, "self-test: invalid builder input was not reported cleanly (status '%s')\n", state.status.c_str());
            return 1;
        }
        // Invalid client-side locale entry -> validation error; no CLI call / no mod written.
        state.builder_type = "item";
        state.builder_mod_id = "builder-bad-locale";
        state.builder_native_id = "5301";
        state.builder_name = "Builder Bad";
        state.builder_attack = "82";
        state.builder_name_locales = "zh";
        state.builder_output.clear();
        run_content_builder(state);
        if (state.status != "builder fields invalid" || state.builder_output.find("LANG=TEXT") == std::string::npos ||
            fs::exists(selftest_dir / "builder" / "builder-bad-locale", ec)) {
            std::fprintf(stderr, "self-test: invalid builder locale was not reported cleanly (status '%s')\n", state.status.c_str());
            return 1;
        }
        state.builder_name_locales.clear();
        state.builder_description_locales.clear();
        state.builder_mod_id = "builder-missing-name";
        state.builder_name.clear();
        run_content_builder(state);
        if (state.status != "builder fields missing") {
            std::fprintf(stderr, "self-test: builder missing-field validation failed (status '%s')\n", state.status.c_str());
            return 1;
        }
        // Restore benign builder state for any later code.
        state.builder_type = "item";
        state.builder_mod_id = "builder-item";
        state.builder_native_id = "5301";
        state.builder_name = "Builder Item";
        state.builder_attack = "82";
        state.builder_kire_type = "1";
        state.builder_defense = "12";
        state.builder_description.clear();
        state.builder_dest = "rmtool-out";
        state.builder_output.clear();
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

    // Coexist read-only scan + cross-mod workspace overview.  Fixtures live
    // under .work/workbench-selftest and are removed with selftest_dir below.
    const std::string original_workspace = state.workspace;
    auto write_selftest_file = [&](const fs::path& path, const std::string& text) {
        fs::create_directories(path.parent_path(), ec);
        std::ofstream out(path, std::ios::binary);
        out << text;
    };
    {
        // --- coexist: RM-only examples, mixed fixture, fatal missing root.
        if (!run_coexist_scan(state) || !state.coexist_result.is_object() || !json_bool(state.coexist_result, "ok", false) ||
            json_bool(state.coexist_result, "both_present", false) || state.coexist_exit_code != 0 ||
            state.status != "coexist scan OK") {
            std::fprintf(stderr, "self-test: coexist scan failed on the workspace: %s\n", state.coexist_error.c_str());
            return 1;
        }
        const json& ex_rm = state.coexist_result.contains("rm") && state.coexist_result["rm"].is_object() ? state.coexist_result["rm"] : json::object();
        const json& ex_forge = state.coexist_result.contains("forge") && state.coexist_result["forge"].is_object() ? state.coexist_result["forge"] : json::object();
        if (json_array_field(ex_rm, "mods").size() != state.mods.size() || !json_array_field(ex_forge, "artifacts").empty() ||
            !json_array_field(state.coexist_result, "warnings").empty()) {
            std::fprintf(stderr, "self-test: coexist examples scan mismatch (rm=%zu mods=%zu forge=%zu warnings=%zu)\n",
                         json_array_field(ex_rm, "mods").size(), state.mods.size(), json_array_field(ex_forge, "artifacts").size(),
                         json_array_field(state.coexist_result, "warnings").size());
            return 1;
        }
        if (!is_legacy_sdk_nro("/x/mods/mhgu-sdk.nro") || !is_legacy_sdk_nro("/x/MHGU_SDK_RUNTIME.NRO") || is_legacy_sdk_nro("/x/mhgu-sdk-extra.nro") ||
            is_legacy_sdk_nro("/x/forgebench.nro") || !coexist_warning_is_legacy("1 legacy mhgu-sdk content plugin(s) detected") ||
            coexist_warning_is_legacy("launcher metadata detected")) {
            std::fprintf(stderr, "self-test: coexist legacy mhgu-sdk detection helpers mismatch\n");
            return 1;
        }
        const fs::path mix = selftest_dir / "coexist-mixed";
        fs::remove_all(mix, ec);
        write_selftest_file(mix / "runtime_mods" / "hello-f1" / "mod.ini", "[mod]\nid = hello-f1\nkind = lua\nname = Hello F1\n");
        write_selftest_file(mix / "runtime_mods" / "native-demo" / "mod.ini", "[mod]\nid = native-demo\nkind = native\nname = Native Demo\n");
        write_selftest_file(mix / "mods" / "nativeNX" / "plugins" / "mhgu-sdk.nro", "NRO0 legacy");
        write_selftest_file(mix / "forge-demo" / "forgebench.nro", "NRO0 forge");
        write_selftest_file(mix / "recomplauncher.json", "{\"name\":\"demo\"}\n");
        state.workspace = mix.u8string();
        scan_mods(state);
        if (!run_coexist_scan(state) || !state.coexist_result.is_object() || !json_bool(state.coexist_result, "both_present", false) ||
            state.status != "coexist scan OK") {
            std::fprintf(stderr, "self-test: coexist mixed-fixture scan failed: %s\n", state.coexist_error.c_str());
            return 1;
        }
        {
            const json& rm = state.coexist_result["rm"];
            const json& forge = state.coexist_result["forge"];
            const json& warnings = json_array_field(state.coexist_result, "warnings");
            int legacy_artifacts = 0;
            for (const auto& artifact : json_array_field(forge, "artifacts")) {
                if (artifact.is_object() && is_legacy_sdk_nro(json_string(artifact, "path"))) ++legacy_artifacts;
            }
            int legacy_warning_count = 0;
            for (const auto& item : warnings) {
                if (item.is_string() && coexist_warning_is_legacy(item.get<std::string>())) ++legacy_warning_count;
            }
            // 2 RM mods; Forge: 2 nro + mods-dir + plugins-dir + forge-dir + launcher-metadata = 6;
            // warnings: legacy + launcher + both-present (3) = 5.
            if (json_array_field(rm, "mods").size() != 2 || json_array_field(forge, "artifacts").size() != 6 || warnings.size() != 5 ||
                legacy_artifacts != 1 || legacy_warning_count != 1 || json_bool(state.coexist_result, "both_present", false) != true) {
                std::fprintf(stderr, "self-test: coexist mixed-fixture counts mismatch (rm=%zu forge=%zu warnings=%zu legacy=%d/%d)\n",
                             json_array_field(rm, "mods").size(), json_array_field(forge, "artifacts").size(), warnings.size(), legacy_artifacts,
                             legacy_warning_count);
                return 1;
            }
        }
        // Fatal error path: missing scan root -> exit 2 + JSON error report; the
        // tab must keep the report/errors and mark the scan failed (not OK).
        state.workspace = (selftest_dir / "coexist-missing-root").u8string();
        if (run_coexist_scan(state) || state.coexist_available != true || !state.coexist_result.is_object() ||
            json_bool(state.coexist_result, "ok", true) || state.coexist_error.find("root not found") == std::string::npos ||
            state.coexist_output.find("root not found") == std::string::npos || state.coexist_exit_code != 2 ||
            state.status != "coexist scan failed") {
            std::fprintf(stderr, "self-test: coexist fatal error path mismatch (status '%s', error '%s')\n", state.status.c_str(),
                         state.coexist_error.c_str());
            return 1;
        }
        fs::remove_all(mix, ec);
        state.workspace = original_workspace;
        scan_mods(state);
    }
    {
        // --- workspace overview: clean batch + legacy/file fixtures, truthful
        // partial state without a Relink checkout, and fatal missing workspace.
        const fs::path ov = selftest_dir / "overview-ws";
        fs::remove_all(ov, ec);
        const std::string lua_main = "local rm = require(\"rm\")\nrm.log(\"overview\")\n";
        write_selftest_file(ov / "ov-clean" / "mod.ini", "[mod]\nid = ov-clean\nname = Overview Clean\nversion = 1.0.0\napi = 1\ngame = 1.4.0\nkind = lua\n");
        write_selftest_file(ov / "ov-clean" / "main.lua", lua_main);
        write_selftest_file(ov / "ov-missing" / "mod.ini",
                            "[mod]\nid = ov-missing\nname = Overview Missing\nversion = 1.0.0\napi = 1\ngame = 1.4.0\nkind = lua\n\n"
                            "[dependencies]\nghost-lib = >=1.0.0\n");
        write_selftest_file(ov / "ov-missing" / "main.lua", lua_main);
        write_selftest_file(ov / "ov-soft-a" / "mod.ini",
                            "[mod]\nid = ov-soft-a\nname = Overview Soft A\nversion = 1.0.0\napi = 1\ngame = 1.4.0\nkind = lua\n\n"
                            "[soft_conflicts]\nov-soft-b = >=1.0.0\n\n[recommends]\nov-clean = >=1.0.0\n");
        write_selftest_file(ov / "ov-soft-a" / "main.lua", lua_main);
        write_selftest_file(ov / "ov-soft-b" / "mod.ini", "[mod]\nid = ov-soft-b\nname = Overview Soft B\nversion = 2.0.0\napi = 1\ngame = 1.4.0\nkind = lua\n");
        write_selftest_file(ov / "ov-soft-b" / "main.lua", lua_main);
        state.workspace = ov.u8string();
        scan_mods(state);
        if (!run_workspace_overview(state) || !state.overview.ran || state.overview.partial || state.overview.truncated ||
            state.overview.mods_total != 4 || state.overview.mods_checked != 4 || !state.overview.list_ok || !state.overview.check_ok ||
            !state.overview.audit_ok || !state.overview.deps_ok || !state.overview.coexist_ok || state.overview.check_skipped ||
            state.overview.audit_skipped || state.overview.deps_skipped || state.status != "overview refreshed") {
            std::fprintf(stderr, "self-test: workspace overview batch failed (status '%s', rows=%zu, list=%d check=%d audit=%d deps=%d coexist=%d)\n",
                         state.status.c_str(), state.overview.rows.size(), state.overview.list_ok, state.overview.check_ok, state.overview.audit_ok,
                         state.overview.deps_ok, state.overview.coexist_ok);
            return 1;
        }
        auto find_row = [&](const std::string& id) -> const OverviewRow* {
            for (const auto& row : state.overview.rows) {
                if (row.id == id) return &row;
            }
            return nullptr;
        };
        const OverviewRow* clean = find_row("ov-clean");
        const OverviewRow* missing = find_row("ov-missing");
        const OverviewRow* soft_a = find_row("ov-soft-a");
        const OverviewRow* soft_b = find_row("ov-soft-b");
        if (!clean || !missing || !soft_a || !soft_b || state.overview.rows.size() != 4) {
            std::fprintf(stderr, "self-test: workspace overview rows missing (rows=%zu)\n", state.overview.rows.size());
            return 1;
        }
        const bool rows_ok =
            clean->check_ran && clean->check_errors == 0 && clean->check_warnings == 0 && clean->audit_ran && clean->audit_risk == "low" &&
            clean->audit_hits == 1 && clean->deps_ran && clean->deps_edges == 0 && clean->deps_issues == 0 && clean->deps_advisories == 1 &&
            missing->check_ran && missing->check_errors == 0 && missing->check_warnings == 1 && missing->audit_ran && missing->audit_risk == "low" &&
            missing->audit_warnings == 1 && missing->deps_edges == 1 && missing->deps_issue_errors == 1 && missing->deps_issues == 1 &&
            soft_a->check_ran && soft_a->check_warnings == 1 && soft_a->deps_soft_conflicts == 1 && soft_a->deps_advisories == 1 &&
            soft_a->deps_issue_warnings == 1 && soft_a->deps_issues == 1 && soft_b->check_ran && soft_b->check_errors == 0 &&
            soft_b->check_warnings == 0 && soft_b->deps_soft_conflicts == 1 && soft_b->deps_issue_warnings == 1 && soft_b->deps_issues == 1;
        if (!rows_ok) {
            std::fprintf(stderr, "self-test: workspace overview per-row attribution mismatch\n");
            return 1;
        }
        const OverviewState& ovs = state.overview;
        if (ovs.check_errors != 0 || ovs.check_warnings != 2 || ovs.check_mod_errors != 0 || ovs.check_mod_warnings != 2 || ovs.audit_low != 4 ||
            ovs.audit_high != 0 || ovs.audit_medium != 0 || ovs.audit_warnings != 2 || ovs.audit_hits != 4 || ovs.deps_mods != 4 ||
            ovs.deps_edges != 1 || ovs.deps_conflicts != 0 || ovs.deps_soft_conflicts != 1 || ovs.deps_advisories != 1 || ovs.deps_issues != 2 ||
            ovs.deps_errors != 1 || ovs.deps_warnings != 1 || ovs.deps_unattributed != 0 || ovs.deps_issue_ok != false ||
            ovs.coexist_rm != 4 || ovs.coexist_forge != 0 || ovs.coexist_both_present != false || ovs.coexist_legacy != 0 || ovs.coexist_warnings != 0) {
            std::fprintf(stderr,
                         "self-test: workspace overview totals mismatch (check=%d/%d audit=%d/%d/%d deps=%d/%d/%d/%d/%d coexist=%d/%d/%d)\n",
                         ovs.check_errors, ovs.check_warnings, ovs.audit_high, ovs.audit_medium, ovs.audit_low, ovs.deps_edges, ovs.deps_conflicts,
                         ovs.deps_advisories, ovs.deps_issues, ovs.deps_errors, ovs.coexist_rm, ovs.coexist_forge, ovs.coexist_legacy);
            return 1;
        }
        // Truthful partial state: without a Relink checkout, list/check/audit
        // fail while deps/coexist still succeed; rows must be marked failed and
        // the overview must be partial, never "refreshed".
        const std::string saved_relink = state.bridge.relink;
        state.bridge.relink.clear();
        if (!run_workspace_overview(state) || state.overview.list_ok || state.overview.check_ok || state.overview.audit_ok || !state.overview.deps_ok ||
            !state.overview.coexist_ok || !state.overview.partial || state.status != "overview partial" || state.overview.list_error.empty() ||
            state.overview.check_error.empty() || state.overview.audit_error.empty() || !state.overview.deps_error.empty() ||
            state.overview.rows.size() != 4) {
            std::fprintf(stderr, "self-test: workspace overview partial-state flags mismatch (status '%s', partial=%d)\n", state.status.c_str(),
                         state.overview.partial);
            return 1;
        }
        for (const auto& row : state.overview.rows) {
            if (!row.check_failed || !row.audit_failed || row.check_ran || row.audit_ran || !row.deps_ran || row.deps_failed) {
                std::fprintf(stderr, "self-test: workspace overview partial row '%s' not marked truthfully\n", row.id.c_str());
                return 1;
            }
        }
        state.bridge.relink = saved_relink;
        // Fatal missing workspace -> every source fails, status overview failed.
        state.workspace = (selftest_dir / "overview-missing-root").u8string();
        if (run_workspace_overview(state) || !state.overview.partial || state.status != "overview failed" || state.overview.list_error.empty() ||
            state.overview.check_error.empty() || state.overview.coexist_error.empty() || !state.overview.rows.empty()) {
            std::fprintf(stderr, "self-test: workspace overview fatal-state mismatch (status '%s')\n", state.status.c_str());
            return 1;
        }
        fs::remove_all(ov, ec);
        state.workspace = original_workspace;
        scan_mods(state);
        if (chosen >= 0 && chosen < static_cast<int>(state.mods.size())) {
            state.selected = chosen;
            load_manifest(state);
        }
    }

    // Source/manifest editor helpers: pure UndoStack contract, pure syntax
    // tokenizer, then state-level integration on a scratch .work fixture
    // (dirty vs saved baseline, Save, reload/file-switch reset, snippet undo,
    // read-only/binary defaults, manifest undo/redo). New tokens are appended
    // after overview=ok; old tokens/order are unchanged.
    if (!self_test_editor_pure()) return 1;
    if (!self_test_highlight_pure()) return 1;
    if (!self_test_editor(state, selftest_dir)) return 1;

    // Dependency graph (Load plan > 依赖图): pure model/layout/routing assertions
    // (depgraph::self_test) + state-level fixture through the real
    // `rmtool deps --json <workspace>`: cycle a<->b, alias -> provider, optional
    // present/missing, isolated mod, unsatisfied required edge, active conflict;
    // node click selection, cache reset on scan, fatal/empty error states.
    if (!depgraph::self_test()) return 1;
    {
        const fs::path graph_ws = selftest_dir / "graph-ws";
        fs::remove_all(graph_ws, ec);
        const std::string lua_main = "-- workbench graph self-test fixture\n";
        auto write_mod = [&](const char* dir, const std::string& ini) {
            write_selftest_file(graph_ws / dir / "mod.ini", ini);
            write_selftest_file(graph_ws / dir / "main.lua", lua_main);
        };
        write_mod("cyc-a", "[mod]\nid = cyc-a\nname = Graph Cycle A\nversion = 1.0.0\napi = 1\ngame = 1.4.0\nkind = lua\nlua = main.lua\n\n[dependencies]\ncyc-b = >=1.0.0\n");
        write_mod("cyc-b", "[mod]\nid = cyc-b\nname = Graph Cycle B\nversion = 1.0.0\napi = 1\ngame = 1.4.0\nkind = lua\nlua = main.lua\n\n[dependencies]\ncyc-a = >=1.0.0\n");
        write_mod("prov", "[mod]\nid = prov\nname = Graph Provider\nversion = 2.1.0\napi = 1\ngame = 1.4.0\nkind = lua\nlua = main.lua\nprovides = shared-net, net-alias\n");
        write_mod("consumer", "[mod]\nid = consumer\nname = Graph Consumer\nversion = 1.0.0\napi = 1\ngame = 1.4.0\nkind = lua\nlua = main.lua\n\n[dependencies]\nshared-net = >=1.0.0\n\n[optional_dependencies]\nopt-lib = >=1.0.0\nprov = >=1.0.0\n\n[conflicts]\nrival = >=1.0.0\n\n[recommends]\nnet-alias = >=2.0.0\n");
        write_mod("rival", "[mod]\nid = rival\nname = Graph Rival\nversion = 1.0.0\napi = 1\ngame = 1.4.0\nkind = lua\nlua = main.lua\n");
        write_mod("isolated", "[mod]\nid = isolated\nname = Graph Isolated\nversion = 0.9.0\napi = 1\ngame = 1.4.0\nkind = wasm\nlua = main.lua\n");
        write_mod("needy", "[mod]\nid = needy\nname = Graph Needy\nversion = 1.0.0\napi = 1\ngame = 1.4.0\nkind = lua\nlua = main.lua\n\n[dependencies]\nmissing-lib = >=3.0.0\n");
        write_mod("opt-user", "[mod]\nid = opt-user\nname = Graph Optional User\nversion = 1.0.0\napi = 1\ngame = 1.4.0\nkind = lua\nlua = main.lua\n\n[optional_dependencies]\nprov = >=1.0.0\nabsent-opt = >=1.0.0\n");
        state.workspace = graph_ws.u8string();
        scan_mods(state);
        if (state.mods.size() != 8 || state.graph.attempted) {
            std::fprintf(stderr, "self-test: graph fixture scan mismatch (mods=%zu attempted=%d)\n", state.mods.size(), state.graph.attempted ? 1 : 0);
            return 1;
        }
        if (!run_deps_graph(state)) {
            std::fprintf(stderr, "self-test: graph deps run failed: %s\n", state.graph.error.c_str());
            return 1;
        }
        const depgraph::Model& gm = state.graph.model;
        if (!state.graph.attempted || state.graph.workspace != state.workspace || !gm.valid || gm.nodes.size() != 11 || gm.edges.size() != 10 ||
            gm.cycle_count != 1 || gm.unresolved_nodes != 3 || gm.invalid_nodes != 0 || gm.conflict_count != 1 || gm.optional_count != 4 ||
            gm.alias_count != 2 || gm.unsatisfied_count != 3 || gm.ok || state.status != "graph issues" || state.graph.layout.boxes.size() != 11 ||
            state.graph.layout.routes.size() != 10) {
            std::fprintf(stderr,
                         "self-test: graph model mismatch (nodes=%zu edges=%zu cycles=%d unresolved=%d conflict=%d optional=%d alias=%d unsat=%d ok=%d status='%s')\n",
                         gm.nodes.size(), gm.edges.size(), gm.cycle_count, gm.unresolved_nodes, gm.conflict_count, gm.optional_count, gm.alias_count,
                         gm.unsatisfied_count, gm.ok ? 1 : 0, state.status.c_str());
            return 1;
        }
        auto find_edge = [&](const std::string& from, const std::string& target, depgraph::EdgeKind kind, bool alias) -> const depgraph::Edge* {
            for (const auto& edge : gm.edges) {
                if (edge.from_id == from && edge.target == target && edge.kind == kind && edge.alias_resolved == alias) return &edge;
            }
            return nullptr;
        };
        const depgraph::Edge* alias_edge = find_edge("consumer", "prov", depgraph::EdgeKind::Required, true);
        const depgraph::Edge* rec_edge = find_edge("consumer", "prov", depgraph::EdgeKind::Recommends, true);
        const depgraph::Edge* opt_missing = find_edge("consumer", "opt-lib", depgraph::EdgeKind::Optional, false);
        const depgraph::Edge* req_missing = find_edge("needy", "missing-lib", depgraph::EdgeKind::Required, false);
        const depgraph::Edge* opt_absent = find_edge("opt-user", "absent-opt", depgraph::EdgeKind::Optional, false);
        const depgraph::Edge* conflict_edge = find_edge("consumer", "rival", depgraph::EdgeKind::Conflict, false);
        if (!alias_edge || alias_edge->alias != "shared-net" || alias_edge->providers.size() != 1 ||
            alias_edge->providers[0] != "prov 2.1.0" || !rec_edge || rec_edge->alias != "net-alias" || !opt_missing || !opt_missing->unresolved ||
            !opt_missing->optional || opt_missing->satisfied || !req_missing || !req_missing->unresolved || req_missing->satisfied ||
            !opt_absent || !opt_absent->unresolved || !conflict_edge || !conflict_edge->conflict) {
            std::fprintf(stderr, "self-test: graph fixture edge resolution mismatch (alias=%d rec=%d opt=%d req=%d absent=%d conflict=%d)\n",
                         alias_edge ? 1 : 0, rec_edge ? 1 : 0, opt_missing ? 1 : 0, req_missing ? 1 : 0, opt_absent ? 1 : 0,
                         conflict_edge ? 1 : 0);
            return 1;
        }
        // Cycle: a<->b highlighted; label, nodes and both edges marked; layout
        // keeps the pair in one layer with nested right arcs.
        const int ia = gm.node_index.at("cyc-a");
        const int ib = gm.node_index.at("cyc-b");
        const int iiso = gm.node_index.at("isolated");
        if (!gm.nodes[static_cast<size_t>(ia)].cycle || !gm.nodes[static_cast<size_t>(ib)].cycle || gm.nodes[static_cast<size_t>(iiso)].cycle ||
            gm.cycles[0].label != "cyc-a -> cyc-b -> cyc-a" || gm.cycles[0].edges.size() != 2 ||
            state.graph.layout.boxes[static_cast<size_t>(ia)].layer != state.graph.layout.boxes[static_cast<size_t>(ib)].layer) {
            std::fprintf(stderr, "self-test: graph cycle highlight/layout mismatch (label='%s' edges=%zu)\n",
                         gm.cycles.empty() ? "" : gm.cycles[0].label.c_str(), gm.cycles.empty() ? 0 : gm.cycles[0].edges.size());
            return 1;
        }
        bool cycle_edges_marked = false;
        bool isolated_has_edges = false;
        for (const auto& edge : gm.edges) {
            if (edge.from_id == "cyc-a" && edge.target == "cyc-b" && edge.cycle) cycle_edges_marked = true;
            if (edge.from_id == "cyc-b" && edge.target == "cyc-a" && edge.cycle) cycle_edges_marked = true;
            if (edge.from == iiso || edge.to == iiso) isolated_has_edges = true;
        }
        if (!cycle_edges_marked || isolated_has_edges) {
            std::fprintf(stderr, "self-test: graph cycle edge marking / isolated node mismatch\n");
            return 1;
        }
        // Click selection: real node selects the sidebar mod; unresolved target
        // cannot be selected and leaves the selection unchanged.
        const int iconsumer = gm.node_index.at("consumer");
        const int ioptlib = gm.node_index.at("opt-lib");
        if (!graph_select_node(state, iconsumer) || state.selected < 0 ||
            fs::u8path(state.mods[static_cast<size_t>(state.selected)]).filename() != "consumer" ||
            state.manifest_text.find("id = consumer") == std::string::npos || state.status != "graph selected consumer") {
            std::fprintf(stderr, "self-test: graph node click did not select consumer in the sidebar (status '%s')\n", state.status.c_str());
            return 1;
        }
        if (graph_select_node(state, ioptlib) || state.selected < 0 ||
            fs::u8path(state.mods[static_cast<size_t>(state.selected)]).filename() != "consumer") {
            std::fprintf(stderr, "self-test: graph unresolved target click must not change the selection\n");
            return 1;
        }
        // Cache reset: scanning the workspace invalidates the graph snapshot.
        scan_mods(state);
        if (state.graph.attempted || state.graph.model.valid || !state.graph.layout.boxes.empty()) {
            std::fprintf(stderr, "self-test: graph cache was not cleared by scan_mods\n");
            return 1;
        }
        // Fatal error: missing workspace -> error state, no model, readable error.
        state.workspace = (selftest_dir / "graph-missing-root").u8string();
        scan_mods(state);
        if (run_deps_graph(state) || !state.graph.attempted || state.graph.model.valid || state.graph.error.empty() || !state.graph.available ||
            state.graph.error.find("not found") == std::string::npos || state.status != "graph failed") {
            std::fprintf(stderr, "self-test: graph missing-workspace error state mismatch (status '%s', available=%d, error='%s')\n",
                         state.status.c_str(), state.graph.available ? 1 : 0, state.graph.error.c_str());
            return 1;
        }
        // Empty workspace (no mod.ini): deps reports `no mods found` -> error state.
        const fs::path graph_empty = selftest_dir / "graph-empty";
        fs::create_directories(graph_empty, ec);
        state.workspace = graph_empty.u8string();
        scan_mods(state);
        if (run_deps_graph(state) || !state.graph.attempted || state.graph.model.valid || state.graph.error.empty() || state.status != "graph failed" ||
            state.graph.error.find("no mods") == std::string::npos) {
            std::fprintf(stderr, "self-test: graph empty-workspace error state mismatch (status '%s', error='%s')\n", state.status.c_str(),
                         state.graph.error.c_str());
            return 1;
        }
        // Restore the original workspace/selection and clean the fixture.
        fs::remove_all(graph_ws, ec);
        fs::remove_all(graph_empty, ec);
        state.workspace = original_workspace;
        scan_mods(state);
        if (chosen >= 0 && chosen < static_cast<int>(state.mods.size())) {
            state.selected = chosen;
            load_manifest(state);
        }
    }

    // Find / jump-to-line / copy helpers: pure match/line/jump/copy-plan/
    // FindState assertions + state-level fixture on
    // .work/workbench-selftest/find-mod (editable/read-only/binary/empty Files
    // files, Manifest mod.ini, NUL copy guard). The new token `find=ok` is
    // appended after `graph=ok`; all older tokens/order stay unchanged.
    if (!self_test_find_pure()) return 1;
    if (!self_test_find_state(state, selftest_dir)) return 1;

    // Release archive / verify (`release --archive`, `release --verify-archive`):
    // pure command/JSON helpers + a live flow under .work/workbench-selftest
    // (default + custom archive name, --force / existing-output fatal, CLI
    // combo fatals with no writes, verify OK also without Relink/mod, tampered
    // bundle failure, missing-file fatal, workspace-rescan clearing).  The new
    // token `archive=ok` is appended after `find=ok`; older tokens/order stay
    // unchanged.
    if (!self_test_release_archive(state, selftest_dir)) return 1;

    // Release archive index/signing (`--with-index`, `--key`, `--pub`): pure
    // option/argv/index/verify-summary helpers + real CLI flow under
    // .work/workbench-selftest (unsigned index, CLI/UI fatal combos with no
    // writes, signed archive+index with bundle entries/verify OK, key-without-
    // pub warning, key material never logged, workspace-rescan clearing while
    // options persist).  Signed cases need Python `cryptography` (the keygen
    // probe reports and skips them explicitly when unavailable; unsigned
    // `--with-index` still runs).  The new token `archive_sign=ok` is appended
    // after `archive=ok`; older tokens/order stay unchanged.
    if (!self_test_release_archive_sign(state, selftest_dir)) return 1;

    fs::remove_all(selftest_dir, ec);
    const std::string ports_suffix = state.bridge.ports.empty()
        ? std::string()
        : (" ports=" + std::to_string(ports_count) + " ports_check=ok ports_render=ok ports_cmd=ok");
    std::printf(
        "workbench self-test OK: mods=%zu selected=%s hooks=%zu events=%zu exports=%zu wasm_imports=%zu lua_api=%zu manifest=%zu content_fields=%zu audit=%s pack=signed install=ok launch=ok builder=ok api_matches=%zu explain=ok locale=ok %s %s %s%s %s builder_fields=ok coexist=ok overview=ok editor=ok highlight=ok graph=ok find=ok archive=ok archive_sign=ok\n",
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

// --------------------------------------------------------------------------- shared UI helpers

bool text_is_ascii(const std::string& text) {
    for (const unsigned char c : text) {
        if (c >= 0x80) return false;
    }
    return true;
}

// Classify a free-form state.status string for status pills (topbar + inline).
ImVec4 status_color(const std::string& status) {
    const std::string s = lower(status);
    auto has = [&](const char* needle) { return s.find(needle) != std::string::npos; };
    if (has("fail") || has("error") || has("invalid") || has("reject") || has("required") || has("not found") || has("not set") ||
        has("unavailable") || has("missing") || has("parse error") || has("no mod selected") || has("nothing to copy") || has("unmatched") ||
        has("refused"))
        return ui::g_pal.err;
    if (has("issue") || has("warning") || has("pending") || has("cancelled") || has("empty") || has("partial") || has("clamped"))
        return ui::g_pal.warn;
    if (has("ok") || has("ready") || has("complete") || has("loaded") || has("saved") || has("scanned") || has("copied") || has("inserted") ||
        has("filled") || has("written") || has("launched") || has("opened") || has("refreshed") || has("selected") || has("modules") ||
        has("command") || has("jump"))
        return ui::g_pal.ok;
    return ui::g_pal.info;
}

// Human-readable status pill text; unknown statuses stay as-is (tooltip always
// shows the raw state.status token used by logs/tests).
std::string status_label(const std::string& status) {
    if (!g_cjk) return status;
    static const std::pair<const char*, const char*> kExact[] = {
        {"ready", "就绪"},
        {"catalog loaded", "目录已加载"},
        {"catalog failed", "目录加载失败"},
        {"check OK", "检查通过"},
        {"check reported errors", "检查发现错误"},
        {"inspect OK", "体检通过"},
        {"inspect reported errors", "体检发现错误"},
        {"audit complete", "审计完成"},
        {"deps OK", "依赖检查通过"},
        {"deps reported issues", "依赖发现问题"},
        {"deps failed", "依赖检查失败"},
        {"diagnostics refreshed", "诊断已刷新"},
        {"release review OK", "发布检查通过"},
        {"release review found issues", "发布检查发现问题"},
        {"release review failed", "发布检查失败"},
        {"release summary copied", "发布摘要已复制"},
        {"index OK", "索引生成成功"},
        {"install OK", "安装成功"},
        {"install dry-run OK", "安装预检通过"},
        {"ci preview OK", "CI 预览成功"},
        {"ci workflow written", "CI 工作流已写入"},
        {"keygen OK", "密钥生成成功"},
        {"Relink launched", "已启动 Relink"},
        {"snippet copied", "片段已复制"},
        {"path selected", "已选择路径"},
        {"workspace not found", "工作区不存在"},
        {"no editable file selected", "未选择可编辑文件"},
        {"file save failed", "文件保存失败"},
        {"file save OK", "文件已保存"},
        {"mods reloaded", "模组已重新加载"},
        {"catalog refreshed", "目录已刷新"},
        {"locale fill dry-run complete", "本地化补全预览完成"},
        {"locale fill (write) failed", "本地化补全写入失败"},
        {"explain check OK", "错误解释检查通过"},
        {"explain reported errors", "错误解释发现错误"},
        {"locale report OK", "本地化报告通过"},
        {"locale report found issues", "本地化报告发现问题"},
        {"ports command OK", "移植命令执行成功"},
        {"ports command failed", "移植命令执行失败"},
        {"coexist scan OK", "共存扫描完成"},
        {"coexist scan failed", "共存扫描失败"},
        {"coexist unavailable", "共存命令不可用"},
        {"overview refreshed", "总览已刷新"},
        {"overview partial", "总览部分完成"},
        {"overview failed", "总览失败"},
        {"builder fields invalid", "构建字段无效"},
        {"builder fields missing", "构建字段缺失"},
        {"content builder OK", "内容构建成功"},
        {"content builder failed", "内容构建失败"},
        {"graph running", "依赖图运行中"},
        {"graph loaded", "依赖图已加载"},
        {"graph issues", "依赖图发现问题"},
        {"graph failed", "依赖图加载失败"},
        {"graph unavailable", "依赖图不可用"},
        {"file content copied", "文件内容已复制"},
        {"file path copied", "文件路径已复制"},
        {"nothing to copy", "没有可复制的内容"},
        {"copy refused (binary/NUL)", "含二进制/NUL，已拒绝复制"},
        {"find unavailable", "当前文件不可搜索（二进制或不可读）"},
        {"find closed", "已关闭查找"},
        {"jump invalid", "行号无效"},
    };
    for (const auto& [en, zh] : kExact) {
        if (status == en) return zh;
    }
    if (status.rfind("scanned ", 0) == 0) {
        std::string n = status.substr(8);
        const auto pos = n.find(" mod(s)");
        if (pos != std::string::npos) n = n.substr(0, pos);
        return "已扫描 " + n + " 个模组";
    }
    if (status.rfind("ports modules: ", 0) == 0) return "已加载 " + status.substr(15) + " 个移植模块";
    if (status.rfind("saved ", 0) == 0) return "已保存 " + status.substr(6);
    if (status.rfind("undo ", 0) == 0) return "已撤销 " + status.substr(5);
    if (status.rfind("redo ", 0) == 0) return "已重做 " + status.substr(5);
    if (status.rfind("find ", 0) == 0) return "查找 " + status.substr(5);
    if (status.rfind("jump line ", 0) == 0) return "已定位到第 " + status.substr(10) + " 行";
    if (status.rfind("jump clamped ", 0) == 0) return "行号超出范围，已定位到最后一行（第 " + status.substr(13) + " 行）";
    if (status.rfind("opened ", 0) == 0) return "已打开 " + status.substr(7);
    if (status.rfind("inserted into ", 0) == 0) return "已插入 " + status.substr(14);
    if (status.rfind("build command filled", 0) == 0) return "已生成构建命令";
    if (status.rfind("menu command filled", 0) == 0) return "已生成菜单命令";
    if (status.rfind("map-port command filled", 0) == 0) return "已生成地图移植命令";
    if (status.rfind("coexist ", 0) == 0) return "共存扫描：" + status.substr(8);
    if (status.rfind("graph selected ", 0) == 0) return "已选中 " + status.substr(15);
    if (status.rfind("overview ", 0) == 0) return "总览：" + status.substr(9);
    return status;
}

// Localized risk word for display; raw risk tokens (low/medium/high) remain in
// JSON, logs and the release summary text.
std::string risk_name(const std::string& risk) {
    if (!g_cjk) return risk.empty() ? "?" : risk;
    if (risk == "low") return "低";
    if (risk == "medium") return "中";
    if (risk == "high") return "高";
    return risk.empty() ? "?" : risk;
}

// Pill + muted inline detail on one row (status summaries in tab bodies).
void status_row(const char* pill_text, const ImVec4& color, const char* detail = nullptr) {
    ui::pill(pill_text, color, true);
    if (detail && *detail) {
        ImGui::SameLine(0.0f, 8.0f);
        const float offset = std::max(0.0f, (ui::font_size(ui::small_font()) + 6.0f - ui::font_size(ui::body_font())) * 0.5f);
        ImGui::SetCursorPosY(ImGui::GetCursorPosY() + offset);
        ImGui::TextDisabled("%s", detail);
    }
}

// Small "no result yet" hint inside result panes.
void not_run_hint(const char* title, const char* hint) {
    ui::empty_state(title, hint);
}

// Optional, compact secondary hints under a tab's toolbar.
void small_hint(const char* text) {
    ui::push_font(ui::small_font());
    ImGui::TextDisabled("%s", text);
    ui::pop_font(ui::small_font());
}

// Draw a result text block in the monospace code box (mono only when ASCII so
// CJK content in read-only files can never hit missing glyphs).
void ascii_code_box(const char* id, const std::string& text, float height) {
    ui::box_begin(id, height, text_is_ascii(text));
    ImGui::TextUnformatted(text.c_str());
    ui::box_end();
}

// --------------------------------------------------------------------------- highlighted preview

// Per-token colors follow the theme palette: violet = keywords/literals/sections,
// green = strings/INI values, blue = JSON/INI keys, amber = numbers, muted =
// comments, text = everything else (operators/plain fallback).
ImVec4 highlight_color(editor::TokenKind kind) {
    switch (kind) {
        case editor::TokenKind::Keyword: return ui::g_pal.violet;
        case editor::TokenKind::String: return ui::g_pal.ok;
        case editor::TokenKind::Comment: return ui::g_pal.muted;
        case editor::TokenKind::Number: return ui::g_pal.warn;
        case editor::TokenKind::Literal: return ui::g_pal.violet;
        case editor::TokenKind::Section: return ui::g_pal.violet;
        case editor::TokenKind::Key: return ui::g_pal.info;
        case editor::TokenKind::Value: return ui::g_pal.ok;
        case editor::TokenKind::Text:
        default: return ui::g_pal.text;
    }
}

// Overlay state for the custom previews: `find` is the cached state of the
// active Files/Manifest pane (matches refreshed before the preview draws);
// nullptr = no overlay. `plain` renders the read-only "源码文本" view: no line
// number gutter and no syntax colors, all text in the body color, but the
// same match/jump highlights and scrolling.
struct PreviewOverlay {
    const editor::FindState* find = nullptr;
    bool plain = false;
};

// Find / jump highlight in display coordinates of one tab-expanded, clipped row.
struct PreviewMark {
    std::size_t start = 0;
    std::size_t end = 0;
    bool current = false;
};

// Custom read-only code view: fixed line-number gutter + syntax-highlighted
// tokens for Lua / JSON / INI (plain fallback for other extensions), vertical
// and horizontal scrolling, CJK-safe (lines containing non-ASCII bytes render
// with the full-CJK body font; ASCII lines use the mono font), tab expansion to
// 4 columns and a per-line render cap for pathological single-line files.
//
// Find overlay: every match is tinted amber, the current match is stronger and
// outlined; a jump target line gets a full-row accent band (+ gutter tint).
// One-shot scroll requests (`scroll_line` / `scroll_to_match`) move the view to
// the jump target or current match (vertically; horizontally when the match is
// outside the visible code area). Plain mode (`overlay.plain`) is the
// read-only "源码文本" toggle without gutter/token colors, sharing the same
// overlay. Text selection/copy inside this custom view is not implemented
// (draw-only; use 复制全部 / the editable InputText's native Ctrl+C); see
// workbench/README.md limits.
void draw_highlighted_preview(const char* id, const std::string& text, const std::string& path, float height,
                              const PreviewOverlay& overlay = PreviewOverlay()) {
    const editor::Lang lang = editor::detect_language(path);
    const std::vector<std::string> lines = editor::split_lines(text);
    const std::vector<std::size_t> offsets = editor::line_offsets(text);
    const bool plain = overlay.plain;
    const editor::FindState* find = overlay.find;
    constexpr std::size_t kMaxLineBytes = 2048;  // rendered prefix cap per line; avoids huge single-line draws
    ImFont* mono = ui::mono_font();
    ImFont* body = ui::body_font();
    const float mono_fs = ui::font_size(mono);
    const float body_fs = ui::font_size(body);
    const float line_h = std::max(mono_fs, body_fs) + 7.0f;
    const float pad_x = 10.0f;
    const float pad_y = 8.0f;
    const float pad_right = 12.0f;
    const float num_pad_right = 9.0f;
    const float digit_w = ui::text_width("0", mono);
    const float gutter_w = plain ? 0.0f
                                 : std::max(34.0f, 10.0f + static_cast<float>(std::to_string(lines.size()).size()) * digit_w + num_pad_right + 2.0f);
    const float ellipsis_w = mono->CalcTextSizeA(mono_fs, FLT_MAX, 0.0f, " …").x;
    const float ellipsis_body_w = body->CalcTextSizeA(body_fs, FLT_MAX, 0.0f, " …").x;

    struct Row {
        std::string display;  // tab-expanded, UTF-8-safe capped line text
        bool clipped = false;
        bool non_ascii = false;
        std::vector<PreviewMark> marks;  // match highlights mapped to display bytes
    };
    std::vector<Row> rows;
    rows.reserve(lines.size());
    float max_text_w = 0.0f;
    const bool show_marks = find && find->open && !find->matches.empty();
    for (std::size_t line_index = 0; line_index < lines.size(); ++line_index) {
        const std::string& raw = lines[line_index];
        Row row;
        std::vector<std::size_t> map;
        const std::string expanded = editor::expand_tabs_mapped(raw, 4, map);
        row.display = editor::clip_utf8_prefix(expanded, kMaxLineBytes);
        row.clipped = row.display.size() < expanded.size();
        row.non_ascii = editor::has_non_ascii(raw);
        if (show_marks) {
            const std::size_t raw_start = line_index < offsets.size() ? offsets[line_index] : 0;
            const std::size_t raw_end = raw_start + raw.size();
            for (std::size_t k = 0; k < find->matches.size(); ++k) {
                const editor::Match& m = find->matches[k];
                if (m.start >= raw_end || m.start + m.length <= raw_start) continue;
                const std::size_t a = std::max(m.start, raw_start) - raw_start;
                const std::size_t b = std::min(m.start + m.length, raw_end) - raw_start;
                if (a >= raw.size() || b <= a || b > raw.size()) continue;
                const std::size_t da = map[a];
                const std::size_t db = std::min(map[b], row.display.size());
                if (da >= row.display.size() || db <= da) continue;
                row.marks.push_back(PreviewMark{da, db, static_cast<int>(k) == find->current});
            }
        }
        ImFont* font = row.non_ascii ? body : mono;
        const float fs = row.non_ascii ? body_fs : mono_fs;
        float w = font->CalcTextSizeA(fs, FLT_MAX, 0.0f, row.display.c_str()).x;
        if (row.clipped) w += row.non_ascii ? ellipsis_body_w : ellipsis_w;
        max_text_w = std::max(max_text_w, w);
        rows.push_back(std::move(row));
    }

    ImGui::PushStyleColor(ImGuiCol_ChildBg, ui::g_pal.input_bg);
    ImGui::PushStyleColor(ImGuiCol_Border, ui::g_pal.border);
    ImGui::PushStyleVar(ImGuiStyleVar_ChildRounding, 8.0f);
    ImGui::PushStyleVar(ImGuiStyleVar_WindowPadding, ImVec2(0.0f, 0.0f));
    ImGui::PushStyleVar(ImGuiStyleVar_ItemSpacing, ImVec2(0.0f, 0.0f));
    if (ImGui::BeginChild(id, ImVec2(0.0f, height), ImGuiChildFlags_Borders, ImGuiWindowFlags_HorizontalScrollbar)) {
        ImDrawList* dl = ImGui::GetWindowDrawList();
        const ImVec2 origin = ImGui::GetCursorScreenPos();  // content origin (includes scroll offset)
        const ImVec2 clip_min = dl->GetClipRectMin();
        const ImVec2 clip_max = dl->GetClipRectMax();
        const float content_w = gutter_w + pad_x + max_text_w + pad_right;
        const float total_h = pad_y * 2.0f + static_cast<float>(rows.size()) * line_h;
        const float view_h = std::max(1.0f, clip_max.y - clip_min.y);
        const float view_w = std::max(1.0f, clip_max.x - clip_min.x);
        const float max_scroll_y = std::max(0.0f, total_h - view_h);
        const float max_scroll_x = std::max(0.0f, content_w - view_w);

        // One-shot scroll target: jump line, or current match (line + column).
        if (find) {
            int target_line = -1;
            float match_content_x = -1.0f;
            if (find->scroll_line >= 0 && !rows.empty()) {
                target_line = static_cast<int>(std::clamp<long>(find->scroll_line, 0, static_cast<long>(rows.size()) - 1));
            } else if (find->scroll_to_match && find->open && find->current >= 0 && static_cast<std::size_t>(find->current) < find->matches.size() &&
                       !rows.empty()) {
                const editor::Match& m = find->matches[static_cast<std::size_t>(find->current)];
                target_line = static_cast<int>(std::clamp<std::size_t>(m.line, 0, rows.size() - 1));
                const Row& row = rows[static_cast<std::size_t>(target_line)];
                const std::string& raw = lines[static_cast<std::size_t>(target_line)];
                const std::size_t raw_start = static_cast<std::size_t>(target_line) < offsets.size() ? offsets[static_cast<std::size_t>(target_line)] : 0;
                std::vector<std::size_t> map;
                editor::expand_tabs_mapped(raw, 4, map);
                const std::size_t raw_off = std::min(m.start > raw_start ? m.start - raw_start : 0, raw.size());
                const std::size_t disp_off = std::min(map[raw_off], row.display.size());
                ImFont* font = row.non_ascii ? body : mono;
                const float fs = row.non_ascii ? body_fs : mono_fs;
                match_content_x = gutter_w + pad_x + font->CalcTextSizeA(fs, FLT_MAX, 0.0f, row.display.c_str(), row.display.c_str() + disp_off).x;
            }
            if (target_line >= 0) {
                const float ty = pad_y + static_cast<float>(target_line) * line_h;
                const float cur_y = ImGui::GetScrollY();
                const bool visible = ty >= cur_y + 2.0f && ty + line_h <= cur_y + view_h - 2.0f;
                if (!visible) ImGui::SetScrollY(std::clamp(ty - (view_h - line_h) * 0.5f, 0.0f, max_scroll_y));
            }
            if (match_content_x >= 0.0f) {
                const float cur_x = ImGui::GetScrollX();
                if (match_content_x < cur_x + gutter_w + 14.0f || match_content_x > cur_x + view_w - 72.0f) {
                    ImGui::SetScrollX(std::clamp(match_content_x - gutter_w - 40.0f, 0.0f, max_scroll_x));
                }
            }
        }

        ImGui::Dummy(ImVec2(content_w, total_h));

        // Gutter background is fixed horizontally (line numbers stay visible
        // while the code scrolls under it) and spans the visible height.
        const float gutter_left = clip_min.x;
        const float code_left = gutter_left + gutter_w;
        const float code_text_x = origin.x + gutter_w + pad_x;
        const ImU32 gutter_text = ImGui::GetColorU32(ui::g_pal.muted);
        const ImU32 gutter_border = ImGui::GetColorU32(ui::g_pal.border);
        const float y0 = origin.y + pad_y;
        int first = static_cast<int>(std::floor((clip_min.y - y0) / line_h));
        int last = static_cast<int>(std::ceil((clip_max.y - y0) / line_h)) + 1;
        first = std::clamp(first, 0, static_cast<int>(rows.size()));
        last = std::clamp(last, 0, static_cast<int>(rows.size()));
        const long jump_line = (find && find->highlight_line >= 0 && !rows.empty())
                                   ? std::clamp<long>(find->highlight_line, 0, static_cast<long>(rows.size()) - 1)
                                   : -1;

        if (!plain) {
            dl->AddRectFilled(ImVec2(gutter_left, clip_min.y), ImVec2(code_left, clip_max.y), ImGui::GetColorU32(ui::g_pal.panel_alt), 7.0f,
                              ImDrawFlags_RoundCornersLeft);
        }
        // Jump-target row band (behind the gutter numbers and the code).
        if (jump_line >= first && jump_line < last) {
            const float ry = y0 + static_cast<float>(jump_line) * line_h;
            const ImU32 row_bg = ImGui::GetColorU32(ui::alpha(ui::g_pal.accent, ui::g_dark ? 0.17f : 0.11f));
            const ImU32 gutter_bg = ImGui::GetColorU32(ui::alpha(ui::g_pal.accent, ui::g_dark ? 0.34f : 0.22f));
            if (!plain) dl->AddRectFilled(ImVec2(gutter_left, ry), ImVec2(code_left, ry + line_h), gutter_bg);
            dl->AddRectFilled(ImVec2(plain ? clip_min.x : code_left, ry), ImVec2(clip_max.x, ry + line_h), row_bg);
            dl->AddRectFilled(ImVec2(gutter_left, ry), ImVec2(gutter_left + 3.0f, ry + line_h), ImGui::GetColorU32(ui::g_pal.accent));
        }

        // Line numbers (gutter fixed; jump line number gets full text color).
        if (!plain) {
            for (int i = first; i < last; ++i) {
                const std::string num = std::to_string(static_cast<std::size_t>(i) + 1);
                const float nw = ui::text_width(num.c_str(), mono);
                const float ty = y0 + static_cast<float>(i) * line_h + (line_h - mono_fs) * 0.5f;
                const ImU32 color = i == jump_line ? ImGui::GetColorU32(ui::g_pal.text) : gutter_text;
                dl->AddText(mono, mono_fs, ImVec2(code_left - num_pad_right - nw, ty), color, num.c_str(), num.c_str() + num.size());
            }
        }

        // Code area: clipped on the left at the gutter edge so scrolled text
        // slides under the fixed gutter instead of over it.
        const ImU32 match_bg = ImGui::GetColorU32(ui::alpha(ui::g_pal.warn, ui::g_dark ? 0.16f : 0.15f));
        const ImU32 current_bg = ImGui::GetColorU32(ui::alpha(ui::g_pal.warn, ui::g_dark ? 0.46f : 0.40f));
        const ImU32 current_edge = ImGui::GetColorU32(ui::g_pal.warn);
        dl->PushClipRect(ImVec2(code_left, clip_min.y), ImVec2(clip_max.x, clip_max.y), false);
        for (int i = first; i < last; ++i) {
            const Row& row = rows[static_cast<std::size_t>(i)];
            ImFont* font = row.non_ascii ? body : mono;
            const float fs = row.non_ascii ? body_fs : mono_fs;
            const float ty = y0 + static_cast<float>(i) * line_h + (line_h - fs) * 0.5f;
            const float row_top = y0 + static_cast<float>(i) * line_h;
            // Match highlights behind the text (current = stronger + outlined).
            for (const PreviewMark& mark : row.marks) {
                const char* base = row.display.c_str();
                const float x0 = code_text_x + font->CalcTextSizeA(fs, FLT_MAX, 0.0f, base, base + mark.start).x;
                const float x1 = code_text_x + font->CalcTextSizeA(fs, FLT_MAX, 0.0f, base, base + mark.end).x;
                if (x1 <= code_left || x0 >= clip_max.x) continue;
                const ImVec2 a(std::max(x0, code_left), row_top + 2.0f);
                const ImVec2 b(std::max(x1, x0 + 2.0f), row_top + line_h - 1.0f);
                if (mark.current) {
                    dl->AddRectFilled(a, b, current_bg, 2.0f);
                    dl->AddRect(a, b, current_edge, 2.0f, 0, 1.5f);
                } else {
                    dl->AddRectFilled(a, b, match_bg, 2.0f);
                }
            }
            if (row.display.empty()) continue;
            float x = code_text_x;
            if (plain) {
                dl->AddText(font, fs, ImVec2(x, ty), ImGui::GetColorU32(ui::g_pal.text), row.display.c_str(), row.display.c_str() + row.display.size());
            } else {
                const std::vector<editor::TokenSpan> spans = editor::tokenize_line(lang, row.display);
                const char* base = row.display.c_str();
                for (const editor::TokenSpan& span : spans) {
                    if (span.length == 0) continue;
                    const char* begin = base + span.start;
                    const char* end = begin + span.length;
                    dl->AddText(font, fs, ImVec2(x, ty), ImGui::GetColorU32(highlight_color(span.kind)), begin, end);
                    x += font->CalcTextSizeA(fs, FLT_MAX, 0.0f, begin, end).x;
                }
            }
            if (row.clipped) {
                dl->AddText(font, fs, ImVec2(x, ty), ImGui::GetColorU32(ui::g_pal.muted), " …");
            }
        }
        dl->PopClipRect();
        // Vertical separator between the gutter and the code.
        if (!plain) dl->AddLine(ImVec2(code_left, clip_min.y), ImVec2(code_left, clip_max.y), gutter_border, 1.0f);
    }
    ImGui::EndChild();
    ImGui::PopStyleVar(3);
    ImGui::PopStyleColor(2);
}

// --------------------------------------------------------------------------- overview / coexist shared widgets

// Select the sidebar mod whose path matches `path` (workspace scan paths).  Used
// by the overview table; returns false for list-only rows that the bounded scan
// did not include (the caller logs that instead of pretending it selected).
bool select_mod_by_path(AppState& state, const std::string& path) {
    for (size_t i = 0; i < state.mods.size(); ++i) {
        if (same_path(state.mods[i], path)) {
            if (state.selected != static_cast<int>(i)) {
                state.selected = static_cast<int>(i);
                load_manifest(state);
            }
            return true;
        }
    }
    return false;
}

// True when `path` is one of the RM mod directories (or below one).  Only used
// to flag Forge-looking artifacts located inside an RM mod directory (the CLI
// already warns about these scoped companions/bundled assets).
bool path_inside_any(const std::string& path, const json& directories) {
    const std::string target = comparison_path(path);
    if (target.empty() || !directories.is_array()) return false;
    for (const auto& item : directories) {
        if (!item.is_string()) continue;
        const std::string dir = comparison_path(item.get<std::string>());
        if (dir.empty()) continue;
        if (target == dir) return true;
        if (target.size() > dir.size() && target.compare(0, dir.size(), dir) == 0 && target[dir.size()] == '/') return true;
    }
    return false;
}

// Small muted table cell with optional tooltip; elides long text to the column
// width while the tooltip keeps the full value.
void table_text_cell(const std::string& text, const char* tooltip = nullptr, bool mono = false) {
    if (!ImGui::TableNextColumn()) return;
    ImFont* font = mono ? ui::mono_font() : ui::small_font();
    const float avail = std::max(24.0f, ImGui::GetContentRegionAvail().x);
    const std::string shown = ui::elide_tail(text.empty() ? "-" : text, avail, font);
    ui::push_font(font);
    ImGui::TextUnformatted(shown.c_str());
    if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", tooltip && *tooltip ? tooltip : (text.empty() ? "-" : text.c_str()));
    ui::pop_font(font);
}

// Pill + inline muted detail inside a table cell.  `detail` is elided to the
// remaining cell width; tooltip keeps the full detail / counts.
void table_pill_cell(const char* pill, const ImVec4& color, const std::string& detail = std::string(), const char* tooltip = nullptr) {
    if (!ImGui::TableNextColumn()) return;
    ui::pill(pill, color, true, tooltip && *tooltip ? tooltip : nullptr);
    if (detail.empty()) return;
    ImGui::SameLine(0.0f, 6.0f);
    const float avail = std::max(20.0f, ImGui::GetContentRegionAvail().x);
    const std::string shown = ui::elide_tail(detail, avail, ui::small_font());
    ImGui::SetCursorPosY(ImGui::GetCursorPosY() + 3.0f);
    ui::push_font(ui::small_font());
    ImGui::TextDisabled("%s", shown.c_str());
    if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", detail.c_str());
    ui::pop_font(ui::small_font());
}

// Compact stat card: label, bold colored value and muted sub-line.  Fixed height
// so a row of cards lines up; long values/sub-lines are elided with tooltips.
void stat_card(const char* id, const char* label, const std::string& value, const ImVec4& value_color, const std::string& sub,
               float width) {
    ImGui::PushStyleColor(ImGuiCol_ChildBg, ui::g_pal.panel_alt);
    ImGui::PushStyleColor(ImGuiCol_Border, ui::g_pal.border);
    ImGui::PushStyleVar(ImGuiStyleVar_ChildRounding, 10.0f);
    ImGui::PushStyleVar(ImGuiStyleVar_WindowPadding, ImVec2(12, 6));
    ImGui::PushStyleVar(ImGuiStyleVar_ItemSpacing, ImVec2(6, 1));
    ImGui::BeginChild(id, ImVec2(std::max(96.0f, width), 68.0f), ImGuiChildFlags_Borders);
    const float avail = std::max(40.0f, ImGui::GetContentRegionAvail().x);
    ui::push_font(ui::small_font());
    ImGui::TextDisabled("%s", label);
    ui::pop_font(ui::small_font());
    ui::push_font(ui::bold_font());
    const std::string shown = ui::elide_tail(value, avail, ui::bold_font());
    ImGui::TextColored(value_color, "%s", shown.c_str());
    if (ImGui::IsItemHovered() && shown != value) ImGui::SetTooltip("%s", value.c_str());
    ui::pop_font(ui::bold_font());
    if (!sub.empty()) {
        ui::push_font(ui::small_font());
        const std::string sub_shown = ui::elide_tail(sub, avail, ui::small_font());
        ImGui::TextDisabled("%s", sub_shown.c_str());
        if (ImGui::IsItemHovered() && sub_shown != sub) ImGui::SetTooltip("%s", sub.c_str());
        ui::pop_font(ui::small_font());
    }
    ImGui::EndChild();
    ImGui::PopStyleVar(3);
    ImGui::PopStyleColor(2);
}

void draw_catalog_items(AppState& state) {
    if (!run_catalog(state, false)) {
        ui::empty_state(tr("Catalog unavailable", "目录不可用"),
                        tr("Set the Relink path and press Reload, or press Refresh catalog to load `rmtool catalog --json`.",
                           "请填写 Relink 路径并点击「重新加载」，或点击「刷新目录」加载 `rmtool catalog --json`。"));
        return;
    }
    ImGuiStyle& style = ImGui::GetStyle();
    const float row_x = ImGui::GetCursorScreenPos().x;
    const float row_y = ImGui::GetCursorScreenPos().y;
    const float row_w = ImGui::GetContentRegionAvail().x;
    const float row_h = ImGui::GetFrameHeight();
    const char* refresh_label = tr("Refresh catalog", "刷新目录");
    const float refresh_w = ui::button_width(refresh_label);
    const float combo_w = 140.0f;
    const float search_w = std::max(140.0f, row_w - combo_w - refresh_w - 24.0f);
    ImGui::SetCursorScreenPos(ImVec2(row_x, row_y));
    ImGui::PushStyleVar(ImGuiStyleVar_FramePadding, ImVec2(30, 5));
    ImGui::SetNextItemWidth(search_w);
    ImGui::InputTextWithHint("##catalog-search", tr("Search names / fields…", "搜索名称 / 字段…"), &state.catalog_search);
    ImGui::PopStyleVar();
    {
        const ImVec2 rmin = ImGui::GetItemRectMin();
        const ImVec2 rmax = ImGui::GetItemRectMax();
        ImDrawList* dl = ImGui::GetWindowDrawList();
        const ImVec2 c(rmin.x + 14.0f, (rmin.y + rmax.y) * 0.5f - 1.0f);
        const ImU32 mc = ImGui::GetColorU32(ui::g_pal.muted);
        dl->AddCircle(c, 4.2f, mc, 12, 1.5f);
        dl->AddLine(ImVec2(c.x + 3.0f, c.y + 3.0f), ImVec2(c.x + 6.5f, c.y + 6.5f), mc, 1.5f);
    }
    ImGui::SetCursorScreenPos(ImVec2(row_x + search_w + 8.0f, row_y));
    ImGui::SetNextItemWidth(combo_w);
    ImGui::Combo("##catalog-section", &state.catalog_section, kCatalogSections, IM_ARRAYSIZE(kCatalogSections));
    ImGui::SetCursorScreenPos(ImVec2(row_x + row_w - refresh_w, row_y));
    if (ui::secondary_button(refresh_label, ImVec2(refresh_w, row_h))) run_catalog(state, true);
    if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", tr("Reload `rmtool catalog --json` from the Relink checkout", "从 Relink 检出重新加载 `rmtool catalog --json`"));
    ImGui::SetCursorScreenPos(ImVec2(row_x, row_y + row_h + style.ItemSpacing.y));
    {
        ui::push_font(ui::small_font());
        ImGui::TextDisabled(tr("hooks %zu · events %zu · exports %zu · imports %zu · lua_api %zu · manifest %zu · content_fields %zu",
                               "hooks %zu · events %zu · exports %zu · imports %zu · lua_api %zu · manifest %zu · content_fields %zu"),
                           state.catalog["hooks"].size(), state.catalog["events"].size(), state.catalog["exports"].size(), state.catalog["wasm_imports"].size(),
                           state.catalog["lua_api"].size(), state.catalog["manifest"].size(), state.catalog["content_fields"].size());
        ui::pop_font(ui::small_font());
    }
    ImGui::Dummy(ImVec2(0.0f, 1.0f));

    const std::string needle = lower(state.catalog_search);
    const bool all = state.catalog_section == 0;
    const std::string section = all ? "" : kCatalogSections[state.catalog_section];
    int shown = 0;
    ImGui::PushStyleColor(ImGuiCol_ChildBg, ui::g_pal.panel_alt);
    ImGui::BeginChild("catalog-scroll", ImVec2(0, -152.0f), ImGuiChildFlags_Borders);
    ImGui::PopStyleColor();
    for (int i = 1; i < IM_ARRAYSIZE(kCatalogSections); ++i) {
        const std::string name = kCatalogSections[i];
        if (!all && name != section) continue;
        if (!state.catalog.contains(name) || !state.catalog[name].is_array()) continue;
        if (!all) ui::section(name.c_str());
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
    if (shown == 0) {
        ui::empty_state(tr("No matching catalog entries", "没有匹配的目录条目"), tr("Try a different search term or switch the section filter.", "请调整搜索关键词或切换分节过滤。"));
    } else if (shown > 600) {
        ui::push_font(ui::small_font());
        ImGui::TextDisabled(tr("... %d more (narrow the search/filter)", "... 还有 %d 条（请缩小搜索/过滤范围）"), shown - 600);
        ui::pop_font(ui::small_font());
    }
    ImGui::EndChild();
    ImGui::Dummy(ImVec2(0.0f, 1.0f));

    if (state.catalog_selected.empty()) {
        ui::empty_state(tr("Select a catalog entry", "选择一条目录条目"),
                        tr("Pick an entry above to copy it or a pasteable snippet; Insert snippet appends it to the current editable code file; Search docs locates its documentation in RM API docs/SDK/examples.",
                           "在上方选择条目后可复制条目或可粘贴片段；「插入片段」会追加到当前可编辑代码文件；「检索文档」在 RM API 文档/SDK/示例中查找说明。"));
        return;
    }
    {
        const float w = ImGui::GetContentRegionAvail().x;
        ImFont* mf = text_is_ascii(state.catalog_selected) ? ui::mono_font() : ui::body_font();
        const float fs = ui::font_size(mf);
        (void)fs;
        ui::push_font(mf);
        ImVec2 ts = ImGui::CalcTextSize(state.catalog_selected.c_str(), nullptr, false, std::max(120.0f, w - 22.0f));
        ui::pop_font(mf);
        const float box_h = std::clamp(ts.y + 14.0f, 28.0f, 52.0f);
        ui::box_begin("catalog-selected", box_h, text_is_ascii(state.catalog_selected));
        ImGui::PushTextWrapPos(w - 22.0f);
        ImGui::TextUnformatted(state.catalog_selected.c_str());
        ImGui::PopTextWrapPos();
        ui::box_end();
    }
    ImGui::Dummy(ImVec2(0.0f, 1.0f));
    {
        const float bh = ImGui::GetFrameHeight();
        const char* copy_label = tr("Copy", "复制");
        const char* copy_snippet_label = tr("Copy snippet", "复制片段");
        const char* insert_label = tr("Insert snippet", "插入片段");
        const char* search_label = tr("Search docs", "检索文档");
        const char* clear_label = tr("Clear", "清除");
        if (ui::primary_button(copy_snippet_label, ImVec2(ui::button_width(copy_snippet_label), bh))) {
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
        ImGui::SameLine(0.0f, 8.0f);
        if (ui::secondary_button(copy_label, ImVec2(ui::button_width(copy_label), bh))) {
            ImGui::SetClipboardText(state.catalog_selected.c_str());
            append_log(state, "[catalog] copied raw entry: " + clip_output(state.catalog_selected, 160));
        }
        if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", tr("Copy the raw catalog entry", "复制原始目录条目"));
        ImGui::SameLine(0.0f, 8.0f);
        if (ui::secondary_button(insert_label, ImVec2(ui::button_width(insert_label), bh))) insert_catalog_snippet(state);
        if (ImGui::IsItemHovered()) {
            ImGui::SetTooltip("%s",
                              tr("Append the same snippet plus a comment header (-- for .lua, // for .c/.h/.hpp/.rs) to the current editable code file, "
                                 "otherwise to the first .lua in this mod (loaded first); marks it unsaved (Save in Files tab). Unsaved edits to non-code "
                                 "files are never discarded.",
                                 "把与“复制片段”相同的片段加上注释头（.lua 用 --，.c/.h/.hpp/.rs 用 //）追加到当前可编辑代码文件；否则追加到本模组第一个 .lua（先加载）；"
                                 "标记为未保存（到“源码”页保存）。不会丢弃非代码文件的未保存修改。"));
        }
        ImGui::SameLine(0.0f, 8.0f);
        if (ui::secondary_button(search_label, ImVec2(ui::button_width(search_label), bh))) {
            // Use the leading identifier/name for documentation lookup (declarations/samples contain extra text).
            std::string query = state.catalog_selected;
            auto cut = query.find_first_of(" =(\t");
            if (cut != std::string::npos && cut > 0) query.erase(cut);
            run_api_search(state, query);
        }
        if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", tr("Search RM API docs / SDK / examples for the selected entry", "在 RM API 文档/SDK/示例中检索所选条目"));
        ImGui::SameLine(0.0f, 8.0f);
        if (ui::ghost_button(clear_label, ImVec2(ui::button_width(clear_label), bh))) {
            state.catalog_selected.clear();
            state.catalog_selected_section.clear();
            state.api_ran = false;
            state.api_result = json();
            state.api_error.clear();
        }
        if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", tr("Clear the selection and any docs search result", "清除所选条目与文档检索结果"));
    }
    if (state.api_ran) {
        ImGui::BeginChild("catalog-docs", ImVec2(0, 0), false);
        if (!state.api_error.empty()) {
            ImGui::TextColored(ui::g_pal.err, "%s", state.api_error.c_str());
        } else if (state.api_result.contains("matches") && state.api_result["matches"].is_array()) {
            for (const auto& match : state.api_result["matches"]) {
                if (!match.is_object()) continue;
                ui::push_font(ui::small_font());
                ImGui::BulletText("%s:%lld  %s", match.value("file", "").c_str(), match.value("line", 0LL), match.value("text", "").c_str());
                ui::pop_font(ui::small_font());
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
    // Subtle accordion header (panel_alt bar + border) instead of the bright
    // selected-row Header color; arrow/title keep the normal text color.
    ImGui::PushStyleColor(ImGuiCol_Header, ui::g_pal.panel_alt);
    ImGui::PushStyleColor(ImGuiCol_HeaderHovered, ui::g_pal.raised_hover);
    ImGui::PushStyleColor(ImGuiCol_HeaderActive, ui::g_pal.raised_active);
    ImGui::PushStyleColor(ImGuiCol_Border, ui::g_pal.border);
    const bool open = ImGui::TreeNodeEx("##header", flags, "%s", title);
    ImGui::PopStyleColor(4);
    const ImGuiStyle& style = ImGui::GetStyle();
    const float fill_width = ui::button_width(fill_label);
    const float validate_width = ui::button_width(validate_label);
    const float run_width = ui::button_width(run_label);
    const float total = fill_width + validate_width + run_width + style.ItemSpacing.x * 2.0f;
    ImGui::SameLine();
    const float avail = ImGui::GetContentRegionAvail().x;
    if (avail > total) ImGui::SetCursorPosX(ImGui::GetCursorPosX() + (avail - total));
    const float btn_h = ImGui::GetFrameHeight();
    fill_pressed = ui::secondary_button(fill_label, ImVec2(fill_width, btn_h));
    if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", fill_tip);
    ImGui::SameLine();
    validate_pressed = ui::secondary_button(validate_label, ImVec2(validate_width, btn_h));
    if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", validate_tip);
    ImGui::SameLine();
    run_pressed = ui::primary_button(run_label, ImVec2(run_width, btn_h));
    if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", run_tip);
    ImGui::PopID();
    return open;
}

void draw_ports_tab(AppState& state) {
    // Dense forms: compact local metrics so the three default-open forms and
    // the registry table stay usable at 1360x860; the tab itself scrolls as a
    // safety net on smaller windows. RAII ends the child + pops styles on the
    // early returns below.
    ImGui::PushStyleVar(ImGuiStyleVar_FramePadding, ImVec2(8, 3));
    ImGui::PushStyleVar(ImGuiStyleVar_CellPadding, ImVec2(7, 2));
    ImGui::PushStyleVar(ImGuiStyleVar_ItemSpacing, ImVec2(8, 4));
    ImGui::BeginChild("ports-scroll", ImVec2(0, 0), false);
    struct PortsScope {
        ~PortsScope() {
            ImGui::EndChild();
            ImGui::PopStyleVar(3);
        }
    } ports_scope;
    (void)ports_scope;

    ImGuiStyle& style = ImGui::GetStyle();
    const float row_x = ImGui::GetCursorScreenPos().x;
    const float row_w = ImGui::GetContentRegionAvail().x;
    const float row_h = ImGui::GetFrameHeight();
    {
        const char* load_label = tr("Load ports", "加载移植列表");
        const float load_w = ui::button_width(load_label);
        const float browse_w = 30.0f;
        const float input_w = std::max(180.0f, row_w - browse_w - 8.0f - load_w - 10.0f);
        const float y = ImGui::GetCursorScreenPos().y;
        ImGui::SetCursorScreenPos(ImVec2(row_x, y));
        ImGui::SetNextItemWidth(input_w);
        ImGui::InputTextWithHint("##ports-path", tr("MHGUXX-Monster-Ports checkout", "MHGUXX-Monster-Ports 检出路径"), &state.bridge.ports);
        ImGui::SetCursorScreenPos(ImVec2(row_x + input_w + 6.0f, y));
        ImGui::PushStyleVar(ImGuiStyleVar_FramePadding, ImVec2(0, 3));
        if (ImGui::Button("…##pick-ports", ImVec2(browse_w, row_h))) pick_folder(state, DialogTarget::Ports);
        ImGui::PopStyleVar();
        if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", tr("Choose MHGUXX-Monster-Ports checkout", "选择 MHGUXX-Monster-Ports 检出目录"));
        ImGui::SetCursorScreenPos(ImVec2(row_x + row_w - load_w, y));
        if (ui::primary_button(load_label, ImVec2(load_w, row_h))) run_ports_list(state);
        if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", tr("Run `rmtool ports list --json` through --ports (read-only registry list; also fills the Build module pick list)",
                                                               "通过 --ports 运行 `rmtool ports list --json`（只读 registry 列表；同时填充构建模块下拉列表）"));
        ImGui::SetCursorScreenPos(ImVec2(row_x, y + row_h + style.ItemSpacing.y));
    }
    {
        const char* check_label = tr("Check registry", "检查 registry");
        const char* render_label = tr("Render hunts.tsv", "生成 hunts.tsv");
        const float check_w = ui::button_width(check_label);
        const float render_w = ui::button_width(render_label);
        const float y = ImGui::GetCursorScreenPos().y;
        const float mods_w = std::clamp((row_w - check_w - render_w - 44.0f) * 0.5f, 180.0f, 320.0f);
        ImGui::SetCursorScreenPos(ImVec2(row_x, y));
        ImGui::SetNextItemWidth(mods_w);
        ImGui::InputTextWithHint("##ports-mods", tr("runtime_mods for check --mods (optional)", "check --mods 的 runtime_mods（可选）"), &state.ports_mods);
        ImGui::SetCursorScreenPos(ImVec2(row_x + mods_w + 6.0f, y));
        if (ui::secondary_button(check_label, ImVec2(check_w, row_h))) run_ports_action(state, "check");
        if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", tr("Run `rmtool ports check [--mods DIR] --json` (read-only registry consistency check)", "运行 `rmtool ports check [--mods DIR] --json`（只读 registry 一致性检查）"));
        const float out_x = row_x + mods_w + 6.0f + check_w + 12.0f;
        const float out_w = std::max(140.0f, row_x + row_w - render_w - 8.0f - out_x);
        ImGui::SetCursorScreenPos(ImVec2(out_x, y));
        ImGui::SetNextItemWidth(out_w);
        ImGui::InputTextWithHint("##ports-out", tr("hunts.tsv output path", "hunts.tsv 输出路径"), &state.ports_hunts_out);
        ImGui::SetCursorScreenPos(ImVec2(row_x + row_w - render_w, y));
        if (ui::secondary_button(render_label, ImVec2(render_w, row_h))) run_ports_action(state, "render");
        if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", tr("Run `rmtool ports render --out FILE` to write hunts.tsv (read-only registry data)", "运行 `rmtool ports render --out FILE` 生成 hunts.tsv（只读 registry 数据）"));
        ImGui::SetCursorScreenPos(ImVec2(row_x, y + row_h + style.ItemSpacing.y));
    }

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

    {
        const float y = ImGui::GetCursorScreenPos().y;
        const char* run_label = tr("Run command", "执行命令");
        const float run_w = ui::button_width(run_label);
        const float cmd_w = std::max(240.0f, row_w - run_w - 10.0f);
        ImGui::SetCursorScreenPos(ImVec2(row_x, y));
        ImGui::SetNextItemWidth(cmd_w);
        ImGui::InputTextWithHint("##ports-cmd", tr("custom ports command: build pink-rathian --root ... --sdk ... --cc ... --ndk ... --out ... | menu ... | map-port ...",
                                                   "自定义移植命令：build pink-rathian --root ... --sdk ... --cc ... --ndk ... --out ... | menu ... | map-port ..."),
                                 &state.ports_command);
        if (ImGui::IsItemHovered()) {
            ImGui::SetTooltip("%s", tr("Arguments pass through as typed; relative paths resolve from the Monster-Ports root. Use the form Fill/Validate buttons for --dry-run preflight.",
                                       "参数原样透传；相对路径相对 Monster-Ports 根目录。需要 --dry-run 预检请用表单的 Fill/Validate。"));
        }
        ImGui::SetCursorScreenPos(ImVec2(row_x + row_w - run_w, y));
        if (ui::secondary_button(run_label, ImVec2(run_w, row_h))) run_ports_custom(state);
        ImGui::SetCursorScreenPos(ImVec2(row_x, y + row_h + style.ItemSpacing.y));
    }
    if (!state.ports_output.empty()) {
        ascii_code_box("ports-output", state.ports_output, 96.0f);
    }
    ImGui::Separator();
    if (!state.ports_loaded) {
        ui::empty_state(tr("Registry not loaded", "尚未加载移植列表"),
                        tr("Set the MHGUXX-Monster-Ports checkout path and press Load ports to list registry modules (and populate the module pick list). Use the forms above or the custom command to build.",
                           "填写 MHGUXX-Monster-Ports 检出路径后点击「加载移植列表」显示登记模块（并填充模块下拉列表）；构建请用上方表单或自定义命令。"));
        return;
    }
    if (!state.ports_result.is_object() || !state.ports_result.contains("modules") || !state.ports_result["modules"].is_array()) {
        ImGui::TextColored(ui::g_pal.err, "%s", tr("ports list returned no modules (see log).", "移植列表没有模块（见日志）。"));
        return;
    }
    const auto& modules = state.ports_result["modules"];
    ui::push_font(ui::small_font());
    ImGui::TextDisabled("%s: %zu", tr("registry modules", "登记模块"), modules.size());
    if (ImGui::IsItemHovered()) {
        ImGui::SetTooltip("%s", tr("Build / Menu / Map-port forms fill, validate (--dry-run preflight) or run the custom command; flags match tools/{build_port,build_menu,map_port}.py; registry check/render stay read-only.",
                                   "构建 / 菜单 / 地图移植表单生成、预检（--dry-run 校验，不执行不写输出）或运行自定义命令；参数与 tools/{build_port,build_menu,map_port}.py 一致；registry 检查与 hunts.tsv 生成为只读。"));
    }
    ui::pop_font(ui::small_font());
    if (ImGui::BeginTable("ports-table", 8, ImGuiTableFlags_Borders | ImGuiTableFlags_RowBg | ImGuiTableFlags_Resizable)) {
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
}



// --------------------------------------------------------------------------- editor find / jump / copy controls

// Apply a pending selection request to the editable InputText: select the
// current match (or place the caret at the jump line start), let ImGui scroll
// to the caret (`CursorFollow`) and clear the request. No-op while the editor
// is not the active InputText (the caller first focuses it with
// SetKeyboardFocusHere when a request is pending).
void apply_pending_editor_selection(editor::FindState& find, bool editor_active, ImGuiID editor_id) {
    if (find.select_start < 0 || find.select_end < 0) return;
    if (!editor_active || editor_id == 0) return;
    ImGuiInputTextState* input = ImGui::GetInputTextState(editor_id);
    if (!input) return;
    const int len = input->TextLen;
    int start = static_cast<int>(std::clamp<long>(find.select_start, 0, len));
    int end = static_cast<int>(std::clamp<long>(find.select_end, 0, len));
    if (start > end) std::swap(start, end);
    input->SetSelection(start, end);
    input->CursorFollow = true;
    input->CursorAnimReset();
    find.select_start = -1;
    find.select_end = -1;
}

// Shared "Find | Line jump | Copy" control rows for the Files / Manifest panes.
//   `id`             stable widget ID prefix ("file" / "manifest")
//   `label`          file name used in statuses/logs ("main.lua" / "mod.ini")
//   `text`           what find searches (editable buffer / preview text / mod.ini)
//   `copy_text`      content for 复制全部 (empty -> disabled: binary/unreadable or empty)
//   `copy_path`      absolute file path for 复制路径 (empty -> disabled)
//   `editor_visible` true while the editable InputTextMultiline is the body:
//                    find/jump queue a selection for it instead of only driving
//                    the preview overlay
//   `searchable`     false for binary/unreadable Files previews (find/jump disabled)
// Draws the always-visible tools row and, when find.open, the inline find bar
// below it. `refresh_find` runs on query/case edits; Enter / Shift+Enter step
// matches; the preview consumes match/jump overlay state when the body draws.
void draw_editor_find_controls(AppState& state, editor::FindState& find, const char* id, const std::string& label, const std::string& text,
                               const std::string& copy_text, const std::string& copy_path, bool editor_visible, bool searchable,
                               bool* controls_active = nullptr) {
    ImGui::PushID(id);
    ImGuiStyle& style = ImGui::GetStyle();
    const float row_h = ImGui::GetFrameHeight();
    const float gap = 8.0f;
    bool jump_active = false;
    bool query_active = false;

    // ---- Row 1: Find | Line [input] Go | Copy all | Copy path | feedback ----
    const char* find_label = tr("Find", "查找");
    const char* line_label = tr("Line", "行号");
    const char* go_label = tr("Go", "跳转");
    const char* copy_all_label = tr("Copy all", "复制全部");
    const char* copy_path_label = tr("Copy path", "复制路径");
    const float find_w = ui::button_width(find_label);
    const float go_w = ui::button_width(go_label);
    const float copy_w = ui::button_width(copy_all_label);
    const float path_w = ui::button_width(copy_path_label);
    const float jump_w = 108.0f;

    ImGui::BeginDisabled(!searchable);
    if (ui::secondary_button(find_label, ImVec2(find_w, row_h))) open_editor_find(state, find, text, label);
    ImGui::EndDisabled();
    if (ImGui::IsItemHovered(ImGuiHoveredFlags_AllowWhenDisabled)) {
        ImGui::SetTooltip("%s", searchable ? tr("Open the find bar and focus the query (Ctrl+F); Enter / Shift+Enter step matches",
                                                "打开查找栏并聚焦关键词输入（Ctrl+F）；Enter / Shift+Enter 切换匹配")
                                          : tr("No searchable text (binary or unreadable file)", "当前文件不可搜索（二进制或不可读）"));
    }
    ImGui::SameLine(0.0f, gap);
    ImGui::AlignTextToFramePadding();
    ImGui::TextDisabled("%s", line_label);
    ImGui::SameLine(0.0f, 6.0f);
    ImGui::BeginDisabled(!searchable);
    ImGui::SetNextItemWidth(jump_w);
    const bool jump_enter = ImGui::InputTextWithHint("##jump", tr(":123 / 123", ":123 / 123"), &find.jump_input, ImGuiInputTextFlags_EnterReturnsTrue);
    jump_active = ImGui::IsItemActive();
    if (ImGui::IsItemHovered()) {
        ImGui::SetTooltip("%s", tr("Line number (1-based; :123 shorthand accepted). Press Enter or Go; values past the end clamp to the last line.",
                                   "行号（从 1 开始，支持 :123 简写）。按 Enter 或「跳转」；超出范围会定位到最后一行并提示。"));
    }
    ImGui::SameLine(0.0f, gap);
    if (ui::secondary_button(go_label, ImVec2(go_w, row_h)) || jump_enter) apply_jump_line(state, find, text, label, editor_visible);
    ImGui::EndDisabled();
    if (ImGui::IsItemHovered(ImGuiHoveredFlags_AllowWhenDisabled)) {
        ImGui::SetTooltip("%s", searchable ? tr("Jump to the line in the Line box (also Enter in that box)", "跳转到「行号」输入框指定的行（在该框按 Enter 同样生效）")
                                          : tr("No searchable text (binary or unreadable file)", "当前文件不可搜索（二进制或不可读）"));
    }

    ImGui::SameLine(0.0f, gap);
    ImGui::BeginDisabled(copy_text.empty());
    if (ui::secondary_button(copy_all_label, ImVec2(copy_w, row_h))) copy_content_action(state, find, copy_text, label);
    ImGui::EndDisabled();
    if (ImGui::IsItemHovered(ImGuiHoveredFlags_AllowWhenDisabled)) {
        ImGui::SetTooltip("%s", copy_text.empty()
                                  ? tr("Nothing to copy (binary/unreadable file or empty buffer)", "没有可复制的内容（二进制/不可读文件或空缓冲区）")
                                  : tr("Copy the full buffer/content to the clipboard (editable buffer incl. unsaved edits, or the loaded read-only bytes; binary/NUL is never copied)",
                                       "复制完整缓冲区/内容到剪贴板（含未保存修改的可编辑缓冲区，或已读取的只读字节；二进制/NUL 永不复制）"));
    }
    ImGui::SameLine(0.0f, gap);
    ImGui::BeginDisabled(copy_path.empty());
    if (ui::secondary_button(copy_path_label, ImVec2(path_w, row_h))) copy_path_action(state, find, copy_path, label);
    ImGui::EndDisabled();
    if (ImGui::IsItemHovered(ImGuiHoveredFlags_AllowWhenDisabled)) {
        ImGui::SetTooltip("%s", copy_path.empty() ? tr("No file path available", "没有可复制的文件路径")
                                                  : tr("Copy the absolute file path to the clipboard", "复制文件绝对路径到剪贴板"));
    }
    if (!find.copy_notice.empty() || !find.jump_message.empty()) {
        ImGui::SameLine(0.0f, 12.0f);
        const float sfs = ui::font_size(ui::small_font());
        ImGui::SetCursorPosY(ImGui::GetCursorPosY() + std::max(0.0f, (row_h - sfs) * 0.5f));
        ui::push_font(ui::small_font());
        if (!find.copy_notice.empty()) {
            ImGui::TextColored(find.copy_notice_error ? ui::g_pal.err : ui::g_pal.ok, "%s", find.copy_notice.c_str());
        } else {
            const ImVec4 color = find.jump_level >= 2 ? ui::g_pal.err : (find.jump_level == 1 ? ui::g_pal.warn : ui::g_pal.ok);
            ImGui::TextColored(color, "%s", find.jump_message.c_str());
        }
        ui::pop_font(ui::small_font());
    }

    // ---- Row 2 (when open): query | n/m | Prev | Next | Match case | hint ----
    if (find.open) {
        const float avail = ImGui::GetContentRegionAvail().x;
        const char* prev_label = tr("Prev", "上一个");
        const char* next_label = tr("Next", "下一个");
        const char* case_label = tr("Match case", "区分大小写");
        const float prev_w = ui::button_width(prev_label);
        const float next_w = ui::button_width(next_label);
        const float count_w = ui::pill_size("00/00", false).x;
        const float case_w = row_h + 6.0f + ui::text_width(case_label, ui::body_font());
        const char* normal_hint = tr("Enter next · Shift+Enter prev · Esc close", "Enter 下一个 · Shift+Enter 上一个 · Esc 关闭");
        const char* zero_hint = tr("no matches · Esc close", "无匹配 · Esc 关闭");
        ui::push_font(ui::small_font());
        const float normal_hint_w = ui::text_width(normal_hint, ui::small_font());
        const float zero_hint_w = ui::text_width(zero_hint, ui::small_font());
        ui::pop_font(ui::small_font());
        const float others = count_w + prev_w + next_w + case_w + gap * 5.0f;
        const float min_query = 150.0f;
        const bool show_normal_hint = normal_hint_w <= avail - min_query - others - 8.0f;
        const bool show_zero_hint = zero_hint_w <= avail - min_query - others - 8.0f;
        const float fixed = others + (show_normal_hint ? normal_hint_w + gap : 0.0f);
        const float query_w = std::clamp(avail - fixed - 4.0f, 120.0f, 300.0f);

        if (find.focus_query) ImGui::SetKeyboardFocusHere();
        ImGui::SetNextItemWidth(query_w);
        // AutoSelectAll + the manual SelectAll below (for an already-focused
        // query) make Ctrl+F / the Find button select the previous query so
        // typing replaces it; a click into the box also selects all.
        const bool query_enter = ImGui::InputTextWithHint("##query", tr("Search text...", "查找关键词…"), &find.query,
                                                          ImGuiInputTextFlags_EnterReturnsTrue | ImGuiInputTextFlags_AutoSelectAll);
        query_active = ImGui::IsItemActive();
        if (find.focus_query && query_active) {
            if (ImGuiInputTextState* input = ImGui::GetInputTextState(ImGui::GetItemID())) input->SelectAll();
            find.focus_query = false;
        }
        const bool query_edited = ImGui::IsItemEdited();
        bool query_changed = false;
        if (query_edited) {
            editor::refresh_find(find, text);
            query_changed = true;
        }
        const std::size_t total = find.matches.size();
        const std::string count_text = editor::count_label(find);
        const bool no_matches = !find.query.empty() && total == 0;
        const ImVec4 count_color = total > 0 ? ui::g_pal.ok : (no_matches ? ui::g_pal.warn : ui::g_pal.muted);
        const char* count_tip = total > 0
            ? (find.current < 0 ? tr("No current match (jump cleared the selection) / total matches", "未选中当前匹配（跳转已清除选区）/ 总匹配数")
                                : tr("Current match / total matches", "当前匹配 / 总匹配数"))
            : (no_matches ? tr("No matches for the current query", "当前关键词没有匹配") : tr("Type a query to search", "输入关键词开始查找"));
        ImGui::SameLine(0.0f, gap);
        ImGui::SetCursorPosY(ImGui::GetCursorPosY() + (row_h - ui::pill_size(count_text.c_str(), false).y) * 0.5f);
        ui::pill(count_text.c_str(), count_color, false, count_tip);

        bool go_prev = false;
        bool go_next = false;
        ImGui::SameLine(0.0f, gap);
        ImGui::BeginDisabled(total == 0);
        if (ui::secondary_button(prev_label, ImVec2(prev_w, row_h))) go_prev = true;
        ImGui::EndDisabled();
        if (ImGui::IsItemHovered(ImGuiHoveredFlags_AllowWhenDisabled)) {
            ImGui::SetTooltip("%s", total == 0 ? tr("No matches to step through", "没有可切换的匹配") : tr("Previous match (Shift+Enter)", "上一个匹配（Shift+Enter）"));
        }
        ImGui::SameLine(0.0f, gap);
        ImGui::BeginDisabled(total == 0);
        if (ui::secondary_button(next_label, ImVec2(next_w, row_h))) go_next = true;
        ImGui::EndDisabled();
        if (ImGui::IsItemHovered(ImGuiHoveredFlags_AllowWhenDisabled)) {
            ImGui::SetTooltip("%s", total == 0 ? tr("No matches to step through", "没有可切换的匹配") : tr("Next match (Enter)", "下一个匹配（Enter）"));
        }
        ImGui::SameLine(0.0f, gap);
        if (ImGui::Checkbox(case_label, &find.case_sensitive)) {
            editor::refresh_find(find, text);
            query_changed = true;
        }
        if (ImGui::IsItemHovered()) {
            ImGui::SetTooltip("%s", tr("ASCII case-sensitive matching (non-ASCII bytes always compare exactly)",
                                       "区分 ASCII 字母大小写（非 ASCII 字节始终按原样比较）"));
        }
        if (query_changed) {
            const std::size_t t = find.matches.size();
            if (t == 0) state.status = find.query.empty() ? "find 0/0" : "find 0/0: " + find.query;
            else state.status = "find " + std::to_string(std::max(find.current, 0) + 1) + "/" + std::to_string(t) + ": " + find.query;
        }
        if (query_enter) {
            if (find.query.empty()) state.status = "find 0/0";
            else apply_find_step(state, find, text, label, ImGui::GetIO().KeyShift ? -1 : 1, editor_visible);
        } else if (go_next) {
            apply_find_step(state, find, text, label, 1, editor_visible);
        } else if (go_prev) {
            apply_find_step(state, find, text, label, -1, editor_visible);
        }
        const bool zero_state = !find.query.empty() && find.matches.empty();
        if (zero_state ? show_zero_hint : show_normal_hint) {
            ImGui::SameLine(0.0f, gap);
            const float sfs = ui::font_size(ui::small_font());
            ImGui::SetCursorPosY(ImGui::GetCursorPosY() + std::max(0.0f, (row_h - sfs) * 0.5f));
            ui::push_font(ui::small_font());
            if (zero_state) ImGui::TextColored(ui::g_pal.warn, "%s", zero_hint);
            else ImGui::TextDisabled("%s", normal_hint);
            ui::pop_font(ui::small_font());
        }
    }
    if (controls_active) *controls_active = (find.open && query_active) || jump_active;
    ImGui::PopID();
}

void draw_files_tab(AppState& state) {
    if (state.selected < 0) {
        ui::empty_state(tr("Select a mod first", "请先选择模组"), tr("Pick a mod in the left panel to browse and edit its files.", "请先在左侧选择一个模组，再浏览和编辑其文件。"));
        return;
    }
    ImGuiStyle& style = ImGui::GetStyle();
    const float row_x = ImGui::GetCursorScreenPos().x;
    const float row_y = ImGui::GetCursorScreenPos().y;
    const float row_w = ImGui::GetContentRegionAvail().x;
    const float row_h = ImGui::GetFrameHeight();
    const char* open_editor_label = tr("Open in editor", "用编辑器打开");
    const char* refresh_label = tr("Refresh files", "刷新文件");
    const char* open_folder_label = tr("Open folder", "打开目录");
    const float open_editor_w = ui::button_width(open_editor_label);
    const float refresh_w = ui::button_width(refresh_label);
    const float open_folder_w = ui::button_width(open_folder_label);
    const float browse_w = 30.0f;
    const float buttons_w = browse_w + 8.0f + open_editor_w + 8.0f + refresh_w + 8.0f + open_folder_w;
    const float input_w = std::clamp(row_w - buttons_w - 10.0f, 150.0f, 430.0f);
    ImGui::SetCursorScreenPos(ImVec2(row_x, row_y));
    ImGui::SetNextItemWidth(input_w);
    ImGui::InputTextWithHint("##editor-exe", tr("External editor executable (empty = OS default app)", "外部编辑器可执行文件（留空 = 系统默认程序）"), &state.editor);
    // Tracked so Ctrl+Z/Y in the Files tab are not hijacked from this input:
    // the external-editor path field keeps ImGui's own single-line undo.
    state.files_path_active = ImGui::IsItemActive();
    if (ImGui::IsItemHovered()) {
        ImGui::SetTooltip("%s", tr("Optional external editor executable (--editor / RM_WORKBENCH_EDITOR); empty = OS default app for the file type",
                                   "可选的外部编辑器可执行文件（--editor / RM_WORKBENCH_EDITOR）；留空 = 用系统默认程序打开"));
    }
    float bx = row_x + input_w + 6.0f;
    ImGui::SetCursorScreenPos(ImVec2(bx, row_y));
    ImGui::PushStyleVar(ImGuiStyleVar_FramePadding, ImVec2(0, 5));
    if (ImGui::Button("…##pick-editor", ImVec2(browse_w, row_h))) pick_file_target(state, DialogTarget::Editor, state.editor);
    ImGui::PopStyleVar();
    if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", tr("Choose external editor executable", "选择外部编辑器可执行文件"));
    bx += browse_w + 8.0f;
    ImGui::SetCursorScreenPos(ImVec2(bx, row_y));
    if (ui::secondary_button(open_editor_label, ImVec2(open_editor_w, row_h))) {
        if (!state.selected_file.empty()) open_editor(state, fs::u8path(state.mods[state.selected]) / fs::u8path(state.selected_file));
    }
    if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", tr("Open the selected file in the external editor (or OS default app)", "用外部编辑器（或系统默认程序）打开所选文件"));
    bx += open_editor_w + 8.0f;
    ImGui::SetCursorScreenPos(ImVec2(bx, row_y));
    if (ui::secondary_button(refresh_label, ImVec2(refresh_w, row_h))) scan_mod_files(state);
    bx += refresh_w + 8.0f;
    ImGui::SetCursorScreenPos(ImVec2(bx, row_y));
    if (ui::secondary_button(open_folder_label, ImVec2(open_folder_w, row_h))) open_path(state, fs::u8path(state.mods[state.selected]), "mod folder");
    ImGui::SetCursorScreenPos(ImVec2(row_x, row_y + row_h + style.ItemSpacing.y));
    small_hint(tr("Built-in editor: edit/save (explicit Save only; ≤96KB) · Ctrl+Z undo / Ctrl+Y redo · highlight preview: line numbers · switching files discards unsaved edits",
                  "内置编辑器：可编辑/保存文本文件（仅点击保存才写文件；≤96KB）· Ctrl+Z 撤销 / Ctrl+Y 或 Ctrl+Shift+Z 重做 · 高亮预览带行号（Lua/JSON/INI）· 切换文件会丢弃未保存修改"));

    ImGui::PushStyleColor(ImGuiCol_ChildBg, ui::g_pal.panel_alt);
    ImGui::PushStyleVar(ImGuiStyleVar_WindowPadding, ImVec2(8, 8));
    ImGui::BeginChild("files-list", ImVec2(232, 0), ImGuiChildFlags_Borders);
    if (state.mod_files.empty()) {
        ImGui::TextDisabled("%s", tr("no source/data files", "未找到源码/数据文件"));
    }
    int file_index = 0;
    for (const std::string& file : state.mod_files) {
        ImGui::PushID(file_index++);
        const ImVec2 p = ImGui::GetCursorScreenPos();
        const float w = ImGui::GetContentRegionAvail().x;
        const float h = 28.0f;
        ImGui::InvisibleButton("##file-row", ImVec2(w, h));
        const bool hovered = ImGui::IsItemHovered();
        const bool clicked = ImGui::IsItemClicked();
        const bool selected = state.selected_file == file;
        ImDrawList* dl = ImGui::GetWindowDrawList();
        if (selected) {
            dl->AddRectFilled(p, ImVec2(p.x + w, p.y + h), ImGui::GetColorU32(ui::g_pal.row_selected), 7.0f);
            dl->AddRectFilled(ImVec2(p.x + 1.0f, p.y + 6.0f), ImVec2(p.x + 4.0f, p.y + h - 6.0f), ImGui::GetColorU32(ui::g_pal.accent), 1.5f);
        } else if (hovered) {
            dl->AddRectFilled(p, ImVec2(p.x + w, p.y + h), ImGui::GetColorU32(ui::g_pal.row_hover), 7.0f);
        }
        ImFont* tf = ui::tab_font();
        const float fs = ui::font_size(tf);
        const std::string shown = ui::elide_tail(file, std::max(40.0f, w - 18.0f), tf);
        dl->AddText(tf, fs, ImVec2(p.x + 11.0f, p.y + (h - fs) * 0.5f),
                    ImGui::GetColorU32(selected ? ui::g_pal.text : (hovered ? ui::g_pal.text : ui::g_pal.muted)), shown.c_str());
        if (hovered) ImGui::SetTooltip("%s", file.c_str());
        if (clicked) {
            if (state.file_modified) append_log(state, "[files] unsaved edits to " + state.selected_file + " discarded");
            state.selected_file = file;
            load_file_preview(state);
        }
        ImGui::PopID();
    }
    ImGui::EndChild();
    ImGui::PopStyleVar();
    ImGui::PopStyleColor();
    ImGui::SameLine(0.0f, 8.0f);

    ImGui::PushStyleColor(ImGuiCol_ChildBg, ui::g_pal.panel_alt);
    ImGui::PushStyleVar(ImGuiStyleVar_WindowPadding, ImVec2(12, 10));
    ImGui::BeginChild("files-preview", ImVec2(0, 0), ImGuiChildFlags_Borders);
    ImGui::PopStyleVar();
    ImGui::PopStyleColor();
    if (state.selected_file.empty()) {
        ui::empty_state(tr("Select a file", "请选择文件"), tr("Pick a file on the left to preview or edit it.", "在左侧选择一个文件以预览或编辑。"));
        ImGui::EndChild();
        return;
    }
    const std::string file_path = (fs::u8path(state.mods[state.selected]) / fs::u8path(state.selected_file)).u8string();
    {
        const float px = ImGui::GetCursorScreenPos().x;
        const float py = ImGui::GetCursorScreenPos().y;
        const float pw = ImGui::GetContentRegionAvail().x;
        const float ph = ImGui::GetFrameHeight();
        const char* undo_label = tr("Undo", "撤销");
        const char* redo_label = tr("Redo", "重做");
        const char* save_label = tr("Save file", "保存文件");
        const char* reload_label = tr("Reload file", "重新读取");
        const bool text_preview = file_preview_is_text(state);
        const bool can_toggle_preview = state.file_editable || text_preview;
        const char* toggle_label = nullptr;
        if (can_toggle_preview) {
            if (state.file_editable) toggle_label = state.file_highlight_view ? tr("Back to editor", "返回编辑") : tr("Highlight preview", "高亮预览");
            else toggle_label = state.file_highlight_view ? tr("Plain text", "源码文本") : tr("Highlight preview", "高亮预览");
        }
        const float undo_w = ui::button_width(undo_label);
        const float redo_w = ui::button_width(redo_label);
        const float save_w = ui::button_width(save_label);
        const float reload_w = ui::button_width(reload_label);
        const float toggle_w = toggle_label ? ui::button_width(toggle_label) : 0.0f;
        float buttons_w = 0.0f;
        auto add_button = [&](float w) {
            if (w <= 0.0f) return;
            if (buttons_w > 0.0f) buttons_w += 8.0f;
            buttons_w += w;
        };
        if (state.file_editable) {
            add_button(undo_w);
            add_button(redo_w);
        }
        if (toggle_label) add_button(toggle_w);
        if (state.file_editable) {
            add_button(save_w);
            add_button(reload_w);
        }
        if (buttons_w > 0.0f) buttons_w += 12.0f;
        const char* modified_label = tr("modified", "已修改");
        const ImVec2 modified_size = ui::pill_size(modified_label);
        const float mod_w = state.file_modified ? (modified_size.x + 8.0f) : 0.0f;
        const float caption_w = std::max(60.0f, pw - buttons_w - mod_w - 8.0f);
        ImFont* tf = ui::tab_font();
        const float fs = ui::font_size(tf);
        const std::string shown = ui::elide_tail(state.selected_file, caption_w, tf);
        ImDrawList* dl = ImGui::GetWindowDrawList();
        dl->AddText(tf, fs, ImVec2(px, py + (ph - fs) * 0.5f), ImGui::GetColorU32(ui::g_pal.text), shown.c_str());
        ImGui::SetCursorScreenPos(ImVec2(px, py + (ph - fs) * 0.5f));
        ImGui::InvisibleButton("##file-caption", ImVec2(caption_w, fs + 4.0f));
        if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", file_path.c_str());
        if (state.file_modified) {
            ImGui::SetCursorScreenPos(ImVec2(px + std::min(caption_w, ui::text_width(shown.c_str(), tf)) + 8.0f, py + (ph - modified_size.y) * 0.5f));
            ui::pill(modified_label, ui::g_pal.warn, true, tr("Unsaved edits; press Save file (or Ctrl+S) to write them", "有未保存修改；点击「保存文件」（或 Ctrl+S）写回"));
        }
        float bx = px + pw - buttons_w;
        if (state.file_editable) {
            const bool can_undo = state.file_history.can_undo();
            ImGui::SetCursorScreenPos(ImVec2(bx, py));
            ImGui::BeginDisabled(!can_undo);
            if (ui::secondary_button(undo_label, ImVec2(undo_w, ph))) {
                if (file_undo_state(state)) {
                    reload_active_file_input(state);
                    state.status = "undo " + state.selected_file;
                }
            }
            ImGui::EndDisabled();
            if (ImGui::IsItemHovered(ImGuiHoveredFlags_AllowWhenDisabled)) {
                ImGui::SetTooltip("%s", can_undo ? tr("Undo the last edit in this buffer (Ctrl+Z; up to 100 snapshots)",
                                                      "撤销上一步修改（Ctrl+Z；最多保留 100 个快照）")
                                                 : tr("Nothing to undo (Ctrl+Z)", "没有可撤销的修改（Ctrl+Z）"));
            }
            bx += undo_w + 8.0f;
            const bool can_redo = state.file_history.can_redo();
            ImGui::SetCursorScreenPos(ImVec2(bx, py));
            ImGui::BeginDisabled(!can_redo);
            if (ui::secondary_button(redo_label, ImVec2(redo_w, ph))) {
                if (file_redo_state(state)) {
                    reload_active_file_input(state);
                    state.status = "redo " + state.selected_file;
                }
            }
            ImGui::EndDisabled();
            if (ImGui::IsItemHovered(ImGuiHoveredFlags_AllowWhenDisabled)) {
                ImGui::SetTooltip("%s", can_redo ? tr("Redo the last undone edit (Ctrl+Y or Ctrl+Shift+Z)",
                                                      "重做被撤销的修改（Ctrl+Y 或 Ctrl+Shift+Z）")
                                                 : tr("Nothing to redo (Ctrl+Y / Ctrl+Shift+Z)", "没有可重做的修改（Ctrl+Y / Ctrl+Shift+Z）"));
            }
            bx += redo_w + 8.0f;
        }
        if (toggle_label) {
            ImGui::SetCursorScreenPos(ImVec2(bx, py));
            if (ui::secondary_button(toggle_label, ImVec2(toggle_w, ph))) state.file_highlight_view = !state.file_highlight_view;
            const char* toggle_tip = nullptr;
            if (state.file_editable) {
                toggle_tip = state.file_highlight_view
                    ? tr("Return to the plain text editor (buffer and undo history are kept)", "返回纯文本编辑器（缓冲区与撤销历史保留）")
                    : tr("Show a read-only syntax-highlighted preview of the current buffer with line numbers (Lua / JSON / INI; plain fallback; does not save or change the buffer)",
                         "显示当前缓冲区的只读语法高亮预览（含行号；Lua / JSON / INI，其他格式纯文本回退；不保存、不改动缓冲区）");
            } else {
                toggle_tip = state.file_highlight_view
                    ? tr("Switch to the plain read-only text view (no highlighting / line numbers)", "切换为纯文本只读预览（关闭语法高亮与行号）")
                    : tr("Show the read-only syntax-highlighted preview with line numbers (Lua / JSON / INI; plain fallback)", "显示带行号的语法高亮只读预览（Lua / JSON / INI；其他格式纯文本回退）");
            }
            if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", toggle_tip);
            bx += toggle_w + 8.0f;
        }
        if (state.file_editable) {
            ImGui::SetCursorScreenPos(ImVec2(bx, py));
            if (ui::primary_button(save_label, ImVec2(save_w, ph))) save_file(state);
            if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", tr("Write the edited file to disk (Ctrl+S while this tab is active)", "把编辑内容写回文件（本页激活时 Ctrl+S）"));
            bx += save_w + 8.0f;
            ImGui::SetCursorScreenPos(ImVec2(bx, py));
            if (ui::secondary_button(reload_label, ImVec2(reload_w, ph))) load_file_preview(state);
            if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", tr("Re-read the file from disk (discard unsaved edits and reset undo/redo history)", "从磁盘重新读取文件（丢弃未保存修改并重置撤销/重做历史）"));
        }
        ImGui::SetCursorScreenPos(ImVec2(px, py + ph + style.ItemSpacing.y));
        if (state.file_editable) {
            small_hint(tr("Editable text · Ctrl+S saves · Ctrl+Z undo / Ctrl+Y or Ctrl+Shift+Z redo · highlight preview is read-only",
                          "可编辑文本文件 · Ctrl+S 保存 · Ctrl+Z 撤销 / Ctrl+Y 或 Ctrl+Shift+Z 重做 · 高亮预览为当前缓冲区的只读视图（含未保存内容）"));
        } else if (text_preview) {
            small_hint(tr("Read-only (>96KB) · highlighted preview with line numbers; Lua / JSON / INI, plain fallback · edit in the external editor",
                          "只读预览（超过 96KB）· 默认显示带行号的高亮预览；Lua / JSON / INI，其他格式回退纯文本 · 修改请用外部编辑器"));
        } else {
            small_hint(tr("Read-only preview (binary or unreadable file); open with the external editor to change it",
                          "只读预览（二进制或不可读文件）；如需修改请用外部编辑器打开"));
        }
    }
    // Find / jump-to-line / copy controls (always-visible tools row + inline
    // find bar). The editor body starts below; `editor_visible` tells the bar
    // whether a selection request belongs to the editable InputText.
    const bool text_preview = file_preview_is_text(state);
    const bool editor_visible = state.file_editable && !state.file_highlight_view;
    const bool searchable = state.file_editable || text_preview;
    const std::string file_abs = (fs::u8path(state.mods[state.selected]) / fs::u8path(state.selected_file)).u8string();
    draw_editor_find_controls(state, state.file_find, "file", state.selected_file, file_find_text(state), file_copy_text(state), file_abs,
                              editor_visible, searchable, &state.file_controls_active);
    const ImVec2 avail = ImGui::GetContentRegionAvail();
    const float body_h = std::max(80.0f, avail.y - 2.0f);
    if (editor_visible) {
        ImFont* edit_font = state.file_edit.empty() || text_is_ascii(state.file_edit) ? ui::mono_font() : ui::body_font();
        // A pending find/jump selection re-focuses the editor first; the
        // selection is applied through ImGuiInputTextState right below.
        if (state.file_find.select_start >= 0 && !state.file_edit_active) ImGui::SetKeyboardFocusHere();
        ui::push_font(edit_font);
        // The snapshot UndoStack owns undo/redo: ImGui's built-in InputText undo
        // is disabled so Ctrl+Z / Ctrl+Y never act twice (see draw_ui()).
        const bool changed = ImGui::InputTextMultiline("##file-edit", &state.file_edit, ImVec2(-1.0f, body_h), ImGuiInputTextFlags_NoUndoRedo);
        state.file_edit_active = ImGui::IsItemActive();
        state.file_edit_id = ImGui::GetItemID();
        ui::pop_font(edit_font);
        if (changed) file_commit_edit(state);
        apply_pending_editor_selection(state.file_find, state.file_edit_active, state.file_edit_id);
    } else if (state.file_editable || text_preview) {
        state.file_edit_active = false;
        PreviewOverlay overlay;
        overlay.find = &state.file_find;
        // Read-only "源码文本" toggle: plain mode (no gutter / no token colors)
        // shares the match/jump overlay; editable highlight preview keeps tokens.
        overlay.plain = !state.file_editable && !state.file_highlight_view;
        draw_highlighted_preview("file-highlight", state.file_editable ? state.file_edit : state.file_preview, state.selected_file, body_h, overlay);
        // Preview consumed the one-shot scroll requests; the selection request
        // belongs to the editable InputText only.
        state.file_find.scroll_line = -1;
        state.file_find.scroll_to_match = false;
        state.file_find.select_start = -1;
        state.file_find.select_end = -1;
    } else {
        state.file_edit_active = false;
        ascii_code_box("file-preview-box", state.file_preview, body_h);
    }
    ImGui::EndChild();
}

void draw_manifest_tab(AppState& state) {
    if (state.selected < 0) {
        ui::empty_state(tr("Select a mod first", "请先选择模组"),
                        tr("Pick a mod in the left panel, or set the Workspace path above to a runtime_mods folder, a mod directory, or an examples directory.",
                           "请在左侧选择模组；上方「工作区」可填 runtime_mods、单个模组目录或 examples 目录。"));
        return;
    }
    ImGuiStyle& style = ImGui::GetStyle();
    const std::string mod_dir = state.mods[state.selected];
    const std::string mod_ini = (fs::u8path(mod_dir) / "mod.ini").u8string();
    const float row_x = ImGui::GetCursorScreenPos().x;
    const float row_y = ImGui::GetCursorScreenPos().y;
    const float row_w = ImGui::GetContentRegionAvail().x;
    const float row_h = ImGui::GetFrameHeight();
    const char* undo_label = tr("Undo", "撤销");
    const char* redo_label = tr("Redo", "重做");
    const char* save_label = tr("Save mod.ini", "保存 mod.ini");
    const char* reload_label = tr("Reload file", "重新读取");
    const char* open_label = tr("Open folder", "打开目录");
    const char* toggle_label = state.manifest_highlight_view ? tr("Back to editor", "返回编辑") : tr("Highlight preview", "高亮预览");
    const char* modified_label = tr("modified", "已修改");
    const bool dirty = state.manifest_history.dirty();
    const float undo_w = ui::button_width(undo_label);
    const float redo_w = ui::button_width(redo_label);
    const float toggle_w = ui::button_width(toggle_label);
    const float save_w = ui::button_width(save_label);
    const float reload_w = ui::button_width(reload_label);
    const float open_w = ui::button_width(open_label);
    const float buttons_w = undo_w + 8.0f + redo_w + 8.0f + toggle_w + 8.0f + save_w + 8.0f + reload_w + 8.0f + open_w + 12.0f;
    const ImVec2 modified_size = ui::pill_size(modified_label);
    const float mod_w = dirty ? (modified_size.x + 8.0f) : 0.0f;
    // Left: elided path caption (tooltip shows the full path).
    {
        ImFont* mf = ui::mono_font();
        const float fs = ui::font_size(mf);
        const float max_w = std::max(80.0f, row_w - buttons_w - mod_w - 18.0f);
        const std::string shown = ui::elide_head(mod_ini, max_w, mf);
        ImDrawList* dl = ImGui::GetWindowDrawList();
        dl->AddText(mf, fs, ImVec2(row_x, row_y + (row_h - fs) * 0.5f), ImGui::GetColorU32(ui::g_pal.muted), shown.c_str());
        ImGui::SetCursorScreenPos(ImVec2(row_x, row_y + (row_h - fs) * 0.5f));
        ImGui::InvisibleButton("##manifest-path", ImVec2(max_w, fs + 4.0f));
        if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", mod_ini.c_str());
    }
    if (dirty) {
        ImGui::SetCursorScreenPos(ImVec2(row_x + row_w - buttons_w - mod_w, row_y + (row_h - modified_size.y) * 0.5f));
        ui::pill(modified_label, ui::g_pal.warn, true,
                 tr("Unsaved mod.ini edits; press Save mod.ini (or Ctrl+S) to write them", "mod.ini 有未保存修改；点击「保存 mod.ini」（或 Ctrl+S）写回"));
    }
    float bx = row_x + row_w - buttons_w;
    const bool can_undo = state.manifest_history.can_undo();
    ImGui::SetCursorScreenPos(ImVec2(bx, row_y));
    ImGui::BeginDisabled(!can_undo);
    if (ui::secondary_button(undo_label, ImVec2(undo_w, row_h))) {
        if (manifest_undo_state(state)) {
            reload_active_manifest_input(state);
            state.status = "undo mod.ini";
        }
    }
    ImGui::EndDisabled();
    if (ImGui::IsItemHovered(ImGuiHoveredFlags_AllowWhenDisabled)) {
        ImGui::SetTooltip("%s", can_undo ? tr("Undo the last mod.ini edit (Ctrl+Z; up to 100 snapshots)", "撤销上一步 mod.ini 修改（Ctrl+Z；最多保留 100 个快照）")
                                         : tr("Nothing to undo (Ctrl+Z)", "没有可撤销的修改（Ctrl+Z）"));
    }
    bx += undo_w + 8.0f;
    const bool can_redo = state.manifest_history.can_redo();
    ImGui::SetCursorScreenPos(ImVec2(bx, row_y));
    ImGui::BeginDisabled(!can_redo);
    if (ui::secondary_button(redo_label, ImVec2(redo_w, row_h))) {
        if (manifest_redo_state(state)) {
            reload_active_manifest_input(state);
            state.status = "redo mod.ini";
        }
    }
    ImGui::EndDisabled();
    if (ImGui::IsItemHovered(ImGuiHoveredFlags_AllowWhenDisabled)) {
        ImGui::SetTooltip("%s", can_redo ? tr("Redo the last undone mod.ini edit (Ctrl+Y or Ctrl+Shift+Z)", "重做被撤销的 mod.ini 修改（Ctrl+Y 或 Ctrl+Shift+Z）")
                                         : tr("Nothing to redo (Ctrl+Y / Ctrl+Shift+Z)", "没有可重做的修改（Ctrl+Y / Ctrl+Shift+Z）"));
    }
    bx += redo_w + 8.0f;
    ImGui::SetCursorScreenPos(ImVec2(bx, row_y));
    if (ui::secondary_button(toggle_label, ImVec2(toggle_w, row_h))) state.manifest_highlight_view = !state.manifest_highlight_view;
    if (ImGui::IsItemHovered()) {
        ImGui::SetTooltip("%s", state.manifest_highlight_view
                                  ? tr("Return to the plain text editor (buffer and undo history are kept)", "返回纯文本编辑器（缓冲区与撤销历史保留）")
                                  : tr("Show a read-only INI-highlighted preview of mod.ini with line numbers (does not save or change the buffer)",
                                       "显示 mod.ini 的只读 INI 高亮预览（含行号；不保存、不改动缓冲区）"));
    }
    bx += toggle_w + 8.0f;
    ImGui::SetCursorScreenPos(ImVec2(bx, row_y));
    if (ui::primary_button(save_label, ImVec2(save_w, row_h))) save_manifest(state);
    if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", tr("Write mod.ini (Ctrl+S); keeps the undo/redo history", "写回 mod.ini（Ctrl+S）；保留撤销/重做历史"));
    bx += save_w + 8.0f;
    ImGui::SetCursorScreenPos(ImVec2(bx, row_y));
    if (ui::secondary_button(reload_label, ImVec2(reload_w, row_h))) load_manifest(state);
    if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", tr("Reload mod.ini from disk (discard unsaved edits and reset undo/redo history)", "从磁盘重新读取 mod.ini（丢弃未保存修改并重置撤销/重做历史）"));
    bx += reload_w + 8.0f;
    ImGui::SetCursorScreenPos(ImVec2(bx, row_y));
    if (ui::secondary_button(open_label, ImVec2(open_w, row_h))) open_path(state, fs::u8path(mod_dir), "mod folder");
    ImGui::SetCursorScreenPos(ImVec2(row_x, row_y + row_h + style.ItemSpacing.y));
    small_hint(tr("Edit mod.ini · Ctrl+S save · Ctrl+Z undo / Ctrl+Y or Ctrl+Shift+Z redo · F5 reload · Ctrl+Enter check · Ctrl+Shift+Enter inspect · Ctrl+Shift+A audit",
                  "编辑 mod.ini · Ctrl+S 保存 · Ctrl+Z 撤销 / Ctrl+Y 或 Ctrl+Shift+Z 重做 · F5 重载 · Ctrl+Enter 检查 · Ctrl+Shift+Enter 体检 · Ctrl+Shift+A 审计"));
    // Same find / jump / copy controls as the Files pane (always-visible tools
    // row + inline find bar); `editor_visible` = plain mod.ini editor shown.
    const bool manifest_editor_visible = !state.manifest_highlight_view;
    draw_editor_find_controls(state, state.manifest_find, "manifest", "mod.ini", manifest_find_text(state), manifest_copy_text(state), mod_ini,
                              manifest_editor_visible, true, &state.manifest_controls_active);
    const ImVec2 avail = ImGui::GetContentRegionAvail();
    const float body_h = std::max(120.0f, avail.y - 4.0f);
    if (state.manifest_highlight_view) {
        state.manifest_active = false;
        PreviewOverlay overlay;
        overlay.find = &state.manifest_find;
        draw_highlighted_preview("manifest-highlight", state.manifest_text, "mod.ini", body_h, overlay);
        state.manifest_find.scroll_line = -1;
        state.manifest_find.scroll_to_match = false;
        state.manifest_find.select_start = -1;
        state.manifest_find.select_end = -1;
    } else {
        ImFont* edit_font = state.manifest_text.empty() || text_is_ascii(state.manifest_text) ? ui::mono_font() : ui::body_font();
        // Pending find/jump selection: focus the editor first (see Files pane).
        if (state.manifest_find.select_start >= 0 && !state.manifest_active) ImGui::SetKeyboardFocusHere();
        ui::push_font(edit_font);
        // Same snapshot undo/redo contract as the Files editor (built-in ImGui
        // undo disabled; edits are committed below after the widget writes back).
        const bool changed = ImGui::InputTextMultiline("##manifest", &state.manifest_text, ImVec2(-1.0f, body_h), ImGuiInputTextFlags_NoUndoRedo);
        state.manifest_active = ImGui::IsItemActive();
        state.manifest_id = ImGui::GetItemID();
        ui::pop_font(edit_font);
        if (changed) manifest_commit_edit(state);
        apply_pending_editor_selection(state.manifest_find, state.manifest_active, state.manifest_id);
    }
}

void draw_check_tab(AppState& state) {
    if (state.selected < 0) {
        ui::empty_state(tr("Select a mod first", "请先选择模组"), tr("Pick a mod in the left panel to run the SDK check.", "请先在左侧选择一个模组，再运行检查。"));
        return;
    }
    ImGuiStyle& style = ImGui::GetStyle();
    const float row_x = ImGui::GetCursorScreenPos().x;
    const float row_y = ImGui::GetCursorScreenPos().y;
    const float row_h = ImGui::GetFrameHeight();
    const char* run_label = tr("Run check", "运行检查");
    if (ui::primary_button(run_label, ImVec2(ui::button_width(run_label), row_h))) run_check(state);
    ui::toolbar_hint(tr("rmod_check.py · per-target errors/warnings; exit code preserved", "rmod_check.py · 按目标列出错误/警告，保留退出码"));
    ImGui::SetCursorScreenPos(ImVec2(row_x, row_y + row_h + style.ItemSpacing.y));
    if (!state.check_ran) {
        ui::empty_state(tr("Not run yet", "尚未运行检查"),
                        tr("Press Run check to validate the manifest, API names, dependencies and files.", "点击「运行检查」校验清单、API 名称、依赖与文件。"));
        return;
    }
    if (!state.check_result.is_object()) {
        ImGui::TextColored(ui::g_pal.err, "%s", tr("check failed to run; see log.", "检查运行失败，见日志。"));
        return;
    }
    const bool ok = state.check_result.value("ok", false);
    char detail[48];
    std::snprintf(detail, sizeof detail, "returncode=%d", state.check_result.value("returncode", 0));
    status_row(ok ? tr("check OK", "检查通过") : tr("check reported errors", "检查发现错误"), ok ? ui::g_pal.ok : ui::g_pal.err, detail);
    ImGui::Spacing();
    ImGui::BeginChild("check-scroll", ImVec2(0, 0), false);
    const json& results = state.check_result.contains("results") && state.check_result["results"].is_array() ? state.check_result["results"] : json::array();
    if (results.empty()) {
        ui::empty_state(tr("No check results", "没有检查结果"), tr("The CLI returned no per-target results; see the raw output below.", "CLI 未返回按目标的结果；请查看下方原始输出。"));
    }
    int index = 0;
    for (const auto& entry : results) {
        if (!entry.is_object()) continue;
        ImGui::PushID(index++);
        ui::card_begin("result");
        const std::string target = entry.value("target", "");
        if (!target.empty()) {
            ImFont* mf = ui::mono_font();
            const std::string shown = ui::elide_head(target, std::max(80.0f, ImGui::GetContentRegionAvail().x), mf);
            ui::push_font(mf);
            ImGui::TextDisabled("%s", shown.c_str());
            if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", target.c_str());
            ui::pop_font(mf);
        }
        size_t errs = 0;
        size_t warns = 0;
        if (entry.contains("errors") && entry["errors"].is_array()) {
            for (const auto& err : entry["errors"]) {
                if (!err.is_string()) continue;
                ++errs;
                ImGui::PushStyleColor(ImGuiCol_Text, ui::g_pal.err);
                ImGui::TextWrapped("%s: %s", tr("error", "错误"), err.get<std::string>().c_str());
                ImGui::PopStyleColor();
            }
        }
        if (entry.contains("warnings") && entry["warnings"].is_array()) {
            for (const auto& warn : entry["warnings"]) {
                if (!warn.is_string()) continue;
                ++warns;
                ImGui::PushStyleColor(ImGuiCol_Text, ui::g_pal.warn);
                ImGui::TextWrapped("%s: %s", tr("warning", "警告"), warn.get<std::string>().c_str());
                ImGui::PopStyleColor();
            }
        }
        if (errs == 0 && warns == 0) ui::pill(tr("0 errors, 0 warnings", "0 个错误，0 个警告"), ui::g_pal.ok, true);
        if (entry.contains("hints") && !entry["hints"].empty()) {
            ui::section(tr("Suggested fixes", "修复建议"));
            for (const auto& hint : entry["hints"]) {
                if (!hint.is_object()) continue;
                ImGui::PushStyleColor(ImGuiCol_Text, ui::g_pal.info);
                ImGui::TextWrapped("[%s]", hint.value("id", "").c_str());
                ImGui::PopStyleColor();
                ImGui::TextWrapped("%s", hint.value(g_cjk ? "fix" : "fix_en", "").c_str());
            }
        }
        ui::card_end();
        ImGui::PopID();
    }
    if (state.check_result.contains("stdout") && state.check_result["stdout"].is_string() && !state.check_result["stdout"].get<std::string>().empty()) {
        ui::section("rmod_check output");
        ascii_code_box("check-raw", clip_output(state.check_result["stdout"].get<std::string>(), 4000), 120.0f);
    }
    ImGui::EndChild();
}

void draw_inspect_tab(AppState& state) {
    if (state.selected < 0) {
        ui::empty_state(tr("Select a mod first", "请先选择模组"), tr("Pick a mod in the left panel to run inspect.", "请先在左侧选择一个模组，再运行体检。"));
        return;
    }
    ImGuiStyle& style = ImGui::GetStyle();
    const float row_x = ImGui::GetCursorScreenPos().x;
    const float row_y = ImGui::GetCursorScreenPos().y;
    const float row_h = ImGui::GetFrameHeight();
    const char* run_label = tr("Run inspect", "运行体检");
    if (ui::primary_button(run_label, ImVec2(ui::button_width(run_label), row_h))) run_inspect(state);
    ui::toolbar_hint(tr("static only · checks manifest, Lua entry, WASM imports/exports, Native format/symbols; never runs mod code",
                        "纯静态检查 · 清单、Lua 入口、WASM imports/exports、Native 格式/符号；不执行 mod 代码"));
    ImGui::SetCursorScreenPos(ImVec2(row_x, row_y + row_h + style.ItemSpacing.y));
    if (!state.inspect_ran) {
        ui::empty_state(tr("Not run yet", "尚未运行体检"),
                        tr("Press Run inspect to check mod.ini, the Lua entry, WASM imports/exports and Native format/symbols.",
                           "点击「运行体检」检查 mod.ini、Lua 入口、WASM imports/exports 与 Native 格式/符号。"));
        return;
    }
    if (!state.inspect_result.is_object()) {
        ImGui::TextColored(ui::g_pal.err, "%s", tr("inspect failed to run; see log.", "体检运行失败，见日志。"));
        return;
    }
    const bool ok = state.inspect_result.value("ok", false);
    status_row(ok ? tr("inspect OK", "体检通过") : tr("inspect reported errors", "体检发现错误"), ok ? ui::g_pal.ok : ui::g_pal.err);
    ImGui::Spacing();
    ImGui::BeginChild("inspect-scroll", ImVec2(0, 0), false);
    if (state.inspect_result.contains("checks") && state.inspect_result["checks"].is_object()) {
        const auto& checks = state.inspect_result["checks"];
        int index = 0;
        for (auto it = checks.begin(); it != checks.end(); ++it) {
            const std::string kind = it.key();
            const json& info = it.value();
            if (!info.is_object()) continue;
            ui::section(kind.c_str());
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
                ImGui::PushID(index);
                ascii_code_box("inspect-extra", info.dump(2), 110.0f);
                ImGui::PopID();
            }
            ++index;
        }
    }
    if (state.inspect_result.contains("errors") && state.inspect_result["errors"].is_array()) {
        for (const auto& err : state.inspect_result["errors"]) {
            if (!err.is_string()) continue;
            ImGui::PushStyleColor(ImGuiCol_Text, ui::g_pal.err);
            ImGui::TextWrapped("%s: %s", tr("error", "错误"), err.get<std::string>().c_str());
            ImGui::PopStyleColor();
        }
    }
    if (state.inspect_result.contains("warnings") && state.inspect_result["warnings"].is_array()) {
        for (const auto& warn : state.inspect_result["warnings"]) {
            if (!warn.is_string()) continue;
            ImGui::PushStyleColor(ImGuiCol_Text, ui::g_pal.warn);
            ImGui::TextWrapped("%s: %s", tr("warning", "警告"), warn.get<std::string>().c_str());
            ImGui::PopStyleColor();
        }
    }
    ImGui::EndChild();
}

void draw_audit_tab(AppState& state) {
    if (state.selected < 0) {
        ui::empty_state(tr("Select a mod first", "请先选择模组"), tr("Pick a mod in the left panel to run the audit.", "请先在左侧选择一个模组，再运行审计。"));
        return;
    }
    ImGuiStyle& style = ImGui::GetStyle();
    const float row_x = ImGui::GetCursorScreenPos().x;
    const float row_y = ImGui::GetCursorScreenPos().y;
    const float row_h = ImGui::GetFrameHeight();
    const char* run_label = tr("Run audit", "运行审计");
    if (ui::primary_button(run_label, ImVec2(ui::button_width(run_label), row_h))) run_audit(state);
    ui::toolbar_hint(tr("rmod_audit.py · read-only risk report; audit never blocks loading", "rmod_audit.py · 只读风险审计；不阻止加载"));
    ImGui::SetCursorScreenPos(ImVec2(row_x, row_y + row_h + style.ItemSpacing.y));
    if (!state.audit_ran) {
        ui::empty_state(tr("Not run yet", "尚未运行审计"),
                        tr("Press Run audit to list risk levels and source locations (hooks/events/UI/native/patch).",
                           "点击「运行审计」查看风险等级与源码位置（hooks/events/UI/native/patch）。"));
        return;
    }
    if (!state.audit_result.is_array()) {
        ImGui::TextColored(ui::g_pal.err, "%s", tr("audit failed to run; see log.", "审计运行失败，见日志。"));
        return;
    }
    ImGui::BeginChild("audit-scroll", ImVec2(0, 0), false);
    int index = 0;
    for (const auto& entry : state.audit_result) {
        if (!entry.is_object()) continue;
        ImGui::PushID(index++);
        ui::card_begin("audit-entry");
        const std::string id = entry.value("id", "");
        const std::string version = entry.value("version", "");
        const std::string kind = entry.value("kind", "");
        const std::string api = entry.value("api", "");
        const std::string game = entry.value("game", "");
        const std::string risk = entry.value("risk", "?");
        const ImVec4 risk_col = risk == "high" ? ui::g_pal.err : risk == "medium" ? ui::g_pal.warn : risk == "low" ? ui::g_pal.ok : ui::g_pal.muted;
        {
            ui::push_font(ui::bold_font());
            ImGui::TextUnformatted((id + " " + version).c_str());
            ui::pop_font(ui::bold_font());
            ImGui::SameLine(0.0f, 8.0f);
            ui::push_font(ui::small_font());
            ImGui::SetCursorPosY(ImGui::GetCursorPosY() + 3.0f);
            ImGui::TextDisabled("(%s, api %s, game %s)", kind.c_str(), api.c_str(), game.c_str());
            ui::pop_font(ui::small_font());
        }
        ui::pill((std::string(tr("risk", "风险")) + ": " + risk_name(risk)).c_str(), risk_col, true, ("risk=" + risk).c_str());
        if (entry.contains("errors") && entry["errors"].is_array()) {
            for (const auto& err : entry["errors"]) {
                if (!err.is_string()) continue;
                ImGui::PushStyleColor(ImGuiCol_Text, ui::g_pal.err);
                ImGui::TextWrapped("%s: %s", tr("error", "错误"), err.get<std::string>().c_str());
                ImGui::PopStyleColor();
            }
        }
        if (entry.contains("warnings") && entry["warnings"].is_array()) {
            for (const auto& warn : entry["warnings"]) {
                if (!warn.is_string()) continue;
                ImGui::PushStyleColor(ImGuiCol_Text, ui::g_pal.warn);
                ImGui::TextWrapped("%s: %s", tr("warning", "警告"), warn.get<std::string>().c_str());
                ImGui::PopStyleColor();
            }
        }
        if (entry.contains("hits") && entry["hits"].is_object()) {
            ui::push_font(ui::small_font());
            for (auto sev = entry["hits"].begin(); sev != entry["hits"].end(); ++sev) {
                if (!sev.value().is_object()) continue;
                const ImVec4 hit_col = sev.key() == "high" ? ui::g_pal.err : sev.key() == "medium" ? ui::g_pal.warn : ui::g_pal.ok;
                for (auto cat = sev.value().begin(); cat != sev.value().end(); ++cat) {
                    if (!cat.value().is_array()) continue;
                    std::string locs;
                    for (const auto& loc : cat.value()) locs += (locs.empty() ? "" : ", ") + loc.get<std::string>();
                    ImGui::PushStyleColor(ImGuiCol_Text, hit_col);
                    ImGui::TextWrapped("[%s] %s: %s", sev.key().c_str(), cat.key().c_str(), locs.c_str());
                    ImGui::PopStyleColor();
                }
            }
            ui::pop_font(ui::small_font());
        }
        if (entry.contains("files") && entry["files"].is_array()) {
            std::string files;
            for (const auto& f : entry["files"]) files += (files.empty() ? "" : ", ") + f.get<std::string>();
            ui::push_font(ui::small_font());
            ImGui::TextDisabled("%s: %s", tr("files", "文件"), files.c_str());
            ui::pop_font(ui::small_font());
        }
        ui::card_end();
        ImGui::PopID();
        ImGui::Dummy(ImVec2(0.0f, 1.0f));
    }
    ImGui::EndChild();
}

void draw_pack_tab(AppState& state) {
    if (state.selected < 0) {
        ui::empty_state(tr("Select a mod first", "请先选择模组"), tr("Pick a mod in the left panel to pack and verify it.", "请先在左侧选择一个模组，再打包与验签。"));
        return;
    }
    ImGuiStyle& style = ImGui::GetStyle();
    const float row_x = ImGui::GetCursorScreenPos().x;
    const float row_y = ImGui::GetCursorScreenPos().y;
    const float row_w = ImGui::GetContentRegionAvail().x;
    const float row_h = ImGui::GetFrameHeight();
    const char* pack_label = tr("Pack (.rmod)", "打包 (.rmod)");
    const char* verify_label = tr("Verify", "校验");
    const float pack_w = ui::button_width(pack_label);
    const float verify_w = ui::button_width(verify_label);
    const float buttons_w = pack_w + 8.0f + verify_w;
    const float input_w = std::max(200.0f, row_w - buttons_w - 14.0f);
    ImGui::SetCursorScreenPos(ImVec2(row_x, row_y));
    ImGui::SetNextItemWidth(input_w);
    ImGui::InputTextWithHint("##pack-out", tr("Output .rmod path", "输出 .rmod 路径"), &state.pack_out);
    if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", tr("Output .rmod archive path (default rmtool-out/<mod-dir>.rmod); the index section on Release uses its parent folder",
                                                          "输出 .rmod 归档路径（默认 rmtool-out/<模组目录>.rmod）；发布页的索引区块使用其父目录"));
    float bx = row_x + row_w - buttons_w;
    ImGui::SetCursorScreenPos(ImVec2(bx, row_y));
    if (ui::primary_button(pack_label, ImVec2(pack_w, row_h))) run_pack(state, false);
    if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", tr("Pack the selected mod into an .rmod archive via rmtool pack (signed when a signing key is set)",
                                                          "通过 rmtool pack 将所选模组打包为 .rmod 归档（设置签名私钥时为签名归档）"));
    bx += pack_w + 8.0f;
    ImGui::SetCursorScreenPos(ImVec2(bx, row_y));
    if (ui::secondary_button(verify_label, ImVec2(verify_w, row_h))) run_pack(state, true);
    if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", tr("Verify an existing .rmod archive; pass the public key field below for signed archives",
                                                          "校验已有的 .rmod 归档；签名归档需填写下方验签公钥"));
    ImGui::SetCursorScreenPos(ImVec2(row_x, row_y + row_h + style.ItemSpacing.y));

    ui::section(tr("Signing & keys", "签名与密钥"), "ed25519");
    const float browse_w = 30.0f;
    ImGui::SetCursorScreenPos(ImVec2(row_x, ImGui::GetCursorScreenPos().y));
    const float key_w = std::max(180.0f, (row_w - (browse_w + 8.0f) * 2.0f - 14.0f) * 0.5f);
    ImGui::SetNextItemWidth(key_w);
    ImGui::InputTextWithHint("##pack-key", tr("Signing key PEM (optional)", "签名私钥 PEM（可选）"), &state.pack_key);
    if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", tr("Ed25519 private key PEM (--ed25519-key); empty = unsigned archive. Signing needs the Python cryptography package.",
                                                          "Ed25519 私钥 PEM（--ed25519-key）；留空 = 未签名归档。签名需要 Python cryptography 包。"));
    ImGui::SameLine(0.0f, 4.0f);
    ImGui::PushStyleVar(ImGuiStyleVar_FramePadding, ImVec2(0, 5));
    if (ImGui::Button("…##pick-key", ImVec2(browse_w, row_h))) pick_file_target(state, DialogTarget::PackKey, state.pack_key);
    ImGui::PopStyleVar();
    if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", tr("Choose the Ed25519 signing key PEM", "选择 Ed25519 签名私钥 PEM"));
    ImGui::SameLine(0.0f, 10.0f);
    const float pub_x = row_x + key_w + browse_w + 8.0f + 10.0f;
    ImGui::SetCursorScreenPos(ImVec2(pub_x, ImGui::GetCursorScreenPos().y));
    ImGui::SetNextItemWidth(std::max(160.0f, row_w - (pub_x - row_x) - browse_w - 8.0f));
    ImGui::InputTextWithHint("##pack-pub", tr("Public key for verify (optional)", "验签公钥（可选）"), &state.pack_pub);
    if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", tr("Ed25519 public key for Verify and for Release index/install signature checks (--ed25519-pub / --pub)",
                                                          "用于校验以及发布页索引/安装签名验证的 Ed25519 公钥（--ed25519-pub / --pub）"));
    ImGui::SameLine(0.0f, 4.0f);
    ImGui::PushStyleVar(ImGuiStyleVar_FramePadding, ImVec2(0, 5));
    if (ImGui::Button("…##pick-pub", ImVec2(browse_w, row_h))) pick_file_target(state, DialogTarget::PackPub, state.pack_pub);
    ImGui::PopStyleVar();
    if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", tr("Choose the Ed25519 public key file", "选择 Ed25519 公钥文件"));

    const float keygen_w = 180.0f;
    const char* keygen_label = tr("Keygen (ed25519)", "生成密钥 (ed25519)");
    const float keygen_btn_w = ui::button_width(keygen_label);
    const float keygen_x = row_x + keygen_w + 8.0f;
    ImGui::SetCursorScreenPos(ImVec2(row_x, ImGui::GetCursorScreenPos().y + 4.0f));
    ImGui::SetNextItemWidth(keygen_w);
    ImGui::InputTextWithHint("##keygen-dir", tr("Keygen output directory", "密钥生成输出目录"), &state.pack_keygen_dir);
    ImGui::SameLine(0.0f, 8.0f);
    if (ui::secondary_button(keygen_label, ImVec2(keygen_btn_w, row_h))) run_keygen(state);
    if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", tr("Write ed25519.key (private - back it up!) and ed25519.pub into the output directory; the paths are filled on success",
                                                          "在输出目录生成 ed25519.key（私钥，请备份！）与 ed25519.pub；成功后自动填入路径"));
    ui::toolbar_hint(tr("writes ed25519.key (private, back up!) + ed25519.pub; key/pub paths are filled on success",
                        "写入 ed25519.key（私钥，请备份！）+ ed25519.pub；成功后自动填入路径"));
    (void)keygen_x;

    ImGui::Dummy(ImVec2(0.0f, 2.0f));
    if (state.pack_ran) {
        const float h = std::max(100.0f, ImGui::GetContentRegionAvail().y - 2.0f);
        ascii_code_box("pack-output", state.pack_output, h);
    } else {
        ui::empty_state(tr("No output yet", "尚未生成归档"),
                        tr("Pack creates and verifies an .rmod archive through rmtool; nothing is written until you press Pack or Keygen. Signed archives need a signing key and Python cryptography.",
                           "打包会通过 rmtool 生成并校验 .rmod；只有点击「打包」或「生成密钥」才会写文件。签名归档需要签名私钥与 Python cryptography。"));
    }
}

void draw_run_tab(AppState& state) {
    ImGuiStyle& style = ImGui::GetStyle();
    const float row_x = ImGui::GetCursorScreenPos().x;
    const float row_w = ImGui::GetContentRegionAvail().x;
    const float row_h = ImGui::GetFrameHeight();
    const float browse_w = 30.0f;
    auto browse_button = [&](const char* id, float bx, float by, const char* tip, auto&& action) {
        ImGui::SetCursorScreenPos(ImVec2(bx, by));
        ImGui::PushStyleVar(ImGuiStyleVar_FramePadding, ImVec2(0, 5));
        const bool clicked = ImGui::Button(id, ImVec2(browse_w, row_h));
        ImGui::PopStyleVar();
        if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", tip);
        if (clicked) action();
    };

    // Row 1: Relink executable.
    {
        float y = ImGui::GetCursorScreenPos().y;
        const char* launch_label = tr("Launch Relink", "启动 Relink");
        const float launch_w = ui::button_width(launch_label);
        const float input_w = std::max(180.0f, row_w - browse_w - 8.0f - launch_w - 10.0f);
        ImGui::SetCursorScreenPos(ImVec2(row_x, y));
        ImGui::SetNextItemWidth(input_w);
        ImGui::InputTextWithHint("##relink-exe", tr("Relink executable (mhguxx-relink / .exe)", "Relink 可执行文件 (mhguxx-relink / .exe)"), &state.relink_exe);
        if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", tr("Relink executable launched with cwd = Game root; stdout/stderr go to .work/workbench-logs/", "启动的 Relink 可执行文件（工作目录 = 游戏根目录）；stdout/stderr 写入 .work/workbench-logs/"));
        browse_button("…##pick-exe", row_x + input_w + 6.0f, y, tr("Choose Relink executable", "选择 Relink 可执行文件"), [&] { pick_executable(state); });
        ImGui::SetCursorScreenPos(ImVec2(row_x + row_w - launch_w, y));
        if (ui::primary_button(launch_label, ImVec2(launch_w, row_h))) {
            launch_relink(state);
            refresh_run_log(state);
        }
        if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", tr("Launch Relink detached from the game root; logs go to .work/workbench-logs/ (never /tmp); no save edits",
                                                               "从游戏根目录脱离启动 Relink；日志写入 .work/workbench-logs/（不用 /tmp）；不改存档"));
        ImGui::SetCursorScreenPos(ImVec2(row_x, y + row_h + style.ItemSpacing.y));
    }
    // Row 2: Game root.
    {
        float y = ImGui::GetCursorScreenPos().y;
        const char* open_label = tr("Open game folder", "打开游戏目录");
        const float open_w = ui::button_width(open_label);
        const float input_w = std::max(180.0f, row_w - browse_w - 8.0f - open_w - 10.0f);
        ImGui::SetCursorScreenPos(ImVec2(row_x, y));
        ImGui::SetNextItemWidth(input_w);
        if (ImGui::InputTextWithHint("##game-dir", tr("Game root (contains data/ and runtime_mods/)", "游戏根目录（含 data/ 与 runtime_mods/）"), &state.game_dir)) {
            state.overwrite_installed = false;
            state.install_backup.clear();
        }
        if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", tr("Game root containing data/ and runtime_mods/ (default: directory of the Relink executable; --game-dir overrides)",
                                                               "含 data/ 与 runtime_mods/ 的游戏根目录（默认 Relink 可执行文件所在目录；可用 --game-dir 覆盖）"));
        browse_button("…##pick-game", row_x + input_w + 6.0f, y, tr("Choose game root folder", "选择游戏根目录"), [&] { pick_folder(state, DialogTarget::GameDir); });
        ImGui::SetCursorScreenPos(ImVec2(row_x + row_w - open_w, y));
        if (ui::secondary_button(open_label, ImVec2(open_w, row_h))) open_path(state, fs::u8path(state.game_dir), "game folder");
        ImGui::SetCursorScreenPos(ImVec2(row_x, y + row_h + style.ItemSpacing.y));
    }

    // Row 3: Install current mod into <game>/runtime_mods.
    {
        float y = ImGui::GetCursorScreenPos().y;
        ImGui::SetCursorScreenPos(ImVec2(row_x, y + (row_h - ImGui::GetTextLineHeight()) * 0.5f));
        ImGui::Checkbox(tr("Overwrite installed mod", "覆盖已安装模组"), &state.overwrite_installed);
        if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", tr("Replace an existing <game>/runtime_mods/<source-folder>; the previous copy is kept under <game>/.rmworkbench-install-*/previous/ before swapping",
                                                               "覆盖已存在的 <游戏根>/runtime_mods/<源目录>；切换前旧版本保留在 <游戏根>/.rmworkbench-install-*/previous/"));
        const char* install_label = tr("Install selected mod -> runtime_mods", "安装当前模组到 runtime_mods");
        const float install_w = ui::button_width(install_label);
        ImGui::SetCursorScreenPos(ImVec2(row_x + 260.0f, y));
        const bool clicked = state.overwrite_installed ? ui::danger_button(install_label, ImVec2(install_w, row_h))
                                                       : ui::secondary_button(install_label, ImVec2(install_w, row_h));
        if (ImGui::IsItemHovered()) {
            ImGui::SetTooltip("%s", state.overwrite_installed
                                      ? tr("Overwrite is enabled: the existing installed copy is replaced (previous copy kept as backup outside runtime_mods)",
                                           "已勾选覆盖：替换已安装的旧版本（旧版本保留在 runtime_mods 之外的备份目录）")
                                      : tr("Copy the selected mod into <game>/runtime_mods/<source-folder>; overwrite is refused unless Overwrite installed mod is checked",
                                           "复制当前模组到 <游戏根>/runtime_mods/<源目录>；未勾选“覆盖已安装模组”时拒绝覆盖"));
        }
        if (clicked) install_mod(state);
        ImGui::SetCursorScreenPos(ImVec2(row_x, y + row_h + style.ItemSpacing.y));
        small_hint(tr("Restart Relink to load. Replaced mods are kept outside runtime_mods; saves and enabled.txt are untouched.",
                      "重启 Relink 生效。覆盖安装的旧目录保留在 runtime_mods 之外；不改存档与 enabled.txt。"));
        if (!state.install_backup.empty()) {
            small_hint((std::string(tr("Previous mod backup: ", "旧模组备份：")) + state.install_backup).c_str());
        }
        ImGui::Dummy(ImVec2(0.0f, 1.0f));
    }

    // Row 4: Launch log controls + tail viewer.
    {
        float y = ImGui::GetCursorScreenPos().y;
        const char* refresh_label = tr("Refresh log", "刷新日志");
        const char* open_log_label = tr("Open log file", "打开日志文件");
        const char* open_mod_label = tr("Open mod folder", "打开模组目录");
        const float refresh_w = ui::button_width(refresh_label);
        const float open_log_w = ui::button_width(open_log_label);
        const float open_mod_w = ui::button_width(open_mod_label);
        const float buttons_w = refresh_w + 8.0f + open_log_w + 8.0f + open_mod_w;
        const float caption_w = std::max(80.0f, row_w - buttons_w - 14.0f);
        const char* cap_prefix = tr("Last launch log: ", "最近启动日志: ");
        ImFont* mf = ui::mono_font();
        {
            const float fs = ui::font_size(mf);
            const std::string cap = state.run_log_path.empty() ? std::string(tr("(none)", "（无）")) : state.run_log_path;
            const float pre_w = ui::text_width(cap_prefix, mf);
            const std::string shown = ui::elide_head(cap, std::max(20.0f, caption_w - pre_w), mf);
            ImDrawList* dl = ImGui::GetWindowDrawList();
            dl->AddText(mf, fs, ImVec2(row_x, y + (row_h - fs) * 0.5f), ImGui::GetColorU32(ui::g_pal.muted), cap_prefix);
            dl->AddText(mf, fs, ImVec2(row_x + pre_w, y + (row_h - fs) * 0.5f), ImGui::GetColorU32(state.run_log_path.empty() ? ui::g_pal.muted : ui::g_pal.text), shown.c_str());
            if (!state.run_log_path.empty()) {
                ImGui::SetCursorScreenPos(ImVec2(row_x, y));
                ImGui::InvisibleButton("##run-log-path", ImVec2(caption_w, row_h));
                if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", state.run_log_path.c_str());
            }
        }
        float bx = row_x + row_w - buttons_w;
        ImGui::SetCursorScreenPos(ImVec2(bx, y));
        if (ui::secondary_button(refresh_label, ImVec2(refresh_w, row_h))) refresh_run_log(state);
        if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", tr("Read the tail of the last launch log (max 16KB)", "读取最近启动日志尾部（最多 16KB）"));
        bx += refresh_w + 8.0f;
        ImGui::SetCursorScreenPos(ImVec2(bx, y));
        if (ui::secondary_button(open_log_label, ImVec2(open_log_w, row_h)) && !state.run_log_path.empty()) open_path(state, fs::u8path(state.run_log_path), "log file");
        bx += open_log_w + 8.0f;
        ImGui::SetCursorScreenPos(ImVec2(bx, y));
        if (ui::secondary_button(open_mod_label, ImVec2(open_mod_w, row_h)) && state.selected >= 0) open_path(state, fs::u8path(state.mods[state.selected]), "mod folder");
        ImGui::SetCursorScreenPos(ImVec2(row_x, y + row_h + style.ItemSpacing.y));
        ImGui::Checkbox(tr("Auto refresh (0.75s)", "自动刷新 (0.75s)"), &state.auto_refresh_log);
        ui::toolbar_hint(tr("log written under .work/workbench-logs/ (never /tmp); errors/warnings are highlighted", "日志写 .work/workbench-logs/（不用 /tmp）；错误/警告行会高亮"));
        if (state.auto_refresh_log && !state.run_log_path.empty() && ImGui::GetTime() - state.last_log_refresh > 0.75) {
            state.last_log_refresh = ImGui::GetTime();
            refresh_run_log(state);
        }
        ImGui::Dummy(ImVec2(0.0f, 1.0f));
    }

    if (!state.run_ran || state.run_log.empty()) {
        ui::empty_state(tr("No launch log yet", "尚无启动日志"),
                        tr("Launch Relink (or pick a log and press Refresh log) to inspect its stdout/stderr here. Errors are highlighted; the log file is written under .work/workbench-logs/.",
                           "启动 Relink（或刷新日志）后在这里查看 stdout/stderr；错误行会高亮；日志文件写入 .work/workbench-logs/。"));
        return;
    }
    const float body_h = std::max(120.0f, ImGui::GetContentRegionAvail().y - 2.0f);
    ui::box_begin("run-log", body_h, true);
    std::istringstream stream(state.run_log);
    std::string line;
    int lines = 0;
    while (std::getline(stream, line)) {
        ++lines;
        if (lines > 400) {
            ImGui::TextDisabled("... (more lines; see the log file)");
            break;
        }
        if (!line.empty() && line.back() == '\r') line.pop_back();
        const std::string low = lower(line);
        const bool is_error = low.find("error") != std::string::npos || low.find("fatal") != std::string::npos || low.find("failed") != std::string::npos ||
                              low.find("bad-") != std::string::npos || low.find("crash") != std::string::npos ||
                              (low.find("[rm] ") != std::string::npos && low.find("load") != std::string::npos);
        const bool is_warn = !is_error && (low.find("warn") != std::string::npos || low.find("hint") != std::string::npos);
        if (is_error) ImGui::PushStyleColor(ImGuiCol_Text, ui::g_pal.err);
        else if (is_warn) ImGui::PushStyleColor(ImGuiCol_Text, ui::g_pal.warn);
        ImGui::TextUnformatted(line.c_str());
        if (is_error || is_warn) ImGui::PopStyleColor();
    }
    ui::box_end();
}

void draw_builder_tab(AppState& state) {
    small_hint(tr("M3 content builder: generate a Lua content mod (item/armor/weapon/style) via rmtool content new + rmod_check.",
                  "M3 内容构建器：通过 rmtool content new 生成 Lua 内容模组（item/armor/weapon/style）并自动 rmod_check。"));
    ImGui::Dummy(ImVec2(0.0f, 1.0f));
    auto small_label = [](const char* text) {
        ui::push_font(ui::small_font());
        ImGui::SetCursorPosY(ImGui::GetCursorPosY() + (ImGui::GetFrameHeight() - ui::font_size(ui::small_font())) * 0.5f);
        ImGui::TextDisabled("%s", text);
        ui::pop_font(ui::small_font());
    };
    const float row_w = ImGui::GetContentRegionAvail().x;
    const bool is_style = state.builder_type == "style";
    const char* types[] = {"item", "armor", "weapon", "style"};
    int type_index = 0;
    for (int i = 0; i < 4; ++i) if (state.builder_type == types[i]) type_index = i;
    small_label(tr("Type", "类型"));
    ImGui::SameLine(0.0f, 6.0f);
    ImGui::SetNextItemWidth(110);
    if (ImGui::Combo("##builder-type", &type_index, types, 4)) {
        state.builder_type = types[type_index];
        if (state.builder_type == "item") {
            state.builder_native_id = "5301";
            state.builder_name = "My Item";
        } else if (state.builder_type == "armor") {
            state.builder_native_id = "1401";
            state.builder_name = "My Armor";
        } else if (state.builder_type == "weapon") {
            state.builder_native_id = "31001";
            state.builder_name = "My Weapon";
        } else {
            state.builder_name = "My Style";
        }
    }
    ImGui::SameLine(0.0f, 10.0f);
    small_label(tr("Mod ID", "模组 ID"));
    ImGui::SameLine(0.0f, 6.0f);
    ImGui::SetNextItemWidth(190);
    ImGui::InputText("##builder-mod-id", &state.builder_mod_id);
    ImGui::SameLine(0.0f, 10.0f);
    small_label(tr("Native ID", "游戏原生 ID"));
    ImGui::SameLine(0.0f, 6.0f);
    ImGui::SetNextItemWidth(130);
    ImGui::BeginDisabled(is_style);
    ImGui::InputText("##builder-native-id", &state.builder_native_id);
    ImGui::EndDisabled();
    if (is_style && ImGui::IsItemHovered(ImGuiHoveredFlags_AllowWhenDisabled)) {
        ImGui::SetTooltip("%s", tr("Style content has no native game-row ID; --id is omitted (the CLI ignores --id for style).",
                                   "风格内容没有游戏原生行 ID；将省略 --id（CLI 对 style 会忽略 --id）。"));
    }
    ImGui::SameLine(0.0f, 10.0f);
    small_label(tr("Display name", "显示名称"));
    ImGui::SameLine(0.0f, 6.0f);
    ImGui::SetNextItemWidth(std::max(140.0f, ImGui::GetContentRegionAvail().x - 4.0f));
    ImGui::InputText("##builder-name", &state.builder_name);

    // Row 2: description / content key / destination.
    small_label(tr("Description", "描述"));
    ImGui::SameLine(0.0f, 6.0f);
    const float key_w = 170.0f;
    const float dest_w = 210.0f;
    const float desc_w = std::max(160.0f, row_w - (key_w + dest_w) - 110.0f);
    ImGui::SetNextItemWidth(desc_w);
    ImGui::InputTextWithHint("##builder-desc", tr("Description (optional)", "描述（可选）"), &state.builder_description);
    ImGui::SameLine(0.0f, 10.0f);
    small_label(tr("Content key", "内容键"));
    ImGui::SameLine(0.0f, 6.0f);
    ImGui::SetNextItemWidth(key_w);
    ImGui::InputTextWithHint("##builder-key", tr("Content key (optional)", "内容键（可选）"), &state.builder_content_key);
    ImGui::SameLine(0.0f, 10.0f);
    small_label(tr("Destination", "输出目录"));
    ImGui::SameLine(0.0f, 6.0f);
    ImGui::SetNextItemWidth(std::max(120.0f, ImGui::GetContentRegionAvail().x - 4.0f));
    ImGui::InputTextWithHint("##builder-dest", tr("Destination root", "输出目录"), &state.builder_dest);

    // Row 3: localization (`LANG=TEXT` entries separated by ';').  The CLI validates
    // language keys/text and merges the plain Name/Description as en when absent.
    const char* name_loc_label = tr("Name locales", "名称多语言");
    const char* desc_loc_label = tr("Description locales", "描述多语言");
    const float loc_fields_w = std::max(240.0f, row_w - ui::small_width(name_loc_label) - ui::small_width(desc_loc_label) - 24.0f);
    const float name_loc_w = std::max(150.0f, loc_fields_w * 0.48f);
    const float desc_loc_w = std::max(130.0f, loc_fields_w - name_loc_w);
    small_label(name_loc_label);
    ImGui::SameLine(0.0f, 6.0f);
    ImGui::SetNextItemWidth(name_loc_w);
    ImGui::InputTextWithHint("##builder-name-locales", "en=Iron Sword; zh=铁剑", &state.builder_name_locales);
    ImGui::SameLine(0.0f, 10.0f);
    small_label(desc_loc_label);
    ImGui::SameLine(0.0f, 6.0f);
    ImGui::SetNextItemWidth(desc_loc_w);
    ImGui::InputTextWithHint("##builder-desc-locales", "zh=描述; ja=説明", &state.builder_description_locales);
    small_hint(tr("Locales: 'LANG=TEXT' entries separated by ';' (en/es/zh/ko/ja/fr/de/ru); multi-level values are comma lists (e.g. 82,100).",
                  "多语言：'LANG=TEXT' 用分号分隔（en/es/zh/ko/ja/fr/de/ru）；多级数值用逗号分隔（例如 82,100）。"));

    ui::section(tr("Per-type fields", "按类型参数"));
    auto field = [&](const char* label, const char* id, std::string* value, float width, const char* hint = nullptr) {
        small_label(label);
        ImGui::SameLine(0.0f, 6.0f);
        ImGui::SetNextItemWidth(width);
        if (hint && *hint) ImGui::InputTextWithHint(id, hint, value);
        else ImGui::InputText(id, value);
    };
    if (state.builder_type == "item") {
        field(tr("Icon type", "图标类型"), "##builder-icon", &state.builder_icon_type, 110.0f);
        ImGui::SameLine(0.0f, 12.0f);
        field(tr("Rarity", "稀有度"), "##builder-rarity-item", &state.builder_rarity, 100.0f);
        ImGui::SameLine(0.0f, 12.0f);
        field(tr("Sell price", "售价"), "##builder-sell", &state.builder_sell_price, 110.0f);
        ImGui::SameLine(0.0f, 12.0f);
        field(tr("Max carry", "最大携带"), "##builder-carry", &state.builder_max_carry, 110.0f);
    } else if (state.builder_type == "armor") {
        field(tr("Part (0..4)", "部位 (0..4)"), "##builder-part", &state.builder_part, 100.0f);
        ImGui::SameLine(0.0f, 12.0f);
        field(tr("Model ID", "模型 ID"), "##builder-model-armor", &state.builder_model_id, 100.0f);
        ImGui::SameLine(0.0f, 12.0f);
        field(tr("Price", "价格"), "##builder-price-armor", &state.builder_price, 100.0f);
        ImGui::SameLine(0.0f, 12.0f);
        field(tr("Defense (N,N,…)", "防御（N,N,…）"), "##builder-defense", &state.builder_defense, 110.0f, "12,20");
    } else if (state.builder_type == "weapon") {
        static const char* weapon_kinds[] = {"gs", "ls", "sns", "db", "hammer", "hh", "lance", "gl", "sa", "cb", "ig", "lbg", "hbg", "bow"};
        int kind_index = 0;
        for (int i = 0; i < 14; ++i) if (state.builder_weapon_kind == weapon_kinds[i]) kind_index = i;
        small_label(tr("Weapon kind", "武器种类"));
        ImGui::SameLine(0.0f, 6.0f);
        ImGui::SetNextItemWidth(96);
        if (ImGui::Combo("##builder-weapon-kind", &kind_index, weapon_kinds, 14)) state.builder_weapon_kind = weapon_kinds[kind_index];
        ImGui::SameLine(0.0f, 10.0f);
        field(tr("Attack (N,N,…)", "攻击（N,N,…）"), "##builder-attack", &state.builder_attack, 72.0f, "82,100");
        ImGui::SameLine(0.0f, 10.0f);
        field(tr("Kire type (0..163)", "斩味类型 (0..163)"), "##builder-kire", &state.builder_kire_type, 72.0f, "1,2");
        ImGui::SameLine(0.0f, 10.0f);
        field(tr("Kire level (0..12)", "斩味等级 (0..12)"), "##builder-kire-level", &state.builder_kire_level, 64.0f, tr("opt: 0,1", "可选: 0,1"));
        ImGui::SameLine(0.0f, 10.0f);
        field(tr("Slots", "孔位"), "##builder-slots", &state.builder_slots, 60.0f, tr("opt: 1,2", "可选: 1,2"));
        // Row B: affinity / weapon-level defense / model / price / rarity.
        field(tr("Affinity (-100..100)", "会心 (-100..100)"), "##builder-affinity", &state.builder_affinity, 72.0f, tr("opt: 0,10", "可选: 0,10"));
        ImGui::SameLine(0.0f, 10.0f);
        field(tr("Defense (levels)", "防御（多级）"), "##builder-defense-weapon", &state.builder_defense, 72.0f, "12,20");
        ImGui::SameLine(0.0f, 10.0f);
        field(tr("Model ID", "模型 ID"), "##builder-model-weapon", &state.builder_model_id, 64.0f);
        ImGui::SameLine(0.0f, 10.0f);
        field(tr("Price", "价格"), "##builder-price-weapon", &state.builder_price, 64.0f);
        ImGui::SameLine(0.0f, 10.0f);
        field(tr("Rarity (1..11)", "稀有度 (1..11)"), "##builder-rarity-weapon", &state.builder_rarity, 64.0f);
    } else {
        // Style fields (mhgu.style): base/kinds accept CLI values; an empty base
        // omits base and empty kinds means all 14 kinds, so both are always sent.
        field(tr("Base", "基础风格"), "##builder-style-base", &state.builder_style_base, 96.0f, "guild|striker|…|0..5");
        ImGui::SameLine(0.0f, 10.0f);
        field(tr("Kinds", "适用武器"), "##builder-style-kinds", &state.builder_style_kinds, 150.0f, tr("gs,ls,… or 7..21", "gs,ls,… 或 7..21"));
        ImGui::SameLine(0.0f, 10.0f);
        field(tr("Art slots", "狩技槽"), "##builder-style-art-slots", &state.builder_style_art_slots, 56.0f, "0..3");
        ImGui::SameLine(0.0f, 10.0f);
        field(tr("Arts", "狩技 ID"), "##builder-style-arts", &state.builder_style_arts, 100.0f, "1,2");
        ImGui::SameLine(0.0f, 10.0f);
        field(tr("Style ID", "风格 ID"), "##builder-style-id", &state.builder_style_id, 84.0f, "10..65535");
        small_hint(tr("Style: no native ID; empty Base = omit base, empty Kinds = all 14 kinds. A static style still needs a non-native weapon bound with style = \"<content-key>\".",
                      "风格：无原生 ID；基础风格留空=省略 base，适用武器留空=全部 14 种。静态风格仍需在同模组的非 native 武器上绑定 style = \"<内容键>\"。"));
    }
    ImGui::Dummy(ImVec2(0.0f, 1.0f));
    const char* generate_label = tr("Generate content mod", "生成内容模组");
    const char* open_label = tr("Open output folder", "打开输出目录");
    const float generate_w = ui::button_width(generate_label);
    const float open_w = ui::button_width(open_label);
    if (ui::primary_button(generate_label, ImVec2(generate_w, ImGui::GetFrameHeight()))) run_content_builder(state);
    ImGui::SameLine(0.0f, 8.0f);
    if (ui::secondary_button(open_label, ImVec2(open_w, ImGui::GetFrameHeight()))) open_path(state, abs_from_cwd(state.builder_dest), "output folder");
    ui::toolbar_hint(tr("native IDs must not collide with vanilla/other mods; back up saves before testing", "原生 ID 不得与原版/其他模组冲突；测试前备份存档"));
    ImGui::Dummy(ImVec2(0.0f, 1.0f));
    if (state.builder_output.empty()) {
        ui::empty_state(tr("No output yet", "尚未生成内容模组"),
                        tr("Fill the fields and press Generate. Output: <dest>/<mod-id>/ with mod.ini, main.lua, lib/ and README.",
                           "填写参数后点击「生成内容模组」。输出：<dest>/<mod-id>/（mod.ini、main.lua、lib/、README）。"));
    } else {
        const float h = std::max(100.0f, ImGui::GetContentRegionAvail().y - 2.0f);
        ascii_code_box("builder-output", state.builder_output, h);
    }
}

// --------------------------------------------------------------------------- diagnostics tab UI

ImVec4 diag_ok_color(const AppState&) { return ui::g_pal.ok; }
ImVec4 diag_error_color(const AppState&) { return ui::g_pal.err; }
ImVec4 diag_warn_color(const AppState&) { return ui::g_pal.warn; }
ImVec4 diag_info_color(const AppState&) { return ui::g_pal.info; }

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

// Diagnostics > Workspace overview: one batch run of read-only workspace
// diagnostics (list/check/audit/deps/coexist, one subprocess per command) and a
// per-mod summary table.  Every cell is tied to its own command result: a
// failed command is shown as failed and unchecked rows show "—" — nothing is
// reported as OK without a result (truthful partial state).
void draw_overview_section(AppState& state) {
    ImGuiStyle& style = ImGui::GetStyle();
    const OverviewState& ov = state.overview;
    const float row_x = ImGui::GetCursorScreenPos().x;
    const float row_y = ImGui::GetCursorScreenPos().y;
    const float row_h = ImGui::GetFrameHeight();
    const char* refresh_label = tr("Refresh workspace overview", "刷新工作区总览");
    if (ui::primary_button(refresh_label, ImVec2(ui::button_width(refresh_label), row_h))) run_workspace_overview(state);
    if (ImGui::IsItemHovered()) {
        ImGui::SetTooltip("%s", tr("Batch run read-only `rmtool list/check/audit/deps/coexist --json` for the workspace (one subprocess per command; check/audit capped at 250 mods). No mod code runs.",
                                   "批量运行只读 `rmtool list/check/audit/deps/coexist --json`（每个命令一个子进程；check/audit 最多 250 个模组）。不运行模组代码。"));
    }
    ui::toolbar_hint(tr("read-only · list + check + audit + deps + coexist", "只读 · list + check + audit + deps + coexist"));
    ImGui::SetCursorScreenPos(ImVec2(row_x, row_y + row_h + style.ItemSpacing.y));
    ui::path_caption(trim_copy(ov.root.empty() ? state.workspace : ov.root), tr("Workspace: ", "工作区: "));
    if (!ov.ran) {
        ui::empty_state(tr("Overview not run yet", "尚未运行总览"),
                        tr("Press Refresh workspace overview to batch-check every mod: list (id/kind), check, audit, deps (edges/conflicts/advisories/issues) and a coexist summary. Read-only; no mod code runs.",
                           "点击「刷新工作区总览」批量检查全部模组：list（id/kind）、check、audit、deps（依赖边/冲突/advisory/问题）以及 coexist 摘要。只读，不运行模组代码。"));
        return;
    }
    const float gap = 8.0f;
    const float avail_w = std::max(640.0f, ImGui::GetContentRegionAvail().x);
    const float card_w = std::max(118.0f, (avail_w - gap * 4.0f) / 5.0f);

    // ---- stat cards (each reflects its own command state truthfully)
    {
        std::string sub = tr("checked ", "已检查 ") + std::to_string(ov.mods_checked) + "/" + std::to_string(ov.mods_total);
        if (ov.truncated) sub += tr(" · cap ", " · 上限 ") + std::to_string(kOverviewMaxMods);
        if (!ov.list_ok) sub = tr("list failed (scan fallback)", "list 失败（用扫描结果）");
        stat_card("ov-card-mods", tr("Mods", "模组"), std::to_string(ov.mods_total),
                  ov.list_ok || !ov.rows.empty() ? ui::g_pal.info : ui::g_pal.err, sub, card_w);
    }
    ImGui::SameLine(0.0f, gap);
    {
        std::string value;
        std::string sub;
        ImVec4 color = ui::g_pal.ok;
        if (ov.check_skipped) {
            value = "—";
            color = ui::g_pal.muted;
            sub = tr("no mods to check", "没有可检查的模组");
        } else if (!ov.check_ok) {
            value = tr("failed", "失败");
            color = ui::g_pal.err;
            sub = ov.check_error.empty() ? tr("check command failed", "check 命令失败") : ov.check_error;
        } else if (ov.check_errors > 0 || ov.check_warnings > 0) {
            value = std::to_string(ov.check_errors) + tr(" err · ", " 错误 · ") + std::to_string(ov.check_warnings) + tr(" warn", " 警告");
            color = ov.check_errors > 0 ? ui::g_pal.err : ui::g_pal.warn;
            sub = std::to_string(ov.check_mod_errors) + tr(" mod(s) with errors · ", " 个模组有错误 · ") + std::to_string(ov.check_mod_warnings) +
                  tr(" with warnings", " 个有警告");
        } else {
            value = "OK";
            sub = std::to_string(ov.mods_checked) + tr(" mod(s) checked · 0 errors / 0 warnings", " 个模组已检查 · 0 错误/0 警告");
        }
        stat_card("ov-card-check", tr("Check", "检查"), value, color, sub, card_w);
    }
    ImGui::SameLine(0.0f, gap);
    {
        std::string value;
        std::string sub;
        ImVec4 color = ui::g_pal.ok;
        if (ov.audit_skipped) {
            value = "—";
            color = ui::g_pal.muted;
            sub = tr("no mods to audit", "没有可审计的模组");
        } else if (!ov.audit_ok) {
            value = tr("failed", "失败");
            color = ui::g_pal.err;
            sub = ov.audit_error.empty() ? tr("audit command failed", "audit 命令失败") : ov.audit_error;
        } else {
            value = "H " + std::to_string(ov.audit_high) + " · M " + std::to_string(ov.audit_medium) + " · L " + std::to_string(ov.audit_low);
            color = ov.audit_high > 0 ? ui::g_pal.err : (ov.audit_medium > 0 ? ui::g_pal.warn : ui::g_pal.ok);
            sub = tr("hits ", "命中 ") + std::to_string(ov.audit_hits) + tr(" · high/medium/low risk", " · 高/中/低风险");
            if (ov.audit_errors + ov.audit_warnings > 0) {
                sub += tr(" · errors/warnings ", " · 错误/警告 ") + std::to_string(ov.audit_errors) + "/" + std::to_string(ov.audit_warnings);
            }
        }
        stat_card("ov-card-audit", tr("Audit", "审计"), value, color, sub, card_w);
    }
    ImGui::SameLine(0.0f, gap);
    {
        std::string value;
        std::string sub;
        ImVec4 color = ui::g_pal.ok;
        if (ov.deps_skipped) {
            value = "—";
            color = ui::g_pal.muted;
            sub = tr("no mods to analyze", "没有可分析的模组");
        } else if (!ov.deps_ok) {
            value = tr("failed", "失败");
            color = ui::g_pal.err;
            sub = ov.deps_error.empty() ? tr("deps command failed", "deps 命令失败") : ov.deps_error;
        } else {
            const int conflicts = ov.deps_conflicts + ov.deps_soft_conflicts;
            const bool hard = ov.deps_errors > 0 || ov.deps_conflicts > 0;
            const bool advisory = ov.deps_issues > 0 || ov.deps_soft_conflicts > 0;
            value = (hard || advisory) ? (std::to_string(ov.deps_issues) + tr(" issues", " 个问题")) : "OK";
            color = hard ? ui::g_pal.err : (advisory ? ui::g_pal.warn : ui::g_pal.ok);
            sub = tr("edges ", "边 ") + std::to_string(ov.deps_edges) + tr(" · conflicts ", " · 冲突 ") + std::to_string(conflicts) +
                  tr(" · advisories ", " · 建议 ") + std::to_string(ov.deps_advisories);
            if (ov.deps_unattributed > 0) sub += tr(" · unattributed ", " · 未归属 ") + std::to_string(ov.deps_unattributed);
        }
        stat_card("ov-card-deps", tr("Deps", "依赖"), value, color, sub, card_w);
    }
    ImGui::SameLine(0.0f, gap);
    {
        std::string value;
        std::string sub;
        ImVec4 color = ui::g_pal.ok;
        if (!ov.coexist_ok) {
            value = tr("failed", "失败");
            color = ui::g_pal.err;
            sub = ov.coexist_error.empty() ? tr("coexist command failed", "coexist 命令失败") : ov.coexist_error;
        } else {
            value = "RM " + std::to_string(ov.coexist_rm) + " · Forge " + std::to_string(ov.coexist_forge);
            color = ov.coexist_both_present || ov.coexist_legacy > 0 ? ui::g_pal.warn : ui::g_pal.ok;
            sub = ov.coexist_both_present ? tr("both present", "同时存在") : tr("not both present", "未同时存在");
            sub += tr(" · legacy ", " · 旧 SDK ") + std::to_string(ov.coexist_legacy);
            sub += tr(" · warnings ", " · 警告 ") + std::to_string(ov.coexist_warnings);
        }
        stat_card("ov-card-coexist", tr("Coexist", "共存"), value, color, sub, card_w);
    }
    ImGui::Dummy(ImVec2(0.0f, 1.0f));

    if (ov.partial) {
        std::string failed;
        auto add_fail = [&](const char* name, bool ok, bool skipped, const std::string& err) {
            if (ok || skipped) return;
            if (!failed.empty()) failed += " | ";
            failed += name;
            if (!err.empty()) failed += ": " + ui::elide_tail(err, 90.0f, ui::small_font());
        };
        add_fail("list", ov.list_ok, false, ov.list_error);
        add_fail("check", ov.check_ok, ov.check_skipped, ov.check_error);
        add_fail("audit", ov.audit_ok, ov.audit_skipped, ov.audit_error);
        add_fail("deps", ov.deps_ok, ov.deps_skipped, ov.deps_error);
        add_fail("coexist", ov.coexist_ok, false, ov.coexist_error);
        if (ov.truncated) {
            if (!failed.empty()) failed += " | ";
            failed += tr("check/audit cap ", "check/audit 上限 ") + std::to_string(kOverviewMaxMods);
        }
        if (failed.empty()) failed = tr("some rows are missing results", "部分行缺少结果");
        ui::card_begin("overview-partial");
        ImGui::PushStyleColor(ImGuiCol_Text, ui::g_pal.warn);
        ImGui::TextWrapped("%s: %s", tr("Partial overview", "总览部分完成"), failed.c_str());
        ImGui::PopStyleColor();
        ui::push_font(ui::small_font());
        ImGui::TextDisabled("%s", tr("Successful sources still show their counts. Failed commands are marked failed and rows without a result are marked not checked — nothing is reported as OK without a result.",
                                     "成功的来源仍显示计数；失败的命令标记为失败，没有结果的行标记为未检查——没有结果不会被当作 OK。"));
        ui::pop_font(ui::small_font());
        ui::card_end();
        ImGui::Dummy(ImVec2(0.0f, 1.0f));
    }
    small_hint(tr("Click a mod id to select it in the sidebar. failed = command failed; — = not checked. Read-only; no mod code runs.",
                  "点击模组 ID 可在左侧选中；失败 = 命令失败；— = 未检查。只读，不运行模组代码。"));
    if (ov.rows.empty()) {
        ui::empty_state(tr("No mods in the workspace", "工作区没有模组"),
                        tr("No mod.ini files were found. Add a mod, change Workspace and press Reload, then refresh the overview.",
                           "未找到 mod.ini。请添加模组、修改「工作区」并点击「重新加载」，然后刷新总览。"));
        return;
    }

    // ---- per-mod table (scrolls inside the remaining height)
    const ImGuiTableFlags table_flags = ImGuiTableFlags_RowBg | ImGuiTableFlags_BordersInnerV | ImGuiTableFlags_BordersInnerH |
                                        ImGuiTableFlags_ScrollY | ImGuiTableFlags_Resizable;
    const float table_h = std::max(120.0f, ImGui::GetContentRegionAvail().y - 2.0f);
    if (!ImGui::BeginTable("overview-table", 5, table_flags, ImVec2(0.0f, table_h))) return;
    ImGui::TableSetupScrollFreeze(0, 1);
    ImGui::TableSetupColumn(tr("Mod", "模组"), ImGuiTableColumnFlags_WidthStretch, 1.55f);
    ImGui::TableSetupColumn(tr("Kind", "类型"), ImGuiTableColumnFlags_WidthFixed, 64.0f);
    ImGui::TableSetupColumn(tr("Check", "检查"), ImGuiTableColumnFlags_WidthFixed, 128.0f);
    ImGui::TableSetupColumn(tr("Audit", "审计"), ImGuiTableColumnFlags_WidthFixed, 160.0f);
    ImGui::TableSetupColumn(tr("Deps e/c/a/i", "依赖 边/冲突/建议/问题"), ImGuiTableColumnFlags_WidthStretch, 1.9f);
    ImGui::TableHeadersRow();
    for (size_t index = 0; index < ov.rows.size(); ++index) {
        const OverviewRow& row = ov.rows[index];
        ImGui::PushID(static_cast<int>(index));
        ImGui::TableNextRow();
        // --- Mod: id is a selectable that selects the mod in the sidebar; name follows muted.
        if (ImGui::TableNextColumn()) {
            const bool selected = state.selected >= 0 && state.selected < static_cast<int>(state.mods.size()) &&
                                  same_path(state.mods[state.selected], row.path);
            ui::push_font(ui::bold_font());
            if (ImGui::Selectable(row.id.empty() ? "(unknown)" : row.id.c_str(), selected)) {
                if (select_mod_by_path(state, row.path)) {
                    state.status = "selected " + row.id;
                    append_log(state, "[overview] selected " + row.id);
                } else {
                    append_log(state, "[overview] '" + row.id + "' is listed by rmtool list but not in the workspace scan; reload the workspace to select it");
                }
            }
            ui::pop_font(ui::bold_font());
            if (ImGui::IsItemHovered()) {
                ImGui::SetTooltip("%s\n%s", row.path.c_str(), tr("Click to select this mod in the sidebar", "点击在左侧选中该模组"));
            }
            if (!row.name.empty() && row.name != row.id) {
                ImGui::SameLine(0.0f, 6.0f);
                const float avail = std::max(20.0f, ImGui::GetContentRegionAvail().x);
                const std::string shown = ui::elide_tail(row.name, avail, ui::small_font());
                ImGui::SetCursorPosY(ImGui::GetCursorPosY() + 4.0f);
                ui::push_font(ui::small_font());
                ImGui::TextDisabled("%s", shown.c_str());
                if (ImGui::IsItemHovered() && shown != row.name) ImGui::SetTooltip("%s", row.name.c_str());
                ui::pop_font(ui::small_font());
            }
        }
        // --- Kind
        if (ImGui::TableNextColumn()) ui::pill(row.kind.empty() ? "?" : row.kind.c_str(), ui::kind_color(row.kind.empty() ? "unknown" : row.kind), true);
        // --- Check
        {
            std::string pill;
            std::string detail;
            std::string tip;
            ImVec4 color = ui::g_pal.muted;
            if (row.check_failed) {
                pill = tr("failed", "失败");
                color = ui::g_pal.err;
                detail = tr("command failed", "命令失败");
                tip = tr("check command failed; see the log", "check 命令失败；见日志");
            } else if (!row.check_ran) {
                pill = "—";
                detail = tr("not checked", "未检查");
                tip = tr("not checked (overview cap or missing result)", "未检查（总览上限或缺少结果）");
            } else {
                tip = "check: errors=" + std::to_string(row.check_errors) + " warnings=" + std::to_string(row.check_warnings);
                if (row.check_errors > 0) {
                    pill = std::to_string(row.check_errors) + tr(" err", " 错误");
                    color = ui::g_pal.err;
                    if (row.check_warnings > 0) detail = std::to_string(row.check_warnings) + tr(" warn", " 警告");
                } else if (row.check_warnings > 0) {
                    pill = std::to_string(row.check_warnings) + tr(" warn", " 警告");
                    color = ui::g_pal.warn;
                } else {
                    pill = "OK";
                    color = ui::g_pal.ok;
                }
            }
            table_pill_cell(pill.c_str(), color, detail, tip.c_str());
        }
        // --- Audit
        {
            std::string pill;
            std::string detail;
            std::string tip;
            ImVec4 color = ui::g_pal.muted;
            if (row.audit_failed) {
                pill = tr("failed", "失败");
                color = ui::g_pal.err;
                detail = tr("command failed", "命令失败");
                tip = tr("audit command failed; see the log", "audit 命令失败；见日志");
            } else if (!row.audit_ran) {
                pill = "—";
                detail = tr("not checked", "未检查");
                tip = tr("not checked (overview cap or missing result)", "未检查（总览上限或缺少结果）");
            } else {
                const std::string risk = row.audit_risk;
                pill = std::string(tr("risk", "风险")) + " " + risk_name(risk);
                color = risk == "high" ? ui::g_pal.err : (risk == "medium" ? ui::g_pal.warn : (risk == "low" ? ui::g_pal.ok : ui::g_pal.muted));
                detail = std::to_string(row.audit_hits) + tr(" hits", " 命中");
                if (row.audit_errors + row.audit_warnings > 0) {
                    detail += " · " + std::to_string(row.audit_errors) + tr(" err", " 错误") + " " + std::to_string(row.audit_warnings) + tr(" warn", " 警告");
                }
                tip = "audit: risk=" + risk + " hits=" + std::to_string(row.audit_hits) + " errors=" + std::to_string(row.audit_errors) +
                      " warnings=" + std::to_string(row.audit_warnings);
            }
            table_pill_cell(pill.c_str(), color, detail, tip.c_str());
        }
        // --- Deps (edges / conflicts / advisories / issues; all attributed from the workspace deps report)
        {
            std::string pill;
            std::string detail;
            std::string tip;
            ImVec4 color = ui::g_pal.muted;
            if (row.deps_failed) {
                pill = tr("failed", "失败");
                color = ui::g_pal.err;
                detail = tr("command failed", "命令失败");
                tip = tr("deps command failed; see the log", "deps 命令失败；见日志");
            } else if (!row.deps_ran) {
                pill = "—";
                detail = tr("not checked", "未检查");
                tip = tr("not checked (overview cap or missing result)", "未检查（总览上限或缺少结果）");
            } else {
                const bool hard = row.deps_issue_errors > 0 || row.deps_conflicts > 0;
                const bool advisory = row.deps_issue_warnings > 0 || row.deps_soft_conflicts > 0;
                pill = hard ? tr("issues", "问题") : (advisory ? tr("advisory", "提示") : "OK");
                color = hard ? ui::g_pal.err : (advisory ? ui::g_pal.warn : ui::g_pal.ok);
                detail = tr("e ", "边 ") + std::to_string(row.deps_edges) + tr(" · c ", " · 冲突 ") +
                         std::to_string(row.deps_conflicts + row.deps_soft_conflicts) + tr(" · a ", " · 建议 ") +
                         std::to_string(row.deps_advisories) + tr(" · i ", " · 问题 ") + std::to_string(row.deps_issues);
                tip = "deps: edges=" + std::to_string(row.deps_edges) + " conflicts=" + std::to_string(row.deps_conflicts) +
                      " soft_conflicts=" + std::to_string(row.deps_soft_conflicts) + " advisories=" + std::to_string(row.deps_advisories) +
                      " issues=" + std::to_string(row.deps_issues) + " (errors=" + std::to_string(row.deps_issue_errors) +
                      ", warnings=" + std::to_string(row.deps_issue_warnings) + ")";
            }
            table_pill_cell(pill.c_str(), color, detail, tip.c_str());
        }
        ImGui::PopID();
    }
    ImGui::EndTable();
}

void draw_selected_mod_diagnostics(AppState& state) {
    if (state.selected < 0 || state.selected >= static_cast<int>(state.mods.size())) {
        ui::empty_state(tr("Select a mod first", "请先选择模组"), tr("Pick a mod in the left panel to run diagnostics for it.", "请先在左侧选择一个模组，再运行诊断。"));
        return;
    }
    const std::string mod = state.mods[state.selected];
    // Clear + refresh on selection: load_manifest() resets the diagnostics state,
    // so opening/reopening this tab for a mod runs all three sections once.
    if (state.diag_mod != mod) run_all_diagnostics(state);

    ImGuiStyle& style = ImGui::GetStyle();
    const float row_x = ImGui::GetCursorScreenPos().x;
    const float row_y = ImGui::GetCursorScreenPos().y;
    const float row_h = ImGui::GetFrameHeight();
    const char* refresh_label = tr("Refresh all diagnostics", "刷新全部诊断");
    if (ui::primary_button(refresh_label, ImVec2(ui::button_width(refresh_label), row_h))) run_all_diagnostics(state);
    if (ImGui::IsItemHovered()) {
        ImGui::SetTooltip("%s", tr("Re-run explain --check, locale report and deps for this mod (read-only; only the locale write button writes files)",
                                   "重新运行当前模组的 explain --check、locale report 与 deps（只读；只有本地化写入按钮会写文件）"));
    }
    ui::toolbar_hint(tr("read-only except Fill missing keys (write) · re-runs explain --check, locale report and deps",
                        "除「补全缺失键（写入）」外均为只读 · 重跑 explain --check、locale report 与 deps"));
    ImGui::SetCursorScreenPos(ImVec2(row_x, row_y + row_h + style.ItemSpacing.y));
    ui::path_caption(mod, tr("Selected mod: ", "当前模组: "));
    ImGui::Dummy(ImVec2(0.0f, 1.0f));
    ImGui::BeginChild("diag-scroll", ImVec2(0, 0), false);

    // ---- Explain check -----------------------------------------------------
    ui::section(tr("Explain check", "错误解释"), "rmtool explain --check");
    {
        const char* run_label = tr("Run explain check", "运行错误解释");
        const float bh = ImGui::GetFrameHeight();
        if (ui::secondary_button(run_label, ImVec2(ui::button_width(run_label), bh))) run_explain_check(state);
        ui::toolbar_hint(tr("rmod_check errors/warnings -> topics with cause/fix/see", "rmod_check 错误/警告 -> 主题（cause/fix/see）"));
    }
    if (!state.explain_ran) {
        ui::empty_state(tr("Not run yet", "尚未运行"), tr("Press Run explain check to map rmod_check errors/warnings to explain topics.", "点击「运行错误解释」把 rmod_check 错误/警告映射到 explain 主题。"));
    } else if (!state.explain_result.is_object()) {
        ImGui::TextColored(diag_error_color(state), "%s", tr("explain failed to run; see log.", "explain 运行失败，见日志。"));
        if (!state.explain_error.empty()) ImGui::TextWrapped("%s", cli_error_summary(state.explain_error).c_str());
    } else {
        const bool ok = state.explain_result.value("ok", false);
        const int rc = state.explain_result.value("returncode", 0);
        char detail[48];
        std::snprintf(detail, sizeof detail, "returncode=%d", rc);
        status_row(ok ? tr("explain check OK", "explain 检查通过") : tr("explain found errors", "explain 检查发现错误"),
                   ok ? diag_ok_color(state) : diag_error_color(state), detail);
        if (state.explain_result.contains("results") && state.explain_result["results"].is_array()) {
            for (const auto& entry : state.explain_result["results"]) {
                if (!entry.is_object()) continue;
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
                if (n_errors == 0 && n_warnings == 0) ui::pill(tr("0 errors, 0 warnings", "0 个错误，0 个警告"), ui::g_pal.ok, true);
            }
        }
    }

    // ---- Locale report + explicit fill ------------------------------------
    ui::section(tr("Locale report", "本地化报告"), "rmtool locale report / fill");
    const size_t additions = diagnostic_additions(state);
    const bool dirty = state.file_modified && state.selected_file.rfind("locales/", 0) == 0;
    const char* popup = tr("Confirm missing keys", "确认补全缺失键");
    {
        const float bh = ImGui::GetFrameHeight();
        const char* run_label = tr("Run locale report", "运行本地化报告");
        const char* dry_label = tr("Fill dry-run", "补全预览（dry-run）");
        const char* write_label = tr("Fill missing keys (write)", "补全缺失键（写入）");
        if (ui::secondary_button(run_label, ImVec2(ui::button_width(run_label), bh))) run_locale_report(state);
        ImGui::SameLine(0.0f, 8.0f);
        if (ui::secondary_button(dry_label, ImVec2(ui::button_width(dry_label), bh))) run_locale_fill(state, false);
        if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", tr("Plan missing locale keys from the reference language; writes nothing", "预览从参考语言补齐缺失键的计划；不写文件"));
        ImGui::SameLine(0.0f, 8.0f);
        ImGui::BeginDisabled(!additions || dirty);
        if (ui::primary_button(write_label, ImVec2(ui::button_width(write_label), bh))) ImGui::OpenPopup(popup);
        ImGui::EndDisabled();
        if (ImGui::IsItemHovered(ImGuiHoveredFlags_AllowWhenDisabled)) {
            ImGui::SetTooltip("%s", (!additions || dirty)
                                      ? tr("Needs a Fill dry-run with planned additions and no unsaved locale edits", "需要先「补全预览」得到待补键，且没有未保存的语言文件修改")
                                      : tr("Write the previewed additions from en.ini to existing language files (confirm in the dialog; save/reload pending locale edits first)",
                                           "把预览的 en.ini 缺失键写入现有语言文件（需在弹窗确认；请先保存/重读未保存的语言文件修改）"));
        }
    }
    if (ImGui::BeginPopupModal(popup, nullptr, ImGuiWindowFlags_AlwaysAutoResize)) {
        ImGui::PushTextWrapPos(460);
        ImGui::TextWrapped("%s", mod.c_str());
        ImGui::TextWrapped(tr("Copy %zu missing value(s) from en.ini to existing languages? Review and translate them afterwards.",
                              "从 en.ini 向现有语言文件补齐 %zu 个值。写入后仍需翻译。"), additions);
        ImGui::PopTextWrapPos();
        if (ui::secondary_button(tr("Cancel", "取消"))) ImGui::CloseCurrentPopup();
        ImGui::SameLine();
        ImGui::BeginDisabled(!additions || dirty);
        if (ui::primary_button(tr("Write files", "确认写入"))) {
            run_locale_fill(state, true);
            ImGui::CloseCurrentPopup();
        }
        ImGui::EndDisabled();
        ImGui::EndPopup();
    }
    if (dirty) ImGui::TextColored(diag_warn_color(state), "%s", tr("Save or reload your locale edits in Files first.", "请先在源码页保存或重读语言文件。"));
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
            status_row(summary, write ? (changed ? diag_ok_color(state) : diag_warn_color(state)) : diag_info_color(state));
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
        small_hint(tr("Not run yet.", "尚未运行。"));
    } else if (!state.locale_report.is_object()) {
        ImGui::TextColored(diag_error_color(state), "%s",
                           tr("locale report failed (no locales/ directory or CLI error); see log.", "本地化报告失败（缺少 locales/ 目录或 CLI 错误），见日志。"));
        if (!state.locale_error.empty()) ImGui::TextWrapped("%s", cli_error_summary(state.locale_error).c_str());
    } else {
        const bool ok = state.locale_report.value("ok", false);
        status_row(ok ? tr("locale report OK", "本地化报告通过") : tr("locale report found issues", "本地化报告发现问题"),
                   ok ? diag_ok_color(state) : diag_error_color(state));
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
    ui::section(tr("Dependencies", "依赖分析"), "rmtool deps");
    {
        const float bh = ImGui::GetFrameHeight();
        const char* run_label = tr("Run deps", "运行依赖分析");
        if (ui::secondary_button(run_label, ImVec2(ui::button_width(run_label), bh))) run_deps_check(state);
        ui::toolbar_hint(tr("mods, load order, edges, conflicts, advisories and issues", "模组、加载顺序、依赖边、冲突、advisory 提示与问题"));
    }
    if (!state.deps_ran) {
        ui::empty_state(tr("Not run yet", "尚未运行"), tr("Press Run deps to trace the selected mod and its sibling dependencies.", "点击「运行依赖分析」检查所选模组及其同级依赖。"));
    } else if (!state.deps_result.is_object()) {
        ImGui::TextColored(diag_error_color(state), "%s",
                           state.deps_available ? tr("deps failed; see log.", "deps 运行失败，见日志。")
                                                : tr("deps command unavailable (rmtool deps is not wired in this CLI yet); see log.",
                                                     "deps 命令不可用（本 CLI 尚未接入 rmtool deps）；见日志。"));
        if (!state.deps_error.empty()) ImGui::TextWrapped("%s", cli_error_summary(state.deps_error).c_str());
    } else {
        const json& deps = state.deps_result;
        const bool ok = json_bool(deps, "ok", false);
        status_row(ok ? tr("deps OK", "依赖检查通过") : tr("deps found issues", "依赖发现问题"), ok ? diag_ok_color(state) : diag_error_color(state));
        const std::string target = json_string(deps, "target");
        if (!target.empty() && target != mod) ui::path_caption(target, tr("Target: ", "目标: "));
        // Alias-resolved edges/conflicts/advisories carry `alias: true` and
        // `providers: [{id, version}]`; show them inline so the new
        // provides/alias tiers are visible in the panel.
        auto alias_suffix = [&](const json& item) {
            std::string suffix;
            if (json_bool(item, "alias", false)) {
                suffix += tr(" (alias", "（别名");
                if (item.contains("providers") && item["providers"].is_array() && !item["providers"].empty()) {
                    std::string ps;
                    for (const auto& provider : item["providers"]) {
                        if (!provider.is_object()) continue;
                        const std::string pid = json_string(provider, "id");
                        if (pid.empty()) continue;
                        if (!ps.empty()) ps += ", ";
                        ps += pid;
                        const std::string pver = json_string(provider, "version");
                        if (!pver.empty()) ps += "@" + pver;
                    }
                    if (!ps.empty()) suffix += " -> " + ps;
                }
                suffix += ")";
            }
            return suffix;
        };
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
                if (mod_entry.contains("provides") && mod_entry["provides"].is_array() && !mod_entry["provides"].empty()) {
                    mod_list += " " + std::string(tr("provides", "提供")) + " " + join_string_array(mod_entry["provides"], ", ");
                }
            }
            if (!mod_list.empty()) ImGui::TextWrapped("%s (%zu): %s", tr("mods", "模组"), deps["mods"].size(), mod_list.c_str());
        }
        if (deps.contains("aliases") && deps["aliases"].is_object() && !deps["aliases"].empty()) {
            std::string aliases;
            for (auto it = deps["aliases"].begin(); it != deps["aliases"].end(); ++it) {
                if (!aliases.empty()) aliases += "; ";
                aliases += it.key() + " -> " + join_string_array(it.value(), ", ");
            }
            ImGui::TextWrapped("%s: %s", tr("aliases", "别名"), aliases.c_str());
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
        const bool no_soft = !deps.contains("soft_conflicts") || !deps["soft_conflicts"].is_array() || deps["soft_conflicts"].empty();
        const bool no_advisories = !deps.contains("advisories") || !deps["advisories"].is_array() || deps["advisories"].empty();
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
        if (no_conflicts && no_soft) add_empty_bit("conflicts: none", "冲突：无");
        if (no_advisories) add_empty_bit("advisories: none", "advisory：无");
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
                line += alias_suffix(edge);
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
                line += alias_suffix(conflict);
                ImGui::PushStyleColor(ImGuiCol_Text, is_conflict ? diag_error_color(state) : diag_warn_color(state));
                ImGui::TextWrapped("%s", line.c_str());
                ImGui::PopStyleColor();
            }
        }
        if (!no_soft) {
            ImGui::TextDisabled("%s:", tr("soft conflicts (advisory)", "软冲突（advisory）"));
            for (const auto& conflict : deps["soft_conflicts"]) {
                if (!conflict.is_object()) continue;
                const std::string from = json_string(conflict, "from");
                const std::string to = json_string(conflict, "to");
                const std::string range = json_string(conflict, "range");
                const bool installed = json_bool(conflict, "installed", false);
                const bool is_conflict = json_bool(conflict, "conflict", installed);
                std::string line = "  " + from + " vs " + to;
                if (!range.empty()) line += " [" + range + "]";
                line += is_conflict ? tr(" SOFT-CONFLICT (warning)", " 软冲突（警告）") : tr(" (not installed)", "（未安装）");
                if (installed) {
                    const std::string version = json_string(conflict, "installed_version");
                    if (!version.empty()) line += " @" + version;
                }
                line += alias_suffix(conflict);
                ImGui::PushStyleColor(ImGuiCol_Text, is_conflict ? diag_warn_color(state) : diag_ok_color(state));
                ImGui::TextWrapped("%s", line.c_str());
                ImGui::PopStyleColor();
            }
        }
        if (!no_advisories) {
            ImGui::TextDisabled("%s:", tr("advisories (recommends / suggests)", "advisory 建议（recommends / suggests）"));
            for (const auto& adv : deps["advisories"]) {
                if (!adv.is_object()) continue;
                const std::string from = json_string(adv, "from");
                const std::string to = json_string(adv, "to");
                const std::string range = json_string(adv, "range");
                const std::string tier = json_string(adv, "tier", "recommends");
                const bool installed = json_bool(adv, "installed", false);
                const bool satisfied = json_bool(adv, "satisfied", installed);
                std::string line = "  " + from + " " + tier + " " + to;
                if (!range.empty()) line += " [" + range + "]";
                if (satisfied) line += " OK";
                else line += installed ? " UNSAT" : " MISSING";
                const std::string version = json_string(adv, "installed_version");
                if (!version.empty()) line += " @" + version;
                line += alias_suffix(adv);
                const std::string issue = json_string(adv, "issue");
                if (!issue.empty()) line += " - " + issue;
                ImGui::PushStyleColor(ImGuiCol_Text, satisfied ? diag_ok_color(state) : diag_warn_color(state));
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

// Diagnostics tab shell: two sub-pages — per-mod diagnostics (default when a mod
// is selected, same auto-run behavior as before) and the workspace overview
// (`--overview` forces it on the first frame).  No SetSelected is passed every
// frame: the only forced selection is the one-shot `diag_overview_force` flag,
// so clicking between sub-tabs works normally.
void draw_diagnostics_tab(AppState& state) {
    const bool has_mod = state.selected >= 0 && state.selected < static_cast<int>(state.mods.size());
    if (!has_mod) state.diag_page = 0;
    if (!ImGui::BeginTabBar("diagnostics-pages")) return;
    if (has_mod && ImGui::BeginTabItem(tr("Mod diagnostics", "当前模组诊断"))) {
        // While --overview forces the overview sub-tab on the first frame, do
        // not auto-run the per-mod diagnostics for the initially selected mod.
        if (!state.diag_overview_force) {
            state.diag_page = 1;
            draw_selected_mod_diagnostics(state);
        }
        ImGui::EndTabItem();
    }
    if (ImGui::BeginTabItem(tr("Workspace overview", "工作区总览"), nullptr,
                            state.diag_overview_force ? ImGuiTabItemFlags_SetSelected : 0)) {
        state.diag_overview_force = false;
        state.diag_page = 0;
        draw_overview_section(state);
        ImGui::EndTabItem();
    }
    ImGui::EndTabBar();
}

// --------------------------------------------------------------------------- coexist tab UI (read-only Forge/RM scan)

std::string coexist_forge_type_label(const std::string& type) {
    if (type == "nro") return tr("NRO plugin", "NRO 插件");
    if (type == "mods-dir") return tr("mods/ layout", "mods/ 布局");
    if (type == "plugins-dir") return tr("plugins/ dir", "plugins/ 目录");
    if (type == "forge-dir") return tr("forge/ dir", "forge/ 目录");
    if (type == "launcher-metadata") return tr("launcher meta", "启动器元数据");
    return type.empty() ? "?" : type;
}

// Legacy mhgu-sdk content plugin NROs from a coexist report (exact basenames
// mhgu-sdk.nro / mhgu_sdk_runtime.nro; the CLI already emits the advisory
// warning — this drives the legacy flag column and the advice card).
std::vector<std::string> coexist_legacy_paths(const json& report) {
    std::vector<std::string> out;
    if (!report.is_object() || !report.contains("forge") || !report["forge"].is_object()) return out;
    for (const auto& artifact : json_array_field(report["forge"], "artifacts")) {
        if (!artifact.is_object()) continue;
        const std::string path = json_string(artifact, "path");
        if (is_legacy_sdk_nro(path)) out.push_back(path);
    }
    return out;
}

void draw_coexist_tab(AppState& state) {
    // Lazy auto-scan on first visit and after a workspace reload (scan_mods
    // resets coexist_ran): read-only, one fast CLI call.  The Scan button
    // re-runs it on demand.
    if (!state.coexist_ran) run_coexist_scan(state);
    ImGuiStyle& style = ImGui::GetStyle();
    const float row_x = ImGui::GetCursorScreenPos().x;
    const float row_y = ImGui::GetCursorScreenPos().y;
    const float row_h = ImGui::GetFrameHeight();
    const char* scan_label = tr("Scan coexistence", "扫描共存");
    if (ui::primary_button(scan_label, ImVec2(ui::button_width(scan_label), row_h))) run_coexist_scan(state);
    if (ImGui::IsItemHovered()) {
        ImGui::SetTooltip("%s", tr("Read-only scan of the workspace root: RM mods vs Forge artifacts (.nro / mods / plugins / forge* / recomplauncher.json) + legacy mhgu-sdk plugin flags. No writes, no loading, no execution, no Forge validation.",
                                   "对工作区根目录做只读扫描：RM 模组 vs Forge 产物（.nro / mods / plugins / forge* / recomplauncher.json）以及旧 mhgu-sdk 插件标记。不写入、不加载、不执行、不验证 Forge。"));
    }
    ui::toolbar_hint(tr("read-only · never writes, loads, executes or validates Forge artifacts", "只读 · 不写入、不加载、不执行、不验证 Forge 产物"));
    ImGui::SetCursorScreenPos(ImVec2(row_x, row_y + row_h + style.ItemSpacing.y));
    ui::path_caption(trim_copy(state.coexist_root.empty() ? state.workspace : state.coexist_root), tr("Scan root: ", "扫描根目录: "));
    if (!state.coexist_ran) {
        ui::empty_state(tr("Coexistence scan not run yet", "尚未运行共存扫描"),
                        tr("Press Scan coexistence to detect RM mods (mod.ini) and legacy Forge artifacts under the workspace root using `rmtool coexist --json`. Read-only advisory hints only; Forge and RM are independent loaders.",
                           "点击「扫描共存」使用 `rmtool coexist --json` 检测工作区根目录下的 RM 模组（mod.ini）与旧 Forge 产物。仅提供只读提示；Forge 与 RM 是两套独立加载器。"));
        return;
    }
    const json& report = state.coexist_result;
    const bool ok = report.is_object() && json_bool(report, "ok", false);
    if (!ok) {
        ui::section(tr("Scan failed", "扫描失败"));
        const std::string message =
            state.coexist_error.empty()
                ? (state.coexist_available ? tr("coexist scan failed; see log.", "共存扫描失败，见日志。")
                                           : tr("coexist command unavailable (rmtool coexist is not wired in this CLI); see log.", "coexist 命令不可用（本 CLI 尚未接入 rmtool coexist）；见日志。"))
                : state.coexist_error;
        // The JSON error report repeats the CLI's "rmtool: error: ..." line in
        // errors[]; print it once (errors first, fallback to the summary).
        bool message_shown = false;
        for (const auto& item : json_array_field(report, "errors")) {
            if (!item.is_string()) continue;
            const std::string entry = item.get<std::string>();
            if (entry == message) message_shown = true;
            ImGui::PushStyleColor(ImGuiCol_Text, ui::g_pal.err);
            ImGui::TextWrapped("%s: %s", tr("error", "错误"), entry.c_str());
            ImGui::PopStyleColor();
        }
        if (!message_shown && !message.empty()) {
            ImGui::PushStyleColor(ImGuiCol_Text, ui::g_pal.err);
            ImGui::TextWrapped("%s", message.c_str());
            ImGui::PopStyleColor();
        }
        if (!state.coexist_output.empty()) {
            ui::section("rmtool coexist output");
            ascii_code_box("coexist-raw", state.coexist_output, 140.0f);
        }
        return;
    }
    const json empty_obj = json::object();
    const json& rm = report.contains("rm") && report["rm"].is_object() ? report["rm"] : empty_obj;
    const json& forge = report.contains("forge") && report["forge"].is_object() ? report["forge"] : empty_obj;
    const json& rm_mods = json_array_field(rm, "mods");
    const json& artifacts = json_array_field(forge, "artifacts");
    const json& warnings = json_array_field(report, "warnings");
    const json& errors = json_array_field(report, "errors");
    const int rm_count = rm.contains("count") && rm["count"].is_number_integer() ? rm["count"].get<int>() : static_cast<int>(rm_mods.size());
    const int forge_count = forge.contains("count") && forge["count"].is_number_integer() ? forge["count"].get<int>() : static_cast<int>(artifacts.size());
    const bool both = json_bool(report, "both_present", false);
    const std::vector<std::string> legacy_paths = coexist_legacy_paths(report);
    int launcher_count = 0;
    int presence_count = 0;
    for (const auto& artifact : artifacts) {
        if (!artifact.is_object()) continue;
        if (json_string(artifact, "type") == "launcher-metadata") ++launcher_count;
        else ++presence_count;
    }
    int legacy_warnings = 0;
    for (const auto& item : warnings) {
        if (item.is_string() && coexist_warning_is_legacy(item.get<std::string>())) ++legacy_warnings;
    }
    const bool legacy = !legacy_paths.empty() || legacy_warnings > 0;
    // Display paths relative to the scan root (full absolute path in tooltips)
    // so the narrow artifact/path columns stay readable.
    const std::string scan_root = comparison_path(state.coexist_root.empty() ? state.workspace : state.coexist_root);
    auto rel_path = [&](const std::string& path) -> std::string {
        const std::string p = comparison_path(path);
        if (scan_root.empty() || p.empty() || p == scan_root) return path;
        std::string prefix = scan_root;
        if (prefix.back() != '/') prefix += '/';
        if (p.size() > prefix.size() && p.compare(0, prefix.size(), prefix) == 0) return p.substr(prefix.size());
        return path;
    };

    // ---- summary cards
    const float gap = 8.0f;
    const float avail_w = std::max(640.0f, ImGui::GetContentRegionAvail().x);
    const float card_w = std::max(118.0f, (avail_w - gap * 4.0f) / 5.0f);
    stat_card("coexist-stat-rm", tr("RM mods", "RM 模组"), std::to_string(rm_count), ui::g_pal.info, tr("folders with mod.ini", "带 mod.ini 的模组"), card_w);
    ImGui::SameLine(0.0f, gap);
    {
        std::string sub = tr("layout/plugins ", "布局/插件 ") + std::to_string(presence_count);
        if (launcher_count > 0) sub += tr(" + launcher ", " + 启动器 ") + std::to_string(launcher_count);
        stat_card("coexist-stat-forge", tr("Forge artifacts", "Forge 产物"), std::to_string(forge_count), ui::g_pal.violet, sub, card_w);
    }
    ImGui::SameLine(0.0f, gap);
    stat_card("coexist-stat-both", tr("Both present", "同时存在"), both ? tr("yes", "是") : tr("no", "否"), both ? ui::g_pal.warn : ui::g_pal.ok,
              both ? tr("review conflicts manually", "请人工复核冲突") : tr("no dual-loader overlap", "未同时检测到两套加载器"), card_w);
    ImGui::SameLine(0.0f, gap);
    stat_card("coexist-stat-legacy", tr("Legacy mhgu-sdk", "旧 mhgu-sdk 插件"), std::to_string(legacy_paths.size()),
              legacy ? ui::g_pal.warn : ui::g_pal.ok, legacy ? tr("see advice below", "见下方提示") : tr("none detected", "未检测到"), card_w);
    ImGui::SameLine(0.0f, gap);
    stat_card("coexist-stat-warnings", tr("Warnings", "警告"), std::to_string(warnings.size()), warnings.empty() ? ui::g_pal.ok : ui::g_pal.warn,
              warnings.empty() ? tr("none", "无") : (both ? tr("both loaders + hints", "双加载器 + 提示") : tr("advisory only", "仅提示")), card_w);
    ImGui::Dummy(ImVec2(0.0f, 1.0f));

    // ---- both-present state (+ read-only note)
    if (both) {
        ui::card_begin("coexist-both");
        ui::push_font(ui::bold_font());
        ImGui::PushStyleColor(ImGuiCol_Text, ui::g_pal.warn);
        ImGui::TextUnformatted(tr("RM and Forge artifacts are both present", "RM 与 Forge 产物同时存在"));
        ImGui::PopStyleColor();
        ui::pop_font(ui::bold_font());
        ui::push_font(ui::small_font());
        ImGui::TextWrapped("%s", tr("The two loaders coexist independently; the same hook point, UI/input, or content ID may be touched twice — review conflicts manually. RM rm.hook / REPLACE / AROUND / patch_* and Forge detours are not bridged; prefer one owner per feature.",
                                    "两套加载器独立共存；同一 hook 点、UI/输入或内容 ID 可能被触碰两次 → 请人工复核冲突。rm.hook / REPLACE / AROUND / patch_* 与 Forge detours 不桥接；优先单一功能归属。"));
        ImGui::TextDisabled("%s", tr("Read-only presence scan only: Forge artifacts are detected, not validated, loaded or modified; no Forge code is included.",
                                    "仅只读存在性扫描：不验证、不加载、不修改 Forge 产物；不包含任何 Forge 代码。"));
        ui::pop_font(ui::small_font());
        ui::card_end();
    } else {
        const bool no_rm = rm_count == 0;
        const bool no_forge = artifacts.empty();
        const std::string status =
            no_rm && no_forge
                ? tr("No Runtime Mods (mod.ini) or Forge plugin/mod artifacts detected under the scan root.", "扫描根目录下未检测到 RM 模组（mod.ini）或 Forge 插件/模组产物。")
                : (no_forge ? tr("RM-only workspace: no Forge artifacts detected (RM and Forge are independent loaders).", "仅检测到 RM 模组：未检测到 Forge 产物（RM 与 Forge 是两套独立加载器）。")
                            : tr("Forge-only workspace: no RM mods (mod.ini) detected.", "仅检测到 Forge 产物：未检测到 RM 模组（mod.ini）。"));
        ui::card_begin("coexist-both");
        ui::push_font(ui::small_font());
        ImGui::PushStyleColor(ImGuiCol_Text, no_rm && no_forge ? ui::g_pal.warn : ui::g_pal.ok);
        ImGui::TextWrapped("%s", status.c_str());
        ImGui::PopStyleColor();
        ImGui::TextDisabled("%s", tr("Read-only: detects presence only; never writes, loads, executes or validates Forge artifacts.",
                                    "只读：仅检测存在，不写入、不加载、不执行、不验证 Forge 产物。"));
        ui::pop_font(ui::small_font());
        ui::card_end();
    }
    ImGui::Dummy(ImVec2(0.0f, 1.0f));

    // ---- two-column body: RM mods + legacy/advice | Forge artifacts + warnings
    const ImGuiTableFlags table_flags = ImGuiTableFlags_RowBg | ImGuiTableFlags_BordersInnerV | ImGuiTableFlags_BordersInnerH |
                                        ImGuiTableFlags_ScrollY | ImGuiTableFlags_Resizable;
    const float col_gap = 10.0f;
    const float total_w = std::max(640.0f, ImGui::GetContentRegionAvail().x);
    const float col_h = std::max(200.0f, ImGui::GetContentRegionAvail().y - 2.0f);
    const float left_w = std::max(300.0f, (total_w - col_gap) * 0.42f);
    const float right_w = std::max(280.0f, total_w - left_w - col_gap);

    ImGui::BeginChild("coexist-col-left", ImVec2(left_w, col_h), false);
    {
        ui::section(tr("RM mods", "RM 模组"), "mod.ini");
        if (rm_mods.empty()) {
            ui::push_font(ui::small_font());
            ImGui::TextDisabled("%s", tr("No RM mods (mod.ini) found.", "未找到 RM 模组（mod.ini）。"));
            ui::pop_font(ui::small_font());
        } else {
            const float table_h = std::max(64.0f, std::min(140.0f, 38.0f + static_cast<float>(rm_mods.size()) * 26.0f));
            if (ImGui::BeginTable("coexist-rm-table", 3, table_flags, ImVec2(0.0f, table_h))) {
                ImGui::TableSetupScrollFreeze(0, 1);
                ImGui::TableSetupColumn(tr("ID", "ID"), ImGuiTableColumnFlags_WidthFixed, 120.0f);
                ImGui::TableSetupColumn(tr("Kind", "类型"), ImGuiTableColumnFlags_WidthFixed, 62.0f);
                ImGui::TableSetupColumn(tr("Path", "路径"), ImGuiTableColumnFlags_WidthStretch);
                ImGui::TableHeadersRow();
                for (const auto& mod : rm_mods) {
                    if (!mod.is_object()) continue;
                    ImGui::TableNextRow();
                    if (ImGui::TableNextColumn()) {
                        const std::string id = json_string(mod, "id");
                        const std::string shown = ui::elide_tail(id.empty() ? "?" : id, std::max(20.0f, ImGui::GetContentRegionAvail().x), ui::small_font());
                        ui::push_font(ui::small_font());
                        ImGui::TextUnformatted(shown.c_str());
                        if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", id.c_str());
                        ui::pop_font(ui::small_font());
                    }
                    if (ImGui::TableNextColumn()) {
                        const std::string kind = json_string(mod, "kind", "?");
                        ui::pill(kind.c_str(), ui::kind_color(kind), true);
                    }
                    if (ImGui::TableNextColumn()) {
                        const std::string path = json_string(mod, "path");
                        const std::string shown = ui::elide_head(rel_path(path), std::max(60.0f, ImGui::GetContentRegionAvail().x), ui::mono_font());
                        ui::push_font(ui::mono_font());
                        ImGui::TextUnformatted(shown.c_str());
                        if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", path.c_str());
                        ui::pop_font(ui::mono_font());
                    }
                }
                ImGui::EndTable();
            }
        }
        ImGui::Dummy(ImVec2(0.0f, 1.0f));

        ui::section(tr("Legacy mhgu-sdk content plugins", "旧 mhgu-sdk 内容插件"), tr("advisory only", "仅提示"));
        ui::card_begin("coexist-legacy");
        if (legacy) {
            ui::push_font(ui::small_font());
            ImGui::PushStyleColor(ImGuiCol_Text, ui::g_pal.warn);
            ImGui::TextWrapped("%s (%d)", tr("Legacy mhgu-sdk content plugin detected", "检测到旧 mhgu-sdk 内容插件"), static_cast<int>(legacy_paths.size()));
            ImGui::PopStyleColor();
            ui::pop_font(ui::small_font());
            ui::push_font(ui::mono_font());
            for (const auto& path : legacy_paths) {
                const std::string shown = ui::elide_head(rel_path(path), std::max(80.0f, ImGui::GetContentRegionAvail().x - 6.0f), ui::mono_font());
                ImGui::TextUnformatted(shown.c_str());
                if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", path.c_str());
            }
            ui::pop_font(ui::mono_font());
            ui::push_font(ui::small_font());
            ImGui::PushStyleColor(ImGuiCol_Text, ui::g_pal.warn);
            ImGui::TextWrapped("%s", tr("Legacy mhgu-sdk content and RM registrations share the same GU tables; a later conflicting ID in the same table is rejected.",
                                        "旧 mhgu-sdk 内容与 RM 注册共享同一批 GU 表；同表后写入的冲突 ID 会被拒绝。"));
            ImGui::PopStyleColor();
            ImGui::TextWrapped("%s", tr("Use distinct content IDs, and back up the entire save directory before switching or mixing modes.",
                                        "请使用不同的内容 ID，并在切换/混用模式前备份整个存档目录。"));
            ImGui::TextDisabled("%s", "docs/FORGE-COEXISTENCE.md §2 · docs/RUNTIME-MODS-API.md §5.3.8");
            ui::pop_font(ui::small_font());
        } else {
            ui::push_font(ui::small_font());
            ImGui::PushStyleColor(ImGuiCol_Text, ui::g_pal.ok);
            ImGui::TextWrapped("%s", tr("No legacy mhgu-sdk content plugin (mhgu-sdk.nro / mhgu_sdk_runtime.nro) detected under the scan root.",
                                        "扫描根目录下未检测到旧 mhgu-sdk 内容插件（mhgu-sdk.nro / mhgu_sdk_runtime.nro）。"));
            ImGui::PopStyleColor();
            ui::pop_font(ui::small_font());
        }
        ui::card_end();
    }
    ImGui::EndChild();
    ImGui::SameLine(0.0f, col_gap);

    ImGui::BeginChild("coexist-col-right", ImVec2(right_w, col_h), false);
    {
        ui::section(tr("Forge artifacts", "Forge 产物"), tr("presence only", "仅检测存在"));
        if (artifacts.empty()) {
            ui::push_font(ui::small_font());
            ImGui::TextDisabled("%s", tr("No Forge artifacts found.", "未找到 Forge 产物。"));
            ui::pop_font(ui::small_font());
        } else {
            const float table_h = std::max(80.0f, std::min(214.0f, 38.0f + static_cast<float>(artifacts.size()) * 25.0f));
            if (ImGui::BeginTable("coexist-forge-table", 3, table_flags, ImVec2(0.0f, table_h))) {
                ImGui::TableSetupScrollFreeze(0, 1);
                ImGui::TableSetupColumn(tr("Type", "类型"), ImGuiTableColumnFlags_WidthFixed, 104.0f);
                ImGui::TableSetupColumn(tr("Flag", "标记"), ImGuiTableColumnFlags_WidthFixed, 128.0f);
                ImGui::TableSetupColumn(tr("Path", "路径"), ImGuiTableColumnFlags_WidthStretch);
                ImGui::TableHeadersRow();
                for (const auto& artifact : artifacts) {
                    if (!artifact.is_object()) continue;
                    const std::string type = json_string(artifact, "type");
                    const std::string path = json_string(artifact, "path");
                    ImGui::TableNextRow();
                    table_text_cell(coexist_forge_type_label(type), type.c_str());
                    if (ImGui::TableNextColumn()) {
                        if (is_legacy_sdk_nro(path)) {
                            ui::pill(tr("legacy mhgu-sdk", "旧 mhgu-sdk"), ui::g_pal.warn, true,
                                     tr("Known legacy mhgu-sdk content plugin NRO (mhgu-sdk.nro / mhgu_sdk_runtime.nro); see the legacy advice",
                                        "已知旧 mhgu-sdk 内容插件 NRO（mhgu-sdk.nro / mhgu_sdk_runtime.nro）；见旧 SDK 提示"));
                        } else if (type == "launcher-metadata") {
                            ui::push_font(ui::small_font());
                            ImGui::TextDisabled("%s", tr("metadata", "元数据"));
                            ui::pop_font(ui::small_font());
                        } else if (path_inside_any(path, rm_mods)) {
                            ui::pill(tr("in RM mod", "位于 RM 模组"), ui::g_pal.info, true,
                                     tr("Artifact is inside an RM mod directory (possibly a scoped companion or bundled asset); still counted for both_present",
                                        "产物位于 RM 模组目录内（可能是 scoped 伴随或打包资源）；仍计入 both_present"));
                        } else {
                            ui::push_font(ui::small_font());
                            ImGui::TextDisabled("—");
                            ui::pop_font(ui::small_font());
                        }
                    }
                    if (ImGui::TableNextColumn()) {
                        const std::string shown = ui::elide_head(rel_path(path), std::max(60.0f, ImGui::GetContentRegionAvail().x), ui::mono_font());
                        ui::push_font(ui::mono_font());
                        ImGui::TextUnformatted(shown.c_str());
                        if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", path.c_str());
                        ui::pop_font(ui::mono_font());
                    }
                }
                ImGui::EndTable();
            }
        }
        ImGui::Dummy(ImVec2(0.0f, 1.0f));

        ui::section(tr("Warnings", "警告"), "warnings[]");
        const float warn_h = std::max(64.0f, ImGui::GetContentRegionAvail().y - 4.0f);
        ImGui::BeginChild("coexist-warnings", ImVec2(0.0f, warn_h), false);
        if (errors.empty() && warnings.empty()) {
            ui::push_font(ui::small_font());
            ImGui::PushStyleColor(ImGuiCol_Text, ui::g_pal.ok);
            ImGui::TextUnformatted(tr("No warnings.", "无警告。"));
            ImGui::PopStyleColor();
            ui::pop_font(ui::small_font());
        } else {
            ui::push_font(ui::small_font());
            for (const auto& item : errors) {
                if (!item.is_string()) continue;
                ImGui::PushStyleColor(ImGuiCol_Text, ui::g_pal.err);
                ImGui::TextWrapped("%s: %s", tr("error", "错误"), item.get<std::string>().c_str());
                ImGui::PopStyleColor();
            }
            for (const auto& item : warnings) {
                if (!item.is_string()) continue;
                ImGui::PushStyleColor(ImGuiCol_Text, ui::g_pal.warn);
                ImGui::TextWrapped("%s: %s", tr("warning", "警告"), item.get<std::string>().c_str());
                ImGui::PopStyleColor();
            }
            ui::pop_font(ui::small_font());
        }
        ImGui::EndChild();
    }
    ImGui::EndChild();
}

// --------------------------------------------------------------------------- Load plan: dependency graph view

ImVec4 graph_mix(const ImVec4& a, const ImVec4& b, float t) {
    return ImVec4(a.x + (b.x - a.x) * t, a.y + (b.y - a.y) * t, a.z + (b.z - a.z) * t, a.w + (b.w - a.w) * t);
}

const char* graph_kind_name(depgraph::EdgeKind kind) {
    switch (kind) {
        case depgraph::EdgeKind::Required: return tr("required", "必需");
        case depgraph::EdgeKind::Optional: return tr("optional", "可选");
        case depgraph::EdgeKind::Conflict: return tr("conflict", "冲突");
        case depgraph::EdgeKind::SoftConflict: return tr("soft conflict", "软冲突");
        case depgraph::EdgeKind::Recommends: return tr("recommends", "推荐");
        case depgraph::EdgeKind::Suggests: return tr("suggests", "建议");
        case depgraph::EdgeKind::LoadOrder: return tr("load order", "加载顺序");
    }
    return "relation";
}

// Visual encoding for one edge: colour + line pattern.  The same function feeds
// the canvas, the legend and the tooltips, so the legend is always truthful.
struct GraphEdgeStyle {
    ImVec4 color;
    float width = 1.8f;
    float dash_on = 0.0f;   // 0 = solid
    float dash_off = 0.0f;
    ImVec4 label_color;
};

GraphEdgeStyle graph_edge_style(const depgraph::Edge& edge, bool highlighted) {
    using depgraph::EdgeKind;
    GraphEdgeStyle style;
    const bool alias = edge.alias_resolved || !edge.alias.empty();
    switch (edge.kind) {
        case EdgeKind::Required:
            if (!edge.satisfied) {
                style.color = ui::g_pal.err;
                style.width = 2.2f;
                if (alias) { style.dash_on = 7.0f; style.dash_off = 4.5f; }
            } else if (alias) {
                style.color = ui::g_pal.info;
                style.width = 1.9f;
                style.dash_on = 7.0f;
                style.dash_off = 4.5f;
            } else {
                style.color = ui::alpha(ui::g_pal.text, 0.62f);
                style.width = 1.8f;
            }
            break;
        case EdgeKind::Optional:
            style.color = edge.satisfied ? ui::g_pal.info : ui::g_pal.warn;
            style.width = edge.satisfied ? 1.8f : 2.0f;
            if (alias) { style.dash_on = 7.0f; style.dash_off = 4.5f; }
            else { style.dash_on = 2.0f; style.dash_off = 4.5f; }
            break;
        case EdgeKind::Conflict:
            style.color = ui::g_pal.err;
            style.width = 2.4f;
            break;
        case EdgeKind::SoftConflict:
            style.color = ui::g_pal.warn;
            style.width = 1.9f;
            style.dash_on = 6.0f;
            style.dash_off = 4.0f;
            break;
        case EdgeKind::Recommends:
            style.color = ui::g_pal.violet;
            style.width = 1.6f;
            if (alias) { style.dash_on = 6.0f; style.dash_off = 4.0f; }
            else { style.dash_on = 2.0f; style.dash_off = 4.5f; }
            break;
        case EdgeKind::Suggests:
            style.color = ui::g_pal.muted;
            style.width = 1.4f;
            if (alias) { style.dash_on = 6.0f; style.dash_off = 4.0f; }
            else { style.dash_on = 2.0f; style.dash_off = 4.5f; }
            break;
        case EdgeKind::LoadOrder:
            style.color = edge.satisfied ? ui::g_pal.muted : ui::g_pal.warn;
            style.width = 1.4f;
            style.dash_on = 9.0f;
            style.dash_off = 5.0f;
            break;
    }
    if (edge.cycle) {
        style.color = ui::g_pal.err;
        style.width = 2.5f;
        style.dash_on = 0.0f;
        style.dash_off = 0.0f;
    }
    if (highlighted) {
        style.width += 0.7f;
        style.color = ui::alpha(graph_mix(style.color, ui::g_pal.text, 0.18f), 1.0f);
    }
    style.label_color = graph_mix(style.color, ui::g_pal.text, 0.22f);
    if (edge.cycle) style.label_color = ui::g_pal.err;
    return style;
}

std::vector<ImVec2> graph_round_rect_points(const ImVec2& a, const ImVec2& b, float radius) {
    std::vector<ImVec2> points;
    const float r = std::max(0.0f, std::min(radius, std::min(b.x - a.x, b.y - a.y) * 0.5f));
    const float pi = 3.14159265358979f;
    auto arc = [&](float cx, float cy, float start, float end) {
        for (int i = 0; i <= 5; ++i) {
            const float t = start + (end - start) * static_cast<float>(i) / 5.0f;
            points.push_back(ImVec2(cx + std::cos(t) * r, cy + std::sin(t) * r));
        }
    };
    arc(a.x + r, a.y + r, pi, pi * 1.5f);
    arc(b.x - r, a.y + r, pi * 1.5f, pi * 2.0f);
    arc(b.x - r, b.y - r, 0.0f, pi * 0.5f);
    arc(a.x + r, b.y - r, pi * 0.5f, pi);
    if (!points.empty()) points.push_back(points.front());
    return points;
}

// Stroke a screen-space polyline, optionally dashed/dotted.  Dash lengths are
// in screen pixels so the pattern stays legible at any zoom level.
void graph_stroke(ImDrawList* dl, const std::vector<ImVec2>& points, ImU32 color, float thickness, float dash_on, float dash_off) {
    if (!dl || points.size() < 2) return;
    if (dash_on <= 0.0f || dash_off <= 0.0f) {
        dl->AddPolyline(points.data(), static_cast<int>(points.size()), color, ImDrawFlags_None, thickness);
        return;
    }
    // Intersect each polyline segment with the repeating "on" intervals in the
    // distance domain; integer interval indexing avoids fmod/epsilon stalls and
    // is exact for the short screen-space routes/labels drawn here.
    const float period = dash_on + dash_off;
    float travelled = 0.0f;
    for (size_t i = 1; i < points.size(); ++i) {
        const ImVec2 a = points[i - 1];
        const ImVec2 b = points[i];
        const float dx = b.x - a.x;
        const float dy = b.y - a.y;
        const float len = std::sqrt(dx * dx + dy * dy);
        if (len <= 0.0001f) continue;
        const float begin = travelled;
        const float end = travelled + len;
        long long k = static_cast<long long>(std::floor(begin / period));
        for (; static_cast<float>(k) * period < end; ++k) {
            const float on_start = static_cast<float>(k) * period;
            const float on_end = on_start + dash_on;
            const float seg_start = std::max(on_start, begin);
            const float seg_end = std::min(on_end, end);
            if (seg_end <= seg_start + 0.0005f) continue;
            const float t0 = (seg_start - begin) / len;
            const float t1 = (seg_end - begin) / len;
            dl->AddLine(ImVec2(a.x + dx * t0, a.y + dy * t0), ImVec2(a.x + dx * t1, a.y + dy * t1), color, thickness);
        }
        travelled = end;
    }
}

void graph_arrow(ImDrawList* dl, const ImVec2& tip, const ImVec2& from, ImU32 color, float length, float half_width) {
    float dx = tip.x - from.x;
    float dy = tip.y - from.y;
    const float len = std::sqrt(dx * dx + dy * dy);
    if (len < 0.001f) return;
    dx /= len;
    dy /= len;
    const ImVec2 base(tip.x - dx * length, tip.y - dy * length);
    const float nx = -dy;
    const float ny = dx;
    dl->AddTriangleFilled(tip, ImVec2(base.x + nx * half_width, base.y + ny * half_width),
                          ImVec2(base.x - nx * half_width, base.y - ny * half_width), color);
}

ImVec2 graph_to_screen(const depgraph::View& view, const depgraph::Point& point, const ImVec2& origin) {
    return ImVec2(origin.x + view.pan_x + point.x * view.zoom, origin.y + view.pan_y + point.y * view.zoom);
}

std::vector<ImVec2> graph_route_points(const depgraph::EdgeRoute& route, const depgraph::View& view, const ImVec2& origin, int samples = 28) {
    std::vector<ImVec2> points;
    points.reserve(static_cast<size_t>(samples) + 1);
    for (int i = 0; i <= samples; ++i) {
        const depgraph::Point graph_point = depgraph::cubic_point(route, static_cast<float>(i) / static_cast<float>(samples));
        points.push_back(graph_to_screen(view, graph_point, origin));
    }
    return points;
}

// Unresolved target colour: red when a required dependency is missing, amber
// for optional/advisory/order targets (mirrors the edge colour rules).
ImVec4 graph_unresolved_color(const depgraph::Model& model, int node_index) {
    bool required = false;
    bool optional = false;
    for (const auto& edge : model.edges) {
        if (edge.to != node_index || !edge.unresolved) continue;
        if (edge.kind == depgraph::EdgeKind::Required && !edge.satisfied) required = true;
        else optional = true;
    }
    return required ? ui::g_pal.err : (optional ? ui::g_pal.warn : ui::g_pal.warn);
}

std::string graph_join(const std::vector<std::string>& items, const char* sep) {
    std::string out;
    for (size_t i = 0; i < items.size(); ++i) {
        if (i) out += sep;
        out += items[i];
    }
    return out;
}

std::vector<std::string> graph_node_tooltip(const AppState& state, int node_index) {
    const depgraph::Model& model = state.graph.model;
    const depgraph::Node& node = model.nodes[static_cast<size_t>(node_index)];
    std::vector<std::string> lines;
    std::string title = node.id;
    if (!node.version.empty()) title += "  v" + node.version;
    if (!node.kind.empty()) title += "  [" + node.kind + "]";
    lines.push_back(title);
    if (node.unresolved) {
        lines.push_back(tr("Unresolved target: not a mod in this workspace (no folder/install).", "未解析目标：不在当前工作区模组中（无目录/安装）。"));
    } else {
        std::string order = node.in_order ? ("#" + std::to_string(node.order + 1)) : std::string(tr("not in load order (invalid)", "不在加载顺序（无效）"));
        lines.push_back(std::string(tr("Load order: ", "加载顺序：")) + order);
        if (!node.dir.empty()) lines.push_back(std::string(tr("Path: ", "路径：")) + node.dir);
    }
    if (!node.provides.empty()) lines.push_back(std::string(tr("Provides aliases: ", "提供别名：")) + graph_join(node.provides, ", "));
    if (node.cycle) {
        for (const int cycle_id : node.cycle_ids) {
            if (cycle_id >= 0 && cycle_id < static_cast<int>(model.cycles.size()))
                lines.push_back(std::string(tr("Cycle: ", "依赖环：")) + model.cycles[static_cast<size_t>(cycle_id)].label);
        }
    }
    if (!node.issues.empty()) {
        lines.push_back(tr("Issues:", "问题："));
        size_t shown = 0;
        for (const auto& issue : node.issues) {
            if (shown >= 6) {
                lines.push_back("  ... (+" + std::to_string(node.issues.size() - shown) + ")");
                break;
            }
            lines.push_back("  - " + clip_output(issue, 260));
            ++shown;
        }
    }
    std::vector<const depgraph::Edge*> incident;
    for (const auto& edge : model.edges) {
        if (edge.from == node_index || edge.to == node_index) incident.push_back(&edge);
    }
    if (!incident.empty()) {
        lines.push_back(tr("Relations:", "关系："));
        size_t shown = 0;
        for (const depgraph::Edge* edge : incident) {
            if (shown >= 8) {
                lines.push_back("  ... (+" + std::to_string(incident.size() - shown) + ")");
                break;
            }
            const bool outgoing = edge->from == node_index;
            const std::string other = outgoing ? edge->target : edge->from_id;
            std::string line = outgoing ? "  -> " : "  <- ";
            line += other;
            line += "  [" + std::string(graph_kind_name(edge->kind));
            if (edge->cycle) line += std::string(tr(" / cycle", " / 环"));
            line += "]";
            const std::string compact = depgraph::edge_label(*edge, g_cjk);
            if (!compact.empty()) line += "  " + compact;
            if (!edge->range.empty()) line += "  " + std::string(tr("range ", "范围 ")) + edge->range;
            if (!edge->providers.empty() && edge->kind != depgraph::EdgeKind::Conflict && edge->kind != depgraph::EdgeKind::SoftConflict)
                line += "  " + std::string(tr("providers: ", "提供者：")) + graph_join(edge->providers, ", ");
            if (!edge->issue.empty()) line += "  " + std::string(tr("issue: ", "问题：")) + edge->issue;
            lines.push_back(clip_output(line, 360));
            ++shown;
        }
    }
    if (!node.unresolved) lines.push_back(tr("Click to select this mod in the sidebar.", "点击在左侧选中该模组。"));
    return lines;
}

std::vector<std::string> graph_edge_tooltip(const depgraph::Edge& edge) {
    std::vector<std::string> lines;
    std::string title = edge.from_id + " -> ";
    if (edge.alias_resolved || !edge.alias.empty()) title += edge.alias + " (" + tr("alias", "别名") + ") -> " + edge.target;
    else title += edge.target;
    lines.push_back(title);
    std::string state_text = std::string(graph_kind_name(edge.kind));
    if (edge.kind == depgraph::EdgeKind::Conflict || edge.kind == depgraph::EdgeKind::SoftConflict) {
        state_text += edge.conflict ? std::string(tr(" · active", " · 生效")) : std::string(tr(" · declared", " · 已声明"));
    } else if (!edge.satisfied) {
        state_text += edge.unresolved ? std::string(tr(" · missing", " · 缺失")) : std::string(tr(" · unsatisfied", " · 未满足"));
    } else {
        state_text += std::string(tr(" · satisfied", " · 满足"));
    }
    if (edge.cycle) state_text += std::string(tr(" · cycle edge", " · 环边"));
    lines.push_back(state_text);
    if (!edge.range.empty()) lines.push_back(std::string(tr("Range: ", "版本范围：")) + edge.range);
    if (!edge.alias.empty()) {
        std::string alias_line = std::string(tr("Alias: ", "别名：")) + edge.alias + " -> " +
                                 (edge.alias_resolved ? edge.target : std::string("?"));
        if (!edge.providers.empty()) alias_line += "  (" + std::string(tr("providers: ", "提供者：")) + graph_join(edge.providers, ", ") + ")";
        lines.push_back(alias_line);
    }
    if (edge.kind == depgraph::EdgeKind::LoadOrder) {
        lines.push_back(edge.order_label == "before" ? tr("Order: this mod loads before the target", "顺序：本模组早于目标加载")
                                                     : tr("Order: this mod loads after the target", "顺序：本模组晚于目标加载"));
    }
    if (!edge.issue.empty()) lines.push_back(std::string(tr("Issue: ", "问题：")) + edge.issue);
    return lines;
}

void graph_show_tooltip(const std::vector<std::string>& lines) {
    if (lines.empty()) return;
    ImGui::BeginTooltip();
    ImGui::PushTextWrapPos(ImGui::GetFontSize() * 36.0f);
    for (size_t i = 0; i < lines.size(); ++i) {
        if (i == 0) ImGui::TextUnformatted(lines[i].c_str());
        else ImGui::TextWrapped("%s", lines[i].c_str());
    }
    ImGui::PopTextWrapPos();
    ImGui::EndTooltip();
}

// Graph canvas: header overlay (stats + cycle labels + hint), layer bands,
// styled edges with arrowheads and labels, node cards, hover/click tooltips,
// drag-to-pan, wheel zoom (around cursor), fit button.  All coordinates are
// deterministic from the pure layout; only view transform/selection are UI state.
void draw_dep_graph_view(AppState& state) {
    DepGraphState& graph = state.graph;
    const float bh = ImGui::GetFrameHeight();

    if (graph.attempted && graph.workspace != state.workspace) graph = DepGraphState{};
    if (graph.pending) {
        graph.pending = false;
        run_deps_graph(state);
    }
    if (!graph.attempted && !graph.pending) {
        graph.pending = true;
        state.status = "graph running";
    }

    // ---- toolbar row: refresh + command hint + zoom controls ----------------
    const char* run_label = graph.attempted ? tr("Refresh graph", "刷新依赖图") : tr("Run deps", "运行依赖图");
    if (ui::primary_button(run_label, ImVec2(ui::button_width(run_label), bh))) {
        graph.attempted = false;
        graph.pending = true;
        graph.model = depgraph::Model{};
        graph.layout = depgraph::Layout{};
        graph.error.clear();
        graph.output.clear();
        graph.ok = false;
        graph.hovered_node = graph.hovered_edge = graph.press_node = -1;
        graph.press_active = false;
        graph.dragged = false;
        graph.drag_distance = 0.0f;
        graph.auto_fit = true;
        graph.view = depgraph::View{};
        state.status = "graph running";
    }
    if (ImGui::IsItemHovered())
        ImGui::SetTooltip("%s", tr("Run read-only `rmtool deps --json <workspace>` and rebuild the graph (cached per workspace).",
                                   "运行只读 `rmtool deps --json <工作区>` 并重建依赖图（按工作区缓存）。"));
    ui::toolbar_hint(tr("rmtool deps --json <workspace> · read-only", "rmtool deps --json <工作区> · 只读"));

    if (graph.attempted && graph.model.valid) {
        const char* fit_label = tr("Fit", "适应");
        const float fit_w = ui::button_width(fit_label);
        const float btn_w = 27.0f;
        const float zoom_text_w = 48.0f;
        const float controls_w = btn_w + 4.0f + btn_w + 4.0f + fit_w + 4.0f + zoom_text_w;
        ImGui::SameLine(0.0f, 10.0f);
        const float avail = ImGui::GetContentRegionAvail().x;
        if (avail > controls_w) ImGui::SetCursorPosX(ImGui::GetCursorPosX() + (avail - controls_w));
        auto apply_zoom_click = [&](float factor) {
            graph.auto_fit = false;
            const float next_zoom = std::min(2.4f, std::max(0.35f, graph.view.zoom * factor));
            if (graph.last_view_w > 1.0f && graph.last_view_h > 1.0f) {
                const ImVec2 origin(graph.last_origin_x, graph.last_origin_y);
                const float cx = origin.x + graph.last_view_w * 0.5f;
                const float cy = origin.y + graph.last_view_h * 0.5f;
                const depgraph::Point anchor = depgraph::to_graph(graph.view, cx, cy, origin.x, origin.y);
                graph.view.zoom = next_zoom;
                graph.view.pan_x = cx - origin.x - anchor.x * next_zoom;
                graph.view.pan_y = cy - origin.y - anchor.y * next_zoom;
            } else {
                graph.view.zoom = next_zoom;
            }
        };
        if (ui::secondary_button("-", ImVec2(btn_w, bh))) apply_zoom_click(1.0f / 1.18f);
        if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", tr("Zoom out (mouse wheel also zooms around the cursor)", "缩小（滚轮也可围绕光标缩放）"));
        ImGui::SameLine(0.0f, 4.0f);
        if (ui::secondary_button("+", ImVec2(btn_w, bh))) apply_zoom_click(1.18f);
        if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", tr("Zoom in (mouse wheel also zooms around the cursor)", "放大（滚轮也可围绕光标缩放）"));
        ImGui::SameLine(0.0f, 4.0f);
        if (ui::secondary_button(fit_label, ImVec2(fit_w, bh))) graph.auto_fit = true;
        if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", tr("Fit the whole graph into the canvas", "将整张依赖图适配到画布"));
        ImGui::SameLine(0.0f, 4.0f);
        char zoom_buf[16];
        std::snprintf(zoom_buf, sizeof zoom_buf, "%d%%", static_cast<int>(std::lround(graph.view.zoom * 100.0f)));
        ImGui::AlignTextToFramePadding();
        ui::push_font(ui::small_font());
        ImGui::TextDisabled("%s", zoom_buf);
        ui::pop_font(ui::small_font());
    }

    // ---- loading / error / empty states -------------------------------------
    if (graph.pending || !graph.attempted) {
        ui::empty_state(tr("Loading dependency graph…", "正在加载依赖图…"),
                        tr("Running read-only `rmtool deps --json <workspace>`; the graph appears on the next frame.",
                           "正在运行只读 `rmtool deps --json <工作区>`，下一帧显示依赖图。"));
        return;
    }
    if (!graph.model.valid) {
        ui::card_begin("dep-graph-error");
        char detail[96];
        std::snprintf(detail, sizeof detail, "exit=%d", graph.exit_code);
        status_row(graph.available ? tr("graph failed", "依赖图加载失败") : tr("graph unavailable", "依赖图不可用"), ui::g_pal.err, detail);
        ImGui::PushStyleColor(ImGuiCol_Text, ui::g_pal.err);
        ImGui::TextWrapped("%s", graph.error.empty() ? tr("rmtool deps failed", "rmtool deps 运行失败") : graph.error.c_str());
        ImGui::PopStyleColor();
        ui::push_font(ui::small_font());
        ImGui::TextDisabled("%s: %s", tr("Workspace", "工作区"), state.workspace.c_str());
        ImGui::TextDisabled("%s", graph.available ? tr("Read-only `rmtool deps --json <workspace>` did not return a graph report; check the workspace path and the rmtool CLI.",
                                                      "只读命令 `rmtool deps --json <工作区>` 未返回依赖报告；请检查工作区路径与 rmtool CLI。")
                                                 : tr("`rmtool deps` is unavailable in this CLI; see the log for details.", "当前 CLI 不可用 `rmtool deps`；详见日志。"));
        ui::pop_font(ui::small_font());
        ui::card_end();
        if (!graph.output.empty() && graph.output.find(graph.error) == std::string::npos) {
            ImGui::Dummy(ImVec2(0.0f, 2.0f));
            ui::box_begin("dep-graph-error-output", 78.0f);
            ImGui::TextUnformatted(graph.output.c_str());
            ui::box_end();
        }
        ImGui::Dummy(ImVec2(0.0f, 4.0f));
        const char* retry_label = tr("Retry graph", "重试依赖图");
        if (ui::primary_button(retry_label, ImVec2(ui::button_width(retry_label), bh))) {
            graph.pending = true;
            graph.attempted = false;
            state.status = "graph running";
        }
        return;
    }
    if (graph.model.nodes.empty()) {
        ui::empty_state(tr("No mods to draw", "没有可绘制的模组"),
                        tr("`rmtool deps` reported zero mods for this workspace; check the Workspace path and Reload.",
                           "`rmtool deps` 在此工作区报告 0 个模组；请检查「工作区」路径并重新加载。"));
        return;
    }

    // ---- legend row ---------------------------------------------------------
    {
        struct LegendItem {
            const char* en;
            const char* zh;
            ImVec4 color;
            int pattern;  // 0 solid, 1 dotted, 2 dashed, 3 long dash
            bool arrow;
            bool dashed_box;
            float width;
        };
        const LegendItem items[] = {
            {"Required", "必需", ui::alpha(ui::g_pal.text, 0.62f), 0, true, false, 1.8f},
            {"Optional", "可选", ui::g_pal.info, 1, true, false, 1.8f},
            {"Alias", "别名", ui::g_pal.info, 2, true, false, 1.9f},
            {"Conflict / missing", "冲突/缺失", ui::g_pal.err, 0, true, false, 2.2f},
            {"Soft / optional missing", "软冲突/可选缺失", ui::g_pal.warn, 2, true, false, 1.9f},
            {"Advisory", "推荐/建议", ui::g_pal.violet, 1, true, false, 1.6f},
            {"Load order", "顺序", ui::g_pal.muted, 3, true, false, 1.4f},
            {"Cycle", "成环", ui::g_pal.err, 0, true, false, 2.5f},
            {"Unresolved", "未解析", ui::g_pal.warn, 2, false, true, 1.6f},
        };
        const float sample_w = 26.0f;
        const float gap = 5.0f;
        const float item_gap = 14.0f;
        const float row_h = 21.0f;
        const size_t item_count = sizeof(items) / sizeof(items[0]);
        ImDrawList* dl = ImGui::GetWindowDrawList();
        const ImVec2 start = ImGui::GetCursorScreenPos();
        const float right = start.x + ImGui::GetContentRegionAvail().x;
        float x = start.x;
        float y = start.y;
        int rows = 1;
        std::vector<float> xs;
        std::vector<float> ys;
        for (size_t i = 0; i < item_count; ++i) {
            const auto& item = items[i];
            const char* label = g_cjk ? item.zh : item.en;
            const float w = sample_w + gap + ui::text_width(label, ui::small_font());
            if (x + w > right && x > start.x) {
                x = start.x;
                y += row_h;
                ++rows;
            }
            xs.push_back(x);
            ys.push_back(y);
            x += w + item_gap;
        }
        ImGui::Dummy(ImVec2(0.0f, static_cast<float>(rows) * row_h - 3.0f));
        ImFont* sf = ui::small_font();
        const float sfs = ui::font_size(sf);
        for (size_t i = 0; i < item_count; ++i) {
            const LegendItem& item = items[i];
            const float lx = xs[i];
            const float ly = ys[i];
            const float yc = ly + row_h * 0.5f;
            const ImU32 col = ImGui::GetColorU32(item.color);
            if (item.dashed_box) {
                const std::vector<ImVec2> box = graph_round_rect_points(ImVec2(lx + 3.0f, yc - 7.0f), ImVec2(lx + 21.0f, yc + 7.0f), 3.5f);
                graph_stroke(dl, box, col, item.width, 4.0f, 3.0f);
            } else {
                std::vector<ImVec2> line = {ImVec2(lx, yc), ImVec2(lx + sample_w - 5.0f, yc)};
                float on = 0.0f;
                float off = 0.0f;
                if (item.pattern == 1) { on = 2.0f; off = 4.2f; }
                else if (item.pattern == 2) { on = 6.5f; off = 4.0f; }
                else if (item.pattern == 3) { on = 9.0f; off = 4.5f; }
                graph_stroke(dl, line, col, item.width, on, off);
                if (item.arrow) graph_arrow(dl, ImVec2(lx + sample_w, yc), ImVec2(lx + sample_w - 8.0f, yc), col, 6.0f, 3.2f);
            }
            const char* label = g_cjk ? item.zh : item.en;
            dl->AddText(sf, sfs, ImVec2(lx + sample_w + gap, ly + (row_h - sfs) * 0.5f - 1.0f),
                        ImGui::GetColorU32(ui::alpha(ui::g_pal.text, 0.86f)), label);
        }
    }

    // ---- canvas geometry + interactions -------------------------------------
    const float header_h = graph.model.cycle_count > 0 ? 56.0f : 36.0f;
    const ImVec2 canvas_pos = ImGui::GetCursorScreenPos();
    const ImVec2 avail = ImGui::GetContentRegionAvail();
    const float canvas_w = std::max(220.0f, avail.x);
    const float canvas_h = std::max(140.0f, avail.y);
    const ImVec2 canvas_size(canvas_w, canvas_h);
    const ImVec2 view_origin(canvas_pos.x, canvas_pos.y + header_h);
    const float view_w = canvas_w;
    const float view_h = canvas_h - header_h;
    graph.last_origin_x = view_origin.x;
    graph.last_origin_y = view_origin.y;
    graph.last_view_w = view_w;
    graph.last_view_h = view_h;
    if (graph.auto_fit) graph.view = depgraph::fit_view(graph.layout, view_w, view_h, 16.0f);

    ImGui::SetCursorScreenPos(canvas_pos);
    ImGui::InvisibleButton("##dep-graph-canvas", canvas_size);
    const bool item_hovered = ImGui::IsItemHovered();
    ImGuiIO& io = ImGui::GetIO();
    const ImVec2 mouse = io.MousePos;
    const bool inside = mouse.x >= canvas_pos.x && mouse.x <= canvas_pos.x + canvas_size.x && mouse.y >= canvas_pos.y &&
                        mouse.y <= canvas_pos.y + canvas_size.y;
    const bool in_view = inside && mouse.y >= view_origin.y;

    auto hit_node = [&](const depgraph::Point& graph_point) {
        for (int i = 0; i < static_cast<int>(graph.layout.boxes.size()); ++i) {
            const depgraph::NodeBox& box = graph.layout.boxes[static_cast<size_t>(i)];
            if (graph_point.x >= box.x && graph_point.x <= box.x + box.w && graph_point.y >= box.y && graph_point.y <= box.y + box.h) return i;
        }
        return -1;
    };
    auto hit_edge = [&](const depgraph::Point& graph_point) {
        int best = -1;
        float best_distance = 8.0f / std::max(0.2f, graph.view.zoom);
        for (int i = 0; i < static_cast<int>(graph.layout.routes.size()); ++i) {
            const float distance = depgraph::distance_to_route(graph.layout.routes[static_cast<size_t>(i)], graph_point, 28);
            if (distance < best_distance) {
                best_distance = distance;
                best = i;
            }
        }
        return best;
    };
    auto compute_hover = [&]() {
        int node = -1;
        int edge = -1;
        if (in_view) {
            const depgraph::Point point = depgraph::to_graph(graph.view, mouse.x, mouse.y, view_origin.x, view_origin.y);
            node = hit_node(point);
            if (node < 0) edge = hit_edge(point);
        }
        graph.hovered_node = node;
        graph.hovered_edge = edge;
    };
    compute_hover();

    // Mouse wheel: zoom around the cursor.
    if (in_view && io.MouseWheel != 0.0f) {
        const float old_zoom = graph.view.zoom;
        const float new_zoom = std::min(2.4f, std::max(0.35f, old_zoom * (1.0f + 0.12f * io.MouseWheel)));
        if (new_zoom != old_zoom) {
            const depgraph::Point anchor = depgraph::to_graph(graph.view, mouse.x, mouse.y, view_origin.x, view_origin.y);
            graph.view.zoom = new_zoom;
            graph.view.pan_x = mouse.x - view_origin.x - anchor.x * new_zoom;
            graph.view.pan_y = mouse.y - view_origin.y - anchor.y * new_zoom;
            graph.auto_fit = false;
            compute_hover();
        }
    }
    // Middle/right drag pans too.
    if (in_view && (ImGui::IsMouseDragging(ImGuiMouseButton_Middle, 0.0f) || ImGui::IsMouseDragging(ImGuiMouseButton_Right, 0.0f))) {
        graph.view.pan_x += io.MouseDelta.x;
        graph.view.pan_y += io.MouseDelta.y;
        graph.auto_fit = false;
        compute_hover();
    }
    // Left click/drag: pan on drag, select node on click (press/release without
    // exceeding a small movement threshold).
    if (item_hovered && ImGui::IsMouseClicked(ImGuiMouseButton_Left)) {
        graph.press_active = true;
        graph.press_node = graph.hovered_node;
        graph.dragged = false;
        graph.drag_distance = 0.0f;
    }
    if (graph.press_active && ImGui::IsMouseDown(ImGuiMouseButton_Left)) {
        const ImVec2 delta = io.MouseDelta;
        if (delta.x != 0.0f || delta.y != 0.0f) {
            graph.drag_distance += std::fabs(delta.x) + std::fabs(delta.y);
            if (graph.drag_distance > 4.0f) {
                graph.dragged = true;
                graph.auto_fit = false;
                graph.view.pan_x += delta.x;
                graph.view.pan_y += delta.y;
                compute_hover();
            }
        }
    }
    if (graph.press_active && !ImGui::IsMouseDown(ImGuiMouseButton_Left)) {
        if (!graph.dragged && graph.press_node >= 0) graph_select_node(state, graph.press_node);
        graph.press_active = false;
        graph.press_node = -1;
        graph.dragged = false;
    }
    if (item_hovered && graph.hovered_node >= 0) ImGui::SetMouseCursor(ImGuiMouseCursor_Hand);

    // Selected node follows the sidebar selection (directory match; unresolved
    // nodes can never be selected).
    int selected_node = -1;
    if (state.selected >= 0 && state.selected < static_cast<int>(state.mods.size())) {
        for (int i = 0; i < static_cast<int>(graph.model.nodes.size()); ++i) {
            const depgraph::Node& node = graph.model.nodes[static_cast<size_t>(i)];
            if (node.installed && !node.dir.empty() && same_path(node.dir, state.mods[state.selected])) {
                selected_node = i;
                break;
            }
        }
    }

    // ---- draw: background + header overlay ----------------------------------
    ImDrawList* dl = ImGui::GetWindowDrawList();
    const ImVec2 canvas_max(canvas_pos.x + canvas_size.x, canvas_pos.y + canvas_size.y);
    dl->AddRectFilled(canvas_pos, canvas_max, ImGui::GetColorU32(ui::g_pal.input_bg), 10.0f);
    dl->AddRect(canvas_pos, canvas_max, ImGui::GetColorU32(ui::g_pal.border), 10.0f);

    dl->PushClipRect(canvas_pos, ImVec2(canvas_pos.x + canvas_size.x, canvas_pos.y + header_h), true);
    {
        const depgraph::Model& model = graph.model;
        struct StatPill {
            std::string text;
            ImVec4 color;
        };
        std::vector<StatPill> pills;
        auto add_pill = [&](const std::string& text, const ImVec4& color) { pills.push_back({text, color}); };
        add_pill(g_cjk ? std::to_string(model.nodes.size()) + " 模组" : std::to_string(model.nodes.size()) + " mods", ui::g_pal.info);
        add_pill(g_cjk ? std::to_string(model.edges.size()) + " 关系" : std::to_string(model.edges.size()) + " edges", ui::alpha(ui::g_pal.text, 0.82f));
        if (model.alias_count > 0) add_pill(g_cjk ? std::to_string(model.alias_count) + " 别名" : std::to_string(model.alias_count) + " aliases", ui::g_pal.info);
        if (model.conflict_count + model.soft_conflict_count > 0)
            add_pill(g_cjk ? std::to_string(model.conflict_count + model.soft_conflict_count) + " 冲突"
                           : std::to_string(model.conflict_count + model.soft_conflict_count) + " conflicts",
                     model.conflict_count > 0 ? ui::g_pal.err : ui::g_pal.warn);
        if (model.cycle_count > 0) add_pill(g_cjk ? std::to_string(model.cycle_count) + " 环" : std::to_string(model.cycle_count) + " cycles", ui::g_pal.err);
        if (model.unresolved_nodes > 0)
            add_pill(g_cjk ? std::to_string(model.unresolved_nodes) + " 未解析" : std::to_string(model.unresolved_nodes) + " unresolved", ui::g_pal.warn);
        if (model.error_count > 0) add_pill(g_cjk ? std::to_string(model.error_count) + " 错误" : std::to_string(model.error_count) + " errors", ui::g_pal.err);
        if (model.warning_count > 0)
            add_pill(g_cjk ? std::to_string(model.warning_count) + " 警告" : std::to_string(model.warning_count) + " warnings", ui::g_pal.warn);
        float px = canvas_pos.x + 12.0f;
        const float pill_y = canvas_pos.y + 8.0f;
        for (const auto& pill : pills) {
            const ImVec2 psz = ui::pill_size(pill.text.c_str(), true);
            if (px + psz.x > canvas_pos.x + canvas_size.x - 8.0f) break;
            ui::pill_paint(ImVec2(px, pill_y), pill.text.c_str(), pill.color, true);
            px += psz.x + 6.0f;
        }
        const char* hint_text = model.edges.empty() ? tr("No edges declared · drag to pan · wheel to zoom", "未声明依赖边 · 拖拽平移 · 滚轮缩放")
                                                    : tr("Drag to pan · Wheel to zoom · Click node to select", "拖拽平移 · 滚轮缩放 · 点击节点选中模组");
        ImFont* sf = ui::small_font();
        const float sfs = ui::font_size(sf);
        const float hint_w = ui::text_width(hint_text, sf);
        const float hint_x = canvas_pos.x + canvas_size.x - 12.0f - hint_w;
        if (hint_x > px + 6.0f)
            dl->AddText(sf, sfs, ImVec2(hint_x, pill_y + (ui::pill_size("x", true).y - sfs) * 0.5f),
                        ImGui::GetColorU32(ui::g_pal.muted), hint_text);
        if (model.cycle_count > 0) {
            const float row_y = canvas_pos.y + 33.0f;
            const std::string cycle_pill = g_cjk ? "成环 " + std::to_string(model.cycle_count) : "cycles " + std::to_string(model.cycle_count);
            const ImVec2 csz = ui::pill_size(cycle_pill.c_str(), true);
            ui::pill_paint(ImVec2(canvas_pos.x + 12.0f, row_y), cycle_pill.c_str(), ui::g_pal.err, true);
            std::vector<std::string> labels;
            for (const auto& cycle : model.cycles) labels.push_back(cycle.label);
            std::string cycle_text = graph_join(labels, "  |  ");
            const float avail_w = canvas_pos.x + canvas_size.x - 12.0f - (canvas_pos.x + 12.0f + csz.x + 8.0f);
            cycle_text = ui::elide_tail(cycle_text, std::max(40.0f, avail_w), sf);
            dl->AddText(sf, sfs, ImVec2(canvas_pos.x + 12.0f + csz.x + 8.0f, row_y + (csz.y - sfs) * 0.5f),
                        ImGui::GetColorU32(ui::g_pal.err), cycle_text.c_str());
        }
    }
    dl->PopClipRect();

    // ---- draw: graph (layer bands, edges, labels, nodes) --------------------
    const depgraph::View& view = graph.view;
    const float zoom = view.zoom;
    const depgraph::Model& model = graph.model;
    const depgraph::Layout& layout = graph.layout;
    dl->PushClipRect(view_origin, ImVec2(view_origin.x + view_w, view_origin.y + view_h), true);

    // Subtle layer bands keep the layered structure readable even when edges are sparse.
    for (int layer = 0; layer < layout.layers; ++layer) {
        const depgraph::Point top_left{layout.layer_left[static_cast<size_t>(layer)] - 10.0f, layout.layer_top[static_cast<size_t>(layer)] - 9.0f};
        const depgraph::Point bottom_right{layout.layer_right[static_cast<size_t>(layer)] + 10.0f, layout.layer_bottom[static_cast<size_t>(layer)] + 9.0f};
        const ImVec2 a = graph_to_screen(view, top_left, view_origin);
        const ImVec2 b = graph_to_screen(view, bottom_right, view_origin);
        dl->AddRectFilled(a, b, ImGui::GetColorU32(ui::alpha(ui::g_pal.panel_alt, ui::g_dark ? 0.55f : 0.85f)), 10.0f * zoom);
    }

    // Edges: non-cycle first, cycle edges on top so the red highlight wins.
    for (int pass = 0; pass < 2; ++pass) {
        for (size_t e = 0; e < model.edges.size(); ++e) {
            const depgraph::Edge& edge = model.edges[e];
            if ((pass == 1) != edge.cycle) continue;
            if (edge.from < 0 || edge.to < 0) continue;
            const bool incident = selected_node >= 0 && (edge.from == selected_node || edge.to == selected_node);
            const bool hovered = graph.hovered_edge == static_cast<int>(e);
            const GraphEdgeStyle style = graph_edge_style(edge, incident || hovered);
            const std::vector<ImVec2> points = graph_route_points(layout.routes[e], view, view_origin, 28);
            if (points.size() < 2) continue;
            const ImU32 color = ImGui::GetColorU32(style.color);
            graph_stroke(dl, points, color, style.width, style.dash_on, style.dash_off);
            const ImVec2 tip = points.back();
            const ImVec2 from = points[points.size() - 2];
            const float arrow_len = (edge.cycle || edge.kind == depgraph::EdgeKind::Conflict || !edge.satisfied) ? 9.5f : 8.0f;
            graph_arrow(dl, tip, from, color, arrow_len, arrow_len * 0.46f);
        }
    }

    // Edge labels (drawn after all lines so a later line never strikes through
    // a label); centered on each route midpoint with a small recessed backdrop.
    {
        ImFont* lf = ui::small_font();
        const float base_fs = ui::font_size(lf);
        const float fs = base_fs * zoom;
        for (size_t e = 0; e < model.edges.size(); ++e) {
            const depgraph::Edge& edge = model.edges[e];
            if (edge.from < 0 || edge.to < 0) continue;
            std::string label = depgraph::edge_label(edge, g_cjk);
            if (label.empty()) continue;
            const depgraph::NodeBox& from_box = layout.boxes[static_cast<size_t>(edge.from)];
            const depgraph::NodeBox& to_box = layout.boxes[static_cast<size_t>(edge.to)];
            if (!layout.routes[e].same_layer && to_box.layer > from_box.layer) {
                const float gap_px = (to_box.x - (from_box.x + from_box.w)) * zoom - 10.0f;
                if (gap_px > 24.0f) label = ui::elide_tail(label, gap_px / zoom, lf);
            }
            if (label.empty()) continue;
            const ImVec2 mid = graph_to_screen(view, layout.routes[e].label_pos, view_origin);
            const ImVec2 text_size = lf->CalcTextSizeA(fs, 1e30f, 0.0f, label.c_str());
            const ImVec2 pos(mid.x - text_size.x * 0.5f, mid.y - text_size.y * 0.5f);
            const ImVec2 pad(5.0f, 2.0f);
            const bool incident = selected_node >= 0 && (edge.from == selected_node || edge.to == selected_node);
            const bool hovered = graph.hovered_edge == static_cast<int>(e);
            const GraphEdgeStyle style = graph_edge_style(edge, incident || hovered);
            dl->AddRectFilled(ImVec2(pos.x - pad.x, pos.y - pad.y), ImVec2(pos.x + text_size.x + pad.x, pos.y + text_size.y + pad.y),
                              ImGui::GetColorU32(ui::alpha(ui::g_pal.input_bg, 0.90f)), 4.0f);
            dl->AddText(lf, fs, pos, ImGui::GetColorU32(style.label_color), label.c_str());
        }
    }

    // Nodes: card = kind/state stripe + id + version/kind (+ order #) + badge.
    {
        ImFont* id_font = ui::tab_font();
        ImFont* sm_font = ui::small_font();
        const float id_base = ui::font_size(id_font);
        const float sm_base = ui::font_size(sm_font);
        for (int i = 0; i < static_cast<int>(model.nodes.size()); ++i) {
            const depgraph::Node& node = model.nodes[static_cast<size_t>(i)];
            const depgraph::NodeBox& box = layout.boxes[static_cast<size_t>(i)];
            const ImVec2 a = graph_to_screen(view, {box.x, box.y}, view_origin);
            const ImVec2 b = graph_to_screen(view, {box.x + box.w, box.y + box.h}, view_origin);
            const float rounding = 8.0f * zoom;
            const bool selected = i == selected_node;
            const bool hovered = i == graph.hovered_node;
            const ImVec4 unresolved_color = node.unresolved ? graph_unresolved_color(model, i) : ui::g_pal.warn;

            ImVec4 fill = graph_mix(ui::g_pal.panel_alt, ui::g_pal.input_bg, 0.18f);
            if (node.invalid) fill = graph_mix(fill, ui::g_pal.err, 0.10f);
            if (node.cycle) fill = graph_mix(fill, ui::g_pal.err, 0.11f);
            if (node.unresolved) fill = graph_mix(ui::g_pal.panel_alt, ui::g_pal.input_bg, 0.52f);
            if (hovered) fill = graph_mix(fill, ui::g_pal.raised, 0.55f);
            if (selected) fill = graph_mix(ui::g_pal.row_selected, fill, 0.22f);

            ImVec4 border = ui::alpha(ui::g_pal.border_strong, 0.92f);
            float border_w = 1.4f;
            if (selected) { border = ui::g_pal.accent; border_w = 2.1f; }
            else if (node.cycle) { border = ui::g_pal.err; border_w = 2.3f; }
            else if (node.invalid) { border = ui::g_pal.err; border_w = 1.8f; }
            else if (node.unresolved) { border = unresolved_color; border_w = 1.6f; }
            else if (hovered) { border = ui::alpha(ui::g_pal.text, 0.80f); border_w = 1.7f; }

            if (node.cycle) dl->AddRect(ImVec2(a.x - 2.6f * zoom, a.y - 2.6f * zoom), ImVec2(b.x + 2.6f * zoom, b.y + 2.6f * zoom),
                                        ImGui::GetColorU32(ui::alpha(ui::g_pal.err, 0.32f)), rounding + 2.6f * zoom, 0, 2.0f);
            if (selected) dl->AddRect(ImVec2(a.x - 2.2f * zoom, a.y - 2.2f * zoom), ImVec2(b.x + 2.2f * zoom, b.y + 2.2f * zoom),
                                      ImGui::GetColorU32(ui::alpha(ui::g_pal.accent, 0.36f)), rounding + 2.2f * zoom, 0, 1.8f);
            dl->AddRectFilled(a, b, ImGui::GetColorU32(fill), rounding);
            ImVec4 stripe = node.unresolved ? unresolved_color : (node.invalid || node.cycle ? ui::g_pal.err : ui::kind_color(node.kind));
            dl->AddRectFilled(ImVec2(a.x + 5.0f * zoom, a.y + 7.0f * zoom), ImVec2(a.x + 8.0f * zoom, b.y - 7.0f * zoom),
                              ImGui::GetColorU32(stripe), 1.5f * zoom);
            if (node.unresolved) {
                const std::vector<ImVec2> outline = graph_round_rect_points(a, b, rounding);
                graph_stroke(dl, outline, ImGui::GetColorU32(border), border_w, 5.0f, 4.0f);
            } else {
                dl->AddRect(a, b, ImGui::GetColorU32(border), rounding, 0, border_w);
            }

            // Badge: cycle / invalid / unresolved (mutually exclusive priority).
            std::string badge;
            ImVec4 badge_color = ui::g_pal.warn;
            if (node.cycle) { badge = tr("cycle", "环"); badge_color = ui::g_pal.err; }
            else if (node.invalid) { badge = "!"; badge_color = ui::g_pal.err; }
            else if (node.unresolved) { badge = "?"; badge_color = unresolved_color; }
            float badge_w = 0.0f;
            const float badge_fs = std::max(10.0f, 11.5f * zoom);
            if (!badge.empty()) {
                const ImVec2 bts = sm_font->CalcTextSizeA(badge_fs, 1e30f, 0.0f, badge.c_str());
                badge_w = bts.x + 10.0f * zoom;
                const float badge_h = badge_fs + 4.0f;
                const float bx = b.x - 7.0f * zoom - badge_w;
                const float by = a.y + 6.0f * zoom;
                dl->AddRectFilled(ImVec2(bx, by), ImVec2(bx + badge_w, by + badge_h), ImGui::GetColorU32(ui::alpha(badge_color, 0.18f)), badge_h * 0.5f);
                dl->AddRect(ImVec2(bx, by), ImVec2(bx + badge_w, by + badge_h), ImGui::GetColorU32(ui::alpha(badge_color, 0.55f)), badge_h * 0.5f);
                dl->AddText(sm_font, badge_fs, ImVec2(bx + (badge_w - bts.x) * 0.5f, by + (badge_h - bts.y) * 0.5f),
                            ImGui::GetColorU32(badge_color), badge.c_str());
            }
            // Row 1: id (elided to leave room for the badge).
            const float inner_left = a.x + 13.0f * zoom;
            const float inner_right = b.x - 8.0f * zoom;
            const float id_avail = std::max(20.0f, inner_right - inner_left - (badge_w > 0.0f ? badge_w + 5.0f * zoom : 0.0f));
            const std::string id_shown = ui::elide_tail(node.id, id_avail / zoom, id_font);
            dl->AddText(id_font, id_base * zoom, ImVec2(inner_left, a.y + 6.0f * zoom), ImGui::GetColorU32(ui::g_pal.text), id_shown.c_str());

            // Row 2: version/kind or state; order index right-aligned.
            std::string meta;
            if (node.unresolved) meta = tr("unresolved target", "未解析目标");
            else {
                if (!node.version.empty()) meta = node.version;
                if (!node.kind.empty()) { if (!meta.empty()) meta += " · "; meta += node.kind; }
                if (node.invalid) meta = std::string(tr("invalid", "无效")) + (meta.empty() ? "" : " · " + meta);
            }
            std::string order_txt;
            if (node.in_order && node.order >= 0) order_txt = "#" + std::to_string(node.order + 1);
            float order_w = 0.0f;
            if (!order_txt.empty()) order_w = sm_font->CalcTextSizeA(std::max(10.0f, 11.0f * zoom), 1e30f, 0.0f, order_txt.c_str()).x + 5.0f * zoom;
            const std::string meta_shown = ui::elide_tail(meta, std::max(20.0f, (inner_right - inner_left - order_w) / zoom), sm_font);
            ImVec4 meta_color = node.unresolved ? unresolved_color : (node.invalid ? ui::g_pal.err : ui::g_pal.muted);
            dl->AddText(sm_font, sm_base * zoom, ImVec2(inner_left, a.y + 24.0f * zoom), ImGui::GetColorU32(meta_color), meta_shown.c_str());
            if (!order_txt.empty()) {
                const float ofs = std::max(10.0f, 11.0f * zoom);
                const ImVec2 ots = sm_font->CalcTextSizeA(ofs, 1e30f, 0.0f, order_txt.c_str());
                dl->AddText(sm_font, ofs, ImVec2(inner_right - ots.x, a.y + 26.0f * zoom), ImGui::GetColorU32(ui::alpha(ui::g_pal.muted, 0.85f)), order_txt.c_str());
            }
        }
    }
    dl->PopClipRect();

    // ---- tooltips (ImGui popup; not clipped to the canvas) ------------------
    if (item_hovered && !graph.dragged) {
        if (graph.hovered_node >= 0 && graph.hovered_node < static_cast<int>(model.nodes.size())) {
            graph_show_tooltip(graph_node_tooltip(state, graph.hovered_node));
        } else if (graph.hovered_edge >= 0 && graph.hovered_edge < static_cast<int>(model.edges.size())) {
            graph_show_tooltip(graph_edge_tooltip(model.edges[static_cast<size_t>(graph.hovered_edge)]));
        }
    }
    ImGui::Dummy(ImVec2(0.0f, 0.0f));
}

// Load plan tab: table view (existing DepsPanel, unchanged) or dependency graph.
// The toggle sits on the same toolbar row as the panel's own primary button, so
// the table layout keeps its original row count/order.
void draw_load_plan_tab(AppState& state) {
    const char* table_label = tr("Table", "表格");
    const char* graph_label = tr("Dependency graph", "依赖图");
    if (ui::tab_button(table_label, !state.load_plan_graph)) {
        state.load_plan_graph = false;
        state.open_deps = false;
    }
    ImGui::SameLine(0.0f, 4.0f);
    if (ui::tab_button(graph_label, state.load_plan_graph)) {
        state.load_plan_graph = true;
    }
    ImGui::SameLine(0.0f, 10.0f);
    if (!state.load_plan_graph) {
        state.deps.draw(state.bridge, state.mods, tr);
        return;
    }
    draw_dep_graph_view(state);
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
            ui::push_font(ui::mono_font());
            ImGui::PushStyleColor(ImGuiCol_Text, release_risk_color(state, risk));
            ImGui::TextWrapped("%s", line.c_str());
            ImGui::PopStyleColor();
            ui::pop_font(ui::mono_font());
        }
    }
    if (skipped_lines) {
        ui::push_font(ui::small_font());
        ImGui::TextDisabled("  (+%zu %s)", skipped_lines, tr("more category lines; see the CLI report", "个分类未显示；详见 CLI 报告"));
        ui::pop_font(ui::small_font());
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

// One-line section heading: info label + status pill + muted small counts.
// Keeps the five checks compact so the manual checklist stays reachable.
void release_section_line(AppState& state, const char* label, const std::string& status, const ImVec4& status_color, const std::string& details) {
    (void)state;
    ImGui::TextUnformatted(label);
    ImGui::SameLine(0.0f, 8.0f);
    ui::pill(status.c_str(), status_color, true);
    if (!details.empty()) {
        ImGui::SameLine(0.0f, 8.0f);
        ImGui::SetCursorPosY(ImGui::GetCursorPosY() + 2.5f);
        ui::push_font(ui::small_font());
        ImGui::TextDisabled("%s", details.c_str());
        ui::pop_font(ui::small_font());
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
    // Release archive bundle info (only present for `release --archive` runs;
    // omitted for report-only reviews so the existing summary is unchanged).
    const BundleSummary bundle = parse_bundle_summary(report);
    if (bundle.valid) {
        out += "bundle: " + bundle.name + " (" + std::to_string(bundle.size) + " bytes, entries=" + std::to_string(bundle.entries.size()) + ")\n";
        out += "bundle path: " + bundle.path + "\n";
        out += "bundle sha256: " + bundle.sha256 + "\n";
        out += "bundle entries: " + join_strings(bundle.entries, ", ") + "\n";
        if (!bundle.manifest.empty()) out += "bundle manifest: " + bundle.manifest + " (sha256 " + bundle.manifest_sha256 + ")\n";
    }
    // `--with-index` index/signature info (only present for archive runs that
    // requested it; report-only reviews and plain --archive runs are unchanged).
    const ReleaseIndexSummary index = parse_release_index_summary(report);
    if (index.requested) {
        out += "index: " + index_summary_line(index) + "\n";
        if (index.present) {
            out += "index path: " + index.path + "\n";
            if (index.is_signed) {
                out += "index signature: " + (index.signature_path.empty() ? index.signature_file : index.signature_path) + " (" +
                       (index.alg.empty() ? std::string("ed25519") : index.alg) + ", signed=true, verified=" +
                       (index.verified ? "true" : "false") + ")\n";
            }
        }
    }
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
bool release_section_header(const char* id, const char* title, const char* hint = nullptr, bool default_open = true, bool force_open = false) {
    ImGui::PushID(id);
    ImGuiTreeNodeFlags flags = ImGuiTreeNodeFlags_Framed | ImGuiTreeNodeFlags_AllowOverlap | ImGuiTreeNodeFlags_NoAutoOpenOnLog |
                               ImGuiTreeNodeFlags_NoTreePushOnOpen;
    if (default_open) flags |= ImGuiTreeNodeFlags_DefaultOpen;
    if (force_open) ImGui::SetNextItemOpen(true);
    ImGui::PushStyleColor(ImGuiCol_Header, ui::g_pal.panel_alt);
    ImGui::PushStyleColor(ImGuiCol_HeaderHovered, ui::g_pal.raised_hover);
    ImGui::PushStyleColor(ImGuiCol_HeaderActive, ui::g_pal.raised_active);
    ImGui::PushStyleColor(ImGuiCol_Border, ui::g_pal.border);
    const bool open = ImGui::TreeNodeEx("##header", flags, "%s", title);
    ImGui::PopStyleColor(4);
    if (hint && *hint) {
        ImGui::SameLine(0.0f, 8.0f);
        ImGui::SetCursorPosY(ImGui::GetCursorPosY() + (ImGui::GetFrameHeight() - ui::font_size(ui::small_font())) * 0.5f);
        ui::push_font(ui::small_font());
        ImGui::TextColored(ui::g_pal.muted, "%s", hint);
        ui::pop_font(ui::small_font());
    }
    ImGui::PopID();
    return open;
}

// Right-align up to three action buttons (labels[i] == nullptr ends the list)
// plus an optional trailing checkbox on the current section header row.
// Returns a bitmask: bit 0..2 = button i pressed, bit 3 = checkbox changed.
// Controls stay clickable while the section is collapsed (AllowOverlap).
int release_header_controls(const char* const labels[3], const char* const tips[3], bool* checkbox_value, const char* checkbox_label,
                            const char* checkbox_tip, int primary_index = 0) {
    const ImGuiStyle& style = ImGui::GetStyle();
    float total = 0.0f;
    int count = 0;
    for (int i = 0; i < 3 && labels[i]; ++i) {
        total += ui::button_width(labels[i]);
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
    const float btn_h = ImGui::GetFrameHeight();
    for (int i = 0; i < count; ++i) {
        if (i) ImGui::SameLine();
        const bool clicked = (i == primary_index) ? ui::primary_button(labels[i], ImVec2(ui::button_width(labels[i]), btn_h))
                                                   : ui::secondary_button(labels[i], ImVec2(ui::button_width(labels[i]), btn_h));
        if (clicked) pressed |= (1 << i);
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
    const bool open = release_section_header("release-index", tr("Index", "索引"), "rmtool index");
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
    // Signature output = CLI default <out>/index.json.sig). Kept on one compact
    // row with small labels so both options + info stay on screen at 1360x860.
    auto small_label = [](const char* text) {
        ui::push_font(ui::small_font());
        ImGui::SetCursorPosY(ImGui::GetCursorPosY() + (ImGui::GetFrameHeight() - ui::font_size(ui::small_font())) * 0.5f);
        ImGui::TextDisabled("%s", text);
        ui::pop_font(ui::small_font());
    };
    const float bh = ImGui::GetFrameHeight();
    const float browse_w = 28.0f;
    small_label(tr("Signing key (--sign-key)", "签名私钥 (--sign-key)"));
    ImGui::SameLine(0.0f, 6.0f);
    ImGui::SetNextItemWidth(190);
    ImGui::InputTextWithHint("##release-index-sign-key", "ed25519.key PEM", &state.release_index_sign_key);
    if (ImGui::IsItemHovered()) {
        ImGui::SetTooltip("%s",
                          tr("Optional Ed25519 private key PEM passed as `--sign-key` to `rmtool index` on Build index; empty = unsigned index (no --sign-key). The Pack key is not reused implicitly: click Use Pack key or browse. Signing needs the Python `cryptography` package.",
                             "可选的 Ed25519 私钥 PEM，点击“生成索引”时作为 `--sign-key` 传给 `rmtool index`；留空 = 不签名（不传 --sign-key）。不会自动复用打包页私钥：请点击“使用打包页私钥”或浏览选择。签名需要 Python `cryptography`。"));
    }
    ImGui::SameLine(0.0f, 4.0f);
    ImGui::PushStyleVar(ImGuiStyleVar_FramePadding, ImVec2(0, 5));
    if (ImGui::Button("…##release-index-sign-key-pick", ImVec2(browse_w, bh))) pick_file_target(state, DialogTarget::ReleaseSignKey, state.release_index_sign_key);
    ImGui::PopStyleVar();
    if (ImGui::IsItemHovered()) {
        ImGui::SetTooltip("%s", tr("Choose the Ed25519 private key PEM for --sign-key", "选择用于 --sign-key 的 Ed25519 私钥 PEM"));
    }
    ImGui::SameLine(0.0f, 6.0f);
    ImGui::BeginDisabled(!pack_key_available);
    const char* use_pack_label = tr("Use Pack key", "使用打包页私钥");
    if (ui::secondary_button(use_pack_label, ImVec2(ui::button_width(use_pack_label), bh))) {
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
    ImGui::SameLine(0.0f, 12.0f);
    small_label(tr("Signature output (--sig-out)", "签名输出 (--sig-out)"));
    ImGui::SameLine(0.0f, 6.0f);
    ImGui::SetNextItemWidth(195);
    ImGui::InputTextWithHint("##release-index-sig-out", "index.json.sig", &state.release_index_sig_out);
    if (ImGui::IsItemHovered()) {
        ImGui::SetTooltip("%s",
                          tr("Optional detached signature path passed as `--sig-out` to `rmtool index` only when non-empty (requires Signing key). Empty = CLI default <out>/index.json.sig (shown as the hint). Relative paths resolve from the current directory. `--sig-out` only overrides the path; signing needs Signing key.",
                             "可选的分离签名输出路径；仅非空时作为 `--sig-out` 传给 `rmtool index`（需同时设置签名私钥）。留空 = CLI 默认 <out>/index.json.sig（即占位提示）。相对路径按当前目录解析。`--sig-out` 只覆盖输出路径，签名仍需设置签名私钥。"));
    }
    ImGui::SameLine(0.0f, 4.0f);
    ImGui::PushStyleVar(ImGuiStyleVar_FramePadding, ImVec2(0, 5));
    if (ImGui::Button("…##release-index-sig-out-pick", ImVec2(browse_w, bh))) {
        pick_save_target(state, DialogTarget::ReleaseSigOut, sig_out_raw.empty() ? derived_sig : abs_from_cwd(sig_out_raw).u8string());
    }
    ImGui::PopStyleVar();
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
    ui::push_font(ui::mono_font());
    ImGui::TextWrapped("%s", info.c_str());
    ui::pop_font(ui::mono_font());
    ImGui::PopStyleColor();
    if (state.release_index_ran) {
        ImGui::TextColored(state.release_index_ok ? diag_ok_color(state) : diag_error_color(state), "%s", state.release_index_log.c_str());
        if (!state.release_index_output.empty()) {
            ascii_code_box("release-index-output", state.release_index_output, 84.0f);
        }
    }
}

// ---- Install from index: `rmtool install ... --dest <game>/runtime_mods ----
void draw_release_install_section(AppState& state) {
    const bool open = release_section_header("release-install", tr("Install from index", "从索引安装"), "rmtool install");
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
           "向 `rmtool install` 传 --force 以覆盖已存在的 <游戏根>/runtime_mods/<模组 ID> 目标（旧文件可能被覆盖；详见 CLI 报告）"), 1);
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
    auto small_label = [](const char* text) {
        ui::push_font(ui::small_font());
        ImGui::SetCursorPosY(ImGui::GetCursorPosY() + (ImGui::GetFrameHeight() - ui::font_size(ui::small_font())) * 0.5f);
        ImGui::TextDisabled("%s", text);
        ui::pop_font(ui::small_font());
    };
    const float bh = ImGui::GetFrameHeight();
    const float browse_w = 28.0f;
    ImGui::SetNextItemWidth(420);
    ImGui::InputTextWithHint("##release-install-index", derived.c_str(), &state.release_install_index);
    if (ImGui::IsItemHovered()) {
        ImGui::SetTooltip("%s", tr("Index path; empty = derived <pack out dir>/index.json. Relative paths resolve from the current directory. The CLI resolves and validates the file.",
                                   "索引路径；留空 = 派生的 <打包输出目录>/index.json。相对路径相对当前目录。文件由 CLI 解析并校验。"));
    }
    ui::toolbar_hint(tr("(empty = derived index.json)", "（留空 = 派生的 index.json）"));
    small_label(tr("Index signature", "索引签名"));
    ImGui::SameLine(0.0f, 6.0f);
    ImGui::SetNextItemWidth(330);
    ImGui::InputTextWithHint("##release-install-sig",
                             tr("<index>.sig (empty = auto when present + Pack pub)", "<index>.sig（留空 = 存在且已设 Pack 公钥时自动验证）"),
                             &state.release_install_sig);
    if (ImGui::IsItemHovered()) {
        ImGui::SetTooltip("%s",
                          tr("Optional detached Ed25519 index signature passed as `--index-sig` only when non-empty (requires the Pack public key `--pub`; the CLI verifies it over the exact INDEX bytes before parsing or writing). Empty = use an existing sibling <index>.sig automatically only when the Pack public key is set; otherwise no --index-sig is passed (index signature not verified). To skip an unwanted auto-verification, remove/rename the sibling .sig or clear the Pack public key. A signed index build prefills this field with the reported signature path; edit or clear it freely. Relative paths resolve from the current directory.",
                             "可选的分离式 Ed25519 索引签名；仅非空时作为 `--index-sig` 传入（需要 Pack 公钥 `--pub`；CLI 在解析/写入前按 INDEX 原始字节验证）。留空 = 仅当已设置 Pack 公钥且存在同目录 <index>.sig 时自动验证；否则不传 --index-sig（不验证索引签名）。如需跳过自动验证，可删除/重命名同目录 .sig 或清空 Pack 公钥。签名生成索引成功后会用报告中的签名路径自动填入此字段；可自由修改/清空。相对路径按当前目录解析。"));
    }
    ImGui::SameLine(0.0f, 4.0f);
    ImGui::PushStyleVar(ImGuiStyleVar_FramePadding, ImVec2(0, 5));
    if (ImGui::Button("…##release-install-sig-pick", ImVec2(browse_w, bh))) pick_file_target(state, DialogTarget::ReleaseIndexSig, state.release_install_sig);
    ImGui::PopStyleVar();
    if (ImGui::IsItemHovered()) {
        ImGui::SetTooltip("%s", tr("Choose the detached index signature file (--index-sig)", "选择分离式索引签名文件（--index-sig）"));
    }
    ImGui::SameLine(0.0f, 8.0f);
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
    ImGui::SetCursorPosY(ImGui::GetCursorPosY() + 3.5f);
    ui::push_font(ui::small_font());
    ImGui::PushStyleColor(ImGuiCol_Text, sig_hint_color);
    ImGui::TextUnformatted(sig_hint.c_str());
    ImGui::PopStyleColor();
    ui::pop_font(ui::small_font());
    ui::push_font(ui::mono_font());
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
    ui::pop_font(ui::mono_font());
    if (state.release_install_ran) {
        ImGui::TextColored(state.release_install_ok ? diag_ok_color(state) : diag_error_color(state), "%s", state.release_install_log.c_str());
        if (!state.release_install_output.empty()) {
            ascii_code_box("release-install-output", state.release_install_output, 96.0f);
        }
    }
}

// ---- Author CI: preview (--dry-run) / write workflow / copy YAML ----
void draw_release_ci_section(AppState& state) {
    const bool open = release_section_header("release-ci", tr("Author CI", "作者 CI"), "rmtool ci init");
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
    ImGui::SameLine(0.0f, 4.0f);
    const float bh = ImGui::GetFrameHeight();
    ImGui::PushStyleVar(ImGuiStyleVar_FramePadding, ImVec2(0, 5));
    if (ImGui::Button("…##release-ci-repo-pick", ImVec2(28.0f, bh))) pick_folder(state, DialogTarget::CiRepo);
    ImGui::PopStyleVar();
    if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", tr("Choose the mod repository folder", "选择模组仓库目录"));
    ImGui::SameLine(0.0f, 10.0f);
    ui::push_font(ui::small_font());
    ImGui::SetCursorPosY(ImGui::GetCursorPosY() + (bh - ui::font_size(ui::small_font())) * 0.5f);
    ImGui::TextDisabled("%s", tr("Relink ref", "Relink ref"));
    ui::pop_font(ui::small_font());
    ImGui::SameLine(0.0f, 6.0f);
    ImGui::SetNextItemWidth(120);
    ImGui::InputTextWithHint("##release-ci-ref", "master", &state.release_ci_ref);
    if (ImGui::IsItemHovered()) {
        ImGui::SetTooltip("%s", tr("Branch, tag or commit of the public MHGUXX-Relink SDK cloned by the workflow (--relink-ref; default master when empty)",
                                   "工作流克隆公开 MHGUXX-Relink SDK 的分支/标签/提交（--relink-ref；留空时 CLI 默认 master）"));
    }
    ImGui::SameLine(0.0f, 10.0f);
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
        ascii_code_box("release-ci-yaml", state.release_ci_workflow, 120.0f);
    }
}

// ---- Verify release archive: read-only `rmtool release --verify-archive FILE`
//
// The header row carries the file field + picker + Verify button so the panel
// works without a mod selected or a Relink checkout (it stays available while
// the review above shows "No mod selected").  The result card lives in the
// collapsible body; a run (or the `--verify-archive FILE` startup flag) opens
// it.  The CLI never writes anything in this mode.
void draw_release_verify_section(AppState& state) {
    const bool force_open = state.release_verify_open;
    state.release_verify_open = false;
    const bool open = release_section_header("release-verify", tr("Verify release archive", "校验发布归档"), "rmtool release --verify-archive",
                                             false, force_open);
    const float row_h = ImGui::GetFrameHeight();
    const float picker_w = 28.0f;
    const char* verify_label = tr("Verify archive", "校验归档");
    const float btn_w = ui::button_width(verify_label);
    ImGui::SameLine();
    const float avail = ImGui::GetContentRegionAvail().x;
    const float input_w = std::min(360.0f, std::max(150.0f, avail - picker_w - btn_w - 14.0f));
    const float extra = avail - (input_w + picker_w + 6.0f + btn_w);
    if (extra > 0.0f) ImGui::SetCursorPosX(ImGui::GetCursorPosX() + extra);
    ImGui::SetNextItemWidth(input_w);
    ImGui::InputTextWithHint("##release-verify-path", tr("release bundle .zip path", "发布归档 .zip 路径"), &state.release_verify_path);
    if (ImGui::IsItemHovered()) {
        ImGui::SetTooltip("%s",
                          tr("Release bundle (ZIP) to verify with `rmtool release --verify-archive FILE --json`; relative paths resolve from the working directory. Runs read-only: no Relink checkout or mod selection needed, nothing is written. Ed25519 signatures are checked for format only, not authenticated.",
                             "要用 `rmtool release --verify-archive FILE --json` 校验的发布归档（ZIP）；相对路径按当前工作目录解析。只读运行：无需 Relink 检出或选择模组，不写任何文件。Ed25519 签名仅检查格式，不做签名认证。"));
    }
    ImGui::SameLine(0.0f, 4.0f);
    ImGui::PushStyleVar(ImGuiStyleVar_FramePadding, ImVec2(0, 5));
    if (ImGui::Button("…##release-verify-pick", ImVec2(picker_w, row_h))) pick_file_target(state, DialogTarget::VerifyArchive, state.release_verify_path);
    ImGui::PopStyleVar();
    if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", tr("Choose the release bundle ZIP to verify", "选择要校验的发布归档 ZIP 文件"));
    ImGui::SameLine(0.0f, 6.0f);
    if (ui::primary_button(verify_label, ImVec2(btn_w, row_h))) run_release_verify(state);
    if (ImGui::IsItemHovered()) {
        ImGui::SetTooltip("%s",
                          tr("Run `rmtool release --verify-archive FILE --json`: read-only ZIP/SHA256SUMS/cross-file verification (works without a Relink checkout or selected mod; writes nothing).",
                             "运行 `rmtool release --verify-archive FILE --json`：只读校验 ZIP/SHA256SUMS/跨文件一致性（无需 Relink 检出或选择模组；不写任何文件）。"));
    }
    if (!open) return;
    if (!state.release_verify_ran) {
        small_hint(tr("Read-only check of a release bundle: ZIP entries + SHA256SUMS + release.json/index.json cross-checks. No Relink checkout or mod selection needed; nothing is written; Ed25519 archive/index signatures are checked for format only, not authenticated.",
                      "只读校验发布归档：ZIP 结构与条目、SHA256SUMS、release.json/index.json 交叉一致。无需 Relink 检出或选择模组；不写任何文件；归档/索引的 Ed25519 签名仅做格式检查，不做签名认证。"));
        return;
    }
    if (!state.release_verify_result.is_object()) {
        ImGui::PushStyleColor(ImGuiCol_Text, diag_error_color(state));
        ImGui::TextWrapped("%s", state.release_verify_log.c_str());
        ImGui::PopStyleColor();
        small_hint(tr("Fatal error: no JSON report (missing/unreadable file or bad argument). Nothing was written.",
                      "致命错误：没有 JSON 报告（文件缺失/不可读或参数错误）。未写入任何文件。"));
        return;
    }
    const json& report = state.release_verify_result;
    const VerifyArchiveSummary summary = parse_verify_archive_report(report, state.release_verify_exit_code);
    if (!summary.valid) {
        ImGui::PushStyleColor(ImGuiCol_Text, diag_error_color(state));
        ImGui::TextWrapped("%s", state.release_verify_log.c_str());
        ImGui::PopStyleColor();
        small_hint(tr("Unexpected verify-archive report (missing mode=verify-archive/bundle/errors); see the log for the raw output.",
                      "校验报告格式异常（缺少 mode=verify-archive/bundle/errors）；原始输出见日志。"));
        return;
    }
    ui::card_begin("release-verify-result");
    {
        const float row_x = ImGui::GetCursorScreenPos().x;
        const float row_y = ImGui::GetCursorScreenPos().y;
        const float row_w = ImGui::GetContentRegionAvail().x;
        const float pill_h = ui::font_size(ui::small_font()) + 6.0f;
        ui::pill(summary.ok ? tr("Archive verified", "归档校验通过") : tr("Archive check failed", "归档校验失败"),
                 summary.ok ? ui::g_pal.ok : ui::g_pal.err, true,
                 summary.ok ? tr("verify-archive ok=true (read-only; nothing written)", "verify-archive ok=true（只读；未写入任何文件）")
                            : tr("verify-archive reported errors", "verify-archive 报告校验错误"));
        ImGui::SameLine(0.0f, 6.0f);
        ui::pill((std::string("rc=") + std::to_string(summary.exit_code)).c_str(), summary.ok ? ui::g_pal.ok : ui::g_pal.err, false);
        ImGui::SameLine(0.0f, 6.0f);
        ui::pill((std::to_string(summary.bundle.entries.size()) + " " + tr("entries", "条目")).c_str(), ui::g_pal.info, false,
                 tr("bundle entries", "归档条目数"));
        if (summary.has_index) {
            ImGui::SameLine(0.0f, 6.0f);
            ui::pill((tr("Index ", "索引 ") + std::to_string(summary.index_count) + tr(" mods", " 模组")).c_str(), ui::g_pal.info, false,
                     tr("index.json inside the bundle (cross-checked against release.json)", "归档内的 index.json（与 release.json 交叉校验）"));
            if (summary.index_signed) {
                ImGui::SameLine(0.0f, 6.0f);
                ui::pill(tr("index signed (format-only)", "索引已签名（仅格式检查）"), ui::g_pal.warn, true,
                         tr("index.json.sig is present with a valid ed25519 format; verify-archive does not authenticate it (use `install --index-sig --pub`).",
                            "index.json.sig 存在且 ed25519 格式有效；verify-archive 不认证签名（请用 `install --index-sig --pub`）。"));
            }
        }
        if (!summary.errors.empty()) {
            ImGui::SameLine(0.0f, 6.0f);
            ui::pill((std::to_string(summary.errors.size()) + " " + tr("errors", "错误")).c_str(), ui::g_pal.err, true);
        }
        {
            const char* meta = "mode=verify-archive";
            ImFont* mf = ui::mono_font();
            const float mw = ui::text_width(meta, mf);
            if (row_w > 520.0f) {
                ImDrawList* dl = ImGui::GetWindowDrawList();
                dl->AddText(mf, ui::font_size(mf), ImVec2(row_x + row_w - mw, row_y + (pill_h - ui::font_size(mf)) * 0.5f),
                            ImGui::GetColorU32(ui::g_pal.muted), meta);
            }
        }
        ui::push_font(ui::small_font());
        ImGui::TextWrapped("%s: %s", tr("Archive", "归档"), summary.bundle.path.c_str());
        std::string meta_line = "sha256 " + summary.bundle.sha256 + "  ·  " + std::to_string(summary.bundle.size) + " " + tr("bytes", "字节") +
                                "  ·  " + std::to_string(summary.bundle.entries.size()) + " " + tr("entries", "条目");
        if (!summary.bundle.manifest.empty()) meta_line += "  ·  manifest " + summary.bundle.manifest;
        ImGui::TextDisabled("%s", meta_line.c_str());
        ImGui::TextWrapped("%s (%zu): %s", tr("Entries", "条目"), summary.bundle.entries.size(),
                           join_strings(summary.bundle.entries, ", ").c_str());
        ui::pop_font(ui::small_font());
        // Mod / .rmod / index summary.
        std::string detail;
        if (summary.has_mod) {
            detail += std::string(tr("mod", "模组")) + ": " + summary.mod_id;
            if (!summary.mod_version.empty()) detail += " " + summary.mod_version;
        }
        if (summary.has_archive) {
            if (!detail.empty()) detail += "  |  ";
            detail += ".rmod: " + summary.archive_file;
            if (summary.archive_size >= 0) detail += " (" + std::to_string(summary.archive_size) + " " + tr("bytes", "字节") + ")";
            detail += "  sha256 " + summary.archive_sha256;
            detail += std::string("  signed=") + (summary.archive_signed ? "true" : "false") +
                      " verified=" + (summary.archive_verified ? "true" : "false");
        }
        if (!detail.empty()) detail += "  |  ";
        detail += std::string(tr("index", "索引")) + ": ";
        if (summary.has_index) {
            detail += verify_index_summary_line(summary);
        } else {
            detail += tr("none", "无");
        }
        ui::push_font(ui::mono_font());
        ImGui::PushStyleColor(ImGuiCol_Text, ImGui::GetStyleColorVec4(ImGuiCol_TextDisabled));
        ImGui::TextWrapped("%s", detail.c_str());
        ImGui::PopStyleColor();
        ui::pop_font(ui::mono_font());
        if (!summary.errors.empty()) {
            ImGui::PushStyleColor(ImGuiCol_Text, diag_error_color(state));
            ImGui::TextUnformatted((std::string(tr("Errors", "错误")) + " (" + std::to_string(summary.errors.size()) + ")").c_str());
            ImGui::PopStyleColor();
            draw_release_messages(state, "error", "错误", json_field(report, "errors"), true);
        }
        if (!summary.warnings.empty()) {
            ImGui::PushStyleColor(ImGuiCol_Text, diag_warn_color(state));
            ImGui::TextUnformatted((std::string(tr("Warnings", "警告")) + " (" + std::to_string(summary.warnings.size()) + ")").c_str());
            ImGui::PopStyleColor();
            draw_release_messages(state, "warning", "警告", json_field(report, "warnings"), false);
        }
    }
    ui::card_end();
    small_hint(tr("Read-only: nothing was written. This verifies the manifest/entries/cross-file consistency only; it does not authenticate Ed25519 signatures — both the archive signature and the optional index signature (index.json.sig) are format-checked only (use `pack verify --ed25519-pub` / `install --index-sig --pub` for publisher identity).",
                  "只读校验：未写入任何文件。仅校验清单/条目/跨文件一致性，不认证 Ed25519 签名——归档签名与可选的索引签名（index.json.sig）均仅做格式检查（发布者身份请用 `pack verify --ed25519-pub` / `install --index-sig --pub`）。"));
}

void draw_release_tab(AppState& state) {
    const bool has_mod = state.selected >= 0 && state.selected < static_cast<int>(state.mods.size());
    const bool archive_mode = state.release_archive;
    std::string mod;
    ImGuiStyle& style = ImGui::GetStyle();
    if (!has_mod) {
        ui::empty_state(tr("No mod selected", "未选择模组"),
                        tr("Pick a mod in the left panel to review its release readiness. The archive verification, distribution and CI sections below still work (Install needs a mod id).",
                           "请先在左侧选择一个模组，再运行发布检查。下方的校验发布归档、分发与 CI 分区仍可使用（安装需要模组 ID）。"));
    } else {
        mod = state.mods[state.selected];
        // load_manifest()/save reset release_mod; opening or switching to this tab
        // for a mod runs the read-only review once (same lazy pattern as Diagnostics).
        // A startup archive attempt that failed before the CLI ran (e.g.
        // `--release-archive-demo` with `--pub` but no `--key`) leaves its
        // inline error/log for this first review; keep it visible instead of
        // letting the initial read-only review wipe it (the review itself is
        // still stored so the card shows the report-only baseline).
        if (state.release_mod != mod) {
            const bool keep_archive_failure =
                state.release_archive_ran && !state.release_archive_ok &&
                !(state.release_result.is_object() && json_string(state.release_result, "mode") == "pack");
            const bool keep_ran = state.release_archive_ran;
            const bool keep_ok = state.release_archive_ok;
            const std::string keep_error = state.release_archive_error;
            const int keep_code = state.release_archive_exit_code;
            const std::string keep_log = state.release_archive_log;
            run_release_review(state);
            if (keep_archive_failure) {
                state.release_archive_ran = keep_ran;
                state.release_archive_ok = keep_ok;
                state.release_archive_error = keep_error;
                state.release_archive_exit_code = keep_code;
                state.release_archive_log = keep_log;
            }
        }

        const float row_x = ImGui::GetCursorScreenPos().x;
        const float row_y = ImGui::GetCursorScreenPos().y;
        const float row_h = ImGui::GetFrameHeight();
        const char* run_label = archive_mode ? tr("Run release archive", "运行发布归档") : tr("Run release review", "运行发布检查");
        if (ui::primary_button(run_label, ImVec2(ui::button_width(run_label), row_h))) {
            if (archive_mode) run_release_archive(state);
            else run_release_review(state);
        }
        if (ImGui::IsItemHovered()) {
            ImGui::SetTooltip("%s",
                              archive_mode
                                  ? tr("Run `rmtool release <mod> --archive [--archive-name FILE] [--out DIR] [--with-index] [--key PRIVATE.pem] [--pub PUBLIC.pem] [--force] --json`: packs/verifies the .rmod, writes release.json/RELEASE.md and the deterministic release ZIP + SHA256SUMS under --out (default dist); with --with-index also writes index.json (+ index.json.sig when --key is set). Writes files!",
                                       "对当前模组运行 `rmtool release <mod> --archive [--archive-name 文件名] [--out 目录] [--with-index] [--key 私钥.pem] [--pub 公钥.pem] [--force] --json`：打包/校验 .rmod，写入 release.json/RELEASE.md 与确定性发布 ZIP + SHA256SUMS（--out 默认 dist）；勾选 --with-index 时另写 index.json（设置 --key 时含 index.json.sig）。会写入文件！")
                                  : tr("Run `rmtool release <mod> --report-only --json` for this mod (read-only; no archive or files are written)",
                                       "对当前模组运行 `rmtool release <mod> --report-only --json`（只读；不生成归档或写入文件）"));
        }
        ImGui::SameLine(0.0f, 8.0f);
        const bool has_report = state.release_result.is_object();
        const char* copy_label = tr("Copy summary", "复制摘要");
        ImGui::BeginDisabled(!has_report);
        if (ui::secondary_button(copy_label, ImVec2(ui::button_width(copy_label), row_h))) {
            const std::string summary = release_summary(state);
            ImGui::SetClipboardText(summary.c_str());
            append_log(state, "[release] summary copied (" + std::to_string(summary.size()) + " chars)");
            state.status = "release summary copied";
        }
        ImGui::EndDisabled();
        if (ImGui::IsItemHovered(ImGuiHoveredFlags_AllowWhenDisabled)) {
            ImGui::SetTooltip("%s", tr("Copy the review result as plain text (English tokens)", "把检查结果复制为纯文本（英文固定字段）"));
        }
        ImGui::SameLine(0.0f, 8.0f);
        ImGui::Checkbox(tr("Pack release archive (--archive)", "打包发布归档（--archive）"), &state.release_archive);
        if (ImGui::IsItemHovered()) {
            ImGui::SetTooltip("%s",
                              tr("When checked, the primary action runs `rmtool release <mod> --archive ...` (pack + verify + deterministic ZIP + SHA256SUMS) instead of the read-only `--report-only` review. The auto review when entering this tab / switching mods always stays read-only; archive outputs are only written by an explicit action click.",
                                 "勾选后主按钮运行 `rmtool release <mod> --archive ...`（打包 + 校验 + 确定性 ZIP + SHA256SUMS），而非只读 `--report-only` 评审。进入本页/切换模组时的自动检查始终只读；只有点击主按钮才写入归档产物。"));
        }
        ImGui::SameLine(0.0f, 8.0f);
        ui::push_font(ui::small_font());
        ImGui::SetCursorPosY(ImGui::GetCursorPosY() + (row_h - ui::font_size(ui::small_font())) * 0.5f);
        ImGui::TextDisabled("%s", archive_mode ? tr("pack + verify + ZIP; optional --with-index + --key/--pub (writes --out)", "打包 + 校验 + ZIP；可选 --with-index + --key/--pub（写入 --out）")
                                               : tr("report-only (read-only) · check to archive", "仅只读评审（--report-only）· 勾选后打包归档"));
        ui::pop_font(ui::small_font());
        float next_y = row_y + row_h + style.ItemSpacing.y;
        ImGui::SetCursorScreenPos(ImVec2(row_x, next_y));
        if (archive_mode) {
            const float row2_y = next_y;
            const float rh = row_h;
            auto small_label = [](const char* text) {
                ui::push_font(ui::small_font());
                ImGui::SetCursorPosY(ImGui::GetCursorPosY() + (ImGui::GetFrameHeight() - ui::font_size(ui::small_font())) * 0.5f);
                ImGui::TextDisabled("%s", text);
                ui::pop_font(ui::small_font());
            };
            small_label(tr("Archive name (--archive-name)", "归档名（--archive-name）"));
            ImGui::SameLine(0.0f, 6.0f);
            ImGui::SetNextItemWidth(180);
            ImGui::InputTextWithHint("##release-archive-name", "<id>-<version>-release.zip", &state.release_archive_name);
            if (ImGui::IsItemHovered()) {
                ImGui::SetTooltip("%s",
                                  tr("Optional `--archive-name FILE`: a plain file name inside --out (no path separators/..; .rmod suffix rejected). Empty = CLI default <mod-id>-<version>-release.zip. Only passed while 打包发布归档 is checked.",
                                     "可选 `--archive-name 文件名`：--out 内的纯文件名（不能含路径分隔符/..；拒绝 .rmod 后缀）。留空 = CLI 默认 <模组 ID>-<版本>-release.zip。仅在勾选“打包发布归档”时传入。"));
            }
            ImGui::SameLine(0.0f, 10.0f);
            small_label(tr("Output dir (--out)", "输出目录（--out）"));
            ImGui::SameLine(0.0f, 6.0f);
            ImGui::SetNextItemWidth(200);
            ImGui::InputTextWithHint("##release-archive-out", tr("dist (working dir)", "dist（当前工作目录）"), &state.release_archive_out);
            if (ImGui::IsItemHovered()) {
                ImGui::SetTooltip("%s",
                                  tr("Optional `--out DIR` for the release outputs (.rmod, release.json, RELEASE.md, release ZIP). Relative paths resolve from the Workbench working directory; empty = CLI default `dist`. Existing outputs are refused by the CLI unless Overwrite existing outputs (--force) is checked.",
                                     "可选的 `--out 目录`，用于发布产物（.rmod、release.json、RELEASE.md、发布 ZIP）。相对路径按 Workbench 当前工作目录解析；留空 = CLI 默认 `dist`。已有产物时需勾选“覆盖已有产物（--force）”，否则由 CLI 拒绝。"));
            }
            ImGui::SameLine(0.0f, 10.0f);
            ImGui::Checkbox(tr("Overwrite existing outputs (--force)", "覆盖已有产物（--force）"), &state.release_archive_force);
            if (ImGui::IsItemHovered()) {
                ImGui::SetTooltip("%s",
                                  tr("Pass `--force` to overwrite existing release outputs (.rmod, release.json, RELEASE.md, release ZIP) in --out. A different --archive-name does not remove a previously named ZIP; use --force for the current targets.",
                                     "传 `--force` 覆盖 --out 中已有的发布产物（.rmod、release.json、RELEASE.md、发布 ZIP）。改 --archive-name 不会删除旧名字的 ZIP；只覆盖当前目标。"));
            }
            next_y = row2_y + rh + style.ItemSpacing.y;

            // Second archive row: `--with-index` + `--key` / `--pub`.  Only
            // shown in archive mode; the auto/read-only review never passes
            // any of these.  The key files are only passed by path to the CLI.
            const float row3_y = next_y;
            ImGui::SetCursorScreenPos(ImVec2(row_x, row3_y));
            ImGui::Checkbox(tr("Generate index and sign (--with-index)", "生成索引并签名（--with-index）"), &state.release_archive_with_index);
            if (ImGui::IsItemHovered()) {
                ImGui::SetTooltip("%s",
                                  tr("Pass `--with-index` in archive mode: generate <out>/index.json via upstream `pack index`; with --key the index is signed into <out>/index.json.sig too. Only valid in pack mode (never passed with --report-only; the auto review stays read-only). The release bundle then includes index.json (and index.json.sig when signed).",
                                     "在归档模式下传 `--with-index`：通过上游 `pack index` 生成 <out>/index.json；设置 --key 时索引用同一私钥签署为 <out>/index.json.sig。仅打包模式可用（--report-only 不传该参数；自动检查始终只读）。发布归档 ZIP 将包含 index.json（签名时含 index.json.sig）。"));
            }
            ImGui::SameLine(0.0f, 10.0f);
            small_label(tr("Private key (--key)", "签名私钥（--key）"));
            ImGui::SameLine(0.0f, 6.0f);
            ImGui::SetNextItemWidth(180);
            ImGui::InputTextWithHint("##release-archive-key", "ed25519.key PEM", &state.release_archive_key);
            if (ImGui::IsItemHovered()) {
                ImGui::SetTooltip("%s",
                                  tr("Optional `--key PRIVATE.pem`: Ed25519 private key path (from `rmtool pack keygen` / `rmtool ci keys`) passed to the CLI to sign the .rmod and, with --with-index, index.json -> index.json.sig. Signing needs Python `cryptography`. Empty = unsigned. Only the path is passed to the CLI; key contents are never read, shown or logged.",
                                     "可选 `--key 私钥.pem`：Ed25519 私钥路径（来自 `rmtool pack keygen` / `rmtool ci keys`），传给 CLI 用于签署 .rmod；同时勾选 --with-index 时也签署 index.json → index.json.sig。签名需要 Python `cryptography`。留空 = 不签名。仅把路径传给 CLI；不读取、不显示、不记录私钥内容。"));
            }
            ImGui::SameLine(0.0f, 4.0f);
            ImGui::PushStyleVar(ImGuiStyleVar_FramePadding, ImVec2(0, 5));
            if (ImGui::Button("…##release-archive-key-pick", ImVec2(28.0f, row_h))) {
                pick_file_target(state, DialogTarget::ReleaseArchiveKey, state.release_archive_key);
            }
            ImGui::PopStyleVar();
            if (ImGui::IsItemHovered()) {
                ImGui::SetTooltip("%s", tr("Choose the Ed25519 private key PEM for --key", "选择用于 --key 的 Ed25519 私钥 PEM"));
            }
            ImGui::SameLine(0.0f, 10.0f);
            small_label(tr("Public key (--pub)", "验签公钥（--pub）"));
            ImGui::SameLine(0.0f, 6.0f);
            ImGui::SetNextItemWidth(180);
            ImGui::InputTextWithHint("##release-archive-pub", "ed25519.pub PEM", &state.release_archive_pub);
            if (ImGui::IsItemHovered()) {
                ImGui::SetTooltip("%s",
                                  tr("Optional `--pub PUBLIC.pem`: Ed25519 public key path used with --key to verify the archive signature (archive verified=true). --pub without --key is refused before running (the CLI exits 2: `--pub requires --key ...`). Without --pub the CLI still signs but warns that the signature was not independently verified (signed=true, verified=false).",
                                     "可选 `--pub 公钥.pem`：Ed25519 公钥路径，与 --key 配套时验证归档签名（archive verified=true）。只填 --pub 不填 --key 会在运行前被拒绝（CLI 同样以退出码 2 报 `--pub requires --key ...`）。只填 --key 不填 --pub 时 CLI 仍会签名，但警告未独立验签（signed=true, verified=false）。"));
            }
            ImGui::SameLine(0.0f, 4.0f);
            ImGui::PushStyleVar(ImGuiStyleVar_FramePadding, ImVec2(0, 5));
            if (ImGui::Button("…##release-archive-pub-pick", ImVec2(28.0f, row_h))) {
                pick_file_target(state, DialogTarget::ReleaseArchivePub, state.release_archive_pub);
            }
            ImGui::PopStyleVar();
            if (ImGui::IsItemHovered()) {
                ImGui::SetTooltip("%s", tr("Choose the Ed25519 public key PEM for --pub", "选择用于 --pub 的 Ed25519 公钥 PEM"));
            }
            // Compact validation/signing status after the fields when it fits.
            {
                const std::string key_now = trim_copy(state.release_archive_key);
                const std::string pub_now = trim_copy(state.release_archive_pub);
                const char* status_text = nullptr;
                ImVec4 status_color = ImGui::GetStyleColorVec4(ImGuiCol_TextDisabled);
                const char* status_tip = nullptr;
                if (!pub_now.empty() && key_now.empty()) {
                    status_text = tr("missing --key", "缺少 --key");
                    status_color = diag_error_color(state);
                    status_tip = "--pub requires --key: provide the private key used to sign the archive (the CLI exits 2; Run is refused before spawning the CLI)";
                } else if (!key_now.empty() && pub_now.empty()) {
                    status_text = tr("--key only (unverified)", "仅 --key（未验签）");
                    status_color = diag_warn_color(state);
                    status_tip = "--key signs the archive (and index.json with --with-index) but without --pub the CLI cannot verify the signature: signed=true, verified=false, plus a CLI warning";
                } else if (!key_now.empty() && !pub_now.empty()) {
                    status_text = tr("sign + verify", "签名 + 验签");
                    status_tip = "--key signs the .rmod (and index.json with --with-index); --pub verifies the archive signature (verified=true). Key files are only passed by path; contents are never read or logged";
                } else {
                    status_text = tr("unsigned", "未签名");
                    status_tip = "No --key/--pub: the archive is unsigned; --with-index still writes an unsigned index.json (signature null)";
                }
                ui::push_font(ui::small_font());
                const float status_w = ui::text_width(status_text, ui::small_font());
                ImGui::SameLine(0.0f, 10.0f);
                if (ImGui::GetContentRegionAvail().x > status_w + 4.0f) {
                    ImGui::SetCursorPosY(ImGui::GetCursorPosY() + (row_h - ui::font_size(ui::small_font())) * 0.5f);
                    ImGui::TextColored(status_color, "%s", status_text);
                    if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", status_tip);
                }
                ui::pop_font(ui::small_font());
            }
            next_y = row3_y + rh + style.ItemSpacing.y;
        }
        if (state.release_archive_ran) {
            ImGui::SetCursorScreenPos(ImVec2(row_x, next_y));
            ImGui::PushStyleColor(ImGuiCol_Text, state.release_archive_ok ? diag_ok_color(state) : diag_error_color(state));
            ImGui::TextWrapped("%s", state.release_archive_log.c_str());
            ImGui::PopStyleColor();
            next_y = ImGui::GetCursorScreenPos().y + style.ItemSpacing.y;
        }
        ImGui::SetCursorScreenPos(ImVec2(row_x, next_y));
    }
    // Upper region: read-only release review (scrolls).  Lower region:
    // verify/archive + distribution/CI sections (scrolls when command output,
    // result cards or YAML are shown).  The lower region keeps the verify
    // header row, the signing option rows and the three distribution/CI
    // sections on screen at 1360x860 while the review scrolls independently.
    const float avail_y = ImGui::GetContentRegionAvail().y;
    // Archive mode adds the archive-name/out/force row, the index/signing row
    // and the inline result line; the review gets more height then so the
    // index line, bundle entries and signing warning stay visible (the lower
    // verification/Index/Install/CI region scrolls).  The default review keeps
    // the full layout (verify header + Index/Install/CI on screen at 1360x860).
    const bool archive_rows = has_mod && (state.release_archive || state.release_archive_ran);
    const float dist_h = archive_rows ? std::min(216.0f, std::max(196.0f, avail_y * 0.44f))
                                      : std::min(340.0f, std::max(252.0f, avail_y * 0.62f));
    const float review_h = std::max(80.0f, avail_y - dist_h - 14.0f);
    if (has_mod) {
        ImGui::PushStyleVar(ImGuiStyleVar_WindowPadding, ImVec2(0, 0));
        ImGui::BeginChild("release-scroll", ImVec2(0, review_h), false);
        if (!state.release_ran) {
            small_hint(tr("Not run yet.", "尚未运行。"));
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

            // ---- Summary card: readiness / risk / archive / identity --------
            ui::card_begin("release-summary");
            {
                const float row_x = ImGui::GetCursorScreenPos().x;
                const float row_y = ImGui::GetCursorScreenPos().y;
                const float row_w = ImGui::GetContentRegionAvail().x;
                const float pill_h = ui::font_size(ui::small_font()) + 6.0f;
                ui::pill(ok ? tr("Release ready", "发布就绪") : tr("Release not ready", "发布未就绪"), ok ? ui::g_pal.ok : ui::g_pal.err, true,
                         ok ? tr("Release review passed (ok=true)", "发布检查通过（ok=true）") : tr("Release review found blocking errors (ok=false)", "发布检查发现阻塞性错误（ok=false）"));
                ImGui::SameLine(0.0f, 6.0f);
                ui::pill((std::string(tr("risk", "风险")) + ": " + risk_name(risk)).c_str(), release_risk_color(state, risk), true, ("risk=" + risk).c_str());
                const json& archive = json_field(report, "archive");
                const bool pack_mode = mode == "pack";
                const BundleSummary bundle = parse_bundle_summary(report);
                const ReleaseIndexSummary index = parse_release_index_summary(report);
                ImGui::SameLine(0.0f, 6.0f);
                ui::pill(archive.is_object() ? tr("archive built", "已生成归档")
                                             : (pack_mode ? tr("archive not built", "未生成归档") : tr("report only", "仅报告")),
                         archive.is_object() ? ui::g_pal.info : ui::g_pal.muted, archive.is_object(),
                         archive.is_object() ? json_string(archive, "path").c_str() : nullptr);
                if (bundle.valid) {
                    ImGui::SameLine(0.0f, 6.0f);
                    const std::string bundle_pill = "ZIP " + std::to_string(bundle.entries.size()) + " " + tr("entries", "条目");
                    const std::string bundle_tip =
                        bundle.path + "  ·  sha256 " + bundle.sha256 + "  ·  " + std::to_string(bundle.size) + " bytes";
                    ui::pill(bundle_pill.c_str(), ui::g_pal.accent, true, bundle_tip.c_str());
                }
                if (index.requested) {
                    ImGui::SameLine(0.0f, 6.0f);
                    if (index.present) {
                        const std::string index_pill = tr("Index ", "索引 ") + std::to_string(index.count) + tr(" mods", " 模组");
                        const std::string index_tip = index.path + "  ·  " + index_status_detail(index);
                        const bool index_bad = index.returncode != 0 || index.count <= 0;
                        ui::pill(index_pill.c_str(),
                                 index_bad ? ui::g_pal.err : (index.is_signed ? (index.verified ? ui::g_pal.ok : ui::g_pal.warn) : ui::g_pal.info), true,
                                 index_tip.c_str());
                        if (index.is_signed) {
                            ImGui::SameLine(0.0f, 6.0f);
                            ui::pill(index.verified ? tr("ed25519 signed", "ed25519 已签名") : tr("ed25519 unverified", "ed25519 未验签"),
                                     index.verified ? ui::g_pal.ok : ui::g_pal.warn, true,
                                     index.verified
                                         ? tr("Index signed with the same Ed25519 key whose public half verified the archive (--key + --pub); release does not separately verify index.json.sig.",
                                              "索引使用同一 Ed25519 私钥签名，且公钥已用于验证归档（--key + --pub）；release 不单独验证 index.json.sig。")
                                         : tr("Index signed with --key but --pub was not given: the signature was not independently verified (see warnings).",
                                              "索引已用 --key 签名，但未提供 --pub，签名未独立验签（见警告）。"));
                        }
                    } else {
                        ui::pill(tr("index not generated", "索引未生成"), ui::g_pal.err, true,
                                 "--with-index was requested but the report carries index=null");
                    }
                }
                if (aggregate_errors) {
                    ImGui::SameLine(0.0f, 6.0f);
                    ui::pill((std::to_string(aggregate_errors) + " " + tr("errors", "错误")).c_str(), ui::g_pal.err, true);
                }
                if (aggregate_warnings) {
                    ImGui::SameLine(0.0f, 6.0f);
                    ui::pill((std::to_string(aggregate_warnings) + " " + tr("warnings", "警告")).c_str(), ui::g_pal.warn, true);
                }
                {
                    char meta[96];
                    std::snprintf(meta, sizeof meta, "ok=%s  mode=%s  rc=%d", ok ? "true" : "false", mode.c_str(), state.release_exit_code);
                    ImFont* mf = ui::mono_font();
                    const float mw = ui::text_width(meta, mf);
                    if (row_w > 640.0f) {
                        ImDrawList* dl = ImGui::GetWindowDrawList();
                        dl->AddText(mf, ui::font_size(mf), ImVec2(row_x + row_w - mw, row_y + (pill_h - ui::font_size(mf)) * 0.5f),
                                    ImGui::GetColorU32(ui::g_pal.muted), meta);
                    }
                }
                ImGui::TextWrapped("%s", release_mod_label(report_mod, fs::u8path(mod).filename().u8string()).c_str());
                if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", mod.c_str());
                ImGui::SameLine(0.0f, 10.0f);
                ImGui::SetCursorPosY(ImGui::GetCursorPosY() + 2.0f);
                ui::push_font(ui::small_font());
                ImGui::TextDisabled("%s %s  ·  api %s  ·  game %s", tr("version", "版本"), json_string(report_mod, "version", "?").c_str(),
                                    json_string(report_mod, "api", "?").c_str(), json_string(report_mod, "game", "?").c_str());
                ui::pop_font(ui::small_font());
                ui::push_font(ui::small_font());
                ImGui::PushStyleColor(ImGuiCol_Text, ImGui::GetStyleColorVec4(ImGuiCol_TextDisabled));
                if (archive.is_object()) {
                    std::string line = std::string(tr("Archive", "归档")) + ": " + json_string(archive, "path");
                    if (archive.contains("size") && archive["size"].is_number_integer()) line += " (" + std::to_string(archive["size"].get<long long>()) + " bytes)";
                    const std::string sha = json_string(archive, "sha256");
                    if (!sha.empty()) line += "  ·  sha256 " + sha;
                    line += std::string("  ·  signed=") + (json_bool(archive, "signed", false) ? "true" : "false") +
                            " verified=" + (json_bool(archive, "verified", false) ? "true" : "false");
                    ImGui::TextWrapped("%s", line.c_str());
                }
                if (index.requested) {
                    std::string line = std::string(tr("Index", "索引")) + ": ";
                    if (index.present) line += index_summary_line(index);
                    else line += tr("not generated", "未生成");
                    ImGui::TextWrapped("%s", line.c_str());
                    if (ImGui::IsItemHovered()) {
                        ImGui::SetTooltip("%s",
                                          index.present
                                              ? tr("index.json from `rmtool release --with-index`; signed into index.json.sig with the same --key when set. verified=true means --pub verified the archive with the same key; the release CLI does not separately verify index.json.sig (use `rmtool install <index> <id> --index-sig index.json.sig --pub <PUBLIC.pem>` to verify the index signature).",
                                                   "由 `rmtool release --with-index` 生成的 index.json；设置 --key 时用同一私钥签署为 index.json.sig。verified=true 表示 --pub 已用同一密钥验证归档；release CLI 不单独验证 index.json.sig（索引签名身份验证请用 `rmtool install <索引> <id> --index-sig index.json.sig --pub <公钥.pem>`）。")
                                              : tr("--with-index was requested but no index record was produced (pack/verify or the index step failed; see errors).",
                                                   "--with-index 已请求但未生成索引记录（打包/校验或索引步骤失败；见错误列表）。"));
                    }
                }
                // Key-without-pub: surface the CLI's unverified-signature
                // warning next to the archive/index lines so it is visible
                // without scrolling the review; the full Warnings list below
                // still carries every warning from the report.
                for (const auto& item : json_field(report, "warnings")) {
                    if (!item.is_string()) continue;
                    const std::string warning = item.get<std::string>();
                    if (warning.find("not independently verified") == std::string::npos) continue;
                    ImGui::PushStyleColor(ImGuiCol_Text, diag_warn_color(state));
                    ImGui::TextWrapped("%s: %s", tr("warning", "警告"), warning.c_str());
                    ImGui::PopStyleColor();
                }
                if (bundle.valid) {
                    std::string line = std::string(tr("Release bundle", "发布归档")) + ": " + bundle.path + " (" + std::to_string(bundle.size) +
                                       " bytes, " + std::to_string(bundle.entries.size()) + " " + tr("entries", "条目") + ")";
                    if (!bundle.sha256.empty()) line += "  ·  sha256 " + bundle.sha256;
                    ImGui::TextWrapped("%s", line.c_str());
                    std::string entries_line = std::string(tr("Bundle entries", "归档条目")) + " (" + std::to_string(bundle.entries.size()) + "): " +
                                               join_strings(bundle.entries, ", ");
                    if (!bundle.manifest.empty()) {
                        entries_line += "  ·  manifest " + bundle.manifest;
                        if (!bundle.manifest_sha256.empty()) entries_line += " (sha256 " + bundle.manifest_sha256 + ")";
                    }
                    ImGui::TextWrapped("%s", entries_line.c_str());
                }
                ImGui::PopStyleColor();
                ui::pop_font(ui::small_font());
                if (aggregate_errors) {
                    ImGui::PushStyleColor(ImGuiCol_Text, diag_error_color(state));
                    ImGui::TextUnformatted((std::string(tr("Errors", "错误")) + " (" + std::to_string(aggregate_errors) + ")").c_str());
                    ImGui::PopStyleColor();
                    draw_release_messages(state, "error", "错误", json_field(report, "errors"), true);
                }
                if (aggregate_warnings) {
                    ImGui::PushStyleColor(ImGuiCol_Text, diag_warn_color(state));
                    ImGui::TextUnformatted((std::string(tr("Warnings", "警告")) + " (" + std::to_string(aggregate_warnings) + ")").c_str());
                    ImGui::PopStyleColor();
                    draw_release_messages(state, "warning", "警告", json_field(report, "warnings"), false);
                }
            }
            ui::card_end();
            ImGui::Dummy(ImVec2(0.0f, 2.0f));

            // ---- Five check sections in one compact card ---------------------
            ui::card_begin("release-checks");
            ImGui::PushStyleVar(ImGuiStyleVar_ItemSpacing, ImVec2(8, 3));
            {
                const json& check = json_field(checks, "check");
                if (!check.is_object()) {
                    release_section_line(state, tr("Check", "检查"), tr("missing from report", "报告中缺少该分区"), diag_warn_color(state), "");
                } else {
                    const bool section_ok = json_bool(check, "ok", false);
                    char details[128];
                    std::snprintf(details, sizeof details, "%s: %zu | %s: %zu", tr("errors", "错误"), json_array_size(check, "errors"), tr("warnings", "警告"),
                                  json_array_size(check, "warnings"));
                    release_section_line(state, tr("Check", "检查"), section_ok ? tr("OK", "通过") : tr("errors found", "发现错误"),
                                         section_ok ? diag_ok_color(state) : diag_error_color(state), details);
                    draw_release_messages(state, "error", "错误", json_field(check, "errors"), true);
                    draw_release_messages(state, "warning", "警告", json_field(check, "warnings"), false);
                }
            }
            {
                const json& audit = json_field(checks, "audit");
                if (!audit.is_object()) {
                    release_section_line(state, tr("Audit", "审计"), tr("missing from report", "报告中缺少该分区"), diag_warn_color(state), "");
                } else {
                    const std::string audit_risk = json_string(audit, "risk", risk);
                    const json& hits = json_field(audit, "hits");
                    char details[128];
                    std::snprintf(details, sizeof details, "%s: %zu | %s: %zu | %s: %zu", tr("hits", "命中"), audit_hit_count(hits), tr("errors", "错误"),
                                  json_array_size(audit, "errors"), tr("warnings", "警告"), json_array_size(audit, "warnings"));
                    const std::string audit_status = std::string(tr("risk", "风险")) + ": " + risk_name(audit_risk);
                    release_section_line(state, tr("Audit", "审计"), audit_status, release_risk_color(state, audit_risk), details);
                    draw_release_messages(state, "error", "错误", json_field(audit, "errors"), true);
                    draw_release_messages(state, "warning", "警告", json_field(audit, "warnings"), false);
                    draw_release_hits(state, hits);
                }
            }
            {
                const json& inspect = json_field(checks, "inspect");
                if (!inspect.is_object()) {
                    release_section_line(state, tr("Inspect", "体检"), tr("missing from report", "报告中缺少该分区"), diag_warn_color(state), "");
                } else {
                    const bool section_ok = json_bool(inspect, "ok", false);
                    char details[128];
                    std::snprintf(details, sizeof details, "%s: %zu | %s: %zu", tr("errors", "错误"), json_array_size(inspect, "errors"), tr("warnings", "警告"),
                                  json_array_size(inspect, "warnings"));
                    release_section_line(state, tr("Inspect", "体检"), section_ok ? tr("OK", "通过") : tr("errors found", "发现错误"),
                                         section_ok ? diag_ok_color(state) : diag_error_color(state), details);
                    draw_release_messages(state, "error", "错误", json_field(inspect, "errors"), true);
                    draw_release_messages(state, "warning", "警告", json_field(inspect, "warnings"), false);
                }
            }
            {
                const json& locale = json_field(checks, "locale");
                if (!locale.is_object()) {
                    release_section_line(state, tr("Locale", "本地化"), tr("missing from report", "报告中缺少该分区"), diag_warn_color(state), "");
                } else if (!json_bool(locale, "applicable", false)) {
                    release_section_line(state, tr("Locale", "本地化"), tr("not applicable (no locales/ directory)", "不适用（无 locales/ 目录）"),
                                         ImGui::GetStyleColorVec4(ImGuiCol_TextDisabled), "");
                } else {
                    const bool section_ok = json_bool(locale, "ok", false);
                    const std::string langs = join_string_array(json_field(locale, "languages"), ", ");
                    char details[256];
                    std::snprintf(details, sizeof details, "%s: %s | %s: %zu | %s: %zu | %s: %zu | %s: %zu", tr("languages", "语言"),
                                  langs.empty() ? tr("(none)", "（无）") : langs.c_str(), tr("missing", "缺失"), json_array_size(locale, "missing"),
                                  tr("empty", "空值"), json_array_size(locale, "empty"), tr("errors", "错误"), json_array_size(locale, "errors"),
                                  tr("warnings", "警告"), json_array_size(locale, "warnings"));
                    release_section_line(state, tr("Locale", "本地化"), section_ok ? tr("OK", "通过") : tr("issues found", "发现问题"),
                                         section_ok ? diag_ok_color(state) : diag_error_color(state), details);
                    draw_release_messages(state, "error", "错误", json_field(locale, "errors"), true);
                    draw_release_messages(state, "warning", "警告", json_field(locale, "warnings"), false);
                    draw_release_string_list(state, "missing", "缺失", json_field(locale, "missing"), diag_warn_color(state));
                    draw_release_string_list(state, "empty", "空值", json_field(locale, "empty"), diag_warn_color(state));
                }
            }
            {
                const json& deps = json_field(checks, "deps");
                if (!deps.is_object()) {
                    release_section_line(state, tr("Dependencies", "依赖"), tr("missing from report", "报告中缺少该分区"), diag_warn_color(state), "");
                } else {
                    const bool section_ok = json_bool(deps, "ok", false);
                    const json& issues = json_field(deps, "issues");
                    const std::string order_text = join_string_array(json_field(deps, "order"), " -> ");
                    char details[128];
                    std::snprintf(details, sizeof details, "%s: %zu | %s: %zu | %s: %zu", tr("issues", "问题"), json_array_size(deps, "issues"),
                                  tr("errors", "错误"), json_array_size(deps, "errors"), tr("warnings", "警告"), json_array_size(deps, "warnings"));
                    release_section_line(state, tr("Dependencies", "依赖"), section_ok ? tr("OK", "通过") : tr("issues found", "发现问题"),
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
            ImGui::PopStyleVar();
            ui::card_end();
            ImGui::Dummy(ImVec2(0.0f, 2.0f));

            // ---- Manual in-game checklist card ------------------------------
            ui::card_begin("release-checklist");
            ui::push_font(ui::bold_font());
            ImGui::TextUnformatted(tr("Manual in-game checklist", "游戏内手动核对清单"));
            ui::pop_font(ui::bold_font());
            {
                const json& checklist = json_field(report, "manual_checklist");
                size_t shown = 0;
                ui::push_font(ui::small_font());
                for (const auto& item : checklist) {
                    if (!item.is_string()) continue;
                    ++shown;
                    ImGui::TextWrapped("[ ] %s", item.get<std::string>().c_str());
                }
                if (!shown) ImGui::TextDisabled("%s", tr("(no checklist items in report)", "（报告中无手动核对项）"));
                ui::pop_font(ui::small_font());
            }
            ui::card_end();
        }
        ImGui::EndChild();
        ImGui::PopStyleVar();
        ImGui::Dummy(ImVec2(0.0f, 1.0f));
        ImGui::Separator();
    }
    // Tighten vertical spacing inside the distribution/CI sections so the
    // signing option rows still fit with all three default-open sections.
    ImGui::PushStyleVar(ImGuiStyleVar_ItemSpacing, ImVec2(style.ItemSpacing.x, 3.0f));
    ImGui::PushStyleVar(ImGuiStyleVar_WindowPadding, ImVec2(0, 0));
    ImGui::PushStyleVar(ImGuiStyleVar_FramePadding, ImVec2(10, 4));
    ImGui::BeginChild("release-dist", ImVec2(0, 0), false);
    draw_release_verify_section(state);
    draw_release_index_section(state);
    draw_release_install_section(state);
    draw_release_ci_section(state);
    ImGui::EndChild();
    ImGui::PopStyleVar(3);
}

void apply_theme(AppState& state) {
    ui::apply_theme(state.light_theme);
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

// --------------------------------------------------------------------------- shell: topbar / sidebar / tabs / log

struct TopbarPill {
    std::string text;
    ImVec4 color;
    bool dot = true;
    std::string tooltip;
};

// Compact modern top bar: brand + status pills + theme toggle on row 1;
// click-to-edit, tail-elided workspace/Relink paths (full path in tooltip),
// folder pickers and primary Reload / secondary Refresh catalog on row 2.
void draw_topbar(AppState& state) {
    ImGui::PushStyleVar(ImGuiStyleVar_WindowPadding, ImVec2(14, 8));
    ImGui::BeginChild("topbar", ImVec2(0, 84), ImGuiChildFlags_Borders);
    const ImVec2 origin = ImGui::GetCursorScreenPos();
    const float width = ImGui::GetContentRegionAvail().x;
    const float content_right = origin.x + width;
    ImDrawList* dl = ImGui::GetWindowDrawList();
    const float row1_h = 30.0f;
    const float gap = 5.0f;
    const float row2_y = origin.y + row1_h + gap;
    const float row2_h = ImGui::GetFrameHeight();

    // ---- Row 1: brand mark + title + subtitle ------------------------------
    {
        const float mark = 28.0f;
        const float my = origin.y + (row1_h - mark) * 0.5f;
        dl->AddRectFilled(ImVec2(origin.x, my), ImVec2(origin.x + mark, my + mark), ImGui::GetColorU32(ui::g_pal.accent), 9.0f);
        ImFont* bf = ui::bold_font();
        const float bfs = ui::font_size(bf);
        const char* mark_text = "RM";
        ImFont* mf = ui::tab_font();
        const float mfs = ui::font_size(mf);
        const float mw = ui::text_width(mark_text, mf);
        dl->AddText(mf, mfs, ImVec2(origin.x + (mark - mw) * 0.5f, my + (mark - mfs) * 0.5f), ImGui::GetColorU32(ui::g_pal.on_accent), mark_text);
        float bx = origin.x + mark + 10.0f;
        const char* title = "RM Workbench";
        dl->AddText(bf, bfs, ImVec2(bx, origin.y + (row1_h - bfs) * 0.5f), ImGui::GetColorU32(ui::g_pal.text), title);
        bx += ui::text_width(title, bf) + 10.0f;
        ImFont* sf = ui::small_font();
        const float sfs = ui::font_size(sf);
        dl->AddText(sf, sfs, ImVec2(bx, origin.y + (row1_h - sfs) * 0.5f), ImGui::GetColorU32(ui::g_pal.muted),
                    g_cjk ? "RM API 模组工作台" : "Runtime Mods authoring workbench");
    }

    // ---- Row 1 right: status pills + theme toggle --------------------------
    std::vector<TopbarPill> pills;
    pills.push_back({status_label(state.status), status_color(state.status), true, "status: " + state.status});
    pills.push_back({tr("Mods: ", "模组 ") + std::to_string(state.mods.size()), ui::g_pal.info, true, "workspace: " + state.workspace});
    if (state.catalog_loaded) {
        pills.push_back({tr("API catalog", "API 目录"), ui::g_pal.ok, true, "catalog loaded from " + state.bridge.relink});
    } else if (!state.bridge.relink.empty()) {
        pills.push_back({tr("API catalog", "API 目录"), ui::g_pal.muted, true, "catalog not loaded yet · relink: " + state.bridge.relink});
    }
    if (state.release_ran) {
        const bool ready = state.release_result.is_object() && state.release_result.value("ok", false);
        pills.push_back({ready ? tr("Release ready", "发布就绪") : tr("Release not ready", "发布未就绪"), ready ? ui::g_pal.ok : ui::g_pal.err, true,
                         ready ? "release: ok=true (report-only review)" : "release: ok=false / review failed"});
    }
    const char* theme_text = tr("Theme", "主题");
    const float theme_w = 26.0f + ui::text_width(theme_text, ui::small_font()) + 12.0f;
    const float theme_h = 24.0f;
    const float theme_x = content_right - theme_w;
    const float theme_y = origin.y + (row1_h - theme_h) * 0.5f;
    float pills_w = 0.0f;
    for (size_t i = 0; i < pills.size(); ++i) {
        pills_w += ui::pill_size(pills[i].text.c_str(), pills[i].dot).x;
        if (i) pills_w += 6.0f;
    }
    float px = theme_x - 10.0f - pills_w;
    const float pill_y = origin.y + (row1_h - (ui::font_size(ui::small_font()) + 6.0f)) * 0.5f;
    ImGui::PushID("topbar-pills");
    for (const TopbarPill& p : pills) {
        const ImVec2 sz = ui::pill_size(p.text.c_str(), p.dot);
        ui::pill_paint(ImVec2(px, pill_y), p.text.c_str(), p.color, p.dot);
        ImGui::SetCursorScreenPos(ImVec2(px, pill_y));
        ImGui::InvisibleButton("##pill", sz);
        if (ImGui::IsItemHovered() && !p.tooltip.empty()) ImGui::SetTooltip("%s", p.tooltip.c_str());
        px += sz.x + 6.0f;
    }
    ImGui::PopID();
    {
        ImGui::SetCursorScreenPos(ImVec2(theme_x, theme_y));
        ImGui::InvisibleButton("##theme-toggle", ImVec2(theme_w, theme_h));
        const bool hovered = ImGui::IsItemHovered();
        const bool clicked = ImGui::IsItemClicked();
        dl->AddRectFilled(ImVec2(theme_x, theme_y), ImVec2(theme_x + theme_w, theme_y + theme_h),
                          ImGui::GetColorU32(hovered ? ui::g_pal.raised_hover : ui::g_pal.raised), 7.0f);
        dl->AddRect(ImVec2(theme_x, theme_y), ImVec2(theme_x + theme_w, theme_y + theme_h), ImGui::GetColorU32(ui::g_pal.border_strong), 7.0f);
        const ImVec2 c(theme_x + 16.0f, theme_y + theme_h * 0.5f);
        dl->AddCircle(c, 5.0f, ImGui::GetColorU32(ui::g_pal.accent), 18, 1.5f);
        dl->AddCircleFilled(c, 2.2f, ImGui::GetColorU32(ui::g_pal.accent));
        ImFont* sf = ui::small_font();
        const float sfs = ui::font_size(sf);
        dl->AddText(sf, sfs, ImVec2(theme_x + 28.0f, theme_y + (theme_h - sfs) * 0.5f), ImGui::GetColorU32(ui::g_pal.text), theme_text);
        if (hovered) {
            ImGui::SetTooltip("%s", state.light_theme ? tr("Switch to dark theme (Ctrl+T)", "切换到深色主题（Ctrl+T）")
                                                      : tr("Switch to light theme (Ctrl+T)", "切换到浅色主题（Ctrl+T）"));
        }
        if (clicked) {
            state.light_theme = !state.light_theme;
            state.theme_pending = true;
        }
    }

    // ---- Row 2: workspace / Relink path fields + actions -------------------
    auto draw_label = [&](float x, const char* text) {
        ImFont* sf = ui::small_font();
        const float fs = ui::font_size(sf);
        dl->AddText(sf, fs, ImVec2(x, row2_y + (row2_h - fs) * 0.5f), ImGui::GetColorU32(ui::g_pal.muted), text);
    };
    auto path_field = [&](const char* id, int target, std::string& value, float fx, float fy, float fw, const char* tip) {
        const ImVec2 fpos(fx, fy);
        if (state.path_edit == target) {
            ImGui::SetCursorScreenPos(fpos);
            ImGui::SetNextItemWidth(fw);
            if (state.path_focus) {
                ImGui::SetKeyboardFocusHere();
                state.path_focus = false;
            }
            const bool enter = ImGui::InputText(id, &value, ImGuiInputTextFlags_EnterReturnsTrue);
            if (enter || ImGui::IsItemDeactivated()) state.path_edit = 0;
            return;
        }
        dl->AddRectFilled(fpos, ImVec2(fpos.x + fw, fpos.y + row2_h), ImGui::GetColorU32(ui::g_pal.input_bg), 6.0f);
        dl->AddRect(fpos, ImVec2(fpos.x + fw, fpos.y + row2_h), ImGui::GetColorU32(ui::g_pal.border), 6.0f);
        ImFont* mf = ui::mono_font();
        const float mfs = ui::font_size(mf);
        const std::string shown = value.empty() ? std::string(tr("(not set)", "（未设置）")) : ui::elide_head(value, fw - 24.0f, mf);
        dl->AddText(mf, mfs, ImVec2(fpos.x + 10.0f, fpos.y + (row2_h - mfs) * 0.5f),
                    ImGui::GetColorU32(value.empty() ? ui::g_pal.muted : ui::g_pal.text), shown.c_str());
        // subtle pencil affordance at the right edge
        {
            const float ex = fpos.x + fw - 15.0f;
            const float ey = fpos.y + row2_h * 0.5f;
            const ImU32 pc = ImGui::GetColorU32(ui::g_pal.muted);
            dl->AddLine(ImVec2(ex - 3.0f, ey + 3.0f), ImVec2(ex + 3.0f, ey - 3.0f), pc, 1.4f);
            dl->AddLine(ImVec2(ex - 3.0f, ey + 3.0f), ImVec2(ex - 4.5f, ey + 4.5f), pc, 1.4f);
        }
        ImGui::SetCursorScreenPos(fpos);
        ImGui::InvisibleButton(id, ImVec2(fw, row2_h));
        if (ImGui::IsItemHovered()) {
            ImGui::SetMouseCursor(ImGuiMouseCursor_Hand);
            ImGui::SetTooltip("%s\n%s", value.empty() ? tr("(not set)", "（未设置）") : value.c_str(), tip);
        }
        if (ImGui::IsItemClicked()) {
            state.path_edit = target;
            state.path_focus = true;
        }
    };
    auto browse_button = [&](const char* id, float bx, DialogTarget target, const char* tip) {
        ImGui::SetCursorScreenPos(ImVec2(bx, row2_y));
        ImGui::PushStyleVar(ImGuiStyleVar_FramePadding, ImVec2(0, 5));
        const bool clicked = ImGui::Button(id, ImVec2(30.0f, row2_h));
        ImGui::PopStyleVar();
        if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", tip);
        if (clicked) {
            state.path_edit = 0;
            pick_folder(state, target);
        }
    };
    const char* ws_label = tr("Workspace", "工作区");
    const char* relink_label = tr("Relink", "Relink");
    const float ws_label_w = ui::text_width(ws_label, ui::small_font());
    const float relink_label_w = ui::text_width(relink_label, ui::small_font());
    const char* reload_label = tr("Reload", "重新加载");
    const char* catalog_label = tr("Refresh catalog", "刷新目录");
    const float reload_w = ui::button_width(reload_label);
    const float catalog_w = ui::button_width(catalog_label);
    const float actions_w = reload_w + 8.0f + catalog_w;
    const float field_gap = 14.0f;
    const float label_gap = 7.0f;
    const float browse_w = 30.0f;
    const float fields_right = content_right - actions_w - 14.0f;
    float relink_w = std::min(330.0f, std::max(170.0f, (fields_right - origin.x) * 0.30f));
    float ws_w = fields_right - origin.x - (ws_label_w + label_gap + browse_w + field_gap) - (relink_label_w + label_gap + relink_w + browse_w);
    if (ws_w < 150.0f) {
        relink_w = std::max(140.0f, relink_w - (150.0f - ws_w));
        ws_w = fields_right - origin.x - (ws_label_w + label_gap + browse_w + field_gap) - (relink_label_w + label_gap + relink_w + browse_w);
    }
    ws_w = std::max(100.0f, ws_w);
    float x = origin.x;
    draw_label(x, ws_label);
    x += ws_label_w + label_gap;
    path_field("##workspace-path-edit", 1, state.workspace, x, row2_y, ws_w,
               tr("Click to edit; Enter/Esc finishes. Use … to pick a folder.", "点击编辑，回车/Esc 结束；右侧 … 选择目录。"));
    x += ws_w + 4.0f;
    browse_button("…##pick-workspace", x, DialogTarget::Workspace, tr("Choose workspace folder", "选择工作区目录"));
    x += browse_w + field_gap;
    draw_label(x, relink_label);
    x += relink_label_w + label_gap;
    path_field("##relink-path-edit", 2, state.bridge.relink, x, row2_y, relink_w,
               tr("Click to edit; Enter/Esc finishes. Use … to pick a folder.", "点击编辑，回车/Esc 结束；右侧 … 选择目录。"));
    x += relink_w + 4.0f;
    browse_button("…##pick-relink", x, DialogTarget::Relink, tr("Choose MHGUXX-Relink folder", "选择 MHGUXX-Relink 目录"));
    // Actions, right aligned.
    float ax = content_right - actions_w;
    ImGui::SetCursorScreenPos(ImVec2(ax, row2_y));
    if (ui::primary_button(reload_label, ImVec2(reload_w, row2_h))) {
        scan_mods(state);
        if (!state.bridge.relink.empty()) run_catalog(state, true);
    }
    if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", tr("Rescan the workspace and reload the catalog (F5)", "重新扫描工作区并刷新目录（F5）"));
    ax += reload_w + 8.0f;
    ImGui::SetCursorScreenPos(ImVec2(ax, row2_y));
    if (ui::secondary_button(catalog_label, ImVec2(catalog_w, row2_h))) {
        if (ensure_catalog(state)) append_log(state, "[catalog] refreshed");
    }
    if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", tr("Load/refresh the RM API catalog from the Relink checkout (`rmtool catalog --json`)", "从 Relink 检出加载/刷新 RM API 目录（`rmtool catalog --json`）"));
    ImGui::EndChild();
    ImGui::PopStyleVar();
}

// Two-line mod rows (id + name/kind) with kind dot + kind badge, hover/selected
// styling, search filter and a sticky header.  Selection still uses the
// original mod index, so --select and every existing action are unchanged.
void draw_mods_sidebar(AppState& state, float height) {
    ImGuiStyle& style = ImGui::GetStyle();
    ImGui::BeginChild("mods", ImVec2(300, height), ImGuiChildFlags_Borders);
    const ImVec2 origin = ImGui::GetCursorScreenPos();
    const float width = ImGui::GetContentRegionAvail().x;
    const std::string filter = lower(state.mod_filter);
    std::vector<int> matches;
    matches.reserve(state.mods.size());
    for (int i = 0; i < static_cast<int>(state.mods.size()); ++i) {
        if (filter.empty()) {
            matches.push_back(i);
            continue;
        }
        const ModRowInfo info = mod_row_info(state.mods[i]);
        const std::string hay = lower(info.id + " " + info.kind + " " + info.name + " " + state.mods[i]);
        if (hay.find(filter) != std::string::npos) matches.push_back(i);
    }
    ImDrawList* dl = ImGui::GetWindowDrawList();
    // Sticky header: title + count pill (+ "matches / total" while filtering).
    const char* mods_title = tr("Mods", "模组");
    ImFont* bf = ui::bold_font();
    const float bfs = ui::font_size(bf);
    dl->AddText(bf, bfs, ImVec2(origin.x, origin.y + 1.0f), ImGui::GetColorU32(ui::g_pal.text), mods_title);
    float hx = origin.x + ui::text_width(mods_title, bf) + 8.0f;
    {
        const std::string count = std::to_string(state.mods.size());
        const ImVec2 cs = ui::pill_size(count.c_str(), false);
        ui::pill_paint(ImVec2(hx, origin.y + (bfs - cs.y) * 0.5f), count.c_str(), ui::g_pal.accent, false);
    }
    if (!filter.empty()) {
        const std::string match_text = std::to_string(matches.size()) + " / " + std::to_string(state.mods.size());
        ImFont* sf = ui::small_font();
        const float sw = ui::text_width(match_text.c_str(), sf);
        dl->AddText(sf, ui::font_size(sf), ImVec2(origin.x + width - sw, origin.y + (bfs - ui::font_size(sf)) * 0.5f), ImGui::GetColorU32(ui::g_pal.muted), match_text.c_str());
    }
    ImGui::Dummy(ImVec2(width, bfs + 2.0f));

    // Search box with magnifier icon + clear button.
    {
        const ImVec2 spos = ImGui::GetCursorScreenPos();
        const float clear_w = 30.0f;
        const float field_w = std::max(90.0f, width - clear_w - 6.0f);
        ImGui::PushStyleVar(ImGuiStyleVar_FramePadding, ImVec2(32, 6));
        ImGui::SetNextItemWidth(field_w);
        ImGui::InputTextWithHint("##mod-filter", tr("Search ID / name / kind…", "搜索 ID / 名称 / 类型…"), &state.mod_filter);
        ImGui::PopStyleVar();
        const ImVec2 rmin = ImGui::GetItemRectMin();
        const ImVec2 rmax = ImGui::GetItemRectMax();
        {
            const ImVec2 c(rmin.x + 14.0f, (rmin.y + rmax.y) * 0.5f - 1.0f);
            const ImU32 mc = ImGui::GetColorU32(ui::g_pal.muted);
            dl->AddCircle(c, 4.2f, mc, 12, 1.5f);
            dl->AddLine(ImVec2(c.x + 3.0f, c.y + 3.0f), ImVec2(c.x + 6.5f, c.y + 6.5f), mc, 1.5f);
        }
        ImGui::SetCursorScreenPos(ImVec2(spos.x + field_w + 6.0f, spos.y));
        const float bh = rmax.y - rmin.y;
        ImGui::PushStyleColor(ImGuiCol_Button, ImVec4(0, 0, 0, 0));
        ImGui::PushStyleColor(ImGuiCol_ButtonHovered, ui::g_pal.raised_hover);
        ImGui::PushStyleColor(ImGuiCol_ButtonActive, ui::g_pal.raised_active);
        ImGui::PushStyleColor(ImGuiCol_Border, ImVec4(0, 0, 0, 0));
        ImGui::PushStyleColor(ImGuiCol_Text, filter.empty() ? ui::g_pal.border_strong : ui::g_pal.muted);
        ImGui::BeginDisabled(filter.empty());
        const bool clear = ImGui::Button("×##clear-mod-filter", ImVec2(clear_w, bh));
        ImGui::EndDisabled();
        ImGui::PopStyleColor(5);
        if (ImGui::IsItemHovered(ImGuiHoveredFlags_AllowWhenDisabled)) ImGui::SetTooltip("%s", tr("Clear the search filter", "清空搜索筛选"));
        if (clear) state.mod_filter.clear();
        ImGui::SetCursorScreenPos(ImVec2(spos.x, rmax.y + style.ItemSpacing.y));
    }

    if (state.sidebar_last_filter != state.mod_filter || state.sidebar_last_selected != state.selected) {
        state.scroll_mods = true;
        state.sidebar_last_filter = state.mod_filter;
        state.sidebar_last_selected = state.selected;
    }
    ImGui::PushStyleVar(ImGuiStyleVar_WindowPadding, ImVec2(5, 2));
    ImGui::PushStyleVar(ImGuiStyleVar_ItemSpacing, ImVec2(8, 3));
    ImGui::BeginChild("mods-list", ImVec2(0, 0), ImGuiChildFlags_None);
    ImGui::PopStyleVar();
    ImGui::PopStyleVar();
    if (state.mods.empty()) {
        ui::empty_state(tr("No mods found", "未找到模组"),
                        tr("Set the Workspace path above to a runtime_mods folder, a mod directory or an examples directory, then press Reload.",
                           "请在上方「工作区」填写 runtime_mods、单个模组目录或 examples 目录，然后点击「重新加载」。"));
    } else if (matches.empty()) {
        ui::empty_state(tr("No matching mods", "没有匹配的模组"), tr("Try a different search term, or clear the filter with ×.", "请调整搜索关键词，或点击 × 清空筛选。"));
    }
    const float row_h = 46.0f;
    for (const int m : matches) {
        const ModRowInfo info = mod_row_info(state.mods[m]);
        ImGui::PushID(m);
        const ImVec2 p = ImGui::GetCursorScreenPos();
        const float w = std::max(80.0f, ImGui::GetContentRegionAvail().x - 1.0f);
        ImGui::InvisibleButton("##mod-row", ImVec2(w, row_h));
        const bool hovered = ImGui::IsItemHovered();
        const bool clicked = ImGui::IsItemClicked();
        if (clicked) {
            state.selected = m;
            load_manifest(state);
            state.scroll_mods = true;
        }
        const bool selected = state.selected == m;
        if (selected) {
            dl->AddRectFilled(p, ImVec2(p.x + w, p.y + row_h), ImGui::GetColorU32(ui::g_pal.row_selected), 8.0f);
            dl->AddRect(p, ImVec2(p.x + w, p.y + row_h), ImGui::GetColorU32(ui::alpha(ui::g_pal.accent, 0.45f)), 8.0f);
            dl->AddRectFilled(ImVec2(p.x + 1.0f, p.y + 9.0f), ImVec2(p.x + 4.0f, p.y + row_h - 9.0f), ImGui::GetColorU32(ui::g_pal.accent), 1.5f);
        } else if (hovered) {
            dl->AddRectFilled(p, ImVec2(p.x + w, p.y + row_h), ImGui::GetColorU32(ui::g_pal.row_hover), 8.0f);
        }
        const ImVec4 kc = ui::kind_color(info.kind);
        const ImVec4 title_col = selected ? ui::g_pal.text : ui::alpha(ui::g_pal.text, 0.92f);
        dl->AddCircleFilled(ImVec2(p.x + 16.0f, p.y + 15.0f), 3.2f, ImGui::GetColorU32(kc));
        const std::string kind = info.kind.empty() ? std::string("mod") : info.kind;
        const ImVec2 ksz = ui::mini_badge_size(kind.c_str());
        const float tag_x = p.x + w - 8.0f - ksz.x;
        ui::mini_badge_paint(ImVec2(tag_x, p.y + 7.0f), kind.c_str(), selected ? ui::g_pal.accent : kc, selected && ui::g_dark);
        const float title_max = std::max(40.0f, tag_x - 8.0f - (p.x + 28.0f));
        const std::string title = ui::elide_tail(info.id, title_max, ui::body_font());
        dl->AddText(ui::body_font(), ui::font_size(ui::body_font()), ImVec2(p.x + 28.0f, p.y + 6.0f), ImGui::GetColorU32(title_col), title.c_str());
        const std::string meta_src = (!info.name.empty() && info.name != info.id) ? info.name : fs::u8path(state.mods[m]).filename().u8string();
        ImFont* sf = ui::small_font();
        const float sfs = ui::font_size(sf);
        const std::string meta = ui::elide_tail(meta_src, std::max(30.0f, w - 38.0f), sf);
        dl->AddText(sf, sfs, ImVec2(p.x + 28.0f, p.y + 27.0f),
                    ImGui::GetColorU32(selected ? ui::alpha(ui::g_pal.text, 0.82f) : ui::g_pal.muted), meta.c_str());
        if (hovered) {
            std::string tip = state.mods[m];
            tip += "\n" + info.id;
            if (!info.kind.empty()) tip += " [" + info.kind + "]";
            if (!info.name.empty() && info.name != info.id) tip += " - " + info.name;
            ImGui::SetTooltip("%s", tip.c_str());
        }
        if (selected && state.scroll_mods) {
            if (!ImGui::IsRectVisible(p, ImVec2(p.x + w, p.y + row_h))) ImGui::SetScrollHereY(0.45f);
            state.scroll_mods = false;
        }
        ImGui::PopID();
    }
    ImGui::EndChild();
    ImGui::EndChild();
}

// Collapsible log card: chevron toggle, title + line-count badge, context
// caption (tooltip shows full rmtool/relink paths), danger-tinted Clear, and a
// monospace recessed log box; empty state when nothing was logged yet.
void draw_log_panel(AppState& state, float height) {
    ImGui::PushStyleVar(ImGuiStyleVar_WindowPadding, ImVec2(12, 7));
    ImGui::BeginChild("log", ImVec2(0, height), ImGuiChildFlags_Borders);
    const ImVec2 origin = ImGui::GetCursorScreenPos();
    const float width = ImGui::GetContentRegionAvail().x;
    const float content_right = origin.x + width;
    ImDrawList* dl = ImGui::GetWindowDrawList();
    const float row_h = ImGui::GetFrameHeight();
    // Toggle chevron.
    {
        ImGui::SetCursorScreenPos(ImVec2(origin.x, origin.y));
        ImGui::InvisibleButton("##log-toggle", ImVec2(24.0f, row_h));
        const bool hovered = ImGui::IsItemHovered();
        if (hovered) dl->AddRectFilled(origin, ImVec2(origin.x + 24.0f, origin.y + row_h), ImGui::GetColorU32(ui::g_pal.raised_hover), 6.0f);
        const ImVec2 c(origin.x + 12.0f, origin.y + row_h * 0.5f);
        const ImU32 acc = ImGui::GetColorU32(hovered ? ui::g_pal.text : ui::g_pal.muted);
        if (state.log_collapsed) {
            dl->AddTriangleFilled(ImVec2(c.x - 2.5f, c.y - 4.5f), ImVec2(c.x + 3.5f, c.y), ImVec2(c.x - 2.5f, c.y + 4.5f), acc);
        } else {
            dl->AddTriangleFilled(ImVec2(c.x - 4.5f, c.y - 2.5f), ImVec2(c.x + 4.5f, c.y - 2.5f), ImVec2(c.x, c.y + 3.5f), acc);
        }
        if (ImGui::IsItemClicked()) state.log_collapsed = !state.log_collapsed;
        if (hovered) ImGui::SetTooltip("%s", state.log_collapsed ? tr("Expand log (Ctrl+L not bound)", "展开日志") : tr("Collapse log", "折叠日志"));
    }
    // Title + line count badge.
    const char* log_title = tr("Log", "日志");
    float after_badge_x = origin.x + 30.0f;
    {
        ImFont* bf = ui::bold_font();
        const float bfs = ui::font_size(bf);
        const float tx = origin.x + 30.0f;
        dl->AddText(bf, bfs, ImVec2(tx, origin.y + (row_h - bfs) * 0.5f), ImGui::GetColorU32(ui::g_pal.text), log_title);
        const float lx = tx + ui::text_width(log_title, bf) + 8.0f;
        int lines = state.log.empty() ? 0 : 1;
        for (char c : state.log) if (c == '\n') ++lines;
        const std::string count = std::to_string(lines) + (lines == 1 ? tr(" line", " 行") : tr(" lines", " 行"));
        const ImVec2 bsz = ui::mini_badge_size(count.c_str());
        ui::mini_badge_paint(ImVec2(lx, origin.y + (row_h - bsz.y) * 0.5f), count.c_str(), ui::g_pal.info, false);
        after_badge_x = lx + bsz.x;
    }
    // Clear (danger style; destructive-looking but only clears the log view).
    const char* clear_label = tr("Clear", "清空");
    const float clear_w = ui::button_width(clear_label);
    const float clear_x = content_right - clear_w;
    ImGui::SetCursorScreenPos(ImVec2(clear_x, origin.y));
    ImGui::BeginDisabled(state.log.empty());
    if (ui::danger_button(clear_label, ImVec2(clear_w, row_h))) state.log.clear();
    ImGui::EndDisabled();
    if (ImGui::IsItemHovered(ImGuiHoveredFlags_AllowWhenDisabled)) {
        ImGui::SetTooltip("%s", state.log.empty() ? tr("Nothing to clear", "没有可清空的日志")
                                                  : tr("Clear the log area (command results shown in the tabs are kept)", "清空日志区（各页已显示的命令结果不受影响）"));
    }
    // Context caption: rmtool + relink paths (elided; tooltip shows the full strings).
    {
        const std::string ctx = "rmtool: " + state.bridge.rmtool_root + "  ·  relink: " + state.bridge.relink;
        const float ctx_x = after_badge_x + 14.0f;
        const float max_w = clear_x - 12.0f - ctx_x;
        if (max_w > 80.0f) {
            ImFont* mf = ui::mono_font();
            const float fs = ui::font_size(mf);
            const std::string shown = ui::elide_tail(ctx, max_w, mf);
            dl->AddText(mf, fs, ImVec2(ctx_x, origin.y + (row_h - fs) * 0.5f), ImGui::GetColorU32(ui::g_pal.muted), shown.c_str());
            ImGui::SetCursorScreenPos(ImVec2(ctx_x, origin.y + (row_h - fs) * 0.5f));
            ImGui::InvisibleButton("##log-context", ImVec2(max_w, fs + 6.0f));
            if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", ctx.c_str());
        }
    }
    if (!state.log_collapsed) {
        const float box_h = std::max(30.0f, height - 14.0f - row_h - 5.0f);
        ImGui::SetCursorScreenPos(ImVec2(origin.x, origin.y + row_h + 5.0f));
        if (state.log.empty()) {
            ui::box_begin("log-scroll", box_h, true);
            ImGui::TextDisabled("%s", tr("No log output yet — actions and command results appear here.", "暂无日志输出 — 命令与操作结果会显示在这里。"));
            ui::box_end();
        } else {
            ui::box_begin("log-scroll", box_h, true);
            ImGui::TextUnformatted(state.log.c_str());
            if (state.scroll_log) {
                ImGui::SetScrollHereY(1.0f);
                state.scroll_log = false;
            }
            ui::box_end();
        }
    }
    ImGui::EndChild();
    ImGui::PopStyleVar();
}

// --------------------------------------------------------------------------- custom 14-tab strip

struct TabBadge {
    bool show = false;
    std::string text;
    ImVec4 color;
};

void compute_tab_badges(const AppState& state, TabBadge out[kTabCount]) {
    // Check: total errors/warnings across per-target results -> count, else OK.
    if (state.check_ran && state.check_result.is_object()) {
        size_t errors = 0;
        size_t warnings = 0;
        if (state.check_result.contains("results") && state.check_result["results"].is_array()) {
            for (const auto& entry : state.check_result["results"]) {
                if (!entry.is_object()) continue;
                errors += json_array_size(entry, "errors");
                warnings += json_array_size(entry, "warnings");
            }
        }
        out[TabCheck].show = true;
        out[TabCheck].color = errors ? ui::g_pal.err : (warnings ? ui::g_pal.warn : ui::g_pal.ok);
        out[TabCheck].text = (errors + warnings) ? std::to_string(errors + warnings) : "OK";
    }
    // Load plan: workspace problem count, else OK.  When only the graph view ran
    // (e.g. --graph), reflect its issue counts; the table snapshot wins when both exist.
    if (state.deps.loaded()) {
        const size_t problems = state.deps.problem_count();
        out[TabLoadPlan].show = true;
        out[TabLoadPlan].color = problems ? ui::g_pal.warn : ui::g_pal.ok;
        out[TabLoadPlan].text = problems ? std::to_string(problems) : "OK";
    } else if (state.graph.attempted && state.graph.model.valid) {
        const size_t issues = static_cast<size_t>(state.graph.model.error_count + state.graph.model.warning_count);
        out[TabLoadPlan].show = true;
        out[TabLoadPlan].color = state.graph.model.error_count ? ui::g_pal.err : (issues ? ui::g_pal.warn : ui::g_pal.ok);
        out[TabLoadPlan].text = issues ? std::to_string(issues) : "OK";
    }
    // Ports: loaded registry module count.
    if (state.ports_loaded && state.ports_result.is_object() && state.ports_result.contains("modules") && state.ports_result["modules"].is_array()) {
        out[TabPorts].show = true;
        out[TabPorts].color = ui::g_pal.info;
        out[TabPorts].text = std::to_string(state.ports_result["modules"].size());
    }
    // Diagnostics: count of failing sections (explain / locale / deps) plus the
    // workspace overview when its batch run found failures/findings.
    if (state.explain_ran || state.locale_ran || state.deps_ran || state.overview.ran) {
        const bool explain_bad = state.explain_ran && (!state.explain_result.is_object() || !state.explain_result.value("ok", false));
        const bool locale_bad = state.locale_ran && (!state.locale_report.is_object() || !state.locale_report.value("ok", false));
        const bool deps_bad = state.deps_ran && (!state.deps_result.is_object() || !state.deps_result.value("ok", false));
        const OverviewState& ov = state.overview;
        const bool overview_err = ov.ran && (ov.partial || ov.check_mod_errors > 0 || ov.deps_errors > 0 || ov.audit_high > 0);
        const bool overview_bad = overview_err || (ov.ran && (ov.deps_issues > 0 || ov.deps_soft_conflicts > 0 || ov.check_mod_warnings > 0));
        const int bad = static_cast<int>(explain_bad) + static_cast<int>(locale_bad) + static_cast<int>(deps_bad) +
                        static_cast<int>(overview_bad);
        out[TabDiagnostics].show = true;
        out[TabDiagnostics].color = (explain_bad || overview_err) ? ui::g_pal.err : (bad ? ui::g_pal.warn : ui::g_pal.ok);
        out[TabDiagnostics].text = bad ? std::to_string(bad) : "OK";
    }
    // Release: readiness; failing report shows error+warning count (or "!").
    if (state.release_ran) {
        const bool report = state.release_result.is_object();
        const bool ok = report && state.release_result.value("ok", false);
        out[TabRelease].show = true;
        if (ok) {
            out[TabRelease].color = ui::g_pal.ok;
            out[TabRelease].text = "OK";
        } else {
            const size_t errors = report ? json_array_size(state.release_result, "errors") : 0;
            const size_t warnings = report ? json_array_size(state.release_result, "warnings") : 0;
            out[TabRelease].color = errors ? ui::g_pal.err : (warnings ? ui::g_pal.warn : ui::g_pal.err);
            out[TabRelease].text = (errors + warnings) ? std::to_string(errors + warnings) : "!";
        }
    }
    // Coexist: warnings count (both-present/legacy/launcher/scoped hints);
    // "OK" when clean, "!" when the scan failed or the report is unusable.
    if (state.coexist_ran) {
        out[TabCoexist].show = true;
        if (!state.coexist_result.is_object() || !state.coexist_result.value("ok", false)) {
            out[TabCoexist].color = ui::g_pal.err;
            out[TabCoexist].text = "!";
        } else {
            const size_t warnings = json_array_size(state.coexist_result, "warnings");
            out[TabCoexist].color = warnings ? ui::g_pal.warn : ui::g_pal.ok;
            out[TabCoexist].text = warnings ? std::to_string(warnings) : "OK";
        }
    }
}

// Custom pill tab strip: 15 tabs in visual order (== TabId == `--tab N`), with
// badges, hover/selected styling and automatic wrapping on narrow windows.
// Returns the clicked tab index, or -1.  Layout advances below the bar.
int draw_tab_strip(AppState& state) {
    const char* labels[kTabCount] = {
        tr("Manifest", "清单"), tr("Check", "检查"), tr("Load plan", "加载计划"), tr("Audit", "审计"),
        tr("Inspect", "体检"), tr("Files", "源码"), tr("Locales", "本地化"), tr("Builder", "构建"),
        tr("Pack", "打包"), tr("API Catalog", "API 目录"), tr("Ports", "移植工具"), tr("Run", "运行"),
        tr("Diagnostics", "诊断"), tr("Release", "发布"), tr("Coexist", "共存")};
    TabBadge badges[kTabCount];
    compute_tab_badges(state, badges);
    ImDrawList* dl = ImGui::GetWindowDrawList();
    const ImVec2 start = ImGui::GetCursorScreenPos();
    const float avail = ImGui::GetContentRegionAvail().x;
    const float pad_x = 8.0f;
    const float pad_y = 5.0f;
    const float gap = 4.0f;
    const float bar_pad = 4.0f;
    const float badge_gap = 5.0f;
    const float row_h = ui::font_size(ui::tab_font()) + pad_y * 2.0f;
    struct Item {
        float x;
        float y;
        float w;
    };
    Item items[kTabCount];
    float x = bar_pad;
    float y = bar_pad;
    for (int i = 0; i < kTabCount; ++i) {
        const float label_w = ui::tab_width(labels[i]);
        const float badge_w = badges[i].show ? badge_gap + ui::mini_badge_size(badges[i].text.c_str()).x : 0.0f;
        const float w = pad_x * 2.0f + label_w + badge_w;
        if (x > bar_pad && x + w > avail - bar_pad) {
            x = bar_pad;
            y += row_h + gap;
        }
        items[i] = {start.x + x, start.y + y, w};
        x += w + gap;
        // Breathing room between logical groups: authoring | build/pack |
        // catalogs/ports/run | diagnostics/release/coexist.
        if (i == 5 || i == 8 || i == 11) x += 7.0f;
    }
    const float total_h = y + row_h + bar_pad;
    dl->AddRectFilled(start, ImVec2(start.x + avail, start.y + total_h), ImGui::GetColorU32(ui::g_pal.bg), 10.0f);
    dl->AddRect(start, ImVec2(start.x + avail, start.y + total_h), ImGui::GetColorU32(ui::g_pal.border), 10.0f);
    int clicked = -1;
    ImGui::PushID("detail-tab-strip");
    for (int i = 0; i < kTabCount; ++i) {
        const bool active = state.active_tab == i;
        ImGui::SetCursorScreenPos(ImVec2(items[i].x, items[i].y));
        ImGui::InvisibleButton("##tab", ImVec2(items[i].w, row_h));
        const bool hovered = ImGui::IsItemHovered();
        if (ImGui::IsItemClicked()) clicked = i;
        if (active) {
            dl->AddRectFilled(ImVec2(items[i].x, items[i].y), ImVec2(items[i].x + items[i].w, items[i].y + row_h),
                              ImGui::GetColorU32(ui::g_pal.accent), 8.0f);
        } else if (hovered) {
            dl->AddRectFilled(ImVec2(items[i].x, items[i].y), ImVec2(items[i].x + items[i].w, items[i].y + row_h),
                              ImGui::GetColorU32(ui::g_pal.raised_hover), 8.0f);
        }
        ImFont* tf = ui::tab_font();
        const float fs = ui::font_size(tf);
        const float tx = items[i].x + pad_x;
        const float ty = items[i].y + (row_h - fs) * 0.5f;
        dl->AddText(tf, fs, ImVec2(tx, ty), ImGui::GetColorU32(active ? ui::g_pal.on_accent : (hovered ? ui::g_pal.text : ui::g_pal.muted)), labels[i]);
        if (badges[i].show) {
            const ImVec2 bsz = ui::mini_badge_size(badges[i].text.c_str());
            ui::mini_badge_paint(ImVec2(tx + ui::tab_width(labels[i]) + badge_gap, items[i].y + (row_h - bsz.y) * 0.5f), badges[i].text.c_str(),
                                 badges[i].color, active);
        }
    }
    ImGui::PopID();
    ImGui::SetCursorScreenPos(start);
    ImGui::Dummy(ImVec2(avail, total_h));
    return clicked;
}

// Tab body dispatch (identical order and behavior to the old BeginTabItem
// blocks; state.active_tab is now driven by the custom strip / --tab).
void draw_detail_content(AppState& state) {
    switch (state.active_tab) {
        case TabManifest:
            draw_manifest_tab(state);
            break;
        case TabCheck:
            draw_check_tab(state);
            break;
        case TabLoadPlan:
            state.open_deps = false;
            draw_load_plan_tab(state);
            if (!state.deps.log.empty()) {
                append_log(state, state.deps.log);
                state.deps.log.clear();
            }
            break;
        case TabAudit:
            draw_audit_tab(state);
            break;
        case TabInspect:
            draw_inspect_tab(state);
            break;
        case TabFiles:
            draw_files_tab(state);
            break;
        case TabLocales:
            state.open_locale = false;
            if (state.selected < 0) {
                ui::empty_state(tr("Select a mod first", "请先选择模组"), tr("Pick a mod in the left panel to inspect and fill its locale files.", "请先在左侧选择一个模组，再检查与补齐语言文件。"));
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
            break;
        case TabBuilder:
            draw_creation_pages(state);
            break;
        case TabPack:
            draw_pack_tab(state);
            break;
        case TabApiCatalog:
            draw_catalog_items(state);
            break;
        case TabPorts:
            draw_ports_tab(state);
            break;
        case TabRun:
            draw_run_tab(state);
            break;
        case TabDiagnostics:
            draw_diagnostics_tab(state);
            break;
        case TabRelease:
            draw_release_tab(state);
            break;
        case TabCoexist:
            draw_coexist_tab(state);
            break;
        default:
            state.active_tab = TabManifest;
            draw_manifest_tab(state);
            break;
    }
}

// --------------------------------------------------------------------------- root shell

void draw_ui(AppState& state) {
    ImGuiIO& io = ImGui::GetIO();
    if (state.pending_tab >= 0 && state.pending_tab < kTabCount) {
        state.active_tab = state.pending_tab;
        state.pending_tab = -1;
    }
    if (state.active_tab < 0 || state.active_tab >= kTabCount) state.active_tab = TabManifest;
    // Focus flags for the source/manifest editors only stay valid while their
    // tab is open; clearing them avoids a stale "text input active" gate after
    // switching tabs (they are refreshed every frame by the tab bodies).
    if (state.active_tab != TabFiles) {
        state.files_path_active = false;
        state.file_edit_active = false;
        state.file_controls_active = false;
    }
    if (state.active_tab != TabManifest) {
        state.manifest_active = false;
        state.manifest_controls_active = false;
    }

    if (state.path_edit == 0) {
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
            state.theme_pending = true;
        }
        // Source / manifest editor undo/redo. InputTextMultiline is created with
        // ImGuiInputTextFlags_NoUndoRedo (see draw_files_tab/draw_manifest_tab),
        // so ImGui's own undo never runs and each chord is handled exactly once
        // here, before the widget draws. When the editor is focused its live
        // in-widget text state is reloaded from the restored snapshot (otherwise
        // the active InputText would overwrite the buffer again). Ctrl+Z in the
        // external-editor path field / find query / jump line inputs are NOT
        // intercepted: they keep ImGui's own single-line undo. Ctrl+S above is
        // unaffected and still saves.
        if (io.KeyCtrl && !io.KeyAlt) {
            const bool undo_pressed = !io.KeyShift && ImGui::IsKeyPressed(ImGuiKey_Z, true);
            const bool redo_pressed = ImGui::IsKeyPressed(ImGuiKey_Y, true) || (io.KeyShift && ImGui::IsKeyPressed(ImGuiKey_Z, true));
            if (undo_pressed || redo_pressed) {
                if (state.active_tab == TabFiles && state.selected >= 0 && state.file_editable && !state.files_path_active &&
                    !state.file_controls_active) {
                    const bool changed = undo_pressed ? file_undo_state(state) : file_redo_state(state);
                    if (changed) {
                        reload_active_file_input(state);
                        state.status = std::string(undo_pressed ? "undo " : "redo ") + state.selected_file;
                    }
                } else if (state.active_tab == TabManifest && state.selected >= 0 && !state.manifest_controls_active) {
                    const bool changed = undo_pressed ? manifest_undo_state(state) : manifest_redo_state(state);
                    if (changed) {
                        reload_active_manifest_input(state);
                        state.status = undo_pressed ? "undo mod.ini" : "redo mod.ini";
                    }
                }
            }
        }
        // Ctrl+F: open/focus the find bar of the active Files/Manifest pane only.
        // Other tabs, the external-editor path field and open popups are left
        // alone (no global Ctrl+F hijack).
        const bool popup_open = ImGui::IsPopupOpen("", ImGuiPopupFlags_AnyPopupId | ImGuiPopupFlags_AnyPopupLevel);
        if (io.KeyCtrl && !io.KeyShift && !io.KeyAlt && ImGui::IsKeyPressed(ImGuiKey_F, false) && !popup_open) {
            if (state.active_tab == TabFiles && state.selected >= 0 && !state.selected_file.empty() && !state.files_path_active) {
                if (state.file_editable || file_preview_is_text(state)) {
                    open_editor_find(state, state.file_find, file_find_text(state), state.selected_file);
                } else {
                    state.status = "find unavailable";
                }
            } else if (state.active_tab == TabManifest && state.selected >= 0) {
                open_editor_find(state, state.manifest_find, manifest_find_text(state), "mod.ini");
            }
        }
        // Esc closes the open find bar of the active pane and clears its
        // overlay. The Escape key is then locked for the rest of the frame so
        // the focused editor InputText does not also treat it as a cancel/revert
        // (and the query/jump inputs keep their text). The external-editor path
        // field is not touched: Esc keeps its native behavior there.
        if (ImGui::IsKeyPressed(ImGuiKey_Escape, false) && !popup_open) {
            bool closed = false;
            if (state.active_tab == TabFiles && state.file_find.open && !state.files_path_active) {
                close_editor_find(state, state.file_find, state.selected_file);
                closed = true;
            } else if (state.active_tab == TabManifest && state.manifest_find.open) {
                close_editor_find(state, state.manifest_find, "mod.ini");
                closed = true;
            }
            if (closed) ImGui::SetKeyOwner(ImGuiKey_Escape, ImGuiKeyOwner_Any, ImGuiInputFlags_LockThisFrame);
        }
        if (io.KeyCtrl && !io.KeyShift && ImGui::IsKeyPressed(ImGuiKey_Enter, false) && state.selected >= 0) run_check(state);
        if (io.KeyCtrl && io.KeyShift && ImGui::IsKeyPressed(ImGuiKey_Enter, false) && state.selected >= 0) run_inspect(state);
        if (io.KeyCtrl && io.KeyShift && ImGui::IsKeyPressed(ImGuiKey_A, false) && state.selected >= 0) run_audit(state);
    } else if (ImGui::IsKeyPressed(ImGuiKey_Escape, false)) {
        state.path_edit = 0;
        state.path_focus = false;
    }

    const ImGuiViewport* viewport = ImGui::GetMainViewport();
    ImGui::SetNextWindowPos(viewport->WorkPos);
    ImGui::SetNextWindowSize(viewport->WorkSize);
    ImGui::Begin("##rmworkbench-root", nullptr,
                 ImGuiWindowFlags_NoDecoration | ImGuiWindowFlags_NoMove | ImGuiWindowFlags_NoSavedSettings |
                     ImGuiWindowFlags_NoBringToFrontOnFocus | ImGuiWindowFlags_NoScrollbar | ImGuiWindowFlags_NoScrollWithMouse);

    draw_topbar(state);
    if (state.theme_pending) {
        apply_theme(state);
        state.theme_pending = false;
    }

    const float gap = ImGui::GetStyle().ItemSpacing.y;
    const float log_h = state.log_collapsed ? 42.0f : 136.0f;
    const float avail_h = ImGui::GetContentRegionAvail().y;
    const float mid_h = std::max(160.0f, avail_h - log_h - gap);

    draw_mods_sidebar(state, mid_h);
    ImGui::SameLine();
    ImGui::BeginChild("detail", ImVec2(0.0f, mid_h), ImGuiChildFlags_Borders);
    const int clicked = draw_tab_strip(state);
    if (clicked >= 0 && clicked < kTabCount) state.active_tab = clicked;
    draw_detail_content(state);
    ImGui::EndChild();
    draw_log_panel(state, log_h);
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
        "  --file PATH          preselect a file in the Files tab (relative to the selected mod; implies --tab files unless --tab is given)\n"
        "  --file-preview       start with the highlighted read-only preview (Files selected file / Manifest mod.ini)\n"
        "  --editor-demo        simulate an unsaved demo edit + undo/redo history on the Files/Manifest editor (never writes; for screenshots/QA)\n"
        "  --find QUERY         open the Files/Manifest find bar with QUERY (first match selected; preview highlights all + current; never writes)\n"
        "  --jump-line N|:N     jump to line N in the active editor context (preview scroll/highlight, or editor caret; clamps out-of-range)\n"
        "  --copy-demo          copy the active editor content to the clipboard and show the copied feedback (never writes files; for screenshots/QA)\n"
        "  --verify-archive FILE  open Release, fill 校验发布归档 with FILE and run `rmtool release --verify-archive FILE --json` on startup (read-only; no Relink checkout or mod needed)\n"
        "  --release-archive-demo  open Release, tick 打包发布归档 and run the archive action once on startup (packs + writes release outputs and the deterministic ZIP under --out / default dist in the working directory; combines with --archive-name/--archive-with-index/--archive-key/--archive-pub; for screenshots/QA)\n"
        "  --archive-name NAME  prefill the optional archive name (--archive-name) and enable 打包发布归档 (does not run the action by itself)\n"
        "  --archive-with-index  prefill 生成索引并签名（--with-index） and enable 打包发布归档 (does not run the action by itself)\n"
        "  --archive-key FILE   prefill the Ed25519 private key (--key) for archive/index signing and enable 打包发布归档 (does not run the action by itself)\n"
        "  --archive-pub FILE   prefill the Ed25519 public key (--pub) for archive signature verification and enable 打包发布归档 (does not run the action by itself)\n"
        "  --tab NAME|N         start on a detail tab; N is the visual position 0..14 (0 manifest, 1 check, 2 load-plan, 3 audit, 4 inspect, 5 files, 6 locales, 7 builder, 8 pack, 9 catalog, 10 ports, 11 run, 12 diagnostics, 13 release, 14 coexist)\n"
        "                       NAME: manifest check load-plan audit inspect files locales builder pack catalog ports run diagnostics release coexist\n"
        "  --self-test          headless check of catalog + snippet insertion + checks/audit/diagnostics + release review/archive/verify/index/sign + pack/install/launch/builder + ports forms + editor undo/redo + syntax tokenizer + find/jump/copy helpers (no window; for CI)\n"
        "  --self-test-authoring  read-only template and dependency checks; prints `authoring self-test OK: mods=... ready=... templates=... available=... edges=... problems=...`\n"
        "  --load-plan          check all scanned mods (alias: --deps-report)\n"
        "  --graph              start Load plan in the dependency-graph view (`rmtool deps --json <workspace>`; implies --tab load-plan)\n"
        "  --check-report       open Check and validate the selected mod\n"
        "  --templates          open the template gallery\n"
        "  --batch SPEC         preview a batch specification without writing a mod\n"
        "  --builder-demo TYPE  open Builder with a demo entry prefilled (item|armor|weapon|style; locales / multi-level / style fields; writes nothing until Generate)\n"
        "  --self-test-locale   headless read-only locale report + preview (requires locales/en.ini)\n"
        "  --self-test-install  exercise install guards and rollback in an isolated .work fixture\n"
        "  --locale-report      open Locales and run a read-only report on startup\n"
        "  --overview           open Diagnostics > Workspace overview and batch-run list/check/audit/deps/coexist (read-only; no mod code)\n"
        "  --frames N           render N frames then exit (0 = until closed)\n"
        "  --screenshot PATH    save the last rendered frame as BMP (implies --frames 3 unless set)\n"
        "  --help               show this help\n");
}

#ifdef RM_WB_QA
// QA-only SDL input injection for the editor key-chord regression. Compiled
// only when the build defines RM_WB_QA (e.g. -DCMAKE_CXX_FLAGS=-DRM_WB_QA) and
// inert unless RM_WB_QA=editor is set in the environment; absent from normal
// builds. Pushes a scripted click/type/undo/redo/save sequence into the SDL
// event queue so the real SDL3 backend -> ImGui -> InputTextMultiline path can
// be exercised in the offscreen run (frames are counted from 0).
namespace qa {

void push_key(SDL_Window* window, SDL_Keycode key, SDL_Scancode scancode, SDL_Keymod mod, bool down) {
    SDL_Event e;
    SDL_zero(e);
    e.type = down ? SDL_EVENT_KEY_DOWN : SDL_EVENT_KEY_UP;
    e.key.windowID = SDL_GetWindowID(window);
    e.key.key = key;
    e.key.scancode = scancode;
    e.key.mod = mod;
    e.key.down = down;
    e.key.repeat = false;
    SDL_PushEvent(&e);
}

void push_text(SDL_Window* window, const char* text) {
    SDL_Event e;
    SDL_zero(e);
    e.type = SDL_EVENT_TEXT_INPUT;
    e.text.windowID = SDL_GetWindowID(window);
    // SDL3 stores a pointer here; the script only passes string literals and the
    // event is polled in the same loop iteration, so the lifetime is sufficient.
    e.text.text = text;
    SDL_PushEvent(&e);
}

void push_move(SDL_Window* window, float x, float y) {
    SDL_Event e;
    SDL_zero(e);
    e.type = SDL_EVENT_MOUSE_MOTION;
    e.motion.windowID = SDL_GetWindowID(window);
    e.motion.which = 0;
    e.motion.x = x;
    e.motion.y = y;
    SDL_PushEvent(&e);
}

void push_button(SDL_Window* window, float x, float y, bool down) {
    SDL_Event e;
    SDL_zero(e);
    e.type = down ? SDL_EVENT_MOUSE_BUTTON_DOWN : SDL_EVENT_MOUSE_BUTTON_UP;
    e.button.windowID = SDL_GetWindowID(window);
    e.button.which = 0;
    e.button.button = SDL_BUTTON_LEFT;
    e.button.down = down;
    e.button.clicks = 1;
    e.button.x = x;
    e.button.y = y;
    SDL_PushEvent(&e);
}

// Press or release Ctrl/Shift (as requested) around a main key so io.KeyCtrl /
// io.KeyShift follow the same transitions as a real keyboard.
void push_chord(SDL_Window* window, SDL_Keycode key, SDL_Scancode scancode, bool ctrl, bool shift, bool down) {
    const SDL_Keymod mod = static_cast<SDL_Keymod>((ctrl ? SDL_KMOD_CTRL : 0) | (shift ? SDL_KMOD_SHIFT : 0));
    const SDL_Keymod ctrl_only = ctrl ? SDL_KMOD_CTRL : SDL_KMOD_NONE;
    if (down) {
        if (ctrl) push_key(window, SDLK_LCTRL, SDL_SCANCODE_LCTRL, static_cast<SDL_Keymod>(ctrl_only | (shift ? SDL_KMOD_SHIFT : 0)), true);
        if (shift) push_key(window, SDLK_LSHIFT, SDL_SCANCODE_LSHIFT, mod, true);
        push_key(window, key, scancode, mod, true);
    } else {
        push_key(window, key, scancode, mod, false);
        if (shift) push_key(window, SDLK_LSHIFT, SDL_SCANCODE_LSHIFT, ctrl_only, false);
        if (ctrl) push_key(window, SDLK_LCTRL, SDL_SCANCODE_LCTRL, SDL_KMOD_NONE, false);
    }
}

// RM_WB_QA=editor: expected run (Chinese dark, 1360x860, --file main.lua
// --editor-demo on a scratch copy of hello-f1):
//   click editor -> Ctrl+End -> type Q -> Ctrl+Z (Q undone) -> type R ->
//   Ctrl+S (disk = original + demo comment + "R") -> Ctrl+Z (dirty) ->
//   Ctrl+Y (clean) -> Ctrl+Z -> Ctrl+Shift+Z (clean) -> Ctrl+Z (dirty) ->
//   toolbar Undo (loaded baseline) -> toolbar Redo (demo state).
// The last frame shows the dirty demo state while disk keeps the Ctrl+S result.
void inject_editor_script(SDL_Window* window, int frame) {
    const char* script = std::getenv("RM_WB_QA");
    if (!script || std::strcmp(script, "editor") != 0) return;
    switch (frame) {
        case 3: push_move(window, 900.0f, 420.0f); break;
        case 4: push_button(window, 900.0f, 420.0f, true); break;
        case 5: push_button(window, 900.0f, 420.0f, false); break;
        case 7: push_chord(window, SDLK_END, SDL_SCANCODE_END, true, false, true); break;    // Ctrl+End -> cursor to end
        case 8: push_chord(window, SDLK_END, SDL_SCANCODE_END, true, false, false); break;
        case 10: push_text(window, "Q"); break;                                               // type Q (commit)
        case 12: push_chord(window, SDLK_Z, SDL_SCANCODE_Z, true, false, true); break;        // Ctrl+Z -> undo Q
        case 13: push_chord(window, SDLK_Z, SDL_SCANCODE_Z, true, false, false); break;
        case 15: push_text(window, "R"); break;                                               // type R (after undo)
        case 17: push_chord(window, SDLK_S, SDL_SCANCODE_S, true, false, true); break;        // Ctrl+S -> save buffer
        case 18: push_chord(window, SDLK_S, SDL_SCANCODE_S, true, false, false); break;
        case 20: push_chord(window, SDLK_Z, SDL_SCANCODE_Z, true, false, true); break;        // Ctrl+Z -> dirty
        case 21: push_chord(window, SDLK_Z, SDL_SCANCODE_Z, true, false, false); break;
        case 23: push_chord(window, SDLK_Y, SDL_SCANCODE_Y, true, false, true); break;        // Ctrl+Y -> clean
        case 24: push_chord(window, SDLK_Y, SDL_SCANCODE_Y, true, false, false); break;
        case 26: push_chord(window, SDLK_Z, SDL_SCANCODE_Z, true, false, true); break;        // Ctrl+Z -> dirty
        case 27: push_chord(window, SDLK_Z, SDL_SCANCODE_Z, true, false, false); break;
        case 29: push_chord(window, SDLK_Z, SDL_SCANCODE_Z, true, true, true); break;         // Ctrl+Shift+Z -> clean
        case 30: push_chord(window, SDLK_Z, SDL_SCANCODE_Z, true, true, false); break;
        case 32: push_chord(window, SDLK_Z, SDL_SCANCODE_Z, true, false, true); break;        // Ctrl+Z -> dirty
        case 33: push_chord(window, SDLK_Z, SDL_SCANCODE_Z, true, false, false); break;
        case 36: push_move(window, 1016.0f, 228.0f); break;                                   // toolbar Undo
        case 37: push_button(window, 1016.0f, 228.0f, true); break;
        case 38: push_button(window, 1016.0f, 228.0f, false); break;
        case 40: push_move(window, 1074.0f, 228.0f); break;                                   // toolbar Redo
        case 41: push_button(window, 1074.0f, 228.0f, true); break;
        case 42: push_button(window, 1074.0f, 228.0f, false); break;
        default: break;
    }
}

// RM_WB_QA=graph: click the `user` card in the tiers-demo graph (1360x860,
// --graph --workspace examples/tiers-demo --select lib-a) and verify the click
// selects `user` in the sidebar (graph node gets the accent border, topbar
// status becomes "graph selected user").  QA-only, like inject_editor_script.
void inject_graph_script(SDL_Window* window, int frame) {
    const char* script = std::getenv("RM_WB_QA");
    if (!script || std::strcmp(script, "graph") != 0) return;
    switch (frame) {
        case 4: push_move(window, 565.0f, 470.0f); break;      // user node card center (tiers-demo, 130%)
        case 5: push_button(window, 565.0f, 470.0f, true); break;
        case 6: push_button(window, 565.0f, 470.0f, false); break;
        default: break;
    }
}

// ---- RM_WB_QA=find/editfind/editjump/editesc/manifestfind/jumpcopy ----
// QA-only state dump: find bar / overlay / jump / copy feedback / status plus
// the live editable InputText selection (from ImGuiInputTextState) so the
// offscreen interaction runs can assert real state, not just pixels.
void qa_dump_find(const char* tag, const AppState& state, bool manifest) {
    const editor::FindState& find = manifest ? state.manifest_find : state.file_find;
    const bool editor_active = manifest ? state.manifest_active : state.file_edit_active;
    const ImGuiID editor_id = manifest ? state.manifest_id : state.file_edit_id;
    int cursor = -1;
    int sel_start = -1;
    int sel_end = -1;
    if (editor_active && editor_id != 0) {
        if (ImGuiInputTextState* input = ImGui::GetInputTextState(editor_id)) {
            cursor = input->GetCursorPos();
            sel_start = input->GetSelectionStart();
            sel_end = input->GetSelectionEnd();
        }
    }
    const std::string log = state.log;
    auto has_log = [&](const char* needle) { return log.find(needle) != std::string::npos; };
    std::fprintf(stderr,
                 "qa[%s] file=%s open=%d query='%s' case=%d current=%d matches=%zu count=%s highlight=%ld scroll_line=%ld scroll_to_match=%d "
                 "editor_active=%d cursor=%d sel=%d..%d select_pending=%ld..%ld status='%s' copy='%s' jump='%s' level=%d "
                 "log_opened=%d log_closed=%d log_jump=%d log_copy_all=%d log_copy_path=%d log_no_match=%d\n",
                 tag, manifest ? "mod.ini" : state.selected_file.c_str(), find.open ? 1 : 0, find.query.c_str(), find.case_sensitive ? 1 : 0,
                 find.current, find.matches.size(), editor::count_label(find).c_str(), find.highlight_line, find.scroll_line,
                 find.scroll_to_match ? 1 : 0, editor_active ? 1 : 0, cursor, sel_start, sel_end, find.select_start, find.select_end,
                 state.status.c_str(), find.copy_notice.c_str(), find.jump_message.c_str(), find.jump_level, has_log("[find] opened") ? 1 : 0,
                 has_log("[find] closed") ? 1 : 0, has_log("[jump]") ? 1 : 0, has_log("[copy] copied ") ? 1 : 0, has_log("[copy] copied path") ? 1 : 0,
                 has_log("[find] no matches") ? 1 : 0);
}

// QA-only clipboard verification: compare SDL's clipboard against the expected
// buffer content / absolute file path and print lengths + a short head.
void qa_dump_clipboard(const char* tag, const AppState& state, bool expect_path) {
    char* raw = SDL_GetClipboardText();
    const std::string clip = raw ? raw : "";
    if (raw) SDL_free(raw);
    std::string expected;
    if (expect_path) {
        if (state.selected >= 0 && !state.selected_file.empty())
            expected = (fs::u8path(state.mods[state.selected]) / fs::u8path(state.selected_file)).u8string();
    } else {
        expected = state.file_edit;
    }
    const bool matches = !clip.empty() && clip == expected;
    std::fprintf(stderr, "qa[%s] clipboard_bytes=%zu expected_bytes=%zu match=%d head='%.32s'\n", tag, clip.size(), expected.size(), matches ? 1 : 0,
                 clip.c_str());
}

// QA-only SDL event script for the find / jump / copy flows. Coordinates are
// for the fixed 1360x860 offscreen window; the mode is selected by RM_WB_QA and
// matches the evidence commands in docs/evidence/2026-12-30-workbench-find.md.
void inject_find_script(SDL_Window* window, AppState& state, int frame) {
    const char* script = std::getenv("RM_WB_QA");
    if (!script) return;
    // Files pane (Files list 232px + preview; tools row y=282, find bar y=318;
    // rectangles calibrated from the 1360x860 offscreen screenshots).
    const float f_tools_y = 282.0f;
    const float f_find_y = 318.0f;
    const float f_jump_x = 719.0f;
    const float f_go_x = 803.0f;
    const float f_copy_all_x = 866.0f;
    const float f_copy_path_x = 941.0f;
    const float f_prev_x = 906.0f;
    const float f_next_x = 970.0f;
    const float f_case_x = 1019.0f;
    // Manifest pane (no files list; tools row y=220, find bar y=258).
    const float m_jump_x = 467.0f;
    const float m_next_x = 772.0f;
    const float m_tools_y = 221.0f;
    const float m_find_y = 259.0f;
    auto click = [&](float x, float y, int down_frame) {
        if (frame == down_frame - 1) push_move(window, x, y);
        else if (frame == down_frame) push_button(window, x, y, true);
        else if (frame == down_frame + 1) push_button(window, x, y, false);
    };

    // RM_WB_QA=find (Files preview): Ctrl+F -> type greet -> Enter (2/7) ->
    // Shift+Enter (1/7) -> Enter -> Enter (3/7) -> Esc (closed, query kept) ->
    // Ctrl+F (resumed 3/7) -> case on (1/6) -> case off (1/7) -> Next -> Next (3/7).
    if (std::strcmp(script, "find") == 0) {
        switch (frame) {
            case 3: push_chord(window, SDLK_F, SDL_SCANCODE_F, true, false, true); break;
            case 4: push_chord(window, SDLK_F, SDL_SCANCODE_F, true, false, false); break;
            case 6: push_text(window, "greet"); break;
            case 8: push_chord(window, SDLK_RETURN, SDL_SCANCODE_RETURN, false, false, true); break;
            case 9: push_chord(window, SDLK_RETURN, SDL_SCANCODE_RETURN, false, false, false); break;
            case 11: push_chord(window, SDLK_RETURN, SDL_SCANCODE_RETURN, false, true, true); break;
            case 12: push_chord(window, SDLK_RETURN, SDL_SCANCODE_RETURN, false, true, false); break;
            case 14: push_chord(window, SDLK_RETURN, SDL_SCANCODE_RETURN, false, false, true); break;
            case 15: push_chord(window, SDLK_RETURN, SDL_SCANCODE_RETURN, false, false, false); break;
            case 17: push_chord(window, SDLK_RETURN, SDL_SCANCODE_RETURN, false, false, true); break;
            case 18: push_chord(window, SDLK_RETURN, SDL_SCANCODE_RETURN, false, false, false); break;
            case 20: qa_dump_find("find-after-enter", state, false); break;
            case 22: push_chord(window, SDLK_ESCAPE, SDL_SCANCODE_ESCAPE, false, false, true); break;
            case 23: push_chord(window, SDLK_ESCAPE, SDL_SCANCODE_ESCAPE, false, false, false); break;
            case 25: qa_dump_find("find-after-esc", state, false); break;
            case 27: push_chord(window, SDLK_F, SDL_SCANCODE_F, true, false, true); break;
            case 28: push_chord(window, SDLK_F, SDL_SCANCODE_F, true, false, false); break;
            case 30: qa_dump_find("find-resumed", state, false); break;
            case 32: click(f_case_x, f_find_y, 33); break;
            case 33: click(f_case_x, f_find_y, 33); break;
            case 34: click(f_case_x, f_find_y, 33); break;
            case 36: qa_dump_find("find-case-on", state, false); break;
            case 38: click(f_case_x, f_find_y, 39); break;
            case 39: click(f_case_x, f_find_y, 39); break;
            case 40: click(f_case_x, f_find_y, 39); break;
            case 42: qa_dump_find("find-case-off", state, false); break;
            case 44: click(f_next_x, f_find_y, 45); break;
            case 45: click(f_next_x, f_find_y, 45); break;
            case 46: click(f_next_x, f_find_y, 45); break;
            case 48: qa_dump_find("find-next-1", state, false); break;
            case 50: click(f_next_x, f_find_y, 51); break;
            case 51: click(f_next_x, f_find_y, 51); break;
            case 52: click(f_next_x, f_find_y, 51); break;
            case 54: qa_dump_find("find-final", state, false); push_move(window, 1310.0f, 500.0f); break;
            default: break;
        }
        return;
    }

    // RM_WB_QA=jumpcopy (Files preview): click Line -> 34 -> Enter (jump 34);
    // :999 -> Enter (clamp to 43); abc -> Enter (invalid, keep target); 34 ->
    // Enter (jump 34); Copy all (clipboard = buffer); Copy path (clipboard =
    // absolute path).
    if (std::strcmp(script, "jumpcopy") == 0) {
        switch (frame) {
            case 2: push_move(window, f_jump_x, f_tools_y); break;
            case 3: push_button(window, f_jump_x, f_tools_y, true); break;
            case 4: push_button(window, f_jump_x, f_tools_y, false); break;
            case 6: push_text(window, "34"); break;
            case 8: push_chord(window, SDLK_RETURN, SDL_SCANCODE_RETURN, false, false, true); break;
            case 9: push_chord(window, SDLK_RETURN, SDL_SCANCODE_RETURN, false, false, false); break;
            case 11: qa_dump_find("jump-ok", state, false); break;
            case 13: push_button(window, f_jump_x, f_tools_y, true); break;
            case 14: push_button(window, f_jump_x, f_tools_y, false); break;
            case 16: push_chord(window, SDLK_A, SDL_SCANCODE_A, true, false, true); break;
            case 17: push_chord(window, SDLK_A, SDL_SCANCODE_A, true, false, false); break;
            case 19: push_text(window, ":999"); break;
            case 21: push_chord(window, SDLK_RETURN, SDL_SCANCODE_RETURN, false, false, true); break;
            case 22: push_chord(window, SDLK_RETURN, SDL_SCANCODE_RETURN, false, false, false); break;
            case 24: qa_dump_find("jump-clamped", state, false); break;
            case 26: push_button(window, f_jump_x, f_tools_y, true); break;
            case 27: push_button(window, f_jump_x, f_tools_y, false); break;
            case 29: push_chord(window, SDLK_A, SDL_SCANCODE_A, true, false, true); break;
            case 30: push_chord(window, SDLK_A, SDL_SCANCODE_A, true, false, false); break;
            case 32: push_text(window, "abc"); break;
            case 34: push_chord(window, SDLK_RETURN, SDL_SCANCODE_RETURN, false, false, true); break;
            case 35: push_chord(window, SDLK_RETURN, SDL_SCANCODE_RETURN, false, false, false); break;
            case 37: qa_dump_find("jump-invalid", state, false); break;
            case 39: push_button(window, f_jump_x, f_tools_y, true); break;
            case 40: push_button(window, f_jump_x, f_tools_y, false); break;
            case 42: push_chord(window, SDLK_A, SDL_SCANCODE_A, true, false, true); break;
            case 43: push_chord(window, SDLK_A, SDL_SCANCODE_A, true, false, false); break;
            case 45: push_text(window, "34"); break;
            case 47: push_chord(window, SDLK_RETURN, SDL_SCANCODE_RETURN, false, false, true); break;
            case 48: push_chord(window, SDLK_RETURN, SDL_SCANCODE_RETURN, false, false, false); break;
            case 50: qa_dump_find("jump-ok-2", state, false); break;
            case 52: click(f_copy_all_x, f_tools_y, 53); break;
            case 53: click(f_copy_all_x, f_tools_y, 53); break;
            case 54: click(f_copy_all_x, f_tools_y, 53); break;
            case 56: qa_dump_find("copy-all", state, false); qa_dump_clipboard("copy-all", state, false); break;
            case 58: click(f_copy_path_x, f_tools_y, 59); break;
            case 59: click(f_copy_path_x, f_tools_y, 59); break;
            case 60: click(f_copy_path_x, f_tools_y, 59); break;
            case 62: qa_dump_find("copy-path", state, false); qa_dump_clipboard("copy-path", state, true); break;
            case 64: push_move(window, 1310.0f, 500.0f); break;
            default: break;
        }
        return;
    }

    // RM_WB_QA=editfind (Files editable editor): Ctrl+F -> greet -> Enter moves
    // focus to the editor, selects match 2/7 (line 6) and scrolls to it; clicking
    // Next selects match 3/7 (line 7) in the editor.
    if (std::strcmp(script, "editfind") == 0) {
        switch (frame) {
            case 3: push_chord(window, SDLK_F, SDL_SCANCODE_F, true, false, true); break;
            case 4: push_chord(window, SDLK_F, SDL_SCANCODE_F, true, false, false); break;
            case 6: push_text(window, "greet"); break;
            case 8: push_chord(window, SDLK_RETURN, SDL_SCANCODE_RETURN, false, false, true); break;
            case 9: push_chord(window, SDLK_RETURN, SDL_SCANCODE_RETURN, false, false, false); break;
            case 11: qa_dump_find("edit-after-enter", state, false); break;
            case 13: click(f_next_x, f_find_y, 14); break;
            case 14: click(f_next_x, f_find_y, 14); break;
            case 15: click(f_next_x, f_find_y, 14); break;
            case 17: qa_dump_find("edit-after-next", state, false); break;
            case 19: push_move(window, 1310.0f, 500.0f); break;
            default: break;
        }
        return;
    }

    // RM_WB_QA=editjump (Files editable editor): click Line -> 34 -> Enter
    // focuses the editor at the start of line 34 and scrolls to the caret.
    if (std::strcmp(script, "editjump") == 0) {
        switch (frame) {
            case 2: push_move(window, f_jump_x, f_tools_y); break;
            case 3: push_button(window, f_jump_x, f_tools_y, true); break;
            case 4: push_button(window, f_jump_x, f_tools_y, false); break;
            case 6: push_text(window, "34"); break;
            case 8: push_chord(window, SDLK_RETURN, SDL_SCANCODE_RETURN, false, false, true); break;
            case 9: push_chord(window, SDLK_RETURN, SDL_SCANCODE_RETURN, false, false, false); break;
            case 11: qa_dump_find("editjump", state, false); break;
            case 13: push_move(window, 1310.0f, 500.0f); break;
            default: break;
        }
        return;
    }

    // RM_WB_QA=editesc (Files editable editor): after Enter selected match 2/7
    // in the focused editor, Esc closes the find bar but must NOT cancel /
    // deactivate the editor (Escape is locked for the frame); query, current
    // match and the editor selection stay intact.
    if (std::strcmp(script, "editesc") == 0) {
        switch (frame) {
            case 3: push_chord(window, SDLK_F, SDL_SCANCODE_F, true, false, true); break;
            case 4: push_chord(window, SDLK_F, SDL_SCANCODE_F, true, false, false); break;
            case 6: push_text(window, "greet"); break;
            case 8: push_chord(window, SDLK_RETURN, SDL_SCANCODE_RETURN, false, false, true); break;
            case 9: push_chord(window, SDLK_RETURN, SDL_SCANCODE_RETURN, false, false, false); break;
            case 11: qa_dump_find("editesc-before", state, false); break;
            case 13: push_chord(window, SDLK_ESCAPE, SDL_SCANCODE_ESCAPE, false, false, true); break;
            case 14: push_chord(window, SDLK_ESCAPE, SDL_SCANCODE_ESCAPE, false, false, false); break;
            case 16: qa_dump_find("editesc-after", state, false); break;
            default: break;
        }
        return;
    }

    // RM_WB_QA=manifestfind (Manifest editor, --tab manifest --select hello-f1):
    // Ctrl+F -> type 1 (4 matches) -> Enter selects match 2/4 (line 4 "1.0.0")
    // in the mod.ini editor; clicking Next selects match 3/4 (line 6 "api = 1").
    if (std::strcmp(script, "manifestfind") == 0) {
        switch (frame) {
            case 3: push_chord(window, SDLK_F, SDL_SCANCODE_F, true, false, true); break;
            case 4: push_chord(window, SDLK_F, SDL_SCANCODE_F, true, false, false); break;
            case 6: push_text(window, "1"); break;
            case 8: push_chord(window, SDLK_RETURN, SDL_SCANCODE_RETURN, false, false, true); break;
            case 9: push_chord(window, SDLK_RETURN, SDL_SCANCODE_RETURN, false, false, false); break;
            case 11: qa_dump_find("manifest-enter", state, true); break;
            case 13: click(m_next_x, m_find_y, 14); break;
            case 14: click(m_next_x, m_find_y, 14); break;
            case 15: click(m_next_x, m_find_y, 14); break;
            case 17: qa_dump_find("manifest-next", state, true); break;
            case 19: push_move(window, 1310.0f, 500.0f); break;
            default: break;
        }
        return;
    }
    (void)m_jump_x;
    (void)m_tools_y;
    (void)f_prev_x;
    (void)f_go_x;
}

}  // namespace qa
#endif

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
    bool open_overview = false;
    int frames = 0;
    std::string screenshot_path;
    std::string initial_select;
    std::string initial_file;
    bool file_preview_flag = false;
    bool editor_demo_flag = false;
    std::string initial_find;
    std::string initial_jump;
    bool find_flag = false;
    bool jump_flag = false;
    bool copy_demo_flag = false;
    bool explicit_tab = false;
    bool graph_flag = false;
    // Release archive / verify screenshots + QA: `--verify-archive FILE` fills
    // the Verify panel and runs it once on startup (works without --relink or a
    // mod, writes nothing); `--release-archive-demo` ticks 打包发布归档 and runs
    // the archive action once (writes to --out / default dist under the
    // working directory); `--archive-name NAME` prefills the optional archive
    // name and enables the archive option (no run by itself).  The index/sign
    // prefill flags do the same for `--with-index`, `--key` and `--pub`; the
    // key files are only passed by path (contents are never read/logged).
    std::string initial_verify_archive;
    bool verify_archive_flag = false;
    bool release_archive_demo = false;
    std::string initial_archive_name;
    bool archive_name_flag = false;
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
        } else if (arg == "--graph") {
            // Start Load plan in the dependency-graph view (implies --tab load-plan
            // unless an explicit --tab was given).  Read-only `rmtool deps`.
            graph_flag = true;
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
        } else if (arg == "--builder-demo") {
            std::string value;
            if (!next(value)) return 2;
            if (!apply_builder_demo(state, lower(value))) {
                std::fprintf(stderr, "rmworkbench: --builder-demo must be item, armor, weapon or style\n");
                return 2;
            }
        } else if (arg == "--self-test-locale") {
            test_locale = true;
        } else if (arg == "--self-test-install") {
            test_install = true;
        } else if (arg == "--locale-report") {
            state.open_locale = true;
            state.pending_tab = TabLocales;
        } else if (arg == "--overview") {
            open_overview = true;
            state.diag_page = 0;
            state.diag_overview_force = true;
            state.pending_tab = TabDiagnostics;
            state.active_tab = TabDiagnostics;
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
        } else if (arg == "--file") {
            if (!next(initial_file)) return 2;
        } else if (arg == "--file-preview") {
            file_preview_flag = true;
        } else if (arg == "--editor-demo") {
            editor_demo_flag = true;
        } else if (arg == "--find") {
            if (!next(initial_find)) return 2;
            find_flag = true;
        } else if (arg == "--jump-line") {
            if (!next(initial_jump)) return 2;
            jump_flag = true;
        } else if (arg == "--copy-demo") {
            copy_demo_flag = true;
        } else if (arg == "--verify-archive") {
            if (!next(initial_verify_archive)) return 2;
            verify_archive_flag = true;
            state.release_verify_path = initial_verify_archive;
        } else if (arg == "--release-archive-demo") {
            release_archive_demo = true;
            state.release_archive = true;
        } else if (arg == "--archive-name") {
            if (!next(initial_archive_name)) return 2;
            archive_name_flag = true;
            state.release_archive_name = initial_archive_name;
            state.release_archive = true;
        } else if (arg == "--archive-with-index") {
            state.release_archive_with_index = true;
            state.release_archive = true;
        } else if (arg == "--archive-key") {
            if (!next(state.release_archive_key)) return 2;
            state.release_archive = true;
        } else if (arg == "--archive-pub") {
            if (!next(state.release_archive_pub)) return 2;
            state.release_archive = true;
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
            else if (key == "coexist" || key == "共存") index = TabCoexist;
            else if (!key.empty() && std::all_of(key.begin(), key.end(), [](unsigned char c) { return std::isdigit(c); })) {
                const int parsed = std::atoi(key.c_str());
                // Numeric indices are visual positions (0..14), identical to the
                // TabId values and the rendered tab order.
                if (parsed >= 0 && parsed < kTabCount) index = parsed;
            }
            if (index < 0) {
                std::fprintf(stderr,
                             "rmworkbench: --tab expects 0..14 (visual order) or manifest/check/load-plan/audit/inspect/files/locales/builder/pack/catalog/ports/run/diagnostics/release/coexist\n");
                return 2;
            }
            state.active_tab = index;
            state.pending_tab = index;
            explicit_tab = true;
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

    // --graph: open Load plan in the dependency-graph view; without an explicit
    // --tab it also opens the Load plan tab (matching `--load-plan`).
    if (graph_flag) {
        state.load_plan_graph = true;
        if (!explicit_tab) {
            state.active_tab = TabLoadPlan;
            state.pending_tab = TabLoadPlan;
        }
    }

    // --file selects a file in the Files tab; without an explicit --tab it also
    // opens the Files tab. --file-preview / --editor-demo act on the active
    // editor context (Manifest tab -> mod.ini, otherwise the Files buffer).
    if (!initial_file.empty() && !explicit_tab) {
        state.active_tab = TabFiles;
        state.pending_tab = TabFiles;
    }
    // --verify-archive / --release-archive-demo act on the Release tab; without
    // an explicit --tab also open it.
    if ((verify_archive_flag || release_archive_demo) && !explicit_tab) {
        state.active_tab = TabRelease;
        state.pending_tab = TabRelease;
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
    (void)io;
    load_ui_fonts(state, no_cjk_font);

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
    // --file: preselect a scanned file in the selected mod (relative path).
    if (!initial_file.empty()) {
        if (state.selected < 0) {
            std::fprintf(stderr, "rmworkbench: --file '%s' ignored: no mod selected\n", initial_file.c_str());
        } else {
            std::string wanted = initial_file;
            std::replace(wanted.begin(), wanted.end(), '\\', '/');
            if (wanted.rfind("./", 0) == 0) wanted.erase(0, 2);
            bool found = false;
            for (const std::string& file : state.mod_files) {
                if (file == wanted) {
                    found = true;
                    break;
                }
            }
            if (found) {
                state.selected_file = wanted;
                load_file_preview(state);
            } else {
                std::fprintf(stderr, "rmworkbench: --file '%s' did not match a file in mod '%s'\n", initial_file.c_str(),
                             fs::u8path(state.mods[state.selected]).filename().u8string().c_str());
            }
        }
    }
    // --editor-demo / --file-preview: screenshot/QA state on the active editor
    // context (Manifest tab -> mod.ini; otherwise the Files buffer). UI state
    // only: nothing is written and no save is triggered.
    if (editor_demo_flag) {
        if (state.active_tab == TabManifest) editor_demo_manifest(state);
        else editor_demo_file(state);
    }
    if (file_preview_flag) {
        if (state.active_tab == TabManifest) state.manifest_highlight_view = true;
        else if (state.file_editable || file_preview_is_text(state)) state.file_highlight_view = true;
    }
    if (!state.bridge.relink.empty()) {
        std::error_code ec;
        if (fs::is_directory(fs::u8path(state.bridge.relink), ec)) ensure_catalog(state);
    }
    if (state.open_deps) state.deps.report(state.bridge, state.mods);
    if (state.load_plan_graph && state.active_tab == TabLoadPlan) run_deps_graph(state);
    if (state.open_check && state.selected >= 0) run_check(state);
    if (state.open_locale && state.selected >= 0) {
        if (initial_select.empty()) select_locale_mod(state);
        state.locale.report(state.bridge, state.mods[state.selected]);
    }
    if (open_overview) run_workspace_overview(state);
    if (!state.bridge.ports.empty()) {
        std::error_code ec;
        if (fs::is_directory(fs::u8path(state.bridge.ports), ec)) run_ports_list(state);
    }
    // --release-archive-demo: run the real `release --archive` action once on
    // startup (writes .rmod/release.json/RELEASE.md/bundle under --out, default
    // dist in the working directory; combines with the --archive-with-index/
    // --archive-key/--archive-pub prefill flags; screenshots use a fixture cwd
    // so nothing touches the examples).  --verify-archive FILE: fill + run the
    // read-only verify panel even with no mod selected / no Relink checkout.
    // Both hooks run before the first frame so the screenshot/QA run shows
    // their results.
    if (release_archive_demo) run_release_archive(state);
    if (verify_archive_flag) run_release_verify(state);

    // --find / --jump-line / --copy-demo: screenshot/QA state on the active
    // editor context (Manifest tab -> mod.ini, otherwise the selected Files
    // file). Applied after catalog/ports so the topbar status shows the
    // find/jump/copy result; never writes files (copy only touches the
    // clipboard, find/jump only move UI state/selection).
    if (find_flag || jump_flag || copy_demo_flag) {
        const bool manifest_context = state.active_tab == TabManifest;
        editor::FindState& find = manifest_context ? state.manifest_find : state.file_find;
        const std::string& text = manifest_context ? manifest_find_text(state) : file_find_text(state);
        const std::string& copy_text = manifest_context ? manifest_copy_text(state) : file_copy_text(state);
        const std::string label = manifest_context ? std::string("mod.ini") : state.selected_file;
        const std::string full_path = manifest_context
            ? (state.selected >= 0 ? (fs::u8path(state.mods[state.selected]) / "mod.ini").u8string() : std::string())
            : (state.selected >= 0 && !state.selected_file.empty()
                   ? (fs::u8path(state.mods[state.selected]) / fs::u8path(state.selected_file)).u8string()
                   : std::string());
        const bool searchable = manifest_context ? state.selected >= 0 : (state.selected >= 0 && (state.file_editable || file_preview_is_text(state)));
        const bool editor_visible =
            manifest_context ? (state.selected >= 0 && !state.manifest_highlight_view) : (state.selected >= 0 && state.file_editable && !state.file_highlight_view);
        if (find_flag) {
            if (searchable) {
                find.query = initial_find;
                open_editor_find(state, find, text, label);
            } else {
                std::fprintf(stderr, "rmworkbench: --find ignored: no searchable file/mod selected\n");
            }
        }
        if (jump_flag) {
            if (searchable) {
                find.jump_input = initial_jump;
                apply_jump_line(state, find, text, label, editor_visible);
            } else {
                std::fprintf(stderr, "rmworkbench: --jump-line ignored: no searchable file/mod selected\n");
            }
        }
        if (copy_demo_flag) {
            if (state.selected >= 0 && !full_path.empty() && (manifest_context || state.file_editable || file_preview_is_text(state))) {
                copy_content_action(state, find, copy_text, label);
            } else {
                std::fprintf(stderr, "rmworkbench: --copy-demo ignored: no copyable file/mod selected\n");
            }
        }
    }

    bool done = false;
    int frame = 0;
    while (!done) {
#ifdef RM_WB_QA
        qa::inject_editor_script(window, frame);
        qa::inject_graph_script(window, frame);
        qa::inject_find_script(window, state, frame);
#endif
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
        SDL_SetRenderDrawColor(renderer, static_cast<Uint8>(ui::g_pal.bg.x * 255.0f + 0.5f),
                               static_cast<Uint8>(ui::g_pal.bg.y * 255.0f + 0.5f),
                               static_cast<Uint8>(ui::g_pal.bg.z * 255.0f + 0.5f), 255);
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
