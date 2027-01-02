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

Signing key/secret automation (``rmtool ci keys`` / ``rmtool ci secrets``):

* ``rmtool ci keys --out DIR [--force] [--json]`` generates an Ed25519 key
  pair in the same PEM format as ``pack keygen``: ``ed25519.key`` (private,
  0600), ``ed25519.pub`` (public), plus single-line base64 files
  ``ed25519.key.b64`` / ``ed25519.pub.b64`` (0600 / 0644) holding the values
  for GitHub repository secrets ``RM_SIGNING_KEY_B64`` / ``RM_PUBLIC_KEY_B64``.
  It prints the SHA-256 fingerprint of the public PEM and next steps; private
  key material (PEM or base64) is never printed and ``--json`` excludes it.
  Exit 0 ok, 2 fatal (arguments, existing files without ``--force``, missing
  ``cryptography``, write error).
* ``rmtool ci secrets --repo OWNER/REPO --key-dir DIR [--dry-run] [--json]``
  validates that the pair matches, then runs ``gh secret set NAME --repo
  OWNER/REPO`` with the base64 value piped via stdin (never on the command
  line, never echoed), followed by ``gh secret list --json name,updatedAt``
  verification (``--no-verify`` skips it).  ``--revoke`` deletes both secrets
  (absent ones are tolerated; existing signatures stay valid) and verifies
  they are gone; ``--status`` lists which secrets exist without values.
  ``set``/``revoke``/``status`` may be given as a positional action or as
  ``--status``/``--revoke`` flags (default: set).  ``--dry-run`` validates
  local inputs and prints the planned ``gh`` commands without calling ``gh``.
  Captured gh output is scrubbed of secret material (known base64/PEM values
  and PEM blocks) before it is shown or stored in a report.
  Exit codes: 0 ok, 1 gh operation/verification failure (including partial
  set/revoke; the report records what was changed), 2 fatal (bad
  arguments/options, invalid or mismatched keys, ``gh`` missing).  JSON
  reports carry ``ok``/``action``/``repo``/``dry_run``/``key_dir``/
  ``fingerprint``/``fingerprint_alg``/``gh``/``set``/``failed``/
  ``not_attempted``/``deleted``/``already_absent``/``verified``/``secrets``/
  ``present``/``missing``/``state``/``planned``/``warnings``/``errors``/
  ``next_steps`` (and ``error`` on failure); ``state`` is ``configured``
  (both secrets set), ``incomplete`` (one set), ``absent`` (neither) or
  ``unknown`` (not listed).  Secret values never appear in any report.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Iterable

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
  if ! python - "$mod_id" <<'PY'
import sys
s = sys.argv[1]
b = s.encode("utf-8")
ok = (
    bool(s)
    and len(b) <= 48
    and s not in (".", "..")
    and not any(c in "/\\\\" or ord(c) < 0x20 or ord(c) == 0x7F for c in s)
)
sys.exit(0 if ok else 1)
PY
  then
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


# --------------------------------------------------------------------------- signing keys (ci keys)

#: Files written by ``rmtool ci keys`` inside ``--out DIR``.  ``ed25519.key`` /
#: ``ed25519.pub`` match ``pack keygen``; the ``.b64`` siblings hold the
#: single-line base64 values for the GitHub repository secrets
#: ``RM_SIGNING_KEY_B64`` / ``RM_PUBLIC_KEY_B64`` (no trailing newline).
KEY_PRIVATE_FILE = "ed25519.key"
KEY_PUBLIC_FILE = "ed25519.pub"
KEY_PRIVATE_B64_FILE = "ed25519.key.b64"
KEY_PUBLIC_B64_FILE = "ed25519.pub.b64"
KEY_FILE_NAMES = (KEY_PRIVATE_FILE, KEY_PUBLIC_FILE, KEY_PRIVATE_B64_FILE, KEY_PUBLIC_B64_FILE)

#: Install hint for the optional ``cryptography`` dependency (Ed25519).
CRYPTO_INSTALL_HINT = "python -m pip install cryptography"

#: Placeholder used when secret material is scrubbed from gh output/reports.
REDACTED = "***REDACTED***"

#: GitHub repository slug: OWNER/REPO (no scheme, host, spaces or extra segments).
_REPO_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*/(?!\.\.?$)[A-Za-z0-9_.][A-Za-z0-9_.-]*$")

#: PEM blocks are always scrubbed from captured gh output (defence in depth).
_PEM_BLOCK_RE = re.compile(r"-----BEGIN [A-Z0-9 ]+-----.*?-----END [A-Z0-9 ]+-----", re.DOTALL)

_SECRET_ACTIONS = ("set", "status", "revoke")

#: Warning shown whenever signing secrets are revoked (also in ``--dry-run``).
REVOKE_WARNING = (
    "existing signatures and published archives remain valid and are NOT revoked by deleting the secrets; "
    "retire the old public key fingerprint from your trust anchor (README/release notes) and rotate to a new "
    "key pair if the private key may have leaked"
)


class GhFailure(RuntimeError):
    """A ``gh`` call failed or could not complete (redacted details only)."""

    def __init__(
        self,
        message: str,
        *,
        kind: str,
        command: str,
        returncode: int | None,
        stdout: str = "",
        stderr: str = "",
        hint: str = "",
    ) -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint
        self.gh = {
            "command": command,
            "kind": kind,
            "returncode": returncode,
            "stdout": stdout,
            "stderr": stderr,
        }


def _require_crypto() -> tuple[Any, Any, Any]:
    """Lazy-import ``cryptography`` Ed25519 primitives; fatal CiError when missing."""
    try:
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import (
            Ed25519PrivateKey,
            Ed25519PublicKey,
        )
    except Exception as exc:
        raise CiError(
            f"Ed25519 signing keys need the Python 'cryptography' package: {CRYPTO_INSTALL_HINT}"
        ) from exc
    return serialization, Ed25519PrivateKey, Ed25519PublicKey


