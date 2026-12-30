"""Content-batch builders for RM API mods (M3).

Generates a complete Lua content mod from a validated set of parameters:
``mod.ini``, ``main.lua`` (using the upstream ``mhgu`` helper library), the
required ``lib/{content,registry,mhgu}.lua`` files copied from the Relink SDK,
and a README.  The generated mod is checked with upstream ``rmod_check.py``.

Capabilities
------------
* ``item`` / ``armor`` / ``weapon`` declarations built on the upstream
  ``mhgu.item`` / ``mhgu.equipment`` / ``mhgu.weapon`` helpers.
* Static ``style`` declarations built on the upstream ``mhgu.style`` helper:
  localized name/description, native GU base style (``guild``, ``striker``,
  ``alchemy``, ``aerial``, ``adept``, ``valor`` or 0..5), allowed hunter kinds
  (all 14 builder aliases or numeric 7..21), optional ``art_slots`` (0..3),
  ``arts`` (Hunter Art IDs 0..65535) and global ``style_id`` (10..65535).
  Styles have no native integer row ID; the default content key is
  ``<mod-id-lower>:style``.  This is the static (non-``custom``) style slice:
  no native style rows, moves, controllers, gauge HUD or Lua callbacks.
* ``custom=true`` style declarations (``--type style --custom`` / batch
  ``{"type": "style", "custom": true, ...}``) built on the upstream native
  style path: explicit global ``style_id`` (10..65535), a Relink controller
  (``stock``, ``swap_x_a`` or ``registered`` + ``controller_input``), exactly
  one hunter ``kinds`` entry (7..21, excluding unused class 5 / kind 12),
  required ``art_slots`` (0..3), an optional allowed-arts filter (1..190,
  unique), ``motion_banks`` (private LMT paths), ``sync`` (1..3, needs moves),
  structured ``moves`` (including hits, sweeps, projectiles, branches, air
  moves and art-cancel windows) and ``hunter_arts``.  Field and graph rules
  mirror ``mhgu.lua`` ``validate_style`` / ``native_batch`` plus the GU
  backend ``custom::validate`` / ``Binding::valid`` / sweep / projectile
  validators so the generated native batch is accepted offline.  The builder
  requires ``style_id`` and ``art_slots`` explicitly because ``mhgu.lua``
  refuses to auto-allocate ``style_id`` for a native style row; a
  ``registered`` controller emits both the ``styles`` and ``controllers``
  native rows atomically through ``mhgu.finalize()``.
* Metadata-only ``quest`` / ``map`` / ``monster`` / ``recipe`` declarations
  (``--type quest|map|monster|recipe``, batch entries without ``native``):
  emit ``mhgu.quest`` / ``mhgu.map`` / ``mhgu.monster`` / ``mhgu.recipe``
  metadata accepted by ``validate_extras`` / ``validate_meta_fields``:
  optional localized name/description, optional ``content_id``
  (0x100..0xffff), the ``META_NUM``/``META_STR`` catalog fields, and for
  recipes the required ``kind`` (``shop``/``forge``/``upgrade``/``derive``)
  plus optional ``target``/``item``/``price``/``materials``.  These entries
  claim catalog IDs and export ``rm.content_meta`` only; they do **not**
  register playable quests/maps/monsters/recipes (native rows are required).
* Native row ``map`` and ``quest`` declarations (``--native`` /
  batch ``"native": {...}``): emit ``mhgu.map(..., {native={id,areas,names?}})` and
  ``mhgu.quest(..., {native={quest_id,category,star,group,unlock,...}})``
  rows in the ``maps`` / ``quests`` native batch.  Fields and ranges mirror
  ``mhgu.lua`` ``native_batch``, the GU backend ``Map`` / ``JsonQuest``
  validators and ``tests/forge_rows.lua``.  Native ``recipe`` rows (batch
  only, ``"native": {"kind": ..., "target": ...}`) emit
  ``mhgu.recipe(..., {native=true, ...})`` into a native weapon declared in
  the same mod (``native`` gunsmith shop/forge/upgrade/derive).  Native
  monster rows are intentionally not emitted (see the limits below).
* Native ``amulet`` bundles (``--type amulet --amulet-file FILE`` / batch
  ``{"type": "amulet", "native": {...}}``): emit one raw ``amulets`` object
  (``tiers`` + ``skill_pools`` + ``slot_pools``) through
  ``mhgu.native_rows({ amulets = {...} })``.  Field/range rules mirror
  ``runtime/gu/src/equipment/manifest.rs`` (``AmuletsSectionJson`` &
  friends) and ``runtime/gu/bindings/src/amulet.rs``: tier id 11..255 (0..10
  reserved for built-in GU tiers), price u32, rarity u8, required name and
  details; skill pools 0..7 with ``skill_type`` u16 and i8
  ``min_value``/``max_value`` (builder also requires ``min <= max``); slot
  pools 0..3 with exactly four probabilities 0..255 summing <= 100.  Multiple
  batch ``amulet`` entries are merged into one ``amulets`` object (one per
  batch, as ``mhgu.lua`` requires) and duplicate tier IDs are rejected.
* RM content presets (``--type effect_preset|trait_preset`` /
  batch ``{"type": "effect_preset", "template": ..., "params": {...}}``):
  emit one named entry in the native ``effect_presets``/``trait_presets`` map
  through ``mhgu.native_rows``.  Each preset stores only
  ``{template|preset, params?}``; the content key IS the preset name.
  ``mhgu:*`` template names are checked against the backend's builtin
  template set (``runtime/gu/src/equipment/{effects,traits}/builtin.rs``),
  non-builtin providers pass through, and preset chains are checked for
  cycles / max depth 8 / cross-store references.  ``params`` mirrors
  ``mhgu.lua`` ``native_json`` limits (no null, no empty objects, numbers
  within +-4294967295, table depth < 16).  Presets are registered, not
  applied: bind them from armor ``effects``/``traits`` (same or another mod)
  or hand-written equipment rows.
* Armor and native weapon ``effects`` / ``traits`` bindings
  (``--effects``/``--traits`` or batch ``"effects": [...]``/``"traits": [...]``):
  emitted as ``EffectBindingJson`` arrays inside the native ``armor`` row or,
  for native weapons, on a raw ``weapons`` batch group row emitted through
  ``mhgu.native_rows({ weapons = { { weapon = <class>, equipments = { ... } } } })``.
  Raw weapon rows are required because upstream ``mhgu.weapon`` rejects
  ``effects``/``traits`` (``WEAPON_FIELDS``/``native_batch`` do not expose
  them); the builder mirrors ``native_batch``'s native mapping
  (``kire_type`` -> ``sharpness_type``, ``kire_level`` -> ``sharpness_level``,
  optional ``slots``/``affinity``/``defense``, ``name``/``details`` resolved
  like ``text()``) plus the inline ``weapon_piece`` claim/``content_meta``
  side effects.  Bare strings in ``effects`` are preset references
  (``BindingRef::Preset``); bare strings in ``traits`` use the backend Auto
  shorthand (trait preset first, then template name).  Detailed
  ``{template|preset, params?}`` objects are emitted as provided.
  ``item`` bindings are rejected: the GU item manifest has no
  ``effects``/``traits`` fields and items are not equipment binding targets.
* Custom offline towns (``--type town`` / batch ``{"type": "town", ...}``):
  emit a Lua mod that submits GU's ``towns`` batch directly through
  ``rm.register_content`` (all town entries are merged into one JSON batch;
  town-only mods do not bundle or load ``mhgu.lua``).  Field rules mirror
  ``runtime/gu/src/town.rs`` (``Manifest`` with ``deny_unknown_fields`` and
  ``prepare``) plus ``runtime/runtime_mod.c`` ``rm_host_town_key``: local
  ``key`` 1..31 bytes of ``[a-z0-9_-]`` (the host qualifies it to
  ``<mod_id>/<key>``, under 96 bytes), nonblank UTF-8 ``name`` up to 79 bytes
  without control characters, ``carrier`` 1..4, optional boolean ``npc``;
  duplicate town keys in the batch are rejected.  No content key, catalog
  ``content_id`` or ``content_meta`` is emitted (the host assigns a
  per-session slot).  Private archives
  (``romfs/nativeNX/arc/rtown/<mod_id>/<key>/v.arc``,
  ``a00.arc`` and optional ``npc.arc``) are author-provided: the builder never
  creates or copies ARC files, the generated README documents the exact paths,
  and optional ``--assets-dir``/``assets_dir`` only pre-checks that the
  required files exist.  Entering a custom town requires a native mod using
  ``rm_native_town_request_v1``; this Lua builder registers the town slot and
  archives routing only (the stock world map can leave a custom town).
* Localized names and descriptions: upstream accepts either a plain string or a
  locale table (``name = { en = "...", zh = "..." }``,
  ``description = { ... }``).  ``name_locales`` / ``description_locales`` emit
  such tables for the allowed languages ``en, es, zh, ko, ja, fr, de, ru``; a
  plain ``name`` / ``description`` is merged as ``en`` when ``en`` is absent.
  Upstream ``mhgu.lua`` resolves the table with ``mhgu.locale`` (default
  ``zh``) using the fallback order ``zh``, ``en``, ``ja``, ``zhT``, ``ko``, then
  any string value.  Text is Lua-escaped with :func:`lua_string`.
* Multi-level weapons: ``levels = { { attack = 82, kire_type = 1 }, ... }`` with
  optional ``kire_level``, ``slots``, ``affinity`` and ``defense`` per level.
  ``attacks``, ``kire_types``, ``kire_levels``, ``slots``, ``affinities`` and
  ``defenses`` accept an int (broadcast to every level), a sequence of ints, or
  a comma-separated string (CLI convenience).  The level count is the length of
  ``attacks`` (a scalar ``attacks`` / legacy ``attack`` means one level);
  explicit sequences must match that count.  Upstream ``mhgu.lua`` accepts the
  Lua-facing names ``kire_type`` / ``kire_level`` and translates them to the
  native ``sharpness_type`` / ``sharpness_level`` keys when it builds the GU
  registration batch.
* Multi-level armor: ``levels = { { defense = 12 }, { defense = 20 } }`` via
  ``defenses`` (an int means one level, a sequence means one level per value;
  the legacy scalar ``defense`` still defaults to 12).

Upstream alignment and limits
-----------------------------
Field names and accepted ranges were verified against
``sdk/runtime-mod/lib/mhgu.lua`` (``STAT_KEYS`` / ``check_stat_row``),
``docs/RUNTIME-MODS-API.md`` §5.2 / §5.3.8, and the GU backend manifest code.
Style fields were verified against ``STYLE_FIELDS`` / ``validate_style`` /
``check_kind_value`` / ``STYLE_IDS`` / ``KIND_ALIASES`` in the same file and
``docs/RUNTIME-MODS-API.md`` §5.1: base names (``guild``=0 .. ``valor``=5) or
indexes 0..5, ``kinds`` 7..21, ``art_slots`` 0..3, ``arts`` IDs 0..65535 and
``style_id`` 10..65535.  The builder resolves all 14 hunter-kind aliases to
numeric kinds before emitting Lua because ``mhgu.lua`` itself only accepts the
seven verified alias strings (``gs``, ``ls``, ``hbg``, ``lbg``, ``gl``,
``bow``, ``cb``).  A generated style-only mod declares no weapon, so
``mhgu.finalize()`` installs no runtime hooks and produces no native
registration batch; only the style registry entry and ``style_id`` content
metadata are emitted (bind the style from a hand-written non-native weapon in
the same mod to activate it).
Builder validation follows the documented ``mhgu`` metadata ranges; the native
GU backend applies additional limits at registration time (for example native
weapon ``kire_level <= 12``, ``kire_type < 164`` without an exact sharpness
table, weapon rarity ``1..11``, armor level ``defense <= 255`` and
non-decreasing, at most 21 armor levels).  ``rmod_check.py`` only validates the
manifest/Lua statically, so those native limits are documented in the generated
README for single-entry builds. JSON batches enforce them before staging any files.

Out of scope (verified against ``mhgu.lua`` / the GU backend and documented in
the generated README and ``docs/AUTHORING.md``): custom monsters (native
``monsters`` rows require species resources, a template/behavior or
controller/action graph plus asset files; the builder only emits monster
metadata), standalone controllers (the backend rejects an unbound controller;
use ``--controller registered`` on a custom style), template *implementations*
for custom presets (the backend builtin ``mhgu:*`` templates are always
available, other providers must come from another mod), effect/trait bindings
on ``item`` rows (the GU item manifest has ``deny_unknown_fields`` and no
``effects``/``traits``; items are not equipment targets), ``gauge``/
``commands``/Lua callbacks and hand-written native weapons/armor outside the
builder.  See ``docs/ROADMAP.md``.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from .relink import RelinkRepo

#: Native content types shared by the legacy field tables (``item``/``armor``/``weapon``).
#: Kept three-wide for callers that index native-ID fields by these names; ``content batch``
#: now accepts :data:`CONTENT_TYPES` and handles ``style`` entries separately (no native ID).
TYPES = ("item", "armor", "weapon")

#: Content type for static ``mhgu.style`` declarations.
STYLE_TYPE = "style"

#: All content types accepted by the single-entry builder (``content new``).
CONTENT_TYPES = TYPES + (STYLE_TYPE,)

#: Metadata-only declaration types (native rows are optional for map/quest/recipe).
METADATA_TYPES = ("quest", "map", "monster", "recipe")

#: New declaration types that also accept a native row (``--native`` / batch ``native``).
NATIVE_ROW_TYPES = ("quest", "map", "recipe")

#: Native bundle type: one ``amulets`` object (``tiers`` + ``skill_pools`` +
#: ``slot_pools``) submitted atomically through ``mhgu.native_rows``.
AMULET_TYPE = "amulet"

#: RM content preset types: each entry registers one named preset in the native
#: ``effect_presets`` / ``trait_presets`` map through ``mhgu.native_rows``.
PRESET_TYPES = ("effect_preset", "trait_preset")

#: Content types that contribute raw ``mhgu.native_rows`` fragments.  Multiple
#: batch entries of the same family are merged into one object per batch key
#: because ``mhgu.lua`` accepts at most one ``amulets``/``effect_presets``/
#: ``trait_presets`` object per finalization.
NATIVE_BUNDLE_TYPES = (AMULET_TYPE,) + PRESET_TYPES

#: Custom offline town type.  GU's ``towns`` batch is emitted directly through
#: ``rm.register_content`` (not through ``mhgu.native_rows``) and carries no
#: content key, catalog ``content_id`` or ``content_meta``.
TOWN_TYPE = "town"
TOWN_TYPES = (TOWN_TYPE,)

#: GU ``towns`` manifest limits mirrored from ``runtime/gu/src/town.rs``
#: (``Manifest`` / ``prepare``) and ``runtime/runtime_mod.c``
#: (``rm_host_town_key``).  Keys are ASCII lowercase, 1..31 bytes; the host
#: qualifies them to ``<mod_id>/<key>`` (under 96 bytes).  Names are nonblank
#: UTF-8 up to 79 bytes without Unicode control characters.  Carriers are
#: retail village templates 1..4; 5 (Palico Ranch) is not accepted.
TOWN_KEY_RE = re.compile(r"[a-z0-9_-]{1,31}")
TOWN_KEY_MAX_BYTES = 31
TOWN_FULL_KEY_MAX_BYTES = 95
TOWN_NAME_MAX_BYTES = 79
TOWN_CARRIER_RANGE = (1, 4)
TOWN_ENTRY_FIELDS = ("type", "key", "name", "carrier", "npc")
TOWN_REQUIRED_FIELDS = ("key", "name", "carrier")
TOWN_ASSET_ROOT = "romfs/nativeNX/arc/rtown"
TOWN_BATCH_MAX_BYTES = 1 << 20  # RM_CONTENT_BATCH_MAX (runtime/runtime_mod.h)

#: Every type accepted by ``content new --type`` and ``content batch`` entries.
#: ``CONTENT_TYPES`` stays the legacy item/armor/weapon/style tuple for compatibility.
BUILDER_TYPES = CONTENT_TYPES + METADATA_TYPES + NATIVE_BUNDLE_TYPES + TOWN_TYPES

#: Relink native style controllers (``mhgu.lua`` ``validate_style`` / ``Binding::valid``).
CUSTOM_CONTROLLERS = ("stock", "swap_x_a", "registered")
CUSTOM_CONTROLLER_INPUTS = ("stock", "swap_x_a")

#: Native custom-style bounds mirrored from ``mhgu.lua`` / the GU backend.
CUSTOM_ART_ID_RANGE = (1, 190)
CUSTOM_ART_SLOTS_RANGE = (0, 3)
CUSTOM_SYNC_RANGE = (1, 3)
CUSTOM_MOVE_LIMIT = 256
CUSTOM_HUNTER_ART_LIMIT = 64
CUSTOM_MOTION_BANK_LIMIT = 8
CUSTOM_PROJECTILE_LIMIT = 16
CUSTOM_MOVE_START_RANGE = (0, 3600)
CUSTOM_MOVE_END_RANGE = (1, 3600)
CUSTOM_MOVE_BLEND_RANGE = (0, 60)
CUSTOM_MOVE_RATE_RANGE = (10, 400)
CUSTOM_REPLACE_RANGE = (0, 799)

#: ``mhgu.lua`` ``validate_meta_fields`` tables (metadata-only declarations).
META_NUM_RANGES: dict[str, tuple[int, int]] = {
    "base_id": (0, 65535),
    "rarity": (0, 10),
    "price": (0, 99999999),
    "slots": (0, 3),
    "level": (0, 32),
    "defense": (0, 9999),
    "attack": (0, 9999),
    "duration": (0, 999999),
    "count": (1, 9999),
    "grade": (0, 10),
    "rank": (0, 10),
    "stack": (1, 9999),
}
META_STR_FIELDS = ("category", "slot", "kind", "size")
META_CONTENT_ID_RANGE = (0x100, 0xFFFF)

#: Recipe kinds shared by metadata/native recipes and the metadata ``kind`` field.
RECIPE_KINDS = ("shop", "forge", "upgrade", "derive")
#: Recipe metadata fields accepted by ``validate_extras``.
RECIPE_METADATA_FIELDS = ("kind", "target", "item", "price", "materials")

#: Native map/quest/recipe row fields mirrored from the GU backend
#: (``registry.rs`` ``Map`` / ``Binding``, ``quest/manifest.rs`` ``JsonQuest``).
NATIVE_MAP_FIELDS = ("id", "areas", "names")
NATIVE_QUEST_FIELDS = (
    "quest_id", "category", "star", "group", "prowler", "unlock",
    "required_species", "required_map", "player_start_area",
)
NATIVE_RECIPE_FIELDS = ("kind", "target", "materials", "level", "to")
NATIVE_RECIPE_MATERIAL_RANGE = (1, 255)
NATIVE_MAP_ID_RANGE = (28, 99)
NATIVE_MAP_AREAS_RANGE = (1, 13)
NATIVE_QUEST_ID_RANGE = (10_000_000, 0xFFFFFFFF)
NATIVE_QUEST_GROUP_RANGE = (0, 255)
NATIVE_QUEST_SPECIES_RANGE = (0, 65535)
NATIVE_QUEST_MAP_RANGE = (28, 99)
NATIVE_QUEST_AREA_RANGE = (0, 12)
QUEST_CATEGORIES = ("village", "hub", "arena", "training", "special_permit")
QUEST_UNLOCK_KINDS = ("always", "locked", "mirror")
MAP_NAME_SLOTS = 9

#: Native ``amulets`` bundle schema mirrored from ``mhgu.lua`` ``native_batch``
#: (raw pass-through through ``mhgu.native_rows``), ``runtime/gu/src/equipment/
#: manifest.rs`` (``AmuletsSectionJson`` / ``AmuletTierJson`` / ``AmuletSkillJson``
#: / ``AmuletSlotJson``) and ``runtime/gu/bindings/src/amulet.rs`` constants
#: (``NATIVE_AMULET_TIER_COUNT = 11``, ``AMULET_SKILL_POOLS = 8``,
#: ``AMULET_SLOT_POOLS = 4``).  ``amulets`` is one atomic object per batch.
AMULET_TIER_ID_RANGE = (11, 255)
AMULET_TIER_PRICE_RANGE = (0, 0xFFFFFFFF)  # Rust u32
AMULET_TIER_RARITY_RANGE = (0, 255)  # Rust u8
AMULET_TIER_FIELDS = ("id", "name", "details", "price", "rarity")
AMULET_SKILL_POOL_RANGE = (0, 7)
AMULET_SKILL_TYPE_RANGE = (0, 0xFFFF)
AMULET_SKILL_VALUE_RANGE = (-128, 127)  # Rust i8
AMULET_SKILL_FIELDS = ("pool", "skill_type", "min_value", "max_value")
AMULET_SLOT_POOL_RANGE = (0, 3)
AMULET_SLOT_PROB_RANGE = (0, 255)  # Rust u8
AMULET_SLOT_PROBS_LEN = 4
AMULET_SLOT_SUM_MAX = 100
AMULET_SLOT_FIELDS = ("pool", "probs")
AMULET_SECTION_FIELDS = ("tiers", "skill_pools", "slot_pools")

#: RM equipment effect/trait preset schema mirrored from ``runtime/gu/src/
#: equipment/manifest.rs`` (``EffectPresetJson`` / ``EffectBindingJson`` /
#: ``validate_effect_identifier`` / ``compile_effect_ref_and_params`` /
#: ``compile_binding_list``) and ``runtime/gu/src/equipment/schema.rs``
#: (``BindingRef`` / ``PresetStore`` / ``MAX_PRESET_DEPTH``).
PRESET_SECTIONS = {"effect_preset": "effect_presets", "trait_preset": "trait_presets"}
PRESET_TEMPLATE_FIELDS = ("template", "preset", "params")
BINDING_FIELDS = PRESET_TEMPLATE_FIELDS
PRESET_IDENTIFIER_MAX_BYTES = 127  # backend rejects raw.len() >= 128
PRESET_MAX_DEPTH = 8  # schema.rs MAX_PRESET_DEPTH
#: Builtin equipment templates always registered at GU startup by
#: ``runtime/gu/src/equipment/manager.rs::install`` (``effects/builtin.rs`` /
#: ``traits/builtin.rs``).  ``mhgu:`` is reserved for these providers:
#: ``bindings.rs::validate_template_descriptor`` rejects every other ``mhgu:*``
#: template name, so an unknown ``mhgu:*`` reference can never resolve.
BUILTIN_EFFECT_TEMPLATES = (
    "mhgu:draw_group", "mhgu:material_anim", "mhgu:bone_gimmick",
    "mhgu:sound_bank", "mhgu:particle",
)
BUILTIN_TRAIT_TEMPLATES = (
    "mhgu:bladescale", "mhgu:evade_reload", "mhgu:chaotic_affinity",
    "mhgu:deviant_gauge", "mhgu:enhanced_close_coating",
)
BUILTIN_TEMPLATE_NAMES = BUILTIN_EFFECT_TEMPLATES + BUILTIN_TRAIT_TEMPLATES

#: ``mhgu.lua`` ``native_json`` limits for raw native rows: numbers must be
#: integers/floats with ``math.abs(value) <= 4294967295`` and table nesting is
#: asserted ``depth < 16`` from the batch root (batch object = depth 0).
NATIVE_JSON_MAX_ABS = 4294967295
NATIVE_JSON_MAX_DEPTH = 15  # a table at depth 15 is accepted; depth 16 fails

#: ``META_*`` fields are always allowed on metadata-only declarations.
METADATA_FIELDS = set(META_NUM_RANGES) | set(META_STR_FIELDS) | {"content_id"}

#: CLI shorthand. lib/mhgu.lua accepts only seven strings, the rest use kind = class + 7.
WEAPON_KINDS = ("gs", "ls", "sns", "db", "hammer", "hh", "lance", "gl", "sa", "cb", "ig", "lbg", "hbg", "bow")
_NUMERIC_KINDS = {"sns": 8, "hammer": 9, "lance": 10, "sa": 15, "db": 18, "hh": 19, "ig": 20}

#: Every hunter-kind alias -> GU kind (7 + class; class 5 / kind 12 is unused).
#: ``mhgu.lua`` validates kind values 7..21 and accepts only the verified alias
#: strings in ``KIND_ALIASES``; style declarations are emitted as numeric kinds,
#: so every builder alias below becomes a value upstream accepts.
WEAPON_KIND_IDS: dict[str, int] = {
    "gs": 7, "sns": 8, "hammer": 9, "lance": 10, "hbg": 11,
    "lbg": 13, "ls": 14, "sa": 15, "gl": 16, "bow": 17,
    "db": 18, "hh": 19, "ig": 20, "cb": 21,
}

#: GU native hunting-style names; the tuple index is the native style index
#: (``mhgu.lua`` ``STYLE_IDS``: guild=0, striker=1, alchemy=2, aerial=3,
#: adept=4, valor=5; record+0x4d9).
STYLE_BASES = ("guild", "striker", "alchemy", "aerial", "adept", "valor")
STYLE_BASE_IDS = {name: index for index, name in enumerate(STYLE_BASES)}

#: Inclusive ranges accepted by upstream ``mhgu.lua`` ``validate_style``.
STYLE_BASE_RANGE = (0, 5)
STYLE_KIND_RANGE = (7, 21)
STYLE_ART_SLOTS_RANGE = (0, 3)
STYLE_ART_ID_RANGE = (0, 65535)
STYLE_CUSTOM_ID_RANGE = (10, 65535)

#: Defaults used when the style parameters are omitted: a native guild base
#: style for great swords (mirrors the weapon builder's ``gs`` default).
DEFAULT_STYLE_BASE = "guild"
DEFAULT_STYLE_KINDS = "gs"
#: Sentinel distinguishing an omitted ``base`` from an explicit ``base="guild"``
#: (custom=true styles must omit base, while static styles default to guild).
_STYLE_BASE_DEFAULT = object()

#: Locale keys accepted in localized ``name`` / ``description`` tables.
#: Order is canonical for emitted Lua tables and CLI error messages.
LOCALES = ("en", "es", "zh", "ko", "ja", "fr", "de", "ru")

#: Default armor defense for a single-level armor piece (legacy ``defense``).
DEFAULT_ARMOR_DEFENSE = 12

_REQUIRED_LIBS = ("mhgu.lua", "content.lua", "registry.lua")
_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,48}$")
_RESERVED_NAME = re.compile(r"(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?", re.IGNORECASE)
# lib/registry.lua Registry.split_id uses lowercase ASCII namespaced IDs.
_KEY_RE = re.compile(r"[a-z0-9_][a-z0-9_.-]*:[a-z0-9_][a-z0-9_./-]*")

#: Ranges accepted by upstream mhgu.lua weapon-level validation and by this
#: builder.  ``attack``/``defense`` ranges are stricter than mhgu.lua's raw
#: numeric ranges, matching the builder's documented CLI ranges.
_WEAPON_LEVEL_RANGES: dict[str, tuple[int, int]] = {
    "attack": (0, 9999),
    "kire_type": (0, 255),
    "kire_level": (0, 20),
    "slots": (0, 3),
    "affinity": (-100, 100),
    "defense": (0, 255),
}
_ARMOR_DEFENSE_RANGE = (0, 9999)


class ContentError(RuntimeError):
    """Invalid builder parameters or missing SDK helpers."""


def validate_mod_id(mod_id: str) -> None:
    """Require a single, portable directory name even when running on Linux."""
    if not _ID_RE.fullmatch(mod_id):
        raise ContentError("mod id must match [A-Za-z0-9._-]{1,48}: " + mod_id)
    if mod_id.endswith(".") or _RESERVED_NAME.fullmatch(mod_id):
        raise ContentError("unsafe mod id for a cross-platform directory: " + mod_id)


def validate_mod_metadata(field: str, value: object) -> str:
    """Validate a ``mod.ini`` metadata value and return its single-line form.

    ``field`` is the batch/CLI metadata name (``mod_name``, ``author`` or
    ``mod_description``).  Upstream ``rmod_check``/the runtime parse each
    ``mod.ini`` line as ``key = value`` and treat whitespace followed by ``#``
    or ``;`` as an inline comment; a value containing that sequence (or a
    control character/newline) would be silently truncated or rejected there.
    Such values are rejected here before anything is written.  Valid values
    keep the previous whitespace collapsing (runs become one space).
    """
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ContentError(f"metadata {field} must be a string: {value!r}")
    for ch in value:
        code = ord(ch)
        if code < 32 or 0x7F <= code <= 0x9F:
            raise ContentError(
                f"metadata {field} must be a single line without control characters or newlines "
                f"(found U+{code:04X}) because mod.ini/rmod_check store metadata on one line: {value!r}"
            )
    text = " ".join(value.split())
    if " #" in text or " ;" in text:
        raise ContentError(
            f"metadata {field} must not contain inline comment sequences ' #' or ' ;': "
            f"mod.ini parsing would silently truncate the value at the comment: {value!r}"
        )
    return text


@dataclass(frozen=True)
class StyleSpec:
    """Validated static ``mhgu.style`` fields emitted by :func:`_style_lua`.

    ``base`` is the canonical lowercase GU base style name (or ``None`` when
    omitted) and ``base_index`` its native index 0..5.  ``kinds`` is the
    normalized numeric hunter-kind tuple (empty means "all kinds": the
    ``kinds`` field is omitted from Lua).  ``art_slots`` / ``arts`` /
    ``style_id`` are the optional fields exactly as validated; ``None`` /
    empty means omitted.
    """

    base: str | None
    base_index: int | None
    kinds: tuple[int, ...]
    art_slots: int | None
    arts: tuple[int, ...]
    style_id: int | None
    # Custom (``custom=true``) native style fields; all defaults keep the static
    # StyleSpec shape/equality used by existing tests.
    custom: bool = False
    controller: str | None = None
    controller_input: str | None = None
    motion_banks: tuple[str, ...] = ()
    moves: tuple[dict[str, object], ...] = ()
    hunter_arts: tuple[dict[str, object], ...] = ()
    sync: int | None = None


@dataclass(frozen=True)
class RecipeSpec:
    """Validated recipe metadata/native fields (for Lua emission and cross-refs).

    ``native`` means ``mhgu.recipe(..., {native=true, ...})`` (batch only: the
    target must be a native weapon in the same mod); otherwise it is a
    metadata-only recipe declaration.  ``materials`` is a tuple of
    ``(item, qty)`` pairs (``qty`` normalized to 1 when omitted).
    """

    native: bool
    kind: str
    target: str | None = None
    item: str | int | None = None
    price: int | None = None
    materials: tuple[tuple[str | int, int], ...] = ()
    level: int | None = None
    to: str | None = None


@dataclass(frozen=True)
class TownSpec:
    """Validated GU ``towns`` manifest row.

    ``key`` is the local key (1..31 bytes of ``[a-z0-9_-]``); the host qualifies
    it with the actual mod id as ``<mod_id>/<key>``.  ``npc`` defaults to
    ``False``; when true the author must also provide ``npc.arc``.
    """

    key: str
    name: str
    carrier: int
    npc: bool = False

    def full_key(self, mod_id: str) -> str:
        return f"{mod_id}/{self.key}"


@dataclass(frozen=True)
class Declaration:
    ctype: str
    native_id: int | None
    key: str
    lua: str
    name: tuple[str, dict[str, str]]
    description: tuple[str, dict[str, str]]
    level_summary: str | None
    level_note: str | None
    part: int | None = None
    # Shared series fields in runtime/gu/src/equipment/manifest.rs::merge_into.
    armor_series: tuple[int, int, tuple[int, ...], bool] | None = None
    # Static style details (``ctype == "style"``) used by the generated README.
    style: StyleSpec | None = None
    # New declaration types: ``"metadata"`` (catalog metadata only) or
    # ``"native"`` (native row included).  ``None`` for item/armor/weapon/style.
    mode: str | None = None
    # Recipe details for cross-reference validation and README rendering.
    recipe: RecipeSpec | None = None
    # Native row fields for README/inventory (new types only).
    native: tuple[tuple[str, object], ...] = ()
    # Catalog fields emitted for metadata/native new types (README rendering).
    content_id: int | None = None
    meta: tuple[tuple[str, object], ...] = ()
    # Weapon level count (used to validate native recipe upgrade/derive levels).
    level_count: int | None = None
    # Raw ``mhgu.native_rows`` fragments for amulet/preset declarations:
    # ``(("amulets", {tiers, skill_pools, slot_pools}),)`` or
    # ``(("effect_presets", {preset_name: {template|preset, params?}}),)``.
    # ``write_mod`` merges fragments from all entries into one call.
    native_rows: tuple[tuple[str, object], ...] = ()
    # Normalized armor ``effects`` / ``traits`` bindings (preset/template name
    # strings or ``{"template"|"preset": name, "params"?: {...}}`` dicts) and
    # the same bindings on native weapon rows.
    effects: tuple[object, ...] = ()
    traits: tuple[object, ...] = ()
    # Weapon kind alias for native weapon declarations (needed to emit the
    # inline ``weapon_piece`` content metadata for raw binding rows).
    weapon_kind: str | None = None
    # Custom town manifest row (``ctype == "town"``) for direct
    # ``rm.register_content`` batch emission and README/assets rendering.
    town: TownSpec | None = None


def lua_string(value: str) -> str:
    """Quote a Python string as a safe double-quoted Lua string literal."""
    escaped = (
        str(value)
        .replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\t", "\\t")
    )
    return '"' + escaped + '"'


def _require_int(name: str, value: object, low: int, high: int) -> int:
    try:
        number = int(str(value), 0)
    except (TypeError, ValueError) as exc:
        raise ContentError(f"--{name} must be an integer: {value!r}") from exc
    if not (low <= number <= high):
        raise ContentError(f"--{name} out of range {low}..{high}: {number}")
    return number


def _parse_level_values(flag: str, value: object, low: int, high: int) -> tuple[bool, list[int]] | None:
    """Normalize an int-or-sequence level parameter.

    Returns ``(True, [n])`` for a scalar integer (broadcast across levels),
    ``(False, values)`` for an explicit sequence (or comma-separated string),
    or ``None`` when *value* is ``None`` (or an empty/whitespace CLI string).
    """
    if value is None:
        return None
    if isinstance(value, bool):
        raise ContentError(f"--{flag} must be an integer or a sequence of integers: {value!r}")
    if isinstance(value, int):
        return True, [_require_int(flag, value, low, high)]
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        tokens = [part.strip() for part in text.split(",")]
        if any(not token for token in tokens):
            raise ContentError(f"--{flag} has an empty value in comma-separated list: {value!r}")
        if len(tokens) == 1:
            return True, [_require_int(flag, tokens[0], low, high)]
        parsed = [_require_int(f"{flag} (level {index})", token, low, high) for index, token in enumerate(tokens, 1)]
        return False, parsed
    if isinstance(value, Sequence) and not isinstance(value, (bytes, bytearray)):
        values = list(value)
        if not values:
            return False, []
        parsed = [_require_int(f"{flag} (level {index})", item, low, high) for index, item in enumerate(values, 1)]
        return False, parsed
    raise ContentError(f"--{flag} must be an integer or a sequence of integers: {value!r}")


def _broadcast_level_values(flag: str, parsed: tuple[bool, list[int]] | None, levels: int) -> list[int] | None:
    """Broadcast a scalar across *levels* or require an explicit sequence to match."""
    if parsed is None:
        return None
    is_scalar, values = parsed
    if is_scalar:
        return [values[0]] * levels
    if len(values) != levels:
        raise ContentError(
            f"--{flag} length mismatch: got {len(values)} value(s), expected {levels} weapon level(s) "
            f"from --attack (pass one scalar to broadcast or {levels} per-level value(s))"
        )
    return values


def _normalize_locales(flag: str, value: object) -> dict[str, str]:
    """Validate a ``{lang: text}`` mapping and return a fresh dict (possibly empty)."""
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise ContentError(f"--{flag} must be a mapping of LANG to text (e.g. en=Text): {value!r}")
    allowed = ", ".join(LOCALES)
    locales: dict[str, str] = {}
    for lang, text in value.items():
        if not isinstance(lang, str) or lang not in LOCALES:
            raise ContentError(f"--{flag}: unknown language key {lang!r} (allowed: {allowed})")
        if not isinstance(text, str):
            raise ContentError(f"--{flag}: text for language {lang!r} must be a non-empty string: {text!r}")
        if not text.strip():
            raise ContentError(f"--{flag}: text for language {lang!r} must be non-empty")
        locales[lang] = text
    return locales


def _plain_text(field: str, value: object, *, collapse: bool) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ContentError(f"--{field} must be a string: {value!r}")
    return " ".join(value.split()) if collapse else value


def _prepare_name(name: object, name_locales: object) -> tuple[str, dict[str, str]]:
    """Return ``(plain, locales)`` for the name field.

    ``locales`` is non-empty when a locale table must be emitted; a plain name
    is then merged as ``en`` only when no explicit ``en`` entry exists.
    """
    locales = _normalize_locales("name-locale", name_locales)
    plain = _plain_text("name", name, collapse=True)
    if locales:
        if plain and "en" not in locales:
            locales["en"] = plain
        return plain, locales
    if not plain:
        raise ContentError("--name is required (or provide at least one --name-locale)")
    return plain, {}


def _prepare_description(description: object, description_locales: object) -> tuple[str, dict[str, str]]:
    """Return ``(plain, locales)`` for the description field.

    A plain description is merged as ``en`` only when locale entries are given;
    with no locale entries the legacy plain-string behavior is preserved.
    """
    locales = _normalize_locales("description-locale", description_locales)
    plain = _plain_text("description", description, collapse=False)
    if locales:
        if plain.strip() and "en" not in locales:
            locales["en"] = plain
        return plain, locales
    return plain, {}


def _lua_locale_table(locales: dict[str, str]) -> str:
    pairs = [f"{lang} = {lua_string(locales[lang])}" for lang in LOCALES if lang in locales]
    return "{ " + ", ".join(pairs) + " }"


def _text_field_lines(name: tuple[str, dict[str, str]], description: tuple[str, dict[str, str]]) -> list[str]:
    name_plain, name_locales = name
    desc_plain, desc_locales = description
    name_lua = _lua_locale_table(name_locales) if name_locales else lua_string(name_plain)
    lines = [f"    name = {name_lua},"]
    if desc_locales:
        lines.append(f"    description = {_lua_locale_table(desc_locales)},")
    elif desc_plain:
        lines.append(f"    description = {lua_string(desc_plain)},")
    return lines


def _armor_defense_levels(*, defense: object, defenses: object) -> list[int]:
    """Return the armor defense value for every level (default single level 12)."""
    parsed = _parse_level_values("defense", defenses, *_ARMOR_DEFENSE_RANGE)
    if parsed is None:
        parsed = _parse_level_values("defense", defense, *_ARMOR_DEFENSE_RANGE)
    if parsed is None:
        return [DEFAULT_ARMOR_DEFENSE]
    is_scalar, values = parsed
    if is_scalar:
        return values
    if not values:
        raise ContentError("--defense must define at least one armor level")
    return values


def _weapon_levels(
    *,
    attack: object,
    kire_type: object,
    attacks: object,
    kire_types: object,
    kire_levels: object,
    slots: object,
    affinities: object,
    defense: object,
    defenses: object,
) -> list[dict[str, int]]:
    """Build validated per-level weapon stat rows using upstream mhgu field names."""
    parsed_attacks = _parse_level_values("attack", attacks, *_WEAPON_LEVEL_RANGES["attack"])
    if parsed_attacks is None:
        attack_values = [_require_int("attack", attack, *_WEAPON_LEVEL_RANGES["attack"])]
    elif parsed_attacks[0]:
        attack_values = [parsed_attacks[1][0]]
    else:
        attack_values = parsed_attacks[1]
        if not attack_values:
            raise ContentError("--attack must define at least one weapon level")
    levels = len(attack_values)

    parsed_kire_types = _parse_level_values("kire-type", kire_types, *_WEAPON_LEVEL_RANGES["kire_type"])
    if parsed_kire_types is None:
        kire_type_values = [_require_int("kire-type", kire_type, *_WEAPON_LEVEL_RANGES["kire_type"])] * levels
    else:
        broadcast_kire_types = _broadcast_level_values("kire-type", parsed_kire_types, levels)
        assert broadcast_kire_types is not None
        kire_type_values = broadcast_kire_types

    kire_level_values = _broadcast_level_values(
        "kire-level",
        _parse_level_values("kire-level", kire_levels, *_WEAPON_LEVEL_RANGES["kire_level"]),
        levels,
    )
    slot_values = _broadcast_level_values(
        "slots",
        _parse_level_values("slots", slots, *_WEAPON_LEVEL_RANGES["slots"]),
        levels,
    )
    affinity_values = _broadcast_level_values(
        "affinity",
        _parse_level_values("affinity", affinities, *_WEAPON_LEVEL_RANGES["affinity"]),
        levels,
    )
    # Weapon-level defense: ``defenses`` (multi-level) wins over legacy ``defense``.
    # Historically ``defense`` defaulted to 12 (the armor default) and was forwarded
    # for every content type, so a scalar ``defense=12`` is treated as that old
    # armor-only default and omitted from weapon levels; use ``defenses=12`` (or any
    # other ``defense`` value) to declare weapon-level defense explicitly.
    parsed_defense = _parse_level_values("defense", defenses, *_WEAPON_LEVEL_RANGES["defense"])
    if parsed_defense is None:
        parsed_defense = _parse_level_values("defense", defense, *_WEAPON_LEVEL_RANGES["defense"])
        if parsed_defense is not None and parsed_defense[0] and parsed_defense[1] == [DEFAULT_ARMOR_DEFENSE]:
            parsed_defense = None
    defense_values = _broadcast_level_values("defense", parsed_defense, levels)

    rows: list[dict[str, int]] = []
    for index in range(levels):
        row: dict[str, int] = {"attack": attack_values[index], "kire_type": kire_type_values[index]}
        if kire_level_values is not None:
            row["kire_level"] = kire_level_values[index]
        if slot_values is not None:
            row["slots"] = slot_values[index]
        if affinity_values is not None:
            row["affinity"] = affinity_values[index]
        if defense_values is not None:
            row["defense"] = defense_values[index]
        rows.append(row)
    return rows


def _content_key(mod_id: str, ctype: str, value: str | None) -> str:
    if value is None:
        return default_content_key(mod_id, ctype)
    key = value.strip()
    if len(key) > 96 or not _KEY_RE.fullmatch(key):
        raise ContentError("--content-key must be non-empty and use lowercase namespace:path (up to 96 bytes, see lib/registry.lua)")
    return key


def default_content_key(mod_id: str, suffix: str) -> str:
    """Return the default ``<mod-id-lower>:<suffix>`` content key.

    Mod ids may start with ``.`` or ``-`` (valid portable folder names) but
    content-key namespaces must start with ``[a-z0-9_]``.  In that edge case,
    tell the caller to pass an explicit key instead of surfacing the generic
    format error.
    """
    key = f"{mod_id.lower()}:{suffix}"
    if len(key) > 96 or not _KEY_RE.fullmatch(key):
        raise ContentError(
            f"default content key {key!r} is invalid for mod id {mod_id!r}: content keys must start "
            "with a lowercase letter, digit or '_' before ':'; pass --content-key explicitly "
            "(or a content_key field in batch JSON) or choose a mod id starting with a letter, digit or '_'"
        )
    return key


def _style_base_error() -> str:
    return (
        "--base must be one of "
        + ", ".join(STYLE_BASES)
        + " or an integer 0..5 (omit the base override with base=None / --base \"\")"
    )


def _normalize_style_base(value: object) -> tuple[str | None, int | None]:
    """Normalize a GU base style name/index to ``(canonical_name, index)``.

    ``None`` or an empty/whitespace string omits the ``base`` field
    (metadata-only style; ``mhgu.lua`` then leaves ``apply`` false and does not
    patch the native style byte).  Names are case-insensitive
    (``mhgu.lua`` lowercases them) and numeric input 0..5 or ``"0"``..``"5"``
    is normalized to the canonical name so emitted Lua is stable.
    """
    if value is None:
        return None, None
    if isinstance(value, bool):
        raise ContentError(_style_base_error() + f": {value!r}")
    if isinstance(value, int):
        index = value
        if not (STYLE_BASE_RANGE[0] <= index <= STYLE_BASE_RANGE[1]):
            raise ContentError(f"--base out of range {STYLE_BASE_RANGE[0]}..{STYLE_BASE_RANGE[1]}: {index}")
        return STYLE_BASES[index], index
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None, None
        lowered = text.lower()
        if lowered in STYLE_BASE_IDS:
            index = STYLE_BASE_IDS[lowered]
            return STYLE_BASES[index], index
        if re.fullmatch(r"[+-]?\d+", text):
            index = int(text, 10)
            if not (STYLE_BASE_RANGE[0] <= index <= STYLE_BASE_RANGE[1]):
                raise ContentError(f"--base out of range {STYLE_BASE_RANGE[0]}..{STYLE_BASE_RANGE[1]}: {index}")
            return STYLE_BASES[index], index
        raise ContentError(_style_base_error() + f": {value!r}")
    raise ContentError(_style_base_error() + f": {value!r}")


def _style_kind_error(flag: str) -> str:
    return (
        f"{flag} must be a hunter-kind alias ("
        + ", ".join(WEAPON_KINDS)
        + ") or an integer 7..21"
    )


def _style_kind_number(flag: str, value: object) -> int:
    """Resolve one hunter-kind alias or numeric kind 7..21 (per ``check_kind_value``)."""
    if isinstance(value, bool):
        raise ContentError(_style_kind_error(flag) + f": {value!r}")
    if isinstance(value, int):
        number = value
    elif isinstance(value, str):
        token = value.strip()
        if token in WEAPON_KIND_IDS:
            return WEAPON_KIND_IDS[token]
        try:
            number = int(token, 0)
        except ValueError:
            raise ContentError(
                f"{flag}: unknown weapon kind alias {token!r} (use one of: "
                + ", ".join(WEAPON_KINDS)
                + ", or a numeric hunter kind 7..21)"
            ) from None
    else:
        raise ContentError(_style_kind_error(flag) + f": {value!r}")
    if not (STYLE_KIND_RANGE[0] <= number <= STYLE_KIND_RANGE[1]):
        raise ContentError(f"{flag} out of range {STYLE_KIND_RANGE[0]}..{STYLE_KIND_RANGE[1]}: {number}")
    return number


def _normalize_style_kinds(value: object) -> tuple[int, ...]:
    """Normalize style ``kinds`` (comma string / int / sequence) to numeric kinds.

    ``None``, an empty string, or an empty sequence omits the ``kinds`` field:
    upstream ``mhgu.lua`` then lets the style accept every hunter kind 7..21.
    Aliases are resolved to numeric kinds and duplicates are dropped while
    preserving first-seen order.  Numeric 12 is accepted because
    ``check_kind_value`` accepts all of 7..21 (GU class 5 is unused, and
    ``content new --type weapon`` never emits it).
    """
    if value is None:
        return ()
    if isinstance(value, bool):
        raise ContentError(_style_kind_error("--kinds") + f": {value!r}")
    if isinstance(value, int):
        return (_style_kind_number("--kinds", value),)
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return ()
        tokens = [part.strip() for part in text.split(",")]
        if any(not token for token in tokens):
            raise ContentError(f"--kinds has an empty value in comma-separated list: {value!r}")
        values: list[object] = tokens
        labelled = False
    elif isinstance(value, Sequence) and not isinstance(value, (bytes, bytearray)):
        values = list(value)
        if not values:
            return ()
        labelled = True
    else:
        raise ContentError(_style_kind_error("--kinds") + f": {value!r}")

    kinds: list[int] = []
    for index, item in enumerate(values, 1):
        flag = f"--kinds (entry {index})" if labelled else "--kinds"
        number = _style_kind_number(flag, item)
        if number not in kinds:
            kinds.append(number)
    return tuple(kinds)


def _style_kind_label(kind: int) -> str:
    for alias, value in WEAPON_KIND_IDS.items():
        if value == kind:
            return f"{kind} ({alias})"
    return f"{kind} (unused class 5)"


def _normalize_style_art_slots(value: object) -> int | None:
    """Validate optional ``art_slots`` 0..3 (``None`` / empty string omits it)."""
    if value is None:
        return None
    if isinstance(value, str) and not value.strip():
        return None
    return _require_int("art-slots", value, *STYLE_ART_SLOTS_RANGE)


def _normalize_style_arts(value: object) -> tuple[int, ...]:
    """Normalize optional Hunter Art IDs (scalar, sequence or comma string) 0..65535."""
    if value is None:
        return ()
    if isinstance(value, bool):
        raise ContentError(f"--arts must be an integer or a sequence of integers: {value!r}")
    if isinstance(value, int):
        return (_require_int("arts", value, *STYLE_ART_ID_RANGE),)
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return ()
        tokens = [part.strip() for part in text.split(",")]
        if any(not token for token in tokens):
            raise ContentError(f"--arts has an empty value in comma-separated list: {value!r}")
        if len(tokens) == 1:
            return (_require_int("arts", tokens[0], *STYLE_ART_ID_RANGE),)
        return tuple(
            _require_int(f"arts (entry {index})", token, *STYLE_ART_ID_RANGE)
            for index, token in enumerate(tokens, 1)
        )
    if isinstance(value, Sequence) and not isinstance(value, (bytes, bytearray)):
        values = list(value)
        if not values:
            return ()
        return tuple(
            _require_int(f"arts (entry {index})", item, *STYLE_ART_ID_RANGE)
            for index, item in enumerate(values, 1)
        )
    raise ContentError(f"--arts must be an integer or a sequence of integers: {value!r}")


def _normalize_style_id(value: object) -> int | None:
    """Validate optional global ``style_id`` 10..65535 (``None`` / ``""`` omits it)."""
    if value is None:
        return None
    if isinstance(value, str) and not value.strip():
        return None
    return _require_int("style-id", value, *STYLE_CUSTOM_ID_RANGE)


# --------------------------------------------------------------------------- custom=true style

_LUA_KEYWORDS = frozenset(
    "and break do else elseif end false for function goto if in local nil not or "
    "repeat return then true until while".split()
)
_LUA_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_MOVE_BUTTONS = ("x", "a", "x+a", "b", "r", "zr")
_MOVE_ALLOWED = {
    "id", "button", "replace", "motion", "start", "end", "blend", "rate", "stamina",
    "steer", "upright", "air", "hits", "branches", "next", "art_cancel",
}
_HIT_ALLOWED = {"frame", "duration", "template", "power", "hitstop", "stun", "secondary", "sweep", "projectile"}
_AIR_ALLOWED = {"forward", "vertical", "gravity", "from_air"}
_BRANCH_ALLOWED = {"from", "to", "button", "move_id"}
_BLADE_ALLOWED = {"hts", "near", "joint", "rails", "spine", "radius"}
_SHOT_ALLOWED = {"hts", "origin", "velocity", "gravity", "radius"}
_NEAR_KINDS = ("direct", "wide", "offset")
_HUNTER_ART_ALLOWED = {"id", "name", "details", "cost", "sp", "move_id"}
_SP_ALLOWED = {"template", "cost"}


def _lua_key(key: str) -> str:
    if _LUA_IDENT_RE.fullmatch(key) and key not in _LUA_KEYWORDS:
        return key
    return "[" + lua_string(key) + "]"


def _lua_number(value: int | float) -> str:
    if isinstance(value, int):
        return str(value)
    return repr(float(value))


def _lua_value(value: object) -> str:
    """Render a normalized Python value (dict/list/scalar) as a Lua literal."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return _lua_number(value)
    if isinstance(value, str):
        return lua_string(value)
    if isinstance(value, Mapping):
        parts = [f"{_lua_key(str(key))} = {_lua_value(item)}" for key, item in value.items() if item is not None]
        return "{ " + ", ".join(parts) + " }"
    if isinstance(value, Sequence) and not isinstance(value, (bytes, bytearray)):
        return "{ " + ", ".join(_lua_value(item) for item in value) + " }"
    raise ContentError(f"cannot render Lua value: {value!r}")


