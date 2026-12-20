from __future__ import annotations

import asyncio
import queue
import re
import tempfile
import threading
from pathlib import Path


def join_audio_chunks(chunks):
    """Join every Kokoro output chunk; taking only the first truncates speech."""
    chunks = list(chunks)
    if not chunks:
        raise ValueError("Kokoro returned no audio")
    try:
        import numpy as np

        return np.concatenate([np.asarray(chunk).reshape(-1) for chunk in chunks])
    except Exception:
        joined = []
        for chunk in chunks:
            joined.extend(list(chunk))
        return joined


def split_sentences(text: str) -> list[str]:
    """Split into speakable chunks so TTS starts before the whole reply renders."""
    parts = re.split(r"(?<=[。！？!?；;])\s*", text.strip())
    return [part.strip() for part in parts if part.strip()]


class Mouth:
    """Natural voice first, offline voice as fallback.

    engine="auto": Microsoft Edge neural TTS (zh-TW male voice, needs
    internet; the reply text is sent to Microsoft) and falls back to
    Windows SAPI offline when unavailable.
    engine="sapi": fully offline, robotic but private.
    """

    def __init__(
        self,
        rate: int = 185,
        volume: float = 1.0,
        enabled: bool = True,
        engine: str = "auto",
        edge_voice: str = "zh-TW-YunJheNeural",
        edge_rate: str = "-5%",
        edge_pitch: str = "-8Hz",
        kokoro_voice: str = "zm_012",
        kokoro_repo: str = "hexgrad/Kokoro-82M-v1.1-zh",
    ) -> None:
        self.rate = rate
        self.volume = volume
        self.enabled = enabled
        self.engine = engine
        self.edge_voice = edge_voice
        self.edge_rate = edge_rate
        self.edge_pitch = edge_pitch
        self.kokoro_voice = kokoro_voice
        self.kokoro_repo = kokoro_repo
        self.last_text = ""
        self.history: list[str] = []
        self._queue: queue.Queue[str | None] = queue.Queue()
        self._speaking = threading.Event()
        self._generation = 0  # interrupt() 遞增，舊句段自動失效
        if enabled:
            threading.Thread(target=self._run, daemon=True).start()

    # -- Edge neural TTS -------------------------------------------------
    async def _edge_synthesize(self, text: str, path: Path) -> None:
        import edge_tts

        communicate = edge_tts.Communicate(
            text, self.edge_voice, rate=self.edge_rate, pitch=self.edge_pitch
        )
        await communicate.save(str(path))

    def _speak_edge(self, text: str) -> bool:
        tmp = Path(tempfile.mkstemp(suffix=".mp3")[1])
        try:
            asyncio.run(asyncio.wait_for(self._edge_synthesize(text, tmp), timeout=20))
            import pygame

            if not pygame.mixer.get_init():
                pygame.mixer.init()
            pygame.mixer.music.load(str(tmp))
            pygame.mixer.music.set_volume(self.volume)
            pygame.mixer.music.play()
            gen = self._generation
            while pygame.mixer.music.get_busy():
                if gen != self._generation:
                    pygame.mixer.music.stop()
                    break
                pygame.time.wait(60)
            pygame.mixer.music.unload()
            return True
        except Exception as exc:
            print(f"[自然語音不可用，改用離線語音] {exc}")
            return False
        finally:
            tmp.unlink(missing_ok=True)

    # -- Kokoro local TTS -------------------------------------------------
    def _speak_kokoro(self, text: str) -> bool:
        """Kokoro-82M 本地中文語音；缺套件/模型回傳 False 退回 Edge。"""
        try:
            import soundfile as sf
            from kokoro import KPipeline

            if getattr(self, "_kokoro", None) is None:
                self._kokoro = KPipeline(lang_code="z", repo_id=self.kokoro_repo)
            tmp = Path(tempfile.mkstemp(suffix=".wav")[1])
            try:
                chunks = [
                    audio
                    for _gs, _ps, audio in self._kokoro(text, voice=self.kokoro_voice)
                ]
                sf.write(str(tmp), join_audio_chunks(chunks), 24000)
                import pygame

                if not pygame.mixer.get_init():
                    pygame.mixer.init()
                pygame.mixer.music.load(str(tmp))
                pygame.mixer.music.play()
                gen = self._generation
                while pygame.mixer.music.get_busy():
                    if gen != self._generation:
                        pygame.mixer.music.stop()
                        break
                    pygame.time.wait(60)
                pygame.mixer.music.unload()
                return True
            finally:
                tmp.unlink(missing_ok=True)
        except Exception as exc:
            print(f"[Kokoro 不可用，改用 Edge] {exc}")
            return False

    # -- Windows SAPI fallback -------------------------------------------
    def _make_sapi(self):
        import pyttsx3

        engine = pyttsx3.init()
        engine.setProperty("rate", self.rate)
        engine.setProperty("volume", self.volume)
        for voice in engine.getProperty("voices"):
            label = f"{voice.id} {voice.name}".lower()
            if any(key in label for key in ("zh", "chinese", "taiwan", "hanhan", "yating")):
                engine.setProperty("voice", voice.id)
                break
        return engine

    def _run(self) -> None:
        sapi = None
        while True:
            text = self._queue.get()
            if text is None:
                break
            gen = self._generation
            self._speaking.set()
            for sentence in split_sentences(text):
                if gen != self._generation:
                    break  # 已被插話打斷，剩餘句段不播
                if self.engine == "kokoro" and self._speak_kokoro(sentence):
                    continue
                if self.engine in ("auto", "edge", "kokoro") and self._speak_edge(sentence):
                    continue
                try:
                    if sapi is None:
                        sapi = self._make_sapi()
                    sapi.say(sentence)
                    sapi.runAndWait()
                except Exception as exc:
                    print(f"[TTS 錯誤] {exc}")
                    break
            if self._queue.empty():
                self._speaking.clear()

    def say(self, text: str) -> None:
        print(f"J.A.R.V.I.S.：{text}")
        self.last_text = text
        self.history.append(text)
        if self.enabled:
            self._queue.put(text)

    @property
    def is_speaking(self) -> bool:
        return self._speaking.is_set() or not self._queue.empty()

    def interrupt(self) -> None:
        """插話打斷：清播放佇列並停目前播放；不取消已執行任務。"""
        self._generation += 1
        while True:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break
        self._speaking.clear()
        try:
            import pygame

            if pygame.mixer.get_init():
                pygame.mixer.music.stop()
        except Exception:
            pass  # 無音訊裝置/未初始化時安靜降級

    def close(self) -> None:
        if self.enabled:
            self._queue.put(None)
