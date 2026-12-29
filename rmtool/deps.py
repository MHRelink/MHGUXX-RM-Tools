"""Dependency, version, conflict and load-order analyzer for RM API mods (M3).

Pure Python, read-only: parses ``mod.ini`` manifests in a sibling mod root
(``runtime_mods/``-style: each mod is a sub-folder containing ``mod.ini``) and
reports how a target mod (or a whole installed set) resolves.

Semantics
---------
Manifest parsing, semver parsing, range matching, dependency/conflict/load
order checks and cycle reporting follow upstream ``rmod_check.py`` and the
runtime loader (``runtime/runtime_mod.c``):

* Sections: ``[mod]``, ``[dependencies]``, ``[optional_dependencies]``,
  ``[conflicts]``, ``[load_order]`` (``after``/``before``).  Unknown sections,
  bad section headers / lines, bad ids, invalid versions and invalid ranges
  are reported as manifest issues instead of crashing.
* Required dependency: must be installed, loadable, and its version must
  match the range.  Missing/unsatisfied/invalid required dependencies are
  errors.
* Optional dependency: absent is normal (warning, then skipped); when present
  its version must match the range (warning when not) and the peer is ordered
  before the dependent.  A present-but-invalid optional peer is a warning.
* Conflict: when the target is installed, loadable and its version matches
  the range, the declaring mod fails to load (error).
* ``load_order`` ``after``/``before``: soft ordering constraints.  Missing,
  invalid or self references are warnings (the runtime ignores them); a
  dependency/load-order cycle is an error because the runtime refuses to load
  all mods in the cycle.
* A mod referencing itself in any dependency section is an error.
* Duplicate mod ids in the siblings root: the first mod in folder-name order
  is canonical for resolution/ordering; later duplicates get a ``duplicate-id``
  error and are excluded from the order graph.
* Duplicate dependency entries (same id twice in one section or across
  sections) are an error, mirroring ``parse_manifest`` in the runtime.

Differences from upstream ``rmod_check.py`` (intentional)
---------------------------------------------------------
* Severity follows this tool's deps contract: a missing or mismatched
  *required* dependency is an error, while a missing/mismatched *optional*
  dependency is a warning (upstream ``rmod_check.py`` warns for a missing
  required sibling and errors for a present optional version mismatch; the
  runtime does fail a mod whose present optional dependency mismatches, so
  ``rmtool check`` remains authoritative for runtime loadability).
* ``load_order`` targets that are missing/invalid are reported (warnings);
  upstream only validates target id syntax.
* Duplicate sibling ids and duplicate dependency entries are reported.
* Ranges use the documented/runtime grammar (see above), and every AND/OR
  alternative is validated instead of short-circuiting.
* ``order`` and ``cycles`` cover the whole in-scope graph (dependency,
  optional and ``load_order`` constraints), with reverse ``load_order``
  constraints on the target included in a mod-folder scope.

Version ranges
--------------
The documented grammar (``sdk/runtime-mod/README.md``, ``mod.ini.example``)
and the runtime C implementation are accepted: bare exact versions (``1.2.3``),
wildcards (``1.2.x``/``1.*``), comparisons (``>= > <= < = ==``), ``^`` and
``~`` (npm-style 0.x rules), Maven intervals (``[1.0.0,2.0.0)``,
``(1.0.0,2.0.0]``, ``[1.0.0]``), comma/space = AND, ``||`` = OR, ``*`` = any,
plus ``-pre`` prereleases (release > prerelease).  Note: upstream
``rmod_check.py`` currently rejects bare exact versions and mis-splits
intervals on the comma; this module follows the documented/runtime behaviour
so valid runtime manifests are not flagged.  All ``||`` alternatives and AND
tokens are validated (no short-circuit), so an invalid token in a later
alternative is still reported as ``bad-range``.

Scope
-----
* ``target`` is a mod folder (contains ``mod.ini``; a path to ``mod.ini``
  itself is accepted) or a directory of sibling mods.
* Siblings root = explicit ``siblings`` argument, else the parent of the mod
  folder, else the target directory itself.
* Mod-folder target: the report covers the target plus installed, structurally
  valid mods reachable through dependency/optional/load-order references, plus
  valid mods whose ``load_order`` constrains the target itself (so the order
  around the target includes mods that must load before/after it).  Invalid
  peers are not expanded into the scope; they are reported through
  ``peer-invalid`` / ``load-order-invalid`` issues (whose message embeds the
  peer's first manifest problem).
  Dependency/conflict/load-order declarations of mods outside the scope (for
  example another mod sharing the same dependency) are not reported.
* Sibling-root target: every mod in the root is in scope (plus any mods from an
  explicit ``siblings`` root) and all declarations are evaluated.
* ``order`` contains the structurally valid mods in scope, topologically sorted
  (dependencies and optional deps before dependents, ``load_order`` respected,
  ties broken by folder-name discovery order).  Mods with fatal manifest
  errors are excluded.  When a cycle exists, the acyclic prefix comes first and
  remaining cycle members are appended in discovery order (like upstream
  ``rmod_list.py``); details are in ``cycles`` and ``issues``.
  Graph errors (missing deps, active conflicts, cycles) do not remove a
  structurally valid mod from ``order``.
* ``mods`` lists every mod in scope in folder-name order; in the sibling-root
  mode that includes invalid mods and duplicate-id losers.
* In a mod folder context, a mod's version range matching is skipped for
  malformed ranges (``bad-range`` is reported instead) and for peers with
  invalid/missing versions (``peer-invalid``).

Issue codes
-----------
Manifest-level (error; the mod is excluded from ``order`` and treated as
not loadable by dependents): ``bad-manifest``, ``bad-id``, ``bad-version``,
``bad-range``, ``id-mismatch``, ``duplicate-dependency``, ``duplicate-id``,
``self-dependency``, ``self-conflict``.

Dependency/conflict/order checks: ``missing-dependency`` (error for required,
warning for optional), ``version-mismatch`` (error for required, warning for
optional), ``peer-invalid`` (error for required dependency, warning for
optional dependency / conflict target / load_order targets), ``conflict``
(error), ``load-order-missing`` / ``load-order-invalid`` / ``load-order-self``
(warnings), ``dependency-cycle`` / ``load-order-cycle`` (errors).

Report schema (JSON-serialisable, deterministic order)
------------------------------------------------------
``{tool, command, target, siblings, ok, mods, edges, conflicts, load_order,
order, cycles, issues, errors, warnings}`` where

* ``mods``: ``[{id, dir, version, kind}]`` (``version`` = raw manifest value or
  ``""``, ``kind`` defaults to ``"lua"``).
* ``edges``: ``[{from, to, range, optional, installed, installed_version,
  satisfied, issue}]``; ``issue`` is an issue code or ``None``; ``satisfied``
  means installed + loadable peer + matching range.
* ``conflicts``: ``[{from, to, range, installed, installed_version, conflict}]``.
* ``load_order``: ``[{mod, after, before}]`` for mods declaring well-formed
  constraints (declaration order, duplicates removed).
* ``order``: ``[mod id, ...]``; ``cycles``: ``[[a, b, a], ...]``.
* ``issues``: ``[{severity, code, mod, peer, range, message}]`` in a stable
  phase order (manifest issues, dependency checks, conflict checks, load-order
  checks, cycles); ``errors`` / ``warnings`` are the corresponding
  ``"<mod>: <message>"`` strings.
* ``ok`` is ``True`` when no error-severity issue exists.

Suggested CLI wiring (Lead owns ``rmtool/cli.py``)::

    rmtool deps TARGET [--siblings DIR] [--json]

Exit codes: 0 = ``ok``, 1 = errors (valid JSON is still printed with
``--json``), 2 = fatal ``DepsError`` (target/siblings missing, no mods found).
The command is purely local and does not need a Relink checkout.
"""

