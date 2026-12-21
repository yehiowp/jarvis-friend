import subprocess
import unittest

from jarvis.firewall_guard import (
    READONLY_COMMANDS,
    check,
    format_report,
    parse_fw_profiles,
    parse_netstat,
)

NETSTAT_TCP = """
Active Connections

  Proto  Local Address          Foreign Address        State           PID
  TCP    0.0.0.0:3389           0.0.0.0:0              LISTENING       1234
  TCP    127.0.0.1:8765         0.0.0.0:0              LISTENING       5678
  TCP    192.168.1.5:50000      93.184.216.34:443      ESTABLISHED     999
  TCP    127.0.0.1:11434        127.0.0.1:50001        ESTABLISHED     111
"""
FW_PROFILES = """
Domain Profile Settings:
State                                 ON
Private Profile Settings:
State                                 ON
Public Profile Settings:
State                                 OFF
"""


def fake_runner(outputs):
    def run(argv, capture_output, text, timeout, shell):
        assert shell is False
        key = " ".join(argv)
        for prefix, out in outputs.items():
            if key.startswith(prefix):
                return subprocess.CompletedProcess(argv, 0, stdout=out, stderr="")
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")
    return run


class FirewallGuardTest(unittest.TestCase):
    def test_parse_netstat_exposure_and_external(self):
        ports, external = parse_netstat(NETSTAT_TCP)
        self.assertEqual([p.port for p in ports], [3389, 8765])
        self.assertTrue(ports[0].exposed)
        self.assertFalse(ports[1].exposed)  # HUD loopback 不算暴露
        self.assertEqual(external, 1)

    def test_parse_profiles(self):
        profiles = parse_fw_profiles(FW_PROFILES)
        self.assertEqual(profiles, {"domain": True, "private": True, "public": False})

    def test_windows_check_flags_rdp_and_public_off(self):
        runner = fake_runner({"netsh": FW_PROFILES, "netstat -ano -p TCP": NETSTAT_TCP})
        report = check(runner=runner, system="Windows")
        text = format_report(report, address="你")
        self.assertIn("你", text)
        self.assertIn("RDP", text)
        self.assertIn("public", text)
        self.assertIn("待核准清單", text)
        self.assertIn("未修改任何防火牆規則", text)

    def test_command_failure_degrades_not_claims_safe(self):
        def boom(argv, **kw):
            raise subprocess.TimeoutExpired(argv, kw.get("timeout", 10))
        report = check(runner=boom, system="Windows")
        self.assertTrue(report.errors)
        self.assertNotIn("未發現明顯暴露", " ".join(report.findings))

    def test_non_windows_degrades(self):
        report = check(runner=fake_runner({"ss": "State Recv-Q Send-Q Local Address:Port Peer\nLISTEN 0 4096 127.0.0.1:8765 0.0.0.0:*\n"}),
                       system="Linux")
        self.assertEqual([p.port for p in report.listening], [8765])
        self.assertTrue(any("降級" in e for e in report.errors))

    def test_only_readonly_commands_allowlisted(self):
        joined = " ".join(" ".join(v) for v in READONLY_COMMANDS.values()).lower()
        for forbidden in ("add rule", "delete", "set ", "advfirewall firewall", "netsh interface"):
            self.assertNotIn(forbidden, joined)

    def test_unknown_query_rejected(self):
        from jarvis.firewall_guard import _run_readonly
        with self.assertRaises(ValueError):
            _run_readonly("open_port_3389")

    def test_risky_recommendation_deduped_across_addresses(self):
        # 2026-12-21 實機：NetBIOS 139 綁三個位址，待核准只應列一次
        netstat = """
  TCP    0.0.0.0:445            0.0.0.0:0              LISTENING       4
  TCP    192.168.1.5:139        0.0.0.0:0              LISTENING       4
  TCP    100.64.0.5:139         0.0.0.0:0              LISTENING       4
  TCP    10.0.0.5:139           0.0.0.0:0              LISTENING       4
"""
        runner = fake_runner({"netsh": FW_PROFILES.replace("OFF", "ON"), "netstat -ano -p TCP": netstat})
        report = check(runner=runner, system="Windows")
        self.assertEqual(sum("NetBIOS" in r for r in report.recommendations), 1)
        self.assertEqual(sum("SMB" in r for r in report.recommendations), 1)
        self.assertEqual(sum("NetBIOS" in f for f in report.findings), 3)


if __name__ == "__main__":
    unittest.main()
