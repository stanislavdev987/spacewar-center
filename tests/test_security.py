import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from spacewar_center.collector import AB_COMMAND, format_diagnostics, redact_text, save_log
from spacewar_center.fixtures import SYNTHETIC, SYNTHETIC_HARDWARE


class SecurityTests(unittest.TestCase):
    def test_all_sensitive_kinds_are_redacted(self):
        secrets = {
            "imei": "IMEI=490154203237518",
            "imsi": "IMSI: 250991234567890",
            "iccid": "ICCID=8937012345678901234",
            "phone": "phone=+79991234567",
            "mac": "MAC=AA:BB:CC:DD:EE:FF",
            "ip": "IP=192.0.2.44",
            "serial": "serial_number=SN-PRIVATE-001",
            "wifi": 'SSID="Home Wi-Fi"',
            "token": "token=eyJhbGciOiJIUzI1NiJ9.abc12345.xyz67890",
            "bearer": "Authorization: Bearer opaque-token-value",
        }
        redacted = redact_text("\n".join(secrets.values()))
        for name, value in secrets.items():
            secret = value.split("=", 1)[-1] if "=" in value else value.split(":", 1)[-1]
            self.assertNotIn(secret.strip().strip('"'), redacted, name)
        self.assertNotIn("Home Wi-Fi", redacted)
        self.assertNotIn("opaque-token-value", redacted)
        self.assertGreaterEqual(redacted.count("<скрыто>"), len(secrets))

    def test_redaction_is_applied_to_formatted_log(self):
        text = format_diagnostics("Всё", [("synthetic", "IMEI: 123456789012345")])
        self.assertNotIn("123456789012345", text)
        self.assertIn("synthetic", text)

    def test_saved_file_is_owner_only(self):
        with tempfile.TemporaryDirectory() as directory:
            path = save_log("IMEI=123456789012345\nvisible", directory)
            mode = stat.S_IMODE(path.stat().st_mode)
            self.assertEqual(mode, 0o600)
            self.assertNotIn("123456789012345", path.read_text())

    def test_synthetic_fixture_is_explicitly_marked(self):
        self.assertTrue(SYNTHETIC)
        self.assertTrue(SYNTHETIC_HARDWARE["synthetic_test_data"])
        self.assertIn("synthetic", str(SYNTHETIC_HARDWARE).lower())

    def test_ab_command_is_exact_and_manual(self):
        self.assertEqual(AB_COMMAND, ("pkexec", "/usr/sbin/spacewar-boot", "status"))
        source = Path(__file__).resolve().parents[1] / "src/spacewar_center"
        text = "\n".join(path.read_text() for path in source.glob("*.py"))
        self.assertNotIn("--private", text)
        self.assertNotIn("shell=True", text)


if __name__ == "__main__":
    unittest.main()
