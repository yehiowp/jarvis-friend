from __future__ import annotations

"""拍手喚醒＋迎賓（本地實作，體驗概念借鑑、程式碼原創）。

安全邊界（寫死）：
- 拍手只能喚醒介面＋迎賓語音。偵測器與監聽器不持有聲紋門禁、
  工具路由或桌面控制的任何參照，無法解鎖、無法繞過聲紋、
  無法觸發工具/桌面控制；後續語音指令仍走既有聲紋門禁（若啟用）。
- 純本地：只算音訊幀的瞬態特徵（峰值/RMS/過零率/高頻代理量），
  不錄音、不存檔、不上雲、不新增雲端依賴（麥克風串流沿用既有
  sounddevice，與 barge_in 相同管線）。
- 誤觸防護：須在時間窗內連拍兩下（間隔有上下限）、觸發後冷卻；
  單拍、持續噪音、語音式低頻能量不觸發。
- 預設關閉（config clap_wake_enabled=false），--clap-wake 本次啟用；
  關閉時零行為改變。無麥克風/缺套件時 start() 回傳 False 優雅降級。
- 限制（明說）：與喚醒詞/插話監聽共用麥克風時可能互搶裝置，
  依裝置驅動而定；迎賓 TTS 外放可能被麥克風收回，冷卻期可擋重複觸發。
"""

import math
import threading
import time
from dataclasses import dataclass


@dataclass(frozen=True)
class FrameFeatures:
    peak: float        # 0..1 正規化峰值
    rms: float         # 0..1 正規化 RMS
    crest: float       # peak/rms，瞬態通常偏高
    zero_crossing: float  # 0..1 過零率，寬頻拍手偏高、低頻語音偏低
    hf_ratio: float    # 平均絕對差分 / rms，高頻能量代理量


def frame_features(samples) -> FrameFeatures:
    """由一幀 PCM（int16 尺度或 -1..1 float）算瞬態特徵。純邏輯可測。"""
    vals = [float(s) for s in samples]
    if not vals:
        return FrameFeatures(0.0, 0.0, 0.0, 0.0, 0.0)
    if max(abs(v) for v in vals) > 1.5:  # int16 尺度 -> 正規化
        vals = [v / 32768.0 for v in vals]
    peak = max(abs(v) for v in vals)
    rms = math.sqrt(sum(v * v for v in vals) / len(vals))
    crest = peak / rms if rms > 1e-9 else 0.0
    crossings = sum(1 for a, b in zip(vals, vals[1:]) if (a < 0) != (b < 0))
    zcr = crossings / max(len(vals) - 1, 1)
    diff = (sum(abs(b - a) for a, b in zip(vals, vals[1:]))
            / max(len(vals) - 1, 1))
    hf = diff / rms if rms > 1e-9 else 0.0
    return FrameFeatures(peak, rms, crest, zcr, hf)


