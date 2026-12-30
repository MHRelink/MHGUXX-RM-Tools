#include "locale_panel.h"

#include <cstdio>
#include <filesystem>

#include "imgui.h"
#include "ui_theme.h"

namespace rmwb {
namespace fs = std::filesystem;
using nlohmann::json;

namespace {

std::string join(const json& list) {
    std::string text;
    for (const auto& key : list) {
        if (!text.empty()) text += ", ";
        text += key.get_ref<const std::string&>();
    }
    return text;
}

}  // namespace

std::string LocalePanel::targets() const {
    std::string result;
    for (size_t i = 0; i < selected.size(); ++i) {
        if (!selected[i] || i == static_cast<size_t>(reference)) continue;
        if (!result.empty()) result += ',';
        result += codes[i];
    }
    return result;
}

bool LocalePanel::query(const BridgeOptions& bridge, const std::string& mod, Action action) {
    const bool inspect = action == Action::Report;
    const bool write = action == Action::Write;
    std::vector<std::string> args = {"locale", inspect ? "report" : "fill", mod, "--json",
                                     inspect ? "--ref" : "--from", codes[reference]};
    const std::string languages = targets();
    if (!languages.empty()) {
        args.push_back(inspect ? "--langs" : "--to");
        args.push_back(languages);
    }
    if (!inspect) {
        if (create && !languages.empty()) args.push_back("--create");
        if (replace_empty) args.push_back("--replace-empty");
        if (write) args.push_back("--write");
    }
    json result;
    int code = -1;
    error.clear();
    const bool parsed = run_rmtool_json(bridge, args, result, code, error);
    const std::string command = inspect ? "report" : (write ? "fill" : "preview");
    log += "[locale " + command + "] " + mod + " (rc=" + std::to_string(code) + ")\n";
    // A report with missing translations has rc=1 and is still a valid report.
    if (!parsed || (code != 0 && !(inspect && code == 1)) || !result.is_object() ||
        !result[inspect ? "files" : "changes"].is_object() ||
        (!inspect && (result["write"] != write || result["ok"] != true))) {
        if (error.empty()) {
            if (result.contains("errors") && result["errors"].is_array()) error = join(result["errors"]);
            if (error.empty()) error = result.dump();
        }
        log += error + "\n";
        if (inspect) findings = nullptr;
        else plan = nullptr;
        return false;
    }
    if (inspect) findings = std::move(result);
    else plan = std::move(result);
    return true;
}

bool LocalePanel::report(const BridgeOptions& bridge, const std::string& mod) {
    plan = nullptr;
    return query(bridge, mod, Action::Report);
}

size_t LocalePanel::change_count() const {
    if (plan.is_null() || plan.at("write") == true) return 0;
    size_t count = 0;
    for (const auto& item : plan.at("changes")) {
        count += item.at("added").size();
        if (item.contains("replaced")) count += item.at("replaced").size();
    }
    return count;
}

bool LocalePanel::apply(const BridgeOptions& bridge, const std::string& mod, Translator tr) {
    if (!change_count()) return false;
    // Files may have changed outside the editor while the dialog was open.
    const json approved = plan;
    if (!query(bridge, mod, Action::Preview)) return false;
    if (plan != approved) {
        error = tr("The list of changes has changed. Review the new preview before applying.",
                   "文件改动清单已变化，请核对新预览后再确认。");
        findings = nullptr;
        return false;
    }
    findings = nullptr;
    if (!query(bridge, mod, Action::Write)) return false;
    query(bridge, mod, Action::Report);
    return true;
}

bool LocalePanel::self_test(const BridgeOptions& bridge, const std::string& mod) {
    // Exercise a missing OR present target without creating files, even when
    // running against the SDK examples in a read-only checkout.
    *this = LocalePanel{};
    selected[4] = true;  // ja
    create = true;
    replace_empty = true;
    std::error_code ec;
    const auto file = fs::u8path(mod) / "locales" / "ja.ini";
    const bool existed = fs::exists(file, ec);
    const auto before = existed ? fs::last_write_time(file, ec) : fs::file_time_type{};
    if (ec || !report(bridge, mod) || !findings["files"].contains("en") ||
        !query(bridge, mod, Action::Preview) || !plan["changes"].contains("ja") ||
        plan["changed"] != false || plan["create"] != true ||
        fs::exists(file, ec) != existed || (existed && fs::last_write_time(file, ec) != before) || ec) {
        std::fprintf(stderr, "locale self-test failed for %s (requires locales/en.ini)\n%s",
                     mod.c_str(), log.c_str());
        return false;
    }
    std::printf("locale self-test OK: languages=%zu preview=%zu write=false\n",
                findings["files"].size(), change_count());
    return true;
}

void LocalePanel::draw_findings(Translator tr) const {
    if (findings.is_null()) return;
    ui::section(tr("Language report", "语言报告"), "rmtool locale report");
    ImGui::Text(tr("Reference: %s.ini   Keys: %d   Languages: %zu", "参考文件 %s.ini    键数 %d    已有语言 %zu"),
                codes[reference], findings.value("key_count", 0), findings.at("files").size());
    if (ImGui::BeginTable("language-report", 7, ImGuiTableFlags_BordersInnerV | ImGuiTableFlags_RowBg |
                                             ImGuiTableFlags_SizingStretchSame)) {
        for (const auto* column : {tr("File", "文件"), tr("Keys", "键数"), tr("Missing", "缺失"),
                                  tr("Extra", "多余"), tr("Empty", "空值"), tr("Duplicates", "重复"),
                                  tr("Parse errors", "解析错误")}) ImGui::TableSetupColumn(column);
        ImGui::TableHeadersRow();
        for (const auto& entry : findings.at("files").items()) {
            const auto& file = entry.value();
            ImGui::TableNextRow();
            ImGui::TableNextColumn();
            ImGui::Text("%s.ini", entry.key().c_str());
            ImGui::TableNextColumn();
            ImGui::Text("%d", file.value("keys", 0));
            for (const auto* name : {"missing", "extra", "empty", "duplicates", "parse_errors"}) {
                ImGui::TableNextColumn();
                const auto& keys = file.at(name);
                if (keys.empty()) ImGui::TextDisabled("0");
                else {
                    ImGui::Text("%zu", keys.size());
                    if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", join(keys).c_str());
                }
            }
        }
        ImGui::EndTable();
    }
    for (const auto& e : findings.at("errors")) {
        ImGui::PushStyleColor(ImGuiCol_Text, ui::g_pal.err);
        ImGui::TextWrapped("%s  %s", tr("Error", "错误"), e.get_ref<const std::string&>().c_str());
        ImGui::PopStyleColor();
    }
    for (const auto& e : findings.at("warnings")) {
        ImGui::PushStyleColor(ImGuiCol_Text, ui::g_pal.warn);
        ImGui::TextWrapped("%s  %s", tr("Warning", "警告"), e.get_ref<const std::string&>().c_str());
        ImGui::PopStyleColor();
    }
    if (findings.value("ok", false))
        ui::pill(tr("No blocking issues found", "未发现阻塞问题"), ui::g_pal.ok, true);
}

void LocalePanel::draw_plan(Translator tr) const {
    if (plan.is_null()) return;
    const bool written = plan.at("write") == true;
    ui::section(written ? tr("Applied changes", "写入结果") : tr("Preview (read only)", "补齐预览（只读）"), written ? "rmtool locale fill --write" : "rmtool locale fill --dry-run");
    if (plan.at("changes").empty()) {
        ImGui::TextWrapped("%s", tr("Select a target and enable creation to add a new language.",
                                    "请选择目标语言并启用新建文件。"));
    }
    if (plan.contains("values") && !plan.at("values").empty() &&
        ImGui::TreeNode(tr("Reference values", "查看填入的参考文本"))) {
        for (const auto& pair : plan.at("values").items())
            ImGui::TextWrapped("%s = %s", pair.key().c_str(), pair.value().get_ref<const std::string&>().c_str());
        ImGui::TreePop();
    }
    for (const auto& entry : plan.at("changes").items()) {
        const auto& file = entry.value();
        const char* status;
        if (file.at("status") == "skipped-missing") status = tr("Skipped (file missing)", "已跳过，文件不存在");
        else if (file.at("status") == "clean") status = tr("No changes", "无需改动");
        else if (file.value("created", false)) status = written ? tr("Created", "已新建") : tr("Will create", "将新建");
        else status = written ? tr("Updated", "已更新") : tr("Will update", "将更新");
        ImGui::Text("%s.ini   %s", entry.key().c_str(), status);
        if (!file.at("added").empty())
            ImGui::TextWrapped("    %s  %s", tr("Add", "补齐"), join(file.at("added")).c_str());
        if (file.contains("replaced") && !file.at("replaced").empty())
            ImGui::TextWrapped("    %s  %s", tr("Replace empty", "替换空值"), join(file.at("replaced")).c_str());
    }
}

bool LocalePanel::draw(const BridgeOptions& bridge, const std::string& mod, bool unsaved_locale, Translator tr) {
    bool written = false;
    ui::path_caption(mod, tr("Selected mod: ", "当前模组: "));
    ImGui::AlignTextToFramePadding();
    ImGui::TextUnformatted(tr("Reference", "参考语言"));
    ImGui::SameLine();
    ImGui::SetNextItemWidth(85);
    bool edited = ImGui::Combo("##locale-ref", &reference, codes, IM_ARRAYSIZE(codes));
    selected[reference] = false;
    ImGui::SameLine();
    ImGui::TextUnformatted(tr("Targets", "目标语言"));
    for (size_t i = 0; i < selected.size(); ++i) {
        if (i == static_cast<size_t>(reference)) continue;
        if (ImGui::GetWindowPos().x + ImGui::GetWindowWidth() - ImGui::GetItemRectMax().x > 80)
            ImGui::SameLine();
        edited |= ImGui::Checkbox(codes[i], &selected[i]);
    }
    ImGui::TextWrapped("%s", tr("Reports cover all files. With no targets selected, fill uses existing languages.",
                                "报告会检查所有语言文件。未选择目标时，只补齐已有的其他语言。"));
    const bool no_targets = targets().empty();
    if (no_targets) create = false;
    ImGui::BeginDisabled(no_targets);
    edited |= ImGui::Checkbox(tr("Create missing files", "新建缺失的语言文件"), &create);
    ImGui::EndDisabled();
    ImGui::SameLine();
    edited |= ImGui::Checkbox(tr("Replace empty values", "替换已有空值"), &replace_empty);
    if (edited) {
        plan = nullptr;
        findings = nullptr;
        error.clear();
    }
    const float bh = ImGui::GetFrameHeight();
    const char* run_label = tr("Run report", "检查语言文件");
    const char* preview_label = tr("Preview fill", "预览补齐");
    const char* apply_label = tr("Apply preview...", "写入预览内容...");
    if (ui::primary_button(run_label, ImVec2(ui::button_width(run_label), bh))) report(bridge, mod);
    ImGui::SameLine(0.0f, 8.0f);
    if (ui::secondary_button(preview_label, ImVec2(ui::button_width(preview_label), bh))) query(bridge, mod, Action::Preview);
    ImGui::SameLine(0.0f, 8.0f);
    const size_t count = change_count();
    const auto* title = tr("Confirm locale changes", "确认修改语言文件");
    ImGui::BeginDisabled(!count || unsaved_locale);
    if (ui::primary_button(apply_label, ImVec2(ui::button_width(apply_label), bh))) ImGui::OpenPopup(title);
    ImGui::EndDisabled();
    if (ImGui::IsItemHovered(ImGuiHoveredFlags_AllowWhenDisabled)) {
        ImGui::SetTooltip("%s", (!count || unsaved_locale)
                                  ? tr("Run Preview fill first and save/reload pending locale edits", "请先「预览补齐」并保存/重读未保存的语言文件修改")
                                  : tr("Review the preview in the confirmation dialog, then write the locale files", "在确认弹窗中核对预览后再写入语言文件"));
    }
    if (unsaved_locale)
        ImGui::TextWrapped("%s", tr("Save or reload the edited locale in Files before applying.",
                                    "请先在源码页保存或重读正在编辑的语言文件。"));
    if (ImGui::BeginPopupModal(title, nullptr, ImGuiWindowFlags_AlwaysAutoResize)) {
        ImGui::PushTextWrapPos(460.0f);
        ImGui::TextWrapped("%s", mod.c_str());
        ImGui::TextWrapped(tr("Copy values from %s.ini to %s (%zu changes)? Review and translate them afterwards.",
                              "将从 %s.ini 复制到 %s，共修改 %zu 个值。写入后仍需检查和翻译。"),
                           codes[reference], targets().empty() ? tr("existing languages", "已有语言") : targets().c_str(), count);
        ImGui::PopTextWrapPos();
        if (ui::secondary_button(tr("Cancel", "取消"))) ImGui::CloseCurrentPopup();
        ImGui::SameLine();
        ImGui::BeginDisabled(!count || unsaved_locale);
        if (ui::primary_button(tr("Write files", "确认写入"))) {
            written = apply(bridge, mod, tr);
            ImGui::CloseCurrentPopup();
        }
        ImGui::EndDisabled();
        ImGui::EndPopup();
    }
    if (!error.empty()) {
        ImGui::PushStyleColor(ImGuiCol_Text, ui::g_pal.err);
        ImGui::TextWrapped("%s  %s", tr("Error", "错误"), error.c_str());
        ImGui::PopStyleColor();
    }
    if (findings.is_null() && plan.is_null() && error.empty()) {
        ui::empty_state(tr("Not run yet", "尚未检查语言文件"),
                        tr("Pick the reference/target languages and press Run report to inspect locales/*.ini, or Preview fill to see proposed additions without writing.",
                           "选择参考/目标语言后点击「检查语言文件」检查 locales/*.ini，或点击「预览补齐」查看待补键（不写文件）。"));
    }
    draw_plan(tr);
    draw_findings(tr);
    return written;
}

}  // namespace rmwb
