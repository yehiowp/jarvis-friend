"""自動迭代引擎：納入新產品、淘汰不好的模組。

原則（依設計規格權限分級）：
- L0/L1 自主：監看上游新版本、依使用數據與錯誤率評分、產生迭代報告。
- L3 需驗證：更新模組前必須通過測試，失敗自動回退，不直接覆蓋可用版本。
- L4 需授權：安裝全新第三方程式碼、付費服務，先報告等你確認，不自動裝。
淘汰規則：連續評分低於門檻的「可選」模組自動停用（核心模組永不自動停用）。
"""
from __future__ import annotations

import json
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REGISTRY = ROOT / "data" / "modules.json"

DEFAULT_MODULES = [
    {"name": "core-brain", "kind": "core", "source": "ollama:qwen3:14b", "repo": "ollama/ollama", "score": 100},
    {"name": "ears-whisper", "kind": "core", "source": "faster-whisper", "repo": "SYSTRAN/faster-whisper", "score": 100},
    {"name": "wake-word", "kind": "core", "source": "openwakeword", "repo": "dscripka/openWakeWord", "score": 100},
    {"name": "voiceprint", "kind": "core", "source": "sherpa-onnx 3D-Speaker", "repo": "k2-fsa/sherpa-onnx", "score": 100},
    {"name": "hands-mediapipe", "kind": "optional", "source": "mediapipe", "repo": "google-ai-edge/mediapipe", "score": 100},
    {"name": "vision-vl", "kind": "optional", "source": "ollama:qwen2.5vl:7b", "repo": "QwenLM/Qwen2.5-VL", "score": 100},
    {"name": "tts-edge", "kind": "optional", "source": "edge-tts", "repo": "rany2/edge-tts", "score": 100},
    {"name": "pro-base", "kind": "optional", "source": "ankitjha67/JARVIS", "repo": "ankitjha67/JARVIS", "score": 100},
    {"name": "atlas-流域", "kind": "optional", "source": "local", "repo": "", "score": 100},
]

ELIMINATE_BELOW = 40
WATCH_CANDIDATES = [
    {"name": "kokoro-tts", "repo": "hexgrad/kokoro", "why": "82M 本地神經語音含中文，取代線上 Edge TTS"},
    {"name": "wakesmith", "repo": "HuskerMinion/wakesmith", "why": "訓練中文喚醒詞「賈維斯」"},
    {"name": "qwen3-asr", "repo": "QwenLM/Qwen3-ASR", "why": "中文辨識最新首選，SenseVoice 之後升級"},
]


def load_registry() -> list[dict]:
    if REGISTRY.is_file():
        return json.loads(REGISTRY.read_text(encoding="utf-8"))
    return [dict(m) for m in DEFAULT_MODULES]


def save_registry(modules: list[dict]) -> None:
    REGISTRY.parent.mkdir(parents=True, exist_ok=True)
    REGISTRY.write_text(json.dumps(modules, ensure_ascii=False, indent=2), encoding="utf-8")


def latest_release(repo: str) -> str | None:
    if not repo:
        return None
    try:
        req = urllib.request.Request(
            f"https://api.github.com/repos/{repo}/releases/latest",
            headers={"Accept": "application/vnd.github+json", "User-Agent": "jarvis-evolve"},
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read()).get("tag_name")
    except Exception:
        return None


def score_modules(modules: list[dict], audit_rows: list[dict]) -> list[dict]:
    """依稽核紀錄調整分數：常用加分、失敗扣分。"""
    usage: dict[str, int] = {}
    for row in audit_rows:
        cmd = str(row.get("command", ""))
        for m in modules:
            if m["name"].split("-")[0] in cmd:
                usage[m["name"]] = usage.get(m["name"], 0) + 1
    for m in modules:
        errors = int(m.get("errors", 0))
        m["score"] = max(0, min(100, 70 + min(30, usage.get(m["name"], 0) * 3) - errors * 15))
    return modules


def evolve(audit_rows: list[dict] | None = None, apply: bool = False) -> str:
    modules = score_modules(load_registry(), audit_rows or [])
    lines = [f"迭代報告 {datetime.now():%Y-%m-%d %H:%M}"]
    eliminated, updates = [], []
    for m in modules:
        latest = latest_release(m.get("repo", ""))
        if latest and latest != m.get("latest_seen"):
            updates.append(f"{m['name']}：上游新版 {latest}（目前 {m.get('latest_seen') or '未記錄'}）")
            m["latest_seen"] = latest
        if m["kind"] == "optional" and m["score"] < ELIMINATE_BELOW:
            eliminated.append(m["name"])
            if apply:
                m["enabled"] = False
        lines.append(f"- {m['name']}（{m['kind']}）分數 {m['score']}，來源 {m['source']}")
    lines.append("上游更新：" + ("；".join(updates) if updates else "無新版"))
    lines.append("淘汰：" + ("、".join(eliminated) + ("（已停用）" if apply else "（待 --evolve-apply 停用）") if eliminated else "無"))
    lines.append("候選新產品（需你確認才安裝，L4）：")
    for c in WATCH_CANDIDATES:
        lines.append(f"- {c['name']}（{c['repo']}）：{c['why']}")
    if apply:
        save_registry(modules)
    return "\n".join(lines)