class ClapDetector:
    """連拍兩下偵測：feed_frame(samples, now) -> 是否觸發喚醒。

    單拍判定：峰值夠大、相對背景噪音是瞬態躍升、寬頻特徵
    （過零率與高頻代理量達門檻）。兩拍間隔須在
    [min_gap, window] 內；觸發後 cooldown 內不重複。
    """

    def __init__(
        self,
        enabled: bool = True,
        peak_threshold: float = 0.22,
        onset_ratio: float = 4.0,
        min_zero_crossing: float = 0.08,
        min_hf_ratio: float = 0.55,
        min_gap_seconds: float = 0.14,
        window_seconds: float = 1.1,
        cooldown_seconds: float = 8.0,
    ) -> None:
        self.enabled = enabled
        self.peak_threshold = peak_threshold
        self.onset_ratio = onset_ratio
        self.min_zero_crossing = min_zero_crossing
        self.min_hf_ratio = min_hf_ratio
        self.min_gap_seconds = min_gap_seconds
        self.window_seconds = window_seconds
        self.cooldown_seconds = cooldown_seconds
        self._background_rms = 0.004
        self._first_clap_at: float | None = None
        self._quiet_since_clap = False  # 兩拍之間須有安靜幀（擋持續噪音）
        self._last_clap_at = -1e9
        self._cooldown_until = 0.0

    def _is_clap(self, f: FrameFeatures) -> bool:
        if f.peak < self.peak_threshold:
            return False
        # 瞬態躍升：相對背景噪音 RMS 須明顯跳高（持續噪音/語音不算）
        if f.rms < self._background_rms * self.onset_ratio:
            return False
        # 寬頻特徵：拍手是寬頻爆音；低頻哼聲/語音母音過零率與高頻量偏低
        if f.zero_crossing < self.min_zero_crossing:
            return False
        if f.hf_ratio < self.min_hf_ratio:
            return False
        return True

    def feed_frame(self, samples, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        if not self.enabled:
            return False
        f = frame_features(samples)
        is_clap = self._is_clap(f)
        if not is_clap:
            if f.rms < self.peak_threshold * 0.3:
                self._quiet_since_clap = True
            # 背景噪音 EMA 只在非拍手幀更新，避免拍手本身拉高門檻
            self._background_rms = 0.92 * self._background_rms + 0.08 * f.rms
            if (self._first_clap_at is not None
                    and now - self._first_clap_at > self.window_seconds):
                self._first_clap_at = None  # 時間窗過期，單拍作廢
            return False
        if now < self._cooldown_until:
            return False
        if now - self._last_clap_at < self.min_gap_seconds:
            return False  # 同一下拍手的殘響幀，不算第二拍
        if self._first_clap_at is not None and not self._quiet_since_clap:
            return False  # 持續噪音中間沒有安靜間隔，不算連拍
        self._last_clap_at = now
        self._quiet_since_clap = False
        if self._first_clap_at is None:
            self._first_clap_at = now
            return False
        gap = now - self._first_clap_at
        self._first_clap_at = None
        if self.min_gap_seconds <= gap <= self.window_seconds:
            self._cooldown_until = now + self.cooldown_seconds
            return True
        # 間隔太久：這一下改當新的第一拍
        self._first_clap_at = now
        return False

    def reset(self) -> None:
        self._first_clap_at = None
        self._quiet_since_clap = False


def greeting(address: str, hour: int | None = None) -> str:
    """迎賓語。稱呼走 config user_name；通用「你」時不硬套稱呼。"""
    if hour is None:
        from datetime import datetime

        hour = datetime.now().hour
    salutation = "早安" if hour < 12 else "午安" if hour < 18 else "晚安"
    if address and address != "你":
        return f"{salutation}，{address}。歡迎回來，系統上線，請下指令。"
    return f"{salutation}，歡迎回來。系統上線，請下指令。"


def handle_clap_wake(address: str, say, audit=None) -> str:
    """拍手觸發後唯一做的事：迎賓語音＋稽核。

    刻意不接收門禁/工具/桌面控制參照——拍手不解鎖、不執行任何指令。
    """
    text = greeting(address)
    say(text)
    if audit is not None:
        audit.log("（拍手喚醒）", text, 0, source="clap-wake")
    return text


class ClapWakeMonitor:
    """背景監聽麥克風幀；連拍兩下呼叫 on_wake()（僅迎賓）。

    frame_source 可注入供測試：callable() -> samples 或 None（結束）。
    """

    def __init__(self, on_wake, detector: ClapDetector | None = None,
                 frame_source=None, sample_rate: int = 16000) -> None:
        self.on_wake = on_wake
        self.detector = detector or ClapDetector()
        self.frame_source = frame_source
        self.sample_rate = sample_rate
        self.triggered = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.available = False

    def _default_frame_source(self):
        """sounddevice 串流逐塊回傳 int16 樣本；缺裝置/套件拋給 start 降級。"""
        import sounddevice as sd

        block = int(self.sample_rate * 0.03)  # 30ms 一塊
        stream = sd.InputStream(samplerate=self.sample_rate, channels=1,
                                dtype="int16", blocksize=block)
        stream.start()

        def read_frame():
            if self._stop.is_set():
                stream.stop(); stream.close()
                return None
            data, _overflow = stream.read(block)
            return data[:, 0].tolist()

        return read_frame

    def start(self) -> bool:
        """啟動監聽；停用或無麥克風/缺套件回傳 False（降級，不崩潰）。"""
        if not self.detector.enabled:
            return False
        try:
            source = self.frame_source or self._default_frame_source()
        except Exception as exc:
            print(f"[拍手喚醒不可用，維持一般模式] {exc}")
            return False
        self.available = True
        self._thread = threading.Thread(target=self._loop, args=(source,),
                                        daemon=True, name="jarvis-clap-wake")
        self._thread.start()
        return True

    def _loop(self, source) -> None:
        while not self._stop.is_set():
            try:
                frame = source()
            except Exception:
                break  # 裝置被拔/串流錯誤：安靜結束，不影響主程式
            if frame is None:
                break
            if self.detector.feed_frame(frame):
                self.triggered.set()
                try:
                    self.on_wake()
                except Exception:
                    pass  # 迎賓失敗不拖垮監聽

    def stop(self) -> None:
        self._stop.set()
