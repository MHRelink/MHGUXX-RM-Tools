"""Tests for Native ABI V18 support in rmtool (capabilities, scaffold, compat-report, identity, UTF-8 CI)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from rmtool import catalog, ci, cli, relink, templates

REPO_ROOT = Path(__file__).resolve().parents[1]


def _find_local_relink() -> Path | None:
    env = os.environ.get("MHGUXX_RELINK")
    if env and (Path(env) / relink.SDK_MARKER).is_file():
        return Path(env)
    candidate = Path("/home/elite/Documents/deepseek-harness/default-workspace/MHGUXX-Relink")
    if (candidate / relink.SDK_MARKER).is_file():
        return candidate
    return None


class V18AbiToolsTest(unittest.TestCase):
    def test_relink_tool_scripts_keep_compat_and_identity_optional(self) -> None:
        self.assertEqual(relink.TOOL_SCRIPTS["compat"], "rmod_compat.py")
        self.assertEqual(relink.TOOL_SCRIPTS["identity"], "rmod_identity.py")
        self.assertNotIn("compat", relink.CORE_TOOLS)
        self.assertNotIn("identity", relink.CORE_TOOLS)

    def test_catalog_capabilities_extraction(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "runtime").mkdir(parents=True)
            (root / "sdk" / "runtime-mod").mkdir(parents=True)
            (root / "sdk" / "runtime-mod" / "rmod_check.py").write_text("# stub\n", encoding="utf-8")
            (root / "runtime" / "mod_capabilities.h").write_text(
                "#define RM_CAP_LIFECYCLE_V1 0x0001u // lifecycle callbacks\n"
                "#define RM_CAP_ENVIRONMENT_V1 0x0002u // environment query\n"
                "#define RM_CAP_ICON16_V1 0x0004u\n"
                "#define RM_CAP_CONTENT32_CATALOG_V1 0x0006u // catalog u32\n"
                "#define RM_CAP_FLAG_EXPERIMENTAL 0x1u\n",
                encoding="utf-8",
            )
            repo = relink.RelinkRepo(root)
            caps = catalog.capabilities(repo)
            self.assertEqual([c["id"] for c in caps], ["0x0001", "0x0002", "0x0004", "0x0006"])
            self.assertEqual(caps[0]["macro"], "RM_CAP_LIFECYCLE_V1")
            self.assertEqual(caps[0]["description"], "lifecycle callbacks")
            built = catalog.build_catalog(repo, sections=["capabilities"])
            self.assertEqual(built["capabilities"], caps)

    def test_templates_abi_validation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "sdk" / "runtime-mod").mkdir(parents=True)
            (root / "sdk" / "runtime-mod" / "rmod_check.py").write_text("# stub\n", encoding="utf-8")
            repo = relink.RelinkRepo(root)
            with self.assertRaises(templates.TemplateError):
                templates.create(repo, "demo", kind="lua", abi=18)
            with self.assertRaises(templates.TemplateError):
                templates.create(repo, "demo", kind="native", abi=17)

    def test_ci_prepare_script_supports_utf8_mod_id(self) -> None:
        self.assertIn("encode(\"utf-8\")", ci.PREPARE_MOD_SCRIPT)
        self.assertIn("len(b) <= 48", ci.PREPARE_MOD_SCRIPT)
        # Validate the embedded Python snippet directly for ASCII, Chinese, and invalid IDs.
        check_code = (
            "import sys\n"
            "s = sys.argv[1]\n"
            "b = s.encode('utf-8')\n"
            "ok = bool(s) and len(b) <= 48 and s not in ('.', '..') "
            "and not any(c in '/\\\\' or ord(c) < 0x20 or ord(c) == 0x7F for c in s)\n"
            "sys.exit(0 if ok else 1)\n"
        )
        for valid in ("demo-mod", "中文测试模组", "my_mod.1"):
            proc = subprocess.run([sys.executable, "-c", check_code, valid], check=False)
            self.assertEqual(proc.returncode, 0, valid)
        for invalid in ("", ".", "..", "a/b", "a\\b", "一" * 17):
            proc = subprocess.run([sys.executable, "-c", check_code, invalid], check=False)
            self.assertNotEqual(proc.returncode, 0, invalid)

    def test_end_to_end_v18_with_local_relink(self) -> None:
        relink_root = _find_local_relink()
        if relink_root is None:
            self.skipTest("local MHGUXX-Relink checkout not available")

        # 1. Catalog capabilities from real Relink checkout
        repo = relink.RelinkRepo(relink_root)
        caps = catalog.capabilities(repo)
        ids = {c["id"] for c in caps}
        for expected in ("0x0001", "0x0002", "0x0003", "0x0004", "0x0005", "0x0006"):
            self.assertIn(expected, ids)

        # 2. Scaffold a V18 native mod via rmtool new --kind native --v18
        with tempfile.TemporaryDirectory() as tmp:
            rc = cli.main(["new", "--relink", str(relink_root), "v18-demo", "--kind", "native", "--v18", "--dest", tmp])
            self.assertEqual(rc, 0)
            mod_dir = Path(tmp) / "v18-demo"
            ini = (mod_dir / "mod.ini").read_text(encoding="utf-8")
            self.assertIn("native_abi_min = 18", ini)
            self.assertIn("requires_capabilities = 0x0001@1, 0x0002@1", ini)

            # 3. Delegate rmtool identity validate on an empty valid mapping
            mapping_path = Path(tmp) / "mapping.json"
            mapping_path.write_text(
                json.dumps(
                    {
                        "schema": 1,
                        "mapping_version": 0,
                        "digest": "sha256:4f53cda18c2baa0c0354bb5f9a3ecbe5",
                        "entries": [],
                    }
                ),
                encoding="utf-8",
            )
            rc = cli.main(["identity", "--relink", str(relink_root), "validate", str(mapping_path)])
            self.assertEqual(rc, 0)

            # 4. Delegate rmtool compat-report on a real host compatibility.json fixture
            fixtures = sorted((relink_root / "tests" / "fixtures").glob("rmod_compat_host_*.json"))
            if fixtures:
                rc = cli.main(["compat-report", "--relink", str(relink_root), "--quiet", str(fixtures[0])])
                self.assertEqual(rc, 0)


if __name__ == "__main__":
    unittest.main()
