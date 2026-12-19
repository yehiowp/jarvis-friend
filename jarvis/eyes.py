from __future__ import annotations

import base64
import io
import json
import urllib.error
import urllib.request

SCREEN_TRIGGERS = (
    "看螢幕",
    "看一下螢幕",
    "螢幕上有什麼",
    "螢幕上是什麼",
    "讀螢幕",
    "分析畫面",
    "看畫面",
    "畫面上",
    "這是什麼畫面",
    "幫我看這個",
    "看我螢幕",
)


def is_screen_question(text: str) -> bool:
    compact = text.replace(" ", "")
    return any(trigger in compact for trigger in SCREEN_TRIGGERS)


def extract_screen_question(text: str) -> str:
    """Strip the trigger phrase, keep the actual question if any."""
    question = text.strip()
    for trigger in sorted(SCREEN_TRIGGERS, key=len, reverse=True):
        question = question.replace(trigger, "")
    question = question.strip(" ，,：:？?")
    return question or "描述目前螢幕上的內容，指出最重要的資訊與任何錯誤或警告。"


class ScreenEyes:
    """Screenshot -> local vision model (Ollama) -> Traditional Chinese answer.

    The screenshot is captured in memory, sent only to the local Ollama
    server, and never written to disk.
    """

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:11434",
        model: str = "qwen2.5vl:7b",
        max_width: int = 1600,
    ) -> None:
        self.base_url = base_url
        self.model = model
        self.max_width = max_width

    def _capture_jpeg_base64(self) -> str:
        import pyautogui
        from PIL import Image

        image = pyautogui.screenshot()
        if image.width > self.max_width:
            ratio = self.max_width / image.width
            image = image.resize(
                (self.max_width, int(image.height * ratio)), Image.LANCZOS
            )
        buffer = io.BytesIO()
        image.convert("RGB").save(buffer, format="JPEG", quality=82)
        return base64.b64encode(buffer.getvalue()).decode("ascii")

    def ask(self, question: str) -> str:
        try:
            image_b64 = self._capture_jpeg_base64()
        except Exception as exc:
            return f"擷取螢幕失敗：{exc}"

        payload = json.dumps(
            {
                "model": self.model,
                "messages": [
                    {
                        "role": "system",
                        "content": (
                            "你是 J.A.R.V.I.S.。用繁體中文回答，先給結論。"
                            "只描述截圖中真的看得到的內容，看不清就明說，不要捏造。"
                        ),
                    },
                    {"role": "user", "content": question, "images": [image_b64]},
                ],
                "stream": False,
                # 回答完就卸載視覺模型，把 VRAM 還給大腦模型。
                "keep_alive": 0,
                "options": {"temperature": 0.3},
            }
        ).encode("utf-8")
        request = urllib.request.Request(
            f"{self.base_url.rstrip('/')}/api/chat",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=300) as response:
                data = json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            return (
                "視覺模組尚未就緒。請先執行 "
                f"ollama pull {self.model}，並確認 Ollama 正在運行。錯誤：{exc}"
            )
        answer = (data.get("message") or {}).get("content", "").strip()
        return answer or "我看了螢幕，但模型沒有產生回覆。"
