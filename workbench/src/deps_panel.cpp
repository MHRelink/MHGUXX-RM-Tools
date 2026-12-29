#include "deps_panel.h"

#include <algorithm>
#include <cctype>
#include <cstdio>
#include <initializer_list>
#include <string_view>
#include <unordered_map>
#include <utility>

#include "imgui.h"
#include "imgui_stdlib.h"

namespace rmwb {
namespace {
using nlohmann::json;
using Translator = DepsPanel::Translator;

const std::string& field(const json& item, const char* key) {
    return item.at(key).get_ref<const std::string&>();
}

// Validate the complete report once before allowing the UI to read it.
bool index_report(const json& data, int code, std::vector<std::size_t>& rows, std::size_t& disabled) {
    if (!data.is_object() || data.at("format") != 1 || data.at("ok") != (code == 0)) return false;
    for (auto key : {"order", "mods", "problems", "edges"})
        if (!data.at(key).is_array()) return false;
    for (const auto& problem : data.at("problems"))
        if (!problem.is_string()) return false;
    for (const auto& edge : data.at("edges")) {
        for (auto key : {"source", "target", "kind", "range", "status"})
            if (!edge.at(key).is_string()) return false;
        if (!edge.at("found").is_null() && !edge.at("found").is_string()) return false;
    }
    std::unordered_map<std::string, std::size_t> ready;
    std::vector<std::size_t> rest;
    const auto& mods = data.at("mods");
    for (std::size_t i = 0; i < mods.size(); ++i) {
        const auto& mod = mods[i];
        for (auto key : {"id", "directory", "version", "status"})
            if (!mod.at(key).is_string()) return false;
        if (!mod.at("enabled").is_boolean()) return false;
        if (!mod.at("enabled").get<bool>()) ++disabled;
        if (mod.at("status") == "ready") {
            if (!ready.emplace(field(mod, "id"), i).second) return false;
        } else rest.push_back(i);
    }
    for (const auto& name : data.at("order")) {
        if (!name.is_string()) return false;
        auto it = ready.find(name.get_ref<const std::string&>());
        if (it == ready.end()) return false;
        rows.push_back(it->second);
        ready.erase(it);
    }
    rows.insert(rows.end(), rest.begin(), rest.end());
    return ready.empty() && !rows.empty();
}

const char* label(const std::string& key, Translator tr) {
    static constexpr struct { const char *key, *en, *zh; } labels[] = {
        {"ready", "Ready", "依赖满足"}, {"disabled", "Disabled", "已停用"},
        {"blocked", "Blocked", "顺序受阻"}, {"invalid", "Invalid", "无效"},
        {"failed", "Failed", "依赖失败"}, {"ok", "OK", "满足"},
        {"absent", "Absent", "未安装"}, {"missing", "Missing", "缺失"},
        {"clear", "Clear", "无冲突"}, {"conflict", "Conflict", "冲突"},
        {"version-mismatch", "Version mismatch", "版本不符"}, {"invalid-range", "Bad range", "范围无效"},
        {"self", "Self-reference", "引用自身"}, {"ignored", "Ignored", "已忽略"},
        {"invalid-source", "Invalid source", "声明方无效"},
        {"after", "After", "晚于"}, {"before", "Before", "早于"},
        {"required", "Required", "必需"}, {"optional", "Optional", "可选"}
    };
    for (const auto& entry : labels)
        if (key == entry.key) return tr(entry.en, entry.zh);
    return key.c_str();
}

bool matches(std::string_view query, std::initializer_list<std::string_view> values) {
    if (query.empty()) return true;
    for (auto value : values) {
        auto it = std::search(value.begin(), value.end(), query.begin(), query.end(),
            [](unsigned char a, unsigned char b) { return std::tolower(a) == std::tolower(b); });
        if (it != value.end()) return true;
    }
    return false;
}

ImVec4 signal_color(bool good) {
    const bool dark = ImGui::GetStyleColorVec4(ImGuiCol_Text).x > 0.5f;
    if (good) return dark ? ImVec4(0.39f, 0.86f, 0.65f, 1) : ImVec4(0.02f, 0.39f, 0.27f, 1);
    return dark ? ImVec4(1, 0.62f, 0.50f, 1) : ImVec4(0.70f, 0.17f, 0.09f, 1);
}

void cell(const char* value, const char* tooltip = nullptr) {
    if (!ImGui::TableNextColumn()) return;
    const float width = ImGui::GetContentRegionAvail().x;
    ImGui::TextUnformatted(*value ? value : "-");
    if (ImGui::IsItemHovered() && (tooltip || ImGui::GetItemRectSize().x > width))
        ImGui::SetTooltip("%s", tooltip ? tooltip : value);
}

void status_cell(const std::string& status, Translator tr) {
    const bool good = status == "ready" || status == "ok" || status == "clear";
    const bool muted = status == "disabled" || status == "ignored" || status == "absent";
    ImGui::PushStyleColor(ImGuiCol_Text, muted ? ImGui::GetStyleColorVec4(ImGuiCol_TextDisabled) : signal_color(good));
    cell(label(status, tr));
    ImGui::PopStyleColor();
}

constexpr auto table_flags = ImGuiTableFlags_RowBg | ImGuiTableFlags_BordersInnerV |
                             ImGuiTableFlags_ScrollY | ImGuiTableFlags_Resizable;
}  // namespace

bool DepsPanel::report(const BridgeOptions& bridge, const std::vector<std::string>& mods) {
    paths = mods;
    rows.clear();
    disabled = 0;
    copied_until = 0;
    error.clear();
    data = nullptr;
    if (mods.empty()) {
        error = "No mod.ini files in the workspace.";
        return false;
    }
    // Pass all scanned folders, including nested projects, without discovering
    // additional siblings. A preflight with problems still returns valid JSON.
    std::vector<std::string> args = {"load-plan", "--json", "--"};
    args.insert(args.end(), mods.begin(), mods.end());
    int code = -1;
    json result;
    const bool parsed = run_rmtool_json(bridge, args, result, code, error);
    bool valid = false;
    if (parsed && (code == 0 || code == 1)) {
        try {
            valid = index_report(result, code, rows, disabled);
        } catch (const json::exception& exc) {
            error = exc.what();
        }
    }
    log += "[load-plan] " + std::to_string(mods.size()) + " mods (rc=" + std::to_string(code) + ")";
    if (!valid) {
        if (result.contains("error") && result.at("error").is_string()) error = field(result, "error");
        if (error.empty()) error = "Invalid dependency report from rmtool.";
        log += " " + error + "\n";
        return false;
    }
    log += " ready=" + std::to_string(result.at("order").size()) +
           " problems=" + std::to_string(result.at("problems").size()) + "\n";
    data = std::move(result);
    return true;
}

bool DepsPanel::self_test(const BridgeOptions& bridge, const std::vector<std::string>& mods) {
    if (!report(bridge, mods) || rows.size() != mods.size()) {
        std::fprintf(stderr, "dependency report self-test failed\n%s", log.c_str());
        return false;
    }
    return true;
}

std::size_t DepsPanel::mod_count() const {
    return rows.size();
}

std::size_t DepsPanel::ready_count() const {
    return data.is_object() && data.contains("order") && data["order"].is_array() ? data["order"].size() : 0;
}

std::size_t DepsPanel::edge_count() const {
    return data.is_object() && data.contains("edges") && data["edges"].is_array() ? data["edges"].size() : 0;
}

std::size_t DepsPanel::problem_count() const {
    return data.is_object() && data.contains("problems") && data["problems"].is_array() ? data["problems"].size() : 0;
}

void DepsPanel::draw_mods(float height, Translator tr) const {
    ImGui::SeparatorText(tr("Predicted load order", "预计加载顺序"));
    if (!ImGui::BeginTable("deps-mods", 4, table_flags, ImVec2(0, height))) return;
    ImGui::TableSetupScrollFreeze(0, 1);
    ImGui::TableSetupColumn("#", ImGuiTableColumnFlags_WidthFixed, 3 * ImGui::GetFontSize());
    ImGui::TableSetupColumn(tr("Mod ID", "模组 ID"), ImGuiTableColumnFlags_WidthStretch, 2.5f);
    ImGui::TableSetupColumn(tr("Version", "版本"), ImGuiTableColumnFlags_WidthStretch, 1.2f);
    ImGui::TableSetupColumn(tr("Status", "状态"), ImGuiTableColumnFlags_WidthStretch, 1.4f);
    ImGui::TableHeadersRow();
    std::size_t visible = 0;
    for (std::size_t i = 0; i < rows.size(); ++i) {
        const auto& mod = data.at("mods")[rows[i]];
        const auto& id = field(mod, "id");
        const auto& status = field(mod, "status");
        if (!matches(filter, {id, field(mod, "version"), status, label(status, tr)})) continue;
        ++visible;
        ImGui::TableNextRow();
        cell(i < data.at("order").size() ? std::to_string(i + 1).c_str() : "-");
        cell(id.c_str(), field(mod, "directory").c_str());
        cell(field(mod, "version").c_str());
        status_cell(status, tr);
    }
    ImGui::EndTable();
    if (!visible) ImGui::TextDisabled("%s", tr("No matching mods.", "没有匹配的模组。"));
}

void DepsPanel::draw_edges(float height, Translator tr) const {
    ImGui::SeparatorText(tr("Declared dependencies and constraints", "依赖、冲突与顺序声明"));
    if (data.at("edges").empty()) {
        ImGui::TextDisabled("%s", tr("No declarations in enabled mods.", "已启用模组没有相关声明。"));
        return;
    }
    if (!ImGui::BeginTable("deps-edges", 6, table_flags, ImVec2(0, height))) return;
    ImGui::TableSetupScrollFreeze(0, 1);
    ImGui::TableSetupColumn(tr("From", "声明方"), ImGuiTableColumnFlags_WidthStretch, 1.6f);
    ImGui::TableSetupColumn(tr("Relation", "关系"), ImGuiTableColumnFlags_WidthStretch, 1.0f);
    ImGui::TableSetupColumn(tr("Target", "目标"), ImGuiTableColumnFlags_WidthStretch, 1.6f);
    ImGui::TableSetupColumn(tr("Range", "版本范围"), ImGuiTableColumnFlags_WidthStretch, 1.6f);
    ImGui::TableSetupColumn(tr("Found", "实际版本"), ImGuiTableColumnFlags_WidthStretch, 1.1f);
    ImGui::TableSetupColumn(tr("Status", "状态"), ImGuiTableColumnFlags_WidthStretch, 1.45f);
    ImGui::TableHeadersRow();
    std::size_t visible = 0;
    for (const auto& edge : data.at("edges")) {
        const auto& kind = field(edge, "kind");
        const auto& status = field(edge, "status");
        const char* found = edge.at("found").is_string() ? field(edge, "found").c_str() : "-";
        if (!matches(filter, {field(edge, "source"), field(edge, "target"), field(edge, "range"), found,
                              kind, label(kind, tr), status, label(status, tr)})) continue;
        ++visible;
        ImGui::TableNextRow();
        cell(field(edge, "source").c_str());
        cell(label(kind, tr));
        cell(field(edge, "target").c_str());
        cell(field(edge, "range").c_str());
        cell(found);
        status_cell(status, tr);
    }
    ImGui::EndTable();
    if (!visible) ImGui::TextDisabled("%s", tr("No matching declarations.", "没有匹配的声明。"));
}

void DepsPanel::draw(const BridgeOptions& bridge, const std::vector<std::string>& mods, Translator tr) {
    if ((!data.is_null() || !error.empty()) && paths != mods)
        *this = DepsPanel{};
    const bool unavailable = mods.empty();
    ImGui::BeginDisabled(unavailable);
    if (ImGui::Button(tr("Check workspace", "检查工作区"))) report(bridge, mods);
    if (ImGui::IsItemHovered())
        ImGui::SetTooltip("%s", tr("Preflight saved mod.ini and enabled.txt files. No mod code runs.",
                                   "按已保存的 mod.ini 和 enabled.txt 静态预检，不运行模组代码。"));
    ImGui::EndDisabled();
    if (unavailable) {
        ImGui::TextWrapped("%s", tr("Load a workspace with mod.ini files.",
                                   "请加载包含 mod.ini 的工作区。"));
        return;
    }
    if (data.is_null()) {
        if (!error.empty()) ImGui::TextWrapped("%s  %s", tr("Check failed", "检查失败"), error.c_str());
        ImGui::TextWrapped(tr("Check all %zu scanned mods using saved mod.ini and enabled.txt files. No mods will run.",
                              "将按磁盘上的 mod.ini 和 enabled.txt 检查工作区内的 %zu 个模组，不运行模组代码。"),
                           mods.size());
        return;
    }
    ImGui::SameLine();
    if (ImGui::Button(tr("Copy JSON", "复制 JSON"))) {
        ImGui::SetClipboardText(data.dump(2).c_str());
        copied_until = ImGui::GetTime() + 1.5;
    }
    if (ImGui::GetTime() < copied_until) ImGui::SetTooltip("%s", tr("Full report copied", "已复制完整报告"));
    if (ImGui::GetContentRegionAvail().x > 390.0f) ImGui::SameLine();
    ImGui::SetNextItemWidth(-1.0f);
    ImGui::InputTextWithHint("##deps-filter", tr("Filter by mod, version or status", "按模组、版本或状态筛选"), &filter);

    const auto& problems = data.at("problems");
    ImGui::TextColored(signal_color(problems.empty()), tr("%zu issues", "%zu 项问题"), problems.size());
    ImGui::SameLine();
    ImGui::Text(tr("  %zu mods    %zu ready    %zu disabled    %zu declarations",
                   "  共 %zu 个模组    %zu 个依赖满足    %zu 个停用    %zu 条声明"),
                rows.size(), data.at("order").size(), disabled, data.at("edges").size());
    const float line = ImGui::GetTextLineHeightWithSpacing();
    if (!problems.empty()) {
        const float height = (1.0f + static_cast<float>(std::min<std::size_t>(3, problems.size()))) * line;
        ImGui::BeginChild("deps-problems", ImVec2(0, height), ImGuiChildFlags_Borders);
        bool visible = false;
        for (const auto& issue : problems) {
            const auto& message = issue.get_ref<const std::string&>();
            if (!matches(filter, {message})) continue;
            ImGui::TextWrapped("%s", message.c_str());
            visible = true;
        }
        if (!visible) ImGui::TextDisabled("%s", tr("No matching issues.", "没有匹配的问题。"));
        ImGui::EndChild();
    }
    const float room = ImGui::GetContentRegionAvail().y - 3.0f * line;
    const float edge_height = data.at("edges").empty() ? line : std::clamp(
        (1.5f + static_cast<float>(data.at("edges").size())) * line, 3.5f * line, std::max(3.5f * line, room * 0.45f));
    draw_mods(std::max(4.0f * line, room - edge_height), tr);
    draw_edges(edge_height, tr);
}

}  // namespace rmwb
