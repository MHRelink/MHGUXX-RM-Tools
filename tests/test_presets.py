"""Tests for ``rmtool.presets`` (curated presets + template gallery).

Pure in-memory tests: no network, no game data, no upstream checkout and no
temporary files (nothing is written to /tmp or anywhere else).  API names,
hook/event names and CLI flags asserted here were checked against the
MHGUXX-Relink checkout (``RUNTIME-MODS-API.md``, ``RUNTIME-MODS-GUIDE.md``,
``sdk/runtime-mod/examples/*``, ``lib/mhgu.lua``, ``runtime/runtime_mod_lua.c``,
``rmod_check.py``) and this repo's ``rmtool`` CLI.
"""

from __future__ import annotations

import json
import re
import unittest

from rmtool import presets, templates

PLACEHOLDER_RE = re.compile(r"\{\{([a-z][a-z0-9_]*)\}\}")
ANY_BRACE_RE = re.compile(r"\{\{[^}]*\}\}")
SETTING_CALL_RE = re.compile(r"rm\.(setting_(?:bool|int|float|text|choice|action))\s*(\{|\(|\n)")
SETTING_POSITIONAL_RE = re.compile(r"rm\.setting_(?:bool|int|float|text|choice|action)\s*\(")
RM_TOKEN_RE = re.compile(r"\brm\.([A-Za-z_][A-Za-z0-9_]*)")
# ``mhgu.lua`` is a file name in comments, not a helper call/property: skip it.
MHGU_CALL_RE = re.compile(r"\bmhgu\.(?!lua\b)([a-z_][a-z0-9_]*)\s*\(")
MHGU_PROP_RE = re.compile(r"\bmhgu\.(?!lua\b)([a-z_][a-z0-9_]*)\b(?!\s*\()")
HOOK_NAME_RE = re.compile(r"\brm\.hook\(\s*'([^']+)'")
EVENT_NAME_RE = re.compile(r"\brm\.event\(\s*'([^']+)'")
RMTOOL_CMD_RE = re.compile(r"\brmtool\s+(?:--relink\s+\S+\s+)?([a-z][a-z-]*)")

#: Sample values for every placeholder used by a preset.  Kept explicit so a
#: new placeholder cannot silently escape the substitution tests.
SAMPLE_VALUES = {
    "mod_id": "demo-mod",
    "mods_dir": "runtime_mods",
    "mod_dir": "runtime_mods/demo-mod",
    "template": "lua-f1",
    "name": "Demo Item",
    "item_id": "2991",
    "armor_id": "1287",
    "data_id": "0x7f31",
    "armor_name": "Demo Armor",
    "weapon_name": "Demo Blade",
    "ore_name": "Demo Ore",
    "key_dir": "keys",
    "archive": "demo-mod.rmod",
}

#: Placeholders whose sample value must stay valid Lua / CLI for that preset.
SAMPLE_OVERRIDES = {
    "content-weapon-lua": {"data_id": "31001"},
    "content-style-weapon": {"data_id": "0x7f31"},
    "content-recipe-forge": {"data_id": "0x7f63"},
    "workflow-content-new": {"mod_id": "demo-mod", "mods_dir": "runtime_mods"},
}

#: API names used in the Lua snippets.  Every entry is present in upstream
#: ``sdk/runtime-mod/rmod_check.py`` KNOWN_API (the rm table constants BEFORE /
#: AROUND / AFTER / REPLACE are defined in ``runtime/runtime_mod_lua.c``).
ALLOWED_RM_NAMES = {
    "BEFORE",
    "AROUND",
    "AFTER",
    "HOOK_TICK",
    "asset_read",
    "call_arg",
    "call_next",
    "call_result",
    "call_set_arg",
    "call_set_result",
    "config_get_bool",
    "config_get_choice",
    "config_get_float",
    "config_get_int",
    "config_get_text",
    "data_write",
    "event",
    "event_remove",
    "hit_context",
    "hook",
    "hook_remove",
    "hud_text",
    "log",
    "notify",
    "register_content",
    "register_controller_v1",
    "setting_action",
    "setting_bool",
    "setting_choice",
    "setting_float",
    "setting_int",
    "setting_text",
    "ui_button",
    "ui_checkbox",
    "ui_content_w",
    "ui_image_at",
    "ui_page",
    "ui_panel",
    "ui_progress",
    "ui_rect",
    "ui_remove",
    "ui_select",
    "ui_slider",
    "ui_space",
    "ui_table",
    "ui_text",
    "ui_text_at",
    "ui_texture",
    "ui_tree",
    "ui_tree_end",
}

#: mhgu.* helpers used in the content presets (all defined in
#: ``sdk/runtime-mod/lib/mhgu.lua``; ``mhgu.content`` is a table property).
ALLOWED_MHGU_CALLS = {
    "equip",
    "equipment",
    "finalize",
    "item",
    "recipe",
    "setting",
    "style",
    "weapon",
}
ALLOWED_MHGU_PROPS = {"content"}

#: Documented hook points / events used by the hook and event presets
#: (rmod_check.py EVENTS + RUNTIME-MODS-GUIDE.md sections 3/7.9b).
ALLOWED_HOOK_POINTS = {"game.hit", "game.hit.damage", "game.hit.settle", "game.update"}
ALLOWED_EVENTS = {"host.frame", "host.settings_save", "game.hit"}

#: rmtool subcommands referenced by workflow/diagnostics presets.  ``deps``
#: (analyzer) and ``preset`` (this library) are wired by the Lead; the rest
#: already exist in cli.py.
KNOWN_RMTOOL_COMMANDS = {
    "doctor",
    "info",
    "new",
    "list",
    "check",
    "audit",
    "pack",
    "api",
    "catalog",
    "inspect",
    "explain",
    "locale",
    "content",
    "ports",
    "deps",
    "load-plan",
    "preset",
}


def sample_values_for(preset: dict) -> dict[str, str]:
    """Return a full placeholder->sample mapping for one preset dict."""
    values = dict(SAMPLE_VALUES)
    values.update(SAMPLE_OVERRIDES.get(preset["id"], {}))
    return {key: values[key] for key in preset["placeholders"]}


def body_of(preset_id: str, values: dict[str, str] | None = None) -> str:
    return presets.get_preset(preset_id, values)["body"]


def all_preset_text(preset_id: str, *, include_body: bool = True, include_notes: bool = True) -> str:
    data = presets.get_preset(preset_id)
    parts: list[str] = []
    if include_body:
        parts.append(data["body"])
    if include_notes:
        parts.extend(data["notes"])
    return "\n".join(parts)


# --------------------------------------------------------------------------- catalog


