import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from spacewar_center import app, collector


class RegressionTests(unittest.TestCase):
    def test_redacts_mmcli_quoted_values_and_keeps_clock(self):
        value = "own: 79991234567; 'ssid' value 'Home Wi-Fi'; access point 'Office'; SSID 'X Y'; device id 42; fe80::1; 01:02:03"
        redacted = collector.redact_text(value)
        for secret in ("79991234567", "Home Wi-Fi", "Office", "X Y", "fe80::1"):
            self.assertNotIn(secret, redacted)
        self.assertIn("01:02:03", redacted)

    def test_typec_reads_symlinked_port_attributes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            port = root / "port0"
            port.mkdir()
            (port / "data_role").write_text("host\n")
            (port / "power_role").write_text("source\n")
            (port / "orientation").write_text("normal\n")
            self.assertEqual(
                collector._read_typec(root),
                {"port0": {"data_role": "host", "power_role": "source", "orientation": "normal"}},
            )

    def test_journal_filters_full_boot_then_tails_400(self):
        calls = []
        output = "\n".join(f"usb line {index}" for index in range(500))
        def fake(args, timeout=0):
            calls.append((tuple(args), timeout))
            return collector.CommandResult(tuple(args), output=output)
        with patch("spacewar_center.collector.run_command", side_effect=fake):
            result = collector._journal("USB и звук")
        self.assertEqual(calls[0][0], ("journalctl", "-b", "-k", "--no-pager"))
        self.assertEqual(len(result.splitlines()), 400)
        self.assertEqual(result.splitlines()[0], "usb line 100")

    def test_ab_status_uses_120_second_timeout(self):
        source = (Path(__file__).resolve().parents[1] / "src/spacewar_center/app.py").read_text()
        self.assertIn("run_command(AB_COMMAND, timeout=120)", source)

    def test_no_virtual_map_override(self):
        source = (Path(__file__).resolve().parents[1] / "src/spacewar_center/app.py").read_text()
        self.assertNotIn("super().do_map()", source)
        self.assertNotIn("def do_map(", source)
        self.assertNotIn("def do_unmap(", source)

    def test_overview_minimum_sizes_and_preferences_details(self):
        source = (Path(__file__).resolve().parents[1] / "src/spacewar_center/app.py").read_text()
        self.assertIn("set_default_size(540, 1200)", source)
        self.assertIn("set_size_request(360", source)
        self.assertIn("Adw.PreferencesGroup", source)
        self.assertIn("set_subtitle", source)
        self.assertIn("include_heavy=include_heavy", source)
        self.assertIn("redact_text(value or UNAVAILABLE)", source)


if __name__ == "__main__":
    unittest.main()
