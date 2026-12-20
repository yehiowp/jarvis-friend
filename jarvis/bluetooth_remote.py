from __future__ import annotations

"""藍牙遙控（BLE GATT server）：手機當遙控器控制電腦。

安全設計（fail-closed，寧可少功能）：
- 預設關閉。config ``bluetooth_remote_enabled`` 不是 true 時完全不啟動、
  不廣播、零行為改變。
- 只接受白名單裝置（裝置識別碼存本地 ``data/bluetooth_remote.json``，
  該目錄已在 .gitignore，不進 repo）。
- 連線後必須通過 HMAC-SHA256 挑戰-回應（共享密鑰本地產生、只存本地
  設定檔，永不經藍牙傳輸）才接受指令；失敗直接斷線、寫稽核、累計鎖定。
- 指令是固定白名單代碼，只映射到既有低權限動作（權限分級 <= L3）；
  刪除/傳送/購買/安裝/任意程式/任意文字一律不開放。藍牙通道不接受自由
  文字，不直通 shell，也不直通 LLM。
- 藍牙不是門禁：接近或連線不會解鎖任何東西，不繞過聲紋。聲紋仍是主門。
- 每道指令帶序號 + 時間戳 + HMAC，防重放；另有速率限制。
- 所有藍牙事件寫稽核日誌（source="bluetooth"）。

傳輸層選擇：Windows 上直接用官方 WinRT GATT API（pywinrt 的
winrt-Windows.Devices.Bluetooth.GenericAttributeProfile），不用 bleak
（bleak 是 GATT client/central，不能當 server 讓手機連）也不用 bless
（Windows 需從 GitHub 安裝 pysetupdi，供應鏈風險較高，且 write callback
不暴露連線裝置識別碼，無法做白名單）。WinRT 的 write/read 事件帶
session.device_id，可落實白名單。核心邏輯（認證/白名單/防重放/指令映射）
與傳輸層分離，可在無藍牙硬體的機器上單元測試；WinRT 傳輸層尚未在
Windows 實機驗證（見 README 與 docs/BLUETOOTH_REMOTE.md）。
"""

import hashlib
import hmac
import json
import secrets
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from jarvis.permissions import classify as permission_level

# 自訂 GATT 服務與特徵值 UUID（"jarvis" 的 ASCII 開頭，方便辨識）
SERVICE_UUID = "6a617276-6973-4000-8000-000000000001"
CHALLENGE_UUID = "6a617276-6973-4000-8000-000000000002"  # read：伺服器 nonce
AUTH_UUID = "6a617276-6973-4000-8000-000000000003"  # write：HMAC 回應 (hex)
COMMAND_UUID = "6a617276-6973-4000-8000-000000000004"  # write：JSON 指令
STATUS_UUID = "6a617276-6973-4000-8000-000000000005"  # read/notify：狀態與回覆

LOCAL_FILE_NAME = "bluetooth_remote.json"

CHALLENGE_TTL_SECONDS = 30.0
COMMAND_TIME_WINDOW_SECONDS = 60.0
MAX_COMMANDS_PER_MINUTE = 30
MAX_AUTH_FAILURES = 3
AUTH_LOCKOUT_SECONDS = 300.0
MAX_PAYLOAD_BYTES = 512

# 指令白名單：代碼 -> 既有確定性路由的固定中文短語。
# 只放低權限動作；截圖（隱私）、開程式/網站、搜尋（任意輸入）、
# 關閉視窗/鎖定（需確認流程）都不開放給藍牙通道。
COMMANDS: dict[str, str] = {
    "vol_up": "音量大一點",
    "vol_down": "音量小一點",
    "mute": "靜音",
    "play_pause": "播放",
    "next_track": "下一首",
    "prev_track": "上一首",
    "open_atlas": "打開流域",
    "time_now": "現在幾點",
    "date_today": "今天日期",
    "system_status": "電腦狀態",
    "daily_report": "今日報告",
}

# 匯入時就驗證：白名單裡不許混入 L4 以上動作（防日後改表時誤加）。
for _code, _phrase in COMMANDS.items():
    assert permission_level(_phrase) <= 3, f"藍牙指令 {_code} 權限過高"


