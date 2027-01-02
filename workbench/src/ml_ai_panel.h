// GUI panel for `rmtool ml` (4 micro-models + personal adaptation) and `rmtool ai`
// (Monster AI policy trainer, offline combat sandbox, and Lua/C99 exporters).
#pragma once

#include <string>
#include <nlohmann/json.hpp>

#include "rmtool_bridge.h"

namespace rmwb {

struct MlAiPanel {
    // Micro-ML state
    bool models_loaded = false;
    nlohmann::json models_json;
    std::string log_path;
    bool use_trinity = true;
    nlohmann::json diag_json;
    int feedback_label_idx = 0;

    std::string motion_path;
    nlohmann::json motion_json;

    // Monster AI trainer state
    std::string ai_monster_id = "custom-wyvern";
    std::string ai_monster_name = "Custom Wyvern";
    std::string ai_spec_path = "monster_ai.json";
    std::string ai_brain_path = "monster_brain.rmnet";
    std::string ai_traces_path;
    std::string ai_resume_path;
    std::string ai_hidden = "64,32";
    int ai_samples = 2400;
    int ai_epochs = 40;
    std::string ai_export_path = "monster_ai.lua";
    int ai_export_target = 0;  // 0 = lua, 1 = c
    nlohmann::json ai_train_json;
    nlohmann::json ai_sim_json;

    // Visual 2D Combat Arena Sandbox state
    bool sim_playing = true;
    int sim_turn_idx = 0;
    float sim_accum_sec = 0.0f;
    float sim_speed_hz = 1.6f;
    bool sim_manual_hunter = false;
    float sim_hunter_dist = 320.0f;
    float sim_hunter_angle = 15.0f;

    std::string status;
    bool status_is_error = false;
    std::string log;

    void refresh_models(const BridgeOptions& opt);
    void draw(const BridgeOptions& opt, const char* (*tr)(const char*, const char*));
};

}  // namespace rmwb
