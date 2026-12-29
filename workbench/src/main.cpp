// RM Workbench - desktop authoring shell for MHGUXX-Relink Runtime Mods (RM API).
//
// M2 first slice: project/mod list, mod.ini editor, Check/Inspect diagnostics,
// API catalog browser and command log.  All SDK/catalog logic is delegated to
// the Python `rmtool` CLI (JSON); the workbench itself never copies game data
// or executes mod code.

#include <algorithm>
#include <cctype>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <sstream>
#include <string>
#include <vector>

#include <nlohmann/json.hpp>

#define SDL_MAIN_HANDLED
#include <SDL3/SDL.h>

#include "imgui.h"
#include "imgui_stdlib.h"
#include "backends/imgui_impl_sdl3.h"
#include "backends/imgui_impl_sdlrenderer3.h"

#include "rmtool_bridge.h"

namespace fs = std::filesystem;
using nlohmann::json;

namespace {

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
    std::string log;
    std::string status = "ready";
    bool scroll_log = false;
};

const char* kCatalogSections[] = {"All", "hooks", "events", "exports", "wasm_imports", "lua_api", "manifest", "content_fields"};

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
    fs::path dir(path);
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
    if (id.empty()) id = dir.filename().string();
    std::string label = id;
    if (!kind.empty()) label += " [" + kind + "]";
    if (!name.empty() && name != id) label += " - " + name;
    return label;
}

void load_manifest(AppState& state) {
    state.manifest_text.clear();
    state.inspect_ran = false;
    state.check_ran = false;
    state.inspect_result = json();
    state.check_result = json();
    if (state.selected < 0 || state.selected >= static_cast<int>(state.mods.size())) return;
    state.manifest_text = read_text_file(fs::path(state.mods[state.selected]) / "mod.ini");
}

