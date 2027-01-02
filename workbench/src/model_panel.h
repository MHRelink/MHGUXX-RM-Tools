// Interactive 3D Model Previewer & Modifier for RM Workbench (Monster & Equipment Porting).
// Supports Wavefront .obj, glTF 2.0 binary .glb, and MT Framework .mod inspection,
// rendered directly through Dear ImGui's ImDrawList (zero extra graphics dependencies).
#pragma once

#include <array>
#include <cstdint>
#include <string>
#include <vector>

namespace rmwb {

struct Vec3 {
    float x = 0.0f;
    float y = 0.0f;
    float z = 0.0f;
};

struct MeshData {
    std::string source_path;
    std::string format;  // "obj", "glb", "mod", "demo"
    std::string info_note;
    std::vector<Vec3> positions;
    std::vector<std::array<uint32_t, 3>> triangles;
    bool loaded = false;
};

struct ModelTransform {
    float scale_uniform = 1.0f;
    float scale[3] = {1.0f, 1.0f, 1.0f};
    float rot_deg[3] = {0.0f, 0.0f, 0.0f};
    float offset[3] = {0.0f, 0.0f, 0.0f};
    bool flip_winding = false;
};

// Pure mesh utilities (also testable headlessly in --self-test)
bool load_mesh_file(const std::string& path, MeshData& out, std::string& error);
MeshData make_demo_mesh(bool wyvern);
Vec3 apply_transform_point(const Vec3& p, const ModelTransform& tf);
bool compute_transformed_bounds(const MeshData& mesh, const ModelTransform& tf, Vec3& out_min, Vec3& out_max);
bool export_mesh_obj(const MeshData& mesh, const ModelTransform& tf, const std::string& out_path, std::string& error);
bool export_mesh_glb(const MeshData& mesh, const ModelTransform& tf, const std::string& out_path, std::string& error);

struct ModelPanel {
    std::string input_path;
    std::string export_path;
    int export_format = 0;  // 0 = .obj, 1 = .glb
    MeshData mesh;
    ModelTransform tf;

    // Camera (orbit around target)
    float cam_yaw = 0.65f;
    float cam_pitch = 0.35f;
    float cam_dist = 420.0f;
    Vec3 cam_target = {0.0f, 90.0f, 0.0f};

    // Viewport options
    int shade_mode = 2;  // 0 = solid, 1 = wireframe, 2 = solid + wire
    bool show_grid = true;
    bool show_axes = true;
    bool show_hunter_ref = true;
    bool backface_cull = true;

    std::string status;
    bool status_is_error = false;
    std::string log;

    void fit_camera();
    void load_path(const std::string& path);
    void load_demo(bool wyvern);
    void draw(const char* (*tr)(const char*, const char*));
};

}  // namespace rmwb
