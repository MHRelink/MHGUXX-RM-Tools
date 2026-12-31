"""Curated RM API presets/snippets and template gallery metadata (M3).

Read-only authoring helpers used by ``rmtool preset ...`` (CLI wiring lives in
``cli.py``) and by the Workbench:

* :func:`list_presets` / :func:`get_preset` / :func:`render_preset` expose
  short, verified snippets for hooks, events, F1 settings, custom UI, content
  declarations, CLI workflows and diagnostics.
* :func:`list_templates` / :func:`get_template` expose the template gallery
  for every starter in :data:`rmtool.templates.TEMPLATES`, with the exact
  ``rmtool new --template NAME`` command.

Everything here is pure data + string substitution: no game data, no network,
no file writes.  Placeholders use ``{{key}}`` syntax and are substituted from
the ``values`` mapping passed to :func:`get_preset` / :func:`render_preset`;
unsupplied placeholders are left as-is (list them from ``placeholders``).

API names, hook/event names, F1 setting fields and CLI flags were verified
against the MHGUXX-Relink checkout (``docs/RUNTIME-MODS-API.md``,
``docs/RUNTIME-MODS-GUIDE.md``, ``sdk/runtime-mod/examples/*``,
``sdk/runtime-mod/lib/mhgu.lua``, ``runtime/runtime_mod_lua.c``,
``sdk/runtime-mod/rmod_check.py``) and this repo's ``rmtool`` CLI.
"""

from __future__ import annotations

import re
import textwrap
from collections.abc import Mapping
from typing import Any

from . import templates as templates_mod

#: Supported preset categories, in display order.  ``ui`` is stored lowercase
#: (the docs write "UI"); CLI/JSON consumers can treat this tuple as the enum.
CATEGORIES = ("hooks", "events", "settings", "ui", "content", "workflow", "diagnostics")

#: Backwards/forwards-friendly alias for :data:`CATEGORIES`.
PRESET_CATEGORIES = CATEGORIES

__all__ = [
    "CATEGORIES",
    "PRESET_CATEGORIES",
    "PresetError",
    "list_presets",
    "get_preset",
    "render_preset",
    "list_templates",
    "get_template",
    "format_preset_list",
    "format_preset",
    "format_templates",
]

_PLACEHOLDER_RE = re.compile(r"\{\{([a-z][a-z0-9_]*)\}\}")


class PresetError(RuntimeError):
    """Unknown preset/template, bad id or invalid placeholder values."""


def _d(text: str) -> str:
    """Dedent a triple-quoted snippet and trim surrounding blank lines."""
    return textwrap.dedent(text).strip("\n")


# --------------------------------------------------------------------------- presets
# Bodies are hand-curated from the upstream examples/docs listed above.  Keep
# Lua snippets valid after replacing placeholders with realistic values; shell
# snippets only use verified rmtool commands/flags.