def _quote_path_arg(shown: str) -> str:
    """Quote a displayed path for copy-pasteable CLI examples when it has spaces."""
    return f'"{shown}"' if any(char.isspace() for char in shown) else shown


def resolve_key_path(raw: object, *, source: str = "--key-dir") -> Path:
    """Resolve a key directory path (cwd-relative); it may not exist yet."""
    if raw is None:
        raise CiError(f"{source} DIR is required")
    text = str(raw).strip()
    if not text:
        raise CiError(f"{source} must name a directory")
    if any(ord(char) < 0x20 or ord(char) == 0x7F for char in text):
        raise CiError(f"{source} must not contain control characters")
    path = Path(text).expanduser()
    if not path.is_absolute():
        path = Path.cwd() / path
    try:
        path = path.resolve()
    except (OSError, RuntimeError):
        path = path.absolute()
    if path.exists() and not path.is_dir():
        raise CiError(f"{source} is a file, expected a directory: {path}")
    return path


def _keys_next_steps(out_dir: Path, fingerprint: str) -> list[str]:
    shown_dir = _quote_path_arg(_display_path(str(out_dir)))
    pub_shown = _display_path(str(out_dir / KEY_PUBLIC_FILE))
    return [
        f"Set both GitHub repository secrets (values piped via stdin, never on the command line): "
        f"rmtool ci secrets --repo OWNER/REPO --key-dir {shown_dir}",
        f"Publish {pub_shown} together with its SHA-256 fingerprint {fingerprint} as your trust anchor; "
        f"commit only the public key ({KEY_PUBLIC_FILE}) and never {KEY_PRIVATE_FILE} or *.key.b64.",
        "Generate the signed workflow with: rmtool ci init --sign (then commit .github/workflows/rm-mod.yml).",
        "Rotate later: rmtool ci keys --out NEW_DIR -> publish old+new fingerprints -> "
        "rmtool ci secrets --repo OWNER/REPO --key-dir NEW_DIR (both secrets are updated together; "
        "mismatched pairs are refused).",
        "Revoke: rmtool ci secrets --repo OWNER/REPO --revoke (existing signatures stay valid; retire the old fingerprint).",
    ]


def _write_key_file(path: Path, data: bytes, mode: int) -> list[str]:
    """Atomically write *data* to *path* with *mode*; return non-fatal warnings."""
    warnings: list[str] = []
    tmp = path.with_name(f".{path.name}.rmtool-tmp")
    try:
        try:
            if os.path.lexists(str(tmp)):
                tmp.unlink()
        except OSError:
            pass
        fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
        except BaseException:
            try:
                tmp.unlink()
            except OSError:
                pass
            raise
        try:
            os.chmod(tmp, mode)
        except OSError as exc:
            warnings.append(f"could not set mode {mode:o} on {path.name}: {exc}")
        os.replace(tmp, path)
    except OSError as exc:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise CiError(f"cannot write key file {path}: {exc}") from exc
    return warnings


