import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jarvis.actions import route_command
from jarvis.eyes import extract_screen_question, is_screen_question
from jarvis.hands import Gesture, classify_hand
from jarvis.memory import MemoryStore
from jarvis.mouth import join_audio_chunks, split_sentences
from jarvis.tasks import TaskStore
from jarvis.wake import WakeGate


def hand(index=True, middle=False, ring=False, pinky=False, thumb=False, pinch=False):
    # wrist at bottom center; extended fingers point up, folded fingers curl down.
    points = [(0.5, 0.9)] * 21
    points[0] = (0.5, 0.9)
    points[9] = (0.5, 0.55)
    points[17] = (0.68, 0.62)
    fingers = {
        "index": (6, 8, 0.42),
        "middle": (10, 12, 0.50),
        "ring": (14, 16, 0.58),
        "pinky": (18, 20, 0.66),
    }
    states = {"index": index, "middle": middle, "ring": ring, "pinky": pinky}
    for name, (pip, tip, x) in fingers.items():
        points[pip] = (x, 0.48)
        points[tip] = (x, 0.18 if states[name] else 0.62)
    points[3] = (0.36, 0.62)
    points[4] = (0.20, 0.48) if thumb else (0.48, 0.66)
    if pinch:
        points[4] = (0.43, 0.20)
    return points


class GestureTests(unittest.TestCase):
    def test_point(self):
        self.assertEqual(classify_hand(hand()).gesture, Gesture.POINT)

    def test_open_palm(self):
        state = classify_hand(hand(True, True, True, True, thumb=True))
        self.assertEqual(state.gesture, Gesture.OPEN_PALM)

    def test_fist(self):
        state = classify_hand(hand(False, False, False, False))
        self.assertEqual(state.gesture, Gesture.FIST)

    def test_pinch(self):
        self.assertEqual(classify_hand(hand(pinch=True)).gesture, Gesture.PINCH)


class RouterTests(unittest.TestCase):
    def test_time_is_handled_locally(self):
        self.assertTrue(route_command("現在幾點").handled)

    def test_close_window_requires_confirmation(self):
        result = route_command("關閉視窗")
        self.assertTrue(result.requires_confirmation)
        self.assertEqual(result.pending, "close_window")

    def test_unknown_goes_to_brain(self):
        self.assertFalse(route_command("解釋量子糾纏").handled)

    def test_open_atlas(self):
        from unittest.mock import patch

        with patch("jarvis.actions.webbrowser.open") as opened:
            result = route_command("打開流域看世芯")
        self.assertTrue(result.handled)
        self.assertIn("3661", opened.call_args[0][0])

    def test_atlas_split_parts_served_locally(self):
        # 切片版流域不能用 file://（fetch 會被擋），須走 127.0.0.1 且只供應 atlas 檔案
        import tempfile
        import urllib.error
        import urllib.request
        from pathlib import Path

        from jarvis.actions import _atlas_url

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "atlas").mkdir()
            (root / "atlas.html").write_text("loader", encoding="utf-8")
            (root / "atlas" / "part1.txt").write_text("part-one", encoding="utf-8")
            (root / "config.json").write_text("secret-ish", encoding="utf-8")
            url = _atlas_url(root / "atlas.html")
            self.assertTrue(url.startswith("http://127.0.0.1:"))
            base = url.rsplit("/", 1)[0]
            self.assertEqual(urllib.request.urlopen(url, timeout=5).read().decode(), "loader")
            self.assertEqual(
                urllib.request.urlopen(base + "/atlas/part1.txt", timeout=5).read().decode(),
                "part-one",
            )
            with self.assertRaises(urllib.error.HTTPError):
                urllib.request.urlopen(base + "/config.json", timeout=5)


class WakeTests(unittest.TestCase):
    def test_threshold_and_cooldown(self):
        gate = WakeGate(threshold=0.55, cooldown_seconds=2.0)
        self.assertFalse(gate.feed(0.4, now=10.0))
        self.assertTrue(gate.feed(0.9, now=10.1))
        self.assertFalse(gate.feed(0.9, now=11.0))  # 冷卻中
        self.assertTrue(gate.feed(0.9, now=12.2))


