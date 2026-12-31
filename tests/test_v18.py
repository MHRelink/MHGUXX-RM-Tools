"""V18 toolchain support (no Relink checkout needed except a tiny synthetic fixture)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from rmtool import catalog, explain, presets, templates
from rmtool.relink import RelinkRepo

ROOT = Path(__file__).resolve().parent.parent
TMP_ROOT = ROOT / ".work" / "tmp"


class V18ExplainTests(unittest.TestCase):
    """`rmtool explain` knows the V18 capability and Native ABI error families."""

    def test_capability_messages(self) -> None:
        cases = {
            "bad capability id '0xZZ' (expected 0x.... or decimal)": "v18-capability",
            "bad capability version in '0x0005@x' (expected id@N)": "v18-capability",
            "bad capability token '0x0001@1@2'": "v18-capability",
            "mod.ini: [mod] requires_capabilities has duplicate capability id 0x0001": "v18-capability",
            "mod.ini: [mod] requires_capabilities references unknown capability id 0x0009 "
            "(loads only on hosts that provide it; known: lifecycle, environment)": "v18-capability",
            "mod.ini: [mod] capability 0x0005 is listed in both requires_capabilities and "
            "optional_capabilities (required wins; drop it from optional)": "v18-capability",
            "missing required capabilities: 0x0005@2, 0x0003": "v18-capability",
        }
        for message, expected in cases.items():
            with self.subTest(message=message):
                matches = explain.explain(message)
                self.assertTrue(matches, message)
                self.assertEqual(matches[0]["id"], expected, [(m["id"], m["score"]) for m in matches])
                hints = explain.check_hints([message])
                self.assertEqual([h["id"] for h in hints], [expected])
                self.assertTrue(hints[0]["fix_en"].strip())

    def test_abi_messages(self) -> None:
        cases = {
            "bad native ABI range v18..v17": "v18-abi",
            "no compatible native ABI: mod needs v18..v18, host supports v13, v17 and v18": "v18-abi",
            "init failed after registering host state; not retrying older ABI "
            "(declare native_abi_min/max or make failed rmod_init side-effect-free): boom": "v18-abi",
            "mod.ini: [mod] native_abi_min = 16 is below the host minimum v17? (example line)": "v18-abi",
        }
        for message, expected in cases.items():
            with self.subTest(message=message):
                matches = explain.explain(message)
                self.assertTrue(matches, message)
                self.assertEqual(matches[0]["id"], expected, [(m["id"], m["score"]) for m in matches])
                hints = explain.check_hints([message])
                self.assertEqual([h["id"] for h in hints], [expected])
                self.assertTrue(hints[0]["fix_en"].strip())

    def test_topics_are_registered_with_english_fixes(self) -> None:
        ids = [topic["id"] for topic in explain.TOPICS]
        for topic_id in ("v18-capability", "v18-abi"):
            self.assertIn(topic_id, ids)
            self.assertTrue(explain._FIX_EN[topic_id].strip())
            self.assertEqual(explain.explain(topic_id)[0]["id"], topic_id)


class V18TemplateTextTests(unittest.TestCase):
    """Template/preset texts describe both the frozen v17 prefix and the appended v18 pointers."""

    def test_controller_template_mentions_v18_append(self) -> None:
        main = templates._LOCAL_CONTROLLER_MAIN
        readme = templates._LOCAL_CONTROLLER_README
        self.assertIn("Native v17/v18", main)
        self.assertIn("RmHostApi v17 layout is unchanged", main)
        self.assertIn("1016 B", main)
        self.assertIn("RmHostApi` v17 layout unchanged", readme)
        self.assertIn("capability_query/lifecycle_register/environment_get", readme)
        self.assertIn("1016 B", readme)

    def test_controller_preset_notes_mention_v18(self) -> None:
        notes = "\n".join(presets.get_preset("controller-v1-lua")["notes"])
        self.assertIn("Native v17/v18 equivalent", notes)
        self.assertIn("RmHostApi v17 layout is unchanged", notes)
        self.assertIn("capability_query/lifecycle_register/environment_get", notes)
        self.assertIn("1016 B", notes)

    def test_native_template_gallery_mentions_v17_v18(self) -> None:
        entry = presets.get_template("native-c")
        self.assertIn("v17/v18", entry["description"])
        native = presets.get_template("native")
        self.assertIn("v17/v18", native["description"])


class V18CatalogTests(unittest.TestCase):
    """The catalog surfaces the V18 manifest keys from mod.ini.example (commented samples included)."""

    def test_manifest_section_lists_v18_keys(self) -> None:
        TMP_ROOT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="rmtool-v18-", dir=str(TMP_ROOT)) as tmp:
            root = Path(tmp) / "Relink"
            sdk = root / "sdk" / "runtime-mod"
            sdk.mkdir(parents=True)
            (root / "docs").mkdir()
            (sdk / "mod.ini.example").write_text(
                "[mod]\n"
                "id = my-mod\n"
                "kind = native\n"
                "api = 1\n"
                "game = 1.4.0\n"
                "# requires_capabilities = 0x0001, 0x0005@1\n"
                "# optional_capabilities = 0x0005\n"
                "# native_abi_min = 17\n"
                "# native_abi_max = 18\n",
                encoding="utf-8",
            )
            data = catalog.build_catalog(RelinkRepo(root), ["manifest"])
            keys = {row["key"]: row for row in data["manifest"]}
            self.assertIn("requires_capabilities", keys)
            self.assertIn("optional_capabilities", keys)
            self.assertIn("native_abi_min", keys)
            self.assertIn("native_abi_max", keys)
            self.assertEqual(keys["requires_capabilities"]["sample"], "0x0001, 0x0005@1")
            self.assertEqual(keys["optional_capabilities"]["sample"], "0x0005")
            self.assertEqual(keys["native_abi_min"]["sample"], "17")
            self.assertEqual(keys["native_abi_max"]["sample"], "18")
            # V18 keys are optional (not in the required core).
            for key in ("requires_capabilities", "optional_capabilities", "native_abi_min", "native_abi_max"):
                self.assertFalse(keys[key]["required"])


if __name__ == "__main__":
    unittest.main()