def generate_keys(out_dir: Path, *, force: bool = False) -> dict[str, Any]:
    """Generate an Ed25519 pair + base64 secret files; return the JSON payload."""
    if out_dir.exists() and not out_dir.is_dir():
        raise CiError(f"--out is a file, expected a directory: {out_dir}")
    targets = {name: out_dir / name for name in KEY_FILE_NAMES}
    for name, path in targets.items():
        if path.is_dir():
            raise CiError(f"cannot write {name}: a directory with that name exists in {out_dir}")
    existing = [name for name, path in targets.items() if os.path.lexists(str(path))]
    if existing and not force:
        raise CiError(
            f"key files already exist in {out_dir}: {', '.join(existing)} "
            "(pass --force to overwrite all four files)"
        )
    serialization, Ed25519PrivateKey, _ = _require_crypto()
    try:
        key = Ed25519PrivateKey.generate()
        private_pem = key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        public_pem = key.public_key().public_bytes(
            serialization.Encoding.PEM,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
    except Exception as exc:
        raise CiError(f"failed to generate an Ed25519 key pair: {exc}") from exc
    signing_b64 = base64.b64encode(private_pem).decode("ascii")
    public_b64 = base64.b64encode(public_pem).decode("ascii")
    fingerprint = hashlib.sha256(public_pem).hexdigest()
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise CiError(f"cannot create key directory {out_dir}: {exc}") from exc
    warnings: list[str] = []
    writers = (
        (KEY_PRIVATE_FILE, private_pem, 0o600),
        (KEY_PUBLIC_FILE, public_pem, 0o644),
        (KEY_PRIVATE_B64_FILE, signing_b64.encode("ascii"), 0o600),
        (KEY_PUBLIC_B64_FILE, public_b64.encode("ascii"), 0o644),
    )
    for name, data, mode in writers:
        warnings.extend(_write_key_file(targets[name], data, mode))
    return {
        "tool": TOOL_VERSION,
        "command": "ci",
        "ok": True,
        "mode": "keys",
        "out": str(out_dir),
        "files": {name: str(path) for name, path in targets.items()},
        "written": [str(targets[name]) for name, _, _ in writers],
        "fingerprint": fingerprint,
        "fingerprint_alg": "sha256",
        "public_key_b64": public_b64,
        "secrets": list(SIGN_SECRETS),
        "next_steps": _keys_next_steps(out_dir, fingerprint),
        "warnings": warnings,
        "errors": [],
    }


def _keys_error_payload(raw_out: object, message: str) -> dict[str, Any]:
    out: str | None = None
    if raw_out is not None and str(raw_out).strip():
        try:
            out = str(resolve_key_path(raw_out, source="--out"))
        except CiError:
            out = str(raw_out)
    return {
        "tool": TOOL_VERSION,
        "command": "ci",
        "ok": False,
        "mode": "keys",
        "out": out,
        "files": None,
        "written": [],
        "fingerprint": None,
        "fingerprint_alg": "sha256",
        "public_key_b64": None,
        "secrets": list(SIGN_SECRETS),
        "next_steps": [],
        "warnings": [],
        "errors": [message],
        "error": message,
    }


def format_keys_message(payload: dict[str, Any]) -> str:
    """Human summary for ``rmtool ci keys`` (never includes private material)."""
    files = payload["files"]
    lines = [
        f"created Ed25519 key pair in {_display_path(str(payload['out']))}",
        f"  private key: {_display_path(files[KEY_PRIVATE_FILE])} (0600; NEVER commit or share)",
        f"  public key: {_display_path(files[KEY_PUBLIC_FILE])} (shareable trust anchor)",
        f"  secret value for {SIGN_SECRET_KEY}: {_display_path(files[KEY_PRIVATE_B64_FILE])} "
        "(0600; single-line base64; never printed)",
        f"  secret value for {SIGN_SECRET_PUB}: {_display_path(files[KEY_PUBLIC_B64_FILE])} (single-line base64)",
        f"  public key SHA-256 fingerprint: {payload['fingerprint']}",
    ]
    for warning in payload.get("warnings", []):
        lines.append(f"warning: {warning}")
    lines.append("Next steps:")
    lines += [f"  {index}. {step}" for index, step in enumerate(payload["next_steps"], 1)]
    return "\n".join(lines)


def run_keys(args: Any) -> int:
    """Execute ``rmtool ci keys``; returns 0 ok or 2 fatal."""
    as_json = bool(getattr(args, "json", False))
    force = bool(getattr(args, "force", False))
    raw_out = getattr(args, "out", None)
    try:
        out_dir = resolve_key_path(raw_out, source="--out")
        payload = generate_keys(out_dir, force=force)
    except CiError as exc:
        message = str(exc)
        _print_error(message)
        if as_json:
            print(json.dumps(_keys_error_payload(raw_out, message), ensure_ascii=False, indent=2))
        return 2
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(format_keys_message(payload))
    return 0


# --------------------------------------------------------------------------- CI secrets via gh (ci secrets)


def normalize_repo(raw: object) -> str:
    """Validate/normalise a GitHub ``OWNER/REPO`` slug for ``gh --repo``."""
    if raw is None:
        raise CiError("--repo OWNER/REPO is required (for example --repo octocat/hello-world)")
    text = str(raw).strip()
    if not text:
        raise CiError("--repo OWNER/REPO is required (for example --repo octocat/hello-world)")
    if any(ord(char) < 0x20 or ord(char) == 0x7F for char in text):
        raise CiError("--repo must not contain control characters")
    if not _REPO_RE.fullmatch(text):
        raise CiError(
            f"invalid --repo {raw!r}: expected OWNER/REPO using letters, digits, '.', '_' or '-' "
            "(no scheme, host, spaces, leading '-' or extra path segments)"
        )
    return text


def resolve_secrets_action(args: Any) -> str:
    """Resolve/validate the ``ci secrets`` action (set/status/revoke) and options."""
    positional = getattr(args, "action", None)
    if positional is not None:
        positional = str(positional).strip().lower() or None
    if positional is not None and positional not in _SECRET_ACTIONS:
        raise CiError(f"unknown secrets action {positional!r}; use set, status or revoke")
    revoke = bool(getattr(args, "revoke", False))
    status = bool(getattr(args, "status", False))
    if revoke and status:
        raise CiError("--revoke and --status are mutually exclusive")
    flag_action = "revoke" if revoke else "status" if status else None
    if positional and flag_action and positional != flag_action:
        raise CiError(f"conflicting actions: positional {positional!r} and --{flag_action}")
    action = flag_action or positional or "set"
    if action != "set":
        if getattr(args, "key_dir", None) is not None:
            raise CiError(f"--key-dir is only valid when setting secrets (not with {action})")
        if getattr(args, "no_verify", False):
            raise CiError(f"--no-verify is only valid when setting secrets (not with {action})")
    if action == "status" and getattr(args, "dry_run", False):
        raise CiError("--dry-run cannot be combined with --status (status only reads secret names)")
    return action


def load_key_pair(key_dir: Path) -> dict[str, Any]:
    """Read and validate ``ed25519.key`` + ``ed25519.pub`` (matching Ed25519 pair).

    Returns the base64 secret values, the public-key fingerprint and the PEM
    text (used only for redaction); callers must never print the private
    values.  Raises ``CiError`` for missing/invalid/mismatched/crypto-missing.
    """
    private_path = key_dir / KEY_PRIVATE_FILE
    public_path = key_dir / KEY_PUBLIC_FILE
    missing = [path.name for path in (private_path, public_path) if not path.is_file()]
    if missing:
        raise CiError(
            f"key directory {key_dir} is missing {', '.join(missing)}; create a key pair with "
            f"`rmtool ci keys --out {_quote_path_arg(_display_path(str(key_dir)))}`"
        )
    try:
        private_pem = private_path.read_bytes()
        public_pem = public_path.read_bytes()
    except OSError as exc:
        raise CiError(f"cannot read key files in {key_dir}: {exc}") from exc
    if not private_pem or not public_pem:
        raise CiError(f"key files in {key_dir} must not be empty")
    serialization, Ed25519PrivateKey, Ed25519PublicKey = _require_crypto()
    try:
        private_key = serialization.load_pem_private_key(private_pem, password=None)
    except Exception as exc:
        raise CiError(f"invalid Ed25519 private key {private_path}: {exc}") from exc
    if not isinstance(private_key, Ed25519PrivateKey):
        raise CiError(f"invalid private key {private_path}: not an Ed25519 private key")
    try:
        public_key = serialization.load_pem_public_key(public_pem)
    except Exception as exc:
        raise CiError(f"invalid Ed25519 public key {public_path}: {exc}") from exc
    if not isinstance(public_key, Ed25519PublicKey):
        raise CiError(f"invalid public key {public_path}: not an Ed25519 public key")
    try:
        derived_raw = private_key.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw
        )
        given_raw = public_key.public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw
        )
    except Exception as exc:
        raise CiError(f"cannot compare the key pair in {key_dir}: {exc}") from exc
    if derived_raw != given_raw:
        raise CiError(
            f"private key {private_path} and public key {public_path} do not match: refusing to set a "
            "mismatched pair (signed workflow runs would fail verification). "
            "Regenerate a matching pair with `rmtool ci keys --out DIR`."
        )
    return {
        "key_dir": str(key_dir),
        "private_path": str(private_path),
        "public_path": str(public_path),
        "private_b64": base64.b64encode(private_pem).decode("ascii"),
        "public_b64": base64.b64encode(public_pem).decode("ascii"),
        "fingerprint": hashlib.sha256(public_pem).hexdigest(),
        "private_pem": private_pem.decode("utf-8", errors="replace"),
        "public_pem": public_pem.decode("utf-8", errors="replace"),
    }