from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

__all__ = [
    "DepsError",
    "analyze",
    "format_text",
    "SemVer",
    "parse_version",
    "ver_cmp",
    "range_matches",
    "range_valid",
]

KNOWN_SECTIONS = ("mod", "dependencies", "optional_dependencies", "conflicts", "load_order")
DEP_SECTIONS = ("dependencies", "optional_dependencies", "conflicts")
LOAD_ORDER_KEYS = ("after", "before")

MOD_ID_RE = re.compile(r"[A-Za-z0-9._-]{1,48}")
_INLINE_COMMENT_RE = re.compile(r"\s[#;]")
_VERSION_RE = re.compile(
    r"^(\d+)(?:\.(\d+))?(?:\.(\d+))?(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$"
)
_RANGE_OP_RE = re.compile(r"^(>=|<=|==|=|>|<|\^|~)?\s*(.+)$")


class DepsError(RuntimeError):
    """Fatal problem: missing target/siblings directory, no mods, unreadable root."""


# --------------------------------------------------------------------------- semver and ranges
# Mirrors upstream rmod_check.py (parse_version / ver_cmp / range syntax) with
# the documented bare-exact and Maven-interval forms also accepted, matching
# runtime_mod.c::range_satisfies.


class SemVer:
    """Parsed version: numeric triple, optional prerelease, component count."""

    __slots__ = ("major", "minor", "patch", "pre", "parts")

    def __init__(self, major: int = 0, minor: int = 0, patch: int = 0, pre: str = "", parts: int = 3):
        self.major = major
        self.minor = minor
        self.patch = patch
        self.pre = pre
        self.parts = parts

    def __repr__(self) -> str:
        text = f"{self.major}.{self.minor}.{self.patch}"
        return text + (f"-{self.pre}" if self.pre else "")


def parse_version(s: str) -> SemVer | None:
    """Parse ``MAJOR[.MINOR[.PATCH]][-pre][+build]`` (leading ``v`` allowed)."""
    if not isinstance(s, str):
        return None
    s = s.strip()
    if s[:1] in ("v", "V"):
        s = s[1:]
    match = _VERSION_RE.match(s)
    if not match:
        return None
    parts = 1 + (match.group(2) is not None) + (match.group(3) is not None)
    vals = [int(match.group(1)), int(match.group(2) or 0), int(match.group(3) or 0)]
    if any(v > 999999 for v in vals):
        return None
    return SemVer(vals[0], vals[1], vals[2], match.group(4) or "", parts)


def _pre_id_cmp(a: str, b: str) -> int:
    an, bn = a.isdigit(), b.isdigit()
    if an and bn:
        ai, bi = int(a), int(b)
        return (ai > bi) - (ai < bi)
    if an != bn:
        return -1 if an else 1
    return (a > b) - (a < b)


def _pre_cmp(a: str, b: str) -> int:
    aa, bb = a.split("."), b.split(".")
    for x, y in zip(aa, bb):
        cmp = _pre_id_cmp(x, y)
        if cmp:
            return cmp
    return (len(aa) > len(bb)) - (len(aa) < len(bb))


def ver_cmp(a: SemVer, b: SemVer) -> int:
    """Compare two parsed versions: -1/0/1; release sorts after prerelease."""
    for x, y in ((a.major, b.major), (a.minor, b.minor), (a.patch, b.patch)):
        if x != y:
            return -1 if x < y else 1
    if not a.pre and not b.pre:
        return 0
    if not a.pre:
        return 1
    if not b.pre:
        return -1
    return _pre_cmp(a.pre, b.pre)


