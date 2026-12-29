"""Extra tests for the M3 content builder expansion (``rmtool.content``).

Covers localized names/descriptions, multi-level weapons with optional stats,
multi-level armor, validation and backward-compatible single-value output.
Uses a fake Relink checkout (copied SDK ``lib/`` placeholders + stub
``rmod_check.py``); no game data, network or real upstream checkout is needed.

Temporary directories are created under ``$RMTOOL_TEST_TMP`` / ``$TMPDIR``
(the Makefile points it at ``.work/tmp``), never the system temp dir.
"""

from __future__ import annotations

import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

TMP_ROOT = Path(os.environ.get("RMTOOL_TEST_TMP") or os.environ.get("TMPDIR") or (REPO / ".work" / "tmp"))
TMP_ROOT.mkdir(parents=True, exist_ok=True)

from rmtool.content import (  # noqa: E402
    DEFAULT_ARMOR_DEFENSE,
    LOCALES,
    ContentError,
    create_content_mod,
    lua_string,
)
from rmtool.relink import RelinkRepo  # noqa: E402


class ContentExtraTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="rmtool-content-extra-", dir=str(TMP_ROOT))
        self.tmp = Path(self._tmp.name)
        self.relink_root = self.tmp / "MHGUXX-Relink"
        sdk = self.relink_root / "sdk" / "runtime-mod"
        self.lib_dir = sdk / "lib"
        self.lib_dir.mkdir(parents=True)
        self.lib_texts = {
            "mhgu.lua": "-- fake mhgu.lua\n",
            "content.lua": "-- fake content.lua\n",
            "registry.lua": "-- fake registry.lua\n",
        }
        for name, text in self.lib_texts.items():
            (self.lib_dir / name).write_text(text, encoding="utf-8")
        (sdk / "rmod_check.py").write_text(
            "import os, sys\n"
            "args = sys.argv[1:]\n"
            "log = os.environ.get('STUB_CHECK_LOG')\n"
            "if log:\n"
            "    with open(log, 'a', encoding='utf-8') as fh:\n"
            "        fh.write(' '.join(args) + '\\n')\n"
            "if os.environ.get('STUB_CHECK_ECHO'):\n"
            "    print('STUB_CHECK', *args)\n"
            "sys.exit(int(os.environ.get('STUB_CHECK_RC', '0')))\n",
            encoding="utf-8",
        )
        self.relink = RelinkRepo(self.relink_root)
        self.dest = self.tmp / "mods"
        self.last_stdout = ""

    def tearDown(self) -> None:
        self._tmp.cleanup()

    # ------------------------------------------------------------------ helpers

    def build(self, mod_id: str, **kwargs) -> int:
        kwargs.setdefault("dest", str(self.dest))
        with contextlib.redirect_stdout(io.StringIO()) as captured:
            rc = create_content_mod(self.relink, mod_id, **kwargs)
        self.last_stdout = captured.getvalue()
        return rc

    def main_lua(self, mod_id: str) -> str:
        return (self.dest / mod_id / "main.lua").read_text(encoding="utf-8")

    def readme(self, mod_id: str) -> str:
        return (self.dest / mod_id / "README.md").read_text(encoding="utf-8")

    def mod_ini(self, mod_id: str) -> str:
        return (self.dest / mod_id / "mod.ini").read_text(encoding="utf-8")

    def assert_content_error(self, needle: str, mod_id: str = "bad-mod", *, add_name: bool = True, **kwargs) -> str:
        kwargs.setdefault("ctype", "weapon")
        kwargs.setdefault("native_id", 31001)
        if add_name:
            kwargs.setdefault("name", "Test")
        with self.assertRaises(ContentError) as ctx:
            create_content_mod(self.relink, mod_id, dest=str(self.dest), **kwargs)
        message = str(ctx.exception)
        self.assertIn(needle, message)
        self.assertFalse((self.dest / mod_id).exists(), "destination must not be created on validation error")
        return message

    # ------------------------------------------------------------------ localization

    def test_localized_name_and_description_tables(self) -> None:
        rc = self.build(
            "loc-item",
            ctype="item",
            native_id=5301,
            name="Workshop Seal",
            name_locales={"zh": "工房印章"},
            description="A sample seal",
            description_locales={"ja": "サンプル", "zh": "样本印章"},
        )
        self.assertEqual(rc, 0)
        main = self.main_lua("loc-item")
        # Plain name/description are merged as `en`; table keys are emitted in LOCALES order.
        self.assertIn('    name = { en = "Workshop Seal", zh = "工房印章" },', main)
        self.assertIn('    description = { en = "A sample seal", zh = "样本印章", ja = "サンプル" },', main)
        self.assertIn("mhgu.item(\"loc-item:item\", {", main)
        self.assertIn("native = { id = 5301, rarity = 1, icon_type = 20, sell_price = 1, max_carry = 10 },", main)

        readme = self.readme("loc-item")
        self.assertIn("Name: locale table with languages: en, zh", readme)
        self.assertIn("Description: locale table with languages: en, zh, ja", readme)
        self.assertIn("Localized `name`/`description` tables", readme)

    def test_all_allowed_locales_and_canonical_order(self) -> None:
        locales = {lang: f"Name-{lang}" for lang in reversed(LOCALES)}
        rc = self.build("all-locales", ctype="item", native_id=5302, name_locales=locales)
        self.assertEqual(rc, 0)
        main = self.main_lua("all-locales")
        expected = "    name = { " + ", ".join(f'{lang} = "Name-{lang}"' for lang in LOCALES) + " },"
        self.assertIn(expected, main)
        self.assertEqual(LOCALES, ("en", "es", "zh", "ko", "ja", "fr", "de", "ru"))
        # No plain `name` was given: no `en` fallback added beyond the explicit en entry.
        self.assertNotIn("description =", main)

    def test_localized_name_only_and_description_only(self) -> None:
        rc = self.build(
            "zh-only",
            ctype="armor",
            native_id=1401,
            name_locales={"zh": "只有中文"},
            description_locales={"zh": "只有中文说明"},
        )
        self.assertEqual(rc, 0)
        main = self.main_lua("zh-only")
        self.assertIn('    name = { zh = "只有中文" },', main)
        self.assertIn('    description = { zh = "只有中文说明" },', main)
        self.assertNotIn("en =", main.split("mhgu.finalize()")[0])

    def test_localization_merge_rules(self) -> None:
        # Plain name + explicit en in locales: the explicit locale value wins.
        rc = self.build(
            "merge-item",
            ctype="item",
            native_id=5303,
            name="Plain Name",
            name_locales={"en": "Explicit Name", "zh": "中文名"},
            description="  Raw description  ",
            description_locales={"es": "Descripción"},
        )
        self.assertEqual(rc, 0)
        main = self.main_lua("merge-item")
        self.assertIn('    name = { en = "Explicit Name", zh = "中文名" },', main)
        self.assertNotIn("Plain Name", main)
        # Plain description becomes the `en` fallback verbatim (legacy plain strings are not rewritten).
        self.assertIn('    description = { en = "  Raw description  ", es = "Descripción" },', main)

        # Plain name/description with an empty locale dict behave like legacy plain strings.
        rc = self.build(
            "empty-locales",
            ctype="item",
            native_id=5304,
            name="  Work   Shop  ",
            name_locales={},
            description="A sample",
            description_locales={},
        )
        self.assertEqual(rc, 0)
        main = self.main_lua("empty-locales")
        self.assertIn('    name = "Work Shop",', main)
        self.assertIn('    description = "A sample",', main)
        self.assertNotIn("name = {", main)

        # Plain name with whitespace collapses before becoming the `en` fallback.
        rc = self.build("space-item", ctype="item", native_id=5305, name="  Work   Shop  ", name_locales={"zh": "工房"})
        self.assertEqual(rc, 0)
        self.assertIn('    name = { en = "Work Shop", zh = "工房" },', self.main_lua("space-item"))

    def test_localized_text_is_lua_escaped(self) -> None:
        raw_name = 'Say "hi"\nnext\t\\'
        raw_desc = 'desc "quoted"\n'
        expected_name = '"Say \\"hi\\"\\nnext\\t\\\\"'
        self.assertEqual(lua_string(raw_name), expected_name)
        rc = self.build(
            "escape-item",
            ctype="item",
            native_id=5306,
            name_locales={"en": raw_name, "zh": "引号\"与\\反斜杠"},
            description_locales={"en": raw_desc},
        )
        self.assertEqual(rc, 0)
        main = self.main_lua("escape-item")
        self.assertIn(f"en = {expected_name}", main)
        self.assertIn('description = { en = "desc \\"quoted\\"\\n" },', main)

    def test_invalid_localized_inputs(self) -> None:
        for bad_key in ("xx", "zh-CN", "EN", "zhT", "pt"):
            message = self.assert_content_error(
                "unknown language key", mod_id=f"bad-key-{bad_key}", ctype="item", native_id=5301, name_locales={bad_key: "X"}
            )
            self.assertIn("en, es, zh, ko, ja, fr, de, ru", message)

        self.assert_content_error(
            "must be a mapping", mod_id="bad-locale-type", ctype="item", native_id=5301, name="N", name_locales=[("en", "X")]
        )
        self.assert_content_error(
            "must be a non-empty string", mod_id="bad-locale-int", ctype="item", native_id=5301, name="N", name_locales={"en": 1}
        )
        self.assert_content_error(
            "must be non-empty", mod_id="bad-locale-empty", ctype="item", native_id=5301, name="N", name_locales={"en": ""}
        )
        self.assert_content_error(
            "must be non-empty", mod_id="bad-locale-space", ctype="item", native_id=5301, name="N", name_locales={"en": "   "}
        )
        self.assert_content_error(
            "unknown language key", mod_id="bad-desc-key", ctype="item", native_id=5301, name="N", description_locales={"zz": "X"}
        )
        self.assert_content_error(
            "must be non-empty", mod_id="bad-desc-empty", ctype="item", native_id=5301, name="N", description_locales={"en": " "}
        )
        self.assert_content_error(
            "must be a mapping", mod_id="bad-desc-type", ctype="item", native_id=5301, name="N", description_locales="en=X"
        )

    def test_name_required_unless_locales_supplied(self) -> None:
        for mod_id, kwargs in (
            ("no-name", {}),
            ("blank-name", {"name": "   "}),
            ("empty-locales", {"name": "", "name_locales": {}}),
            ("none-name-empty-locales", {"name": None, "name_locales": {}}),
        ):
            message = self.assert_content_error(
                "--name is required", mod_id=mod_id, ctype="item", native_id=5301, add_name=False, **kwargs
            )
            self.assertIn("--name-locale", message)

        # Locales alone satisfy the name requirement.
        rc = self.build("locales-only-name", ctype="item", native_id=5301, name_locales={"zh": "只有中文"})
        self.assertEqual(rc, 0)
        self.assertIn('    name = { zh = "只有中文" },', self.main_lua("locales-only-name"))

        # Invalid name type is reported clearly.
        self.assert_content_error("--name must be a string", mod_id="bad-name-type", ctype="item", native_id=5301, name=123)
        self.assert_content_error("--description must be a string", mod_id="bad-desc-type2", ctype="item", native_id=5301, name="N", description=123)

    # ------------------------------------------------------------------ multi-level weapons

    def test_weapon_multilevel_with_optional_stats(self) -> None:
        rc = self.build(
            "multi-weapon",
            ctype="weapon",
            native_id=31001,
            name="Workshop Edge",
            name_locales={"zh": "工房之刃"},
            description="Three levels",
            description_locales={"zh": "三级武器"},
            weapon_kind="ls",
            rarity=3,
            price=500,
            model_id=7,
            attacks=[82, 92, 102],
            kire_types=[1, 2, 3],
            kire_levels=[4, 6, 8],
            slots=[1, 2, 3],
            affinities=[0, 10, -5],
            defenses=[5, 8, 12],
        )
        self.assertEqual(rc, 0)
        main = self.main_lua("multi-weapon")
        self.assertIn('mhgu.weapon("multi-weapon:weapon", {', main)
        self.assertIn('    name = { en = "Workshop Edge", zh = "工房之刃" },', main)
        self.assertIn('    description = { en = "Three levels", zh = "三级武器" },', main)
        self.assertIn('    kind = "ls", data_id = 31001, native = true,', main)
        self.assertIn("    price = 500, model_id = 7, rarity = 3,", main)
        # Upstream mhgu.weapon Lua-facing field names are emitted (not the native sharpness_* names).
        self.assertIn("    levels = {\n", main)
        self.assertIn("        { attack = 82, kire_type = 1, kire_level = 4, slots = 1, affinity = 0, defense = 5 },", main)
        self.assertIn("        { attack = 92, kire_type = 2, kire_level = 6, slots = 2, affinity = 10, defense = 8 },", main)
        self.assertIn("        { attack = 102, kire_type = 3, kire_level = 8, slots = 3, affinity = -5, defense = 12 },", main)
        self.assertIn("    },\n", main)
        self.assertNotIn("sharpness_type", main)
        self.assertNotIn("sharpness_level", main)
        self.assertEqual(main.count("{ attack = "), 3)
        self.assertIn("mhgu.finalize()", main)

        readme = self.readme("multi-weapon")
        self.assertIn("Weapon levels: 3 declared", readme)
        self.assertIn("`attack`, `kire_type`, `kire_level`, `slots`, `affinity`, `defense`", readme)
        self.assertIn("sharpness_type", readme)

    def test_weapon_optional_stats_omitted_unless_provided(self) -> None:
        rc = self.build("min-weapon", ctype="weapon", native_id=31002, name="Minimal Edge", attacks=[82, 92])
        self.assertEqual(rc, 0)
        main = self.main_lua("min-weapon")
        self.assertIn("    levels = {\n", main)
        self.assertEqual(main.count("        { attack = 82, kire_type = 1 },"), 1)
        self.assertEqual(main.count("        { attack = 92, kire_type = 1 },"), 1)
        for field in ("kire_level", "slots", "affinity", "defense"):
            self.assertNotIn(field, main)
        # Legacy kire_type default becomes the broadcast fallback when kire_types is omitted.
        self.assertIn("Weapon levels: 2 declared; fields per level: `attack`, `kire_type`", self.readme("min-weapon"))

    def test_weapon_multilevel_scalar_broadcast(self) -> None:
        rc = self.build(
            "broadcast-weapon",
            ctype="weapon",
            native_id=31003,
            name="Broadcast Edge",
            attacks=[82, 92],
            kire_types=2,
            kire_levels=5,
            slots=3,
            affinities=25,
            defenses=7,
        )
        self.assertEqual(rc, 0)
        main = self.main_lua("broadcast-weapon")
        for attack in (82, 92):
            row = f"        {{ attack = {attack}, kire_type = 2, kire_level = 5, slots = 3, affinity = 25, defense = 7 }},"
            self.assertIn(row, main)

        # Legacy scalar kire_type also broadcasts when attacks lists multiple levels.
        rc = self.build("legacy-kire-weapon", ctype="weapon", native_id=31004, name="Legacy Kire", attacks=[70, 80], kire_type=3)
        self.assertEqual(rc, 0)
        main = self.main_lua("legacy-kire-weapon")
        self.assertIn("        { attack = 70, kire_type = 3 },", main)
        self.assertIn("        { attack = 80, kire_type = 3 },", main)

    def test_weapon_comma_string_convenience(self) -> None:
        rc = self.build(
            "comma-weapon",
            ctype="weapon",
            native_id=31005,
            name="Comma Edge",
            attacks="82, 92",
            kire_types="1,2",
            kire_levels="4,5",
            slots="1,2",
            affinities="0,10",
            defenses="5,8",
        )
        self.assertEqual(rc, 0)
        main = self.main_lua("comma-weapon")
        self.assertIn("        { attack = 82, kire_type = 1, kire_level = 4, slots = 1, affinity = 0, defense = 5 },", main)
        self.assertIn("        { attack = 92, kire_type = 2, kire_level = 5, slots = 2, affinity = 10, defense = 8 },", main)

    def test_weapon_defense_legacy_and_precedence(self) -> None:
        # Legacy scalar `defense` is only emitted for a weapon when explicitly passed.
        rc = self.build("weapon-legacy-defense", ctype="weapon", native_id=31006, name="Defense Edge", attacks=[82, 92], defense=5)
        self.assertEqual(rc, 0)
        main = self.main_lua("weapon-legacy-defense")
        self.assertIn("        { attack = 82, kire_type = 1, defense = 5 },", main)
        self.assertIn("        { attack = 92, kire_type = 1, defense = 5 },", main)

        # A bare legacy `defense=12` is the old armor default that old CLI callers
        # forwarded for every type; it must not change existing weapon output.
        rc = self.build("weapon-legacy-default", ctype="weapon", native_id=31012, name="Default Edge", attacks=[82, 92], defense=12)
        self.assertEqual(rc, 0)
        self.assertNotIn("defense =", self.main_lua("weapon-legacy-default"))

        # Explicit weapon defense 12 is available through the new `defenses` parameter.
        rc = self.build("weapon-defense-12", ctype="weapon", native_id=31013, name="Twelve Edge", attacks=[82, 92], defenses=12)
        self.assertEqual(rc, 0)
        main = self.main_lua("weapon-defense-12")
        self.assertIn("        { attack = 82, kire_type = 1, defense = 12 },", main)
        self.assertIn("        { attack = 92, kire_type = 1, defense = 12 },", main)

        # A scalar legacy `defense` other than the old default broadcasts across levels.
        rc = self.build("weapon-legacy-zero", ctype="weapon", native_id=31014, name="Zero Edge", attacks=[82, 92], defense=0)
        self.assertEqual(rc, 0)
        main = self.main_lua("weapon-legacy-zero")
        self.assertIn("        { attack = 82, kire_type = 1, defense = 0 },", main)
        self.assertIn("        { attack = 92, kire_type = 1, defense = 0 },", main)

        # `defenses` wins over `defense` when both are supplied (e.g. CLI forwarding armor default 12 + list).
        rc = self.build(
            "weapon-defense-wins",
            ctype="weapon",
            native_id=31007,
            name="Defense Wins",
            attacks=[82, 92],
            defense=12,
            defenses=[5, 8],
        )
        self.assertEqual(rc, 0)
        main = self.main_lua("weapon-defense-wins")
        self.assertIn("        { attack = 82, kire_type = 1, defense = 5 },", main)
        self.assertIn("        { attack = 92, kire_type = 1, defense = 8 },", main)

        # Omitting both defense parameters keeps weapon levels free of `defense`.
        rc = self.build("weapon-plain", ctype="weapon", native_id=31008, name="Plain Edge", attacks=[82, 92])
        self.assertEqual(rc, 0)
        self.assertNotIn("defense =", self.main_lua("weapon-plain"))

    def test_weapon_scalar_attacks_and_legacy_single_level(self) -> None:
        # Scalar attacks means exactly one level.
        rc = self.build("scalar-attacks", ctype="weapon", native_id=31009, name="Scalar Edge", attacks=77, kire_types=2)
        self.assertEqual(rc, 0)
        main = self.main_lua("scalar-attacks")
        self.assertIn("    levels = { { attack = 77, kire_type = 2 } },", main)
        self.assertEqual(main.count("{ attack = "), 1)

        # Legacy attack/kire_type defaults still produce the original single-level line.
        rc = self.build("legacy-weapon", ctype="weapon", native_id=31010, name="Legacy Edge", attack=300, kire_type=2)
        self.assertEqual(rc, 0)
        main = self.main_lua("legacy-weapon")
        self.assertIn("    levels = { { attack = 300, kire_type = 2 } },", main)
        self.assertNotIn("kire_level", main)
        self.assertNotIn("slots", main)
        self.assertNotIn("affinity", main)
        self.assertNotIn("defense", main)

    def test_weapon_multilevel_length_mismatches(self) -> None:
        base = dict(ctype="weapon", native_id=31001, name="Mismatch", attacks=[82, 92])
        cases = [
            ("mismatch-kire-types", {"kire_types": [1]}),
            ("mismatch-kire-types-empty", {"kire_types": []}),
            ("mismatch-kire-levels", {"kire_levels": [4, 5, 6]}),
            ("mismatch-slots", {"slots": [1]}),
            ("mismatch-affinities", {"affinities": [0, 10, 20]}),
            ("mismatch-defenses", {"defenses": [5]}),
        ]
        for mod_id, extra in cases:
            kwargs = {**base, **extra}
            message = self.assert_content_error("length mismatch", mod_id=mod_id, **kwargs)
            self.assertIn("--attack", message)
            self.assertIn("2 weapon level(s)", message)

        # A sequence of one value is not broadcast: it mismatches a two-level weapon.
        self.assert_content_error(
            "length mismatch", mod_id="mismatch-kire-scalar-attack", ctype="weapon", native_id=31001, name="M",
            attack=82, kire_types=[1, 2],
        )
        # NumPy-style one-element list for levels is also an explicit sequence.
        self.assert_content_error(
            "length mismatch", mod_id="mismatch-scalar-attacks", ctype="weapon", native_id=31001, name="M",
            attacks=[82], kire_types=[1, 2],
        )
        # Empty attack list is rejected before broadcasting.
        self.assert_content_error("must define at least one weapon level", mod_id="empty-attacks", ctype="weapon", native_id=31001, name="M", attacks=[])

    def test_weapon_stat_ranges(self) -> None:
        base = dict(ctype="weapon", native_id=31001, name="Range")
        cases = [
            ("attack-low", {"attacks": [-1]}, "--attack"),
            ("attack-high", {"attacks": [10000]}, "--attack (level 1)"),
            ("attack-seq-high", {"attacks": [82, 10000]}, "--attack (level 2)"),
            ("kire-type-low", {"kire_types": -1}, "--kire-type"),
            ("kire-type-high", {"kire_types": [1, 256]}, "--kire-type (level 2)"),
            ("kire-level-low", {"attacks": [82, 92], "kire_levels": [-1, 0]}, "--kire-level (level 1)"),
            ("kire-level-high", {"attacks": [82, 92], "kire_levels": [0, 21]}, "--kire-level (level 2)"),
            ("slots-low", {"slots": -1}, "--slots"),
            ("slots-high", {"slots": [1, 4]}, "--slots (level 2)"),
            ("affinity-low", {"affinities": -101}, "--affinity"),
            ("affinity-high", {"affinities": [0, 101]}, "--affinity (level 2)"),
            ("defense-low", {"defenses": -1}, "--defense"),
            ("defense-high", {"defenses": [5, 256]}, "--defense (level 2)"),
            ("legacy-defense-high", {"defense": 256}, "--defense"),
        ]
        for label, extra, needle in cases:
            message = self.assert_content_error("out of range", mod_id=f"range-{label}", **base, **extra)
            self.assertIn(needle, message)

    def test_weapon_invalid_types(self) -> None:
        base = dict(ctype="weapon", native_id=31001, name="Types")
        cases = [
            ("attack-str", {"attacks": "abc"}, "--attack", "must be an integer"),
            ("attack-token", {"attacks": "82,abc"}, "--attack (level 2)", "must be an integer"),
            ("attack-empty-token", {"attacks": "82,,92"}, "--attack", "empty value"),
            ("attack-trailing-comma", {"attacks": "82,"}, "--attack", "empty value"),
            ("attack-float", {"attacks": 82.5}, "--attack", "must be an integer"),
            ("attack-bool", {"attacks": True}, "--attack", "must be an integer"),
            ("attack-token-bool", {"attacks": [82, False]}, "--attack (level 2)", "must be an integer"),
            ("attacks-dict", {"attacks": {1: 82}}, "--attack", "must be an integer"),
            ("kire-levels-str", {"attacks": [82, 92], "kire_levels": "4,x"}, "--kire-level (level 2)", "must be an integer"),
            ("slots-none-list", {"attacks": [82, 92], "slots": [None, 1]}, "--slots (level 1)", "must be an integer"),
            ("affinity-float", {"attacks": [82, 92], "affinities": [0, 1.5]}, "--affinity (level 2)", "must be an integer"),
            ("defense-dict", {"defenses": {"en": 5}}, "--defense", "must be an integer"),
        ]
        for label, extra, flag, needle in cases:
            message = self.assert_content_error(needle, mod_id=f"type-{label}", **base, **extra)
            self.assertIn(flag, message)

    def test_weapon_stat_boundaries_inclusive(self) -> None:
        rc = self.build(
            "boundary-weapon",
            ctype="weapon",
            native_id=31011,
            name="Boundary Edge",
            attacks=[0, 9999],
            kire_types=[0, 255],
            kire_levels=[0, 20],
            slots=[0, 3],
            affinities=[-100, 100],
            defenses=[0, 255],
        )
        self.assertEqual(rc, 0)
        main = self.main_lua("boundary-weapon")
        self.assertIn("        { attack = 0, kire_type = 0, kire_level = 0, slots = 0, affinity = -100, defense = 0 },", main)
        self.assertIn("        { attack = 9999, kire_type = 255, kire_level = 20, slots = 3, affinity = 100, defense = 255 },", main)

    # ------------------------------------------------------------------ multi-level armor

    def test_armor_multilevel(self) -> None:
        rc = self.build(
            "multi-armor",
            ctype="armor",
            native_id=1401,
            name="Workshop Helm",
            name_locales={"zh": "工房头盔"},
            part=0,
            model_id=2,
            price=180,
            defenses=[12, 20, 28],
        )
        self.assertEqual(rc, 0)
        main = self.main_lua("multi-armor")
        self.assertIn('mhgu.equipment("multi-armor:armor", {', main)
        self.assertIn('    name = { en = "Workshop Helm", zh = "工房头盔" },', main)
        self.assertIn("        id = 1401, part = 0, model_id = 2,", main)
        self.assertIn("        price = 180, shop = true,", main)
        self.assertIn(
            "        levels = {\n"
            "            { defense = 12 },\n"
            "            { defense = 20 },\n"
            "            { defense = 28 },\n"
            "        },",
            main,
        )
        self.assertEqual(main.count("{ defense = "), 3)
        self.assertNotIn("description =", main)

        readme = self.readme("multi-armor")
        self.assertIn("Armor levels: 3 declared; defense values: 12, 20, 28.", readme)

    def test_armor_defense_forms(self) -> None:
        # Default remains 12 when neither defense nor defenses is given.
        self.assertEqual(self.build("armor-default", ctype="armor", native_id=1402, name="Default Helm"), 0)
        self.assertIn("        levels = { { defense = 12 } },", self.main_lua("armor-default"))

        # Legacy scalar `defense` keeps the original inline single-level line.
        self.assertEqual(self.build("armor-legacy", ctype="armor", native_id=1403, name="Legacy Helm", defense=15), 0)
        self.assertIn("        levels = { { defense = 15 } },", self.main_lua("armor-legacy"))

        # Scalar `defenses` and a one-element sequence both emit one inline level.
        self.assertEqual(self.build("armor-scalar", ctype="armor", native_id=1404, name="Scalar Helm", defenses=7), 0)
        self.assertIn("        levels = { { defense = 7 } },", self.main_lua("armor-scalar"))
        self.assertEqual(self.build("armor-one-list", ctype="armor", native_id=1405, name="One Helm", defenses=[8]), 0)
        self.assertIn("        levels = { { defense = 8 } },", self.main_lua("armor-one-list"))

        # Comma string and sequence through legacy `defense` are accepted for CLI convenience.
        self.assertEqual(
            self.build("armor-comma", ctype="armor", native_id=1406, name="Comma Helm", defenses="10, 14, 18"), 0
        )
        main = self.main_lua("armor-comma")
        for value in (10, 14, 18):
            self.assertIn(f"            {{ defense = {value} }},", main)
        self.assertEqual(
            self.build("armor-legacy-list", ctype="armor", native_id=1407, name="List Helm", defense=[9, 13]), 0
        )
        main = self.main_lua("armor-legacy-list")
        self.assertIn("            { defense = 9 },", main)
        self.assertIn("            { defense = 13 },", main)

        # `defenses` wins over `defense` when both are given.
        self.assertEqual(
            self.build("armor-precedence", ctype="armor", native_id=1408, name="Precedence Helm", defense=12, defenses=[12, 20]),
            0,
        )
        main = self.main_lua("armor-precedence")
        self.assertIn("            { defense = 12 },", main)
        self.assertIn("            { defense = 20 },", main)
        self.assertNotIn("            { defense = 12 },\n            { defense = 12 },", main)
        self.assertEqual(DEFAULT_ARMOR_DEFENSE, 12)

    def test_armor_defense_validation(self) -> None:
        base = dict(ctype="armor", native_id=1401, name="Bad Armor")
        cases = [
            ("neg", {"defenses": -1}, "out of range 0..9999", "--defense"),
            ("too-high", {"defenses": [12, 10000]}, "out of range 0..9999", "--defense (level 2)"),
            ("legacy-neg", {"defense": -1}, "out of range 0..9999", "--defense"),
            ("legacy-high", {"defense": 10000}, "out of range 0..9999", "--defense"),
            ("empty", {"defenses": []}, "must define at least one armor level", "--defense"),
            ("bad-str", {"defenses": "12,x"}, "must be an integer", "--defense (level 2)"),
            ("bad-type", {"defenses": 1.5}, "must be an integer", "--defense"),
            ("bad-bool", {"defenses": True}, "must be an integer", "--defense"),
        ]
        for label, extra, needle, flag in cases:
            message = self.assert_content_error(needle, mod_id=f"armor-{label}", **base, **extra)
            self.assertIn(flag, message)

    def test_armor_defense_boundaries_inclusive(self) -> None:
        rc = self.build("armor-bounds", ctype="armor", native_id=1409, name="Boundary Helm", defenses=[0, 9999])
        self.assertEqual(rc, 0)
        main = self.main_lua("armor-bounds")
        self.assertIn("            { defense = 0 },", main)
        self.assertIn("            { defense = 9999 },", main)

    # ------------------------------------------------------------------ backward compatibility

    def test_backward_compatible_item_armor_weapon(self) -> None:
        rc = self.build(
            "demo-item",
            ctype="item",
            native_id=5301,
            name="Workshop Seal",
            description="A sample seal",
            icon_type=20,
            rarity=2,
            sell_price=3,
            max_carry=10,
            mod_name="Demo Items",
            author="A",
            mod_description="D",
        )
        self.assertEqual(rc, 0)
        main = self.main_lua("demo-item")
        self.assertIn("mhgu.item(\"demo-item:item\", {", main)
        self.assertIn('    name = "Workshop Seal",', main)
        self.assertIn('    description = "A sample seal",', main)
        self.assertIn("    native = { id = 5301, rarity = 2, icon_type = 20, sell_price = 3, max_carry = 10 },", main)
        self.assertIn("mhgu.finalize()", main)
        self.assertNotIn("name = {", main)
        self.assertNotIn("description = {", main)
        ini = self.mod_ini("demo-item")
        for line in ("[mod]", "id = demo-item", "name = Demo Items", "version = 1.0.0", "author = A", "description = D", "kind = lua", "api = 1", "game = 1.4.0", "lua = main.lua"):
            self.assertIn(line, ini)
        for name, text in self.lib_texts.items():
            self.assertEqual((self.dest / "demo-item" / "lib" / name).read_text(encoding="utf-8"), text)

        rc = self.build(
            "demo-armor",
            ctype="armor",
            native_id=1401,
            name="Workshop Helm",
            part=0,
            model_id=2,
            price=180,
            defense=15,
        )
        self.assertEqual(rc, 0)
        main = self.main_lua("demo-armor")
        self.assertIn('mhgu.equipment("demo-armor:armor", {', main)
        self.assertIn("        id = 1401, part = 0, model_id = 2,", main)
        self.assertIn("        price = 180, shop = true,", main)
        self.assertIn("        levels = { { defense = 15 } },", main)

        rc = self.build(
            "demo-weapon",
            ctype="weapon",
            native_id=31001,
            name="Workshop Edge",
            weapon_kind="ls",
            attack=300,
            kire_type=2,
            rarity=3,
            price=500,
            model_id=7,
        )
        self.assertEqual(rc, 0)
        main = self.main_lua("demo-weapon")
        self.assertIn('mhgu.weapon("demo-weapon:weapon", {', main)
        self.assertIn('    kind = "ls", data_id = 31001, native = true,', main)
        self.assertIn("    price = 500, model_id = 7, rarity = 3,", main)
        self.assertIn("    levels = { { attack = 300, kire_type = 2 } },", main)

    def test_content_key_and_readme(self) -> None:
        # Default content key is <mod-id>:<type>.
        rc = self.build("key-default", ctype="weapon", native_id=31001, name="Default Key")
        self.assertEqual(rc, 0)
        self.assertIn('mhgu.weapon("key-default:weapon", {', self.main_lua("key-default"))

        # Custom content key appears in main.lua and README.
        rc = self.build(
            "key-custom",
            ctype="item",
            native_id=5301,
            name="Custom Key",
            content_key="my-namespace:seal",
            mod_name="Custom Items",
            author="Tester",
            mod_description="Custom content key test",
        )
        self.assertEqual(rc, 0)
        main = self.main_lua("key-custom")
        self.assertIn('mhgu.item("my-namespace:seal", {', main)
        self.assertNotIn("key-custom:item", main)
        readme = self.readme("key-custom")
        for needle in (
            "# Custom Items",
            "Directory: `key-custom`",
            "## Declared content",
            "Content key: `my-namespace:seal`; type: `item`; native ID: `5301`.",
            "Name: plain string",
            "Description: not set.",
            "Native ID used: `5301`",
            "Install by copying this folder into `runtime_mods/<id>/`",
            "Re-run validation: `python -m rmtool check . --relink <path-to-MHGUXX-Relink>`",
        ):
            self.assertIn(needle, readme)
        ini = self.mod_ini("key-custom")
        self.assertIn("name = Custom Items", ini)
        self.assertIn("author = Tester", ini)
        self.assertIn("description = Custom content key test", ini)

        # README covers new capabilities for multi-level/localized mods.
        self.build("readme-weapon", ctype="weapon", native_id=31002, name="R", name_locales={"zh": "说明"}, attacks=[82, 92], kire_levels=[4, 5])
        readme = self.readme("readme-weapon")
        self.assertIn("Name: locale table with languages: en, zh", readme)
        self.assertIn("Weapon levels: 2 declared", readme)
        self.assertIn("Upstream GU native limits", readme)
        self.build("readme-armor", ctype="armor", native_id=1402, name="R", defenses=[12, 20])
        readme = self.readme("readme-armor")
        self.assertIn("Armor levels: 2 declared; defense values: 12, 20.", readme)
        self.assertIn("Upstream GU native limits", readme)

    def test_invalid_content_key_and_existing_dest(self) -> None:
        self.assert_content_error(
            "--content-key must be non-empty", mod_id="bad-key", ctype="item", native_id=5301, name="N", content_key="a\"b"
        )
        self.assert_content_error(
            "--content-key must be non-empty", mod_id="empty-key", ctype="item", native_id=5301, name="N", content_key="   "
        )
        self.assertEqual(self.build("dup-mod", ctype="item", native_id=5301, name="N"), 0)
        with self.assertRaises(ContentError) as ctx:
            create_content_mod(self.relink, "dup-mod", ctype="item", native_id=5301, name="N", dest=str(self.dest))
        self.assertIn("already exists", str(ctx.exception))

    def test_missing_lib_and_rmod_check_exit_code(self) -> None:
        no_lib = self.tmp / "NoLibRelink"
        (no_lib / "sdk" / "runtime-mod").mkdir(parents=True)
        (no_lib / "sdk" / "runtime-mod" / "rmod_check.py").write_text("import sys\n", encoding="utf-8")
        with self.assertRaises(ContentError) as ctx:
            create_content_mod(RelinkRepo(no_lib), "nolib", ctype="item", native_id=5301, name="N", dest=str(self.dest))
        self.assertIn("missing lib", str(ctx.exception))
        self.assertFalse((self.dest / "nolib").exists())

        # The checker is invoked on the generated directory; success prints the summary.
        check_log = self.tmp / "check-calls.log"
        with mock.patch.dict(os.environ, {"STUB_CHECK_LOG": str(check_log), "STUB_CHECK_RC": "0"}):
            rc = self.build("checked-item", ctype="item", native_id=5301, name="Checked")
        self.assertEqual(rc, 0)
        self.assertIn("created", self.last_stdout)
        self.assertIn("checked-item", self.last_stdout)
        self.assertEqual(check_log.read_text(encoding="utf-8").splitlines(), [str(self.dest / "checked-item")])

        # A non-zero checker exit code is returned without claiming the mod was created.
        with mock.patch.dict(os.environ, {"STUB_CHECK_RC": "3"}):
            rc = self.build("failed-check", ctype="item", native_id=5301, name="Failed Check")
        self.assertEqual(rc, 3)
        self.assertNotIn("created", self.last_stdout)
        self.assertTrue((self.dest / "failed-check" / "main.lua").is_file())

    def test_item_armor_weapon_id_ranges_still_enforced(self) -> None:
        self.assert_content_error("out of range", mod_id="bad-item-id", ctype="item", native_id=10, name="N")
        self.assert_content_error("out of range", mod_id="bad-item-high", ctype="item", native_id=65535, name="N")
        self.assert_content_error("out of range", mod_id="bad-armor-id", ctype="armor", native_id=1286, name="N")
        self.assert_content_error("out of range", mod_id="bad-armor-part", ctype="armor", native_id=1401, name="N", part=9)
        self.assert_content_error("out of range", mod_id="bad-weapon-id", ctype="weapon", native_id=255, name="N")
        self.assert_content_error("must be one of", mod_id="bad-kind", ctype="weapon", native_id=31001, name="N", weapon_kind="banana")
        self.assert_content_error("out of range", mod_id="bad-rarity", ctype="weapon", native_id=31001, name="N", rarity=21)
        self.assert_content_error("must match", mod_id="Bad ID", ctype="item", native_id=5301, name="N")


if __name__ == "__main__":
    unittest.main()
