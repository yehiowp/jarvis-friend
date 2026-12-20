"""藍牙遙控參考 client（測試用）：從另一台電腦連賈維斯並送白名單指令。

用途：在 Windows 實機驗證時，先用這支確認 GATT 服務、HMAC 認證與
指令協定通不通，再處理手機端。需要 bleak（GATT client）：
    pip install bleak

用法（密鑰與裝置識別碼從賈維斯電腦的 --bluetooth-setup 取得；
裝置識別碼必須先用 --bluetooth-allow 加入白名單，且要與伺服器看到的
session device id 一致——WinRT 的 device id 格式待實機確認）：
    python tools/ble_remote_client.py --secret <hex> --device-id <id> vol_up

注意：密鑰經命令列傳入會留在 shell 歷史；測試完請清除歷史，
正式使用請改用環境變數 JARVIS_BLE_SECRET。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jarvis.bluetooth_remote import (
    AUTH_UUID,
    CHALLENGE_UUID,
    COMMAND_UUID,
    COMMANDS,
    SERVICE_UUID,
    STATUS_UUID,
    compute_auth_mac,
    compute_command_mac,
)


async def run(secret: bytes, device_id: str, cmd: str) -> int:
    from bleak import BleakClient, BleakScanner

    device = await BleakScanner.find_device_by_filter(
        lambda d, adv: SERVICE_UUID in [str(u).lower() for u in adv.service_uuids],
        timeout=15.0,
    )
    if device is None:
        print("找不到賈維斯藍牙服務；確認電腦已啟用藍牙遙控且在廣播。")
        return 1
    print(f"找到裝置：{device.name} ({device.address})")
    async with BleakClient(device) as client:
        nonce = bytes(await client.read_gatt_char(CHALLENGE_UUID))
        print(f"challenge nonce：{nonce.hex()}")
        mac = compute_auth_mac(secret, device_id, nonce)
        await client.write_gatt_char(AUTH_UUID, mac.encode(), response=True)
        print("HMAC 認證已送出。")
        seq = int(time.time())
        ts = int(time.time())
        payload = json.dumps(
            {
                "seq": seq,
                "ts": ts,
                "cmd": cmd,
                "mac": compute_command_mac(secret, device_id, seq, ts, cmd),
            }
        ).encode()
        await client.write_gatt_char(COMMAND_UUID, payload, response=True)
        status = bytes(await client.read_gatt_char(STATUS_UUID)).decode(
            "utf-8", "replace"
        )
        print(f"指令 {cmd} 已送出，伺服器狀態：{status}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="賈維斯藍牙遙控參考 client")
    parser.add_argument("cmd", choices=sorted(COMMANDS), help="白名單指令代碼")
    parser.add_argument("--secret", default=os.environ.get("JARVIS_BLE_SECRET", ""))
    parser.add_argument("--device-id", required=True, help="白名單內的裝置識別碼")
    args = parser.parse_args()
    if not args.secret:
        print("請提供 --secret 或環境變數 JARVIS_BLE_SECRET")
        return 2
    return asyncio.run(run(bytes.fromhex(args.secret), args.device_id, args.cmd))


if __name__ == "__main__":
    raise SystemExit(main())