def _pair_redaction_values(pair: dict[str, Any]) -> tuple[str, ...]:
    candidates = [
        pair["private_b64"],
        pair["public_b64"],
        pair["private_pem"],
        pair["private_pem"].strip(),
        pair["public_pem"],
        pair["public_pem"].strip(),
    ]
    return tuple(dict.fromkeys(value for value in candidates if value))


def _redact(text: str, secrets: Iterable[str] = ()) -> str:
    """Scrub known secret values and any PEM block from *text*."""
    if not text:
        return text
    out = text
    for value in sorted({value for value in secrets if value}, key=len, reverse=True):
        out = out.replace(value, REDACTED)
    return _PEM_BLOCK_RE.sub(REDACTED, out)


def _decode_output(data: bytes | None) -> str:
    if not data:
        return ""
    return data.decode("utf-8", errors="replace").strip()


def _cap_output(text: str, limit: int = 4000) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n... ({len(text) - limit} more characters truncated)"


def _snip(text: str, limit: int = 500) -> str:
    flat = " ".join(text.split())
    if len(flat) <= limit:
        return flat
    return flat[:limit] + "..."


def _find_gh() -> str:
    path = shutil.which("gh")
    if not path:
        raise CiError(
            "GitHub CLI 'gh' was not found on PATH: install it from https://cli.github.com/ and "
            "authenticate with `gh auth login` (or set GH_TOKEN), then re-run "
            "(use --dry-run to preview without gh)"
        )
    return path


def _gh_call(
    args: list[str], *, stdin: bytes | None = None, timeout: float = 60.0
) -> tuple[str, subprocess.CompletedProcess[bytes]]:
    """Run ``gh`` non-interactively with *stdin* (never pass secret values in argv)."""
    gh = _find_gh()
    display = "gh " + " ".join(args)
    env = dict(os.environ)
    env["GH_PROMPT_DISABLED"] = "1"
    env["NO_COLOR"] = "1"
    try:
        proc = subprocess.run(
            [gh, *args],
            input=stdin,
            capture_output=True,
            timeout=timeout,
            env=env,
        )
    except subprocess.TimeoutExpired as exc:
        raise GhFailure(
            f"{display} timed out after {timeout:g}s",
            kind="timeout",
            command=display,
            returncode=None,
        ) from exc
    except OSError as exc:
        raise CiError(f"cannot execute gh ({gh}): {exc}") from exc
    return display, proc


def _classify_gh_error(stderr: str) -> tuple[str, str]:
    """Map gh stderr to an actionable error kind + hint."""
    text = stderr.lower()
    if any(
        token in text
        for token in (
            "gh auth login",
            "not logged in",
            "no oauth token",
            "bad credentials",
            "authentication",
            "http 401",
            "requires authentication",
            "token is invalid",
            "not authenticated",
            "please run: gh auth",
        )
    ):
        return (
            "auth",
            "hint: authenticate GitHub CLI with `gh auth login` (or set GH_TOKEN with access to the repository)",
        )
    if any(
        token in text
        for token in (
            "http 403",
            "forbidden",
            "resource not accessible",
            "insufficient",
            "not authorized",
            "permission",
            "must have",
            "needs the",
        )
    ):
        return (
            "permission",
            "hint: the GitHub token lacks permission to manage Actions secrets "
            "(needs classic 'repo' scope or fine-grained 'Secrets' read/write on the repository)",
        )
    if any(
        token in text
        for token in ("could not resolve to a repository", "repository not found", "http 404", "not found")
    ):
        return "repo_not_found", "hint: verify --repo OWNER/REPO and that the token can access it"
    if any(
        token in text
        for token in (
            "error connecting",
            "dial tcp",
            "no such host",
            "timeout",
            "timed out",
            "connection refused",
            "proxy",
            "tls",
            "i/o timeout",
        )
    ):
        return "network", "hint: check network/proxy connectivity and retry"
    return "gh_error", "hint: run `gh auth status` and check repository access, then retry"


def _gh_failure(
    display: str,
    proc: subprocess.CompletedProcess[bytes],
    *,
    step: str,
    repo: str,
    redact: Iterable[str] = (),
) -> GhFailure:
    stdout = _cap_output(_redact(_decode_output(proc.stdout), redact))
    stderr = _cap_output(_redact(_decode_output(proc.stderr), redact))
    kind, hint = _classify_gh_error(stderr)
    detail = _snip(stderr or stdout)
    message = f"gh {step} failed for {repo} (exit {proc.returncode})"
    if detail:
        message += f": {detail}"
    if hint:
        message += f"\n{hint}"
    return GhFailure(
        message,
        kind=kind,
        command=display,
        returncode=proc.returncode,
        stdout=stdout,
        stderr=stderr,
        hint=hint,
    )


def _reattach_message(failure: GhFailure, message: str) -> GhFailure:
    """Return a copy of *failure* with a longer context message (gh details kept)."""
    return GhFailure(
        message,
        kind=failure.gh["kind"],
        command=failure.gh["command"],
        returncode=failure.gh["returncode"],
        stdout=failure.gh["stdout"],
        stderr=failure.gh["stderr"],
        hint=failure.hint,
    )


def _is_not_found(stderr: str) -> bool:
    return re.search(r"\b404\b|not found|no such secret|does not exist", stderr, re.IGNORECASE) is not None