def _split_range_tokens(alt: str) -> list[str]:
    """Split one ``||`` alternative into AND tokens.

    Commas/whitespace separate tokens, except inside a Maven interval
    (``[1.0.0, 2.0.0)``) which stays one token.  Upstream Python splits on the
    comma unconditionally, which breaks intervals; runtime_mod.c parses them
    as a unit and so do we.
    """
    tokens: list[str] = []
    i, n = 0, len(alt)
    while i < n:
        while i < n and (alt[i].isspace() or alt[i] == ","):
            i += 1
        if i >= n:
            break
        if alt[i] in "[(":
            j = i + 1
            while j < n and alt[j] not in "])":
                j += 1
            if j < n:
                tokens.append(alt[i : j + 1].strip())
                i = j + 1
            else:
                tokens.append(alt[i:].strip())
                break
        else:
            j = i
            while j < n and not alt[j].isspace() and alt[j] != ",":
                j += 1
            tokens.append(alt[i:j])
            i = j
    return tokens


def _range_token(v: SemVer, tok: str) -> bool:
    tok = tok.strip()
    if not tok or tok == "*":
        return True
    if tok[0] in "[(":
        if tok[-1] not in "])":
            raise ValueError(f"unterminated interval '{tok}'")
        lo_inc, hi_inc = tok[0] == "[", tok[-1] == "]"
        inside = tok[1:-1]
        if "," not in inside:
            if not (lo_inc and hi_inc):
                raise ValueError(f"single-version interval needs [x]: '{tok}'")
            a = parse_version(inside)
            if a is None:
                raise ValueError(f"invalid version in '{tok}'")
            return ver_cmp(v, a) == 0
        lo_s, hi_s = (x.strip() for x in inside.split(",", 1))
        lo = None
        hi = None
        if lo_s:
            lo = parse_version(lo_s)
            if lo is None:
                raise ValueError(f"invalid lower bound in '{tok}'")
        if hi_s:
            hi = parse_version(hi_s)
            if hi is None:
                raise ValueError(f"invalid upper bound in '{tok}'")
        # Both bounds are parsed before matching so malformed intervals are
        # always reported (upstream short-circuits before parsing the other
        # bound, which hides errors from range validation).
        if lo is not None:
            cmp = ver_cmp(v, lo)
            if cmp < 0 or (cmp == 0 and not lo_inc):
                return False
        if hi is not None:
            cmp = ver_cmp(v, hi)
            if cmp > 0 or (cmp == 0 and not hi_inc):
                return False
        return True
    match = _RANGE_OP_RE.match(tok)
    if not match:
        raise ValueError(f"invalid range token '{tok}'")
    op, rest = match.group(1) or "", match.group(2).strip()
    if not op and ("x" in rest.lower() or "*" in rest):
        want: list[int] = []
        for part in rest.split("."):
            if part.lower() in ("x", "*"):
                break
            if not part.isdigit():
                raise ValueError(f"invalid wildcard version '{tok}'")
            want.append(int(part))
        got = [v.major, v.minor, v.patch]
        return got[: len(want)] == want
    a = parse_version(rest)
    if a is None:
        raise ValueError(f"invalid version '{rest}' in '{tok}'")
    cmp = ver_cmp(v, a)
    if op == "":
        return cmp == 0
    if op == ">=":
        return cmp >= 0
    if op == "<=":
        return cmp <= 0
    if op in ("=", "=="):
        return cmp == 0
    if op == ">":
        return cmp > 0
    if op == "<":
        return cmp < 0
    if op == "^":
        if a.major > 0:
            hi = SemVer(a.major + 1, 0, 0)
        elif a.parts == 1:
            hi = SemVer(1, 0, 0)
        elif a.minor > 0:
            hi = SemVer(0, a.minor + 1, 0)
        elif a.parts == 2:
            hi = SemVer(0, 1, 0)
        else:
            hi = SemVer(0, 0, a.patch + 1)
        return cmp >= 0 and ver_cmp(v, hi) < 0
    if op == "~":
        hi = SemVer(a.major + 1, 0, 0) if a.parts == 1 else SemVer(a.major, a.minor + 1, 0)
        return cmp >= 0 and ver_cmp(v, hi) < 0
    raise ValueError(f"invalid range operator in '{tok}'")


def _validate_range(rng: str | None) -> None:
    """Validate every alternative/token of a range; raises ``ValueError``."""
    if rng is None:
        return
    if rng.strip() in ("", "*"):
        return
    probe = SemVer(0, 0, 0)
    for alt in rng.split("||"):
        alt = alt.strip()
        if not alt:
            continue
        for tok in _split_range_tokens(alt):
            _range_token(probe, tok)


def range_matches(version: str, rng: str | None) -> bool:
    """Return whether ``version`` satisfies range ``rng``.

    Raises ``ValueError`` for an invalid version or range token.
    """
    v = parse_version(version)
    if v is None:
        raise ValueError(f"invalid version '{version}'")
    if rng is None or rng.strip() in ("", "*"):
        return True
    for alt in rng.split("||"):
        alt = alt.strip()
        if not alt:
            continue
        toks = _split_range_tokens(alt)
        if all(_range_token(v, tok) for tok in toks):
            return True
    return False


def range_valid(rng: str | None) -> tuple[bool, str]:
    """Validate a range string; returns ``(ok, error)`` without raising."""
    try:
        _validate_range(rng)
    except ValueError as exc:
        return False, str(exc)
    return True, ""


# --------------------------------------------------------------------------- manifests


@dataclass
class _DepDecl:
    """One well-formed dependency/conflict declaration from a manifest."""

    id: str
    range: str
    section: str
    optional: bool = False
    self_ref: bool = False


@dataclass
class _Mod:
    """Parsed sibling mod: manifest metadata, declarations and manifest issues."""

    id: str
    folder: str
    dir: Path
    version: str
    version_parsed: SemVer | None
    kind: str
    valid: bool
    manifest_issues: list[dict] = field(default_factory=list)
    manifest_problem: str | None = None
    dep_decls: list[_DepDecl] = field(default_factory=list)
    conflict_decls: list[_DepDecl] = field(default_factory=list)
    after: list[str] = field(default_factory=list)
    before: list[str] = field(default_factory=list)


