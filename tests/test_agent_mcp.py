"""Tests for the external-agent interface: ``rmtool mcp``, ``rmtool agent *`` and the demo client.

Most tests are pure stdlib and use a fake MHGUXX-Relink checkout under
``$TMPDIR`` (``.work/tmp`` via the Makefile), so no game data, network or real
upstream checkout is required.  A few tests use the optional ``cryptography``
package (index signature verification) and the real git binary (``ci init``
layout); both are skipped when unavailable.  ``RealRelinkAgentTest`` runs only
when ``MHGUXX_RELINK`` (or ``RMTOOL_TEST_REAL_RELINK`` / a sibling checkout)
points at a real MHGUXX-Relink checkout.

Everything here is portable to Windows: ``sys.executable``, ``pathlib``,
``os.pathsep`` and no POSIX-only paths or shell commands.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import Any

from rmtool import agent as agent_mod
from rmtool import cli

try:  # ``unittest discover -s tests`` imports test modules as top-level modules.
    from test_release import HAS_CRYPTO, _FAKE_AUDIT, _FAKE_CHECK, _FAKE_PACK
except ImportError:  # ``python -m unittest tests.test_agent_mcp``
    from tests.test_release import HAS_CRYPTO, _FAKE_AUDIT, _FAKE_CHECK, _FAKE_PACK  # type: ignore[no-redef]

REPO = Path(__file__).resolve().parents[1]
TMP_ROOT = Path(os.environ.get("RMTOOL_TEST_TMP") or os.environ.get("TMPDIR") or (REPO / ".work" / "tmp"))
TMP_ROOT.mkdir(parents=True, exist_ok=True)
CLIENT = REPO / "examples" / "agent" / "mcp_client.py"

EXPECTED_READ_ONLY = (
    "doctor", "info", "catalog", "api", "check", "inspect", "audit", "explain", "deps", "load_plan", "motion_review", "log_review", "compat", "universal",
    "locale_report", "templates", "presets", "release_review", "index_verify", "coexist", "list",
)
EXPECTED_WRITE = ("new", "content_new", "content_batch", "release", "index", "ci_init", "pack", "install")
EXPECTED_TOOLS = EXPECTED_READ_ONLY + EXPECTED_WRITE


# --------------------------------------------------------------------------- fixture builders


def _write(path: Path, text: str | bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(text, bytes):
        path.write_bytes(text)
    else:
        path.write_text(text, encoding="utf-8")
    return path


def write_fake_relink(relink: Path) -> Path:
    """Create a fake MHGUXX-Relink checkout with JSON-capable SDK stubs."""
    sdk = relink / "sdk" / "runtime-mod"
    docs = relink / "docs"
    docs.mkdir(parents=True, exist_ok=True)
    _write(
        docs / "RUNTIME-MODS-API.md",
        "# RM API\n\n## Hooks\n\nrm.hook(address, phase, callback) registers a hook\n"
        "rm.event(name, prio, callback)\n\n## Events\n\nrm.hook examples\n",
    )
    _write(docs / "RUNTIME-MODS-GUIDE.md", "Tutorial: use rm.hook in main.lua\n")
    _write(sdk / "README.md", "SDK README\n")
    for name in ("mhgu.lua", "content.lua", "registry.lua"):
        _write(sdk / "lib" / name, "-- fake " + name + "\n")
    _write(
        sdk / "mod.ini.example",
        "[mod]\nid = my-mod\nname = My Mod\nversion = 1.0.0\nauthor = Your Name\nkind = lua\n"
        "api = 1\ngame = 1.4.0\nlua = main.lua\n",
    )
    _write(
        sdk / "wasm" / "rmod_wasm.h",
        '#define RM_IMPORT(name) __attribute__((import_module("rm"), import_name(name)))\n'
        'RM_IMPORT("rm_log") extern void rm_log(int level, const char *msg, int len);\n'
        'RM_IMPORT("rm_hook_add") extern int rm_hook_add(const char *p, int pl, int phase, int prio, int f);\n',
    )
    _write(relink / "tools" / "check_host_symbols.py", 'EXPORTS = ["runtime_mods_init", "rm_native_call_origin"]\n')
    _write(
        relink / "runtime" / "runtime_mod_gameplay.c",
        'static void init(void) {\n    rm_host_point_register("game.update", 1, 1);\n'
        '    runtime_mods_events_emit("host.frame", 0);\n}\n',
    )
    # Starter template inputs (gallery / `new --template`).
    _write(
        sdk / "examples" / "hello-f1" / "mod.ini",
        "[mod]\nid = hello-f1\nname = Hello F1\nversion = 1.0.0\nkind = lua\napi = 1\ngame = 1.4.0\nlua = main.lua\n",
    )
    _write(sdk / "examples" / "hello-f1" / "main.lua", "-- upstream hello-f1 example\n")
    _write(
        sdk / "examples" / "wasm-rust" / "Cargo.toml",
        '[package]\nname = "wasm-rust"\nversion = "0.1.0"\nedition = "2021"\n[lib]\ncrate-type = ["cdylib"]\n',
    )
    _write(sdk / "examples" / "wasm-rust" / "src" / "lib.rs", "#![no_std]\n// fake rust starter\n")
    _write(sdk / "examples" / "wasm-rust" / "wasm-rust.wasm", b"\x00asm\x01\x00\x00\x00")
    _write(
        sdk / "examples" / "wasm-rust" / "mod.ini",
        "[mod]\nid = wasm-rust\nname = WASM Rust\nversion = 1.0.0\nkind = wasm\nwasm = wasm-rust.wasm\napi = 1\ngame = 1.4.0\n",
    )
    # Upstream SDK tools: check/audit/pack stubs are shared with the release tests.
    _write(sdk / "rmod_check.py", _FAKE_CHECK)
    _write(sdk / "rmod_audit.py", _FAKE_AUDIT)
    _write(sdk / "rmod_pack.py", _FAKE_PACK)
    _write(
        sdk / "rmod_new.py",
        "import pathlib, sys\n"
        "args = sys.argv[1:]\n"
        "if not args:\n"
        "    print('rmod_new: MOD_ID required', file=sys.stderr); sys.exit(2)\n"
        "mod_id = args[0]\n"
        "def opt(name, default=None):\n"
        "    return args[args.index(name) + 1] if name in args else default\n"
        "dest = pathlib.Path(opt('--dest', '.'))\n"
        "kind = opt('--kind', 'lua')\n"
        "out = dest / mod_id\n"
        "if out.exists():\n"
        "    print('rmod_new: target already exists: ' + str(out), file=sys.stderr); sys.exit(1)\n"
        "out.mkdir(parents=True, exist_ok=True)\n"
        "lines = ['[mod]', 'id = ' + mod_id, 'name = ' + opt('--name', mod_id), 'version = 1.0.0',\n"
        "         'kind = ' + kind, 'api = 1', 'game = 1.4.0']\n"
        "if kind == 'lua': lines.append('lua = main.lua')\n"
        "if opt('--author'): lines.append('author = ' + opt('--author'))\n"
        "if opt('--description'): lines.append('description = ' + opt('--description'))\n"
        "(out / 'mod.ini').write_text('\\n'.join(lines) + '\\n', encoding='utf-8')\n"
        "(out / 'main.lua').write_text('-- fake starter\\n', encoding='utf-8')\n"
        "print('created ' + str(out) + ' (fake rmod_new.py, kind=' + kind + ')')\n",
    )
    _write(
        sdk / "rmod_list.py",
        "import json, pathlib, sys\n"
        "args = sys.argv[1:]\n"
        "as_json = '--json' in args\n"
        "roots = [a for a in args if not a.startswith('-')] or ['.']\n"
        "mods = []\n"
        "for raw in roots:\n"
        "    p = pathlib.Path(raw)\n"
        "    if p.is_file() and p.name.lower() == 'mod.ini':\n"
        "        dirs = [p.parent]\n"
        "    elif (p / 'mod.ini').is_file():\n"
        "        dirs = [p]\n"
        "    elif p.is_dir():\n"
        "        dirs = sorted(d for d in p.iterdir() if d.is_dir() and (d / 'mod.ini').is_file())\n"
        "    else:\n"
        "        dirs = []\n"
        "    for d in dirs:\n"
        "        meta = {}\n"
        "        for line in (d / 'mod.ini').read_text(encoding='utf-8', errors='replace').splitlines():\n"
        "            if '=' in line:\n"
        "                k, v = line.split('=', 1); meta[k.strip()] = v.strip()\n"
        "        mods.append({'id': meta.get('id', d.name), 'version': meta.get('version', '?'), 'dir': str(d)})\n"
        "if as_json:\n"
        "    print(json.dumps({'ok': True, 'mods': mods}, ensure_ascii=False))\n"
        "else:\n"
        "    for m in mods: print(m['id'], m['version'])\n"
        "sys.exit(0)\n",
    )
    return relink


def write_mod(
    root: Path,
    name: str = "demo-mod",
    *,
    version: str = "1.0.0",
    game: str = "1.4.0",
    api: str = "1",
    extra: str = "",
    main_lua: str | None = "-- demo mod\nrm.log(0, 'hello')\n",
    locales: dict[str, str] | None = None,
    files: dict[str, str] | None = None,
) -> Path:
    """Write a small lua mod; defaults satisfy the fake rmod_check/rmod_audit."""
    mod = root / name
    mod.mkdir(parents=True, exist_ok=True)
    ini = (
        f"[mod]\nid = {name}\nname = {name} title\nversion = {version}\n"
        f"kind = lua\napi = {api}\ngame = {game}\nlua = main.lua\n{extra}"
    )
    _write(mod / "mod.ini", ini)
    if main_lua is not None:
        _write(mod / "main.lua", main_lua)
    if locales is None:
        locales = {"en.ini": "name = Demo Mod\nhelp = Help text\n", "zh.ini": "name = 演示模组\nhelp = 帮助文本\n"}
    if locales is not False:  # type: ignore[comparison-overlap]
        for filename, text in locales.items():
            _write(mod / "locales" / filename, text)
    for rel, text in (files or {}).items():
        _write(mod / rel, text)
    return mod


def write_fake_keys(directory: Path, token: str = "demo") -> tuple[Path, Path]:
    """Write FAKE-PRIVATE/FAKE-PUBLIC keys understood by ``_FAKE_PACK``."""
    priv = _write(directory / "ed25519.key", "FAKE-PRIVATE:" + token)
    pub = _write(directory / "ed25519.pub", "FAKE-PUBLIC:" + token)
    return priv, pub


def _base_env() -> dict[str, str]:
    """Environment for rmtool subprocesses: no ambient Relink/Ports discovery."""
    env = os.environ.copy()
    for name in ("MHGUXX_RELINK", "MHGUXX_MONSTER_PORTS", "RMTOOL_TEST_REAL_RELINK", "MHGUXX_REAL_RELINK"):
        env.pop(name, None)
    env["PYTHONUTF8"] = "1"
    env["TMPDIR"] = str(TMP_ROOT)
    env["TEMP"] = env["TMP"] = str(TMP_ROOT)
    pythonpath = env.get("PYTHONPATH", "")
    if str(REPO) not in pythonpath.split(os.pathsep):
        env["PYTHONPATH"] = str(REPO) + (os.pathsep + pythonpath if pythonpath else "")
    return env


def run_cli(argv: list[str]) -> tuple[int, str, str]:
    """Run ``cli.main`` in-process with isolated env (no real Relink discovery)."""
    saved = os.environ.copy()
    for name in ("MHGUXX_RELINK", "MHGUXX_MONSTER_PORTS", "RMTOOL_TEST_REAL_RELINK", "MHGUXX_REAL_RELINK"):
        os.environ.pop(name, None)
    os.environ["PYTHONUTF8"] = "1"
    out, err = io.StringIO(), io.StringIO()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = cli.main(argv)
            except SystemExit as exc:  # argparse usage errors
                code = int(exc.code or 0)
    finally:
        os.environ.clear()
        os.environ.update(saved)
    return code, out.getvalue(), err.getvalue()


def run_cli_env(argv: list[str], env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-B", "-m", "rmtool", *argv],
        cwd=str(REPO),
        env=env if env is not None else _base_env(),
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )


# --------------------------------------------------------------------------- raw MCP process helper


class _Reader:
    """Background raw-stdout reader so tests never block forever on a bug."""

    def __init__(self, stream: Any) -> None:
        self.stream = stream
        self.buffer = bytearray()
        self.condition = threading.Condition()
        self.eof = False
        self.error: str | None = None
        self.thread = threading.Thread(target=self._run, name="mcp-test-reader", daemon=True)
        self.thread.start()

    def _run(self) -> None:
        try:
            while True:
                chunk = self.stream.read1(4096) if hasattr(self.stream, "read1") else self.stream.read(1)
                if not chunk:
                    break
                with self.condition:
                    self.buffer.extend(chunk)
                    self.condition.notify_all()
        except (OSError, ValueError) as exc:
            self.error = str(exc)
        finally:
            with self.condition:
                self.eof = True
                self.condition.notify_all()

    def wait_for(self, predicate: Any, timeout: float, what: str) -> None:
        deadline = time.monotonic() + timeout
        with self.condition:
            while not predicate(self.buffer):
                if self.eof:
                    break
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise AssertionError(f"timed out waiting for {what}; stdout so far: {bytes(self.buffer)!r}")
                self.condition.wait(min(remaining, 0.25))
            if not predicate(self.buffer):
                raise AssertionError(f"server closed stdout while waiting for {what}; got: {bytes(self.buffer)!r}")

    def read_line(self, timeout: float = 30.0) -> bytes:
        self.wait_for(lambda buf: b"\n" in buf, timeout, "a newline-delimited message")
        with self.condition:
            index = self.buffer.index(b"\n") + 1
            data = bytes(self.buffer[:index])
            del self.buffer[:index]
            return data

    def read_frame(self, timeout: float = 30.0) -> tuple[bytes, bytes]:
        """Return ``(raw_header, body)`` for one Content-Length framed message."""
        self.wait_for(lambda buf: b"\r\n\r\n" in buf or b"\n\n" in buf, timeout, "framed headers")
        with self.condition:
            crlf = self.buffer.find(b"\r\n\r\n")
            lf = self.buffer.find(b"\n\n")
            if crlf != -1 and (lf == -1 or crlf < lf):
                header_end, sep_len = crlf, 4
            else:
                header_end, sep_len = lf, 2
            header = bytes(self.buffer[:header_end])
            length = None
            for line in header.replace(b"\r\n", b"\n").split(b"\n"):
                if line.lower().startswith(b"content-length:"):
                    length = int(line.split(b":", 1)[1].strip())
            if length is None:
                raise AssertionError(f"framed response without Content-Length: {header!r}")
            total = header_end + sep_len + length
            deadline = time.monotonic() + timeout
            while len(self.buffer) < total:
                if self.eof:
                    raise AssertionError(f"short framed response: {bytes(self.buffer)!r}")
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise AssertionError(f"timed out waiting for {length} framed body bytes")
                self.condition.wait(min(remaining, 0.25))
            body = bytes(self.buffer[header_end + sep_len : total])
            del self.buffer[:total]
            return header, body


class MCPSession:
    """Spawn ``rmtool mcp`` and exchange JSON-RPC messages (line or framed)."""

    def __init__(
        self,
        roots: list[Path] | None = None,
        *,
        relink: Path | None = None,
        ports: Path | None = None,
        extra_args: list[str] | None = None,
        allow_write: bool = False,
        timeout: float | None = None,
        log_file: Path | None = None,
        cwd: Path | None = None,
        env: dict[str, str] | None = None,
    ) -> None:
        argv = [sys.executable, "-B", "-m", "rmtool", "mcp"]
        for root in roots or []:
            argv += ["--root", str(root)]
        if relink is not None:
            argv += ["--relink", str(relink)]
        if ports is not None:
            argv += ["--ports", str(ports)]
        if allow_write:
            argv.append("--allow-write")
        if timeout is not None:
            argv += ["--timeout", f"{timeout:g}"]
        if log_file is not None:
            argv += ["--log-file", str(log_file)]
        argv += list(extra_args or [])
        self.argv = argv
        self.proc = subprocess.Popen(
            argv,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=str(cwd or REPO),
            env=env if env is not None else _base_env(),
        )
        assert self.proc.stdout is not None
        self.reader = _Reader(self.proc.stdout)
        self.next_id = 0
        self.stdout_lines: list[bytes] = []

    # ---- raw I/O

    def send_line(self, payload: str | bytes) -> None:
        assert self.proc.stdin is not None
        data = payload if isinstance(payload, bytes) else str(payload).encode("utf-8")
        self.proc.stdin.write(data if data.endswith(b"\n") else data + b"\n")
        self.proc.stdin.flush()

    def send_framed(self, payload: str | bytes) -> None:
        assert self.proc.stdin is not None
        body = payload if isinstance(payload, bytes) else str(payload).encode("utf-8")
        self.proc.stdin.write(b"Content-Length: " + str(len(body)).encode("ascii") + b"\r\n\r\n" + body)
        self.proc.stdin.flush()

    def read_line(self, timeout: float = 60.0) -> dict[str, Any]:
        raw = self.reader.read_line(timeout)
        self.stdout_lines.append(raw)
        try:
            message = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise AssertionError(f"stdout line is not valid JSON-RPC: {raw!r} ({exc})") from exc
        if not isinstance(message, dict):
            raise AssertionError(f"stdout line is not a JSON object: {raw!r}")
        if message.get("jsonrpc") != "2.0":
            raise AssertionError(f"stdout line is not JSON-RPC 2.0: {raw!r}")
        return message

    def read_frame(self, timeout: float = 60.0) -> dict[str, Any]:
        header, body = self.reader.read_frame(timeout)
        self.stdout_lines.append(header + b"\r\n\r\n" + body)
        try:
            message = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise AssertionError(f"framed body is not valid JSON-RPC: {body!r} ({exc})") from exc
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            raise AssertionError(f"framed body is not a JSON-RPC 2.0 object: {message!r}")
        return message

    # ---- JSON-RPC helpers

    def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        message: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            message["params"] = params
        self.send_line(json.dumps(message))

    def request(self, method: str, params: dict[str, Any] | None = None, *, framed: bool = False, timeout: float = 60.0) -> dict[str, Any]:
        self.next_id += 1
        request_id = self.next_id
        message: dict[str, Any] = {"jsonrpc": "2.0", "id": request_id, "method": method}
        if params is not None:
            message["params"] = params
        if framed:
            self.send_framed(json.dumps(message))
            response = self.read_frame(timeout)
        else:
            self.send_line(json.dumps(message))
            response = self.read_line(timeout)
        if response.get("id") != request_id:
            raise AssertionError(f"response id {response.get('id')!r} does not match request id {request_id}")
        return response

    def call(self, method: str, params: dict[str, Any] | None = None, *, framed: bool = False) -> dict[str, Any]:
        response = self.request(method, params, framed=framed)
        if "error" in response:
            return response
        return response

    def initialize(self, *, protocol: str = "2025-06-18", framed: bool = False) -> dict[str, Any]:
        response = self.request(
            "initialize",
            {"protocolVersion": protocol, "capabilities": {}, "clientInfo": {"name": "agent-mcp-tests", "version": "1.0"}},
            framed=framed,
        )
        assert "result" in response, response
        self.notify("notifications/initialized")
        return response["result"]

    def tools_call(self, name: str, arguments: dict[str, Any] | None = None, *, framed: bool = False) -> dict[str, Any]:
        response = self.request("tools/call", {"name": name, "arguments": arguments or {}}, framed=framed)
        if "error" in response:
            raise AssertionError(f"tools/call {name} returned a JSON-RPC error: {response['error']}")
        return response["result"]

    # ---- shutdown

    def close(self) -> tuple[int, str]:
        """Close stdin, wait for exit (kill if needed), return ``(exit_code, stderr)``."""
        try:
            if self.proc.stdin is not None and not self.proc.stdin.closed:
                self.proc.stdin.close()
        except OSError:
            pass
        try:
            code = self.proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            code = self.proc.wait(timeout=10)
        stderr = ""
        if self.proc.stderr is not None:
            try:
                stderr = self.proc.stderr.read().decode("utf-8", errors="replace")
            except (OSError, ValueError):
                stderr = ""
        self.reader.thread.join(timeout=2)
        if self.proc.stdout is not None:
            self.proc.stdout.close()
        if self.proc.stderr is not None:
            self.proc.stderr.close()
        return int(code), stderr

    def __enter__(self) -> "MCPSession":
        return self

    def __exit__(self, *exc_info: Any) -> None:
        self.close()


# --------------------------------------------------------------------------- base test case


class AgentTestCase(unittest.TestCase):
    """Common fixture: a workspace root, an outside dir and a fake Relink checkout."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="rmtool-agent-", dir=str(TMP_ROOT))
        self.tmp = Path(self._tmp.name).resolve()
        self.root = self.tmp / "workspace"
        self.root.mkdir()
        self.outside = self.tmp / "outside"
        self.outside.mkdir()
        self.relink = write_fake_relink(self.tmp / "MHGUXX-Relink")
        self.mods = self.root / "mods"
        self.good_mod = write_mod(self.mods, "demo-mod")

    def tearDown(self) -> None:
        # Close MCP server sessions (registered via addCleanup) *before* removing
        # the temp tree: on Windows a still-running server/subprocess holding a
        # cwd/file inside the temp dir makes cleanup fail with WinError 32/5.
        self.doCleanups()
        self._tmp.cleanup()

    # ---- convenience wrappers

    def call(self, tool: str, arguments: dict[str, Any] | None = None, *, allow_write: bool = False, roots: list[Path] | None = None, relink: bool = True, json_output: bool = True) -> tuple[int, dict[str, Any] | None, str]:
        """Run ``rmtool agent call`` in-process; returns ``(code, envelope_or_none, raw_stdout)``."""
        argv = ["agent", "call", tool]
        if arguments is not None:
            argv += ["--args", json.dumps(arguments)]
        for root in roots if roots is not None else [self.root]:
            argv += ["--root", str(root)]
        if relink:
            argv += ["--relink", str(self.relink)]
        if allow_write:
            argv.append("--allow-write")
        if json_output:
            argv.append("--json")
        code, out, _err = run_cli(argv)
        envelope = None
        if json_output and out.strip():
            try:
                envelope = json.loads(out)
            except json.JSONDecodeError as exc:  # pragma: no cover - failure diagnostic
                self.fail(f"agent call {tool} stdout is not JSON: {out!r} ({exc})")
        return code, envelope, out

    def assert_error_envelope(self, envelope: dict[str, Any] | None, needle: str = "") -> dict[str, Any]:
        assert envelope is not None
        self.assertIs(envelope["ok"], False)
        self.assertEqual(envelope["exit_code"], 2)
        self.assertIsNone(envelope["result"])
        self.assertIsInstance(envelope.get("error"), str)
        self.assertIs(agent_mod.envelope_is_error(envelope), True)
        if needle:
            self.assertIn(needle, envelope["error"])
        return envelope


