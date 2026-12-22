from __future__ import annotations

"""Holo desk 模式：圓形全息 HUD 工作台（本地實作，體驗概念借鑑）。

- 純介面切換：沿用既有 HUD 技術棧（127.0.0.1 本機 HTTP + canvas），
  模式狀態由本模組持有，HUD 前端輪詢 /api/status 套用 body.holo
  圓形面板樣式；切回常駐 HUD 即移除樣式。不新增任何權限、
  不觸發工具/桌面控制。
- 效能：前端動畫沿用既有 canvas 核心環，holo 模式只改版面與
  圓形面板（CSS transform/border-radius），不加新動畫迴圈；
  筆電等級硬體（i7-11370H/8GB）可負擔，必要時關閉即降級回常駐 HUD。
- 指令解析純邏輯可測：繁中指令詞「啟動/開啟/進入全息桌面」、
  「關閉/退出全息桌面」、「切換全息桌面」，另接受 holo desk 英文。
"""

import threading
from enum import Enum


class HudMode(str, Enum):
    STANDARD = "standard"  # 常駐 HUD
    HOLO = "holo"          # 圓形全息工作台


_ON_WORDS = ("啟動", "開啟", "打開", "進入", "啟用", "開", "open", "start", "enable")
_OFF_WORDS = ("關閉", "退出", "離開", "停用", "關掉", "關", "close", "exit", "disable")
_TARGETS = ("全息桌面", "全息工作台", "全息模式", "holodesk", "holo desk", "holo")


def parse_holo_command(text: str) -> str | None:
    """回傳 'on' / 'off' / 'toggle' / None（非全息桌面指令）。"""
    compact = text.replace(" ", "").lower()
    if not any(t.replace(" ", "") in compact for t in _TARGETS):
        return None
    if "切換" in compact or "toggle" in compact:
        return "toggle"
    # 先判關閉：「關閉全息桌面」同時含「關」與目標詞，避免被「開」誤判
    if any(w in compact for w in _OFF_WORDS):
        return "off"
    if any(w in compact for w in _ON_WORDS):
        return "on"
    return None


class HoloDesk:
    """HUD 模式狀態機（執行緒安全）：standard <-> holo。"""

    def __init__(self, mode: HudMode = HudMode.STANDARD) -> None:
        self._mode = mode
        self._lock = threading.Lock()

    @property
    def mode(self) -> HudMode:
        with self._lock:
            return self._mode

    @property
    def is_holo(self) -> bool:
        return self.mode is HudMode.HOLO

    def set_mode(self, mode: HudMode) -> HudMode:
        with self._lock:
            self._mode = mode
            return self._mode

    def apply(self, action: str) -> HudMode:
        """套用 parse_holo_command 的結果，回傳新模式。"""
        with self._lock:
            if action == "on":
                self._mode = HudMode.HOLO
            elif action == "off":
                self._mode = HudMode.STANDARD
            elif action == "toggle":
                self._mode = (HudMode.STANDARD if self._mode is HudMode.HOLO
                              else HudMode.HOLO)
            return self._mode

    def status(self) -> dict:
        return {"hud_mode": self.mode.value, "holo_desk": self.is_holo}


def holo_reply(mode: HudMode, address: str = "") -> str:
    if mode is HudMode.HOLO:
        return "全息桌面已啟動。說「關閉全息桌面」可切回常駐介面。"
    return "已切回常駐介面。"
