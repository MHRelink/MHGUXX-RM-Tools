"""Author CI workflow generator for Runtime Mod repositories (M4).

``rmtool ci init [MOD_DIR]`` writes a GitHub Actions workflow that checks,
audits, packs and verifies a Runtime Mod on both ``ubuntu-latest`` and
``windows-latest`` using the public ``MHRelink/MHGUXX-Relink`` SDK scripts.
The generated workflow has no dependency on the private ``MHGUXX-RM-Tools``
checkout.  The default output references no signing secrets and documents
Ed25519 signing as a commented optional step.  With ``--sign`` the workflow
instead contains executable Ed25519 signing/verification steps that read the
repository secrets ``RM_SIGNING_KEY_B64`` and ``RM_PUBLIC_KEY_B64``
(base64-encoded PEM files; never commit private keys).  When both secrets are
absent the signed workflow warns and falls back to an unsigned archive (fork
PRs do not receive secrets); setting only the private key fails fast.  See
``docs/AUTHORING.md`` ("签名、CI 签名与信任锚/密钥轮换") for key generation,
secret storage, trust-anchor fingerprinting and rotation.

Layout rules:

* ``MOD_DIR`` (default ``.``) is the mod directory (a path to ``mod.ini`` is
  accepted).  It must exist.
* The mod path written into the workflow is relative to the git repository
  root: running inside the repo root gives ``.``; a subdirectory gives e.g.
  ``mods/my-mod``.  ``--mod-path REL`` overrides it (required when the mod is
  not inside a git repository).
* Without ``--mod-path`` the directory must contain ``mod.ini`` so a
  monorepo/repo root is not mistaken for a mod by accident.
* The workflow is written to ``<repo root>/.github/workflows/rm-mod.yml`` (or
  ``<MOD_DIR>/.github/workflows/rm-mod.yml`` outside git).  A relative
  ``--out PATH`` resolves against that same root; an absolute ``--out`` is
  used as-is.
* When ``MOD_DIR`` is inside this tool's own git repository but under the
  gitignored ``.work/`` scratch directory, it is treated as *not* in a git
  repository (scratch folders are not author repositories).

Scratch note for tests: temp directories created under ``<repo>/.work/`` are
thus seen as "no git", which is what author-style fallback tests expect.

Exit codes: 0 ok, 2 fatal (bad arguments/paths, git/layout error, existing
workflow without ``--force``, write error).  With ``--json`` an error report
is printed to stdout (and the message to stderr).
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

from . import __version__

TOOL_VERSION = f"rmtool {__version__}"

#: Default git ref of the public Relink checkout cloned by the workflow.
DEFAULT_RELINK_REF = "master"
#: Public upstream SDK checkout (not the private RM-Tools repository).
RELINK_URL = "https://github.com/MHRelink/MHGUXX-Relink.git"
#: Workflow path relative to the repository root.
DEFAULT_WORKFLOW_REL = ".github/workflows/rm-mod.yml"

_REF_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]*")

# Tokens replaced with JSON-encoded YAML scalars / version text.
_MOD_PATH_TOKEN = "@@MOD_PATH@@"
_RELINK_REF_TOKEN = "@@RELINK_REF@@"
_VERSION_TOKEN = "@@TOOL_VERSION@@"

#: GitHub repository secrets read by the ``--sign`` workflow.  Both values are
#: base64-encoded PEM files (Ed25519 private key / public key) so they can be
#: stored as single-line repository secrets without newline mangling.
SIGN_SECRET_KEY = "RM_SIGNING_KEY_B64"
SIGN_SECRET_PUB = "RM_PUBLIC_KEY_B64"
SIGN_SECRETS = (SIGN_SECRET_KEY, SIGN_SECRET_PUB)

#: Shell script embedded in the generated workflow's "Prepare mod for the SDK tools"
#: step.  It reads the repository-relative mod path from ``MOD_PATH`` at run
#: time.  A root mod (``MOD_PATH="."``) is staged via
#: ``git archive`` because upstream ``rmod_check``/``rmod_audit`` compare the mod
#: id with the folder name and ``rmod_pack`` would otherwise pack ``.git/``,
#: ``dist/`` and the CI scratch directory.  Repository/CI plumbing (``.github/``,
#: ``.gitignore`` and friends, ``.rm-ci/``, ``dist/``) is pruned from the staged
#: copy so the ``.rmod`` archive contains only mod content.
PREPARE_MOD_SCRIPT = """\
set -euo pipefail
mkdir -p .rm-ci
if [ "$MOD_PATH" = "." ]; then
  # A mod at the repository root: rmod_check/rmod_audit compare the mod
  # id with the folder name (so "." would fail) and rmod_pack would
  # otherwise pack .git/ and dist/ too. Stage the tracked files into a
  # clean folder named after the mod id.
  mod_id="$(sed -n 's/^[[:space:]]*id[[:space:]]*=[[:space:]]*//p' mod.ini | head -n 1 | sed 's/[[:space:]][#;].*$//; s/[[:space:]]*$//' | tr -d '\\r')"
  mod_id="${mod_id:-mod}"
  if ! printf '%s' "$mod_id" | grep -Eq '^[A-Za-z0-9._-]{1,48}$' || [ "$mod_id" = "." ] || [ "$mod_id" = ".." ]; then
    echo "invalid mod id in mod.ini: $mod_id" >&2
    exit 1
  fi
  STAGED_MOD=".rm-ci/$mod_id"
  rm -rf .rm-ci
  mkdir -p "$STAGED_MOD"
  if git archive HEAD | tar -x -C "$STAGED_MOD" 2>/dev/null; then
    echo "staged root mod with git archive + tar: $STAGED_MOD"
  else
    # Fallback for Git Bash on Windows where the system tar may not accept a pipe/relative -C.
    rm -rf "$STAGED_MOD"
    mkdir -p "$STAGED_MOD"
    git ls-files -z | while IFS= read -r -d '' f; do
      mkdir -p "$STAGED_MOD/$(dirname "$f")"
      cp "$f" "$STAGED_MOD/$f"
    done
    echo "staged root mod with git ls-files fallback: $STAGED_MOD"
  fi
  # Keep repository/CI plumbing out of the packed archive. .git is never
  # archived, and .rm-ci/dist are normally untracked; removing them here also
  # covers authors who committed them by accident.
  rm -rf "$STAGED_MOD/.git" "$STAGED_MOD/.github" "$STAGED_MOD/.gitignore" \\
    "$STAGED_MOD/.gitattributes" "$STAGED_MOD/.gitmodules" "$STAGED_MOD/.rm-ci" \\
    "$STAGED_MOD/dist"
  printf '%s' "$STAGED_MOD" > .rm-ci/mod-path
