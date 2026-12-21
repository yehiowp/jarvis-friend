from __future__ import annotations

"""Firewall Guard 唯讀版（v2 第一期，2026-12-21 使用者裁決施工）。

安全邊界（硬性）：
- 只執行固定白名單的唯讀查詢指令（參數陣列、不用 shell、逾時控制）；
  絕不建/改/刪防火牆規則、不開埠、不關防火牆、不要求管理員權限變更。
- 任何變更建議只產出「待核准清單」文字，執行須另行明確授權＋核准流程。
- 非 Windows 或指令失敗時優雅降級：報告標示未取得，不捏造狀態（fail-closed：
  查不到就說查不到，不宣稱安全）。
- 不存原始封包、不存憑證；稽核由呼叫端寫入 audit log。
"""

import platform
import re
import subprocess
from dataclasses import dataclass, field

# 唯讀查詢白名單：指令前綴固定，任何不在表內的指令一律拒絕執行。
READONLY_COMMANDS: dict[str, list[str]] = {
    "netstat_tcp": ["netstat", "-ano", "-p", "TCP"],
    "netstat_udp": ["netstat", "-ano", "-p", "UDP"],
    "fw_profiles": ["netsh", "advfirewall", "show", "allprofiles", "state"],
    "ss_listen": ["ss", "-tln"],
}

RISKY_PORTS = {
    21: "FTP", 23: "Telnet", 139: "NetBIOS", 445: "SMB",
    3389: "RDP", 5900: "VNC", 6379: "Redis", 27017: "MongoDB",
}
LOOPBACK = ("127.0.0.1", "::1", "[::1]")


@dataclass
class ListeningPort:
    proto: str
    address: str
    port: int
    pid: str = ""

    @property
    def exposed(self) -> bool:
        return not self.address.startswith(LOOPBACK)


@dataclass
class FirewallReport:
    platform_name: str
    profiles: dict[str, bool | None] = field(default_factory=dict)  # 名稱->是否啟用(None=未知)
    listening: list[ListeningPort] = field(default_factory=list)
    established_external: int = 0
    findings: list[str] = field(default_factory=list)
    recommendations: list[str] = field(default_factory=list)  # 待核准清單，絕不自動執行
    errors: list[str] = field(default_factory=list)

    @property
    def exposed_ports(self) -> list[ListeningPort]:
        return [p for p in self.listening if p.exposed]


def _run_readonly(key: str, timeout: float = 10.0, runner=None) -> str:
    """只跑白名單唯讀指令；runner 可注入供測試 mock。"""
    argv = READONLY_COMMANDS.get(key)
    if argv is None:
        raise ValueError(f"不在唯讀白名單內的查詢：{key}")
    run = runner or subprocess.run
    proc = run(argv, capture_output=True, text=True, timeout=timeout, shell=False)
    if getattr(proc, "returncode", 1) != 0:
        raise RuntimeError(f"{argv[0]} 查詢失敗（returncode={proc.returncode}）")
    return proc.stdout or ""


def parse_netstat(text: str, proto: str = "TCP") -> tuple[list[ListeningPort], int]:
    """解析 netstat -ano 輸出（Windows）。回傳 (監聽埠, 對外已連線數)。"""
    listening: list[ListeningPort] = []
    established_external = 0
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 4 or parts[0].upper() not in ("TCP", "UDP"):
            continue
        local, remote = parts[1], parts[2]
        state = parts[3].upper() if parts[0].upper() == "TCP" else ""
        pid = parts[-1] if parts[-1].isdigit() else ""
        m = re.match(r"^(.*):(\d+)$", local)
        if not m:
            continue
        address, port = m.group(1), int(m.group(2))
        if state == "LISTENING" or (parts[0].upper() == "UDP" and remote.endswith(":*")):
            listening.append(ListeningPort(proto=parts[0].upper(), address=address, port=port, pid=pid))
        elif state == "ESTABLISHED" and not remote.startswith(LOOPBACK):
            established_external += 1
    return listening, established_external


def parse_ss(text: str) -> list[ListeningPort]:
    """解析 ss -tln 輸出（Linux 降級用）。"""
    out: list[ListeningPort] = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 4 or parts[0].upper() != "LISTEN":
            continue
        m = re.match(r"^(.*):(\d+)$", parts[3])
        if m:
            out.append(ListeningPort(proto="TCP", address=m.group(1), port=int(m.group(2))))
    return out