class PresetCatalogTests(unittest.TestCase):
    def test_preset_count_and_unique_ids(self) -> None:
        catalog = presets.list_presets()
        self.assertIsInstance(catalog, list)
        self.assertGreaterEqual(len(catalog), 12)
        ids = [entry["id"] for entry in catalog]
        self.assertEqual(len(ids), len(set(ids)), "preset ids must be unique")
        for preset_id in ids:
            self.assertRegex(preset_id, r"^[a-z][a-z0-9-]*$")
        # Stable order: repeated calls return equal data.
        self.assertEqual(catalog, presets.list_presets())

    def test_preset_metadata_shape(self) -> None:
        for entry in presets.list_presets():
            self.assertEqual(set(entry), {"id", "title", "category", "summary", "tags"})
            self.assertEqual(entry["id"], entry["id"].strip())
            for field in ("title", "summary"):
                self.assertIsInstance(entry[field], str)
                self.assertGreaterEqual(len(entry[field].strip()), 12, f"{entry['id']}: {field} too short")
            self.assertIn(entry["category"], presets.CATEGORIES)
            self.assertIsInstance(entry["tags"], list)
            self.assertTrue(entry["tags"], f"{entry['id']}: expected tags")
            self.assertTrue(all(isinstance(tag, str) and tag for tag in entry["tags"]))
            self.assertEqual(len(entry["tags"]), len(set(entry["tags"])), f"{entry['id']}: duplicate tags")

    def test_all_categories_covered(self) -> None:
        self.assertEqual(
            presets.CATEGORIES,
            ("hooks", "events", "settings", "ui", "content", "workflow", "diagnostics"),
        )
        self.assertIs(presets.PRESET_CATEGORIES, presets.CATEGORIES)
        catalog = presets.list_presets()
        counts = {category: 0 for category in presets.CATEGORIES}
        for entry in catalog:
            counts[entry["category"]] += 1
        for category, count in counts.items():
            self.assertGreaterEqual(count, 1, f"category {category!r} has no presets")
        self.assertGreaterEqual(counts["hooks"], 3)
        self.assertGreaterEqual(counts["events"], 3)
        self.assertGreaterEqual(counts["settings"], 4)
        self.assertGreaterEqual(counts["ui"], 3)
        self.assertGreaterEqual(counts["content"], 4)
        self.assertGreaterEqual(counts["workflow"], 6)
        self.assertGreaterEqual(counts["diagnostics"], 2)

    def test_required_preset_ids_present(self) -> None:
        ids = {entry["id"] for entry in presets.list_presets()}
        required = {
            "hook-around",
            "hook-before",
            "hook-after",
            "event-host-frame",
            "f1-setting-bool",
            "f1-setting-choice",
            "ui-panel",
            "content-item-lua",
            "content-weapon-lua",
            "content-armor-lua",
            "workflow-content-new",
            "workflow-locale",
            "workflow-pack-sign",
            "workflow-explain",
            "workflow-deps",
        }
        self.assertTrue(required <= ids, f"missing required presets: {sorted(required - ids)}")

    def test_stable_category_grouping(self) -> None:
        catalog = presets.list_presets()
        order = [presets.CATEGORIES.index(entry["category"]) for entry in catalog]
        self.assertEqual(order, sorted(order), "presets should be grouped in CATEGORIES order")
        # Within a category, ids are stable across calls.
        self.assertEqual(
            [(entry["category"], entry["id"]) for entry in catalog],
            [(entry["category"], entry["id"]) for entry in presets.list_presets()],
        )

    def test_get_preset_shape_and_consistency(self) -> None:
        catalog = {entry["id"]: entry for entry in presets.list_presets()}
        expected_keys = {"id", "title", "category", "summary", "body", "notes", "see", "placeholders"}
        for preset_id, entry in catalog.items():
            data = presets.get_preset(preset_id)
            self.assertEqual(set(data), expected_keys, preset_id)
            for field in ("id", "title", "category", "summary"):
                self.assertEqual(data[field], entry[field], f"{preset_id}: {field} mismatch")
            self.assertEqual(data["body"], presets.render_preset(preset_id), preset_id)
            self.assertIsInstance(data["body"], str)
            self.assertGreaterEqual(len(data["body"].strip()), 40, f"{preset_id}: body too short")
            self.assertIsInstance(data["notes"], list)
            self.assertTrue(data["notes"], f"{preset_id}: expected notes")
            self.assertTrue(all(isinstance(note, str) and note.strip() for note in data["notes"]))
            self.assertIsInstance(data["see"], list)
            self.assertTrue(data["see"], f"{preset_id}: expected see references")
            self.assertTrue(all(isinstance(ref, str) and ref.strip() for ref in data["see"]))
            self.assertIsInstance(data["placeholders"], list)
            self.assertTrue(all(isinstance(key, str) for key in data["placeholders"]))

    def test_json_serializable(self) -> None:
        payload = {
            "presets": presets.list_presets(),
            "templates": presets.list_templates(),
            "details": [presets.get_preset(entry["id"]) for entry in presets.list_presets()],
        }
        encoded = json.dumps(payload, ensure_ascii=False)
        decoded = json.loads(encoded)
        self.assertEqual(decoded["presets"], payload["presets"])
        self.assertEqual(decoded["templates"], payload["templates"])
        self.assertEqual(decoded["details"], payload["details"])

    def test_returns_fresh_copies(self) -> None:
        first = presets.list_presets()
        first[0]["title"] = "mutated"
        first[0]["tags"].append("mutated")
        first[0]["id"] = "mutated"
        second = presets.list_presets()
        self.assertNotEqual(second[0]["id"], "mutated")
        self.assertNotIn("mutated", second[0]["tags"])
        self.assertNotEqual(second[0]["title"], "mutated")

        raw = presets.get_preset("hook-around")
        raw["body"] = "mutated"
        raw["notes"].append("mutated")
        raw["see"].append("mutated")
        raw["placeholders"].append("mutated")
        again = presets.get_preset("hook-around")
        self.assertIn("rm.hook", again["body"])
        self.assertNotIn("mutated", again["notes"])
        self.assertNotIn("mutated", again["see"])
        self.assertNotIn("mutated", again["placeholders"])

        template = presets.list_templates()
        template[0]["description"] = "mutated"
        template[0]["command"] = "mutated"
        self.assertNotEqual(presets.list_templates()[0]["command"], "mutated")
        one = presets.get_template("lua-ui")
        one["description"] = "mutated"
        self.assertNotEqual(presets.get_template("lua-ui")["description"], "mutated")

    def test_public_error_type(self) -> None:
        self.assertTrue(issubclass(presets.PresetError, RuntimeError))
        for name in (
            "list_presets",
            "get_preset",
            "render_preset",
            "list_templates",
            "get_template",
            "format_preset_list",
            "format_preset",
            "format_templates",
        ):
            self.assertTrue(callable(getattr(presets, name)), name)


# --------------------------------------------------------------------------- placeholders