class BluetoothConfigError(RuntimeError):
    """藍牙遙控設定缺失或不合法；呼叫端應 fail-closed（不啟動藍牙）。"""


@dataclass(frozen=True)
class BluetoothSettings:
    enabled: bool
    secret: bytes = b""
    allowed_devices: frozenset = frozenset()


def _normalize_device_id(device_id: str) -> str:
    return str(device_id).strip().lower()


def local_file_path(root: Path) -> Path:
    return Path(root) / "data" / LOCAL_FILE_NAME


def load_settings(config: dict, root: Path) -> BluetoothSettings:
    """讀設定。未啟用時直接回傳 disabled，不碰本地檔案（零行為改變）。

    已啟用但本地檔案缺失/密鑰太短/白名單為空時拋 BluetoothConfigError，
    呼叫端必須 fail-closed：不啟動藍牙，而不是退回無認證模式。
    """
    if not config.get("bluetooth_remote_enabled"):
        return BluetoothSettings(enabled=False)
    path = local_file_path(root)
    if not path.exists():
        raise BluetoothConfigError(
            f"藍牙遙控已啟用但找不到 {path}；請先執行 python main.py --bluetooth-setup"
        )
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        secret = bytes.fromhex(str(data["secret_hex"]))
        allowed = frozenset(
            _normalize_device_id(d) for d in data.get("allowed_devices", []) if str(d).strip()
        )
    except Exception as exc:
        raise BluetoothConfigError(f"藍牙遙控本地設定損壞：{exc}") from exc
    if len(secret) < 32:
        raise BluetoothConfigError("藍牙遙控密鑰長度不足（至少 32 bytes），拒絕啟動")
    if not allowed:
        raise BluetoothConfigError(
            "藍牙遙控白名單為空，拒絕啟動；請先用 --bluetooth-allow <裝置識別碼> 加入手機"
        )
    return BluetoothSettings(enabled=True, secret=secret, allowed_devices=allowed)


def setup_local_file(root: Path, force: bool = False) -> tuple[Path, str]:
    """產生共享密鑰並寫入本地設定檔。回傳 (路徑, secret_hex)。

    secret 只在這裡回傳給 CLI 顯示一次，讓使用者抄到手機端；不寫稽核、
    不進 repo（data/ 已 gitignore）。已存在時除非 force 不覆寫，
    避免誤刪白名單與既有配對。
    """
    path = local_file_path(root)
    if path.exists() and not force:
        raise BluetoothConfigError(f"{path} 已存在；要重新產生密鑰請加 --force（舊配對會失效）")
    secret_hex = secrets.token_hex(32)
    allowed: list[str] = []
    if path.exists():
        try:
            old = json.loads(path.read_text(encoding="utf-8"))
            allowed = [str(d) for d in old.get("allowed_devices", [])]
        except Exception:
            allowed = []
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {"secret_hex": secret_hex, "allowed_devices": allowed},
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    try:
        path.chmod(0o600)
    except OSError:
        pass  # Windows 上 chmod 語意有限，靠 data/ 不進 repo 與本機帳戶權限
    return path, secret_hex


def allow_device(root: Path, device_id: str) -> list[str]:
    """把裝置識別碼加入白名單。回傳更新後的白名單。"""
    path = local_file_path(root)
    if not path.exists():
        raise BluetoothConfigError("尚未建立藍牙本地設定；請先執行 python main.py --bluetooth-setup")
    data = json.loads(path.read_text(encoding="utf-8"))
    allowed = [_normalize_device_id(d) for d in data.get("allowed_devices", [])]
    normalized = _normalize_device_id(device_id)
    if not normalized:
        raise BluetoothConfigError("裝置識別碼不可為空")
    if normalized not in allowed:
        allowed.append(normalized)
    data["allowed_devices"] = allowed
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return allowed


def compute_auth_mac(secret: bytes, device_id: str, nonce: bytes) -> str:
    """挑戰-回應：HMAC(secret, 域分隔 + 裝置識別碼 + nonce)，hex 輸出。"""
    msg = b"jarvis-ble-auth\x00" + _normalize_device_id(device_id).encode() + b"\x00" + nonce
    return hmac.new(secret, msg, hashlib.sha256).hexdigest()


