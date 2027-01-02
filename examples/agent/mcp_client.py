#!/usr/bin/env python3
"""Minimal stdlib-only MCP client for the ``rmtool mcp`` server.

Demonstrates the complete stdio handshake against ``rmtool`` without any
third-party package: spawn the server, send ``initialize`` /
``notifications/initialized``, call ``ping`` and ``tools/list``, invoke a tool
with ``tools/call`` and shut down cleanly.  Both MCP stdio framings are
supported: newline-delimited JSON (the 2025-06-18 default) and Content-Length
framed JSON (older clients).

Examples (run from the repository root or anywhere; the script adds the repo
root to ``PYTHONPATH`` for the child server)::

    python examples/agent/mcp_client.py                    # handshake + tools/list + presets call
    python examples/agent/mcp_client.py --call explain --args '{"list": true}'
    python examples/agent/mcp_client.py --call doctor --json
    python examples/agent/mcp_client.py --framing content-length --call presets --args '{"id": "workflow-explain"}'
    python examples/agent/mcp_client.py --self-check       # exit 0/1, read-only (never passes --allow-write)
    python examples/agent/mcp_client.py --root /path/to/work --relink /path/to/MHGUXX-Relink --self-check

Exit codes: 0 success (``--call``: ``isError=false`` and envelope ``ok=true``),
1 tool result failure / ``isError=true`` / ``--self-check`` failure,
2 transport or protocol error.
"""

from __future__ import annotations

import argparse
import json
import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CALL = ("presets", {})
READ_TIMEOUT = 60.0


class ClientError(RuntimeError):
    """Transport or protocol failure in the demo client."""


def _server_env() -> dict[str, str]:
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    existing = env.get("PYTHONPATH")
    repo = str(REPO_ROOT)
    env["PYTHONPATH"] = repo + (os.pathsep + existing if existing else "")
    return env