class PlaceholderTests(unittest.TestCase):
    def test_placeholders_are_lower_snake_case_and_well_formed(self) -> None:
        for entry in presets.list_presets():
            data = presets.get_preset(entry["id"])
            found = PLACEHOLDER_RE.findall(data["body"])
            self.assertEqual(data["placeholders"], sorted(set(found)), entry["id"])
            self.assertTrue(data["placeholders"], f"{entry['id']}: expected at least one placeholder")
            self.assertEqual(len(data["placeholders"]), len(set(data["placeholders"])), entry["id"])
            # No other {{...}} constructs in the template body (Lua table constructors use spaces).
            self.assertEqual(
                {match.group(0) for match in ANY_BRACE_RE.finditer(data["body"])},
                {f"{{{{{key}}}}}" for key in data["placeholders"]},
                entry["id"],
            )
            # Every placeholder is known to the sample map so tests never silently skip one.
            missing = [key for key in data["placeholders"] if key not in SAMPLE_VALUES]
            self.assertEqual(missing, [], f"{entry['id']}: add sample values for {missing}")

    def test_notes_and_see_have_no_placeholders(self) -> None:
        for entry in presets.list_presets():
            data = presets.get_preset(entry["id"])
            self.assertNotIn("{{", "\n".join(data["notes"]), entry["id"])
            self.assertNotIn("{{", "\n".join(data["see"]), entry["id"])

    def test_substitution_replaces_all_supplied_placeholders(self) -> None:
        for entry in presets.list_presets():
            data = presets.get_preset(entry["id"])
            sentinels = {key: f"@@{key}@@" for key in data["placeholders"]}
            rendered = presets.get_preset(entry["id"], sentinels)
            self.assertEqual(rendered["id"], entry["id"])
            self.assertNotIn("{{", rendered["body"], entry["id"])
            for key, sentinel in sentinels.items():
                self.assertIn(sentinel, rendered["body"], f"{entry['id']}: placeholder {key} not substituted")
            # Metadata lists are still present and unchanged.
            self.assertEqual(rendered["notes"], data["notes"])
            self.assertEqual(rendered["see"], data["see"])
            self.assertEqual(rendered["placeholders"], data["placeholders"])
            # The library template itself is never mutated.
            self.assertEqual(presets.get_preset(entry["id"])["body"], data["body"])

    def test_partial_substitution_leaves_unfilled_placeholders(self) -> None:
        rendered = presets.get_preset("content-item-lua", {"mod_id": "demo-mod"})
        self.assertNotIn("{{mod_id}}", rendered["body"])
        self.assertIn("demo-mod", rendered["body"])
        self.assertIn("{{item_id}}", rendered["body"])
        self.assertIn("{{name}}", rendered["body"])
        self.assertEqual(rendered["placeholders"], ["item_id", "mod_id", "name"])

        rendered = presets.get_preset("workflow-deps", {"mod_dir": "runtime_mods/demo-mod"})
        self.assertNotIn("{{mod_dir}}", rendered["body"])
        self.assertIn("{{mods_dir}}", rendered["body"])

    def test_no_values_and_empty_values_leave_or_fill(self) -> None:
        raw = presets.render_preset("hook-around")
        self.assertEqual(raw, presets.get_preset("hook-around")["body"])
        self.assertEqual(raw, presets.get_preset("hook-around", None)["body"])
        self.assertEqual(raw, presets.get_preset("hook-around", {})["body"])
        self.assertIn("{{mod_id}}", raw)

        filled = presets.get_preset("hook-around", {"mod_id": ""})
        self.assertNotIn("{{mod_id}}", filled["body"])
        self.assertIn("': game.hit result '", filled["body"])

    def test_unknown_value_keys_are_ignored(self) -> None:
        base = presets.get_preset("hook-around")["body"]
        rendered = presets.get_preset("hook-around", {"mod_id": "demo", "not_a_placeholder": "ignored", "title": "x"})
        self.assertNotIn("ignored", rendered["body"])
        self.assertNotIn("{{not_a_placeholder}}", rendered["body"])
        self.assertEqual(
            rendered["body"],
            base.replace("{{mod_id}}", "demo"),
        )

    def test_render_preset_matches_get_preset(self) -> None:
        for entry in presets.list_presets():
            values = sample_values_for(presets.get_preset(entry["id"]))
            self.assertEqual(
                presets.render_preset(entry["id"], values),
                presets.get_preset(entry["id"], values)["body"],
                entry["id"],
            )
            self.assertEqual(
                presets.render_preset(entry["id"]),
                presets.get_preset(entry["id"])["body"],
                entry["id"],
            )

    def test_invalid_values_raise_preset_error(self) -> None:
        bad_values = [
            [("mod_id", "x")],           # not a mapping
            "mod_id=x",                   # not a mapping
            {"mod_id": 123},              # value not a string
            {"mod_id": None},             # value not a string
            {1: "x"},                     # key not a string
            {"": "x"},                    # empty key
        ]
        for values in bad_values:
            with self.subTest(values=values):
                with self.assertRaises(presets.PresetError):
                    presets.get_preset("hook-around", values)  # type: ignore[arg-type]
                with self.assertRaises(presets.PresetError):
                    presets.render_preset("hook-around", values)  # type: ignore[arg-type]

    def test_values_are_not_mutated(self) -> None:
        values = {"mod_id": "demo-mod", "extra": "kept"}
        snapshot = dict(values)
        presets.get_preset("hook-around", values)
        self.assertEqual(values, snapshot)


# --------------------------------------------------------------------------- errors


class PresetErrorTests(unittest.TestCase):
    def test_unknown_preset(self) -> None:
        for call in (
            lambda: presets.get_preset("no-such-preset"),
            lambda: presets.render_preset("no-such-preset"),
            lambda: presets.get_preset("no-such-preset", {"mod_id": "demo"}),
        ):
            with self.assertRaises(presets.PresetError) as ctx:
                call()
            message = str(ctx.exception)
            self.assertIn("unknown preset", message)
            self.assertIn("no-such-preset", message)
            self.assertIn("rmtool preset list", message)

    def test_bad_preset_ids(self) -> None:
        for bad in (None, "", "   ", 123, ["hook-around"], b"hook-around"):
            with self.subTest(bad=bad):
                with self.assertRaises(presets.PresetError):
                    presets.get_preset(bad)  # type: ignore[arg-type]
                with self.assertRaises(presets.PresetError):
                    presets.render_preset(bad)  # type: ignore[arg-type]

    def test_preset_ids_are_trimmed(self) -> None:
        self.assertEqual(presets.get_preset(" hook-around ")["id"], "hook-around")
        self.assertEqual(presets.render_preset("\thook-around\n"), presets.render_preset("hook-around"))

    def test_unknown_template(self) -> None:
        with self.assertRaises(presets.PresetError) as ctx:
            presets.get_template("no-such-template")
        message = str(ctx.exception)
        self.assertIn("unknown template", message)
        self.assertIn("no-such-template", message)
        self.assertIn("rmtool preset templates", message)

    def test_bad_template_names(self) -> None:
        for bad in (None, "", "   ", 7, ("lua",), b"lua"):
            with self.subTest(bad=bad):
                with self.assertRaises(presets.PresetError):
                    presets.get_template(bad)  # type: ignore[arg-type]

    def test_template_names_are_trimmed(self) -> None:
        self.assertEqual(presets.get_template(" lua-f1 ")["name"], "lua-f1")

    def test_format_preset_errors(self) -> None:
        with self.assertRaises(presets.PresetError):
            presets.format_preset("no-such-preset")
        with self.assertRaises(presets.PresetError):
            presets.format_preset({})
        with self.assertRaises(presets.PresetError):
            presets.format_preset({"title": "no id and no body"})
        with self.assertRaises(presets.PresetError):
            presets.format_preset(123)  # type: ignore[arg-type]
        with self.assertRaises(presets.PresetError):
            presets.format_preset({"id": "no-such-preset"})
        with self.assertRaises(presets.PresetError):
            presets.format_preset("hook-around", [("mod_id", "x")])  # type: ignore[arg-type]


# --------------------------------------------------------------------------- curated content


