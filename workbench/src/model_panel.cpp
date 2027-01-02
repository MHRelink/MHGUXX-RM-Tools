#include "model_panel.h"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <sstream>

#include <nlohmann/json.hpp>

#include "imgui.h"
#include "imgui_stdlib.h"
#include "ui_theme.h"

namespace fs = std::filesystem;
using nlohmann::json;

namespace rmwb {
namespace {

constexpr float kPi = 3.14159265358979323846f;

Vec3 operator+(const Vec3& a, const Vec3& b) { return {a.x + b.x, a.y + b.y, a.z + b.z}; }
Vec3 operator-(const Vec3& a, const Vec3& b) { return {a.x - b.x, a.y - b.y, a.z - b.z}; }
Vec3 operator*(const Vec3& a, float s) { return {a.x * s, a.y * s, a.z * s}; }

float dot3(const Vec3& a, const Vec3& b) { return a.x * b.x + a.y * b.y + a.z * b.z; }
Vec3 cross3(const Vec3& a, const Vec3& b) {
    return {a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x};
}
float len3(const Vec3& a) { return std::sqrt(dot3(a, a)); }
Vec3 norm3(const Vec3& a) {
    const float l = len3(a);
    return l > 1e-6f ? Vec3{a.x / l, a.y / l, a.z / l} : Vec3{0.0f, 1.0f, 0.0f};
}

std::string lower_ext(const std::string& p) {
    std::string ext = fs::u8path(p).extension().u8string();
    for (char& c : ext) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    return ext;
}

void add_box(MeshData& m, Vec3 mn, Vec3 mx) {
    const uint32_t base = static_cast<uint32_t>(m.positions.size());
    m.positions.push_back({mn.x, mn.y, mn.z});
    m.positions.push_back({mx.x, mn.y, mn.z});
    m.positions.push_back({mx.x, mx.y, mn.z});
    m.positions.push_back({mn.x, mx.y, mn.z});
    m.positions.push_back({mn.x, mn.y, mx.z});
    m.positions.push_back({mx.x, mn.y, mx.z});
    m.positions.push_back({mx.x, mx.y, mx.z});
    m.positions.push_back({mn.x, mx.y, mx.z});
    const uint32_t tris[12][3] = {
        {0, 2, 1}, {0, 3, 2}, {4, 5, 6}, {4, 6, 7},
        {0, 1, 5}, {0, 5, 4}, {2, 3, 7}, {2, 7, 6},
        {0, 4, 7}, {0, 7, 3}, {1, 2, 6}, {1, 6, 5},
    };
    for (const auto& t : tris) {
        m.triangles.push_back({base + t[0], base + t[1], base + t[2]});
    }
}

bool load_obj(const std::string& path, MeshData& out, std::string& error) {
    std::ifstream in(fs::u8path(path));
    if (!in) {
        error = "Failed to open OBJ file: " + path;
        return false;
    }
    MeshData m;
    m.source_path = path;
    m.format = "obj";
    std::string line;
    while (std::getline(in, line)) {
        if (line.size() < 2) continue;
        if (line[0] == 'v' && (line[1] == ' ' || line[1] == '\t')) {
            Vec3 p;
            if (std::sscanf(line.c_str() + 2, "%f %f %f", &p.x, &p.y, &p.z) == 3) {
                m.positions.push_back(p);
            }
        } else if (line[0] == 'f' && (line[1] == ' ' || line[1] == '\t')) {
            std::istringstream ss(line.substr(2));
            std::vector<uint32_t> poly;
            std::string tok;
            while (ss >> tok) {
                const size_t slash = tok.find('/');
                const std::string idx_s = slash == std::string::npos ? tok : tok.substr(0, slash);
                if (idx_s.empty()) continue;
                int vi = std::atoi(idx_s.c_str());
                if (vi < 0) vi = static_cast<int>(m.positions.size()) + vi + 1;
                if (vi >= 1 && vi <= static_cast<int>(m.positions.size())) {
                    poly.push_back(static_cast<uint32_t>(vi - 1));
                }
            }
            for (size_t i = 1; i + 1 < poly.size(); ++i) {
                m.triangles.push_back({poly[0], poly[i], poly[i + 1]});
            }
        }
    }
    if (m.positions.empty()) {
        error = "OBJ contains no vertices.";
        return false;
    }
    m.loaded = true;
    m.info_note = "Wavefront OBJ";
    out = std::move(m);
    return true;
}

uint32_t read_u32_le(const uint8_t* p) {
    return static_cast<uint32_t>(p[0]) | (static_cast<uint32_t>(p[1]) << 8) |
           (static_cast<uint32_t>(p[2]) << 16) | (static_cast<uint32_t>(p[3]) << 24);
}
uint16_t read_u16_le(const uint8_t* p) {
    return static_cast<uint16_t>(p[0]) | (static_cast<uint16_t>(p[1]) << 8);
}
float read_f32_le(const uint8_t* p) {
    float v = 0.0f;
    std::memcpy(&v, p, 4);
    return v;
}

bool load_glb(const std::string& path, MeshData& out, std::string& error) {
    std::ifstream in(fs::u8path(path), std::ios::binary);
    if (!in) {
        error = "Failed to open GLB file: " + path;
        return false;
    }
    std::vector<uint8_t> buf((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
    if (buf.size() < 20 || std::memcmp(buf.data(), "glTF", 4) != 0) {
        error = "Invalid glTF 2.0 binary (.glb) magic.";
        return false;
    }
    size_t off = 12;
    std::string json_text;
    const uint8_t* bin_ptr = nullptr;
    size_t bin_len = 0;
    while (off + 8 <= buf.size()) {
        const uint32_t clen = read_u32_le(buf.data() + off);
        const uint32_t ctype = read_u32_le(buf.data() + off + 4);
        off += 8;
        if (off + clen > buf.size()) break;
        if (ctype == 0x4E4F534Au) {  // JSON
            json_text.assign(reinterpret_cast<const char*>(buf.data() + off), clen);
        } else if (ctype == 0x004E4942u) {  // BIN
            bin_ptr = buf.data() + off;
            bin_len = clen;
        }
        off += clen;
    }
    if (json_text.empty() || !bin_ptr) {
        error = "GLB missing JSON or BIN chunk.";
        return false;
    }
    json j = json::parse(json_text, nullptr, false);
    if (j.is_discarded() || !j.contains("meshes") || !j.contains("accessors") || !j.contains("bufferViews")) {
        error = "GLB JSON missing meshes/accessors/bufferViews.";
        return false;
    }
    const auto& accessors = j["accessors"];
    const auto& views = j["bufferViews"];
    MeshData m;
    m.source_path = path;
    m.format = "glb";

    for (const auto& mesh_j : j["meshes"]) {
        if (!mesh_j.contains("primitives")) continue;
        for (const auto& prim : mesh_j["primitives"]) {
            if (!prim.contains("attributes") || !prim["attributes"].contains("POSITION")) continue;
            const int pos_acc_i = prim["attributes"]["POSITION"].get<int>();
            if (pos_acc_i < 0 || pos_acc_i >= static_cast<int>(accessors.size())) continue;
            const auto& pacc = accessors[pos_acc_i];
            const int pview_i = pacc.value("bufferView", -1);
            if (pview_i < 0 || pview_i >= static_cast<int>(views.size())) continue;
            const auto& pview = views[pview_i];
            const size_t p_off = pview.value("byteOffset", size_t{0}) + pacc.value("byteOffset", size_t{0});
            const size_t p_stride = pview.value("byteStride", size_t{12});
            const size_t p_count = pacc.value("count", size_t{0});
            if (p_off + p_count * p_stride > bin_len) continue;

            const uint32_t base_v = static_cast<uint32_t>(m.positions.size());
            for (size_t i = 0; i < p_count; ++i) {
                const uint8_t* vp = bin_ptr + p_off + i * p_stride;
                m.positions.push_back({read_f32_le(vp), read_f32_le(vp + 4), read_f32_le(vp + 8)});
            }

            if (prim.contains("indices")) {
                const int iacc_i = prim["indices"].get<int>();
                if (iacc_i >= 0 && iacc_i < static_cast<int>(accessors.size())) {
                    const auto& iacc = accessors[iacc_i];
                    const int iview_i = iacc.value("bufferView", -1);
                    const int comp = iacc.value("componentType", 5123);
                    const size_t icount = iacc.value("count", size_t{0});
                    if (iview_i >= 0 && iview_i < static_cast<int>(views.size())) {
                        const auto& iview = views[iview_i];
                        const size_t ioff = iview.value("byteOffset", size_t{0}) + iacc.value("byteOffset", size_t{0});
                        const size_t elem_sz = comp == 5125 ? 4 : (comp == 5123 ? 2 : 1);
                        if (ioff + icount * elem_sz <= bin_len) {
                            auto get_idx = [&](size_t k) -> uint32_t {
                                const uint8_t* p = bin_ptr + ioff + k * elem_sz;
                                if (comp == 5125) return read_u32_le(p);
                                if (comp == 5123) return read_u16_le(p);
                                return p[0];
                            };
                            for (size_t k = 0; k + 2 < icount; k += 3) {
                                m.triangles.push_back({base_v + get_idx(k), base_v + get_idx(k + 1), base_v + get_idx(k + 2)});
                            }
                        }
                    }
                }
            } else {
                for (size_t k = 0; k + 2 < p_count; k += 3) {
                    m.triangles.push_back({base_v + static_cast<uint32_t>(k), base_v + static_cast<uint32_t>(k + 1),
                                           base_v + static_cast<uint32_t>(k + 2)});
                }
            }
        }
    }
    if (m.positions.empty()) {
        error = "GLB contains no readable POSITION mesh primitives.";
        return false;
    }
    m.loaded = true;
    m.info_note = "glTF 2.0 Binary (.glb)";
    out = std::move(m);
    return true;
}

bool load_mt_mod(const std::string& path, MeshData& out, std::string& error) {
    std::ifstream in(fs::u8path(path), std::ios::binary);
    if (!in) {
        error = "Failed to open MT Framework .mod file: " + path;
        return false;
    }
    std::vector<uint8_t> buf((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
    if (buf.size() < 64 || std::memcmp(buf.data(), "MOD\0", 4) != 0) {
        error = "Not a valid MT Framework .mod file (expected 'MOD\\0' header).";
        return false;
    }
    const uint16_t ver = read_u16_le(buf.data() + 4);
    const uint16_t bones = read_u16_le(buf.data() + 6);
    const uint16_t meshes = read_u16_le(buf.data() + 8);
    const uint16_t mats = read_u16_le(buf.data() + 10);
    const uint32_t verts = read_u32_le(buf.data() + 12);
    const uint32_t faces = read_u32_le(buf.data() + 16);

    // Read AABB proxy if present (MT Framework v210+ stores sphere at +0x30 and AABB min/max at +0x40..+0x5c)
    Vec3 mn = {-80.0f, 0.0f, -80.0f}, mx = {80.0f, 180.0f, 80.0f};
    if (buf.size() >= 0x60) {
        Vec3 cmin = {read_f32_le(buf.data() + 0x40), read_f32_le(buf.data() + 0x44), read_f32_le(buf.data() + 0x48)};
        Vec3 cmax = {read_f32_le(buf.data() + 0x50), read_f32_le(buf.data() + 0x54), read_f32_le(buf.data() + 0x58)};
        if (std::isfinite(cmin.x) && std::isfinite(cmax.x) && cmax.x > cmin.x && cmax.y > cmin.y && cmax.z > cmin.z &&
            (cmax.x - cmin.x) < 100000.0f) {
            mn = cmin;
            mx = cmax;
        }
    }
    MeshData m;
    m.source_path = path;
    m.format = "mod";
    add_box(m, mn, mx);
    char note[256];
    std::snprintf(note, sizeof note, "MT Framework .mod v0x%x | bones=%u meshes=%u mats=%u verts=%u faces=%u (AABB proxy)",
                  ver, bones, meshes, mats, verts, faces);
    m.info_note = note;
    m.loaded = true;
    out = std::move(m);
    return true;
}

void backup_if_exists(const std::string& path) {
    std::error_code ec;
    const fs::path p = fs::u8path(path);
    if (fs::is_regular_file(p, ec)) {
        fs::copy_file(p, fs::u8path(path + ".bak"), fs::copy_options::overwrite_existing, ec);
    }
}

}  // namespace

Vec3 apply_transform_point(const Vec3& p, const ModelTransform& tf) {
    float x = p.x * tf.scale[0] * tf.scale_uniform;
    float y = p.y * tf.scale[1] * tf.scale_uniform;
    float z = p.z * tf.scale[2] * tf.scale_uniform;

    const float rx = tf.rot_deg[0] * kPi / 180.0f;
    const float ry = tf.rot_deg[1] * kPi / 180.0f;
    const float rz = tf.rot_deg[2] * kPi / 180.0f;

    if (std::fabs(rx) > 1e-6f) {
        const float c = std::cos(rx), s = std::sin(rx);
        const float ny = y * c - z * s;
        const float nz = y * s + z * c;
        y = ny;
        z = nz;
    }
    if (std::fabs(ry) > 1e-6f) {
        const float c = std::cos(ry), s = std::sin(ry);
        const float nx = x * c + z * s;
        const float nz = -x * s + z * c;
        x = nx;
        z = nz;
    }
    if (std::fabs(rz) > 1e-6f) {
        const float c = std::cos(rz), s = std::sin(rz);
        const float nx = x * c - y * s;
        const float ny = x * s + y * c;
        x = nx;
        y = ny;
    }
    return {x + tf.offset[0], y + tf.offset[1], z + tf.offset[2]};
}

bool compute_transformed_bounds(const MeshData& mesh, const ModelTransform& tf, Vec3& out_min, Vec3& out_max) {
    if (mesh.positions.empty()) return false;
    Vec3 mn = apply_transform_point(mesh.positions[0], tf);
    Vec3 mx = mn;
    for (size_t i = 1; i < mesh.positions.size(); ++i) {
        const Vec3 p = apply_transform_point(mesh.positions[i], tf);
        mn.x = std::min(mn.x, p.x);
        mn.y = std::min(mn.y, p.y);
        mn.z = std::min(mn.z, p.z);
        mx.x = std::max(mx.x, p.x);
        mx.y = std::max(mx.y, p.y);
        mx.z = std::max(mx.z, p.z);
    }
    out_min = mn;
    out_max = mx;
    return true;
}

MeshData make_demo_mesh(bool wyvern) {
    MeshData m;
    m.format = "demo";
    m.loaded = true;
    if (wyvern) {
        m.source_path = "<demo:wyvern>";
        m.info_note = "Built-in Wyvern Scale Proxy (~450 cm tall)";
        add_box(m, {-65, 110, -140}, {65, 230, 140});   // torso
        add_box(m, {-38, 220, 130}, {38, 300, 260});    // neck + head
        add_box(m, {-260, 195, -50}, {-65, 225, 90});   // left wing
        add_box(m, {65, 195, -50}, {260, 225, 90});     // right wing
        add_box(m, {-25, 130, -340}, {25, 180, -140});  // tail
        add_box(m, {-60, 0, -30}, {-20, 120, 30});      // left leg
        add_box(m, {20, 0, -30}, {60, 120, 30});        // right leg
    } else {
        m.source_path = "<demo:greatsword>";
        m.info_note = "Built-in Great Sword Proxy (~210 cm)";
        add_box(m, {-6, 0, -6}, {6, 48, 6});       // hilt
        add_box(m, {-22, 46, -10}, {22, 56, 10});  // guard
        add_box(m, {-16, 56, -5}, {16, 185, 5});   // blade
        add_box(m, {-9, 185, -3}, {9, 212, 3});    // tip
    }
    return m;
}

bool load_mesh_file(const std::string& path, MeshData& out, std::string& error) {
    const std::string ext = lower_ext(path);
    if (ext == ".obj") return load_obj(path, out, error);
    if (ext == ".glb") return load_glb(path, out, error);
    if (ext == ".mod") return load_mt_mod(path, out, error);
    error = "Unsupported model format '" + ext + "' (supported: .obj, .glb, .mod).";
    return false;
}

bool export_mesh_obj(const MeshData& mesh, const ModelTransform& tf, const std::string& out_path, std::string& error) {
    if (!mesh.loaded || mesh.positions.empty()) {
        error = "No mesh loaded to export.";
        return false;
    }
    backup_if_exists(out_path);
    std::ofstream out(fs::u8path(out_path));
    if (!out) {
        error = "Cannot write OBJ file: " + out_path;
        return false;
    }
    out << "# Exported by RM Workbench 3D Model Editor\n";
    for (const auto& p : mesh.positions) {
        const Vec3 tp = apply_transform_point(p, tf);
        out << "v " << tp.x << ' ' << tp.y << ' ' << tp.z << '\n';
    }
    for (const auto& t : mesh.triangles) {
        if (tf.flip_winding) {
            out << "f " << (t[0] + 1) << ' ' << (t[2] + 1) << ' ' << (t[1] + 1) << '\n';
        } else {
            out << "f " << (t[0] + 1) << ' ' << (t[1] + 1) << ' ' << (t[2] + 1) << '\n';
        }
    }
    return static_cast<bool>(out);
}

bool export_mesh_glb(const MeshData& mesh, const ModelTransform& tf, const std::string& out_path, std::string& error) {
    if (!mesh.loaded || mesh.positions.empty()) {
        error = "No mesh loaded to export.";
        return false;
    }
    Vec3 mn, mx;
    compute_transformed_bounds(mesh, tf, mn, mx);
    std::vector<uint8_t> bin;
    bin.reserve(mesh.positions.size() * 12 + mesh.triangles.size() * 12);
    auto append_f32 = [&](float v) {
        uint8_t b[4];
        std::memcpy(b, &v, 4);
        bin.insert(bin.end(), b, b + 4);
    };
    auto append_u32 = [&](uint32_t v) {
        uint8_t b[4] = {static_cast<uint8_t>(v & 0xFF), static_cast<uint8_t>((v >> 8) & 0xFF),
                        static_cast<uint8_t>((v >> 16) & 0xFF), static_cast<uint8_t>((v >> 24) & 0xFF)};
        bin.insert(bin.end(), b, b + 4);
    };
    for (const auto& p : mesh.positions) {
        const Vec3 tp = apply_transform_point(p, tf);
        append_f32(tp.x);
        append_f32(tp.y);
        append_f32(tp.z);
    }
    const size_t pos_bytes = bin.size();
    for (const auto& t : mesh.triangles) {
        append_u32(t[0]);
        append_u32(tf.flip_winding ? t[2] : t[1]);
        append_u32(tf.flip_winding ? t[1] : t[2]);
    }
    const size_t idx_bytes = bin.size() - pos_bytes;
    while (bin.size() % 4 != 0) bin.push_back(0);

    json gltf = {
        {"asset", {{"version", "2.0"}, {"generator", "RM Workbench 3D Model Editor"}}},
        {"scene", 0},
        {"scenes", json::array({{{"nodes", {0}}}})},
        {"nodes", json::array({{{"mesh", 0}}})},
        {"meshes", json::array({{{"primitives", json::array({{{"attributes", {{"POSITION", 0}}}, {"indices", 1}}})}}})},
        {"buffers", json::array({{{"byteLength", bin.size()}}})},
        {"bufferViews", json::array({
            {{"buffer", 0}, {"byteOffset", 0}, {"byteLength", pos_bytes}, {"target", 34962}},
            {{"buffer", 0}, {"byteOffset", pos_bytes}, {"byteLength", idx_bytes}, {"target", 34963}},
        })},
        {"accessors", json::array({
            {{"bufferView", 0}, {"componentType", 5126}, {"count", mesh.positions.size()}, {"type", "VEC3"},
             {"min", {mn.x, mn.y, mn.z}}, {"max", {mx.x, mx.y, mx.z}}},
            {{"bufferView", 1}, {"componentType", 5125}, {"count", mesh.triangles.size() * 3}, {"type", "SCALAR"}},
        })},
    };
    std::string jtxt = gltf.dump();
    while (jtxt.size() % 4 != 0) jtxt.push_back(' ');

    backup_if_exists(out_path);
    std::ofstream out(fs::u8path(out_path), std::ios::binary);
    if (!out) {
        error = "Cannot write GLB file: " + out_path;
        return false;
    }
    const uint32_t total_len = static_cast<uint32_t>(12 + 8 + jtxt.size() + 8 + bin.size());
    auto write_u32 = [&](uint32_t v) {
        char b[4] = {static_cast<char>(v & 0xFF), static_cast<char>((v >> 8) & 0xFF),
                     static_cast<char>((v >> 16) & 0xFF), static_cast<char>((v >> 24) & 0xFF)};
        out.write(b, 4);
    };
    out.write("glTF", 4);
    write_u32(2);
    write_u32(total_len);
    write_u32(static_cast<uint32_t>(jtxt.size()));
    write_u32(0x4E4F534Au);
    out.write(jtxt.data(), static_cast<std::streamsize>(jtxt.size()));
    write_u32(static_cast<uint32_t>(bin.size()));
    write_u32(0x004E4942u);
    out.write(reinterpret_cast<const char*>(bin.data()), static_cast<std::streamsize>(bin.size()));
    return static_cast<bool>(out);
}

void ModelPanel::fit_camera() {
    Vec3 mn, mx;
    if (!compute_transformed_bounds(mesh, tf, mn, mx)) return;
    cam_target = {(mn.x + mx.x) * 0.5f, (mn.y + mx.y) * 0.5f, (mn.z + mx.z) * 0.5f};
    const float diag = len3(mx - mn);
    cam_dist = std::max(40.0f, diag * 1.45f);
}

void ModelPanel::load_path(const std::string& path) {
    std::string err;
    MeshData m;
    if (!load_mesh_file(path, m, err)) {
        status = err;
        status_is_error = true;
        return;
    }
    mesh = std::move(m);
    tf = ModelTransform{};
    input_path = path;
    if (export_path.empty()) {
        fs::path p = fs::u8path(path);
        export_path = (p.parent_path() / (p.stem().u8string() + "_edited.obj")).u8string();
    }
    fit_camera();
    status = "Loaded " + mesh.format + " (" + std::to_string(mesh.positions.size()) + " verts, " +
             std::to_string(mesh.triangles.size()) + " tris)";
    status_is_error = false;
    log += "[model] " + status + " : " + path + "\n";
}

void ModelPanel::load_demo(bool wyvern) {
    mesh = make_demo_mesh(wyvern);
    tf = ModelTransform{};
    fit_camera();
    status = mesh.info_note;
    status_is_error = false;
}

void ModelPanel::draw(const char* (*tr)(const char*, const char*)) {
    if (!mesh.loaded) load_demo(true);

    // Top bar: file path + Load + Demo presets
    ImGui::SetNextItemWidth(std::max(220.0f, ImGui::GetContentRegionAvail().x - 360.0f));
    ImGui::InputTextWithHint("##model-path", tr("Path to .obj / .glb / .mod...", "输入 .obj / .glb / .mod 模型路径..."), &input_path);
    ImGui::SameLine();
    if (ImGui::Button(tr("Load Model", "加载模型")) && !input_path.empty()) {
        load_path(input_path);
    }
    ImGui::SameLine();
    if (ImGui::Button(tr("Demo Wyvern", "示例飞龙"))) load_demo(true);
    ImGui::SameLine();
    if (ImGui::Button(tr("Demo Sword", "示例大剑"))) load_demo(false);

    if (!status.empty()) {
        ImGui::TextColored(status_is_error ? ui::g_pal.err : ui::g_pal.ok, "%s", status.c_str());
    }

    const float total_w = ImGui::GetContentRegionAvail().x;
    const float ctrl_w = std::min(350.0f, std::max(270.0f, total_w * 0.34f));
    const float view_w = std::max(260.0f, total_w - ctrl_w - 10.0f);
    const float panel_h = std::max(360.0f, ImGui::GetContentRegionAvail().y - 6.0f);

    // Left: Interactive 3D Viewport
    ImGui::BeginChild("model-viewport-card", ImVec2(view_w, panel_h), true, ImGuiWindowFlags_NoScrollbar);
    {
        const ImVec2 p0 = ImGui::GetCursorScreenPos();
        const ImVec2 sz = ImGui::GetContentRegionAvail();
        ImDrawList* dl = ImGui::GetWindowDrawList();
        dl->AddRectFilled(p0, ImVec2(p0.x + sz.x, p0.y + sz.y), IM_COL32(18, 22, 29, 255), 6.0f);
        dl->PushClipRect(p0, ImVec2(p0.x + sz.x, p0.y + sz.y), true);

        ImGui::InvisibleButton("##3d-canvas", sz, ImGuiButtonFlags_MouseButtonLeft | ImGuiButtonFlags_MouseButtonRight);
        const bool hovered = ImGui::IsItemHovered();
        const ImGuiIO& io = ImGui::GetIO();
        if (ImGui::IsItemActive()) {
            if (ImGui::IsMouseDragging(ImGuiMouseButton_Left)) {
                cam_yaw -= io.MouseDelta.x * 0.01f;
                cam_pitch = std::clamp(cam_pitch + io.MouseDelta.y * 0.01f, -1.48f, 1.48f);
            } else if (ImGui::IsMouseDragging(ImGuiMouseButton_Right)) {
                const float pan = cam_dist * 0.002f;
                cam_target.x -= std::cos(cam_yaw) * io.MouseDelta.x * pan;
                cam_target.z += std::sin(cam_yaw) * io.MouseDelta.x * pan;
                cam_target.y += io.MouseDelta.y * pan;
            }
        }
        if (hovered && std::fabs(io.MouseWheel) > 0.01f) {
            cam_dist = std::clamp(cam_dist * std::pow(0.88f, io.MouseWheel), 15.0f, 50000.0f);
        }

        // Camera basis
        const Vec3 eye = {
            cam_target.x + cam_dist * std::cos(cam_pitch) * std::sin(cam_yaw),
            cam_target.y + cam_dist * std::sin(cam_pitch),
            cam_target.z + cam_dist * std::cos(cam_pitch) * std::cos(cam_yaw),
        };
        const Vec3 fwd = norm3(cam_target - eye);
        const Vec3 right = norm3(cross3(fwd, {0.0f, 1.0f, 0.0f}));
        const Vec3 up = cross3(right, fwd);
        const float fov_f = sz.y * 0.95f;
        const float cx = p0.x + sz.x * 0.5f;
        const float cy = p0.y + sz.y * 0.5f;

        auto project = [&](const Vec3& wp, ImVec2& sp, float& depth) -> bool {
            const Vec3 d = wp - eye;
            const float z = dot3(d, fwd);
            if (z <= 1.0f) return false;
            const float x = dot3(d, right);
            const float y = dot3(d, up);
            sp.x = cx + (x / z) * fov_f;
            sp.y = cy - (y / z) * fov_f;
            depth = z;
            return true;
        };

        auto draw_seg = [&](const Vec3& a, const Vec3& b, ImU32 col, float th = 1.0f) {
            ImVec2 sa, sb;
            float da, db;
            if (project(a, sa, da) && project(b, sb, db)) dl->AddLine(sa, sb, col, th);
        };

        // Ground grid (Y=0)
        if (show_grid) {
            const float step = 100.0f;
            for (int i = -6; i <= 6; ++i) {
                const float v = i * step;
                const ImU32 gc = i == 0 ? IM_COL32(90, 110, 135, 160) : IM_COL32(55, 65, 80, 110);
                draw_seg({v, 0.0f, -600.0f}, {v, 0.0f, 600.0f}, gc);
                draw_seg({-600.0f, 0.0f, v}, {600.0f, 0.0f, v}, gc);
            }
        }
        // XYZ axes
        if (show_axes) {
            draw_seg({0, 0, 0}, {160, 0, 0}, IM_COL32(235, 85, 85, 220), 2.0f);
            draw_seg({0, 0, 0}, {0, 160, 0}, IM_COL32(90, 220, 110, 220), 2.0f);
            draw_seg({0, 0, 0}, {0, 0, 160}, IM_COL32(95, 165, 245, 220), 2.0f);
        }
        // 180cm Hunter reference silhouette box (helps scale monsters & weapons!)
        if (show_hunter_ref) {
            const Vec3 h0 = {-30, 0, -25}, h1 = {30, 180, 25};
            const ImU32 hc = IM_COL32(245, 198, 72, 160);
            const Vec3 c[8] = {
                {h0.x, h0.y, h0.z}, {h1.x, h0.y, h0.z}, {h1.x, h1.y, h0.z}, {h0.x, h1.y, h0.z},
                {h0.x, h0.y, h1.z}, {h1.x, h0.y, h1.z}, {h1.x, h1.y, h1.z}, {h0.x, h1.y, h1.z},
            };
            const int e[12][2] = {{0,1},{1,2},{2,3},{3,0},{4,5},{5,6},{6,7},{7,4},{0,4},{1,5},{2,6},{3,7}};
            for (const auto& ed : e) draw_seg(c[ed[0]], c[ed[1]], hc, 1.3f);
        }

        // Transform & project mesh triangles (cap software sort at 12,000 tris for 60 FPS smoothness)
        std::vector<Vec3> tverts(mesh.positions.size());
        for (size_t i = 0; i < mesh.positions.size(); ++i) {
            tverts[i] = apply_transform_point(mesh.positions[i], tf);
        }
        struct DrawTri {
            ImVec2 p[3];
            float depth;
            float shade;
        };
        std::vector<DrawTri> dtris;
        const size_t tri_step = std::max<size_t>(1, mesh.triangles.size() / 12000);
        dtris.reserve(std::min<size_t>(mesh.triangles.size(), 12000));
        const Vec3 light_dir = norm3({0.55f, 0.85f, 0.45f});

        for (size_t ti = 0; ti < mesh.triangles.size(); ti += tri_step) {
            const auto& t = mesh.triangles[ti];
            const Vec3& a = tverts[t[0]];
            const Vec3& b = tverts[tf.flip_winding ? t[2] : t[1]];
            const Vec3& c = tverts[tf.flip_winding ? t[1] : t[2]];
            ImVec2 sa, sb, sc;
            float da, db, dc;
            if (!project(a, sa, da) || !project(b, sb, db) || !project(c, sc, dc)) continue;
            const float cross2d = (sb.x - sa.x) * (sc.y - sa.y) - (sb.y - sa.y) * (sc.x - sa.x);
            if (backface_cull && shade_mode != 1 && cross2d > 0.0f) continue;
            const Vec3 n = norm3(cross3(b - a, c - a));
            const float ndl = std::max(0.18f, 0.25f + 0.75f * std::fabs(dot3(n, light_dir)));
            dtris.push_back({{sa, sb, sc}, (da + db + dc) * (1.0f / 3.0f), ndl});
        }
        std::sort(dtris.begin(), dtris.end(), [](const DrawTri& x, const DrawTri& y) { return x.depth > y.depth; });

        for (const auto& dt : dtris) {
            if (shade_mode == 0 || shade_mode == 2) {
                const int r = std::clamp(static_cast<int>(95 + 135 * dt.shade), 0, 255);
                const int g = std::clamp(static_cast<int>(130 + 105 * dt.shade), 0, 255);
                const int bl = std::clamp(static_cast<int>(165 + 80 * dt.shade), 0, 255);
                dl->AddTriangleFilled(dt.p[0], dt.p[1], dt.p[2], IM_COL32(r, g, bl, 235));
            }
            if (shade_mode == 1 || shade_mode == 2) {
                const ImU32 wc = shade_mode == 1 ? IM_COL32(125, 210, 255, 210) : IM_COL32(25, 38, 52, 110);
                dl->AddTriangle(dt.p[0], dt.p[1], dt.p[2], wc, 1.0f);
            }
        }

        // HUD overlay in viewport corner
        Vec3 bmin, bmax;
        if (compute_transformed_bounds(mesh, tf, bmin, bmax)) {
            char hud[256];
            std::snprintf(hud, sizeof hud, "%s | V:%zu T:%zu | Size: %.1f x %.1f x %.1f | Y:[%.1f, %.1f]",
                          mesh.format.c_str(), mesh.positions.size(), mesh.triangles.size(),
                          bmax.x - bmin.x, bmax.y - bmin.y, bmax.z - bmin.z, bmin.y, bmax.y);
            dl->AddRectFilled(ImVec2(p0.x + 8, p0.y + 8), ImVec2(p0.x + sz.x - 8, p0.y + 30), IM_COL32(12, 16, 22, 195), 4.0f);
            dl->AddText(ImVec2(p0.x + 14, p0.y + 12), IM_COL32(232, 238, 246, 255), hud);
            dl->AddText(ImVec2(p0.x + 14, p0.y + sz.y - 22), IM_COL32(160, 175, 195, 220),
                        tr("LMB: Orbit | RMB: Pan | Wheel: Zoom | Yellow box = 180cm Hunter Ref",
                           "左键旋转 | 右键平移 | 滚轮缩放 | 黄色框 = 180cm 猎人身高标尺"));
        }
        dl->PopClipRect();
    }
    ImGui::EndChild();

    ImGui::SameLine();

    // Right: Model Transform & Export Inspector
    ImGui::BeginChild("model-inspector-card", ImVec2(ctrl_w, panel_h), true);
    {
        ImGui::TextUnformatted(tr("Display & Camera", "显示与视角"));
        ImGui::Separator();
        const char* modes[] = {tr("Solid", "实体光照"), tr("Wireframe", "线框"), tr("Solid + Wire", "实体+线框")};
        ImGui::Combo(tr("Shade", "着色"), &shade_mode, modes, 3);
        ImGui::Checkbox(tr("Ground Grid", "地面网格"), &show_grid);
        ImGui::SameLine();
        ImGui::Checkbox(tr("180cm Hunter", "猎人身高框"), &show_hunter_ref);
        ImGui::Checkbox(tr("Axes", "坐标轴"), &show_axes);
        ImGui::SameLine();
        ImGui::Checkbox(tr("Backface Cull", "背面剔除"), &backface_cull);
        if (ImGui::Button(tr("Fit Camera", "居中适应"))) fit_camera();
        ImGui::SameLine();
        if (ImGui::Button(tr("Reset Transform", "重置变换"))) tf = ModelTransform{};

        ImGui::Spacing();
        ImGui::TextUnformatted(tr("Model Modification (Non-Destructive)", "模型修改（实时预览）"));
        ImGui::Separator();
        ImGui::DragFloat(tr("Uniform Scale", "等比缩放"), &tf.scale_uniform, 0.01f, 0.0001f, 1000.0f, "%.4f");
        if (ImGui::Button("x100")) tf.scale_uniform *= 100.0f;
        ImGui::SameLine();
        if (ImGui::Button("x0.01")) tf.scale_uniform *= 0.01f;
        ImGui::SameLine();
        if (ImGui::Button("x1.25")) tf.scale_uniform *= 1.25f;
        ImGui::SameLine();
        if (ImGui::Button("x0.8")) tf.scale_uniform *= 0.8f;

        ImGui::DragFloat3(tr("Scale XYZ", "三轴缩放"), tf.scale, 0.01f, 0.001f, 100.0f, "%.3f");
        ImGui::DragFloat3(tr("Rotate XYZ", "三轴旋转"), tf.rot_deg, 0.5f, -360.0f, 360.0f, "%.1f");
        if (ImGui::Button("Z->Y (-90X)")) tf.rot_deg[0] -= 90.0f;
        ImGui::SameLine();
        if (ImGui::Button("Y->Z (+90X)")) tf.rot_deg[0] += 90.0f;
        ImGui::SameLine();
        if (ImGui::Button("Flip 180Y")) tf.rot_deg[1] += 180.0f;

        ImGui::DragFloat3(tr("Offset XYZ", "位置偏移"), tf.offset, 1.0f, -10000.0f, 10000.0f, "%.1f");
        if (ImGui::Button(tr("Ground Y=0", "脚底贴地 Y=0"))) {
            Vec3 mn, mx;
            if (compute_transformed_bounds(mesh, tf, mn, mx)) tf.offset[1] -= mn.y;
        }
        ImGui::SameLine();
        if (ImGui::Button(tr("Center XZ", "居中归零 XZ"))) {
            Vec3 mn, mx;
            if (compute_transformed_bounds(mesh, tf, mn, mx)) {
                tf.offset[0] -= (mn.x + mx.x) * 0.5f;
                tf.offset[2] -= (mn.z + mx.z) * 0.5f;
            }
        }
        ImGui::Checkbox(tr("Flip Winding / Normals", "翻转面片绕序"), &tf.flip_winding);

        ImGui::Spacing();
        ImGui::TextUnformatted(tr("Bake & Export (auto .bak)", "烘焙并导出（覆写自动备份 .bak）"));
        ImGui::Separator();
        ImGui::InputTextWithHint("##export-path", tr("Output .obj or .glb path...", "导出 .obj 或 .glb 路径..."), &export_path);
        const char* fmts[] = {"Wavefront .obj", "glTF 2.0 .glb"};
        ImGui::Combo(tr("Format", "导出格式"), &export_format, fmts, 2);
        if (ImGui::Button(tr("Export Modified Model", "导出修改后的模型"), ImVec2(-1.0f, 0.0f))) {
            if (export_path.empty()) {
                status = tr("Please specify an output path.", "请先填写导出文件路径。");
                status_is_error = true;
            } else {
                std::string err;
                const bool ok = export_format == 0 ? export_mesh_obj(mesh, tf, export_path, err)
                                                   : export_mesh_glb(mesh, tf, export_path, err);
                status = ok ? (std::string(tr("Exported: ", "已导出: ")) + export_path) : err;
                status_is_error = !ok;
                if (ok) log += "[model] exported -> " + export_path + "\n";
            }
        }
        if (!mesh.info_note.empty()) {
            ImGui::Spacing();
            ImGui::TextWrapped("%s", mesh.info_note.c_str());
        }
    }
    ImGui::EndChild();
}

}  // namespace rmwb
