from __future__ import annotations

import os
import platform
import shutil
import subprocess
import webbrowser
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import quote_plus


@dataclass(frozen=True)
class ActionResult:
    handled: bool
    reply: str = ""
    requires_confirmation: bool = False
    pending: str = ""


APPS = {
    "記事本": "notepad.exe",
    "計算機": "calc.exe",
    "檔案總管": "explorer.exe",
    "小畫家": "mspaint.exe",
    "工作管理員": "taskmgr.exe",
}

SITES = {
    "youtube": "https://www.youtube.com",
    "google": "https://www.google.com",
    "github": "https://github.com",
    "chatgpt": "https://chatgpt.com",
}

# 流域產業鏈情報地圖（離線單檔，隨包附在專案根目錄 atlas.html）
ATLAS_COMPANIES = {
    "力成": "6239",
    "中美晶": "5483",
    "惠特": "6706",
    "新盛力": "4931",
    "世芯": "3661",
    "台化": "1326",
    "台積電": "2330",
    "nokia": "NOK",
    "諾基亞": "NOK",
}


def _atlas_path() -> Path | None:
    root = Path(__file__).resolve().parent.parent
    candidates = [
        root / "atlas.html",
        root.parent / "jarvis-pro" / "extras" / "legacy" / "windows-hud" / "modules" / "atlas.html",
    ]
    return next((p for p in candidates if p.exists()), None)


_ATLAS_SERVER = None


def _atlas_url(path: Path) -> str:
    """流域切成 atlas/part*.txt 時，file:// 會被瀏覽器擋 fetch，
    改用只綁 127.0.0.1、只供應 atlas.html 與 atlas/part*.txt 的本機伺服器。"""
    global _ATLAS_SERVER
    if not (path.parent / "atlas").is_dir():
        return path.as_uri()
    if _ATLAS_SERVER is None or _ATLAS_SERVER[0] != path.parent:
        import re as _re
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        root = path.parent

        class _AtlasHandler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                rel = self.path.split("?", 1)[0].lstrip("/")
                if rel != "atlas.html" and not _re.fullmatch(r"atlas/part\d+\.txt", rel):
                    self.send_error(404)
                    return
                target = root / rel
                if not target.is_file():
                    self.send_error(404)
                    return
                body = target.read_bytes()
                self.send_response(200)
                self.send_header(
                    "Content-Type",
                    "text/html; charset=utf-8" if rel.endswith(".html") else "text/plain; charset=utf-8",
                )
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), _AtlasHandler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        _ATLAS_SERVER = (path.parent, server)
    port = _ATLAS_SERVER[1].server_address[1]
    return f"http://127.0.0.1:{port}/atlas.html"


def open_atlas(compact: str) -> ActionResult:
    path = _atlas_path()
    if path is None:
        return ActionResult(True, "找不到流域地圖檔案 atlas.html，請確認它和賈維斯放在一起。")
    import re
    from urllib.parse import quote

    company = next((code for name, code in ATLAS_COMPANIES.items() if name in compact), None)
    if company is None:
        m = re.search(r"\b(\d{4})\b", compact)
        company = m.group(1) if m else None
    fragment = f"#產業地圖/{company}" if company else "#情報總覽"
    webbrowser.open(_atlas_url(path) + quote(fragment, safe="#/"))
    if company:
        return ActionResult(True, f"正在打開流域，定位到 {company} 的產業鏈。")
    return ActionResult(True, "正在打開流域情報總覽。")


def _hotkey(*keys: str) -> bool:
    try:
        import pyautogui

        pyautogui.hotkey(*keys)
        return True
    except Exception:
        return False


def _press(key: str) -> bool:
    try:
        import pyautogui

        pyautogui.press(key)
        return True
    except Exception:
        return False


def system_status() -> str:
    total, used, free = shutil.disk_usage(Path.home().anchor or "/")
    parts = [
        f"系統 {platform.system()} {platform.release()}",
        f"系統碟剩餘 {free / 1024**3:.1f} GB / {total / 1024**3:.1f} GB",
    ]
    try:
        import psutil

        parts.insert(0, f"CPU 使用率 {psutil.cpu_percent(interval=0.2):.0f}%")
        parts.insert(1, f"記憶體使用率 {psutil.virtual_memory().percent:.0f}%")
        battery = psutil.sensors_battery()
        if battery:
            parts.append(f"電池 {battery.percent:.0f}%")
    except Exception:
        pass
    return "，".join(parts) + "。"