class PresetContentTests(unittest.TestCase):
    """Targeted checks that the snippets use verified APIs, names and flags."""

    # -- hooks

    def test_hook_presets(self) -> None:
        around = body_of("hook-around")
        self.assertIn("rm.hook('game.hit', rm.AROUND, 0, function(call)", around)
        self.assertIn("rm.call_next(call)", around)
        self.assertIn("rm.call_result(call)", around)
        self.assertIn("rm.call_set_result(call, result + 1)", around)
        self.assertIn("if not h then error(e) end", around)

        before = body_of("hook-before")
        self.assertIn("rm.hook('game.hit.damage', rm.BEFORE, 0, function(call)", before)
        self.assertIn("rm.call_arg(call, 2)", before)
        self.assertIn("rm.call_set_arg(call, 2, scaled)", before)
        self.assertIn("if not h then error(e) end", before)

        after = body_of("hook-after")
        self.assertIn("rm.hook('game.hit.settle', rm.AFTER, 0, function(call)", after)
        self.assertIn("rm.hit_context(call)", after)
        self.assertIn("ctx.positive", after)
        self.assertIn("ctx.hp_loss", after)
        self.assertIn("ctx.pending_count", after)
        self.assertIn("if not h then error(e) end", after)

        notes = presets.get_preset("hook-after")["notes"]
        self.assertTrue(any("aggregate" in note for note in notes))
        self.assertTrue(any("rm.hit_context(call)" in note for note in notes))
        around_notes = presets.get_preset("hook-around")["notes"]
        self.assertTrue(any("rm.call_next(call)" in note for note in around_notes))
        self.assertTrue(any("RM_CONFLICT_SHORT_CIRCUIT" in note for note in around_notes))

    # -- events

    def test_event_presets(self) -> None:
        frame = body_of("event-host-frame")
        self.assertIn("rm.event('host.frame', 0, function(e)", frame)
        self.assertIn("e.dt", frame)
        self.assertIn("e.name", frame)
        self.assertIn("if not ev then error(err) end", frame)

        save = body_of("event-settings-save")
        self.assertIn("rm.event('host.settings_save', function(e)", save)
        self.assertIn("rm.config_get_bool('enabled')", save)
        self.assertIn("rm.config_get_choice('mode')", save)
        self.assertIn("rm.setting_bool{", save)
        self.assertIn("rm.setting_choice{", save)

        hit = body_of("event-game-hit")
        self.assertIn("rm.event('game.hit', function(e)", hit)
        self.assertIn("e.name ~= 'game.hit'", hit)
        self.assertIn("e.dt", hit)

        notes = presets.get_preset("event-host-frame")["notes"]
        self.assertTrue(any("kind" in note and "WASM" in note for note in notes))
        self.assertTrue(any("rm.event(name [, priority,] fn)" in note for note in notes))

    # -- F1 settings

    def test_setting_bool_preset(self) -> None:
        body = body_of("f1-setting-bool")
        self.assertIn("rm.setting_bool{", body)
        self.assertIn("id = 'enabled'", body)
        self.assertIn("page = 'mods'", body)
        self.assertIn("key = 'enabled'", body)
        self.assertIn("label_key = 'label.enabled'", body)
        self.assertIn("help_key = 'help.enabled'", body)
        self.assertIn("default = true", body)
        self.assertIn("rm.config_get_bool('enabled')", body)
        self.assertIn("if not slot then error(err) end", body)
        self.assertIn("locales/en.ini", body)
        self.assertIn("locales/zh.ini", body)
        self.assertIn("label.enabled =", body)
        self.assertIn("help.enabled =", body)
        notes = "\n".join(presets.get_preset("f1-setting-bool")["notes"])
        self.assertIn("config.ini", notes)
        self.assertIn("en, es, zh, ko, ja, fr, de, ru", notes)
        self.assertIn("rm.setting_locale", notes)

    def test_setting_choice_preset(self) -> None:
        body = body_of("f1-setting-choice")
        self.assertIn("rm.setting_choice{", body)
        self.assertIn("choices = { 'Low', 'High' }", body)
        self.assertIn("choice_keys = { 'choice.low', 'choice.high' }", body)
        self.assertIn("default = 'High'", body)
        self.assertIn("rm.config_get_choice('mode')", body)
        self.assertIn("rm.event('host.settings_save'", body)
        for key in ("label.mode", "help.mode", "choice.low", "choice.high"):
            self.assertIn(key + " =", body)
        notes = "\n".join(presets.get_preset("f1-setting-choice")["notes"])
        self.assertIn("1..8", notes)
        self.assertIn("rm.config_get_choice(key)", notes)

    def test_setting_action_preset_with_table_form(self) -> None:
        body = body_of("f1-setting-action")
        self.assertIn("rm.setting_action{", body)
        self.assertIn("id = 'run'", body)
        self.assertIn("fn = run_action", body)
        self.assertIn("local function run_action()", body)
        self.assertIn("rm.notify(", body)
        self.assertNotIn("rm.setting_action(", body)
        notes = "\n".join(presets.get_preset("f1-setting-action")["notes"])
        self.assertIn("table", notes)
        self.assertIn("positional", notes)
        self.assertIn("f1-page", notes)

    def test_setting_number_preset(self) -> None:
        body = body_of("f1-setting-number")
        self.assertIn("rm.setting_int{", body)
        self.assertIn("rm.setting_float{", body)
        self.assertIn("rm.setting_text{", body)
        self.assertIn("min = 0, max = 10, step = 0.5", body)
        self.assertIn("rm.config_get_int('count')", body)
        self.assertIn("rm.config_get_float('rate')", body)
        self.assertIn("rm.config_get_text('note')", body)
        notes = "\n".join(presets.get_preset("f1-setting-number")["notes"])
        self.assertIn("127 bytes", notes)

    # -- UI

    def test_ui_panel_preset(self) -> None:
        body = body_of("ui-panel")
        self.assertIn("rm.ui_panel('{{mod_id}} panel', function()", body)
        self.assertIn("rm.ui_checkbox('Enable feature', enabled)", body)
        self.assertIn("rm.ui_slider('Rate', rate, 0, 10, 0.5)", body)
        self.assertIn("rm.ui_select('Mode', 'Low|High|Custom', choice)", body)
        self.assertIn("rm.ui_button('Notify')", body)
        self.assertIn("rm.ui_table('Stats'", body)
        self.assertIn("rm.ui_tree('Details')", body)
        self.assertIn("rm.ui_tree_end()", body)
        self.assertIn("rm.ui_button('Close')", body)
        self.assertIn("rm.ui_remove(panel)", body)
        self.assertIn("rm.notify(", body)
        notes = "\n".join(presets.get_preset("ui-panel")["notes"])
        self.assertIn("rm.ui_table(label, headers, rows)", notes)
        self.assertIn("rm.ui_tree_end()", notes)
        self.assertIn("ImGui ini", notes)

    def test_ui_hud_preset(self) -> None:
        body = body_of("ui-hud")
        self.assertIn("rm.ui_panel('{{mod_id}} HUD', function()", body)
        self.assertIn("{ hud = true, x = 900, y = 36, w = 200, h = 60 }", body)
        self.assertIn("rm.ui_texture('assets/icon.png')", body)
        self.assertIn("rm.ui_image_at(tex, 0, 0, 40, 40)", body)
        self.assertIn("rm.ui_text_at(48, 2,", body)
        self.assertIn("rm.ui_progress(48, 40, 130, 8,", body)
        self.assertIn("rm.ui_rect(0, 0, 190, 56,", body)
        notes = "\n".join(presets.get_preset("ui-hud")["notes"])
        self.assertIn("hud = true", notes)
        self.assertIn("0xRRGGBBAA", notes)
        self.assertIn("rm.ui_texture_destroy", notes)

    def test_ui_page_preset(self) -> None:
        body = body_of("ui-page")
        self.assertIn("rm.ui_page('{{mod_id}} page', function()", body)
        self.assertIn("rm.ui_content_w()", body)
        self.assertIn("rm.ui_progress(16, 72, w - 32, 10,", body)
        self.assertIn("rm.setting_action{", body)
        self.assertIn("fn = open_page", body)
        self.assertIn("rm.ui_button('Close Page')", body)
        self.assertIn("rm.ui_remove(page)", body)
        self.assertNotIn("rm.setting_action(", body)
        notes = "\n".join(presets.get_preset("ui-page")["notes"])
        self.assertIn("table form", notes)
        self.assertIn("positional", notes)

    # -- content

    def test_content_lua_presets_load_upstream_helpers(self) -> None:
        for preset_id in (
            "content-item-lua",
            "content-armor-lua",
            "content-weapon-lua",
            "content-style-weapon",
            "content-recipe-forge",
        ):
            body = body_of(preset_id)
            self.assertIn("assert(load(rm.asset_read('lib/mhgu.lua')))()", body, preset_id)
            self.assertIn("mhgu.finalize()", body, preset_id)
            self.assertIn("lib/{mhgu,content,registry}.lua", body, preset_id)

    def test_content_item_preset(self) -> None:
        body = body_of("content-item-lua")
        self.assertIn("mhgu.item('{{mod_id}}:item', {", body)
        self.assertIn("native = {", body)
        self.assertIn("id = {{item_id}}", body)
        self.assertIn("rarity = 4", body)
        self.assertIn("icon_type = 20", body)
        self.assertIn("sell_price = 100", body)
        self.assertIn("max_carry = 10", body)
        notes = "\n".join(presets.get_preset("content-item-lua")["notes"])
        self.assertIn("2991..65534", notes)
        self.assertIn("register_content", notes)
        self.assertIn("rmtool content new", notes)

    def test_content_armor_preset(self) -> None:
        body = body_of("content-armor-lua")
        self.assertIn("mhgu.equipment('{{mod_id}}:helm', {", body)
        self.assertIn("id = {{armor_id}}", body)
        self.assertIn("part = 0", body)
        self.assertIn("model_id = 1", body)
        self.assertIn("male_wearable = true, female_wearable = true", body)
        self.assertIn("blade_wearable = true, gunner_wearable = true", body)
        self.assertIn("price = 180, shop = true", body)
        self.assertIn("levels = { { defense = 12 } }", body)
        notes = "\n".join(presets.get_preset("content-armor-lua")["notes"])
        self.assertIn("1287..65535", notes)
        self.assertIn("0..4", notes)
        self.assertIn("--type armor", notes)

    def test_content_weapon_preset(self) -> None:
        body = body_of("content-weapon-lua")
        self.assertIn("mhgu.weapon('{{mod_id}}:edge', {", body)
        self.assertIn("kind = 'gs'", body)
        self.assertIn("data_id = {{data_id}}", body)
        self.assertIn("native = true", body)
        self.assertIn("levels = {", body)
        self.assertIn("{ attack = 82, kire_type = 1 }", body)
        self.assertIn("{ attack = 92, kire_type = 1 }", body)
        self.assertIn("obtain = {", body)
        self.assertIn("shop = true", body)
        self.assertIn("forge = { materials = { { item = 100, qty = 1 } } }", body)
        # Native forge recipes take materials only (no price) in mhgu.lua's native_batch.
        self.assertNotIn("price = 200, materials", body)
        notes = "\n".join(presets.get_preset("content-weapon-lua")["notes"])
        self.assertIn("256..65535", notes)
        self.assertIn("materials only", notes)
        self.assertIn("icon_slot", notes)

    def test_content_style_weapon_preset(self) -> None:
        body = body_of("content-style-weapon")
        self.assertIn("mhgu.style('{{mod_id}}:valor_ls', {", body)
        self.assertIn("base = 'valor'", body)
        self.assertIn("kinds = { 'ls' }", body)
        self.assertIn("art_slots = 3", body)
        self.assertIn("gauge = {", body)
        self.assertIn("get = function() return gauge, 30, 3 end", body)
        self.assertIn("commands = {", body)
        self.assertIn("buttons = { 'Pad X' }", body)
        self.assertIn("on_equip", body)
        self.assertIn("on_unequip", body)
        self.assertIn("on_frame", body)
        self.assertIn("mhgu.weapon('{{mod_id}}:rune_ls', {", body)
        self.assertIn("class = 'ls', base_id = 0x67, data_id = {{data_id}}", body)
        self.assertIn("stats = { attack = 777, defense = 88, affinity = 25, slots = 2, kire_type = 135, kire_level = 10 }", body)
        self.assertIn("icon = 'icon'", body)
        self.assertIn("style = '{{mod_id}}:valor_ls'", body)
        self.assertIn("obtain = { box = { level = 3 }", body)
        self.assertIn("mhgu.setting('{{mod_id}}:show_gauge', { type = 'bool', page = 'mods'", body)
        self.assertIn("mhgu.equip('{{mod_id}}:rune_ls')", body)
        notes = "\n".join(presets.get_preset("content-style-weapon")["notes"])
        self.assertIn("regdemo", notes)
        self.assertIn("romfs/nativeNX/GUI/", notes)
        self.assertIn("0x7f31", notes)

    def test_content_recipe_preset(self) -> None:
        body = body_of("content-recipe-forge")
        self.assertIn("mhgu.item('{{mod_id}}:ore', {", body)
        self.assertIn("mhgu.weapon('{{mod_id}}:blade', {", body)
        self.assertIn("mhgu.recipe('{{mod_id}}:blade_forge', {", body)
        self.assertIn("kind = 'forge'", body)
        self.assertIn("target = '{{mod_id}}:blade'", body)
        self.assertIn("materials = { { item = '{{mod_id}}:ore', qty = 2 } }", body)
        self.assertIn("price = 1200", body)
        notes = "\n".join(presets.get_preset("content-recipe-forge")["notes"])
        self.assertIn("metadata only", notes)
        self.assertIn("0x7f63", notes)
        self.assertIn("content_list('recipe')", notes)

    # -- workflows

    def test_workflow_new_template_preset(self) -> None:
        body = body_of("workflow-new-template")
        self.assertIn("rmtool new --template {{template}} {{mod_id}} --dest {{mods_dir}}", body)
        self.assertIn("rmtool check {{mods_dir}}/{{mod_id}}", body)
        self.assertIn("rmtool explain --check {{mods_dir}}/{{mod_id}}", body)
        self.assertIn("./build.sh", body)
        self.assertIn("python build.py", body)
        notes = "\n".join(presets.get_preset("workflow-new-template")["notes"])
        self.assertIn("rmtool preset templates", notes)
        self.assertIn("rmod_new.py", notes)
        self.assertIn("wasm-rust", notes)
        self.assertIn("enabled.txt", notes)

    def test_workflow_content_new_preset(self) -> None:
        body = body_of("workflow-content-new")
        self.assertIn("rmtool content new {{mod_id}} --type item --id {{item_id}} --name \"{{name}}\"", body)
        self.assertIn("--type armor --id {{armor_id}} --name \"{{armor_name}}\"", body)
        self.assertIn("--type weapon --id {{data_id}} --name \"{{weapon_name}}\"", body)
        self.assertIn("--part 0 --defense 12 --price 180 --model-id 1", body)
        self.assertIn("--weapon-kind gs --attack 82 --kire-type 1 --model-id 1 --price 180", body)
        self.assertIn("rmtool check {{mods_dir}}/{{mod_id}}", body)
        notes = "\n".join(presets.get_preset("workflow-content-new")["notes"])
        for needle in (
            "2991..65534",
            "1287..65535",
            "256..65535",
            "rmtool content new --help",
            "--name-locale",
            "--description-locale",
            "--attack 82,92",
            "--kire-type 1,1",
            "--kire-level 1,2",
            "--slots 1,2",
            "--affinity 5,10",
            "--defense 12,20",
        ):
            self.assertIn(needle, notes)

    def test_workflow_locale_preset(self) -> None:
        body = body_of("workflow-locale")
        self.assertIn("rmtool locale report {{mod_dir}}", body)
        self.assertIn("rmtool locale report {{mod_dir}} --ref en --langs en,zh,ja,ko --json", body)
        self.assertIn("rmtool locale fill {{mod_dir}} --from en --to zh,ja,ko", body)
        self.assertIn("rmtool locale fill {{mod_dir}} --from en --to zh,ja,ko --write --create", body)
        self.assertIn("--write", body)
        self.assertIn("--create", body)
        self.assertIn("--json", body)
        notes = "\n".join(presets.get_preset("workflow-locale")["notes"])
        for lang in ("en, es, zh, ko, ja, fr, de, ru", "label_key", "help_key", "choice_keys", "TODO translate"):
            self.assertIn(lang, notes)
        self.assertIn("dry-run", notes)

    def test_workflow_pack_sign_preset(self) -> None:
        body = body_of("workflow-pack-sign")
        self.assertIn("rmtool pack keygen --out {{key_dir}}", body)
        self.assertIn(
            "rmtool pack pack {{mod_dir}} -o {{archive}} --ed25519-key {{key_dir}}/ed25519.key",
            body,
        )
        self.assertIn(
            "rmtool pack verify {{archive}} --ed25519-pub {{key_dir}}/ed25519.pub",
            body,
        )
        notes = "\n".join(presets.get_preset("workflow-pack-sign")["notes"])
        for needle in (
            "ed25519.key",
            "ed25519.pub",
            "cryptography",
            "--key",
            "--ed25519-key",
            "--ed25519-pub",
            "rmod.pack.json",
            "rmod.pack.sig",
            "pack index",
            "pack install",
            "--force",
            "archive is not signed",
        ):
            self.assertIn(needle, notes)
        self.assertIn("rmtool pack keygen --out {{key_dir}}", body)

    def test_workflow_explain_preset(self) -> None:
        body = body_of("workflow-explain")
        self.assertIn("rmtool explain --check {{mod_dir}}", body)
        self.assertIn("rmtool explain --check {{mod_dir}} --json", body)
        self.assertIn("rmtool explain \"unknown event 'game.foo'\"", body)
        self.assertIn("rmtool explain --list", body)
        notes = "\n".join(presets.get_preset("workflow-explain")["notes"])
        for topic in (
            "bad-game", "bad-api", "bad-version", "bad-id", "bad-kind", "bad-section", "bad-provides",
            "bad-manifest", "bad-entry", "locale", "deps", "deps-alias", "deps-advisory", "not-found",
        ):
            self.assertIn(topic, notes)

    def test_workflow_deps_preset(self) -> None:
        body = body_of("workflow-deps")
        self.assertIn("rmtool deps {{mod_dir}}", body)
        self.assertIn("rmtool deps {{mods_dir}}", body)
        self.assertIn("rmtool deps {{mods_dir}} --json", body)
        self.assertIn("rmtool deps {{mod_dir}} --siblings {{mods_dir}} --json", body)
        notes = "\n".join(presets.get_preset("workflow-deps")["notes"])
        for needle in (
            "[dependencies]",
            "[optional_dependencies]",
            "[conflicts]",
            "[recommends]",
            "[suggests]",
            "[soft_conflicts]",
            "[load_order]",
            "provides",
            "aliases",
            "advisories",
            "soft-conflict",
            "alias-resolved",
            "load-plan",
            "--siblings",
            "Exit codes: 0",
            "1 = errors",
            "2 = fatal",
            "edges",
            "cycles",
            "rmod_list.py --check",
        ):
            self.assertIn(needle, notes)
        self.assertIn("rmtool load-plan {{mods_dir}}", body)

    def test_manifest_tiers_provides_preset(self) -> None:
        preset = presets.get_preset("manifest-tiers-provides")
        self.assertEqual(preset["category"], "workflow")
        self.assertEqual(preset["placeholders"], ["mod_id"])
        body = preset["body"]
        for needle in (
            "[mod]",
            "id = {{mod_id}}",
            "provides = shared-ui, combat-core",
            "[dependencies]",
            "[optional_dependencies]",
            "[conflicts]",
            "[recommends]",
            "[suggests]",
            "[soft_conflicts]",
            "[load_order]",
            "base-lib = >=1.0.0, <2.0.0",
        ):
            self.assertIn(needle, body)
        rendered = body_of("manifest-tiers-provides", {"mod_id": "demo-mod"})
        self.assertIn("id = demo-mod", rendered)
        self.assertNotIn("{{mod_id}}", rendered)
        notes = "\n".join(preset["notes"])
        for needle in ("hard required", "advisory only", "Exact mod id wins", "16", "advisories", "rmtool deps", "rmtool load-plan", "rmtool release"):
            self.assertIn(needle, notes)

    def test_workflow_run_in_game_preset(self) -> None:
        body = body_of("workflow-run-in-game")
        self.assertIn("runtime_mods/<mod-id>/", body)
        self.assertIn("enabled.txt", body)
        self.assertIn("# off: {{mod_id}}", body)
        self.assertIn("log.txt", body)
        self.assertIn("[rm] loaded {{mod_id}}", body)
        self.assertIn("[rm:{{mod_id}}]", body)
        self.assertIn("[rm] register_content {{mod_id}}: registered (rc=0)", body)
        self.assertIn("exit code 25", body)
        self.assertIn("F1 -> Mods -> Runtime Mods", body)
        notes = "\n".join(presets.get_preset("workflow-run-in-game")["notes"])
        self.assertIn("Workbench Run", notes)
        self.assertIn("trusted code", notes)

    # -- diagnostics

    def test_diagnostics_check_preset(self) -> None:
        body = body_of("diagnostics-check")
        for needle in (
            "rmtool doctor",
            "rmtool info",
            "rmtool check {{mod_dir}}",
            "rmtool check --json {{mod_dir}}",
            "rmtool explain --check {{mod_dir}}",
            "rmtool inspect {{mod_dir}} --json",
            "rmtool audit {{mod_dir}} --json",
            "rmtool deps {{mod_dir}} --json",
        ):
            self.assertIn(needle, body)
        notes = "\n".join(presets.get_preset("diagnostics-check")["notes"])
        for topic in ("bad-manifest", "bad-entry", "bad-game", "bad-api", "bad-wasm", "bad-native", "audit-risk"):
            self.assertIn(topic, notes)

    def test_diagnostics_runtime_preset(self) -> None:
        body = body_of("diagnostics-runtime")
        for needle in (
            "log.txt",
            "[rm] loaded {{mod_id}}",
            "[rm:{{mod_id}}]",
            "register_content {{mod_id}}: registered (rc=0)",
            "500-char cap per message",
            "exit code 25",
            "F1 -> Mods -> Runtime Mods",
            "* Restart required",
            "short-circuit",
            "rmtool explain --check {{mod_dir}}",
        ):
            self.assertIn(needle, body)
        notes = "\n".join(presets.get_preset("diagnostics-runtime")["notes"])
        self.assertIn("3 callback errors", notes)
        self.assertIn("MHGU_INTERP_STATS=1", notes)
        self.assertIn("RM_CONFLICT_SHORT_CIRCUIT", notes)

    # -- cross-cutting accuracy checks

    def test_rm_api_names_are_verified_allowlist(self) -> None:
        used: dict[str, set[str]] = {}
        for entry in presets.list_presets():
            body = presets.get_preset(entry["id"])["body"]
            for token in RM_TOKEN_RE.findall(body):
                used.setdefault(token, set()).add(entry["id"])
        unknown = {token: sorted(ids) for token, ids in used.items() if token not in ALLOWED_RM_NAMES}
        self.assertEqual(unknown, {}, f"unverified rm.* API names: {unknown}")
        # The allowlist itself is intentionally small: every name here is covered
        # by rmod_check.py KNOWN_API or runtime_mod_lua.c constants.  Keep an eye
        # on unused entries so the allowlist does not drift.
        unused = ALLOWED_RM_NAMES - set(used)
        self.assertEqual(unused, set(), f"stale entries in ALLOWED_RM_NAMES: {sorted(unused)}")

    def test_mhgu_api_names_are_verified_allowlist(self) -> None:
        calls: dict[str, set[str]] = {}
        props: dict[str, set[str]] = {}
        for entry in presets.list_presets():
            body = presets.get_preset(entry["id"])["body"]
            for token in MHGU_CALL_RE.findall(body):
                calls.setdefault(token, set()).add(entry["id"])
            for token in MHGU_PROP_RE.findall(body):
                props.setdefault(token, set()).add(entry["id"])
        unknown_calls = {name: sorted(ids) for name, ids in calls.items() if name not in ALLOWED_MHGU_CALLS}
        unknown_props = {name: sorted(ids) for name, ids in props.items() if name not in ALLOWED_MHGU_PROPS}
        self.assertEqual(unknown_calls, {}, f"unverified mhgu.* calls: {unknown_calls}")
        self.assertEqual(unknown_props, {}, f"unverified mhgu.* properties: {unknown_props}")
        self.assertEqual(ALLOWED_MHGU_CALLS - set(calls), set())
        self.assertEqual(ALLOWED_MHGU_PROPS - set(props), set())

    def test_hook_and_event_names_are_verified(self) -> None:
        hooks: dict[str, set[str]] = {}
        events: dict[str, set[str]] = {}
        for entry in presets.list_presets():
            body = presets.get_preset(entry["id"])["body"]
            for name in HOOK_NAME_RE.findall(body):
                hooks.setdefault(name, set()).add(entry["id"])
            for name in EVENT_NAME_RE.findall(body):
                events.setdefault(name, set()).add(entry["id"])
        self.assertLessEqual(set(hooks), ALLOWED_HOOK_POINTS, f"unverified hook points: {sorted(set(hooks) - ALLOWED_HOOK_POINTS)}")
        self.assertLessEqual(set(events), ALLOWED_EVENTS, f"unverified events: {sorted(set(events) - ALLOWED_EVENTS)}")
        # The named points/doc examples the presets rely on actually appear.
        self.assertEqual(hooks["game.hit"], {"hook-around"})
        self.assertEqual(hooks["game.hit.damage"], {"hook-before"})
        self.assertEqual(hooks["game.hit.settle"], {"hook-after"})
        self.assertEqual(hooks["game.update"], {"content-style-weapon"})
        self.assertEqual(events["host.frame"], {"event-host-frame"})
        self.assertEqual(events["host.settings_save"], {"event-settings-save", "f1-setting-choice", "f1-setting-number"})
        self.assertEqual(events["game.hit"], {"event-game-hit"})

    def test_setting_descriptors_use_table_form(self) -> None:
        used_table_forms: set[str] = set()
        for entry in presets.list_presets():
            body = presets.get_preset(entry["id"])["body"]
            # The Lua binding's l_setting requires a table descriptor; positional calls
            # (seen in some upstream examples) do not register a row.
            self.assertIsNone(
                SETTING_POSITIONAL_RE.search(body),
                f"{entry['id']}: positional rm.setting_* call must not appear in executable body",
            )
            for name, opener in SETTING_CALL_RE.findall(body):
                self.assertEqual(opener, "{", f"{entry['id']}: {name} must use table form")
                used_table_forms.add(name)
        self.assertEqual(
            used_table_forms,
            {"setting_bool", "setting_choice", "setting_action", "setting_int", "setting_float", "setting_text"},
        )

    def test_localization_keys_match_locale_files(self) -> None:
        bool_body = body_of("f1-setting-bool")
        self.assertIn("label_key = 'label.enabled'", bool_body)
        self.assertIn("help_key = 'help.enabled'", bool_body)
        self.assertIn("label.enabled = Enable {{mod_id}}", bool_body)
        self.assertIn("help.enabled = Turn {{mod_id}} features on or off.", bool_body)

        choice_body = body_of("f1-setting-choice")
        self.assertIn("label_key = 'label.mode'", choice_body)
        self.assertIn("help_key = 'help.mode'", choice_body)
        self.assertIn("choice_keys = { 'choice.low', 'choice.high' }", choice_body)
        self.assertIn("label.mode = Mode", choice_body)
        self.assertIn("choice.low = Low", choice_body)
        self.assertIn("choice.high = High", choice_body)

        # Keys referenced by the setting rows are exactly the keys documented in
        # the commented locale stanzas (so copying them yields a clean rmod_check).
        for body in (bool_body, choice_body):
            keys = set(re.findall(r"\b(?:label|help|choice)\.(?:[a-z]+)\b", body))
            self.assertTrue(keys, "expected locale keys")
            for key in keys:
                self.assertIn(key + " =", body, key)

    def test_rmtool_subcommands_are_known(self) -> None:
        used: dict[str, set[str]] = {}
        for entry in presets.list_presets():
            body = presets.get_preset(entry["id"])["body"]
            for command in RMTOOL_CMD_RE.findall(body):
                used.setdefault(command, set()).add(entry["id"])
        unknown = {command: sorted(ids) for command, ids in used.items() if command not in KNOWN_RMTOOL_COMMANDS}
        self.assertEqual(unknown, {}, f"unknown rmtool subcommands in preset bodies: {unknown}")
        for command in ("new", "check", "explain", "content", "locale", "pack", "deps", "inspect", "audit", "doctor", "info", "preset"):
            self.assertIn(command, used, f"expected workflow/diagnostic presets to use rmtool {command}")
        notes = "\n".join(
            note for entry in presets.list_presets() for note in presets.get_preset(entry["id"])["notes"]
        )
        for needle in ("rmtool pack", "rmtool deps", "rmtool preset", "rmtool explain", "rmtool list --check"):
            self.assertIn(needle, notes, f"expected notes to mention {needle!r}")

    def test_no_tmp_or_absolute_tmp_paths_in_presets(self) -> None:
        for entry in presets.list_presets():
            data = presets.get_preset(entry["id"])
            text = "\n".join([data["body"], *data["notes"], *data["see"]])
            self.assertNotIn("/tmp", text, f"{entry['id']}: presets must not direct users to /tmp")
            self.assertNotIn("C:\\tmp", text, entry["id"])