def _make_issue(
    severity: str,
    code: str,
    mod: str | None,
    message: str,
    *,
    peer: str | None = None,
    range_: str | None = None,
) -> dict:
    return {"severity": severity, "code": code, "mod": mod, "peer": peer, "range": range_, "message": message}


def _dedupe(items) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _parse_ini(text: str) -> tuple[dict[str, dict[str, str]], list[str], list[tuple[str, str, str]]]:
    """Parse ``mod.ini`` like upstream ``parse_ini_sections``.

    Returns ``(sections, problems, dep_lines)``: a last-value-wins section map
    (``[mod]`` is the default section), parse problems (without the ``mod.ini:``
    prefix), and every dependency/conflict line in file order (so duplicate
    entries can be detected like the runtime does).
    """
    sections: dict[str, dict[str, str]] = {"mod": {}}
    problems: list[str] = []
    dep_lines: list[tuple[str, str, str]] = []
    cur = "mod"
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith(";"):
            continue
        if line.startswith("["):
            if not line.endswith("]") or len(line) < 3:
                problems.append(f"line {lineno}: bad section header")
                continue
            cur = line[1:-1].strip()
            sections.setdefault(cur, {})
            continue
        if "=" not in line:
            problems.append(f"line {lineno}: expected key = value")
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        value = _INLINE_COMMENT_RE.split(value, maxsplit=1)[0].strip()
        if not key:
            problems.append(f"line {lineno}: empty key")
            continue
        sections.setdefault(cur, {})[key] = value
        if cur in DEP_SECTIONS:
            dep_lines.append((cur, key, value))
    return sections, problems, dep_lines


def _load_mod(mod_dir: Path) -> _Mod:
    """Parse one ``mod.ini`` and collect manifest-level issues (never raises)."""
    folder = mod_dir.name
    issues: list[dict] = []
    fatal = False
    first_problem: str | None = None

    def add_issue(code: str, message: str, *, peer: str | None = None, range_: str | None = None) -> None:
        nonlocal fatal, first_problem
        issues.append(_make_issue("error", code, None, message, peer=peer, range_=range_))
        fatal = True
        if first_problem is None:
            first_problem = message[len("mod.ini: ") :] if message.startswith("mod.ini: ") else message

    mod_id = folder
    version = ""
    version_parsed: SemVer | None = None
    kind = "lua"
    dep_decls: list[_DepDecl] = []
    conflict_decls: list[_DepDecl] = []
    after: list[str] = []
    before: list[str] = []

    text: str | None = None
    try:
        text = (mod_dir / "mod.ini").read_text(encoding="utf-8")
    except UnicodeDecodeError:
        add_issue("bad-manifest", "mod.ini: not valid UTF-8")
    except OSError as exc:
        add_issue("bad-manifest", f"mod.ini: cannot read ({exc})")

    if text is not None:
        sections, problems, dep_lines = _parse_ini(text)
        for problem in problems:
            add_issue("bad-manifest", f"mod.ini: {problem}")
        for section in sections:
            if section not in KNOWN_SECTIONS:
                add_issue("bad-manifest", f"mod.ini: unknown section [{section}]")

        meta = sections.get("mod", {})
        raw_id = meta.get("id", "")
        if not raw_id:
            add_issue("bad-manifest", "mod.ini: missing required field 'id'")
        else:
            mod_id = raw_id
            if raw_id != folder:
                add_issue("id-mismatch", f"mod.ini: id '{raw_id}' does not match folder name '{folder}'")
            if not MOD_ID_RE.fullmatch(raw_id):
                add_issue("bad-id", "mod.ini: id may only use [A-Za-z0-9._-], up to 48 chars")
        raw_version = meta.get("version", "")
        if not raw_version:
            add_issue("bad-manifest", "mod.ini: missing required field 'version'")
        else:
            version = raw_version
            version_parsed = parse_version(raw_version)
            if version_parsed is None:
                add_issue("bad-version", f"mod.ini: invalid version '{raw_version}' (use MAJOR.MINOR.PATCH[-pre])")
        kind = meta.get("kind") or "lua"

        # Dependency declarations in file order; duplicate ids are rejected the
        # same way runtime parse_manifest does (across all three sections).
        seen_dep: set[str] = set()
        for section, dep_id, raw_range in dep_lines:
            dep_range = raw_range or "*"
            if not MOD_ID_RE.fullmatch(dep_id):
                add_issue("bad-id", f"mod.ini: [{section}] bad mod id '{dep_id}'", peer=dep_id, range_=dep_range)
                continue
            if dep_id in seen_dep:
                add_issue("duplicate-dependency", f"mod.ini: duplicate dependency entry '{dep_id}'", peer=dep_id, range_=dep_range)
                continue
            ok, why = range_valid(dep_range)
            if not ok:
                add_issue(
                    "bad-range",
                    f"mod.ini: [{section}] bad version range for '{dep_id}' ('{dep_range}'): {why}",
                    peer=dep_id,
                    range_=dep_range,
                )
                continue
            seen_dep.add(dep_id)
            self_ref = dep_id == mod_id
            if self_ref:
                code = "self-conflict" if section == "conflicts" else "self-dependency"
                add_issue(code, f"mod.ini: [{section}] '{dep_id}' refers to this mod itself", peer=dep_id, range_=dep_range)
            decl = _DepDecl(id=dep_id, range=dep_range, section=section, optional=section == "optional_dependencies", self_ref=self_ref)
            if section == "conflicts":
                conflict_decls.append(decl)
            else:
                dep_decls.append(decl)

        # [load_order]: only after/before keys; bad target ids are manifest errors.
        order_sec = sections.get("load_order", {})
        for key in order_sec:
            if key not in LOAD_ORDER_KEYS:
                add_issue("bad-manifest", f"mod.ini: unknown [load_order] key '{key}' (after|before)")
        for key, dest in (("after", after), ("before", before)):
            for tok in _dedupe(t for t in re.split(r"[,\s]+", order_sec.get(key, "")) if t):
                if not MOD_ID_RE.fullmatch(tok):
                    add_issue("bad-id", f"mod.ini: [load_order] {key} has bad mod id '{tok}'", peer=tok)
                    continue
                dest.append(tok)

    for issue in issues:
        issue["mod"] = mod_id
    return _Mod(
        id=mod_id,
        folder=folder,
        dir=mod_dir,
        version=version,
        version_parsed=version_parsed,
        kind=kind,
        valid=not fatal,
        manifest_issues=issues,
        manifest_problem=first_problem,
        dep_decls=dep_decls,
        conflict_decls=conflict_decls,
        after=after,
        before=before,
    )


