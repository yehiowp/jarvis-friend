"""MCP 客戶端：連接外部工具伺服器（stdio JSON-RPC）。

config.json 的 mcp_servers: {"名稱": {"command": "...", "args": [...]}}
只在你明確設定時啟用；工具呼叫仍走權限分級與稽核。
"""
from __future__ import annotations

import json
import subprocess


class MCPServer:
    def __init__(self, name: str, command: str, args: list[str] | None = None) -> None:
        self.name = name
        self.proc = subprocess.Popen(
            [command, *(args or [])], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            text=True, encoding="utf-8")
        self._id = 0
        self._rpc("initialize", {"protocolVersion": "2024-11-05", "capabilities": {},
                                 "clientInfo": {"name": "jarvis-lin", "version": "1.1"}})

    def _rpc(self, method: str, params: dict) -> dict:
        self._id += 1
        assert self.proc.stdin and self.proc.stdout
        self.proc.stdin.write(json.dumps(
            {"jsonrpc": "2.0", "id": self._id, "method": method, "params": params}) + "\n")
        self.proc.stdin.flush()
        line = self.proc.stdout.readline()
        return json.loads(line).get("result", {}) if line else {}

    def list_tools(self) -> list[dict]:
        return self._rpc("tools/list", {}).get("tools", [])

    def call_tool(self, tool: str, arguments: dict) -> dict:
        return self._rpc("tools/call", {"name": tool, "arguments": arguments})

    def close(self) -> None:
        self.proc.terminate()
