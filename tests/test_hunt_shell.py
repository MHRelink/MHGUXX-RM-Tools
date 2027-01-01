"""Paired shell 13 runtime observations without GU assets."""
import unittest

from rmtool.hunt_trace import shell_trace


def ready(species):
    return (f"[rm:zz-hunt-observe] hunt t=0 id={species} ev=51 act=515 "
            "hp=8740 a=1 b=0 c=0 d=0")


def instance(actor="0c180060", species=261, branch=1, binding="private"):
    return (f"[rm:black-gravios] shell13 actor={actor} species={species} "
            f"param={branch} binding={binding}")


class ShellTrace(unittest.TestCase):
    start = ["[rm:black-gravios] shell13 ready", ready(261), ready(5)]

    def test_paired_both_branches(self):
        stream = self.start + [instance(), instance("0C190060", 5, 1, "stock"),
                               instance(branch=2), instance()]
        result = shell_trace(stream, ("261/2", "5/1"))
        self.assertEqual(result["instances"], {"261/1": 2, "261/2": 1, "5/1": 1})
        self.assertEqual(result["actors"]["0c190060"], "5")

    def test_reject_mixed_actor_and_fallback(self):
        for line in (instance("0C180060",5,1,"stock"), instance(binding="fallback"),
                     instance("0c190060",5), instance(branch=0), instance("00000000"),
                     "[rm:black-gravios] shell13 release failed"):
            with self.subTest(line=line), self.assertRaises(ValueError):
                shell_trace(self.start + [instance(),line])

    def test_legacy_or_missing_evidence(self):
        self.assertIsNone(shell_trace([ready(261)]))
        with self.assertRaisesRegex(ValueError, "missing shell13"):
            shell_trace(self.start+[instance()], ("261/2",))
        with self.assertRaisesRegex(ValueError, "MODEL_READY"):
            shell_trace(self.start[:1]+[instance()], ("261/1",))
        with self.assertRaisesRegex(ValueError, "malformed"):
            shell_trace([instance()])
