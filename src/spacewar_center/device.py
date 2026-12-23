"""Read-only facts about a Debian-Spacewar phone, straight from the system.

Everything here comes from sysfs, procfs and unprivileged commands.  Only the
parsed values are kept: network names, addresses and serial numbers are never
put into the result.
"""
from __future__ import annotations

import os
from pathlib import Path
import platform
import re
import shutil
from typing import Any, Callable

from .collector import read_text, run_command

SERVICES = (
    "ModemManager", "NetworkManager", "bluetooth", "rmtfs", "tqftpserv",
    "spacewar-voice", "81voltd", "spacewar-sim-hotswap",
)
PACKAGES = ("spacewar-*", "linux-image-spacewar*", "center-spacewar", "gnome-shell")
CAMERA_SENSOR = re.compile(r"\b(imx\d{3}|s5k\w+|ov\d{4,5}|gc\d{4})", re.I)
REMOTE_PROCESSORS = ("adsp.mbn", "cdsp.mbn", "modem.mbn", "wpss.mbn")

Run = Callable[..., Any]


def _value(path: Path) -> str:
    return read_text(path, 4096).strip().strip("\0")


def _int(path: Path) -> int | None:
    try:
        return int(_value(path))
    except ValueError:
        return None


def _entries(path: Path, pattern: str = "*") -> list[Path]:
    try:
        return sorted(path.glob(pattern), key=lambda item: [
            int(part) if part.isdigit() else part for part in re.split(r"(\d+)", item.name)])
    except OSError:
        return []


def read_disk(root: Path = Path("/")) -> dict[str, Any]:
    """State of the root filesystem.  ext4 goes read-only after an error."""
    disk: dict[str, Any] = {"read_only": None, "errors": None, "last_error": None, "boot_check": None}
    mounts = [line.split() for line in read_text(root / "proc/mounts", 256_000).splitlines()]
    mounts = [row for row in mounts if len(row) >= 4 and row[1] == "/" and row[2] != "rootfs"]
    if mounts:
        source, _point, kind, options = mounts[-1][:4]
        # Newer kernels keep "rw" and add "emergency_ro".
        disk["read_only"] = bool({"ro", "emergency_ro"} & set(options.split(",")))
        if kind == "ext4":
            stats = root / "sys/fs/ext4" / Path(source).name
            if not stats.is_dir():
                # The source may be /dev/root; the phone has one ext4 volume.
                volumes = [item for item in _entries(root / "sys/fs/ext4") if (item / "errors_count").exists()]
                stats = volumes[0] if len(volumes) == 1 else stats
            disk["errors"] = _int(stats / "errors_count")
            disk["last_error"] = _int(stats / "last_error_time") or None
    cmdline = read_text(root / "proc/cmdline", 4096)
    if cmdline:
        # The R3 boot image runs e2fsck before it mounts the root volume.
        disk["boot_check"] = "spacewar.recovery=r3" in cmdline.split()
    return disk


def read_thermal(root: Path = Path("/")) -> list[tuple[str, float]]:
    """Thermal zones as (name, degrees Celsius); impossible readings are dropped."""
    zones = []
    for zone in _entries(root / "sys/class/thermal", "thermal_zone*"):
        value = _int(zone / "temp")
        if value is not None and -30_000 < value < 150_000:
            zones.append((_value(zone / "type") or zone.name, value / 1000))
    return zones


def _cpu(root: Path) -> list[dict[str, Any]]:
    policies = []
    for policy in _entries(root / "sys/devices/system/cpu/cpufreq", "policy*"):
        # cpufreq reports kHz.
        policies.append({
            "cpus": _value(policy / "related_cpus").split(),
            "current_khz": _int(policy / "scaling_cur_freq"),
            "max_khz": _int(policy / "cpuinfo_max_freq"),
            "governor": _value(policy / "scaling_governor"),
        })
    return policies


def _gpu(root: Path) -> dict[str, Any]:
    for node in _entries(root / "sys/class/devfreq"):
        tags = f"{node.name} {read_text(node / 'device/of_node/compatible', 4096)}".lower()
        if "gpu" in tags or "adreno" in tags:
            # devfreq reports Hz.
            return {"current_hz": _int(node / "cur_freq"), "max_hz": _int(node / "max_freq"),
                    "governor": _value(node / "governor")}
    return {}


def _zram(root: Path) -> list[dict[str, Any]]:
    result = []
    for node in _entries(root / "sys/block", "zram*"):
        size = _int(node / "disksize")
        if size:
            active = re.search(r"\[(\S+)\]", _value(node / "comp_algorithm"))
            result.append({"name": node.name, "size": size, "algorithm": active.group(1) if active else ""})
    return result


def _chargers(root: Path) -> list[dict[str, Any]]:
    result = []
    for supply in _entries(root / "sys/class/power_supply"):
        kind = _value(supply / "type")
        if kind and kind not in {"Battery", "UPS"}:
            active = re.search(r"\[(\w+)\]", _value(supply / "usb_type"))
            result.append({"type": kind, "online": _value(supply / "online") == "1",
                           "usb_type": active.group(1) if active else ""})
    return result


