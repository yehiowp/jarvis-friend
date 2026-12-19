from __future__ import annotations

import queue
import tempfile
import wave
from pathlib import Path


class Ears:
    """Microphone -> silence detection -> faster-whisper (local)."""

    def __init__(
        self,
        model: str = "large-v3-turbo",
        device: str = "cuda",
        compute_type: str = "float16",
        language: str = "zh",
        sample_rate: int = 16000,
        engine: str = "sensevoice",
    ) -> None:
        self.engine = engine
        self.model_name = model
        self.device = device
        self.compute_type = compute_type
        self.language = language
        self.sample_rate = sample_rate
        self._model = None

    def _load_model(self):
        if self._model is not None:
            return self._model
        from faster_whisper import WhisperModel

        try:
            self._model = WhisperModel(
                self.model_name, device=self.device, compute_type=self.compute_type
            )
        except Exception:
            # 沒 CUDA / cuDNN 時自動退回 CPU，速度慢但能跑。
            self._model = WhisperModel("small", device="cpu", compute_type="int8")
        return self._model

    def record_until_silence(
        self,
        max_seconds: float = 15.0,
        silence_seconds: float = 1.1,
        wait_for_voice_seconds: float | None = None,
    ) -> Path | None:
        """Record one utterance. Returns None if nobody speaks in time."""
        import numpy as np
        import sounddevice as sd

        block = int(self.sample_rate * 0.1)
        audio_queue: queue.Queue = queue.Queue()

        def callback(indata, frames, time_info, status):  # noqa: ANN001
            audio_queue.put(indata.copy())

        chunks: list = []
        heard_voice = False
        silent_blocks = 0
        max_blocks = int(max_seconds * 10)
        silence_limit = int(silence_seconds * 10)

        print("[聆聽中] 請說話，停頓約 1 秒後自動辨識……")
        with sd.InputStream(
            samplerate=self.sample_rate,
            channels=1,
            dtype="int16",
            blocksize=block,
            callback=callback,
        ):
            wait_blocks = (
                int(wait_for_voice_seconds * 10)
                if wait_for_voice_seconds is not None
                else max_blocks
            )
            for block_index in range(max_blocks):
                chunk = audio_queue.get()
                rms = float(np.sqrt(np.mean(chunk.astype(np.float32) ** 2)))
                if not heard_voice and block_index >= wait_blocks:
                    return None
                chunks.append(chunk)
                if rms > 450:
                    heard_voice = True
                    silent_blocks = 0
                elif heard_voice:
                    silent_blocks += 1
                    if silent_blocks >= silence_limit:
                        break
            if not heard_voice:
                return None

        audio = np.concatenate(chunks, axis=0) if chunks else np.zeros((1, 1), dtype=np.int16)
        tmp = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
        tmp.close()
        with wave.open(tmp.name, "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(self.sample_rate)
            wav.writeframes(audio.tobytes())
        return Path(tmp.name)

    def listen(self, wait_for_voice_seconds: float | None = None) -> str:
        text, path = self.listen_with_audio(wait_for_voice_seconds)
        if path is not None:
            path.unlink(missing_ok=True)
        return text

    def listen_with_audio(self, wait_for_voice_seconds: float | None = None):
        """回傳 (辨識文字, wav 路徑)；呼叫端負責刪除 wav。供聲紋比對。"""
        path = self.record_until_silence(wait_for_voice_seconds=wait_for_voice_seconds)
        if path is None:
            return "", None
        try:
            if self.engine == "sensevoice":
                text = self._sensevoice(path)
                if text:
                    return text, path
            segments, _info = self._load_model().transcribe(
                str(path),
                language=self.language,
                beam_size=5,
                vad_filter=True,
                initial_prompt="賈維斯，繁體中文，電腦控制指令。",
            )
            return "".join(segment.text for segment in segments).strip(), path
        except Exception:
            path.unlink(missing_ok=True)
            raise


    def _sensevoice(self, wav_path) -> str:
        """SenseVoice（sherpa-onnx）中文辨識；模型缺失回傳空字串退回 Whisper。"""
        try:
            import wave as _wave
            from pathlib import Path as _P

            import numpy as np
            import sherpa_onnx

            models = _P(__file__).resolve().parent.parent / "models"
            if not (models / "asr.onnx").is_file():
                return ""
            if getattr(self, "_sv", None) is None:
                self._sv = sherpa_onnx.OfflineRecognizer.from_sense_voice(
                    model=str(models / "asr.onnx"), tokens=str(models / "tokens.txt"),
                    num_threads=2, debug=False, provider="cpu", language="zh", use_itn=True)
            with _wave.open(str(wav_path), "rb") as f:
                pcm = f.readframes(f.getnframes())
            stream = self._sv.create_stream()
            stream.accept_waveform(16000, np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768)
            self._sv.decode_stream(stream)
            return stream.result.text.strip()
        except Exception as exc:
            print(f"[SenseVoice 不可用，退回 Whisper] {exc}")
            return ""
