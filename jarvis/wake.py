from __future__ import annotations

import time


class WakeGate:
    """Pure threshold/cooldown logic for wake-word scores (unit-testable)."""

    def __init__(self, threshold: float = 0.55, cooldown_seconds: float = 2.0) -> None:
        self.threshold = threshold
        self.cooldown_seconds = cooldown_seconds
        self._last_trigger = 0.0

    def feed(self, score: float, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        if score >= self.threshold and now - self._last_trigger >= self.cooldown_seconds:
            self._last_trigger = now
            return True
        return False


class WakeWordListener:
    """Always-on, low-power wake word via openWakeWord.

    Built-in model is English "Hey Jarvis" — there is no pretrained
    Traditional-Chinese 「賈維斯」 model. Point `model_path` at a custom
    openWakeWord .onnx model later to wake with Chinese instead.
    Runs on CPU; does not occupy VRAM.
    """

    def __init__(
        self,
        model_name: str = "hey_jarvis",
        model_path: str = "",
        threshold: float = 0.55,
        sample_rate: int = 16000,
    ) -> None:
        self.model_name = model_name
        self.model_path = model_path
        self.gate = WakeGate(threshold=threshold)
        self.sample_rate = sample_rate
        self._model = None

    def _load(self):
        if self._model is not None:
            return self._model
        from openwakeword.model import Model

        if self.model_path:
            self._model = Model(wakeword_models=[self.model_path], inference_framework="onnx")
        else:
            try:
                from openwakeword.utils import download_models

                download_models([self.model_name])
            except Exception:
                pass  # 已下載或離線時直接嘗試載入
            self._model = Model(wakeword_models=[self.model_name], inference_framework="onnx")
        return self._model

    def wait_for_wake(self) -> None:
        """Block until the wake word is heard."""
        import numpy as np
        import sounddevice as sd

        model = self._load()
        chunk = 1280  # 80ms @ 16kHz, openWakeWord 的標準幀長
        print('[待命] 說 "Hey Jarvis" 喚醒我。')
        with sd.InputStream(
            samplerate=self.sample_rate, channels=1, dtype="int16", blocksize=chunk
        ) as stream:
            while True:
                data, _overflow = stream.read(chunk)
                scores = model.predict(np.asarray(data).flatten())
                best = max(scores.values(), default=0.0)
                if self.gate.feed(float(best)):
                    model.reset()
                    return
