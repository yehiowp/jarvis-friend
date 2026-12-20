import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jarvis.bluetooth_remote import (
    COMMANDS,
    BluetoothConfigError,
    BluetoothRemote,
    BluetoothSettings,
    allow_device,
    compute_auth_mac,
    compute_command_mac,
    load_settings,
    setup_local_file,
)
from jarvis.permissions import classify

SECRET = bytes(range(32))
PHONE = "AA:BB:CC:DD:EE:FF"
STRANGER = "11:22:33:44:55:66"


class FakeAudit:
    def __init__(self):
        self.entries = []

    def log(self, command, reply, level, source="user"):
        self.entries.append(
            {"command": command, "reply": reply, "level": level, "source": source}
        )


class BluetoothRemoteTests(unittest.TestCase):
    def setUp(self):
        self.now = 1_700_000_000.0
        self.audit = FakeAudit()
        self.executed = []
        settings = BluetoothSettings(
            enabled=True, secret=SECRET, allowed_devices=frozenset({PHONE.lower()})
        )
        self.remote = BluetoothRemote(
            settings,
            self.audit,
            executor=lambda phrase: self.executed.append(phrase) or f"已執行：{phrase}",
            clock=lambda: self.now,
            nonce_factory=lambda n: b"\x01" * n,
        )

    def connect_and_auth(self, device=PHONE):
        accepted, nonce, _ = self.remote.connect(device)
        self.assertTrue(accepted)
        mac = compute_auth_mac(SECRET, device, nonce)
        ok, _ = self.remote.authenticate(device, mac)
        self.assertTrue(ok)
        return nonce

    def command_payload(self, cmd, seq=1, ts=None, device=PHONE, secret=SECRET):
        ts = int(self.now) if ts is None else ts
        mac = compute_command_mac(secret, device, seq, ts, cmd)
        return json.dumps({"seq": seq, "ts": ts, "cmd": cmd, "mac": mac}).encode()

    # -- 認證 -------------------------------------------------------------
    def test_auth_success_then_command_executes(self):
        self.connect_and_auth()
        ok, reply = self.remote.handle_command(PHONE, self.command_payload("vol_up"))
        self.assertTrue(ok)
        self.assertEqual(self.executed, ["音量大一點"])
        self.assertIn("音量大一點", reply)
        events = [e["command"] for e in self.audit.entries]
        self.assertIn("bluetooth:auth_ok", events)
        self.assertIn("bluetooth:command", events)
        self.assertTrue(all(e["source"] == "bluetooth" for e in self.audit.entries))

    def test_auth_failure_disconnects_and_audits(self):
        accepted, nonce, _ = self.remote.connect(PHONE)
        self.assertTrue(accepted)
        ok, reason = self.remote.authenticate(PHONE, "00" * 32)
        self.assertFalse(ok)
        self.assertEqual(reason, "bad_mac")
        self.assertFalse(self.remote.is_authenticated(PHONE))
        # session 已銷毀：就算之後拿正確 MAC 來也沒用，必須重新連線
        ok, reason = self.remote.authenticate(
            PHONE, compute_auth_mac(SECRET, PHONE, nonce)
        )
        self.assertFalse(ok)
        self.assertEqual(reason, "no_session")
        events = [e["command"] for e in self.audit.entries]
        self.assertIn("bluetooth:auth_rejected", events)

    def test_challenge_expires(self):
        accepted, nonce, _ = self.remote.connect(PHONE)
        self.assertTrue(accepted)
        self.now += 31  # 超過 challenge TTL
        ok, reason = self.remote.authenticate(
            PHONE, compute_auth_mac(SECRET, PHONE, nonce)
        )
        self.assertFalse(ok)
        self.assertEqual(reason, "challenge_expired")

    def test_repeated_auth_failures_lock_out(self):
        for _ in range(3):
            self.remote.connect(PHONE)
            self.remote.authenticate(PHONE, "ff" * 32)
        accepted, nonce, reason = self.remote.connect(PHONE)
        self.assertFalse(accepted)
        self.assertIsNone(nonce)
        self.assertEqual(reason, "locked_out")

    # -- 白名單 -----------------------------------------------------------
    def test_non_whitelisted_device_rejected_without_nonce(self):
        accepted, nonce, reason = self.remote.connect(STRANGER)
        self.assertFalse(accepted)
        self.assertIsNone(nonce)
        self.assertEqual(reason, "device_not_allowed")
        ok, _ = self.remote.handle_command(
            STRANGER, self.command_payload("vol_up", device=STRANGER)
        )
        self.assertFalse(ok)
        self.assertEqual(self.executed, [])

    def test_command_before_auth_rejected(self):
        self.remote.connect(PHONE)  # 只連線、未認證：藍牙不構成身分證明
        ok, reason = self.remote.handle_command(PHONE, self.command_payload("vol_up"))
        self.assertFalse(ok)
        self.assertEqual(reason, "not_authenticated")
        self.assertEqual(self.executed, [])

    # -- 防重放 / 竄改 ------------------------------------------------------
    def test_replayed_command_rejected_and_session_dropped(self):
        self.connect_and_auth()
        payload = self.command_payload("mute", seq=7)
        ok, _ = self.remote.handle_command(PHONE, payload)
        self.assertTrue(ok)
        ok, reason = self.remote.handle_command(PHONE, payload)  # 原封重放
        self.assertFalse(ok)
        self.assertEqual(reason, "replay_seq")
        self.assertFalse(self.remote.is_authenticated(PHONE))
        self.assertEqual(self.executed, ["靜音"])  # 只執行一次

    def test_stale_timestamp_rejected(self):
        self.connect_and_auth()
        payload = self.command_payload("mute", seq=1, ts=int(self.now) - 3600)
        ok, reason = self.remote.handle_command(PHONE, payload)
        self.assertFalse(ok)
        self.assertEqual(reason, "stale_timestamp")
        self.assertEqual(self.executed, [])

    def test_tampered_command_mac_rejected(self):
        self.connect_and_auth()
        payload = self.command_payload("vol_up", seq=1)
        data = json.loads(payload)
        data["cmd"] = "open_atlas"  # 竄改指令但 MAC 是舊的
        ok, reason = self.remote.handle_command(PHONE, json.dumps(data).encode())
        self.assertFalse(ok)
        self.assertEqual(reason, "bad_mac")
        self.assertEqual(self.executed, [])

    # -- 指令範圍最小化 -----------------------------------------------------
    def test_high_privilege_and_free_text_commands_rejected(self):
        self.connect_and_auth()
        for i, cmd in enumerate(
            ["delete_file", "send_message", "buy", "install", "shell", "刪除檔案", "打開記事本"],
            start=1,
        ):
            ok, reason = self.remote.handle_command(
                PHONE, self.command_payload(cmd, seq=i)
            )
            self.assertFalse(ok, cmd)
            self.assertEqual(reason, "command_not_allowed", cmd)
        self.assertEqual(self.executed, [])
        # 已認證裝置的無效指令不銷毀 session，合法指令仍可執行
        ok, _ = self.remote.handle_command(PHONE, self.command_payload("time_now", seq=99))
        self.assertTrue(ok)

    def test_whitelist_contains_only_low_permission_phrases(self):
        for code, phrase in COMMANDS.items():
            self.assertLessEqual(classify(phrase), 3, code)

    def test_rate_limit(self):
        self.connect_and_auth()
        for seq in range(1, 31):
            ok, _ = self.remote.handle_command(
                PHONE, self.command_payload("vol_up", seq=seq)
            )
            self.assertTrue(ok)
        ok, reason = self.remote.handle_command(
            PHONE, self.command_payload("vol_up", seq=31)
        )
        self.assertFalse(ok)
        self.assertEqual(reason, "rate_limited")


