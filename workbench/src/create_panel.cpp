#include "create_panel.h"

#include <algorithm>
#include <cstdio>
#include <filesystem>

#include "imgui.h"
#include "imgui_stdlib.h"
#include "ui_theme.h"

namespace rmwb {
namespace fs = std::filesystem;
using nlohmann::json;

namespace {

std::string absolute_path(const std::string& value) {
    std::error_code ec;
    const auto path = fs::absolute(fs::u8path(value), ec);
    return ec ? value : path.u8string();
}

void path_input(const char* title, std::string& path, const CreatePanel::Picker& pick, CreatePanel::Translator tr) {
    ImGui::PushID(title);
    ImGui::TextUnformatted(title);
    const char* browse = tr("Browse...", "浏览...");
    const auto& style = ImGui::GetStyle();
    ImGui::SetNextItemWidth(-ImGui::CalcTextSize(browse).x - 2 * style.FramePadding.x - style.ItemSpacing.x);
    ImGui::InputText("##path", &path);
    ImGui::SameLine();
    if (ImGui::Button(browse)) pick();
    ImGui::PopID();
}

}  // namespace

void CreatePanel::reset_result() {
    created.clear();
    diagnostics.clear();
    registrations = nullptr;
}

bool CreatePanel::load_gallery(const BridgeOptions& bridge) {
    loaded = true;
    source = bridge.relink;
    gallery_error.clear();
    reset_result();
    const std::string previous = starters.empty() ? "" : starters[selected].name;
    starters.clear();
    selected = 0;
    json catalog;
    int code = -1;
    if (!run_rmtool_json(bridge, {"templates", "--json"}, catalog, code, gallery_error) || code != 0) {
        if (gallery_error.empty()) gallery_error = catalog.dump();
    } else {
        try {
            for (const auto& row : catalog.at("templates")) {
                const auto en = row.at("description").get<std::string>();
                starters.push_back({row.at("name").get<std::string>(), row.at("kind").get<std::string>(),
                                    en, row.value("description_zh", en), row.at("available").get<bool>(),
                                    row.at("missing").get<std::vector<std::string>>()});
            }
            if (starters.empty()) gallery_error = "rmtool templates: empty catalog";
        } catch (const json::exception& exc) {
            starters.clear();
            gallery_error = exc.what();
        }
    }
    if (!gallery_error.empty()) {
        log += "[templates] " + gallery_error + "\n";
        return false;
    }
    for (size_t i = 0; i < starters.size(); ++i) {
        if (!starters[selected].available && starters[i].available) selected = i;
        if (starters[i].name == previous) {
            selected = i;
            break;
        }
    }
    return true;
}

std::vector<std::string> CreatePanel::new_args(const BridgeOptions& bridge, const std::string& dest) const {
    std::vector<std::string> args;
    if (!bridge.relink.empty()) args = {"--relink", bridge.relink};
    args.insert(args.end(), {"new", mod_id, "--template", starters.at(selected).name, "--dest", absolute_path(dest)});
    if (!name.empty()) args.push_back("--name=" + name);
    if (!author.empty()) args.push_back("--author=" + author);
    if (!description.empty()) args.push_back("--description=" + description);
    return args;
}

std::vector<std::string> CreatePanel::batch_args(const std::string& dest) const {
    return {"content", "batch", absolute_path(spec), "--out", absolute_path(dest), "--json"};
}

bool CreatePanel::self_test(const BridgeOptions& bridge) {
    // Exercise only the read-only CLI and argument construction. In particular,
    // never run new or batch against a workspace supplied to --self-test.
    if (!load_gallery(bridge)) {
        std::fprintf(stderr, "templates: %s\n", gallery_error.c_str());
        return false;
    }
    CreatePanel sample = *this;
    sample.spec = "input directory/kit.json";
    sample.name = "Test Kit";
    const auto starter = sample.new_args(bridge, "output directory");
    const auto batch = sample.batch_args("output directory");
    return starter.back() == "--name=Test Kit" &&
           std::find(starter.begin(), starter.end(), starters[selected].name) != starter.end() &&
           batch[2] == absolute_path(sample.spec) && batch[4] == absolute_path("output directory") &&
           batch.back() == "--json";
}

std::size_t CreatePanel::template_count() const {
    return starters.size();
}

std::size_t CreatePanel::available_template_count() const {
    std::size_t count = 0;
    for (const auto& starter : starters) {
        if (starter.available) ++count;
    }
    return count;
}

bool CreatePanel::create_mod(const BridgeOptions& bridge, const std::string& dest) {
    reset_result();
    int code = -1;
    std::string output;
    if (run_rmtool(bridge, new_args(bridge, dest), output, code, diagnostics)) {
        if (code == 0) created = (fs::u8path(absolute_path(dest)) / fs::u8path(mod_id)).u8string();
        else diagnostics = output.empty() ? "rmtool new: exit " + std::to_string(code) : output;
    }
    log += "[new] " + mod_id + " (rc=" + std::to_string(code) + ")\n" +
           (created.empty() ? diagnostics : output) + "\n";
    return !created.empty();
}

bool CreatePanel::build_batch(const BridgeOptions& bridge, const std::string& dest) {
    reset_result();
    json result;
    int code = -1;
    std::string check;
    if (run_rmtool_json(bridge, batch_args(dest), result, code, diagnostics)) {
        try {
            if (result.contains("check")) {
                const auto& sdk = result.at("check");
                check = sdk.value("stdout", "") + sdk.value("stderr", "");
            }
            if (code == 0 && result.at("ok") == true && result.at("entries").is_array()) {
                created = result.at("output").get<std::string>();
                registrations = std::move(result.at("entries"));
            } else {
                diagnostics = result.value("error", check.empty() ? result.dump() : check);
            }
        } catch (const json::exception& exc) {
            diagnostics = exc.what();
        }
    }
    log += "[content batch] " + spec + " (rc=" + std::to_string(code) + ")\n" +
           (created.empty() ? diagnostics : check) + "\n";
    return !created.empty();
}

void CreatePanel::destination(std::string& dest, Translator tr, const Picker& pick_dest) {
    path_input(tr("Output folder", "输出目录"), dest, pick_dest, tr);
    if (last_dest != dest) {
        last_dest = dest;
        reset_result();
    }
}

void CreatePanel::show_result(Translator tr) const {
    if (!diagnostics.empty()) {
        ui::section(tr("Creation failed", "生成失败"));
        ImGui::PushStyleColor(ImGuiCol_Text, ui::g_pal.err);
        ImGui::TextWrapped("%s", diagnostics.c_str());
        ImGui::PopStyleColor();
    }
    if (created.empty()) return;
    ui::section(tr("Created", "已生成"));
    {
        const char* copy_label = tr("Copy path", "复制路径");
        if (ui::secondary_button(copy_label, ImVec2(ui::button_width(copy_label), ImGui::GetFrameHeight()))) ImGui::SetClipboardText(created.c_str());
        if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", tr("Copy the created mod path", "复制已生成模组目录路径"));
    }
    ui::push_font(ui::mono_font());
    ImGui::TextWrapped("%s", created.c_str());
    ui::pop_font(ui::mono_font());
    if (!registrations.is_array()) return;
    ui::pill((std::to_string(registrations.size()) + tr(" registrations passed the SDK check", " 条声明已通过 SDK 检查")).c_str(), ui::g_pal.ok, true);
    if (ImGui::BeginTable("batch-entries", 3, ImGuiTableFlags_RowBg | ImGuiTableFlags_ScrollY,
                          ImVec2(0, ImGui::GetTextLineHeightWithSpacing() * 7))) {
        ImGui::TableSetupScrollFreeze(0, 1);
        ImGui::TableSetupColumn(tr("Type", "类型"), ImGuiTableColumnFlags_WidthFixed, 100);
        ImGui::TableSetupColumn(tr("Native ID", "游戏原生 ID"), ImGuiTableColumnFlags_WidthFixed, 135);
        ImGui::TableSetupColumn(tr("Content key", "内容键"));
        ImGui::TableHeadersRow();
        for (const auto& item : registrations) {
            ImGui::TableNextColumn();
            ImGui::TextUnformatted(item.value("type", "").c_str());
            ImGui::TableNextColumn();
            ImGui::Text("%d", item.value("id", 0));
            if (item.contains("part")) {
                ImGui::SameLine();
                ImGui::TextDisabled(tr("part %d", "部位 %d"), item.value("part", 0));
            }
            ImGui::TableNextColumn();
            ImGui::TextUnformatted(item.value("content_key", "").c_str());
        }
        ImGui::EndTable();
    }
}

bool CreatePanel::draw_templates(const BridgeOptions& bridge, std::string& dest, Translator tr, const Picker& pick_dest) {
    bool success = false;
    if (batch_page) reset_result();
    batch_page = false;
    {
        const char* refresh_label = tr("Refresh templates", "刷新模板");
        if (ui::secondary_button(refresh_label, ImVec2(ui::button_width(refresh_label), ImGui::GetFrameHeight())) || !loaded) load_gallery(bridge);
        if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", tr("Load `rmtool templates --json` from the Relink checkout", "从 Relink 检出加载 `rmtool templates --json`"));
    }
    ImGui::SameLine();
    if (source != bridge.relink) {
        reset_result();
        ImGui::TextWrapped("%s", tr("The SDK path changed. Refresh templates to continue.", "SDK 路径已变化，请刷新模板。"));
        return false;
    }
    if (!gallery_error.empty()) {
        ImGui::PushStyleColor(ImGuiCol_Text, ui::g_pal.err);
        ImGui::TextWrapped("%s", gallery_error.c_str());
        ImGui::PopStyleColor();
        return false;
    }
    const auto ready = std::count_if(starters.begin(), starters.end(), [](const Starter& s) { return s.available; });
    ImGui::TextDisabled(tr("%zu of %zu templates ready", "共 %zu 个可用模板，总计 %zu 个"), size_t(ready), starters.size());
    const float width = ImGui::GetContentRegionAvail().x;
    const bool wide = width >= 720;
    const float height = (wide ? 17 : 8) * ImGui::GetTextLineHeightWithSpacing();
    if (ImGui::BeginTable("starters", 3, ImGuiTableFlags_RowBg | ImGuiTableFlags_ScrollY,
                          ImVec2(wide ? width * 0.48f : 0, height))) {
        ImGui::TableSetupScrollFreeze(0, 1);
        ImGui::TableSetupColumn(tr("Template", "模板"));
        ImGui::TableSetupColumn(tr("Kind", "类型"), ImGuiTableColumnFlags_WidthFixed, 68);
        ImGui::TableSetupColumn(tr("Status", "状态"), ImGuiTableColumnFlags_WidthFixed, 98);
        ImGui::TableHeadersRow();
        for (size_t i = 0; i < starters.size(); ++i) {
            const auto& row = starters[i];
            ImGui::TableNextColumn();
            if (ImGui::Selectable(row.name.c_str(), i == selected, ImGuiSelectableFlags_SpanAllColumns)) {
                selected = i;
                reset_result();
            }
            ImGui::TableNextColumn();
            ImGui::TextUnformatted(row.kind.c_str());
            ImGui::TableNextColumn();
            if (row.available) {
                ImGui::TextColored(ui::g_pal.ok, "%s", tr("Ready", "可用"));
            } else {
                ImGui::TextColored(ui::g_pal.warn, "%s", tr("Missing files", "缺少文件"));
            }
        }
        ImGui::EndTable();
    }
    if (wide) ImGui::SameLine();
    ImGui::BeginGroup();
    const auto& starter = starters[selected];
    ui::section(starter.name.c_str());
    ImGui::TextWrapped("%s", tr(starter.description.c_str(), starter.description_zh.c_str()));
    if (!starter.available) {
        ImGui::PushStyleColor(ImGuiCol_Text, ui::g_pal.warn);
        ImGui::TextWrapped("%s", tr("Missing SDK files", "缺少以下 SDK 文件"));
        ImGui::PopStyleColor();
        for (const auto& file : starter.missing) ImGui::TextWrapped("%s", file.c_str());
    } else {
        ImGui::TextUnformatted(tr("Mod ID", "模组 ID"));
        ImGui::PushItemWidth(-1);
        if (ImGui::InputText("##mod-id", &mod_id)) reset_result();
        if (ImGui::InputTextWithHint("##mod-name", tr("Display name (optional)", "显示名称（可选）"), &name)) reset_result();
        if (ImGui::InputTextWithHint("##mod-author", tr("Author (optional)", "作者（可选）"), &author)) reset_result();
        if (ImGui::InputTextWithHint("##mod-desc", tr("Description (optional)", "描述（可选）"), &description)) reset_result();
        ImGui::PopItemWidth();
        destination(dest, tr, pick_dest);
        ImGui::BeginDisabled(mod_id.empty() || dest.empty());
        const char* create_label = tr("Create mod", "新建模组");
        if (ui::primary_button(create_label, ImVec2(ui::button_width(create_label), ImGui::GetFrameHeight()))) success = create_mod(bridge, dest);
        ImGui::EndDisabled();
        if (ImGui::IsItemHovered(ImGuiHoveredFlags_AllowWhenDisabled)) ImGui::SetTooltip("%s", tr("Copy the template and run the SDK check; nothing is written until this succeeds", "复制模板并运行 SDK 检查；成功后才写入输出目录"));
        ImGui::TextWrapped("%s / %s", dest.c_str(), mod_id.c_str());
    }
    ImGui::EndGroup();
    show_result(tr);
    return success;
}

void CreatePanel::preview_file(Translator tr) {
    const auto file = fs::u8path(spec);
    std::error_code ec;
    constexpr size_t limit = 64 * 1024;
    if (!fs::is_regular_file(file, ec)) preview = tr("Choose a JSON file.", "请选择 JSON 文件。");
    else if (fs::file_size(file, ec) > limit || ec)
        preview = tr("File unavailable or larger than 64 KiB. Build still reads the full file.",
                     "文件不可读或大于 64 KiB，生成时会读取完整文件。");
    else {
        preview = read_file_tail(spec, limit);
        if (preview.compare(0, 3, "\xef\xbb\xbf") == 0) preview.erase(0, 3);
        if (preview.empty()) preview = tr("Empty or unreadable file.", "文件为空或无法读取。");
    }
}

bool CreatePanel::draw_batch(const BridgeOptions& bridge, std::string& dest, Translator tr,
                             const Picker& pick_dest, const Picker& pick_spec) {
    bool success = false;
    if (!batch_page) reset_result();
    batch_page = true;
    // Only a file supplied at startup (--batch SPEC) is previewed automatically.
    // Never read incomplete paths while the user is typing.
    const bool preload = first_batch_view && !spec.empty();
    first_batch_view = false;
    ImGui::TextWrapped("%s", tr("Build a single Lua mod with items, armor, weapons and styles. The SDK checks it before it is saved.",
                                 "将物品、防具和武器合并为一个 Lua 模组，通过 SDK 检查后才写入输出目录。"));
    path_input(tr("JSON specification", "JSON 清单"), spec, pick_spec, tr);
    const bool example = ui::secondary_button(tr("Use example", "使用示例"), ImVec2(ui::button_width(tr("Use example", "使用示例")), ImGui::GetFrameHeight()));
    if (example) spec = (fs::u8path(bridge.rmtool_root) / "examples" / "workshop-kit.json").u8string();
    if (spec != last_spec) {
        preview.clear();
        reset_result();
        last_spec = spec;
    }
    ImGui::SameLine();
    ImGui::BeginDisabled(spec.empty());
    const char* preview_label = tr("Preview JSON", "预览 JSON");
    if (ui::secondary_button(preview_label, ImVec2(ui::button_width(preview_label), ImGui::GetFrameHeight())) || example || preload) preview_file(tr);
    ImGui::EndDisabled();
    destination(dest, tr, pick_dest);
    ImGui::BeginDisabled(spec.empty() || dest.empty());
    const char* build_label = tr("Build content mod", "生成内容模组");
    if (ui::primary_button(build_label, ImVec2(ui::button_width(build_label), ImGui::GetFrameHeight()))) {
        preview.clear();
        success = build_batch(bridge, dest);
    }
    ImGui::EndDisabled();
    ImGui::SameLine();
    ImGui::TextWrapped("%s", tr("The file is read again on build. Existing mod folders are preserved.",
                               "生成时重新读取清单，保留已有模组目录。"));
    if (!preview.empty()) {
        ui::box_begin("json-preview", ImGui::GetTextLineHeightWithSpacing() * 11, ui::is_ascii(preview));
        ImGui::TextUnformatted(preview.c_str());
        ui::box_end();
    }
    show_result(tr);
    return success;
}

}  // namespace rmwb