void scan_mods(AppState& state) {
    state.mods.clear();
    state.selected = -1;
    std::error_code ec;
    fs::path root(state.workspace);
    if (state.workspace.empty() || !fs::is_directory(root, ec)) {
        state.status = "workspace not found: " + state.workspace;
        load_manifest(state);
        return;
    }
    if (fs::is_regular_file(root / "mod.ini", ec)) {
        state.mods.push_back(root.string());
    } else {
        for (fs::recursive_directory_iterator it(root, fs::directory_options::skip_permission_denied, ec), end; it != end && !ec; it.increment(ec)) {
            if (!it->is_directory(ec)) continue;
            const std::string name = it->path().filename().string();
            if (name == ".git" || name == "target" || name == "build" || name == "__pycache__" || name == "node_modules") {
                it.disable_recursion_pending();
                continue;
            }
            if (it.depth() > 3) {
                it.disable_recursion_pending();
                continue;
            }
            if (fs::is_regular_file(it->path() / "mod.ini", ec)) {
                state.mods.push_back(it->path().string());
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
    append_log(state, "[check] " + fs::path(mod).filename().string() + (ok ? ": OK" : ": errors"));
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
    append_log(state, "[inspect] " + fs::path(mod).filename().string() + (ok ? ": OK" : ": errors"));
}

void save_manifest(AppState& state) {
    if (state.selected < 0) {
        state.status = "no mod selected";
        return;
    }
    const fs::path path = fs::path(state.mods[state.selected]) / "mod.ini";
    if (!write_text_file(path, state.manifest_text)) {
        state.status = "failed to write mod.ini";
        append_log(state, "[save] failed: " + path.string());
        return;
    }
    state.status = "saved mod.ini";
    append_log(state, "[save] " + path.string());
}

std::string relative_label(const AppState& state, const std::string& path) {
    std::error_code ec;
    fs::path rel = fs::relative(fs::path(path), fs::path(state.workspace), ec);
    if (ec || rel.empty()) return fs::path(path).filename().string();
    return rel.generic_string();
}

// --------------------------------------------------------------------------- self-test (headless)

int self_test(AppState& state) {
    if (state.bridge.relink.empty() || !fs::is_directory(state.bridge.relink)) {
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
        if (fs::path(state.mods[i]).filename() == "hello-f1") {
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
    std::printf(
        "workbench self-test OK: mods=%zu selected=%s hooks=%zu events=%zu exports=%zu wasm_imports=%zu lua_api=%zu manifest=%zu content_fields=%zu\n",
        state.mods.size(),
        relative_label(state, state.mods[chosen]).c_str(),
        state.catalog["hooks"].size(),
        state.catalog["events"].size(),
        state.catalog["exports"].size(),
        state.catalog["wasm_imports"].size(),
        state.catalog["lua_api"].size(),
        state.catalog["manifest"].size(),
        state.catalog["content_fields"].size());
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
        ImGui::TextWrapped("Catalog unavailable. Set the Relink path and press Reload.");
        return;
    }
    ImGui::SetNextItemWidth(260);
    ImGui::InputTextWithHint("##catalog-search", "search names/fields...", &state.catalog_search);
    ImGui::SameLine();
    ImGui::SetNextItemWidth(170);
    ImGui::Combo("##catalog-section", &state.catalog_section, kCatalogSections, IM_ARRAYSIZE(kCatalogSections));
    ImGui::SameLine();
    if (ImGui::Button("Refresh catalog")) run_catalog(state, true);
    ImGui::SameLine();
    ImGui::TextDisabled("hooks %zu | events %zu | exports %zu | imports %zu | lua %zu",
                        state.catalog["hooks"].size(), state.catalog["events"].size(), state.catalog["exports"].size(),
                        state.catalog["wasm_imports"].size(), state.catalog["lua_api"].size());

    const std::string needle = lower(state.catalog_search);
    const bool all = state.catalog_section == 0;
    const std::string section = all ? "" : kCatalogSections[state.catalog_section];
    int shown = 0;
    ImGui::BeginChild("catalog-scroll", ImVec2(0, 0), true);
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
                ImGui::Selectable(text.c_str(), false, ImGuiSelectableFlags_AllowDoubleClick);
                if (ImGui::IsItemClicked() && ImGui::GetIO().KeyCtrl) ImGui::SetClipboardText(text.c_str());
                ImGui::PopID();
            }
            ++shown;
        }
    }
    if (shown == 0) ImGui::TextDisabled("No matching catalog entries.");
    else if (shown > 600) ImGui::TextDisabled("... %d more (narrow the search/filter)", shown - 600);
    ImGui::EndChild();
}

void draw_manifest_tab(AppState& state) {
    if (state.selected < 0) {
        ImGui::TextWrapped("Select a mod in the left panel. Set the Workspace path above to a runtime_mods folder, a mod directory, or an examples directory.");
        return;
    }
    ImGui::TextDisabled("%s", state.mods[state.selected].c_str());
    ImGui::SameLine();
    if (ImGui::Button("Save mod.ini")) save_manifest(state);
    ImGui::SameLine();
    if (ImGui::Button("Reload")) load_manifest(state);
    ImGui::SameLine();
    ImGui::TextDisabled("(read/edit mod.ini; Save writes the file)");
    ImGui::Separator();
    const ImVec2 avail = ImGui::GetContentRegionAvail();
    ImGui::InputTextMultiline("##manifest", &state.manifest_text, ImVec2(-1.0f, std::max(120.0f, avail.y - 8.0f)));
}

void draw_check_tab(AppState& state) {
    if (state.selected < 0) {
        ImGui::TextWrapped("Select a mod first.");
        return;
    }
    if (ImGui::Button("Run check (rmod_check.py)")) run_check(state);
    ImGui::SameLine();
    ImGui::TextDisabled("JSON wrapper: per-target errors/warnings; exit code preserved");
    ImGui::Separator();
    if (!state.check_ran) {
        ImGui::TextDisabled("Press Run check to validate manifest, API names, dependencies and files.");
        return;
    }
    if (!state.check_result.is_object()) {
        ImGui::TextColored(ImVec4(1.0f, 0.45f, 0.45f, 1.0f), "check failed to run; see log.");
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
    if (ImGui::Button("Run inspect (manifest + artifacts)")) run_inspect(state);
    ImGui::SameLine();
    ImGui::TextDisabled("Static only; never executes mod code");
    ImGui::Separator();
    if (!state.inspect_ran) {
        ImGui::TextDisabled("Press Run inspect to check mod.ini, Lua entry, WASM imports/exports and Native format/symbols.");
        return;
    }
    if (!state.inspect_result.is_object()) {
        ImGui::TextColored(ImVec4(1.0f, 0.45f, 0.45f, 1.0f), "inspect failed to run; see log.");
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

void draw_ui(AppState& state) {
    const ImGuiViewport* viewport = ImGui::GetMainViewport();
    ImGui::SetNextWindowPos(viewport->WorkPos);
    ImGui::SetNextWindowSize(viewport->WorkSize);
    ImGui::Begin("##rmworkbench-root", nullptr,
                 ImGuiWindowFlags_NoDecoration | ImGuiWindowFlags_NoMove | ImGuiWindowFlags_NoSavedSettings | ImGuiWindowFlags_NoBringToFrontOnFocus);

    ImGui::BeginChild("topbar", ImVec2(0, 96), true);
    ImGui::TextUnformatted("RM Workbench - MHGUXX-Relink Runtime Mods (RM API)");
    ImGui::SameLine();
    ImGui::TextDisabled("| %s", state.status.c_str());
    ImGui::SetNextItemWidth(360);
    ImGui::InputTextWithHint("##relink-path", "MHGUXX-Relink checkout", &state.bridge.relink);
    ImGui::SameLine();
    ImGui::SetNextItemWidth(300);
    ImGui::InputTextWithHint("##workspace-path", "workspace / runtime_mods / mod folder", &state.workspace);
    ImGui::SameLine();
    if (ImGui::Button("Reload")) {
        scan_mods(state);
        if (!state.bridge.relink.empty()) run_catalog(state, true);
    }
    ImGui::SameLine();
    if (ImGui::Button("Catalog")) {
        if (ensure_catalog(state)) append_log(state, "[catalog] refreshed");
    }
    if (ImGui::IsItemHovered()) ImGui::SetTooltip("Load the RM API catalog from the Relink checkout (rmtool catalog --json)");
    ImGui::EndChild();

    const ImVec2 avail = ImGui::GetContentRegionAvail();
    const float bottom_h = 124.0f;
    const float mid_h = std::max(160.0f, avail.y - bottom_h - 10.0f);

    ImGui::BeginChild("mods", ImVec2(310, mid_h), true);
    ImGui::SeparatorText("Mods");
    if (state.mods.empty()) {
        ImGui::TextWrapped("No mod.ini found. Enter a mod folder, runtime_mods folder or examples directory above and press Reload.");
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
        if (ImGui::BeginTabItem("Manifest")) {
            draw_manifest_tab(state);
            ImGui::EndTabItem();
        }
        if (ImGui::BeginTabItem("Check")) {
            draw_check_tab(state);
            ImGui::EndTabItem();
        }
        if (ImGui::BeginTabItem("Inspect")) {
            draw_inspect_tab(state);
            ImGui::EndTabItem();
        }
        if (ImGui::BeginTabItem("API Catalog")) {
            draw_catalog_items(state);
            ImGui::EndTabItem();
        }
        ImGui::EndTabBar();
    }
    ImGui::EndChild();

    ImGui::BeginChild("log", ImVec2(0, bottom_h), true);
    ImGui::SeparatorText("Log");
    ImGui::SameLine();
    if (ImGui::SmallButton("Clear")) state.log.clear();
    ImGui::SameLine();
    ImGui::TextDisabled("rmtool: %s | relink: %s", state.bridge.rmtool_root.c_str(), state.bridge.relink.c_str());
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
        "  --cjk-font PATH      optional TTF/OTF font for CJK glyphs (UI labels are English)\n"
        "  --self-test          headless check of catalog + inspect + check (no window; for CI)\n"
        "  --frames N           render N frames then exit (0 = until closed)\n"
        "  --screenshot PATH    save the first rendered frame as BMP (implies --frames 1 unless set)\n"
        "  --help               show this help\n");
}

}  // namespace

int main(int argc, char** argv) {
    AppState state;
    state.bridge.rmtool_root = rmwb::default_rmtool_root();
    state.bridge.python = rmwb::default_python();
    if (const char* env = std::getenv("MHGUXX_RELINK")) state.bridge.relink = env;
    if (const char* env = std::getenv("MHGUXX_MONSTER_PORTS")) state.bridge.ports = env;
    if (state.bridge.relink.empty() && !state.bridge.rmtool_root.empty()) {
        fs::path sibling = fs::path(state.bridge.rmtool_root).parent_path() / "MHGUXX-Relink";
        std::error_code ec;
        if (fs::is_directory(sibling, ec)) state.bridge.relink = sibling.string();
    }
    state.workspace = fs::current_path().string();
    bool self_test_mode = false;
    int frames = 0;
    std::string screenshot_path;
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
    ImGui::StyleColorsDark();
    ImGuiStyle& style = ImGui::GetStyle();
    style.WindowRounding = 4.0f;
    style.FrameRounding = 3.0f;
    style.Colors[ImGuiCol_WindowBg] = ImVec4(0.075f, 0.085f, 0.105f, 1.0f);
    style.Colors[ImGuiCol_ChildBg] = ImVec4(0.095f, 0.105f, 0.128f, 1.0f);
    style.Colors[ImGuiCol_Header] = ImVec4(0.18f, 0.31f, 0.42f, 0.85f);
    style.Colors[ImGuiCol_Button] = ImVec4(0.16f, 0.27f, 0.36f, 0.90f);
    style.Colors[ImGuiCol_ButtonHovered] = ImVec4(0.22f, 0.38f, 0.50f, 1.0f);
    style.Colors[ImGuiCol_TabSelected] = ImVec4(0.20f, 0.34f, 0.46f, 1.0f);
    if (!state.cjk_font.empty()) {
        fs::path font(state.cjk_font);
        std::error_code ec;
        if (fs::is_regular_file(font, ec)) {
            io.Fonts->AddFontFromFileTTF(font.string().c_str(), 17.0f, nullptr, io.Fonts->GetGlyphRangesChineseFull());
        }
    }
    if (io.Fonts->Fonts.empty()) io.Fonts->AddFontDefault();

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
    if (!state.bridge.relink.empty()) {
        std::error_code ec;
        if (fs::is_directory(state.bridge.relink, ec)) ensure_catalog(state);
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
        if (frames > 0 && frame >= frames) done = true;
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
