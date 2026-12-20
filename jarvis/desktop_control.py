from __future__ import annotations

"""Desktop control via local agent-desktop (Vercel Labs, Apache-2.0).

Safety design mirrors bluetooth_remote.py:
- Disabled by default (``desktop_control_enabled: false``); when off this
  module does nothing and Jarvis behaves exactly as before.
- Only calls a local agent-desktop executable (config path, the known
  per-user install location, or PATH). Argument arrays only, never a
  shell, with timeouts on every call.
- App allowlist: snapshot/click/type only work on allowlisted apps
  (default: Notepad / Explorer / Calculator). Anything else is refused.
- Action tiers: snapshot (read) is low risk; click/type are L3 device
  control and require the existing confirmation flow before execution.
  Targets whose names look like delete/send/pay/purchase are never
  auto-executed, even after confirmation of a generic click.
- Every operation is audit-logged (source="desktop"). Snapshot content
  stays on this machine; only element counts/names are spoken back.
- Must run inside the user's desktop session: a Jarvis started over SSH
  or as a service cannot see the desktop (Windows session isolation).
"""

import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from jarvis.permissions import classify as permission_level
from jarvis.permissions import requires_confirmation

DEFAULT_ALLOWLIST = ("Notepad", "Explorer", "Calculator")
# spoken name -> agent-desktop --app value
APP_ALIASES = {
    "記事本": "Notepad",
    "檔案總管": "Explorer",
    "計算機": "Calculator",
    "notepad": "Notepad",
    "explorer": "Explorer",
    "calculator": "Calculator",
}
# Element names matching these are never auto-clicked/typed into.
_DANGEROUS = (
    "刪除", "傳送", "寄出", "付款", "購買", "下單", "轉帳", "提領",
    "delete", "send", "pay", "purchase", "buy", "transfer", "checkout",
)
_REF_RE = re.compile(r"^@[A-Za-z0-9_-]+:e\d+$")


class DesktopControlError(Exception):
    pass


@dataclass
class DesktopResult:
    ok: bool
    reply: str
    requires_confirmation: bool = False
    pending: dict | None = None
    elements: list[dict] = field(default_factory=list)


def _default_exe_candidates() -> list[Path]:
    home = Path.home()
    names = ("agent-desktop-win32-x64.exe", "agent-desktop.exe", "agent-desktop")
    bases = [
        home / "agent-desktop-test" / "node_modules" / "agent-desktop" / "bin",
        home / "agent-desktop-test",
        home / ".agent-desktop" / "bin",
    ]
    return [base / name for base in bases for name in names]