def parse_fw_profiles(text: str) -> dict[str, bool | None]:
    """解析 netsh advfirewall show allprofiles state（中英文輸出皆可）。"""
    profiles: dict[str, bool | None] = {}
    current: str | None = None
    for line in text.splitlines():
        low = line.lower()
        for name in ("domain", "private", "public", "網域", "私人", "公用"):
            if name in low and ("profile" in low or "設定檔" in line or "配置文件" in line):
                current = {"網域": "domain", "私人": "private", "公用": "public"}.get(name, name)
                profiles.setdefault(current, None)
        if current and ("state" in low or "狀態" in line):
            if any(w in low for w in ("on", "開啟", "啟用")) and "off" not in low:
                profiles[current] = True
            elif any(w in low for w in ("off", "關閉", "停用")):
                profiles[current] = False
    return profiles


def analyze(report: FirewallReport) -> FirewallReport:
    for name, enabled in report.profiles.items():
        if enabled is False:
            report.findings.append(f"防火牆 {name} 設定檔目前關閉")
            report.recommendations.append(
                f"待核准：重新啟用防火牆 {name} 設定檔（須使用者核准後由特權流程執行，本模組不自動變更）"
            )
        elif enabled is None:
            report.findings.append(f"防火牆 {name} 設定檔狀態未取得（不宣稱安全）")
    seen_risky: set[tuple[str, int]] = set()
    for p in report.exposed_ports:
        label = RISKY_PORTS.get(p.port)
        if label:
            report.findings.append(f"高風險服務對外監聽：{p.proto} {p.address}:{p.port}（{label}，PID {p.pid or '未知'}）")
            # 同一服務綁多個位址時待核准只列一次（2026-12-21 實機 NetBIOS 三位址驗證）
            if (label, p.port) not in seen_risky:
                seen_risky.add((label, p.port))
                report.recommendations.append(
                    f"待核准：確認 {label}（{p.port}）是否必要；非必要時關閉服務或限制來源（須核准，本模組不自動變更）"
                )
    exposed = report.exposed_ports
    if exposed:
        report.findings.append(f"對外（非 loopback）監聽埠共 {len(exposed)} 個")
    if report.established_external:
        report.findings.append(f"對外已建立連線 {report.established_external} 條（僅計數，未檢視內容）")
    if not report.findings and not report.errors:
        report.findings.append("未發現明顯暴露：防火牆設定檔啟用、無高風險埠對外監聽")
    return report


def check(runner=None, system: str | None = None, timeout: float = 10.0) -> FirewallReport:
    """唯讀檢查入口。任何失敗都記入 errors 並降級，不拋例外、不假裝安全。"""
    system = system or platform.system()
    report = FirewallReport(platform_name=system)
    if system == "Windows":
        try:
            report.profiles = parse_fw_profiles(_run_readonly("fw_profiles", timeout, runner))
            if not report.profiles:
                report.errors.append("防火牆設定檔輸出無法解析，狀態未知")
        except Exception as exc:  # 逾時/缺指令/權限不足皆降級
            report.errors.append(f"防火牆狀態未取得：{exc}")
        for key, proto in (("netstat_tcp", "TCP"), ("netstat_udp", "UDP")):
            try:
                ports, established = parse_netstat(_run_readonly(key, timeout, runner), proto)
                report.listening.extend(ports)
                report.established_external += established
            except Exception as exc:
                report.errors.append(f"{proto} 監聽狀態未取得：{exc}")
    elif system == "Linux":
        report.errors.append("非 Windows：防火牆設定檔檢查不支援，僅列監聽埠（降級）")
        try:
            report.listening = parse_ss(_run_readonly("ss_listen", timeout, runner))
        except Exception as exc:
            report.errors.append(f"監聽狀態未取得：{exc}")
    else:
        report.errors.append(f"平台 {system} 未支援 Firewall Guard 唯讀檢查（降級，不宣稱安全）")
    return analyze(report)


def format_report(report: FirewallReport, address: str = "") -> str:
    head = f"{address}，防火牆唯讀檢查完成。" if address else "防火牆唯讀檢查完成。"
    lines = [head]
    if report.profiles:
        lines.append("設定檔：" + "、".join(
            f"{k}={'啟用' if v else '關閉' if v is False else '未知'}"
            for k, v in report.profiles.items()))
    lines.append(f"監聽埠 {len(report.listening)} 個，其中對外 {len(report.exposed_ports)} 個；"
                 f"對外連線 {report.established_external} 條。")
    lines.extend(f"・{f}" for f in report.findings)
    if report.recommendations:
        lines.append("待核准清單（不會自動執行）：")
        lines.extend(f"・{r}" for r in report.recommendations)
    if report.errors:
        lines.append("未取得/降級：" + "；".join(report.errors))
    lines.append("本檢查為唯讀，未修改任何防火牆規則。")
    return "\n".join(lines)