def _unsupported_json_flag(stderr: str) -> bool:
    text = stderr.lower()
    if "--json" not in text:
        return False
    return any(
        token in text
        for token in (
            "unknown flag",
            "unknown shorthand",
            "flag provided but not defined",
            "unrecognized",
            "not defined",
            "invalid flag",
        )
    )


def _parse_secret_list_json(text: str) -> list[dict[str, Any]] | None:
    stripped = text.strip()
    if not stripped:
        return []
    try:
        data = json.loads(stripped)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, list):
        return None
    entries: list[dict[str, Any]] = []
    for item in data:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str):
            return None
        updated = item.get("updatedAt", item.get("updated_at"))
        entries.append({"name": item["name"], "updated_at": str(updated) if updated else None})
    return entries


def _parse_secret_list_plain(text: str) -> list[dict[str, Any]]:
    """Parse the plain ``gh secret list`` table (older gh releases without --json)."""
    entries: list[dict[str, Any]] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or "no secrets" in stripped.lower():
            continue
        parts = stripped.split(None, 1)
        if parts[0].upper() == "NAME" and (len(parts) == 1 or "UPDATED" in parts[1].upper()):
            continue
        updated = parts[1].strip() if len(parts) > 1 else ""
        entries.append({"name": parts[0], "updated_at": updated or None})
    return entries


def _list_secrets(repo: str) -> list[dict[str, Any]]:
    """Return ``[{"name", "updated_at"}]`` from ``gh secret list`` (never values)."""
    display, proc = _gh_call(["secret", "list", "--repo", repo, "--json", "name,updatedAt"])
    if proc.returncode == 0:
        entries = _parse_secret_list_json(_decode_output(proc.stdout))
        if entries is not None:
            return entries
        stdout = _cap_output(_decode_output(proc.stdout))
        raise GhFailure(
            f"gh secret list returned unexpected JSON for {repo}",
            kind="gh_error",
            command=display,
            returncode=proc.returncode,
            stdout=stdout,
            stderr=_cap_output(_decode_output(proc.stderr)),
            hint="hint: check `gh --version` and repository access",
        )
    stderr = _decode_output(proc.stderr)
    if _unsupported_json_flag(stderr):
        # Older gh releases lack `gh secret list --json`; fall back to the plain table.
        plain_display, plain_proc = _gh_call(["secret", "list", "--repo", repo])
        if plain_proc.returncode == 0:
            return _parse_secret_list_plain(_decode_output(plain_proc.stdout))
        raise _gh_failure(plain_display, plain_proc, step="secret list", repo=repo)
    raise _gh_failure(display, proc, step="secret list", repo=repo)


def _classify_secret_entries(entries: list[dict[str, Any]]) -> dict[str, Any]:
    by_name = {entry["name"]: entry for entry in entries}
    status: list[dict[str, Any]] = []
    present: list[str] = []
    missing: list[str] = []
    for name in SIGN_SECRETS:
        entry = by_name.get(name)
        if entry is None:
            missing.append(name)
            status.append({"name": name, "present": False, "updated_at": None})
        else:
            present.append(name)
            status.append({"name": name, "present": True, "updated_at": entry.get("updated_at")})
    if len(present) == len(SIGN_SECRETS):
        state = "configured"
    elif not present:
        state = "absent"
    else:
        state = "incomplete"
    return {"secrets": status, "present": present, "missing": missing, "state": state}


def _secrets_payload(action: str | None, repo: str | None, *, dry_run: bool = False) -> dict[str, Any]:
    """Base JSON payload shared by all ``ci secrets`` actions/reports."""
    return {
        "tool": TOOL_VERSION,
        "command": "ci",
        "ok": True,
        "mode": "secrets",
        "action": action,
        "repo": repo,
        "dry_run": dry_run,
        "key_dir": None,
        "fingerprint": None,
        "fingerprint_alg": None,
        "gh": None,
        "set": [],
        "failed": [],
        "not_attempted": [],
        "deleted": [],
        "already_absent": [],
        "verified": False,
        "secrets": None,
        "present": None,
        "missing": None,
        "state": "unknown",
        "planned": [],
        "warnings": [],
        "errors": [],
        "next_steps": [],
    }


def _fail_payload(payload: dict[str, Any], failure: GhFailure) -> dict[str, Any]:
    payload["ok"] = False
    payload["error"] = failure.message
    payload["errors"] = [failure.message]
    payload["gh"] = failure.gh
    return payload


def _set_next_steps(repo: str, key_dir: Path, fingerprint: str) -> list[str]:
    pub_shown = _display_path(str(key_dir / KEY_PUBLIC_FILE))
    return [
        f"Publish {pub_shown} with its SHA-256 fingerprint {fingerprint} as the trust anchor; "
        "commit only the public key (never ed25519.key or *.key.b64).",
        "Make sure the repository workflow is the signed variant: rmtool ci init --sign "
        "(commit .github/workflows/rm-mod.yml).",
        f"Rotate later: rmtool ci keys --out NEW_DIR -> publish old+new fingerprints -> "
        f"rmtool ci secrets --repo {repo} --key-dir NEW_DIR (both secrets are updated together).",
        f"Revoke: rmtool ci secrets --repo {repo} --revoke (existing signatures stay valid; retire the old fingerprint).",
        f"Check current state: rmtool ci secrets --repo {repo} --status",
    ]


def _revoke_next_steps(repo: str) -> list[str]:
    return [
        "Workflow runs without both secrets now emit ::warning:: and pack an UNSIGNED archive "
        "(fork PRs never receive secrets).",
        "Existing signed archives/signatures remain valid: retire the old public key fingerprint from your "
        "trust anchor (README/release notes) and announce that it is no longer current.",
        f"If the private key may have leaked, rotate to a new pair: rmtool ci keys --out NEW_DIR -> "
        f"publish the new public key + fingerprint -> rmtool ci secrets --repo {repo} --key-dir NEW_DIR.",
        f"Check current state: rmtool ci secrets --repo {repo} --status",
    ]