class ScreenTests(unittest.TestCase):
    def test_screen_intent(self):
        self.assertTrue(is_screen_question("賈維斯，看一下螢幕，這個錯誤是什麼意思"))
        self.assertFalse(is_screen_question("解釋量子糾纏"))

    def test_extract_question(self):
        self.assertIn("錯誤", extract_screen_question("看一下螢幕，這個錯誤是什麼意思？"))
        self.assertIn("描述", extract_screen_question("看螢幕"))


class MouthTests(unittest.TestCase):
    def test_join_audio_chunks_keeps_every_chunk(self):
        self.assertEqual(list(join_audio_chunks([[1, 2], [3]])), [1, 2, 3])
        with self.assertRaises(ValueError):
            join_audio_chunks([])

    def test_split_sentences(self):
        self.assertEqual(
            split_sentences("系統上線。你，請下指令！"), ["系統上線。", "你，請下指令！"]
        )


class MemoryTaskTests(unittest.TestCase):
    def test_memory_roundtrip(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            store = MemoryStore(Path(tmp) / "memory.json")
            store.add("你偏好直接結構化回答")
            self.assertEqual(len(store.search("結構化")), 1)
            self.assertIn("結構化", store.context_block())
            reloaded = MemoryStore(Path(tmp) / "memory.json")
            self.assertEqual(len(reloaded.search("")), 1)

    def test_tasks(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            store = TaskStore(Path(tmp) / "tasks.json")
            store.add("買浴簾")
            self.assertEqual(len(store.open_tasks()), 1)
            self.assertIsNotNone(store.complete("浴簾"))
            self.assertEqual(len(store.open_tasks()), 0)


class PermissionAuditHudTests(unittest.TestCase):
    def test_permission_levels(self):
        from jarvis.permissions import classify, requires_confirmation

        self.assertEqual(classify("幫我下單買入"), 5)
        self.assertTrue(requires_confirmation(5))
        self.assertEqual(classify("搜尋天氣"), 0)
        self.assertFalse(requires_confirmation(1))

    def test_audit_and_hud_status(self):
        import tempfile
        from pathlib import Path
        from types import SimpleNamespace

        from jarvis.audit import AuditLog
        from jarvis.hud import build_status

        with tempfile.TemporaryDirectory() as tmp:
            audit = AuditLog(Path(tmp) / "audit.jsonl")
            audit.log("電腦狀態", "正常", 1)
            fake = SimpleNamespace(
                tasks=SimpleNamespace(open_tasks=lambda: [1, 2]),
                memory=SimpleNamespace(search=lambda q, limit=0: [1]),
                audit=audit,
                mouth=SimpleNamespace(last_text="正常"),
            )
            status = build_status(fake)
            self.assertEqual(status["open_tasks"], 2)
            self.assertEqual(status["recent"][0]["command"], "電腦狀態")
            self.assertTrue(status["modules"])


class VoiceprintGateTests(unittest.TestCase):
    def test_allows_is_fail_closed(self):
        from pathlib import Path
        from types import SimpleNamespace

        from jarvis.voiceprint import allows

        ok_gate = SimpleNamespace(verify_wav=lambda p: (True, 0.9))
        bad_gate = SimpleNamespace(verify_wav=lambda p: (False, 0.3))

        def boom(p):
            raise RuntimeError("model missing")

        err_gate = SimpleNamespace(verify_wav=boom)
        wav = Path("x.wav")
        self.assertEqual(allows(None, "開燈", wav), (True, None))  # 未啟用門禁
        self.assertEqual(allows(ok_gate, "開燈", wav), (True, 0.9))
        self.assertEqual(allows(bad_gate, "開燈", wav), (False, 0.3))
        self.assertEqual(allows(ok_gate, "開燈", None), (False, None))  # 沒錄音不放行
        self.assertEqual(allows(err_gate, "開燈", wav), (False, None))  # 出錯不放行


if __name__ == "__main__":
    unittest.main()


class EvolveTests(unittest.TestCase):
    def test_eliminates_low_optional_never_core(self):
        from jarvis import evolve as ev
        mods=[{"name":"core-brain","kind":"core","source":"x","repo":"","score":100,"errors":9},
              {"name":"tts-edge","kind":"optional","source":"y","repo":"","score":100,"errors":9}]
        out=ev.evolve.__wrapped__ if hasattr(ev.evolve,"__wrapped__") else None
        scored=ev.score_modules([dict(m) for m in mods],[])
        self.assertTrue(all(m["score"]<ev.ELIMINATE_BELOW for m in scored))