# --------------------------------------------------------------------------- template gallery


class TemplateGalleryTests(unittest.TestCase):
    def test_gallery_covers_templates_exactly(self) -> None:
        gallery = presets.list_templates()
        names = [entry["name"] for entry in gallery]
        self.assertEqual(names, list(templates.TEMPLATES))
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(set(names), set(templates.TEMPLATES))
        self.assertEqual(len(gallery), 17)
        for name in templates.TEMPLATES:
            self.assertEqual(presets.get_template(name), gallery[names.index(name)])

    def test_entry_shape_and_types(self) -> None:
        expected_keys = {"name", "kind", "language", "description", "command"}
        for entry in presets.list_templates():
            self.assertEqual(set(entry), expected_keys, entry["name"])
            for field in expected_keys:
                self.assertIsInstance(entry[field], str, f"{entry['name']}: {field}")
                self.assertTrue(entry[field].strip(), f"{entry['name']}: empty {field}")
            self.assertGreaterEqual(len(entry["description"]), 40, f"{entry['name']}: description too short")
            self.assertIn("--template " + entry["name"], entry["command"])

    def test_commands_use_rmtool_new_template(self) -> None:
        for name in templates.TEMPLATES:
            entry = presets.get_template(name)
            command = entry["command"]
            self.assertTrue(command.startswith("rmtool new --template "), command)
            self.assertIn(f"--template {name}", command)
            self.assertIn("<mod-id>", command)
            self.assertIn("--dest runtime_mods", command)
            self.assertEqual(command, f"rmtool new --template {name} <mod-id> --dest runtime_mods")

    def test_kind_and_language_mapping(self) -> None:
        expected = {
            "lua": ("lua", "lua"),
            "lua-hello": ("lua", "lua"),
            "native": ("native", "c"),
            "native-c": ("native", "c"),
            "wasm": ("wasm", "c"),
            "wasm-c": ("wasm", "c"),
            "lua-f1": ("lua", "lua"),
            "lua-f1-page": ("lua", "lua"),
            "lua-ui": ("lua", "lua"),
            "lua-events": ("lua", "lua"),
            "lua-hit-logger": ("lua", "lua"),
            "lua-content": ("lua", "lua"),
            "lua-weapon": ("lua", "lua"),
            "wasm-rust": ("wasm", "rust"),
            "lua-provider": ("lua", "lua"),
            "lua-consumer": ("lua", "lua"),
            "lua-controller": ("lua", "lua"),
        }
        self.assertEqual(set(expected), set(templates.TEMPLATES))
        for name, (kind, language) in expected.items():
            entry = presets.get_template(name)
            self.assertEqual((entry["kind"], entry["language"]), (kind, language), name)

    def test_alias_templates_are_described_as_aliases(self) -> None:
        self.assertIn("Alias of the 'lua' template", presets.get_template("lua-hello")["description"])
        self.assertIn("Alias of the 'native' template", presets.get_template("native-c")["description"])
        self.assertIn("Alias of the 'wasm' template", presets.get_template("wasm-c")["description"])

    def test_descriptions_are_accurate_keywords(self) -> None:
        keywords = {
            "lua": ["rmod_new.py", "--kind lua", "main.lua", "rmod_check", "rm.ui_panel"],
            "lua-hello": ["Alias of the 'lua' template", "rmod_new.py", "--kind lua"],
            "native": ["rmod_new.py", "--kind native", "native.c", "build.sh", "rmod_init", "runtime/mod_native.h"],
            "native-c": ["Alias of the 'native' template", "native.c", "build.sh"],
            "wasm": ["rmod_new.py", "--kind wasm", "main.c", "build.sh", "wasm32", "rmod_wasm.h"],
            "wasm-c": ["Alias of the 'wasm' template", "main.c", "build.sh"],
            "lua-f1": ["hello-f1", "setting_bool", "setting_choice", "choice_keys", "locales/en.ini", "host.settings_save"],
            "lua-f1-page": ["f1-page", "rm.ui_page", "rm.setting_action", "table", "ui-page"],
            "lua-ui": ["ui-panel", "rm.ui_panel", "rm.ui_button", "rm.notify"],
            "lua-events": ["game-events", "game.hit", "host.frame", "game.update"],
            "lua-hit-logger": ["hit-logger", "game.hit", "BEFORE", "AROUND", "AFTER"],
            "lua-content": ["regdemo", "mhgu", "0x7f31", "romfs/nativeNX/GUI/regdemo/icon.tex", "namespace"],
            "lua-weapon": ["mod-weapon", "0x7f01", "lib/content.lua", "game.equip.lookup", "assets/blade.png"],
            "wasm-rust": ["wasm-rust", "no_std", "Cargo.toml", "build.py", "wasm32-unknown-unknown", "rmod_check"],
            "lua-provider": [
                "Local provider starter",
                "provides = rm-example-lib",
                "rm.shared_set",
                "lua-consumer",
                "locales/en.ini",
                "rmod_check",
                "0/0",
            ],
            "lua-consumer": [
                "Local consumer starter",
                "[dependencies] rm-example-lib = >=1.0.0",
                "lua-provider",
                "rm.shared_get",
                "host.frame",
                "0 errors / 1 expected warning",
                "0/0",
                "deps/load-plan",
            ],
            "lua-controller": [
                "Local independent controller starter",
                "rm.register_controller_v1(update, hud, monster_hook)",
                "no-op update/HUD",
                "monster_overrides",
                "native monster",
                "rm_native_register_controller_v1",
                "rmod_check",
                "0/0",
            ],
        }
        self.assertEqual(set(keywords), set(templates.TEMPLATES))
        for name, needles in keywords.items():
            description = presets.get_template(name)["description"]
            for needle in needles:
                self.assertIn(needle, description, f"{name}: description should mention {needle!r}")

    def test_get_template_equals_list_entry(self) -> None:
        for entry in presets.list_templates():
            self.assertEqual(presets.get_template(entry["name"]), entry)
            self.assertEqual(presets.get_template(" " + entry["name"] + " "), entry)

    def test_gallery_is_json_serializable_and_ordered(self) -> None:
        gallery = presets.list_templates()
        self.assertEqual(json.loads(json.dumps(gallery, ensure_ascii=False)), gallery)
        self.assertEqual(gallery, presets.list_templates())

    def test_unknown_template_raises(self) -> None:
        for name in ("nope", "lua-monster", "lua-f1x", "LUA", "wasm-rust-2", "native-hello", "lua_"):
            with self.subTest(name=name):
                with self.assertRaises(presets.PresetError):
                    presets.get_template(name)