def _status_guidance(state: str, present: list[str], repo: str) -> tuple[list[str], list[str]]:
    warnings: list[str] = []
    next_steps: list[str] = []
    if state == "incomplete":
        only = present[0] if present else "one secret"
        warnings.append(
            f"only {only} is set; signed workflow runs fail fast with ::error:: until both secrets are set "
            "or both are removed"
        )
        next_steps.append(
            f"set the matching pair: rmtool ci secrets --repo {repo} --key-dir DIR "
            f"(or clear the partial configuration: rmtool ci secrets --repo {repo} --revoke)"
        )
    elif state == "absent":
        next_steps.append(
            f"signing is disabled: workflow runs warn and pack an UNSIGNED archive; "
            f"set both secrets with rmtool ci secrets --repo {repo} --key-dir DIR"
        )
    return warnings, next_steps


def _build_set_dry_run(repo: str, key_dir: Path, pair: dict[str, Any]) -> dict[str, Any]:
    payload = _secrets_payload("set", repo, dry_run=True)
    payload["key_dir"] = str(key_dir)
    payload["fingerprint"] = pair["fingerprint"]
    payload["fingerprint_alg"] = "sha256"
    payload["planned"] = [
        f"gh secret set {SIGN_SECRET_KEY} --repo {repo}",
        f"gh secret set {SIGN_SECRET_PUB} --repo {repo}",
        f"gh secret list --repo {repo} --json name,updatedAt",
    ]
    payload["secrets"] = [{"name": name, "present": None, "updated_at": None} for name in SIGN_SECRETS]
    return payload


def _build_revoke_dry_run(repo: str) -> dict[str, Any]:
    payload = _secrets_payload("revoke", repo, dry_run=True)
    payload["warnings"] = [REVOKE_WARNING]
    payload["planned"] = [
        f"gh secret list --repo {repo} --json name,updatedAt",
        f"gh secret delete {SIGN_SECRET_KEY} --repo {repo}",
        f"gh secret delete {SIGN_SECRET_PUB} --repo {repo}",
    ]
    return payload


def run_status(repo: str) -> dict[str, Any]:
    """``ci secrets --status``: list which signing secrets exist (never values)."""
    payload = _secrets_payload("status", repo)
    try:
        entries = _list_secrets(repo)
    except GhFailure as failure:
        return _fail_payload(payload, failure)
    payload.update(_classify_secret_entries(entries))
    payload["verified"] = True
    warnings, next_steps = _status_guidance(payload["state"], payload["present"], repo)
    payload["warnings"] = warnings
    payload["next_steps"] = next_steps
    return payload


def _set_failure(
    payload: dict[str, Any],
    failure: GhFailure,
    *,
    set_names: list[str],
    failed: list[str],
    not_attempted: list[str],
    repo: str,
) -> dict[str, Any]:
    payload["set"] = list(set_names)
    payload["failed"] = list(failed)
    payload["not_attempted"] = list(not_attempted)
    payload["verified"] = False
    payload["state"] = "unknown"
    message = failure.message
    if set_names:
        what = f"set {', '.join(set_names)}; failed {', '.join(failed)}"
        if not_attempted:
            what += f"; not attempted {', '.join(not_attempted)}"
        payload["warnings"].append(
            f"secrets are now INCONSISTENT ({what}): signed workflow runs fail fast until both are set or both are removed"
        )
        message += (
            f"\npartially configured: {what}. The secrets are now INCONSISTENT and signed workflow runs "
            f"fail fast; re-run `rmtool ci secrets --repo {repo} --key-dir DIR` with the matching pair to "
            f"finish, or `rmtool ci secrets --repo {repo} --revoke` to clear both."
        )
    return _fail_payload(payload, _reattach_message(failure, message))


def run_set(repo: str, key_dir: Path, pair: dict[str, Any], *, verify: bool = True) -> dict[str, Any]:
    """``ci secrets --key-dir DIR``: set both secrets via stdin, then verify names."""
    payload = _secrets_payload("set", repo)
    payload["key_dir"] = str(key_dir)
    payload["fingerprint"] = pair["fingerprint"]
    payload["fingerprint_alg"] = "sha256"
    redact = _pair_redaction_values(pair)
    values = ((SIGN_SECRET_KEY, pair["private_b64"]), (SIGN_SECRET_PUB, pair["public_b64"]))
    set_names: list[str] = []
    for index, (name, value) in enumerate(values):
        remaining = [item for item, _ in values[index:]]
        try:
            display, proc = _gh_call(["secret", "set", name, "--repo", repo], stdin=value.encode("ascii"))
        except GhFailure as failure:
            return _set_failure(
                payload,
                failure,
                set_names=set_names,
                failed=[name],
                not_attempted=remaining[1:],
                repo=repo,
            )
        if proc.returncode == 0:
            set_names.append(name)
            continue
        failure = _gh_failure(display, proc, step=f"secret set {name}", repo=repo, redact=redact)
        return _set_failure(
            payload,
            failure,
            set_names=set_names,
            failed=[name],
            not_attempted=remaining[1:],
            repo=repo,
        )
    payload["set"] = set_names
    if not verify:
        payload["secrets"] = [{"name": name, "present": None, "updated_at": None} for name in SIGN_SECRETS]
        payload["warnings"].append("--no-verify: both secrets were set but not confirmed with `gh secret list`")
        payload["next_steps"] = _set_next_steps(repo, key_dir, pair["fingerprint"])
        return payload
    try:
        entries = _list_secrets(repo)
    except GhFailure as failure:
        message = (
            failure.message
            + f"\nboth secrets were set on {repo}, but verifying them with `gh secret list` failed; "
            f"run `rmtool ci secrets --repo {repo} --status` (or `--revoke` to clear both) before "
            "relying on signed workflow runs."
        )
        payload["warnings"].append("both secrets were set, but verification with `gh secret list` failed")
        return _fail_payload(payload, _reattach_message(failure, message))
    payload.update(_classify_secret_entries(entries))
    payload["verified"] = True
    if payload["state"] == "configured":
        payload["next_steps"] = _set_next_steps(repo, key_dir, pair["fingerprint"])
        return payload
    missing = payload["missing"]
    payload["ok"] = False
    payload["verified"] = False
    payload["warnings"].append(f"secrets are inconsistent after setting: missing {', '.join(missing)}")
    message = (
        f"set both secrets on {repo}, but `gh secret list` does not list: {', '.join(missing)}; the "
        "configuration is incomplete/inconsistent and signed workflow runs fail fast. "
        f"Re-run `rmtool ci secrets --repo {repo} --key-dir DIR` or clear both with "
        f"`rmtool ci secrets --repo {repo} --revoke`."
    )
    payload["error"] = message
    payload["errors"] = [message]
    return payload