def compute_command_mac(secret: bytes, device_id: str, seq: int, ts: int, cmd: str) -> str:
    """每道指令的 MAC：綁定裝置、序號、時間戳與指令代碼，防重放與竄改。"""
    msg = f"jarvis-ble-cmd\x00{_normalize_device_id(device_id)}\x00{seq}\x00{ts}\x00{cmd}".encode()
    return hmac.new(secret, msg, hashlib.sha256).hexdigest()


@dataclass
class _Session:
    device_id: str
    nonce: bytes
    issued_at: float
    authenticated: bool = False
    last_seq: int = -1
    command_times: deque = field(default_factory=deque)
    last_status: str = ""


class BluetoothRemote:
    """傳輸無關的核心：白名單、HMAC 認證、防重放、速率限制、指令映射。

    executor 收到的是白名單固定短語（例如「音量大一點」），回傳回覆文字。
    任何認證/MAC 失敗都會銷毀 session（傳輸層應據此斷線）並寫稽核。
    """

    def __init__(
        self,
        settings: BluetoothSettings,
        audit,
        executor: Callable[[str], str],
        clock: Callable[[], float] = time.time,
        nonce_factory: Callable[[int], bytes] = secrets.token_bytes,
    ) -> None:
        if not settings.enabled:
            raise BluetoothConfigError("藍牙遙控未啟用，不應建立 BluetoothRemote")
        self.settings = settings
        self.audit = audit
        self.executor = executor
        self.clock = clock
        self.nonce_factory = nonce_factory
        self._sessions: dict[str, _Session] = {}
        self._failures: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    # -- 稽核 -------------------------------------------------------------
    def _log(self, event: str, detail: str, level: int = 3) -> None:
        # detail 不得包含密鑰或完整 MAC；裝置識別碼只記尾段，避免日誌外流時
        # 洩漏可追蹤識別碼。完整識別碼只存在本地白名單檔。
        self.audit.log(f"bluetooth:{event}", detail[:500], level, source="bluetooth")

    @staticmethod
    def _mask(device_id: str) -> str:
        normalized = _normalize_device_id(device_id)
        return "…" + normalized[-6:] if len(normalized) > 6 else normalized

    # -- 連線與認證 -------------------------------------------------------
    def connect(self, device_id: str) -> tuple[bool, bytes | None, str]:
        """裝置連上（或首次讀 challenge）時呼叫。回傳 (接受, nonce, 原因)。

        白名單外或鎖定期間直接拒絕且不發 nonce。注意：接受連線不代表
        認證通過，更不解鎖任何東西；未認證 session 只能做 HMAC 回應。
        """
        normalized = _normalize_device_id(device_id)
        now = self.clock()
        with self._lock:
            if normalized not in self.settings.allowed_devices:
                self._log("connect_rejected", f"白名單外裝置 {self._mask(normalized)} 已拒絕")
                return False, None, "device_not_allowed"
            failures = [t for t in self._failures.get(normalized, []) if now - t < AUTH_LOCKOUT_SECONDS]
            self._failures[normalized] = failures
            if len(failures) >= MAX_AUTH_FAILURES:
                self._log("connect_rejected", f"裝置 {self._mask(normalized)} 認證失敗鎖定期間，拒絕連線")
                return False, None, "locked_out"
            nonce = self.nonce_factory(32)
            self._sessions[normalized] = _Session(
                device_id=normalized, nonce=nonce, issued_at=now
            )
            self._log("connect", f"白名單裝置 {self._mask(normalized)} 連線，等待 HMAC 認證")
            return True, nonce, "challenge_issued"

    def authenticate(self, device_id: str, mac_hex: str) -> tuple[bool, str]:
        normalized = _normalize_device_id(device_id)
        now = self.clock()
        with self._lock:
            session = self._sessions.get(normalized)
            if session is None:
                self._log("auth_rejected", f"裝置 {self._mask(normalized)} 無 session 直接認證，已拒絕")
                return False, "no_session"
            if now - session.issued_at > CHALLENGE_TTL_SECONDS:
                del self._sessions[normalized]
                self._record_failure(normalized, now)
                self._log("auth_rejected", f"裝置 {self._mask(normalized)} challenge 逾時，已斷線")
                return False, "challenge_expired"
            expected = compute_auth_mac(self.settings.secret, normalized, session.nonce)
            provided = str(mac_hex).strip().lower()
            if not hmac.compare_digest(expected, provided):
                del self._sessions[normalized]
                self._record_failure(normalized, now)
                self._log("auth_rejected", f"裝置 {self._mask(normalized)} HMAC 認證失敗，已斷線")
                return False, "bad_mac"
            session.authenticated = True
            self._failures.pop(normalized, None)
            self._log("auth_ok", f"裝置 {self._mask(normalized)} HMAC 認證通過")
            return True, "authenticated"

    def _record_failure(self, device_id: str, now: float) -> None:
        self._failures.setdefault(device_id, []).append(now)

    def disconnect(self, device_id: str, reason: str = "") -> None:
        normalized = _normalize_device_id(device_id)
        with self._lock:
            if self._sessions.pop(normalized, None) is not None:
                self._log("disconnect", f"裝置 {self._mask(normalized)} 斷線 {reason}".strip())

    def is_authenticated(self, device_id: str) -> bool:
        session = self._sessions.get(_normalize_device_id(device_id))
        return bool(session and session.authenticated)

    def status_for(self, device_id: str) -> str:
        session = self._sessions.get(_normalize_device_id(device_id))
        return session.last_status if session else ""

    # -- 指令 -------------------------------------------------------------
    def handle_command(self, device_id: str, payload: bytes) -> tuple[bool, str]:
        """處理一道指令寫入。payload 為 JSON：{"seq":int,"ts":int,"cmd":str,"mac":hex}。

        回傳 (成功, 回覆或拒絕原因)。MAC/序號/時間窗任一不過就銷毀
        session（傳輸層斷線），要求重新認證——防重放與線上猜測。
        """
        normalized = _normalize_device_id(device_id)
        now = self.clock()
        with self._lock:
            session = self._sessions.get(normalized)
            if session is None or not session.authenticated:
                self._log("command_rejected", f"裝置 {self._mask(normalized)} 未認證送指令，已拒絕")
                return False, "not_authenticated"
            if len(payload) > MAX_PAYLOAD_BYTES:
                return self._reject_and_drop(session, "payload_too_large")
            try:
                data = json.loads(payload.decode("utf-8"))
                seq = int(data["seq"])
                ts = int(data["ts"])
                cmd = str(data["cmd"])
                mac = str(data["mac"]).strip().lower()
            except Exception:
                return self._reject_and_drop(session, "bad_payload")
            if abs(now - ts) > COMMAND_TIME_WINDOW_SECONDS:
                return self._reject_and_drop(session, "stale_timestamp")
            if seq <= session.last_seq:
                return self._reject_and_drop(session, "replay_seq")
            expected = compute_command_mac(self.settings.secret, normalized, seq, ts, cmd)
            if not hmac.compare_digest(expected, mac):
                return self._reject_and_drop(session, "bad_mac")
            # MAC 通過後才推進序號，避免攻擊者用假封包燒掉序號空間。
            session.last_seq = seq
            phrase = COMMANDS.get(cmd)
            if phrase is None:
                # 含高權限嘗試（delete/send/buy/install/shell 等）一律拒絕，
                # 但不銷毀已認證 session：這是已認證裝置的無效輸入。
                self._log("command_rejected", f"裝置 {self._mask(normalized)} 指令不在白名單：{cmd[:64]}")
                session.last_status = "指令不在藍牙白名單，已拒絕。"
                return False, "command_not_allowed"
            if permission_level(phrase) >= 4:  # 防禦縱深：白名單表被改壞也擋
                self._log("command_rejected", f"藍牙指令 {cmd} 權限分級過高，已拒絕")
                return False, "permission_too_high"
            while session.command_times and now - session.command_times[0] >= 60.0:
                session.command_times.popleft()
            if len(session.command_times) >= MAX_COMMANDS_PER_MINUTE:
                self._log("command_rejected", f"裝置 {self._mask(normalized)} 超過速率限制")
                session.last_status = "指令太頻繁，請稍後再試。"
                return False, "rate_limited"
            session.command_times.append(now)
        # executor 可能朗讀/開視窗，耗時；放在鎖外執行，避免堵住認證路徑。
        try:
            reply = self.executor(phrase) or ""
        except Exception as exc:
            reply = f"執行失敗：{exc}"
            self._log("command_error", f"{cmd} -> {phrase}：{reply}")
            with self._lock:
                if normalized in self._sessions:
                    self._sessions[normalized].last_status = reply
            return False, reply
        with self._lock:
            if normalized in self._sessions:
                self._sessions[normalized].last_status = reply
        self._log("command", f"{cmd} -> {phrase}：{reply}", level=permission_level(phrase))
        return True, reply

    def _reject_and_drop(self, session: _Session, reason: str) -> tuple[bool, str]:
        self._sessions.pop(session.device_id, None)
        self._record_failure(session.device_id, self.clock())
        self._log(
            "command_rejected",
            f"裝置 {self._mask(session.device_id)} 指令驗證失敗（{reason}），已斷線要求重新認證",
        )
        return False, reason