class MCPClient:
    """Spawn ``rmtool mcp`` and talk JSON-RPC 2.0 over stdio."""

    def __init__(
        self,
        *,
        python: str | None = None,
        roots: list[str] | None = None,
        relink: str | None = None,
        ports: str | None = None,
        allow_write: bool = False,
        timeout: float | None = None,
        framing: str = "line",
        cwd: str | None = None,
    ) -> None:
        self.framing = framing
        self.python = python or sys.executable
        self.roots = list(roots or [])
        self.relink = relink
        self.ports = ports
        self.allow_write = allow_write
        self.timeout = timeout
        self.cwd = cwd
        self.proc: subprocess.Popen[bytes] | None = None
        self._messages: "queue.Queue[tuple[str, Any]]" = queue.Queue()
        self._reader: threading.Thread | None = None
        self._next_id = 0
        self.server_info: dict[str, Any] = {}
        self.protocol_version: str = ""

    # ---- process / transport

    def _argv(self) -> list[str]:
        argv = [self.python, "-B", "-m", "rmtool", "mcp"]
        for root in self.roots:
            argv += ["--root", root]
        if self.relink:
            argv += ["--relink", self.relink]
        if self.ports:
            argv += ["--ports", self.ports]
        if self.allow_write:
            argv.append("--allow-write")
        if self.timeout is not None:
            argv += ["--timeout", f"{self.timeout:g}"]
        return argv

    def start(self) -> None:
        self.proc = subprocess.Popen(
            self._argv(),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=self.cwd,
            env=_server_env(),
        )
        self._reader = threading.Thread(target=self._read_loop, name="mcp-reader", daemon=True)
        self._reader.start()

    def _read_loop(self) -> None:
        assert self.proc is not None and self.proc.stdout is not None
        stream = self.proc.stdout
        try:
            while True:
                if self.framing == "content-length":
                    frame = self._read_framed(stream)
                    if frame is None:
                        break
                    self._messages.put(("message", frame.decode("utf-8", errors="replace")))
                else:
                    line = stream.readline()
                    if not line:
                        break
                    if not line.strip():
                        continue
                    if line.lstrip().lower().startswith(b"content-length:"):
                        # Server answered with framing we did not ask for: report it clearly.
                        self._messages.put(("bad-framing", "expected newline-delimited JSON, got Content-Length"))
                        break
                    self._messages.put(("message", line.decode("utf-8", errors="replace")))
        except (OSError, ValueError) as exc:
            self._messages.put(("error", str(exc)))
        finally:
            self._messages.put(("eof", None))

    @staticmethod
    def _read_framed(stream: Any) -> bytes | None:
        """Read one Content-Length framed message body from a binary stream."""
        headers: dict[str, str] = {}
        while True:
            line = stream.readline()
            if not line:
                return None
            if line in (b"\r\n", b"\n"):
                if headers:
                    break
                continue
            text = line.decode("ascii", errors="replace").strip()
            if ":" in text:
                key, value = text.split(":", 1)
                headers[key.strip().lower()] = value.strip()
            if len(headers) > 32:
                raise ClientError("too many headers in framed response")
        raw_length = headers.get("content-length")
        if raw_length is None:
            raise ClientError("framed response is missing Content-Length")
        length = int(raw_length)
        chunks: list[bytes] = []
        remaining = length
        while remaining > 0:
            chunk = stream.read(remaining)
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        body = b"".join(chunks)
        if len(body) != length:
            raise ClientError(f"short framed response: wanted {length} bytes, got {len(body)}")
        return body

    def _send(self, message: dict[str, Any]) -> None:
        if self.proc is None or self.proc.stdin is None:
            raise ClientError("client is not started")
        body = json.dumps(message, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if self.framing == "content-length":
            self.proc.stdin.write(b"Content-Length: " + str(len(body)).encode("ascii") + b"\r\n\r\n" + body)
        else:
            self.proc.stdin.write(body + b"\n")
        self.proc.stdin.flush()

    def send_notification(self, method: str, params: dict[str, Any] | None = None) -> None:
        message: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            message["params"] = params
        self._send(message)

    def send_raw(self, raw: bytes) -> None:
        if self.proc is None or self.proc.stdin is None:
            raise ClientError("client is not started")
        self.proc.stdin.write(raw)
        self.proc.stdin.flush()

    def request(self, method: str, params: dict[str, Any] | None = None, *, timeout: float = READ_TIMEOUT) -> dict[str, Any]:
        """Send one request and wait for its response; returns the full JSON-RPC response."""
        self._next_id += 1
        request_id = self._next_id
        message: dict[str, Any] = {"jsonrpc": "2.0", "id": request_id, "method": method}
        if params is not None:
            message["params"] = params
        self._send(message)
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ClientError(f"timed out waiting for a response to {method!r}")
            try:
                kind, payload = self._messages.get(timeout=remaining)
            except queue.Empty:
                raise ClientError(f"timed out waiting for a response to {method!r}") from None
            if kind == "eof":
                raise ClientError(f"server closed stdout while waiting for {method!r}")
            if kind == "error":
                raise ClientError(f"transport error: {payload}")
            if kind == "bad-framing":
                raise ClientError(str(payload))
            message_in = payload if isinstance(payload, dict) else json.loads(str(payload))
            if not isinstance(message_in, dict):
                raise ClientError(f"server sent a non-object JSON-RPC message: {payload!r}")
            if message_in.get("id") == request_id and ("result" in message_in or "error" in message_in):
                return message_in
            # Ignore notifications / unrelated messages until our response arrives.
            continue

    def call(self, method: str, params: dict[str, Any] | None = None, *, timeout: float = READ_TIMEOUT) -> Any:
        """Send a request and return ``result``; raises :class:`ClientError` on JSON-RPC errors."""
        response = self.request(method, params, timeout=timeout)
        if "error" in response:
            error = response["error"] or {}
            raise ClientError(f"JSON-RPC error {error.get('code')}: {error.get('message')}")
        return response.get("result")

    def close(self) -> int:
        """Close stdin, wait for the server to exit, kill it if it lingers; return the exit code."""
        if self.proc is None:
            return 0
        try:
            if self.proc.stdin is not None and not self.proc.stdin.closed:
                self.proc.stdin.close()
        except OSError:
            pass
        try:
            code = self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            code = self.proc.wait(timeout=10)
        return int(code)

    def stderr_text(self) -> str:
        if self.proc is None or self.proc.stderr is None:
            return ""
        try:
            return self.proc.stderr.read().decode("utf-8", errors="replace")
        except (OSError, ValueError):
            return ""


# --------------------------------------------------------------------------- high-level helpers


def handshake(client: MCPClient) -> dict[str, Any]:
    """Run initialize + notifications/initialized; returns the initialize result."""
    result = client.call(
        "initialize",
        {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "rmtool-example-mcp-client", "version": "1.0.0"},
        },
    )
    if not isinstance(result, dict):
        raise ClientError("initialize returned a non-object result")
    client.protocol_version = str(result.get("protocolVersion", ""))
    client.server_info = result.get("serverInfo") if isinstance(result.get("serverInfo"), dict) else {}
    client.send_notification("notifications/initialized")
    return result