else
  printf '%s' "$MOD_PATH" > .rm-ci/mod-path
fi
"""


_WORKFLOW_TEMPLATE = """\
# Generated by rmtool ci init (rmtool @@TOOL_VERSION@@).
# Checks, audits, packs and verifies this Runtime Mod on Linux and Windows using
# the public MHGUXX-Relink SDK scripts. Re-run `rmtool ci init --force` after
# moving the mod or changing the Relink ref.
name: RM mod checks

on:
  push:
  pull_request:
  workflow_dispatch:

permissions:
  contents: read

jobs:
  rm-mod:
    name: RM mod (${{ matrix.os }})
    runs-on: ${{ matrix.os }}
    timeout-minutes: 15
    strategy:
      fail-fast: false
      matrix:
        os: [ubuntu-latest, windows-latest]
    env:
      PYTHONUTF8: "1"
      RELINK_URL: "@@RELINK_URL@@"
      RELINK_REF: @@RELINK_REF@@
      MOD_PATH: @@MOD_PATH@@
      ARTIFACT_DIR: "dist"
    steps:
      - name: Check out the mod repository
        uses: actions/checkout@v4

      - name: Set up Python 3.12
        uses: actions/setup-python@v5
        with:
          python-version: "3.12"

      - name: Clone public MHGUXX-Relink SDK
        shell: bash
        # The runner context (runner.temp) is only available in step-level env,
        # not in the job-level env block; job env with runner.* makes the whole
        # workflow invalid.
        env:
          RELINK_DIR: "${{ runner.temp }}/MHGUXX-Relink"
        run: |
          set -euo pipefail
          git clone --depth 1 --branch "$RELINK_REF" "$RELINK_URL" "$RELINK_DIR" || {
            # --branch only accepts branches and tags; fall back to fetching the
            # ref directly so a commit sha works too.
            rm -rf "$RELINK_DIR"
            git init -q "$RELINK_DIR"
            git -C "$RELINK_DIR" remote add origin "$RELINK_URL"
            git -C "$RELINK_DIR" fetch --depth 1 origin "$RELINK_REF"
            git -C "$RELINK_DIR" checkout -q --detach FETCH_HEAD
          }

      - name: Prepare mod for the SDK tools
        shell: bash
        run: |