# ---------------------------------------------------------------------------
# Windows WinRT 傳輸層（尚未在 Windows 實機驗證）
# ---------------------------------------------------------------------------
class WinRTBluetoothServer:
    """用官方 WinRT GATT API 廣播服務的薄傳輸層。

    所有安全判斷都在 BluetoothRemote 核心；這裡只負責把 GATT read/write
    事件轉交核心，並在核心拒絕時嘗試關閉 session。WinRT 套件只在
    start() 時 lazy import，非 Windows 機器 import 本模組不受影響。
    """

    def __init__(self, remote: BluetoothRemote) -> None:
        self.remote = remote
        self._thread: threading.Thread | None = None
        self._provider = None
        self._characteristics: dict[str, object] = {}

    def start(self) -> None:
        import sys

        if sys.platform != "win32":
            raise BluetoothConfigError("藍牙遙控傳輸層目前只支援 Windows（WinRT）")
        self._thread = threading.Thread(
            target=self._run, daemon=True, name="jarvis-bluetooth-remote"
        )
        self._thread.start()

    def _run(self) -> None:  # pragma: no cover - 需要 Windows 藍牙硬體
        import asyncio

        try:
            asyncio.run(self._serve())
        except Exception as exc:
            # fail-closed：傳輸層起不來就沒有藍牙通道，不退回其他模式。
            print(f"[藍牙遙控] 啟動失敗，藍牙通道未開啟：{exc}")

    async def _serve(self) -> None:  # pragma: no cover - 需要 Windows 藍牙硬體
        import uuid

        from winrt.windows.devices.bluetooth.genericattributeprofile import (
            GattCharacteristicProperties,
            GattLocalCharacteristicParameters,
            GattProtectionLevel,
            GattServiceProvider,
            GattServiceProviderAdvertisingParameters,
            GattWriteOption,
        )
        from winrt.windows.storage.streams import DataReader, DataWriter

        def to_buffer(data: bytes):
            writer = DataWriter()
            writer.write_bytes(data)
            return writer.detach_buffer()

        def from_buffer(buffer) -> bytes:
            reader = DataReader.from_buffer(buffer)
            return bytes(reader.read_bytes(reader.unconsumed_buffer_length))

        result = await GattServiceProvider.create_async(uuid.UUID(SERVICE_UUID))
        if result.error != 0:  # BluetoothError.success == 0
            raise BluetoothConfigError(f"GattServiceProvider 建立失敗：{result.error}")
        provider = result.service_provider
        self._provider = provider
        service = provider.service

        async def add_characteristic(uuid_text: str, properties) -> object:
            params = GattLocalCharacteristicParameters()
            params.characteristic_properties = properties
            # 特徵值本身不靠鏈路加密保護：nonce 可公開，指令靠 HMAC
            # 防偽造/重放，密鑰永不傳輸。取捨見 docs/BLUETOOTH_REMOTE.md。
            params.read_protection_level = GattProtectionLevel.plain
            params.write_protection_level = GattProtectionLevel.plain
            created = await service.create_characteristic_async(uuid.UUID(uuid_text), params)
            if created.error != 0:
                raise BluetoothConfigError(f"特徵值 {uuid_text} 建立失敗：{created.error}")
            return created.characteristic

        challenge = await add_characteristic(
            CHALLENGE_UUID, GattCharacteristicProperties.read
        )
        auth = await add_characteristic(AUTH_UUID, GattCharacteristicProperties.write)
        command = await add_characteristic(
            COMMAND_UUID, GattCharacteristicProperties.write
        )
        status = await add_characteristic(
            STATUS_UUID,
            GattCharacteristicProperties.read | GattCharacteristicProperties.notify,
        )
        self._characteristics = {
            "challenge": challenge,
            "auth": auth,
            "command": command,
            "status": status,
        }

        def device_id_of(args) -> str:
            try:
                return str(args.session.device_id.id)
            except Exception:
                return ""

        def close_session(args) -> None:
            try:
                args.session.close()
            except Exception:
                pass

        async def on_challenge_read(sender, args) -> None:
            deferral = args.get_deferral()
            try:
                request = await args.get_request_async()
                accepted, nonce, _reason = self.remote.connect(device_id_of(args))
                if not accepted or nonce is None:
                    request.respond_with_protocol_error(0x05)  # Insufficient Authentication
                    close_session(args)
                    return
                request.respond_with_value(to_buffer(nonce))
            finally:
                deferral.complete()

        async def on_status_read(sender, args) -> None:
            deferral = args.get_deferral()
            try:
                request = await args.get_request_async()
                text = self.remote.status_for(device_id_of(args))
                request.respond_with_value(to_buffer(text.encode("utf-8")[:512]))
            finally:
                deferral.complete()

        async def on_auth_write(sender, args) -> None:
            deferral = args.get_deferral()
            try:
                request = await args.get_request_async()
                mac_hex = from_buffer(request.value).decode("utf-8", "replace")
                ok, _reason = self.remote.authenticate(device_id_of(args), mac_hex)
                if request.option == GattWriteOption.write_with_response:
                    if ok:
                        request.respond()
                    else:
                        request.respond_with_protocol_error(0x05)
                if not ok:
                    close_session(args)
            finally:
                deferral.complete()

        async def on_command_write(sender, args) -> None:
            deferral = args.get_deferral()
            try:
                request = await args.get_request_async()
                payload = from_buffer(request.value)
                ok, reply = self.remote.handle_command(device_id_of(args), payload)
                if request.option == GattWriteOption.write_with_response:
                    if ok:
                        request.respond()
                    else:
                        request.respond_with_protocol_error(0x0E)  # Unlikely Error
                if ok:
                    try:
                        await status.notify_value_async(
                            to_buffer(reply.encode("utf-8")[:512])
                        )
                    except Exception:
                        pass  # notify 失敗不影響指令已執行；手機可改讀 status
                elif not self.remote.is_authenticated(device_id_of(args)):
                    close_session(args)
            finally:
                deferral.complete()

        challenge.add_read_requested(on_challenge_read)
        status.add_read_requested(on_status_read)
        auth.add_write_requested(on_auth_write)
        command.add_write_requested(on_command_write)

        advertising = GattServiceProviderAdvertisingParameters()
        advertising.is_connectable = True
        advertising.is_discoverable = True
        provider.start_advertising(advertising)
        print("[藍牙遙控] GATT 服務廣播中（白名單 + HMAC 認證，未認證不接受指令）")

        import asyncio as _asyncio

        await _asyncio.Event().wait()  # 常駐；daemon thread 隨主程式結束


def start_bluetooth_remote(config: dict, root: Path, audit, executor) -> WinRTBluetoothServer | None:
    """依 config 啟動藍牙遙控。未啟用回傳 None 且零行為改變；
    已啟用但設定不合法時拋 BluetoothConfigError（fail-closed）。"""
    settings = load_settings(config, root)
    if not settings.enabled:
        return None
    remote = BluetoothRemote(settings, audit, executor)
    server = WinRTBluetoothServer(remote)
    server.start()
    return server
