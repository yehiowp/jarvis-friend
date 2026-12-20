import json
import subprocess
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jarvis.desktop_control import DesktopControl, parse_desktop_command

SNAPSHOT = {
    "snapshot_id": "s1",
    "tree": {
        "ref": "@s1:e1",
        "role": "window",
        "name": "Notepad",
        "children": [
            {"ref": "@s1:e2", "role": "button", "name": "檔案"},
            {"ref": "@s1:e3", "role": "textbox", "name": "文字編輯器"},
            {"ref": "@s1:e4", "role": "button", "name": "刪除"},
        ],
    },
}


class FakeAudit:
    def __init__(self):
        self.entries = []

    def log(self, command, reply, level, source="user"):
        self.entries.append((command, reply, level, source))


def make_runner(calls, payload=SNAPSHOT, returncode=0):
    def runner(args, **kwargs):
        calls.append((args, kwargs))
        assert kwargs.get("shell") is False
        return SimpleNamespace(
            returncode=returncode,
            stdout=json.dumps(payload),
            stderr="",
        )

    return runner


def enabled_control(calls, **extra):
    config = {
        "desktop_control_enabled": True,
        "desktop_control_exe": __file__,  # exists, so find_exe succeeds
    }
    config.update(extra)
    return DesktopControl(config, audit=FakeAudit(), runner=make_runner(calls))


class DesktopControlTests(unittest.TestCase):
    def test_disabled_by_default_zero_behavior(self):
        calls = []
        dc = DesktopControl({}, audit=FakeAudit(), runner=make_runner(calls))
        self.assertFalse(dc.snapshot("記事本").ok)
        self.assertFalse(dc.request_action("click", "記事本", "檔案").ok)
        self.assertEqual(calls, [])

    def test_allowlist_rejects_other_apps(self):
        calls = []
        dc = enabled_control(calls)
        result = dc.snapshot("Chrome")
        self.assertFalse(result.ok)
        self.assertIn("白名單", result.reply)
        self.assertEqual(calls, [])

    def test_snapshot_parses_elements(self):
        calls = []
        dc = enabled_control(calls)
        result = dc.snapshot("記事本")
        self.assertTrue(result.ok)
        self.assertEqual(len(result.elements), 4)
        self.assertIn("檔案", result.reply)
        args = calls[0][0]
        self.assertEqual(args[1:], ["snapshot", "--app", "Notepad", "-i", "--compact"])

    def test_click_requires_confirmation_then_executes(self):
        calls = []
        dc = enabled_control(calls)
        req = dc.request_action("click", "記事本", "檔案")
        self.assertTrue(req.requires_confirmation)
        self.assertEqual(calls, [])  # nothing executed before confirmation
        done = dc.execute_confirmed(req.pending)
        self.assertTrue(done.ok)
        self.assertEqual(calls[-1][0][1:], ["click", "@s1:e2"])
        self.assertTrue(any(e[3] == "desktop" for e in dc.audit.entries))

    def test_dangerous_target_never_auto_executes(self):
        calls = []
        dc = enabled_control(calls)
        req = dc.request_action("click", "記事本", "刪除")
        self.assertFalse(req.ok)
        self.assertFalse(req.requires_confirmation)
        # Even a forged pending dict is re-validated at execution time.
        forged = {"action": "click", "app": "Notepad", "target": "刪除", "text": ""}
        self.assertFalse(dc.execute_confirmed(forged).ok)
        self.assertEqual(calls, [])

    def test_type_action(self):
        calls = []
        dc = enabled_control(calls)
        req = dc.request_action("type", "記事本", "文字編輯器", "你好")
        self.assertTrue(req.requires_confirmation)
        done = dc.execute_confirmed(req.pending)
        self.assertTrue(done.ok)
        self.assertEqual(calls[-1][0][1:], ["type", "@s1:e3", "你好"])

    def test_timeout_handled(self):
        def slow(args, **kwargs):
            raise subprocess.TimeoutExpired(args, kwargs.get("timeout"))

        dc = DesktopControl(
            {"desktop_control_enabled": True, "desktop_control_exe": __file__},
            audit=FakeAudit(),
            runner=slow,
        )
        result = dc.snapshot("記事本")
        self.assertFalse(result.ok)
        self.assertIn("逾時", result.reply)

    def test_missing_element(self):
        calls = []
        dc = enabled_control(calls)
        req = dc.request_action("click", "記事本", "不存在的按鈕")
        done = dc.execute_confirmed(req.pending)
        self.assertFalse(done.ok)
        self.assertIn("找不到", done.reply)

    def test_parse_commands(self):
        self.assertEqual(parse_desktop_command("看桌面記事本有什麼")[0], "snapshot")
        self.assertEqual(
            parse_desktop_command("點擊記事本的檔案"), ("click", "記事本", "檔案", "")
        )
        self.assertEqual(
            parse_desktop_command("在記事本的文字編輯器輸入你好"),
            ("type", "記事本", "文字編輯器", "你好"),
        )
        self.assertIsNone(parse_desktop_command("現在幾點"))


if __name__ == "__main__":
    unittest.main()
