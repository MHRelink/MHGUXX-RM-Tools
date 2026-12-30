// Shared visual design system for RM Workbench (header-only, C++17).
//
// One source of truth for the dark/light palettes, spacing/rounding metrics,
// typography handles and the small widgets used by main.cpp and the tab
// panels, so the whole app reads as one product instead of default ImGui with
// per-file colors:
//   * dark (default) + light palettes, accent primary / raised secondary /
//     red-tinted danger buttons, recessed inputs vs raised buttons;
//   * typography hierarchy: 17 px CJK body, 19.5 px bold headings, 15.5 px
//     medium labels/tabs, 13.5 px captions and 13.5 px monospace code/log/path
//     (mono + CJK merged; --no-cjk-font falls back to Latin/default fonts);
//   * pills/badges, section headings, cards, code boxes, empty states, elided
//     path captions and toolbar hints.
#pragma once

#include <algorithm>
#include <string>

#include "imgui.h"
#include "imgui_stdlib.h"

namespace ui {

struct Palette {
    ImVec4 bg;             // app background (behind cards)
    ImVec4 panel;          // cards / topbar / sidebar / detail / log
    ImVec4 panel_alt;      // inner cards, table headers, subtle stripes
    ImVec4 raised;         // secondary buttons, hover pills
    ImVec4 raised_hover;
    ImVec4 raised_active;
    ImVec4 border;
    ImVec4 border_strong;
    ImVec4 text;
    ImVec4 muted;
    ImVec4 accent;
    ImVec4 accent_hover;
    ImVec4 accent_active;
    ImVec4 on_accent;
    ImVec4 input_bg;
    ImVec4 input_hover;
    ImVec4 input_active;
    ImVec4 row_hover;
    ImVec4 row_selected;
    ImVec4 ok;
    ImVec4 warn;
    ImVec4 err;
    ImVec4 info;
    ImVec4 violet;
};

inline Palette g_pal;
inline bool g_dark = true;
inline ImFont* g_font_base = nullptr;   // 17 px body (full CJK range)
inline ImFont* g_font_bold = nullptr;   // 19.5 px headings
inline ImFont* g_font_tab = nullptr;    // 15.5 px tabs / labels
inline ImFont* g_font_small = nullptr;  // 13.5 px captions / pills
inline ImFont* g_font_mono = nullptr;   // 13.5 px monospace (log/path/code)

inline ImVec4 rgb(int r, int g, int b, float a = 1.0f) {
    return ImVec4(r / 255.0f, g / 255.0f, b / 255.0f, a);
}
inline ImVec4 alpha(const ImVec4& c, float a) { return ImVec4(c.x, c.y, c.z, a); }
inline bool is_ascii(const std::string& text) {
    for (const unsigned char c : text) {
        if (c >= 0x80) return false;
    }
    return true;
}

inline void set_dark_palette() {
    g_pal.bg = rgb(11, 14, 20);
    g_pal.panel = rgb(20, 24, 32);
    g_pal.panel_alt = rgb(25, 30, 40);
    g_pal.raised = rgb(35, 42, 56);
    g_pal.raised_hover = rgb(46, 55, 72);
    g_pal.raised_active = rgb(56, 67, 87);
    g_pal.border = rgb(39, 47, 62);
    g_pal.border_strong = rgb(66, 80, 104);
    g_pal.text = rgb(231, 236, 244);
    g_pal.muted = rgb(148, 160, 178);
    g_pal.accent = rgb(64, 126, 244);
    g_pal.accent_hover = rgb(88, 146, 252);
    g_pal.accent_active = rgb(50, 105, 214);
    g_pal.on_accent = rgb(255, 255, 255);
    g_pal.input_bg = rgb(12, 15, 21);
    g_pal.input_hover = rgb(15, 19, 26);
    g_pal.input_active = rgb(16, 21, 29);
    g_pal.row_hover = rgb(29, 35, 47);
    g_pal.row_selected = rgb(34, 55, 92);
    g_pal.ok = rgb(74, 222, 156);
    g_pal.warn = rgb(250, 184, 92);
    g_pal.err = rgb(255, 118, 118);
    g_pal.info = rgb(122, 180, 255);
    g_pal.violet = rgb(176, 142, 255);
}

inline void set_light_palette() {
    g_pal.bg = rgb(235, 239, 245);
    g_pal.panel = rgb(255, 255, 255);
    g_pal.panel_alt = rgb(244, 247, 251);
    g_pal.raised = rgb(233, 238, 245);
    g_pal.raised_hover = rgb(222, 229, 239);
    g_pal.raised_active = rgb(210, 219, 232);
    g_pal.border = rgb(207, 215, 227);
    g_pal.border_strong = rgb(164, 176, 195);
    g_pal.text = rgb(26, 33, 45);
    g_pal.muted = rgb(94, 107, 126);
    g_pal.accent = rgb(37, 99, 235);
    g_pal.accent_hover = rgb(29, 86, 212);
    g_pal.accent_active = rgb(24, 72, 182);
    g_pal.on_accent = rgb(255, 255, 255);
    g_pal.input_bg = rgb(255, 255, 255);
    g_pal.input_hover = rgb(250, 252, 255);
    g_pal.input_active = rgb(255, 255, 255);
    g_pal.row_hover = rgb(238, 242, 249);
    g_pal.row_selected = rgb(220, 232, 253);
    g_pal.ok = rgb(21, 128, 61);
    g_pal.warn = rgb(180, 90, 10);
    g_pal.err = rgb(190, 40, 40);
    g_pal.info = rgb(29, 90, 190);
    g_pal.violet = rgb(124, 58, 237);
}

inline void apply_theme(bool light) {
    g_dark = !light;
    if (light) set_light_palette(); else set_dark_palette();
    const Palette& p = g_pal;
    ImGuiStyle& st = ImGui::GetStyle();

    // Spacing / sizing tokens: compact rows, 27 px frames, 10 px cards.
    st.WindowPadding = ImVec2(12, 10);
    st.FramePadding = ImVec2(10, 5);
    st.CellPadding = ImVec2(8, 5);
    st.ItemSpacing = ImVec2(8, 7);
    st.ItemInnerSpacing = ImVec2(6, 5);
    st.ScrollbarSize = 10.0f;
    st.GrabMinSize = 10.0f;
    st.WindowRounding = 12.0f;
    st.ChildRounding = 10.0f;
    st.FrameRounding = 6.0f;
    st.PopupRounding = 10.0f;
    st.ScrollbarRounding = 6.0f;
    st.GrabRounding = 6.0f;
    st.TabRounding = 8.0f;
    st.WindowBorderSize = 0.0f;  // the root window is borderless; cards use child borders
    st.ChildBorderSize = 1.0f;
    st.FrameBorderSize = 1.0f;
    st.PopupBorderSize = 1.0f;
    st.TabBorderSize = 0.0f;
    st.SeparatorTextBorderSize = 1.0f;
    st.SeparatorTextAlign = ImVec2(0.0f, 0.5f);
    st.SeparatorTextPadding = ImVec2(0.0f, 9.0f);
    st.DisabledAlpha = 0.42f;
    st.AntiAliasedLines = true;
    st.AntiAliasedFill = true;

    ImVec4* c = st.Colors;
    c[ImGuiCol_Text] = p.text;
    c[ImGuiCol_TextDisabled] = p.muted;
    c[ImGuiCol_WindowBg] = p.bg;
    c[ImGuiCol_ChildBg] = p.panel;
    c[ImGuiCol_PopupBg] = light ? rgb(255, 255, 255) : rgb(24, 29, 38);
    c[ImGuiCol_Border] = p.border;
    c[ImGuiCol_BorderShadow] = ImVec4(0, 0, 0, 0);
    c[ImGuiCol_FrameBg] = p.input_bg;
    c[ImGuiCol_FrameBgHovered] = p.input_hover;
    c[ImGuiCol_FrameBgActive] = p.input_active;
    c[ImGuiCol_TitleBg] = p.panel;
    c[ImGuiCol_TitleBgActive] = p.panel;
    c[ImGuiCol_TitleBgCollapsed] = p.panel;
    c[ImGuiCol_MenuBarBg] = p.panel;
    c[ImGuiCol_ScrollbarBg] = ImVec4(0, 0, 0, 0);
    c[ImGuiCol_ScrollbarGrab] = alpha(p.muted, 0.35f);
    c[ImGuiCol_ScrollbarGrabHovered] = alpha(p.muted, 0.60f);
    c[ImGuiCol_ScrollbarGrabActive] = p.accent;
    c[ImGuiCol_CheckMark] = p.accent;
    c[ImGuiCol_CheckboxSelectedBg] = p.accent;
    c[ImGuiCol_SliderGrab] = p.accent;
    c[ImGuiCol_SliderGrabActive] = p.accent_hover;
    c[ImGuiCol_Button] = p.raised;
    c[ImGuiCol_ButtonHovered] = p.raised_hover;
    c[ImGuiCol_ButtonActive] = p.raised_active;
    c[ImGuiCol_Header] = p.row_selected;
    c[ImGuiCol_HeaderHovered] = p.row_hover;
    c[ImGuiCol_HeaderActive] = p.row_selected;
    c[ImGuiCol_Separator] = p.border;
    c[ImGuiCol_SeparatorHovered] = p.accent;
    c[ImGuiCol_SeparatorActive] = p.accent;
    c[ImGuiCol_ResizeGrip] = ImVec4(0, 0, 0, 0);
    c[ImGuiCol_ResizeGripHovered] = alpha(p.accent, 0.5f);
    c[ImGuiCol_ResizeGripActive] = p.accent;
    c[ImGuiCol_InputTextCursor] = p.accent;
    c[ImGuiCol_TabHovered] = p.raised_hover;
    c[ImGuiCol_Tab] = p.panel;
    c[ImGuiCol_TabSelected] = p.row_selected;
    c[ImGuiCol_TabSelectedOverline] = p.accent;
    c[ImGuiCol_TabDimmed] = p.panel;
    c[ImGuiCol_TabDimmedSelected] = p.row_selected;
    c[ImGuiCol_TabDimmedSelectedOverline] = p.accent;
    c[ImGuiCol_PlotLines] = p.accent;
    c[ImGuiCol_PlotLinesHovered] = p.accent_hover;
    c[ImGuiCol_PlotHistogram] = p.accent;
    c[ImGuiCol_PlotHistogramHovered] = p.accent_hover;
    c[ImGuiCol_TableHeaderBg] = p.panel_alt;
    c[ImGuiCol_TableBorderStrong] = p.border_strong;
    c[ImGuiCol_TableBorderLight] = p.border;
    c[ImGuiCol_TableRowBg] = ImVec4(0, 0, 0, 0);
    c[ImGuiCol_TableRowBgAlt] = alpha(p.text, g_dark ? 0.025f : 0.018f);
    c[ImGuiCol_TextLink] = p.accent;
    c[ImGuiCol_TextSelectedBg] = alpha(p.accent, 0.35f);
    c[ImGuiCol_TreeLines] = p.border_strong;
    c[ImGuiCol_DragDropTarget] = p.accent;
    c[ImGuiCol_DragDropTargetBg] = alpha(p.accent, 0.15f);
    c[ImGuiCol_UnsavedMarker] = p.warn;
    c[ImGuiCol_NavCursor] = alpha(p.accent, 0.8f);
    c[ImGuiCol_NavWindowingHighlight] = p.accent;
    c[ImGuiCol_NavWindowingDimBg] = alpha(p.bg, 0.6f);
    c[ImGuiCol_ModalWindowDimBg] = alpha(p.bg, 0.65f);
}

// --------------------------------------------------------------------------- typography helpers

inline void push_font(ImFont* font) {
    // ImGui 1.92: PushFont(font) alone keeps the *current* size; pass the
    // font's LegacySize so the bold/small/tab/mono handles switch size too.
    if (font) ImGui::PushFont(font, font->LegacySize > 0.0f ? font->LegacySize : 0.0f);
}
inline void pop_font(ImFont* font) {
    if (font) ImGui::PopFont();
}
inline ImFont* body_font() { return g_font_base ? g_font_base : ImGui::GetFont(); }
inline ImFont* small_font() { return g_font_small ? g_font_small : body_font(); }
inline ImFont* bold_font() { return g_font_bold ? g_font_bold : body_font(); }
inline ImFont* tab_font() { return g_font_tab ? g_font_tab : body_font(); }
inline ImFont* mono_font() { return g_font_mono ? g_font_mono : small_font(); }

// ImGui 1.92 renders a font at any size; LegacySize is the size passed to
// AddFontFromFileTTF (and the size PushFont() switches to).
inline float font_size(ImFont* font) { return font && font->LegacySize > 0.0f ? font->LegacySize : ImGui::GetFontSize(); }

inline float text_width(const char* text, ImFont* font = nullptr) {
    if (!text || !*text) return 0.0f;
    if (font) push_font(font);
    const float w = ImGui::CalcTextSize(text).x;
    if (font) pop_font(font);
    return w;
}
inline float small_width(const char* text) { return text_width(text, small_font()); }
inline float body_width(const char* text) { return text_width(text, body_font()); }
inline float tab_width(const char* text) { return text_width(text, tab_font()); }

// UTF-8 codepoint length at byte offset (safe for CJK / typographic glyphs).
inline int utf8_len(unsigned char c) {
    if (c < 0x80) return 1;
    if ((c & 0xE0) == 0xC0) return 2;
    if ((c & 0xF0) == 0xE0) return 3;
    if ((c & 0xF8) == 0xF0) return 4;
    return 1;
}

// Truncate with a trailing ellipsis (keeps the start of the text).
inline std::string elide_tail(const std::string& text, float max_width, ImFont* font = nullptr) {
    if (max_width <= 0.0f) return {};
    ImFont* f = font ? font : body_font();
    const float full = text_width(text.c_str(), f);
    if (full <= max_width) return text;
    static const char* kEllipsis = "\xE2\x80\xA6";  // U+2026
    const float ell_w = text_width(kEllipsis, f);
    if (ell_w >= max_width) return kEllipsis;
    std::string prefix;
    for (size_t i = 0; i < text.size();) {
        const int len = utf8_len(static_cast<unsigned char>(text[i]));
        if (i + static_cast<size_t>(len) > text.size()) break;
        const std::string candidate = prefix + text.substr(i, static_cast<size_t>(len));
        if (text_width((candidate + kEllipsis).c_str(), f) > max_width) break;
        prefix = candidate;
        i += static_cast<size_t>(len);
    }
    return prefix + kEllipsis;
}

// Truncate with a leading ellipsis (keeps the tail: paths, long identifiers).
inline std::string elide_head(const std::string& text, float max_width, ImFont* font = nullptr) {
    if (max_width <= 0.0f) return {};
    ImFont* f = font ? font : body_font();
    if (text_width(text.c_str(), f) <= max_width) return text;
    static const char* kEllipsis = "\xE2\x80\xA6";
    const float ell_w = text_width(kEllipsis, f);
    if (ell_w >= max_width) return kEllipsis;
    // Walk from the end so the kept tail is always valid UTF-8.
    std::string suffix;
    size_t start = text.size();
    while (start > 0) {
        size_t prev = start - 1;
        while (prev > 0 && (static_cast<unsigned char>(text[prev]) & 0xC0) == 0x80) --prev;
        const std::string candidate = text.substr(prev);
        if (text_width((std::string(kEllipsis) + candidate).c_str(), f) > max_width) break;
        suffix = candidate;
        start = prev;
    }
    return std::string(kEllipsis) + suffix;
}

// --------------------------------------------------------------------------- colors

inline ImVec4 kind_color(const std::string& kind) {
    if (kind == "lua") return g_pal.info;
    if (kind == "wasm") return g_pal.violet;
    if (kind == "native") return g_pal.ok;
    return g_pal.muted;
}

// --------------------------------------------------------------------------- headings / captions

// Section heading: accent bar + bold title + optional muted command hint.
inline void section(const char* title, const char* hint = nullptr) {
    ImDrawList* dl = ImGui::GetWindowDrawList();
    const ImVec2 p = ImGui::GetCursorScreenPos();
    const float lh = font_size(bold_font());
    dl->AddRectFilled(ImVec2(p.x, p.y + 2.0f), ImVec2(p.x + 3.0f, p.y + lh - 2.0f), ImGui::GetColorU32(g_pal.accent), 1.5f);
    ImGui::Dummy(ImVec2(3.0f, lh));
    ImGui::SameLine(0.0f, 8.0f);
    push_font(bold_font());
    ImGui::TextUnformatted(title);
    pop_font(bold_font());
    if (hint && *hint) {
        ImGui::SameLine(0.0f, 10.0f);
        push_font(small_font());
        ImGui::SetCursorPosY(ImGui::GetCursorPosY() + (lh - font_size(small_font())) * 0.5f);
        ImGui::TextDisabled("%s", hint);
        pop_font(small_font());
    }
    ImGui::Dummy(ImVec2(0.0f, 1.0f));
}

// Small muted toolbar hint placed to the right of a row of buttons/frames.
inline void toolbar_hint(const char* text) {
    ImGui::SameLine(0.0f, 10.0f);
    const float offset = std::max(0.0f, (ImGui::GetFrameHeight() - font_size(small_font())) * 0.5f);
    ImGui::SetCursorPosY(ImGui::GetCursorPosY() + offset);
    push_font(small_font());
    ImGui::TextDisabled("%s", text);
    pop_font(small_font());
}

// Vertical-center small hint text next to a frame-height row that was started
// with SameLine() (cursor y is the row top at that point).
inline void row_hint(const char* text) {
    const float offset = std::max(0.0f, (ImGui::GetFrameHeight() - font_size(small_font())) * 0.5f);
    ImGui::SetCursorPosY(ImGui::GetCursorPosY() + offset);
    push_font(small_font());
    ImGui::TextDisabled("%s", text);
    pop_font(small_font());
}

// Elided single-line caption with a full-text tooltip; advances one line.
inline void caption(const std::string& text, ImFont* font = nullptr, bool mono = false) {
    ImFont* f = font ? font : (mono ? mono_font() : small_font());
    const float avail = std::max(40.0f, ImGui::GetContentRegionAvail().x);
    const std::string shown = elide_tail(text, avail, f);
    push_font(f);
    ImGui::TextDisabled("%s", shown.c_str());
    if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", text.c_str());
    pop_font(f);
}

// Elided path caption (keeps the tail, tooltip shows the full path).
inline void path_caption(const std::string& path, const char* prefix = nullptr) {
    ImFont* f = mono_font();
    const float avail = std::max(60.0f, ImGui::GetContentRegionAvail().x);
    const std::string pre = prefix ? prefix : "";
    const float pre_w = text_width(pre.c_str(), f);
    const std::string shown = elide_head(path, std::max(20.0f, avail - pre_w), f);
    push_font(f);
    ImGui::TextDisabled("%s%s", pre.c_str(), shown.c_str());
    if (ImGui::IsItemHovered()) ImGui::SetTooltip("%s", path.c_str());
    pop_font(f);
}

// --------------------------------------------------------------------------- buttons

inline float button_width(const char* label) {
    return text_width(label, body_font()) + ImGui::GetStyle().FramePadding.x * 2.0f;
}

inline bool primary_button(const char* label, const ImVec2& size = ImVec2(0, 0)) {
    ImGui::PushStyleColor(ImGuiCol_Button, g_pal.accent);
    ImGui::PushStyleColor(ImGuiCol_ButtonHovered, g_pal.accent_hover);
    ImGui::PushStyleColor(ImGuiCol_ButtonActive, g_pal.accent_active);
    ImGui::PushStyleColor(ImGuiCol_Text, g_pal.on_accent);
    ImGui::PushStyleColor(ImGuiCol_Border, g_pal.accent);
    const bool clicked = ImGui::Button(label, size);
    ImGui::PopStyleColor(5);
    return clicked;
}

inline bool secondary_button(const char* label, const ImVec2& size = ImVec2(0, 0)) {
    ImGui::PushStyleColor(ImGuiCol_Button, g_pal.raised);
    ImGui::PushStyleColor(ImGuiCol_ButtonHovered, g_pal.raised_hover);
    ImGui::PushStyleColor(ImGuiCol_ButtonActive, g_pal.raised_active);
    ImGui::PushStyleColor(ImGuiCol_Text, g_pal.text);
    ImGui::PushStyleColor(ImGuiCol_Border, g_pal.border_strong);
    const bool clicked = ImGui::Button(label, size);
    ImGui::PopStyleColor(5);
    return clicked;
}

inline bool ghost_button(const char* label, const ImVec2& size = ImVec2(0, 0)) {
    ImGui::PushStyleColor(ImGuiCol_Button, ImVec4(0, 0, 0, 0));
    ImGui::PushStyleColor(ImGuiCol_ButtonHovered, g_pal.raised_hover);
    ImGui::PushStyleColor(ImGuiCol_ButtonActive, g_pal.raised_active);
    ImGui::PushStyleColor(ImGuiCol_Border, ImVec4(0, 0, 0, 0));
    ImGui::PushStyleColor(ImGuiCol_Text, g_pal.muted);
    const bool clicked = ImGui::Button(label, size);
    ImGui::PopStyleColor(5);
    return clicked;
}

inline bool danger_button(const char* label, const ImVec2& size = ImVec2(0, 0)) {
    const ImVec4 bg = ImVec4(g_pal.err.x, g_pal.err.y, g_pal.err.z, g_dark ? 0.14f : 0.10f);
    ImGui::PushStyleColor(ImGuiCol_Button, bg);
    ImGui::PushStyleColor(ImGuiCol_ButtonHovered, alpha(g_pal.err, g_dark ? 0.28f : 0.20f));
    ImGui::PushStyleColor(ImGuiCol_ButtonActive, alpha(g_pal.err, g_dark ? 0.38f : 0.28f));
    ImGui::PushStyleColor(ImGuiCol_Text, g_pal.err);
    ImGui::PushStyleColor(ImGuiCol_Border, alpha(g_pal.err, 0.42f));
    const bool clicked = ImGui::Button(label, size);
    ImGui::PopStyleColor(5);
    return clicked;
}

// Pill-style tab used by the builder sub-tabs / small segmented controls.
inline bool tab_button(const char* label, bool selected) {
    ImGui::PushStyleVar(ImGuiStyleVar_FramePadding, ImVec2(10, 5));
    ImGui::PushStyleVar(ImGuiStyleVar_FrameRounding, 8.0f);
    ImGui::PushStyleColor(ImGuiCol_Button, selected ? g_pal.accent : ImVec4(0, 0, 0, 0));
    ImGui::PushStyleColor(ImGuiCol_ButtonHovered, selected ? g_pal.accent_hover : g_pal.raised_hover);
    ImGui::PushStyleColor(ImGuiCol_ButtonActive, selected ? g_pal.accent_active : g_pal.raised_active);
    ImGui::PushStyleColor(ImGuiCol_Border, ImVec4(0, 0, 0, 0));
    ImGui::PushStyleColor(ImGuiCol_Text, selected ? g_pal.on_accent : g_pal.muted);
    const bool clicked = ImGui::Button(label);
    ImGui::PopStyleColor(5);
    ImGui::PopStyleVar(2);
    return clicked;
}

// --------------------------------------------------------------------------- pills / badges

inline ImVec2 pill_size(const char* text, bool dot = true) {
    ImFont* font = small_font();
    const float h = font_size(font) + 6.0f;
    const float dot_w = dot ? 11.0f : 0.0f;
    return ImVec2(18.0f + dot_w + text_width(text, font), h);
}

// Draw-only status pill (dot + text) at an absolute screen position.
inline void pill_paint(const ImVec2& pos, const char* text, const ImVec4& color, bool dot = true) {
    ImFont* font = small_font();
    const float fs = font_size(font);
    const float ts = text_width(text, font);
    const float h = fs + 6.0f;
    const float dot_w = dot ? 11.0f : 0.0f;
    const float w = 18.0f + dot_w + ts;
    ImDrawList* dl = ImGui::GetWindowDrawList();
    const ImVec2 end(pos.x + w, pos.y + h);
    dl->AddRectFilled(pos, end, ImGui::GetColorU32(alpha(color, g_dark ? 0.15f : 0.10f)), h * 0.5f);
    dl->AddRect(pos, end, ImGui::GetColorU32(alpha(color, g_dark ? 0.42f : 0.32f)), h * 0.5f, 0, 1.0f);
    if (dot) dl->AddCircleFilled(ImVec2(pos.x + 9.0f + 5.0f, pos.y + h * 0.5f), 2.6f, ImGui::GetColorU32(color));
    dl->AddText(font, fs, ImVec2(pos.x + 9.0f + dot_w, pos.y + (h - fs) * 0.5f), ImGui::GetColorU32(color), text);
}

inline ImVec2 pill_draw(const ImVec2& pos, const char* text, const ImVec4& color, bool dot = true) {
    const ImVec2 sz = pill_size(text, dot);
    pill_paint(pos, text, color, dot);
    return sz;
}

// Inline pill: paints at the cursor and advances the layout by its size.
inline ImVec2 pill(const char* text, const ImVec4& color, bool dot = true, const char* tooltip = nullptr) {
    const ImVec2 pos = ImGui::GetCursorScreenPos();
    const ImVec2 sz = pill_size(text, dot);
    pill_paint(pos, text, color, dot);
    ImGui::Dummy(sz);
    if (tooltip && *tooltip && ImGui::IsItemHovered()) ImGui::SetTooltip("%s", tooltip);
    return sz;
}

// Small muted text on the same row as a pill (vertically centred on the pill).
inline void hint_after_pill(const char* text) {
    if (!text || !*text) return;
    ImGui::SameLine(0.0f, 8.0f);
    ImGui::SetCursorPosY(ImGui::GetCursorPosY() + 3.0f);
    push_font(small_font());
    ImGui::TextDisabled("%s", text);
    pop_font(small_font());
}

// Compact badge text for the custom tab strip and table status columns.
inline ImVec2 mini_badge_size(const char* text) {
    ImFont* font = small_font();
    return ImVec2(text_width(text, font) + 12.0f, font_size(font) + 4.0f);
}
inline void mini_badge_paint(const ImVec2& pos, const char* text, const ImVec4& color, bool on_accent = false) {
    ImFont* font = small_font();
    const float fs = font_size(font);
    const float ts = text_width(text, font);
    const float w = ts + 12.0f;
    const float h = fs + 4.0f;
    ImDrawList* dl = ImGui::GetWindowDrawList();
    const ImVec2 end(pos.x + w, pos.y + h);
    if (on_accent) {
        dl->AddRectFilled(pos, end, ImGui::GetColorU32(rgb(255, 255, 255, 0.22f)), 5.0f);
        dl->AddText(font, fs, ImVec2(pos.x + 6.0f, pos.y + 2.0f), ImGui::GetColorU32(rgb(255, 255, 255)), text);
    } else {
        dl->AddRectFilled(pos, end, ImGui::GetColorU32(alpha(color, g_dark ? 0.16f : 0.11f)), 5.0f);
        dl->AddText(font, fs, ImVec2(pos.x + 6.0f, pos.y + 2.0f), ImGui::GetColorU32(color), text);
    }
}

// --------------------------------------------------------------------------- cards / code boxes / empty states

// Auto-height inner card (lighter panel + border). Call card_end() to finish.
inline void card_begin(const char* id) {
    ImGui::PushStyleColor(ImGuiCol_ChildBg, g_pal.panel_alt);
    ImGui::PushStyleColor(ImGuiCol_Border, g_pal.border);
    ImGui::PushStyleVar(ImGuiStyleVar_ChildRounding, 10.0f);
    ImGui::PushStyleVar(ImGuiStyleVar_WindowPadding, ImVec2(12, 10));
    ImGui::BeginChild(id, ImVec2(0, 0), ImGuiChildFlags_Borders | ImGuiChildFlags_AutoResizeY);
}
inline void card_end() {
    ImGui::EndChild();
    ImGui::PopStyleVar(2);
    ImGui::PopStyleColor(2);
}

// Recessed monospace box for raw CLI output / YAML / log lines.
// `mono == false` falls back to the body font (e.g. read-only files with CJK).
inline void box_begin(const char* id, float height, bool mono = true) {
    ImGui::PushStyleColor(ImGuiCol_ChildBg, g_pal.input_bg);
    ImGui::PushStyleColor(ImGuiCol_Border, g_pal.border);
    ImGui::PushStyleVar(ImGuiStyleVar_ChildRounding, 8.0f);
    ImGui::PushStyleVar(ImGuiStyleVar_WindowPadding, ImVec2(10, 8));
    ImGui::PushStyleVar(ImGuiStyleVar_ItemSpacing, ImVec2(8, 2));
    push_font(mono ? mono_font() : body_font());
    ImGui::BeginChild(id, ImVec2(0, height), ImGuiChildFlags_Borders);
}
inline void box_end() {
    ImGui::EndChild();
    ImGui::PopFont();
    ImGui::PopStyleVar(3);
    ImGui::PopStyleColor(2);
}

// Draws a subtle card with accent bar + title + wrapped hint; advances layout.
inline void empty_state(const char* title, const char* hint = nullptr) {
    ImDrawList* dl = ImGui::GetWindowDrawList();
    const ImVec2 p = ImGui::GetCursorScreenPos();
    const float w = std::max(160.0f, ImGui::GetContentRegionAvail().x);
    ImFont* tf = bold_font();
    ImFont* hf = small_font();
    const char* use_hint = (hint && *hint) ? hint : nullptr;
    const float pad = 16.0f;
    const float icon_w = 14.0f;
    const float text_w = std::max(80.0f, w - pad * 2.0f - icon_w);
    const float title_h = font_size(tf);
    float hint_h = 0.0f;
    if (use_hint) {
        push_font(hf);
        hint_h = ImGui::CalcTextSize(use_hint, nullptr, false, text_w).y;
        pop_font(hf);
    }
    const float h = pad + title_h + (use_hint ? 5.0f + hint_h : 0.0f) + pad;
    dl->AddRectFilled(p, ImVec2(p.x + w, p.y + h), ImGui::GetColorU32(g_pal.panel_alt), 10.0f);
    dl->AddRect(p, ImVec2(p.x + w, p.y + h), ImGui::GetColorU32(g_pal.border), 10.0f);
    dl->AddRectFilled(ImVec2(p.x + pad, p.y + pad + 2.0f), ImVec2(p.x + pad + 3.0f, p.y + pad + title_h - 2.0f),
                      ImGui::GetColorU32(g_pal.accent), 1.5f);
    ImGui::Dummy(ImVec2(w, h));
    const ImVec2 inner(p.x + pad + icon_w, p.y + pad);
    ImGui::SetCursorScreenPos(inner);
    push_font(tf);
    ImGui::TextUnformatted(title);
    pop_font(tf);
    if (use_hint) {
        ImGui::SetCursorScreenPos(ImVec2(inner.x, inner.y + title_h + 5.0f));
        push_font(hf);
        ImGui::PushTextWrapPos(inner.x + text_w);
        ImGui::TextDisabled("%s", use_hint);
        ImGui::PopTextWrapPos();
        pop_font(hf);
    }
    // Submit an item at the bottom edge so the cursor move below the card is a
    // legal layout extension (ImGui 1.92 asserts otherwise) and the next widget
    // starts after the card + normal spacing.
    ImGui::SetCursorScreenPos(ImVec2(p.x, p.y + h));
    ImGui::Dummy(ImVec2(w, 0.0f));
}

}  // namespace ui
