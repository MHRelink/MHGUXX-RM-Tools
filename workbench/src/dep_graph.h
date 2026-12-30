// Pure dependency-graph model, cycle detection, layered layout and edge routing
// for the Workbench Load plan > dependency graph view.
//
// This header has no ImGui/SDL dependency: it turns the existing
// `rmtool deps --json <workspace>` report into a deterministic model
// (nodes/edges/cycles/aliases), computes layered coordinates and cubic edge
// routes, and is exercised by `--self-test` (pure + state-level fixtures).
// No Python/CLI changes are required; all data comes from the documented
// `deps --json` schema, read defensively so an older/partial report never
// crashes the UI.
#pragma once

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <cstdio>
#include <functional>
#include <map>
#include <string>
#include <unordered_map>
#include <utility>
#include <vector>

#include <nlohmann/json.hpp>

namespace depgraph {

using json = nlohmann::json;

// Relation kinds rendered by the graph.  Dependencies come from `edges[]`,
// conflicts/soft conflicts from `conflicts[]`/`soft_conflicts[]` (only active
// relations: `conflict == true`), advisories from `advisories[]` and load-order
// constraints from `load_order[]` (skipped when the same pair already has a
// dependency/advisory edge, so `dep-user after dep-lib` does not draw twice).
enum class EdgeKind { Required = 0, Optional, Conflict, SoftConflict, Recommends, Suggests, LoadOrder };

inline bool is_wait_edge(EdgeKind kind) {
    return kind == EdgeKind::Required || kind == EdgeKind::Optional || kind == EdgeKind::LoadOrder;
}

struct Node {
    std::string id;
    std::string version;
    std::string kind;
    std::string dir;
    std::vector<std::string> provides;
    std::vector<std::string> issues;
    std::vector<int> cycle_ids;
    bool installed = false;   // from mods[]
    bool in_order = false;    // appears in order[]
    bool invalid = false;     // installed but excluded from the load order / manifest error
    bool unresolved = false;  // synthetic target node (missing dependency / alias / advisory / order target)
    bool cycle = false;       // part of a cycle
    bool has_error = false;   // at least one error issue attached
    bool has_warning = false; // at least one warning issue attached
    int order = -1;           // 0-based load order index, -1 when absent
    int layer = 0;            // layout layer (computed by compute_layout)
};

struct Edge {
    int from = -1;
    int to = -1;
    EdgeKind kind = EdgeKind::Required;
    std::string from_id;        // declaring mod id
    std::string to_id;          // declared target name (alias or mod id)
    std::string target;         // resolved node id (provider for alias, else to_id)
    std::string alias;          // alias name when resolved through `provides`
    std::vector<std::string> providers;  // "id version" candidates from the report
    std::string range;
    std::string issue;
    std::string order_label;    // "after" / "before" for LoadOrder edges
    bool optional = false;
    bool satisfied = true;
    bool conflict = false;
    bool cycle = false;
    bool unresolved = false;
    bool alias_resolved = false;
};

struct CycleInfo {
    std::vector<int> nodes;  // node indices in cycle order (without trailing repeat)
    std::vector<int> edges;  // model edge indices participating in the cycle
    std::string label;       // "a -> b -> a"
};

struct Model {
    bool valid = false;
    bool ok = false;
    std::string error;
    std::vector<Node> nodes;
    std::vector<Edge> edges;
    std::vector<CycleInfo> cycles;
    std::vector<std::string> order;
    std::vector<std::string> aliases;  // "alias -> provider, ..." in report order
    std::unordered_map<std::string, int> node_index;
    // Strongly connected components over dependency + load-order edges (used
    // for cycle membership/edge highlighting; `cycles[]` is authoritative for
    // elementary cycle labels, SCC is the fallback/completion).
    std::vector<int> scc;
    std::vector<std::vector<int>> scc_members;
    std::vector<bool> scc_cyclic;
    int cycle_count = 0;
    int invalid_nodes = 0;
    int unresolved_nodes = 0;
    int error_count = 0;
    int warning_count = 0;
    int conflict_count = 0;
    int soft_conflict_count = 0;
    int advisory_count = 0;
    int optional_count = 0;
    int alias_count = 0;
    int order_edge_count = 0;
    int unsatisfied_count = 0;
    int dependency_edge_count = 0;
};

struct Point {
    float x = 0.0f;
    float y = 0.0f;
};

struct NodeBox {
    float x = 0.0f;
    float y = 0.0f;
    float w = 0.0f;
    float h = 0.0f;
    int layer = 0;
    int col = 0;
    int row = 0;
};

struct LayoutOptions {
    float node_w = 170.0f;
    float node_h = 44.0f;
    float row_gap = 10.0f;
    float col_gap = 18.0f;
    float min_layer_gap = 84.0f;   // widened when labeled edges cross the gap
    float margin_x = 26.0f;
    float margin_y = 20.0f;
    int max_rows = 7;              // max rows per column; balanced into columns
    float label_font_size = 12.5f; // used to estimate label widths for layer gaps
    float label_pad = 18.0f;
    float arc_bulge = 24.0f;
    float labeled_arc_bulge = 46.0f;
    float loop_bulge = 46.0f;
};

// Cubic bezier route from the source node border to the target node border.
// `same_layer` edges (cycle/SCC members, mutual relations) arc sideways; all
// routes are cubic so drawing, hit-testing and label placement share one path.
struct EdgeRoute {
    Point p0, p1, p2, p3;
    Point label_pos;
    bool same_layer = false;
    bool self_loop = false;
    float bulge = 0.0f;  // signed sideways bulge for same-layer arcs
};

struct Layout {
    std::vector<NodeBox> boxes;
    std::vector<EdgeRoute> routes;
    std::vector<float> layer_left;
    std::vector<float> layer_right;
    std::vector<float> layer_top;
    std::vector<float> layer_bottom;
    int layers = 0;
    float width = 0.0f;
    float height = 0.0f;
};

struct View {
    float zoom = 1.0f;
    float pan_x = 0.0f;
    float pan_y = 0.0f;
};

inline const char* edge_kind_key(EdgeKind kind) {
    switch (kind) {
        case EdgeKind::Required: return "required";
        case EdgeKind::Optional: return "optional";
        case EdgeKind::Conflict: return "conflict";
        case EdgeKind::SoftConflict: return "soft-conflict";
        case EdgeKind::Recommends: return "recommends";
        case EdgeKind::Suggests: return "suggests";
        case EdgeKind::LoadOrder: return "load-order";
    }
    return "required";
}

// Bilingual edge labels (drawn on the canvas and asserted by --self-test).
// Labels are deliberately compact and ASCII-arrow ("->"), because the ImGui
// CJK common-range fonts used for canvas text do not include U+2192.
inline std::string edge_label(const Edge& e, bool zh) {
    auto arrow = [&](const std::string& alias, const std::string& target) {
        return alias + " -> " + target;
    };
    std::string out;
    switch (e.kind) {
        case EdgeKind::Required:
            if (e.alias_resolved || !e.alias.empty()) {
                out = (zh ? "别名: " : "alias: ") + arrow(e.alias, e.target);
                if (!e.alias_resolved) out = (zh ? "别名: " : "alias: ") + e.alias + " -> ?";
            }
            if (!e.satisfied) {
                if (!out.empty()) out += zh ? " · 未满足" : " · unsatisfied";
                else if (e.unresolved) out = (zh ? "缺失: " : "missing: ") + e.to_id;
                else out = (zh ? "未满足: " : "unsatisfied: ") + e.to_id;
            }
            break;
        case EdgeKind::Optional:
            if (e.alias_resolved || !e.alias.empty()) {
                out = (zh ? "可选别名: " : "optional alias: ") + arrow(e.alias, e.target);
            } else if (!e.satisfied) {
                out = (zh ? "可选: " : "optional: ") + e.to_id;
            }
            if (!e.satisfied) out += e.unresolved ? (zh ? " · 缺失" : " · missing") : (zh ? " · 未满足" : " · unsatisfied");
            break;
        case EdgeKind::Conflict:
            out = zh ? "冲突" : "conflict";
            break;
        case EdgeKind::SoftConflict:
            out = zh ? "软冲突" : "soft conflict";
            break;
        case EdgeKind::Recommends:
            out = zh ? "推荐: " : "recommends: ";
            out += (e.alias_resolved || !e.alias.empty()) ? arrow(e.alias, e.target) : e.to_id;
            if (!e.satisfied) out += e.unresolved ? (zh ? " · 缺失" : " · missing") : (zh ? " · 未满足" : " · unsatisfied");
            break;
        case EdgeKind::Suggests:
            out = zh ? "建议: " : "suggests: ";
            out += (e.alias_resolved || !e.alias.empty()) ? arrow(e.alias, e.target) : e.to_id;
            if (!e.satisfied) out += e.unresolved ? (zh ? " · 缺失" : " · missing") : (zh ? " · 未满足" : " · unsatisfied");
            break;
        case EdgeKind::LoadOrder: {
            const bool after = e.order_label != "before";
            out = after ? (zh ? "晚于" : "after") : (zh ? "早于" : "before");
            if (e.alias_resolved || !e.alias.empty()) out += ": " + arrow(e.alias, e.target);
            if (!e.satisfied) out += e.unresolved ? (zh ? " · 缺失" : " · missing") : (zh ? " · 未满足" : " · unsatisfied");
            break;
        }
    }
    return out;
}

namespace detail {

inline std::string jstr(const json& object, const char* key, const std::string& fallback = std::string()) {
    if (!object.is_object() || !object.contains(key)) return fallback;
    const json& value = object[key];
    return value.is_string() ? value.get<std::string>() : fallback;
}

inline bool jbool(const json& object, const char* key, bool fallback) {
    if (!object.is_object() || !object.contains(key)) return fallback;
    const json& value = object[key];
    return value.is_boolean() ? value.get<bool>() : fallback;
}

inline const json& jarr(const json& object, const char* key) {
    static const json empty = json::array();
    if (!object.is_object() || !object.contains(key) || !object[key].is_array()) return empty;
    return object[key];
}

inline const json& jobj(const json& object, const char* key) {
    static const json empty = json::object();
    if (!object.is_object() || !object.contains(key) || !object[key].is_object()) return empty;
    return object[key];
}

inline std::string trim(std::string value) {
    size_t b = 0;
    size_t e = value.size();
    while (b < e && (value[b] == ' ' || value[b] == '\t' || value[b] == '\r' || value[b] == '\n')) ++b;
    while (e > b && (value[e - 1] == ' ' || value[e - 1] == '\t' || value[e - 1] == '\r' || value[e - 1] == '\n')) --e;
    return value.substr(b, e - b);
}

inline std::string join(const std::vector<std::string>& items, const char* sep) {
    std::string out;
    for (size_t i = 0; i < items.size(); ++i) {
        if (i) out += sep;
        out += items[i];
    }
    return out;
}

inline std::string cycle_label(const std::vector<std::string>& ids) {
    if (ids.empty()) return {};
    std::string out;
    for (const auto& id : ids) {
        out += id;
        out += " -> ";
    }
    out += ids.front();
    return out;
}

// Tarjan SCC (deterministic for a given adjacency order).  Returns component
// count; `comp[i]` is the component id, `members[c]` its node indices.
inline int compute_scc(const std::vector<std::vector<int>>& adj, std::vector<int>& comp, std::vector<std::vector<int>>& members) {
    const int n = static_cast<int>(adj.size());
    comp.assign(static_cast<size_t>(n), -1);
    members.clear();
    std::vector<int> index(static_cast<size_t>(n), -1);
    std::vector<int> low(static_cast<size_t>(n), 0);
    std::vector<int> stack;
    std::vector<char> on_stack(static_cast<size_t>(n), 0);
    int next_index = 0;
    int comp_count = 0;
    std::function<void(int)> dfs = [&](int v) {
        index[static_cast<size_t>(v)] = low[static_cast<size_t>(v)] = next_index++;
        stack.push_back(v);
        on_stack[static_cast<size_t>(v)] = 1;
        for (const int w : adj[static_cast<size_t>(v)]) {
            if (index[static_cast<size_t>(w)] < 0) {
                dfs(w);
                low[static_cast<size_t>(v)] = std::min(low[static_cast<size_t>(v)], low[static_cast<size_t>(w)]);
            } else if (on_stack[static_cast<size_t>(w)]) {
                low[static_cast<size_t>(v)] = std::min(low[static_cast<size_t>(v)], index[static_cast<size_t>(w)]);
            }
        }
        if (low[static_cast<size_t>(v)] == index[static_cast<size_t>(v)]) {
            members.emplace_back();
            for (;;) {
                const int w = stack.back();
                stack.pop_back();
                on_stack[static_cast<size_t>(w)] = 0;
                comp[static_cast<size_t>(w)] = comp_count;
                members.back().push_back(w);
                if (w == v) break;
            }
            ++comp_count;
        }
    };
    for (int v = 0; v < n; ++v) {
        if (index[static_cast<size_t>(v)] < 0) dfs(v);
    }
    return comp_count;
}

inline int ensure_node(Model& model, const std::string& id) {
    if (id.empty()) return -1;
    auto it = model.node_index.find(id);
    if (it != model.node_index.end()) return it->second;
    Node node;
    node.id = id;
    node.unresolved = true;
    node.installed = false;
    const int index = static_cast<int>(model.nodes.size());
    model.nodes.push_back(node);
    model.node_index[id] = index;
    return index;
}

inline std::vector<std::string> provider_ids(const json& providers) {
    std::vector<std::string> ids;
    if (!providers.is_array()) return ids;
    for (const auto& provider : providers) {
        if (provider.is_object()) {
            const std::string id = jstr(provider, "id");
            if (!id.empty()) ids.push_back(id);
        } else if (provider.is_string() && !provider.get<std::string>().empty()) {
            ids.push_back(provider.get<std::string>());
        }
    }
    return ids;
}

}  // namespace detail

// Build the graph model from a `rmtool deps --json <workspace>` report.
// `valid` is true when the report has a `mods` array and a graph can be built;
// `ok` mirrors the CLI `ok` flag (false when dependencies/conflicts/cycles were
// found).  Never throws on malformed/partial JSON.
inline Model build_model(const json& report) {
    Model model;
    using namespace detail;
    if (!report.is_object() || !report.contains("mods") || !report["mods"].is_array()) {
        model.error = "invalid deps report: missing mods array";
        return model;
    }
    model.ok = jbool(report, "ok", false);
    model.valid = true;

    // --- mods -> real nodes (report order = folder-name order) ---------------
    for (const auto& mod : report["mods"]) {
        if (!mod.is_object()) continue;
        const std::string raw_id = trim(jstr(mod, "id"));
        const std::string dir = jstr(mod, "dir");
        std::string id = raw_id;
        if (id.empty()) id = dir.empty() ? std::string() : std::string("(unnamed)");
        if (id.empty()) continue;
        if (model.node_index.count(id)) {
            // Duplicate ids are reported by the CLI as errors; keep the first
            // canonical node and attach the duplicate's issues to it later.
            continue;
        }
        Node node;
        node.id = id;
        node.version = jstr(mod, "version");
        node.kind = jstr(mod, "kind");
        node.dir = dir;
        node.installed = true;
        node.unresolved = false;
        for (const auto& alias : jarr(mod, "provides")) {
            if (alias.is_string() && !alias.get<std::string>().empty()) node.provides.push_back(alias.get<std::string>());
        }
        model.node_index[id] = static_cast<int>(model.nodes.size());
        model.nodes.push_back(std::move(node));
    }

    // --- load order -> in_order/order index ----------------------------------
    bool has_order = false;
    for (const auto& item : jarr(report, "order")) {
        if (!item.is_string()) continue;
        const std::string id = item.get<std::string>();
        if (id.empty()) continue;
        has_order = true;
        model.order.push_back(id);
        auto it = model.node_index.find(id);
        if (it == model.node_index.end()) continue;
        Node& node = model.nodes[static_cast<size_t>(it->second)];
        if (!node.in_order) {
            node.in_order = true;
            node.order = static_cast<int>(model.order.size()) - 1;
        }
    }

    // --- aliases: {alias: [provider ids]} ------------------------------------
    std::map<std::string, std::vector<std::string>> alias_map;
    const json& aliases = jobj(report, "aliases");
    for (auto it = aliases.begin(); it != aliases.end(); ++it) {
        std::vector<std::string> providers;
        if (it.value().is_array()) {
            for (const auto& item : it.value()) {
                if (item.is_string() && !item.get<std::string>().empty()) providers.push_back(item.get<std::string>());
            }
        }
        if (providers.empty()) continue;
        alias_map[it.key()] = providers;
        model.aliases.push_back(it.key() + " -> " + join(providers, ", "));
    }

    auto attach_node = [&](int from, int to, EdgeKind kind, bool optional, bool satisfied, bool conflict, bool alias_resolved,
                           const std::string& alias, const std::string& target, const std::vector<std::string>& providers,
                           const std::string& range, const std::string& issue, const std::string& order_label) {
        Edge edge;
        edge.from = from;
        edge.to = to;
        edge.kind = kind;
        edge.from_id = model.nodes[static_cast<size_t>(from)].id;
        edge.to_id = target;
        edge.target = model.nodes[static_cast<size_t>(to)].id;
        edge.alias = alias;
        edge.providers = providers;
        edge.range = range;
        edge.issue = issue;
        edge.order_label = order_label;
        edge.optional = optional;
        edge.satisfied = satisfied;
        edge.conflict = conflict;
        edge.alias_resolved = alias_resolved;
        edge.unresolved = model.nodes[static_cast<size_t>(to)].unresolved;
        model.edges.push_back(std::move(edge));
    };

    auto provider_strings = [](const json& providers) {
        std::vector<std::string> out;
        if (!providers.is_array()) return out;
        for (const auto& provider : providers) {
            if (!provider.is_object()) continue;
            const std::string id = jstr(provider, "id");
            if (id.empty()) continue;
            std::string text = id;
            const std::string version = jstr(provider, "version");
            if (!version.empty()) text += " " + version;
            out.push_back(text);
        }
        return out;
    };

    // Resolve an edge/advisory/load-order target: exact mod id first, then
    // alias providers, else a synthetic unresolved node.
    auto resolve_target = [&](const std::string& raw, bool prefer_alias, bool& alias_resolved, std::string& alias, int& out_index) {
        const std::string target = trim(raw);
        alias.clear();
        alias_resolved = false;
        if (!prefer_alias) {
            auto exact = model.node_index.find(target);
            if (exact != model.node_index.end()) {
                out_index = exact->second;
                return;
            }
            auto found = alias_map.find(target);
            if (found != alias_map.end() && !found->second.empty()) {
                alias = target;
                alias_resolved = true;
                out_index = ensure_node(model, found->second.front());
                return;
            }
            out_index = ensure_node(model, target);
            return;
        }
        // Dependency/advisory edge that the CLI already resolved via alias:
        // the target name is the alias, the provider node is the real target.
        alias = target;
        alias_resolved = true;
        out_index = ensure_node(model, target);
    };

    // --- dependency edges ----------------------------------------------------
    for (const auto& item : jarr(report, "edges")) {
        if (!item.is_object()) continue;
        const std::string from_id = trim(jstr(item, "from"));
        const std::string to_id = trim(jstr(item, "to"));
        if (from_id.empty() || to_id.empty()) continue;
        const int from = ensure_node(model, from_id);
        if (from < 0) continue;
        const bool alias_flag = jbool(item, "alias", false);
        std::vector<std::string> providers = provider_ids(jarr(item, "providers"));
        const std::vector<std::string> provider_texts = provider_strings(jarr(item, "providers"));
        int to = -1;
        std::string alias;
        bool alias_resolved = false;
        if (alias_flag && !providers.empty()) {
            alias = to_id;
            alias_resolved = true;
            to = ensure_node(model, providers.front());
        } else if (alias_flag) {
            alias = to_id;
            to = ensure_node(model, to_id);
        } else {
            to = ensure_node(model, to_id);
        }
        if (to < 0) continue;
        attach_node(from, to, jbool(item, "optional", false) ? EdgeKind::Optional : EdgeKind::Required, jbool(item, "optional", false),
                    jbool(item, "satisfied", true), false, alias_resolved, alias, to_id, provider_texts, jstr(item, "range"),
                    jstr(item, "issue"), "");
    }
    const size_t dependency_end = model.edges.size();
    (void)dependency_end;

    // --- active conflicts / soft conflicts (red / orange) --------------------
    auto add_conflicts = [&](const char* key, EdgeKind kind) {
        for (const auto& item : jarr(report, key)) {
            if (!item.is_object()) continue;
            if (!jbool(item, "conflict", false)) continue;  // declaration without an installed match: no active relation
            const std::string from_id = trim(jstr(item, "from"));
            const std::string to_id = trim(jstr(item, "to"));
            if (from_id.empty() || to_id.empty()) continue;
            const int from = ensure_node(model, from_id);
            auto exact = model.node_index.find(to_id);
            int to = exact != model.node_index.end() ? exact->second : ensure_node(model, to_id);
            if (from < 0 || to < 0) continue;
            std::vector<std::string> providers;
            if (item.contains("installed_version") && item["installed_version"].is_string())
                providers.push_back(to_id + " " + item["installed_version"].get<std::string>());
            // `conflicts`/`soft_conflicts` carry no `issue` field; the relation
            // kind + `conflict` flag already express the state in tooltips.
            attach_node(from, to, kind, false, false, true, false, "", to_id, providers, jstr(item, "range"),
                        jstr(item, "issue"), "");
        }
    };
    add_conflicts("conflicts", EdgeKind::Conflict);
    add_conflicts("soft_conflicts", EdgeKind::SoftConflict);

    // --- advisories (recommends / suggests) ----------------------------------
    for (const auto& item : jarr(report, "advisories")) {
        if (!item.is_object()) continue;
        const std::string from_id = trim(jstr(item, "from"));
        const std::string to_id = trim(jstr(item, "to"));
        if (from_id.empty() || to_id.empty()) continue;
        const std::string tier = jstr(item, "tier");
        EdgeKind kind;
        if (tier == "recommends") kind = EdgeKind::Recommends;
        else if (tier == "suggests") kind = EdgeKind::Suggests;
        else continue;
        const int from = ensure_node(model, from_id);
        if (from < 0) continue;
        const bool alias_flag = jbool(item, "alias", false);
        const std::vector<std::string> providers = provider_ids(jarr(item, "providers"));
        const std::vector<std::string> provider_texts = provider_strings(jarr(item, "providers"));
        std::string alias;
        bool alias_resolved = false;
        int to = -1;
        if (alias_flag && !providers.empty()) {
            alias = to_id;
            alias_resolved = true;
            to = ensure_node(model, providers.front());
        } else {
            if (alias_flag) alias = to_id;
            to = ensure_node(model, to_id);
        }
        if (to < 0) continue;
        attach_node(from, to, kind, true, jbool(item, "satisfied", true), false, alias_resolved, alias, to_id, provider_texts,
                    jstr(item, "range"), jstr(item, "issue"), "");
    }

    // --- load_order after/before (only when not already a relation edge) -----
    for (const auto& entry : jarr(report, "load_order")) {
        if (!entry.is_object()) continue;
        const std::string mod = trim(jstr(entry, "mod"));
        if (mod.empty()) continue;
        const int from = ensure_node(model, mod);
        if (from < 0) continue;
        auto add_order = [&](const char* key, const char* label) {
            for (const auto& raw : jarr(entry, key)) {
                if (!raw.is_string()) continue;
                const std::string target_name = trim(raw.get<std::string>());
                if (target_name.empty()) continue;
                bool alias_resolved = false;
                std::string alias;
                int to = -1;
                resolve_target(target_name, false, alias_resolved, alias, to);
                if (to < 0) continue;
                bool duplicate = false;
                for (const auto& existing : model.edges) {
                    if (existing.from != from || existing.to != to) continue;
                    if (is_wait_edge(existing.kind) || existing.kind == EdgeKind::Recommends || existing.kind == EdgeKind::Suggests ||
                        existing.kind == EdgeKind::Conflict || existing.kind == EdgeKind::SoftConflict) {
                        // A dependency/advisory/conflict relation already links this
                        // pair; a parallel load-order edge would only add noise.
                        if (existing.kind != EdgeKind::LoadOrder || existing.order_label == label) duplicate = true;
                    }
                }
                if (duplicate) continue;
                const bool missing = model.nodes[static_cast<size_t>(to)].unresolved;
                attach_node(from, to, EdgeKind::LoadOrder, true, !missing, false, alias_resolved, alias, target_name, {},
                            "", missing ? "load-order-missing" : "", label);
            }
        };
        add_order("after", "after");
        add_order("before", "before");
    }

    // --- issues: attach messages + counts to nodes ---------------------------
    for (const auto& item : jarr(report, "issues")) {
        if (!item.is_object()) continue;
        const std::string severity = jstr(item, "severity");
        const std::string code = jstr(item, "code");
        const std::string mod = trim(jstr(item, "mod"));
        const std::string peer = trim(jstr(item, "peer"));
        std::string message = jstr(item, "message");
        if (message.empty()) message = code;
        if (severity == "error") ++model.error_count;
        else if (severity == "warning") ++model.warning_count;
        auto attach_issue = [&](const std::string& id) {
            if (id.empty()) return;
            auto it = model.node_index.find(id);
            if (it == model.node_index.end()) return;
            Node& node = model.nodes[static_cast<size_t>(it->second)];
            if (std::find(node.issues.begin(), node.issues.end(), message) == node.issues.end()) node.issues.push_back(message);
            if (severity == "error") node.has_error = true;
            else if (severity == "warning") node.has_warning = true;
            if (severity == "error" && (code == "id-mismatch" || code == "bad-manifest" || code == "bad-id" || code == "bad-provides" ||
                                        code == "duplicate-id" || code == "bad-section")) {
                if (node.installed) node.invalid = true;
            }
        };
        attach_issue(mod);
        if (peer != mod) attach_issue(peer);
    }

    // --- invalid nodes: excluded from the load order -------------------------
    for (auto& node : model.nodes) {
        if (!node.installed) continue;
        if (has_order && !node.in_order) node.invalid = true;
    }

    // --- cycles: `cycles[]` is authoritative; SCC completes/marks edges ------
    // SCC over wait edges (dependencies + load order); conflicts/advisories do
    // not make a dependency cycle.
    const int node_count = static_cast<int>(model.nodes.size());
    std::vector<std::vector<int>> wait_adj(static_cast<size_t>(node_count));
    std::vector<bool> self_loop(static_cast<size_t>(node_count), false);
    for (const auto& edge : model.edges) {
        if (!is_wait_edge(edge.kind)) continue;
        if (edge.from < 0 || edge.to < 0) continue;
        wait_adj[static_cast<size_t>(edge.from)].push_back(edge.to);
        if (edge.from == edge.to) self_loop[static_cast<size_t>(edge.from)] = true;
    }
    const int scc_count = compute_scc(wait_adj, model.scc, model.scc_members);
    model.scc_cyclic.assign(static_cast<size_t>(scc_count), false);
    for (int c = 0; c < scc_count; ++c) {
        const auto& members = model.scc_members[static_cast<size_t>(c)];
        bool cyclic = members.size() > 1;
        for (const int member : members) {
            if (self_loop[static_cast<size_t>(member)]) cyclic = true;
        }
        model.scc_cyclic[static_cast<size_t>(c)] = cyclic;
    }

    auto add_cycle = [&](std::vector<int> nodes) {
        if (nodes.empty()) return;
        CycleInfo info;
        info.nodes = std::move(nodes);
        info.edges.clear();
        std::vector<std::string> ids;
        for (const int index : info.nodes) {
            Node& node = model.nodes[static_cast<size_t>(index)];
            node.cycle = true;
            ids.push_back(node.id);
        }
        info.label = cycle_label(ids);
        const int cycle_id = static_cast<int>(model.cycles.size());
        for (const int index : info.nodes) model.nodes[static_cast<size_t>(index)].cycle_ids.push_back(cycle_id);
        model.cycles.push_back(std::move(info));
    };

    // Parse the CLI's elementary cycles first (they carry the readable order).
    for (const auto& raw_cycle : jarr(report, "cycles")) {
        if (!raw_cycle.is_array()) continue;
        std::vector<std::string> ids;
        for (const auto& raw : raw_cycle) {
            if (!raw.is_string()) continue;
            const std::string id = raw.get<std::string>();
            if (id.empty()) continue;
            ids.push_back(id);
        }
        if (ids.size() > 1 && ids.front() == ids.back()) ids.pop_back();
        std::vector<int> nodes;
        for (const auto& id : ids) {
            auto it = model.node_index.find(id);
            if (it == model.node_index.end()) continue;
            if (std::find(nodes.begin(), nodes.end(), it->second) != nodes.end()) continue;
            nodes.push_back(it->second);
        }
        if (nodes.empty()) continue;
        // Drop duplicates that describe the same node set (e.g. a→b and b→a
        // reported separately): keep the first label, edges are SCC-marked.
        bool duplicate = false;
        for (const auto& existing : model.cycles) {
            if (existing.nodes.size() == nodes.size() &&
                std::find(existing.nodes.begin(), existing.nodes.end(), nodes.front()) != existing.nodes.end()) {
                duplicate = true;
                break;
            }
        }
        if (!duplicate) add_cycle(std::move(nodes));
    }

    // SCC fallback/completion: any cyclic SCC not represented by a reported
    // cycle gets a deterministic cycle label from its members.
    for (int c = 0; c < scc_count; ++c) {
        if (!model.scc_cyclic[static_cast<size_t>(c)]) continue;
        bool represented = false;
        for (const int member : model.scc_members[static_cast<size_t>(c)]) {
            if (model.nodes[static_cast<size_t>(member)].cycle) represented = true;
        }
        if (represented) continue;
        std::vector<int> members = model.scc_members[static_cast<size_t>(c)];
        std::sort(members.begin(), members.end());
        add_cycle(std::move(members));
    }

    // Mark edges that lie inside a cyclic SCC (chords included) and attach
    // them to their cycle(s) for labels/statistics.
    for (auto& edge : model.edges) {
        if (!is_wait_edge(edge.kind)) continue;
        if (edge.from < 0 || edge.to < 0) continue;
        if (model.scc[static_cast<size_t>(edge.from)] == model.scc[static_cast<size_t>(edge.to)] &&
            model.scc_cyclic[static_cast<size_t>(model.scc[static_cast<size_t>(edge.from)])]) {
            edge.cycle = true;
        }
    }
    for (auto& info : model.cycles) {
        for (size_t e = 0; e < model.edges.size(); ++e) {
            const auto& edge = model.edges[e];
            if (!edge.cycle) continue;
            const bool from_in = std::find(info.nodes.begin(), info.nodes.end(), edge.from) != info.nodes.end();
            const bool to_in = std::find(info.nodes.begin(), info.nodes.end(), edge.to) != info.nodes.end();
            if (from_in && to_in) info.edges.push_back(static_cast<int>(e));
        }
    }

    // --- statistics ----------------------------------------------------------
    model.cycle_count = static_cast<int>(model.cycles.size());
    for (const auto& node : model.nodes) {
        if (node.invalid) ++model.invalid_nodes;
        if (node.unresolved) ++model.unresolved_nodes;
    }
    for (const auto& edge : model.edges) {
        switch (edge.kind) {
            case EdgeKind::Required:
            case EdgeKind::Optional:
                ++model.dependency_edge_count;
                if (edge.optional) ++model.optional_count;
                if (edge.alias_resolved || !edge.alias.empty()) ++model.alias_count;
                if (!edge.satisfied) ++model.unsatisfied_count;
                break;
            case EdgeKind::Conflict: ++model.conflict_count; break;
            case EdgeKind::SoftConflict: ++model.soft_conflict_count; break;
            case EdgeKind::Recommends:
            case EdgeKind::Suggests:
                ++model.advisory_count;
                if (edge.alias_resolved || !edge.alias.empty()) ++model.alias_count;
                break;
            case EdgeKind::LoadOrder:
                ++model.order_edge_count;
                if (edge.alias_resolved || !edge.alias.empty()) ++model.alias_count;
                if (!edge.satisfied) ++model.unsatisfied_count;
                break;
        }
    }
    return model;
}

// Rough width estimate used only to widen layer gaps for labeled edges.
inline float estimate_text_width(const std::string& text, float font_size) {
    float width = 0.0f;
    size_t i = 0;
    while (i < text.size()) {
        const unsigned char c = static_cast<unsigned char>(text[i]);
        size_t len = 1;
        if (c >= 0xF0) len = 4;
        else if (c >= 0xE0) len = 3;
        else if (c >= 0xC0) len = 2;
        if (i + len > text.size()) len = 1;
        width += (len == 1) ? font_size * 0.58f : font_size * 1.02f;
        i += len;
    }
    return width;
}

inline Point cubic_point(const EdgeRoute& route, float t) {
    const float u = 1.0f - t;
    const float uu = u * u;
    const float tt = t * t;
    Point p;
    p.x = uu * u * route.p0.x + 3.0f * uu * t * route.p1.x + 3.0f * u * tt * route.p2.x + tt * t * route.p3.x;
    p.y = uu * u * route.p0.y + 3.0f * uu * t * route.p1.y + 3.0f * u * tt * route.p2.y + tt * t * route.p3.y;
    return p;
}

inline Point cubic_tangent(const EdgeRoute& route, float t) {
    const float u = 1.0f - t;
    Point d;
    d.x = 3.0f * u * u * (route.p1.x - route.p0.x) + 6.0f * u * t * (route.p2.x - route.p1.x) + 3.0f * t * t * (route.p3.x - route.p2.x);
    d.y = 3.0f * u * u * (route.p1.y - route.p0.y) + 6.0f * u * t * (route.p2.y - route.p1.y) + 3.0f * t * t * (route.p3.y - route.p2.y);
    return d;
}

// Layered left-to-right layout:
//  * layers follow the longest path over the SCC condensation of ALL edges, so
//    every edge points forward unless its endpoints share an SCC (same layer);
//  * cycle/SCC members stay contiguous and share a layer, and their edges are
//    routed as sideways arcs;
//  * columns inside a layer wrap (`max_rows`, balanced) so 19-node workspaces
//    still fit a 1360x860 window;
//  * layer gaps widen for labeled cross-layer edges so labels fit between
//    layers.  Fully deterministic: same model + options -> same layout.
inline Layout compute_layout(const Model& model, const LayoutOptions& options = LayoutOptions{}) {
    Layout layout;
    const int node_count = static_cast<int>(model.nodes.size());
    if (node_count == 0) return layout;

    // Layout SCC over every edge (conflicts/advisories also flow left->right).
    std::vector<std::vector<int>> adj(static_cast<size_t>(node_count));
    for (const auto& edge : model.edges) {
        if (edge.from < 0 || edge.to < 0 || edge.from == edge.to) continue;
        adj[static_cast<size_t>(edge.from)].push_back(edge.to);
    }
    std::vector<int> comp;
    std::vector<std::vector<int>> members;
    const int comp_count = detail::compute_scc(adj, comp, members);

    // Longest-path rank on the condensation DAG.
    std::vector<std::vector<int>> comp_out(static_cast<size_t>(comp_count));
    std::vector<int> indegree(static_cast<size_t>(comp_count), 0);
    for (const auto& edge : model.edges) {
        if (edge.from < 0 || edge.to < 0) continue;
        const int a = comp[static_cast<size_t>(edge.from)];
        const int b = comp[static_cast<size_t>(edge.to)];
        if (a == b) continue;
        comp_out[static_cast<size_t>(a)].push_back(b);
        ++indegree[static_cast<size_t>(b)];
    }
    std::vector<int> rank(static_cast<size_t>(comp_count), 0);
    {
        std::vector<int> queue;
        for (int c = 0; c < comp_count; ++c) {
            if (indegree[static_cast<size_t>(c)] == 0) queue.push_back(c);
        }
        for (size_t qi = 0; qi < queue.size(); ++qi) {
            const int c = queue[qi];
            for (const int next : comp_out[static_cast<size_t>(c)]) {
                rank[static_cast<size_t>(next)] = std::max(rank[static_cast<size_t>(next)], rank[static_cast<size_t>(c)] + 1);
                if (--indegree[static_cast<size_t>(next)] == 0) queue.push_back(next);
            }
        }
    }
    int layer_count = 0;
    for (const int r : rank) layer_count = std::max(layer_count, r + 1);
    std::vector<std::vector<int>> layer_nodes(static_cast<size_t>(layer_count));
    for (int i = 0; i < node_count; ++i) layer_nodes[static_cast<size_t>(rank[static_cast<size_t>(comp[static_cast<size_t>(i)])])].push_back(i);

    // Initial key: load order for real ordered mods, then report order.
    std::vector<long long> initial(static_cast<size_t>(node_count), 0);
    for (int i = 0; i < node_count; ++i) {
        const Node& node = model.nodes[static_cast<size_t>(i)];
        initial[static_cast<size_t>(i)] = node.order >= 0 ? static_cast<long long>(node.order) : 1000000LL + i;
    }

    const int max_rows = std::max(1, options.max_rows);
    std::vector<int> row_of(static_cast<size_t>(node_count), 0);
    std::vector<std::vector<int>> ordered_layers(static_cast<size_t>(layer_count));
    for (int layer = 0; layer < layer_count; ++layer) {
        // Group nodes by layout SCC (all members of one SCC share a layer).
        std::map<int, std::vector<int>> groups;
        for (const int node : layer_nodes[static_cast<size_t>(layer)]) groups[comp[static_cast<size_t>(node)]].push_back(node);
        struct GroupInfo {
            int comp = 0;
            double barycenter = 0.0;
            long long min_initial = 0;
            int category = 1;  // wrapped layers: 0 incoming, 1 neutral, 2 outgoing
            std::vector<int> nodes;
        };
        const int count = static_cast<int>(layer_nodes[static_cast<size_t>(layer)].size());
        const int cols_here = std::max(1, (count + max_rows - 1) / max_rows);
        std::vector<GroupInfo> infos;
        for (auto& entry : groups) {
            GroupInfo info;
            info.comp = entry.first;
            info.nodes = entry.second;
            std::sort(info.nodes.begin(), info.nodes.end(), [&](int a, int b) { return initial[static_cast<size_t>(a)] < initial[static_cast<size_t>(b)]; });
            info.min_initial = initial[static_cast<size_t>(info.nodes.front())];
            auto it = std::find_if(info.nodes.begin(), info.nodes.end(), [&](int n) { return initial[static_cast<size_t>(n)] < 1000000LL; });
            info.min_initial = it != info.nodes.end() ? initial[static_cast<size_t>(*it)] : initial[static_cast<size_t>(info.nodes.front())];
            double sum = 0.0;
            int pred_count = 0;
            bool has_incoming = false;
            bool has_outgoing = false;
            for (const auto& edge : model.edges) {
                if (edge.from < 0 || edge.to < 0) continue;
                const bool to_in_group = std::find(info.nodes.begin(), info.nodes.end(), edge.to) != info.nodes.end();
                const bool from_in_group = std::find(info.nodes.begin(), info.nodes.end(), edge.from) != info.nodes.end();
                const int from_layer = rank[static_cast<size_t>(comp[static_cast<size_t>(edge.from)])];
                const int to_layer = rank[static_cast<size_t>(comp[static_cast<size_t>(edge.to)])];
                if (to_in_group && from_layer < layer) {
                    has_incoming = true;
                    sum += static_cast<double>(row_of[static_cast<size_t>(edge.from)]);
                    ++pred_count;
                }
                if (from_in_group && to_layer > layer) has_outgoing = true;
            }
            info.barycenter = pred_count > 0 ? sum / static_cast<double>(pred_count) : static_cast<double>(info.min_initial);
            // Wrapped layers are grid-like: nodes that receive edges from earlier
            // layers go to the first column, nodes that send edges to later layers
            // go to the last column, so cross-layer edges stay in the layer gaps
            // instead of crossing intermediate columns/nodes.  Single-column
            // layers keep the barycenter order.
            info.category = has_incoming ? 0 : (has_outgoing ? 2 : 1);
            infos.push_back(std::move(info));
        }
        if (cols_here > 1) {
            std::stable_sort(infos.begin(), infos.end(), [](const GroupInfo& a, const GroupInfo& b) {
                if (a.category != b.category) return a.category < b.category;
                if (a.barycenter != b.barycenter) return a.barycenter < b.barycenter;
                return a.min_initial < b.min_initial;
            });
        } else {
            std::sort(infos.begin(), infos.end(), [](const GroupInfo& a, const GroupInfo& b) {
                if (a.barycenter != b.barycenter) return a.barycenter < b.barycenter;
                return a.min_initial < b.min_initial;
            });
        }
        for (const auto& info : infos) {
            for (const int node : info.nodes) ordered_layers[static_cast<size_t>(layer)].push_back(node);
        }
        for (size_t r = 0; r < ordered_layers[static_cast<size_t>(layer)].size(); ++r) {
            row_of[static_cast<size_t>(ordered_layers[static_cast<size_t>(layer)][r])] = static_cast<int>(r);
        }
    }

    // Geometry: columns per layer, balanced rows; then layer widths/gaps.
    layout.layers = layer_count;
    layout.boxes.assign(static_cast<size_t>(node_count), NodeBox{});
    layout.layer_left.assign(static_cast<size_t>(layer_count), 0.0f);
    layout.layer_right.assign(static_cast<size_t>(layer_count), 0.0f);
    layout.layer_top.assign(static_cast<size_t>(layer_count), 0.0f);
    layout.layer_bottom.assign(static_cast<size_t>(layer_count), 0.0f);
    std::vector<float> layer_w(static_cast<size_t>(layer_count), 0.0f);
    std::vector<float> layer_h(static_cast<size_t>(layer_count), 0.0f);
    std::vector<int> layer_cols(static_cast<size_t>(layer_count), 1);
    std::vector<int> layer_rows(static_cast<size_t>(layer_count), 1);
    for (int layer = 0; layer < layer_count; ++layer) {
        const int count = static_cast<int>(ordered_layers[static_cast<size_t>(layer)].size());
        const int cols = std::max(1, (count + max_rows - 1) / max_rows);
        const int rows = std::max(1, (count + cols - 1) / cols);
        layer_cols[static_cast<size_t>(layer)] = cols;
        layer_rows[static_cast<size_t>(layer)] = rows;
        layer_w[static_cast<size_t>(layer)] = cols * options.node_w + (cols - 1) * options.col_gap;
        layer_h[static_cast<size_t>(layer)] = rows * options.node_h + (rows - 1) * options.row_gap;
        for (int i = 0; i < count; ++i) {
            const int node = ordered_layers[static_cast<size_t>(layer)][static_cast<size_t>(i)];
            const int col = i / rows;
            const int row = i % rows;
            NodeBox& box = layout.boxes[static_cast<size_t>(node)];
            box.w = options.node_w;
            box.h = options.node_h;
            box.layer = layer;
            box.col = col;
            box.row = row;
        }
    }
    // Layer gaps: base gap, widened when labeled edges cross that layer gap.
    std::vector<float> gap_after(static_cast<size_t>(std::max(0, layer_count - 1)), options.min_layer_gap);
    for (const auto& edge : model.edges) {
        if (edge.from < 0 || edge.to < 0) continue;
        const int from_layer = rank[static_cast<size_t>(comp[static_cast<size_t>(edge.from)])];
        const int to_layer = rank[static_cast<size_t>(comp[static_cast<size_t>(edge.to)])];
        if (from_layer == to_layer) continue;
        const int lo = std::min(from_layer, to_layer);
        if (lo < 0 || lo >= static_cast<int>(gap_after.size())) continue;
        const std::string en = edge_label(edge, false);
        const std::string zh = edge_label(edge, true);
        const float label_w = std::max(estimate_text_width(en, options.label_font_size), estimate_text_width(zh, options.label_font_size));
        if (label_w > 0.0f) gap_after[static_cast<size_t>(lo)] = std::max(gap_after[static_cast<size_t>(lo)], label_w + options.label_pad);
    }
    float x = options.margin_x;
    float max_h = 0.0f;
    for (float h : layer_h) max_h = std::max(max_h, h);
    for (int layer = 0; layer < layer_count; ++layer) {
        layout.layer_left[static_cast<size_t>(layer)] = x;
        layout.layer_right[static_cast<size_t>(layer)] = x + layer_w[static_cast<size_t>(layer)];
        const float y0 = options.margin_y + (max_h - layer_h[static_cast<size_t>(layer)]) * 0.5f;
        layout.layer_top[static_cast<size_t>(layer)] = y0;
        layout.layer_bottom[static_cast<size_t>(layer)] = y0 + layer_h[static_cast<size_t>(layer)];
        for (const int node : ordered_layers[static_cast<size_t>(layer)]) {
            NodeBox& box = layout.boxes[static_cast<size_t>(node)];
            box.x = x + static_cast<float>(box.col) * (options.node_w + options.col_gap);
            box.y = y0 + static_cast<float>(box.row) * (options.node_h + options.row_gap);
        }
        x += layer_w[static_cast<size_t>(layer)] + (layer + 1 < layer_count ? gap_after[static_cast<size_t>(layer)] : 0.0f);
    }
    layout.width = x + options.margin_x;
    layout.height = max_h + 2.0f * options.margin_y;
    if (layout.width < 1.0f) layout.width = 1.0f;
    if (layout.height < 1.0f) layout.height = 1.0f;

    // --- routes --------------------------------------------------------------
    layout.routes.assign(model.edges.size(), EdgeRoute{});
    for (size_t e = 0; e < model.edges.size(); ++e) {
        const Edge& edge = model.edges[e];
        EdgeRoute& route = layout.routes[e];
        if (edge.from < 0 || edge.to < 0 || edge.from >= node_count || edge.to >= node_count) continue;
        const NodeBox& from = layout.boxes[static_cast<size_t>(edge.from)];
        const NodeBox& to = layout.boxes[static_cast<size_t>(edge.to)];
        const bool has_label = !edge_label(edge, false).empty() || !edge_label(edge, true).empty();
        if (from.layer == to.layer) {
            route.same_layer = true;
            if (edge.from == edge.to) {
                route.self_loop = true;
                route.bulge = options.loop_bulge;
                const float cy = from.y + from.h * 0.5f;
                route.p0 = {from.x + from.w, cy - 9.0f};
                route.p1 = {from.x + from.w + route.bulge, cy - from.h * 0.75f};
                route.p2 = {from.x + from.w + route.bulge, cy + from.h * 0.75f};
                route.p3 = {from.x + from.w, cy + 9.0f};
                route.label_pos = {from.x + from.w + route.bulge + 4.0f, cy - from.h * 0.75f - 6.0f};
            } else if (from.col == to.col) {
                // Same column: both directions arc to the right (upward arcs bulge
                // wider so a<->b forms two nested arcs and never collides with the
                // column to the left).
                const float base = has_label ? options.labeled_arc_bulge : options.arc_bulge;
                route.bulge = from.row < to.row ? base : base + 22.0f;
                const float from_cy = from.y + from.h * 0.5f;
                const float to_cy = to.y + to.h * 0.5f;
                route.p0 = {from.x + from.w, from_cy};
                route.p1 = {from.x + from.w + route.bulge, from_cy};
                route.p2 = {to.x + to.w + route.bulge, to_cy};
                route.p3 = {to.x + to.w, to_cy};
                const Point mid = cubic_point(route, 0.5f);
                route.label_pos = {mid.x + 10.0f, mid.y - 10.0f};
            } else {
                // Same layer, different columns (large SCC wrapping): S-curve.
                const bool rightward = to.col > from.col;
                const float from_cy = from.y + from.h * 0.5f;
                const float to_cy = to.y + to.h * 0.5f;
                const float start_x = rightward ? from.x + from.w : from.x;
                const float end_x = rightward ? to.x : to.x + to.w;
                route.p0 = {start_x, from_cy};
                route.p3 = {end_x, to_cy};
                const float dx = end_x - start_x;
                route.p1 = {start_x + dx * 0.42f, from_cy};
                route.p2 = {end_x - dx * 0.42f, to_cy};
                const Point mid = cubic_point(route, 0.5f);
                route.label_pos = {mid.x, mid.y - 12.0f};
            }
        } else {
            const bool forward = from.layer < to.layer;
            const float from_cy = from.y + from.h * 0.5f;
            const float to_cy = to.y + to.h * 0.5f;
            const float start_x = forward ? from.x + from.w : from.x;
            const float end_x = forward ? to.x : to.x + to.w;
            route.p0 = {start_x, from_cy};
            route.p3 = {end_x, to_cy};
            const float dx = end_x - start_x;
            // Parallel edges between different layers spread slightly vertically
            // so two relations on the same pair stay distinguishable.
            float offset = 0.0f;
            int parallel = 0;
            for (size_t k = 0; k < e; ++k) {
                const Edge& other = model.edges[k];
                if (other.from == edge.from && other.to == edge.to) ++parallel;
            }
            // Control-point offset: the curve midpoint moves by 3/4 of it, so
            // 28 px gives ~21 px between parallel edges' labels (readable at 0.9x).
            if (parallel > 0) offset = 28.0f * static_cast<float>(parallel);
            route.p1 = {start_x + dx * 0.42f, from_cy + offset};
            route.p2 = {end_x - dx * 0.42f, to_cy + offset};
            const Point mid = cubic_point(route, 0.5f);
            route.label_pos = {mid.x, mid.y - 12.0f};
        }
    }
    return layout;
}

// Fit the whole graph into a viewport with padding; zoom is clamped so tiny
// graphs do not become huge and 20-node graphs stay readable.
inline View fit_view(const Layout& layout, float viewport_w, float viewport_h, float padding = 18.0f) {
    View view;
    const float avail_w = std::max(20.0f, viewport_w - 2.0f * padding);
    const float avail_h = std::max(20.0f, viewport_h - 2.0f * padding);
    const float sx = avail_w / std::max(1.0f, layout.width);
    const float sy = avail_h / std::max(1.0f, layout.height);
    view.zoom = std::min(std::max(std::min(sx, sy), 0.35f), 1.3f);
    view.pan_x = (viewport_w - layout.width * view.zoom) * 0.5f;
    view.pan_y = (viewport_h - layout.height * view.zoom) * 0.5f;
    return view;
}

inline Point to_screen(const View& view, const Point& graph_point, float origin_x, float origin_y) {
    return {origin_x + view.pan_x + graph_point.x * view.zoom, origin_y + view.pan_y + graph_point.y * view.zoom};
}

inline Point to_graph(const View& view, float screen_x, float screen_y, float origin_x, float origin_y) {
    return {(screen_x - origin_x - view.pan_x) / std::max(0.0001f, view.zoom), (screen_y - origin_y - view.pan_y) / std::max(0.0001f, view.zoom)};
}

// Minimum distance from a point to the sampled cubic route (graph space).
inline float distance_to_route(const EdgeRoute& route, const Point& point, int samples = 24) {
    if (samples < 2) samples = 2;
    float best = 1e30f;
    Point previous = cubic_point(route, 0.0f);
    for (int i = 1; i <= samples; ++i) {
        const Point current = cubic_point(route, static_cast<float>(i) / static_cast<float>(samples));
        const float dx = current.x - previous.x;
        const float dy = current.y - previous.y;
        const float len2 = dx * dx + dy * dy;
        float t = 0.0f;
        if (len2 > 1e-9f) t = ((point.x - previous.x) * dx + (point.y - previous.y) * dy) / len2;
        t = std::max(0.0f, std::min(1.0f, t));
        const float px = previous.x + dx * t;
        const float py = previous.y + dy * t;
        const float ex = point.x - px;
        const float ey = point.y - py;
        best = std::min(best, std::sqrt(ex * ex + ey * ey));
        previous = current;
    }
    return best;
}

// --------------------------------------------------------------------------- self-test
// Pure assertions for the synthetic model (cycle, self-loop, alias, optional,
// missing/unsatisfied targets, conflict, self SCC fallback, layout, routing,
// labels).  State-level fixture assertions live in main.cpp's self_test().
inline bool self_test() {
    auto check = [](bool condition, const char* what) {
        if (!condition) std::fprintf(stderr, "self-test: graph: %s\n", what);
        return condition;
    };

    // Synthetic workspace report: a<->b cycle (reported cycles[]), self-loop c,
    // alias app->shared (lib), optional dep app->opt (missing), optional
    // app->lib satisfied, conflict app<->rival, advisory suggests app->ghost
    // (missing), load_order app after lib (deduped? no dependency app->lib here
    // so the load-order edge is drawn as alias/direct), isolated mod iso.
    json report = json::object();
    report["ok"] = false;
    report["mods"] = json::array({
        {{"id", "a"}, {"version", "1.0.0"}, {"kind", "lua"}, {"dir", "/ws/a"}, {"provides", json::array()}},
        {{"id", "b"}, {"version", "2.0.0"}, {"kind", "lua"}, {"dir", "/ws/b"}, {"provides", json::array()}},
        {{"id", "lib"}, {"version", "1.2.3"}, {"kind", "native"}, {"dir", "/ws/lib"}, {"provides", json::array({"shared", "net"})}},
        {{"id", "app"}, {"version", "0.5.0"}, {"kind", "lua"}, {"dir", "/ws/app"}, {"provides", json::array()}},
        {{"id", "rival"}, {"version", "3.0.0"}, {"kind", "lua"}, {"dir", "/ws/rival"}, {"provides", json::array()}},
        {{"id", "iso"}, {"version", "9.9.9"}, {"kind", "wasm"}, {"dir", "/ws/iso"}, {"provides", json::array()}},
        {{"id", "selfy"}, {"version", "1.0.0"}, {"kind", "lua"}, {"dir", "/ws/selfy"}, {"provides", json::array()}},
        {{"id", "bad"}, {"version", "1.0.0"}, {"kind", "lua"}, {"dir", "/ws/bad"}, {"provides", json::array()}},
        {{"id", "extra"}, {"version", "4.0.0"}, {"kind", "lua"}, {"dir", "/ws/extra"}, {"provides", json::array({"order-alias"})}},
    });
    report["order"] = json::array({"lib", "rival", "iso", "app", "a", "b", "selfy", "extra"});
    report["aliases"] = {{"shared", json::array({"lib"})}, {"net", json::array({"lib"})}, {"order-alias", json::array({"extra"})}};
    report["edges"] = json::array({
        {{"from", "a"}, {"to", "b"}, {"range", ">=1.0.0"}, {"optional", false}, {"installed", true}, {"installed_version", "2.0.0"},
         {"satisfied", true}, {"issue", nullptr}},
        {{"from", "b"}, {"to", "a"}, {"range", ">=1.0.0"}, {"optional", false}, {"installed", true}, {"installed_version", "1.0.0"},
         {"satisfied", true}, {"issue", nullptr}},
        {{"from", "selfy"}, {"to", "selfy"}, {"range", ">=1.0.0"}, {"optional", false}, {"installed", true}, {"installed_version", "1.0.0"},
         {"satisfied", true}, {"issue", nullptr}},
        {{"from", "app"}, {"to", "shared"}, {"range", ">=1.0.0"}, {"optional", false}, {"installed", true}, {"installed_version", "1.2.3"},
         {"satisfied", true}, {"issue", nullptr}, {"alias", true},
         {"providers", json::array({{{"id", "lib"}, {"version", "1.2.3"}}})}},
        {{"from", "app"}, {"to", "opt-lib"}, {"range", ">=1.0.0"}, {"optional", true}, {"installed", false}, {"installed_version", nullptr},
         {"satisfied", false}, {"issue", "missing-dependency"}},
        {{"from", "app"}, {"to", "lib"}, {"range", ">=1.0.0"}, {"optional", true}, {"installed", true}, {"installed_version", "1.2.3"},
         {"satisfied", true}, {"issue", nullptr}},
        {{"from", "app"}, {"to", "missing-lib"}, {"range", ">=3.0.0"}, {"optional", false}, {"installed", false}, {"installed_version", nullptr},
         {"satisfied", false}, {"issue", "missing-dependency"}},
    });
    report["conflicts"] = json::array({
        {{"from", "app"}, {"to", "rival"}, {"range", ">=1.0.0"}, {"installed", true}, {"installed_version", "3.0.0"}, {"conflict", true}},
        {{"from", "app"}, {"to", "absent-rival"}, {"range", ">=1.0.0"}, {"installed", false}, {"installed_version", nullptr}, {"conflict", false}},
    });
    report["soft_conflicts"] = json::array({
        {{"from", "app"}, {"to", "b"}, {"range", ">=1.0.0"}, {"installed", true}, {"installed_version", "2.0.0"}, {"conflict", true}},
    });
    report["advisories"] = json::array({
        {{"from", "app"}, {"to", "net"}, {"range", ">=1.0.0"}, {"tier", "recommends"}, {"installed", true}, {"installed_version", "1.2.3"},
         {"satisfied", true}, {"issue", nullptr}, {"alias", true},
         {"providers", json::array({{{"id", "lib"}, {"version", "1.2.3"}}})}},
        {{"from", "app"}, {"to", "ghost"}, {"range", "*"}, {"tier", "suggests"}, {"installed", false}, {"installed_version", nullptr},
         {"satisfied", false}, {"issue", "suggests-missing"}},
    });
    report["load_order"] = json::array({{{"mod", "app"}, {"after", json::array({"order-alias"})}, {"before", json::array()}}});
    report["cycles"] = json::array({json::array({"a", "b", "a"}), json::array({"selfy", "selfy"})});
    report["issues"] = json::array({
        {{"severity", "error"}, {"code", "missing-dependency"}, {"mod", "app"}, {"peer", "missing-lib"}, {"range", ">=3.0.0"},
         {"message", "app: required dependency 'missing-lib' missing"}},
        {{"severity", "warning"}, {"code", "missing-dependency"}, {"mod", "app"}, {"peer", "opt-lib"}, {"range", ">=1.0.0"},
         {"message", "app: optional dependency 'opt-lib' missing"}},
        {{"severity", "error"}, {"code", "dependency-cycle"}, {"mod", "a"}, {"peer", "b"}, {"range", ""},
         {"message", "a: dependency cycle: a -> b -> a"}},
        {{"severity", "error"}, {"code", "id-mismatch"}, {"mod", "bad"}, {"peer", nullptr}, {"range", ""},
         {"message", "bad: mod.ini: id 'bad' does not match folder name 'other'"}},
        {{"severity", "error"}, {"code", "conflict"}, {"mod", "app"}, {"peer", "rival"}, {"range", ">=1.0.0"},
         {"message", "app: conflicts with rival"}},
    });
    report["errors"] = json::array({"app missing", "cycle"});
    report["warnings"] = json::array({"optional missing"});

    const Model model = build_model(report);
    if (!check(model.valid, "synthetic model should be valid")) return false;
    // 9 real mods + unresolved synthetic nodes: opt-lib, missing-lib, ghost
    // (the inactive conflict against absent-rival must not create a node).
    if (!check(model.nodes.size() == 12, "12 nodes incl. unresolved targets expected")) return false;
    if (!check(model.unresolved_nodes == 3, "3 unresolved target nodes expected")) return false;
    if (!check(model.cycle_count == 2, "2 cycles expected (a<->b + self-loop)")) return false;
    if (!check(model.cycles[0].label == "a -> b -> a", "cycle label should be a -> b -> a")) return false;
    if (!check(model.cycles[1].nodes.size() == 1 && model.cycles[1].label == "selfy -> selfy", "self-loop cycle label")) return false;
    const int ia = model.node_index.at("a");
    const int ib = model.node_index.at("b");
    const int ilib = model.node_index.at("lib");
    const int iapp = model.node_index.at("app");
    const int irival = model.node_index.at("rival");
    const int iiso = model.node_index.at("iso");
    const int iselfy = model.node_index.at("selfy");
    const int ibad = model.node_index.at("bad");
    if (!check(model.nodes[static_cast<size_t>(ia)].cycle && model.nodes[static_cast<size_t>(ib)].cycle, "a/b marked cycle")) return false;
    if (!check(!model.nodes[static_cast<size_t>(ilib)].cycle && !model.nodes[static_cast<size_t>(iiso)].cycle, "lib/iso not cycle")) return false;
    if (!check(model.nodes[static_cast<size_t>(iselfy)].cycle, "selfy marked cycle")) return false;
    if (!check(model.nodes[static_cast<size_t>(ibad)].invalid, "bad marked invalid (not in order)")) return false;
    if (!check(!model.nodes[static_cast<size_t>(ia)].invalid, "cycle node in order not marked invalid")) return false;

    auto find_edge = [&](const std::string& from, const std::string& to, EdgeKind kind, bool alias) -> const Edge* {
        for (const auto& edge : model.edges) {
            if (edge.from_id == from && edge.target == to && edge.kind == kind && edge.alias_resolved == alias) return &edge;
        }
        return nullptr;
    };
    const Edge* alias_edge = find_edge("app", "lib", EdgeKind::Required, true);
    if (!check(alias_edge != nullptr, "alias edge app->shared resolved to lib")) return false;
    if (!check(alias_edge->alias == "shared" && alias_edge->to_id == "shared" && alias_edge->providers.size() == 1 &&
                   alias_edge->providers[0] == "lib 1.2.3",
               "alias edge keeps alias name + providers")) return false;
    if (!check(edge_label(*alias_edge, false) == "alias: shared -> lib" && edge_label(*alias_edge, true) == "别名: shared -> lib",
               "alias edge label shows alias -> provider")) return false;

    const Edge* opt_missing = find_edge("app", "opt-lib", EdgeKind::Optional, false);
    if (!check(opt_missing != nullptr && opt_missing->unresolved && opt_missing->optional && !opt_missing->satisfied, "optional missing edge")) return false;
    if (!check(edge_label(*opt_missing, false).find("optional: opt-lib") == 0 && edge_label(*opt_missing, false).find("missing") != std::string::npos,
               "optional missing label")) return false;
    const Edge* opt_sat = find_edge("app", "lib", EdgeKind::Optional, false);
    if (!check(opt_sat != nullptr && opt_sat->satisfied && !opt_sat->unresolved, "optional satisfied edge")) return false;
    const Edge* req_missing = find_edge("app", "missing-lib", EdgeKind::Required, false);
    if (!check(req_missing != nullptr && req_missing->unresolved && !req_missing->satisfied, "required missing edge")) return false;
    if (!check(edge_label(*req_missing, false) == "missing: missing-lib", "missing label")) return false;

    const Edge* conflict = nullptr;
    const Edge* soft = nullptr;
    const Edge* recommends = nullptr;
    const Edge* suggests = nullptr;
    const Edge* order = nullptr;
    for (const auto& edge : model.edges) {
        if (edge.kind == EdgeKind::Conflict) conflict = &edge;
        else if (edge.kind == EdgeKind::SoftConflict) soft = &edge;
        else if (edge.kind == EdgeKind::Recommends) recommends = &edge;
        else if (edge.kind == EdgeKind::Suggests) suggests = &edge;
        else if (edge.kind == EdgeKind::LoadOrder) order = &edge;
    }
    if (!check(conflict && conflict->from_id == "app" && conflict->target == "rival" && conflict->conflict, "active conflict edge app->rival")) return false;
    if (!check(soft && soft->from_id == "app" && soft->target == "b", "soft conflict edge app->b")) return false;
    if (!check(model.conflict_count == 1 && model.soft_conflict_count == 1, "conflict counters (inactive conflict ignored)")) return false;
    if (!check(recommends && recommends->target == "lib" && recommends->alias_resolved && recommends->alias == "net", "recommends alias -> lib")) return false;
    if (!check(suggests && suggests->target == "ghost" && suggests->unresolved && !suggests->satisfied, "suggests missing -> ghost node")) return false;
    if (!check(order && order->from_id == "app" && order->target == "extra" && order->alias_resolved && order->alias == "order-alias" &&
                   order->order_label == "after",
               "load_order app after order-alias -> extra via alias")) return false;
    if (!check(edge_label(*order, false) == "after: order-alias -> extra", "load_order alias label")) return false;
    if (!check(model.order_edge_count == 1 && model.alias_count == 3, "order/alias counters")) return false;
    if (!check(model.error_count == 4 && model.warning_count == 1, "issue counters")) return false;

    // Cycle edges: a<->b and self-loop are red; unrelated edges are not.
    for (const auto& edge : model.edges) {
        if (edge.from == ia && edge.to == ib) {
            if (!check(edge.cycle, "a->b cycle edge")) return false;
        }
        if (edge.from == ib && edge.to == ia) {
            if (!check(edge.cycle, "b->a cycle edge")) return false;
        }
        if (edge.from == iselfy && edge.to == iselfy) {
            if (!check(edge.cycle, "self-loop cycle edge")) return false;
        }
        if (edge.from == iapp && edge.to == ilib && edge.kind == EdgeKind::Required) {
            if (!check(!edge.cycle, "alias edge not cycle")) return false;
        }
    }
    for (const auto& info : model.cycles) {
        if (!check(!info.edges.empty(), "cycle info has edges")) return false;
    }

    // SCC fallback: remove reported cycles[]; the SCC must still flag a<->b and
    // the self-loop, with deterministic labels and edges.
    {
        json fallback = report;
        fallback["cycles"] = json::array();
        const Model detected = build_model(fallback);
        if (!check(detected.valid && detected.cycle_count == 2, "SCC fallback detects both cycles")) return false;
        bool ab = false, selfy = false;
        for (const auto& info : detected.cycles) {
            if (info.label == "a -> b -> a") ab = true;
            if (info.label == "selfy -> selfy") selfy = true;
        }
        if (!check(ab && selfy, "SCC fallback cycle labels")) return false;
        for (const auto& edge : detected.edges) {
            if (edge.from_id == "a" && edge.target == "b" && !edge.cycle) {
                if (!check(false, "SCC fallback marks a->b edge")) return false;
            }
            if (edge.from_id == "app" && edge.target == "lib" && edge.kind == EdgeKind::Required && edge.cycle) {
                if (!check(false, "SCC fallback must not mark alias edge")) return false;
            }
        }
    }

    // --- layout: deterministic, layered, non-overlapping, cycle nodes together
    const Layout layout = compute_layout(model);
    const Layout layout2 = compute_layout(model);
    if (!check(layout.boxes.size() == model.nodes.size(), "layout boxes for every node")) return false;
    if (!check(layout.routes.size() == model.edges.size(), "layout routes for every edge")) return false;
    if (!check(layout.layers >= 2, "at least 2 layers")) return false;
    if (!check(layout.width > 200.0f && layout.height > 100.0f, "layout has positive size")) return false;
    bool deterministic = layout.routes.size() == layout2.routes.size();
    for (size_t i = 0; deterministic && i < layout.boxes.size(); ++i) {
        deterministic = layout.boxes[i].x == layout2.boxes[i].x && layout.boxes[i].y == layout2.boxes[i].y &&
                        layout.boxes[i].layer == layout2.boxes[i].layer;
    }
    for (size_t i = 0; deterministic && i < layout.routes.size(); ++i) {
        deterministic = layout.routes[i].p0.x == layout2.routes[i].p0.x && layout.routes[i].p3.y == layout2.routes[i].p3.y;
    }
    if (!check(deterministic, "layout deterministic")) return false;

    // Non-overlap between any two node boxes.
    for (size_t i = 0; i < layout.boxes.size(); ++i) {
        for (size_t j = i + 1; j < layout.boxes.size(); ++j) {
            const NodeBox& a = layout.boxes[i];
            const NodeBox& b = layout.boxes[j];
            const bool overlap = a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
            if (!check(!overlap, "node boxes must not overlap")) return false;
        }
    }
    // Cycle nodes share a layer; isolated nodes sit in layer 0.
    if (!check(layout.boxes[static_cast<size_t>(ia)].layer == layout.boxes[static_cast<size_t>(ib)].layer, "a/b share a layer")) return false;
    if (!check(layout.boxes[static_cast<size_t>(iselfy)].layer == 0, "self-loop node stays in layer 0")) return false;
    if (!check(layout.boxes[static_cast<size_t>(iiso)].layer == 0, "isolated node in layer 0")) return false;
    if (!check(layout.boxes[static_cast<size_t>(ia)].layer > layout.boxes[static_cast<size_t>(iapp)].layer, "app (with app->b relation) sits left of a/b cycle")) return false;
    // Every forward edge goes left->right; same-layer edges arc.
    for (size_t e = 0; e < model.edges.size(); ++e) {
        const Edge& edge = model.edges[e];
        const NodeBox& from = layout.boxes[static_cast<size_t>(edge.from)];
        const NodeBox& to = layout.boxes[static_cast<size_t>(edge.to)];
        const EdgeRoute& route = layout.routes[e];
        if (from.layer == to.layer) {
            if (!check(route.same_layer, "same-layer edge uses arc route")) return false;
        } else {
            if (!check(from.layer < to.layer, "cross-layer edge flows left to right")) return false;
            if (!check(route.p3.x >= from.x + from.w, "cross-layer route ends to the right of source")) return false;
        }
        // Route endpoints on node borders (within a pixel).
        const bool start_on_from = (std::fabs(route.p0.x - (from.x + from.w)) < 1.5f || std::fabs(route.p0.x - from.x) < 1.5f) &&
                                   route.p0.y >= from.y - 1.5f && route.p0.y <= from.y + from.h + 1.5f;
        const bool end_on_to = (std::fabs(route.p3.x - to.x) < 1.5f || std::fabs(route.p3.x - (to.x + to.w)) < 1.5f) &&
                               route.p3.y >= to.y - 1.5f && route.p3.y <= to.y + to.h + 1.5f;
        if (!check(start_on_from && end_on_to, "route endpoints sit on the node borders")) return false;
        if (!check(std::isfinite(route.label_pos.x) && std::isfinite(route.label_pos.y), "label position finite")) return false;
    }
    // a<->b arcs are nested on the right so both arrows stay visible and never
    // collide with the column to the left; the upward arc is the wider one.
    float ab_bulge = 0.0f;
    float ba_bulge = 0.0f;
    for (size_t e = 0; e < model.edges.size(); ++e) {
        const Edge& edge = model.edges[e];
        if (edge.from == ia && edge.to == ib && edge.kind == EdgeKind::Required) ab_bulge = layout.routes[e].bulge;
        if (edge.from == ib && edge.to == ia && edge.kind == EdgeKind::Required) ba_bulge = layout.routes[e].bulge;
    }
    if (!check(ab_bulge > 0.0f && ba_bulge > ab_bulge, "a<->b arcs nested on the right (upward arc wider)")) return false;
    for (size_t e = 0; e < model.edges.size(); ++e) {
        const Edge& edge = model.edges[e];
        if (edge.from == ia && edge.to == ib && edge.kind == EdgeKind::Required) {
            if (!check(layout.routes[e].same_layer && layout.routes[e].bulge > 0.0f, "a->b arc bulges right")) return false;
        }
        if (edge.from == ib && edge.to == ia && edge.kind == EdgeKind::Required) {
            if (!check(layout.routes[e].same_layer && layout.routes[e].bulge > 0.0f, "b->a arc bulges right (nested)")) return false;
        }
    }

    // --- routing helpers -----------------------------------------------------
    {
        const EdgeRoute& route = layout.routes[0];
        const Point start = cubic_point(route, 0.0f);
        const Point end = cubic_point(route, 1.0f);
        if (!check(std::fabs(start.x - route.p0.x) < 0.01f && std::fabs(end.y - route.p3.y) < 0.01f, "cubic endpoints")) return false;
        const Point mid = cubic_point(route, 0.5f);
        if (!check(distance_to_route(route, mid) < 0.05f, "distance to route at midpoint is zero")) return false;
        if (!check(distance_to_route(route, {mid.x + 500.0f, mid.y + 500.0f}) > 100.0f, "distance to far point is large")) return false;
    }

    // --- fit_view: graph fits the viewport and stays centered -----------------
    {
        const View view = fit_view(layout, 900.0f, 420.0f);
        if (!check(view.zoom >= 0.35f && view.zoom <= 1.3f, "fit zoom clamped")) return false;
        const Point tl = to_screen(view, {0.0f, 0.0f}, 0.0f, 0.0f);
        const Point br = to_screen(view, {layout.width, layout.height}, 0.0f, 0.0f);
        if (!check(tl.x >= 0.0f && tl.y >= 0.0f && br.x <= 900.01f && br.y <= 420.01f, "fit view contains the graph")) return false;
        if (!check(std::fabs((tl.x + br.x) * 0.5f - 450.0f) < 1.0f, "fit view centers horizontally")) return false;
        const Point roundtrip = to_graph(view, tl.x, tl.y, 0.0f, 0.0f);
        if (!check(std::fabs(roundtrip.x) < 0.01f && std::fabs(roundtrip.y) < 0.01f, "screen/graph roundtrip")) return false;
    }

    // --- malformed input is rejected without throwing -------------------------
    {
        const Model bad = build_model(json::object());
        if (!check(!bad.valid && !bad.error.empty(), "missing mods -> invalid model with error")) return false;
        const Model empty = build_model(json{{"ok", true}, {"mods", json::array()}});
        if (!check(empty.valid && empty.nodes.empty() && empty.cycles.empty(), "empty mods -> valid empty model")) return false;
        const Layout empty_layout = compute_layout(empty);
        if (!check(empty_layout.boxes.empty() && empty_layout.routes.empty(), "empty model -> empty layout")) return false;
        // Partial report without cycles/aliases/load_order must not crash.
        const Model partial = build_model(json{{"mods", json::array({{{"id", "only"}}})}});
        if (!check(partial.valid && partial.nodes.size() == 1 && partial.edges.empty(), "partial report tolerated")) return false;
        const Layout partial_layout = compute_layout(partial);
        if (!check(partial_layout.boxes.size() == 1 && partial_layout.layers == 1, "single node layout")) return false;
    }

    return true;
}

}  // namespace depgraph
