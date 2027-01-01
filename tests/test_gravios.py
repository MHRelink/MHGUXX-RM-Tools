"""Synthetic GU shell, PEL and model-emitter fixtures. No game assets."""
import hashlib
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch
import zlib

from rmtool import gravios as g, mh4g


def pel(*rows):
    data = bytearray(struct.pack("<4s4I", b"PEL\0", 15, 0, 0, len(rows)))
    for uid, path in rows:
        data += bytes([len(path)]) + path.encode() + b"\1\0"
        data += bytes(48) + struct.pack("<H", uid) + bytes(110)
    return bytes(data)


def effect(alpha):
    data = bytearray(1024)
    struct.pack_into("<4sII4xH", data, 0, b"EFL\0", 0x20120306, len(data)-48, 10)
    for emitter, model in ((4, 256), (9, 560)):
        struct.pack_into("<II", data, 48+16*emitter, 192 << 8, ((model-48) << 8) | 5)
        data[240] = 1
        data[model+75] = data[model+79] = alpha
        data[model+80:model+80+len(g.MESH)] = g.MESH.encode()
    return bytes(data)


class ProjectileTests(unittest.TestCase):
    stock = r"effect\em\em005\em005_00_000"

    def setUp(self):
        xfs = b"XFS\0\x10\0\1\0"
        root = bytearray(xfs + bytes(2226-8))
        for offset, name in zip((960, 1234, 1508, 1765, 2188), (*g.PARAMS, g.STOCK, g.SHELL)):
            root[offset:offset+len(name)] = name.encode()
        # Pin the unmodified synthetic public bytes in place of proprietary GU data.
        digest = patch.object(g, "STOCK_SHELL_SHA256", hashlib.sha256(root).hexdigest())
        digest.start()
        self.addCleanup(digest.stop)
        private = bytes(root).replace(g.PARAMS[2].encode(), g.ALT.encode()).replace(
            g.STOCK.encode(), g.PRIVATE.encode())
        control = xfs + bytes(417-20)
        self.files = {
            g.SHELL: bytes(root), g.PRIVATE_SHELL: private,
            g.PARAMS[0]: control + struct.pack("<3I", 999, 1, 0xffffffff),
            g.PARAMS[1]: control + struct.pack("<3I", 0, 1, 150),
            g.PARAMS[2]: control + struct.pack("<3I", 0, 1, 150),
            g.ALT: control + struct.pack("<3I", 0, 1, 151),
            g.PRIVATE: pel((150, g.BEAM), (151, g.SECOND)), g.STOCK: pel((150, self.stock)),
            g.BEAM: effect(40), g.SECOND: effect(30),
            g.MESH: b"MOD\0" + bytes(4), g.TEXTURE: b"TEX\0" + bytes(4),
        }
        self.material = b"MRL\0\x22" + bytes(35) + g.TEXTURE.encode() + b"\0"

    def inspect(self, version="1.0.0", slot=g.PRIVATE):
        payloads = {key: self.files.get(key[0]) for key in g.beam_members()}
        payloads[g.MESH, g.MRL] = self.material
        members = {name: [data[:3].decode()] for name, data in self.files.items()}
        if self.material:
            members.setdefault(g.MESH, []).append("MRL")
        report = {"problems": []}
        g.check_projectiles(payloads, members, {17: slot}, version, report)
        return report

    def test_two_branches(self):
        report = self.inspect()
        self.assertFalse(report["problems"])
        self.assertEqual(report["beam_root"], g.PRIVATE_SHELL)
        a, b = (report["beam_branches"][key] for key in ("ef001", "ef002"))
        self.assertEqual((a["pel"], b["pel"]), (150, 151))
        self.assertEqual((a["effect"], b["effect"]), (g.BEAM, g.SECOND))
        self.assertEqual(report["beam_models"], a["models"])
        self.assertEqual(b["emitter9_alpha"], [30, 30])
        self.assertTrue(self.inspect(slot=g.STOCK)["problems"])

    def test_legacy_layout_only_for_legacy_manifest(self):
        self.files.pop(g.ALT)
        self.files.pop(g.SECOND)
        self.files.pop(g.PRIVATE_SHELL)
        self.files[g.SHELL] = self.files[g.SHELL].replace(g.STOCK.encode(), g.PRIVATE.encode())
        self.files[g.PRIVATE] = pel((150, g.BEAM))
        old = self.inspect("0.9.0")
        self.assertFalse(old["problems"])
        self.assertEqual(old["beam_root"], g.SHELL)
        self.assertEqual(list(old["beam_branches"]), ["ef001"])
        self.assertTrue(self.inspect()["problems"])

    def test_shared_redirect_without_private_root_is_rejected(self):
        self.files[g.SHELL] = self.files.pop(g.PRIVATE_SHELL)
        for version in ("1.0.0", "v1.1-Relink", "2.0.0", "0.9.0"):
            with self.subTest(version=version):
                report = self.inspect(version)
                self.assertTrue(any(g.PRIVATE_SHELL in x for x in report["problems"]))
                self.assertTrue(any("shared shell 13" in x for x in report["problems"]))
                self.assertNotIn("beam_root", report)
                self.assertNotIn("beam_branches", report)

    def test_same_unrelated_edit_to_both_roots_is_rejected(self):
        for name in (g.SHELL, g.PRIVATE_SHELL):
            data = bytearray(self.files[name])
            data[1087] ^= 1
            self.files[name] = bytes(data)
        report = self.inspect()
        self.assertTrue(any("shared shell 13" in x for x in report["problems"]))
        self.assertNotIn("beam_branches", report)

    def test_missing_member(self):
        for name in list(self.files):
            with self.subTest(name=name):
                saved = self.files.pop(name)
                self.assertTrue(self.inspect()["problems"])
                self.files[name] = saved
        self.material = None
        self.assertTrue(self.inspect()["problems"])

    def test_wrong_target(self):
        private = self.files[g.PRIVATE_SHELL]
        cases = [
            (g.SHELL, self.files[g.SHELL].replace(g.STOCK.encode(), g.PRIVATE.encode())),
            (g.SHELL, self.files[g.SHELL].replace(g.PARAMS[2].encode(), g.ALT.encode())),
            (g.PRIVATE_SHELL, private.replace(g.PRIVATE.encode(), g.STOCK.encode())),
            (g.PRIVATE_SHELL, private.replace(g.ALT.encode(), g.PARAMS[2].encode())),
            (g.PRIVATE_SHELL, private[:2188] + g.PRIVATE_SHELL.encode() + b"\0"),
            (g.PRIVATE_SHELL, private[:1087] + b"x" + private[1088:]),
            (g.ALT, self.files[g.PARAMS[2]]), (g.PARAMS[2], self.files[g.ALT]),
            (g.PRIVATE, pel((150, g.SECOND), (151, g.BEAM))),
            (g.PRIVATE, pel((150, g.BEAM), (151, g.SECOND), (151, g.SECOND))),
            (g.PRIVATE, self.files[g.PRIVATE][:-1]),
            (g.STOCK, pel((150, g.BEAM))), (g.SECOND, effect(40)),
            (g.SECOND, effect(30).replace(g.MESH.encode(), b"x"*len(g.MESH))),
            (g.TEXTURE, self.files[g.MESH]),
        ]
        for name, invalid in cases:
            with self.subTest(name=name):
                original, self.files[name] = self.files[name], invalid
                report = self.inspect()
                self.assertTrue(report["problems"])
                self.assertNotIn("beam_branches", report)
                self.files[name] = original
        self.material = self.material.replace(b"805", b"800")
        self.assertTrue(self.inspect()["problems"])

    def test_shell_arc_matches_kind_and_rejects_duplicate(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "enemy.arc"
            for last in (0x496f8f22, 0x4aa69872):
                data = bytearray(struct.pack("<4sHHI", b"ARC\0", 17, 2, 0) + bytes(160))
                for i, kind in enumerate((0x4aa69872, last)):
                    value = self.files[g.SHELL] if kind == 0x4aa69872 else b"FUP\0"
                    blob = zlib.compress(value)
                    struct.pack_into("<64s4I", data, 12+i*80, g.SHELL.encode(), kind,
                                     len(blob), len(value), len(data))
                    data += blob
                path.write_bytes(data)
                selected = g.beam_members()
                if last == 0x4aa69872:
                    with self.assertRaisesRegex(ValueError, "duplicate ARC member"):
                        mh4g.archive(path, 17, payloads=selected)
                else:
                    mh4g.archive(path, 17, payloads=selected)
                    self.assertEqual(selected[g.SHELL, 0x4aa69872], self.files[g.SHELL])