# --------------------------------------------------------------------------- discovery


def _sort_dirs(dirs: list[Path]) -> list[Path]:
    """Deduplicate resolved mod directories and sort by folder name (stable)."""
    unique: dict[Path, None] = {}
    for mod_dir in dirs:
        unique.setdefault(mod_dir.resolve(), None)
    return sorted(unique, key=lambda p: (p.name.casefold(), p.name, str(p)))


def _discover_mod_dirs(root: Path) -> list[Path]:
    """Return mod sub-folders (directory containing ``mod.ini``) under ``root``."""
    try:
        entries = list(root.iterdir())
    except OSError as exc:
        raise DepsError(f"cannot scan {root}: {exc}") from exc
    found: list[Path] = []
    for entry in entries:
        try:
            if entry.is_dir() and (entry / "mod.ini").is_file():
                found.append(entry.resolve())
        except OSError:
            continue
    return _sort_dirs(found)


def _resolve_target(target: str | Path) -> tuple[Path, bool]:
    """Resolve ``target`` to ``(directory, is_mod_dir)``."""
    raw = Path(target).expanduser()
    if raw.is_file() and raw.name.lower() == "mod.ini":
        raw = raw.parent
    if not raw.exists():
        raise DepsError(f"target not found: {raw}")
    if not raw.is_dir():
        raise DepsError(f"target is not a directory: {raw}")
    resolved = raw.resolve()
    return resolved, (resolved / "mod.ini").is_file()


def _resolve_siblings(siblings: str | Path) -> Path:
    raw = Path(siblings).expanduser()
    if not raw.exists():
        raise DepsError(f"siblings directory not found: {raw}")
    if not raw.is_dir():
        raise DepsError(f"siblings is not a directory: {raw}")
    return raw.resolve()


# --------------------------------------------------------------------------- checks


def _eval_dep(mod: _Mod, decl: _DepDecl, by_id: dict[str, _Mod]) -> tuple[dict, dict | None]:
    """Evaluate one dependency/optional declaration; returns ``(edge, issue|None)``."""
    if decl.self_ref:
        edge = {
            "from": mod.id,
            "to": decl.id,
            "range": decl.range,
            "optional": decl.optional,
            "installed": True,
            "installed_version": mod.version or None,
            "satisfied": False,
            "issue": "self-dependency",
        }
        return edge, None  # manifest issue already emitted for the self reference

    peer = by_id.get(decl.id)
    if peer is None:
        if decl.optional:
            rng_part = "" if decl.range == "*" else f" ({decl.range})"
            message = f"mod.ini: optional dependency '{decl.id}'{rng_part} is not installed (skipped)"
            issue = _make_issue("warning", "missing-dependency", mod.id, message, peer=decl.id, range_=decl.range)
        else:
            message = (
                f"mod.ini: required dependency '{decl.id}' is not in a sibling mod folder "
                "(it must be installed; runtime refuses to load without it)"
            )
            issue = _make_issue("error", "missing-dependency", mod.id, message, peer=decl.id, range_=decl.range)
        edge = {
            "from": mod.id,
            "to": decl.id,
            "range": decl.range,
            "optional": decl.optional,
            "installed": False,
            "installed_version": None,
            "satisfied": False,
            "issue": "missing-dependency",
        }
        return edge, issue

    installed_version = peer.version or None
    if not peer.valid:
        problem = peer.manifest_problem or "invalid manifest"
        if decl.optional:
            message = f"mod.ini: optional dependency '{decl.id}' is present but cannot load: {problem}; skipped"
            issue = _make_issue("warning", "peer-invalid", mod.id, message, peer=decl.id, range_=decl.range)
        else:
            message = f"mod.ini: required dependency '{decl.id}' is installed but cannot load: {problem}"
            issue = _make_issue("error", "peer-invalid", mod.id, message, peer=decl.id, range_=decl.range)
        edge = {
            "from": mod.id,
            "to": decl.id,
            "range": decl.range,
            "optional": decl.optional,
            "installed": True,
            "installed_version": installed_version,
            "satisfied": False,
            "issue": "peer-invalid",
        }
        return edge, issue

    try:
        satisfied = range_matches(peer.version, decl.range)
    except ValueError:
        satisfied = False
    edge = {
        "from": mod.id,
        "to": decl.id,
        "range": decl.range,
        "optional": decl.optional,
        "installed": True,
        "installed_version": installed_version,
        "satisfied": satisfied,
        "issue": None if satisfied else "version-mismatch",
    }
    if satisfied:
        return edge, None
    severity = "warning" if decl.optional else "error"
    kind = "optional" if decl.optional else "required"
    message = f"mod.ini: {kind} dependency '{decl.id}' needs {decl.range}, sibling is {peer.version}"
    issue = _make_issue(severity, "version-mismatch", mod.id, message, peer=decl.id, range_=decl.range)
    return edge, issue