_PRESET_DEFS: tuple[dict[str, Any], ...] = (
    # ------------------------------------------------------------------ hooks
    {
        "id": "hook-around",
        "title": "Wrap a named hook point with AROUND (call_next + result RMW)",
        "category": "hooks",
        "summary": "Hook game.hit with rm.AROUND: call the rest of the chain once, then read/raise the result.",
        "tags": ["hook", "around", "game.hit", "call_next", "call_set_result", "rm.hook"],
        "body": _d(
            r"""
            -- {{mod_id}}: wrap game.hit with rm.AROUND and read-modify-write its result.
            -- AROUND receives an integer `call` id; call rm.call_next(call) exactly once to run
            -- the rest of the chain + the original function, then read/change the result.
            local h, e = rm.hook('game.hit', rm.AROUND, 0, function(call)
                rm.call_next(call)                    -- run later AROUND hooks + original (first call only)
                local result = rm.call_result(call)   -- cached result after call_next
                rm.call_set_result(call, result + 1)  -- read-modify-write: merges with other mods' +N
                rm.log('info', '{{mod_id}}: game.hit result ' .. tostring(result) .. ' -> ' .. tostring(result + 1))
            end)
            if not h then error(e) end
            -- Uninstall: rm.hook_remove(h)
            """.rstrip()
        ),
        "notes": [
            "AROUND hooks must call rm.call_next(call) exactly once before returning; skipping it short-circuits the chain and is recorded as an RM_CONFLICT_SHORT_CIRCUIT conflict.",
            "Call rm.call_set_arg(call, i, v) BEFORE rm.call_next(call) to change the original function's arguments; change the result AFTER call_next via rm.call_set_result(call, v).",
            "AROUND hooks nest: higher priority runs outermost first, same priority runs in registration order. Repeated call_next calls return the cached result instead of re-running the chain.",
            "Argument/result writes are read-modify-write merged across mods (e.g. two +1 hooks -> +2); absolute overwrites by different mods are last-wins and logged as RM_CONFLICT_HOOK_WRITE.",
            "game.hit only fires on real combat contacts (not in menus/town); rm.log output goes to <game>/log.txt as [rm:<mod-id>] lines and is capped at 500 characters per message.",
            "rm.hook(point_or_addr, phase, priority, fn [, flags]) also accepts an arbitrary recompiled function entry address (rm.game_base() + offset) for non-named points; phase constants are rm.BEFORE, rm.AROUND, rm.AFTER, rm.REPLACE.",
        ],
        "see": [
            "MHGUXX-Relink docs/RUNTIME-MODS-GUIDE.md section 3 (hooks, phases, merge rules)",
            "MHGUXX-Relink docs/RUNTIME-MODS-API.md section 1.2 (Lua API quick reference)",
            "MHGUXX-Relink sdk/runtime-mod/examples/hit-logger/main.lua",
            "rmtool preset show hook-before / hook-after",
        ],
    },
    {
        "id": "hook-before",
        "title": "Change an argument before the original with BEFORE (half damage)",
        "category": "hooks",
        "summary": "Hook game.hit.damage BEFORE to scale arg 2 (damage) before the game accumulates it.",
        "tags": ["hook", "before", "game.hit.damage", "call_set_arg", "damage", "rm.hook"],
        "body": _d(
            r"""
            -- {{mod_id}}: halve each hit's damage before the game accumulates it.
            -- game.hit.damage (0x29d6f8) args: r0=enemy, r1=part, r2=damage, r3=kind.
            -- HP is NOT applied here: the real HP change happens later at game.hit.settle /
            -- game.monster.apply (0x297ddc); this point only accumulates pending hits.
            local SCALE = 0.5
            local h, e = rm.hook('game.hit.damage', rm.BEFORE, 0, function(call)
                local damage = rm.call_arg(call, 2)
                local scaled = math.floor(damage * SCALE)
                rm.call_set_arg(call, 2, scaled)   -- write arg 2 before the original runs
                rm.log('info', string.format('{{mod_id}}: hit.damage %d -> %d', damage, scaled))
            end)
            if not h then error(e) end
            """.rstrip()
        ),
        "notes": [
            "BEFORE runs before the original function: higher priority first, then registration order. Argument changes made here are visible to the original and to later hooks.",
            "game.hit.damage args are documented as enemy, part, damage, kind; write the damage slot with rm.call_set_arg(call, 2, value). The same point powers style.on_damage(ctx, call) in lib/mhgu.lua.",
            "Use rm.call_arg(call, i) to read r0..r3 (i=4..7 read stack arguments); values are 32-bit integers.",
            "To observe confirmed HP before/after/loss instead of rewriting damage, hook game.hit.settle AFTER and read rm.hit_context(call) (see hook-after).",
            "RMW writes such as +N merge automatically; plain absolute overwrites can conflict with other mods (RM_CONFLICT_HOOK_WRITE in F1 -> Mods -> Runtime Mods).",
        ],
        "see": [
            "MHGUXX-Relink docs/RUNTIME-MODS-GUIDE.md section 7.9b (hit settlement events, game.hit.damage args)",
            "MHGUXX-Relink sdk/runtime-mod/examples/hit-settle-log/main.lua",
            "rmtool preset show hook-around / hook-after",
        ],
    },
    {
        "id": "hook-after",
        "title": "Read confirmed HP settlement after the fact with AFTER + rm.hit_context",
        "category": "hooks",
        "summary": "Hook game.hit.settle AFTER and log confirmed hp_before/hp_after/hp_loss plus attribution.",
        "tags": ["hook", "after", "game.hit.settle", "hit_context", "hp", "rm.hook"],
        "body": _d(
            r"""
            -- {{mod_id}}: read-only settlement logger at game.hit.settle (0x297ddc, same address as
            -- game.monster.apply). AFTER runs once HP has been applied, so rm.hit_context(call) gives
            -- the confirmed hp_before/hp_after/hp_loss. game.hit.settle only fires when pending hits
            -- from game.hit.damage exist.
            local h, e = rm.hook('game.hit.settle', rm.AFTER, 0, function(call)
                local ctx = rm.hit_context(call)
                if not ctx or not ctx.positive then return end
                rm.log('info', string.format(
                    '{{mod_id}}: settle #%d dmg=%d hp=%s->%s loss=%s attr=%s aggregate=%s pending=%d',
                    ctx.settle_id, ctx.damage, tostring(ctx.hp_before), tostring(ctx.hp_after),
                    tostring(ctx.hp_loss), tostring(ctx.attribution), tostring(ctx.aggregate), ctx.pending_count))
            end)
            if not h then error(e) end
            """.rstrip()
        ),
        "notes": [
            "AFTER hooks run after the original function, lowest priority first and LIFO for equal priority. They can change the return value with rm.call_set_result(call, v).",
            "rm.hit_context(call) must be called with the hook call id; it returns a table or nil, err. Fields include settle_id, damage, hp_known/hp_confirmed/hp_before/hp_after/hp_loss, positive, settled, aggregate, pending_count, attribution (matched/ambiguous/unknown), attacker/target/part and attack context.",
            "When aggregate=true, several pending hits were merged into one apply: hp_loss is the total and attacker/attack/hit_index are 0, so do not attribute the whole loss to one hit.",
            "game.hit.settle is an alias of game.monster.apply (0x297ddc): the settle name only fires when pending hits were consumed; the apply point fires on every application.",
            "Never call rm.hit_context() without the call argument in this hook: the settlement fields are only available for the current call id.",
        ],
        "see": [
            "MHGUXX-Relink docs/RUNTIME-MODS-GUIDE.md section 7.9b (hit settlement fields table)",
            "MHGUXX-Relink sdk/runtime-mod/examples/hit-settle-log/main.lua",
            "MHGUXX-Relink docs/RUNTIME-MODS-API.md section 1.2 (rm.hit_context)",
        ],
    },
    # ------------------------------------------------------------------ events
    {
        "id": "event-host-frame",
        "title": "Per-frame tick with the host.frame event",
        "category": "events",
        "summary": "Subscribe to host.frame (dt in seconds) and log a compact heartbeat every 60 frames.",
        "tags": ["event", "host.frame", "frame", "dt", "rm.event"],
        "body": _d(
            r"""
            -- {{mod_id}}: lightweight per-frame heartbeat via the host.frame event.
            -- Callback receives { name = 'host.frame', dt = <seconds since previous frame> }.
            local frames, elapsed = 0, 0
            local ev, err = rm.event('host.frame', 0, function(e)
                frames = frames + 1
                elapsed = elapsed + (e.dt or 0)
                if frames % 60 == 0 then
                    rm.log('info', string.format('{{mod_id}}: %s frames=%d elapsed=%.2fs last_dt=%.4f',
                        tostring(e.name), frames, elapsed, e.dt or 0))
                end
            end)
            if not ev then error(err) end
            -- Uninstall: rm.event_remove(ev)
            """.rstrip()
        ),
        "notes": [
            "rm.event(name [, priority,] fn) -> handle or nil, err. The Lua callback receives one table: { name = <event name>, dt = <seconds> }. For host.frame, dt is the host frame delta in seconds.",
            "Events run on the game thread and are delivered to every subscriber independently (no write merging); higher priority runs first, equal priority in registration order.",
            "host.frame is emitted once per host frame only while at least one subscriber exists. Keep the callback cheap: avoid per-frame string building and large tables.",
            "WASM event callbacks receive an integer kind instead of the table (1 = host.frame, 2 = host.settings_save, 3..9 = the game.* named points); native RmEventFn receives (api, user, name, dt).",
            "Errors in a callback are isolated and count toward the 3-error budget that disables a mod's hooks/events/panels until restart; rm.event_remove(ev) unsubscribes.",
        ],
        "see": [
            "MHGUXX-Relink docs/RUNTIME-MODS-GUIDE.md section 4 (events)",
            "MHGUXX-Relink sdk/runtime-mod/examples/game-events/main.lua",
            "MHGUXX-Relink sdk/runtime-mod/README.md (rm.event, event kinds)",
        ],
    },
    {
        "id": "event-settings-save",
        "title": "React to F1 Save with host.settings_save + config_get_*",
        "category": "events",
        "summary": "Register two F1 rows, then read persisted values when the player saves in F1.",
        "tags": ["event", "host.settings_save", "settings", "config_get_bool", "config_get_choice", "rm.event"],
        "body": _d(
            r"""
            -- {{mod_id}}: F1 rows + host.settings_save handler reading persisted config.
            local slot_b, e1 = rm.setting_bool{
                id = 'enabled', page = 'mods', key = 'enabled',
                label = '{{mod_id}} enabled', help = 'Enable {{mod_id}} features.', default = true,
            }
            if not slot_b then error(e1) end
            local slot_c, e2 = rm.setting_choice{
                id = 'mode', page = 'mods', key = 'mode',
                label = '{{mod_id}} mode', help = 'Behaviour used when enabled.',
                choices = { 'Low', 'High' }, default = 'High',
            }
            if not slot_c then error(e2) end

            local ev, err = rm.event('host.settings_save', function(e)
                if not rm.config_get_bool('enabled') then
                    rm.log('info', '{{mod_id}}: settings saved, feature disabled (' .. tostring(e.name) .. ')')
                    return
                end
                local mode = rm.config_get_choice('mode')
                rm.notify('{{mod_id}}', string.format('Settings saved: mode=%s dt=%s', tostring(mode), tostring(e.dt)))
            end)
            if not ev then error(err) end
            """.rstrip()
        ),
        "notes": [
            "host.settings_save fires when the player saves edited F1 settings (Y in F1). Values are already persisted to runtime_mods/<mod-id>/config.ini when the callback runs; read them with rm.config_get_bool/int/choice/text/float(key).",
            "The setting table fields are id, page (default 'mods'), key (default = id), label, help, default, plus label_key/help_key for locales; choice rows add choices (1..8 strings), optional choice_keys and a default that must be one of the choices.",
            "action rows (rm.setting_action) do not persist config and do not trigger dirty/save; only bool/int/choice/text/float rows write config.ini.",
            "rm.setting_* returns a slot number or nil, err; checking the return keeps a bad descriptor from failing silently.",
            "Read config at feature-use time (or cache it on host.settings_save) instead of re-reading on every frame.",
        ],
        "see": [
            "MHGUXX-Relink docs/RUNTIME-MODS-GUIDE.md section 2 (F1 rows and persistence)",
            "MHGUXX-Relink sdk/runtime-mod/examples/hello-f1/main.lua",
            "rmtool preset show f1-setting-bool / f1-setting-choice",
        ],
    },
    {
        "id": "event-game-hit",
        "title": "Observe named-point events (game.hit) without hooking",
        "category": "events",
        "summary": "Subscribe to game.hit as an event: emitted after the point executes, read-only, dt=0.",
        "tags": ["event", "game.hit", "named point", "observer", "rm.event"],
        "body": _d(
            r"""
            -- {{mod_id}}: observe game.hit as an event (read-only; emitted after the point executes, dt=0).
            local hits = 0
            local ev, err = rm.event('game.hit', function(e)
                if e.name ~= 'game.hit' then return end
                hits = hits + 1
                rm.log('info', string.format('{{mod_id}}: game.hit #%d dt=%s', hits, tostring(e.dt)))
            end)
            if not ev then error(err) end
            -- Uninstall: rm.event_remove(ev)
            """.rstrip()
        ),
        "notes": [
            "Named-point events: game.update, game.hit, game.monster.apply, game.monster.aggro, game.reaction.rank, game.net.action, game.equip.lookup, plus game.hit.damage, game.hit.settle, game.equip.icon_rect and game.equip.icon_set (event names accepted by rmod_check). game.* events are emitted after the point executes with dt=0.",
            "Events are observation-only: they cannot change args or return values. Use rm.hook when you need to influence the call (see hook-around/hook-before/hook-after).",
            "Subscribing only to events does not replace or wrap the original function; the original and Forge/port hooks still run normally.",
            "Events are delivered to every subscriber independently and in priority order; one mod's error does not stop other subscribers, but 3 errors disable that mod's hooks/events/panels.",
            "game.hit only fires on real combat contacts; game.hit.settle only emits when pending hits were settled at game.monster.apply.",
        ],
        "see": [
            "MHGUXX-Relink docs/RUNTIME-MODS-GUIDE.md section 4 (events list and dt semantics)",
            "MHGUXX-Relink sdk/runtime-mod/examples/game-events/main.lua",
            "MHGUXX-Relink sdk/runtime-mod/rmod_check.py (EVENTS set)",
        ],
    },
    {
        "id": "controller-v1-lua",
        "title": "Independent Lua controller V1 (update / HUD / monster hook)",
        "category": "events",
        "summary": "Register one RM general controller per mod with rm.register_controller_v1(update, hud, monster_hook); optional monster event subscription; no native monster.",
        "tags": ["controller", "register_controller_v1", "update", "hud", "monster_hook", "events", "lua"],
        "body": _d(
            r"""
            -- {{mod_id}}: independent RM controller V1 (one controller per mod, registered during init).
            -- Scaffold: rmtool new --template lua-controller {{mod_id}} --dest runtime_mods
            -- then:     rmtool check runtime_mods/{{mod_id}}
            --
            -- update(dt): runs before host.frame each frame, dt in seconds.
            -- hud(width, height, menu_open): foreground draw pass only; HUD helpers such as
            -- rm.hud_text are valid only inside this callback.
            -- monster_hook(event): receives RmMonsterHookV1 events this mod subscribes to
            -- (monsters[].hooks / monster_overrides[].hooks); never runs without a subscription.
            -- Any callback may be nil, but at least one is required.
            local MOD_ID = '{{mod_id}}'
            local elapsed = 0
            local ticks = 0

            assert(rm.register_controller_v1(
                function(dt)
                    elapsed = elapsed + (dt or 0)        -- keep cheap; do not block or re-enter
                end,
                function(width, height, menu_open)
                    if menu_open then return end          -- skip drawing under the F1/menu overlay
                    rm.hud_text(16, height - 36, 18, 0xffffffff, string.format('%s %.1fs', MOD_ID, elapsed))
                end,
                function(event)
                    if event.event == rm.HOOK_TICK and event.args[1] == 1 then ticks = ticks + 1 end
                    -- Delegate with nil; decide with 1..4 unsigned 32-bit values.
                    -- Returning 0 is NOT delegation: it is a concrete decision.
                    return nil
                end
            ))

            -- Optional subscription so monster_hook receives TICK (5) from existing species 43;
            -- verify the species id and hook numbers for your game version before uncommenting.
            -- assert(rm.register_content([[{"monster_overrides":[{"id":43,"slots":[],"hooks":[5]}]}]]))
            """.rstrip()
        ),
        "notes": [
            "API: rm.register_controller_v1(update, hud, monster_hook) takes up to three callbacks (any may be nil, at least one required); success returns true, failure returns nil, err. Each mod may register at most one controller and only during init. update(dt) runs before host.frame each frame; hud(width, height, menu_open) runs in the foreground draw pass (not a GU action frame); monster_hook(event) receives the 64-byte RmMonsterHookV1 event for this mod's subscriptions.",
            "Lifecycle: with no content batches the controller activates once init succeeds; with batches it activates only after ALL batches succeed (a failed batch/registration leaves it inactive; failed inits are not delivered). No hot unload. Callbacks must not block or re-enter; Lua errors count against the existing mod error budget. monster_hook may return nil to delegate or 1..4 unsigned 32-bit values to decide (returning 0 is NOT delegation). Only monster_hook may call monster_op_v1; update/HUD cannot.",
            "Subscriptions are declared by a content batch in the same init, e.g. monsters[].hooks for a new species or monster_overrides[].hooks for an existing one (see RUNTIME-MODS-MONSTERS.md). Without a subscription monster_hook is never invoked and update/hud still run. A pure update/HUD controller needs no register_content batch at all.",
            "Independent controller vs native monster: this preset is the controller side only. It does not create a species, model/motion graph, hit data or task spawn; a playable custom monster still requires hand-written GU resources and monsters[]/monster_overrides[] content (RUNTIME-MODS-MONSTERS.md). rmtool content does not generate native monsters and there is no headless verification of a playable monster.",
            "Native v17/v18 equivalent: Native C looks up the independent export rm_native_register_controller_v1 via rm_native_lookup(api, ...) and fills RmControllerV1 (size=sizeof spec, version=1, user, update, hud, monster) from runtime/mod_native_content.h; RmHostApi v17 layout is unchanged (v18 appends capability_query/lifecycle_register/environment_get after the 992 B prefix, 1016 B total; opt in with native_abi_min/max). WASM calls rm_register_controller_v1(flags, exchange) and exports rmod_update_v1 / rmod_hud_v1 / rmod_monster_hook_v1. The Lua controller V1 API is the same feature; the template is lua-controller.",
            "Scaffold and check: rmtool new --template lua-controller <mod-id> --dest runtime_mods runs rmod_check automatically (0 errors / 0 warnings); headless validation also loads the generated main.lua under real Lua/LuaJIT with a mock rm host and checks the three callbacks register and dispatch. Real-game behavior is not verified by the headless test.",
        ],
        "see": [
            "MHGUXX-Relink docs/RUNTIME-MODS-API.md (RM 通用控制器 V1; 事件与决策)",
            "MHGUXX-Relink docs/RUNTIME-MODS-MONSTERS.md (RM 事件与决策; 最小动作图; 回调内怪物操作 V1)",
            "MHGUXX-Relink runtime/mod_native_content.h (RmControllerV1, rm_native_register_controller_v1)",
            "MHGUXX-Relink tests/controller_mod.c and tests/test_runtime_mod.c (controller registration tests)",
            "rmtool preset show workflow-new-template / rmtool new --template lua-controller --help",
        ],
    },
    # ------------------------------------------------------------------ settings
    {
        "id": "f1-setting-bool",
        "title": "Boolean F1 toggle with localized label/help",
        "category": "settings",
        "summary": "Register rm.setting_bool with label_key/help_key, read it with rm.config_get_bool, and ship en/zh locale keys.",
        "tags": ["settings", "f1", "setting_bool", "config_get_bool", "locale", "label_key"],
        "body": _d(
            r"""
            -- {{mod_id}}: boolean F1 row with localized label/help (locales/en.ini + locales/zh.ini).
            local slot, err = rm.setting_bool{
                id = 'enabled',
                page = 'mods',
                key = 'enabled',
                label = 'Enable {{mod_id}}',
                label_key = 'label.enabled',
                help = 'Turn {{mod_id}} features on or off.',
                help_key = 'help.enabled',
                default = true,
            }
            if not slot then error(err) end

            -- Read the persisted value (config.ini); default applies until the player saves in F1.
            local enabled = rm.config_get_bool('enabled')
            rm.log('info', '{{mod_id}}: enabled=' .. tostring(enabled))

            -- locales/en.ini (top-level keys = default [mod] section):
            --   name = {{mod_id}}
            --   label.enabled = Enable {{mod_id}}
            --   help.enabled = Turn {{mod_id}} features on or off.
            -- locales/zh.ini:
            --   name = {{mod_id}}
            --   label.enabled = 启用 {{mod_id}}
            --   help.enabled = 开启或关闭 {{mod_id}} 功能。
            """.rstrip()
        ),
        "notes": [
            "Table-descriptor API: rm.setting_bool{ id, page, key, label, help, label_key, help_key, default }. id is required (<= 39 chars); key defaults to id and is the config.ini key; page defaults to 'mods' (allowed: display, graphics, controls, multiplayer, network, friends, misc, mods, cheats, menu).",
            "Localization: label_key/help_key resolve against locales/<lang>.ini (languages en, es, zh, ko, ja, fr, de, ru). Add the keys to every locale present, otherwise rmod_check emits a missing-key warning; a missing key falls back to label/help. name = ... in the locale file localizes the mod title.",
            "Values persist to runtime_mods/<mod-id>/config.ini when the player saves in F1; read them with rm.config_get_bool(key). The row can also be registered from lib/mhgu.lua via mhgu.setting(id, { type = 'bool', ... }).",
            "rm.setting_locale(id, label_key, help_key) can attach/change locale keys after registration (useful for native/WASM parity).",
            "rmod_check accepts both label and label_key; keeping the plain label as fallback is recommended so missing locales still show readable text.",
        ],
        "see": [
            "MHGUXX-Relink docs/RUNTIME-MODS-GUIDE.md section 2 (six row types, config.ini, locales)",
            "MHGUXX-Relink sdk/runtime-mod/examples/hello-f1/main.lua + locales/en.ini, locales/zh.ini",
            "MHGUXX-Relink sdk/runtime-mod/README.md (rm.setting_* table)",
        ],
    },
    {
        "id": "f1-setting-choice",
        "title": "Choice F1 row with locale keys + host.settings_save readback",
        "category": "settings",
        "summary": "Register rm.setting_choice with choices/choice_keys, then read the selected string with rm.config_get_choice.",
        "tags": ["settings", "f1", "setting_choice", "choice_keys", "config_get_choice", "locale"],
        "body": _d(
            r"""
            -- {{mod_id}}: choice F1 row with localized labels + readback on host.settings_save.
            local slot, err = rm.setting_choice{
                id = 'mode',
                page = 'mods',
                key = 'mode',
                label = 'Mode',
                label_key = 'label.mode',
                help = 'Select the behaviour used by {{mod_id}}.',
                help_key = 'help.mode',
                choices = { 'Low', 'High' },
                choice_keys = { 'choice.low', 'choice.high' },  -- same order as choices
                default = 'High',                              -- must be one of choices
            }
            if not slot then error(err) end

            local saved, e = rm.event('host.settings_save', function()
                local mode = rm.config_get_choice('mode')   -- selected choice string, e.g. 'High'
                rm.notify('{{mod_id}}', 'mode=' .. tostring(mode))
            end)
            if not saved then error(e) end

            -- locales/en.ini:
            --   label.mode = Mode
            --   help.mode = Select the behaviour used by {{mod_id}}.
            --   choice.low = Low
            --   choice.high = High
            -- locales/zh.ini:
            --   label.mode = 模式
            --   help.mode = 选择 {{mod_id}} 的行为模式。
            --   choice.low = 低
            --   choice.high = 高
            """.rstrip()
        ),
        "notes": [
            "choice rows accept 1..8 string choices. default must be one of the choices (rmod_check reports a default outside choices).",
            "choice_keys (supported by the Lua binding and rmod_check) maps each choice to a locale key in the same order as choices; it is localized through locales/<lang>.ini like label_key/help_key.",
            "rm.config_get_choice(key) returns the selected choice string; config.ini stores e.g. mode=High. The initial value before the first save is default.",
            "rm.setting_choice returns a slot number or nil, err; always check it (a malformed descriptor otherwise leaves the row unregistered).",
            "For 3+ options use e.g. choices = { 'Low', 'High', 'Custom' } with matching choice_keys; keep labels short for the F1 row width.",
        ],
        "see": [
            "MHGUXX-Relink docs/RUNTIME-MODS-GUIDE.md section 2 (F1 row types)",
            "MHGUXX-Relink sdk/runtime-mod/examples/hello-f1/main.lua (setting_choice + choice_keys)",
            "MHGUXX-Relink runtime/runtime_mod_lua.c (l_setting: choice/choice_keys/default parsing)",
        ],
    },
    {
        "id": "f1-setting-action",
        "title": "F1 action button row (non-persisted callback)",
        "category": "settings",
        "summary": "Register rm.setting_action{...} to run a Lua callback from an F1 Mods-page button; no config is written.",
        "tags": ["settings", "f1", "setting_action", "button", "callback"],
        "body": _d(
            r"""
            -- {{mod_id}}: F1 action row (button) that runs a callback; nothing is persisted to config.ini.
            local function run_action()
                rm.notify('{{mod_id}}', 'Action row clicked')
                rm.log('info', '{{mod_id}}: action row fired')
                -- Open a page / toggle a feature / call rm.notify() etc. here.
            end

            local slot, err = rm.setting_action{
                id = 'run',
                page = 'mods',
                label = 'Run {{mod_id}} action',
                help = 'Runs the callback without saving configuration.',
                fn = run_action,
            }
            if not slot then error(err) end
            """.rstrip()
        ),
        "notes": [
            "rm.setting_action takes ONE table argument: rm.setting_action{ id = ..., page = ..., label = ..., help = ..., fn = function() ... end }. The fn field is required.",
            "The positional form rm.setting_action(id, page, label, help, fn) seen in a couple of upstream examples (f1-page, p2-panel) is not accepted by the current Lua binding: l_setting requires a table descriptor and returns nil, err for other argument types. Use the table form shown above so the F1 row registers.",
            "Action rows are buttons: they do not write config.ini, do not mark F1 dirty and do not fire host.settings_save. Persist state with rm.setting_* rows, rm.data_write() or your own logic.",
            "Keep the callback short; for a full-screen UI use rm.ui_page (see the ui-page preset) opened from the action, and for panels use rm.ui_panel.",
            "Native parity: api->setting_action(api, id, page, label, help, fn, user); WASM: rm_setting_action(...).",
        ],
        "see": [
            "MHGUXX-Relink docs/RUNTIME-MODS-GUIDE.md section 2 (setting_action example)",
            "MHGUXX-Relink docs/RUNTIME-MODS-API.md section 1.2 (F1 rows)",
            "MHGUXX-Relink runtime/runtime_mod_lua.c (l_setting requires a table descriptor)",
        ],
    },
    {
        "id": "f1-setting-number",
        "title": "Int / float / text F1 rows and config readback",
        "category": "settings",
        "summary": "Register rm.setting_int, rm.setting_float (min/max/step) and rm.setting_text, then read them on Save.",
        "tags": ["settings", "f1", "setting_int", "setting_float", "setting_text", "config_get_int", "config_get_float", "config_get_text"],
        "body": _d(
            r"""
            -- {{mod_id}}: numeric and text F1 rows + readback on host.settings_save.
            local si, e1 = rm.setting_int{
                id = 'count', page = 'mods', key = 'count',
                label = 'Count', help = 'Integer value used by {{mod_id}}.', default = 7,
            }
            if not si then error(e1) end

            local sf, e2 = rm.setting_float{
                id = 'rate', page = 'mods', key = 'rate',
                label = 'Rate', help = 'Float 0.0..10.0 (step 0.5).',
                default = 1.5, min = 0, max = 10, step = 0.5,
            }
            if not sf then error(e2) end

            local st, e3 = rm.setting_text{
                id = 'note', page = 'mods', key = 'note',
                label = 'Note', help = 'Single-line text (<= 127 bytes).', default = 'Hunter',
            }
            if not st then error(e3) end

            local saved, e4 = rm.event('host.settings_save', function()
                local count = rm.config_get_int('count')
                local rate = rm.config_get_float('rate')
                local note = rm.config_get_text('note')
                rm.notify('{{mod_id}}', string.format('count=%d rate=%.1f note=%s', count, rate, note))
            end)
            if not saved then error(e4) end
            """.rstrip()
        ),
        "notes": [
            "rm.setting_int{ id, page, key, label, help, default } stores an integer in config.ini; read it with rm.config_get_int(key).",
            "rm.setting_float also accepts min/max/step (step must be > 0; 0.1 is the fallback), shown as a stepper in F1; read with rm.config_get_float(key).",
            "rm.setting_text is a single-line field capped at 127 bytes; read it with rm.config_get_text(key). For multi-line or large data use rm.data_write('name', body) in runtime_mods/<mod-id>/data/ instead.",
            "Each row returns a slot number or nil, err; rmod_check checks page names and choice defaults, but numeric ranges are your responsibility.",
            "Description/meta values are not written to config.ini; add label_key/help_key and locales/<lang>.ini entries if you localize these rows (see f1-setting-bool).",
        ],
        "see": [
            "MHGUXX-Relink docs/RUNTIME-MODS-GUIDE.md section 2 (int/float/text row examples)",
            "MHGUXX-Relink runtime/runtime_mod_lua.c (l_setting: default/min/max/step/text handling)",
            "rmtool preset show f1-setting-bool / f1-setting-choice",
        ],
    },
    # ------------------------------------------------------------------ UI
    {
        "id": "ui-panel",
        "title": "Custom overlay panel with text, controls, table and tree",
        "category": "ui",
        "summary": "Create an rm.ui_panel with checkbox, slider, select, buttons, ui_table and ui_tree; close with rm.ui_remove.",
        "tags": ["ui", "ui_panel", "overlay", "imGui", "ui_table", "ui_tree", "ui_button"],
        "body": _d(
            r"""
            -- {{mod_id}}: custom overlay panel (rm.ui_panel). The overlay captures input while a panel exists.
            local clicks, enabled, rate, choice = 0, true, 1.5, 0
            local panel, err
            panel, err = rm.ui_panel('{{mod_id}} panel', function()
                rm.ui_text('Hello from {{mod_id}}')
                rm.ui_text('Clicks: ' .. clicks)
                enabled = rm.ui_checkbox('Enable feature', enabled)
                rate = rm.ui_slider('Rate', rate, 0, 10, 0.5)
                choice = rm.ui_select('Mode', 'Low|High|Custom', choice)
                rm.ui_text(string.format('rate=%.1f mode=%s', rate, choice))
                if rm.ui_button('Notify') then
                    clicks = clicks + 1
                    rm.notify('{{mod_id}}', 'button clicked ' .. clicks)
                end
                local row = rm.ui_table('Stats', { 'Name', 'Value' },
                    { { 'Clicks', tostring(clicks) }, { 'Rate', string.format('%.1f', rate) } })
                if row >= 0 then rm.ui_text('selected row ' .. row) end
                if rm.ui_tree('Details') then
                    rm.ui_text('Draw callbacks run on the game thread inside the overlay ImGui frame.')
                    rm.ui_text('Use F1 settings/config or rm.data_write for values that must persist.')
                    rm.ui_tree_end()
                end
                if rm.ui_button('Close') then
                    rm.ui_remove(panel)
                    panel = nil
                end
            end)
            if not panel then error(err) end
            """.rstrip()
        ),
        "notes": [
            "rm.ui_panel(title, draw_fn) returns a handle or nil, err. The draw callback runs every overlay frame on the game thread; keep it lightweight and only call rm.ui_* inside it.",
            "Controls: rm.ui_text(s), rm.ui_button(label)->bool, rm.ui_checkbox(label, value)->bool, rm.ui_slider(label, value, min, max, step)->number, rm.ui_input(label, value, maxlen)->string, rm.ui_select(label, 'A|B|C', index)->number, rm.ui_table(label, headers, rows)->clicked row (-1 if none; <=8 columns/32 rows), rm.ui_tree(label)->bool + rm.ui_tree_end() (must call ui_tree_end when ui_tree returned true).",
            "While any mod panel is open, the overlay captures input (the Forge window does not open); closing every panel with rm.ui_remove(handle) or the window X restores normal input.",
            "Panel position/size are persisted by the overlay's ImGui ini (FirstUseEver); business state is NOT persisted: use rm.setting_*/rm.config_get_* (F1 config.ini) or rm.data_write()/rm.data_read() for that.",
            "rm.ui_panel is for interactive panels; use { hud = true, x = ..., y = ..., w = ..., h = ... } for a read-only HUD (see ui-hud) and rm.ui_page for a full-page view (see ui-page).",
        ],
        "see": [
            "MHGUXX-Relink docs/RUNTIME-MODS-GUIDE.md section 7 (custom UI panels, controls, limits)",
            "MHGUXX-Relink sdk/runtime-mod/examples/ui-panel/main.lua",
            "MHGUXX-Relink runtime/runtime_mod_lua.c (l_ui_panel/l_ui_* bindings)",
        ],
    },
    {
        "id": "ui-hud",
        "title": "Read-only HUD overlay (no input capture, fixed position)",
        "category": "ui",
        "summary": "Use rm.ui_panel(..., { hud = true, x, y, w, h }) with ui_text_at, ui_progress, ui_image_at and ui_rect.",
        "tags": ["ui", "hud", "ui_panel", "ui_text_at", "ui_progress", "ui_image_at", "read-only"],
        "body": _d(
            r"""
            -- {{mod_id}}: read-only HUD overlay (hud = true): no input capture, no title bar, fixed position.
            -- Optional: drop a PNG at assets/icon.png next to mod.ini; ui_texture returns nil, err if absent.
            local tex = rm.ui_texture('assets/icon.png')
            local hp, hp_max = 82, 100
            local hud, err = rm.ui_panel('{{mod_id}} HUD', function()
                if tex then rm.ui_image_at(tex, 0, 0, 40, 40) end
                rm.ui_text_at(48, 2, '{{mod_id}}', 0xFFFFFFFF)
                rm.ui_text_at(48, 22, string.format('HP %d/%d', hp, hp_max), 0xFFD080FF)
                rm.ui_progress(48, 40, 130, 8, hp / hp_max, 0x50D070FF, 0x223344FF)
                rm.ui_rect(0, 0, 190, 56, 0x00000000)  -- transparent background box
            end, { hud = true, x = 900, y = 36, w = 200, h = 60 })
            if not hud then error(err) end
            """.rstrip()
        ),
        "notes": [
            "With { hud = true } the panel is read-only: it does not capture input and has no title bar; x/y/w/h fix its position and size in the 1280x720 logical overlay canvas (ImGui scaling follows the window).",
            "Absolute-draw helpers used here: rm.ui_text_at(x, y, text, color), rm.ui_progress(x, y, w, h, fraction, fg, bg), rm.ui_rect(x, y, w, h, color), rm.ui_image_at(tex, x, y, w, h), rm.ui_line(x1, y1, x2, y2, thickness, color). Colors are 0xRRGGBBAA.",
            "rm.ui_texture('assets/foo.png') loads a mod-relative PNG (also .ui_texture_raw(rgba, w, h) for generated RGBA8 data); keep the handle and call rm.ui_texture_destroy(tex) when done (e.g. on shutdown/unload).",
            "The draw callback runs every frame on the game thread; update hp/state from a hook/event (e.g. game.update or host.frame) and avoid allocating tables/strings per frame.",
            "Use rm.ui_panel without hud for an interactive panel, and rm.ui_page for a full-page view. HUD panels do not open the Forge window or steal input.",
        ],
        "see": [
            "MHGUXX-Relink docs/RUNTIME-MODS-GUIDE.md section 7 (ui_panel opts, custom draw helpers)",
            "MHGUXX-Relink sdk/runtime-mod/examples/hud-panel/main.lua",
            "MHGUXX-Relink runtime/runtime_mod_lua.c (l_ui_panel, l_ui_progress, l_ui_text_at, l_ui_image_at)",
        ],
    },
    {
        "id": "ui-page",
        "title": "Full-page overlay view opened from an F1 action row",
        "category": "ui",
        "summary": "Open rm.ui_page from rm.setting_action{...} and draw with absolute helpers + rm.ui_content_w().",
        "tags": ["ui", "ui_page", "full page", "setting_action", "ui_content_w", "ui_remove"],
        "body": _d(
            r"""
            -- {{mod_id}}: full-page overlay view (rm.ui_page) opened from an F1 action row.
            local page = nil

            local function close_page()
                if page then
                    rm.ui_remove(page)
                    page = nil
                end
            end

            local function open_page()
                close_page()
                page = rm.ui_page('{{mod_id}} page', function()
                    local w = rm.ui_content_w()
                    rm.ui_text_at(16, 16, '{{mod_id}} - custom full page', 0xFFFFFFFF)
                    rm.ui_text_at(16, 40, 'Rendered inside the overlay (1280x720 logical canvas).', 0xFFC080FF)
                    rm.ui_progress(16, 72, w - 32, 10, 0.82, 0x50D070FF, 0x223344FF)
                    rm.ui_space(96)
                    if rm.ui_button('Close Page') then close_page() end
                end)
                if not page then rm.notify('{{mod_id}}', 'could not open page') end
            end

            local slot, err = rm.setting_action{
                id = 'open_page',
                page = 'mods',
                label = 'Open {{mod_id}} page',
                help = 'Opens a full-page custom view (rm.ui_page).',
                fn = open_page,
            }
            if not slot then error(err) end
            """.rstrip()
        ),
        "notes": [
            "rm.ui_page(title, draw_fn) returns a handle or nil, err. The page fills the overlay, has a title bar with X, captures input and uses the 1280x720 logical canvas scaled to the display; rm.ui_content_w()/rm.ui_content_h() give the usable content area.",
            "Use the table form rm.setting_action{ id=..., page=..., label=..., help=..., fn=... }. The positional rm.setting_action(id, page, label, help, fn) call in the upstream f1-page/p2-panel examples is not accepted by the current Lua binding (l_setting requires a table), so the F1 row would silently not register; the table form works.",
            "Open the page from an F1 action row (recommended), a game.update hook, an event or a panel button. Close it with rm.ui_remove(handle) or the title-bar X; remove an existing page before opening a new one (as shown).",
            "Inside the page use ui_text_at/image_at/progress/rect and interactive ui_button/checkbox/slider/select/input/table/tree; absolute coordinates are used for the custom-draw helpers.",
            "rm.ui_page is a full-page overlay view inside the game's overlay, not a new F1 top-level tab (native/WASM have no ui_page wrapper yet).",
        ],
        "see": [
            "MHGUXX-Relink docs/RUNTIME-MODS-GUIDE.md section 7.10 (rm.ui_page full-page view)",
            "MHGUXX-Relink sdk/runtime-mod/examples/f1-page/main.lua",
            "MHGUXX-Relink docs/RUNTIME-MODS-API.md section 1.2 (rm.ui_page)",
        ],
    },
    # ------------------------------------------------------------------ content
    {
        "id": "content-item-lua",
        "title": "Native custom item declaration with lib/mhgu.lua",
        "category": "content",
        "summary": "Declare mhgu.item{ native = { id, rarity, icon_type, sell_price, max_carry } } and finalize.",
        "tags": ["content", "item", "mhgu.item", "native", "lua", "rmod_check"],
        "body": _d(
            r"""
            -- {{mod_id}}: native custom item via lib/mhgu.lua (catalog metadata + GU `items` row).
            -- Copy lib/{mhgu,content,registry}.lua from the Relink SDK into this mod's lib/.
            local mhgu = assert(load(rm.asset_read('lib/mhgu.lua')))()

            mhgu.item('{{mod_id}}:item', {
                name = '{{name}}',
                description = 'Custom item from {{mod_id}}',
                native = {
                    id = {{item_id}},     -- 2991..65534; unique across vanilla, other mods and saves
                    rarity = 4,           -- 0..10
                    icon_type = 20,       -- item icon type
                    sell_price = 100,
                    max_carry = 10,       -- 1..99
                },
            })

            mhgu.finalize()
            """.rstrip()
        ),
        "notes": [
            "Native item rows need the GU content backend: check the game log for [rm] register_content <mod-id>: registered (rc=0) and back up saves before testing. The root JSON batch is limited to 1 MiB per mod.",
            "Item native IDs are 2991..65534. Never reuse vanilla IDs, other mods' IDs or IDs already written to saves; released IDs should not be recycled.",
            "mhgu.item() is metadata-by-default; adding native = { ... } also registers the GU items row. Without native it only creates a content catalog entry (content_id 0x7000.. auto) visible to rm.content_list('item').",
            "The generated form from `rmtool content new <mod-id> --type item --id <id> --name <name>` is equivalent and runs rmod_check automatically; this preset is the hand-written equivalent.",
            "lib/{mhgu,content,registry}.lua must be copied into the mod directory (rm.asset_read reads relative to the mod root); validate with `rmtool check <mod-dir>` and `rmtool explain --check <mod-dir>`.",
        ],
        "see": [
            "MHGUXX-Relink docs/RUNTIME-MODS-API.md section 5.3.8 (native content batch, items)",
            "MHGUXX-Relink sdk/runtime-mod/examples/forge-bridge/main.lua (m.item/m.equipment/m.weapon)",
            "MHGUXX-Relink sdk/runtime-mod/lib/mhgu.lua (native_batch item/equipment/weapon)",
            "rmtool content new --help",
        ],
    },
    {
        "id": "content-armor-lua",
        "title": "Native custom armor piece declaration with lib/mhgu.lua",
        "category": "content",
        "summary": "Declare mhgu.equipment{ native = { id, part, model_id, wearables, price, shop, levels = { { defense } } } }.",
        "tags": ["content", "armor", "equipment", "mhgu.equipment", "native", "lua"],
        "body": _d(
            r"""
            -- {{mod_id}}: native custom armor piece via lib/mhgu.lua (catalog metadata + GU `armor` row).
            -- Copy lib/{mhgu,content,registry}.lua from the Relink SDK into this mod's lib/.
            local mhgu = assert(load(rm.asset_read('lib/mhgu.lua')))()

            mhgu.equipment('{{mod_id}}:helm', {
                name = '{{name}}',
                description = 'Custom armor from {{mod_id}}',
                native = {
                    id = {{armor_id}},   -- 1287..65535; unique across vanilla, other mods and saves
                    part = 0,            -- 0..4 (the forge-bridge example registers a helm with part = 0)
                    model_id = 1,        -- existing armor model id; no new meshes are generated
                    male_wearable = true, female_wearable = true,
                    blade_wearable = true, gunner_wearable = true,
                    price = 180, shop = true,
                    levels = { { defense = 12 } },  -- one row per level; defense 0..9999
                },
            })

            mhgu.finalize()
            """.rstrip()
        ),
        "notes": [
            "Armor native IDs are 1287..65535 and part is 0..4. Pick IDs that do not collide with vanilla rows, other mods or existing saves; the forge-bridge example uses id 1401, part 0, model_id 1.",
            "levels is an array of { defense = N } rows (one per upgrade level, defense 0..9999); the generated builder emits a single level by default and can emit multiple when expanded.",
            "shop = true with price = N adds the armor row to the shop; model_id refers to an existing GU armor model. The metadata-only form (no native) only registers a content catalog entry.",
            "Equivalent one-liner: `rmtool content new <mod-id> --type armor --id <id> --name <name> --part 0 --defense 12 --price 180 --model-id 1 --dest runtime_mods`; add --no-shop to keep it out of the shop.",
            "Check `[rm] register_content <mod-id>: registered (rc=0)` in log.txt; back up saves before testing native rows. Keep lib/{mhgu,content,registry}.lua in the mod directory.",
        ],
        "see": [
            "MHGUXX-Relink docs/RUNTIME-MODS-API.md section 5.3.8 (native content batch, armor)",
            "MHGUXX-Relink sdk/runtime-mod/examples/forge-bridge/main.lua (m.equipment Workshop Helm)",
            "MHGUXX-Relink sdk/runtime-mod/lib/mhgu.lua (native_batch equipment)",
            "rmtool content new --help",
        ],
    },
    {
        "id": "content-weapon-lua",
        "title": "Native custom weapon with multi-level stats and shop/forge obtain",
        "category": "content",
        "summary": "Declare mhgu.weapon{ kind, data_id, native = true, levels, obtain = { shop, forge } } and finalize.",
        "tags": ["content", "weapon", "mhgu.weapon", "native", "levels", "obtain", "shop", "forge"],
        "body": _d(
            r"""
            -- {{mod_id}}: native custom weapon via lib/mhgu.lua (registered into the GU weapon tables).
            -- Copy lib/{mhgu,content,registry}.lua from the Relink SDK into this mod's lib/.
            local mhgu = assert(load(rm.asset_read('lib/mhgu.lua')))()

            mhgu.weapon('{{mod_id}}:edge', {
                name = '{{name}}',
                description = 'Native custom great sword from {{mod_id}}',
                kind = 'gs',               -- gs|ls|sns|db|hammer|hh|lance|gl|sa|cb|ig|lbg|hbg|bow (or kind 7..21)
                data_id = {{data_id}},     -- 256..65535; unique across vanilla, other mods and saves
                native = true,             -- real GU equipment row: no base clone / temporary equip patch
                price = 200,               -- shop price (also used by obtain.shop)
                model_id = 1,              -- existing weapon model id (entry+0x08); no new meshes
                rarity = 2,
                levels = {
                    { attack = 82, kire_type = 1 },   -- every native level needs attack
                    { attack = 92, kire_type = 1 },
                },
                obtain = {
                    shop = true,           -- added to the shop; price comes from `price`
                    forge = { materials = { { item = 100, qty = 1 } } },  -- native forge recipe: materials only, no price
                },
            })

            mhgu.finalize()
            """.rstrip()
        ),
        "notes": [
            "Native weapons use explicit data_id (256..65535) and native = true. They cannot be mixed with base_id clones, Lua style binding, hooks/patches, obtain.box or mhgu.equip(); Relink's inventory owns them.",
            "levels is an array of stat rows; attack is required at every level. Supported stat keys include attack, defense, affinity, slots, kire_type, kire_level, element_value/element_value2, arc_shot; kire_type/kire_level map to the GU sharpness fields.",
            "obtain entries: shop = true or { price = N } (must match the weapon price if present), forge = { materials = { { item = id|namespaced_item, qty = n } } } (materials only, no price); upgrade/derive are arrays of { level, materials } / { level, to = <same-mod weapon id>, materials }.",
            "Native forged/upgraded/derived weapons and shop rows need the GU backend; verify `[rm] register_content <mod-id>: registered (rc=0)` in log.txt and back up saves before testing. Custom icons for native rows require an explicit icon_slot (128..255) and TEX under romfs/nativeNX/GUI/.",
            "Equivalent builder: `rmtool content new <mod-id> --type weapon --id <data_id> --name <name> --weapon-kind gs --attack 82 --kire-type 1 --model-id 1 --price 180`; this preset adds a second level and obtain metadata.",
        ],
        "see": [
            "MHGUXX-Relink docs/RUNTIME-MODS-API.md section 5.3.8 (native weapons, levels, obtain, shop/forge)",
            "MHGUXX-Relink sdk/runtime-mod/examples/forge-bridge/main.lua (m.weapon Workshop Edge/Branch)",
            "MHGUXX-Relink sdk/runtime-mod/lib/mhgu.lua (native_batch weapon/obtain validation)",
            "rmtool content new --help",
        ],
    },
    {
        "id": "content-style-weapon",
        "title": "Declarative style + weapon + gauge HUD + F1 setting (registry demo)",
        "category": "content",
        "summary": "mhgu.style (native valor base, gauge, Pad X command, callbacks) + mhgu.weapon (stats, icon, style, obtain) + setting + finalize.",
        "tags": ["content", "style", "weapon", "mhgu.style", "mhgu.weapon", "gauge", "icon", "commands", "setting"],
        "body": _d(
            r"""
            -- {{mod_id}}: declarative style + weapon + gauge HUD + F1 setting via lib/mhgu.lua.
            -- Copy lib/{mhgu,content,registry}.lua from the Relink SDK into this mod's lib/.
            local mhgu = assert(load(rm.asset_read('lib/mhgu.lua')))()
            local content = mhgu.content
            local gauge = 0

            mhgu.style('{{mod_id}}:valor_ls', {
                name = { en = 'Valor Test Style', zh = '勇气测试风格' },
                description = { en = 'Native Valor style + gauge HUD + callbacks', zh = '原生勇气风格 + 槽 HUD + 回调' },
                manual = 'Press X to fire the style command; the gauge shows while the weapon is equipped.',
                base = 'valor',              -- native GU style index 5; applied on the hunter record while equipped
                kinds = { 'ls' },            -- allowed weapon kind(s): long sword only
                art_slots = 3,               -- overrides GU art_capacity while this style is active
                gauge = { x = 900, y = 96, w = 150, h = 10, segments = 3, color = 0xFFD070FF, bg = 0x223344FF,
                          get = function() return gauge, 30, 3 end },
                commands = { { id = 'x', buttons = { 'Pad X' },
                               handler = function(ctx) rm.log('info', '{{mod_id}}: command Pad X fired, style=' .. tostring(ctx.style_id)) end } },
                on_equip = function(ctx) rm.log('info', '{{mod_id}}: on_equip weapon=' .. tostring(ctx.weapon and ctx.weapon.id)) end,
                on_unequip = function() rm.log('info', '{{mod_id}}: on_unequip') end,
                on_frame = function() gauge = (gauge + 1) % 31 end,
            })

            mhgu.weapon('{{mod_id}}:rune_ls', {
                name = { en = 'Registry Test Long Sword', zh = '注册测试太刀' },
                description = { en = 'Registered weapon with stats, icon and style binding' },
                class = 'ls', base_id = 0x67, data_id = {{data_id}},  -- data_id 0x100..0xffff; must differ from base_id
                stats = { attack = 777, defense = 88, affinity = 25, slots = 2, kire_type = 135, kire_level = 10 },
                icon = 'icon',               -- GUI\<namespace>\icon -> romfs/nativeNX/GUI/<namespace>/icon.tex (64x64 TEX)
                style = '{{mod_id}}:valor_ls',
                obtain = { box = { level = 3 }, shop = { price = 58000 },
                           forge = { materials = { { item = 100, qty = 3 } } } },
            })

            mhgu.setting('{{mod_id}}:show_gauge', { type = 'bool', page = 'mods', label = 'Show registry gauge', default = true })
            mhgu.finalize()

            -- Equip on the first loaded hunter (e.g. from an F1 action row or game.update).
            local equipped = false
            local h, e = rm.hook('game.update', rm.AROUND, 0, function(call)
                rm.call_next(call)
                if equipped then return end
                local p = content.local_player()
                if not p then return end
                equipped = true
                local ok, info = mhgu.equip('{{mod_id}}:rune_ls')
                rm.log('info', '{{mod_id}}: equip ok=' .. tostring(ok) .. (ok and '' or (' err=' .. tostring(info))))
            end)
            if not h then error(e) end
            """.rstrip()
        ),
        "notes": [
            "This is the declarative registry path from examples/regdemo: mhgu.style + mhgu.weapon + mhgu.setting are validated and applied by mhgu.finalize(); the content catalog ID, icon slot and style ID are allocated/claimed through the host so mods cannot collide.",
            "Copy lib/{mhgu,content,registry}.lua from the Relink SDK into lib/ and provide the 64x64 TEX icon at romfs/nativeNX/GUI/<namespace>/icon.tex, where <namespace> is the ID prefix (the value substituted for the mod_id placeholder, which should match mod.ini id).",
            "Non-native mhgu.weapon clones a base weapon (base_id = 0x67 long sword) through game.equip.lookup and equips via a managed patch on the local hunter piece (+6); mhgu.equip/mhgu.unequip restore the stock weapon. Back up saves before testing; custom piece IDs are written to saves while equipped.",
            "style.gauge creates an rm.ui_panel(..., { hud = true }) segmented HUD; commands detect Pad X edge and call handler(ctx); on_frame/on_equip/on_unequip and on_hit/on_damage/on_settle callbacks run only while the style is active.",
            "data_id (0x100..0xffff) must differ from base_id and from other mods' claimed IDs; the example value 0x7f31 matches upstream regdemo. Use data_id=0x7f31 when rendering this preset.",
            "For native inventory/shop/forge weapons use content-weapon-lua instead; native equipment cannot bind a Lua style or use mhgu.equip.",
        ],
        "see": [
            "MHGUXX-Relink docs/RUNTIME-MODS-API.md section 5.1/5.2/5.3 (mhgu.style/weapon/setting)",
            "MHGUXX-Relink sdk/runtime-mod/examples/regdemo/main.lua + README.md",
            "MHGUXX-Relink docs/RUNTIME-MODS-GUIDE.md section 7.11 (declarative weapon registration)",
            "rmtool new --template lua-content",
        ],
    },
    {
        "id": "content-recipe-forge",
        "title": "Item + weapon + forge recipe catalog entries (metadata)",
        "category": "content",
        "summary": "Declare mhgu.item, mhgu.weapon (obtain.box) and mhgu.recipe{ kind='forge', target, materials } for the content catalog.",
        "tags": ["content", "recipe", "forge", "mhgu.item", "mhgu.weapon", "mhgu.recipe", "catalog"],
        "body": _d(
            r"""
            -- {{mod_id}}: item + weapon + forge recipe metadata via lib/mhgu.lua (content catalog).
            -- Copy lib/{mhgu,content,registry}.lua from the Relink SDK into this mod's lib/.
            local mhgu = assert(load(rm.asset_read('lib/mhgu.lua')))()

            mhgu.item('{{mod_id}}:ore', {
                name = '{{ore_name}}',
                description = 'Crafting material from {{mod_id}}',
                category = 'material',
                price = 50,
                stack = 99,
            })

            mhgu.weapon('{{mod_id}}:blade', {
                name = '{{weapon_name}}',
                class = 'ls', base_id = 0x67, data_id = {{data_id}},
                stats = { attack = 700, affinity = 20, slots = 2 },
                obtain = { box = { level = 2 } },
            })

            mhgu.recipe('{{mod_id}}:blade_forge', {
                kind = 'forge',                   -- shop|forge|upgrade|derive
                target = '{{mod_id}}:blade',      -- must be a weapon/equipment/item registered in this mod
                materials = { { item = '{{mod_id}}:ore', qty = 2 } },
                price = 1200,
            })

            mhgu.finalize()
            """.rstrip()
        ),
        "notes": [
            "This preset registers catalog metadata only: mhgu.recipe writes a `recipe` content_meta entry readable via rm.content_list('recipe'); it does NOT inject rows into the vanilla shop/forge menus. Use native = true rows (content-weapon-lua / forge-bridge) for GU shop, forge and upgrade/derive tables.",
            "Cross-reference rules: recipe.target must be a weapon/equipment/item registered in the same mod when it uses this mod's namespace; materials[].item / recipe.item must resolve to an item in the same mod (or use a numeric vanilla item ID). mhgu.finalize() fails fast on unresolved same-namespace references.",
            "obtain.box = { level = 2 } creates a global weapon_piece instance at finalize and exports data/obtain.json for the save obtain tool (examples/README.md and RUNTIME-MODS-API.md section 5.3.5). mhgu.give(id, { level = N }) creates additional instances at runtime.",
            "The item/recipe metadata fields category, price, stack and recipe_kind/target/materials are validated by validate_meta_fields and copied into content_meta for other mods and custom UIs (see examples/p2-panel).",
            "data_id 0x7f63 is the upstream p2-panel example ID; choose a unique value (0x100..0xffff, different from base_id 0x67) when adapting.",
        ],
        "see": [
            "MHGUXX-Relink docs/RUNTIME-MODS-API.md section 5.3.4/5.3.5 (content catalog IDs, recipes, obtain)",
            "MHGUXX-Relink sdk/runtime-mod/examples/p2-panel/main.lua",
            "MHGUXX-Relink sdk/runtime-mod/lib/mhgu.lua (validate_extras recipe, catalog cross-refs)",
        ],
    },
    # ------------------------------------------------------------------ workflow
    {
        "id": "workflow-new-template",
        "title": "Scaffold a mod from a template and run the static check",
        "category": "workflow",
        "summary": "rmtool new --template ... --dest runtime_mods, then check/explain; build native/wasm starts before checking.",
        "tags": ["workflow", "new", "template", "scaffold", "rmtool new", "check", "rmod_check"],
        "body": _d(
            r"""
            # 1) Scaffold from a curated template (see `rmtool preset templates` for all names).
            rmtool new --template {{template}} {{mod_id}} --dest {{mods_dir}}

            # 2) Re-run the static checker and explain any finding.
            rmtool check {{mods_dir}}/{{mod_id}}
            rmtool explain --check {{mods_dir}}/{{mod_id}}

            # 3) Build steps for compiled templates (rmtool new does not run build scripts):
            #    native / native-c:  cd {{mods_dir}}/{{mod_id}} && ./build.sh     (cc shared library)
            #    wasm   / wasm-c:    cd {{mods_dir}}/{{mod_id}} && ./build.sh     (clang --target=wasm32)
            #    wasm-rust:          cd {{mods_dir}}/{{mod_id}} && python build.py (cargo + wasm32 target)
            #    Then re-run `rmtool check {{mods_dir}}/{{mod_id}}`.
            """.rstrip()
        ),
        "notes": [
            "rmtool new --template NAME <mod-id> --dest DIR dispatches to upstream rmod_new.py for lua/native/wasm starters, or copies/re-writes an upstream Lua example or wasm-rust source; Lua examples and wasm-rust run rmod_check automatically.",
            "Optional flags: --name 'Display Name', --author 'Name', --description 'One line', --kind lua|native|wasm (alias to a simple template; must match --template for the compiled kinds), --relink PATH (or MHGUXX_RELINK / sibling checkout discovery).",
            "Lua templates need no build. native/native-c produce native.c + build.sh (cc -O2 -fPIC -shared -I<relink>/runtime) and wasm/wasm-c produce main.c + build.sh (clang --target=wasm32 ... -o <id>.wasm); build them before rmod_check. wasm-rust ships a cross-platform build.py and a prebuilt wasm.",
            "Install by copying the generated folder to <game>/runtime_mods/<mod-id>/ (drop-in auto-load; restart to pick up changes). Disable with a '# off: <mod-id>' line in runtime_mods/enabled.txt or the F1 Runtime Mods toggle.",
            "Template caveats live in `rmtool preset templates`: lua-content keeps the regdemo: namespace and icon at romfs/nativeNX/GUI/regdemo/icon.tex; lua-f1-page copies upstream f1-page, whose positional rm.setting_action(...) call is ignored by the current binding (convert it to rm.setting_action{...}, as in the ui-page preset, to get the F1 row).",
            "Local templates lua-provider / lua-consumer / lua-controller are generated by rmtool itself (no upstream example inputs): provider/consumer demonstrate [mod] provides = rm-example-lib + [dependencies] rm-example-lib = >=1.0.0 (create them as siblings, then deps/load-plan resolve the alias and order the provider first); lua-controller demonstrates rm.register_controller_v1(update, hud, monster_hook) and does NOT create a native monster (native monsters remain unsupported/hand-written).",
        ],
        "see": [
            "MHGUXX-Relink docs/RUNTIME-MODS-GUIDE.md section 0 (preparation, scaffolding, install)",
            "MHGUXX-Relink sdk/runtime-mod/rmod_new.py",
            "rmtool preset templates",
            "rmtool new --help",
        ],
    },
    {
        "id": "workflow-content-new",
        "title": "Generate item / armor / weapon content mods with rmtool content new",
        "category": "workflow",
        "summary": "Use rmtool content new --type item|armor|weapon with validated IDs/flags, then check/explain the generated mod.",
        "tags": ["workflow", "content", "builder", "rmtool content new", "item", "armor", "weapon"],
        "body": _d(
            r"""
            # Generate a Lua content mod into {{mods_dir}}/<mod-id>/ and run rmod_check.
            # Replace the example IDs/names below; IDs must not collide with vanilla, other mods or saves.

            # item: native item id 2991..65534
            rmtool content new {{mod_id}} --type item --id {{item_id}} --name "{{name}}" \
              --description "Custom item from {{mod_id}}" --dest {{mods_dir}}

            # armor: native armor id 1287..65535, part 0..4
            rmtool content new {{mod_id}}-armor --type armor --id {{armor_id}} --name "{{armor_name}}" \
              --part 0 --defense 12 --price 180 --model-id 1 --dest {{mods_dir}}

            # weapon: native weapon data_id 256..65535, kind gs|ls|sns|db|hammer|hh|lance|gl|sa|cb|ig|lbg|hbg|bow
            rmtool content new {{mod_id}}-weapon --type weapon --id {{data_id}} --name "{{weapon_name}}" \
              --weapon-kind gs --attack 82 --kire-type 1 --model-id 1 --price 180 --dest {{mods_dir}}

            # Validate each generated mod (content new already runs rmod_check):
            rmtool check {{mods_dir}}/{{mod_id}} {{mods_dir}}/{{mod_id}}-armor {{mods_dir}}/{{mod_id}}-weapon
            # (keep only the directories you actually generated)
            """.rstrip()
        ),
        "notes": [
            "Generated layout per mod: mod.ini (kind=lua, lua=main.lua), main.lua (mhgu.item/mhgu.equipment/mhgu.weapon declaration + mhgu.finalize()) and lib/ copies of upstream mhgu.lua/content.lua/registry.lua; content new runs rmod_check before returning.",
            "ID ranges enforced by the builder: item 2991..65534; armor 1287..65535 with --part 0..4, --model-id 0..65535, --price 0..999999, --defense 0..9999 (or a comma list per level), --shop/--no-shop; weapon data_id 256..65535 with --weapon-kind, --model-id, --price, --rarity 0..10, --attack 0..9999 (or comma list), --kire-type 0..255 (or comma list).",
            "Optional multi-level / localized parameters: weapon --attack 82,92 --kire-type 1,1 --kire-level 1,2 --slots 1,2 --affinity 5,10 --defense 0,4 (lists define levels; scalar values broadcast); armor --defense 12,20 for multiple levels; --name-locale LANG=TEXT and --description-locale LANG=TEXT (repeatable; en/es/zh/ko/ja/fr/de/ru) emit localized tables and make --name/--description optional when a locale entry is given.",
            "Other flags: --content-key (default <mod-id>:<type>), --mod-name, --author, --mod-description, --description, item --icon-type 0..255 / --rarity / --sell-price / --max-carry 1..99. Run `rmtool content new --help` for the full current flag set and defaults.",
            "Output directory is <dest>/<mod-id>; --dest defaults to the current directory. The mod id must match [A-Za-z0-9._-]{1,48} and directory names/ids must stay unique.",
            "Generated native rows need the GU content backend: verify `[rm] register_content <mod-id>: registered (rc=0)` in log.txt and back up saves before testing. The generated mods only cover item/armor/weapon declarations; style/quest/map/monster builders are not part of content new (use hand-written mhgu.* presets for those).",
        ],
        "see": [
            "MHGUXX-Relink docs/RUNTIME-MODS-API.md section 5.3.8 (native content rows)",
            "MHGUXX-Relink sdk/runtime-mod/lib/mhgu.lua (item/equipment/weapon native rows)",
            "rmtool content new --help",
            "rmtool preset show content-item-lua / content-armor-lua / content-weapon-lua",
        ],
    },
    {
        "id": "workflow-locale",
        "title": "Report and fill locales/*.ini with rmtool locale",
        "category": "workflow",
        "summary": "rmtool locale report then locale fill (dry-run first, --write/--create to apply), re-check with report.",
        "tags": ["workflow", "locale", "localization", "rmtool locale", "report", "fill", "locales"],
        "body": _d(
            r"""
            # 1) Compare locales/*.ini against the reference language (default en).
            rmtool locale report {{mod_dir}}
            rmtool locale report {{mod_dir}} --ref en --langs en,zh,ja,ko --json

            # 2) Dry-run: show which missing keys would be appended where (nothing is written).
            rmtool locale fill {{mod_dir}} --from en --to zh,ja,ko

            # 3) Apply: --write appends missing keys to existing files; --create also creates absent target files.
            rmtool locale fill {{mod_dir}} --from en --to zh,ja,ko --write --create

            # 4) Re-check: report should be OK; translate the appended `# TODO translate` values.
            rmtool locale report {{mod_dir}} --langs en,zh,ja,ko
            """.rstrip()
        ),
        "notes": [
            "Supported language codes: en, es, zh, ko, ja, fr, de, ru (same as upstream rmod_check). Files are locales/<lang>.ini with top-level key = value lines (default [mod] section), #/; comments and inline comments after whitespace.",
            "report shows per-language key counts plus missing / extra / empty / duplicate keys, parse errors, unknown languages and missing expected languages; it exits 1 when issues are found (0 clean, 2 fatal). --ref defaults to en; --langs lists the expected languages (e.g. en,zh,ja,ko); --json emits machine-readable output.",
            "fill only appends keys missing from the target language, using the reference language's values; it never overwrites existing keys or empty values and never removes extra keys. Default is dry-run: pass --write to modify files and --create to create absent target files; --to defaults to all present languages except the reference; --from defaults to en; --json for structured output.",
            "Keys used by F1 rows: label_key, help_key and choice_keys (settings), plus name for the localized mod title; rmod_check warns when a referenced key is missing from any present locale file. Run `rmtool check <mod-dir>` after filling.",
            "Review machine-filled values: appended entries are marked `# TODO translate`; update them by hand, then re-run report. Keep locale keys consistent with the keys referenced in main.lua.",
        ],
        "see": [
            "MHGUXX-Relink docs/RUNTIME-MODS-GUIDE.md section 2 (locales and F1 localization)",
            "MHGUXX-Relink sdk/runtime-mod/examples/hello-f1/locales/en.ini + zh.ini",
            "rmtool locale report --help / rmtool locale fill --help",
        ],
    },
    {
        "id": "workflow-pack-sign",
        "title": "Pack, sign and verify a mod archive with Ed25519 keys",
        "category": "workflow",
        "summary": "rmtool pack keygen -> pack --ed25519-key -> verify --ed25519-pub; optional signed index/install.",
        "tags": ["workflow", "pack", "sign", "ed25519", "keygen", "verify", "rmtool pack", "distribute"],
        "body": _d(
            r"""
            # 1) Generate an Ed25519 key pair: ed25519.key (private) + ed25519.pub (public).
            rmtool pack keygen --out {{key_dir}}

            # 2) Pack the mod directory (rmod_check + deterministic zip + rmod.pack.json hashes) and sign it.
            rmtool pack pack {{mod_dir}} -o {{archive}} --ed25519-key {{key_dir}}/ed25519.key

            # 3) Verify hashes/signature and re-run rmod_check on the unpacked content.
            rmtool pack verify {{archive}} --ed25519-pub {{key_dir}}/ed25519.pub
            """.rstrip()
        ),
        "notes": [
            "keygen writes ed25519.key (private PEM, chmod 600 on POSIX) and ed25519.pub; never ship the private key. Pass --ed25519-key <key_dir>/ed25519.key to `pack` to sign an archive, and --ed25519-pub <key_dir>/ed25519.pub to verify/index/install to check the signature. Ed25519 needs the Python 'cryptography' package; without it, the legacy HMAC flow still works via --key <secret-file> on pack/verify/index/install.",
            "rmtool pack passes the remaining arguments straight through to upstream rmod_pack.py while rmtool still consumes global options such as --relink (anywhere on the command line) and --ports. If Relink is not auto-discovered, use `rmtool --relink /path/to/MHGUXX-Relink pack ...` or set MHGUXX_RELINK; unknown options after `pack` are forwarded to rmod_pack.py and rejected there.",
            "Archive contents: every mod file stored under its relative path; rmod.pack.json records format 1, id/version/kind/api/game and per-file sha256; a signed archive adds rmod.pack.sig (ed25519:<base64>). pack runs rmod_check first; verify checks file hashes, the signature (when given the right key type) and rmod_check after unpacking.",
            "Optional repository flow: `rmtool pack index <repo-dir> -o <repo-dir>/index.json --ed25519-pub keys/ed25519.pub` verifies signed archives in <repo-dir> (skipping ones that fail) and writes index.json; `rmtool pack install <repo-dir>/index.json <mod-id> --dest runtime_mods --ed25519-pub keys/ed25519.pub` checks sha256/signature/rmod_check and unpacks (add --force to overwrite), refusing archives that fail verification.",
            "Unsigned archives are allowed with plain `pack`; `rmtool pack verify ARCHIVE` without any key then prints only `ok: ...` (no signature line). Supplying --ed25519-pub/--key for an unsigned archive fails with `archive is not signed`; use a matching key type or re-pack with a signature.",
        ],
        "see": [
            "MHGUXX-Relink docs/RUNTIME-MODS-API.md section 1.5 (pack/sign/verify/index/install)",
            "MHGUXX-Relink docs/RUNTIME-MODS-GUIDE.md section 11 (distribution tooling)",
            "MHGUXX-Relink sdk/runtime-mod/rmod_pack.py (pack/verify/keygen/index/install)",
            "rmtool pack --help (passes through to rmod_pack.py)",
        ],
    },
    {
        "id": "workflow-explain",
        "title": "Explain rmod_check errors and warnings with rmtool explain",
        "category": "workflow",
        "summary": "rmtool explain --check MOD_DIR runs the checker and maps each message to cause/fix/see; also query raw errors or list topics.",
        "tags": ["workflow", "explain", "diagnostics", "rmtool explain", "rmod_check", "errors"],
        "body": _d(
            r"""
            # Run the static checker and explain every error/warning (cause + fix + references).
            rmtool explain --check {{mod_dir}}

            # Machine-readable output: results[].errors/warnings[].topics; exit code follows check.
            rmtool explain --check {{mod_dir}} --json

            # Explain a raw message (e.g. copied from log.txt or rmod_check output) or list topics.
            rmtool explain "unknown event 'game.foo'"
            rmtool explain --list
            """.rstrip()
        ),
        "notes": [
            "rmtool explain --check MOD_DIR [MOD_DIR ...] runs upstream rmod_check.py, maps each error/warning to matching topics (strong matches first, up to a few per message) and prints the cause, fix and references; the exit code follows rmod_check (0 clean, 1 errors, 2 usage/fatal).",
            "Built-in topics cover the common failure classes: bad-game, bad-api, bad-version, bad-id, bad-kind, bad-section, bad-provides, bad-manifest, bad-entry, bad-wasm, bad-native, bad-lua, lua-unknown-api, locale, deps, deps-alias, deps-advisory, content, runtime-init, pack, audit-risk and not-found.",
            "Without --check, pass a raw error string (or a topic id) to get matching topics; `rmtool explain --list` prints all topic ids/titles; `--json` returns structured matches. An unknown query exits 2.",
            "explain itself is offline except for --check, which needs a MHGUXX-Relink checkout (auto-discovered, MHGUXX_RELINK, or --relink PATH). It never executes mod code.",
            "Typical loop: run `rmtool explain --check <mod-dir>`, fix the reported manifest/entry/locale/dependency issues, then re-run `rmtool check <mod-dir>`. For dependency graphs use `rmtool deps` and for runtime behavior see diagnostics-runtime.",
        ],
        "see": [
            "MHGUXX-Relink docs/RUNTIME-MODS-GUIDE.md section 14 (troubleshooting) and section 11 (rmod_check)",
            "rmtool explain --list",
            "rmtool explain --help",
        ],
    },
    {
        "id": "workflow-deps",
        "title": "Preflight dependencies, conflicts and load order with rmtool deps",
        "category": "workflow",
        "summary": "rmtool deps MOD_DIR or runtime_mods root: checks the six dependency/conflict/advisory sections, provides aliases, cycles and load order.",
        "tags": ["workflow", "deps", "dependencies", "semver", "conflicts", "advisories", "provides", "load_order", "rmtool deps"],
        "body": _d(
            r"""
            # Analyze one mod directory (siblings default to its parent directory).
            rmtool deps {{mod_dir}}

            # Analyze a whole runtime_mods root (all sibling mods + topological load order).
            rmtool deps {{mods_dir}}

            # Machine-readable report, or explicit siblings for a standalone mod directory.
            rmtool deps {{mods_dir}} --json
            rmtool deps {{mod_dir}} --siblings {{mods_dir}} --json

            # Preflight only the enabled selection (enabled.txt order/disable respected).
            rmtool load-plan {{mods_dir}}
            rmtool load-plan {{mods_dir}} --json
            """.rstrip()
        ),
        "notes": [
            "Reads [mod] (including provides = a, b aliases), [dependencies], [optional_dependencies], [conflicts], [recommends], [suggests], [soft_conflicts] and [load_order] (after/before) from each sibling's mod.ini. TARGET may be a single mod folder (siblings default to its parent) or a directory of sibling mods; --siblings DIR overrides the sibling scan root. The analyzer is purely local (no Relink checkout or game needed).",
            "Tiers follow the loader: [dependencies] hard required; [optional_dependencies] absent is fine, present must match; [conflicts] hard conflict; [recommends] / [suggests] / [soft_conflicts] are advisory only (recommends/suggests missing or mismatched and active soft conflicts are warnings; they never fail a load and never make deps/load-plan/release fail).",
            "provides aliases: exact mod id wins; only when no exact id exists does a name resolve to every sibling providing that alias. Required/optional is satisfied by any loadable matching provider; conflicts/soft_conflicts trigger on any matching provider; recommends/suggests are satisfied by any matching provider; after/before wait for all resolved targets. A same-target duplicate across the six sections is an error; alias self-references are errors for hard tiers and warnings for advisory tiers.",
            "Version ranges accept the documented/runtime grammar: bare exact versions (1.2.3), wildcards (1.2.x, 1.*), comparisons (>= > <= < = ==), ^ and ~, Maven intervals ([1.0.0,2.0.0), (1.0.0,2.0.0], [1.0.0]), comma/space = AND, || = OR, * = any, and -pre prereleases. It follows the docs/runtime loader (so bare exact versions and intervals are accepted even where upstream rmod_check.py is stricter).",
            "Checks and severities: missing/unsatisfied required dependency, conflicting peer, self-dependency, duplicate target and dependency/load-order/alias cycles are errors; optional dependencies that are missing/unsatisfied, load_order refs that are missing/invalid/self, present-but-invalid optional peers and advisory-tier findings are warnings. Cycles list participants and resolved edges, e.g. `dependency cycle: a -> b -> a (a requires b; b requires a)`; ordering mirrors the loader wait model so multi-provider aliases do not create false cycles.",
            "Exit codes: 0 = ok (no error-severity issue; advisories do not fail), 1 = errors (a valid --json report is still printed), 2 = fatal (missing target/siblings, no mods found, bad usage). JSON report keys: tool, command, target, siblings, ok, mods (with provides), aliases, edges, conflicts, soft_conflicts, advisories, load_order, order, cycles, issues, errors, warnings; alias-resolved entries add alias/providers; advisory issue codes are recommends-*/suggests-*/soft-conflict/peer-invalid. `rmtool load-plan --json` adds aliases/advisories and per-edge statuses (recommends/suggests/soft_conflicts included; advisories never fail the plan).",
            "Declare deps in mod.ini before testing in game: the loader fails a mod whose required dependency is missing/unsatisfied and F1 -> Runtime Mods -> Last error shows `requires ...`. `rmtool list --check <runtime_mods>` runs upstream rmod_list.py --check on the same manifests (advisories go to warnings; only hard problems fail); dependencies are never auto-installed.",
        ],
        "see": [
            "MHGUXX-Relink docs/RUNTIME-MODS-GUIDE.md section 8 (dependencies, load order, conflicts, tiers)",
            "MHGUXX-Relink docs/RUNTIME-MODS-API.md section 1 (manifest example with tiers/provides) + docs/evidence/2026-12-30-loader-deps-diagnostics.md",
            "MHGUXX-Relink sdk/runtime-mod/rmod_check.py + rmod_list.py (tier/alias/cycle rules)",
            "rmtool deps --help / rmtool load-plan --help",
        ],
    },
    {
        "id": "manifest-tiers-provides",
        "title": "mod.ini with dependency tiers, provides aliases and advisory declarations",
        "category": "workflow",
        "summary": "Copy-paste mod.ini skeleton for hard/optional/soft conflicts, recommends/suggests and [mod] provides aliases resolved by the loader and rmtool deps/load-plan.",
        "tags": ["workflow", "manifest", "mod.ini", "provides", "recommends", "suggests", "soft_conflicts", "dependencies", "load_order"],
        "body": _d(
            r"""
            # mod.ini skeleton: six dependency/conflict/advisory sections + provides aliases.
            # Exact mod ids always win; aliases resolve only when no exact id exists.
            [mod]
            id = {{mod_id}}
            name = {{mod_id}}
            version = 1.0.0
            kind = lua
            api = 1
            game = 1.4.0
            lua = main.lua
            provides = shared-ui, combat-core

            # Hard required: missing/invalid/mismatch => this mod does not load.
            [dependencies]
            base-lib = >=1.0.0, <2.0.0

            # Optional: absent is fine; if present it must match (and loads first).
            [optional_dependencies]
            extra-ui = >=1.0.0

            # Hard conflict: installed + matching range => this mod does not load.
            [conflicts]
            legacy-overhaul = >=1.0.0

            # Advisory only (warning; load continues): install/enable a provider or relax the range.
            [recommends]
            shared-ui = >=1.0.0

            # Hint-level advisory only; never fails a load.
            [suggests]
            damage-meter = *

            # Soft conflict: installed + matching range => warning only; load continues.
            [soft_conflicts]
            old-hud = >=1.0.0

            # Ordering against enabled mods/aliases (missing targets are ignored).
            [load_order]
            after = base-lib
            """.rstrip()
        ),
        "notes": [
            "Tiers (loader/runtime/rmod_check/rmtool deps contract): [dependencies] hard required; [optional_dependencies] absent OK, present must match; [conflicts] hard conflict; [recommends]/[suggests]/[soft_conflicts] advisory only. A target name may appear in only one of the six sections (duplicate => error).",
            "provides = a, b: comma/space-separated aliases ([A-Za-z0-9._-]{1,48}, max 16, unique, not the mod's own id). Aliases work in all six sections and [load_order] after/before. Exact mod id wins; otherwise every sibling providing the alias is a candidate. required/optional needs any matching loadable provider; conflicts/soft_conflicts trigger on any matching provider; after/before wait for all resolved targets. Aliases resolve against loadable providers only; invalid/disabled providers do not satisfy a dependency.",
            "Cycles: pending participants + resolved edges are reported (e.g. `dependency cycle: a -> b -> a (a requires b; b requires a)`); a second provider depending back on the dependent does not create a false cycle while another matching provider can load first. Startup/F1 diagnostics list failed mods with fix hints and advisory rows (`runtime_mods summary: ... advisory`).",
            "Verify offline with `rmtool check MOD_DIR` (upstream rmod_check.py), `rmtool list --check MODS_DIR` (rmod_list.py; advisories are warnings, exit 1 only on hard problems), `rmtool deps MOD_DIR` / `rmtool load-plan MODS_DIR`. `rmtool release MOD_DIR --report-only` records deps issues/advisories.",
            "Aliases are a dependency-resolution feature, not a package manager: nothing is auto-installed; ship or document the provider mods (or use distinct content IDs to avoid runtime content conflicts).",
        ],
        "see": [
            "MHGUXX-Relink sdk/runtime-mod/mod.ini.example",
            "MHGUXX-Relink docs/RUNTIME-MODS-GUIDE.md section 8 (依赖、加载顺序与冲突管理)",
            "MHGUXX-Relink docs/evidence/2026-12-30-loader-deps-diagnostics.md",
            "rmtool preset show workflow-deps",
        ],
    },
    {
        "id": "workflow-run-in-game",
        "title": "Install, launch and verify a mod in Relink",
        "category": "workflow",
        "summary": "Copy the mod to <game>/runtime_mods/<id>, launch, check log.txt for [rm] lines and F1 -> Mods -> Runtime Mods.",
        "tags": ["workflow", "install", "launch", "log.txt", "runtime_mods", "F1", "verification"],
        "body": _d(
            r"""
            # 1) Static preflight before touching the game.
            rmtool check {{mod_dir}}
            rmtool explain --check {{mod_dir}}

            # 2) Install: copy the mod folder to <game>/runtime_mods/<mod-id>/.
            #    The folder name must equal the mod id in mod.ini. Drop-in mods load automatically
            #    on the next launch; enabled.txt is optional and only controls order / disabling:
            #      {{mod_id}}          # plain id line: ordering only
            #      # off: {{mod_id}}   # disabled (the F1 panel writes this form too)
            #    Back up the save directory before testing content/weapon/style mods.

            # 3) Launch Relink, then inspect <game>/log.txt (and F1 -> Mods -> Runtime Mods):
            #    [rm] loaded {{mod_id}} ... kind=lua|native|wasm     mod initialized
            #    [rm:{{mod_id}}] ...                                 rm.log() lines (500-char cap per message)
            #    [rm] register_content {{mod_id}}: registered (rc=0)  native content batch accepted
            #    [rm] crash attributed to native runtime mod ...     native crash -> exit code 25
            #    F1 -> Mods -> Runtime Mods: load order, per-mod settings, dependency status,
            #    conflicts, last error; `* Restart required` after enable/disable/dependency edits.
            """.rstrip()
        ),
        "notes": [
            "drop-in loading: put the trusted folder under <game>/runtime_mods/<id>/ and restart; no enabled.txt edit is required. Delete the folder to uninstall; stale enabled.txt lines are ignored. Use '# off: <id>' (or the F1 toggle) to disable, then restart.",
            "RM mods are trusted code (no sandbox). Lua/WASM errors are isolated and 3 errors in one mod disable its hooks/events/panels until restart; a native crash is attributed in log.txt and exits with code 25.",
            "Native content rows must show [rm] register_content <id>: registered (rc=0); on rejection inspect [gu] lines (rc=1 argument/thread/hook error, rc=2 parse/registration failure, 4294967295 not delivered) and back up/restore saves.",
            "The Workbench Run tab automates the same loop: install selected mod -> <game>/runtime_mods/<id>, launch Relink detached, tail the log and highlight errors; it never edits saves.",
            "If the mod shows Failed or does not load, run `rmtool explain --check <mod-dir>` and see the diagnostics-runtime preset; also check that the dependency declarations pass `rmtool deps`.",
        ],
        "see": [
            "MHGUXX-Relink docs/RUNTIME-MODS-GUIDE.md section 0 (install and first run) + section 14 (troubleshooting)",
            "MHGUXX-Relink docs/RUNTIME-MODS-API.md section 1 (trust model, manifest, native batch results)",
            "MHGUXX-Relink sdk/runtime-mod/README.md (F1 Runtime Mods panel, enabled.txt)",
            "rmtool preset show diagnostics-runtime",
        ],
    },
    # ------------------------------------------------------------------ diagnostics
    {
        "id": "diagnostics-check",
        "title": "Offline diagnostic sweep: check, explain, inspect, audit, deps",
        "category": "diagnostics",
        "summary": "Run doctor/info/check/explain/inspect/audit/deps to triage a mod before launching the game.",
        "tags": ["diagnostics", "check", "explain", "inspect", "audit", "deps", "troubleshooting", "offline"],
        "body": _d(
            r"""
            # Environment + Relink checkout/tooling
            rmtool doctor
            rmtool info

            # Static correctness: manifest, entry, dependencies, locale keys, WASM/Native artifacts
            rmtool check {{mod_dir}}
            rmtool check --json {{mod_dir}}
            rmtool explain --check {{mod_dir}}

            # Deeper read-only views
            rmtool inspect {{mod_dir}} --json      # manifest + Lua/WASM/Native/AOT artifact inspection
            rmtool audit {{mod_dir}} --json        # risk/audit report (risk, hits, files)
            rmtool deps {{mod_dir}} --json         # dependency/conflict/load-order graph
            """.rstrip()
        ),
        "notes": [
            "check delegates to upstream rmod_check.py and returns 0 clean / 1 errors / 2 usage; --json wraps parsed errors/warnings per target plus raw stdout/stderr. explain --check maps each finding to cause/fix topics; inspect never executes the mod and checks WASM imports/exports, Native format and rmod_init, and AOT presence.",
            "Common findings and where to look: bad-manifest/bad-entry (missing/garbled mod.ini or entry file), bad-game/bad-api (must be game = 1.4.0, api = 1), bad-id (id must equal folder name), bad-wasm/bad-native (artifact magic/imports/exports), lua-unknown-api/locale (warnings; fix API names or add locale keys), deps (missing/unsatisfied/conflict/cycle), audit-risk (rmod_audit risk level).",
            "audit --json reports risk/hits/files and is advisory (not a correctness gate); inspect --json is the quickest way to confirm a compiled native/wasm artifact actually exports rmod_init and imports only known rm_* symbols.",
            "deps is the offline preflight for [dependencies]/[optional_dependencies]/[conflicts]/[load_order]; `rmtool list --check <runtime_mods>` runs upstream rmod_list.py --check on installed mods.",
            "No command here launches the game or edits saves; after fixing issues, install and run the mod (workflow-run-in-game) and use diagnostics-runtime for runtime log/F1 triage.",
        ],
        "see": [
            "MHGUXX-Relink docs/RUNTIME-MODS-GUIDE.md section 11 (checking) + section 14 (troubleshooting)",
            "rmtool explain --list",
            "rmtool check --help / inspect --help / audit --help",
        ],
    },
    {
        "id": "diagnostics-runtime",
        "title": "Runtime triage: log.txt lines, F1 Runtime Mods panel, error budgets",
        "category": "diagnostics",
        "summary": "Where to look when a mod loads, fails or misbehaves in game: [rm] log patterns, F1 panel, 3-error disable, exit 25.",
        "tags": ["diagnostics", "runtime", "log.txt", "F1", "errors", "conflicts", "crash", "troubleshooting"],
        "body": _d(
            r"""
            # 1) Game log: <game>/log.txt — search for [rm] and [rm:{{mod_id}}].
            #    [rm] loaded {{mod_id}} ... kind=lua|native|wasm     loaded OK
            #    [rm:{{mod_id}}] ...                                rm.log() output (500-char cap per message)
            #    [rm] register_content {{mod_id}}: registered (rc=0)  native content batch accepted
            #    [rm] crash attributed to native runtime mod ...     native crash (process exit code 25)
            #    [gu] ...                                            GU backend rejections (rc=1/2/4294967295)
            #
            # 2) F1 -> Mods -> Runtime Mods: installed mods, real load order, per-mod settings,
            #    dependency status, conflicts (REPLACE / AROUND short-circuit / patch / hook-write),
            #    last error; `* Restart required` after enable/disable/dependency changes.
            #
            # 3) Isolate the mod offline, then retry.
            rmtool explain --check {{mod_dir}}
            rmtool check {{mod_dir}}
            """.rstrip()
        ),
        "notes": [
            "A mod that fails to load shows Failed + Last error in F1 and a [rm] error line in log.txt (bad manifest, missing entry, missing/unsatisfied dependency, bad WASM/Native artifact). Fix offline with rmtool explain --check <mod-dir>; note that `* Restart required` means config/enable/dependency edits only apply after a restart.",
            "Hook symptoms: hooks not firing -> wrong point/address or game.hit without real combat contacts; modifications not applied -> call_set_arg must run BEFORE rm.call_next in AROUND/BEFORE, and AROUND must call rm.call_next exactly once; 3 callback errors disable that mod's hooks/events/panels until restart (check log + Last error).",
            "Conflict lines: REPLACE taken by another mod, AROUND short-circuit (RM_CONFLICT_SHORT_CIRCUIT), patch byte conflicts, hook-write conflicts (different absolute writes last-wins; prefer read-modify-write). Inspect F1 -> Mods -> Runtime Mods -> Mod conflicts and align priorities/load order.",
            "Settings: F1 Y saves; values live in runtime_mods/<id>/config.ini (key = value), so `key` vs `id` mixups show up as defaults not changing; action rows never persist. Panels/HUD: an error in the draw callback disables UI; keep callbacks fast and check the log.",
            "Native crashes are attributed to the mod in log.txt and exit with code 25; Lua/WASM errors do not kill the process. `MHGU_INTERP_STATS=1` helps when instruction-level hooks make a function slow. Always back up saves before content/weapon/style tests and never share saves with custom IDs.",
        ],
        "see": [
            "MHGUXX-Relink docs/RUNTIME-MODS-GUIDE.md section 14 (troubleshooting table) + section 12 (performance/limits)",
            "MHGUXX-Relink docs/RUNTIME-MODS-API.md section 1 (errors, debugging, pack) + section 5.3.8 (native batch results)",
            "MHGUXX-Relink sdk/runtime-mod/README.md (F1 Runtime Mods panel, conflicts)",
            "rmtool preset show workflow-run-in-game",
        ],
    },
)