def _int_value(label: str, value: object, low: int, high: int) -> int:
    """Strict integer check for custom-style move/art fields (no bool/string coercion)."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ContentError(f"{label} must be an integer {low}..{high}: {value!r}")
    if not (low <= value <= high):
        raise ContentError(f"{label} out of range {low}..{high}: {value}")
    return value


def _float_value(label: str, value: object, low: float, high: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ContentError(f"{label} must be a number {low}..{high}: {value!r}")
    number = float(value)
    if not (low <= number <= high):
        raise ContentError(f"{label} out of range {low}..{high}: {value!r}")
    return number


def _bool_value(label: str, value: object) -> bool:
    if not isinstance(value, bool):
        raise ContentError(f"{label} must be a boolean: {value!r}")
    return value


def _reject_unknown(label: str, raw: Mapping[str, object], allowed: set[str] | tuple[str, ...]) -> None:
    unknown = sorted(set(raw) - set(allowed))
    if unknown:
        raise ContentError(
            f"{label}: unknown field(s): {', '.join(unknown)} (allowed: {', '.join(sorted(allowed))})"
        )


def _require_mapping(label: str, value: object) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise ContentError(f"{label} must be a table/object: {value!r}")
    for key in value:
        if not isinstance(key, str):
            raise ContentError(f"{label}: field names must be strings: {key!r}")
    return value


def _custom_path(label: str, value: object, prefix: str) -> str:
    """Validate an LMT/HTS resource path (``player\\mot\\`` / ``player\\hit\\``)."""
    if not isinstance(value, str) or not value:
        raise ContentError(f"{label} must be a non-empty resource path string: {value!r}")
    raw = value.encode("utf-8")
    if len(raw) > 63 or not value.startswith(prefix):
        raise ContentError(
            f"{label} must start with {prefix!r}, be at most 63 ASCII bytes and use only "
            f"alphanumeric/_/- path segments: {value!r}"
        )
    parts = value.split("\\")
    if any(
        not part or any(not (ch.isascii() and (ch.isalnum() or ch in "_-")) for ch in part)
        for part in parts
    ):
        raise ContentError(
            f"{label} must start with {prefix!r}, be at most 63 ASCII bytes and use only "
            f"alphanumeric/_/- path segments: {value!r}"
        )
    return value


def _custom_motion_bank(value: object) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return ()
        values: list[object] = [part.strip() for part in text.split(",")]
        if any(not part for part in values):
            raise ContentError(f"--motion-banks has an empty value in comma-separated list: {value!r}")
    elif isinstance(value, Sequence) and not isinstance(value, (bytes, bytearray)):
        values = list(value)
    else:
        raise ContentError(f"motion_banks must be an array of resource paths or a comma-separated string: {value!r}")
    if len(values) > CUSTOM_MOTION_BANK_LIMIT:
        raise ContentError(f"motion_banks supports at most {CUSTOM_MOTION_BANK_LIMIT} entries: got {len(values)}")
    banks: list[str] = []
    for index, item in enumerate(values, 1):
        path = _custom_path(f"motion_banks[{index}]", item, "player\\mot\\")
        if path in banks:
            raise ContentError(f"motion_banks[{index}] duplicates {path!r}")
        banks.append(path)
    return tuple(banks)


def _custom_art_filter(value: object) -> tuple[int, ...]:
    """Validate the custom-style allowed vanilla art filter (1..190, unique)."""
    if value is None:
        return ()
    if isinstance(value, bool):
        raise ContentError(f"--arts must be an integer or a sequence of integers: {value!r}")
    if isinstance(value, int):
        values: list[object] = [value]
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            return ()
        tokens = [part.strip() for part in text.split(",")]
        if any(not token for token in tokens):
            raise ContentError(f"--arts has an empty value in comma-separated list: {value!r}")
        values = list(tokens)
    elif isinstance(value, Sequence) and not isinstance(value, (bytes, bytearray)):
        values = list(value)
    else:
        raise ContentError(f"--arts must be an integer or a sequence of integers: {value!r}")
    arts: list[int] = []
    low, high = CUSTOM_ART_ID_RANGE
    for index, item in enumerate(values, 1):
        label = f"arts[{index}]" if len(values) > 1 else "arts"
        try:
            number = int(str(item), 0) if isinstance(item, str) else item
        except (TypeError, ValueError):
            raise ContentError(f"custom=true style arts must be Hunter Art IDs 1..190: {item!r}") from None
        if isinstance(number, bool) or not isinstance(number, int):
            raise ContentError(f"custom=true style arts must be Hunter Art IDs 1..190: {item!r}")
        if not (low <= number <= high):
            raise ContentError(
                f"{label} out of range 1..190 for custom=true styles (0..65535 is only for static non-custom "
                f"styles; custom styles filter the vanilla 1..190 art table): {number}"
            )
        if number in arts:
            raise ContentError(f"{label} duplicate Hunter Art ID {number} (custom=true arts must be unique)")
        arts.append(number)
    return tuple(arts)


def _custom_sync(value: object) -> int | None:
    if value is None:
        return None
    if isinstance(value, str):
        if not value.strip():
            return None
        try:
            number = int(value.strip(), 0)
        except ValueError:
            raise ContentError(f"--sync must be an integer 1..3: {value!r}") from None
    elif isinstance(value, bool) or not isinstance(value, int):
        raise ContentError(f"--sync must be an integer 1..3: {value!r}")
    else:
        number = value
    if not (CUSTOM_SYNC_RANGE[0] <= number <= CUSTOM_SYNC_RANGE[1]):
        raise ContentError(f"--sync out of range 1..3: {number}")
    return number


def _move_button(value: object, label: str) -> str:
    if not isinstance(value, str) or value not in _MOVE_BUTTONS:
        raise ContentError(f"{label} must be one of: {', '.join(_MOVE_BUTTONS)}: {value!r}")
    return value


def _point3(label: str, value: object, limit: float) -> list[float]:
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes, bytearray)) or len(value) != 3:
        raise ContentError(f"{label} must be an array of 3 numbers: {value!r}")
    return [_float_value(f"{label}[{index}]", item, -limit, limit) for index, item in enumerate(value)]


def _norm_blade(raw: object, label: str) -> dict[str, object]:
    data = _require_mapping(label, raw)
    _reject_unknown(label, data, _BLADE_ALLOWED)
    missing = [key for key in ("hts", "joint", "rails", "spine", "radius") if key not in data]
    if missing:
        raise ContentError(f"{label}: missing required field(s): {', '.join(missing)}")
    out: dict[str, object] = {"hts": _custom_path(f"{label}.hts", data["hts"], "player\\hit\\")}
    if "near" in data and data["near"] is not None:
        near = _require_mapping(f"{label}.near", data["near"])
        if len(near) != 1:
            raise ContentError(f"{label}.near must have exactly one of: direct, wide, offset")
        (kind, point), = near.items()
        if kind not in _NEAR_KINDS:
            raise ContentError(f"{label}.near must have exactly one of: direct, wide, offset: {kind!r}")
        out["near"] = {kind: _point3(f"{label}.near.{kind}", point, 1024.0)}
    out["joint"] = _int_value(f"{label}.joint", data["joint"], 0, 254)
    out["radius"] = _float_value(f"{label}.radius", data["radius"], 0.0, 100.0)
    if out["radius"] == 0.0:
        raise ContentError(f"{label}.radius must be > 0 and <= 100: {data['radius']!r}")
    spine = data["spine"]
    if not isinstance(spine, Sequence) or isinstance(spine, (str, bytes, bytearray)) or len(spine) != 2:
        raise ContentError(f"{label}.spine must be an array of 2 segment indexes 0..2: {spine!r}")
    out["spine"] = [_int_value(f"{label}.spine[{index}]", item, 0, 2) for index, item in enumerate(spine)]
    rails = data["rails"]
    if not isinstance(rails, Sequence) or isinstance(rails, (str, bytes, bytearray)) or len(rails) != 3:
        raise ContentError(f"{label}.rails must be an array of 3 segments (each two [x,y,z] points): {rails!r}")
    rendered_rails: list[list[list[float]]] = []
    for index, segment in enumerate(rails):
        if not isinstance(segment, Sequence) or isinstance(segment, (str, bytes, bytearray)) or len(segment) != 2:
            raise ContentError(f"{label}.rails[{index}] must be a segment of 2 [x,y,z] points")
        rendered_rails.append([
            _point3(f"{label}.rails[{index}][{point_index}]", point, 1024.0)
            for point_index, point in enumerate(segment)
        ])
    out["rails"] = rendered_rails
    return out


def _norm_shot(raw: object, label: str) -> dict[str, object]:
    data = _require_mapping(label, raw)
    _reject_unknown(label, data, _SHOT_ALLOWED)
    missing = [key for key in ("hts", "origin", "velocity", "radius") if key not in data]
    if missing:
        raise ContentError(f"{label}: missing required field(s): {', '.join(missing)}")
    out: dict[str, object] = {"hts": _custom_path(f"{label}.hts", data["hts"], "player\\hit\\")}
    out["origin"] = _point3(f"{label}.origin", data["origin"], 512.0)
    velocity = _point3(f"{label}.velocity", data["velocity"], 256.0)
    if velocity == [0.0, 0.0, 0.0]:
        raise ContentError(f"{label}.velocity must not be [0, 0, 0]")
    out["velocity"] = velocity
    if "gravity" in data and data["gravity"] is not None:
        out["gravity"] = _float_value(f"{label}.gravity", data["gravity"], 0.0, 10.0)
    radius = _float_value(f"{label}.radius", data["radius"], 0.0, 100.0)
    if radius == 0.0:
        raise ContentError(f"{label}.radius must be > 0 and <= 100: {data['radius']!r}")
    out["radius"] = radius
    return out


def _norm_hit(raw: object, label: str) -> dict[str, object]:
    data = _require_mapping(label, raw)
    _reject_unknown(label, data, _HIT_ALLOWED)
    missing = [key for key in ("frame", "duration", "template", "power") if key not in data]
    if missing:
        raise ContentError(f"{label}: missing required field(s): {', '.join(missing)}")
    out: dict[str, object] = {}
    out["frame"] = _int_value(f"{label}.frame", data["frame"], 0, 0xFFFF)
    out["duration"] = _int_value(f"{label}.duration", data["duration"], 0, 0xFFFF)
    out["template"] = _int_value(f"{label}.template", data["template"], 0, 0xFFFF)
    out["power"] = _int_value(f"{label}.power", data["power"], 1, 32767)
    if "hitstop" in data and data["hitstop"] is not None:
        out["hitstop"] = _int_value(f"{label}.hitstop", data["hitstop"], 0, 255)
    if "stun" in data and data["stun"] is not None:
        out["stun"] = _int_value(f"{label}.stun", data["stun"], 0, 127)
    if "secondary" in data and data["secondary"] is not None:
        out["secondary"] = _bool_value(f"{label}.secondary", data["secondary"])
    if "sweep" in data and data["sweep"] is not None:
        out["sweep"] = _norm_blade(data["sweep"], f"{label}.sweep")
    if "projectile" in data and data["projectile"] is not None:
        out["projectile"] = _norm_shot(data["projectile"], f"{label}.projectile")
    return out


def _norm_air(raw: object, label: str) -> dict[str, object]:
    data = _require_mapping(label, raw)
    _reject_unknown(label, data, _AIR_ALLOWED)
    missing = [key for key in ("forward", "vertical", "gravity") if key not in data]
    if missing:
        raise ContentError(f"{label}: missing required field(s): {', '.join(missing)}")
    out: dict[str, object] = {}
    out["forward"] = _float_value(f"{label}.forward", data["forward"], -60.0, 60.0)
    out["vertical"] = _float_value(f"{label}.vertical", data["vertical"], -60.0, 60.0)
    out["gravity"] = _float_value(f"{label}.gravity", data["gravity"], 0.01, 10.0)
    if "from_air" in data and data["from_air"] is not None:
        out["from_air"] = _bool_value(f"{label}.from_air", data["from_air"])
    return out


def _norm_branch(raw: object, label: str) -> dict[str, object]:
    data = _require_mapping(label, raw)
    _reject_unknown(label, data, _BRANCH_ALLOWED)
    missing = [key for key in ("from", "to", "button", "move_id") if key not in data]
    if missing:
        raise ContentError(f"{label}: missing required field(s): {', '.join(missing)}")
    return {
        "from": _int_value(f"{label}.from", data["from"], 0, 0xFFFF),
        "to": _int_value(f"{label}.to", data["to"], 0, 0xFFFF),
        "button": _move_button(data["button"], f"{label}.button"),
        "move_id": _int_value(f"{label}.move_id", data["move_id"], 0, 255),
    }


def _norm_move(raw: object, label: str) -> tuple[dict[str, object], int, int, bool]:
    """Validate one ``moves[]`` entry; returns (normalized, start, end, has_air)."""
    data = _require_mapping(label, raw)
    _reject_unknown(label, data, _MOVE_ALLOWED)
    missing = [key for key in ("id", "motion", "end") if key not in data]
    if missing:
        raise ContentError(f"{label}: missing required field(s): {', '.join(missing)}")
    move_id = _int_value(f"{label}.id", data["id"], 0, 255)
    motion = _int_value(f"{label}.motion", data["motion"], 0, 0xFFFF)
    start = _int_value(f"{label}.start", data.get("start", 0), 0, 0xFFFF)
    end = _int_value(f"{label}.end", data["end"], 0, 0xFFFF)
    if start >= end:
        raise ContentError(f"{label}: start must be < end (got start={start}, end={end})")
    if end > CUSTOM_MOVE_END_RANGE[1]:
        raise ContentError(f"{label}.end out of range 1..3600: {end}")
    out: dict[str, object] = {"id": move_id}
    if "button" in data and data["button"] is not None:
        out["button"] = _move_button(data["button"], f"{label}.button")
    if "replace" in data and data["replace"] is not None:
        out["replace"] = _int_value(f"{label}.replace", data["replace"], *CUSTOM_REPLACE_RANGE)
    out["motion"] = motion
    if "start" in data and data["start"] is not None:
        out["start"] = start
    out["end"] = end
    if "blend" in data and data["blend"] is not None:
        out["blend"] = _int_value(f"{label}.blend", data["blend"], *CUSTOM_MOVE_BLEND_RANGE)
    if "rate" in data and data["rate"] is not None:
        out["rate"] = _int_value(f"{label}.rate", data["rate"], *CUSTOM_MOVE_RATE_RANGE)
    if "stamina" in data and data["stamina"] is not None:
        out["stamina"] = _int_value(f"{label}.stamina", data["stamina"], 0, 255)
    if "steer" in data and data["steer"] is not None:
        out["steer"] = _bool_value(f"{label}.steer", data["steer"])
    if "upright" in data and data["upright"] is not None:
        out["upright"] = _bool_value(f"{label}.upright", data["upright"])
    if "air" in data and data["air"] is not None:
        out["air"] = _norm_air(data["air"], f"{label}.air")
    hits: list[dict[str, object]] = []
    raw_hits = data.get("hits")
    if raw_hits is not None:
        if not isinstance(raw_hits, Sequence) or isinstance(raw_hits, (str, bytes, bytearray)):
            raise ContentError(f"{label}.hits must be an array of hit tables")
        hits = [_norm_hit(item, f"{label}.hits[{index}]") for index, item in enumerate(raw_hits)]
    if hits:
        out["hits"] = hits
    branches: list[dict[str, object]] = []
    raw_branches = data.get("branches")
    if raw_branches is not None:
        if not isinstance(raw_branches, Sequence) or isinstance(raw_branches, (str, bytes, bytearray)):
            raise ContentError(f"{label}.branches must be an array of branch tables")
        branches = [_norm_branch(item, f"{label}.branches[{index}]") for index, item in enumerate(raw_branches)]
    if branches:
        out["branches"] = branches
    if "next" in data and data["next"] is not None:
        out["next"] = _int_value(f"{label}.next", data["next"], 0, 255)
    if "art_cancel" in data and data["art_cancel"] is not None:
        out["art_cancel"] = _int_value(f"{label}.art_cancel", data["art_cancel"], 0, 0xFFFF)
    # Helpers used by cross-move validation (kept beside the normalized dict).
    has_air = "air" in out
    air = out.get("air")
    if isinstance(air, dict):
        if not air.get("from_air", False) and float(air["vertical"]) <= 0.0:
            raise ContentError(f"{label}.air.vertical must be > 0 unless from_air=true: {air['vertical']!r}")
        if air.get("from_air", False) and "replace" in out:
            raise ContentError(f"{label}.air.from_air=true cannot be combined with replace")
        if "art_cancel" in out:
            raise ContentError(f"{label}.air cannot be combined with art_cancel")
    if "art_cancel" in out and not (start <= int(out["art_cancel"]) < end):
        raise ContentError(
            f"{label}.art_cancel must be inside the move window start..end-1 ({start}..{end - 1}): {out['art_cancel']}"
        )
    return out, start, end, has_air


def _norm_hunter_art(raw: object, label: str) -> dict[str, object]:
    data = _require_mapping(label, raw)
    _reject_unknown(label, data, _HUNTER_ART_ALLOWED)
    missing = [key for key in ("id", "name", "cost", "move_id") if key not in data]
    if missing:
        raise ContentError(f"{label}: missing required field(s): {', '.join(missing)}")
    art_id = _int_value(f"{label}.id", data["id"], 191, 0xFFFF)
    name = data["name"]
    if not isinstance(name, str) or not name or "\x00" in name:
        raise ContentError(f"{label}.name must be a non-empty string of 1..63 UTF-8 bytes without NUL")
    if not (1 <= len(name.encode("utf-8")) <= 63):
        raise ContentError(f"{label}.name must be 1..63 UTF-8 bytes: got {len(name.encode('utf-8'))}")
    details = data.get("details", "")
    if details is None:
        details = ""
    if not isinstance(details, str) or "\x00" in details:
        raise ContentError(f"{label}.details must be a string without NUL")
    if len(details.encode("utf-8")) > 384:
        raise ContentError(f"{label}.details must be at most 384 UTF-8 bytes: got {len(details.encode('utf-8'))}")
    cost = _int_value(f"{label}.cost", data["cost"], 1, 0xFFFF)
    move_id = _int_value(f"{label}.move_id", data["move_id"], 0, 255)
    out: dict[str, object] = {"id": art_id, "name": name}
    if details:
        out["details"] = details
    out["cost"] = cost
    if "sp" in data and data["sp"] is not None:
        sp = _require_mapping(f"{label}.sp", data["sp"])
        _reject_unknown(f"{label}.sp", sp, _SP_ALLOWED)
        missing_sp = [key for key in ("template", "cost") if key not in sp]
        if missing_sp:
            raise ContentError(f"{label}.sp: missing required field(s): {', '.join(missing_sp)}")
        template = _int_value(f"{label}.sp.template", sp["template"], 1, 190)
        sp_cost = _int_value(f"{label}.sp.cost", sp["cost"], 1, 0xFFFF)
        if sp_cost < cost:
            raise ContentError(f"{label}.sp.cost must be >= the normal art cost ({cost}): {sp_cost}")
        out["sp"] = {"template": template, "cost": sp_cost}
    out["move_id"] = move_id
    return out


def _validate_custom_program(
    moves: list[dict[str, object]],
    *,
    starts: list[int],
    ends: list[int],
    arts: list[dict[str, object]],
    motion_banks: tuple[str, ...],
    sync: int | None,
    art_slots: int,
) -> None:
    """Mirror the GU backend ``custom::validate`` / ``Binding::valid`` graph rules."""
    if len(moves) > CUSTOM_MOVE_LIMIT:
        raise ContentError(f"moves supports at most {CUSTOM_MOVE_LIMIT} entries: got {len(moves)}")
    if len(arts) > CUSTOM_HUNTER_ART_LIMIT:
        raise ContentError(f"hunter_arts supports at most {CUSTOM_HUNTER_ART_LIMIT} entries: got {len(arts)}")
    if len(motion_banks) > CUSTOM_MOTION_BANK_LIMIT:
        raise ContentError(f"motion_banks supports at most {CUSTOM_MOTION_BANK_LIMIT} entries: got {len(motion_banks)}")
    if arts and art_slots == 0:
        raise ContentError("hunter_arts require art_slots >= 1 (custom style with 0 Hunter Art slots cannot use custom arts)")
    if sync is not None and not moves:
        raise ContentError("sync requires at least one move (the GU backend rejects sync without moves)")

    # Per-move checks (including hit windows, branches, air rules).
    by_id: dict[int, dict[str, object]] = {}
    from_air: dict[int, bool] = {}
    replace_seen: set[int] = set()
    button_seen: set[tuple[str, bool]] = set()
    for index, move in enumerate(moves):
        label = "moves"
        move_id = int(move["id"])
        start = starts[index]
        end = ends[index]
        if move_id in by_id:
            raise ContentError(f"moves: duplicate move id {move_id}")
        by_id[move_id] = move
        air = move.get("air")
        is_from_air = bool(isinstance(air, dict) and air.get("from_air", False))
        from_air[move_id] = is_from_air
        replace = move.get("replace")
        if replace is not None:
            if int(replace) in replace_seen:
                raise ContentError(f"moves: duplicate replace route {replace}")
            replace_seen.add(int(replace))
        button = move.get("button")
        if button is not None:
            # Backend duplicate rule: same button + same from_air() flag.
            route = (str(button), is_from_air)
            if route in button_seen:
                raise ContentError(
                    f"moves: duplicate button route '{button}' (same button and from_air state must be unique)"
                )
            button_seen.add(route)
        # Motion bank/slot encoding: bank = motion // 1000, slot = motion % 1000.
        motion = int(move["motion"])
        bank = motion // 1000
        slot = motion % 1000
        if bank >= 8 + len(motion_banks):
            raise ContentError(
                f"moves[id={move_id}].motion {motion}: motion bank {bank} is not available "
                f"(base banks 0..7, plus declared motion_banks 8..{7 + len(motion_banks)})"
            )
        slot_limit = 256 if bank < 8 else 128
        if slot >= slot_limit:
            raise ContentError(
                f"moves[id={move_id}].motion {motion}: slot {slot} out of range 0..{slot_limit - 1} for bank {bank}"
            )

        hits = move.get("hits") or []
        assert isinstance(hits, list)
        last = [start, start]
        shots = 0
        for hit_index, hit in enumerate(hits):
            hand = 1 if hit.get("secondary") else 0
            frame = int(hit["frame"])
            duration = int(hit["duration"])
            projectile = hit.get("projectile")
            if frame < start or frame >= end:
                raise ContentError(
                    f"moves[id={move_id}].hits[{hit_index}].frame {frame} must be within start..end-1 ({start}..{end - 1})"
                )
            if projectile is None:
                if frame < last[hand] or frame + duration > end:
                    raise ContentError(
                        f"moves[id={move_id}].hits[{hit_index}] window frame={frame} duration={duration} is unsorted, "
                        f"overlaps the previous hit on the same hand, or extends past end={end}"
                    )
            if hit_index > 0 and frame < int(hits[hit_index - 1]["frame"]):
                raise ContentError(f"moves[id={move_id}].hits must be sorted by frame")
            if duration == 0:
                raise ContentError(f"moves[id={move_id}].hits[{hit_index}].duration must be >= 1")
            if projectile is not None:
                shots += 1
                if hit.get("sweep") is not None:
                    raise ContentError(f"moves[id={move_id}].hits[{hit_index}] cannot combine sweep and projectile")
                if hit.get("secondary"):
                    raise ContentError(f"moves[id={move_id}].hits[{hit_index}] projectile cannot be secondary")
                if duration > 600:
                    raise ContentError(f"moves[id={move_id}].hits[{hit_index}].duration must be <= 600 for projectiles")
                if shots > CUSTOM_PROJECTILE_LIMIT:
                    raise ContentError(
                        f"moves[id={move_id}] uses more than {CUSTOM_PROJECTILE_LIMIT} projectiles in one move"
                    )
            else:
                last[hand] = frame + duration

        branches = move.get("branches") or []
        assert isinstance(branches, list)
        for branch_index, branch in enumerate(branches):
            if not (start <= int(branch["from"]) <= int(branch["to"]) < end):
                raise ContentError(
                    f"moves[id={move_id}].branches[{branch_index}] window from={branch['from']} to={branch['to']} "
                    f"must satisfy start <= from <= to < end ({start}..{end - 1})"
                )
            for previous in branches[:branch_index]:
                if previous["button"] == branch["button"] and int(previous["to"]) >= int(branch["from"]) and int(
                    branch["to"]
                ) >= int(previous["from"]):
                    raise ContentError(
                        f"moves[id={move_id}].branches[{branch_index}] overlaps another branch on button "
                        f"'{branch['button']}'"
                    )

    # Hunter Art entries: must reference an unused move that is not an air-start move.
    reachable: dict[int, bool] = {
        move_id: ("button" in move or "replace" in move) for move_id, move in by_id.items()
    }
    art_move_ids: set[int] = set()
    for index, art in enumerate(arts):
        art_label = f"hunter_arts[{index}]"
        target = int(art["move_id"])
        if target not in by_id:
            raise ContentError(f"{art_label}.move_id {target} does not reference a declared move")
        if from_air[target]:
            raise ContentError(f"{art_label}.move_id {target} cannot be an air-start move")
        if reachable[target]:
            raise ContentError(
                f"{art_label}.move_id {target} is already reachable (button/replace entry or another Hunter Art)"
            )
        reachable[target] = True
        art_move_ids.add(target)
    if len({int(art["id"]) for art in arts}) != len(arts):
        raise ContentError("hunter_arts: duplicate art id")

    def free(move_id: int) -> bool:
        return move_id in by_id and move_id not in art_move_ids

    # Automatic next / branch targets and automatic-loop check.
    for index, move in enumerate(moves):
        move_id = int(move["id"])
        next_id = move.get("next")
        if next_id is not None:
            target = int(next_id)
            if not free(target) or from_air[target]:
                raise ContentError(
                    f"moves[id={move_id}].next {target} must be a free non-air-start move (not an art entry or air move)"
                )
        branches = move.get("branches") or []
        for branch_index, branch in enumerate(branches):
            target = int(branch["move_id"])
            if not free(target):
                raise ContentError(
                    f"moves[id={move_id}].branches[{branch_index}].move_id {target} must be a free move "
                    "(not a Hunter Art entry)"
                )
            if from_air[target] != bool(("air" in move)):
                raise ContentError(
                    f"moves[id={move_id}].branches[{branch_index}].move_id {target} must match the source move's "
                    "air/ground state"
                )
        if next_id is not None:
            cursor: int | None = int(next_id)
            for _ in range(len(moves)):
                if cursor is None:
                    break
                target_move = by_id.get(cursor)
                cursor = int(target_move["next"]) if target_move is not None and target_move.get("next") is not None else None
            if cursor is not None:
                raise ContentError(f"moves[id={move_id}]: automatic next loop (next chain must terminate)")

    # Reachability closure from entries, art moves, next and branches.
    changed = True
    while changed:
        changed = False
        for move in moves:
            move_id = int(move["id"])
            if not reachable.get(move_id, False):
                continue
            targets: list[int] = []
            if move.get("next") is not None:
                targets.append(int(move["next"]))
            targets += [int(branch["move_id"]) for branch in (move.get("branches") or [])]
            for target in targets:
                if not reachable.get(target, False):
                    reachable[target] = True
                    changed = True
    unreachable = sorted(move_id for move_id, ok in reachable.items() if not ok)
    if unreachable:
        raise ContentError(
            "unreachable move(s): "
            + ", ".join(str(move_id) for move_id in unreachable)
            + " (give each move a button/replace entry, a Hunter Art, or a branch/next path from a reachable move)"
        )

    # Every declared private motion bank must actually be used (bank 8+i).
    for index in range(len(motion_banks)):
        if not any(int(move["motion"]) // 1000 == 8 + index for move in moves):
            raise ContentError(
                f"motion_banks[{index}] {motion_banks[index]!r} is unused: no move uses motion bank {8 + index} "
                f"(motion {1000 * (8 + index)}..{1000 * (8 + index) + 127})"
            )


def _prepare_custom_style(
    *,
    base_name: str | None,
    kinds: tuple[int, ...],
    art_slots: int | None,
    arts: object,
    style_id: int | None,
    controller: object,
    controller_input: object,
    moves: object,
    hunter_arts: object,
    motion_banks: object,
    sync: object,
) -> StyleSpec:
    if base_name is not None:
        raise ContentError(
            "custom=true style cannot use --base (mhgu.lua rejects base/apply/weapons/commands/gauge/rules and Lua "
            "callbacks on native custom styles; omit base / pass base=None)"
        )
    if controller is None or (isinstance(controller, str) and not controller.strip()):
        raise ContentError(
            "--controller is required for custom=true style: stock, swap_x_a or registered"
        )
    if not isinstance(controller, str) or controller.strip() not in CUSTOM_CONTROLLERS:
        raise ContentError(f"--controller must be one of: {', '.join(CUSTOM_CONTROLLERS)}: {controller!r}")
    controller_v = controller.strip()
    controller_input_v: str | None = None
    if controller_input is not None and not (isinstance(controller_input, str) and not controller_input.strip()):
        if not isinstance(controller_input, str) or controller_input.strip() not in CUSTOM_CONTROLLER_INPUTS:
            raise ContentError(
                f"--controller-input must be one of: {', '.join(CUSTOM_CONTROLLER_INPUTS)}: {controller_input!r}"
            )
        controller_input_v = controller_input.strip()
    if controller_v == "registered":
        if controller_input_v is None:
            raise ContentError(
                "--controller-input is required when --controller registered (stock or swap_x_a); "
                "mhgu.lua rejects a registered controller without a local input mode"
            )
    elif controller_input_v is not None:
        raise ContentError("--controller-input is only valid with --controller registered")
    if len(kinds) != 1:
        raise ContentError(
            "custom=true style requires exactly one hunter kind (mhgu.lua native_batch requires one kind; "
            f"got {list(kinds) or 'none'})"
        )
    if kinds[0] == 12:
        raise ContentError(
            "custom=true style kind 12 (unused GU class 5) is not a valid weapon kind; use 7..11 or 13..21"
        )
    if art_slots is None:
        raise ContentError(
            "--art-slots is required for custom=true style (0..3); mhgu.lua requires an explicit art_slots on "
            "native style rows"
        )
    if style_id is None:
        raise ContentError(
            "--style-id is required for custom=true style (10..65535); mhgu.lua refuses to auto-allocate a native "
            "style_id and the backend Binding needs an explicit ID"
        )
    art_filter = _custom_art_filter(arts)
    sync_v = _custom_sync(sync)
    banks = _custom_motion_bank(motion_banks)
    raw_moves = moves
    if raw_moves is None:
        raw_moves = []
    if not isinstance(raw_moves, Sequence) or isinstance(raw_moves, (str, bytes, bytearray)):
        raise ContentError("moves must be an array of move tables (or pass --moves-file FILE with a JSON array)")
    raw_arts = hunter_arts
    if raw_arts is None:
        raw_arts = []
    if not isinstance(raw_arts, Sequence) or isinstance(raw_arts, (str, bytes, bytearray)):
        raise ContentError(
            "hunter_arts must be an array of art tables (or pass --hunter-arts-file FILE with a JSON array)"
        )
    moves_norm: list[dict[str, object]] = []
    starts: list[int] = []
    ends: list[int] = []
    airs: list[bool] = []
    for index, raw in enumerate(raw_moves):
        move, start, end, has_air = _norm_move(raw, f"moves[{index}]")
        moves_norm.append(move)
        starts.append(start)
        ends.append(end)
        airs.append(has_air)
    arts_norm = [_norm_hunter_art(raw, f"hunter_arts[{index}]") for index, raw in enumerate(raw_arts)]
    _validate_custom_program(
        moves_norm, starts=starts, ends=ends, arts=arts_norm,
        motion_banks=banks, sync=sync_v, art_slots=art_slots,
    )
    return StyleSpec(
        base=None,
        base_index=None,
        kinds=kinds,
        art_slots=art_slots,
        arts=art_filter,
        style_id=style_id,
        custom=True,
        controller=controller_v,
        controller_input=controller_input_v,
        motion_banks=banks,
        moves=tuple(moves_norm),
        hunter_arts=tuple(arts_norm),
        sync=sync_v,
    )


def _prepare_style(
    *,
    base: object,
    kinds: object,
    weapon_kinds: object,
    art_slots: object,
    arts: object,
    style_id: object,
    custom: object = False,
    controller: object = None,
    controller_input: object = None,
    moves: object = None,
    hunter_arts: object = None,
    motion_banks: object = None,
    sync: object = None,
) -> StyleSpec:
    """Validate style parameters and return a :class:`StyleSpec`.

    ``custom=False`` keeps the static (non-``custom``) slice unchanged; with
    ``custom=True`` the native custom-style fields are validated against
    ``mhgu.lua`` and the GU backend validators.
    """
    if not isinstance(custom, bool):
        raise ContentError(f"--custom must be a boolean: {custom!r}")
    # ``weapon_kinds`` is an alias for ``kinds`` (the CLI exposes ``--kinds``).
    # It wins over the default ``gs``; two explicit conflicting values are an
    # error instead of silently picking one.
    if weapon_kinds is not None:
        if kinds in (None, DEFAULT_STYLE_KINDS) or kinds == weapon_kinds:
            kinds = weapon_kinds
        else:
            raise ContentError(f"--kinds and --weapon-kinds conflict: {kinds!r} vs {weapon_kinds!r}")
    base_name, base_index = _normalize_style_base(base)
    kinds_v = _normalize_style_kinds(kinds)
    if not custom:
        for flag, value in (
            ("controller", controller), ("controller_input", controller_input), ("moves", moves),
            ("hunter_arts", hunter_arts), ("motion_banks", motion_banks), ("sync", sync),
        ):
            if value is not None:
                raise ContentError(f"{flag.replace('_', '-')} requires custom=true style (--type style --custom)")
        return StyleSpec(
            base=base_name,
            base_index=base_index,
            kinds=kinds_v,
            art_slots=_normalize_style_art_slots(art_slots),
            arts=_normalize_style_arts(arts),
            style_id=_normalize_style_id(style_id),
        )
    return _prepare_custom_style(
        base_name=base_name,
        kinds=kinds_v,
        art_slots=_normalize_style_art_slots(art_slots),
        arts=arts,
        style_id=_normalize_style_id(style_id),
        controller=controller,
        controller_input=controller_input,
        moves=moves,
        hunter_arts=hunter_arts,
        motion_banks=motion_banks,
        sync=sync,
    )


def _style_lua(
    key: str,
    *,
    name: tuple[str, dict[str, str]],
    description: tuple[str, dict[str, str]],
    style: StyleSpec,
) -> str:
    """Render the ``mhgu.style`` declaration (static or ``custom=true`` native path)."""
    if style.custom:
        lines = [f"mhgu.style({lua_string(key)}, {{", *_text_field_lines(name, description)]
        lines += [
            "    custom = true,",
            f"    controller = {lua_string(style.controller or '')},",
        ]
        if style.controller == "registered":
            lines.append(f"    controller_input = {lua_string(style.controller_input or '')},")
        lines += [
            f"    style_id = {style.style_id},",
            "    kinds = { " + ", ".join(str(kind) for kind in style.kinds) + " },",
            f"    art_slots = {style.art_slots},",
        ]
        if style.arts:
            lines.append("    arts = { " + ", ".join(str(art) for art in style.arts) + " },")
        if style.motion_banks:
            lines.append("    motion_banks = { " + ", ".join(lua_string(path) for path in style.motion_banks) + " },")
        if style.sync is not None:
            lines.append(f"    sync = {style.sync},")
        if style.moves:
            lines.append("    moves = {")
            lines.extend(f"        {_lua_value(move)}," for move in style.moves)
            lines.append("    },")
        if style.hunter_arts:
            lines.append("    hunter_arts = {")
            lines.extend(f"        {_lua_value(art)}," for art in style.hunter_arts)
            lines.append("    },")
        lines.append("})")
        return "\n".join(lines)
    # Static (non-custom) declaration; output must stay byte-identical to the M3 slice.
    lines = [f"mhgu.style({lua_string(key)}, {{", *_text_field_lines(name, description)]
    if style.base is not None:
        lines.append(f"    base = {lua_string(style.base)},")
    if style.kinds:
        lines.append("    kinds = { " + ", ".join(str(kind) for kind in style.kinds) + " },")
    if style.art_slots is not None:
        lines.append(f"    art_slots = {style.art_slots},")
    if style.arts:
        lines.append("    arts = { " + ", ".join(str(art) for art in style.arts) + " },")
    if style.style_id is not None:
        lines.append(f"    style_id = {style.style_id},")
    lines.append("})")
    return "\n".join(lines)


# --------------------------------------------------------------------------- metadata/native declarations


def _prepare_optional_name(name: object, name_locales: object) -> tuple[str, dict[str, str]]:
    """Like :func:`_prepare_name` but allows omitting the name (metadata kinds)."""
    locales = _normalize_locales("name-locale", name_locales)
    plain = _plain_text("name", name, collapse=True)
    if locales:
        if plain and "en" not in locales:
            locales["en"] = plain
        return plain, locales
    return plain, {}


def _check_text_nul(label: str, plain: str, locales: Mapping[str, str]) -> None:
    """Reject NUL in text that the backend passes through a C string (CString)."""
    for value in (plain, *locales.values()):
        if "\x00" in value:
            raise ContentError(f"{label} must not contain NUL characters (native rows use C strings): {value!r}")


def _require_key(label: str, value: object) -> str:
    """Validate a namespaced content key reference (``namespace:path``)."""
    if not isinstance(value, str) or not value or "\x00" in value or not _KEY_RE.fullmatch(value):
        raise ContentError(
            f"{label} must be a namespaced content key matching [a-z0-9_][a-z0-9_.-]*:[a-z0-9_][a-z0-9_./-]* "
            f"(e.g. mod:item/5301): {value!r}"
        )
    return value


def _normalize_materials(value: object, *, native: bool, label: str = "materials") -> tuple[tuple[str | int, int], ...]:
    """Validate recipe materials against ``mhgu.lua`` ``check_materials`` / native rules."""
    if value is None:
        return ()
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes, bytearray)):
        raise ContentError(f"{label} must be an array of {{ item, qty }} tables: {value!r}")
    low_qty, high_qty = NATIVE_RECIPE_MATERIAL_RANGE if native else (1, 9999)
    out: list[tuple[str | int, int]] = []
    for index, raw in enumerate(value, 1):
        entry_label = f"{label}[{index}]"
        entry = _require_mapping(entry_label, raw)
        _reject_unknown(entry_label, entry, {"item", "qty"})
        if "item" not in entry:
            raise ContentError(f"{entry_label}.item is required (namespaced item key or numeric item ID)")
        item = entry["item"]
        if isinstance(item, bool):
            raise ContentError(f"{entry_label}.item must be a namespaced item key or numeric item ID: {item!r}")
        if isinstance(item, str):
            item = _require_key(f"{entry_label}.item", item)
        elif isinstance(item, int):
            if not (1 <= item <= 65534):
                raise ContentError(
                    f"{entry_label}.item numeric item ID out of range 1..65534 (native materials use 1..65534): {item}"
                )
        else:
            raise ContentError(f"{entry_label}.item must be a namespaced item key or numeric item ID: {item!r}")
        qty_raw = entry.get("qty")
        if qty_raw is None:
            qty = 1
        else:
            qty = _int_value(f"{entry_label}.qty", qty_raw, low_qty, high_qty)
        out.append((item, qty))
    return tuple(out)


def _binding_identifier(label: str, value: object) -> str:
    """Validate a preset/template reference name (backend ``validate_effect_identifier``)."""
    if not isinstance(value, str) or not value or "\x00" in value:
        raise ContentError(
            f"{label} must be a non-empty preset/template name string without NUL: {value!r}"
        )
    if len(value.encode("utf-8")) > PRESET_IDENTIFIER_MAX_BYTES:
        raise ContentError(
            f"{label} must be shorter than 128 UTF-8 bytes (backend EffectPresetJson/EffectBindingJson "
            f"identifier limit): {value!r}"
        )
    return value


def _check_template_reference(label: str, name: str, *, store: str) -> str:
    """Validate a template reference against the builtin ``mhgu:*`` template set.

    ``runtime/gu/src/equipment/manager.rs::install`` always registers the
    builtin effect/trait templates; ``bindings.rs::validate_template_descriptor``
    rejects every non-builtin ``mhgu:*`` template registration, so an unknown
    ``mhgu:*`` name can never resolve.  Non-``mhgu:*`` template names belong to
    provider mods and are passed through.
    """
    if not name.startswith("mhgu:"):
        return name
    builtins = BUILTIN_EFFECT_TEMPLATES if store == "effect" else BUILTIN_TRAIT_TEMPLATES
    other = BUILTIN_TRAIT_TEMPLATES if store == "effect" else BUILTIN_EFFECT_TEMPLATES
    if name in builtins:
        return name
    if name in other:
        raise ContentError(
            f"{label}: {name!r} is a builtin {'trait' if store == 'effect' else 'effect'} template, "
            f"not a {store} template (builtin {store} templates: {', '.join(builtins)})"
        )
    raise ContentError(
        f"{label}: unknown builtin mhgu:* template {name!r}; builtin {store} templates: {', '.join(builtins)}. "
        "The mhgu: namespace is reserved for builtin templates (the backend rejects non-builtin mhgu:* template "
        "registrations), so use a custom provider template name instead (a template provided by another mod)"
    )


def _check_preset_reference(label: str, name: str) -> str:
    """Reject ``mhgu:*`` preset references (reserved for builtin templates)."""
    if name.startswith("mhgu:"):
        raise ContentError(
            f"{label}: {name!r} uses the reserved mhgu:* namespace, which only holds builtin template names; "
            "reference builtin templates with the `template` field/key instead of `preset`"
        )
    return name


def _native_json_value(label: str, value: object, *, depth: int) -> object:
    """Validate a value that ``mhgu.lua`` ``native_json`` must encode.

    Mirrors ``native_json``: numbers must be integers/floats with
    ``math.abs(value) <= 4294967295``, strings must not contain NUL, objects
    need string keys, and tables are asserted ``depth < 16`` from the batch
    root.  JSON ``null`` cannot survive a Lua table literal (``{k = nil}`` is
    no key at all), so it is rejected instead of silently dropped.
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        if isinstance(value, float) and (value != value or value in (float("inf"), float("-inf"))):
            raise ContentError(f"{label} must be a finite number: {value!r}")
        if abs(value) > NATIVE_JSON_MAX_ABS:
            raise ContentError(
                f"{label} numeric magnitude exceeds 4294967295 (mhgu.lua native_json only encodes numbers with "
                f"math.abs(value) <= 4294967295): {value!r}"
            )
        return value
    if isinstance(value, str):
        if "\x00" in value:
            raise ContentError(f"{label} must not contain NUL (native JSON strings are C strings): {value!r}")
        return value
    if isinstance(value, Mapping):
        if not value:
            raise ContentError(
                f"{label} must not be an empty object/table: mhgu.lua native_json encodes an empty Lua table as JSON "
                "[] (array), not {}, so the backend would reject it where an object is required (e.g. params); omit "
                "the key instead"
            )
        if depth > NATIVE_JSON_MAX_DEPTH:
            raise ContentError(
                f"{label}: table nesting exceeds mhgu.lua native_json depth limit (tables are asserted depth < 16 "
                f"from the batch root; reached depth {depth + 1})"
            )
        out: dict[str, object] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise ContentError(f"{label}: object keys must be strings: {key!r}")
            if "\x00" in key:
                raise ContentError(f"{label}: object keys must not contain NUL (Lua/native JSON keys are C strings): {key!r}")
            if item is None:
                raise ContentError(
                    f"{label}.{key} must not be null: JSON null cannot be represented in a Lua table through "
                    "mhgu.native_rows (omit the key instead)"
                )
            out[key] = _native_json_value(f"{label}.{key}", item, depth=depth + 1)
        return out
    if isinstance(value, (list, tuple)):
        if depth > NATIVE_JSON_MAX_DEPTH:
            raise ContentError(
                f"{label}: table nesting exceeds mhgu.lua native_json depth limit (tables are asserted depth < 16 "
                f"from the batch root; reached depth {depth + 1})"
            )
        out_list: list[object] = []
        for index, item in enumerate(value, 1):
            if item is None:
                raise ContentError(
                    f"{label}[{index}] must not be null: JSON null cannot be represented in a Lua table through "
                    "mhgu.native_rows (remove the entry instead)"
                )
            out_list.append(_native_json_value(f"{label}[{index}]", item, depth=depth + 1))
        return out_list
    raise ContentError(
        f"{label} has a value mhgu.lua native_json cannot encode ({type(value).__name__}): {value!r}"
    )


