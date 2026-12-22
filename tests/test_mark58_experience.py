import math
import random
import tempfile
import unittest
from pathlib import Path

from jarvis.clap_wake import (ClapDetector, ClapWakeMonitor, frame_features,
                              greeting, handle_clap_wake)
from jarvis.gesture_preview import (GesturePreviewController, PreviewTransform,
                                    load_obj, parse_preview_command,
                                    project_points, sample_geometry)
from jarvis.hands import Gesture
from jarvis.holo_desk import HoloDesk, HudMode, parse_holo_command
from jarvis.voiceprint import allows

SR = 16000
FRAME = int(SR * 0.03)


def clap_frame(seed=1, amplitude=0.85):
    """合成拍手：寬頻爆音指數衰減。"""
    rng = random.Random(seed)
    return [amplitude * math.exp(-i / (FRAME * 0.18)) * rng.uniform(-1, 1)
            for i in range(FRAME)]


def quiet_frame():
    rng = random.Random(7)
    return [rng.uniform(-0.003, 0.003) for _ in range(FRAME)]


def voice_frame(freq=150.0, amplitude=0.5):
    """合成低頻母音式訊號：能量大但過零率/高頻量低。"""
    return [amplitude * math.sin(2 * math.pi * freq * i / SR)
            for i in range(FRAME)]


def feed_double_clap(detector, t0=0.0, gap=0.45):
    assert detector.feed_frame(clap_frame(1), now=t0) is False
    detector.feed_frame(quiet_frame(), now=t0 + 0.1)
    return detector.feed_frame(clap_frame(2), now=t0 + gap)


class ClapDetectorTest(unittest.TestCase):
    def test_clap_features_are_broadband_transient(self):
        f = frame_features(clap_frame())
        self.assertGreater(f.peak, 0.5)
        self.assertGreater(f.zero_crossing, 0.08)
        self.assertGreater(f.hf_ratio, 0.55)
        v = frame_features(voice_frame())
        self.assertLess(v.zero_crossing, 0.08)

    def test_int16_scale_frames_supported(self):
        f = frame_features([int(s * 32767) for s in clap_frame()])
        self.assertGreater(f.peak, 0.5)
        self.assertLessEqual(f.peak, 1.0)

    def test_double_clap_in_window_triggers(self):
        self.assertTrue(feed_double_clap(ClapDetector()))

    def test_single_clap_does_not_trigger(self):
        d = ClapDetector()
        self.assertFalse(d.feed_frame(clap_frame(), now=0.0))
        self.assertFalse(d.feed_frame(quiet_frame(), now=2.0))

    def test_second_clap_outside_window_does_not_trigger(self):
        d = ClapDetector(window_seconds=1.1)
        self.assertFalse(feed_double_clap(d, gap=2.0))

    def test_too_fast_second_clap_is_echo_not_trigger(self):
        d = ClapDetector()
        d.feed_frame(clap_frame(1), now=0.0)
        d.feed_frame(quiet_frame(), now=0.03)
        self.assertFalse(d.feed_frame(clap_frame(2), now=0.06))

    def test_sustained_loud_noise_does_not_trigger(self):
        d = ClapDetector()
        results = [d.feed_frame(clap_frame(i), now=i * 0.03) for i in range(40)]
        self.assertNotIn(True, results)

    def test_voice_like_signal_does_not_trigger(self):
        d = ClapDetector()
        self.assertFalse(d.feed_frame(voice_frame(), now=0.0))
        d.feed_frame(quiet_frame(), now=0.1)
        self.assertFalse(d.feed_frame(voice_frame(), now=0.45))

    def test_cooldown_blocks_retrigger(self):
        d = ClapDetector(cooldown_seconds=8.0)
        self.assertTrue(feed_double_clap(d, t0=0.0))
        self.assertFalse(feed_double_clap(d, t0=2.0))
        self.assertTrue(feed_double_clap(d, t0=10.0))

    def test_disabled_detector_never_triggers(self):
        d = ClapDetector(enabled=False)
        self.assertFalse(feed_double_clap(d))

    def test_monitor_disabled_does_not_start(self):
        monitor = ClapWakeMonitor(lambda: None,
                                  detector=ClapDetector(enabled=False),
                                  frame_source=lambda: clap_frame())
        self.assertFalse(monitor.start())

    def test_greeting_uses_address_and_generic_fallback(self):
        self.assertIn("長官", greeting("長官", hour=9))
        self.assertIn("早安", greeting("長官", hour=9))
        generic = greeting("你", hour=20)
        self.assertIn("晚安", generic)
        self.assertNotIn("你。", generic)

    def test_clap_wake_only_greets_and_never_unlocks_gate(self):
        said = []
        text = handle_clap_wake("長官", said.append)
        self.assertEqual(said, [text])

        class LockedGate:
            threshold = 0.7
            unlocked = False

            def verify_wav(self, wav):
                return self.unlocked, 0.0

        gate = LockedGate()
        d = ClapDetector()
        self.assertTrue(feed_double_clap(d))
        # 拍手觸發後聲紋門禁狀態不變：沒錄音/不符仍 fail-closed
        self.assertFalse(gate.unlocked)
        self.assertEqual(allows(gate, "開燈", None), (False, None))
        self.assertEqual(allows(gate, "開燈", Path("x.wav")), (False, 0.0))


