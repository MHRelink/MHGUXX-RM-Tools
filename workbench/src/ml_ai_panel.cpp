#include "ml_ai_panel.h"

#include <cstdio>
#include <vector>

#include "imgui.h"
#include "imgui_stdlib.h"
#include "ui_theme.h"

using nlohmann::json;

namespace rmwb {
namespace {

const char* kLogLabels[] = {
    "healthy", "missing_game_files", "gamelib_mismatch", "hook_conflict_or_swallowed",
    "handshake_blocked", "abi_or_export_mismatch", "utf8_or_manifest_error", "vulkan_or_shader_error",
    "memory_or_guest_crash", "net_ldn_or_port_error", "cloud_or_save_error", "audio_or_effects_error",
};

}  // namespace

void MlAiPanel::refresh_models(const BridgeOptions& opt) {
    json out;
    int rc = 0;
    std::string err;
    if (run_rmtool_json(opt, {"ml", "info"}, out, rc, err) && rc == 0) {
        models_json = std::move(out);
        models_loaded = true;
    } else {
        status = err.empty() ? "Failed to query rmtool ml info" : err;
        status_is_error = true;
    }
}

void MlAiPanel::draw(const BridgeOptions& opt, const char* (*tr)(const char*, const char*)) {
    if (!models_loaded) refresh_models(opt);

    if (!status.empty()) {
        ImGui::TextColored(status_is_error ? ui::g_pal.err : ui::g_pal.ok, "%s", status.c_str());
    }

    if (!ImGui::BeginTabBar("ml-ai-subtabs")) return;

    // Sub-tab 1: 4 Micro-ML Models + Personal Adaptation
    if (ImGui::BeginTabItem(tr("Micro-ML Diagnostics (4 Models)", "微模型诊断（4 模型 + 自学习）"))) {
        if (ImGui::Button(tr("Refresh Models", "刷新模型列表"))) refresh_models(opt);
        ImGui::SameLine();
        if (ImGui::Button(tr("Adapt Personal Models", "用个人履历微调模型"))) {
            json out;
            int rc = 0;
            std::string err;
            if (run_rmtool_json(opt, {"ml", "adapt"}, out, rc, err) && rc == 0) {
                const size_t n = out.contains("updated") ? out["updated"].size() : 0;
                status = n > 0 ? tr("Personal models adapted from feedback.", "已根据个人反馈微调专属模型！")
                               : out.value("message", "No feedback recorded yet.");
                status_is_error = false;
                refresh_models(opt);
            } else {
                status = err;
                status_is_error = true;
            }
        }
        ImGui::SameLine();
        if (ImGui::Button(tr("Reset to Factory", "还原出厂权重"))) {
            json out;
            int rc = 0;
            std::string err;
            if (run_rmtool_json(opt, {"ml", "reset"}, out, rc, err) && rc == 0) {
                status = tr("Reverted personal overrides to factory weights.", "已还原为出厂权重。");
                status_is_error = false;
                refresh_models(opt);
            } else {
                status = err;
                status_is_error = true;
            }
        }

        // Bundled/Personal models table
        if (models_json.contains("models") && models_json["models"].is_array()) {
            if (ImGui::BeginTable("ml-models-tbl", 5, ImGuiTableFlags_Borders | ImGuiTableFlags_RowBg | ImGuiTableFlags_SizingStretchProp)) {
                ImGui::TableSetupColumn(tr("Model", "模型"));
                ImGui::TableSetupColumn(tr("Task", "任务"));
                ImGui::TableSetupColumn(tr("Params", "参数量"));
                ImGui::TableSetupColumn(tr("Size", "体积"));
                ImGui::TableSetupColumn(tr("Source", "权重来源"));
                ImGui::TableHeadersRow();
                for (const auto& m : models_json["models"]) {
                    ImGui::TableNextRow();
                    ImGui::TableNextColumn();
                    ImGui::TextUnformatted(m.value("file", "").c_str());
                    ImGui::TableNextColumn();
                    ImGui::TextUnformatted(m.value("task", "").c_str());
                    ImGui::TableNextColumn();
                    ImGui::Text("%d", m.value("params", 0));
                    ImGui::TableNextColumn();
                    ImGui::Text("%.1f KB", m.value("bytes", 0) / 1024.0f);
                    ImGui::TableNextColumn();
                    const std::string src = m.value("source", "factory");
                    ImGui::TextColored(src == "personal" ? ui::g_pal.ok : ui::g_pal.muted, "%s (%s)",
                                       src.c_str(), m.value("stage", "").c_str());
                }
                ImGui::EndTable();
            }
        }

        ImGui::Spacing();
        ImGui::Separator();
        ImGui::TextUnformatted(tr("Log Diagnoser (log.txt)", "日志故障诊断（log.txt）"));
        ImGui::Checkbox(tr("Use 3-in-1 Trinity Model", "使用三合一统一模型"), &use_trinity);
        ImGui::InputTextWithHint("##ml-log-path", tr("Path to log.txt...", "输入 log.txt 路径..."), &log_path);
        ImGui::SameLine();
        if (ImGui::Button(tr("Diagnose Log", "诊断日志")) && !log_path.empty()) {
            std::vector<std::string> args = {"ml", "diagnose", log_path};
            if (use_trinity) args.push_back("--trinity");
            json out;
            int rc = 0;
            std::string err;
            if (run_rmtool_json(opt, args, out, rc, err) && rc == 0) {
                diag_json = std::move(out);
                status = tr("Log diagnosed.", "日志诊断完成。");
                status_is_error = false;
            } else {
                status = err.empty() ? "Diagnose failed" : err;
                status_is_error = true;
            }
        }

        if (diag_json.contains("predictions") && diag_json["predictions"].is_array()) {
            ImGui::Text("%s (%s, %.2f ms)", diag_json.value("model", "").c_str(),
                        diag_json.value("source", "factory").c_str(), diag_json.value("latency_ms", 0.0));
            for (const auto& p : diag_json["predictions"]) {
                const float conf = p.value("confidence", 0.0f);
                char overlay[128];
                std::snprintf(overlay, sizeof overlay, "%.1f%%  %s (%s)", conf * 100.0f,
                              p.value("id", "").c_str(), p.value("label_zh", "").c_str());
                ImGui::ProgressBar(conf, ImVec2(-1.0f, 0.0f), overlay);
                ImGui::TextWrapped("  -> %s", p.value("hint", "").c_str());
            }
            if (diag_json.contains("entities") && !diag_json["entities"].empty()) {
                ImGui::TextColored(ui::g_pal.accent, "%s", tr("Recognized MHGU Entities:", "识别到的百科实体:"));
                for (const auto& e : diag_json["entities"]) {
                    ImGui::BulletText("%s", e.get<std::string>().c_str());
                }
            }
            ImGui::Spacing();
            ImGui::SetNextItemWidth(240.0f);
            ImGui::Combo(tr("Correct Label", "纠正类别"), &feedback_label_idx, kLogLabels, 12);
            ImGui::SameLine();
            if (ImGui::Button(tr("Record Feedback", "记入个人履历")) && !log_path.empty()) {
                json out;
                int rc = 0;
                std::string err;
                if (run_rmtool_json(opt, {"ml", "feedback", "log", log_path, "--label", kLogLabels[feedback_label_idx]}, out, rc, err) && rc == 0) {
                    status = tr("Feedback saved! Click 'Adapt Personal Models' to update weights.", "已记录反馈！点击上方「用个人履历微调模型」生效。");
                    status_is_error = false;
                } else {
                    status = err;
                    status_is_error = true;
                }
            }
        }

        ImGui::Spacing();
        ImGui::Separator();
        ImGui::TextUnformatted(tr("Motion / Hitbox Anomaly Check", "动作/判定 JSON 异常检测"));
        ImGui::InputTextWithHint("##ml-mot-path", tr("Path to motion.json...", "输入 motion.json 路径..."), &motion_path);
        ImGui::SameLine();
        if (ImGui::Button(tr("Check Motion", "检测动作")) && !motion_path.empty()) {
            std::vector<std::string> args = {"ml", "check-motion", motion_path};
            if (use_trinity) args.push_back("--trinity");
            json out;
            int rc = 0;
            std::string err;
            if (run_rmtool_json(opt, args, out, rc, err)) {
                motion_json = std::move(out);
                status = motion_json.value("anomaly", false) ? tr("Anomaly detected!", "检测到异常判定字段！")
                                                             : tr("Motion looks normal.", "动作数值正常。");
                status_is_error = motion_json.value("anomaly", false);
            } else {
                status = err;
                status_is_error = true;
            }
        }
        if (motion_json.contains("top_fields")) {
            const bool anom = motion_json.value("anomaly", false);
            ImGui::TextColored(anom ? ui::g_pal.err : ui::g_pal.ok, "status=%s | mse=%.5f (<=%.5f) | max_err=%.5f (<=%.5f)",
                               anom ? "ANOMALY" : "NORMAL",
                               motion_json.value("mse", 0.0), motion_json.value("threshold_mse", 0.0),
                               motion_json.value("max_field_err", 0.0), motion_json.value("threshold_max_field_err", 0.0));
            for (const auto& f : motion_json["top_fields"]) {
                ImGui::BulletText("%s : sq_err=%.5f", f.value("field", "").c_str(), f.value("sq_err", 0.0));
            }
        }
        ImGui::EndTabItem();
    }

    // Sub-tab 2: Monster AI Policy Trainer
    if (ImGui::BeginTabItem(tr("Monster AI Trainer (RmMonsterHookV1)", "怪物 AI 策略训练器"))) {
        ImGui::TextWrapped("%s", tr(
            "Train compact INT8 neural policies for RmMonsterHookV1 (event 43/44) with zero RM API changes, test in the offline sandbox, and export standalone Lua or C99 code.",
            "免改 RM API，离线训练轻量化 INT8 怪物 AI 策略（对接 RmMonsterHookV1 事件 43/44），在离线沙盒看各距离出招分布，并一键导出零依赖 Lua / C99 模组代码。"));
        ImGui::Separator();

        ImGui::InputText(tr("Monster ID", "怪物 ID"), &ai_monster_id);
        ImGui::InputText(tr("Monster Name", "怪物名称"), &ai_monster_name);
        ImGui::InputText(tr("Spec JSON", "招式性格表 JSON"), &ai_spec_path);
        ImGui::SameLine();
        if (ImGui::Button(tr("Init Template", "生成模板"))) {
            json out;
            int rc = 0;
            std::string err;
            if (run_rmtool_json(opt, {"ai", "init", "--monster-id", ai_monster_id, "--name", ai_monster_name, "-o", ai_spec_path}, out, rc, err) && rc == 0) {
                status = std::string(tr("Template written: ", "已生成模板: ")) + ai_spec_path;
                status_is_error = false;
            } else {
                status = err;
                status_is_error = true;
            }
        }

        ImGui::InputText(tr("Output Brain (.rmnet)", "输出大脑权重 (.rmnet)"), &ai_brain_path);
        ImGui::InputTextWithHint(tr("Hidden Layers", "隐藏层宽度"), "64,32 or 128,64 or 256,128", &ai_hidden);
        ImGui::DragInt(tr("Spec Samples (0=pure traces)", "规则采样数（0=纯外部集）"), &ai_samples, 50, 0, 20000);
        ImGui::DragInt(tr("Epochs", "训练轮数"), &ai_epochs, 1, 5, 200);
        ImGui::InputTextWithHint(tr("Traces (CSV/JSONL/JSON)", "自定义训练集 (CSV/JSONL)"), tr("Optional combat traces path...", "可选：实战/手工训练集路径..."), &ai_traces_path);
        ImGui::InputTextWithHint(tr("Resume (.rmnet)", "增量微调底座 (.rmnet)"), tr("Optional existing brain to fine-tune...", "可选：已有 .rmnet 续训微调..."), &ai_resume_path);

        if (ImGui::Button(tr("Train Monster AI", "开始训练怪物 AI"))) {
            std::vector<std::string> args = {
                "ai", "train", ai_spec_path, "-o", ai_brain_path,
                "--samples", std::to_string(ai_samples), "--epochs", std::to_string(ai_epochs),
            };
            if (!ai_hidden.empty() && ai_resume_path.empty()) {
                args.push_back("--hidden");
                args.push_back(ai_hidden);
            }
            if (!ai_traces_path.empty()) {
                args.push_back("--traces");
                args.push_back(ai_traces_path);
            }
            if (!ai_resume_path.empty()) {
                args.push_back("--resume");
                args.push_back(ai_resume_path);
            }
            json out;
            int rc = 0;
            std::string err;
            if (run_rmtool_json(opt, args, out, rc, err) && rc == 0) {
                ai_train_json = std::move(out);
                status = tr("Monster AI trained!", "怪物 AI 训练完成！");
                status_is_error = false;
            } else {
                status = err;
                status_is_error = true;
            }
        }
        ImGui::SameLine();
        if (ImGui::Button(tr("Run Offline Sandbox", "运行离线战斗沙盒"))) {
            json out;
            int rc = 0;
            std::string err;
            if (run_rmtool_json(opt, {"ai", "sim", ai_brain_path, "--steps", "400"}, out, rc, err) && rc == 0) {
                ai_sim_json = std::move(out);
                status = tr("Sandbox simulation complete.", "离线战斗沙盒测试完成。");
                status_is_error = false;
            } else {
                status = err;
                status_is_error = true;
            }
        }

        if (ai_train_json.contains("params")) {
            ImGui::TextColored(ui::g_pal.ok, "params=%d | size=%d B | val_top1=%.1f%% | i8_top1=%.1f%% | %.2fs (%s)",
                               ai_train_json.value("params", 0), ai_train_json.value("bytes", 0),
                               ai_train_json.value("val_top1", 0.0) * 100.0, ai_train_json.value("i8_top1", 0.0) * 100.0,
                               ai_train_json.value("elapsed_sec", 0.0), ai_train_json.value("backend", "").c_str());
        }

        if (ai_sim_json.contains("scenarios")) {
            ImGui::Spacing();
            ImGui::Text("diversity=%.3f | repeat_rate=%.1f%% (%d turns)",
                        ai_sim_json.value("diversity_score", 0.0),
                        ai_sim_json.value("repeat_rate", 0.0) * 100.0,
                        ai_sim_json.value("steps", 0));
            for (const auto& sc : ai_sim_json["scenarios"]) {
                std::string row = sc.value("scenario", "") + ": ";
                bool first = true;
                for (const auto& mv : sc["top_moves"]) {
                    if (!first) row += ", ";
                    first = false;
                    char buf[96];
                    std::snprintf(buf, sizeof buf, "%s(#%d) %.0f%%", mv.value("id", "").c_str(),
                                  mv.value("action_id", 0), mv.value("prob", 0.0) * 100.0);
                    row += buf;
                }
                ImGui::BulletText("%s", row.c_str());
            }
        }

        ImGui::Spacing();
        ImGui::Separator();
        const char* targets[] = {"Lua (.lua)", "C99 Single-Header (.h)"};
        ImGui::SetNextItemWidth(200.0f);
        ImGui::Combo(tr("Export Target", "导出语言"), &ai_export_target, targets, 2);
        ImGui::SameLine();
        ImGui::SetNextItemWidth(260.0f);
        ImGui::InputText("##ai-export-path", &ai_export_path);
        ImGui::SameLine();
        if (ImGui::Button(tr("Export Code", "导出模组代码"))) {
            json out;
            int rc = 0;
            std::string err;
            const std::string tgt = ai_export_target == 0 ? "lua" : "c";
            if (run_rmtool_json(opt, {"ai", "export", ai_brain_path, "--target", tgt, "-o", ai_export_path}, out, rc, err) && rc == 0) {
                status = std::string(tr("Exported code: ", "已导出模组代码: ")) + ai_export_path;
                status_is_error = false;
            } else {
                status = err;
                status_is_error = true;
            }
        }
        ImGui::EndTabItem();
    }

    ImGui::EndTabBar();
}

}  // namespace rmwb