def _normalize_params(label: str, value: object, *, base_depth: int) -> dict[str, object]:
    """Validate a preset/binding ``params`` JSON object (Lua ``native_json`` limits)."""
    if not isinstance(value, Mapping):
        raise ContentError(f"{label} must be a JSON object/table of template parameters: {value!r}")
    for key in value:
        if not isinstance(key, str):
            raise ContentError(f"{label}: parameter names must be strings: {key!r}")
    normalized = _native_json_value(label, value, depth=base_depth)
    assert isinstance(normalized, dict)
    return normalized


def _normalize_bindings(kind: str, value: object, *, owner: str, base_depth: int = 5) -> tuple[object, ...]:
    """Validate armor/weapon ``effects``/``traits`` bindings (backend ``EffectBindingJson``).

    A bare string in ``effects`` is a preset reference
    (``BindingRef::Preset``); a bare string in ``traits`` is the Auto shorthand
    (trait preset if registered, otherwise template name).  Detailed objects
    carry exactly one of ``template``/``preset`` plus optional ``params``.

    ``base_depth`` is the nesting depth of the ``params`` object from the batch
    root (``mhgu.lua`` ``native_json`` asserts tables ``depth < 16``): armor
    rows are ``batch -> armor -> row -> effects -> binding -> params`` (5),
    raw weapon rows are ``batch -> weapons -> group -> equipments -> row ->
    effects -> binding -> params`` (7).
    """
    label = f"{owner}.{kind}"
    if value is None:
        return ()
    if isinstance(value, (str, bytes, bytearray, Mapping)) or not isinstance(value, Sequence):
        raise ContentError(
            f"{label} must be an array of preset/template names or {{template|preset, params?}} objects: {value!r}"
        )
    store = "effect" if kind == "effects" else "trait"
    out: list[object] = []
    for index, raw in enumerate(value, 1):
        item_label = f"{label}[{index}]"
        if isinstance(raw, str):
            name = _binding_identifier(item_label, raw)
            if kind == "effects":
                if name.startswith("mhgu:"):
                    raise ContentError(
                        f"{item_label}: bare effect bindings resolve as effect presets only (backend "
                        "BindingRef::Preset); mhgu:* names are builtin templates, not presets — bind a preset "
                        "(effect_preset) or use a detailed binding object {template = ..., params = ...}"
                    )
            elif name.startswith("mhgu:"):
                _check_template_reference(item_label, name, store="trait")
            out.append(name)
            continue
        entry = _require_mapping(item_label, raw)
        _reject_unknown(item_label, entry, BINDING_FIELDS)
        template_raw = entry.get("template")
        preset_raw = entry.get("preset")
        if template_raw is not None and preset_raw is not None:
            raise ContentError(
                f"{item_label}: cannot specify both template and preset (backend compile_effect_ref_and_params)"
            )
        if template_raw is None and preset_raw is None:
            raise ContentError(
                f"{item_label}: must specify either template or preset (backend compile_effect_ref_and_params)"
            )
        normalized: dict[str, object] = {}
        if template_raw is not None:
            template = _binding_identifier(f"{item_label}.template", template_raw)
            _check_template_reference(f"{item_label}.template", template, store=store)
            normalized["template"] = template
        else:
            preset = _binding_identifier(f"{item_label}.preset", preset_raw)
            _check_preset_reference(f"{item_label}.preset", preset)
            normalized["preset"] = preset
        params_raw = entry.get("params")
        if params_raw is not None:
            normalized["params"] = _normalize_params(f"{item_label}.params", params_raw, base_depth=base_depth)
        out.append(normalized)
    return tuple(out)