def _revoke_failure(
    payload: dict[str, Any],
    failure: GhFailure,
    *,
    deleted: list[str],
    failed: list[str],
    not_attempted: list[str],
    already_absent: list[str],
    before: dict[str, dict[str, Any]],
    repo: str,
) -> dict[str, Any]:
    payload["deleted"] = list(deleted)
    payload["failed"] = list(failed)
    payload["not_attempted"] = list(not_attempted)
    payload["already_absent"] = list(already_absent)
    payload["verified"] = False
    remaining = [name for name in SIGN_SECRETS if name in set(failed) | set(not_attempted)]
    payload["present"] = remaining
    payload["missing"] = [name for name in SIGN_SECRETS if name not in remaining]
    payload["secrets"] = [
        {
            "name": name,
            "present": name in remaining,
            "updated_at": before.get(name, {}).get("updated_at") if name in remaining else None,
        }
        for name in SIGN_SECRETS
    ]
    if len(remaining) == len(SIGN_SECRETS):
        payload["state"] = "configured"
    elif remaining:
        payload["state"] = "incomplete"
    else:
        payload["state"] = "absent"
    what = f"deleted {', '.join(deleted) or 'none'}; failed {', '.join(failed)}"
    if not_attempted:
        what += f"; not attempted {', '.join(not_attempted)}"
    warning = f"revocation incomplete: {what}; remaining secrets: {', '.join(remaining) or 'none'}"
    payload["warnings"].append(warning)
    message = (
        failure.message
        + f"\nrevocation incomplete ({what}). Remaining secrets: {', '.join(remaining) or 'none'}; "
        f"re-run `rmtool ci secrets --repo {repo} --revoke` to finish (or set a matching pair with "
        "`--key-dir`). Existing signatures remain valid either way."
    )
    return _fail_payload(payload, _reattach_message(failure, message))


def run_revoke(repo: str) -> dict[str, Any]:
    """``ci secrets --revoke``: delete both secrets (absent tolerated) and verify."""
    payload = _secrets_payload("revoke", repo)
    payload["warnings"].append(REVOKE_WARNING)
    try:
        entries = _list_secrets(repo)
    except GhFailure as failure:
        return _fail_payload(payload, failure)
    before = {entry["name"]: entry for entry in entries}
    present_before = [name for name in SIGN_SECRETS if name in before]
    already_absent: list[str] = [name for name in SIGN_SECRETS if name not in before]
    deleted: list[str] = []
    for index, name in enumerate(present_before):
        remaining = present_before[index + 1:]
        try:
            display, proc = _gh_call(["secret", "delete", name, "--repo", repo])
        except GhFailure as failure:
            return _revoke_failure(
                payload,
                failure,
                deleted=deleted,
                failed=[name],
                not_attempted=remaining,
                already_absent=already_absent,
                before=before,
                repo=repo,
            )
        if proc.returncode == 0:
            deleted.append(name)
            continue
        stderr = _decode_output(proc.stderr)
        if _is_not_found(stderr):
            # Vanished between list and delete: tolerate as already absent.
            already_absent.append(name)
            continue
        failure = _gh_failure(display, proc, step=f"secret delete {name}", repo=repo)
        return _revoke_failure(
            payload,
            failure,
            deleted=deleted,
            failed=[name],
            not_attempted=remaining,
            already_absent=already_absent,
            before=before,
            repo=repo,
        )
    payload["deleted"] = deleted
    payload["already_absent"] = already_absent
    try:
        after = _list_secrets(repo)
    except GhFailure as failure:
        message = (
            failure.message
            + f"\nall signing secrets were deleted or already absent on {repo}, but confirming with "
            f"`gh secret list` failed; run `rmtool ci secrets --repo {repo} --status` to verify."
        )
        payload["warnings"].append("revocation completed, but verification with `gh secret list` failed")
        return _fail_payload(payload, _reattach_message(failure, message))
    payload.update(_classify_secret_entries(after))
    payload["verified"] = True
    if payload["state"] == "absent":
        payload["next_steps"] = _revoke_next_steps(repo)
        return payload
    remaining_names = payload["present"]
    payload["ok"] = False
    payload["verified"] = False
    payload["failed"] = list(remaining_names)
    payload["warnings"].append(f"revocation incomplete: gh secret list still reports {', '.join(remaining_names)}")
    message = (
        f"deleted the signing secrets on {repo}, but `gh secret list` still reports: "
        f"{', '.join(remaining_names)}; re-run `rmtool ci secrets --repo {repo} --revoke` or check "
        "token permissions/repository access."
    )
    payload["error"] = message
    payload["errors"] = [message]
    return payload