class HoloDeskTest(unittest.TestCase):
    def test_parse_chinese_commands(self):
        self.assertEqual(parse_holo_command("啟動全息桌面"), "on")
        self.assertEqual(parse_holo_command("開啟全息工作台"), "on")
        self.assertEqual(parse_holo_command("關閉全息桌面"), "off")
        self.assertEqual(parse_holo_command("退出全息模式"), "off")
        self.assertEqual(parse_holo_command("切換全息桌面"), "toggle")
        self.assertEqual(parse_holo_command("open holo desk"), "on")

    def test_parse_non_holo_returns_none(self):
        self.assertIsNone(parse_holo_command("現在幾點"))
        self.assertIsNone(parse_holo_command("全息桌面是什麼"))

    def test_state_machine_transitions(self):
        desk = HoloDesk()
        self.assertEqual(desk.mode, HudMode.STANDARD)
        self.assertEqual(desk.apply("on"), HudMode.HOLO)
        self.assertTrue(desk.is_holo)
        self.assertEqual(desk.apply("on"), HudMode.HOLO)  # 冪等
        self.assertEqual(desk.apply("toggle"), HudMode.STANDARD)
        self.assertEqual(desk.apply("toggle"), HudMode.HOLO)
        self.assertEqual(desk.apply("off"), HudMode.STANDARD)
        self.assertEqual(desk.status(),
                         {"hud_mode": "standard", "holo_desk": False})


class GesturePreviewTest(unittest.TestCase):
    def test_transform_rotation_and_pitch_clamp(self):
        t = PreviewTransform(yaw_deg=350, pitch_deg=70)
        t2 = t.rotated(30, 30)
        self.assertEqual(t2.yaw_deg, 20)      # 360 環繞
        self.assertEqual(t2.pitch_deg, 80)    # 夾制上限
        self.assertEqual(t.rotated(0, -200).pitch_deg, -80)

    def test_transform_scale_and_pan_clamp(self):
        t = PreviewTransform()
        self.assertEqual(t.scaled(100).scale, 3.0)
        self.assertEqual(t.scaled(0.001).scale, 0.4)
        self.assertEqual(t.scaled(-1).scale, 1.0)  # 非法倍率不變
        p = t.panned(5, -5)
        self.assertEqual((p.pan_x, p.pan_y), (0.6, -0.6))

    def test_projection_center_and_rotation_changes_points(self):
        vertices, _edges = sample_geometry()
        front = project_points(vertices, PreviewTransform(0, 0, 1, 0, 0),
                               720, 720)
        turned = project_points(vertices, PreviewTransform(90, 0, 1, 0, 0),
                                720, 720)
        self.assertNotEqual(front, turned)
        for x, y in front:
            self.assertTrue(0 <= x <= 720 and 0 <= y <= 720)

    def test_controller_disabled_ignores_gestures(self):
        c = GesturePreviewController()
        before = c.transform
        c.feed(Gesture.FIST, (0.2, 0.2), 0.5)
        c.feed(Gesture.FIST, (0.6, 0.6), 0.5)
        self.assertEqual(c.transform, before)

    def test_fist_drag_rotates_pinch_scales_victory_pans(self):
        c = GesturePreviewController()
        c.set_enabled(True)
        start = c.transform
        c.feed(Gesture.FIST, (0.4, 0.5), 0.5)   # 抓錨點
        c.feed(Gesture.FIST, (0.6, 0.5), 0.5)   # 右拖 -> yaw 增加
        self.assertGreater(c.transform.yaw_deg, start.yaw_deg)
        c.feed(Gesture.NONE, (0.5, 0.5), 0.5)
        c.feed(Gesture.PINCH, (0.5, 0.5), 0.4)  # 抓錨點
        c.feed(Gesture.PINCH, (0.5, 0.5), 0.8)  # 張開 -> 放大
        self.assertGreater(c.transform.scale, 1.0)
        c.feed(Gesture.NONE, (0.5, 0.5), 0.5)
        c.feed(Gesture.VICTORY, (0.5, 0.5), 0.5)
        c.feed(Gesture.VICTORY, (0.7, 0.4), 0.5)  # 平移
        self.assertGreater(c.transform.pan_x, 0)
        self.assertLess(c.transform.pan_y, 0)

    def test_gesture_switch_reanchors_without_jump(self):
        c = GesturePreviewController()
        c.set_enabled(True)
        c.feed(Gesture.FIST, (0.1, 0.1), 0.5)
        c.feed(Gesture.FIST, (0.2, 0.1), 0.5)
        yaw = c.transform.yaw_deg
        c.feed(Gesture.VICTORY, (0.9, 0.9), 0.5)  # 換手勢只抓錨點
        self.assertEqual(c.transform.yaw_deg, yaw)
        self.assertEqual(c.transform.pan_x, 0.0)

    def test_parse_preview_commands(self):
        self.assertEqual(parse_preview_command("開啟手勢預覽"), "on")
        self.assertEqual(parse_preview_command("開啟3D預覽"), "on")
        self.assertEqual(parse_preview_command("關閉預覽"), "off")
        self.assertEqual(parse_preview_command("重置預覽"), "reset")
        self.assertIsNone(parse_preview_command("現在幾點"))

    def test_load_obj_geometry_and_reject_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            obj = Path(tmp) / "cube.obj"
            obj.write_text(
                "v 0 0 0\nv 2 0 0\nv 2 2 0\nv 0 2 0\nf 1/1/1 2/2/2 3/3/3 4/4/4\n",
                encoding="utf-8")
            vertices, edges = load_obj(obj)
            self.assertEqual(len(vertices), 4)
            self.assertEqual(len(edges), 4)
            self.assertLessEqual(max(abs(c) for v in vertices for c in v), 1.0)
            empty = Path(tmp) / "empty.obj"
            empty.write_text("# nothing\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                load_obj(empty)


if __name__ == "__main__":
    unittest.main()