def _backlight(root: Path) -> int | None:
    for node in _entries(root / "sys/class/backlight"):
        current, maximum = _int(node / "brightness"), _int(node / "max_brightness")
        if current is not None and maximum:
            return round(current * 100 / maximum)
    return None


def _touch(root: Path) -> list[str]:
    names = (_value(node / "device/name") for node in _entries(root / "sys/class/input", "event*"))
    return [name for name in names if re.search(r"touch|fts|focal", name, re.I)]


def _cameras(root: Path) -> list[str]:
    """Camera sensors the kernel registered.  This is not proof that they work."""
    found = []
    for node in _entries(root / "sys/class/video4linux"):
        match = CAMERA_SENSOR.search(_value(node / "name"))
        if match and match.group(1).lower() not in found:
            found.append(match.group(1).lower())
    return found


def _remote_processors(root: Path) -> dict[str, str]:
    result = {}
    for node in _entries(root / "sys/class/remoteproc", "remoteproc*"):
        firmware = _value(node / "firmware").split("/")[-1]
        if firmware in REMOTE_PROCESSORS:
            result[firmware] = _value(node / "state")
    return result


def _wifi(root: Path, run: Run) -> dict[str, Any]:
    for node in _entries(root / "sys/class/net"):
        if not ((node / "wireless").exists() or (node / "phy80211").exists()):
            continue
        info: dict[str, Any] = {"interface": node.name, "state": _value(node / "operstate")}
        link = run(("iw", "dev", node.name, "link"))
        if link.returncode == 0:
            # Only numbers leave this function: no network name, no address.
            for key, pattern in (("frequency_mhz", r"^\s*freq:\s*(\d+)"),
                                 ("signal_dbm", r"^\s*signal:\s*(-?\d+)\s*dBm"),
                                 ("tx_mbit", r"^\s*tx bitrate:\s*([\d.]+)\s*MBit/s")):
                match = re.search(pattern, link.output, re.M)
                if match:
                    info[key] = float(match.group(1))
        return info
    return {}


def _bluetooth(root: Path) -> dict[str, Any]:
    present = bool(_entries(root / "sys/class/bluetooth", "hci*"))
    blocked = None
    for node in _entries(root / "sys/class/rfkill", "rfkill*"):
        if _value(node / "type") == "bluetooth":
            blocked = _value(node / "soft") == "1" or _value(node / "hard") == "1"
    return {"present": present, "blocked": blocked}


def _services(run: Run) -> dict[str, str]:
    # is-active prints one line per unit and exits non-zero if any is stopped.
    lines = run(("systemctl", "is-active", *(f"{name}.service" for name in SERVICES))).output.split()
    return dict(zip(SERVICES, lines)) if len(lines) == len(SERVICES) else {}


def _packages(run: Run) -> list[tuple[str, str]]:
    # dpkg-query exits non-zero when one pattern matches nothing.
    output = run(("dpkg-query", "-W", "-f=${db:Status-Status}\\t${Package}\\t${Version}\\n", *PACKAGES)).output
    rows = (line.split("\t") for line in output.splitlines())
    return sorted((row[1], row[2]) for row in rows if len(row) == 3 and row[0] == "installed")


def _os_name(root: Path) -> str:
    match = re.search(r'^PRETTY_NAME="?([^"\n]+)', read_text(root / "etc/os-release", 4096), re.M)
    return match.group(1) if match else ""


def read_system(root: Path = Path("/"), run: Run = run_command) -> dict[str, Any]:
    """Collect everything the details page shows beyond the hardware inventory."""
    uptime = _value(root / "proc/uptime").split()
    try:
        disk = shutil.disk_usage(root)
        root_space = {"free": disk.free, "total": disk.total}
    except OSError:
        root_space = {}
    generation = _value(root / "var/lib/spacewar/apt/last").split()
    return {
        "model": _value(root / "sys/firmware/devicetree/base/model"),
        "os": _os_name(root),
        "debian": _value(root / "etc/debian_version"),
        "architecture": platform.machine(),
        "cores": os.cpu_count(),
        "uptime_seconds": float(uptime[0]) if uptime else None,
        "packages": _packages(run),
        "apt_source": (root / "etc/apt/sources.list.d/spacewar.sources").exists(),
        "apt_generation": generation[0] if generation and generation[0].isdigit() else "",
        "cpu": _cpu(root),
        "gpu": _gpu(root),
        "zram": _zram(root),
        "root_space": root_space,
        "chargers": _chargers(root),
        "brightness_percent": _backlight(root),
        "touch": _touch(root),
        "cameras": _cameras(root),
        "remoteproc": _remote_processors(root),
        "wifi": _wifi(root, run),
        "bluetooth": _bluetooth(root),
        "services": _services(run),
    }