class BluetoothSettingsTests(unittest.TestCase):
    def test_disabled_by_default_zero_behavior(self):
        with tempfile.TemporaryDirectory() as tmp:
            # config 沒開、也沒有本地檔案：回傳 disabled，不拋錯、不建檔
            settings = load_settings({}, Path(tmp))
            self.assertFalse(settings.enabled)
            settings = load_settings({"bluetooth_remote_enabled": False}, Path(tmp))
            self.assertFalse(settings.enabled)
            self.assertFalse((Path(tmp) / "data").exists())

    def test_enabled_without_setup_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(BluetoothConfigError):
                load_settings({"bluetooth_remote_enabled": True}, Path(tmp))

    def test_enabled_with_empty_whitelist_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            setup_local_file(Path(tmp))
            with self.assertRaises(BluetoothConfigError):
                load_settings({"bluetooth_remote_enabled": True}, Path(tmp))

    def test_setup_and_allow_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path, secret_hex = setup_local_file(root)
            self.assertEqual(len(bytes.fromhex(secret_hex)), 32)
            with self.assertRaises(BluetoothConfigError):
                setup_local_file(root)  # 不覆寫既有配對
            allow_device(root, PHONE)
            settings = load_settings({"bluetooth_remote_enabled": True}, root)
            self.assertTrue(settings.enabled)
            self.assertIn(PHONE.lower(), settings.allowed_devices)
            self.assertEqual(settings.secret, bytes.fromhex(secret_hex))
            # 本地設定檔在 data/ 之下（.gitignore 已涵蓋，不進 repo）
            self.assertEqual(path.parent.name, "data")


if __name__ == "__main__":
    unittest.main()