def _reject_stray_bundle_args(
    ctype: str,
    *,
    effects: object,
    traits: object,
    template: object,
    preset: object,
    params: object,
) -> None:
    """Reject armor/weapon/preset-only keyword arguments on other bundle/metadata types."""
    if template is not None or preset is not None or params is not None:
        raise ContentError(
            f"--template/--preset/--params are only valid with --type effect_preset or --type trait_preset "
            f"(got --type {ctype})"
        )
    if effects is not None or traits is not None:
        raise ContentError(
            f"--effects/--traits are only valid with --type armor or --type weapon (got --type {ctype})"
        )


def _check_binding_target_type(ctype: str, effects: object, traits: object) -> None:
    """Reject ``effects``/``traits`` on types whose native rows cannot carry bindings.

    The GU backend accepts ``EffectBindingJson`` arrays on native weapon rows
    (``NativeWeaponJson``), armor rows (``ArmorEquipmentJson``) and extended
    weapon rows (``ExtendedWeaponJson``), and binds them to equipment targets.
    Item rows (``runtime/gu/src/item/manifest.rs`` ``JsonItemEntry``) have
    ``deny_unknown_fields`` and **no** ``effects``/``traits`` fields, and items
    are not equipment binding targets; the builder therefore rejects bindings
    on ``item`` instead of emitting rows the backend would reject.
    """
    if effects is None and traits is None:
        return
    if ctype == "item":
        raise ContentError(
            "--effects/--traits are not supported for item: the GU item manifest (`runtime/gu/src/item/manifest.rs` "
            "`JsonItemEntry`) has `deny_unknown_fields` and no `effects`/`traits` fields, and items are not equipment "
            "binding targets (`EquipmentTarget` covers weapon/armor); bind presets/templates on a native `armor` or "
            "`weapon` row instead"
        )
    if ctype not in ("armor", "weapon"):
        raise ContentError(
            f"--effects/--traits are only valid with --type armor or --type weapon (got --type {ctype})"
        )


def _normalize_preset_binding(
    key: str,
    *,
    template: object,
    preset: object,
    params: object,
    store: str,
    label: str,
) -> dict[str, object]:
    """Validate one preset definition ``{template|preset, params?}``."""
    if template is not None and preset is not None:
        raise ContentError(
            f"{label} {key!r}: cannot specify both template and preset (backend compile_effect_ref_and_params)"
        )
    if template is None and preset is None:
        raise ContentError(
            f"{label} {key!r}: must specify either template or preset (backend compile_effect_ref_and_params)"
        )
    binding: dict[str, object] = {}
    if template is not None:
        name = _binding_identifier(f"{label} {key!r}.template", template)
        _check_template_reference(f"{label} {key!r}.template", name, store=store)
        binding["template"] = name
    else:
        name = _binding_identifier(f"{label} {key!r}.preset", preset)
        _check_preset_reference(f"{label} {key!r}.preset", name)
        binding["preset"] = name
    if params is not None:
        # batch(0) -> effect_presets/trait_presets(1) -> entry object(2) -> params(3)
        binding["params"] = _normalize_params(f"{label} {key!r}.params", params, base_depth=3)
    return binding


def _normalize_amulet_bundle(raw: object, *, label: str = "amulet native") -> dict[str, list[dict[str, object]]]:
    """Validate one native ``amulets`` bundle (``tiers`` + ``skill_pools`` + ``slot_pools``).

    Mirrors ``runtime/gu/src/equipment/manifest.rs`` ``AmuletsSectionJson``
    (``deny_unknown_fields``, tier id 11..255, skill pool 0..7, slot pool 0..3,
    exactly four probabilities each 0..255 summing <= 100) plus the builder's
    semantic guard ``min_value <= max_value`` (the GU backend only checks the
    i8 range).
    """
    data = _require_mapping(label, raw)
    _reject_unknown(label, data, AMULET_SECTION_FIELDS)
    out: dict[str, list[dict[str, object]]] = {"tiers": [], "skill_pools": [], "slot_pools": []}
    tiers_raw = data.get("tiers")
    if tiers_raw is not None:
        if isinstance(tiers_raw, (str, bytes, bytearray, Mapping)) or not isinstance(tiers_raw, Sequence):
            raise ContentError(f"{label}.tiers must be an array of tier objects: {tiers_raw!r}")
        seen_ids: set[int] = set()
        for index, raw_tier in enumerate(tiers_raw, 1):
            tier_label = f"{label}.tiers[{index}]"
            tier = _require_mapping(tier_label, raw_tier)
            _reject_unknown(tier_label, tier, AMULET_TIER_FIELDS)
            if "id" not in tier:
                raise ContentError(f"{tier_label}.id is required (native amulet tier index 11..255)")
            tier_id = _int_value(f"{tier_label}.id", tier["id"], *AMULET_TIER_ID_RANGE)
            if tier_id in seen_ids:
                raise ContentError(f"{label}: duplicate amulet tier id {tier_id} (tier indices must be unique)")
            seen_ids.add(tier_id)
            name_raw = tier.get("name")
            if not isinstance(name_raw, str) or not name_raw:
                raise ContentError(
                    f"{tier_label}.name must be a non-empty plain string (native amulet rows store strings; "
                    f"localized tables are not emitted by the builder): {name_raw!r}"
                )
            if "\x00" in name_raw:
                raise ContentError(f"{tier_label}.name must not contain NUL: {name_raw!r}")
            details_raw = tier.get("details")
            if details_raw is None:
                details_raw = name_raw
            if not isinstance(details_raw, str) or "\x00" in details_raw:
                raise ContentError(
                    f"{tier_label}.details must be a plain string without NUL (defaults to name when omitted): "
                    f"{details_raw!r}"
                )
            price = _int_value(f"{tier_label}.price", tier.get("price", 0), *AMULET_TIER_PRICE_RANGE)
            rarity = _int_value(f"{tier_label}.rarity", tier.get("rarity", 1), *AMULET_TIER_RARITY_RANGE)
            out["tiers"].append(
                {"id": tier_id, "name": name_raw, "details": details_raw, "price": price, "rarity": rarity}
            )
    skill_raw = data.get("skill_pools")
    if skill_raw is not None:
        if isinstance(skill_raw, (str, bytes, bytearray, Mapping)) or not isinstance(skill_raw, Sequence):
            raise ContentError(f"{label}.skill_pools must be an array of skill pool objects: {skill_raw!r}")
        for index, raw_skill in enumerate(skill_raw, 1):
            skill_label = f"{label}.skill_pools[{index}]"
            skill = _require_mapping(skill_label, raw_skill)
            _reject_unknown(skill_label, skill, AMULET_SKILL_FIELDS)
            missing = [field for field in AMULET_SKILL_FIELDS if field not in skill]
            if missing:
                raise ContentError(
                    f"{skill_label}: missing required field(s): {', '.join(missing)} "
                    f"(native amulet skill rows need pool, skill_type, min_value, max_value)"
                )
            pool = _int_value(f"{skill_label}.pool", skill["pool"], *AMULET_SKILL_POOL_RANGE)
            skill_type = _int_value(f"{skill_label}.skill_type", skill["skill_type"], *AMULET_SKILL_TYPE_RANGE)
            min_value = _int_value(f"{skill_label}.min_value", skill["min_value"], *AMULET_SKILL_VALUE_RANGE)
            max_value = _int_value(f"{skill_label}.max_value", skill["max_value"], *AMULET_SKILL_VALUE_RANGE)
            if min_value > max_value:
                raise ContentError(
                    f"{skill_label}: min_value {min_value} must be <= max_value {max_value} "
                    "(builder guard; the GU backend only checks the i8 range -128..127)"
                )
            out["skill_pools"].append(
                {"pool": pool, "skill_type": skill_type, "min_value": min_value, "max_value": max_value}
            )
    slot_raw = data.get("slot_pools")
    if slot_raw is not None:
        if isinstance(slot_raw, (str, bytes, bytearray, Mapping)) or not isinstance(slot_raw, Sequence):
            raise ContentError(f"{label}.slot_pools must be an array of slot pool objects: {slot_raw!r}")
        for index, raw_slot in enumerate(slot_raw, 1):
            slot_label = f"{label}.slot_pools[{index}]"
            slot = _require_mapping(slot_label, raw_slot)
            _reject_unknown(slot_label, slot, AMULET_SLOT_FIELDS)
            missing = [field for field in AMULET_SLOT_FIELDS if field not in slot]
            if missing:
                raise ContentError(
                    f"{slot_label}: missing required field(s): {', '.join(missing)} "
                    "(native amulet slot rows need pool and probs)"
                )
            pool = _int_value(f"{slot_label}.pool", slot["pool"], *AMULET_SLOT_POOL_RANGE)
            probs_raw = slot["probs"]
            if isinstance(probs_raw, (str, bytes, bytearray, Mapping)) or not isinstance(probs_raw, Sequence):
                raise ContentError(
                    f"{slot_label}.probs must be an array of exactly {AMULET_SLOT_PROBS_LEN} integers 0..255: "
                    f"{probs_raw!r}"
                )
            if len(probs_raw) != AMULET_SLOT_PROBS_LEN:
                raise ContentError(
                    f"{slot_label}.probs must contain exactly {AMULET_SLOT_PROBS_LEN} probabilities for 0..3 slots: "
                    f"got {len(probs_raw)}"
                )
            probs = [
                _int_value(f"{slot_label}.probs[{position}]", value, *AMULET_SLOT_PROB_RANGE)
                for position, value in enumerate(probs_raw, 1)
            ]
            total = sum(probs)
            if total > AMULET_SLOT_SUM_MAX:
                raise ContentError(
                    f"{slot_label}: probs sum {total} > {AMULET_SLOT_SUM_MAX} "
                    "(slot probabilities for 0..3 slots must sum to at most 100)"
                )
            out["slot_pools"].append({"pool": pool, "probs": probs})
    if not (out["tiers"] or out["skill_pools"] or out["slot_pools"]):
        raise ContentError(
            f"{label}: amulets bundle is empty; provide at least one non-empty tiers/skill_pools/slot_pools entry "
            "(an empty amulets object does not count as content for the GU backend)"
        )
    return out


def _resolved_text(plain: str, locales: Mapping[str, str]) -> str:
    """Resolve a builder name/description like ``mhgu.lua`` ``text()`` (default locale ``zh``).

    ``mhgu.lua`` resolves locale tables with ``M.locale`` (default ``zh``), then
    the fallback order ``zh``, ``en``, ``ja``, ``zhT``, ``ko`` and finally any
    string value.  Builder locale keys are ``en, es, zh, ko, ja, fr, de, ru``;
    the builder picks the first present in the deterministic order ``zh``,
    ``en``, ``ja``, ``ko``, then the remaining builder locales.  Native rows
    (and the inline ``weapon_piece`` metadata) store this single resolved
    string, mirroring the upstream native-row helpers exactly.
    """
    if not locales:
        return plain
    for lang in ("zh", "en", "ja", "ko", "fr", "de", "es", "ru"):
        value = locales.get(lang)
        if value:
            return value
    return plain or next(iter(locales.values()))


def _weapon_native_level(row: Mapping[str, int]) -> dict[str, int]:
    """Map one builder weapon level row to the raw ``NativeWeaponLevelJson`` keys.

    Mirrors ``mhgu.lua`` ``native_batch``: copy the stat row and rename
    ``kire_type``/``kire_level`` to the native ``sharpness_type``/
    ``sharpness_level``; optional ``slots``/``affinity``/``defense`` survive.
    """
    out: dict[str, int] = {"attack": row["attack"], "sharpness_type": row["kire_type"]}
    if "kire_level" in row:
        out["sharpness_level"] = row["kire_level"]
    if "slots" in row:
        out["slots"] = row["slots"]
    if "affinity" in row:
        out["affinity"] = row["affinity"]
    if "defense" in row:
        out["defense"] = row["defense"]
    return out


def _weapon_raw_group(
    *,
    data_id: int,
    name: tuple[str, dict[str, str]],
    description: tuple[str, dict[str, str]],
    price: int,
    model_id: int,
    rarity: int,
    weapon_kind: str,
    levels: list[dict[str, int]],
    effects: tuple[object, ...],
    traits: tuple[object, ...],
) -> dict[str, object]:
    """Build one raw ``weapons`` batch group for a bound native weapon.

    The row mirrors what ``mhgu.lua`` ``native_batch`` emits for
    ``mhgu.weapon(..., { native = true })`` (same keys/values) plus the
    ``effects``/``traits`` arrays accepted by the GU backend
    ``NativeWeaponJson`` (``runtime/gu/src/equipment/manifest.rs``).
    """
    name_text = _resolved_text(*name)
    details_text = _resolved_text(*description) or name_text
    row: dict[str, object] = {
        "id": data_id,
        "name": name_text,
        "details": details_text,
        "price": price,
        "model_id": model_id,
        "rarity": rarity,
        "levels": [_weapon_native_level(level) for level in levels],
    }
    if effects:
        row["effects"] = list(effects)
    if traits:
        row["traits"] = list(traits)
    return {"weapon": WEAPON_KIND_IDS[weapon_kind] - 7, "equipments": [row]}


