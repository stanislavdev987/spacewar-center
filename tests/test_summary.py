import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from spacewar_center import summary
from spacewar_center.collector import redact_text
from spacewar_center.fixtures import synthetic_snapshot


def modem(*lines):
    return {"modem": {"id": "3", "details": "\n".join(f"  Status | {line}" for line in lines)}}


class SummaryTests(unittest.TestCase):
    def test_cards(self):
        cards = {name: summarize(synthetic_snapshot()) for name, summarize in summary.CARDS.items()}
        self.assertEqual(cards, {
            "kernel": ("7.2.9-synthetic", summary.OK), "battery": ("87%, заряжается", summary.OK),
            "modem": ("Synthetic, LTE, сигнал 71%", summary.OK), "usb": ("устройств: 1", summary.OK),
            "memory": ("3,9 ГиБ из 7,8 ГиБ", summary.OK)})

    def test_empty_snapshot_is_unknown_everywhere(self):
        for summarize in summary.CARDS.values():
            self.assertEqual(summarize({}), (summary.UNAVAILABLE, summary.UNKNOWN))
        self.assertTrue(summary.details({}))

    def test_modem_problems_are_warnings(self):
        self.assertEqual(summary.modem(modem("state: failed", "failed reason: sim-missing")),
                         ("ошибка: нет SIM-карты", summary.WARN))
        self.assertEqual(summary.modem(modem("state: disabled")), ("выключен", summary.WARN))
        self.assertEqual(summary.modem({"modem": {"id": None}}), ("модем не найден", summary.WARN))

    def test_colored_mmcli_state(self):
        self.assertEqual(summary.modem(modem("state: \x1b[32mregistered\x1b[0m")), ("в сети", summary.OK))

    def test_root_hubs_are_not_devices(self):
        snapshot = {"usb": {"typec": {"port0": {"data_role": "[host] device"}},
                            "devices": "Bus 001 Device 001: ID 1d6b:0002 Linux Foundation 2.0 root hub"}}
        self.assertEqual(summary.usb(snapshot), ("режим host, устройств нет", summary.OK))

    def test_low_battery_is_a_warning(self):
        self.assertEqual(summary.battery({"battery": {"b.capacity": "7", "b.status": "Discharging"}}),
                         ("7%, разряжается", summary.WARN))

    def test_details_do_not_show_identifiers(self):
        text = redact_text(str(summary.details(synthetic_snapshot())))
        self.assertNotIn("000000000000000", text)
        self.assertNotIn("70000000000", text)


class RedactionTests(unittest.TestCase):
    def test_whole_ipv6_is_hidden_and_time_is_kept(self):
        for address in ("fe80::1a2b:3c4d:5e6f:7788", "2a00:1370::1", "2a00:1370:8186:1:2:3:4:5", "fe80::"):
            self.assertEqual(redact_text(f"on {address} end"), "on <скрыто> end")
        line = "2026-12-23T01:02:03+03:00 usb 1-1: ID 1234:5678 7.2.9-spacewar51101221774"
        self.assertEqual(redact_text(line), line)


if __name__ == "__main__":
    unittest.main()
