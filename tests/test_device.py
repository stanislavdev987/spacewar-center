import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from spacewar_center import device
from spacewar_center.collector import Cached, CommandResult

LINK = """Connected to aa:bb:cc:dd:ee:ff (on wlan0)
\tSSID: Home network
\tfreq: 5180
\tsignal: -52 dBm
\ttx bitrate: 433.3 MBit/s VHT-MCS 9
"""


def fake_run(args, timeout=6.0):
    if args[0] == "iw":
        return CommandResult(tuple(args), output=LINK, returncode=0)
    if args[0] == "systemctl":
        states = ["active"] * 5 + ["inactive"] * 3
        return CommandResult(tuple(args), output="\n".join(states), returncode=3)
    output = ("installed\tspacewar-hardware\t0.1.0-1\nconfig-files\tspacewar-old\t1\n"
              "installed\tgnome-shell\t48.4-1\n")
    return CommandResult(tuple(args), output=output, returncode=1)


class DeviceTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def write(self, path, value):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(value)

    def test_reads_a_phone_like_tree(self):
        policy = "sys/devices/system/cpu/cpufreq/policy0"
        self.write(f"{policy}/related_cpus", "0 1 2 3\n")
        self.write(f"{policy}/scaling_cur_freq", "691200\n")
        self.write("sys/class/devfreq/3d00000.gpu/cur_freq", "315000000\n")
        self.write("sys/class/thermal/thermal_zone0/type", "cpu0-thermal\n")
        self.write("sys/class/thermal/thermal_zone0/temp", "46200\n")
        self.write("sys/class/thermal/thermal_zone1/type", "broken\n")
        self.write("sys/class/thermal/thermal_zone1/temp", "-274000\n")
        self.write("sys/class/remoteproc/remoteproc0/firmware", "qcom/sm7325/nothing/spacewar/adsp.mbn\n")
        self.write("sys/class/remoteproc/remoteproc0/state", "running\n")
        self.write("sys/class/video4linux/v4l-subdev0/name", "imx766 3-001a\n")
        self.write("sys/class/video4linux/video0/name", "qcom-venus-decoder\n")
        self.write("sys/class/power_supply/usb/type", "USB\n")
        self.write("sys/class/power_supply/usb/online", "1\n")
        self.write("sys/class/power_supply/usb/usb_type", "Unknown SDP [PD]\n")
        self.write("sys/class/net/wlan0/operstate", "up\n")
        self.write("sys/class/net/wlan0/wireless/link", "1\n")
        self.write("var/lib/spacewar/apt/last", "12 abcdef\n")
        system = device.read_system(self.root, run=fake_run)
        self.assertEqual(system["cpu"][0]["current_khz"], 691200)
        self.assertEqual(system["gpu"]["current_hz"], 315000000)
        self.assertEqual(device.read_thermal(self.root), [("cpu0-thermal", 46.2)])
        self.assertEqual(system["remoteproc"], {"adsp.mbn": "running"})
        self.assertEqual(system["cameras"], ["imx766"])
        self.assertEqual(system["chargers"], [{"type": "USB", "online": True, "usb_type": "PD"}])
        self.assertEqual(system["apt_generation"], "12")
        self.assertEqual(system["services"]["spacewar-voice"], "inactive")
        self.assertEqual(system["packages"], [("gnome-shell", "48.4-1"), ("spacewar-hardware", "0.1.0-1")])
        self.assertEqual(system["wifi"]["signal_dbm"], -52.0)
        for secret in ("Home network", "aa:bb:cc:dd:ee:ff"):
            self.assertNotIn(secret, str(system))

    def test_empty_tree_does_not_raise(self):
        def missing(args, timeout=6.0):
            return CommandResult(tuple(args), available=False)
        system = device.read_system(self.root, run=missing)
        self.assertEqual((system["packages"], system["services"], system["wifi"], system["cpu"]), ([], {}, {}, []))


class CachedTests(unittest.TestCase):
    def test_loads_once_until_it_expires(self):
        calls, now = [], [0.0]
        cached = Cached(lambda: calls.append(1) or len(calls), ttl=10, clock=lambda: now[0])
        cached.get()
        cached.thread.join()
        self.assertEqual(cached.get(), (1, False))
        now[0] = 11.0
        cached.get()
        cached.thread.join()
        self.assertEqual(cached.get(), (2, False))


if __name__ == "__main__":
    unittest.main()