def screenshot() -> str:
    folder = Path.home() / "Pictures" / "Jarvis"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"jarvis-{datetime.now():%Y%m%d-%H%M%S}.png"
    try:
        import pyautogui

        pyautogui.screenshot(str(path))
        return f"截圖完成，存在 {path}。"
    except Exception as exc:
        return f"截圖失敗：{exc}"


def execute_confirmed(pending: str) -> ActionResult:
    if pending == "close_window":
        ok = _hotkey("alt", "f4")
        return ActionResult(True, "已關閉目前視窗。" if ok else "關閉視窗失敗。")
    if pending == "lock_pc":
        if os.name == "nt":
            subprocess.Popen(["rundll32.exe", "user32.dll,LockWorkStation"])
            return ActionResult(True, "正在鎖定電腦。")
        return ActionResult(True, "鎖定電腦目前只支援 Windows。")
    return ActionResult(True, "這個待確認動作不存在。")


def route_command(raw_text: str) -> ActionResult:
    """Deterministic, whitelist-only commands. Never executes arbitrary shell text."""
    text = raw_text.strip().lower().replace("，", "").replace("。", "")
    compact = text.replace(" ", "")

    if any(word in compact for word in ("幾點", "現在時間")):
        return ActionResult(True, f"現在是 {datetime.now():%H:%M}。")
    if any(word in compact for word in ("今天幾號", "今天日期", "星期幾")):
        weekdays = "一二三四五六日"
        now = datetime.now()
        return ActionResult(True, f"今天是 {now:%Y 年 %m 月 %d 日}，星期{weekdays[now.weekday()]}。")
    if any(word in compact for word in ("電腦狀態", "系統狀態", "效能如何")):
        return ActionResult(True, system_status())
    if "截圖" in compact:
        return ActionResult(True, screenshot())
    if any(word in compact for word in ("音量大", "大聲一點", "提高音量")):
        return ActionResult(True, "音量已提高。" if _press("volumeup") else "音量控制失敗。")
    if any(word in compact for word in ("音量小", "小聲一點", "降低音量")):
        return ActionResult(True, "音量已降低。" if _press("volumedown") else "音量控制失敗。")
    if "靜音" in compact:
        return ActionResult(True, "已切換靜音。" if _press("volumemute") else "靜音控制失敗。")
    if any(word in compact for word in ("播放", "暫停")) and len(compact) <= 8:
        return ActionResult(True, "已切換播放狀態。" if _press("playpause") else "媒體控制失敗。")
    if "下一首" in compact:
        return ActionResult(True, "下一首。" if _press("nexttrack") else "媒體控制失敗。")
    if "上一首" in compact:
        return ActionResult(True, "上一首。" if _press("prevtrack") else "媒體控制失敗。")
    if "關閉視窗" in compact or "關掉視窗" in compact:
        return ActionResult(
            True,
            "要關閉目前視窗嗎？請回答確認或取消。",
            requires_confirmation=True,
            pending="close_window",
        )
    if "鎖定電腦" in compact or "鎖電腦" in compact:
        return ActionResult(
            True,
            "要鎖定電腦嗎？請回答確認或取消。",
            requires_confirmation=True,
            pending="lock_pc",
        )

    if any(word in compact for word in ("流域", "產業鏈地圖", "產業地圖", "情報地圖")):
        return open_atlas(compact)

    if compact.startswith(("搜尋", "查詢", "google")):
        query = raw_text.strip()
        for prefix in ("搜尋", "查詢", "Google", "google"):
            if query.startswith(prefix):
                query = query[len(prefix) :].strip(" ：:")
                break
        if query:
            webbrowser.open(f"https://www.google.com/search?q={quote_plus(query)}")
            return ActionResult(True, f"正在搜尋「{query}」。")

    if "打開" in compact or "開啟" in compact or "開" == compact[:1]:
        for name, executable in APPS.items():
            if name in compact:
                if os.name != "nt":
                    return ActionResult(True, f"{name}啟動目前只支援 Windows。")
                subprocess.Popen([executable])
                return ActionResult(True, f"正在開啟{name}。")
        for name, url in SITES.items():
            if name in compact:
                webbrowser.open(url)
                return ActionResult(True, f"正在開啟 {name.title()}。")

    return ActionResult(False)
