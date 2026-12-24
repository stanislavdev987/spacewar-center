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


SYNTHETIC_SYSTEM = {
    "model": "Nothing Phone (1) (synthetic test data)",
    "os": "Debian GNU/Linux 13 (trixie)",
    "debian": "13.2",
    "architecture": "aarch64",
    "cores": 8,
    "uptime_seconds": 93784.0,
    "packages": [("linux-image-spacewar", "7.2.9-1+ci51101221774"), ("spacewar-desktop", "0.1.0-1+ci51101221774"),
                 ("spacewar-hardware", "0.1.0-1+ci51101221774")],
    "apt_source": True,
    "apt_generation": "12",
    "cpu": [{"cpus": ["0", "1", "2", "3"], "current_khz": 691200, "max_khz": 1958400, "governor": "schedutil"},
            {"cpus": ["4", "5", "6"], "current_khz": 1228800, "max_khz": 2400000, "governor": "schedutil"},
            {"cpus": ["7"], "current_khz": 2515200, "max_khz": 2515200, "governor": "schedutil"}],
    "gpu": {"current_hz": 315000000, "max_hz": 900000000, "governor": "simple_ondemand"},
    "zram": [{"name": "zram0", "size": 12 * 2**30, "algorithm": "lz4"}],
    "root_space": {"free": 180 * 2**30, "total": 224 * 2**30},
    "chargers": [{"type": "USB", "online": True, "usb_type": "PD"}],
    "brightness_percent": 60,
    "touch": ["fts_ts (synthetic)"],
    "cameras": [],
    "remoteproc": {"adsp.mbn": "running", "cdsp.mbn": "running", "modem.mbn": "running", "wpss.mbn": "running"},
    "wifi": {"interface": "wlan0", "state": "up", "frequency_mhz": 5180.0, "signal_dbm": -52.0, "tx_mbit": 433.3},
    "bluetooth": {"present": True, "blocked": False},
    "services": {"ModemManager": "active", "NetworkManager": "active", "bluetooth": "active", "rmtfs": "active",
                 "tqftpserv": "active", "spacewar-voice": "inactive", "81voltd": "inactive",
                 "spacewar-sim-hotswap": "active"},
}


def synthetic_snapshot(include_heavy: bool = True) -> dict:
    """The same shape as collector.collect_snapshot()."""
    return {
        "hardware": SYNTHETIC_HARDWARE if include_heavy else None,
        "hardware_loading": False,
        "system": SYNTHETIC_SYSTEM if include_heavy else None,
        "thermal": [("cpu0-thermal", 46.0), ("gpuss0-thermal", 44.5), ("mdmss0-thermal", 41.0),
                    ("pm7325-thermal", 39.0)],
        "disk": {"read_only": False, "errors": 0, "last_error": None, "boot_check": True},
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