# --------------------------------------------------------------------------- manifest / config


class ManifestConfigTest(AgentTestCase):
    def test_manifest_json_schema_and_tools(self) -> None:
        code, out, err = run_cli(["agent", "manifest", "--json"])
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        manifest = json.loads(out)
        self.assertEqual(manifest["schema"], "rmtool-agent-manifest/1")
        self.assertEqual(manifest["tool"], {"name": "rmtool", "version": "0.1.0", "python": ">=3.9"})
        self.assertEqual(manifest["mcp"]["transport"], "stdio")
        self.assertEqual(manifest["mcp"]["server_name"], "mhgu-rm-tools")
        self.assertEqual(manifest["mcp"]["command"], ["python", "-B", "-m", "rmtool", "mcp"])
        self.assertIn("2025-06-18", manifest["mcp"]["protocol_versions"])
        self.assertIn("newline-delimited-json", manifest["mcp"]["framing"])
        self.assertIn("content-length", manifest["mcp"]["framing"])
        self.assertIsInstance(manifest["mcp"]["instructions"], str)
        self.assertIn("allow-write", manifest["mcp"]["instructions"])
        safety = manifest["safety"]
        self.assertIs(safety["read_only_default"], True)
        self.assertIs(safety["allow_write"]["default"], False)
        self.assertIs(safety["no_shell"], True)
        self.assertEqual(safety["roots"]["default"], "cwd")
        self.assertIs(safety["roots"]["repeatable"], True)
        self.assertEqual(safety["max_output_chars"], agent_mod.MAX_RAW_CHARS)
        self.assertEqual(safety["timeout_seconds"]["default"], agent_mod.DEFAULT_TIMEOUT)
        self.assertEqual(safety["read_only_tools"], list(EXPECTED_READ_ONLY))
        self.assertEqual(safety["write_tools"], list(EXPECTED_WRITE))
        self.assertEqual(len(safety["read_only_tools"]) + len(safety["write_tools"]), 29)

        tools = manifest["tools"]
        self.assertEqual([row["name"] for row in tools], list(EXPECTED_TOOLS))
        self.assertEqual(len({row["name"] for row in tools}), len(tools))
        for row in tools:
            self.assertEqual(set(row), {"name", "title", "description", "inputSchema", "annotations", "write"})
            self.assertIs(row["write"], row["name"] in EXPECTED_WRITE)
            self.assertIsInstance(row["title"], str)
            self.assertTrue(row["title"])
            self.assertIsInstance(row["description"], str)
            self.assertTrue(row["description"])
            schema = row["inputSchema"]
            self.assertEqual(schema["type"], "object")
            self.assertIs(schema["additionalProperties"], False)
            self.assertIsInstance(schema["properties"], dict)
            self.assertIsInstance(schema["required"], list)
            for required in schema["required"]:
                self.assertIn(required, schema["properties"], f"{row['name']}: required {required} not in properties")
            annotations = row["annotations"]
            self.assertEqual(set(annotations), {"readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint"})
            self.assertIs(annotations["readOnlyHint"], not row["write"])
            self.assertIs(annotations["openWorldHint"], False)
            if row["write"]:
                self.assertNotIn("report_only", schema["properties"])
        by_name = {row["name"]: row for row in tools}
        # Required argument shapes called out in the integration contract.
        self.assertEqual(by_name["new"]["inputSchema"]["required"], ["mod_id", "dest"])
        self.assertEqual(by_name["content_new"]["inputSchema"]["required"], ["mod_id", "dest", "type"])
        self.assertEqual(by_name["content_batch"]["inputSchema"]["required"], ["spec_path", "out"])
        self.assertEqual(by_name["release"]["inputSchema"]["required"], ["mod"])
        self.assertEqual(by_name["index"]["inputSchema"]["required"], ["dir"])
        self.assertEqual(by_name["ci_init"]["inputSchema"]["required"], ["mod"])
        self.assertEqual(by_name["pack"]["inputSchema"]["required"], ["mod"])
        self.assertEqual(by_name["install"]["inputSchema"]["required"], ["index", "mod_id"])
        for name in ("new", "release", "index", "ci_init", "pack", "install"):
            self.assertIs(by_name[name]["annotations"]["destructiveHint"], True, name)
        for name in ("content_new", "content_batch"):
            self.assertIs(by_name[name]["annotations"]["destructiveHint"], False, name)
        for name in EXPECTED_READ_ONLY:
            self.assertIs(by_name[name]["annotations"]["idempotentHint"], True, name)
            self.assertIs(by_name[name]["annotations"]["destructiveHint"], False, name)

    def test_manifest_human_summary(self) -> None:
        code, out, err = run_cli(["agent", "manifest"])
        self.assertEqual(code, 0, err)
        self.assertIn("rmtool-agent-manifest/1", out)
        self.assertIn("tools: 29 (21 read-only, 8 write)", out)
        self.assertIn("safety: read-only by default", out)
        for name in EXPECTED_TOOLS:
            self.assertIn(name, out)
        self.assertIn("rmtool agent manifest --json", out)

    def test_manifest_subprocess_json(self) -> None:
        proc = run_cli_env(["agent", "manifest", "--json"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "")
        manifest = json.loads(proc.stdout)
        self.assertEqual(manifest["schema"], "rmtool-agent-manifest/1")
        self.assertEqual(len(manifest["tools"]), 29)

    def test_agent_without_action_prints_help(self) -> None:
        code, out, err = run_cli(["agent"])
        self.assertEqual(code, 0, err)
        self.assertIn("manifest", out)
        self.assertIn("config", out)
        self.assertIn("call", out)

    def test_mcp_help_lists_options(self) -> None:
        code, out, err = run_cli(["mcp", "--help"])
        self.assertEqual(code, 0, err)
        for flag in ("--root", "--allow-write", "--timeout", "--log-file", "--transport", "--relink", "--ports"):
            self.assertIn(flag, out)

    def test_config_defaults(self) -> None:
        code, out, err = run_cli(["agent", "config", "--root", str(self.root)])
        self.assertEqual(code, 0, err)
        config = json.loads(out)
        self.assertEqual(list(config), ["mcpServers"])
        self.assertEqual(list(config["mcpServers"]), ["mhgu-rm-tools"])
        entry = config["mcpServers"]["mhgu-rm-tools"]
        self.assertEqual(entry["command"], sys.executable)
        self.assertEqual(entry["args"], ["-B", "-m", "rmtool", "mcp", "--root", str(self.root)])
        self.assertEqual(entry["env"], {"PYTHONUTF8": "1", "PYTHONPATH": str(REPO)})
        self.assertNotIn("--allow-write", entry["args"])
        # The emitted args must be directly runnable by an MCP client.
        self.assertEqual(entry["args"][:4], ["-B", "-m", "rmtool", "mcp"])

    def test_config_codex(self) -> None:
        for extra in ([], ["--root", str(self.outside), "--allow-write", "--python",
                          'C:\\游戏 tools\\🐉"quoted"\n[other]\x7f.exe']):
            with self.subTest(extra=extra):
                flags = ["agent", "config", "--root", str(self.root), "--relink", str(self.tmp), *extra]
                code, out, err = run_cli([*flags, "--format", "json"])
                self.assertEqual(code, 0, err)
                entry = json.loads(out)["mcpServers"]["mhgu-rm-tools"]
                code, snippet, err = run_cli([*flags, "--format", "codex"])
                self.assertEqual(code, 0, err)
                lines = snippet.splitlines()
                self.assertEqual(lines[0], "[mcp_servers.mhgu-rm-tools]")
                self.assertEqual(lines[4], "[mcp_servers.mhgu-rm-tools.env]")
                self.assertNotIn("\x7f", snippet)
                self.assertEqual(json.loads(lines[1].split(" = ", 1)[1]), entry["command"])
                self.assertEqual(json.loads(lines[2].split(" = ", 1)[1]), entry["args"])
                self.assertEqual("--allow-write" in snippet, bool(extra))
                if sys.version_info >= (3, 11):
                    import tomllib
                    self.assertEqual(tomllib.loads(snippet), {"mcp_servers": {"mhgu-rm-tools": entry}})

    def test_config_optional_flags_and_relative_root(self) -> None:
        saved = os.getcwd()
        os.chdir(str(self.tmp))
        try:
            code, out, err = run_cli(
                [
                    "agent", "config",
                    "--root", "workspace",
                    "--root", str(self.outside),
                    "--relink", "MHGUXX-Relink",
                    "--ports", "no-such-ports",
                    "--allow-write",
                    "--python", "C:/Python312/python.exe",
                ]
            )
        finally:
            os.chdir(saved)
        self.assertEqual(code, 0, err)
        entry = json.loads(out)["mcpServers"]["mhgu-rm-tools"]
        self.assertEqual(entry["command"], "C:/Python312/python.exe")
        args = entry["args"]
        self.assertEqual(
            args,
            [
                "-B", "-m", "rmtool", "mcp",
                "--root", str(self.root),
                "--root", str(self.outside),
                "--relink", str(self.relink),
                "--ports", str(self.tmp / "no-such-ports"),
                "--allow-write",
            ],
        )

    def test_config_default_root_is_cwd(self) -> None:
        saved = os.getcwd()
        os.chdir(str(self.root))
        try:
            code, out, err = run_cli(["agent", "config"])
        finally:
            os.chdir(saved)
        self.assertEqual(code, 0, err)
        entry = json.loads(out)["mcpServers"]["mhgu-rm-tools"]
        self.assertEqual(entry["args"], ["-B", "-m", "rmtool", "mcp", "--root", str(self.root)])

    def test_config_rejects_missing_root(self) -> None:
        code, out, err = run_cli(["agent", "config", "--root", str(self.tmp / "missing")])
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("not an existing directory", err)


# --------------------------------------------------------------------------- read-only agent call


class ReadOnlyCallTest(AgentTestCase):
    def test_presets_list_envelope(self) -> None:
        code, envelope, _ = self.call("presets", {})
        self.assertEqual(code, 0)
        assert envelope is not None
        self.assertEqual(
            set(envelope),
            {"tool", "ok", "exit_code", "result", "duration_ms"},
        )
        self.assertEqual(envelope["tool"], "presets")
        self.assertIs(envelope["ok"], True)
        self.assertEqual(envelope["exit_code"], 0)
        self.assertIsInstance(envelope["duration_ms"], int)
        self.assertGreaterEqual(envelope["duration_ms"], 0)
        self.assertEqual(envelope["result"]["command"], "preset")
        self.assertEqual(envelope["result"]["action"], "list")
        self.assertGreater(envelope["result"]["count"], 0)
        self.assertIs(agent_mod.envelope_is_error(envelope), False)
        self.assertEqual(agent_mod.call_exit_code(envelope), 0)

    def test_presets_show(self) -> None:
        code, envelope, _ = self.call("presets", {"id": "workflow-explain"})
        self.assertEqual(code, 0)
        assert envelope is not None
        self.assertEqual(envelope["result"]["action"], "show")
        self.assertEqual(envelope["result"]["preset"]["id"], "workflow-explain")

    def test_presets_show_unknown_exit_2_no_json(self) -> None:
        code, envelope, _ = self.call("presets", {"id": "no-such-preset"})
        self.assertEqual(code, 2)
        self.assert_error_envelope(envelope, "no-such-preset")
        self.assertIn("stderr", envelope)

    def test_explain_list_and_query(self) -> None:
        code, envelope, _ = self.call("explain", {"list": True})
        self.assertEqual(code, 0)
        assert envelope is not None
        self.assertIsInstance(envelope["result"]["topics"], list)
        self.assertGreater(len(envelope["result"]["topics"]), 0)
        code, envelope, _ = self.call("explain", {"query": ["game", "1.4.0"]})
        self.assertEqual(code, 0)
        assert envelope is not None
        self.assertEqual(envelope["result"]["query"], "game 1.4.0")
        self.assertGreater(len(envelope["result"]["matches"]), 0)
        self.assertTrue(any(topic["id"] == "bad-game" for topic in envelope["result"]["matches"]))

    def test_explain_no_match_is_fatal_without_json(self) -> None:
        code, envelope, _ = self.call("explain", {"query": ["zzz-no-such-topic-zzz"]})
        self.assertEqual(code, 2)
        self.assert_error_envelope(envelope, "no matching topic")
        self.assertNotIn("result", [key for key in envelope if envelope[key] is not None])

    def test_explain_check_structured_findings_exit_1(self) -> None:
        bad = write_mod(self.mods, "bad-mod", game="1.3.0", main_lua=None)
        code, envelope, _ = self.call("explain", {"check": "mods/bad-mod"})
        self.assertEqual(code, 1)
        assert envelope is not None
        self.assertIs(envelope["ok"], False)
        self.assertEqual(envelope["exit_code"], 1)
        self.assertIsNotNone(envelope["result"])
        self.assertNotIn("error", envelope)
        self.assertIs(agent_mod.envelope_is_error(envelope), False)
        self.assertEqual(agent_mod.call_exit_code(envelope), 1)
        self.assertEqual(envelope["result"]["mode"], "check")
        self.assertEqual(envelope["result"]["targets"], [str(bad)])
        self.assertGreater(len(envelope["result"]["results"][0]["errors"]), 0)

    def test_check_good_and_bad(self) -> None:
        code, envelope, _ = self.call("check", {"mod": "mods/demo-mod"})
        self.assertEqual(code, 0)
        assert envelope is not None
        self.assertIs(envelope["result"]["ok"], True)
        self.assertEqual(envelope["result"]["results"][0]["errors"], [])
        write_mod(self.mods, "bad-mod", game="1.3.0", main_lua=None)
        code, envelope, _ = self.call("check", {"mod": "mods/bad-mod"})
        self.assertEqual(code, 1)
        assert envelope is not None
        self.assertIs(envelope["ok"], False)
        self.assertEqual(envelope["exit_code"], 1)
        self.assertIsNotNone(envelope["result"])
        self.assertNotIn("error", envelope)
        self.assertIs(agent_mod.envelope_is_error(envelope), False)
        self.assertGreater(len(envelope["result"]["results"][0]["errors"]), 0)

    def test_inspect_audit_and_list(self) -> None:
        code, envelope, _ = self.call("inspect", {"mod": "mods/demo-mod"})
        self.assertEqual(code, 0)
        assert envelope is not None
        self.assertIs(envelope["result"]["ok"], True)
        code, envelope, _ = self.call("audit", {"mod": "mods/demo-mod"})
        self.assertEqual(code, 0)
        assert envelope is not None
        self.assertEqual(envelope["result"][0]["id"], "demo-mod")
        code, envelope, _ = self.call("list", {"dir": "mods"})
        self.assertEqual(code, 0)
        assert envelope is not None
        self.assertEqual(envelope["result"]["ok"], True)
        self.assertEqual(envelope["result"]["mods"][0]["id"], "demo-mod")

    def test_list_defaults_to_first_root(self) -> None:
        # The server/CLI cwd is the repository, not the workspace root: the
        # default must scan the first --root (top-level mods only, like upstream
        # rmod_list), never the process cwd.
        write_mod(self.root, "root-mod")
        code, envelope, _ = self.call("list", {})
        self.assertEqual(code, 0)
        assert envelope is not None
        ids = [row["id"] for row in envelope["result"]["mods"]]
        self.assertIn("root-mod", ids)
        self.assertNotIn("demo-mod", ids)  # demo-mod lives under mods/, not top-level

    def test_doctor_info_templates_catalog_api(self) -> None:
        code, envelope, _ = self.call("doctor", {})
        self.assertEqual(code, 0)
        assert envelope is not None
        self.assertIs(envelope["result"]["ok"], True)
        self.assertTrue(any(c["group"] == "relink" and c["status"] == "ok" for c in envelope["result"]["checks"]))

        code, envelope, _ = self.call("info", {})
        self.assertEqual(code, 0)
        assert envelope is not None
        self.assertEqual(envelope["result"]["relink"]["root"], str(self.relink))

        code, envelope, _ = self.call("templates", {"kind": "lua"})
        self.assertEqual(code, 0)
        assert envelope is not None
        self.assertTrue(all(row["kind"] == "lua" for row in envelope["result"]["templates"]))
        self.assertTrue(any(row["name"] == "lua" and row["available"] for row in envelope["result"]["templates"]))

        code, envelope, _ = self.call("catalog", {"sections": ["manifest"]})
        self.assertEqual(code, 0)
        assert envelope is not None
        self.assertEqual(envelope["result"]["sections"], ["manifest"])
        self.assertGreater(len(envelope["result"]["manifest"]), 0)

        code, envelope, _ = self.call("api", {"query": "rm.hook"})
        self.assertEqual(code, 0)
        assert envelope is not None
        self.assertEqual(envelope["result"]["query"], "rm.hook")
        self.assertGreater(envelope["result"]["count"], 0)
        self.assertTrue(all("rm.hook" in item["text"].lower() for item in envelope["result"]["matches"]))

    def test_api_section_filter_and_no_match(self) -> None:
        code, envelope, _ = self.call("api", {"query": "rm.hook", "section": "docs"})
        self.assertEqual(code, 0)
        assert envelope is not None
        self.assertEqual(envelope["result"]["section"], "docs")
        self.assertTrue(all(item["file"].startswith("docs/") for item in envelope["result"]["matches"]))
        # SDK-only hits are filtered out by section=docs.
        code, envelope, _ = self.call("api", {"query": "rm.hook", "section": "sdk"})
        self.assertEqual(code, 1)
        assert envelope is not None
        self.assertEqual(envelope["result"]["count"], 0)
        self.assertIs(envelope["ok"], False)
        self.assertEqual(envelope["exit_code"], 1)
        self.assertIsNotNone(envelope["result"])
        self.assertIs(agent_mod.envelope_is_error(envelope), False)

    def test_doctor_with_missing_relink_is_structured_exit_1(self) -> None:
        code, out, _ = run_cli(["agent", "call", "doctor", "--root", str(self.root), "--relink", str(self.tmp / "missing"), "--json"])
        self.assertEqual(code, 1)
        envelope = json.loads(out)
        self.assertIs(envelope["ok"], False)
        self.assertEqual(envelope["exit_code"], 1)
        self.assertIsNotNone(envelope["result"])
        self.assertIs(envelope["result"]["ok"], False)
        self.assertIs(agent_mod.envelope_is_error(envelope), False)

    def test_deps_and_load_plan(self) -> None:
        # demo-mod + user-mod that depends on demo-mod.
        write_mod(
            self.mods,
            "user-mod",
            extra="\n[dependencies]\ndemo-mod = >=1.0.0\n",
        )
        code, envelope, _ = self.call("deps", {"target": "mods/user-mod"})
        self.assertEqual(code, 0)
        assert envelope is not None
        self.assertIs(envelope["result"]["ok"], True)
        self.assertEqual(envelope["result"]["order"][-1], "user-mod")

        code, envelope, _ = self.call("load_plan", {"mods": ["mods/user-mod", "mods"], "siblings": "mods"})
        self.assertEqual(code, 0)
        assert envelope is not None
        self.assertIs(envelope["result"]["ok"], True)
        self.assertIn("user-mod", envelope["result"]["order"])

        # Removing the dependency turns both tools into structured exit-1 findings.
        shutil.rmtree(self.mods / "demo-mod")
        code, envelope, _ = self.call("deps", {"target": "mods/user-mod"})
        self.assertEqual(code, 1)
        assert envelope is not None
        self.assertIs(envelope["ok"], False)
        self.assertIsNotNone(envelope["result"])
        self.assertIs(agent_mod.envelope_is_error(envelope), False)
        code, envelope, _ = self.call("load_plan", {"mods": ["mods"]})
        self.assertEqual(code, 1)
        assert envelope is not None
        self.assertIs(envelope["ok"], False)
        self.assertIsNotNone(envelope["result"])

    def test_load_plan_requires_mods(self) -> None:
        code, _envelope, out = self.call("load_plan", {})
        self.assertEqual(code, 2)
        self.assertIn("invalid arguments", out)

    def test_locale_report(self) -> None:
        write_mod(
            self.mods,
            "locale-mod",
            locales={"en.ini": "name = Demo\nhelp = Help\n", "zh.ini": "name = 演示\n"},
        )
        code, envelope, _ = self.call("locale_report", {"mod": "mods/locale-mod", "ref": "en", "langs": ["en", "zh"]})
        self.assertEqual(code, 1)
        assert envelope is not None
        self.assertIs(envelope["ok"], False)
        self.assertEqual(envelope["exit_code"], 1)
        self.assertIsNotNone(envelope["result"])
        self.assertNotIn("error", envelope)
        self.assertIs(agent_mod.envelope_is_error(envelope), False)
        self.assertEqual(envelope["result"]["languages"], ["en", "zh"])
        self.assertIn("help", envelope["result"]["files"]["zh"]["missing"])

        clean = write_mod(self.mods, "locale-clean", locales={"en.ini": "name = Demo\n", "zh.ini": "name = 演示\n"})
        code, envelope, _ = self.call("locale_report", {"mod": str(clean)})
        self.assertEqual(code, 0)
        assert envelope is not None
        self.assertIs(envelope["result"]["ok"], True)

    def test_coexist_scan_and_default_root(self) -> None:
        scan_root = self.root / "mixed"
        write_mod(scan_root, "rm-mod")
        _write(scan_root / "legacy.nro", b"NRO0")
        code, envelope, _ = self.call("coexist", {"paths": ["mixed"]})
        self.assertEqual(code, 0)
        assert envelope is not None
        self.assertIs(envelope["result"]["ok"], True)
        self.assertIs(envelope["result"]["both_present"], True)
        # No paths: scans the first --root, never the process cwd (the repo).
        code, envelope, _ = self.call("coexist", {})
        self.assertEqual(code, 0)
        assert envelope is not None
        self.assertEqual(envelope["result"]["roots"], [str(self.root)])
        self.assertIs(envelope["result"]["both_present"], True)
        self.assertIn("mixed", json.dumps(envelope["result"]))
        # The repo (process cwd) contains no top-level mod, so scanning cwd instead
        # of the first --root would not report both_present/roots == [root].
        self.assertNotIn(str(self.root), [str(REPO)])

    def test_release_review_is_read_only(self) -> None:
        before = sorted(str(path.relative_to(self.root)) for path in self.root.rglob("*"))
        code, envelope, _ = self.call("release_review", {"mod": "mods/demo-mod"})
        self.assertEqual(code, 0)
        assert envelope is not None
        self.assertEqual(envelope["result"]["mode"], "report")
        self.assertIs(envelope["result"]["ok"], True)
        self.assertIsNone(envelope["result"]["archive"])
        after = sorted(str(path.relative_to(self.root)) for path in self.root.rglob("*"))
        self.assertEqual(before, after, "release_review must not write anything")
        self.assertFalse((self.root / "dist").exists())

    def test_release_review_findings_exit_1(self) -> None:
        write_mod(self.mods, "broken", game="1.3.0", main_lua=None)
        code, envelope, _ = self.call("release_review", {"mod": "mods/broken"})
        self.assertEqual(code, 1)
        assert envelope is not None
        self.assertIs(envelope["ok"], False)
        self.assertEqual(envelope["exit_code"], 1)
        self.assertIsNotNone(envelope["result"])
        self.assertIs(agent_mod.envelope_is_error(envelope), False)
        self.assertGreater(len(envelope["result"]["errors"]), 0)

    @unittest.skipUnless(HAS_CRYPTO, "cryptography is required for Ed25519 index verification")
    def test_index_verify_valid_invalid_and_tampered(self) -> None:
        from rmtool import distribution

        try:
            from test_index_verify import GOOD_INDEX, _make_keys
        except ImportError:  # pragma: no cover
            from tests.test_index_verify import GOOD_INDEX, _make_keys  # type: ignore[no-redef]

        unpack = self.root / "unpack"
        unpack.mkdir()
        priv, pub = _make_keys(unpack)
        index = unpack / "index.json"
        payload = json.dumps(GOOD_INDEX, separators=(",", ":")).encode("utf-8")
        index.write_bytes(payload)
        sig = unpack / "index.json.sig"
        sig.write_bytes(distribution.sign_index_bytes(payload, priv))

        code, envelope, _ = self.call("index_verify", {"index": "unpack/index.json", "pub": "unpack/ed25519.pub"})
        self.assertEqual(code, 0)
        assert envelope is not None
        self.assertIs(envelope["ok"], True)
        self.assertIs(envelope["result"]["ok"], True)
        self.assertIn("sha256", envelope["result"]["index"])

        # Tampered index bytes -> structured verification failure (exit 1, not an isError).
        tampered = unpack / "tampered.json"
        tampered.write_bytes(payload + b" ")
        sig.write_bytes(distribution.sign_index_bytes(payload, priv))
        code, envelope, _ = self.call("index_verify", {"index": "unpack/tampered.json", "pub": "unpack/ed25519.pub", "sig": "unpack/index.json.sig"})
        self.assertEqual(code, 1)
        assert envelope is not None
        self.assertIs(envelope["ok"], False)
        self.assertEqual(envelope["exit_code"], 1)
        self.assertIsNotNone(envelope["result"])
        self.assertNotIn("error", envelope)
        self.assertIs(agent_mod.envelope_is_error(envelope), False)
        self.assertGreater(len(envelope["result"]["errors"]), 0)

    def test_index_verify_fatal_missing_index(self) -> None:
        unpack = self.root / "unpack2"
        unpack.mkdir()
        _write(unpack / "index.json", json.dumps({"format": 1, "mods": []}))
        # A missing index is fatal (exit 2, no JSON stdout) -> envelope error + isError.
        code, envelope, _ = self.call("index_verify", {"index": "unpack2/missing.json", "pub": "unpack2/missing.pub"})
        self.assertEqual(code, 2)
        self.assert_error_envelope(envelope, "index not found")

    def test_index_verify_missing_pub_file_is_structured_exit_1(self) -> None:
        unpack = self.root / "unpack3"
        unpack.mkdir()
        _write(unpack / "index.json", json.dumps({"format": 1, "mods": []}))
        _write(unpack / "index.json.sig", "ed25519:" + "A" * 86 + "\n")
        code, envelope, _ = self.call("index_verify", {"index": "unpack3/index.json", "pub": "unpack3/missing.pub"})
        self.assertEqual(code, 1, envelope)
        assert envelope is not None
        self.assertIs(envelope["ok"], False)
        self.assertEqual(envelope["exit_code"], 1)
        self.assertIsNotNone(envelope["result"])
        self.assertIs(agent_mod.envelope_is_error(envelope), False)

    def test_args_file_and_human_output(self) -> None:
        args_file = self.root / "args.json"
        args_file.write_text(json.dumps({"id": "workflow-explain"}), encoding="utf-8")
        code, out, err = run_cli(
            [
                "agent", "call", "presets", "--args-file", str(args_file),
                "--root", str(self.root), "--relink", str(self.relink), "--json",
            ]
        )
        self.assertEqual(code, 0, err)
        envelope = json.loads(out)
        self.assertEqual(envelope["result"]["preset"]["id"], "workflow-explain")

        # Human output: summary line + pretty result on stdout, nothing JSON on stderr.
        code, out, err = run_cli(["agent", "call", "presets", "--root", str(self.root), "--relink", str(self.relink)])
        self.assertEqual(code, 0, err)
        self.assertTrue(out.startswith("presets: ok (exit 0, "), out[:80])
        self.assertIn('"command": "preset"', out)
        self.assertEqual(err, "")

    def test_unknown_tool_and_bad_arguments_are_usage_errors(self) -> None:
        for argv, needle in (
            (["agent", "call", "no-such-tool", "--json"], "unknown tool"),
            (["agent", "call", "presets", "--args", "{not json", "--json"], "not valid JSON"),
            (["agent", "call", "presets", "--args", "[1, 2]", "--json"], "JSON object"),
            (["agent", "call", "presets", "--args", '{"id": 5}', "--json"], "expected string"),
            (["agent", "call", "presets", "--args", '{"bogus": true}', "--json"], "unknown property"),
            (["agent", "call", "new", "--args", '{"mod_id": "x", "dest": "."}', "--json"], "allow-write"),
        ):
            code, out, _err = run_cli(argv)
            self.assertEqual(code, 2, argv)
            envelope = json.loads(out)
            self.assert_error_envelope(envelope, needle)
        # Human mode writes the error to stderr and nothing to stdout.
        code, out, err = run_cli(["agent", "call", "no-such-tool"])
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("unknown tool", err)

    def test_mutually_exclusive_args(self) -> None:
        args_file = self.root / "args.json"
        args_file.write_text("{}", encoding="utf-8")
        code, out, _ = run_cli(["agent", "call", "presets", "--args", "{}", "--args-file", str(args_file), "--json"])
        self.assertEqual(code, 2)
        self.assert_error_envelope(json.loads(out), "mutually exclusive")


# --------------------------------------------------------------------------- path policy


class PathPolicyTest(AgentTestCase):
    def test_outside_root_read_denied_all_tools(self) -> None:
        other = write_mod(self.outside, "outside-mod")
        # A read-only tool argument outside every --root is refused before any subprocess runs.
        code, envelope, _ = self.call("check", {"mod": str(other)})
        self.assertEqual(code, 2)
        self.assert_error_envelope(envelope, "outside allowed roots")
        self.assertIn("--root", envelope["error"])

        code, envelope, _ = self.call("coexist", {"paths": [str(self.outside)]})
        self.assertEqual(code, 2)
        self.assert_error_envelope(envelope, "outside allowed roots")

        code, envelope, _ = self.call("deps", {"target": str(other)})
        self.assertEqual(code, 2)
        self.assert_error_envelope(envelope, "outside allowed roots")

        code, envelope, _ = self.call("release_review", {"mod": "mods/demo-mod", "siblings": str(self.outside)})
        self.assertEqual(code, 2)
        self.assert_error_envelope(envelope, "outside allowed roots")

        code, envelope, _ = self.call("index_verify", {"index": str(other / "mod.ini"), "pub": "mods/demo-mod/mod.ini"})
        self.assertEqual(code, 2)
        self.assert_error_envelope(envelope, "outside allowed roots")

    def test_traversal_and_windows_style_escape_denied(self) -> None:
        write_mod(self.outside, "outside-mod")
        evil = str(self.root / ".." / "outside" / "outside-mod")
        code, envelope, _ = self.call("check", {"mod": evil})
        self.assertEqual(code, 2)
        self.assert_error_envelope(envelope, "outside allowed roots")
        code, envelope, _ = self.call("check", {"mod": str(self.root / "mods" / ".." / ".." / "outside" / "outside-mod")})
        self.assertEqual(code, 2)
        self.assert_error_envelope(envelope, "outside allowed roots")

    def test_multiple_roots_allow_both(self) -> None:
        other = write_mod(self.outside, "outside-mod")
        # Both roots are allowed; the second root's mod can be checked.
        code, envelope, _ = self.call("check", {"mod": str(other)}, roots=[self.root, self.outside])
        self.assertEqual(code, 0, envelope)
        # A third directory is still denied.
        third = self.tmp / "third"
        third.mkdir()
        (third / "mod.ini").write_text("[mod]\nid = third\n", encoding="utf-8")
        code, envelope, _ = self.call("check", {"mod": str(third)}, roots=[self.root, self.outside])
        self.assertEqual(code, 2)
        self.assert_error_envelope(envelope, "outside allowed roots")

    def test_relative_paths_resolve_against_first_root(self) -> None:
        # cwd is the repository; relative paths must resolve against the first --root.
        code, envelope, _ = self.call("inspect", {"mod": "mods/demo-mod"})
        self.assertEqual(code, 0, envelope)
        assert envelope is not None
        self.assertEqual(envelope["result"]["target"], str(self.good_mod))
        # An absolute path inside a root also works.
        code, envelope, _ = self.call("inspect", {"mod": str(self.good_mod)})
        self.assertEqual(code, 0, envelope)

    def test_symlink_escape_denied(self) -> None:
        other = write_mod(self.outside, "outside-mod")
        link = self.root / "escape-link"
        try:
            os.symlink(str(other), str(link), target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are not available on this platform/user")
        code, envelope, _ = self.call("check", {"mod": "escape-link"})
        self.assertEqual(code, 2)
        self.assert_error_envelope(envelope, "outside allowed roots")
        self.assertIn("escape-link", envelope["error"])
        # A symlinked file inside the root that points outside is denied too.
        file_link = self.root / "escape-mod.ini"
        try:
            os.symlink(str(other / "mod.ini"), str(file_link))
        except (OSError, NotImplementedError):
            self.skipTest("file symlinks are not available")
        code, envelope, _ = self.call("check", {"mod": "escape-mod.ini"})
        self.assertEqual(code, 2)
        self.assert_error_envelope(envelope, "outside allowed roots")

    def test_write_outside_root_denied(self) -> None:
        code, envelope, _ = self.call(
            "new", {"mod_id": "escape", "dest": str(self.outside)}, allow_write=True
        )
        self.assertEqual(code, 2)
        self.assert_error_envelope(envelope, "outside allowed roots")
        self.assertFalse((self.outside / "escape").exists())

        code, envelope, _ = self.call(
            "new", {"mod_id": "escape", "dest": "../outside"}, allow_write=True
        )
        self.assertEqual(code, 2)
        self.assert_error_envelope(envelope, "outside allowed roots")
        self.assertFalse((self.outside / "escape").exists())

    def test_write_outputs_stay_in_root_by_default(self) -> None:
        # content_new / release / install defaults are confined even though the
        # process cwd is the repository, not the workspace root.
        outside_before = sorted(str(p.relative_to(self.outside)) for p in self.outside.rglob("*"))
        code, envelope, _ = self.call(
            "release_review", {"mod": "mods/demo-mod"}
        )
        self.assertEqual(code, 0, envelope)
        self.assertFalse((self.outside / "dist").exists())
        self.assertFalse((REPO / "dist").exists())
        self.assertEqual(outside_before, sorted(str(p.relative_to(self.outside)) for p in self.outside.rglob("*")))

    def test_root_validation(self) -> None:
        code, out, err = run_cli(["agent", "call", "presets", "--root", str(self.tmp / "missing"), "--json"])
        self.assertEqual(code, 2)
        self.assertEqual(err, "")
        self.assertIn("not an existing directory", json.loads(out)["error"])
        code, out, err = run_cli(["agent", "call", "presets", "--root", str(self.tmp / "missing")])
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("not an existing directory", err)
        code, out, err = run_cli(["agent", "call", "presets", "--root", str(self.root), "--json"])
        self.assertEqual(code, 0, err)

    def test_mod_id_pattern_blocks_traversal(self) -> None:
        for bad in ("../escape", "a/b", "..", ".", "x" * 49):
            code, envelope, _ = self.call("new", {"mod_id": bad, "dest": "mods"}, allow_write=True)
            self.assertEqual(code, 2, bad)
            self.assert_error_envelope(envelope, "invalid arguments")
            self.assertFalse((self.root / "escape").exists())


# --------------------------------------------------------------------------- write tools


class WriteToolsTest(AgentTestCase):
    def test_write_denied_without_allow_write(self) -> None:
        for tool, args in (
            ("new", {"mod_id": "denied", "dest": "mods"}),
            ("content_new", {"mod_id": "denied", "dest": "mods", "type": "item", "native_id": 5301, "name": "Seal"}),
            ("content_batch", {"spec_path": "spec.json", "out": "mods"}),
            ("release", {"mod": "mods/demo-mod"}),
            ("index", {"dir": "mods"}),
            ("ci_init", {"mod": "mods/demo-mod", "dry_run": True}),
            ("pack", {"mod": "mods/demo-mod"}),
            ("install", {"index": "index.json", "mod_id": "demo-mod"}),
        ):
            code, envelope, _ = self.call(tool, args)
            self.assertEqual(code, 2, tool)
            self.assert_error_envelope(envelope, "allow-write")
            self.assertIn(tool, envelope["error"])
        self.assertFalse((self.root / "mods" / "denied").exists())
        self.assertFalse((self.root / "dist").exists())

    def test_new_scaffold_and_force(self) -> None:
        code, envelope, _ = self.call(
            "new",
            {"mod_id": "scaffold", "dest": "mods", "template": "lua", "name": "Scaffold", "author": "Tester", "description": "demo"},
            allow_write=True,
        )
        self.assertEqual(code, 0, envelope)
        assert envelope is not None
        self.assertIs(envelope["ok"], True)
        self.assertEqual(envelope["result"]["ok"], True)
        self.assertEqual(envelope["result"]["mod_id"], "scaffold")
        self.assertEqual(envelope["result"]["template"], "lua")
        self.assertEqual(envelope["result"]["returncode"], 0)
        mod = self.root / "mods" / "scaffold"
        self.assertTrue((mod / "mod.ini").is_file())
        self.assertTrue((mod / "main.lua").is_file())
        self.assertIn("name = Scaffold", (mod / "mod.ini").read_text(encoding="utf-8"))
        self.assertIn("author = Tester", (mod / "mod.ini").read_text(encoding="utf-8"))
        self.assertIn("created", envelope["result"]["output"])
        self.assertNotIn("stderr", envelope)
        self.assertNotIn("warnings", envelope)

        # Existing target without force: upstream rmod_new.py exits 1; the --json
        # wrapper reports it as a structured exit-1 result (ok=false, errors[]),
        # which the envelope classifies as a normal failed result (isError=false).
        code, envelope, _ = self.call("new", {"mod_id": "scaffold", "dest": "mods"}, allow_write=True)
        self.assertEqual(code, 1, envelope)
        assert envelope is not None
        self.assertIs(envelope["ok"], False)
        self.assertEqual(envelope["exit_code"], 1)
        self.assertIsNotNone(envelope["result"])
        self.assertIs(envelope["result"]["ok"], False)
        self.assertIn("already exists", envelope["result"]["errors"][0])
        self.assertNotIn("error", envelope)
        self.assertIs(agent_mod.envelope_is_error(envelope), False)
        self.assertEqual(agent_mod.call_exit_code(envelope), 1)

        # force=true removes the existing target (agent-layer) and re-creates it.
        _write(mod / "stale.txt", "stale")
        code, envelope, _ = self.call("new", {"mod_id": "scaffold", "dest": "mods", "force": True}, allow_write=True)
        self.assertEqual(code, 0, envelope)
        self.assertFalse((mod / "stale.txt").exists())
        self.assertTrue((mod / "mod.ini").is_file())

    def test_new_force_does_not_follow_symlink_outside_root(self) -> None:
        other = write_mod(self.outside, "precious")
        _write(other / "keep.txt", "keep")
        link = self.root / "mods" / "linked"
        try:
            os.symlink(str(other), str(link), target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are not available on this platform/user")
        code, envelope, _ = self.call(
            "new", {"mod_id": "linked", "dest": "mods", "force": True}, allow_write=True
        )
        self.assertEqual(code, 2)
        self.assert_error_envelope(envelope, "outside allowed roots")
        self.assertTrue((other / "keep.txt").is_file(), "force must never delete outside the roots")
        self.assertTrue((other / "mod.ini").is_file())

    def test_content_new_real_write(self) -> None:
        code, envelope, _ = self.call(
            "content_new",
            {
                "mod_id": "item-mod",
                "dest": "mods",
                "type": "item",
                "native_id": 5301,
                "name": "Seal of Test",
                "description": "agent-built item",
                "name_locale": {"en": "Seal of Test", "zh": "测试护符"},
                "icon_type": 20,
                "rarity": 3,
                "sell_price": 10,
                "content_key": "agent-demo:item/seal",
            },
            allow_write=True,
        )
        self.assertEqual(code, 0, envelope)
        assert envelope is not None
        self.assertIs(envelope["ok"], True)
        self.assertEqual(envelope["result"]["command"], "content")
        self.assertEqual(envelope["result"]["action"], "new")
        self.assertEqual(envelope["result"]["type"], "item")
        self.assertEqual(envelope["result"]["ok"], True)
        mod = self.root / "mods" / "item-mod"
        self.assertTrue((mod / "mod.ini").is_file())
        self.assertTrue((mod / "main.lua").is_file())
        self.assertTrue((mod / "lib" / "mhgu.lua").is_file())
        main_lua = (mod / "main.lua").read_text(encoding="utf-8")
        self.assertIn("Seal of Test", main_lua)
        self.assertIn("测试护符", main_lua)
        self.assertIn("created", envelope["result"]["output"])
        # The generated mod passes the same dispatcher's check tool (exit 0 structured).
        code, envelope, _ = self.call("check", {"mod": "mods/item-mod"})
        self.assertEqual(code, 0, envelope)

    def test_content_new_metadata_quest_and_meta(self) -> None:
        code, envelope, _ = self.call(
            "content_new",
            {
                "mod_id": "quest-mod",
                "dest": "mods",
                "type": "quest",
                "name": "Agent Test Quest",
                "content_id": 0x7010,
                "meta": {"category": "hub", "rank": 3, "level": 2},
            },
            allow_write=True,
        )
        self.assertEqual(code, 0, envelope)
        assert envelope is not None
        self.assertIs(envelope["ok"], True)
        self.assertIn("quest metadata-only content mod", envelope["result"]["output"])
        main_lua = (self.root / "mods" / "quest-mod" / "main.lua").read_text(encoding="utf-8")
        self.assertIn("Agent Test Quest", main_lua)
        self.assertIn("hub", main_lua)
        self.assertIn("rank", main_lua)

    def test_content_new_failure_is_structured_exit_2(self) -> None:
        code, envelope, _ = self.call(
            "content_new",
            {"mod_id": "bad-item", "dest": "mods", "type": "item", "native_id": 5301},
            allow_write=True,
        )
        self.assertEqual(code, 2)
        assert envelope is not None
        self.assertIs(envelope["ok"], False)
        self.assertEqual(envelope["exit_code"], 2)
        self.assertIsNotNone(envelope["result"])
        ok, error = envelope["result"]["ok"], envelope["result"]["errors"][0]
        self.assertIs(ok, False)
        self.assertIn("name", error)
        self.assertEqual(envelope["error"], error)
        self.assertIs(agent_mod.envelope_is_error(envelope), True)
        self.assertFalse((self.root / "mods" / "bad-item").exists())

    def test_content_new_style_and_armor(self) -> None:
        code, envelope, _ = self.call(
            "content_new",
            {
                "mod_id": "style-mod",
                "dest": "mods",
                "type": "style",
                "name": "Valor LS",
                "base": "valor",
                "kinds": "ls",
                "style_id": 42,
            },
            allow_write=True,
        )
        self.assertEqual(code, 0, envelope)
        assert envelope is not None
        self.assertIn("style content mod", envelope["result"]["output"])
        code, envelope, _ = self.call(
            "content_new",
            {
                "mod_id": "armor-mod",
                "dest": "mods",
                "type": "armor",
                "native_id": 1287,
                "name": "Test Armor",
                "part": 0,
                "defense": "12,14,16",
                "shop": False,
            },
            allow_write=True,
        )
        self.assertEqual(code, 0, envelope)
        assert envelope is not None
        self.assertIn("armor content mod", envelope["result"]["output"])

    def test_content_batch_real_write(self) -> None:
        spec = {
            "mod_id": "kit",
            "entries": [
                {"type": "item", "id": 5301, "name": "Seal"},
                {"type": "style", "name": "Valor LS", "base": "valor", "kinds": ["ls"]},
            ],
        }
        _write(self.root / "specs" / "kit.json", json.dumps(spec))
        code, envelope, _ = self.call(
            "content_batch", {"spec_path": "specs/kit.json", "out": "mods"}, allow_write=True
        )
        self.assertEqual(code, 0, envelope)
        assert envelope is not None
        self.assertIs(envelope["ok"], True)
        self.assertEqual(envelope["result"]["ok"], True)
        self.assertEqual(envelope["result"]["output"], str((self.root / "mods" / "kit").resolve()))
        self.assertTrue((self.root / "mods" / "kit" / "mod.ini").is_file())
        self.assertEqual(len(envelope["result"]["entries"]), 2)

    def test_content_batch_missing_spec_is_structured_exit_2(self) -> None:
        code, envelope, _ = self.call(
            "content_batch", {"spec_path": "specs/missing.json", "out": "mods"}, allow_write=True
        )
        self.assertEqual(code, 2)
        assert envelope is not None
        self.assertIs(envelope["ok"], False)
        self.assertEqual(envelope["exit_code"], 2)
        self.assertIsNotNone(envelope["result"])
        self.assertIs(envelope["result"]["ok"], False)
        self.assertIn("missing.json", envelope["result"]["error"])
        self.assertIs(agent_mod.envelope_is_error(envelope), True)

    def test_pack_index_install_cycle(self) -> None:
        # pack: archive output inside the root.
        code, envelope, _ = self.call(
            "pack", {"mod": "mods/demo-mod", "out": "dist/demo-mod-1.0.0.rmod"}, allow_write=True
        )
        self.assertEqual(code, 0, envelope)
        assert envelope is not None
        self.assertIs(envelope["ok"], True)
        self.assertEqual(envelope["result"]["command"], "pack")
        self.assertEqual(envelope["result"]["returncode"], 0)
        archive = self.root / "dist" / "demo-mod-1.0.0.rmod"
        self.assertTrue(archive.is_file())
        self.assertIn("packed", envelope["result"]["stdout"])

        # index: build index.json for the archive directory.
        code, envelope, _ = self.call("index", {"dir": "dist"}, allow_write=True)
        self.assertEqual(code, 0, envelope)
        assert envelope is not None
        self.assertIs(envelope["ok"], True)
        self.assertEqual(envelope["result"]["ok"], True)
        self.assertTrue((self.root / "dist" / "index.json").is_file())
        self.assertEqual(envelope["result"]["count"], 1)

        # install --dry-run: verifies and writes nothing.
        code, envelope, _ = self.call(
            "install",
            {"index": "dist/index.json", "mod_id": "demo-mod", "dest": "installed", "dry_run": True},
            allow_write=True,
        )
        self.assertEqual(code, 0, envelope)
        assert envelope is not None
        self.assertIs(envelope["result"]["ok"], True)
        self.assertEqual(envelope["result"]["mode"], "dry-run")
        self.assertIs(envelope["result"]["installed"], False)
        self.assertFalse((self.root / "installed" / "demo-mod").exists())

        # install for real: copies the archive into <root>/installed/demo-mod and runs rmod_check.
        code, envelope, _ = self.call(
            "install", {"index": "dist/index.json", "mod_id": "demo-mod", "dest": "installed"}, allow_write=True
        )
        self.assertEqual(code, 0, envelope)
        assert envelope is not None
        self.assertIs(envelope["ok"], True)
        self.assertIs(envelope["result"]["ok"], True)
        self.assertEqual(envelope["result"]["mode"], "install")
        self.assertIs(envelope["result"]["installed"], True)
        installed = self.root / "installed" / "demo-mod"
        self.assertTrue((installed / "mod.ini").is_file())
        self.assertTrue((installed / "main.lua").is_file())
        self.assertEqual(envelope["result"]["check"]["ok"], True)

        # Re-install without force -> structured exit-1 failure; with force -> success.
        code, envelope, _ = self.call(
            "install", {"index": "dist/index.json", "mod_id": "demo-mod", "dest": "installed"}, allow_write=True
        )
        self.assertEqual(code, 1, envelope)
        assert envelope is not None
        self.assertIs(envelope["ok"], False)
        self.assertEqual(envelope["exit_code"], 1)
        self.assertIsNotNone(envelope["result"])
        self.assertIs(agent_mod.envelope_is_error(envelope), False)
        code, envelope, _ = self.call(
            "install",
            {"index": "dist/index.json", "mod_id": "demo-mod", "dest": "installed", "force": True},
            allow_write=True,
        )
        self.assertEqual(code, 0, envelope)

    def test_pack_with_key_and_outside_key_denied(self) -> None:
        priv, pub = write_fake_keys(self.root / "keys")
        code, envelope, _ = self.call(
            "pack",
            {"mod": "mods/demo-mod", "out": "dist/signed.rmod", "key": "keys/ed25519.key", "pub": "keys/ed25519.pub"},
            allow_write=True,
        )
        self.assertEqual(code, 0, envelope)
        assert envelope is not None
        self.assertIn("signed=ed25519", envelope["result"]["stdout"])

        outside_key = _write(self.outside / "outside.key", "FAKE-PRIVATE:x")
        code, envelope, _ = self.call(
            "pack",
            {"mod": "mods/demo-mod", "out": "dist/bad.rmod", "key": str(outside_key)},
            allow_write=True,
        )
        self.assertEqual(code, 2)
        self.assert_error_envelope(envelope, "outside allowed roots")
        self.assertFalse((self.root / "dist" / "bad.rmod").exists())

    def test_release_archive_with_index_and_force(self) -> None:
        # Unsigned release: pack + verify + release.json/RELEASE.md + index.json + deterministic bundle.
        code, envelope, _ = self.call(
            "release",
            {"mod": "mods/demo-mod", "out": "dist", "archive": True, "with_index": True},
            allow_write=True,
        )
        self.assertEqual(code, 0, envelope)
        assert envelope is not None
        result = envelope["result"]
        self.assertIs(envelope["ok"], True)
        self.assertEqual(result["command"], "release")
        self.assertEqual(result["mode"], "pack")
        self.assertIs(result["ok"], True)
        self.assertIs(result["archive"]["signed"], False)
        self.assertIsNotNone(result["bundle"])
        self.assertIsNotNone(result["index"])
        self.assertEqual(result["index"]["count"], 1)
        self.assertIsNone(result["index"]["signature"])
        out = self.root / "dist"
        for name in (
            "demo-mod-1.0.0.rmod",
            "release.json",
            "RELEASE.md",
            "index.json",
            "demo-mod-1.0.0-release.zip",
        ):
            self.assertTrue((out / name).is_file(), name)

        # Custom archive name (plain file name inside out) is forwarded.
        code, envelope, _ = self.call(
            "release",
            {"mod": "mods/demo-mod", "out": "dist2", "archive": True, "archive_name": "bundle.zip"},
            allow_write=True,
        )
        self.assertEqual(code, 0, envelope)
        assert envelope is not None
        self.assertTrue((self.root / "dist2" / "bundle.zip").is_file())

        # A second run without force refuses to overwrite: release raises a fatal
        # (exit 2, no JSON) before any upstream tool runs -> policy-style envelope error.
        code, envelope, _ = self.call(
            "release", {"mod": "mods/demo-mod", "out": "dist", "archive": True}, allow_write=True
        )
        self.assertEqual(code, 2, envelope)
        self.assert_error_envelope(envelope, "output already exists")
        self.assertIn("--force", envelope["error"])

        # force=true overwrites and succeeds.
        code, envelope, _ = self.call(
            "release",
            {"mod": "mods/demo-mod", "out": "dist", "archive": True, "with_index": True, "force": True},
            allow_write=True,
        )
        self.assertEqual(code, 0, envelope)

    def test_release_signed_archive_with_fake_keys(self) -> None:
        # The fake upstream pack understands FAKE-PRIVATE/FAKE-PUBLIC keys (no cryptography needed).
        write_fake_keys(self.root / "keys")
        code, envelope, _ = self.call(
            "release",
            {
                "mod": "mods/demo-mod",
                "out": "dist",
                "key": "keys/ed25519.key",
                "pub": "keys/ed25519.pub",
            },
            allow_write=True,
        )
        self.assertEqual(code, 0, envelope)
        assert envelope is not None
        result = envelope["result"]
        self.assertIs(result["ok"], True)
        self.assertIs(result["archive"]["signed"], True)
        self.assertIs(result["archive"]["verified"], True)
        self.assertTrue((self.root / "dist" / "demo-mod-1.0.0.rmod").is_file())

    @unittest.skipUnless(HAS_CRYPTO, "cryptography is required for Ed25519 index signing")
    def test_release_signed_archive_and_index_with_real_keys(self) -> None:
        from rmtool import distribution

        try:
            from test_index_verify import _make_keys
        except ImportError:  # pragma: no cover
            from tests.test_index_verify import _make_keys  # type: ignore[no-redef]

        keys = self.root / "keys"
        keys.mkdir()
        priv, pub = _make_keys(keys)
        code, envelope, _ = self.call(
            "release",
            {
                "mod": "mods/demo-mod",
                "out": "dist",
                "archive": True,
                "with_index": True,
                "key": "keys/ed25519.key",
                "pub": "keys/ed25519.pub",
            },
            allow_write=True,
        )
        self.assertEqual(code, 0, envelope)
        assert envelope is not None
        result = envelope["result"]
        self.assertIs(envelope["ok"], True)
        self.assertIs(result["archive"]["signed"], True)
        self.assertIs(result["archive"]["verified"], True)
        self.assertIsNotNone(result["bundle"])
        self.assertIs(result["index"]["signature"]["signed"], True)
        self.assertEqual(result["index"]["signature"]["alg"], "ed25519")
        sig = self.root / "dist" / "index.json.sig"
        self.assertTrue(sig.is_file())
        self.assertTrue(sig.read_text(encoding="ascii").startswith("ed25519:"))
        # The signed index verifies through the agent index_verify tool with the real public key.
        code, envelope, _ = self.call("index_verify", {"index": "dist/index.json", "pub": "keys/ed25519.pub"})
        self.assertEqual(code, 0, envelope)
        assert envelope is not None
        self.assertIs(envelope["result"]["ok"], True)
        self.assertIs(envelope["result"]["signature"]["verified"], True)

    def test_release_report_only_tool_not_exposed(self) -> None:
        manifest = agent_mod.manifest_data()
        row = next(tool for tool in manifest["tools"] if tool["name"] == "release")
        self.assertNotIn("report_only", row["inputSchema"]["properties"])
        self.assertEqual(row["inputSchema"]["required"], ["mod"])

    def test_ci_init_dry_run_write_and_force(self) -> None:
        code, envelope, _ = self.call(
            "ci_init",
            {"mod": "mods/demo-mod", "out": "out/rm-mod.yml", "mod_path": ".", "sign": True, "dry_run": True},
            allow_write=True,
        )
        self.assertEqual(code, 0, envelope)
        assert envelope is not None
        self.assertIs(envelope["result"]["ok"], True)
        self.assertIs(envelope["result"]["written"], False)
        self.assertIn("name: RM mod checks", envelope["result"]["workflow"])
        self.assertIn("RM_SIGNING_KEY_B64", envelope["result"]["workflow"])
        self.assertFalse((self.root / "out" / "rm-mod.yml").exists())

        code, envelope, _ = self.call(
            "ci_init", {"mod": "mods/demo-mod", "out": "out/rm-mod.yml", "mod_path": "."}, allow_write=True
        )
        self.assertEqual(code, 0, envelope)
        assert envelope is not None
        self.assertIs(envelope["result"]["written"], True)
        self.assertTrue((self.root / "out" / "rm-mod.yml").is_file())

        # Existing workflow without force -> fatal exit 2 with a structured JSON error payload.
        code, envelope, _ = self.call(
            "ci_init", {"mod": "mods/demo-mod", "out": "out/rm-mod.yml", "mod_path": "."}, allow_write=True
        )
        self.assertEqual(code, 2)
        assert envelope is not None
        self.assertIs(envelope["ok"], False)
        self.assertEqual(envelope["exit_code"], 2)
        self.assertIsNotNone(envelope["result"])
        self.assertIs(envelope["result"]["ok"], False)
        self.assertIn("already exists", envelope["result"]["error"])
        self.assertIs(agent_mod.envelope_is_error(envelope), True)

        code, envelope, _ = self.call(
            "ci_init", {"mod": "mods/demo-mod", "out": "out/rm-mod.yml", "mod_path": ".", "force": True}, allow_write=True
        )
        self.assertEqual(code, 0, envelope)

    @unittest.skipUnless(shutil.which("git"), "git is required for ci init layout tests")
    def test_ci_init_default_out_confined_to_roots(self) -> None:
        repo_dir = self.tmp / "git-repo"
        repo_dir.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=str(repo_dir), capture_output=True, text=True, timeout=30, env=_base_env())
        write_mod(repo_dir / "mods", "git-mod")
        # Root == repository root: the implicit output (.github/workflows/rm-mod.yml)
        # is inside the root and allowed without passing --out.
        code, envelope, _ = self.call(
            "ci_init", {"mod": "mods/git-mod"}, allow_write=True, roots=[repo_dir]
        )
        self.assertEqual(code, 0, envelope)
        assert envelope is not None
        workflow = repo_dir / ".github" / "workflows" / "rm-mod.yml"
        self.assertTrue(workflow.is_file())
        self.assertEqual(envelope["result"]["path"], str(workflow.resolve()))

        # Root == only the mod directory: the implicit workflow path is derived
        # from the git repository root ABOVE the root, so the policy preflight
        # must deny the write before anything is created.
        mod_root = repo_dir / "mods" / "git-mod"
        code, envelope, _ = self.call("ci_init", {"mod": "."}, allow_write=True, roots=[mod_root])
        self.assertEqual(code, 2)
        self.assert_error_envelope(envelope, "outside allowed roots")
        self.assertIn("out=", envelope["error"])
        self.assertEqual(list((mod_root / ".github").glob("*")) if (mod_root / ".github").exists() else [], [])

    def test_content_new_outside_dest_and_spec_denied(self) -> None:
        spec = _write(self.outside / "spec.json", json.dumps({"mod_id": "x", "entries": [{"type": "item", "id": 5301, "name": "X"}]}))
        code, envelope, _ = self.call(
            "content_batch", {"spec_path": str(spec), "out": "mods"}, allow_write=True
        )
        self.assertEqual(code, 2)
        self.assert_error_envelope(envelope, "outside allowed roots")
        code, envelope, _ = self.call(
            "content_batch", {"spec_path": "specs/spec.json", "out": str(self.outside)}, allow_write=True
        )
        self.assertEqual(code, 2)
        self.assert_error_envelope(envelope, "outside allowed roots")
        code, envelope, _ = self.call(
            "content_new",
            {"mod_id": "escape", "dest": str(self.outside), "type": "item", "native_id": 5301, "name": "Escape"},
            allow_write=True,
        )
        self.assertEqual(code, 2)
        self.assert_error_envelope(envelope, "outside allowed roots")
        self.assertFalse((self.outside / "escape").exists())


# --------------------------------------------------------------------------- MCP protocol


class MCPProtocolTest(AgentTestCase):
    def _session(self, **kwargs: Any) -> MCPSession:
        defaults: dict[str, Any] = {"roots": [self.root], "relink": self.relink}
        defaults.update(kwargs)
        session = MCPSession(**defaults)
        self.addCleanup(session.close)
        return session

    def test_initialize_negotiation(self) -> None:
        session = self._session()
        init = session.initialize(protocol="2025-06-18")
        self.assertEqual(init["protocolVersion"], "2025-06-18")
        self.assertEqual(init["serverInfo"]["name"], "mhgu-rm-tools")
        self.assertEqual(init["serverInfo"]["version"], "0.1.0")
        self.assertIn("tools", init["capabilities"])
        self.assertIs(init["capabilities"]["tools"]["listChanged"], False)
        self.assertIsInstance(init["instructions"], str)
        self.assertIn("--allow-write", init["instructions"])
        self.assertIn("structuredContent", init["instructions"])

        # Older supported revision is echoed; unknown/future versions fall back to the default.
        session.send_line('{"jsonrpc":"2.0","id":900,"method":"initialize","params":{"protocolVersion":"2025-03-26"}}')
        response = session.read_line()
        self.assertEqual(response["id"], 900)
        self.assertEqual(response["result"]["protocolVersion"], "2025-03-26")
        session.send_line('{"jsonrpc":"2.0","id":901,"method":"initialize","params":{"protocolVersion":"2099-01-01"}}')
        response = session.read_line()
        self.assertEqual(response["result"]["protocolVersion"], "2025-06-18")
        # Missing protocolVersion also yields the default rather than an error.
        session.send_line('{"jsonrpc":"2.0","id":902,"method":"initialize","params":{}}')
        response = session.read_line()
        self.assertEqual(response["result"]["protocolVersion"], "2025-06-18")

    def test_ping_and_notifications_ignored(self) -> None:
        session = self._session()
        session.initialize()
        self.assertEqual(session.request("ping", {})["result"], {})
        # Notifications produce no response and never break the stream.
        session.notify("notifications/initialized")
        session.notify("notifications/cancelled", {"requestId": 1})
        session.notify("notifications/unknown-example", {"x": 1})
        self.assertEqual(session.request("ping", {})["result"], {})
        # Client responses to (never sent) server requests are ignored as well.
        session.send_line('{"jsonrpc":"2.0","id":77,"result":{}}')
        self.assertEqual(session.request("ping", {})["result"], {})
        code, _stderr = session.close()
        self.assertEqual(code, 0)

    def test_tools_list_matches_manifest(self) -> None:
        manifest = agent_mod.manifest_data()
        by_name = {row["name"]: row for row in manifest["tools"]}
        session = self._session()
        session.initialize()
        response = session.request("tools/list", {})
        tools = response["result"]["tools"]
        self.assertEqual([tool["name"] for tool in tools], list(EXPECTED_TOOLS))
        self.assertEqual(len(tools), 29)
        for tool in tools:
            row = by_name[tool["name"]]
            self.assertEqual(tool["inputSchema"], row["inputSchema"], tool["name"])
            self.assertEqual(tool["annotations"], row["annotations"], tool["name"])
            self.assertEqual(tool["description"], row["description"], tool["name"])
            self.assertEqual(tool["title"], row["title"], tool["name"])
            self.assertNotIn("write", tool)
            self.assertIs(tool["annotations"]["readOnlyHint"], tool["name"] in EXPECTED_READ_ONLY)
        # require no pagination cursor for the full list
        self.assertNotIn("nextCursor", response["result"])

    def test_tools_call_read_only_result_shape_and_text(self) -> None:
        session = self._session()
        session.initialize()
        result = session.tools_call("presets", {"id": "workflow-explain"})
        self.assertEqual(set(result), {"content", "structuredContent", "isError"})
        self.assertIs(result["isError"], False)
        self.assertIsInstance(result["content"], list)
        self.assertEqual(result["content"][0]["type"], "text")
        envelope = result["structuredContent"]
        self.assertEqual(envelope["tool"], "presets")
        self.assertIs(envelope["ok"], True)
        self.assertEqual(envelope["exit_code"], 0)
        self.assertIsInstance(envelope["duration_ms"], int)
        self.assertEqual(envelope["result"]["preset"]["id"], "workflow-explain")
        # content[0].text is the pretty JSON envelope for normal results.
        self.assertEqual(json.loads(result["content"][0]["text"]), envelope)
        self.assertIn('\n  "tool": "presets"', result["content"][0]["text"])

    def test_motion_review_confines_both_inputs(self):
        session = self._session()
        session.initialize()
        sample = "trial,time,slot,x,z\n1,10:00:00.000,42,0,0\n1,10:00:00.100,42,3,4\n"
        (self.root / "path.csv").write_text(sample, encoding="utf-8")
        args = dict(trace="path.csv", baseline="path.csv", slot=42, window_ms=100)
        result = session.tools_call("motion_review", args)
        self.assertEqual(result["structuredContent"]["result"]["current"]["median_peak"], 5)
        for key in ("trace", "baseline"):
            self.assertTrue(session.tools_call("motion_review", {**args, key: "../other.csv"})["isError"])

    def test_read_only_log_review_compares_and_confines_both_paths(self) -> None:
        session = self._session()
        session.initialize()
        sample = ("[rm] Runtime Mods: 1 loaded, 0 failed\n"
                  "[rm] [rm:gem] wasm hook error at menu phase 3: trap\n")
        for name in ("solo.log", "mixed.log"):
            (self.root / name).write_text(sample, encoding="utf-8")
        args = {"log": "mixed.log", "baseline": "solo.log"}
        result = session.tools_call("log_review", args)
        self.assertIs(result["isError"], False)
        report = result["structuredContent"]
        self.assertFalse(report["ok"])
        self.assertEqual(report["exit_code"], 1)
        self.assertEqual(report["result"]["runtime_errors"][0]["baseline_count"], 1)
        for key in args:
            denied = session.tools_call("log_review", {**args, key: "../outside.log"})
            self.assertTrue(denied["isError"], key)
            self.assertEqual(denied["structuredContent"]["exit_code"], 2)
            self.assertIn("root", str(denied["structuredContent"]["error"]).lower())

    def test_compat_uses_only_operator_registry_and_validates_ids(self) -> None:
        tools = self.root / "test-registry" / "tools"
        tools.mkdir(parents=True)
        (tools / "compat.py").write_text(
            'import json, sys\nprint(json.dumps({"args": sys.argv[1:]}))\n', encoding="utf-8"
        )
        session = self._session(env={**_base_env(), "MHGUXX_COMPAT": str(tools.parent)})
        session.initialize()
        args = {"mods": ["rise-db", "gu-levels"]}
        report = session.tools_call("compat", args)["structuredContent"]
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["result"]["args"], ["--mods", *args["mods"], "--json"])
        for invalid in ({"registry": "test-registry", **args}, {"mods": ["--report"]}, {"mods": []}):
            response = session.request("tools/call", {"name": "compat", "arguments": invalid})
            self.assertEqual(response["error"]["code"], -32602, invalid)
        unconfigured = self._session(env={**_base_env(), "MHGUXX_COMPAT": "test-registry"})
        unconfigured.initialize()
        denied = unconfigured.tools_call("compat", args)
        self.assertTrue(denied["isError"])
        self.assertIn("MHGUXX_COMPAT", denied["structuredContent"]["error"])

    def test_universal_is_read_only_with_confined_stage(self) -> None:
        stage = self.root / "stage"
        mod = stage / "runtime_mods" / "example"
        mod.mkdir(parents=True)
        (mod / "mod.ini").write_text("[mod]\nid=example\nversion=1.2\nkind=native\n", encoding="utf-8")
        session = self._session()
        session.initialize()
        args = {"stage": "stage", "resources": ["runtime_mods/example/icon.png"]}
        result = session.tools_call("universal", args)
        self.assertFalse(result["isError"], result)
        self.assertEqual(result["structuredContent"]["exit_code"], 1)
        self.assertIn("missing required resource: runtime_mods/example/icon.png",
                      result["structuredContent"]["result"]["problems"])
        self.assertTrue(session.tools_call("universal", {"stage": "../outside"})["isError"])
        denied = session.request("tools/call", {"name": "universal", "arguments": {**args, "out": "result.zip"}})
        self.assertEqual(denied["error"]["code"], -32602)
        self.assertFalse((self.root / "result.zip").exists())

    def test_tools_call_exit_1_structured_is_not_error(self) -> None:
        write_mod(self.mods, "bad-mod", game="1.3.0", main_lua=None)
        session = self._session()
        session.initialize()
        result = session.tools_call("check", {"mod": "mods/bad-mod"})
        self.assertIs(result["isError"], False)
        envelope = result["structuredContent"]
        self.assertIs(envelope["ok"], False)
        self.assertEqual(envelope["exit_code"], 1)
        self.assertIsNotNone(envelope["result"])
        self.assertNotIn("error", envelope)
        self.assertGreater(len(envelope["result"]["results"][0]["errors"]), 0)
        self.assertEqual(json.loads(result["content"][0]["text"]), envelope)

    def test_tools_call_write_denied_without_allow_write(self) -> None:
        session = self._session()
        session.initialize()
        result = session.tools_call("new", {"mod_id": "mcp-denied", "dest": "mods"})
        self.assertIs(result["isError"], True)
        envelope = result["structuredContent"]
        self.assertIs(envelope["ok"], False)
        self.assertEqual(envelope["exit_code"], 2)
        self.assertIsNone(envelope["result"])
        self.assertIn("allow-write", envelope["error"])
        self.assertIn("write tool", envelope["error"])
        # isError results carry the error text (not a JSON envelope) in content[0].text.
        self.assertEqual(result["content"][0]["text"], envelope["error"])
        self.assertFalse((self.root / "mods" / "mcp-denied").exists())

    def test_tools_call_allow_write_end_to_end(self) -> None:
        session = self._session(allow_write=True)
        session.initialize()
        result = session.tools_call("new", {"mod_id": "mcp-created", "dest": "mods", "template": "lua"})
        self.assertIs(result["isError"], False)
        envelope = result["structuredContent"]
        self.assertIs(envelope["ok"], True)
        self.assertEqual(envelope["exit_code"], 0)
        self.assertTrue((self.root / "mods" / "mcp-created" / "mod.ini").is_file())
        self.assertTrue((self.root / "mods" / "mcp-created" / "main.lua").is_file())
        self.assertIn("created", envelope["result"]["output"])
        # The created mod is immediately visible to read-only tools in the same session.
        result = session.tools_call("check", {"mod": "mods/mcp-created"})
        self.assertIs(result["isError"], False)
        self.assertIs(result["structuredContent"]["ok"], True)

    def test_tools_call_outside_root_denied(self) -> None:
        write_mod(self.outside, "outside-mod")
        session = self._session()
        session.initialize()
        result = session.tools_call("coexist", {"paths": [str(self.outside)]})
        self.assertIs(result["isError"], True)
        envelope = result["structuredContent"]
        self.assertEqual(envelope["exit_code"], 2)
        self.assertIsNone(envelope["result"])
        self.assertIn("outside allowed roots", envelope["error"])
        self.assertEqual(result["content"][0]["text"], envelope["error"])
        # The server keeps serving after a policy denial.
        result = session.tools_call("presets", {})
        self.assertIs(result["isError"], False)

    def test_unknown_tool_and_invalid_args_are_32602(self) -> None:
        session = self._session()
        session.initialize()
        cases = [
            ("tools/call", {"name": "no-such-tool", "arguments": {}}, "Unknown tool"),
            ("tools/call", {"name": "presets", "arguments": {"bogus": 1}}, "unknown property"),
            ("tools/call", {"name": "check", "arguments": {}}, "missing required property 'mod'"),
            ("tools/call", {"name": "presets", "arguments": {"id": 5}}, "expected string"),
            ("tools/call", {"name": "new", "arguments": {"mod_id": "../escape", "dest": "."}}, "does not match pattern"),
            ("tools/call", {"name": "presets", "arguments": []}, "must be an object"),
            ("tools/call", {}, "string 'name'"),
            ("tools/call", [], "params must be an object"),
            ("initialize", [], "params must be an object"),
        ]
        for method, params, needle in cases:
            response = session.request(method, params)
            self.assertIn("error", response, f"{method} {params!r} should fail")
            error = response["error"]
            self.assertEqual(error["code"], -32602, f"{method} {params!r}: {error}")
            if needle:
                self.assertIn(needle, error["message"], f"{method} {params!r}")
        # Omitting "arguments" (or passing null) means {} and is valid.
        for params in ({"name": "presets"}, {"name": "presets", "arguments": None}):
            ok = session.request("tools/call", params)
            self.assertNotIn("error", ok, params)
            self.assertIs(ok["result"]["isError"], False)
            self.assertIs(ok["result"]["structuredContent"]["ok"], True)
        # The stream is still usable after all those errors.
        self.assertEqual(session.request("ping", {})["result"], {})

    def test_unknown_method_and_parse_error(self) -> None:
        session = self._session()
        session.initialize()
        response = session.request("no/such/method", {})
        self.assertEqual(response["error"]["code"], -32601)
        self.assertIn("Method not found", response["error"]["message"])
        # Invalid JSON -> -32700 with id null; connection stays usable.
        session.send_line("{not valid json")
        response = session.read_line()
        self.assertIsNone(response["id"])
        self.assertEqual(response["error"]["code"], -32700)
        self.assertIn("Parse error", response["error"]["message"])
        self.assertEqual(session.request("ping", {})["result"], {})
        # A JSON value that is not a request object -> -32600 invalid request.
        session.send_line("[1, 2, 3]")
        response = session.read_line()
        self.assertEqual(response["error"]["code"], -32600)
        session.send_line('{"jsonrpc":"1.0","id":55,"method":"ping"}')
        response = session.read_line()
        self.assertEqual(response["error"]["code"], -32600)
        self.assertEqual(session.request("ping", {})["result"], {})

    def test_stdout_purity_and_stderr_diagnostics(self) -> None:
        session = self._session()
        session.initialize()
        session.tools_call("presets", {})
        session.tools_call("explain", {"list": True})
        session.notify("notifications/initialized")
        code, stderr = session.close()
        self.assertEqual(code, 0)
        # Every stdout line is a JSON-RPC 2.0 message; no logs or banners leak to stdout.
        self.assertEqual(len(session.stdout_lines), 3)  # initialize + presets + explain; notifications get no response
        for raw in session.stdout_lines:
            message = json.loads(raw.decode("utf-8"))
            self.assertEqual(message["jsonrpc"], "2.0")
            self.assertTrue("result" in message or "error" in message)
            self.assertNotIn("rmtool mcp:", raw.decode("utf-8"))
        # Diagnostics go to stderr.
        self.assertIn("rmtool mcp:", stderr)
        self.assertIn("MCP stdio server ready", stderr)
        self.assertIn("tool_call", stderr)
        self.assertIn("is_error=false", stderr)
        self.assertNotIn("Traceback", stderr)

    def test_log_file_jsonl_diagnostics(self) -> None:
        log_file = self.tmp / "logs" / "mcp.jsonl"
        session = self._session(log_file=log_file)
        session.initialize()
        session.tools_call("presets", {})
        session.tools_call("new", {"mod_id": "denied", "dest": "mods"})
        session.request("no/such/method", {})
        code, stderr = session.close()
        self.assertEqual(code, 0)
        self.assertEqual(stderr, "", "with --log-file diagnostics must not go to stderr")
        self.assertTrue(log_file.is_file())
        records = [json.loads(line) for line in log_file.read_text(encoding="utf-8").splitlines() if line.strip()]
        events = [record["event"] for record in records]
        self.assertIn("start", events)
        self.assertIn("initialize", events)
        self.assertIn("tool_call", events)
        self.assertIn("rpc_error", events)
        self.assertIn("stop", events)
        for record in records:
            self.assertIn("ts", record)
            self.assertIsInstance(record["event"], str)
        starts = [record for record in records if record["event"] == "start"]
        self.assertEqual(starts[0]["server"], "mhgu-rm-tools")
        self.assertEqual(starts[0]["allow_write"], False)
        tool_calls = [record for record in records if record["event"] == "tool_call"]
        self.assertEqual([record["tool"] for record in tool_calls], ["presets", "new"])
        self.assertIs(tool_calls[0]["ok"], True)
        self.assertIs(tool_calls[1]["is_error"], True)
        self.assertEqual(tool_calls[1]["exit_code"], 2)

    def test_content_length_framing_and_mirroring(self) -> None:
        session = self._session()
        init = session.initialize(framed=True)
        self.assertEqual(init["protocolVersion"], "2025-06-18")
        # Framed tools/list + framed tools/call: responses are Content-Length framed.
        response = session.request("tools/list", {}, framed=True)
        self.assertEqual(len(response["result"]["tools"]), 29)
        result = session.tools_call("presets", {"id": "workflow-explain"}, framed=True)
        self.assertIs(result["isError"], False)
        self.assertEqual(result["structuredContent"]["result"]["preset"]["id"], "workflow-explain")
        # Line-framed messages in the same session get line-framed responses (mirrored per message).
        self.assertEqual(session.request("ping", {})["result"], {})
        # And the next framed message is framed again.
        self.assertEqual(session.request("ping", {}, framed=True)["result"], {})
        code, stderr = session.close()
        self.assertEqual(code, 0)
        self.assertIn("rmtool mcp:", stderr)

    def test_timeout_handling(self) -> None:
        session = self._session(timeout=0.01)
        session.initialize()
        result = session.tools_call("explain", {"list": True})
        self.assertIs(result["isError"], True)
        envelope = result["structuredContent"]
        self.assertIs(envelope["ok"], False)
        self.assertEqual(envelope["exit_code"], 2)
        self.assertIs(envelope["timed_out"], True)
        self.assertIsNone(envelope["result"])
        self.assertIn("timed out", envelope["error"])
        self.assertEqual(result["content"][0]["text"], envelope["error"])
        # Server is still alive and responsive after a timeout.
        self.assertEqual(session.request("ping", {})["result"], {})

    def test_relative_root_and_multiple_roots(self) -> None:
        # Relative --root resolves against the server cwd; relative paths then resolve against that root.
        session = MCPSession(roots=[Path("workspace")], relink=self.relink, cwd=self.tmp, allow_write=True)
        self.addCleanup(session.close)
        session.initialize()
        result = session.tools_call("new", {"mod_id": "from-relative-root", "dest": "mods"})
        self.assertIs(result["isError"], False, result)
        self.assertTrue((self.root / "mods" / "from-relative-root" / "mod.ini").is_file())
        # Second root allows a path outside the first root.
        other = write_mod(self.outside, "outside-mod")
        session2 = self._session(roots=[self.root, self.outside])
        session2.initialize()
        result = session2.tools_call("check", {"mod": str(other)})
        self.assertIs(result["isError"], False)
        self.assertIs(result["structuredContent"]["ok"], True)
        # A directory outside both roots is still denied.
        third = self.tmp / "third"
        third.mkdir()
        result = session2.tools_call("coexist", {"paths": [str(third)]})
        self.assertIs(result["isError"], True)
        self.assertIn("outside allowed roots", result["structuredContent"]["error"])

    def test_invalid_root_fails_startup(self) -> None:
        proc = subprocess.run(
            [sys.executable, "-B", "-m", "rmtool", "mcp", "--root", str(self.tmp / "missing-root")],
            cwd=str(REPO),
            env=_base_env(),
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stdout, "")
        self.assertIn("not an existing directory", proc.stderr)

    def test_unsupported_transport_rejected(self) -> None:
        # argparse rejects anything but stdio before the server starts.
        code, out, err = run_cli(["mcp", "--transport", "http"])
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("invalid choice", err)
        # cmd_mcp also refuses a non-stdio transport defensively without touching stdin.
        import types

        err_out = io.StringIO()
        with contextlib.redirect_stderr(err_out):
            code = agent_mod.cmd_mcp(types.SimpleNamespace(transport="http", root=None, allow_write=False, relink=None, ports=None, timeout=120.0, log_file=None))
        self.assertEqual(code, 2)
        self.assertIn("only stdio", err_out.getvalue())

    def test_end_to_end_chain_over_mcp(self) -> None:
        """check -> deps -> explain -> pack -> index -> install -> ci keep working through MCP."""
        write_mod(self.mods, "user-mod", extra="\n[dependencies]\ndemo-mod = >=1.0.0\n")
        session = self._session(allow_write=True)
        session.initialize()

        def call(tool: str, arguments: dict[str, Any], *, expect_error: bool = False) -> dict[str, Any]:
            result = session.tools_call(tool, arguments)
            self.assertIs(result["isError"], expect_error, f"{tool}: {result['structuredContent']}")
            return result["structuredContent"]

        envelope = call("check", {"mod": "mods/demo-mod"})
        self.assertIs(envelope["ok"], True)
        envelope = call("deps", {"target": "mods/user-mod"})
        self.assertIs(envelope["ok"], True)
        self.assertEqual(envelope["result"]["order"], ["demo-mod", "user-mod"])
        envelope = call("release_review", {"mod": "mods/demo-mod"})
        self.assertIs(envelope["ok"], True)
        self.assertFalse((self.root / "dist").exists())
        envelope = call("pack", {"mod": "mods/demo-mod", "out": "dist/demo-mod-1.0.0.rmod"})
        self.assertIs(envelope["ok"], True)
        envelope = call("index", {"dir": "dist"})
        self.assertIs(envelope["ok"], True)
        envelope = call("install", {"index": "dist/index.json", "mod_id": "demo-mod", "dest": "installed", "dry_run": True})
        self.assertIs(envelope["ok"], True)
        self.assertFalse((self.root / "installed").exists())
        envelope = call("install", {"index": "dist/index.json", "mod_id": "demo-mod", "dest": "installed"})
        self.assertIs(envelope["ok"], True)
        self.assertTrue((self.root / "installed" / "demo-mod" / "mod.ini").is_file())
        envelope = call("ci_init", {"mod": "mods/demo-mod", "out": "ci/rm-mod.yml", "mod_path": "."})
        self.assertIs(envelope["ok"], True)
        self.assertTrue((self.root / "ci" / "rm-mod.yml").is_file())
        # Policy denial is still enforced in an --allow-write session for paths outside roots.
        envelope = call("pack", {"mod": "mods/demo-mod", "out": str(self.outside / "escape.rmod")}, expect_error=True)
        self.assertIn("outside allowed roots", envelope["error"])
        self.assertFalse((self.outside / "escape.rmod").exists())


# --------------------------------------------------------------------------- example client


class ExampleClientTest(AgentTestCase):
    def run_client(self, *args: str, cwd: Path | None = None, timeout: float = 180.0) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-B", str(CLIENT), *args],
            cwd=str(cwd or REPO),
            env=_base_env(),
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )

    def test_self_check(self) -> None:
        proc = self.run_client("--self-check", "--json")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertIs(payload["self_check"], True)
        names = [check["name"] for check in payload["checks"]]
        for expected in (
            "initialize.protocol",
            "initialize.server",
            "tools/list.count",
            "tools/list.read-only",
            "tools/list.write",
            "tools/call.explain",
            "tools/call.presets",
            "tools/call.write-denied",
            "unknown-tool",
            "invalid-args",
            "unknown-method",
            "parse-error",
            "unknown-notification-ignored",
            "framed.initialize",
            "framed.tools/list",
            "framed.tools/call",
            "clean-shutdown",
        ):
            self.assertIn(expected, names)
        self.assertTrue(all(check["ok"] for check in payload["checks"]), payload)
        self.assertGreaterEqual(len(payload["checks"]), 20)

    def test_self_check_human_and_never_writes(self) -> None:
        proc = self.run_client("--self-check")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("self-check: ", proc.stdout)
        self.assertIn("-> OK", proc.stdout)
        self.assertIn("PASS tools/call.write-denied", proc.stdout)
        self.assertFalse((REPO / "selfcheck-demo").exists())
        # --allow-write is ignored by --self-check: it stays strictly read-only.
        proc = self.run_client("--root", str(self.root), "--allow-write", "--self-check")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertFalse((self.root / "selfcheck-demo").exists())

    def test_default_demo_json(self) -> None:
        proc = self.run_client("--root", str(self.root), "--json")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["server"]["name"], "mhgu-rm-tools")
        self.assertEqual(payload["protocolVersion"], "2025-06-18")
        self.assertEqual(len(payload["tools"]), 29)
        self.assertEqual(payload["call"]["name"], "presets")
        self.assertIs(payload["call"]["isError"], False)
        self.assertIs(payload["call"]["envelope"]["ok"], True)
        self.assertGreater(payload["call"]["envelope"]["result"]["count"], 0)

    def test_call_json_and_human(self) -> None:
        proc = self.run_client("--call", "explain", "--args", '{"list": true}', "--json")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        envelope = json.loads(proc.stdout)
        self.assertEqual(envelope["tool"], "explain")
        self.assertIs(envelope["ok"], True)
        self.assertIsInstance(envelope["result"]["topics"], list)
        self.assertGreater(len(envelope["result"]["topics"]), 0)

        proc = self.run_client("--call", "presets", "--args", '{"id": "workflow-explain"}')
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("call presets: ok", proc.stdout)
        self.assertIn('"id": "workflow-explain"', proc.stdout)

    def test_call_with_real_relink_fixture_and_findings_exit(self) -> None:
        write_mod(self.mods, "bad-mod", game="1.3.0", main_lua=None)
        proc = self.run_client(
            "--root", str(self.root), "--relink", str(self.relink),
            "--call", "check", "--args", '{"mod": "mods/bad-mod"}', "--json",
        )
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        envelope = json.loads(proc.stdout)
        self.assertIs(envelope["ok"], False)
        self.assertEqual(envelope["exit_code"], 1)
        self.assertIsNotNone(envelope["result"])
        self.assertNotIn("error", envelope)

        proc = self.run_client(
            "--root", str(self.root), "--relink", str(self.relink),
            "--call", "check", "--args", '{"mod": "mods/demo-mod"}', "--json",
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIs(json.loads(proc.stdout)["ok"], True)

    def test_call_write_denied_and_framed(self) -> None:
        proc = self.run_client(
            "--root", str(self.root), "--call", "new", "--args", '{"mod_id": "x", "dest": "."}', "--json"
        )
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        envelope = json.loads(proc.stdout)
        self.assertEqual(envelope["exit_code"], 2)
        self.assertIn("allow-write", envelope["error"])
        self.assertFalse((self.root / "x").exists())

        proc = self.run_client(
            "--root", str(self.root), "--framing", "content-length",
            "--call", "presets", "--args", '{"id": "workflow-explain"}', "--json",
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(json.loads(proc.stdout)["result"]["preset"]["id"], "workflow-explain")

    def test_call_write_allowed_with_flag(self) -> None:
        proc = self.run_client(
            "--root", str(self.root), "--relink", str(self.relink), "--allow-write",
            "--call", "new", "--args", '{"mod_id": "client-mod", "dest": "mods"}', "--json",
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIs(json.loads(proc.stdout)["ok"], True)
        self.assertTrue((self.root / "mods" / "client-mod" / "mod.ini").is_file())

    def test_bad_args_and_unknown_tool_exit_2(self) -> None:
        proc = self.run_client("--call", "presets", "--args", "not-json", "--json")
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("error", proc.stderr)
        proc = self.run_client("--call", "no-such-tool", "--json")
        # Unknown tool is a JSON-RPC -32602 error, not a tool result: the demo client exits 2.
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("JSON-RPC error -32602", proc.stderr)
        self.assertIn("no-such-tool", proc.stderr)


# --------------------------------------------------------------------------- optional real Relink


def _real_relink_root() -> Path | None:
    """Locate a real MHGUXX-Relink checkout for the optional real tests."""
    candidates: list[Path] = []
    for env_name in ("MHGUXX_RELINK", "MHGUXX_REAL_RELINK", "RMTOOL_TEST_REAL_RELINK"):
        raw = os.environ.get(env_name)
        if raw:
            candidates.append(Path(raw).expanduser())
    candidates += [REPO.parent / "MHGUXX-Relink", Path.cwd() / "MHGUXX-Relink", Path.home() / "MHGUXX-Relink"]
    for candidate in candidates:
        try:
            root = candidate.resolve()
        except OSError:
            continue
        sdk = root / "sdk" / "runtime-mod"
        if (sdk / "rmod_check.py").is_file() and (sdk / "rmod_list.py").is_file() and (sdk / "examples").is_dir():
            return root
    return None


_REAL_RELINK = _real_relink_root()


@unittest.skipUnless(_REAL_RELINK is not None, "real MHGUXX-Relink checkout not found (set MHGUXX_RELINK or RMTOOL_TEST_REAL_RELINK)")
class RealRelinkAgentTest(unittest.TestCase):
    """Optional validation against a real MHGUXX-Relink checkout (read-only + temp writes)."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="rmtool-agent-real-", dir=str(TMP_ROOT))
        self.tmp = Path(self._tmp.name).resolve()
        self.relink = _REAL_RELINK
        assert self.relink is not None
        self.root = self.tmp / "workspace"
        self.root.mkdir()
        self.examples = REPO / "examples" / "tiers-demo"
        self.tiers_user = self.examples / "user"

    def tearDown(self) -> None:
        # See AgentTestCase.tearDown: run addCleanup handlers first (Windows).
        self.doCleanups()
        self._tmp.cleanup()

    def call(self, tool: str, arguments: dict[str, Any] | None = None, *, allow_write: bool = False, roots: list[Path] | None = None) -> tuple[int, dict[str, Any]]:
        argv = ["agent", "call", tool]
        if arguments is not None:
            argv += ["--args", json.dumps(arguments)]
        for root in roots if roots is not None else [self.root]:
            argv += ["--root", str(root)]
        argv += ["--relink", str(self.relink), "--json"]
        if allow_write:
            argv.append("--allow-write")
        code, out, err = run_cli(argv)
        self.assertNotIn("Traceback", err)
        return code, json.loads(out)

    def test_doctor_info_and_mcp_handshake(self) -> None:
        code, envelope = self.call("doctor", {})
        self.assertEqual(code, 0, envelope)
        self.assertIs(envelope["ok"], True)
        code, envelope = self.call("info", {})
        self.assertEqual(code, 0, envelope)
        self.assertEqual(Path(envelope["result"]["relink"]["root"]), self.relink)
        session = MCPSession(roots=[self.root], relink=self.relink)
        self.addCleanup(session.close)
        session.initialize()
        result = session.tools_call("catalog", {"sections": ["manifest"]})
        self.assertIs(result["isError"], False)
        self.assertIs(result["structuredContent"]["ok"], True)
        self.assertGreater(len(result["structuredContent"]["result"]["manifest"]), 0)

    def test_real_examples_check_review_and_list(self) -> None:
        if not self.tiers_user.is_dir():
            self.skipTest("examples/tiers-demo/user fixture is missing")
        code, envelope = self.call(
            "check", {"mod": str(self.tiers_user)}, roots=[self.examples]
        )
        self.assertEqual(code, 0, envelope)
        self.assertIs(envelope["ok"], True)
        code, envelope = self.call(
            "release_review", {"mod": str(self.tiers_user)}, roots=[self.examples]
        )
        self.assertEqual(code, 0, envelope)
        self.assertIs(envelope["result"]["ok"], True)
        self.assertFalse((self.root / "dist").exists())
        code, envelope = self.call("list", {"dir": str(self.examples)}, roots=[self.examples])
        self.assertEqual(code, 0, envelope)
        ids = [row["id"] for row in envelope["result"]["mods"]]
        self.assertIn("user", ids)

    def test_real_scaffold_write_in_temp_root(self) -> None:
        # Real upstream rmod_new.py + real rmod_check on a fresh temp root.
        code, envelope = self.call(
            "new", {"mod_id": "agent-real-demo", "dest": ".", "kind": "lua"}, allow_write=True
        )
        self.assertEqual(code, 0, envelope)
        self.assertIs(envelope["ok"], True)
        self.assertTrue((self.root / "agent-real-demo" / "mod.ini").is_file())
        code, envelope = self.call("check", {"mod": "agent-real-demo"})
        self.assertEqual(code, 0, envelope)
        self.assertIs(envelope["result"]["ok"], True)


if __name__ == "__main__":
    unittest.main()
