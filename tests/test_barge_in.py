import threading
import time
import unittest

from jarvis.barge_in import BargeInMonitor, VadGate
from jarvis.mouth import Mouth


class FakeMouth:
    def __init__(self):
        self.is_speaking = True
        self.interrupted = 0

    def interrupt(self):
        self.interrupted += 1
        self.is_speaking = False


class VadGateTest(unittest.TestCase):
    def test_sustained_voice_triggers_after_min_duration(self):
        gate = VadGate(threshold_rms=900, min_seconds=0.12)
        self.assertFalse(gate.feed(1500, now=0.0))
        self.assertFalse(gate.feed(1500, now=0.06))
        self.assertTrue(gate.feed(1500, now=0.13))

    def test_short_noise_does_not_trigger(self):
        gate = VadGate(threshold_rms=900, min_seconds=0.12)
        self.assertFalse(gate.feed(2000, now=0.0))
        self.assertFalse(gate.feed(100, now=0.05))  # 咳嗽/雜音中斷累積
        self.assertFalse(gate.feed(2000, now=0.06))

    def test_cooldown_blocks_retrigger(self):
        gate = VadGate(threshold_rms=900, min_seconds=0.1, cooldown_seconds=1.5)
        gate.feed(1500, now=0.0)
        self.assertTrue(gate.feed(1500, now=0.11))
        gate.feed(1500, now=0.5)
        self.assertFalse(gate.feed(1500, now=0.7))


class BargeInMonitorTest(unittest.TestCase):
    def test_monitor_interrupts_mouth_on_sustained_voice(self):
        mouth = FakeMouth()
        frames = iter([1500.0] * 50 + [None])

        def source():
            time.sleep(0.02)  # 模擬 30ms 音訊塊的時間推進
            return next(frames)

        monitor = BargeInMonitor(mouth, gate=VadGate(threshold_rms=900, min_seconds=0.05),
                                 frame_source=source)
        self.assertTrue(monitor.start())
        deadline = time.time() + 3
        while mouth.interrupted == 0 and time.time() < deadline:
            time.sleep(0.02)
        monitor.stop()
        self.assertEqual(mouth.interrupted, 1)
        self.assertTrue(monitor.triggered.is_set())

    def test_no_trigger_while_not_speaking(self):
        mouth = FakeMouth()
        mouth.is_speaking = False
        frames = iter([2000.0] * 20 + [None])
        monitor = BargeInMonitor(mouth, gate=VadGate(threshold_rms=900, min_seconds=0.01),
                                 frame_source=lambda: next(frames))
        monitor.start()
        time.sleep(0.3)
        monitor.stop()
        self.assertEqual(mouth.interrupted, 0)

    def test_missing_microphone_degrades(self):
        def no_mic():
            raise OSError("no audio device")
        monitor = BargeInMonitor(FakeMouth(), frame_source=None)
        monitor._default_frame_source = no_mic  # 模擬缺裝置
        self.assertFalse(monitor.start())


class MouthInterruptTest(unittest.TestCase):
    def test_interrupt_clears_queue_and_stops_speaking(self):
        mouth = Mouth(enabled=False)
        mouth._queue.put("第一句。")
        mouth._queue.put("第二句。")
        mouth._speaking.set()
        self.assertTrue(mouth.is_speaking)
        mouth.interrupt()
        self.assertTrue(mouth._queue.empty())
        self.assertFalse(mouth.is_speaking)


if __name__ == "__main__":
    unittest.main()