def run_secrets(args: Any) -> int:
    """Execute ``rmtool ci secrets``; returns 0 ok, 1 gh operation failure, 2 fatal."""
    as_json = bool(getattr(args, "json", False))
    dry_run = bool(getattr(args, "dry_run", False))
    raw_repo = getattr(args, "repo", None)
    action: str | None = None
    repo: str | None = None
    key_dir: Path | None = None
    fingerprint: str | None = None
    try:
        action = resolve_secrets_action(args)
        repo = normalize_repo(raw_repo)
        if action == "set":
            raw_key_dir = getattr(args, "key_dir", None)
            if raw_key_dir is None or str(raw_key_dir).strip() == "":
                raise CiError(
                    "--key-dir DIR is required to set secrets (directory containing ed25519.key and "
                    "ed25519.pub; create one with `rmtool ci keys --out DIR`)"
                )
            key_dir = resolve_key_path(raw_key_dir, source="--key-dir")
            if not key_dir.is_dir():
                raise CiError(
                    f"--key-dir is not a directory: {key_dir} "
                    "(create a key pair with `rmtool ci keys --out DIR`)"
                )
            pair = load_key_pair(key_dir)
            fingerprint = pair["fingerprint"]
            if dry_run:
                payload = _build_set_dry_run(repo, key_dir, pair)
            else:
                payload = run_set(
                    repo, key_dir, pair, verify=not bool(getattr(args, "no_verify", False))
                )
        elif action == "revoke":
            payload = _build_revoke_dry_run(repo) if dry_run else run_revoke(repo)
        else:
            payload = run_status(repo)
    except CiError as exc:
        message = str(exc)
        _print_error(message)
        if as_json:
            repo_shown: str | None = repo
            if repo_shown is None and isinstance(raw_repo, str) and raw_repo.strip():
                repo_shown = raw_repo.strip()
            payload = _secrets_payload(action, repo_shown, dry_run=dry_run)
            payload["key_dir"] = str(key_dir) if key_dir is not None else None
            payload["fingerprint"] = fingerprint
            payload["fingerprint_alg"] = "sha256" if fingerprint else None
            payload["ok"] = False
            payload["error"] = message
            payload["errors"] = [message]
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 2
    if payload["ok"]:
        if as_json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print(format_secrets_message(payload))
        return 0
    message = payload.get("error") or "gh operation failed"
    _print_error(message)
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 1


# --------------------------------------------------------------------------- ci secrets formatting


def _format_set_message(payload: dict[str, Any]) -> str:
    repo = payload["repo"]
    lines = [
        f"set GitHub Actions secrets on {repo} (base64 PEM via stdin; secret values are never printed)"
    ]
    for name in SIGN_SECRETS:
        lines.append(f"  {name}: set")
    lines.append(f"  key dir: {_display_path(payload['key_dir'])}")
    lines.append(f"  public key SHA-256 fingerprint: {payload['fingerprint']}")
    if payload["verified"]:
        lines.append("  verified with gh secret list: both secrets present (signing configured)")
    else:
        lines.append(
            f"  verification: skipped (--no-verify); check with: rmtool ci secrets --repo {repo} --status"
        )
    for warning in payload["warnings"]:
        lines.append(f"warning: {warning}")
    lines.append("Next steps:")
    lines += [f"  {index}. {step}" for index, step in enumerate(payload["next_steps"], 1)]
    return "\n".join(lines)


def _format_revoke_message(payload: dict[str, Any]) -> str:
    repo = payload["repo"]
    lines = [f"revoked GitHub Actions signing secrets on {repo}"]
    for name in SIGN_SECRETS:
        if name in payload["deleted"]:
            status = "deleted"
        elif name in payload["already_absent"]:
            status = "already absent"
        else:
            status = "unchanged"
        lines.append(f"  {name}: {status}")
    if payload["verified"]:
        lines.append("  verified with gh secret list: neither secret is present")
    for warning in payload["warnings"]:
        lines.append(f"warning: {warning}")
    lines.append("Next steps:")
    lines += [f"  {index}. {step}" for index, step in enumerate(payload["next_steps"], 1)]
    return "\n".join(lines)


def _format_status_message(payload: dict[str, Any]) -> str:
    repo = payload["repo"]
    lines = [f"repository: {repo}"]
    for item in payload["secrets"]:
        if item["present"]:
            updated = f"updated {item['updated_at']}" if item["updated_at"] else "updated time unknown"
            lines.append(f"  {item['name']}: present ({updated})")
        else:
            lines.append(f"  {item['name']}: absent")
    state = payload["state"]
    meaning = {
        "configured": "both secrets are set; signed workflow runs sign and verify archives",
        "incomplete": "only one secret is set; workflow runs fail fast with ::error:: until both are set or both are removed",
        "absent": "neither secret is set; workflow runs emit ::warning:: and pack an UNSIGNED archive",
    }.get(state, state)
    lines.append(f"  signing state: {state} ({meaning})")
    for warning in payload["warnings"]:
        lines.append(f"warning: {warning}")
    if payload["next_steps"]:
        lines.append("Next steps:")
        lines += [f"  {index}. {step}" for index, step in enumerate(payload["next_steps"], 1)]
    return "\n".join(lines)


def _format_dry_run_message(payload: dict[str, Any]) -> str:
    repo = payload["repo"]
    action = payload["action"]
    lines = [f"dry-run: no GitHub changes will be made (repo: {repo})"]
    if action == "set":
        lines.append(
            f"  key dir: {_display_path(payload['key_dir'])} (Ed25519 pair validated; "
            f"public key SHA-256 fingerprint: {payload['fingerprint']})"
        )
        lines.append(
            "  planned commands (secret values are piped via stdin, never placed on the command line):"
        )
    else:
        lines.append(
            f"  action: revoke both CI signing secrets ({SIGN_SECRET_KEY}, {SIGN_SECRET_PUB})"
        )
        lines.append("  only secrets reported by `gh secret list` are deleted; absent secrets are left untouched")
        lines.append("  planned commands:")
    for command in payload["planned"]:
        lines.append(f"    {command}")
    for warning in payload["warnings"]:
        lines.append(f"warning: {warning}")
    return "\n".join(lines)


def format_secrets_message(payload: dict[str, Any]) -> str:
    """Human summary for ``rmtool ci secrets`` (never includes secret values)."""
    action = payload["action"]
    if action == "status":
        return _format_status_message(payload)
    if payload["dry_run"]:
        return _format_dry_run_message(payload)
    if action == "revoke":
        return _format_revoke_message(payload)
    return _format_set_message(payload)