# --------------------------------------------------------------------------- templates

_TEMPLATE_COMMAND = "rmtool new --template {name} <mod-id> --dest runtime_mods"

#: Curated gallery metadata for every starter in ``templates.TEMPLATES``.
#: ``kind`` is the backend (lua/native/wasm), ``language`` is the starter source
#: language (lua/c/rust); descriptions match what the template copies/generates.
_TEMPLATE_GALLERY: dict[str, dict[str, str]] = {
    "lua": {
        "kind": "lua",
        "language": "lua",
        "description": (
            "Upstream rmod_new.py --kind lua starter: mod.ini + main.lua with an F1 'enabled' toggle, "
            "a game.hit AROUND hook that increments the result and a small rm.ui_panel; rmod_check runs automatically."
        ),
    },
    "lua-hello": {
        "kind": "lua",
        "language": "lua",
        "description": (
            "Alias of the 'lua' template: the same upstream rmod_new.py --kind lua hello starter "
            "(F1 toggle + game.hit AROUND hook + rm.ui_panel, auto rmod_check); use it when you prefer a hello-world name."
        ),
    },
    "native": {
        "kind": "native",
        "language": "c",
        "description": (
            "Upstream rmod_new.py --kind native starter: mod.ini, native.c (rmod_init with an F1 toggle; ABI v17/v18 in runtime/mod_native.h) "
            "and build.sh (cc -O2 -fPIC -shared); build the shared library with ./build.sh, then run rmod_check (desktop Linux/Windows only)."
        ),
    },
    "native-c": {
        "kind": "native",
        "language": "c",
        "description": (
            "Alias of the 'native' template: same upstream rmod_new.py --kind native C starter "
            "(native.c + build.sh; native ABI v17/v18 in runtime/mod_native.h); build first, then rmod_check."
        ),
    },
    "wasm": {
        "kind": "wasm",
        "language": "c",
        "description": (
            "Upstream rmod_new.py --kind wasm starter: mod.ini, freestanding C main.c (rmod_init + on_hit hook; ABI in "
            "sdk/runtime-mod/wasm/rmod_wasm.h) and build.sh (clang --target=wasm32 ... -o <id>.wasm); build, then rmod_check."
        ),
    },
    "wasm-c": {
        "kind": "wasm",
        "language": "c",
        "description": (
            "Alias of the 'wasm' template: same upstream rmod_new.py --kind wasm C starter "
            "(freestanding main.c + build.sh producing <id>.wasm); build with ./build.sh, then rmod_check."
        ),
    },
    "lua-f1": {
        "kind": "lua",
        "language": "lua",
        "description": (
            "Copies upstream examples/hello-f1 and rewrites mod.ini/README: two F1 rows (setting_bool + setting_choice with "
            "label_key/help_key/choice_keys), host.frame and host.settings_save events, and locales/en.ini + locales/zh.ini "
            "(locale values keep the upstream example text, e.g. name = Hello F1; translate as needed); rmod_check runs automatically."
        ),
    },
    "lua-f1-page": {
        "kind": "lua",
        "language": "lua",
        "description": (
            "Copies upstream examples/f1-page and rewrites mod.ini/README: an F1 action row opens an rm.ui_page full-page view "
            "(texture, text, progress bar, Close button); the demo also auto-opens once on the first game.update. "
            "Caveat: the upstream example calls positional rm.setting_action(...), which the current Lua binding ignores "
            "(table descriptor required); convert it to rm.setting_action{ id=..., page=..., label=..., help=..., fn=... } "
            "if the F1 row does not appear (see the ui-page preset)."
        ),
    },
    "lua-ui": {
        "kind": "lua",
        "language": "lua",
        "description": (
            "Copies upstream examples/ui-panel and rewrites mod.ini/README: minimal overlay rm.ui_panel with fixed text, "
            "a click counter and an rm.ui_button -> rm.notify action; rmod_check runs automatically."
        ),
    },
    "lua-events": {
        "kind": "lua",
        "language": "lua",
        "description": (
            "Copies upstream examples/game-events and rewrites mod.ini/README: subscribes to game.hit and host.frame events "
            "and wraps game.update with an AROUND hook; rmod_check runs automatically."
        ),
    },
    "lua-hit-logger": {
        "kind": "lua",
        "language": "lua",
        "description": (
            "Copies upstream examples/hit-logger and rewrites mod.ini/README: three game.hit hooks (BEFORE, AROUND at priority -10, "
            "AFTER) that log the first calls and their r0/r1/r2 arguments; rmod_check runs automatically."
        ),
    },
    "lua-content": {
        "kind": "lua",
        "language": "lua",
        "description": (
            "Copies upstream examples/regdemo (lib/mhgu.lua registry demo) and rewrites mod.ini/README: declarative style with "
            "gauge HUD, Pad X command and callbacks; custom long sword 0x7f31 with stats, icon, style binding and obtain metadata; "
            "F1 setting; auto-equips then unequips on game.update. Note: main.lua keeps the regdemo: namespace and the icon TEX "
            "stays at romfs/nativeNX/GUI/regdemo/icon.tex (only mod.ini/README are rewritten); rmod_check runs automatically."
        ),
    },
    "lua-weapon": {
        "kind": "lua",
        "language": "lua",
        "description": (
            "Copies upstream examples/mod-weapon and rewrites mod.ini/README: hand-written lib/content.lua custom weapon 0x7f01 "
            "(cloned from base id 1 via a game.equip.lookup override + managed equip patch), assets/blade.png panel/page UI, "
            "F1 action rows (table form) and diagnostics; rmod_check runs automatically."
        ),
    },
    "wasm-rust": {
        "kind": "wasm",
        "language": "rust",
        "description": (
            "Copies upstream examples/wasm-rust (#![no_std], no external crates, imports from module 'rm') and rewrites "
            "Cargo.toml crate name, mod.ini id/name/wasm and the prebuilt wasm for the requested mod id; adds a cross-platform "
            "build.py (cargo build --release --target wasm32-unknown-unknown); rmod_check runs automatically."
        ),
    },
    "lua-provider": {
        "kind": "lua",
        "language": "lua",
        "description": (
            "Local provider starter generated by rmtool (no upstream example files): mod.ini sets [mod] provides = rm-example-lib, "
            "main.lua publishes a small shared record with rm.shared_set and logs on load, locales/en.ini + locales/zh.ini, README "
            "explaining the alias contract, renaming and the paired lua-consumer template; rmod_check runs automatically (0/0 alone)."
        ),
    },
    "lua-consumer": {
        "kind": "lua",
        "language": "lua",
        "description": (
            "Local consumer starter generated by rmtool: mod.ini declares [dependencies] rm-example-lib = >=1.0.0 matching the "
            "lua-provider alias, main.lua reads the shared record with rm.shared_get and polls host.frame for up to 60 frames if the "
            "provider publishes late, locales/en.ini + locales/zh.ini, README; rmod_check runs automatically (0 errors / 1 expected "
            "warning alone, 0/0 with the sibling provider); sibling deps/load-plan resolve the alias and order provider before consumer."
        ),
    },
    "lua-controller": {
        "kind": "lua",
        "language": "lua",
        "description": (
            "Local independent controller starter generated by rmtool: valid Lua RM general controller V1 using "
            "rm.register_controller_v1(update, hud, monster_hook) with a no-op update/HUD counter and an optional commented "
            "monster_overrides subscription; does not create a native monster; native equivalent rm_native_register_controller_v1; "
            "rmod_check runs automatically (0/0)."
        ),
    },
}