class DesktopControl:
    def __init__(self, config: dict, audit=None, runner=None) -> None:
        self.enabled = bool(config.get("desktop_control_enabled", False))
        self.exe_path = str(config.get("desktop_control_exe", "") or "")
        allow = config.get("desktop_control_allowlist") or DEFAULT_ALLOWLIST
        self.allowlist = tuple(str(a) for a in allow)
        self.timeout = float(config.get("desktop_control_timeout_seconds", 15))
        self.audit = audit
        self._runner = runner or subprocess.run

    # -- plumbing ------------------------------------------------------
    def _log(self, command: str, reply: str, level: int) -> None:
        if self.audit is not None:
            self.audit.log(command, reply, level, source="desktop")

    def find_exe(self) -> str | None:
        if self.exe_path:
            p = Path(os.path.expandvars(self.exe_path)).expanduser()
            return str(p) if p.exists() else None
        for candidate in _default_exe_candidates():
            if candidate.exists():
                return str(candidate)
        return shutil.which("agent-desktop")

    def resolve_app(self, spoken: str) -> str | None:
        name = APP_ALIASES.get(spoken.strip().lower(), spoken.strip())
        for allowed in self.allowlist:
            if allowed.lower() == name.lower():
                return allowed
        return None

    def _run(self, args: list[str]) -> dict:
        exe = self.find_exe()
        if not exe:
            raise DesktopControlError(
                "找不到 agent-desktop 執行檔，請確認已安裝或設定 desktop_control_exe。"
            )
        try:
            proc = self._runner(
                [exe, *args],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=self.timeout,
                shell=False,
            )
        except subprocess.TimeoutExpired:
            raise DesktopControlError("agent-desktop 逾時未回應。") from None
        except OSError as exc:
            raise DesktopControlError(f"無法執行 agent-desktop：{exc}") from None
        out = (proc.stdout or "").strip()
        try:
            data = json.loads(out) if out else {}
        except json.JSONDecodeError:
            data = {}
        if proc.returncode != 0:
            detail = ""
            if isinstance(data, dict):
                detail = str(data.get("error") or data.get("message") or "")
            raise DesktopControlError(
                detail or f"agent-desktop 失敗（exit {proc.returncode}）。"
                "若賈維斯不是從桌面啟動，會看不到桌面畫面。"
            )
        return data if isinstance(data, dict) else {"data": data}

    # -- snapshot parsing ----------------------------------------------
    @staticmethod
    def extract_elements(data: dict) -> list[dict]:
        """Walk the snapshot JSON defensively; collect {ref, name, role}."""
        found: list[dict] = []

        def walk(node) -> None:
            if isinstance(node, dict):
                ref = node.get("ref") or node.get("id")
                name = node.get("name") or node.get("label") or node.get("title")
                if isinstance(ref, str) and _REF_RE.match(ref):
                    found.append(
                        {
                            "ref": ref,
                            "name": str(name or ""),
                            "role": str(node.get("role") or ""),
                        }
                    )
                for value in node.values():
                    walk(value)
            elif isinstance(node, list):
                for item in node:
                    walk(item)

        walk(data)
        return found

    # -- operations ------------------------------------------------------
    def snapshot(self, spoken_app: str) -> DesktopResult:
        if not self.enabled:
            return DesktopResult(False, "桌面控制未啟用。")
        app = self.resolve_app(spoken_app)
        if app is None:
            self._log(f"snapshot {spoken_app}", "不在白名單，拒絕", 3)
            return DesktopResult(
                False,
                f"「{spoken_app}」不在桌面控制白名單（{'、'.join(self.allowlist)}），我不操作。",
            )
        try:
            data = self._run(["snapshot", "--app", app, "-i", "--compact"])
        except DesktopControlError as exc:
            self._log(f"snapshot {app}", str(exc), 1)
            return DesktopResult(False, str(exc))
        elements = self.extract_elements(data)
        named = [e["name"] for e in elements if e["name"]][:12]
        reply = f"{app} 目前有 {len(elements)} 個可操作元素"
        reply += "：" + "、".join(named) if named else "。"
        self._log(f"snapshot {app}", f"{len(elements)} elements", 1)
        return DesktopResult(True, reply, elements=elements)

    def _find_element(self, app: str, target: str) -> dict | None:
        data = self._run(["snapshot", "--app", app, "-i", "--compact"])
        elements = self.extract_elements(data)
        target_l = target.strip().lower()
        for e in elements:
            if e["name"].lower() == target_l:
                return e
        for e in elements:
            if target_l and target_l in e["name"].lower():
                return e
        return None

    @staticmethod
    def _is_dangerous(target: str) -> bool:
        t = target.lower()
        return any(word in t for word in _DANGEROUS) or permission_level(target) >= 4

    def request_action(
        self, action: str, spoken_app: str, target: str, text: str = ""
    ) -> DesktopResult:
        """Validate a click/type; execution waits for user confirmation."""
        if not self.enabled:
            return DesktopResult(False, "桌面控制未啟用。")
        if action not in ("click", "type"):
            return DesktopResult(False, f"不支援的桌面動作：{action}")
        app = self.resolve_app(spoken_app)
        if app is None:
            self._log(f"{action} {spoken_app} {target}", "不在白名單，拒絕", 3)
            return DesktopResult(
                False,
                f"「{spoken_app}」不在桌面控制白名單（{'、'.join(self.allowlist)}），我不操作。",
            )
        if self._is_dangerous(target) or (text and self._is_dangerous(text)):
            self._log(f"{action} {app} {target}", "危險目標，拒絕自動執行", 4)
            return DesktopResult(
                False, "這個目標涉及刪除/傳送/付款類操作，我不自動執行，請你自己操作。"
            )
        # click/type are L3 device control: always confirm first.
        _ = requires_confirmation(max(3, permission_level(f"點擊{target}")))
        verb = f"點擊「{target}」" if action == "click" else f"在「{target}」輸入「{text}」"
        return DesktopResult(
            True,
            f"要在 {app} {verb}嗎？說「確認」執行，「取消」放棄。",
            requires_confirmation=True,
            pending={"action": action, "app": app, "target": target, "text": text},
        )

    def execute_confirmed(self, pending: dict) -> DesktopResult:
        if not self.enabled:
            return DesktopResult(False, "桌面控制未啟用。")
        action = pending.get("action", "")
        app = pending.get("app", "")
        target = pending.get("target", "")
        text = pending.get("text", "")
        # Re-validate at execution time (defense in depth).
        if self.resolve_app(app) is None or self._is_dangerous(target):
            self._log(f"{action} {app} {target}", "執行前複驗拒絕", 4)
            return DesktopResult(False, "執行前複驗未通過，已取消。")
        try:
            element = self._find_element(app, target)
            if element is None:
                self._log(f"{action} {app} {target}", "找不到元素", 3)
                return DesktopResult(False, f"在 {app} 找不到「{target}」，可能畫面已改變。")
            if action == "click":
                self._run(["click", element["ref"]])
                reply = f"已點擊 {app} 的「{element['name'] or target}」。"
            elif action == "type":
                self._run(["type", element["ref"], text])
                reply = f"已在 {app} 的「{element['name'] or target}」輸入文字。"
            else:
                return DesktopResult(False, f"不支援的桌面動作：{action}")
        except DesktopControlError as exc:
            self._log(f"{action} {app} {target}", str(exc), 3)
            return DesktopResult(False, str(exc))
        self._log(f"{action} {app} {target}", reply, 3)
        return DesktopResult(True, reply)


# -- voice/text command parsing -----------------------------------------
_SNAPSHOT_RE = re.compile(r"(?:看|讀|檢查)?桌面(?:上)?(?:的)?(.+?)(?:有什麼|畫面|元素)?$")
_CLICK_RE = re.compile(r"點擊(.+?)的(.+)")
_TYPE_RE = re.compile(r"在(.+?)的(.+?)(?:輸入|打字|寫)(.+)")


def parse_desktop_command(text: str) -> tuple[str, str, str, str] | None:
    """Return (action, app, target, text) or None if not a desktop command."""
    compact = text.strip()
    m = _TYPE_RE.search(compact)
    if m:
        return ("type", m.group(1).strip(), m.group(2).strip(), m.group(3).strip())
    m = _CLICK_RE.search(compact)
    if m:
        return ("click", m.group(1).strip(), m.group(2).strip(), "")
    if "桌面" in compact:
        m = _SNAPSHOT_RE.search(compact)
        app = (m.group(1).strip() if m else "") or "記事本"
        return ("snapshot", app, "", "")
    return None
