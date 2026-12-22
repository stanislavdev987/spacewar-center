import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from spacewar_center.collector import CommandResult, _modem_id, collect_modem, flatten, run_command


class CollectorTests(unittest.TestCase):
    def test_modem_index_is_discovered_not_assumed(self):
        listing = "Found 1 modems:\n /org/freedesktop/ModemManager1/Modem/7 [Qualcomm] modem"
        self.assertEqual(_modem_id(listing), "7")

    def test_modem_query_uses_discovered_index(self):
        calls = []
        def fake(args, timeout=8.0):
            calls.append(tuple(args))
            if tuple(args) == ("mmcli", "-L"):
                return CommandResult(tuple(args), output="/org/freedesktop/ModemManager1/Modem/12")
            return CommandResult(tuple(args), output="details")
        with patch("spacewar_center.collector.run_command", side_effect=fake):
            modem = collect_modem()
        self.assertEqual(calls, [("mmcli", "-L"), ("mmcli", "-m", "12")])
        self.assertEqual(modem["id"], "12")

    def test_missing_command_does_not_raise(self):
        result = run_command(("definitely-not-installed-spacewar",), timeout=0.1)
        self.assertFalse(result.available)
        self.assertIn("нет данных", result.text)

    def test_flatten_handles_nested_inventory(self):
        rows = flatten({"cpu": {"cores": 8}, "empty": None})
        self.assertIn(("cpu.cores", "8"), rows)
        self.assertIn(("empty", "нет данных"), rows)


if __name__ == "__main__":
    unittest.main()
