import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from spacewar_center import device, report
from spacewar_center.collector import CommandResult, redact_text
from spacewar_center.fixtures import synthetic_snapshot

JOURNAL = """kernel: EXT4-fs error (device sda23): bad block bitmap checksum
kernel: EXT4-fs (sda23): Remounting filesystem read-only
NetworkManager[1]: device (wlan0): Activation: starting connection 'Home network' (uuid)
ModemManager[2]: incoming call, number: '89991234567'
kernel: usb 1-1: new high-speed USB device number 5 using xhci-hcd
"""


def fake_run(args, timeout=0):
    if args[0] == "journalctl":
        return CommandResult(tuple(args), output=JOURNAL, returncode=0)
    return CommandResult(tuple(args), available=False)


class ReportTests(unittest.TestCase):
    def test_report_has_disk_lines_and_no_private_text(self):
        text = report.build_report(synthetic_snapshot(), run=fake_run)
        for heading in ("## Диск: коротко", "## Накопитель", "## Диск: сообщения ядра", "## Ошибки этой загрузки"):
            self.assertIn(heading, text)
        self.assertIn("Remounting filesystem read-only", text)
        self.assertIn("команда недоступна", text)
        for secret in ("Home network", "89991234567", "000000000000000", "70000000000"):
            self.assertNotIn(secret, text)

    def test_limited_journal_is_said_in_topic_sections_too(self):
        def limited(args, timeout=0):
            return CommandResult(tuple(args), error="No journal files were opened due to insufficient permissions.",
                                 returncode=1)
        text = report.build_report(synthetic_snapshot(), run=limited)
        section = text.split("## Журнал модема и звонков\n")[1]
        self.assertTrue(section.startswith("Системный журнал виден не полностью"))

    def test_free_text_redaction_keeps_units_and_usb_numbers(self):
        self.assertNotIn("name@example.org", redact_text("account name@example.org added"))
        for line in ("Started user@1000.service - User Manager", "getty@tty1.service: failed",
                     "usb 1-1: new high-speed USB device number 5"):
            self.assertEqual(redact_text(line), line)


class LeakTests(unittest.TestCase):
    """Cases found in the review of PR 2."""

    def assert_hidden(self, line, *secrets):
        redacted = redact_text(line)
        for secret in secrets:
            self.assertNotIn(secret, redacted, redacted)
        self.assertIn("<скрыто>", redacted)
        return redacted

    def test_ssid_with_an_apostrophe(self):
        self.assert_hidden("Trying to associate (SSID='Stas's Home' freq=5180 MHz)", "Stas", "Home")
        self.assertTrue(self.assert_hidden("SSID='Stas's Home' freq=5180", "s Home").endswith("freq=5180"))
        self.assert_hidden("SSID='Stas' Home'", "Home")
        self.assert_hidden("SSID='Stas's Ho", "Stas", "Ho")
        self.assert_hidden("SSID=Stas Home, id=1", "Home")
        self.assert_hidden("NetworkManager: starting connection 'Stas's Home' (uuid 1)", "Stas", "Home")

    def test_bluetooth_device_name(self):
        for line in ("bluetoothd: Connected device Stas AirPods Pro", "Disconnected device: Stas AirPods Pro",
                     "[NEW] Device AA:BB:CC:DD:EE:FF Stas AirPods Pro"):
            self.assert_hidden(line, "Stas", "AirPods")

    def test_hostname(self):
        for line in ("systemd[1]: Hostname set to <stas-phone>.", "Host name is stas-phone.local.",
                     "set hostname to 'stas-phone' (from system configuration)", "Static hostname: stas-phone"):
            self.assert_hidden(line, "stas-phone")

    def test_phone_numbers_without_a_plus(self):
        for line, secret in (("call from 79161234567", "79161234567"), ("SMS 8 (916) 123-45-67 received", "123-45-67"),
                             ("dial 89161234567", "89161234567"), ("tel 8-916-123-45-67", "123-45-67")):
            self.assert_hidden(line, secret)
        line = "7.2.9-spacewar51101221774 2026-12-23T01:02:03 apt-51515747862 1798015332"
        self.assertEqual(redact_text(line), line)

    def test_credentials_in_addresses(self):
        self.assert_hidden("fetch https://user:pass@host/apt failed", "user:pass", "pass@")
        self.assert_hidden("GET https://host/x?access_token=abc123&page=2", "abc123")
        self.assertIn("page=2", redact_text("GET /x?access_token=abc123&page=2"))
        self.assert_hidden("retry access_token=abc123", "abc123")


class DiskTests(unittest.TestCase):
    def disk(self, mounts, errors="0"):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for path, value in (("proc/mounts", mounts), ("proc/cmdline", "ro spacewar.recovery=r3\n"),
                                ("sys/fs/ext4/sda23/errors_count", errors)):
                (root / path).parent.mkdir(parents=True, exist_ok=True)
                (root / path).write_text(value)
            return device.read_disk(root)

    def test_healthy_root(self):
        state = self.disk("rootfs / rootfs rw 0 0\n/dev/sda23 / ext4 rw,noatime,errors=remount-ro 0 0\n")
        self.assertEqual((state["read_only"], state["errors"], state["boot_check"]), (False, 0, True))

    def test_both_read_only_forms(self):
        for options in ("ro,noatime", "rw,noatime,emergency_ro"):
            state = self.disk(f"/dev/root / ext4 {options} 0 0\n", errors="2")
            self.assertEqual((state["read_only"], state["errors"]), (True, 2))

    def test_nothing_to_read(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertIsNone(device.read_disk(Path(directory))["read_only"])


if __name__ == "__main__":
    unittest.main()