def _eval_conflict(mod: _Mod, decl: _DepDecl, by_id: dict[str, _Mod]) -> tuple[dict, dict | None]:
    """Evaluate one conflict declaration; returns ``(conflict_entry, issue|None)``."""
    if decl.self_ref:
        entry = {
            "from": mod.id,
            "to": decl.id,
            "range": decl.range,
            "installed": True,
            "installed_version": mod.version or None,
            "conflict": True,
        }
        return entry, None  # manifest issue already emitted for the self reference

    peer = by_id.get(decl.id)
    if peer is None:
        entry = {
            "from": mod.id,
            "to": decl.id,
            "range": decl.range,
            "installed": False,
            "installed_version": None,
            "conflict": False,
        }
        return entry, None

    installed_version = peer.version or None
    if not peer.valid:
        problem = peer.manifest_problem or "invalid manifest"
        message = f"mod.ini: conflict target '{decl.id}' is installed but cannot load: {problem}; no conflict"
        issue = _make_issue("warning", "peer-invalid", mod.id, message, peer=decl.id, range_=decl.range)
        entry = {
            "from": mod.id,
            "to": decl.id,
            "range": decl.range,
            "installed": True,
            "installed_version": installed_version,
            "conflict": False,
        }
        return entry, issue

    try:
        active = range_matches(peer.version, decl.range)
    except ValueError:
        active = False
    entry = {
        "from": mod.id,
        "to": decl.id,
        "range": decl.range,
        "installed": True,
        "installed_version": installed_version,
        "conflict": active,
    }
    if not active:
        return entry, None
    message = f"mod.ini: conflicts with sibling '{decl.id}' version {peer.version} (range {decl.range})"
    issue = _make_issue("error", "conflict", mod.id, message, peer=decl.id, range_=decl.range)
    return entry, issue


def _append_load_order_issues(mod: _Mod, by_id: dict[str, _Mod], issues: list[dict]) -> None:
    """Emit warnings for load_order targets that are self/missing/invalid."""
    for kind, tokens in (("after", mod.after), ("before", mod.before)):
        for tok in tokens:
            if tok == mod.id:
                issues.append(
                    _make_issue(
                        "warning",
                        "load-order-self",
                        mod.id,
                        f"mod.ini: [load_order] {kind} references this mod itself (ignored)",
                        peer=tok,
                    )
                )
                continue
            peer = by_id.get(tok)
            if peer is None:
                issues.append(
                    _make_issue(
                        "warning",
                        "load-order-missing",
                        mod.id,
                        f"mod.ini: [load_order] {kind} references '{tok}', which is not installed; ignored by the runtime",
                        peer=tok,
                    )
                )
            elif not peer.valid:
                problem = peer.manifest_problem or "invalid manifest"
                issues.append(
                    _make_issue(
                        "warning",
                        "load-order-invalid",
                        mod.id,
                        f"mod.ini: [load_order] {kind} references '{tok}', which cannot load: {problem}; ignored by the runtime",
                        peer=tok,
                    )
                )


def _find_cycles(adj: dict[str, list[str]], rank: dict[str, int]) -> list[list[str]]:
    """Enumerate elementary cycles in a "waits-for" graph deterministically.

    Each cycle starts at its minimum-rank node and follows ``adj`` (node ->
    prerequisites it waits for); the repeated start node closes the path, e.g.
    ``[a, b, a]``.  Cycles are returned in minimum-node discovery order.
    """
    cycles: list[list[str]] = []
    for start in sorted(adj, key=lambda mid: rank[mid]):
        start_rank = rank[start]
        path = [start]
        on_path = {start}
        # Iterative DFS (no recursion limit on large/cyclic graphs).
        stack: list[tuple[str, int]] = [(start, 0)]
        while stack:
            node, index = stack[-1]
            neighbors = adj.get(node, ())
            if index >= len(neighbors):
                stack.pop()
                on_path.remove(path.pop())
                continue
            nxt = neighbors[index]
            stack[-1] = (node, index + 1)
            if nxt == start:
                cycles.append(path + [start])
            elif nxt not in on_path and rank[nxt] > start_rank:
                path.append(nxt)
                on_path.add(nxt)
                stack.append((nxt, 0))
    return cycles


# --------------------------------------------------------------------------- analyze


