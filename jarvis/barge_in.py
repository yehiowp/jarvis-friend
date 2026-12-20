from __future__ import annotations

"""插話串流（barge-in）v2 第一期：TTS 播放中偵測到使用者持續說話即打斷。

設計（最小侵入、半雙工）：
- VadGate 是純邏輯：RMS 能量持續超過門檻達 min_seconds（預設 0.12 秒，
  對齊規格約 120ms）才觸發，避免咳嗽/雜音誤打斷；觸發後冷卻期內不重複。
- BargeInMonitor 在背景執行緒讀麥克風（sounddevice），只在 Mouth 播放中
  才判定；觸發時呼叫 mouth.interrupt() 清佇列並停播放，語音迴圈隨即
  進入聆聽接續對話。停止說話≠取消已執行任務（只停 TTS）。
- 無麥克風/缺套件時 start() 回傳 False 優雅降級，絕不崩潰主程式。
- 限制（明說）：尚無 AEC 回音消除，喇叭外放時 TTS 可能被自己觸發；
  因此預設關閉（config barge_in_enabled=false），--barge-in 啟用，
  建議戴耳機使用。插話後仍走既有聲紋門禁（若啟用）才執行指令。
"""

import threading
import time


class VadGate:
    """持續語音能量判定：feed(rms, now) -> 是否觸發插話。"""

    def __init__(
        self,
        threshold_rms: float = 900.0,
        min_seconds: float = 0.12,
        cooldown_seconds: float = 1.5,
    ) -> None:
        self.threshold_rms = threshold_rms
        self.min_seconds = min_seconds
        self.cooldown_seconds = cooldown_seconds
        self._since: float | None = None
        self._cooldown_until = 0.0

    def feed(self, rms: float, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        if now < self._cooldown_until:
            self._since = None
            return False
        if rms < self.threshold_rms:
            self._since = None
            return False
        if self._since is None:
            self._since = now
            return False
        if now - self._since >= self.min_seconds:
            self._since = None
            self._cooldown_until = now + self.cooldown_seconds
            return True
        return False

    def reset(self) -> None:
        self._since = None


class BargeInMonitor:
    """背景監聽麥克風能量；mouth 播放中偵測到插話就打斷。

    frame_source 可注入供測試：callable() -> rms(float)，回傳 None 表示結束。
    """

    def __init__(self, mouth, gate: VadGate | None = None, frame_source=None,
                 sample_rate: int = 16000) -> None:
        self.mouth = mouth
        self.gate = gate or VadGate()
        self.frame_source = frame_source
        self.sample_rate = sample_rate
        self.triggered = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.available = False

    def _default_frame_source(self):
        """sounddevice 串流逐塊回傳 RMS；缺裝置/套件直接拋給 start 降級。"""
        import numpy as np
        import sounddevice as sd

        block = int(self.sample_rate * 0.03)  # 30ms 一塊
        stream = sd.InputStream(samplerate=self.sample_rate, channels=1,
                                dtype="int16", blocksize=block)
        stream.start()

        def read_rms():
            if self._stop.is_set():
                stream.stop(); stream.close()
                return None
            data, _overflow = stream.read(block)
            return float(np.sqrt(np.mean(data.astype(np.float32) ** 2)))

        return read_rms

    def start(self) -> bool:
        """啟動監聽；無麥克風/缺套件回傳 False（降級，不崩潰）。"""
        try:
            source = self.frame_source or self._default_frame_source()
        except Exception as exc:
            print(f"[插話串流不可用，維持一般模式] {exc}")
            return False
        self.available = True
        self._thread = threading.Thread(target=self._loop, args=(source,),
                                        daemon=True, name="jarvis-barge-in")
        self._thread.start()
        return True

    def _loop(self, source) -> None:
        while not self._stop.is_set():
            try:
                rms = source()
            except Exception:
                break  # 裝置被拔/串流錯誤：安靜結束，不影響主程式
            if rms is None:
                break
            if not getattr(self.mouth, "is_speaking", False):
                self.gate.reset()
                continue
            if self.gate.feed(rms):
                self.triggered.set()
                self.mouth.interrupt()

    def wait_while_speaking(self, timeout: float = 60.0) -> bool:
        """等 TTS 播完或被插話打斷；回傳 True 表示發生插話。"""
        deadline = time.monotonic() + timeout
        while getattr(self.mouth, "is_speaking", False) and time.monotonic() < deadline:
            if self.triggered.wait(0.05):
                return True
        return self.triggered.is_set()

    def clear_trigger(self) -> None:
        self.triggered.clear()

    def stop(self) -> None:
        self._stop.set()
