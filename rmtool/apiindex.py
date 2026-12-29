"""Read-only search over the RM API documentation, SDK and examples.

The authoritative RM API material lives in the MHGUXX-Relink checkout:
``docs/RUNTIME-MODS-*.md`` plus the SDK headers/Lua libraries/examples under
``sdk/runtime-mod/``.  This module never writes to the Relink tree.
"""

from __future__ import annotations

from pathlib import Path

from .relink import RelinkRepo

#: Docs that describe the author-facing RM API, tutorial and monster hooks.
DOC_GLOBS = ("docs/RUNTIME-MODS-*.md",)

#: Extensions searched under sdk/runtime-mod (headers, Lua libs, examples).
SDK_EXTENSIONS = ("*.md", "*.h", "*.lua", "*.c", "*.rs")

#: Skip machine-generated caches if someone ran Python inside sdk/.
EXCLUDED_PARTS = {"__pycache__", ".git"}

API_DOC_REL = "docs/RUNTIME-MODS-API.md"


def api_files(repo: RelinkRepo) -> list[Path]:
    """Return documentation/SDK/example files in a stable order."""
    files: set[Path] = set()
    for pattern in DOC_GLOBS:
        for path in sorted(repo.root.glob(pattern)):
            if path.is_file():
                files.add(path)
    sdk_root = repo.sdk_dir
    if sdk_root.is_dir():
        for extension in SDK_EXTENSIONS:
            for path in sorted(sdk_root.rglob(extension)):
                if path.is_file() and not (EXCLUDED_PARTS & set(path.parts)):
                    files.add(path)
    return sorted(files, key=lambda p: (0 if p.parent == repo.root / "docs" else 1, str(p.relative_to(repo.root))))


def search(repo: RelinkRepo, query: str, limit: int = 80) -> list[dict[str, object]]:
    """Return matching lines (all whitespace-separated terms must match)."""
    terms = [term.casefold() for term in query.split() if term]
    if not terms or limit <= 0:
        return []
    matches: list[dict[str, object]] = []
    for path in api_files(repo):
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        relative = path.relative_to(repo.root).as_posix()
        for number, line in enumerate(lines, 1):
            folded = line.casefold()
            if all(term in folded for term in terms):
                matches.append({"file": relative, "line": number, "text": line.strip()[:400]})
                if len(matches) >= limit:
                    return matches
    return matches


def headings(repo: RelinkRepo, limit: int = 120) -> list[dict[str, object]]:
    """List markdown headings of docs/RUNTIME-MODS-API.md."""
    path = repo.root / API_DOC_REL
    if not path.is_file():
        return []
    out: list[dict[str, object]] = []
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    for number, line in enumerate(lines, 1):
        stripped = line.lstrip()
        if stripped.startswith("#"):
            out.append({"file": API_DOC_REL, "line": number, "text": stripped[:400]})
            if len(out) >= limit:
                break
    return out


def stats(repo: RelinkRepo) -> dict[str, int]:
    """Counts used by ``rmtool info`` (best effort, read-only)."""
    files = api_files(repo)
    total_lines = 0
    for path in files:
        try:
            total_lines += sum(1 for _ in path.open("r", encoding="utf-8", errors="replace"))
        except OSError:
            continue
    docs = [p for p in files if p.parent == repo.root / "docs"]
    doc_lines = 0
    for path in docs:
        try:
            doc_lines += sum(1 for _ in path.open("r", encoding="utf-8", errors="replace"))
        except OSError:
            continue
    return {"files": len(files), "lines": total_lines, "docs": len(docs), "doc_lines": doc_lines}