def analyze(target: str | Path, *, siblings: str | Path | None = None) -> dict:
    """Analyze dependencies/versions/conflicts/load order for a mod or mod root.

    ``target`` may be a mod directory (contains ``mod.ini``; a path to the
    ``mod.ini`` file itself is accepted) or a directory whose sub-folders are
    sibling mods.  ``siblings`` overrides the sibling root: for a mod folder it
    defaults to the folder's parent; for a root directory it defaults to the
    target itself (an explicit different root is merged in as extra siblings).

    Returns a deterministic JSON-serialisable report; see the module docstring
    for the schema.  Raises :class:`DepsError` for fatal path/usage problems.
    """
    target_dir, mod_mode = _resolve_target(target)
    siblings_arg = _resolve_siblings(siblings) if siblings is not None else None

    if mod_mode:
        siblings_root = siblings_arg if siblings_arg is not None else target_dir.parent
        dirs = _discover_mod_dirs(siblings_root)
        if target_dir not in dirs:
            dirs = _sort_dirs(dirs + [target_dir])
    else:
        siblings_root = siblings_arg if siblings_arg is not None else target_dir
        target_dirs = _discover_mod_dirs(target_dir)
        if not target_dirs:
            raise DepsError(f"no mods found in {target_dir}")
        if siblings_arg is not None and siblings_arg != target_dir:
            dirs = _sort_dirs(target_dirs + _discover_mod_dirs(siblings_arg))
        else:
            dirs = target_dirs
    dir_index = {mod_dir: index for index, mod_dir in enumerate(dirs)}

    # Parse every discovered manifest; malformed ones become issues, not crashes.
    mods = [_load_mod(mod_dir) for mod_dir in dirs]

    # Canonical mod per id: first in folder-name order wins; later duplicates
    # are flagged and excluded from ordering/resolution.
    by_id: dict[str, _Mod] = {}
    for mod in mods:
        winner = by_id.get(mod.id)
        if winner is None:
            by_id[mod.id] = mod
            continue
        message = f"duplicate mod id '{mod.id}' (also at {winner.dir})"
        mod.manifest_issues.append(_make_issue("error", "duplicate-id", mod.id, message))
        mod.valid = False
        if mod.manifest_problem is None:
            mod.manifest_problem = message
    valid_ids = {mid for mid, mod in by_id.items() if mod.valid}

    # Scope graph.  Forward: dependency/optional/load_order peers (only existing,
    # valid mods are expanded).  Reverse load_order: valid mods whose ordering
    # constraint touches the target itself, so constraints on the target are
    # visible without pulling in every mod that merely shares a dependency.
    # Reverse dependency/conflict links are deliberately not followed.
    fwd: dict[str, set[str]] = {mid: set() for mid in by_id}
    rev_order: dict[str, set[str]] = {mid: set() for mid in by_id}
    for mid, mod in by_id.items():
        refs: set[str] = {decl.id for decl in mod.dep_decls}
        refs.update(mod.after)
        refs.update(mod.before)
        for ref in refs:
            if ref != mid and ref in valid_ids:
                fwd[mid].add(ref)
        if mid in valid_ids:
            for tok in mod.after + mod.before:
                if tok in valid_ids and tok != mid:
                    rev_order[tok].add(mid)

    if mod_mode:
        seed_mod = next((mod for mod in mods if mod.dir == target_dir), None)
        if seed_mod is None:
            raise DepsError(f"no mod found at {target_dir}")
        seed_id = seed_mod.id
        closure_ids = {seed_id}
        queue: deque[str] = deque([seed_id])
        while queue:
            mid = queue.popleft()
            neighbors = set(fwd.get(mid, ()))
            if mid == seed_id and mid in valid_ids:
                neighbors |= rev_order.get(mid, ())
            for nxt in sorted(neighbors):
                if nxt in by_id and nxt not in closure_ids:
                    closure_ids.add(nxt)
                    queue.append(nxt)
    else:
        closure_ids = set(by_id)

    analyzed_mods = [mod for mod in mods if mod.id in closure_ids]
    canonical_mods = sorted((by_id[mid] for mid in closure_ids), key=lambda mod: dir_index[mod.dir])

    # Ordering graph over structurally valid canonical mods in scope.
    graph_mods = [mod for mod in canonical_mods if mod.valid]
    graph_index = {mod.id: index for index, mod in enumerate(graph_mods)}
    prereq: dict[str, set[str]] = {mod.id: set() for mod in graph_mods}
    dep_edges: set[tuple[str, str]] = set()
    order_edges: set[tuple[str, str]] = set()
    for mod in graph_mods:
        for decl in mod.dep_decls:
            if decl.id in graph_index and decl.id != mod.id:
                prereq[mod.id].add(decl.id)
                dep_edges.add((mod.id, decl.id))
        for kind, tokens in (("after", mod.after), ("before", mod.before)):
            for tok in tokens:
                if tok == mod.id or tok not in graph_index:
                    continue
                if kind == "after":
                    prereq[mod.id].add(tok)
                    order_edges.add((mod.id, tok))
                else:
                    prereq[tok].add(mod.id)
                    order_edges.add((tok, mod.id))

    # Deterministic Kahn topological sort (ties by discovery order).  When a
    # cycle remains, append its members in discovery order like rmod_list.py.
    remaining = set(graph_index)
    order: list[str] = []
    while remaining:
        ready = sorted((mid for mid in remaining if not (prereq[mid] & remaining)), key=lambda mid: graph_index[mid])
        if not ready:
            order.extend(sorted(remaining, key=lambda mid: graph_index[mid]))
            break
        pick = ready[0]
        order.append(pick)
        remaining.remove(pick)

    adj = {mid: sorted(prereq[mid], key=lambda x: graph_index[x]) for mid in graph_index}
    cycles = _find_cycles(adj, graph_index)

    # Assemble report: issues in a stable phase order (manifest -> deps ->
    # conflicts -> load order -> cycles).
    issues: list[dict] = []
    for mod in analyzed_mods:
        issues.extend(mod.manifest_issues)

    edges: list[dict] = []
    for mod in canonical_mods:
        ordered_decls = [d for d in mod.dep_decls if not d.optional] + [d for d in mod.dep_decls if d.optional]
        for decl in ordered_decls:
            edge, issue = _eval_dep(mod, decl, by_id)
            edges.append(edge)
            if issue is not None:
                issues.append(issue)

    conflicts: list[dict] = []
    for mod in canonical_mods:
        for decl in mod.conflict_decls:
            entry, issue = _eval_conflict(mod, decl, by_id)
            conflicts.append(entry)
            if issue is not None:
                issues.append(issue)

    load_order: list[dict] = []
    for mod in canonical_mods:
        if mod.after or mod.before:
            load_order.append({"mod": mod.id, "after": list(mod.after), "before": list(mod.before)})
    for mod in canonical_mods:
        _append_load_order_issues(mod, by_id, issues)

    for cycle in cycles:
        path = " -> ".join(cycle)
        pairs = list(zip(cycle, cycle[1:]))
        is_dependency_cycle = any(pair in dep_edges for pair in pairs)
        code = "dependency-cycle" if is_dependency_cycle else "load-order-cycle"
        label = "dependency cycle" if is_dependency_cycle else "load-order cycle"
        issues.append(
            _make_issue(
                "error",
                code,
                cycle[0],
                f"mod.ini: {label}: {path}",
                peer=cycle[1] if len(cycle) > 1 else None,
            )
        )

    errors = [f"{issue['mod']}: {issue['message']}" if issue["mod"] else str(issue["message"]) for issue in issues if issue["severity"] == "error"]
    warnings = [f"{issue['mod']}: {issue['message']}" if issue["mod"] else str(issue["message"]) for issue in issues if issue["severity"] == "warning"]

    return {
        "tool": "rmtool",
        "command": "deps",
        "target": str(target_dir),
        "siblings": str(siblings_root),
        "ok": not errors,
        "mods": [{"id": mod.id, "dir": str(mod.dir), "version": mod.version, "kind": mod.kind} for mod in analyzed_mods],
        "edges": edges,
        "conflicts": conflicts,
        "load_order": load_order,
        "order": order,
        "cycles": cycles,
        "issues": issues,
        "errors": errors,
        "warnings": warnings,
    }