def _tool_rows(client: MCPClient) -> list[dict[str, Any]]:
    result = client.call("tools/list", {})
    if not isinstance(result, dict) or not isinstance(result.get("tools"), list):
        raise ClientError("tools/list returned no tools array")
    return result["tools"]


def _call_envelope(client: MCPClient, tool: str, arguments: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """Call a tool; returns ``(envelope, is_error)``."""
    result = client.call("tools/call", {"name": tool, "arguments": arguments})
    if not isinstance(result, dict):
        raise ClientError("tools/call returned a non-object result")
    envelope = result.get("structuredContent")
    if not isinstance(envelope, dict):
        raise ClientError("tools/call result has no structuredContent envelope")
    is_error = bool(result.get("isError", False))
    return envelope, is_error


def _print_call_result(tool: str, envelope: dict[str, Any], is_error: bool, as_json: bool) -> None:
    if as_json:
        print(json.dumps(envelope, ensure_ascii=False, indent=2))
        return
    status = "error" if is_error else ("ok" if envelope.get("ok") else "findings")
    print(f"call {tool}: {status} (exit {envelope.get('exit_code')}, {envelope.get('duration_ms')} ms)")
    if envelope.get("error"):
        print(f"error: {envelope['error']}", file=sys.stderr)
    result = envelope.get("result")
    if result is not None:
        text = json.dumps(result, ensure_ascii=False, indent=2)
        if len(text) > 12000:
            text = text[:12000] + "\n... [truncated for display; use --json for the full envelope]"
        print(text)
    elif envelope.get("stdout"):
        print(envelope["stdout"])
    for warning in envelope.get("warnings") or []:
        print(f"warning: {warning}", file=sys.stderr)


def _display_options(args: argparse.Namespace) -> dict[str, Any]:
    return {
        "python": args.python,
        "roots": list(args.root or []),
        "relink": args.relink,
        "ports": args.ports,
        "allow_write": bool(args.allow_write),
        "timeout": args.timeout,
        "framing": args.framing,
        "cwd": args.cwd,
    }


# --------------------------------------------------------------------------- self-check


def self_check(args: argparse.Namespace) -> int:
    """Run a read-only end-to-end check against a fresh server (never enables write tools)."""
    checks: list[dict[str, Any]] = []

    def record(name: str, ok: bool, detail: str = "") -> bool:
        checks.append({"name": name, "ok": bool(ok), "detail": detail})
        if not ok:
            print(f"FAIL {name}: {detail}", file=sys.stderr)
        return bool(ok)

    opts = _display_options(args)
    opts["allow_write"] = False  # self-check is strictly read-only
    opts["framing"] = "line"
    client = MCPClient(**opts)
    client.start()
    try:
        init = handshake(client)
        record("initialize.protocol", client.protocol_version == "2025-06-18", f"got {client.protocol_version!r}")
        record("initialize.server", client.server_info.get("name") == "mhgu-rm-tools", repr(client.server_info))
        capabilities = init.get("capabilities")
        record("initialize.capabilities.tools", isinstance(capabilities, dict) and isinstance(capabilities.get("tools"), dict), repr(capabilities))
        record("initialize.instructions", isinstance(init.get("instructions"), str) and len(str(init.get("instructions"))) > 50, "instructions string present")

        pong = client.call("ping", {})
        record("ping", pong == {}, repr(pong))

        tools = _tool_rows(client)
        names = [str(tool.get("name")) for tool in tools]
        expected_ro = {
            "doctor", "info", "catalog", "api", "check", "inspect", "audit", "explain", "deps", "load_plan", "motion_review", "log_review", "compat", "universal",
            "locale_report", "templates", "presets", "release_review", "index_verify", "coexist", "list",
        }
        expected_rw = {"new", "content_new", "content_batch", "release", "index", "ci_init", "pack", "install"}
        record("tools/list.count", len(tools) == 29 and len(names) == len(set(names)), f"{len(tools)} tools")
        record("tools/list.read-only", expected_ro <= set(names), f"missing {sorted(expected_ro - set(names))}")
        record("tools/list.write", expected_rw <= set(names), f"missing {sorted(expected_rw - set(names))}")
        schemas_ok = all(
            isinstance(tool.get("inputSchema"), dict)
            and tool["inputSchema"].get("type") == "object"
            and tool["inputSchema"].get("additionalProperties") is False
            and isinstance(tool.get("annotations"), dict)
            for tool in tools
        )
        record("tools/list.schemas", schemas_ok, "inputSchema object/additionalProperties=false + annotations")
        hints_ok = all(
            tool["annotations"].get("readOnlyHint") is (tool["name"] in expected_ro)
            and "destructiveHint" in tool["annotations"]
            and "idempotentHint" in tool["annotations"]
            and "openWorldHint" in tool["annotations"]
            for tool in tools
        )
        record("tools/list.annotations", hints_ok, "readOnlyHint matches write flag; all hints present")

        envelope, is_error = _call_envelope(client, "explain", {"list": True})
        topics = (envelope.get("result") or {}).get("topics") if isinstance(envelope.get("result"), dict) else None
        record("tools/call.explain", (not is_error) and envelope.get("ok") is True and isinstance(topics, list) and len(topics) > 0, f"ok={envelope.get('ok')} topics={len(topics or [])}")

        envelope, is_error = _call_envelope(client, "presets", {})
        presets = (envelope.get("result") or {}).get("presets") if isinstance(envelope.get("result"), dict) else None
        record("tools/call.presets", (not is_error) and envelope.get("ok") is True and isinstance(presets, list) and len(presets) > 0, f"ok={envelope.get('ok')} presets={len(presets or [])}")

        # Write tools must be denied (isError=true) when the server has no --allow-write.
        envelope, is_error = _call_envelope(client, "new", {"mod_id": "selfcheck-demo", "dest": "."})
        record(
            "tools/call.write-denied",
            is_error is True and envelope.get("ok") is False and envelope.get("exit_code") == 2 and "allow-write" in str(envelope.get("error")),
            f"isError={is_error} error={envelope.get('error')!r}",
        )

        # Unknown tool / invalid arguments are JSON-RPC -32602 errors, not tool results.
        for name, method, params, expected_code in (
            ("unknown-tool", "tools/call", {"name": "no-such-tool", "arguments": {}}, -32602),
            ("invalid-args", "tools/call", {"name": "presets", "arguments": {"bogus": 1}}, -32602),
            ("unknown-method", "no/such/method", None, -32601),
        ):
            response = client.request(method, params)
            error = response.get("error") or {}
            record(name, error.get("code") == expected_code, f"code={error.get('code')} message={error.get('message')!r}")

        # Parse error: raw invalid JSON gets -32700 and the connection stays usable.
        client.send_raw(b"this is not json\n")
        raw_response = _next_message(client)
        record("parse-error", isinstance(raw_response, dict) and (raw_response.get("error") or {}).get("code") == -32700, repr(raw_response))

        # Unknown notifications are ignored (no response, connection stays usable).
        client.send_notification("notifications/unknown-example", {"x": 1})
        pong = client.call("ping", {})
        record("unknown-notification-ignored", pong == {}, repr(pong))
        record("line-framing", True, "newline-delimited requests and responses")
    except Exception as exc:  # noqa: BLE001 - self-check reports any failure
        record("line-session", False, f"{type(exc).__name__}: {exc}")
    finally:
        code = client.close()
    record("clean-shutdown", code == 0, f"exit={code}")
    line_ok = all(check["ok"] for check in checks)

    # Framed session: Content-Length requests must produce Content-Length responses.
    framed_checks: list[dict[str, Any]] = []
    framed = MCPClient(**{**opts, "framing": "content-length"})
    framed.start()
    try:
        init = handshake(framed)
        framed_checks.append({"name": "framed.initialize", "ok": init.get("protocolVersion") == "2025-06-18", "detail": ""})
        tools = _tool_rows(framed)
        framed_checks.append({"name": "framed.tools/list", "ok": len(tools) == 29, "detail": f"{len(tools)} tools"})
        envelope, is_error = _call_envelope(framed, "presets", {"id": "workflow-explain"})
        preset = (envelope.get("result") or {}).get("preset") if isinstance(envelope.get("result"), dict) else None
        framed_checks.append({
            "name": "framed.tools/call",
            "ok": (not is_error) and envelope.get("ok") is True and isinstance(preset, dict) and preset.get("id") == "workflow-explain",
            "detail": f"ok={envelope.get('ok')}",
        })
    except Exception as exc:  # noqa: BLE001
        framed_checks.append({"name": "framed.session", "ok": False, "detail": f"{type(exc).__name__}: {exc}"})
    finally:
        code = framed.close()
    framed_checks.append({"name": "framed.clean-shutdown", "ok": code == 0, "detail": f"exit={code}"})
    checks.extend(framed_checks)
    ok = all(check["ok"] for check in checks)

    if args.json:
        print(json.dumps({"self_check": ok, "checks": checks}, ensure_ascii=False, indent=2))
    else:
        for check in checks:
            mark = "PASS" if check["ok"] else "FAIL"
            suffix = f" ({check['detail']})" if check["detail"] and not check["ok"] else ""
            print(f"{mark} {check['name']}{suffix}")
        passed = sum(1 for check in checks if check["ok"])
        print(f"self-check: {passed}/{len(checks)} checks passed -> {'OK' if ok else 'FAILED'}")
        if not ok:
            detail = client.stderr_text()
            if detail:
                print("server stderr:", file=sys.stderr)
                print(detail, file=sys.stderr)
    return 0 if ok else 1


def _next_message(client: MCPClient, timeout: float = READ_TIMEOUT) -> Any:
    """Read the next message from the reader queue (used for raw parse-error checks)."""
    deadline = time.monotonic() + timeout
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ClientError("timed out waiting for a message")
        try:
            kind, payload = client._messages.get(timeout=remaining)  # type: ignore[attr-defined]
        except queue.Empty:
            raise ClientError("timed out waiting for a message") from None
        if kind == "eof":
            raise ClientError("server closed stdout")
        if kind == "message":
            return payload if isinstance(payload, dict) else json.loads(str(payload))
        if kind == "error":
            raise ClientError(f"transport error: {payload}")
        if kind == "bad-framing":
            raise ClientError(str(payload))


# --------------------------------------------------------------------------- default / --call


def run_default(args: argparse.Namespace) -> int:
    """Handshake, list tools, call one tool (default ``presets``) and shut down."""
    client = MCPClient(**_display_options(args))
    client.start()
    try:
        init = handshake(client)
        tools = _tool_rows(client)
        tool_name = args.call or DEFAULT_CALL[0]
        arguments = json.loads(args.args) if args.args else (DEFAULT_CALL[1] if not args.call else {})
        envelope, is_error = _call_envelope(client, tool_name, arguments)
    except (ClientError, json.JSONDecodeError, OSError) as exc:
        # Close stdin first so the server exits, then collect its stderr (otherwise
        # reading stderr can block while the server is still waiting for input).
        client.close()
        print(f"mcp-client: error: {exc}", file=sys.stderr)
        detail = client.stderr_text()
        if detail:
            print("server stderr:", file=sys.stderr)
            print(detail, file=sys.stderr)
        return 2
    exit_code = client.close()

    if exit_code != 0 and not is_error:
        print(f"mcp-client: warning: server exited with code {exit_code}", file=sys.stderr)

    if args.call:
        _print_call_result(tool_name, envelope, is_error, bool(args.json))
        return 1 if (is_error or envelope.get("ok") is not True) else 0

    if args.json:
        print(
            json.dumps(
                {
                    "server": client.server_info,
                    "protocolVersion": client.protocol_version,
                    "tools": [{"name": tool.get("name"), "title": tool.get("title")} for tool in tools],
                    "call": {"name": tool_name, "arguments": arguments, "isError": is_error, "envelope": envelope},
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print(f"server: {client.server_info.get('name')} {client.server_info.get('version')} (protocol {client.protocol_version})")
        print(f"tools:  {len(tools)} (read-only + write; see --call or `rmtool agent manifest`)")
        print(f"framing: {args.framing}")
        print("")
        _print_call_result(tool_name, envelope, is_error, False)
    return 0 if envelope.get("ok") is True and not is_error else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mcp_client.py",
        description="Minimal stdlib-only MCP client for `rmtool mcp` (handshake, tools/list, tools/call, self-check).",
    )
    parser.add_argument("--root", action="append", default=None, metavar="DIR", help="allowed root passed to the server (repeatable; default: server cwd)")
    parser.add_argument("--relink", metavar="PATH", help="MHGUXX-Relink checkout passed to the server")
    parser.add_argument("--ports", metavar="PATH", help="MHGUXX-Monster-Ports checkout passed to the server")
    parser.add_argument("--allow-write", action="store_true", help="allow write tools in --call/default mode (self-check never enables writes)")
    parser.add_argument("--python", metavar="EXE", default=None, help="Python interpreter used to spawn the server (default: current interpreter)")
    parser.add_argument("--timeout", type=float, default=None, metavar="SECONDS", help="per-tool timeout passed to the server")
    parser.add_argument("--framing", choices=("line", "content-length"), default="line", help="stdio framing to use (default: line)")
    parser.add_argument("--cwd", metavar="DIR", default=None, help="working directory for the server process (default: current directory)")
    parser.add_argument("--call", metavar="TOOL", default=None, help="call TOOL instead of the default demo call")
    parser.add_argument("--args", metavar="JSON", default=None, help="JSON object with arguments for --call (default: {})")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--self-check", action="store_true", help="run the read-only end-to-end protocol self-check and exit 0/1")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.self_check:
        return self_check(args)
    return run_default(args)


if __name__ == "__main__":
    raise SystemExit(main())
