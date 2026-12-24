"""Read-only data collection for Spacewar Центр.

Every external command is executed with an argument vector (never a shell), and
all failures are represented as unavailable data.  This module deliberately
keeps the hardware utility output unmodified in memory, but diagnostics are
redacted before they are displayed or written to disk.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import threading
import time
from typing import Any, Callable, Iterable, Mapping, Sequence

try:
    from gi.repository import GLib
except Exception:  # Tests can run without GTK installed.
    GLib = None  # type: ignore[assignment]

UNAVAILABLE = "нет данных"
AB_COMMAND: tuple[str, ...] = ("pkexec", "/usr/sbin/spacewar-boot", "status")


@dataclass(frozen=True)
class CommandResult:
    command: tuple[str, ...]
    output: str = ""
    error: str = ""
    returncode: int | None = None
    timed_out: bool = False
    available: bool = True

    @property
    def text(self) -> str:
        # Non-zero exits usually mean a missing permission, service, or device;
        # expose the stable user-facing marker rather than private stderr.
        if self.returncode not in (0, None):
            return UNAVAILABLE
        if self.output.strip():
            return self.output.strip()
        return UNAVAILABLE


# Debian keeps tools such as iw here, outside an ordinary user's PATH.
SBIN = "/usr/sbin:/sbin"


def find_program(program: str) -> str | None:
    return shutil.which(program) or shutil.which(program, path=SBIN)


def command_available(program: str) -> bool:
    """Return whether *program* can be executed without invoking a shell."""
    return find_program(program) is not None


def run_command(args: Sequence[str], timeout: float = 6.0) -> CommandResult:
    """Run a read-only command safely.

    ``args`` must be an argument sequence.  Shell execution is intentionally not
    used, and stdin is closed so commands cannot wait for an interactive prompt.
    """
    argv = tuple(str(arg) for arg in args)
    if not argv or not argv[0]:
        return CommandResult(argv, error=UNAVAILABLE, available=False)
    program = find_program(argv[0])
    if program is None:
        return CommandResult(argv, error=UNAVAILABLE, available=False)
    try:
        completed = subprocess.run(
            [program, *argv[1:]],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=max(0.1, float(timeout)),
            shell=False,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return CommandResult(argv, error=UNAVAILABLE, timed_out=True, available=False)
    except (OSError, subprocess.SubprocessError):
        return CommandResult(argv, error=UNAVAILABLE, available=False)
    return CommandResult(
        argv,
        output=completed.stdout,
        error=completed.stderr,
        returncode=completed.returncode,
        available=True,
    )


def run_in_background(
    args: Sequence[str],
    callback: Callable[[CommandResult], None],
    timeout: float = 6.0,
) -> threading.Thread:
    """Execute a command off the GTK main loop and dispatch its result."""
    def worker() -> None:
        result = run_command(args, timeout=timeout)
        if GLib is not None:
            GLib.idle_add(callback, result)
        else:
            callback(result)

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    return thread


def read_text(path: str | Path, limit: int = 256_000) -> str:
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as stream:
            return stream.read(limit)
    except (OSError, ValueError):
        return ""


# A quoted value may itself hold quotes ('Stas's Home'), so it ends at the last
# quote that is not followed by a letter; an unclosed one runs to the line's end.
_QUOTED = r"""'[^\n]*'(?!\w)|"[^\n]*"(?!\w)|['"][^\n]*"""


def _replace_key_value(text: str) -> str:
    """Replace labelled private values while preserving labels."""
    sensitive = (
        r"imei|imsi|iccid|msisdn|phone(?:\s*number)?|telephone|mobile\s*number|"
        r"mac(?:\s*address)?|bssid|ip(?:v4|v6)?(?:\s*address)?|serial(?:[_\s]*number)?|"
        r"(?:[a-z]+_)?(?:token|password|secret|api_?key)|authorization|bearer|own"
    )
    pattern = re.compile(
        rf"(?i)(\b(?:{sensitive})\b[\"']?\s*(?:[:=]|=>)\s*)"
        rf"(?!<скрыто>)({_QUOTED}|Bearer\s+[^\s,;\]\)]+|[^\s,;\]\)]+)"
    )
    return pattern.sub(r"\1<скрыто>", text)


def _replace_names(text: str) -> str:
    """Hide network, device and host names, which may contain spaces."""
    rules = (
        # SSID and access points: quoted, or everything up to a comma.
        rf"(?i)((?<!\w)['\"]?(?:e?ssid|access[ \t]+point)['\"]?(?:[ \t]+value)?(?:[ \t]*(?:=>|[:=])[ \t]*|[ \t]+))"
        rf"({_QUOTED}|[^,;\n]+)",
        rf"(?i)(\b(?:wi-?fi(?:[ \t]*name)?|network(?:[ \t]*name)?|device[ \t]+name)[ \t]*(?:=>|[:=])[ \t]*)"
        rf"({_QUOTED}|[^,;\n]+)",
        # NetworkManager quotes connection names.
        rf"(?i)(\b(?:connection|policy:[ \t]*set|\bname=)[ \t]*)({_QUOTED})",
        r"(system-connections/)([^\n]*?(?=\.nmconnection))",
        # Bluetooth: "Connected device Stas AirPods Pro".
        r"(?i)(\b(?:connected|disconnected|paired)[ \t]+device\b:?[ \t]+)([^\n]+)",
        r"(?i)(\bhost[ \t]?name\b(?:[ \t]+(?:set|changed|updated))?(?:[ \t]+(?:to|is|from)\b|[ \t]*[:=])[ \t]*)([^\n]+)",
    )
    for rule in rules:
        text = re.sub(rule, r"\1<скрыто>", text)
    return text


def redact_text(value: str) -> str:
    """Remove identifiers from both displayed diagnostics and saved logs."""
    text = str(value)
    # Credentials inside addresses: https://user:pass@host and ?access_token=...
    text = re.sub(r"(?i)\b([a-z][a-z0-9+.-]*://)[^\s'\"/]+@", r"\1<скрыто>@", text)
    text = re.sub(r"(?i)([?&#][\w.-]*(?:token|key|secret|password|passwd|pwd|auth|signature|sig|code|session)[\w.-]*=)"
                  r"[^&\s'\"#]+", r"\1<скрыто>", text)
    text = _replace_key_value(_replace_names(text))
    text = re.sub(
        r"(?i)(device\s+id(?:\s*[:=]\s*|\s+))([^\s,;\]\)]+)",
        r"\1<скрыто>",
        text,
    )
    # MAC addresses, including compact output from ModemManager.
    text = re.sub(r"(?i)(?<![0-9a-f])(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}(?![0-9a-f])", "<скрыто>", text)
    text = re.sub(r"(?i)(?<![0-9a-f])(?:[0-9a-f]{4}\.){2}[0-9a-f]{4}(?![0-9a-f])", "<скрыто>", text)
    # IPv4 and IPv6 literals. Require at least four IPv6 groups so 01:02:03 remains.
    text = re.sub(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])", "<скрыто>", text)
    text = re.sub(r"(?i)(?<![0-9a-f])(?:[0-9a-f]{1,4}:){1,7}:[0-9a-f:]*(?![0-9a-f])", "<скрыто>", text)
    text = re.sub(r"(?i)(?<![0-9a-f])(?:[0-9a-f]{1,4}:){3,7}[0-9a-f]{1,4}(?![0-9a-f])", "<скрыто>", text)
    # The same addresses in the underscore form of PipeWire and BlueZ names.
    text = re.sub(r"(?i)(?<![0-9a-f])(?:[0-9a-f]{2}_){5}[0-9a-f]{2}(?![0-9a-f])", "<скрыто>", text)
    text = re.sub(r"(\bDevice[ \t]+<скрыто>[ \t]+)[^\n]+", r"\1<скрыто>", text)
    # Russian numbers without "+": 79161234567, 8 (916) 123-45-67.
    text = re.sub(r"(?<![\w.])[78][ -]?\(?\d{3}\)?[ -]?\d{3}[ -]?\d{2}[ -]?\d{2}(?!\w)", "<скрыто>", text)
    # Long numeric identifiers cover IMEI/IMSI/ICCID; own: handles shorter numbers.
    text = re.sub(r"(?<!\d)\d{14,20}(?!\d)", "<скрыто>", text)
    text = re.sub(r"(?<!\w)\+\d[\d ()-]{7,}\d(?!\w)", "<скрыто>", text)
    text = re.sub(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+", "Bearer <скрыто>", text)
    text = re.sub(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}\b", "<скрыто>", text)
    text = re.sub(r"(?i)(\b(?:number\b\W{0,3}|tel:))\+?\d{7,}", r"\1<скрыто>", text)
    # E-mail addresses, but not systemd units such as user@1000.service.
    text = re.sub(r"[\w.+-]+@[A-Za-z][\w-]*(?:\.[\w-]+)*\.(?!(?:service|socket|slice|scope|timer|mount|target|device|path)\b)"
                  r"[A-Za-z]{2,}\b", "<скрыто>", text)
    return text


def _safe_json(text: str) -> Any:
    try:
        return json.loads(text)
    except (TypeError, json.JSONDecodeError):
        return None


def collect_hardware(timeout: float = 40.0) -> Any:
    """Read the vendor-neutral inventory utility, without private mode."""
    result = run_command(("spacewar-hardware", "--json"), timeout=timeout)
    if result.returncode not in (0, None):
        return None
    return _safe_json(result.output)


class Cached:
    """Load a slow value in the background and keep it for a while."""

    def __init__(self, load: Callable[[], Any], ttl: float = 300.0, retry: float = 30.0,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._load, self._ttl, self._retry, self._clock = load, ttl, retry, clock
        self._lock = threading.Lock()
        self._value: Any = None
        self._stamp: float | None = None
        self.thread: threading.Thread | None = None

    def get(self) -> tuple[Any, bool]:
        """Return (last value, whether a first load is still running)."""
        with self._lock:
            running = self.thread is not None and self.thread.is_alive()
            keep = self._ttl if self._value is not None else self._retry
            if not running and (self._stamp is None or self._clock() - self._stamp > keep):
                self.thread = threading.Thread(target=self._work, daemon=True)
                self.thread.start()
                running = True
            return self._value, running and self._value is None

    def _work(self) -> None:
        try:
            value = self._load()
        except Exception:
            value = None
        with self._lock:
            self._value = value if value is not None else self._value
            self._stamp = self._clock()


def _modem_id(listing: str) -> str | None:
    ids = re.findall(r"/org/freedesktop/ModemManager1/Modem/(\d+)", listing)
    if not ids:
        ids = re.findall(r"\bModem/(\d+)\b", listing)
    return sorted(set(ids), key=lambda item: int(item))[0] if ids else None


def collect_modem(timeout: float = 8.0) -> dict[str, Any] | None:
    """Query ModemManager, discovering the modem index rather than assuming 0."""
    listing = run_command(("mmcli", "-L"), timeout=timeout)
    if listing.returncode not in (0, None):
        return None
    modem_id = _modem_id(listing.output)
    if modem_id is None:
        return {"listing": listing.output.strip(), "id": None, "details": None}
    details = run_command(("mmcli", "-m", modem_id), timeout=timeout)
    return {
        "listing": listing.output.strip(),
        "id": modem_id,
        "details": details.text if details.available else None,
    }


def _read_typec(root: str | Path = "/sys/class/typec") -> dict[str, dict[str, str]] | str:
    """Read role attributes directly from every Type-C port symlink."""
    base = Path(root)
    if not base.exists():
        return UNAVAILABLE
    rows: dict[str, dict[str, str]] = {}
    try:
        entries = sorted(base.iterdir(), key=lambda item: item.name)
    except OSError:
        return UNAVAILABLE
    for port in entries:
        if not (port.is_dir() or port.is_symlink()):
            continue
        values: dict[str, str] = {}
        for attribute in ("data_role", "power_role", "orientation"):
            value = read_text(port / attribute, 4096).strip()
            if value:
                values[attribute] = value
        if values:
            rows[port.name] = values
    return rows or UNAVAILABLE


def _typec_text() -> str:
    ports = _read_typec()
    if isinstance(ports, str):
        return ports
    return "\n".join(f"{name}/{key}: {value}" for name, values in ports.items() for key, value in values.items())


def _read_usb() -> dict[str, Any]:
    """Collect a compact USB role/device summary for the overview."""
    devices = run_command(("lsusb",), timeout=6.0)
    return {"typec": _read_typec(), "devices": devices.text if devices.available else UNAVAILABLE}


def _read_battery() -> dict[str, str]:
    values: dict[str, str] = {}
    root = Path("/sys/class/power_supply")
    if not root.exists():
        return values
    try:
        batteries = sorted(path for path in root.iterdir() if path.is_dir())
    except OSError:
        return values
    for battery in batteries:
        kind = read_text(battery / "type", 128).strip()
        if kind and kind.upper() not in {"BATTERY", "UPS"}:
            continue
        for key in ("status", "capacity", "voltage_now", "current_now", "power_now", "temp", "technology",
                    "cycle_count", "health", "charge_full", "charge_full_design", "energy_full", "energy_full_design"):
            value = read_text(battery / key, 128).strip()
            if value:
                values[f"{battery.name}.{key}"] = value
    return values


def _read_memory() -> dict[str, str]:
    result: dict[str, str] = {}
    for line in read_text("/proc/meminfo", 32_000).splitlines():
        if ":" in line:
            key, value = line.split(":", 1)
            if key in {"MemTotal", "MemAvailable", "MemFree", "SwapTotal", "SwapFree", "Zram"}:
                result[key] = value.strip()
    return result


_HARDWARE = Cached(collect_hardware)


def wait_for_hardware(timeout: float = 45.0) -> None:
    thread = _HARDWARE.thread
    if thread is not None:
        thread.join(timeout)


def collect_snapshot(include_heavy: bool = True) -> dict[str, Any]:
    """Collect standard interfaces; heavy inventory is opt-in for the Details tab."""
    if os.environ.get("SPACEWAR_CENTER_FIXTURE") == "1":
        from .fixtures import synthetic_snapshot
        return synthetic_snapshot(include_heavy)
    from .device import read_disk, read_system, read_thermal
    hardware, loading = _HARDWARE.get() if include_heavy else (None, False)
    modem = collect_modem()
    return {
        "hardware": hardware,
        "hardware_loading": loading,
        "system": read_system() if include_heavy else None,
        "thermal": read_thermal(),
        "disk": read_disk(),
        "modem": modem,
        "kernel": read_text("/proc/version", 4096).strip() or UNAVAILABLE,
        "battery": _read_battery(),
        "memory": _read_memory(),
        "usb": _read_usb(),
    }


def _journal(topic: str) -> str:
    """Read the whole current boot, filter it, then keep the last 400 lines."""
    args: tuple[str, ...] = ("journalctl", "-b", "-k", "--no-pager") if topic == "USB и звук" else ("journalctl", "-b", "--no-pager")
    result = run_command(args, timeout=120.0)
    if not result.output.strip():
        return result.text
    keywords = {
        "USB и звук": ("usb", "typec", "xhci", "alsa", "pipewire", "snd", "audio"),
        "Модем и звонки": ("modem", "mmcli", "qmi", "wwan", "sim", "voice", "ims"),
        "Загрузка": ("boot", "systemd", "spacewar", "kernel", "slot", "initramfs"),
        "Всё": (),
    }[topic]
    lines = result.output.splitlines()
    if keywords:
        lines = [line for line in lines if any(word in line.lower() for word in keywords)]
    return "\n".join(lines[-400:]) if lines else UNAVAILABLE


def diagnostic_sections(topic: str) -> list[tuple[str, str]]:
    """Collect selected diagnostics.  Every item is read-only and redacted."""
    allowed = {"USB и звук", "Модем и звонки", "Загрузка", "Всё"}
    if topic not in allowed:
        topic = "Всё"
    sections: list[tuple[str, str]] = []
    def add(title: str, value: str) -> None:
        sections.append((title, redact_text(value or UNAVAILABLE)))

    if topic in {"USB и звук", "Всё"}:
        add("USB (lsusb)", run_command(("lsusb",), timeout=6).text)
        add("USB-C (/sys/class/typec)", _typec_text())
        add("ALSA (/proc/asound/cards)", read_text("/proc/asound/cards", 32_000) or UNAVAILABLE)
    if topic in {"Модем и звонки", "Всё"}:
        modem = collect_modem()
        if modem is None:
            add("ModemManager", UNAVAILABLE)
        else:
            add("ModemManager (mmcli -L)", str(modem.get("listing") or UNAVAILABLE))
            add(f"ModemManager (модем {modem.get('id') or UNAVAILABLE})", str(modem.get("details") or UNAVAILABLE))
    if topic in {"Загрузка", "Всё"}:
        add("Журнал загрузки (journalctl -b)", _journal("Загрузка"))
    if topic == "USB и звук":
        add("Журнал USB и звука (journalctl -b)", _journal(topic))
    elif topic == "Модем и звонки":
        add("Журнал модема и звонков (journalctl -b)", _journal(topic))
    elif topic == "Всё":
        add("Журнал USB и звука (journalctl -b)", _journal("USB и звук"))
        add("Журнал модема и звонков (journalctl -b)", _journal("Модем и звонки"))
    return sections


def format_diagnostics(topic: str, sections: Iterable[tuple[str, str]] | None = None) -> str:
    generated = datetime.now().astimezone().isoformat(timespec="seconds")
    lines = ["Spacewar Центр — диагностический лог", f"Тема: {topic}", f"Время: {generated}", ""]
    for title, value in sections if sections is not None else diagnostic_sections(topic):
        lines.extend((f"## {title}", value or UNAVAILABLE, ""))
    return redact_text("\n".join(lines))


def save_log(text: str, directory: str | Path | None = None) -> Path:
    """Save a redacted diagnostic log with owner-only permissions (0600)."""
    base = Path(directory).expanduser() if directory is not None else Path.home() / "Documents"
    try:
        base.mkdir(mode=0o700, parents=True, exist_ok=True)
    except OSError:
        base = Path.home()
    name = datetime.now().strftime("spacewar-center-%Y%m%d-%H%M%S.log")
    target = base / name
    data = redact_text(text).encode("utf-8", errors="replace")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    try:
        fd = os.open(target, flags, 0o600)
    except FileExistsError:
        target = base / f"spacewar-center-{datetime.now().strftime('%Y%m%d-%H%M%S-%f')}.log"
        fd = os.open(target, flags, 0o600)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
    except Exception:
        try:
            os.close(fd)
        except OSError:
            pass
        raise
    return target


def flatten(value: Any, prefix: str = "") -> list[tuple[str, str]]:
    """Flatten JSON-like inventory into readable detail rows."""
    rows: list[tuple[str, str]] = []
    if isinstance(value, Mapping):
        for key, child in value.items():
            label = f"{prefix}.{key}" if prefix else str(key)
            rows.extend(flatten(child, label))
    elif isinstance(value, (list, tuple)):
        if not value:
            rows.append((prefix, UNAVAILABLE))
        else:
            for index, child in enumerate(value):
                rows.extend(flatten(child, f"{prefix}[{index}]"))
    else:
        rows.append((prefix, str(value) if value not in (None, "") else UNAVAILABLE))
    return rows