# --------------------------------------------------------------------------- formatters


class FormatterTests(unittest.TestCase):
    def test_format_preset_list(self) -> None:
        text = presets.format_preset_list()
        catalog = presets.list_presets()
        self.assertIn(f"rmtool presets ({len(catalog)})", text)
        self.assertIn("rmtool preset show ID", text)
        for category in presets.CATEGORIES:
            self.assertIn(f"{category}:", text)
        for entry in catalog:
            self.assertIn(entry["id"], text)
            self.assertIn(entry["title"], text)
            self.assertIn(entry["summary"], text)
            self.assertIn(entry["tags"][0], text)
        # Grouping: category headers appear in CATEGORIES order.
        positions = [text.index(f"{category}:") for category in presets.CATEGORIES]
        self.assertEqual(positions, sorted(positions))
        self.assertEqual(text, presets.format_preset_list())

    def test_format_preset_id_and_values(self) -> None:
        raw = presets.format_preset("hook-around")
        self.assertIn("[hooks] hook-around - ", raw)
        self.assertIn(presets.get_preset("hook-around")["title"], raw)
        self.assertIn(presets.get_preset("hook-around")["summary"], raw)
        self.assertIn(presets.render_preset("hook-around"), raw)
        self.assertIn("Notes:", raw)
        self.assertIn("- " + presets.get_preset("hook-around")["notes"][0], raw)
        self.assertIn("See:", raw)
        self.assertIn("- " + presets.get_preset("hook-around")["see"][0], raw)
        self.assertIn("Placeholders: mod_id", raw)
        self.assertIn("Fill: rmtool preset show hook-around --var mod_id=<value>", raw)

        filled = presets.format_preset("hook-around", {"mod_id": "demo-mod"})
        self.assertIn("demo-mod", filled)
        self.assertNotIn("{{mod_id}}", filled)
        self.assertNotIn("Placeholders:", filled)
        self.assertNotIn("Fill:", filled)
        self.assertIn(presets.render_preset("hook-around", {"mod_id": "demo-mod"}), filled)

    def test_format_preset_partial_placeholders(self) -> None:
        text = presets.format_preset("content-item-lua", {"mod_id": "demo-mod"})
        self.assertIn("demo-mod", text)
        self.assertNotIn("{{mod_id}}", text)
        self.assertIn("Placeholders: item_id, name", text)
        self.assertIn(
            "Fill: rmtool preset show content-item-lua --var item_id=<value> --var name=<value>",
            text,
        )

    def test_format_preset_dict_forms(self) -> None:
        data = presets.get_preset("hook-around")
        self.assertEqual(presets.format_preset(data), presets.format_preset("hook-around"))
        # Re-rendering a dict with values fills remaining placeholders in the body.
        self.assertEqual(
            presets.format_preset(data, {"mod_id": "demo-mod"}),
            presets.format_preset("hook-around", {"mod_id": "demo-mod"}),
        )
        # A list_presets() entry (id + metadata, no body) resolves through the id.
        entry = presets.list_presets()[0]
        self.assertEqual(presets.format_preset(entry), presets.format_preset("hook-around"))
        self.assertEqual(presets.format_preset({"id": "hook-around"}), presets.format_preset("hook-around"))
        # Optional tags from a list entry are shown when present.
        tagged = dict(data, tags=["hook", "around"])
        self.assertIn("tags: hook, around", presets.format_preset(tagged))

    def test_format_preset_preserves_notes_and_see_verbatim(self) -> None:
        data = presets.get_preset("workflow-locale")
        text = presets.format_preset(data, {"mod_dir": "runtime_mods/demo-mod"})
        for note in data["notes"]:
            self.assertIn("- " + note, text)
        for ref in data["see"]:
            self.assertIn("- " + ref, text)
        self.assertIn("runtime_mods/demo-mod", text)
        self.assertNotIn("{{mod_dir}}", text)

    def test_format_preset_list_accepts_explicit_list(self) -> None:
        one = [entry for entry in presets.list_presets() if entry["id"] == "hook-around"]
        text = presets.format_preset_list(one)
        self.assertIn("rmtool presets (1)", text)
        self.assertIn("hook-around", text)
        self.assertIn("hooks:", text)
        self.assertNotIn("workflow-locale", text)
        self.assertNotIn("content:", text)
        self.assertEqual(presets.format_preset_list(presets.list_presets()), presets.format_preset_list())

    def test_format_templates(self) -> None:
        text = presets.format_templates()
        gallery = presets.list_templates()
        self.assertIn(f"rmtool templates ({len(gallery)})", text)
        self.assertIn("rmtool new --template NAME <mod-id> --dest runtime_mods", text)
        for entry in gallery:
            self.assertIn(entry["name"], text)
            self.assertIn(f"kind={entry['kind']}, language={entry['language']}", text)
            self.assertIn(entry["description"], text)
            self.assertIn("command: " + entry["command"], text)
        self.assertEqual(text, presets.format_templates())

    def test_format_templates_accepts_explicit_list(self) -> None:
        one = [entry for entry in presets.list_templates() if entry["name"] == "wasm-rust"]
        text = presets.format_templates(one)
        self.assertIn("rmtool templates (1)", text)
        self.assertIn("wasm-rust", text)
        self.assertIn("kind=wasm, language=rust", text)
        self.assertNotIn("lua-f1", text)
        self.assertEqual(presets.format_templates(presets.list_templates()), presets.format_templates())

    def test_formatters_do_not_mutate_inputs(self) -> None:
        data = presets.get_preset("hook-around")
        snapshot = json.loads(json.dumps(data))
        presets.format_preset(data, {"mod_id": "demo-mod"})
        self.assertEqual(data, snapshot)

        entry = dict(presets.list_presets()[0])
        snapshot_entry = dict(entry)
        presets.format_preset_list([entry])
        self.assertEqual(entry, snapshot_entry)

        template = dict(presets.list_templates()[0])
        snapshot_template = dict(template)
        presets.format_templates([template])
        self.assertEqual(template, snapshot_template)


if __name__ == "__main__":
    unittest.main()
