#include "ml_ai_panel.h"

#include <algorithm>
#include <cmath>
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
    if (run_rmtool_json(opt, {"ml", "info", "--json"}, out, rc, err) && rc == 0) {
        models_json = std::move(out);
        models_loaded = true;
    } else {
        status = err.empty() ? "Failed to query rmtool ml info" : err;
        status_is_error = true;
    }
}

void MlAiPanel::draw(const BridgeOptions& opt, const char* (*tr)(const char*, const char*)) {
    if (!models_loaded) refresh_models(opt);
    const bool ai_demo = !env_value("RM_WB_AI_SANDBOX_DEMO").empty();
    if (ai_demo && !ai_sim_json.contains("scenarios")) {
        const std::string sp = "/tmp/rmwb_demo_spec.json";
        const std::string bp = "/tmp/rmwb_demo_brain.rmnet";
        json o1, o2, o3;
        int rc = 0;
        std::string err;
        run_rmtool_json(opt, {"ai", "init", "--monster-id", "rathalos-demo", "--name", "雄火龙演示", "-o", sp, "--json"}, o1, rc, err);
        if (run_rmtool_json(opt, {"ai", "train", sp, "-o", bp, "--samples", "800", "--epochs", "25", "--json"}, o2, rc, err))
            ai_train_json = std::move(o2);
        if (run_rmtool_json(opt, {"ai", "sim", bp, "--steps", "300", "--json"}, o3, rc, err))
            ai_sim_json = std::move(o3);
        ai_spec_path = sp;
        ai_brain_path = bp;
    }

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
            if (run_rmtool_json(opt, {"ml", "adapt", "--json"}, out, rc, err) && rc == 0) {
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
            if (run_rmtool_json(opt, {"ml", "reset", "--json"}, out, rc, err) && rc == 0) {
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
            std::vector<std::string> args = {"ml", "diagnose", log_path, "--json"};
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
                if (run_rmtool_json(opt, {"ml", "feedback", "log", log_path, "--label", kLogLabels[feedback_label_idx], "--json"}, out, rc, err) && rc == 0) {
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
            std::vector<std::string> args = {"ml", "check-motion", motion_path, "--json"};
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

    // Sub-tab 2: Monster AI Policy Trainer (side-by-side: left controls, right live 2D visual combat sandbox)
    const ImGuiTabItemFlags ai_flags = ai_demo ? ImGuiTabItemFlags_SetSelected : ImGuiTabItemFlags_None;
    if (ImGui::BeginTabItem(tr("Monster AI Trainer (RmMonsterHookV1)", "怪物 AI 策略训练器"), nullptr, ai_flags)) {
        const float full_w = ImGui::GetContentRegionAvail().x;
        const float full_h = std::max(380.0f, ImGui::GetContentRegionAvail().y - 4.0f);
        const float left_w = std::min(370.0f, std::max(290.0f, full_w * 0.34f));

        // Left column: Spec, Training, Traces/Resume, Export
        ImGui::BeginChild("ai-left-controls", ImVec2(left_w, full_h), true);
        {
            ImGui::TextColored(ui::g_pal.accent, "%s", tr("Training & Export", "训练与代码导出"));
            ImGui::Separator();
            ImGui::SetNextItemWidth(-1.0f);
            ImGui::InputTextWithHint("##ai-mid", tr("Monster ID", "怪物 ID"), &ai_monster_id);
            ImGui::SetNextItemWidth(-1.0f);
            ImGui::InputTextWithHint("##ai-mname", tr("Monster Name", "怪物名称"), &ai_monster_name);
            ImGui::SetNextItemWidth(left_w - 110.0f);
            ImGui::InputTextWithHint("##ai-spec", tr("Spec JSON", "招式表 JSON"), &ai_spec_path);
            ImGui::SameLine();
            if (ImGui::Button(tr("Init", "生成模板"))) {
                json out;
                int rc = 0;
                std::string err;
                if (run_rmtool_json(opt, {"ai", "init", "--monster-id", ai_monster_id, "--name", ai_monster_name, "-o", ai_spec_path, "--json"}, out, rc, err) && rc == 0) {
                    status = std::string(tr("Template written: ", "已生成模板: ")) + ai_spec_path;
                    status_is_error = false;
                } else {
                    status = err;
                    status_is_error = true;
                }
            }
            ImGui::SetNextItemWidth(-1.0f);
            ImGui::InputTextWithHint("##ai-brain", tr("Brain .rmnet", "输出权重 .rmnet"), &ai_brain_path);
            ImGui::SetNextItemWidth(-1.0f);
            ImGui::InputTextWithHint("##ai-hidden", tr("Hidden (64,32 / 128,64)", "隐藏层 (64,32 / 128,64)"), &ai_hidden);
            ImGui::SetNextItemWidth(left_w * 0.44f);
            ImGui::DragInt(tr("Samples", "采样"), &ai_samples, 50, 0, 20000);
            ImGui::SameLine();
            ImGui::SetNextItemWidth(left_w * 0.34f);
            ImGui::DragInt(tr("Epochs", "轮数"), &ai_epochs, 1, 5, 200);
            ImGui::SetNextItemWidth(-1.0f);
            ImGui::InputTextWithHint("##ai-traces", tr("Traces CSV/JSONL (optional)", "可选: 训练集 CSV/JSONL"), &ai_traces_path);
            ImGui::SetNextItemWidth(-1.0f);
            ImGui::InputTextWithHint("##ai-resume", tr("Resume .rmnet (optional)", "可选: 增量续训 .rmnet"), &ai_resume_path);

            if (ImGui::Button(tr("Train AI", "训练怪物 AI"), ImVec2(left_w * 0.45f, 0.0f))) {
                std::vector<std::string> args = {
                    "ai", "train", ai_spec_path, "-o", ai_brain_path,
                    "--samples", std::to_string(ai_samples), "--epochs", std::to_string(ai_epochs), "--json",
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
            if (ImGui::Button(tr("Run Sandbox", "运行战斗沙盒"), ImVec2(-1.0f, 0.0f))) {
                json out;
                int rc = 0;
                std::string err;
                if (run_rmtool_json(opt, {"ai", "sim", ai_brain_path, "--steps", "400", "--json"}, out, rc, err) && rc == 0) {
                    ai_sim_json = std::move(out);
                    status = tr("Sandbox simulation complete.", "离线战斗沙盒测试完成。");
                    status_is_error = false;
                } else {
                    status = err;
                    status_is_error = true;
                }
            }

            if (ai_train_json.contains("params")) {
                ImGui::TextColored(ui::g_pal.ok, "params=%d | %d B | top1=%.1f%% | %.2fs",
                                   ai_train_json.value("params", 0), ai_train_json.value("bytes", 0),
                                   ai_train_json.value("i8_top1", 0.0) * 100.0, ai_train_json.value("elapsed_sec", 0.0));
            }

            ImGui::Spacing();
            ImGui::Separator();
            ImGui::TextUnformatted(tr("Export Mod Code (RmMonsterHookV1)", "导出模组代码 (事件 43/44)"));
            const char* targets[] = {"Lua (.lua)", "C99 Header (.h)"};
            ImGui::SetNextItemWidth(-1.0f);
            ImGui::Combo("##ai-exp-tgt", &ai_export_target, targets, 2);
            ImGui::SetNextItemWidth(-1.0f);
            ImGui::InputText("##ai-export-path", &ai_export_path);
            if (ImGui::Button(tr("Export Code", "一键导出模组代码"), ImVec2(-1.0f, 0.0f))) {
                json out;
                int rc = 0;
                std::string err;
                const std::string tgt = ai_export_target == 0 ? "lua" : "c";
                if (run_rmtool_json(opt, {"ai", "export", ai_brain_path, "--target", tgt, "-o", ai_export_path, "--json"}, out, rc, err) && rc == 0) {
                    status = std::string(tr("Exported code: ", "已导出模组代码: ")) + ai_export_path;
                    status_is_error = false;
                } else {
                    status = err;
                    status_is_error = true;
                }
            }
        }
        ImGui::EndChild();

        ImGui::SameLine();

        // Right column: Full-height Visual Combat Sandbox Arena + Stats
        ImGui::BeginChild("ai-right-sandbox", ImVec2(0.0f, full_h), true);
        if (!ai_sim_json.contains("scenarios")) {
            ui::empty_state(tr("Combat Sandbox Idle", "离线战斗沙盒尚未运行"),
                            tr("Click 'Train AI' then 'Run Sandbox' on the left to watch live 2D combat telegraphs and move distributions.",
                               "点击左侧「训练怪物 AI」再点「运行战斗沙盒」，即可在此查看 2D 俯视战斗竞技场、实时招式预警与出招占比。"));
        } else {
            ImGui::TextColored(ui::g_pal.accent, "%s", tr("Visual Combat Sandbox Arena", "可视化离线战斗沙盒竞技场"));
            const auto& timeline = ai_sim_json.contains("timeline") && ai_sim_json["timeline"].is_array()
                                       ? ai_sim_json["timeline"]
                                       : json::array();
            const int n_turns = static_cast<int>(timeline.size());
            if (n_turns > 0) {
                sim_turn_idx = std::clamp(sim_turn_idx, 0, n_turns - 1);
                if (sim_playing && !sim_manual_hunter) {
                    sim_accum_sec += ImGui::GetIO().DeltaTime * sim_speed_hz;
                    if (sim_accum_sec >= 1.0f) {
                        sim_accum_sec = 0.0f;
                        sim_turn_idx = (sim_turn_idx + 1) % n_turns;
                    }
                }
            }
            if (ImGui::Button(sim_playing ? tr("Pause", "暂停") : tr("Play", "播放"))) {
                sim_playing = !sim_playing;
                if (sim_playing) sim_manual_hunter = false;
            }
            ImGui::SameLine();
            ImGui::Checkbox(tr("Drag Hunter", "拖动猎人"), &sim_manual_hunter);
            ImGui::SameLine();
            ImGui::SetNextItemWidth(95.0f);
            ImGui::SliderFloat(tr("Hz", "倍速"), &sim_speed_hz, 0.4f, 5.0f, "%.1f");
            if (n_turns > 0) {
                ImGui::SameLine();
                ImGui::SetNextItemWidth(130.0f);
                ImGui::SliderInt(tr("Turn", "回合"), &sim_turn_idx, 0, n_turns - 1);
            }

            float cur_dist = sim_hunter_dist;
            float cur_ang = sim_hunter_angle;
            float cur_hp = 0.75f;
            bool cur_enraged = false;
            bool cur_fatigued = false;
            bool cur_heal = false;
            std::string cur_move = "bite";
            int cur_action_id = 0;
            bool cur_big = false;
            float cur_prob = 0.0f;
            if (!sim_manual_hunter && n_turns > 0) {
                const auto& t = timeline[sim_turn_idx];
                cur_dist = t.value("distance", 300.0f);
                cur_ang = t.value("angle_deg", 0.0f);
                cur_hp = t.value("hp_ratio", 0.8f);
                cur_enraged = t.value("enraged", false);
                cur_fatigued = t.value("fatigued", false);
                cur_heal = t.value("hunter_healing", false);
                cur_move = t.value("move_id", "");
                cur_action_id = t.value("action_id", 0);
                cur_big = t.value("big_move", false);
                cur_prob = t.value("prob", 0.0f);
            } else if (sim_manual_hunter && !ai_sim_json["scenarios"].empty()) {
                const int sc_idx = cur_dist < 380.0f ? (std::fabs(cur_ang) > 65.0f ? 1 : 0)
                                 : (cur_dist > 850.0f ? 3 : 2);
                const auto& sc = ai_sim_json["scenarios"][std::min<size_t>(sc_idx, ai_sim_json["scenarios"].size() - 1)];
                if (sc.contains("top_moves") && !sc["top_moves"].empty()) {
                    const auto& tm = sc["top_moves"][0];
                    cur_move = tm.value("id", "");
                    cur_action_id = tm.value("action_id", 0);
                    cur_prob = tm.value("prob", 0.0f);
                    cur_big = (cur_move == "nova" || cur_move == "roar");
                }
            }

            const float right_avail_w = ImGui::GetContentRegionAvail().x;
            const float right_avail_h = std::max(260.0f, ImGui::GetContentRegionAvail().y - 4.0f);
            const float arena_w = std::min(right_avail_h, std::max(250.0f, right_avail_w * 0.52f));

            ImGui::BeginChild("ai-arena-canvas", ImVec2(arena_w, right_avail_h), true, ImGuiWindowFlags_NoScrollbar);
            {
                const ImVec2 p0 = ImGui::GetCursorScreenPos();
                const ImVec2 sz = ImGui::GetContentRegionAvail();
                ImDrawList* dl = ImGui::GetWindowDrawList();
                dl->AddRectFilled(p0, ImVec2(p0.x + sz.x, p0.y + sz.y), IM_COL32(16, 20, 27, 255), 6.0f);
                const float cx = p0.x + sz.x * 0.5f;
                const float cy = p0.y + sz.y * 0.5f;
                const float max_r = std::min(sz.x, sz.y) * 0.43f;
                const float px_per_cm = max_r / 1400.0f;

                ImGui::InvisibleButton("##arena-hit", sz);
                if (ImGui::IsItemActive() && ImGui::IsMouseDragging(ImGuiMouseButton_Left)) {
                    sim_manual_hunter = true;
                    sim_playing = false;
                    const ImVec2 mp = ImGui::GetIO().MousePos;
                    const float dx = mp.x - cx;
                    const float dy = -(mp.y - cy);
                    sim_hunter_dist = std::clamp(std::sqrt(dx * dx + dy * dy) / px_per_cm, 40.0f, 1380.0f);
                    sim_hunter_angle = std::atan2(dx, dy) * 180.0f / 3.14159265f;
                    cur_dist = sim_hunter_dist;
                    cur_ang = sim_hunter_angle;
                }

                const float rings[4] = {350.0f, 700.0f, 1050.0f, 1400.0f};
                for (int ri = 0; ri < 4; ++ri) {
                    dl->AddCircle(ImVec2(cx, cy), rings[ri] * px_per_cm, IM_COL32(60, 74, 92, 135), 48, 1.0f);
                }
                dl->AddLine(ImVec2(cx - max_r, cy), ImVec2(cx + max_r, cy), IM_COL32(55, 65, 80, 95));
                dl->AddLine(ImVec2(cx, cy - max_r), ImVec2(cx, cy + max_r), IM_COL32(55, 65, 80, 95));

                const float ang_rad = cur_ang * 3.14159265f / 180.0f;
                const float hx = cx + std::sin(ang_rad) * (cur_dist * px_per_cm);
                const float hy = cy - std::cos(ang_rad) * (cur_dist * px_per_cm);
                if (cur_big || cur_move == "nova" || cur_move == "roar") {
                    dl->AddCircleFilled(ImVec2(cx, cy), 650.0f * px_per_cm, IM_COL32(255, 95, 60, 52), 40);
                    dl->AddCircle(ImVec2(cx, cy), 650.0f * px_per_cm, IM_COL32(255, 130, 75, 220), 40, 2.2f);
                } else if (cur_move == "tail_spin") {
                    dl->AddCircleFilled(ImVec2(cx, cy), 520.0f * px_per_cm, IM_COL32(245, 185, 65, 58), 40);
                    dl->AddCircle(ImVec2(cx, cy), 520.0f * px_per_cm, IM_COL32(245, 198, 72, 220), 40, 2.2f);
                } else if (cur_move == "charge" || cur_move == "fireball") {
                    const ImU32 lc = cur_move == "fireball" ? IM_COL32(255, 120, 50, 230) : IM_COL32(240, 80, 110, 230);
                    dl->AddLine(ImVec2(cx, cy), ImVec2(hx, hy), lc, 4.5f);
                    dl->AddCircleFilled(ImVec2(hx, hy), 16.0f, IM_COL32(255, 120, 60, 85), 20);
                } else {
                    dl->AddTriangleFilled(ImVec2(cx, cy),
                                          ImVec2(cx - 220.0f * px_per_cm, cy - 420.0f * px_per_cm),
                                          ImVec2(cx + 220.0f * px_per_cm, cy - 420.0f * px_per_cm),
                                          IM_COL32(110, 195, 255, 65));
                }

                const ImU32 mcol = cur_enraged ? IM_COL32(245, 92, 72, 255)
                                 : (cur_fatigued ? IM_COL32(140, 155, 175, 255) : IM_COL32(85, 205, 175, 255));
                dl->AddCircleFilled(ImVec2(cx, cy), 14.0f, mcol, 24);
                dl->AddTriangleFilled(ImVec2(cx, cy - 24.0f), ImVec2(cx - 8.0f, cy - 12.0f), ImVec2(cx + 8.0f, cy - 12.0f), mcol);

                const ImU32 hcol = cur_heal ? IM_COL32(110, 240, 130, 255) : IM_COL32(90, 180, 255, 255);
                dl->AddCircleFilled(ImVec2(hx, hy), 8.0f, hcol, 16);
                dl->AddCircle(ImVec2(hx, hy), 10.5f, IM_COL32(255, 255, 255, 220), 16, 1.5f);

                char top_hud[160];
                std::snprintf(top_hud, sizeof top_hud, "%s (#%d) %.0f%% | HP %.0f%% %s",
                              cur_move.c_str(), cur_action_id, cur_prob * 100.0f, cur_hp * 100.0f,
                              cur_enraged ? "[ENRAGE]" : (cur_fatigued ? "[FATIGUE]" : ""));
                dl->AddRectFilled(ImVec2(p0.x + 6, p0.y + 6), ImVec2(p0.x + sz.x - 6, p0.y + 28), IM_COL32(10, 14, 20, 210), 4.0f);
                dl->AddText(ImVec2(p0.x + 12, p0.y + 10), IM_COL32(240, 244, 250, 255), top_hud);

                char bot_hud[128];
                std::snprintf(bot_hud, sizeof bot_hud, "Dist: %.0f cm | Yaw: %.0f deg | %s",
                              cur_dist, cur_ang, sim_manual_hunter ? "Drag Mode" : "Replay");
                dl->AddText(ImVec2(p0.x + 10, p0.y + sz.y - 20), IM_COL32(170, 185, 205, 235), bot_hud);
            }
            ImGui::EndChild();

            ImGui::SameLine();

            ImGui::BeginChild("ai-arena-stats", ImVec2(0.0f, right_avail_h), true);
            {
                ImGui::TextColored(ui::g_pal.ok, "%s: %.3f | %s: %.1f%%",
                                   tr("Diversity", "多样性"), ai_sim_json.value("diversity_score", 0.0),
                                   tr("Repeat", "复读率"), ai_sim_json.value("repeat_rate", 0.0) * 100.0);
                ImGui::Separator();
                if (ai_sim_json.contains("move_usage") && ai_sim_json["move_usage"].is_array()) {
                    ImGui::TextUnformatted(tr("Move Usage:", "各招式占比:"));
                    for (const auto& u : ai_sim_json["move_usage"]) {
                        const float share = u.value("share", 0.0f);
                        char lbl[96];
                        std::snprintf(lbl, sizeof lbl, "%s (#%d)  %.1f%%", u.value("id", "").c_str(), u.value("action_id", 0), share * 100.0f);
                        ImGui::ProgressBar(share, ImVec2(-1.0f, 16.0f), lbl);
                    }
                }
                ImGui::Spacing();
                ImGui::Separator();
                ImGui::TextUnformatted(tr("7 Scenarios:", "7 大场景首选:"));
                for (const auto& sc : ai_sim_json["scenarios"]) {
                    std::string row = sc.value("scenario", "") + ": ";
                    bool first = true;
                    for (const auto& mv : sc["top_moves"]) {
                        if (!first) row += ", ";
                        first = false;
                        char buf[64];
                        std::snprintf(buf, sizeof buf, "%s %.0f%%", mv.value("id", "").c_str(), mv.value("prob", 0.0) * 100.0);
                        row += buf;
                    }
                    ImGui::TextWrapped("%s", row.c_str());
                }
            }
            ImGui::EndChild();
        }
        ImGui::EndChild();
        ImGui::EndTabItem();
    }

    ImGui::EndTabBar();
}

}  // namespace rmwb
