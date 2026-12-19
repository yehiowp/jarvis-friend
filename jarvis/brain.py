from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


SYSTEM_PROMPT = """你是 J.A.R.V.I.S.，一位冷靜、精確、帶一點英式幽默的本地 AI 管家。
使用者名字是你。永遠使用繁體中文回答。
回答先給結論，再給必要細節；一般對話控制在 1 到 4 句。
不要假裝能執行未提供的工具，不要捏造電腦狀態或即時資訊。
涉及刪除、付款、傳送訊息、關機等不可逆或對外動作時，必須要求使用者確認。
"""


def load_system_prompt() -> str:
    """Merged core instructions live in system_prompt.md (editable, versioned)."""
    path = ROOT / "system_prompt.md"
    try:
        text = path.read_text(encoding="utf-8").strip()
        if text:
            return text
    except OSError:
        pass
    return SYSTEM_PROMPT


@dataclass
class Brain:
    base_url: str = "http://127.0.0.1:11434"
    model: str = "qwen3:14b"
    history: list[dict[str, str]] = field(default_factory=list)
    max_history: int = 16
    memory_context: str = ""

    def ask(self, text: str) -> str:
        system = load_system_prompt()
        if self.memory_context:
            system = f"{system}\n\n{self.memory_context}"
        messages = [{"role": "system", "content": system}]
        messages.extend(self.history[-self.max_history :])
        messages.append({"role": "user", "content": text})
        payload = json.dumps(
            {
                "model": self.model,
                "messages": messages,
                "stream": False,
                "options": {"temperature": 0.55, "num_ctx": 8192},
            }
        ).encode("utf-8")
        request = urllib.request.Request(
            f"{self.base_url.rstrip('/')}/api/chat",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=180) as response:
                data = json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            return (
                "大腦模組尚未連上 Ollama。請先啟動 Ollama，"
                f"並執行 ollama pull {self.model}。錯誤：{exc}"
            )

        answer = (data.get("message") or {}).get("content", "").strip()
        if not answer:
            return "我收到指令了，但模型沒有產生回覆。請再說一次。"
        self.history.extend(
            [
                {"role": "user", "content": text},
                {"role": "assistant", "content": answer},
            ]
        )
        return answer