def _weapon_binding_claim_lua(entry: Declaration) -> str:
    """Render the inline ``weapon_piece`` claim + ``content_meta`` for a raw binding weapon row.

    Native weapons emitted through ``mhgu.weapon(..., { native = true })`` get
    ``rm.content_claim("weapon_piece", data_id)`` in ``apply_weapons`` and a
    ``weapon_piece`` content metadata record in ``export_content_meta``.  A
    weapon carrying ``effects``/``traits`` bindings bypasses ``mhgu.weapon``
    (``WEAPON_FIELDS``/``native_batch`` do not expose those fields) and is
    emitted as a raw ``weapons`` row via ``mhgu.native_rows``; this block
    replicates the same claim + metadata with the same fields and host
    conditions (``content_meta`` is written even when the host lacks
    ``content_claim``/``content_alloc``, like ``mhgu.lua`` does for explicit
    ``data_id``).
    """
    data_id = entry.native_id
    if data_id is None:  # pragma: no cover - internal shape
        raise ContentError(f"internal: native weapon {entry.key!r} has no data_id")
    kind = WEAPON_KIND_IDS.get(entry.weapon_kind or "", 0)
    name_text = _resolved_text(*entry.name)
    meta = json.dumps(
        {
            "id": entry.key,
            "name": name_text,
            "piece_id": data_id,
            "kind": kind,
            "base_id": 1,
            "icon_slot": None,
            "style": None,
            "obtain_box": False,
            "box_level": 1,
            "obtain": None,
            "instance": None,
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )
    hex_id = f"0x{data_id:x}"
    return "\n".join(
        [
            f"-- Native weapon `{entry.key}`: raw `weapons` row with effects/traits bindings (upstream `mhgu.weapon`",
            "-- does not expose effects/traits). Replicate the `weapon_piece` claim/content_meta side effects that",
            "-- `mhgu.weapon(..., { native = true })` performs in `apply_weapons`/`export_content_meta`.",
            "do",
            f"    local data_id = {data_id}",
            '    local host_ids = type(rm.content_claim) == "function" and type(rm.content_alloc) == "function"',
            "    if host_ids then",
            '        local ok, err = rm.content_claim("weapon_piece", data_id)',
            f"        if not ok then error({lua_string(f'{entry.key}: data_id {hex_id}: ')} .. tostring(err), 0) end",
            "    end",
            '    if type(rm.content_meta) == "function" then',
            f'        local ok, err = rm.content_meta("weapon_piece", data_id, {lua_string(meta)})',
            "        if ok then",
            f'            rm.log("info", "mhgu: content meta set for weapon_piece {hex_id}")',
            "        else",
            '            rm.log("error", "mhgu: content meta failed: " .. tostring(err))',
            "        end",
            "    end",
            "end",
        ]
    )


def _native_rows_lua(rows: Sequence[tuple[str, object]]) -> str:
    """Render one deterministic ``mhgu.native_rows({...})`` call for amulet/preset fragments."""
    lines = ["mhgu.native_rows({"]
    for key, payload in rows:
        if key == "amulets":
            if not isinstance(payload, Mapping):  # pragma: no cover - internal shape
                raise ContentError("internal: amulets native_rows payload must be an object")
            lines.append("    amulets = {")
            for section in AMULET_SECTION_FIELDS:
                values = payload.get(section)
                if not values:
                    continue
                lines.append(f"        {section} = {{")
                lines.extend(f"            {_lua_value(row)}," for row in values)
                lines.append("        },")
            lines.append("    },")
        elif key in ("effect_presets", "trait_presets"):
            if not isinstance(payload, Mapping):  # pragma: no cover - internal shape
                raise ContentError(f"internal: {key} native_rows payload must be an object")
            lines.append(f"    {key} = {{")
            for name, binding in payload.items():
                lines.append(f"        {_lua_key(str(name))} = {_lua_value(binding)},")
            lines.append("    },")
        elif key == "weapons":
            if isinstance(payload, (str, bytes, bytearray, Mapping)) or not isinstance(payload, Sequence):
                raise ContentError("internal: weapons native_rows payload must be an array of groups")
            lines.append("    weapons = {")
            for group in payload:
                if not isinstance(group, Mapping):  # pragma: no cover - internal shape
                    raise ContentError("internal: weapons native_rows group must be an object")
                rows_value = group.get("equipments")
                if isinstance(rows_value, (str, bytes, bytearray, Mapping)) or not isinstance(rows_value, Sequence):
                    raise ContentError("internal: weapons native_rows group needs an equipments array")
                lines.append("        {")
                lines.append(f"            weapon = {int(group['weapon'])},")
                lines.append("            equipments = {")
                lines.extend(f"                {_lua_value(row)}," for row in rows_value)
                lines.append("            },")
                lines.append("        },")
            lines.append("    },")
        else:  # pragma: no cover - internal shape
            raise ContentError(f"internal: unsupported native_rows key {key!r}")
    lines.append("})")
    return "\n".join(lines)


def _preset_chain_errors(section: str, presets: Mapping[str, object], other: Mapping[str, object], other_section: str) -> list[str]:
    """Return static preset-chain errors (cross-store refs, cycles, max depth)."""
    errors: list[str] = []
    for name, raw_binding in presets.items():
        binding = raw_binding if isinstance(raw_binding, Mapping) else {}
        ref = binding.get("preset")
        if isinstance(ref, str) and ref in other and ref not in presets:
            errors.append(
                f"{section} entry {name!r} references preset {ref!r}, which is declared in {other_section} "
                f"(effect and trait presets use separate resolution stores); define it in {section} or reference a template"
            )
    for start in presets:
        seen: list[str] = []
        name = start
        while name in presets:
            if name in seen:
                chain = " -> ".join(seen[seen.index(name):] + [name])
                errors.append(f"cyclic preset reference in {section}: {chain} (backend PresetStore rejects cycles at resolve time)")
                break
            seen.append(name)
            if len(seen) > PRESET_MAX_DEPTH:
                errors.append(
                    f"preset chain in {section} exceeds max depth {PRESET_MAX_DEPTH}: "
                    + " -> ".join(seen)
                    + " (backend schema.rs MAX_PRESET_DEPTH rejects chains longer than 8 presets)"
                )
                break
            raw_binding = presets[name]
            binding = raw_binding if isinstance(raw_binding, Mapping) else {}
            next_ref = binding.get("preset")
            if not isinstance(next_ref, str):
                break
            name = next_ref
    return errors


def validate_native_bundle(entries: Sequence[Declaration]) -> tuple[tuple[str, object], ...]:
    """Merge amulet/preset/raw-weapon ``native_rows`` fragments and validate cross-entry references.

    ``mhgu.lua`` accepts at most one ``amulets``/``effect_presets``/
    ``trait_presets`` object per finalized batch, so multiple batch entries are
    merged here: amulet bundles concatenate ``tiers``/``skill_pools``/
    ``slot_pools`` (duplicate tier IDs are rejected, mirroring backend
    ``validate_extras``), presets merge into one map per store (duplicate names
    are rejected).  Also checks preset chains (cycles, max depth 8, cross-store
    references) and armor/weapon ``effects``/``traits`` references against
    presets declared in the same batch (effect and trait stores are separate).
    Native weapons carrying ``effects``/``traits`` bindings contribute raw
    ``weapons`` groups (one per weapon); their IDs must be unique in the batch.
    """
    amulet_bundles: list[tuple[str, Mapping[str, object]]] = []
    preset_maps: dict[str, dict[str, object]] = {"effect_presets": {}, "trait_presets": {}}
    preset_owner: dict[tuple[str, str], str] = {}
    tier_owner: dict[int, str] = {}
    weapon_groups: list[dict[str, object]] = []
    weapon_owner: dict[int, str] = {}
    for entry in entries:
        for key, payload in entry.native_rows:
            if key == "amulets":
                if not isinstance(payload, Mapping):  # pragma: no cover - internal shape
                    raise ContentError(f"{entry.key}: internal: amulets payload must be an object")
                for section in AMULET_SECTION_FIELDS:
                    for row in payload.get(section, ()):
                        if section != "tiers":
                            continue
                        tier_id = int(row["id"])
                        first = tier_owner.setdefault(tier_id, entry.key)
                        if first != entry.key:
                            raise ContentError(
                                f"duplicate amulet tier id {tier_id}: declared by {first!r} and {entry.key!r} "
                                "(the GU backend rejects duplicate tier indices in one batch)"
                            )
                amulet_bundles.append((entry.key, payload))
            elif key in preset_maps:
                if not isinstance(payload, Mapping):  # pragma: no cover - internal shape
                    raise ContentError(f"{entry.key}: internal: {key} payload must be an object")
                for name, binding in payload.items():
                    first = preset_owner.get((key, name))
                    if first is not None:
                        raise ContentError(
                            f"duplicate {key} entry {name!r}: declared by {first!r} and {entry.key!r} "
                            "(the GU backend rejects duplicate equipment presets in one batch)"
                        )
                    preset_owner[(key, name)] = entry.key
                    preset_maps[key][name] = binding
            elif key == "weapons":
                if isinstance(payload, (str, bytes, bytearray, Mapping)) or not isinstance(payload, Sequence):
                    raise ContentError(f"{entry.key}: internal: weapons native_rows payload must be an array of groups")
                for group in payload:
                    if not isinstance(group, Mapping):  # pragma: no cover - internal shape
                        raise ContentError(f"{entry.key}: internal: weapons native_rows group must be an object")
                    equipments = group.get("equipments")
                    if isinstance(equipments, (str, bytes, bytearray, Mapping)) or not isinstance(equipments, Sequence):
                        raise ContentError(f"{entry.key}: internal: weapons group needs an equipments array")
                    for row in equipments:
                        if not isinstance(row, Mapping) or "id" not in row:  # pragma: no cover - internal shape
                            raise ContentError(f"{entry.key}: internal: raw weapon row needs a numeric id")
                        weapon_id = int(row["id"])
                        first = weapon_owner.setdefault(weapon_id, entry.key)
                        if first != entry.key:
                            raise ContentError(
                                f"duplicate native weapon id {weapon_id}: declared by {first!r} and {entry.key!r}"
                            )
                    weapon_groups.append(dict(group))
            else:  # pragma: no cover - internal shape
                raise ContentError(f"{entry.key}: internal: unsupported native_rows key {key!r}")
    rows: list[tuple[str, object]] = []
    if weapon_groups:
        rows.append(("weapons", weapon_groups))
    if amulet_bundles:
        merged: dict[str, list[object]] = {section: [] for section in AMULET_SECTION_FIELDS}
        for _owner, payload in amulet_bundles:
            for section in AMULET_SECTION_FIELDS:
                merged[section].extend(payload.get(section, ()))
        rows.append(("amulets", merged))
    for section in ("effect_presets", "trait_presets"):
        if preset_maps[section]:
            rows.append((section, preset_maps[section]))
    errors = _preset_chain_errors(
        "effect_presets", preset_maps["effect_presets"], preset_maps["trait_presets"], "trait_presets"
    )
    errors += _preset_chain_errors(
        "trait_presets", preset_maps["trait_presets"], preset_maps["effect_presets"], "effect_presets"
    )
    # Armor/weapon bindings: a same-batch reference to the other store can never
    # resolve (BindingRef::Preset / Auto resolve only within their own store).
    effect_map = preset_maps["effect_presets"]
    trait_map = preset_maps["trait_presets"]
    for entry in entries:
        if entry.ctype not in ("armor", "weapon"):
            continue
        for kind, bindings in (("effects", entry.effects), ("traits", entry.traits)):
            for index, binding in enumerate(bindings, 1):
                label = f"{entry.ctype} {entry.key!r}: {kind}[{index}]"
                ref: str | None = None
                other: dict[str, object]
                other_section: str
                own: dict[str, object]
                if isinstance(binding, str):
                    ref = binding
                elif isinstance(binding, Mapping) and isinstance(binding.get("preset"), str):
                    ref = str(binding["preset"])
                if ref is None:
                    continue
                if kind == "effects":
                    own, other, other_section = effect_map, trait_map, "trait_presets"
                else:
                    own, other, other_section = trait_map, effect_map, "effect_presets"
                if ref in other and ref not in own:
                    store_note = (
                        "effect_presets" if kind == "effects"
                        else "trait_presets (Auto shorthand: trait preset first, then template)"
                    )
                    errors.append(
                        f"{label} {ref!r} is declared as {other_section} in this batch, but {kind} resolve only "
                        f"against {store_note}; define it in that store or bind it explicitly"
                    )
    if errors:
        raise ContentError("; ".join(errors))
    return tuple(rows)


# --------------------------------------------------------------------------- custom towns


def town_asset_relpaths(town: TownSpec, mod_id: str) -> tuple[str, ...]:
    """Return the mod-relative private archive paths required by one town.

    Mirrors ``rm_host_town_key`` in ``runtime/runtime_mod.c``: the host checks
    ``nativeNX/arc/rtown/<mod_id>/<key>/{v,a00[,npc]}.arc`` through the mod's
    ``romfs/`` overlay, i.e. these paths under the mod folder.
    """
    root = f"{TOWN_ASSET_ROOT}/{mod_id}/{town.key}"
    names = ["v.arc", "a00.arc"]
    if town.npc:
        names.append("npc.arc")
    return tuple(f"{root}/{name}" for name in names)


def _town_required_assets(mod_id: str, towns: Sequence[TownSpec]) -> list[dict[str, object]]:
    return [
        {
            "full_key": f"{mod_id}/{town.key}",
            "town_key": town.key,
            "carrier": town.carrier,
            "npc": town.npc,
            "files": list(town_asset_relpaths(town, mod_id)),
        }
        for town in towns
    ]


def town_assets_unchecked(mod_id: str, towns: Sequence[TownSpec]) -> dict[str, object]:
    """Report shape for town batches when no ``assets_dir``/``--assets-dir`` check was requested."""
    return {"checked": False, "required": _town_required_assets(mod_id, towns)}


def _town_asset_candidates(
    base: Path, mod_id: str, towns: Sequence[TownSpec]
) -> list[tuple[str, list[tuple[TownSpec, Path]]]]:
    """Yield accepted ``assets_dir`` layouts and the concrete required files for each town."""
    layouts: list[tuple[str, Path]] = [
        ("mod root", base / "romfs" / "nativeNX" / "arc" / "rtown" / mod_id),
        ("romfs", base / "nativeNX" / "arc" / "rtown" / mod_id),
        ("nativeNX", base / "arc" / "rtown" / mod_id),
        ("arc", base / "rtown" / mod_id),
        ("rtown", base / mod_id),
        ("mod folder", base),
        ("town folder", base),
    ]
    out: list[tuple[str, list[tuple[TownSpec, Path]]]] = []
    for label, prefix in layouts:
        if label == "town folder":
            if len(towns) != 1:
                continue
            entries = [
                (town, prefix / filename)
                for town in towns
                for filename in (["v.arc", "a00.arc"] + (["npc.arc"] if town.npc else []))
            ]
        else:
            entries = [
                (town, prefix / town.key / filename)
                for town in towns
                for filename in (["v.arc", "a00.arc"] + (["npc.arc"] if town.npc else []))
            ]
        out.append((label, entries))
    return out


def check_town_assets(
    assets_dir: object,
    mod_id: str,
    towns: Sequence[TownSpec],
) -> dict[str, object]:
    """Pre-check that the required private town archives exist under ``assets_dir``.

    This is an optional builder-side convenience mirroring the host's presence
    check (``rm_host_romfs_exists`` in ``runtime_mod.c``): files are only
    checked for existence with ``Path.is_file``; contents, ARC validity and
    carrier compatibility are the author's responsibility.  ``assets_dir`` may
    point at the mod root, ``romfs/``, ``nativeNX/``, ``arc/``, ``rtown/``, the
    ``rtown/<mod_id>/`` folder, or the single town folder.  Returns a JSON-ready
    report; raises :class:`ContentError` when the directory is invalid or any
    required file is missing.
    """
    if not isinstance(assets_dir, (str, os.PathLike)):
        raise ContentError(f"--assets-dir/assets_dir must be a directory path: {assets_dir!r}")
    raw = os.fspath(assets_dir)
    if not isinstance(raw, str) or not raw.strip():
        raise ContentError("--assets-dir/assets_dir must name a directory")
    if "\x00" in raw:
        raise ContentError("--assets-dir/assets_dir must not contain NUL")
    try:
        base = Path(raw).expanduser().resolve()
    except (OSError, RuntimeError, ValueError) as exc:
        raise ContentError(f"--assets-dir/assets_dir cannot be resolved ({raw}): {exc}") from exc
    if not base.exists():
        raise ContentError(f"--assets-dir/assets_dir does not exist: {base}")
    if not base.is_dir():
        raise ContentError(f"--assets-dir/assets_dir is not a directory: {base}")
    if not towns:
        raise ContentError("--assets-dir/assets_dir is only valid when entries include at least one town")

    best_label = ""
    best_missing: list[Path] = []
    best_required: list[tuple[TownSpec, Path]] = []
    for label, required in _town_asset_candidates(base, mod_id, towns):
        missing = [path for _town, path in required if not path.is_file()]
        if not missing:
            report_towns: list[dict[str, object]] = []
            for town in towns:
                files = [
                    path.relative_to(base).as_posix()
                    for owner, path in required
                    if owner is town
                ]
                report_towns.append(
                    {
                        "full_key": f"{mod_id}/{town.key}",
                        "town_key": town.key,
                        "carrier": town.carrier,
                        "npc": town.npc,
                        "files": files,
                    }
                )
            return {"checked": True, "dir": str(base), "layout": label, "towns": report_towns}
        if not best_missing or len(missing) < len(best_missing):
            best_label, best_missing, best_required = label, missing, required

    lines = [
        f"--assets-dir/assets_dir {base} is missing required private town archive(s) "
        f"(closest layout: {best_label}):"
    ]
    # Show POSIX-style paths relative to the supplied assets directory so error
    # messages are stable across platforms (tests/docs use ``<mod>/<key>/npc.arc``).
    lines.extend(f"  - {path.relative_to(base).as_posix()}" for path in best_missing)
    lines.append(
        "Place v.arc and a00.arc (plus npc.arc when npc is true) under "
        "romfs/nativeNX/arc/rtown/<mod_id>/<key>/ inside the mod folder; --assets-dir may point at "
        "a mod root, romfs/, nativeNX/, arc/, rtown/, the rtown/<mod_id>/ folder"
        + (" or the single town folder." if len(towns) == 1 else ".")
    )
    missing_towns = sorted(
        {f"{mod_id}/{town.key}" for town, path in best_required if path in set(best_missing)}
    )
    if missing_towns:
        lines.append("Affected town(s): " + ", ".join(f"`{key}`" for key in missing_towns))
    raise ContentError("\n".join(lines))


def _normalize_town(mod_id: str, raw: object, *, label: str = "town", allow_type: bool = False) -> TownSpec:
    """Validate one GU ``towns`` manifest row (mirrors ``runtime/gu/src/town.rs``).

    ``Manifest`` uses ``#[serde(deny_unknown_fields)]`` with required ``key``,
    ``name`` and ``carrier`` plus optional ``npc`` (default false).  ``prepare``
    checks carrier 1..4, nonblank name < 80 UTF-8 bytes without control
    characters, and duplicate keys.  ``rm_host_town_key`` adds the local key
    rules (1..31 bytes of ``[a-z0-9_-]``), the host-qualified ``mod_id/key``
    under 96 bytes, and the private archive existence check (pre-checked here
    only when the caller supplies ``assets_dir``).
    """
    data = _require_mapping(label, raw)
    allowed = set(TOWN_ENTRY_FIELDS) if allow_type else set(TOWN_ENTRY_FIELDS) - {"type"}
    unknown = sorted(set(data) - allowed)
    if unknown:
        raise ContentError(
            f"{label}: unknown field(s): {', '.join(unknown)} (allowed: {', '.join(sorted(allowed))})"
        )
    if allow_type and data.get("type") != TOWN_TYPE:
        raise ContentError(f"{label}.type must be {TOWN_TYPE!r}: {data.get('type')!r}")
    missing = [field for field in TOWN_REQUIRED_FIELDS if field not in data]
    if missing:
        raise ContentError(
            f"{label}: missing required field(s): {', '.join(missing)} "
            f"(allowed: {', '.join(sorted(allowed))}; GU town manifests require key, name and carrier)"
        )

    key_raw = data["key"]
    town_label = f"town {mod_id}/{key_raw!r}" if isinstance(key_raw, str) else f"{label} ({mod_id}/?)"

    # GU prepare() checks carrier and name before rm_host_town_key() validates
    # the key and archives; keep that error precedence for parity.
    carrier_raw = data["carrier"]
    if isinstance(carrier_raw, bool) or not isinstance(carrier_raw, int):
        raise ContentError(
            f"{town_label}: carrier must be an integer 1..4 (retail village template): {carrier_raw!r}"
        )
    if not (TOWN_CARRIER_RANGE[0] <= carrier_raw <= TOWN_CARRIER_RANGE[1]):
        raise ContentError(
            f"invalid town carrier {carrier_raw} for {town_label}: expected village 1..4 "
            "(GU rejects with 'invalid town name or carrier (expected village 1..4)'; "
            "5 is Palico Ranch and is not a valid carrier)"
        )

    name_raw = data["name"]
    if not isinstance(name_raw, str):
        raise ContentError(
            f"invalid town name for {town_label}: must be a nonblank UTF-8 string up to 79 bytes "
            f"without control characters: {name_raw!r}"
        )
    if "\x00" in name_raw:
        raise ContentError(f"invalid town name for {town_label}: NUL/control characters are not allowed")
    try:
        name_bytes = name_raw.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ContentError(f"invalid town name for {town_label}: must be valid UTF-8: {name_raw!r}") from exc
    if name_raw.strip() == "":
        raise ContentError(f"invalid town name for {town_label}: must not be blank")
    controls = sorted({ch for ch in name_raw if unicodedata.category(ch) == "Cc"})
    if controls:
        shown = ", ".join(f"U+{ord(ch):04X}" for ch in controls[:4])
        raise ContentError(
            f"invalid town name for {town_label}: control character(s) {shown} are not allowed "
            "(GU checks char::is_control; name must be nonblank UTF-8 up to 79 bytes)"
        )
    if len(name_bytes) > TOWN_NAME_MAX_BYTES:
        raise ContentError(
            f"invalid town name for {town_label}: {len(name_bytes)} UTF-8 bytes exceeds the 79-byte limit "
            "(GU rejects name.len() >= 80)"
        )

    if not isinstance(key_raw, str):
        raise ContentError(
            f"{town_label}: key must be 1..{TOWN_KEY_MAX_BYTES} bytes from [a-z0-9_-] "
            f"(GU host town key rule): {key_raw!r}"
        )
    if not TOWN_KEY_RE.fullmatch(key_raw):
        raise ContentError(
            f"invalid town key for {town_label}: {key_raw!r} must be 1..{TOWN_KEY_MAX_BYTES} bytes from [a-z0-9_-] "
            "(GU host town key rule; full key is <mod_id>/<key>)"
        )
    full_key = f"{mod_id}/{key_raw}"
    full_bytes = len(full_key.encode("utf-8"))
    if full_bytes > TOWN_FULL_KEY_MAX_BYTES:
        raise ContentError(
            f"invalid town key for {town_label}: full key {full_key!r} is {full_bytes} bytes; "
            "must be under 96 bytes (shorten the mod id or local key)"
        )

    npc_raw = data.get("npc", False)
    if not isinstance(npc_raw, bool):
        raise ContentError(
            f"{town_label}: npc must be a boolean or omitted (GU default false): {npc_raw!r}"
        )
    return TownSpec(key=key_raw, name=name_raw, carrier=carrier_raw, npc=npc_raw)


def town_declaration(
    mod_id: str,
    raw: object,
    *,
    index: int | None = None,
    allow_type: bool = False,
) -> Declaration:
    """Build one custom-town declaration from a validated GU manifest entry."""
    town = _normalize_town(mod_id, raw, label="town entry" if allow_type else "town", allow_type=allow_type)
    key = f"{mod_id.lower()}:town" + (f"/{index}" if index is not None else "")
    return Declaration(
        TOWN_TYPE,
        None,
        key,
        "",
        (town.name, {}),
        ("", {}),
        None,
        None,
        mode="native",
        town=town,
    )


def town_batch_payload(towns: Sequence[TownSpec], *, mod_id: str | None = None) -> dict[str, object]:
    """Build the exact ``{"towns": [...]}`` JSON object submitted to ``rm.register_content``."""
    if not towns:
        raise ContentError("towns batch is empty: at least one town is required")
    rows: list[dict[str, object]] = []
    seen: set[str] = set()
    for town in towns:
        if town.key in seen:
            qualified = f" (full key {mod_id}/{town.key})" if mod_id is not None else ""
            raise ContentError(
                f"duplicate town key {town.key!r}{qualified}: "
                "GU prepare() rejects duplicate keys within or across batches"
            )
        seen.add(town.key)
        row: dict[str, object] = {"key": town.key, "name": town.name, "carrier": town.carrier}
        if town.npc:
            row["npc"] = True
        rows.append(row)
    return {"towns": rows}


def town_batch_json(
    towns: Sequence[TownSpec], *, mod_id: str | None = None
) -> tuple[dict[str, object], str]:
    """Return the payload and compact UTF-8 JSON batch; enforce the host 1 MiB limit."""
    payload = town_batch_payload(towns, mod_id=mod_id)
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    size = len(encoded.encode("utf-8"))
    if size > TOWN_BATCH_MAX_BYTES:
        raise ContentError(
            f"towns batch JSON is {size} bytes; the host accepts at most {TOWN_BATCH_MAX_BYTES} bytes "
            "(1 MiB, RM_CONTENT_BATCH_MAX) per rm.register_content call"
        )
    return payload, encoded


def _town_register_lua(towns: Sequence[TownSpec], mod_id: str) -> str:
    """Render the direct ``rm.register_content`` block for all towns in one batch."""
    _payload, encoded = town_batch_json(towns, mod_id=mod_id)
    lines = [
        "-- Custom towns: one merged `towns` batch submitted directly through `rm.register_content` during init.",
        "-- The host validates key/name/carrier/npc, checks the private archives under "
        "`romfs/nativeNX/arc/rtown/<mod-id>/<key>/`",
        "-- and assigns per-session slots from the mod id + local key (no content key/content_id/content_meta is emitted).",
        f"local towns_ok, towns_err = rm.register_content({lua_string(encoded)})",
        "if not towns_ok then",
        '    error("towns content batch rejected: " .. tostring(towns_err), 0)',
        "end",
    ]
    return "\n".join(lines)


def town_assets_markdown(mod_id: str, towns: Sequence[TownSpec]) -> str:
    """Render the README section with exact author-provided archive paths and limits."""
    lines = [
        "The builder never creates or copies ARC files. Provide your own private, carrier-compatible archives "
        "inside the generated mod folder (`<mod_id>/`):",
        "",
    ]
    for town in towns:
        extra = f", `npc = true`" if town.npc else ""
        lines.append(f"- Town `{mod_id}/{town.key}` (name `{town.name}`, carrier `{town.carrier}`{extra}):")
        for rel in town_asset_relpaths(town, mod_id):
            lines.append(f"  - `{rel}`")
        if not town.npc:
            lines.append("  - (`npc.arc` is not required: `npc` is false/omitted)")
    lines.extend(
        [
            "",
            "- `v.arc` (main village archive) and `a00.arc` (area 0 archive) are always required; "
            "`npc.arc` is required only when the town sets `npc: true` (it redirects only the matching NPC archive).",
            "- The host resolves these files as `nativeNX/arc/rtown/<mod_id>/<key>/{v.arc,a00.arc[,npc.arc]}` "
            "through the mod's `romfs/` overlay and checks existence at registration; a missing file rejects the "
            "town batch (`[rm] town: missing ...`).",
            "- Author responsibility: contents must be valid ARC archives compatible with the chosen carrier "
            "(scene layout/collision/quest rules/NPCs); the host checks presence only. Do not copy or redistribute "
            "retail game data; generated/private assets remain your responsibility.",
            "- Optional pre-check: `--assets-dir DIR` (or batch `assets_dir`) only checks that the required files "
            "exist under DIR; it does not open, create or validate archive contents.",
        ]
    )
    return "\n".join(lines)


def town_notes_markdown(mod_id: str, towns: Sequence[TownSpec], *, mixed: bool = False) -> list[str]:
    """Render the shared README notes for single-town and batch mods (bullets, no heading)."""
    names = ", ".join(f"`{mod_id}/{town.key}`" for town in towns)
    notes = [
        f"- Town registration ({names}) is submitted during init through `rm.register_content`; the host validates the "
        "GU manifest, checks the private archives and assigns per-session logical slots from the mod id + local key. "
        "`rmod_check` only checks the manifest/Lua statically and does not validate the `towns` JSON or archives; "
        "real validation runs in GU at startup. Check `log.txt` for "
        "`[rm] register_content <mod-id>: registered (rc=0)`, `[rm] town: missing ...` and `[gu]` rejection lines.",
        "- Exact GU rules mirrored (`runtime/gu/src/town.rs` `Manifest`/`prepare`; `runtime/runtime_mod.c` "
        "`rm_host_town_key`): local `key` 1..31 bytes of `[a-z0-9_-]`; full key `<mod-id>/<key>` under 96 bytes; "
        "`name` nonblank UTF-8 up to 79 bytes without control characters; `carrier` 1..4 (1 = Bherna template; "
        "5 = Palico Ranch is not accepted); optional `npc` boolean default false; duplicate town keys in one batch "
        "are rejected; unknown fields are rejected. `rm.register_content` returning true only means the batch was "
        "queued; actual registration happens on the GU thread at startup.",
        "- No content key, catalog `content_id` or `content_meta` is emitted: GU assigns per-session slots; retail "
        "village IDs (1..4) remain in game tables and saves, and the full key is the only stable identity across "
        "launches. Different mods may use the same local key (their full keys differ); the same full key cannot be "
        "registered twice.",
        "- Offline only: a custom town is walkable only outdoors in an offline village with no posted quest; the "
        "route switches only after a move commit and clears on departure (houses remain retail). The stock world map "
        "can take you out of a custom town back to retail Bherna/Palico Ranch, but entering a custom town requires "
        "a native mod calling `rm_native_town_request_v1` (`rm_native_town_query_v1` enumerates slots/keys and "
        "returns the current location). This Lua-only builder registers the town and archive routing; it does not "
        "add an F1 travel menu or native request code. Pair it with the upstream native example "
        "`sdk/runtime-mod/examples/town` or your own native module (see `docs/RUNTIME-MODS-API.md` §5.3.8).",
        "- Author-provided assets: the builder never writes or copies `v.arc`/`a00.arc`/`npc.arc`; place your own "
        "carrier-compatible archives at the paths listed above. Missing files reject the batch at registration; "
        "`--assets-dir`/`assets_dir` pre-checks presence only. Back up saves before testing and follow the upstream "
        "example's local-use-only asset guidance.",
        "- Install by copying this folder into `runtime_mods/<id>/` (next to the game executable), restart Relink, "
        "then check `log.txt` for `[rm] register_content <id>: registered (rc=0)` and `[rm] town:` routing lines.",
        "- Re-run validation: `python -m rmtool check . --relink <path-to-MHGUXX-Relink>`.",
    ]
    if mixed:
        notes.insert(
            1,
            "- Mixed batch: the `towns` batch is a separate direct `rm.register_content` call emitted before "
            "`mhgu.finalize()`; the other entries use the usual `mhgu` helper batch. Upstream accepts multiple "
            "content batches per mod and processes them in submit order; `towns` is not merged into the `mhgu` "
            "batch. Town fields do not overlap with the other content types.",
        )
    return notes


def _validate_metadata_fields(
    ctype: str,
    metadata: object,
    *,
    native_mode: bool,
) -> tuple[int | None, dict[str, int], dict[str, str], RecipeSpec | None]:
    """Validate ``META_NUM``/``META_STR``/``content_id`` and recipe metadata fields."""
    if metadata is None:
        meta: dict[str, object] = {}
    elif isinstance(metadata, Mapping):
        meta = dict(metadata)
    else:
        raise ContentError(f"{ctype} metadata must be a mapping/object: {metadata!r}")
    for key in meta:
        if not isinstance(key, str):
            raise ContentError(f"{ctype} metadata field names must be strings: {key!r}")
    base_allowed = set(META_NUM_RANGES) | set(META_STR_FIELDS) | {"content_id"}
    if ctype == "recipe":
        allowed = {"content_id"} if native_mode else base_allowed | {"target", "item", "materials"}
    else:
        allowed = base_allowed
    unknown = sorted(set(meta) - allowed)
    if unknown:
        raise ContentError(
            f"{ctype} {'native' if native_mode else 'metadata'} fields: unknown field(s): {', '.join(unknown)} "
            f"(allowed: {', '.join(sorted(allowed))})"
        )
    content_id: int | None = None
    if "content_id" in meta:
        content_id = _require_int("content-id", meta["content_id"], *META_CONTENT_ID_RANGE)
    meta_num: dict[str, int] = {}
    for field, (low, high) in META_NUM_RANGES.items():
        if field in meta:
            meta_num[field] = _require_int(field.replace("_", "-"), meta[field], low, high)
    meta_str: dict[str, str] = {}
    for field in META_STR_FIELDS:
        if field in meta:
            value = meta[field]
            if not isinstance(value, str) or not value or "\x00" in value:
                raise ContentError(f"{ctype} metadata {field} must be a non-empty string without NUL: {value!r}")
            meta_str[field] = value
    recipe: RecipeSpec | None = None
    if ctype == "recipe" and not native_mode:
        if "kind" not in meta:
            raise ContentError(
                "metadata recipe requires a 'kind' field: shop, forge, upgrade, or derive "
                "(mhgu.lua requires recipe.kind)"
            )
        kind = meta_str.get("kind")
        if kind not in RECIPE_KINDS:
            raise ContentError(
                f"recipe.kind must be one of: {', '.join(RECIPE_KINDS)}: {meta.get('kind')!r}"
            )
        target: str | None = None
        if meta.get("target") is not None:
            target = _require_key("recipe.target", meta["target"])
        item: str | int | None = None
        if meta.get("item") is not None:
            raw_item = meta["item"]
            if isinstance(raw_item, bool):
                raise ContentError(f"recipe.item must be a namespaced item key or numeric item ID: {raw_item!r}")
            if isinstance(raw_item, str):
                item = _require_key("recipe.item", raw_item)
            elif isinstance(raw_item, int):
                if not (1 <= raw_item <= 65534):
                    raise ContentError(f"recipe.item numeric item ID out of range 1..65534: {raw_item}")
                item = raw_item
            else:
                raise ContentError(f"recipe.item must be a namespaced item key or numeric item ID: {raw_item!r}")
        recipe = RecipeSpec(
            native=False,
            kind=kind,
            target=target,
            item=item,
            price=meta_num.get("price"),
            materials=_normalize_materials(meta.get("materials"), native=False),
        )
    return content_id, meta_num, meta_str, recipe


def _validate_native_map(native: Mapping[str, object]) -> dict[str, object]:
    data = _require_mapping("map.native", native)
    _reject_unknown("map.native", data, NATIVE_MAP_FIELDS)
    missing = [key for key in ("id", "areas") if key not in data]
    if missing:
        raise ContentError(f"map.native: missing required field(s): {', '.join(missing)}")
    map_id = _int_value("map.native.id", data["id"], *NATIVE_MAP_ID_RANGE)
    areas = _int_value("map.native.areas", data["areas"], *NATIVE_MAP_AREAS_RANGE)
    out: dict[str, object] = {"id": map_id, "areas": areas}
    if "names" in data and data["names"] is not None:
        names_raw = data["names"]
        if not isinstance(names_raw, Sequence) or isinstance(names_raw, (str, bytes, bytearray)):
            raise ContentError(
                f"map.native.names must be an array of {MAP_NAME_SLOTS} strings (jpn,eng,fre,spa,ger,ita,kor,chT,chS); "
                "null language fallback is not emitted by the Lua builder — omit names to use the map name"
            )
        if len(names_raw) != MAP_NAME_SLOTS:
            raise ContentError(
                f"map.native.names must have exactly {MAP_NAME_SLOTS} entries "
                f"(jpn,eng,fre,spa,ger,ita,kor,chT,chS; Lua tables cannot carry JSON null): got {len(names_raw)}"
            )
        names: list[str] = []
        for index, item in enumerate(names_raw, 1):
            if not isinstance(item, str) or not item or "\x00" in item:
                raise ContentError(
                    f"map.native.names[{index}] must be a non-empty string without NUL "
                    "(omit names to fall back to map.native.name/name)"
                )
            names.append(item)
        out["names"] = names
    return out


def _valid_quest_star(category: str, star: int) -> bool:
    if category == "village":
        return 1 <= star <= 10
    if category == "hub":
        return 1 <= star <= 7 or 11 <= star <= 14
    if category == "arena":
        return star == 0
    if category == "training":
        return 1 <= star <= 3
    if category == "special_permit":
        return 1 <= star <= 18
    return False


def _validate_native_quest(native: Mapping[str, object]) -> dict[str, object]:
    data = _require_mapping("quest.native", native)
    _reject_unknown("quest.native", data, NATIVE_QUEST_FIELDS)
    missing = [key for key in ("quest_id", "category", "star", "group") if key not in data]
    if missing:
        raise ContentError(f"quest.native: missing required field(s): {', '.join(missing)}")
    quest_id = _int_value("quest.native.quest_id", data["quest_id"], *NATIVE_QUEST_ID_RANGE)
    category = data["category"]
    if not isinstance(category, str) or category not in QUEST_CATEGORIES:
        raise ContentError(
            f"quest.native.category must be one of: {', '.join(QUEST_CATEGORIES)}: {category!r}"
        )
    star = _int_value("quest.native.star", data["star"], 0, 255)
    if not _valid_quest_star(category, star):
        raise ContentError(
            f"quest.native.star {star} is not valid for category {category!r} "
            "(village 1..10, hub 1..7 or 11..14, arena 0, training 1..3, special_permit 1..18)"
        )
    group_raw = data["group"]
    if not isinstance(group_raw, Sequence) or isinstance(group_raw, (str, bytes, bytearray)) or len(group_raw) != 3:
        raise ContentError(f"quest.native.group must be an array of 3 bytes 0..255 (rQuestGroup): {group_raw!r}")
    group = [_int_value(f"quest.native.group[{index}]", item, *NATIVE_QUEST_GROUP_RANGE) for index, item in enumerate(group_raw)]
    out: dict[str, object] = {"quest_id": quest_id, "category": category, "star": star, "group": group}
    if "prowler" in data and data["prowler"] is not None:
        out["prowler"] = _bool_value("quest.native.prowler", data["prowler"])
    if "unlock" in data and data["unlock"] is not None:
        unlock = _require_mapping("quest.native.unlock", data["unlock"])
        _reject_unknown("quest.native.unlock", unlock, {"kind", "quest_id"})
        kind = unlock.get("kind")
        if kind not in QUEST_UNLOCK_KINDS:
            raise ContentError(
                f"quest.native.unlock.kind must be one of: {', '.join(QUEST_UNLOCK_KINDS)}: {kind!r}"
            )
        if kind == "mirror":
            if "quest_id" not in unlock or unlock["quest_id"] is None:
                raise ContentError("quest.native.unlock.kind='mirror' requires quest_id (the mirrored retail/custom quest ID)")
            mirror_id = _int_value("quest.native.unlock.quest_id", unlock["quest_id"], 1, 0xFFFFFFFF)
            if mirror_id == quest_id:
                raise ContentError("quest.native.unlock.quest_id must differ from quest.native.quest_id (mirror self-loop)")
            out["unlock"] = {"kind": "mirror", "quest_id": mirror_id}
        else:
            if "quest_id" in unlock and unlock["quest_id"] is not None:
                raise ContentError("quest.native.unlock.quest_id is only valid with kind='mirror'")
            out["unlock"] = {"kind": kind}
    if "required_species" in data and data["required_species"] is not None:
        species_raw = data["required_species"]
        if isinstance(species_raw, bool):
            raise ContentError(f"quest.native.required_species must be an ID 0..65535 or an array of IDs: {species_raw!r}")
        if isinstance(species_raw, int):
            species = _int_value("quest.native.required_species", species_raw, 0, 0xFFFF)
            if species != 0:
                out["required_species"] = species
        elif isinstance(species_raw, Sequence) and not isinstance(species_raw, (str, bytes, bytearray)):
            species_list: list[int] = []
            for index, item in enumerate(species_raw, 1):
                number = _int_value(f"quest.native.required_species[{index}]", item, 0, 0xFFFF)
                if number == 0:
                    raise ContentError("quest.native.required_species array cannot contain 0 (use a non-zero species ID)")
                if number not in species_list:
                    species_list.append(number)
            if species_list:
                out["required_species"] = species_list
        else:
            raise ContentError(
                f"quest.native.required_species must be an ID 0..65535 or an array of IDs: {species_raw!r}"
            )
    if "required_map" in data and data["required_map"] is not None:
        out["required_map"] = _int_value("quest.native.required_map", data["required_map"], *NATIVE_QUEST_MAP_RANGE)
    if "player_start_area" in data and data["player_start_area"] is not None:
        out["player_start_area"] = _int_value(
            "quest.native.player_start_area", data["player_start_area"], *NATIVE_QUEST_AREA_RANGE
        )
    return out


def _validate_native_recipe(native: Mapping[str, object]) -> RecipeSpec:
    data = _require_mapping("recipe.native", native)
    _reject_unknown("recipe.native", data, NATIVE_RECIPE_FIELDS)
    missing = [key for key in ("kind", "target") if key not in data]
    if missing:
        raise ContentError(f"recipe.native: missing required field(s): {', '.join(missing)}")
    kind = data["kind"]
    if not isinstance(kind, str) or kind not in RECIPE_KINDS:
        raise ContentError(f"recipe.native.kind must be one of: {', '.join(RECIPE_KINDS)}: {kind!r}")
    target = _require_key("recipe.native.target", data["target"])
    materials = _normalize_materials(data.get("materials"), native=True, label="recipe.native.materials")
    level = data.get("level")
    to = data.get("to")
    if kind == "shop":
        if materials or level is not None or to is not None:
            raise ContentError("recipe.native kind='shop' cannot declare materials, level or to (the weapon carries price/obtain)")
    elif kind == "forge":
        if not materials:
            raise ContentError("recipe.native kind='forge' requires non-empty materials (native forge recipe needs materials)")
        if level is not None or to is not None:
            raise ContentError("recipe.native kind='forge' cannot declare level or to")
    elif kind == "upgrade":
        if not materials:
            raise ContentError("recipe.native kind='upgrade' requires non-empty materials")
        if level is None:
            raise ContentError("recipe.native kind='upgrade' requires level (source level, 1-based)")
        if to is not None:
            raise ContentError("recipe.native kind='upgrade' cannot declare to")
    elif kind == "derive":
        if not materials:
            raise ContentError("recipe.native kind='derive' requires non-empty materials")
        if level is None:
            raise ContentError("recipe.native kind='derive' requires level (source level, 1-based)")
        if to is None:
            raise ContentError("recipe.native kind='derive' requires to (target native weapon content key in this mod)")
    level_v: int | None = None
    if level is not None:
        level_v = _int_value("recipe.native.level", level, 1, 255)
    to_v: str | None = None
    if to is not None:
        to_v = _require_key("recipe.native.to", to)
    return RecipeSpec(native=True, kind=kind, target=target, materials=materials, level=level_v, to=to_v)


def _material_lua(item: str | int, qty: int) -> str:
    return "{ item = " + _lua_value(item) + f", qty = {qty} }}"


def _metadata_lua(
    key: str,
    *,
    ctype: str,
    name: tuple[str, dict[str, str]],
    description: tuple[str, dict[str, str]],
    content_id: int | None,
    meta_num: Mapping[str, int],
    meta_str: Mapping[str, str],
    recipe: RecipeSpec | None,
    native_row: Mapping[str, object] | None,
    native_mode: bool,
) -> str:
    name_plain, name_locales = name
    desc_plain, desc_locales = description
    lines = [f"mhgu.{ctype}({lua_string(key)}, {{"]
    if name_plain or name_locales:
        lines.extend(_text_field_lines(name, description))
    elif desc_locales:
        lines.append(f"    description = {_lua_locale_table(desc_locales)},")
    elif desc_plain:
        lines.append(f"    description = {lua_string(desc_plain)},")
    if content_id is not None:
        lines.append(f"    content_id = {content_id},")
    if ctype == "recipe" and recipe is not None:
        if recipe.native:
            lines.append("    native = true,")
            lines.append(f"    kind = {lua_string(recipe.kind)},")
            lines.append(f"    target = {lua_string(recipe.target or '')},")
            if recipe.materials:
                lines.append(
                    "    materials = { " + ", ".join(_material_lua(item, qty) for item, qty in recipe.materials) + " },"
                )
            if recipe.level is not None:
                lines.append(f"    level = {recipe.level},")
            if recipe.to is not None:
                lines.append(f"    to = {lua_string(recipe.to)},")
        else:
            lines.append(f"    kind = {lua_string(recipe.kind)},")
            if recipe.target is not None:
                lines.append(f"    target = {lua_string(recipe.target)},")
            if recipe.item is not None:
                lines.append(f"    item = {_lua_value(recipe.item)},")
            if recipe.price is not None:
                lines.append(f"    price = {recipe.price},")
            if recipe.materials:
                lines.append(
                    "    materials = { " + ", ".join(_material_lua(item, qty) for item, qty in recipe.materials) + " },"
                )
    for field in META_NUM_RANGES:
        if field not in meta_num:
            continue
        if ctype == "recipe" and field == "price" and not native_mode:
            continue  # emitted in the recipe block above
        lines.append(f"    {field} = {meta_num[field]},")
    for field in META_STR_FIELDS:
        if field not in meta_str:
            continue
        if ctype == "recipe" and field == "kind":
            continue  # emitted in the recipe block above
        lines.append(f"    {field} = {lua_string(meta_str[field])},")
    if native_mode and ctype in ("map", "quest") and native_row is not None:
        lines.append(f"    native = {_lua_value(native_row)},")
    lines.append("})")
    return "\n".join(lines)


def _prepare_content_declaration(
    mod_id: str,
    *,
    ctype: str,
    name: object = None,
    description: object = "",
    name_locales: object = None,
    description_locales: object = None,
    content_key: object = None,
    metadata: object = None,
    native: object = None,
) -> Declaration:
    """Validate a metadata-only/native-row quest/map/monster/recipe declaration."""
    if ctype not in METADATA_TYPES:
        raise ContentError("internal: not a metadata/native content type: " + str(ctype))
    name_info = _prepare_optional_name(name, name_locales)
    desc_info = _prepare_description(description, description_locales)
    _check_text_nul("name", name_info[0], name_info[1])
    _check_text_nul("description", desc_info[0], desc_info[1])
    key = _content_key(mod_id, ctype, content_key)
    native_mode = native is not None
    native_row: dict[str, object] | None = None
    native_id: int | None = None
    recipe: RecipeSpec | None = None
    if native_mode:
        if ctype == "monster":
            raise ContentError(
                "native monster rows are not supported by the builder: native `monsters` rows need species "
                "resources, template/behavior or controller data and cannot be verified headlessly here; "
                "only metadata-only monster declarations are generated (hand-write mhgu.native_rows or use "
                "the Relink tests/forge_rows.lua + docs/RUNTIME-MODS-MONSTERS.md for native monsters)"
            )
        if not isinstance(native, Mapping):
            raise ContentError(
                f"{ctype} native must be an object with the native row fields "
                f"({', '.join({'map': NATIVE_MAP_FIELDS, 'quest': NATIVE_QUEST_FIELDS, 'recipe': NATIVE_RECIPE_FIELDS}[ctype])})"
            )
        if ctype == "map":
            native_row = _validate_native_map(native)
            native_id = int(native_row["id"])
            if not (name_info[0] or name_info[1]):
                raise ContentError(
                    "a native map row requires a non-empty name (--name or --name-locale): the backend Map row "
                    "needs a non-empty localized name"
                )
        elif ctype == "quest":
            native_row = _validate_native_quest(native)
            native_id = int(native_row["quest_id"])
        else:  # recipe native
            recipe = _validate_native_recipe(native)
    content_id, meta_num, meta_str, metadata_recipe = _validate_metadata_fields(
        ctype, metadata, native_mode=native_mode
    )
    if not native_mode and ctype == "recipe":
        recipe = metadata_recipe
    body = _metadata_lua(
        key,
        ctype=ctype,
        name=name_info,
        description=desc_info,
        content_id=content_id,
        meta_num=meta_num,
        meta_str=meta_str,
        recipe=recipe,
        native_row=native_row,
        native_mode=native_mode,
    )
    meta_items: list[tuple[str, object]] = []
    if content_id is not None:
        meta_items.append(("content_id", content_id))
    for field in META_NUM_RANGES:
        if field in meta_num and not (ctype == "recipe" and field == "price" and not native_mode):
            meta_items.append((field, meta_num[field]))
    for field in META_STR_FIELDS:
        if field in meta_str and not (ctype == "recipe" and field == "kind"):
            meta_items.append((field, meta_str[field]))
    return Declaration(
        ctype,
        native_id,
        key,
        body,
        name_info,
        desc_info,
        None,
        None,
        mode="native" if native_mode else "metadata",
        recipe=recipe,
        native=tuple(native_row.items()) if native_row is not None else (),
        content_id=content_id,
        meta=tuple(meta_items),
    )


def validate_recipe_refs(entry: Declaration, catalog: Mapping[str, Declaration]) -> None:
    """Cross-validate recipe references against the entries declared in the same mod.

    Mirrors ``mhgu.lua`` ``finalize`` catalog cross-references (same-namespace refs
    must be registered in this mod with an allowed kind) and the native recipe
    rules from ``native_batch`` (target/to = native weapon, materials = native
    item or numeric ID, upgrade/derive level within the target weapon levels).
    ``catalog`` maps content key -> :class:`Declaration`.
    """
    recipe = entry.recipe
    if recipe is None:
        return
    ns = entry.key.split(":", 1)[0]

    def same_namespace(ref: str) -> bool:
        return ":" in ref and ref.split(":", 1)[0] == ns

    def check_key(field: str, ref: str, allowed_ctypes: set[str], what: str) -> None:
        if not same_namespace(ref):
            if recipe.native:
                raise ContentError(
                    f"{entry.key}: {field} '{ref}' must reference an entry in this mod for a native recipe "
                    f"({what} content key registered in the same batch)"
                )
            return
        target = catalog.get(ref)
        if target is None:
            raise ContentError(
                f"{entry.key}: {field} '{ref}' is not registered in this mod "
                f"(same-namespace references must point at a {what} entry in the same mod/batch)"
            )
        if target.ctype not in allowed_ctypes:
            raise ContentError(
                f"{entry.key}: {field} '{ref}' must be {what}, but that entry is type {target.ctype!r}"
            )

    def check_native_weapon(field: str, ref: str | None) -> Declaration | None:
        if ref is None:
            return None
        check_key(field, ref, {"weapon"}, "a weapon")
        return catalog.get(ref)

    def check_binding_target(field: str, weapon_entry: Declaration | None) -> None:
        if weapon_entry is not None and (weapon_entry.effects or weapon_entry.traits):
            raise ContentError(
                f"{entry.key}: {field} '{weapon_entry.key}' has effects/traits bindings and is emitted as a raw "
                "native weapon row through mhgu.native_rows; mhgu.lua native recipes can only attach to "
                "mhgu.weapon(...) entries — keep native recipe targets/to on a non-binding weapon entry or "
                "hand-write the raw weapon row/recipe"
            )

    if recipe.native:
        target_entry = check_native_weapon("recipe target", recipe.target)
        if target_entry is None:
            raise ContentError(f"{entry.key}: native recipe requires target (a native weapon content key in this mod)")
        check_binding_target("recipe target", target_entry)
        if recipe.level is not None:
            levels = target_entry.level_count or 0
            if recipe.kind == "upgrade":
                if levels < 2 or not (1 <= recipe.level <= levels - 1):
                    raise ContentError(
                        f"{entry.key}: upgrade level {recipe.level} out of range 1..{max(levels - 1, 0)} "
                        f"for target weapon '{recipe.target}' with {levels} level(s)"
                    )
            elif recipe.kind == "derive":
                if not (1 <= recipe.level <= levels):
                    raise ContentError(
                        f"{entry.key}: derive level {recipe.level} out of range 1..{levels} "
                        f"for target weapon '{recipe.target}' with {levels} level(s)"
                    )
        check_binding_target("recipe.to", check_native_weapon("recipe.to", recipe.to))
        for index, (item, _qty) in enumerate(recipe.materials, 1):
            if isinstance(item, str):
                target = catalog.get(item)
                if target is None:
                    raise ContentError(
                        f"{entry.key}: recipe.materials[{index}].item '{item}' is not registered in this mod "
                        "(native recipe materials must reference a native item entry in the same batch or a numeric item ID)"
                    )
                if target.ctype != "item":
                    raise ContentError(
                        f"{entry.key}: recipe.materials[{index}].item '{item}' must be an item, but that entry is "
                        f"type {target.ctype!r}"
                    )
        return
    # Metadata-only recipe: same-namespace refs follow mhgu.lua catalog checks.
    if recipe.target is not None:
        check_key("recipe.target", recipe.target, {"weapon", "armor", "item"}, "a weapon/armor/item")
    if isinstance(recipe.item, str):
        check_key("recipe.item", recipe.item, {"item"}, "an item")
    for index, (item, _qty) in enumerate(recipe.materials, 1):
        if isinstance(item, str):
            check_key(f"recipe.materials[{index}].item", item, {"item"}, "an item")


def _item_lua(
    key: str,
    *,
    name: tuple[str, dict[str, str]],
    description: tuple[str, dict[str, str]],
    native_id: int,
    icon_type: int,
    rarity: int,
    sell_price: int,
    max_carry: int,
) -> str:
    fields = [
        f"id = {native_id}",
        f"rarity = {rarity}",
        f"icon_type = {icon_type}",
        f"sell_price = {sell_price}",
        f"max_carry = {max_carry}",
    ]
    lines = [f"mhgu.item({lua_string(key)}, {{", *_text_field_lines(name, description)]
    lines.append(f"    native = {{ {', '.join(fields)} }},")
    lines.append("})")
    return "\n".join(lines)


def _armor_lua(
    key: str,
    *,
    name: tuple[str, dict[str, str]],
    description: tuple[str, dict[str, str]],
    native_id: int,
    part: int,
    model_id: int,
    price: int,
    defenses: list[int],
    shop: bool,
    effects: tuple[object, ...] = (),
    traits: tuple[object, ...] = (),
) -> str:
    lines = [f"mhgu.equipment({lua_string(key)}, {{", *_text_field_lines(name, description)]
    lines += [
        "    native = {",
        f"        id = {native_id}, part = {part}, model_id = {model_id},",
        "        male_wearable = true, female_wearable = true, blade_wearable = true, gunner_wearable = true,",
        f"        price = {price}, shop = {'true' if shop else 'false'},",
    ]
    if len(defenses) == 1:
        lines.append(f"        levels = {{ {{ defense = {defenses[0]} }} }},")
    else:
        lines.append("        levels = {")
        lines.extend(f"            {{ defense = {value} }}," for value in defenses)
        lines.append("        },")
    if effects:
        lines.append(f"        effects = {_lua_value(list(effects))},")
    if traits:
        lines.append(f"        traits = {_lua_value(list(traits))},")
    lines += [
        "    },",
        "})",
    ]
    return "\n".join(lines)


def _weapon_level_lua(row: dict[str, int]) -> str:
    parts = [f"attack = {row['attack']}", f"kire_type = {row['kire_type']}"]
    for field in ("kire_level", "slots", "affinity", "defense"):
        if field in row:
            parts.append(f"{field} = {row[field]}")
    return "{ " + ", ".join(parts) + " }"


def _weapon_lua(
    key: str,
    *,
    name: tuple[str, dict[str, str]],
    description: tuple[str, dict[str, str]],
    data_id: int,
    weapon_kind: str,
    model_id: int,
    price: int,
    rarity: int,
    levels: list[dict[str, int]],
) -> str:
    lines = [f"mhgu.weapon({lua_string(key)}, {{", *_text_field_lines(name, description)]
    kind = str(_NUMERIC_KINDS[weapon_kind]) if weapon_kind in _NUMERIC_KINDS else lua_string(weapon_kind)
    lines += [
        f"    kind = {kind}, data_id = {data_id}, native = true,",
        f"    price = {price}, model_id = {model_id}, rarity = {rarity},",
    ]
    if len(levels) == 1:
        lines.append(f"    levels = {{ {_weapon_level_lua(levels[0])} }},")
    else:
        lines.append("    levels = {")
        lines.extend(f"        {_weapon_level_lua(row)}," for row in levels)
        lines.append("    },")
    lines.append("})")
    return "\n".join(lines)


def _locale_names(locales: dict[str, str]) -> str:
    return ", ".join(lang for lang in LOCALES if lang in locales)


def _build_readme(
    *,
    mod_display: str,
    mod_id: str,
    ctype: str,
    key: str,
    native_id: object,
    name: tuple[str, dict[str, str]],
    description: tuple[str, dict[str, str]],
    level_summary: str | None,
    level_note: str | None,
    style: StyleSpec | None = None,
    mode: str | None = None,
    recipe: RecipeSpec | None = None,
    native: tuple[tuple[str, object], ...] = (),
    content_id: int | None = None,
    meta: tuple[tuple[str, object], ...] = (),
    native_rows: tuple[tuple[str, object], ...] = (),
    effects: tuple[object, ...] = (),
    traits: tuple[object, ...] = (),
    town: TownSpec | None = None,
) -> str:
    def display_value(value: object) -> str:
        if isinstance(value, bool):
            return "`true`" if value else "`false`"
        if isinstance(value, (int, float)):
            return f"`{value}`"
        if isinstance(value, str):
            return f"`{value}`"
        return f"`{_lua_value(value)}`"

    def materials_text(materials: tuple[tuple[str | int, int], ...]) -> str:
        return ", ".join(f"{display_value(item)} x{qty}" for item, qty in materials)

    name_plain, name_locales = name
    desc_plain, desc_locales = description
    native_row_map = dict(native_rows)
    if ctype == TOWN_TYPE:
        if town is None:  # pragma: no cover - declaration() always supplies it
            raise ContentError("town declaration is missing its validated town manifest")
        npc_line = (
            "- NPC archive: `npc = true` -> `npc.arc` is required and redirects only the matching NPC archive."
            if town.npc
            else "- NPC archive: not set (`npc` omitted -> GU default false); `npc.arc` is not required."
        )
        declared = [
            f"- Full town key: `{mod_id}/{town.key}` (local key `{town.key}`, host-qualified with `<mod-id>/`; "
            "type: `town`; native row ID: none — GU assigns a per-session logical slot at startup).",
            f"- Display name: `{town.name}` (plain UTF-8 string, nonblank, at most 79 bytes, no control characters; "
            "GU's `towns` manifest has no locale table).",
            f"- Carrier: `{town.carrier}` (retail village template 1..4; 1 = Bherna; 5 = Palico Ranch is not accepted; "
            "the retail village ID remains in game tables/saves).",
            npc_line,
        ]
    elif ctype == STYLE_TYPE:
        if style is not None and style.custom:
            declared = [
                f"- Content key: `{key}`; type: `style` (`custom = true` native style); native row ID: `style_id = {style.style_id}`."
            ]
        else:
            declared = [
                f"- Content key: `{key}`; type: `style`; native ID: none (styles have no native integer ID; `--id` is ignored)."
            ]
    elif ctype == AMULET_TYPE:
        bundle = native_row_map.get("amulets", {})
        tiers = list(bundle.get("tiers", ())) if isinstance(bundle, Mapping) else []
        skills = list(bundle.get("skill_pools", ())) if isinstance(bundle, Mapping) else []
        slots = list(bundle.get("slot_pools", ())) if isinstance(bundle, Mapping) else []
        declared = [
            f"- Content key: `{key}`; type: `amulet`; mode: native `amulets` bundle through "
            "`mhgu.native_rows({ amulets = { tiers, skill_pools, slot_pools } })` (no catalog `content_id`; the content "
            "key is only a local label, tier IDs are native amulet tier indices).",
        ]
        if tiers:
            declared.append(
                "- Tiers: "
                + ", ".join(f"`{row['id']}` ({row['name']})" for row in tiers)
                + f" ({len(tiers)} declared; each emitted as `{{ id, name, details, price, rarity }}`)."
            )
        else:
            declared.append("- Tiers: not set (no `tiers` field).")
        if skills:
            declared.append(
                "- Skill pools: "
                + ", ".join(
                    f"pool `{row['pool']}` -> skill_type `{row['skill_type']}` ({row['min_value']}..{row['max_value']})"
                    for row in skills
                )
                + f" ({len(skills)} declared; emitted as `skill_pools = {{ ... }}`)."
            )
        else:
            declared.append("- Skill pools: not set (no `skill_pools` field).")
        if slots:
            declared.append(
                "- Slot pools: "
                + ", ".join(
                    f"pool `{row['pool']}` -> probs `{row['probs']}` (sum {sum(row['probs'])})" for row in slots
                )
                + f" ({len(slots)} declared; emitted as `slot_pools = {{ ... }}`; each `probs` has 4 weights summing <= 100)."
            )
        else:
            declared.append("- Slot pools: not set (no `slot_pools` field).")
    elif ctype in PRESET_TYPES:
        section = PRESET_SECTIONS[ctype]
        entries = native_row_map.get(section, {})
        binding = entries.get(key, {}) if isinstance(entries, Mapping) else {}
        binding = binding if isinstance(binding, Mapping) else {}
        declared = [
            f"- Preset name (content key): `{key}`; type: `{ctype}`; mode: native `{section}` map entry through "
            "`mhgu.native_rows(...)` (no catalog `content_id`).",
        ]
        if "template" in binding:
            declared.append(
                f"- Template provider: `{binding['template']}` (emitted as `template = \"{binding['template']}\"`; "
                "builtin `mhgu:*` templates are always registered by the backend)."
            )
        elif "preset" in binding:
            declared.append(
                f"- Base preset: `{binding['preset']}` (emitted as `preset = \"{binding['preset']}\"`; resolved in the "
                "same effect/trait preset store; chain depth <= 8)."
            )
        if "params" in binding:
            declared.append(
                f"- Params: `{_lua_value(binding['params'])}` (emitted as `params = {{ ... }}`; merged base -> derived "
                "when an equipment binding overrides parameters)."
            )
        else:
            declared.append("- Params: not set (no `params` field; template defaults apply).")
    elif ctype in METADATA_TYPES:
        if mode == "native":
            if ctype == "recipe":
                declared = [
                    f"- Content key: `{key}`; type: `recipe`; mode: native recipe row (`mhgu.recipe(..., {{ native = true }})`)."
                ]
            else:
                declared = [f"- Content key: `{key}`; type: `{ctype}`; mode: native row (`{ctype}` ID `{native_id}`)."]
        else:
            declared = [f"- Content key: `{key}`; type: `{ctype}`; mode: metadata-only (no native game row)."]
    else:
        declared = [f"- Content key: `{key}`; type: `{ctype}`; native ID: `{native_id}`."]
    if ctype not in NATIVE_BUNDLE_TYPES and ctype != TOWN_TYPE:
        if name_locales:
            declared.append(f"- Name: locale table with languages: {_locale_names(name_locales)} (emitted as `name = {{ ... }}`).")
        elif not name_plain and ctype in METADATA_TYPES:
            declared.append("- Name: not set (content_meta falls back to the content key).")
        else:
            declared.append("- Name: plain string (no locale table).")
        if desc_locales:
            declared.append(
                f"- Description: locale table with languages: {_locale_names(desc_locales)} (emitted as `description = {{ ... }}`)."
            )
        elif desc_plain:
            declared.append("- Description: plain string.")
        else:
            declared.append("- Description: not set.")
    if ctype == STYLE_TYPE:
        if style is None:  # pragma: no cover - declaration() always supplies it
            raise ContentError("style declaration is missing its validated style details")
        if style.custom:
            controller_line = (
                f"- Controller: `{style.controller}`"
                + (
                    f" with `controller_input = \"{style.controller_input}\"` (emits both a `styles` row and a matching "
                    "`controllers` row with the same ID, weapon kind and art slots)."
                    if style.controller == "registered"
                    else " (no separate `controllers` row)."
                )
            )
            declared += [
                controller_line,
                "- Weapon kinds: "
                + ", ".join(_style_kind_label(kind) for kind in style.kinds)
                + " (exactly one hunter kind 7..11 / 13..21; emitted as numeric `kinds = { ... }`).",
                f"- Global style ID: `{style.style_id}` (explicitly required for `custom=true`; emitted as "
                f"`style_id = {style.style_id}`, claimed through `rm.content_claim` when the host provides it and "
                "written to `style_id` content metadata).",
                f"- Hunter Art slots: {style.art_slots} (explicitly required; emitted as `art_slots = {style.art_slots}`).",
            ]
            if style.arts:
                declared.append(
                    "- Compatible vanilla Hunter Arts filter: "
                    + ", ".join(str(art) for art in style.arts)
                    + f" (emitted as `arts = {{ {', '.join(str(art) for art in style.arts)} }}`; unique 1..190, only "
                    "narrows the vanilla compatible list)."
                )
            else:
                declared.append(
                    "- Compatible vanilla Hunter Arts filter: not set (omitted `arts` keeps the vanilla compatibility list)."
                )
            if style.sync is not None:
                declared.append(
                    f"- Multiplayer sync replay: `sync = {style.sync}` (1..3; requires moves; action playback only, not full state sync)."
                )
            if style.motion_banks:
                declared.append(
                    "- Motion banks: "
                    + ", ".join(f"`{path}`" for path in style.motion_banks)
                    + " (emitted as `motion_banks = { ... }`; LMT resources under `player\\mot\\` must be provided by the author)."
                )
            else:
                declared.append("- Motion banks: not set (base motion banks 0..7 only).")
            declared.append(
                f"- Moves: {len(style.moves)} declared"
                + (
                    " (emitted as `moves = { ... }`; includes hit/sweep/projectile/branch/air fields as provided)."
                    if style.moves
                    else " (no `moves` field; only the controller/art configuration is registered)."
                )
            )
            declared.append(
                f"- Hunter Arts: {len(style.hunter_arts)} declared"
                + (
                    " (emitted as `hunter_arts = { ... }`; IDs 191..65535, each owns a dedicated move entry)."
                    if style.hunter_arts
                    else " (no `hunter_arts` field; no private Hunter Arts)."
                )
            )
        else:
            if style.base is not None:
                declared.append(
                    f"- Base style: `{style.base}` (native GU index {style.base_index}; emitted as `base = \"{style.base}\"`)."
                )
            else:
                declared.append(
                    "- Base style: not set (no `base` field; `mhgu.style` leaves `apply` false and does not patch the native style byte)."
                )
            if style.kinds:
                declared.append(
                    "- Weapon kinds: "
                    + ", ".join(_style_kind_label(kind) for kind in style.kinds)
                    + " (emitted as numeric `kinds = { ... }`)."
                )
            else:
                declared.append("- Weapon kinds: not restricted (no `kinds` field; the style accepts every hunter kind 7..21).")
            if style.art_slots is None:
                declared.append("- Hunter Art slots: not set (no `art_slots` field; native `art_capacity` stays unchanged).")
            else:
                declared.append(
                    f"- Hunter Art slots: {style.art_slots} (emitted as `art_slots = {style.art_slots}`; overrides native "
                    "`art_capacity` while the style is active, and 0 disables `art_ready`)."
                )
            if style.arts:
                declared.append(
                    "- Compatible Hunter Arts: "
                    + ", ".join(str(art) for art in style.arts)
                    + f" (emitted as numeric `arts = {{ {', '.join(str(art) for art in style.arts)} }}`; a non-empty list "
                    "filters native `art_compatible` while the style is active)."
                )
            else:
                declared.append("- Compatible Hunter Arts: not set (no `arts` field; native `art_compatible` stays unchanged).")
            if style.style_id is not None:
                declared.append(
                    f"- Global style ID: `{style.style_id}` (emitted as `style_id = {style.style_id}`; claimed through "
                    "`rm.content_claim` when the host provides it and written to `style_id` content metadata)."
                )
            else:
                declared.append(
                    "- Global style ID: auto-allocated at `mhgu.finalize()` from 10..65535 (host allocator when present, "
                    "otherwise the local registry; written to `style_id` content metadata)."
                )
    elif ctype in METADATA_TYPES:
        if content_id is not None:
            declared.append(
                f"- Catalog `content_id`: `0x{content_id:04x}` (emitted as `content_id = {content_id}`; claimed through "
                "`rm.content_claim` when the host provides it and written to content metadata)."
            )
        else:
            declared.append(
                "- Catalog `content_id`: auto-allocated at `mhgu.finalize()` from `0x7000..0xffff` (host allocator when "
                "present, otherwise the local registry; written to content metadata)."
            )
        shown_meta = [(field, value) for field, value in meta if field != "content_id"]
        if shown_meta:
            declared.append(
                "- Catalog fields: "
                + ", ".join(f"{display_value(value)} (`{field}`)" for field, value in shown_meta)
                + " (validated against `mhgu.lua` `validate_meta_fields` and copied into content metadata)."
            )
        if recipe is not None:
            if recipe.native:
                parts = [f"kind `{recipe.kind}`", f"target {display_value(recipe.target)}"]
                if recipe.materials:
                    parts.append("materials: " + materials_text(recipe.materials))
                if recipe.level is not None:
                    parts.append(f"level `{recipe.level}`")
                if recipe.to is not None:
                    parts.append(f"to {display_value(recipe.to)}")
                declared.append(
                    "- Native recipe: "
                    + "; ".join(parts)
                    + " (emitted as `native = true` plus top-level `kind`/`target`/`materials`/`level`/`to`)."
                )
            else:
                parts = [f"kind `{recipe.kind}`"]
                if recipe.target is not None:
                    parts.append(f"target {display_value(recipe.target)}")
                if recipe.item is not None:
                    parts.append(f"item {display_value(recipe.item)}")
                if recipe.price is not None:
                    parts.append(f"price `{recipe.price}`")
                if recipe.materials:
                    parts.append("materials: " + materials_text(recipe.materials))
                declared.append("- Recipe metadata: " + "; ".join(parts) + ".")
        if mode == "native" and ctype in ("map", "quest") and native:
            declared.append(
                "- Native row fields: "
                + ", ".join(f"{display_value(value)} (`{field}`)" for field, value in native)
                + " (emitted inside `native = { ... }` and submitted in the `maps`/`quests` native registration batch)."
            )
    elif level_summary:
        declared.append(level_summary)
    if ctype in ("armor", "weapon") and (effects or traits):
        def _binding_line(kind: str, bindings: tuple[object, ...]) -> str:
            shown: list[str] = []
            for binding in bindings:
                if isinstance(binding, str):
                    shown.append(f"`{binding}`")
                elif isinstance(binding, Mapping):
                    ref = binding.get("template")
                    ref_key = "template"
                    if ref is None:
                        ref = binding.get("preset")
                        ref_key = "preset"
                    text = f"`{ref_key} = \"{ref}\"`"
                    if "params" in binding:
                        text += f" params `{_lua_value(binding['params'])}`"
                    shown.append("{" + text + "}")
            return ", ".join(shown)

        target_word = "Armor" if ctype == "armor" else "Native weapon"
        effects_field = "`native.effects`" if ctype == "armor" else "raw `weapons` row `effects`"
        traits_field = "`native.traits`" if ctype == "armor" else "raw `weapons` row `traits`"
        if effects:
            declared.append(
                f"- {target_word} effect bindings ({effects_field}): "
                + _binding_line("effects", effects)
                + " (bare strings are preset references; detailed objects carry template/preset + params)."
            )
        if traits:
            declared.append(
                f"- {target_word} trait bindings ({traits_field}): "
                + _binding_line("traits", traits)
                + " (bare strings use the Auto shorthand: trait preset first, then template name)."
            )

    if ctype == TOWN_TYPE:
        if town is None:  # pragma: no cover - declaration() always supplies it
            raise ContentError("town declaration is missing its validated town manifest")
        notes = town_notes_markdown(mod_id, [town], mixed=False)
    elif ctype == STYLE_TYPE:
        if style is not None and style.custom:
            notes = [
                "- `custom=true` native style: `mhgu.finalize()` submits a native `styles` row (and a `controllers` row for",
                "  `controller = \"registered\"`) through `rm.register_content`; the host registers it into GU's style table.",
                "  Game IDs must not collide with vanilla styles, other mods or existing saves; check",
                "  `docs/RUNTIME-MODS-API.md` §5.1 / §5.3.8 and back up saves before testing (custom style IDs and custom arts",
                "  are stored in the save extension file).",
                "- Required native fields: explicit `style_id` 10..65535 (GU native styles 0..5 are different; `mhgu.lua` does",
                "  **not** auto-allocate `style_id` for `custom=true` rows), explicit `art_slots` 0..3, a `controller`",
                "  (`stock`, `swap_x_a` or `registered` + matching `controller_input`), and exactly one hunter kind",
                "  (7..11 or 13..21; kind 12 / GU class 5 is unused and rejected by the backend).",
                "- `custom=true` cannot mix with Lua-side style features: `base`, `apply`, `weapons`, `commands`, `gauge`,",
                "  `rules`, `on_frame`/`on_hit`/`on_equip`/`on_unequip`/`on_damage`/`on_settle` are rejected by `mhgu.lua`.",
                "- Validation mirrors `mhgu.lua` `validate_style` / `native_batch` and the GU backend `Binding::valid` /",
                "  `custom::validate` / sweep / projectile validators: moves <= 256, hunter_arts <= 64, motion_banks <= 8,",
                "  unique IDs/buttons/replace/arts, `start < end <= 3600`, `blend` 0..60, `rate` 10..400, hit windows sorted,",
                "  non-overlapping per hand and within `start..end`, projectile limit 16, branch windows and same-button",
                "  overlap, `next`/branch reachability (no unreachable moves, no automatic `next` loops, art/air rules),",
                "  sweep/projectile HTS path + coordinate ranges, and every declared `motion_bank` used by bank 8+i.",
                "- `arts` on a custom style is the vanilla Hunter Art compatibility filter (unique 1..190); private Hunter",
                "  Arts live in `hunter_arts` (IDs 191..65535, each owns a free non-air move entry) and require `art_slots >= 1`.",
                "  `sync` is 1..3 and requires moves; it replays matching action packets only, not full combat state.",
                "- Author-provided assets: `motion_banks` name LMT resources under `player\\mot\\` (virtual banks 8..15);",
                "  clips must be longer than `end` and `motion = bank*1000 + slot`; `hits[].template` is a weapon HDP row;",
                "  `sweep.hts`/`projectile.hts` are HTS resources under `player\\hit\\` (first group: 9 rows for sweep, 1 row for",
                "  projectile). Missing clips/shapes/HDP rows or bad HTS make the move fall back or be rejected by the game.",
                "- `name`/`details` in the native row are resolved through `mhgu.lua` `text()` (`mhgu.locale`, default `zh`;",
                "  fallback `zh`, `en`, `ja`, `zhT`, `ko`, then any string). Native rows store that single resolved string,",
                "  not per-language tables; `content_meta` still records the key/style ID/kinds/arts/custom=true.",
                "- Offline-replay verification only: the generated row shape matches the Relink `forge-bridge` example and",
                "  `tests/forge_rows.lua`, and the generated `main.lua` is run against the real `lib/mhgu.lua` with a mock host",
                "  in this repo's tests. Real in-game menu/action/asset behavior (GU 1.4.0) is not verified headlessly; test on",
                "  a save copy and check `log.txt` for `[rm] register_content <id>: registered (rc=0)` and",
                "  `mhgu: finalized: ... style(s)`.",
                "- Install by copying this folder into `runtime_mods/<id>/` (next to the game executable), restart Relink, then",
                "  select the style in 道具箱 →「更改风格·狩技」 (native custom styles are picked in the equipment box).",
                "- Re-run validation: `python -m rmtool check . --relink <path-to-MHGUXX-Relink>`.",
                "- Localized `name`/`description` tables use the same fallback as upstream `mhgu.locale`; `rmod_check` does not",
                f"  validate locale text; the builder accepts exactly `{', '.join(LOCALES)}`.",
            ]
        else:
            notes = [
                "- Styles have no native game-row ID: the content key defaults to `<mod-id>:style`; `style_id` (10..65535; GU",
                "  native styles are 0..5) is the global numeric style identity and is auto-allocated when omitted. Game IDs must",
                "  not collide with vanilla rows, other mods or existing saves; check `docs/RUNTIME-MODS-API.md` §5.1 / §5.3.8",
                "  and back up saves before testing.",
                "- This builder emits a static (non-`custom`) Lua style only: `name`/`description`, optional `base`, `kinds`,",
                "  `art_slots`, `arts` and `style_id`. It does not emit `custom=true` native style rows, `moves`/`hunter_arts`/",
                "  `motion_banks`, a `controller`/`controller_input`, a `gauge` HUD, `commands`, `rules`, `notes` or Lua callbacks",
                "  (`on_frame`/`on_hit`/`on_equip`/`on_unequip`/`on_damage`/`on_settle`); hand-write `mhgu.style(...)` or start",
                "  from the `content-style-weapon` preset / `examples/regdemo` for those.",
                "- A style declaration alone activates nothing: bind it from a hand-written non-native weapon in the same mod",
                "  (`mhgu.weapon(..., { style = \"<key>\", ... })`; native weapons with `native = true` cannot bind a Lua style, and",
                "  `mhgu.finalize()` validates the weapon kind against `kinds`). While that weapon is equipped, the base style index",
                "  is patched into hunter record `+0x4d9` and restored on unequip; `art_slots`/`arts` drive the GU `art_capacity`/",
                "  `art_ready`/`art_compatible` hooks. With no weapon in the mod, `mhgu.finalize()` installs no hooks and produces no",
                "  native registration batch: only the `mhgu` style registry entry and `style_id` content metadata (`rm.content_meta`",
                "  / `rm.content_list(\"style_id\")`) are produced.",
                "- Defaults: `base` defaults to `guild` (index 0) and `kinds` defaults to `gs` (kind 7), mirroring the weapon",
                "  builder's `gs` default. Pass `--base \"\"` (`base=None`) to omit the base override, and `--kinds \"\"` (`kinds=()`",
                "  or an empty sequence) to omit `kinds` and allow every hunter kind 7..21.",
                "- Builder validation follows upstream `mhgu.lua` (`STYLE_FIELDS` / `validate_style` / `check_kind_value` /",
                "  `STYLE_IDS` / `KIND_ALIASES`): base names (case-insensitive, emitted lowercase) or indexes 0..5; `kinds` accepts",
                "  all 14 builder aliases (`gs`, `ls`, `sns`, `db`, `hammer`, `hh`, `lance`, `gl`, `sa`, `cb`, `ig`, `lbg`, `hbg`,",
                "  `bow`) or numeric 7..21 (`mhgu.lua` itself only accepts the verified aliases `gs`, `ls`, `hbg`, `lbg`, `gl`,",
                "  `bow`, `cb`, so the builder resolves aliases and emits numeric kinds); `art_slots` 0..3; `arts` IDs 0..65535;",
                "  `style_id` 10..65535. Numeric kind 12 (GU class 5) is unused by the game and by `content new --type weapon`, but",
                "  `mhgu.lua` accepts it in `kinds`. `custom=true` styles use stricter `arts` 1..190 and are out of scope here.",
                "- Install by copying this folder into `runtime_mods/<id>/` (next to the game executable), restart Relink, then check",
                "  `log.txt` for `[rm] ... registered` / `mhgu: finalized: ... 1 style(s)` / style activation messages.",
                "- Re-run validation: `python -m rmtool check . --relink <path-to-MHGUXX-Relink>`.",
                "- Localized `name`/`description` tables are resolved by upstream `mhgu.lua` (`mhgu.locale`, default `zh`; fallback",
                "  order `zh`, `en`, `ja`, `zhT`, `ko`, then any string value). `rmod_check` does not validate locale text; the",
                f"  builder accepts exactly `{', '.join(LOCALES)}`.",
            ]
    elif ctype == AMULET_TYPE:
        notes = [
            "- Native `amulets` bundle: `mhgu.finalize()` submits one `amulets` object (`tiers` + `skill_pools` +",
            "  `slot_pools`) through `mhgu.native_rows(...)` / `rm.register_content`. `mhgu.lua` `native_batch` accepts at",
            "  most one `amulets` object per batch, so multiple batch `amulet` entries are merged by the builder into one",
            "  object (tiers/skill pools/slot pools concatenated in entry order).",
            "- Field/range source: `runtime/gu/src/equipment/manifest.rs` `AmuletsSectionJson` / `AmuletTierJson` /",
            "  `AmuletSkillJson` / `AmuletSlotJson` and `runtime/gu/bindings/src/amulet.rs` (`NATIVE_AMULET_TIER_COUNT = 11`,",
            "  `AMULET_SKILL_POOLS = 8`, `AMULET_SLOT_POOLS = 4`). Tier `id` 11..255 (0..10 are built-in GU tier indices;",
            "  `0`/`< 11` are rejected by the backend); `price` u32 0..4294967295; `rarity` u8 0..255; tier `name` is required",
            "  and `details` is required by the backend (defaults to `name` when omitted); `skill_pools[]` need all of",
            "  `pool` 0..7, `skill_type` u16 0..65535, `min_value`/`max_value` i8 -128..127 (the builder additionally requires",
            "  `min_value <= max_value`; the GU backend only checks the i8 range); `slot_pools[]` need `pool` 0..3 and",
            "  exactly 4 `probs` bytes 0..255 whose sum is <= 100 (weights for 0..3 slots).",
            "- Tier `name`/`details` are emitted as plain strings: the GU backend `JsonText` also accepts localized maps",
            "  (`default`, `jpn`, `eng`, `fre`, `spa`, `ger`, `ita`, `kor`, `chT`, `chS`), but `mhgu.native_rows` passes raw Lua",
            "  tables and the builder does not emit locale tables for native amulet rows. The content key is only a local",
            "  label; amulets have no catalog `content_id`/`content_meta` entry.",
            "- Duplicate tier IDs inside a bundle or across merged batch entries are rejected by the builder (the backend",
            "  `validate_extras` rejects duplicate tier indices in one batch, and `register_amulet_tier_parsed` rejects runtime",
            "  collisions with built-in tiers and earlier mods). Skill/slot pool rows are appended to the native pool tables;",
            "  their pool indices are the 0..7 / 0..3 `rAmuletSkillData00..07` / `rAmuletSlotData00..03` tables.",
            "- Offline-replay verification only: the generated JSON shape matches `tests/forge_rows.lua` and the backend",
            "  structs above; the generated `main.lua` is run against the real `lib/mhgu.lua` with a mock host in this repo's",
            "  tests. Real in-game amulet rolling/UI behavior (GU 1.4.0) is not verified headlessly; test on a save copy and",
            "  check `log.txt` for `[rm] register_content <id>: registered (rc=0)` and `[gu]` errors on rejection.",
            "- Install by copying this folder into `runtime_mods/<id>/` (next to the game executable), restart Relink, then",
            "  check `log.txt` for `[rm] ... registered` / `mhgu: finalized: ... metadata entries` messages.",
            "- Re-run validation: `python -m rmtool check . --relink <path-to-MHGUXX-Relink>`.",
        ]
    elif ctype in PRESET_TYPES:
        section = PRESET_SECTIONS[ctype]
        notes = [
            f"- Native content preset: `mhgu.finalize()` submits one `{section}` map through `mhgu.native_rows(...)` /",
            f"  `rm.register_content`; `mhgu.lua` `native_batch` accepts at most one `{section}` map per batch, so the builder",
            "  merges multiple batch preset entries into one `mhgu.native_rows` object. Presets have no catalog `content_id`;",
            "  the content key IS the preset name. The builder requires namespaced lowercase keys up to 96 bytes",
            "  (`namespace:path`) and reserves the `mhgu:` namespace for builtin templates; the GU backend itself only requires",
            "  1..127 UTF-8 bytes without NUL (`validate_effect_identifier`).",
            "- Presets are **not** template implementations: they only store `{template|preset, params?}`. Template providers:",
            "  builtin `mhgu:*` templates are always registered at GU startup (`manager.rs::install`):",
            "  effects `mhgu:draw_group`, `mhgu:material_anim`, `mhgu:bone_gimmick`, `mhgu:sound_bank`, `mhgu:particle`;",
            "  traits `mhgu:bladescale`, `mhgu:evade_reload`, `mhgu:chaotic_affinity`, `mhgu:deviant_gauge`,",
            "  `mhgu:enhanced_close_coating`. Other template names must be provided by another mod; the backend rejects",
            "  non-builtin `mhgu:*` template registrations (`bindings.rs::validate_template_descriptor`), so the builder rejects",
            "  unknown `mhgu:*` names and effect/trait store mismatches before generating files.",
            "- `template` and `preset` are mutually exclusive (one is required); `params` must be a non-empty JSON object.",
            "  The builder rejects JSON `null` and empty objects inside `params` because `mhgu.lua` `native_json` cannot",
            "  represent them (a Lua table literal `{k = nil}` drops the key; an empty Lua table encodes as `[]`, not `{}`), and",
            "  it rejects numbers with magnitude > 4294967295 and table nesting deeper than the `native_json` limit (tables are",
            "  asserted `depth < 16` from the batch root).",
            "- Resolution: a binding `{preset = X}` follows preset chains in the same store (effect presets and trait presets",
            "  are separate stores) up to `MAX_PRESET_DEPTH = 8` presets, merging params base -> derived (derived wins; a",
            "  binding's own params are merged last). The builder statically rejects cycles, chains longer than 8 same-batch",
            "  presets, and references to a preset declared in the other store in the same batch. References to presets or",
            "  templates from other mods pass through and are resolved at runtime; a missing provider leaves an equipment",
            "  binding pending (and eventually dropped with a warning), while preset registration itself still succeeds.",
            "- Template parameter schemas/ranges are validated by the backend when an equipment binding is instantiated",
            "  (`validate_and_compile_params`); wrong/missing params drop that binding with a warning, they do not fail the",
            "  content batch. This builder validates the JSON shape/limits only, so callers should copy the builtin schema",
            "  from `runtime/gu/src/equipment/{effects,traits}/builtin.rs` or the provider mod's documentation.",
            "- Preset registration is process-wide: the backend rejects any preset name already registered by an earlier mod",
            "  or batch (`duplicate amulet tier or equipment preset`), so choose unique names. Presets alone do not attach to",
            "  any equipment; bind them from armor `effects`/`traits` (same batch or another mod with the preset registered).",
            "- Offline-replay verification only: registration/JSON shape is verified with real `rmod_check` and the real",
            "  `lib/mhgu.lua` mock host; real in-game effect/trait behavior (builtin template params, visuals/combat effects,",
            "  provider loading order) is not verified headlessly. Test on a save copy and check `log.txt` for",
            "  `[rm] register_content <id>: registered (rc=0)` and `[gu]` warnings about dropped bindings.",
            "- Install by copying this folder into `runtime_mods/<id>/` (next to the game executable), restart Relink, then",
            "  check `log.txt` for `[rm] ... registered` / `mhgu: finalized: ... metadata entries` messages.",
            "- Re-run validation: `python -m rmtool check . --relink <path-to-MHGUXX-Relink>`.",
        ]
    elif ctype in METADATA_TYPES:
        install_note = (
            "- Install by copying this folder into `runtime_mods/<id>/` (next to the game executable), restart Relink, then check",
            "  `log.txt` for `[rm] ... registered` / `mhgu: finalized: ... metadata entries` / `content meta set` messages.",
        )
        id_note = (
            "- Catalog IDs (`content_id` 0x100..0xffff, auto-allocated 0x7000..0xffff when omitted) must not collide with",
            "  vanilla data, other mods or existing saves; `mhgu.finalize()` claims them through `rm.content_claim` when the host",
            "  supports it and writes `rm.content_meta`. Check `docs/RUNTIME-MODS-API.md` §5.3.3 / §5.3.8 and back up saves.",
        )
        common_tail = [
            "- Re-run validation: `python -m rmtool check . --relink <path-to-MHGUXX-Relink>`.",
            "- Localized `name`/`description` tables are resolved by upstream `mhgu.lua` (`mhgu.locale`, default `zh`; fallback",
            "  order `zh`, `en`, `ja`, `zhT`, `ko`, then any string value). Native rows and content metadata store only the",
            "  resolved single string. `rmod_check` does not validate locale text; the",
            f"  builder accepts exactly `{', '.join(LOCALES)}`.",
        ]
        if mode == "native" and ctype == "map":
            notes = [
                "- Native map row: emits `mhgu.map(..., { native = { id, areas[, names] } })`; `mhgu.finalize()` validates",
                "  `id` 28..99 and `areas` 1..13 and submits a `maps` native batch to `rm.register_content` for the GU stage",
                "  registry. `name` is emitted from the content name; `names` (optional) must contain all 9 language slots",
                "  (jpn,eng,fre,spa,ger,ita,kor,chT,chS) because Lua tables cannot carry JSON `null` fallbacks — omit `names` to",
                "  use `name` for every language.",
                "- Author-provided assets are required for playable maps (stage/area ARC data etc.); the builder emits only the",
                "  registration row. Offline-replay verification only: the row mirrors `tests/forge_rows.lua` and the GU backend",
                "  `Map` struct (`runtime/gu/src/registry.rs`); real in-game map loading/navigation was not verified headlessly.",
                "- Native rows and metadata fields in the same declaration are independent: catalog fields (content_id etc.) are",
                "  exported to `rm.content_meta`; native row fields are submitted in the `maps` batch. Check `log.txt` for",
                "  `[rm] register_content <id>: registered (rc=0)` and `[gu]` errors on rejection.",
                *id_note,
                *install_note,
                *common_tail,
            ]
        elif mode == "native" and ctype == "quest":
            notes = [
                "- Native quest row: emits `mhgu.quest(..., { native = { quest_id, category, star, group, unlock?, ... } })`;",
                "  `mhgu.finalize()` validates `quest_id >= 10000000` and submits a `quests` native batch to `rm.register_content`.",
                "  The builder mirrors the GU backend `JsonQuest` / `prepare` rules: category `village|hub|arena|training|special_permit`,",
                "  category-specific `star` (village 1..10, hub 1..7 or 11..14, arena 0, training 1..3, special_permit 1..18),",
                "  `group` of 3 bytes (0..255), `unlock` `always`/`locked`/`mirror` (mirror target must be non-zero and not itself),",
                "  `required_species` (single 0..65535 or array of non-zero IDs, deduplicated), `required_map` custom map 28..99,",
                "  `prowler` and `player_start_area` 0..12. `intro` cutscenes and `icons` are not emitted by the builder",
                "  (hand-write `mhgu.quest` for those).",
                "- Author-provided quest/map/species resources are required for playable content; registration alone does not add",
                "  quest arcs, rewards, or map data. Offline-replay verification only: the row mirrors `tests/forge_rows.lua` and",
                "  the GU backend `JsonQuest` (`runtime/gu/src/quest/manifest.rs`); real in-game acceptance/progress was not verified",
                "  headlessly. Requirements/progress use `quest_id`; unregistered IDs keep the numeric rules.",
                "- Native rows and metadata fields in the same declaration are independent: catalog fields (content_id etc.) are",
                "  exported to `rm.content_meta`; native row fields are submitted in the `quests` batch. Check `log.txt` for",
                "  `[rm] register_content <id>: registered (rc=0)` and `[gu]` errors on rejection.",
                *id_note,
                *install_note,
                *common_tail,
            ]
        elif mode == "native" and ctype == "recipe":
            notes = [
                "- Native recipe: emits `mhgu.recipe(..., { native = true, kind, target, materials?, level?, to? })`. It attaches",
                "  native trade data to a native weapon declared in the **same mod/batch**: `shop` sets the weapon shop flag;",
                "  `forge` attaches a forge recipe; `upgrade` attaches a recipe to source level `1..levels-1`; `derive` attaches",
                "  a derivation from source level `1..levels` to another native weapon `to` in the mod. Price comes from the",
                "  weapon row, not the recipe.",
                "- `mhgu.lua` requires the target (and derive `to`) to be native weapons in this mod (`native = true`, which the",
                "  weapon builder emits) and materials to be native items in this mod or numeric item IDs 1..65534 (qty 1..255).",
                "  Because at least one weapon must be declared alongside the recipe, native recipes are generated with",
                "  `content batch` (or hand-written Lua); `content new --type recipe --native` is rejected with an explanation.",
                "  Duplicate `shop`/`forge` and duplicate `upgrade` levels for the same target are rejected by the builder.",
                "- Offline-replay verification only: the shape mirrors `mhgu.lua` `native_batch` and `tests/forge_rows.lua` /",
                "  `forge-bridge`; real in-game shop/forge/upgrade/derive UI behavior was not verified headlessly. Check `log.txt`",
                "  for `[rm] register_content <id>: registered (rc=0)` and back up saves.",
                *id_note,
                *install_note,
                *common_tail,
            ]
        else:
            extra = ""
            if ctype == "recipe":
                extra = (
                    " `kind` is required and must be `shop`, `forge`, `upgrade` or `derive`; same-namespace `target`/`item`/"
                    "`materials` references must point at entries registered in the same mod (batch), and `price` is copied to"
                    " content metadata."
                )
            notes = [
                f"- **Metadata-only** declaration: emits `mhgu.{ctype}(...)` metadata accepted by `mhgu.lua` `validate_extras` /",
                "  `validate_meta_fields`; `mhgu.finalize()` claims/allocates `content_id` and writes `rm.content_meta`.",
                "  It does **not** register a native game row: no playable quest/map/monster/recipe is created without a native row",
                "  (`mhgu.native_rows` / native batch, or hand-written Lua). Metadata is useful for cross-mod catalogs, UIs, tools",
                f"  and `rm.content_list`/`rm.content_meta_get` consumers.{extra}",
                *id_note,
                *install_note,
                *common_tail,
            ]
        if ctype == "monster":
            notes[1:1] = [
                "- Native monster rows are not generated by the builder: `monsters` native rows need species resources,",
                "  template/behavior or controller data plus asset files and can fail at registration for reasons a static",
                "  generator cannot verify headlessly. Only metadata is emitted; hand-write `mhgu.native_rows` / native batches",
                "  using `docs/RUNTIME-MODS-MONSTERS.md`, `tests/forge_rows.lua` and `tests/lua_monster_mod.lua` for playable monsters.",
            ]
    else:
        notes = [
            f"- Native ID used: `{native_id}`. Game IDs must not collide with vanilla rows, other mods or existing saves; check",
            "  `docs/RUNTIME-MODS-API.md` §5.3.8 and back up saves before testing.",
            "- Install by copying this folder into `runtime_mods/<id>/` (next to the game executable), restart Relink, then check",
            "  `log.txt` for `[rm] ... registered` / load messages.",
            "- Re-run validation: `python -m rmtool check . --relink <path-to-MHGUXX-Relink>`.",
            "- Localized `name`/`description` tables are resolved by upstream `mhgu.lua` (`mhgu.locale`, default `zh`; fallback",
            "  order `zh`, `en`, `ja`, `zhT`, `ko`, then any string value). `rmod_check` does not validate locale text; the",
            f"  builder accepts exactly `{', '.join(LOCALES)}`.",
        ]
        if level_note:
            notes.append(level_note)
        if ctype == "armor" and (effects or traits):
            notes.append(
                "- Armor effect/trait bindings: emitted inside the native `armor` row as `effects` / `traits` arrays\n"
                "  (backend `ArmorEquipmentJson` -> `EffectBindingJson`). A bare string in `effects` is a preset reference\n"
                "  (`BindingRef::Preset`); a bare string in `traits` is the Auto shorthand (trait preset if registered, else\n"
                "  template name). Detailed `{template|preset, params}` objects are emitted as given. Presets must be\n"
                "  registered in the same batch or by another loaded mod; builtin `mhgu:*` templates are always available.\n"
                "  Bindings are queued when the GU armor table loads and instantiated by the backend effect/trait manager\n"
                "  (`resolve_with_templates` + `validate_and_compile_params`); a missing provider or bad params drops that\n"
                "  binding with a warning instead of failing the batch. Real in-game effect/trait behavior is not verified\n"
                "  headlessly; test on a save copy and check `log.txt` for `[gu]` binding warnings."
            )
        if ctype == "weapon" and (effects or traits):
            notes.append(
                "- Native weapon effect/trait bindings: emitted on a raw native `weapons` group row through\n"
                "  `mhgu.native_rows({ weapons = { { weapon = <class>, equipments = { { id, name, details, price, model_id,\n"
                "  rarity, levels, effects, traits } } } } })` instead of `mhgu.weapon(..., { native = true })`, because\n"
                "  upstream `WEAPON_FIELDS`/`native_batch` do not expose `effects`/`traits`. The GU backend\n"
                "  `NativeWeaponJson` (`runtime/gu/src/equipment/manifest.rs`) accepts the same `EffectBindingJson` arrays\n"
                "  as armor; custom IDs >= 256 are registered by `wide::register`, which calls `bind_weapon(effects,\n"
                "  traits)` during batch apply (so bindings are instantiated before the armor table load hook). A bare\n"
                "  string in `effects` is a preset reference (`BindingRef::Preset`); a bare string in `traits` is the Auto\n"
                "  shorthand (trait preset first, then template name). Presets must be registered in the same batch or by\n"
                "  another loaded mod; builtin `mhgu:*` templates are always available; missing providers/bad params drop\n"
                "  that binding with a warning instead of failing the batch.\n"
                "- Raw binding weapon side effects: the builder replicates `mhgu.weapon(..., { native = true })`'s\n"
                "  `weapon_piece` content ID claim (`rm.content_claim(\"weapon_piece\", data_id)` when the host provides\n"
                "  claim+alloc) and `rm.content_meta(\"weapon_piece\", data_id, ...)` record inline (same fields: id, name,\n"
                "  piece_id, kind, base_id, icon_slot, style, obtain_box, box_level, obtain, instance), before\n"
                "  `mhgu.finalize()`. The row is not an `mhgu.weapon` entry, so `mhgu.weapon_entry`/`mhgu.get` do not know\n"
                "  it and `mhgu.recipe(..., { native = true })` cannot target it (native recipe targets/`to` must stay on\n"
                "  non-binding weapon entries; the builder rejects targeting a binding weapon). `name`/`details` are\n"
                "  resolved like `mhgu.lua` `text()` (default `zh`, then `en`, `ja`, `ko`, ...). The `mhgu: finalized:\n"
                "  N weapon(s)` log line counts only `mhgu.weapon` entries (raw binding weapons are not included in N;\n"
                "  their claims/content_meta are emitted inline before `mhgu.finalize()`).\n"
                "- Real in-game effect/trait behavior (builtin template params, visuals/combat effects, provider loading) is\n"
                "  not verified headlessly; test on a save copy and check `log.txt` for `[rm] register_content <id>:\n"
                "  registered (rc=0)` and `[gu]` binding warnings."
            )

    if ctype == TOWN_TYPE:
        if town is None:  # pragma: no cover - declaration() always supplies it
            raise ContentError("town declaration is missing its validated town manifest")
        return (
            f"# {mod_display}\n\n"
            f"Generated by `rmtool content new` ({ctype}). Directory: `{mod_id}`.\n\n"
            "- `mod.ini`: kind=lua, entry `main.lua`.\n"
            "- `main.lua`: custom town registration via `rm.register_content(...)`; all towns are merged into one "
            "`towns` batch (direct call; no `mhgu` helper needed).\n"
            "- `lib/`: not bundled: a town-only mod calls `rm.register_content` directly and does not load "
            "`lib/mhgu.lua`.\n\n"
            "## Declared content\n\n"
            + "\n".join(declared)
            + "\n\n## Custom town archives\n\n"
            + town_assets_markdown(mod_id, [town])
            + "\n\n## Notes\n\n"
            + "\n".join(notes)
            + "\n"
        )
    return (
        f"# {mod_display}\n\n"
        f"Generated by `rmtool content new` ({ctype}). Directory: `{mod_id}`.\n\n"
        "- `mod.ini`: kind=lua, entry `main.lua`.\n"
        f"- `main.lua`: declarative `{ctype}` content via `lib/mhgu.lua`; calls `mhgu.finalize()`.\n"
        "- `lib/`: upstream `mhgu.lua` / `content.lua` / `registry.lua` copies from the Relink SDK.\n\n"
        "## Declared content\n\n"
        + "\n".join(declared)
        + "\n\n## Notes\n\n"
        + "\n".join(notes)
        + "\n"
    )


def declaration(
    mod_id: str,
    *,
    ctype: str,
    native_id: int | None = None,
    name: str | None = None,
    description: str | None = "",
    name_locales: dict[str, str] | None = None,
    description_locales: dict[str, str] | None = None,
    content_key: str | None = None,
    icon_type: int = 20,
    rarity: int = 1,
    sell_price: int = 1,
    max_carry: int = 10,
    part: int = 0,
    model_id: int = 1,
    price: int = 180,
    defense: int | Sequence[int] | None = None,
    defenses: int | Sequence[int] | None = None,
    shop: bool = True,
    weapon_kind: str = "gs",
    attack: int = 82,
    kire_type: int = 1,
    attacks: int | Sequence[int] | None = None,
    kire_types: int | Sequence[int] | None = None,
    kire_levels: int | Sequence[int] | None = None,
    slots: int | Sequence[int] | None = None,
    affinities: int | Sequence[int] | None = None,
    base: object = _STYLE_BASE_DEFAULT,
    kinds: str | Sequence[str | int] | None = DEFAULT_STYLE_KINDS,
    weapon_kinds: str | Sequence[str | int] | None = None,
    art_slots: int | str | None = None,
    arts: int | Sequence[int] | str | None = None,
    style_id: int | str | None = None,
    custom: bool = False,
    controller: object = None,
    controller_input: object = None,
    moves: object = None,
    hunter_arts: object = None,
    motion_banks: object = None,
    sync: object = None,
    metadata: Mapping[str, object] | None = None,
    native: Mapping[str, object] | None = None,
    effects: object = None,
    traits: object = None,
    template: object = None,
    preset: object = None,
    params: object = None,
    native_limits: bool = True,
    town_key: object = None,
    carrier: object = None,
    npc: object = None,
) -> Declaration:
    """Render a validated registration. Batches also enforce GU backend limits.

    ``item`` / ``armor`` / ``weapon`` require ``native_id`` (the native game
    row / weapon ``data_id``).  ``style`` ignores ``native_id`` (styles have no
    native integer row ID) and validates ``base`` / ``kinds`` / ``art_slots`` /
    ``arts`` / ``style_id`` instead; with ``custom=True`` it validates the
    native custom-style fields (``controller``/``controller_input``,
    ``moves``/``hunter_arts``/``motion_banks``/``sync``) and requires explicit
    ``style_id``/``art_slots``.  ``quest``/``map``/``monster``/``recipe`` use
    ``metadata`` (catalog fields) and ``native`` (native row body for
    map/quest/recipe; monster native rows are rejected).  ``amulet`` uses
    ``native`` as the atomic ``amulets`` bundle (``tiers``/``skill_pools``/
    ``slot_pools``) and emits it through ``mhgu.native_rows``;
    ``effect_preset``/``trait_preset`` use the content key as the preset name
    plus ``template`` XOR ``preset`` and optional ``params``.  Armor accepts
    optional ``effects``/``traits`` bindings.  See :func:`create_content_mod`
    for the parameter documentation.
    """
    if ctype != TOWN_TYPE and any(value is not None for value in (town_key, carrier, npc)):
        raise ContentError(
            "--town-key/--key, --carrier and --npc are only valid with --type town "
            f"(got --type {ctype})"
        )
    if ctype == TOWN_TYPE:
        if native_id is not None:
            raise ContentError(
                "--id is not a native row ID for town: GU assigns a per-session slot from the mod id and local "
                "town key; use --town-key/--key for the local key"
            )
        _reject_stray_bundle_args(ctype, effects=effects, traits=traits, template=template, preset=preset, params=params)
        if custom or controller is not None or controller_input is not None or moves is not None or hunter_arts is not None or motion_banks is not None or sync is not None:
            raise ContentError(
                "--custom/--controller/--moves/--hunter-arts/--motion-banks/--sync are only valid with --type style "
                "(got --type town)"
            )
        if metadata is not None or native is not None:
            raise ContentError(
                "towns have no catalog metadata or mhgu native row object (content_id/content_meta and native rows "
                "are not emitted; GU assigns per-session slots from the mod id + local key); pass key/name/carrier/npc "
                "with --type town"
            )
        if content_key is not None:
            raise ContentError(
                "--content-key is not used for town: GU towns have no content key; pass the local key with "
                "--town-key/--key (full key becomes <mod-id>/<key>)"
            )
        if name_locales or description_locales:
            raise ContentError(
                "towns use the plain GU manifest name/carrier/npc fields only: "
                "--name-locale/--description-locale are not supported for --type town"
            )
        if description not in (None, ""):
            raise ContentError(
                "towns have no description field in GU's towns manifest: --description is not supported for --type town"
            )
        raw: dict[str, object] = {}
        if town_key is not None:
            raw["key"] = town_key
        if name is not None:
            raw["name"] = name
        if carrier is not None:
            raw["carrier"] = carrier
        if npc is not None:
            raw["npc"] = npc
        return town_declaration(mod_id, raw)
    if ctype == AMULET_TYPE:
        if native_id is not None:
            raise ContentError(
                "--id is not a native row ID for amulet: tiers carry their own native tier IDs 11..255 inside "
                "native.tiers[].id; the content key is only a local label"
            )
        _reject_stray_bundle_args(ctype, effects=effects, traits=traits, template=template, preset=preset, params=params)
        if custom or controller is not None or controller_input is not None or moves is not None or hunter_arts is not None or motion_banks is not None or sync is not None:
            raise ContentError(
                "--custom/--controller/--moves/--hunter-arts/--motion-banks/--sync are only valid with --type style "
                "(got --type amulet)"
            )
        if metadata is not None:
            raise ContentError(
                "amulets have no catalog metadata (content_id etc.): native tier rows carry name/details/price/rarity "
                "and the bundle is submitted through mhgu.native_rows; the content key is only a local label"
            )
        if name is not None or description not in (None, "") or name_locales or description_locales:
            raise ContentError(
                "amulet bundles carry per-tier name/details; top-level name/description/locales are not used "
                "(set native.tiers[].name and native.tiers[].details instead)"
            )
        if native is None:
            raise ContentError(
                "amulet requires a native bundle: pass --amulet-file FILE (JSON object with tiers/skill_pools/"
                "slot_pools) or batch native = {tiers, skill_pools, slot_pools}"
            )
        bundle = _normalize_amulet_bundle(native, label="amulet native")
        key = _content_key(mod_id, ctype, content_key)
        rows = (("amulets", bundle),)
        return Declaration(
            ctype, None, key, _native_rows_lua(rows), ("", {}), ("", {}), None, None,
            mode="native", native_rows=rows,
        )
    if ctype in PRESET_TYPES:
        if native_id is not None:
            raise ContentError(
                f"--id is not used for {ctype}: the preset name is the content key (--content-key/key); "
                "the native preset row is generated automatically"
            )
        _reject_stray_bundle_args(ctype, effects=effects, traits=traits, template=None, preset=None, params=None)
        if custom or controller is not None or controller_input is not None or moves is not None or hunter_arts is not None or motion_banks is not None or sync is not None:
            raise ContentError(
                "--custom/--controller/--moves/--hunter-arts/--motion-banks/--sync are only valid with --type style "
                f"(got --type {ctype})"
            )
        if native is not None:
            raise ContentError(
                f"{ctype} takes template/preset/params fields, not native={{...}} (the native preset row is generated "
                "automatically; for amulet bundles use --type amulet)"
            )
        if metadata is not None:
            raise ContentError(
                f"{ctype} has no catalog metadata (content_id etc.): a preset is only a named {{template|preset, "
                "params?}} reference registered through mhgu.native_rows"
            )
        if name is not None or description not in (None, "") or name_locales or description_locales:
            raise ContentError(
                f"{ctype} entries have no display name/description; the preset name is the content key "
                "(--content-key/key, default <mod>:<type>)"
            )
        key = _content_key(mod_id, ctype, content_key)
        if key.startswith("mhgu:"):
            raise ContentError(
                f"{ctype} name {key!r} uses the reserved mhgu:* namespace, which only holds builtin template names; "
                "choose a preset name in your own namespace (e.g. <mod>:preset_name)"
            )
        store = "effect" if ctype == "effect_preset" else "trait"
        binding = _normalize_preset_binding(
            key, template=template, preset=preset, params=params, store=store, label=ctype
        )
        section = PRESET_SECTIONS[ctype]
        rows = ((section, {key: binding}),)
        return Declaration(
            ctype, None, key, _native_rows_lua(rows), ("", {}), ("", {}), None, None,
            mode="native", native_rows=rows,
        )
    if ctype in METADATA_TYPES:
        if native_id is not None:
            raise ContentError(
                f"--id is not a native row ID for {ctype}; pass native row fields under native={{...}} "
                "(map id / quest_id) or use --content-id for catalog IDs"
            )
        _reject_stray_bundle_args(ctype, effects=effects, traits=traits, template=template, preset=preset, params=params)
        if custom or controller is not None or controller_input is not None or moves is not None or hunter_arts is not None or motion_banks is not None or sync is not None:
            raise ContentError(
                f"--custom/--controller/--moves/--hunter-arts/--motion-banks/--sync are only valid with --type style "
                f"(got --type {ctype})"
            )
        return _prepare_content_declaration(
            mod_id,
            ctype=ctype,
            name=name,
            description=description,
            name_locales=name_locales,
            description_locales=description_locales,
            content_key=content_key,
            metadata=metadata,
            native=native,
        )
    if metadata is not None or native is not None:
        raise ContentError(
            f"metadata/native fields are only supported for {', '.join(METADATA_TYPES)} declarations (got --type {ctype})"
        )
    if template is not None or preset is not None or params is not None:
        raise ContentError(
            "--template/--preset/--params are only valid with --type effect_preset or --type trait_preset"
        )
    _check_binding_target_type(ctype, effects, traits)
    if ctype not in CONTENT_TYPES:
        raise ContentError("--type must be one of: " + ", ".join(BUILDER_TYPES))
    if custom and ctype != STYLE_TYPE:
        raise ContentError("--custom=true is only valid with --type style")
    if ctype != STYLE_TYPE and any(
        value is not None for value in (controller, controller_input, moves, hunter_arts, motion_banks, sync)
    ):
        raise ContentError(
            "--controller/--controller-input/--moves/--hunter-arts/--motion-banks/--sync require --type style --custom"
        )
    if ctype != STYLE_TYPE and native_id is None:
        raise ContentError("--id is required for item/armor/weapon content")
    name_info = _prepare_name(name, name_locales)
    description_info = _prepare_description(description, description_locales)
    key = _content_key(mod_id, ctype, content_key)
    part_v = None
    armor_series = None
    style_info: StyleSpec | None = None
    level_summary: str | None = None
    level_note: str | None = None
    weapon_level_count: int | None = None
    effect_bindings: tuple[object, ...] = ()
    trait_bindings: tuple[object, ...] = ()
    native_rows: tuple[tuple[str, object], ...] = ()
    weapon_kind_v: str | None = None

    if ctype == "item":
        native_id_v = _require_int("id", native_id, 2991, 65534)
        icon_type_v = _require_int("icon-type", icon_type, 0, 255)
        rarity_v = _require_int("rarity", rarity, 0, 20)
        sell_v = _require_int("sell-price", sell_price, 0, 999999)
        carry_v = _require_int("max-carry", max_carry, 1, 99)
        body = _item_lua(
            key,
            name=name_info,
            description=description_info,
            native_id=native_id_v,
            icon_type=icon_type_v,
            rarity=rarity_v,
            sell_price=sell_v,
            max_carry=carry_v,
        )
    elif ctype == "armor":
        native_id_v = _require_int("id", native_id, 1287, 65535)
        part_v = _require_int("part", part, 0, 4)
        model_v = _require_int("model-id", model_id, 0, 65535)
        price_v = _require_int("price", price, 0, 999999)
        defense_levels = _armor_defense_levels(defense=defense, defenses=defenses)
        if native_limits:
            if len(defense_levels) > 21:
                raise ContentError("armor supports at most 21 levels")
            for value in defense_levels:
                _require_int("defense", value, 0, 255)
            if any(a > b for a, b in zip(defense_levels, defense_levels[1:])):
                raise ContentError("armor defense must be non-decreasing")
        effect_bindings = _normalize_bindings("effects", effects, owner="armor")
        trait_bindings = _normalize_bindings("traits", traits, owner="armor")
        armor_series = (model_v, price_v, tuple(defense_levels), shop)
        body = _armor_lua(
            key,
            name=name_info,
            description=description_info,
            native_id=native_id_v,
            part=part_v,
            model_id=model_v,
            price=price_v,
            defenses=defense_levels,
            shop=shop,
            effects=effect_bindings,
            traits=trait_bindings,
        )
        level_summary = (
            f"- Armor levels: {len(defense_levels)} declared; defense values: "
            + ", ".join(str(value) for value in defense_levels)
            + "."
        )
        level_note = (
            "- Armor `levels` are emitted as `{ defense = N }` rows, matching upstream `mhgu.equipment` native armor rows.\n"
            "  Upstream GU native limits (enforced at registration, not by `rmod_check`): 1..21 levels, non-decreasing\n"
            "  `defense`, and `defense <= 255` (u8); the builder validates `defense` 0..9999 per mhgu metadata."
        )
    elif ctype == "weapon":
        if weapon_kind not in WEAPON_KINDS:
            raise ContentError("--kind must be one of: " + ", ".join(WEAPON_KINDS))
        native_id_v = _require_int("id", native_id, 256, 65535)
        model_v = _require_int("model-id", model_id, 0, 65535)
        price_v = _require_int("price", price, 0, 999999)
        rarity_v = _require_int("rarity", rarity, 0, 20)
        weapon_levels = _weapon_levels(
            attack=attack,
            kire_type=kire_type,
            attacks=attacks,
            kire_types=kire_types,
            kire_levels=kire_levels,
            slots=slots,
            affinities=affinities,
            defense=defense,
            defenses=defenses,
        )
        if native_limits:
            _require_int("rarity", rarity_v, 1, 11)
            if len(weapon_levels) > 255:
                raise ContentError("weapon supports at most 255 levels")
            for row in weapon_levels:
                _require_int("kire-type", row["kire_type"], 0, 163)
                if "kire_level" in row:
                    _require_int("kire-level", row["kire_level"], 0, 12)
        weapon_level_count = len(weapon_levels)
        weapon_kind_v = weapon_kind
        effect_bindings = _normalize_bindings("effects", effects, owner="weapon", base_depth=7)
        trait_bindings = _normalize_bindings("traits", traits, owner="weapon", base_depth=7)
        raw_binding_row = bool(effect_bindings or trait_bindings)
        if raw_binding_row:
            group = _weapon_raw_group(
                data_id=native_id_v,
                name=name_info,
                description=description_info,
                price=price_v,
                model_id=model_v,
                rarity=rarity_v,
                weapon_kind=weapon_kind,
                levels=weapon_levels,
                effects=effect_bindings,
                traits=trait_bindings,
            )
            native_rows = (("weapons", (group,)),)
            body = _native_rows_lua(native_rows)
        else:
            body = _weapon_lua(
                key,
                name=name_info,
                description=description_info,
                data_id=native_id_v,
                weapon_kind=weapon_kind,
                model_id=model_v,
                price=price_v,
                rarity=rarity_v,
                levels=weapon_levels,
            )
        level_fields = ["attack", "kire_type"] + [
            field
            for field in ("kire_level", "slots", "affinity", "defense")
            if any(field in row for row in weapon_levels)
        ]
        level_summary = (
            f"- Weapon levels: {len(weapon_levels)} declared; fields per level: "
            + ", ".join(f"`{field}`" for field in level_fields)
            + " (optional stats appear only when provided)."
        )
        if raw_binding_row:
            level_note = (
                "- This native weapon carries `effects`/`traits` bindings, so it is emitted as a raw `weapons` batch\n"
                "  row through `mhgu.native_rows({ weapons = { { weapon = <class>, equipments = { ... } } } })` instead of\n"
                "  `mhgu.weapon(..., { native = true })` (upstream `WEAPON_FIELDS`/`native_batch` do not expose those\n"
                "  fields). The builder applies the same mapping as `mhgu.lua` `native_batch`: `kire_type` ->\n"
                "  `sharpness_type`, `kire_level` -> `sharpness_level`, optional `slots`/`affinity`/`defense`; `name`/\n"
                "  `details` are resolved like `mhgu.lua` `text()` (default `zh`, then `en`, `ja`, `ko`, ...). Upstream GU\n"
                "  native limits (enforced at registration, not by `rmod_check`): rarity 1..11, `kire_level <= 12`,\n"
                "  `kire_type < 164` without an exact sharpness table, `defense <= 255`, and 1..255 levels; builder\n"
                "  validation uses the mhgu metadata ranges (e.g. `kire_level` 0..20)."
            )
        else:
            level_note = (
                "- Weapon `levels` follow upstream `mhgu.weapon`: `attack` and `kire_type` per level, plus optional\n"
                "  `kire_level`, `slots`, `affinity` and `defense`. At registration `mhgu.lua` maps `kire_type`/`kire_level`\n"
                "  to the native `sharpness_type`/`sharpness_level` keys. Upstream GU native limits (enforced at registration,\n"
                "  not by `rmod_check`): rarity 1..11, `kire_level <= 12`, `kire_type < 164` without an exact sharpness table,\n"
                "  `defense <= 255`, and 1..255 levels; builder validation uses the mhgu metadata ranges (e.g. `kire_level` 0..20)."
            )
    else:
        # Style declaration: static (non-custom) metadata or custom=true native row.
        base_arg = base
        if base is _STYLE_BASE_DEFAULT:
            base_arg = None if custom else DEFAULT_STYLE_BASE
        if custom:
            _check_text_nul("name", name_info[0], name_info[1])
            _check_text_nul("description", description_info[0], description_info[1])
        style_info = _prepare_style(
            base=base_arg,
            kinds=kinds,
            weapon_kinds=weapon_kinds,
            art_slots=art_slots,
            arts=arts,
            style_id=style_id,
            custom=custom,
            controller=controller,
            controller_input=controller_input,
            moves=moves,
            hunter_arts=hunter_arts,
            motion_banks=motion_banks,
            sync=sync,
        )
        native_id_v = None
        body = _style_lua(
            key,
            name=name_info,
            description=description_info,
            style=style_info,
        )
    return Declaration(ctype, native_id_v, key, body, name_info, description_info,
                       level_summary, level_note, part_v, armor_series, style=style_info,
                       level_count=weapon_level_count,
                       effects=effect_bindings,
                       traits=trait_bindings,
                       native_rows=native_rows,
                       weapon_kind=weapon_kind_v)


def write_mod(
    repo: RelinkRepo,
    dest_root: Path,
    mod_id: str,
    entries: list[Declaration],
    *,
    command: str,
    mod_name: str | None = None,
    author: str = "",
    mod_description: str = "",
) -> Path:
    """Write a new mod from validated declarations. The caller runs the SDK check."""
    validate_mod_id(mod_id)
    mod_display = validate_mod_metadata("mod_name", mod_name) or mod_id
    author_text = validate_mod_metadata("author", author)
    description_text = validate_mod_metadata("mod_description", mod_description)
    town_entries = [entry for entry in entries if entry.ctype == TOWN_TYPE]
    towns: list[TownSpec] = []
    for entry in town_entries:
        if entry.town is None:  # pragma: no cover - internal shape
            raise ContentError(f"internal: town declaration {entry.key!r} is missing its town manifest")
        towns.append(entry.town)
    has_town = bool(town_entries)
    has_mhgu = len(town_entries) != len(entries)
    # Validate/merge everything before touching the destination.
    town_block = _town_register_lua(towns, mod_id) if has_town else ""
    merged_rows = validate_native_bundle(entries)
    lib_src = repo.sdk_dir / "lib"
    if has_mhgu:
        missing = [name for name in _REQUIRED_LIBS if not (lib_src / name).is_file()]
        if missing:
            raise ContentError("Relink SDK is missing lib/: " + ", ".join(missing) + f" (under {lib_src})")

    out = dest_root / mod_id
    if os.path.lexists(out):
        raise ContentError("destination already exists: " + str(out))
    out.mkdir(parents=True)
    if has_mhgu:
        (out / "lib").mkdir()
        for lib in _REQUIRED_LIBS:
            shutil.copyfile(lib_src / lib, out / "lib" / lib)

    ini = ["[mod]", f"id = {mod_id}", f"name = {mod_display}", "version = 1.0.0"]
    if author_text:
        ini.append("author = " + author_text)
    if description_text:
        ini.append("description = " + description_text)
    ini += ["kind = lua", "api = 1", "game = 1.4.0", "lua = main.lua"]
    (out / "mod.ini").write_bytes(("\n".join(ini) + "\n").encode("utf-8"))

    header = f"-- Generated by `rmtool content {command}` (M3 content builder).\n"
    if has_mhgu:
        header += (
            "-- Declarative content via the upstream mhgu helper library; IDs must not collide with vanilla or other mods.\n"
        )
        if any(entry.ctype == STYLE_TYPE and not (entry.style and entry.style.custom) for entry in entries):
            header += (
                "-- Styles have no native integer ID: `style_id` (10..65535) is the global style identity, auto-allocated when omitted.\n"
            )
        if any(entry.ctype == STYLE_TYPE and entry.style and entry.style.custom for entry in entries):
            header += (
                "-- custom=true styles use explicit style_id (10..65535) and submit a native styles/controllers batch; "
                "IDs must not collide with vanilla styles, other mods or saves.\n"
            )
        if any(entry.ctype in METADATA_TYPES for entry in entries):
            if any(entry.mode == "native" for entry in entries):
                header += (
                    "-- native quest/map/recipe rows are submitted through mhgu.finalize(); metadata-only entries only claim "
                    "content_id and export rm.content_meta.\n"
                )
            else:
                header += (
                    "-- Metadata-only declarations: content_id (0x100..0xffff) is claimed and exported via rm.content_meta; "
                    "no native rows are registered.\n"
                )
        if any(entry.ctype == AMULET_TYPE for entry in entries):
            header += (
                "-- amulets: one native `amulets` bundle (tiers + skill_pools + slot_pools) submitted through "
                "mhgu.native_rows(...); tier IDs 11..255, skill pools 0..7, slot pools 0..3 with 4 probs summing <= 100.\n"
            )
        if any(entry.ctype in PRESET_TYPES for entry in entries):
            header += (
                "-- effect/trait presets: registered through mhgu.native_rows(...); presets only store template/preset "
                "references (builtin mhgu:* templates or providers from other mods).\n"
            )
        if any(entry.ctype == "weapon" and entry.native_rows for entry in entries):
            header += (
                "-- native weapons with effects/traits bindings are emitted as raw `weapons` rows through "
                "mhgu.native_rows(...) instead of mhgu.weapon(...); the builder replicates the weapon_piece "
                "claim/content_meta inline (upstream WEAPON_FIELDS/native_batch do not expose effects/traits).\n"
            )
        if has_town:
            header += (
                "-- Custom towns: separate `towns` batch submitted directly through `rm.register_content` before "
                "`mhgu.finalize()` (see README.md for the required private archives).\n"
            )
    else:
        header += (
            "-- Custom towns: GU manifests merged into one `towns` batch; see README.md for the required private archives.\n"
        )
    blocks = [entry.lua for entry in entries if entry.ctype != TOWN_TYPE and not entry.native_rows]
    if merged_rows:
        blocks.append(_native_rows_lua(merged_rows))
    blocks.extend(
        _weapon_binding_claim_lua(entry)
        for entry in entries
        if entry.ctype == "weapon" and entry.native_rows
    )
    if has_mhgu:
        if has_town:
            blocks.append(town_block)
        main_lua = (
            header
            + "local mhgu = assert(load(rm.asset_read('lib/mhgu.lua')))()\n\n"
            + "\n\n".join(blocks)
            + "\n\nmhgu.finalize()\n"
        )
    else:
        main_lua = header + town_block + "\n"
    (out / "main.lua").write_bytes(main_lua.encode("utf-8"))
    if command == "new":
        entry = entries[0]
        readme = _build_readme(
            mod_display=mod_display,
            mod_id=mod_id,
            ctype=entry.ctype,
            key=entry.key,
            native_id=entry.native_id,
            name=entry.name,
            description=entry.description,
            level_summary=entry.level_summary,
            level_note=entry.level_note,
            style=entry.style,
            mode=entry.mode,
            recipe=entry.recipe,
            native=entry.native,
            content_id=entry.content_id,
            meta=entry.meta,
            native_rows=entry.native_rows,
            effects=entry.effects,
            traits=entry.traits,
            town=entry.town,
        )
    else:
        def inventory_line(entry: Declaration) -> str:
            label = f"- {entry.ctype} `{entry.key}`"
            if entry.ctype == TOWN_TYPE and entry.town is not None:
                town = entry.town
                return (
                    f"- town `{mod_id}/{town.key}` (custom GU town; carrier `{town.carrier}`, "
                    f"npc `{'true' if town.npc else 'false'}`; direct `rm.register_content` `towns` batch; "
                    "no content key/catalog content_id/content_meta)"
                )
            if entry.ctype == STYLE_TYPE and entry.style is not None and entry.style.custom:
                return label + f" (custom style native row; style_id `{entry.style.style_id}`)"
            if entry.ctype == AMULET_TYPE:
                bundle = dict(entry.native_rows).get("amulets", {})
                tiers = len(bundle.get("tiers", ())) if isinstance(bundle, Mapping) else 0
                skills = len(bundle.get("skill_pools", ())) if isinstance(bundle, Mapping) else 0
                slots = len(bundle.get("slot_pools", ())) if isinstance(bundle, Mapping) else 0
                return label + (
                    f" (native `amulets` bundle: {tiers} tier(s), {skills} skill pool row(s), {slots} slot pool row(s); "
                    "merged into one `mhgu.native_rows` call)"
                )
            if entry.ctype in PRESET_TYPES:
                section = PRESET_SECTIONS[entry.ctype]
                binding = dict(entry.native_rows).get(section, {}).get(entry.key, {})
                ref_key = "template" if isinstance(binding, Mapping) and "template" in binding else "preset"
                ref = binding.get(ref_key, "?") if isinstance(binding, Mapping) else "?"
                return label + (
                    f" (native `{section}` preset; {ref_key} `{ref}`; merged into one `mhgu.native_rows` call)"
                )
            if entry.ctype == "weapon" and (entry.effects or entry.traits):
                extra = []
                if entry.effects:
                    extra.append(f"{len(entry.effects)} effect binding(s)")
                if entry.traits:
                    extra.append(f"{len(entry.traits)} trait binding(s)")
                return label + (
                    f" (native raw weapon row; {', '.join(extra)}; emitted via `mhgu.native_rows` with inline "
                    "weapon_piece claim/content_meta)"
                )
            if entry.mode == "metadata":
                return label + " (metadata-only; no native row)"
            if entry.mode == "native":
                if entry.recipe is not None:
                    return label + f" (native recipe `{entry.recipe.kind}`)"
                if entry.native_id is not None:
                    return label + f" (native row ID `{entry.native_id}`)"
                return label + " (native row)"
            if entry.native_id is not None:
                if entry.ctype == "armor" and (entry.effects or entry.traits):
                    extra = []
                    if entry.effects:
                        extra.append(f"{len(entry.effects)} effect binding(s)")
                    if entry.traits:
                        extra.append(f"{len(entry.traits)} trait binding(s)")
                    return label + f" (native ID `{entry.native_id}`; " + ", ".join(extra) + ")"
                return label + f" (native ID `{entry.native_id}`)"
            return label + " (no native ID)"

        inventory = "\n".join(inventory_line(entry) for entry in entries)
        if not has_town:
            readme = f"""# {mod_display}

Generated by `rmtool content {command}`. Directory: `{mod_id}`.

- `mod.ini`: kind=lua, entry `main.lua`.
- `main.lua`: declarative content via `lib/mhgu.lua`, finalized with `mhgu.finalize()`.
- `lib/`: upstream `mhgu.lua` / `content.lua` / `registry.lua` copies from the Relink SDK.

## Registrations

{inventory}

## Notes

- Game IDs must not collide with vanilla rows, other mods or existing saves. Check
  `docs/RUNTIME-MODS-API.md` §5.3.8 and back up saves before testing.
- Install by copying this folder into `runtime_mods/<id>/` (next to the game executable), restart Relink, then check
  `log.txt` for `[rm] ... registered` / load messages.
- Re-run validation: `python -m rmtool check . --relink <path-to-MHGUXX-Relink>`.
"""
        else:
            if has_mhgu:
                intro = (
                    "- `main.lua`: declarative content via `lib/mhgu.lua`, finalized with `mhgu.finalize()`; custom "
                    "towns are submitted earlier as a separate direct `rm.register_content` batch.\n"
                    "- `lib/`: upstream `mhgu.lua` / `content.lua` / `registry.lua` copies from the Relink SDK."
                )
            else:
                intro = (
                    "- `main.lua`: custom town registration via `rm.register_content(...)`; all towns are merged "
                    "into one `towns` batch (direct call; no `mhgu` helper needed).\n"
                    "- `lib/`: not bundled: a town-only mod calls `rm.register_content` directly and does not load "
                    "`lib/mhgu.lua`."
                )
            extra_tail = (
                "\n- Other entries in this batch keep their own game IDs and requirements: game IDs must not collide "
                "with vanilla rows, other mods or existing saves; check `docs/RUNTIME-MODS-API.md` §5.3.8 and back up "
                "saves before testing."
                if has_mhgu
                else ""
            )
            readme = f"""# {mod_display}

Generated by `rmtool content {command}`. Directory: `{mod_id}`.

- `mod.ini`: kind=lua, entry `main.lua`.
{intro}

## Registrations

{inventory}

## Custom town archives

{town_assets_markdown(mod_id, towns)}

## Notes

{chr(10).join(town_notes_markdown(mod_id, towns, mixed=has_mhgu))}{extra_tail}
"""
    (out / "README.md").write_bytes(readme.encode("utf-8"))
    return out


def create_content_mod(
    repo: RelinkRepo,
    mod_id: str,
    *,
    ctype: str,
    native_id: int | None = None,
    name: str | None = None,
    description: str | None = "",
    name_locales: dict[str, str] | None = None,
    description_locales: dict[str, str] | None = None,
    content_key: str | None = None,
    dest: str | None = None,
    mod_name: str | None = None,
    author: str = "",
    mod_description: str = "",
    icon_type: int = 20,
    rarity: int = 1,
    sell_price: int = 1,
    max_carry: int = 10,
    part: int = 0,
    model_id: int = 1,
    price: int = 180,
    defense: int | Sequence[int] | None = None,
    defenses: int | Sequence[int] | None = None,
    shop: bool = True,
    weapon_kind: str = "gs",
    attack: int = 82,
    kire_type: int = 1,
    attacks: int | Sequence[int] | None = None,
    kire_types: int | Sequence[int] | None = None,
    kire_levels: int | Sequence[int] | None = None,
    slots: int | Sequence[int] | None = None,
    affinities: int | Sequence[int] | None = None,
    base: object = _STYLE_BASE_DEFAULT,
    kinds: str | Sequence[str | int] | None = DEFAULT_STYLE_KINDS,
    weapon_kinds: str | Sequence[str | int] | None = None,
    art_slots: int | str | None = None,
    arts: int | Sequence[int] | str | None = None,
    style_id: int | str | None = None,
    custom: bool = False,
    controller: object = None,
    controller_input: object = None,
    moves: object = None,
    hunter_arts: object = None,
    motion_banks: object = None,
    sync: object = None,
    metadata: Mapping[str, object] | None = None,
    native: Mapping[str, object] | None = None,
    effects: object = None,
    traits: object = None,
    template: object = None,
    preset: object = None,
    params: object = None,
    town_key: object = None,
    carrier: object = None,
    npc: object = None,
    assets_dir: str | os.PathLike[str] | None = None,
) -> int:
    """Create a content mod and run upstream rmod_check; returns exit code.

    Existing callers passing ``name``, ``description`` plus one scalar value for
    ``attack`` / ``kire_type`` / ``defense`` keep the original single-level Lua
    output.  The new parameters are keyword-only and optional.

    Args:
        repo: Located MHGUXX-Relink checkout whose SDK ``lib/`` exists.
        mod_id: Mod id / output directory name (``[A-Za-z0-9._-]{1,48}``).
        ctype: ``item``, ``armor``, ``weapon``, ``style``, ``quest``, ``map``,
            ``monster``, ``recipe``, ``amulet``, ``effect_preset`` or
            ``trait_preset``, or ``town`` (custom offline GU town).
        native_id: Native game row id (item 2991..65534, armor 1287..65535,
            weapon ``data_id`` 256..65535).  Optional and ignored for
            ``style`` (styles have no native integer row ID; content key
            defaults to ``<mod-id-lower>:style``).
        name: Plain display name (whitespace collapsed).  Required unless
            ``name_locales`` supplies at least one language; when both are given
            the plain name is added as ``en`` if ``en`` is absent.
        description: Plain description.  With ``description_locales`` present
            it is added as ``en`` if ``en`` is absent; without locale entries
            the legacy plain-string behavior is preserved.
        name_locales: Locale mapping (keys exactly ``en, es, zh, ko, ja, fr,
            de, ru``; non-empty string values).  Emits ``name = { en = "...",
            ... }`` ordered by ``LOCALES``.
        description_locales: Same for ``description``.
        defenses: Armor defense per level (int or sequence); for weapons, the
            optional per-level ``defense`` stat.  ``defense`` remains accepted
            as the scalar/legacy spelling; when both are given ``defenses``
            wins (so a CLI can forward ``--defense`` lists here safely).  For
            weapons a bare legacy ``defense=12`` (the old armor default that
            CLI callers used to forward for every type) is ignored so existing
            weapon calls keep their output; pass ``defenses=12`` to request
            weapon defense 12 explicitly.
        attacks: Weapon ``attack`` per level (int, sequence, or comma-separated
            string).  Defaults to one level from ``attack``; the level count is
            ``len(attacks)`` (a scalar means one level).
        kire_types: Weapon ``kire_type`` per level (0..255); scalar broadcasts;
            defaults to legacy ``kire_type`` broadcast across all levels.
        kire_levels: Optional per-level ``kire_level`` (0..20); scalar
            broadcasts; omitted from emitted levels when not provided.
        slots: Optional per-level ``slots`` (0..3); scalar broadcasts.
        affinities: Optional per-level ``affinity`` (-100..100); scalar
            broadcasts.
        base: Style base: native GU hunting style name (``guild``=0,
            ``striker``=1, ``alchemy``=2, ``aerial``=3, ``adept``=4, ``valor``=5;
            case-insensitive) or index 0..5.  Emitted as the canonical lowercase
            name (``base = "valor"``).  Defaults to ``guild``; ``None`` or an
            empty string omits ``base`` (metadata-only style; ``mhgu.style``
            then leaves ``apply`` false and does not patch the native style
            byte).  Style only.
        kinds: Style allowed hunter kinds: comma-separated string, single
            alias/int, or sequence of aliases/ints.  All 14 builder aliases
            (``gs``, ``ls``, ``sns``, ``db``, ``hammer``, ``hh``, ``lance``,
            ``gl``, ``sa``, ``cb``, ``ig``, ``lbg``, ``hbg``, ``bow``) and
            numeric kinds 7..21 are accepted and emitted as numeric
            ``kinds = { ... }`` (duplicates dropped; 12 = unused class 5 is
            accepted like upstream ``check_kind_value``).  Defaults to ``gs``
            (kind 7).  ``None``, an empty string or an empty sequence omits
            ``kinds`` (the style then accepts every hunter kind).  Style only.
        weapon_kinds: Alias for ``kinds`` for callers whose flag is named
            ``--weapon-kinds``/``--kinds``; when given it overrides the default
            ``gs``, and two explicit conflicting values raise ``ContentError``.
            Style only.
        art_slots: Optional Hunter Art slot count 0..3; emitted as
            ``art_slots = N``.  ``None`` or an empty string omits it.  With a
            bound active weapon, ``mhgu.lua`` overrides GU ``art_capacity`` and
            ``art_slots = 0`` disables ``art_ready``.  Style only.
        arts: Optional Hunter Art IDs 0..65535 (single int, sequence, or
            comma-separated string); emitted as numeric ``arts = { ... }``.
            A non-empty list makes ``mhgu.lua`` filter GU ``art_compatible`` to
            those IDs while the style is active; empty/omitted keeps native
            behavior.  Style only (``custom=true`` styles use stricter 1..190
            IDs and are not emitted by this builder).
        style_id: Optional global custom style ID 10..65535 (GU native styles
            are 0..5); emitted as ``style_id = N`` and claimed through
            ``rm.content_claim`` when the host provides it.  ``None`` or an
            empty string omits it and ``mhgu.finalize()`` auto-allocates one
            from 10..65535.  Style only; required (not auto-allocated) for
            ``custom=True``.
        custom: Style only: emit a ``custom=true`` native style row.  Requires
            explicit ``style_id``, ``art_slots`` and ``controller``; ``base``
            must be omitted (``None``); ``kinds`` must contain exactly one
            hunter kind; ``arts`` is then the unique 1..190 vanilla
            compatibility filter.  ``moves``/``hunter_arts`` are arrays of
            move/art objects (same schema as ``docs/RUNTIME-MODS-API.md``
            §5.3.8 / ``custom::validate``), ``motion_banks`` is a path list
            under ``player\\mot\\`` and ``sync`` is 1..3 (requires moves).
        controller: Custom style controller ``stock``, ``swap_x_a`` or
            ``registered`` (required for ``custom=True``).
        controller_input: Local input mode ``stock`` or ``swap_x_a``; required
            with ``controller="registered"`` and invalid otherwise.
        moves: Custom style moves array (validated against the GU backend
            move graph rules; see AUTHORING).
        hunter_arts: Custom style private Hunter Arts array (IDs 191..65535;
            each owns a free non-air move entry; requires ``art_slots >= 1``).
        motion_banks: Custom style private LMT paths under ``player\\mot\\``
            (max 8, unique, each bank 8+i must be used by a move).
        sync: Optional custom-style multiplayer action replay version 1..3
            (requires at least one move).
        metadata: ``quest``/``map``/``monster``/``recipe`` catalog metadata:
            ``content_id`` (0x100..0xffff), ``base_id``/``rarity``/``price``/
            ``slots``/``level``/``defense``/``attack``/``duration``/``count``/
            ``grade``/``rank``/``stack``, ``category``/``slot``/``size``/
            ``kind``, and recipe ``target``/``item``/``materials`` (recipe
            requires ``kind`` unless ``native`` supplies it).
        native: Native row body: map ``{id,areas,names?}``, quest
            ``{quest_id,category,star,group,prowler?,unlock?,required_species?,
            required_map?,player_start_area?}``, recipe ``{kind,target,
            materials?,level?,to?}`` (recipe native requires a native weapon in
            the same mod; use ``content batch``).  Native monster rows are
            rejected.  For ``amulet`` this is the atomic ``amulets`` bundle
            ``{tiers?, skill_pools?, slot_pools?}`` (tier ``id`` 11..255;
            skill pool 0..7 with all four fields; slot pool 0..3 with exactly
            four ``probs`` summing <= 100; at least one non-empty section).
        effects: ``armor`` or ``weapon`` only (``item`` is rejected: the GU
            item manifest has no ``effects``/``traits`` fields and items are
            not equipment targets): effect bindings array emitted inside the
            native armor row or the raw native weapon row.  Items are preset
            name strings (backend ``BindingRef::Preset``; bare strings cannot
            name builtin ``mhgu:*`` templates — use preset entries or detailed
            objects) or ``{template|preset, params?}`` objects.
        traits: ``armor`` or ``weapon`` only: trait bindings array emitted
            inside the native armor row or raw native weapon row.  Bare
            strings use the backend Auto shorthand (trait preset if
            registered, otherwise template name, including builtin ``mhgu:*``
            trait templates); detailed objects as for ``effects``.
        template: ``effect_preset``/``trait_preset``: provider template name
            (mutually exclusive with ``preset``); ``mhgu:*`` names must be a
            known builtin template for the matching store.
        preset: ``effect_preset``/``trait_preset``: base preset name in the
            same store (mutually exclusive with ``template``); chains are
            resolved at runtime up to 8 presets.
        params: ``effect_preset``/``trait_preset``: optional non-empty JSON
            object passed to the template (Lua ``native_json`` limits: no
            null, no empty objects, numbers within ±4294967295, depth < 16).
        town_key: ``town`` only (required): local GU town key, 1..31 bytes from
            ``[a-z0-9_-]``; the host qualifies it as ``<mod-id>/<town_key>``.
        carrier: ``town`` only (required): retail village template 1..4
            (1 = Bherna; 5 = Palico Ranch is not accepted).
        npc: ``town`` only: optional boolean (default false).  When true, the
            author must also provide ``npc.arc`` and the town batch is rejected
            by the host if it is missing.
        assets_dir: ``town`` only: optional directory used to pre-check that
            the required private archives exist (presence only).  Accepted
            layouts: mod root, ``romfs/``, ``nativeNX/``, ``arc/``, ``rtown/``,
            the ``rtown/<mod_id>/`` folder, or the single town folder.  When
            omitted, no check is performed; the README lists every required
            path.  Missing files raise ``ContentError`` before anything is
            written.  The builder never creates or copies ARC files.

    Style declarations are static (non-``custom``) ``mhgu.style`` entries:
    they cover ``name``/``description``, ``base``, ``kinds``, ``art_slots``,
    ``arts`` and ``style_id`` only.  No native style rows/moves/controller,
    gauge HUD, commands, rules or Lua callbacks are emitted.  A style-only mod
    binds no weapon, so ``mhgu.finalize()`` installs no hooks and emits only
    the style registry entry and ``style_id`` content metadata; bind the style
    from a hand-written non-native weapon in the same mod to activate it.
    Style parameters are ignored for item/armor/weapon, and item/armor/weapon
    parameters are ignored for style, so a CLI may forward all flags.

    Returns:
        0 when the mod was generated and ``rmod_check`` passed; otherwise the
        checker's exit code.

    Raises:
        ContentError: Invalid parameters, missing SDK ``lib/`` files, or an
            existing destination directory.
    """
    validate_mod_id(mod_id)
    if ctype != TOWN_TYPE and any(value is not None for value in (town_key, carrier, npc)):
        raise ContentError(
            "--town-key/--key, --carrier and --npc are only valid with --type town "
            f"(got --type {ctype})"
        )
    if assets_dir is not None and ctype != TOWN_TYPE:
        raise ContentError("--assets-dir/assets_dir is only valid with --type town")
    entry = declaration(
        mod_id, ctype=ctype, native_id=native_id, name=name, description=description,
        name_locales=name_locales, description_locales=description_locales, content_key=content_key,
        icon_type=icon_type, rarity=rarity, sell_price=sell_price, max_carry=max_carry, part=part,
        model_id=model_id, price=price, defense=defense, defenses=defenses, shop=shop,
        weapon_kind=weapon_kind, attack=attack, kire_type=kire_type, attacks=attacks,
        kire_types=kire_types, kire_levels=kire_levels, slots=slots, affinities=affinities,
        base=base, kinds=kinds, weapon_kinds=weapon_kinds,
        art_slots=art_slots, arts=arts, style_id=style_id,
        custom=custom, controller=controller, controller_input=controller_input,
        moves=moves, hunter_arts=hunter_arts, motion_banks=motion_banks, sync=sync,
        metadata=metadata, native=native,
        effects=effects, traits=traits, template=template, preset=preset, params=params,
        native_limits=False,
        town_key=town_key, carrier=carrier, npc=npc,
    )
    if entry.recipe is not None and entry.recipe.native:
        raise ContentError(
            "native recipes need a native weapon (and optionally native items) in the same mod; `content new` builds "
            "one declaration — use `content batch` with a weapon entry + native recipe entry, or hand-write "
            "mhgu.recipe(..., { native = true, ... })"
        )
    validate_recipe_refs(entry, {entry.key: entry})
    validate_native_bundle([entry])
    assets_report: dict[str, object] | None = None
    if entry.ctype == TOWN_TYPE and entry.town is not None and assets_dir is not None:
        assets_report = check_town_assets(assets_dir, mod_id, [entry.town])
    try:
        out = write_mod(repo, Path(dest or ".").expanduser(), mod_id, [entry], command="new",
                        mod_name=mod_name, author=author, mod_description=mod_description)
        result = repo.run_tool("check", [str(out)])
    except OSError as exc:
        raise ContentError(str(exc)) from exc
    if result.returncode != 0:
        return int(result.returncode)
    if entry.ctype == TOWN_TYPE and entry.town is not None:
        town = entry.town
        full_key = f"{mod_id}/{town.key}"
        npc_text = "true" if town.npc else "false"
        if assets_report is not None:
            checked = sum(len(row["files"]) for row in assets_report["towns"])  # type: ignore[index]
            print(
                f"created {out} (town content mod; full key={full_key}, carrier={town.carrier}, npc={npc_text}; "
                f"assets ok: {checked} file(s) under {assets_report['layout']} layout)"
            )
        else:
            print(
                f"created {out} (town content mod; full key={full_key}, carrier={town.carrier}, npc={npc_text}; "
                "assets unchecked)"
            )
            extra = " and npc.arc" if town.npc else ""
            print(
                f"warning: private town archives were not checked; place v.arc and a00.arc{extra} under "
                f"{out}/romfs/nativeNX/arc/rtown/{mod_id}/{town.key}/ (or pass --assets-dir DIR)"
            )
    elif entry.ctype == STYLE_TYPE and entry.style is not None:
        style = entry.style
        kinds_text = ", ".join(_style_kind_label(kind) for kind in style.kinds) if style.kinds else "all"
        if style.custom:
            print(
                f"created {out} (custom style content mod; key={entry.key}, controller={style.controller}, "
                f"kinds={kinds_text}, style id={style.style_id}, art_slots={style.art_slots}, "
                f"moves={len(style.moves)}, hunter arts={len(style.hunter_arts)})"
            )
        else:
            base_text = style.base if style.base is not None else "none"
            style_id_text = str(style.style_id) if style.style_id is not None else "auto"
            print(
                f"created {out} (style content mod; key={entry.key}, base={base_text}, "
                f"kinds={kinds_text}, style id={style_id_text})"
            )
    elif entry.ctype in METADATA_TYPES:
        if entry.mode == "native":
            print(
                f"created {out} ({entry.ctype} native-row content mod; key={entry.key}, "
                f"native id={entry.native_id if entry.native_id is not None else 'n/a'})"
            )
        else:
            print(f"created {out} ({entry.ctype} metadata-only content mod; key={entry.key})")
    elif entry.ctype == AMULET_TYPE:
        bundle = dict(entry.native_rows).get("amulets", {})
        tiers = len(bundle.get("tiers", ())) if isinstance(bundle, Mapping) else 0
        skills = len(bundle.get("skill_pools", ())) if isinstance(bundle, Mapping) else 0
        slots = len(bundle.get("slot_pools", ())) if isinstance(bundle, Mapping) else 0
        print(
            f"created {out} (amulet native bundle content mod; key={entry.key}, tiers={tiers}, "
            f"skill pools={skills}, slot pools={slots})"
        )
    elif entry.ctype in PRESET_TYPES:
        section = PRESET_SECTIONS[entry.ctype]
        binding = dict(entry.native_rows).get(section, {}).get(entry.key, {})
        ref_key = "template" if isinstance(binding, Mapping) and "template" in binding else "preset"
        ref = binding.get(ref_key, "?") if isinstance(binding, Mapping) else "?"
        print(
            f"created {out} ({entry.ctype} preset content mod; name={entry.key}, {ref_key}={ref})"
        )
    elif entry.ctype == "weapon" and entry.native_rows:
        extra = []
        if entry.effects:
            extra.append(f"{len(entry.effects)} effect binding(s)")
        if entry.traits:
            extra.append(f"{len(entry.traits)} trait binding(s)")
        print(
            f"created {out} (weapon content mod with bindings; key={entry.key}, native id={entry.native_id}, "
            f"{', '.join(extra)}, raw native row via mhgu.native_rows)"
        )
    else:
        print(f"created {out} ({entry.ctype} content mod; key={entry.key}, native id={entry.native_id})")
    return 0
