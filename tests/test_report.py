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
