"""Tests for ``rmtool ci init`` (M4 author GitHub Actions workflow generator).

Temp directories live under ``$TMPDIR`` (``.work/tmp`` by default), never
``/tmp``.  The "no git repository" cases either set
``GIT_CEILING_DIRECTORIES`` or rely on the generator treating this tool's
gitignored ``.work/`` scratch tree as "not an author repository" (see
``rmtool.ci``), so tests pass both from a checkout and from an exported copy.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from rmtool import ci

REPO = Path(__file__).resolve().parents[1]
TMP_ROOT = Path(os.environ.get("RMTOOL_TEST_TMP") or os.environ.get("TMPDIR") or (REPO / ".work" / "tmp"))
TMP_ROOT.mkdir(parents=True, exist_ok=True)
HAS_GIT = shutil.which("git") is not None


def _find_bash() -> str | None:
    """Locate Git Bash on Windows (plain ``bash`` may be the WSL stub)."""
    if os.name != "nt":
        return shutil.which("bash")
    candidates: list[Path] = []
    for env_name in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)"):
        base = os.environ.get(env_name)
        if base:
            candidates.append(Path(base) / "Git" / "bin" / "bash.exe")
            candidates.append(Path(base) / "Git" / "usr" / "bin" / "bash.exe")
    git = shutil.which("git")
    if git:
        resolved = Path(git).resolve()
        for parent in (resolved.parent, resolved.parent.parent):
            candidates.append(parent / "bin" / "bash.exe")
            candidates.append(parent / "usr" / "bin" / "bash.exe")
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return None


BASH = _find_bash()

WORKFLOW_REL = Path(".github") / "workflows" / "rm-mod.yml"


def _under_tool_work(path: Path) -> bool:
    try:
        path.resolve().relative_to((REPO / ".work").resolve())
    except (OSError, ValueError):
        return False
    return True


@unittest.skipUnless(HAS_GIT, "git is required for ci init layout tests")
class CiInitTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="rmtool-ci-", dir=str(TMP_ROOT))
        self.tmp = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    # ------------------------------------------------------------------ helpers

    def args(self, **overrides: object) -> SimpleNamespace:
        base: dict[str, object] = {
            "mod": ".",
            "out": None,
            "relink_ref": "master",
            "mod_path": None,
            "force": False,
            "dry_run": False,
            "json": False,
        }
        base.update(overrides)
        return SimpleNamespace(**base)

    def run_ci(self, **overrides: object) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = ci.run(self.args(**overrides))
        return code, out.getvalue(), err.getvalue()

    @contextlib.contextmanager
    def no_git(self):
        """Stop git discovery at TMP_ROOT so temp dirs look like non-repos."""
        with mock.patch.dict(os.environ, {"GIT_CEILING_DIRECTORIES": str(TMP_ROOT.resolve())}):
            yield

    def write_mod(self, directory: Path, mod_id: str = "demo-mod") -> Path:
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "mod.ini").write_text(
            f"[mod]\nid = {mod_id}\nname = Demo Mod\nversion = 1.0.0\nkind = lua\n"
            "api = 1\ngame = 1.4.0\nlua = main.lua\n",
            encoding="utf-8",
        )
        (directory / "main.lua").write_text("-- demo\n", encoding="utf-8")
        return directory

    def git_repo(self, name: str = "repo", *, mod_ini: bool = True, subdir: str | None = None) -> Path:
        repo = self.tmp / name
        repo.mkdir(parents=True)
        proc = subprocess.run(
            ["git", "init", "-q", str(repo)], capture_output=True, encoding="utf-8", errors="replace"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        target = repo / subdir if subdir else repo
        target.mkdir(parents=True, exist_ok=True)
        if mod_ini:
            self.write_mod(target)
        return repo

    def commit_all(self, repo: Path, message: str = "init") -> None:
        for args in (
            ["add", "-A"],
            ["-c", "user.email=ci@example.invalid", "-c", "user.name=CI", "commit", "-qm", message],
        ):
            proc = subprocess.run(
                ["git", "-C", str(repo), *args], capture_output=True, encoding="utf-8", errors="replace"
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)

    # ------------------------------------------------------------------ happy paths

    def test_git_repo_root_writes_workflow_human(self) -> None:
        repo = self.git_repo()
        code, out, err = self.run_ci(mod=str(repo))
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        target = repo / WORKFLOW_REL
        self.assertTrue(target.is_file())
        self.assertEqual(target.read_text(encoding="utf-8"), ci.render_workflow(".", "master"))
        self.assertIn("created ", out)
        self.assertIn("mod path: . (relative to the repository root)", out)
        self.assertIn("Relink ref: master", out)
        self.assertIn("Next steps:", out)
        self.assertIn("git add", out)
        self.assertIn("ubuntu-latest and windows-latest", out)
        self.assertNotIn("Traceback", err)

    def test_json_payload(self) -> None:
        repo = self.git_repo()
        code, out, err = self.run_ci(mod=str(repo), json=True)
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        payload = json.loads(out)
        self.assertEqual(
            set(payload),
            {"tool", "command", "ok", "mode", "path", "mod_path", "workflow", "written", "relink_ref", "sign", "secrets"},
        )
        self.assertEqual(payload["tool"], f"rmtool {ci.__version__}")
        self.assertEqual(payload["command"], "ci")
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["mode"], "init")
        expected = (repo / WORKFLOW_REL).resolve()
        self.assertEqual(payload["path"], str(expected))
        self.assertTrue(Path(payload["path"]).is_absolute())
        self.assertEqual(payload["mod_path"], ".")
        self.assertEqual(payload["written"], True)
        self.assertEqual(payload["relink_ref"], "master")
        self.assertEqual(payload["workflow"], expected.read_text(encoding="utf-8"))
        self.assertEqual(payload["workflow"], ci.render_workflow(".", "master"))
        self.assertIs(payload["sign"], False)
        self.assertEqual(payload["secrets"], [])

    def test_dry_run_prints_yaml_and_writes_nothing(self) -> None:
        repo = self.git_repo()
        target = repo / WORKFLOW_REL

        code, out, err = self.run_ci(mod=str(repo), dry_run=True)
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        self.assertEqual(out, ci.render_workflow(".", "master"))
        self.assertFalse(target.exists())
        self.assertFalse((repo / ".github").exists())

        code, out, err = self.run_ci(mod=str(repo), dry_run=True, json=True)
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertTrue(payload["ok"])
        self.assertFalse(payload["written"])
        self.assertEqual(payload["workflow"], ci.render_workflow(".", "master"))
        self.assertEqual(payload["path"], str(target.resolve()))
        self.assertFalse(target.exists())

        # Dry-run is a preview: an existing workflow is neither refused nor touched.
        target.parent.mkdir(parents=True)
        target.write_text("stale: true\n", encoding="utf-8")
        code, out, err = self.run_ci(mod=str(repo), dry_run=True, json=True)
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertFalse(payload["written"])
        self.assertEqual(payload["workflow"], ci.render_workflow(".", "master"))
        self.assertEqual(target.read_text(encoding="utf-8"), "stale: true\n")

    def test_existing_workflow_refused_and_force_overwrites(self) -> None:
        repo = self.git_repo()
        target = repo / WORKFLOW_REL
        code, _out, err = self.run_ci(mod=str(repo))
        self.assertEqual(code, 0, err)
        self.assertEqual(target.read_text(encoding="utf-8"), ci.render_workflow(".", "master"))

        # Human refusal: exit 2, message on stderr, file untouched.
        code, out, err = self.run_ci(mod=str(repo))
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("workflow already exists", err)
        self.assertIn("--force", err)
        self.assertEqual(target.read_text(encoding="utf-8"), ci.render_workflow(".", "master"))

        # JSON refusal: exit 2, structured error on stdout and message on stderr.
        code, out, err = self.run_ci(mod=str(repo), json=True)
        self.assertEqual(code, 2)
        self.assertIn("workflow already exists", err)
        self.assertIn("--force", err)
        payload = json.loads(out)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["mode"], "init")
        self.assertEqual(payload["written"], False)
        self.assertIsNone(payload["workflow"])
        self.assertIsNone(payload["path"])
        self.assertTrue(payload["errors"])
        self.assertIn("workflow already exists", payload["error"])
        self.assertEqual(target.read_text(encoding="utf-8"), ci.render_workflow(".", "master"))

        # --force overwrites stale content.
        target.write_text("stale: true\n", encoding="utf-8")
        code, out, err = self.run_ci(mod=str(repo), force=True, json=True)
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["written"])
        self.assertEqual(target.read_text(encoding="utf-8"), ci.render_workflow(".", "master"))

    def test_subdir_mod_layout_and_mod_ini_path(self) -> None:
        repo = self.git_repo(subdir="mods/my-mod")
        mod = repo / "mods" / "my-mod"
        code, out, err = self.run_ci(mod=str(mod), json=True)
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertEqual(payload["mod_path"], "mods/my-mod")
        self.assertEqual(payload["path"], str((repo / WORKFLOW_REL).resolve()))
        self.assertIn('MOD_PATH: "mods/my-mod"', payload["workflow"])
        self.assertTrue((repo / WORKFLOW_REL).is_file())

        # Passing the mod.ini path is accepted and resolves to its directory.
        code, out, err = self.run_ci(mod=str(mod / "mod.ini"), out="nested/wf.yml", json=True)
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertEqual(payload["mod_path"], "mods/my-mod")
        self.assertEqual(payload["path"], str((repo / "nested" / "wf.yml").resolve()))
        self.assertTrue((repo / "nested" / "wf.yml").is_file())
        self.assertIn('MOD_PATH: "mods/my-mod"', payload["workflow"])

    def test_mod_ini_required_without_override(self) -> None:
        repo = self.git_repo(mod_ini=False)
        code, out, err = self.run_ci(mod=str(repo))
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("no mod.ini found", err)
        self.assertIn("--mod-path", err)
        self.assertFalse((repo / ".github").exists())

        code, out, err = self.run_ci(mod=str(repo), json=True)
        self.assertEqual(code, 2)
        payload = json.loads(out)
        self.assertFalse(payload["ok"])
        self.assertIn("no mod.ini found", payload["error"])
        self.assertFalse((repo / ".github").exists())

        # --mod-path overrides the mod.ini requirement and the derived relative path.
        code, out, err = self.run_ci(mod=str(repo), mod_path="mods/demo", json=True)
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertEqual(payload["mod_path"], "mods/demo")
        self.assertEqual(payload["path"], str((repo / WORKFLOW_REL).resolve()))
        self.assertIn('MOD_PATH: "mods/demo"', payload["workflow"])
        self.assertTrue((repo / WORKFLOW_REL).is_file())

    # ------------------------------------------------------------------ no-git fallback

    def test_no_git_requires_mod_path_or_override(self) -> None:
        plain = self.write_mod(self.tmp / "plain")
        with self.no_git():
            code, out, err = self.run_ci(mod=str(plain), json=True)
            self.assertEqual(code, 2)
            self.assertIn("not inside a git repository", err)
            self.assertIn("--mod-path", err)
            payload = json.loads(out)
            self.assertFalse(payload["ok"])
            self.assertIn("not inside a git repository", payload["error"])
            self.assertTrue(payload["errors"])
            self.assertFalse((plain / ".github").exists())

            # --mod-path enables the no-git fallback; default output goes under MOD_DIR.
            code, out, err = self.run_ci(mod=str(plain), mod_path=".", json=True)
            self.assertEqual(code, 0, err)
            payload = json.loads(out)
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["mod_path"], ".")
            self.assertEqual(payload["path"], str((plain / WORKFLOW_REL).resolve()))
            self.assertTrue((plain / WORKFLOW_REL).is_file())

            # Relative --out also resolves against MOD_DIR outside git; backslashes are normalised.
            code, out, err = self.run_ci(
                mod=str(plain), mod_path="mods\\demo", out="custom/wf.yml", force=True, json=True
            )
            self.assertEqual(code, 0, err)
            payload = json.loads(out)
            self.assertEqual(payload["mod_path"], "mods/demo")
            self.assertEqual(payload["path"], str((plain / "custom" / "wf.yml").resolve()))
            self.assertEqual((plain / "custom" / "wf.yml").read_text(encoding="utf-8"), payload["workflow"])
            self.assertIn('MOD_PATH: "mods/demo"', payload["workflow"])

        # --mod-path works on a directory without mod.ini too (explicit override wins).
        plain2 = self.tmp / "plain-no-ini"
        plain2.mkdir()
        with self.no_git():
            code, out, err = self.run_ci(mod=str(plain2), mod_path="mods/other", json=True)
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertEqual(payload["mod_path"], "mods/other")
        self.assertTrue((plain2 / WORKFLOW_REL).is_file())

    def test_scratch_under_tool_work_is_not_an_author_repo(self) -> None:
        if not _under_tool_work(self.tmp):
            self.skipTest("RMTOOL_TEST_TMP is outside the tool's .work/ scratch tree")
        # No GIT_CEILING_DIRECTORIES here: the generator itself must ignore the
        # enclosing RM-Tools checkout for gitignored .work/ scratch directories.
        plain = self.write_mod(self.tmp / "scratch-mod")
        code, out, err = self.run_ci(mod=str(plain), json=True)
        self.assertEqual(code, 2)
        self.assertIn("not inside a git repository", err)
        payload = json.loads(out)
        self.assertFalse(payload["ok"])
        self.assertFalse((plain / ".github").exists())
        self.assertFalse((REPO / WORKFLOW_REL).exists(), "must never write into the RM-Tools repository")

    # ------------------------------------------------------------------ validation

    def test_mod_path_normalization_and_validation(self) -> None:
        repo = self.git_repo()
        target = repo / WORKFLOW_REL
        invalid_out = self.tmp / "invalid-out"
        invalid_out.mkdir()

        # Valid forms normalise to a clean POSIX relative path.
        code, out, err = self.run_ci(mod=str(repo), mod_path="mods\\my-mod", json=True)
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["mod_path"], "mods/my-mod")
        code, out, err = self.run_ci(mod=str(repo), mod_path="./mods//my-mod/", force=True, json=True)
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["mod_path"], "mods/my-mod")
        code, out, err = self.run_ci(mod=str(repo), mod_path=".", force=True, json=True)
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["mod_path"], ".")
        self.assertTrue(target.is_file())

        invalid = [
            "/abs/path",
            "C:\\abs\\path",
            "..",
            "mods/../evil",
            "",
            "${{ github.token }}",
            "bad\nname",
            "bad\x00name",
        ]
        for index, bad in enumerate(invalid):
            out_path = invalid_out / f"wf-{index}.yml"
            code, out, err = self.run_ci(
                mod=str(repo), mod_path=bad, out=str(out_path), force=True, json=True
            )
            self.assertEqual(code, 2, (bad, out, err))
            self.assertIn("error:", err)
            self.assertNotIn("Traceback", err)
            payload = json.loads(out)
            self.assertFalse(payload["ok"], bad)
            self.assertTrue(payload["errors"], bad)
            self.assertIn("--mod-path", payload["error"], bad)
            self.assertFalse(out_path.exists(), bad)
        self.assertEqual(list(invalid_out.iterdir()), [])

    def test_relink_ref_validation_and_workflow_value(self) -> None:
        repo = self.git_repo()
        target = repo / WORKFLOW_REL
        code, out, err = self.run_ci(mod=str(repo), relink_ref="v1.2.3", json=True)
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertEqual(payload["relink_ref"], "v1.2.3")
        self.assertIn('RELINK_REF: "v1.2.3"', payload["workflow"])
        self.assertIn('--branch "$RELINK_REF"', payload["workflow"])
        self.assertEqual(target.read_text(encoding="utf-8"), payload["workflow"])

        # A commit sha is accepted as a ref too.
        code, out, err = self.run_ci(mod=str(repo), relink_ref="abc1234", force=True, json=True)
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["relink_ref"], "abc1234")
        self.assertIn('RELINK_REF: "abc1234"', target.read_text(encoding="utf-8"))

        invalid_out = self.tmp / "bad-ref-out"
        invalid_out.mkdir()
        for index, bad in enumerate(["", "bad ref", "--evil", "a..b", "${{ x }}", "a;b", "x\ny"]):
            out_path = invalid_out / f"wf-{index}.yml"
            code, out, err = self.run_ci(
                mod=str(repo), relink_ref=bad, out=str(out_path), force=True, json=True
            )
            self.assertEqual(code, 2, (bad, out, err))
            self.assertIn("error:", err)
            self.assertNotIn("Traceback", err)
            payload = json.loads(out)
            self.assertFalse(payload["ok"], bad)
            self.assertIn("--relink-ref", payload["error"], bad)
            self.assertFalse(out_path.exists(), bad)
        self.assertEqual(list(invalid_out.iterdir()), [])

    def test_out_resolution_and_errors(self) -> None:
        repo = self.git_repo()

        # Relative --out resolves against the repo root even when MOD_DIR is a subdir.
        sub = self.write_mod(repo / "mods" / "sub")
        code, out, err = self.run_ci(mod=str(sub), out="ci/custom.yml", json=True)
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertEqual(payload["path"], str((repo / "ci" / "custom.yml").resolve()))
        self.assertTrue((repo / "ci" / "custom.yml").is_file())

        # Absolute --out works anywhere (here: next to the repo).
        outside = self.tmp / "outside" / "wf.yml"
        code, out, err = self.run_ci(mod=str(sub), out=str(outside), json=True)
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["path"], str(outside.resolve()))
        self.assertTrue(outside.is_file())

        # --out pointing at an existing directory is fatal.
        dir_out = self.tmp / "out-dir"
        dir_out.mkdir()
        code, out, err = self.run_ci(mod=str(sub), out=str(dir_out), json=True)
        self.assertEqual(code, 2)
        self.assertIn("--out is a directory", err)
        self.assertFalse(json.loads(out)["ok"])

        # Empty --out is fatal.
        code, out, err = self.run_ci(mod=str(sub), out="")
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("--out must name a file", err)

        # Parent path is a regular file: clear write error, exit 2, no traceback.
        blocker = self.tmp / "blocker"
        blocker.write_text("not a directory", encoding="utf-8")
        code, out, err = self.run_ci(mod=str(sub), out=str(blocker / "wf.yml"), json=True)
        self.assertEqual(code, 2)
        self.assertIn("cannot write workflow", err)
        self.assertNotIn("Traceback", err)
        self.assertFalse(json.loads(out)["ok"])

    # ------------------------------------------------------------------ workflow content

    def test_workflow_yaml_content_and_self_containment(self) -> None:
        repo = self.git_repo(subdir="mods/demo")
        code, out, err = self.run_ci(mod=str(repo / "mods" / "demo"), json=True)
        self.assertEqual(code, 0, err)
        workflow = json.loads(out)["workflow"]

        # Triggers, matrix and toolchain.
        for needle in (
            "\non:\n  push:\n  pull_request:\n  workflow_dispatch:\n",
            "os: [ubuntu-latest, windows-latest]",
            "runs-on: ${{ matrix.os }}",
            "uses: actions/checkout@v4",
            "uses: actions/setup-python@v5",
            'python-version: "3.12"',
        ):
            self.assertIn(needle, workflow)

        # Clone of the public Relink SDK (no private RM-Tools checkout).
        self.assertIn("https://github.com/MHRelink/MHGUXX-Relink.git", workflow)
        self.assertIn("git clone --depth 1 --branch \"$RELINK_REF\" \"$RELINK_URL\" \"$RELINK_DIR\"", workflow)
        self.assertIn('RELINK_URL: "https://github.com/MHRelink/MHGUXX-Relink.git"', workflow)
        self.assertIn('RELINK_REF: "master"', workflow)
        self.assertIn('RELINK_DIR: "${{ runner.temp }}/MHGUXX-Relink"', workflow)
        self.assertIn('MOD_PATH: "mods/demo"', workflow)

        # Check, audit, pack + verify and artifact upload.
        self.assertIn("name: Prepare mod for the SDK tools", workflow)
        self.assertIn('MOD_PATH="$(cat .rm-ci/mod-path)"', workflow)
        self.assertIn('git archive HEAD | tar -x -C "$STAGED_MOD"', workflow)
        self.assertIn('if [ "$MOD_PATH" = "." ]; then', workflow)
        self.assertIn('rmod_check.py" "$MOD_PATH"', workflow)
        self.assertIn('rmod_audit.py" "$MOD_PATH"', workflow)
        self.assertIn('rmod_pack.py" pack "$MOD_PATH" -o "$ARTIFACT_DIR/rm-mod-${{ matrix.os }}.rmod"', workflow)
        self.assertIn('rmod_pack.py" verify "$ARTIFACT_DIR/rm-mod-${{ matrix.os }}.rmod"', workflow)
        self.assertIn("uses: actions/upload-artifact@v4", workflow)
        self.assertIn("name: rm-mod-${{ matrix.os }}", workflow)
        self.assertIn("path: dist/*.rmod", workflow)
        self.assertIn("if-no-files-found: error", workflow)

        # Active (non-comment) lines never reference secrets, signing keys or rmtool.
        active = "\n".join(
            line for line in workflow.splitlines() if line.strip() and not line.lstrip().startswith("#")
        )
        # Every run step pins shell: bash (Linux + Windows use Git Bash).
        self.assertEqual(
            active.count("shell: bash"),
            6,
            "clone + prepare + check + audit + pack + verify must use bash",
        )
        for forbidden in ("secrets.", "--ed25519-key", "--ed25519-pub", "rmtool", "RM-Tools", "-m rmtool", "pip install"):
            self.assertNotIn(forbidden, active, forbidden)
        self.assertIn("rmod_check.py", active)

        # Optional signing is documented as a commented block only.
        comments = "\n".join(line for line in workflow.splitlines() if line.lstrip().startswith("#"))
        self.assertIn("--ed25519-key", comments)
        self.assertIn("keygen", comments)
        self.assertIn("secret", comments.lower())
        self.assertIn("secrets.RM_SIGNING_KEY", comments)
        self.assertIn("--ed25519-pub", comments)
        # Signing needs the `cryptography` package on the runner; the commented
        # pip step keeps the optional signing recipe actually usable.
        self.assertIn("python -m pip install --disable-pip-version-check cryptography", comments)

        # YAML validity (PyYAML is optional; the repository itself is stdlib-only).
        try:
            import yaml  # type: ignore
        except ImportError:
            yaml = None  # type: ignore[assignment]
        if yaml is not None:
            parsed = yaml.safe_load(workflow)
            self.assertIsInstance(parsed, dict)
            triggers = parsed.get("on", parsed.get(True))
            self.assertEqual(set(triggers), {"push", "pull_request", "workflow_dispatch"})
            self.assertEqual(parsed["permissions"], {"contents": "read"})
            job = parsed["jobs"]["rm-mod"]
            self.assertEqual(job["runs-on"], "${{ matrix.os }}")
            self.assertEqual(job["strategy"]["matrix"]["os"], ["ubuntu-latest", "windows-latest"])
            self.assertEqual(job["env"]["MOD_PATH"], "mods/demo")
            self.assertEqual(job["env"]["RELINK_REF"], "master")
            self.assertEqual(job["env"]["PYTHONUTF8"], "1")
            # runner.* is not a valid job-level env context (it made the whole
            # workflow invalid on GitHub); RELINK_DIR belongs to the steps.
            self.assertNotIn("RELINK_DIR", job["env"])
            self.assertEqual(
                job["env"],
                {
                    "PYTHONUTF8": "1",
                    "RELINK_URL": ci.RELINK_URL,
                    "RELINK_REF": "master",
                    "MOD_PATH": "mods/demo",
                    "ARTIFACT_DIR": "dist",
                },
            )
            steps = job["steps"]
            uses = [step["uses"] for step in steps if "uses" in step]
            self.assertEqual(
                uses,
                ["actions/checkout@v4", "actions/setup-python@v5", "actions/upload-artifact@v4"],
            )
            relink_steps = {
                "Clone public MHGUXX-Relink SDK",
                "Check mod (rmod_check)",
                "Audit mod (rmod_audit)",
                "Pack mod (rmod_pack)",
                "Verify archive (rmod_pack)",
            }
            step_envs = {step["name"]: step.get("env", {}) for step in steps}
            self.assertEqual({name for name, env in step_envs.items() if env}, relink_steps)
            for name in relink_steps:
                self.assertEqual(
                    step_envs[name], {"RELINK_DIR": "${{ runner.temp }}/MHGUXX-Relink"}, name
                )
            for step in steps:
                if "run" in step:
                    self.assertEqual(step.get("shell"), "bash", step.get("name"))
            run_text = "\n".join(step["run"] for step in steps if "run" in step)
            for command in ("rmod_check.py", "rmod_audit.py", "rmod_pack.py", "git clone --depth 1", "git archive HEAD"):
                self.assertIn(command, run_text)
            self.assertIn('"$MOD_PATH"', run_text)
            self.assertIn('"$MOD_PATH"', run_text)
            self.assertNotIn("--ed25519-key", run_text)
            self.assertNotIn("secrets.", run_text)

    def test_relink_dir_is_step_level_env_only(self) -> None:
        """runner.* expressions are only valid in step env, never in job env.

        The first real GitHub Actions run failed with "Unrecognized named-value:
        'runner'" because RELINK_DIR used runner.temp in the job-level env block.
        """
        workflow = ci.render_workflow(".", "master")
        job_env_block = workflow.split("    env:\n", 1)[1].split("    steps:\n", 1)[0]
        self.assertNotIn("${{", job_env_block)
        self.assertNotIn("runner.", job_env_block)
        self.assertNotIn("RELINK_DIR", job_env_block)
        self.assertEqual(
            [line.strip() for line in job_env_block.splitlines() if line.strip()],
            [
                'PYTHONUTF8: "1"',
                f'RELINK_URL: "{ci.RELINK_URL}"',
                'RELINK_REF: "master"',
                'MOD_PATH: "."',
                'ARTIFACT_DIR: "dist"',
            ],
        )

        # Every active runner.* reference is the step-level RELINK_DIR env line.
        active_runner = [
            line.strip()
            for line in workflow.splitlines()
            if "runner." in line and not line.lstrip().startswith("#")
        ]
        expected = 'RELINK_DIR: "${{ runner.temp }}/MHGUXX-Relink"'
        self.assertEqual(active_runner, [expected] * 5)

        sections = workflow.split("    steps:\n", 1)[1].split("      - name: ")[1:]
        steps = {section.split("\n", 1)[0]: section for section in sections}
        needs_relink = (
            "Clone public MHGUXX-Relink SDK",
            "Check mod (rmod_check)",
            "Audit mod (rmod_audit)",
            "Pack mod (rmod_pack)",
            "Verify archive (rmod_pack)",
        )
        for name in needs_relink:
            self.assertIn(
                f'        env:\n          RELINK_DIR: "${{{{ runner.temp }}}}/MHGUXX-Relink"\n',
                steps[name],
                name,
            )
        self.assertNotIn("RELINK_DIR", steps["Prepare mod for the SDK tools"])

        # The commented optional signing step carries the same step-level env so
        # uncommenting it works without re-introducing the job-env bug.
        comments = "\n".join(line for line in workflow.splitlines() if line.lstrip().startswith("#"))
        self.assertIn(f"#     {expected}", comments)

    def test_workflow_with_spaces_and_unicode_mod_path(self) -> None:
        repo = self.git_repo(subdir="mods/my mod 演示")
        mod = repo / "mods" / "my mod 演示"
        code, out, err = self.run_ci(mod=str(mod), json=True)
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertEqual(payload["mod_path"], "mods/my mod 演示")
        self.assertIn('MOD_PATH: "mods/my mod 演示"', payload["workflow"])
        self.assertIn('"$MOD_PATH"', payload["workflow"])
        target = repo / WORKFLOW_REL
        self.assertEqual(target.read_text(encoding="utf-8"), payload["workflow"])
        try:
            import yaml  # type: ignore
        except ImportError:
            yaml = None  # type: ignore[assignment]
        if yaml is not None:
            parsed = yaml.safe_load(payload["workflow"])
            job = parsed["jobs"]["rm-mod"]
            self.assertEqual(job["env"]["MOD_PATH"], "mods/my mod 演示")
            run_text = "\n".join(step["run"] for step in job["steps"] if "run" in step)
            self.assertIn('"$MOD_PATH"', run_text)
            self.assertIn('"$MOD_PATH"', run_text)

    @unittest.skipUnless(BASH, "Git Bash is required to execute the staging step")
    def test_root_mod_staging_step(self) -> None:
        """The generated prepare step stages a root mod so rmod_check/pack see a clean folder."""
        repo = self.git_repo()
        (repo / "mod.ini").write_text(
            "[mod]\nid = ci-root # inline comment\nname = CI Root\nversion = 1.0.0\n"
            "kind = lua\napi = 1\ngame = 1.4.0\nlua = main.lua\n",
            encoding="utf-8",
        )
        (repo / "main.lua").write_text("-- root mod\n", encoding="utf-8")
        # Tracked repository/CI plumbing that must never reach the packed archive.
        (repo / ".github" / "workflows").mkdir(parents=True)
        (repo / ".github" / "workflows" / "rm-mod.yml").write_text("name: RM mod checks\n", encoding="utf-8")
        (repo / ".gitignore").write_text("dist/\n.rm-ci/\n", encoding="utf-8")
        (repo / ".gitattributes").write_text("*.lua text eol=lf\n", encoding="utf-8")
        (repo / "dist").mkdir()
        (repo / "dist" / "old.rmod").write_bytes(b"old archive")
        (repo / "README.md").write_text("tracked readme\n", encoding="utf-8")
        (repo / "locales").mkdir()
        (repo / "locales" / "en.ini").write_text("[mod]\nname = CI Root\n", encoding="utf-8")
        self.commit_all(repo)

        # Write the preview to a scratch file so the tracked .github/workflows/rm-mod.yml
        # fixture stays in place for the staging assertions.
        code, out, err = self.run_ci(mod=str(repo), out="ci-generated.yml", json=True)
        self.assertEqual(code, 0, err)
        workflow = json.loads(out)["workflow"]
        self.assertIn("name: Prepare mod for the SDK tools", workflow)
        self.assertIn("git archive HEAD | tar -x -C \"$STAGED_MOD\"", workflow)
        self.assertIn('rm -rf "$STAGED_MOD/.git" "$STAGED_MOD/.github"', workflow)

        def run_prepare(
            mod_path: str, script: str = ci.PREPARE_MOD_SCRIPT
        ) -> subprocess.CompletedProcess[str]:
            env = os.environ.copy()
            env.update({"MOD_PATH": mod_path, "PYTHONUTF8": "1"})
            return subprocess.run(
                [BASH, "-c", script],
                cwd=str(repo),
                env=env,
                capture_output=True,
                encoding="utf-8",
                errors="replace",
            )

        def assert_clean_staging() -> None:
            self.assertEqual((repo / ".rm-ci" / "mod-path").read_text(encoding="utf-8"), ".rm-ci/ci-root")
            staged = repo / ".rm-ci" / "ci-root"
            for keep in ("mod.ini", "main.lua", "locales/en.ini", "README.md"):
                self.assertTrue((staged / keep).is_file(), keep)
            # Git/CI plumbing and build output must not reach rmod_pack.
            for gone in (".git", ".github", ".gitignore", ".gitattributes", "dist", "README-untracked.md"):
                self.assertFalse((staged / gone).exists(), gone)

        # Root mod: tracked files are staged under .rm-ci/<id>; untracked files
        # (and .git/dist/.github plumbing) are not copied.
        (repo / "README-untracked.md").write_text("untracked after commit\n", encoding="utf-8")
        proc = run_prepare(".")
        self.assertEqual(proc.returncode, 0, f"stdout={proc.stdout!r} stderr={proc.stderr!r}")
        self.assertTrue(
            "staged root mod with git archive + tar: .rm-ci/ci-root" in proc.stdout
            or "staged root mod with git ls-files fallback: .rm-ci/ci-root" in proc.stdout,
            proc.stdout,
        )
        assert_clean_staging()
        self.assertFalse((repo / ".rm-ci" / ".." / "escaped").exists())

        # Force the git ls-files fallback branch (used where Git Bash tar cannot
        # extract the pipe) and verify it stages + prunes identically.
        fallback_script = ci.PREPARE_MOD_SCRIPT.replace(
            'if git archive HEAD | tar -x -C "$STAGED_MOD" 2>/dev/null; then',
            "if false; then",
        )
        self.assertNotEqual(fallback_script, ci.PREPARE_MOD_SCRIPT)
        proc = run_prepare(".", fallback_script)
        self.assertEqual(proc.returncode, 0, f"stdout={proc.stdout!r} stderr={proc.stderr!r}")
        self.assertIn("staged root mod with git ls-files fallback: .rm-ci/ci-root", proc.stdout)
        assert_clean_staging()

    @unittest.skipUnless(BASH, "Git Bash is required to execute the staging step")
    def test_staging_subdir_path_and_invalid_mod_id(self) -> None:
        repo = self.git_repo()
        (repo / "mod.ini").write_text(
            "[mod]\nid = ci-root\nname = CI Root\nversion = 1.0.0\n"
            "kind = lua\napi = 1\ngame = 1.4.0\nlua = main.lua\n",
            encoding="utf-8",
        )
        (repo / "main.lua").write_text("-- root mod\n", encoding="utf-8")
        self.commit_all(repo)

        def run_prepare(mod_path: str, cwd: Path = repo) -> subprocess.CompletedProcess[str]:
            env = os.environ.copy()
            env.update({"MOD_PATH": mod_path, "PYTHONUTF8": "1"})
            return subprocess.run(
                [BASH, "-c", ci.PREPARE_MOD_SCRIPT],
                cwd=str(cwd),
                env=env,
                capture_output=True,
                encoding="utf-8",
                errors="replace",
            )

        # Subdirectory mod: the repository-relative path is used directly, no copy.
        proc = run_prepare("mods/sub")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual((repo / ".rm-ci" / "mod-path").read_text(encoding="utf-8"), "mods/sub")
        self.assertFalse((repo / "mods" / "sub").exists())

        # Unsafe ids are rejected before staging.
        bad = self.tmp / "bad-id-repo"
        bad.mkdir()
        proc = subprocess.run(
            ["git", "init", "-q", str(bad)], capture_output=True, encoding="utf-8", errors="replace"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        (bad / "mod.ini").write_text("[mod]\nid = ..\nname = Bad\nversion = 1.0.0\nkind = lua\napi = 1\ngame = 1.4.0\nlua = main.lua\n", encoding="utf-8")
        (bad / "main.lua").write_text("-- bad\n", encoding="utf-8")
        proc = run_prepare(".", cwd=bad)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("invalid mod id", proc.stderr)
        self.assertFalse((bad / "mod.ini").is_dir())

    def test_workflow_is_deterministic_and_repo_independent(self) -> None:
        repo1 = self.git_repo("repo-one")
        repo2 = self.git_repo("repo-two")
        code1, out1, err1 = self.run_ci(mod=str(repo1), json=True)
        code2, out2, err2 = self.run_ci(mod=str(repo2), json=True)
        self.assertEqual(code1, 0, err1)
        self.assertEqual(code2, 0, err2)
        payload1 = json.loads(out1)
        payload2 = json.loads(out2)
        self.assertEqual(payload1["workflow"], payload2["workflow"])
        self.assertEqual(payload1["workflow"], ci.render_workflow(".", "master"))
        # The repo name/path must not leak into the workflow.
        self.assertNotIn("repo-one", payload1["workflow"])
        self.assertNotIn(str(self.tmp), payload1["workflow"])

        # --force re-run is byte-identical.
        target = repo1 / WORKFLOW_REL
        before = target.read_bytes()
        code, _out, err = self.run_ci(mod=str(repo1), force=True, json=True)
        self.assertEqual(code, 0, err)
        self.assertEqual(target.read_bytes(), before)

    def test_ci_help_and_render_api(self) -> None:
        self.assertEqual(ci.DEFAULT_RELINK_REF, "master")
        self.assertEqual(ci.RELINK_URL, "https://github.com/MHRelink/MHGUXX-Relink.git")
        self.assertNotIn("RM-Tools", ci.render_workflow(".", "master"))
        # render_workflow does not mutate its inputs and is pure.
        first = ci.render_workflow("mods/a", "master")
        second = ci.render_workflow("mods/a", "master")
        self.assertEqual(first, second)
        self.assertIn('MOD_PATH: "mods/a"', first)

    # ------------------------------------------------------------------ signed workflow (--sign)

    def _signed_workflow(self) -> tuple[dict, str]:
        repo = self.git_repo(subdir="mods/demo")
        code, out, err = self.run_ci(mod=str(repo / "mods" / "demo"), sign=True, json=True)
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertEqual(payload["workflow"], (repo / WORKFLOW_REL).read_text(encoding="utf-8"))
        return payload, payload["workflow"]

    def test_sign_workflow_yaml_content_and_secrets(self) -> None:
        payload, workflow = self._signed_workflow()
        self.assertIs(payload["sign"], True)
        self.assertEqual(payload["secrets"], [ci.SIGN_SECRET_KEY, ci.SIGN_SECRET_PUB])
        self.assertEqual(payload["mod_path"], "mods/demo")
        self.assertEqual(workflow, ci.render_workflow("mods/demo", "master", sign=True))
        # Default (unsigned) output stays secret-free and is a different workflow.
        default = ci.render_workflow("mods/demo", "master")
        self.assertNotIn(ci.SIGN_SECRET_KEY, default)
        self.assertNotIn(ci.SIGN_SECRET_PUB, default)
        self.assertNotIn("--ed25519-key", "\n".join(
            line for line in default.splitlines() if line.strip() and not line.lstrip().startswith("#")
        ))

        # Shared parts (triggers/matrix/clone/prepare/check/audit/upload) stay intact.
        for needle in (
            "\non:\n  push:\n  pull_request:\n  workflow_dispatch:\n",
            "os: [ubuntu-latest, windows-latest]",
            "git clone --depth 1 --branch \"$RELINK_REF\" \"$RELINK_URL\" \"$RELINK_DIR\"",
            "name: Prepare mod for the SDK tools",
            'rmod_check.py" "$MOD_PATH"',
            'rmod_audit.py" "$MOD_PATH"',
            "uses: actions/upload-artifact@v4",
            "path: dist/*.rmod",
            "if-no-files-found: error",
            'MOD_PATH: "mods/demo"',
        ):
            self.assertIn(needle, workflow, needle)

        # Secrets are read only via the two documented base64 PEM secret names.
        self.assertIn(f"      {ci.SIGN_SECRET_KEY}: ${{{{ secrets.{ci.SIGN_SECRET_KEY} }}}}", workflow)
        self.assertIn(f"      {ci.SIGN_SECRET_PUB}: ${{{{ secrets.{ci.SIGN_SECRET_PUB} }}}}", workflow)
        self.assertIn("RM_SIGNING_KEY_B64", workflow)
        self.assertIn("RM_PUBLIC_KEY_B64", workflow)

        # Executable signing/verification steps (no longer commented out).
        for needle in (
            "name: Pack mod (rmod_pack, unsigned fallback without signing secrets)",
            "name: Install signing dependency (Ed25519)",
            "name: Pack and sign mod (rmod_pack, Ed25519)",
            "name: Verify archive (rmod_pack, unsigned fallback without signing secrets)",
            "name: Verify signed archive (rmod_pack, Ed25519)",
            "if: env.RM_SIGNING_KEY_B64 == ''",
            "if: env.RM_SIGNING_KEY_B64 != ''",
            "python -m pip install --disable-pip-version-check cryptography",
            "base64.b64decode(os.environ['RM_SIGNING_KEY_B64'])",
            "base64.b64decode(os.environ['RM_PUBLIC_KEY_B64'])",
            '--ed25519-key "$RUNNER_TEMP/rm_signing.key"',
            '--ed25519-pub "$RUNNER_TEMP/rm_signing.pub"',
            'rm -f "$RUNNER_TEMP/rm_signing.key"',
            'rm -f "$RUNNER_TEMP/rm_signing.pub"',
            "RM_SIGNING_KEY_B64 is set but RM_PUBLIC_KEY_B64 is empty",
            "RM_PUBLIC_KEY_B64 is set but RM_SIGNING_KEY_B64 is empty",
            'echo "::warning title=RM signing not configured::',
            "packing an UNSIGNED archive",
        ):
            self.assertIn(needle, workflow, needle)

        # Secret hygiene: active workflow references secrets only in job env; no key material,
        # no old un-suffixed secret names, no committed private-key path, no rmtool dependency.
        active = "\n".join(line for line in workflow.splitlines() if line.strip() and not line.lstrip().startswith("#"))
        self.assertEqual(active.count("secrets."), 2, active.count("secrets."))
        self.assertNotIn("secrets.RM_SIGNING_KEY }}", workflow)
        self.assertNotIn("secrets.RM_PUBLIC_KEY }}", workflow)
        self.assertNotIn("BEGIN PRIVATE KEY", workflow)
        self.assertNotIn("BEGIN PUBLIC KEY", workflow)
        self.assertNotIn("ed25519.key", workflow)
        self.assertNotIn("rmtool", active)
        self.assertNotIn("RM-Tools", active)
        self.assertNotIn("-m rmtool", active)
        self.assertNotIn("pull_request_target", workflow)

        # Every run step pins bash (Linux + Windows use Git Bash).
        self.assertEqual(active.count("shell: bash"), 9, active.count("shell: bash"))

        # YAML validity + structured step assertions (PyYAML is optional).
        try:
            import yaml  # type: ignore
        except ImportError:
            yaml = None  # type: ignore[assignment]
        if yaml is not None:
            parsed = yaml.safe_load(workflow)
            job = parsed["jobs"]["rm-mod"]
            self.assertEqual(job["env"][ci.SIGN_SECRET_KEY], f"${{{{ secrets.{ci.SIGN_SECRET_KEY} }}}}")
            self.assertEqual(job["env"][ci.SIGN_SECRET_PUB], f"${{{{ secrets.{ci.SIGN_SECRET_PUB} }}}}")
            steps = {step["name"]: step for step in job["steps"]}
            self.assertEqual(
                steps["Pack mod (rmod_pack, unsigned fallback without signing secrets)"]["if"],
                "env.RM_SIGNING_KEY_B64 == ''",
            )
            self.assertEqual(steps["Install signing dependency (Ed25519)"]["if"], "env.RM_SIGNING_KEY_B64 != ''")
            self.assertEqual(steps["Pack and sign mod (rmod_pack, Ed25519)"]["if"], "env.RM_SIGNING_KEY_B64 != ''")
            self.assertEqual(steps["Verify signed archive (rmod_pack, Ed25519)"]["if"], "env.RM_SIGNING_KEY_B64 != ''")
            for name in (
                "Clone public MHGUXX-Relink SDK",
                "Check mod (rmod_check)",
                "Audit mod (rmod_audit)",
                "Pack mod (rmod_pack, unsigned fallback without signing secrets)",
                "Pack and sign mod (rmod_pack, Ed25519)",
                "Verify archive (rmod_pack, unsigned fallback without signing secrets)",
                "Verify signed archive (rmod_pack, Ed25519)",
            ):
                self.assertEqual(
                    steps[name].get("env", {}).get("RELINK_DIR"),
                    "${{ runner.temp }}/MHGUXX-Relink",
                    name,
                )
            for name in ("Check out the mod repository", "Set up Python 3.12", "Upload archive"):
                self.assertNotIn("run", steps[name])
            for step in job["steps"]:
                if "run" in step:
                    self.assertEqual(step.get("shell"), "bash", step.get("name"))

    def test_sign_workflow_unsigned_fallback_warns(self) -> None:
        """No signing secrets must surface an explicit Actions warning, not a silent fallback."""
        workflow = ci.render_workflow("mods/demo", "master", sign=True)
        try:
            import yaml  # type: ignore
        except ImportError:
            yaml = None  # type: ignore[assignment]
        if yaml is not None:
            job = yaml.safe_load(workflow)["jobs"]["rm-mod"]
            steps = {step["name"]: step for step in job["steps"]}
            unsigned = steps["Pack mod (rmod_pack, unsigned fallback without signing secrets)"]["run"]
            signed = steps["Pack and sign mod (rmod_pack, Ed25519)"]["run"]
        else:
            unsigned = workflow
            signed = ""
        self.assertIn('echo "::warning title=RM signing not configured::', unsigned)
        self.assertIn("packing an UNSIGNED archive", unsigned)
        self.assertIn("::error title=RM signing misconfigured::", unsigned)
        self.assertNotIn("::warning title=RM signing not configured::", signed)
        # The warning is emitted only when the public key is also absent (private absent is
        # already guaranteed by the step condition), after the misconfiguration error check.
        self.assertLess(
            unsigned.index("::error title=RM signing misconfigured::"),
            unsigned.index("::warning title=RM signing not configured::"),
        )
        self.assertIn("::warning title=RM signing not configured::", workflow)

    def test_sign_workflow_dry_run_deterministic_and_independent(self) -> None:
        repo1 = self.git_repo("signed-one", subdir="mods/demo")
        repo2 = self.git_repo("signed-two", subdir="mods/demo")
        target = repo1 / WORKFLOW_REL
        code, out, err = self.run_ci(mod=str(repo1 / "mods" / "demo"), sign=True, dry_run=True, json=True)
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertTrue(payload["ok"])
        self.assertIs(payload["sign"], True)
        self.assertIs(payload["written"], False)
        self.assertFalse(target.exists())
        self.assertIn("--ed25519-key", payload["workflow"])
        # dry-run YAML output (non-JSON) is the signed workflow, prints only.
        code, out, err = self.run_ci(mod=str(repo2 / "mods" / "demo"), sign=True, dry_run=True)
        self.assertEqual(code, 0, err)
        self.assertEqual(out, payload["workflow"])
        self.assertEqual(err, "")
        self.assertFalse((repo2 / WORKFLOW_REL).exists())
        # Deterministic and repo-independent.
        self.assertEqual(payload["workflow"], ci.render_workflow("mods/demo", "master", sign=True))
        self.assertNotIn("signed-one", payload["workflow"])
        self.assertNotIn(str(self.tmp), payload["workflow"])
        self.assertNotEqual(payload["workflow"], ci.render_workflow("mods/demo", "master"))

    def test_sign_workflow_human_message_force_and_errors(self) -> None:
        repo = self.git_repo("signed-human", subdir="mods/demo")
        mod = repo / "mods" / "demo"
        code, out, err = self.run_ci(mod=str(mod), sign=True)
        self.assertEqual(code, 0, err)
        self.assertIn("created ", out)
        self.assertIn(ci.SIGN_SECRET_KEY, out)
        self.assertIn(ci.SIGN_SECRET_PUB, out)
        self.assertIn("trust anchor", out)
        self.assertIn("rotate", out.lower())
        self.assertNotIn("Optional signing: follow the commented", out)
        self.assertIn("--ed25519-key", (repo / WORKFLOW_REL).read_text(encoding="utf-8"))

        # Existing workflow refused without --force; --force can switch signed <-> unsigned.
        code, out, err = self.run_ci(mod=str(mod), sign=True)
        self.assertEqual(code, 2)
        self.assertIn("already exists", err)
        code, out, err = self.run_ci(mod=str(mod), force=True)
        self.assertEqual(code, 0, err)
        unsigned = (repo / WORKFLOW_REL).read_text(encoding="utf-8")
        self.assertEqual(unsigned, ci.render_workflow("mods/demo", "master"))
        unsigned_active = "\n".join(
            line for line in unsigned.splitlines() if line.strip() and not line.lstrip().startswith("#")
        )
        self.assertNotIn("--ed25519-key", unsigned_active)
        self.assertIn("Optional signing: follow the commented", out)
        code, out, err = self.run_ci(mod=str(mod), sign=True, force=True)
        self.assertEqual(code, 0, err)
        signed = (repo / WORKFLOW_REL).read_text(encoding="utf-8")
        signed_active = "\n".join(
            line for line in signed.splitlines() if line.strip() and not line.lstrip().startswith("#")
        )
        self.assertIn("--ed25519-key", signed_active)

        # Error payloads carry sign/secrets so callers can tell which mode failed.
        bad = self.git_repo("signed-bad", mod_ini=False)
        code, out, err = self.run_ci(mod=str(bad), sign=True, json=True)
        self.assertEqual(code, 2)
        payload = json.loads(out)
        self.assertIs(payload["ok"], False)
        self.assertIs(payload["sign"], True)
        self.assertEqual(payload["secrets"], [ci.SIGN_SECRET_KEY, ci.SIGN_SECRET_PUB])
        self.assertIn("no mod.ini found", payload["error"])
        self.assertFalse((bad / ".github").exists())

    def test_sign_workflow_relink_ref_and_mod_path(self) -> None:
        repo = self.git_repo("signed-ref", subdir="mods/my mod")
        code, out, err = self.run_ci(
            mod=str(repo / "mods" / "my mod"), sign=True, relink_ref="v1.0.0", json=True
        )
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertIn('RELINK_REF: "v1.0.0"', payload["workflow"])
        self.assertIn('MOD_PATH: "mods/my mod"', payload["workflow"])
        self.assertIn('MOD_PATH="$(cat .rm-ci/mod-path)"', payload["workflow"])
        self.assertIs(payload["sign"], True)

    def test_sign_help_and_base64_decode_commands(self) -> None:
        from rmtool.cli import main as cli_main

        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as caught:
            cli_main(["ci", "init", "--help"])
        self.assertEqual(caught.exception.code, 0)
        help_text = out.getvalue()
        for needle in ("--sign", ci.SIGN_SECRET_KEY, ci.SIGN_SECRET_PUB, "base64"):
            self.assertIn(needle, help_text)

        # Execute the exact base64 decode one-liners embedded in the workflow.
        payload, workflow = self._signed_workflow()
        commands = list(
            dict.fromkeys(
                line.strip()
                for line in workflow.splitlines()
                if "base64.b64decode(os.environ['RM_SIGNING_KEY_B64'])" in line
                or "base64.b64decode(os.environ['RM_PUBLIC_KEY_B64'])" in line
            )
        )
        self.assertEqual(len(commands), 2, commands)
        if os.name == "nt":
            self.skipTest("POSIX subprocess quoting check for embedded python -c snippets")
        import base64
        import shlex
        import sys

        key_bytes = b"-----BEGIN PRIVATE KEY-----\nunit-test-key-material\n-----END PRIVATE KEY-----\n"
        pub_bytes = b"-----BEGIN PUBLIC KEY-----\nunit-test-pub-material\n-----END PUBLIC KEY-----\n"
        with tempfile.TemporaryDirectory(prefix="rmtool-ci-keys-", dir=str(TMP_ROOT)) as temp:
            runner_temp = Path(temp) / "runner temp"
            runner_temp.mkdir()
            env = dict(os.environ)
            env.update(
                {
                    "RUNNER_TEMP": str(runner_temp),
                    "RM_SIGNING_KEY_B64": base64.b64encode(key_bytes).decode("ascii"),
                    "RM_PUBLIC_KEY_B64": base64.b64encode(pub_bytes).decode("ascii"),
                }
            )
            for command in commands:
                argv = shlex.split(command)
                self.assertEqual(argv[0], "python")
                argv[0] = sys.executable
                proc = subprocess.run(argv, env=env, capture_output=True, text=True)
                self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual((runner_temp / "rm_signing.key").read_bytes(), key_bytes)
            self.assertEqual((runner_temp / "rm_signing.pub").read_bytes(), pub_bytes)


if __name__ == "__main__":
    unittest.main()
