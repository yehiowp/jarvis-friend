"""聲紋門禁：只有你的聲音能下指令。

技術：sherpa-onnx 中文 3D-Speaker 聲紋向量 + 餘弦相似度（來自 Voice Lab）。
模板以密碼加密保存（AES-GCM + scrypt），原始錄音不保存。
邊界：聲紋是辨識不是密碼，防不了高品質重播/合成音；
付款、正式交易等高風險操作仍須你本人明確確認，不以聲紋放行。
"""
from __future__ import annotations

import getpass
import os
from pathlib import Path

from . import voiceprint_lab as lab

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = ROOT / ".owner.voice"
MODELS = ROOT / "models"


class VoiceprintGate:
    def __init__(self, threshold: float = 0.70) -> None:
        self.threshold = threshold
        self._engine = None
        self._template = None

    @property
    def enrolled(self) -> bool:
        return TEMPLATE.is_file()

    def _load(self, password: str) -> None:
        if self._engine is None:
            self._engine = lab.RealEngine(MODELS)
        if self._template is None:
            self._template = lab.unseal(TEMPLATE, password)

    def unlock(self) -> bool:
        """啟動時輸入密碼解密模板。密碼可由環境變數 JARVIS_VOICE_PASSWORD 提供。"""
        if not self.enrolled:
            return False
        password = os.environ.get("JARVIS_VOICE_PASSWORD") or getpass.getpass(
            "聲紋檔密碼（輸入不顯示）："
        )
        try:
            self._load(password)
            return True
        except Exception as exc:
            print(f"[聲紋] 解鎖失敗：{exc}")
            return False

    def verify_wav(self, wav_path: Path) -> tuple[bool, float]:
        """比對一句話的錄音。回傳 (是否為你, 相似度)。"""
        if self._template is None or self._engine is None:
            return False, 0.0
        pcm = lab.read_wav(wav_path)
        score = lab.cosine(self._template["vector"], self._engine.embedding(pcm))
        return score >= self.threshold, score


def allows(gate, text: str, wav_path) -> tuple[bool, float | None]:
    """門禁判定（fail-closed）：啟用門禁時，沒錄音、比對出錯或不符一律不放行。

    回傳 (是否放行, 相似度)；未啟用門禁或沒有辨識文字時相似度為 None。
    """
    if gate is None or not text:
        return True, None
    if wav_path is None:
        return False, None
    try:
        ok, score = gate.verify_wav(wav_path)
    except Exception:
        return False, None
    return bool(ok), score


def enroll() -> int:
    """錄 3 句建立聲紋模板（互動式，在 Windows 本機執行）。"""
    print("聲紋錄入：請在安靜環境，依提示念三句話。")
    engine = lab.RealEngine(MODELS)
    phrases = [
        "賈維斯，系統上線，開始今天的工作。",
        "幫我看一下電腦狀態和待辦清單。",
        "晚安，你。所有系統待命。",
    ]
    recordings = []
    for i, phrase in enumerate(phrases, 1):
        input(f"第 {i} 句「{phrase}」準備好按 Enter，念完自動停止（錄 5 秒）…")
        recordings.append(lab.microphone_pcm(5))
    template = lab.new_template(engine, recordings)
    password = getpass.getpass("設定聲紋檔密碼（至少 12 字，輸入不顯示）：")
    confirm = getpass.getpass("再輸入一次確認：")
    if password != confirm:
        print("兩次密碼不一致，已取消。")
        return 1
    lab.seal(TEMPLATE, template, password)
    print(f"聲紋已建立：{TEMPLATE}（加密保存，原始錄音未保存）")
    print("在 config.json 把 voiceprint_enabled 設為 true 即啟用門禁。")
    return 0


def reseal() -> int:
    """更換聲紋檔密碼（在自己的電腦上執行）。"""
    old = getpass.getpass("目前聲紋檔密碼：")
    template = lab.unseal(TEMPLATE, old)
    new = getpass.getpass("新密碼（至少 12 字）：")
    if new != getpass.getpass("再輸入一次確認："):
        print("兩次不一致，已取消。")
        return 1
    lab.seal(TEMPLATE, template, new)
    print("密碼已更換。")
    return 0
