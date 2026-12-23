"""Synthetic inventory used only by tests and clearly marked as such."""

SYNTHETIC = True
SYNTHETIC_HARDWARE = {
    "synthetic_test_data": True,
    "identity": {"model": "Nothing Phone (1) (synthetic test data)", "board": "Spacewar"},
    "cpu": {"architecture": "aarch64", "cores": 8},
    "gpu": {"commercial_name": "Adreno (synthetic test data)", "driver": "msm", "current_mhz": 315},
    "display": {"connectors": [{"connector": "card0-DSI-1", "status": "connected", "modes": ["1080x2400"]}]},
    "storage": {"devices": [{"block": "sda", "capacity_bytes": 256060514304}]},
    "audio": {"cards": ["0 [synthetic]"]},
}

SYNTHETIC_MODEM = """\
  General  |              path: /org/freedesktop/ModemManager1/Modem/7
  Hardware |      equipment id: 000000000000000
  Numbers  |               own: 70000000000
  Status   |             state: connected
           |       access tech: lte
           |    signal quality: 71% (recent)
  3GPP     |     operator name: Synthetic
"""


def synthetic_snapshot(include_heavy: bool = True) -> dict:
    """The same shape as collector.collect_snapshot()."""
    return {
        "hardware": SYNTHETIC_HARDWARE if include_heavy else None,
        "modem": {"listing": "/org/freedesktop/ModemManager1/Modem/7", "id": "7", "details": SYNTHETIC_MODEM},
        "kernel": "Linux version 7.2.9-synthetic (test)",
        "battery": {"battery.capacity": "87", "battery.status": "Charging", "battery.voltage_now": "4210000",
                    "battery.temp": "314"},
        "memory": {"MemTotal": "8192000 kB", "MemAvailable": "4096000 kB"},
        "usb": {"typec": {"port0": {"data_role": "[host] device", "power_role": "[source] sink", "orientation": "normal"},
                          "port0-partner": {}},
                "devices": "Bus 001 Device 001: ID 1d6b:0002 Linux Foundation 2.0 root hub\n"
                           "Bus 001 Device 002: ID 0000:0001 Synthetic & <test> headset"},
    }
