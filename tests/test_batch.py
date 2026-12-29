"""Content batch tests. Only the temporary SDK checker is run, never the generated mod."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

from rmtool import batch, content

REPO = Path(__file__).resolve().parents[1]
ITEM = {"type": "item", "id": 5301, "name": "Seal"}
ARMOR = {"type": "armor", "id": 1401, "name": "Helm"}
WEAPON = {"type": "weapon", "id": 31001, "name": "Edge"}


class BatchTests(unittest.TestCase):
    def setUp(self) -> None:
        root = Path(os.environ.get("RMTOOL_TEST_TMP") or os.environ.get("TMPDIR") or REPO / ".work" / "tmp")
        root.mkdir(parents=True, exist_ok=True)
        tmp = tempfile.TemporaryDirectory(prefix="batch-", dir=str(root))
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        self.repo = self.dir / "Relink 例"
        self.spec = self.dir / "清单 kit.json"
        self.out = self.dir / "my mods" / "子目录"
        sdk = self.repo / "sdk" / "runtime-mod"
        (sdk / "lib").mkdir(parents=True)
        for name in ("mhgu.lua", "content.lua", "registry.lua"):
            (sdk / "lib" / name).write_text("-- fake " + name, encoding="utf-8")
        (sdk / "rmod_check.py").write_text(
            "import os, sys\nfrom pathlib import Path\n"
            "mod = Path(sys.argv[1])\n"
            "assert ('id = ' + mod.name + '\\n') in (mod / 'mod.ini').read_text(encoding='utf-8')\n"
            "assert (mod / 'lib' / 'registry.lua').is_file()\n"
            "if os.environ.get('BATCH_RACE'):\n"
            "    Path(os.environ['BATCH_RACE']).mkdir(parents=True)\n"
            "print('checked', mod.name)\nprint('SDK 诊断', file=sys.stderr)\n"
            "sys.exit(int(os.environ['BATCH_RC']))\n",
            encoding="utf-8",
        )

    def write_spec(self, *rows: Any, **metadata: Any) -> None:
        spec = {"mod_id": "Kit", "entries": rows, **metadata}
        self.spec.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8-sig")

    def cli(self, *options: str, rc: int = 0, race: bool = False) -> subprocess.CompletedProcess[str]:
        env = dict(os.environ, PYTHONUTF8="1", MHGUXX_RELINK=str(self.repo), BATCH_RC=str(rc),
                   BATCH_RACE=str(self.out / "Kit") if race else "")
        return subprocess.run(
            [sys.executable, "-m", "rmtool", "content", "batch", str(self.spec), "--out", str(self.out), *options],
            env=env, cwd=REPO, capture_output=True, encoding="utf-8",
        )

    def test_mixed_batch_is_one_checked_mod(self) -> None:
        self.write_spec(
            {**ITEM, "name": '印章 "A"', "description": "line\nend\\"},
            {**ITEM, "id": 5302, "content_key": "kit:gift"},
            {**ARMOR, "shop": False}, {**ARMOR, "part": 1, "shop": False},
            {**WEAPON, "weapon_kind": "db", "attack": 91}, mod_name="一套 示例", author="Test",
        )
        result = self.cli("--relink", str(self.repo), "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        report = json.loads(result.stdout)
        self.assertTrue(report["ok"])
        self.assertEqual(report["check"]["stdout"], "checked Kit\n")
        self.assertIn("SDK 诊断", report["check"]["stderr"])
        self.assertEqual([e["content_key"] for e in report["entries"]],
                         ["kit:item/5301", "kit:gift", "kit:armor/1401/0", "kit:armor/1401/1", "kit:weapon/31001"])
        out = self.out / "Kit"
        self.assertEqual(Path(report["output"]), out)
        self.assertEqual(list(self.out.iterdir()), [out])
        self.assertIn("name = 一套 示例", (out / "mod.ini").read_text(encoding="utf-8"))
        lua = (out / "main.lua").read_text(encoding="utf-8")
        self.assertEqual(lua.count("mhgu.finalize()"), 1)
        self.assertEqual(lua.count("shop = false"), 2)
        self.assertIn('印章 \\"A\\"', lua)
        self.assertIn('line\\nend\\\\"', lua)
        self.assertIn("kind = 18, data_id = 31001", lua)
        self.assertIn("attack = 91", lua)
        self.assertIn("kit:gift", (out / "README.md").read_text(encoding="utf-8"))
        self.assertNotIn(b"\r", (out / "main.lua").read_bytes())

    def test_sdk_failure_is_reported_without_partial_files(self) -> None:
        self.write_spec(ITEM)
        result = self.cli("--json", rc=7)
        self.assertEqual(result.returncode, 7, result.stderr)
        report = json.loads(result.stdout)
        self.assertFalse(report["ok"])
        self.assertIsNone(report["output"])
        self.assertEqual(report["check"]["returncode"], 7)
        self.assertIn("SDK 诊断", report["check"]["stderr"])
        self.assertFalse(self.out.parent.exists())
        self.assertEqual(list(self.dir.glob(".rmtool-content-*")), [])

    def test_batch_localization_and_per_level_values(self) -> None:
        self.write_spec(
            {"type": "item", "id": 5301, "name_locales": {"zh": "印章"}},
            {**ARMOR, "defense": [12, 20]},
            {**WEAPON, "name_locales": {"zh": "利刃"}, "description_locales": {"ja": "説明"},
             "attack": [80, 92], "kire_type": 2, "kire_level": [4, 8], "slots": 1,
             "affinity": [-10, 10], "defense": 12},
        )
        result = self.cli("--json")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        lua = (self.out / "Kit" / "main.lua").read_text(encoding="utf-8")
        self.assertIn('name = { zh = "印章" }', lua)
        self.assertIn('name = { en = "Edge", zh = "利刃" }', lua)
        self.assertIn('description = { ja = "説明" }', lua)
        self.assertIn("{ defense = 20 },", lua)
        self.assertIn("{ attack = 92, kire_type = 2, kire_level = 8, slots = 1, affinity = 10, defense = 12 }", lua)

    def test_invalid_level_arrays_or_locales_rejected_before_staging(self) -> None:
        for row in (
            {**ITEM, "name_locales": {"unknown": "text"}},
            {**ITEM, "description_locales": {"zh": "bad\x00value"}},
            {**ARMOR, "defense": [8, 7]}, {**ARMOR, "defense": [1] * 22},
            {**ARMOR, "defense": [0, 256]}, {**WEAPON, "attack": [80, 90], "kire_level": [3]},
            {**WEAPON, "attack": [True]}, {**WEAPON, "attack": []}, {**WEAPON, "kire_level": 13},
            {**WEAPON, "attack": [100] * 256},
        ):
            with self.subTest(row=row):
                self.write_spec(row)
                with self.assertRaisesRegex(content.ContentError, r"entries\[0\]"):
                    batch.read_spec(self.spec)

    def test_no_overwrite_before_or_after_check(self) -> None:
        self.write_spec(ITEM)
        out = self.out / "Kit"
        result = self.cli("--json", race=True)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("already exists", json.loads(result.stdout)["error"])
        self.assertEqual(list(out.iterdir()), [])
        (out / "mine").write_bytes(b"keep")
        result = self.cli()
        self.assertEqual(result.returncode, 2)
        self.assertIn("already exists", result.stderr)
        self.assertEqual((out / "mine").read_bytes(), b"keep")
        self.assertFalse((out / "mod.ini").exists())

    def test_invalid_spec_and_sdk_errors_have_json_results(self) -> None:
        self.write_spec(ITEM, {**ARMOR, "part": 5})
        result = self.cli("--json")
        self.assertEqual(result.returncode, 2)
        self.assertIn("entries[1]", json.loads(result.stdout)["error"])
        self.assertFalse(self.out.exists())
        result = self.cli("--json", "--relink", str(self.dir / "missing"))
        self.assertEqual(result.returncode, 2)
        self.assertIn("--relink", json.loads(result.stdout)["error"])

    def test_rejects_ambiguous_and_ill_typed_specs(self) -> None:
        for raw in ("{", "[]", '{"mod_id":"a","mod_id":"b","entries":[]}', '{"mod_id":"x","entries":[]}'):
            with self.subTest(raw=raw):
                self.spec.write_text(raw, encoding="utf-8")
                with self.assertRaises((content.ContentError, ValueError)):
                    batch.read_spec(self.spec)
        for row in (None, {}, {**ITEM, "id": True}, {**ITEM, "id": 3000.5}, {**ITEM, "attack": 3},
                    {**ITEM, "name": "x\x00"}, {**ARMOR, "shop": "false"}, {**WEAPON, "weapon_kind": "invalid"},
                    {**ITEM, "content_key": "Kit:Seal"}, {**ITEM, "content_key": "a:" + "b" * 95}):
            with self.subTest(row=row):
                self.write_spec(row)
                with self.assertRaisesRegex(content.ContentError, r"entries\[0\]"):
                    batch.read_spec(self.spec)

    def test_duplicate_keys_slots_and_inconsistent_armor_series(self) -> None:
        for first, second, message in (
            (ITEM, ITEM, "duplicate item ID"),
            (ARMOR, ARMOR, "duplicate armor ID"),
            (WEAPON, {**WEAPON, "weapon_kind": "ls"}, "duplicate weapon ID"),
            (ITEM, {**ITEM, "id": 5302, "content_key": "kit:item/5301"}, "duplicate content_key"),
            (ARMOR, {**ARMOR, "part": 1, "defense": 3}, "armor series"),
        ):
            with self.subTest(second=second):
                self.write_spec(first, second)
                with self.assertRaisesRegex(content.ContentError, message):
                    batch.read_spec(self.spec)

    def test_portable_mod_directories(self) -> None:
        for mod_id in (".", "..", "../kit", "X:\\evil", "a\n", "kit.", "NuL", "con.txt", "LPT3"):
            with self.subTest(mod_id=mod_id):
                self.write_spec(ITEM, mod_id=mod_id)
                with self.assertRaises(content.ContentError):
                    batch.read_spec(self.spec)

    def test_shared_authoring_limits_and_lua_weapon_kinds(self) -> None:
        for kind, number in {"sns": 8, "hammer": 9, "lance": 10, "sa": 15, "db": 18, "hh": 19, "ig": 20}.items():
            row = content.declaration("Kit", ctype="weapon", native_id=31001, weapon_kind=kind,
                                      name="Edge", rarity=11, kire_type=163)
            self.assertIn(f"kind = {number},", row.lua)
            self.assertEqual(row.key, "kit:weapon")
        for data in ({"rarity": 0}, {"rarity": 12}, {"kire_type": 164}, {"defense": 256}):
            with self.subTest(data=data), self.assertRaisesRegex(content.ContentError, "out of range"):
                content.declaration("kit", ctype="armor" if "defense" in data else "weapon",
                                    native_id=31001, name="Test", **data)
