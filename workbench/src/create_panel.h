#pragma once

#include <cstddef>
#include <functional>
#include <string>
#include <vector>

#include "rmtool_bridge.h"

namespace rmwb {

// Creation is independent of the mod being edited. Both pages share the
// destination with the single-entry builder and never change the workspace.
class CreatePanel {
public:
    using Translator = const char* (*)(const char*, const char*);
    using Picker = std::function<void()>;

    bool self_test(const BridgeOptions& bridge);
    // Counts from the last successful self_test()/gallery load, used by the
    // `--self-test-authoring` summary line.
    std::size_t template_count() const;
    std::size_t available_template_count() const;
    bool draw_templates(const BridgeOptions& bridge, std::string& dest, Translator tr, const Picker& pick_dest);
    bool draw_batch(const BridgeOptions& bridge, std::string& dest, Translator tr,
                    const Picker& pick_dest, const Picker& pick_spec);

    std::string spec;     // host file picker target
    std::string created;  // path from the last successful action
    std::string log;

private:
    struct Starter {
        std::string name, kind, description, description_zh;
        bool available;
        std::vector<std::string> missing;
    };
    std::vector<Starter> starters;
    size_t selected = 0;
    bool loaded = false;
    std::string source, gallery_error;
    std::string mod_id = "my-mod", name, author, description;
    std::string last_dest, last_spec, preview, diagnostics;
    bool batch_page = false;
    bool first_batch_view = true;
    nlohmann::json registrations;

    bool load_gallery(const BridgeOptions& bridge);
    std::vector<std::string> new_args(const BridgeOptions& bridge, const std::string& dest) const;
    std::vector<std::string> batch_args(const std::string& dest) const;
    bool create_mod(const BridgeOptions& bridge, const std::string& dest);
    bool build_batch(const BridgeOptions& bridge, const std::string& dest);
    void reset_result();
    void destination(std::string& dest, Translator tr, const Picker& pick_dest);
    void show_result(Translator tr) const;
    void preview_file(Translator tr);
};

}  // namespace rmwb