@@PREPARE_STEP@@

      - name: Check mod (rmod_check)
        shell: bash
        env:
          RELINK_DIR: "${{ runner.temp }}/MHGUXX-Relink"
        run: |
          set -euo pipefail
          MOD_PATH="$(cat .rm-ci/mod-path)"
          python "$RELINK_DIR/sdk/runtime-mod/rmod_check.py" "$MOD_PATH"

      - name: Audit mod (rmod_audit)
        shell: bash
        env:
          RELINK_DIR: "${{ runner.temp }}/MHGUXX-Relink"
        run: |
          set -euo pipefail
          MOD_PATH="$(cat .rm-ci/mod-path)"
          python "$RELINK_DIR/sdk/runtime-mod/rmod_audit.py" "$MOD_PATH"

      - name: Pack mod (rmod_pack)
        shell: bash
        env:
          RELINK_DIR: "${{ runner.temp }}/MHGUXX-Relink"
        run: |
          set -euo pipefail
          MOD_PATH="$(cat .rm-ci/mod-path)"
          mkdir -p "$ARTIFACT_DIR"
          python "$RELINK_DIR/sdk/runtime-mod/rmod_pack.py" pack "$MOD_PATH" -o "$ARTIFACT_DIR/rm-mod-${{ matrix.os }}.rmod"

      # Optional signing (disabled by default: all steps below are comments and
      # no secret is referenced by the active workflow).
      # 1. Create an Ed25519 key pair locally (needs the Python `cryptography`
      #    package: python -m pip install cryptography), from a Relink checkout:
      #      python sdk/runtime-mod/rmod_pack.py keygen --out keys
      # 2. Commit keys/ed25519.pub (the public key is shareable) and never commit
      #    keys/ed25519.key.
      # 3. Store the private key PEM in the repository secret RM_SIGNING_KEY.
      # 4. Uncomment the install + signing steps below and add
      #    --ed25519-pub keys/ed25519.pub to the Verify archive command.
      # - name: Install signing dependency (optional, Ed25519)
      #   shell: bash
      #   run: python -m pip install --disable-pip-version-check cryptography
      # - name: Sign archive (optional, Ed25519)
      #   shell: bash
      #   env:
      #     RM_SIGNING_KEY: ${{ secrets.RM_SIGNING_KEY }}
      #     RELINK_DIR: "${{ runner.temp }}/MHGUXX-Relink"
      #   run: |
      #     set -euo pipefail
      #     MOD_PATH="$(cat .rm-ci/mod-path)"
      #     printf '%s\\n' "$RM_SIGNING_KEY" > "$RUNNER_TEMP/rm_signing.key"
      #     python "$RELINK_DIR/sdk/runtime-mod/rmod_pack.py" pack "$MOD_PATH" -o "$ARTIFACT_DIR/rm-mod-${{ matrix.os }}.rmod" --ed25519-key "$RUNNER_TEMP/rm_signing.key"

      - name: Verify archive (rmod_pack)
        shell: bash
        env:
          RELINK_DIR: "${{ runner.temp }}/MHGUXX-Relink"
        run: |
          set -euo pipefail
          python "$RELINK_DIR/sdk/runtime-mod/rmod_pack.py" verify "$ARTIFACT_DIR/rm-mod-${{ matrix.os }}.rmod"

      - name: Upload archive
        uses: actions/upload-artifact@v4
        with:
          name: rm-mod-${{ matrix.os }}
          path: dist/*.rmod
          if-no-files-found: error
"""

#: Steps replacing the unsigned pack/verify pair when ``--sign`` is requested.
#: Signing is active only when both repository secrets are present; with neither
#: secret the workflow warns and falls back to an unsigned pack + verify (fork
#: PRs never receive secrets).  Only the private key set fails fast instead of
#: producing an archive that cannot be verified.  Keys are written under
#: ``$RUNNER_TEMP`` and removed after use; no literal key material appears in
#: the workflow.
_SIGNED_PACK_VERIFY_STEPS = """\
      - name: Pack mod (rmod_pack, unsigned fallback without signing secrets)
        if: env.RM_SIGNING_KEY_B64 == ''
        shell: bash
        env:
          RELINK_DIR: "${{ runner.temp }}/MHGUXX-Relink"
        run: |
          set -euo pipefail
          if [ -n "${RM_PUBLIC_KEY_B64:-}" ]; then
            echo "::error title=RM signing misconfigured::RM_PUBLIC_KEY_B64 is set but RM_SIGNING_KEY_B64 is empty; set both repository secrets or neither."
            exit 1
          fi
          if [ -z "${RM_PUBLIC_KEY_B64:-}" ]; then
            echo "::warning title=RM signing not configured::Neither RM_SIGNING_KEY_B64 nor RM_PUBLIC_KEY_B64 is set; packing an UNSIGNED archive. Configure both repository secrets to enable Ed25519 signing and verification (fork PRs do not receive repository secrets)."
          fi
          MOD_PATH="$(cat .rm-ci/mod-path)"
          mkdir -p "$ARTIFACT_DIR"
          python "$RELINK_DIR/sdk/runtime-mod/rmod_pack.py" pack "$MOD_PATH" -o "$ARTIFACT_DIR/rm-mod-${{ matrix.os }}.rmod"

      - name: Install signing dependency (Ed25519)
        if: env.RM_SIGNING_KEY_B64 != ''
        shell: bash
        run: python -m pip install --disable-pip-version-check cryptography

      - name: Pack and sign mod (rmod_pack, Ed25519)
        if: env.RM_SIGNING_KEY_B64 != ''
        shell: bash
        env:
          RELINK_DIR: "${{ runner.temp }}/MHGUXX-Relink"
        run: |
          set -euo pipefail
          if [ -z "${RM_PUBLIC_KEY_B64:-}" ]; then
            echo "::error title=RM signing misconfigured::RM_SIGNING_KEY_B64 is set but RM_PUBLIC_KEY_B64 is empty; set both repository secrets or neither."
            exit 1
          fi
          MOD_PATH="$(cat .rm-ci/mod-path)"
          mkdir -p "$ARTIFACT_DIR"
          python -c "import base64, os, pathlib; pathlib.Path(os.environ['RUNNER_TEMP'], 'rm_signing.key').write_bytes(base64.b64decode(os.environ['RM_SIGNING_KEY_B64']))"
          python -c "import base64, os, pathlib; pathlib.Path(os.environ['RUNNER_TEMP'], 'rm_signing.pub').write_bytes(base64.b64decode(os.environ['RM_PUBLIC_KEY_B64']))"
          python "$RELINK_DIR/sdk/runtime-mod/rmod_pack.py" pack "$MOD_PATH" -o "$ARTIFACT_DIR/rm-mod-${{ matrix.os }}.rmod" --ed25519-key "$RUNNER_TEMP/rm_signing.key"
          rm -f "$RUNNER_TEMP/rm_signing.key"

      - name: Verify archive (rmod_pack, unsigned fallback without signing secrets)
        if: env.RM_SIGNING_KEY_B64 == ''
        shell: bash
        env:
          RELINK_DIR: "${{ runner.temp }}/MHGUXX-Relink"
        run: |
          set -euo pipefail
          python "$RELINK_DIR/sdk/runtime-mod/rmod_pack.py" verify "$ARTIFACT_DIR/rm-mod-${{ matrix.os }}.rmod"

      - name: Verify signed archive (rmod_pack, Ed25519)
        if: env.RM_SIGNING_KEY_B64 != ''
        shell: bash
        env:
          RELINK_DIR: "${{ runner.temp }}/MHGUXX-Relink"
        run: |
          set -euo pipefail
          python -c "import base64, os, pathlib; pathlib.Path(os.environ['RUNNER_TEMP'], 'rm_signing.pub').write_bytes(base64.b64decode(os.environ['RM_PUBLIC_KEY_B64']))"
          python "$RELINK_DIR/sdk/runtime-mod/rmod_pack.py" verify "$ARTIFACT_DIR/rm-mod-${{ matrix.os }}.rmod" --ed25519-pub "$RUNNER_TEMP/rm_signing.pub"
          rm -f "$RUNNER_TEMP/rm_signing.pub"

"""

#: Workflow file written for a given mod path and Relink ref.
WORKFLOW_STEPS_SUMMARY = (
    "checkout -> setup-python 3.12 -> clone MHGUXX-Relink -> rmod_check -> rmod_audit -> rmod_pack pack/verify -> upload-artifact"
)
#: Steps summary for the `--sign` workflow.
SIGNED_WORKFLOW_STEPS_SUMMARY = (
    "checkout -> setup-python 3.12 -> clone MHGUXX-Relink -> rmod_check -> rmod_audit -> "
    "rmod_pack pack/verify (Ed25519 when RM_SIGNING_KEY_B64 + RM_PUBLIC_KEY_B64 are set, unsigned fallback otherwise) -> upload-artifact"
)


def _signed_workflow(rendered: str) -> str:
    """Return the executable Ed25519 signing variant of the rendered workflow."""
    old_header = (
        "# Checks, audits, packs and verifies this Runtime Mod on Linux and Windows using\n"
        "# the public MHGUXX-Relink SDK scripts. Re-run `rmtool ci init --force` after\n"
        "# moving the mod or changing the Relink ref.\n"
    )
    new_header = (
        "# Checks, audits, packs and verifies this Runtime Mod on Linux and Windows using\n"
        "# the public MHGUXX-Relink SDK scripts. When repository secrets\n"
        "# RM_SIGNING_KEY_B64 and RM_PUBLIC_KEY_B64 are configured (base64-encoded Ed25519\n"
        "# PEM keys), the archive is Ed25519-signed and verified; otherwise the workflow\n"
        "# falls back to an unsigned archive with a warning. Never commit private keys.\n"
        "# Re-run `rmtool ci init --sign --force` after moving the mod, changing the Relink\n"
        "# ref or rotating keys. See docs/AUTHORING.md (signing / trust anchor / rotation).\n"
    )
    if old_header not in rendered:
        raise CiError("workflow template mismatch: signing header block not found")
    rendered = rendered.replace(old_header, new_header, 1)
    old_env = '      ARTIFACT_DIR: "dist"\n'
    new_env = old_env + (
        f"      {SIGN_SECRET_KEY}: ${{{{ secrets.{SIGN_SECRET_KEY} }}}}\n"
        f"      {SIGN_SECRET_PUB}: ${{{{ secrets.{SIGN_SECRET_PUB} }}}}\n"
    )
    if old_env not in rendered:
        raise CiError("workflow template mismatch: job env block not found")
    rendered = rendered.replace(old_env, new_env, 1)
    start_marker = "      - name: Pack mod (rmod_pack)\n"
    end_marker = "      - name: Upload archive\n"
    start = rendered.find(start_marker)
    end = rendered.find(end_marker, start + 1) if start >= 0 else -1
    if start < 0 or end < 0:
        raise CiError("workflow template mismatch: pack/verify block not found")
    return rendered[:start] + _SIGNED_PACK_VERIFY_STEPS + rendered[end:]


class CiError(RuntimeError):
    """Fatal CI-generator error (exit code 2)."""


def _print_error(message: str) -> None:
    print(f"rmtool: error: {message}", file=sys.stderr)


def render_workflow(mod_path: str, relink_ref: str = DEFAULT_RELINK_REF, *, sign: bool = False) -> str:
    """Return the deterministic GitHub Actions workflow YAML for a mod.

    ``sign=False`` (default) keeps the secret-free workflow with the commented
    optional signing recipe.  ``sign=True`` returns the executable Ed25519
    signing/verification variant reading ``RM_SIGNING_KEY_B64`` and
    ``RM_PUBLIC_KEY_B64`` (with an unsigned fallback when no secrets exist).
    """
    prepare = "\n".join(
        ("          " + line) if line else "" for line in PREPARE_MOD_SCRIPT.rstrip("\n").split("\n")
    )
    rendered = (
        _WORKFLOW_TEMPLATE.replace(_VERSION_TOKEN, __version__)
        .replace("@@RELINK_URL@@", RELINK_URL)
        .replace("@@PREPARE_STEP@@", prepare)
        .replace(_RELINK_REF_TOKEN, json.dumps(relink_ref, ensure_ascii=False))
        .replace(_MOD_PATH_TOKEN, json.dumps(mod_path, ensure_ascii=False))
    )
    return _signed_workflow(rendered) if sign else rendered


# --------------------------------------------------------------------------- argument normalisation


def normalize_mod_path(raw: object, *, source: str = "--mod-path") -> str:
    """Validate/normalise a mod path relative to the repository root."""
    text = str(raw)
    if "\x00" in text or any(ord(char) < 0x20 or ord(char) == 0x7F for char in text):
        raise CiError(f"{source} must not contain control characters")
    if "${{" in text:
        raise CiError(f"{source} must not contain '${{{{' (GitHub Actions expression)")
    text = text.replace("\\", "/").strip()
    if not text:
        raise CiError(f"{source} must not be empty")
    if text.startswith("/") or re.match(r"^[A-Za-z]:", text):
        raise CiError(f"{source} must be relative to the repository root: {raw}")
    parts: list[str] = []
    for part in text.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            raise CiError(f"{source} must not contain '..': {raw}")
        parts.append(part)
    return "/".join(parts) if parts else "."


def normalize_relink_ref(raw: object) -> str:
    """Validate a git ref (branch, tag or commit) for the cloned Relink repo."""
    text = str(raw).strip()
    if not text:
        raise CiError("--relink-ref must not be empty")
    if ".." in text or not _REF_RE.fullmatch(text):
        raise CiError(
            f"invalid --relink-ref {raw!r}: use a branch, tag or commit such as "
            "master, v1.0.0 or a commit sha"
        )
    return text


# --------------------------------------------------------------------------- git / layout discovery


def _same_path(left: Path, right: Path) -> bool:
    try:
        return os.path.normcase(os.path.realpath(str(left))) == os.path.normcase(os.path.realpath(str(right)))
    except OSError:
        return False


def _is_tool_scratch(repo_root: Path, mod_dir: Path) -> bool:
    """True when *mod_dir* is only inside this tool's gitignored ``.work/`` scratch."""
    tool_root = Path(__file__).resolve().parents[1]
    work_root = tool_root / ".work"
    if not _same_path(repo_root, tool_root):
        return False
    try:
        rel = mod_dir.resolve().relative_to(work_root.resolve())
    except (OSError, ValueError):
        try:
            rel = mod_dir.relative_to(work_root)
        except ValueError:
            return False
    return bool(rel.parts) or mod_dir.resolve() == work_root.resolve()


def _git_root(mod_dir: Path) -> Path | None:
    """Best-effort ``git rev-parse --show-toplevel`` for *mod_dir*."""
    try:
        proc = subprocess.run(
            ["git", "-C", str(mod_dir), "rev-parse", "--show-toplevel"],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    text = (proc.stdout or "").strip()
    if not text:
        return None
    try:
        root = Path(text).resolve()
    except (OSError, RuntimeError):
        return None
    if not root.is_dir():
        return None
    if _is_tool_scratch(root, mod_dir):
        return None
    return root


def _resolve_mod_dir(raw: object) -> Path:
    text = "." if raw is None or str(raw).strip() == "" else str(raw).strip()
    path = Path(text).expanduser()
    if not path.is_absolute():
        path = Path.cwd() / path
    try:
        path = path.resolve()
    except (OSError, RuntimeError):
        path = path.absolute()
    if path.is_file() and path.name.lower() == "mod.ini":
        path = path.parent
    if not path.exists():
        raise CiError(f"mod directory not found: {text}")
    if not path.is_dir():
        raise CiError(f"mod path is not a directory: {text}")
    return path


def _resolve_out(raw: object, base: Path) -> Path:
    text = str(raw).strip()
    if not text:
        raise CiError("--out must name a file")
    path = Path(text).expanduser()
    if not path.is_absolute():
        path = base / path
    try:
        path = path.resolve()
    except (OSError, RuntimeError):
        path = path.absolute()
    if path.exists() and path.is_dir():
        raise CiError(f"--out is a directory, expected a file path: {path}")
    return path


def resolve_layout(args: Any) -> dict[str, Any]:
    """Work out mod dir, repo root, relative mod path, Relink ref and output path."""
    mod_dir = _resolve_mod_dir(getattr(args, "mod", None))
    relink_ref = normalize_relink_ref(
        getattr(args, "relink_ref", None) if getattr(args, "relink_ref", None) is not None else DEFAULT_RELINK_REF
    )
    repo_root = _git_root(mod_dir)
    raw_mod_path = getattr(args, "mod_path", None)
    if raw_mod_path is not None:
        mod_path = normalize_mod_path(raw_mod_path)
    else:
        if repo_root is None:
            raise CiError(
                f"not inside a git repository: {mod_dir}\n"
                "cannot determine the mod path relative to the repository root. "
                "Run inside the mod's git repository, or pass --mod-path REL "
                "(for example --mod-path . or --mod-path mods/my-mod)."
            )
        if not (mod_dir / "mod.ini").is_file():
            raise CiError(
                f"no mod.ini found in {mod_dir}\n"
                "run inside the mod directory (the folder containing mod.ini), or pass "
                "--mod-path REL to set the mod path relative to the repository root."
            )
        try:
            relative = mod_dir.relative_to(repo_root)
        except ValueError as exc:
            raise CiError(
                f"mod directory is outside the git repository root {repo_root}: {mod_dir}; "
                "pass --mod-path REL"
            ) from exc
        mod_path = normalize_mod_path(relative.as_posix(), source="repository-relative mod path")

    # The repository root anchors the default path and relative --out paths;
    # without git, MOD_DIR is the only sensible anchor (and is ".".join empty
    # when the default MOD_DIR is used).
    base = repo_root if repo_root is not None else mod_dir
    raw_out = getattr(args, "out", None)
    if raw_out is None:
        out_path = base / DEFAULT_WORKFLOW_REL
    else:
        out_path = _resolve_out(raw_out, base)
    if not out_path.is_absolute():
        out_path = Path.cwd() / out_path
    return {
        "mod_dir": mod_dir,
        "repo_root": repo_root,
        "mod_path": mod_path,
        "relink_ref": relink_ref,
        "out_path": out_path,
    }


# --------------------------------------------------------------------------- writing / output


def _write_text(path: Path, text: str) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def _write_workflow(path: Path, workflow: str) -> None:
    if path.parent and not path.parent.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".rmtool-tmp")
    try:
        _write_text(tmp, workflow)
        os.replace(tmp, path)
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def _display_path(path: str) -> str:
    try:
        relative = Path(path).relative_to(Path.cwd())
    except ValueError:
        return path
    shown = relative.as_posix()
    return shown if shown and shown != "." else path


def format_message(payload: dict[str, Any]) -> str:
    """Human message with next steps for a written workflow."""
    shown = _display_path(str(payload["path"]))
    lines = [
        f"created {shown}",
        f"  mod path: {payload['mod_path']} (relative to the repository root)",
        f"  Relink ref: {payload['relink_ref']} (public MHGUXX-Relink SDK)",
        "Next steps:",
        f'  1. Review the workflow and commit it: git add "{shown}"',
        "  2. Push to GitHub: Actions runs check + audit + pack + verify on ubuntu-latest and windows-latest, then uploads rm-mod-<os> artifacts.",
        "  3. Download the archives from the workflow run (dist/*.rmod -> rm-mod-ubuntu-latest / rm-mod-windows-latest).",
    ]
    if payload.get("sign"):
        lines += [
            f"  4. Signing is enabled: set GitHub repository secrets {SIGN_SECRET_KEY} (base64 of the Ed25519 private key PEM) and {SIGN_SECRET_PUB} (base64 of the public key PEM); without them the workflow warns and falls back to an unsigned archive. Never commit the private key.",
            "  5. Publish the public key + its SHA-256 fingerprint as the trust anchor and follow docs/AUTHORING.md to verify/rotate keys (replace both secrets together).",
        ]
    else:
        lines.append("  4. Optional signing: follow the commented Ed25519 step in the workflow (never commit the private key).")
    return "\n".join(lines)


def _error_payload(args: Any, message: str) -> dict[str, Any]:
    raw_mod_path = getattr(args, "mod_path", None)
    mod_path: str | None = None
    if raw_mod_path is not None:
        try:
            mod_path = normalize_mod_path(raw_mod_path)
        except CiError:
            mod_path = None
    relink_ref = getattr(args, "relink_ref", None)
    sign = bool(getattr(args, "sign", False))
    return {
        "tool": TOOL_VERSION,
        "command": "ci",
        "ok": False,
        "mode": "init",
        "path": None,
        "mod_path": mod_path,
        "workflow": None,
        "written": False,
        "relink_ref": str(relink_ref) if relink_ref is not None else DEFAULT_RELINK_REF,
        "sign": sign,
        "secrets": list(SIGN_SECRETS) if sign else [],
        "error": message,
        "errors": [message],
    }


def run(args: Any) -> int:
    """Execute ``rmtool ci init``; returns the process exit code (0 or 2)."""
    as_json = bool(getattr(args, "json", False))
    dry_run = bool(getattr(args, "dry_run", False))
    force = bool(getattr(args, "force", False))
    sign = bool(getattr(args, "sign", False))
    try:
        layout = resolve_layout(args)
        out_path: Path = layout["out_path"]
        workflow = render_workflow(layout["mod_path"], layout["relink_ref"], sign=sign)
        written = False
        if not dry_run:
            if out_path.exists() and not force:
                raise CiError(f"workflow already exists: {out_path} (pass --force to overwrite)")
            try:
                _write_workflow(out_path, workflow)
            except OSError as exc:
                raise CiError(f"cannot write workflow {out_path}: {exc}") from exc
            written = True
        payload: dict[str, Any] = {
            "tool": TOOL_VERSION,
            "command": "ci",
            "ok": True,
            "mode": "init",
            "path": str(out_path),
            "mod_path": layout["mod_path"],
            "workflow": workflow,
            "written": written,
            "relink_ref": layout["relink_ref"],
            "sign": sign,
            "secrets": list(SIGN_SECRETS) if sign else [],
        }
    except CiError as exc:
        message = str(exc)
        _print_error(message)
        if as_json:
            print(json.dumps(_error_payload(args, message), ensure_ascii=False, indent=2))
        return 2

    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    elif dry_run:
        sys.stdout.write(workflow)
    else:
        print(format_message(payload))
    return 0