# --------------------------------------------------------------------------- lookups

_PRESET_BY_ID: dict[str, dict[str, Any]] = {}
for _def in _PRESET_DEFS:
    _pid = _def["id"]
    if _pid in _PRESET_BY_ID:  # pragma: no cover - curation error guard
        raise RuntimeError(f"duplicate preset id in rmtool/presets.py: {_pid}")
    if _def["category"] not in CATEGORIES:  # pragma: no cover - curation error guard
        raise RuntimeError(f"preset {_pid} has unknown category {_def['category']!r}")
    _PRESET_BY_ID[_pid] = _def


def _check_name(value: Any, what: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise PresetError(f"{what} id must be a non-empty string")
    return value.strip()


def _normalise_values(values: Mapping[str, str] | None) -> dict[str, str]:
    if values is None:
        return {}
    if not isinstance(values, Mapping):
        raise PresetError("values must be a mapping of placeholder name to string")
    out: dict[str, str] = {}
    for key, value in values.items():
        if not isinstance(key, str) or not key:
            raise PresetError(f"placeholder name must be a non-empty string: {key!r}")
        if not isinstance(value, str):
            raise PresetError(f"value for placeholder '{key}' must be a string: {value!r}")
        out[key] = value
    return out


def _placeholders_in(text: str) -> list[str]:
    return sorted(set(_PLACEHOLDER_RE.findall(text)))


def _substitute(text: str, values: Mapping[str, str]) -> str:
    if not values:
        return text
    return _PLACEHOLDER_RE.sub(lambda match: values.get(match.group(1), match.group(0)), text)


def list_presets() -> list[dict[str, Any]]:
    """Return preset metadata in stable category/id order.

    Each entry is ``{id, title, category, summary, tags}``; ids are unique.
    """
    return [
        {
            "id": preset["id"],
            "title": preset["title"],
            "category": preset["category"],
            "summary": preset["summary"],
            "tags": list(preset["tags"]),
        }
        for preset in _PRESET_DEFS
    ]


def get_preset(preset_id: str, values: Mapping[str, str] | None = None) -> dict[str, Any]:
    """Return one preset with ``{{key}}`` placeholders in ``body`` substituted.

    Unknown ids raise :class:`PresetError`.  ``values`` maps placeholder names
    to strings; supplied keys are replaced, unsupplied placeholders stay as-is.
    ``placeholders`` always lists the keys the body template supports.
    """
    key = _check_name(preset_id, "preset")
    preset = _PRESET_BY_ID.get(key)
    if preset is None:
        raise PresetError(f"unknown preset '{preset_id}'; run `rmtool preset list` to see available presets")
    vals = _normalise_values(values)
    body = _substitute(preset["body"], vals)
    return {
        "id": preset["id"],
        "title": preset["title"],
        "category": preset["category"],
        "summary": preset["summary"],
        "body": body,
        "notes": list(preset["notes"]),
        "see": list(preset["see"]),
        "placeholders": _placeholders_in(preset["body"]),
    }


def render_preset(preset_id: str, values: Mapping[str, str] | None = None) -> str:
    """Return only the rendered template body for ``preset_id``."""
    return get_preset(preset_id, values)["body"]


def _template_entry(name: str) -> dict[str, str]:
    spec = _TEMPLATE_GALLERY.get(name)
    if spec is None or name not in templates_mod.TEMPLATES:
        raise PresetError(
            f"unknown template '{name}'; run `rmtool preset templates` to see available templates"
        )
    return {
        "name": name,
        "kind": spec["kind"],
        "language": spec["language"],
        "description": spec["description"],
        "command": _TEMPLATE_COMMAND.format(name=name),
    }


def list_templates() -> list[dict[str, str]]:
    """Return the template gallery for every name in ``templates.TEMPLATES``.

    Each entry is ``{name, kind, language, description, command}`` in the same
    order as :data:`rmtool.templates.TEMPLATES`.
    """
    return [_template_entry(name) for name in templates_mod.TEMPLATES]


def get_template(name: str) -> dict[str, str]:
    """Return one template gallery entry; unknown names raise :class:`PresetError`."""
    key = _check_name(name, "template")
    return _template_entry(key)


# --------------------------------------------------------------------------- human formatters (for CLI)


def format_preset_list(presets: list[dict[str, Any]] | None = None) -> str:
    """Render a grouped human-readable preset list (``rmtool preset list``)."""
    items = list_presets() if presets is None else [dict(item) for item in presets]
    grouped: dict[str, list[dict[str, Any]]] = {}
    for item in items:
        grouped.setdefault(str(item.get("category", "other")), []).append(item)
    lines = [
        f"rmtool presets ({len(items)}) - use: rmtool preset show ID [--var key=value ...]",
    ]
    order = [*CATEGORIES, *sorted(cat for cat in grouped if cat not in CATEGORIES)]
    for category in order:
        group = grouped.get(category)
        if not group:
            continue
        lines.append("")
        lines.append(f"{category}:")
        width = max(len(str(item.get("id", ""))) for item in group)
        for item in group:
            lines.append(
                f"  {str(item.get('id', '')):<{width}}  {item.get('title', '')} - {item.get('summary', '')}"
            )
            tags = item.get("tags") or []
            if tags:
                lines.append(f"  {'':<{width}}  tags: {', '.join(str(tag) for tag in tags)}")
    return "\n".join(lines)


def _coerce_preset_dict(preset: Mapping[str, Any], values: dict[str, str]) -> dict[str, Any]:
    if "body" not in preset:
        if "id" not in preset:
            raise PresetError("preset mapping needs 'id' or 'body'")
        return get_preset(str(preset["id"]), values or None)
    raw_body = str(preset.get("body", ""))
    body = _substitute(raw_body, values)
    return {
        "id": str(preset.get("id", "")),
        "title": str(preset.get("title", "")),
        "category": str(preset.get("category", "")),
        "summary": str(preset.get("summary", "")),
        "body": body,
        "notes": [str(note) for note in (preset.get("notes") or [])],
        "see": [str(ref) for ref in (preset.get("see") or [])],
        "placeholders": list(preset.get("placeholders") or _placeholders_in(raw_body)),
        "tags": list(preset.get("tags") or []),
    }


def format_preset(preset: dict[str, Any] | str, values: Mapping[str, str] | None = None) -> str:
    """Render one preset (id or dict from :func:`get_preset`) for terminal output.

    When ``preset`` is a dict, optional ``values`` fill any placeholders still
    present in its ``body``; notes/see are shown verbatim.  Unfilled
    placeholders are listed at the end with the matching ``--var`` hint.
    """
    vals = _normalise_values(values)
    if isinstance(preset, str):
        data = get_preset(preset, vals or None)
    elif isinstance(preset, Mapping):
        data = _coerce_preset_dict(preset, vals)
    else:
        raise PresetError("preset must be a preset id or a preset mapping")
    lines = [f"[{data['category']}] {data['id']} - {data['title']}"]
    if data["summary"]:
        lines.append(data["summary"])
    tags = data.get("tags") or []
    if tags:
        lines.append("tags: " + ", ".join(str(tag) for tag in tags))
    lines.append("")
    lines.append(data["body"].rstrip("\n"))
    if data["notes"]:
        lines.append("")
        lines.append("Notes:")
        lines.extend(f"- {note}" for note in data["notes"])
    if data["see"]:
        lines.append("")
        lines.append("See:")
        lines.extend(f"- {ref}" for ref in data["see"])
    remaining = _placeholders_in(data["body"])
    if remaining:
        lines.append("")
        lines.append("Placeholders: " + ", ".join(remaining))
        var_args = " ".join(f"--var {name}=<value>" for name in remaining)
        lines.append(f"Fill: rmtool preset show {data['id'] or 'ID'} {var_args}")
    return "\n".join(lines)


def format_templates(templates: list[dict[str, Any]] | None = None) -> str:
    """Render the template gallery for terminal output (``rmtool preset templates``)."""
    items = list_templates() if templates is None else [dict(item) for item in templates]
    lines = [
        f"rmtool templates ({len(items)}) - command form: rmtool new --template NAME <mod-id> --dest runtime_mods",
    ]
    for item in items:
        lines.append("")
        lines.append(f"  {item.get('name', '')}  [kind={item.get('kind', '')}, language={item.get('language', '')}]")
        lines.append(f"    {item.get('description', '')}")
        lines.append(f"    command: {item.get('command', '')}")
    return "\n".join(lines)