# --------------------------------------------------------------------------- human output


def _issues_of(report: dict) -> list[dict]:
    """Return issue dicts from a report (falling back to errors/warnings lists)."""
    issues = report.get("issues")
    if isinstance(issues, list):
        return [issue for issue in issues if isinstance(issue, dict)]
    out: list[dict] = []
    for severity, key in (("error", "errors"), ("warning", "warnings")):
        for message in report.get(key) or []:
            out.append({"severity": severity, "code": "", "mod": None, "peer": None, "range": None, "message": str(message)})
    return out


def format_text(report: dict) -> str:
    """Render an :func:`analyze` report as a human-readable summary."""
    lines: list[str] = []
    target = str(report.get("target") or "")
    siblings = str(report.get("siblings") or "")
    lines.append(f"target: {target}")
    lines.append(f"siblings: {siblings}")

    mods = [mod for mod in (report.get("mods") or []) if isinstance(mod, dict)]
    if not mods:
        lines.append("mods: none")
    else:
        lines.append(f"mods: {len(mods)}")
        for mod in mods:
            marker = " [target]" if target and str(mod.get("dir") or "") == target else ""
            version = mod.get("version") or "?"
            kind = mod.get("kind") or "?"
            lines.append(f"  {mod.get('id')} {version} ({kind})  {mod.get('dir') or ''}{marker}")

    edges = [edge for edge in (report.get("edges") or []) if isinstance(edge, dict)]
    if not edges:
        lines.append("dependencies: none")
    else:
        ok_count = missing_count = unsat_count = 0
        edge_lines: list[str] = []
        for edge in edges:
            installed = bool(edge.get("installed"))
            satisfied = bool(edge.get("satisfied"))
            issue = edge.get("issue")
            if not installed:
                status = "MISSING"
                missing_count += 1
            elif satisfied and not issue:
                status = "OK"
                ok_count += 1
            else:
                status = "UNSAT"
                unsat_count += 1
            details: list[str] = []
            if edge.get("optional"):
                details.append("optional")
            if installed:
                details.append(f"installed {edge.get('installed_version') or '?'}")
            else:
                details.append("not installed")
            if issue:
                details.append(str(issue))
            edge_lines.append(
                f"  [{status:<7}] {edge.get('from')} -> {edge.get('to')} {edge.get('range') or '*'} ({', '.join(details)})"
            )
        lines.append(
            f"dependencies: {len(edges)} ({ok_count} OK, {missing_count} MISSING, {unsat_count} UNSAT)"
        )
        lines.extend(edge_lines)

    conflicts = [entry for entry in (report.get("conflicts") or []) if isinstance(entry, dict)]
    if not conflicts:
        lines.append("conflicts: none")
    else:
        active_count = sum(1 for entry in conflicts if entry.get("conflict"))
        lines.append(f"conflicts: {len(conflicts)} ({active_count} active)")
        for entry in conflicts:
            status = "CONFLICT" if entry.get("conflict") else "clear"
            if entry.get("installed"):
                detail = f"installed {entry.get('installed_version') or '?'}"
            else:
                detail = "not installed"
            lines.append(
                f"  [{status:<8}] {entry.get('from')} -> {entry.get('to')} {entry.get('range') or '*'} ({detail})"
            )

    load_order = [entry for entry in (report.get("load_order") or []) if isinstance(entry, dict)]
    if load_order:
        lines.append(f"load_order: {len(load_order)}")
        for entry in load_order:
            parts: list[str] = []
            after = [str(tok) for tok in (entry.get("after") or [])]
            before = [str(tok) for tok in (entry.get("before") or [])]
            if after:
                parts.append("after " + ", ".join(after))
            if before:
                parts.append("before " + ", ".join(before))
            lines.append(f"  {entry.get('mod')}: {'; '.join(parts)}")

    order = [str(mid) for mid in (report.get("order") or [])]
    lines.append("order: " + (" -> ".join(order) if order else "(none)"))

    cycles = [cycle for cycle in (report.get("cycles") or []) if isinstance(cycle, (list, tuple))]
    if not cycles:
        lines.append("cycles: none")
    else:
        lines.append(f"cycles: {len(cycles)}")
        for cycle in cycles:
            lines.append("  " + " -> ".join(str(mid) for mid in cycle))

    issues = _issues_of(report)
    error_count = sum(1 for issue in issues if issue.get("severity") == "error")
    warning_count = len(issues) - error_count
    if not issues:
        lines.append("issues: none")
    else:
        lines.append(f"issues: {error_count} error(s), {warning_count} warning(s)")
        for issue in issues:
            severity = str(issue.get("severity") or "error")
            mod = issue.get("mod")
            prefix = f"[{mod}] " if mod else ""
            lines.append(f"  {severity:<7} {prefix}{issue.get('message') or ''}")

    ok = report.get("ok")
    if ok is None:
        ok = error_count == 0
    error_word = "error" if error_count == 1 else "errors"
    warning_word = "warning" if warning_count == 1 else "warnings"
    lines.append(f"result: {'ok' if ok else 'FAIL'} ({error_count} {error_word}, {warning_count} {warning_word})")
    return "\n".join(lines)
