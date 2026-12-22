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


def command_available(program: str) -> bool:
    """Return whether *program* can be executed without invoking a shell."""
    return shutil.which(program) is not None


def run_command(args: Sequence[str], timeout: float = 6.0) -> CommandResult:
    """Run a read-only command safely.

    ``args`` must be an argument sequence.  Shell execution is intentionally not
    used, and stdin is closed so commands cannot wait for an interactive prompt.
    """
    argv = tuple(str(arg) for arg in args)
    if not argv or not argv[0]:
        return CommandResult(argv, error=UNAVAILABLE, available=False)
    if not command_available(argv[0]):
        return CommandResult(argv, error=UNAVAILABLE, available=False)
    try:
        completed = subprocess.run(
            list(argv),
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


def _replace_key_value(text: str) -> str:
    # Delimiters intentionally include common journal/config formats.  Values
    # end at whitespace or a punctuation separator so surrounding diagnostics
    # remain useful.
    sensitive = (
        r"imei|imsi|iccid|msisdn|phone(?:\s*number)?|telephone|mobile\s*number|"
        r"mac(?:\s*address)?|bssid|ip(?:v4|v6)?(?:\s*address)?|serial(?:[_\s]*number)?|"
        r"ssid|essid|wifi(?:\s*name)?|network(?:\s*name)?|token|password|secret|"
        r"authorization|bearer"
    )
    pattern = re.compile(
        rf"(?i)(\b(?:{sensitive})\b\s*(?:[:=]|=>)\s*)(\"[^\"]*\"|'[^']*'|Bearer\s+[^\s,;\]\)]+|[^\s,;\]\)]+)"
    )
    return pattern.sub(r"\1<скрыто>", text)


def redact_text(value: str) -> str:
    """Remove identifiers and network secrets from diagnostics.

    Redaction is intentionally conservative: values are replaced even when a
    caller did not know their exact format.  This function is applied to every
    section immediately before display and save.
    """
    text = _replace_key_value(str(value))
    # Explicit quoted ESSID/Wi-Fi forms not covered by the generic key matcher.
    text = re.sub(r"(?i)(ESSID\s*:\s*)\"[^\"]*\"", r"\1<скрыто>", text)
    text = re.sub(r"(?i)(SSID\s+)(?:\"[^\"]*\"|[^\s]+)", r"\1<скрыто>", text)
    # MAC addresses, including the compact form often used by ModemManager.
    text = re.sub(r"(?i)(?<![0-9a-f])(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}(?![0-9a-f])", "<скрыто>", text)
    text = re.sub(r"(?i)(?<![0-9a-f])(?:[0-9a-f]{4}\.){2}[0-9a-f]{4}(?![0-9a-f])", "<скрыто>", text)
    # IPv4 and ordinary IPv6 literals.  A key/value pass above already catches
    # them when labelled, while these forms protect raw network command output.
    text = re.sub(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])", "<скрыто>", text)
    text = re.sub(r"(?<![0-9A-Fa-f:])(?:[0-9A-Fa-f]{1,4}:){2,7}[0-9A-Fa-f]{1,4}(?![0-9A-Fa-f:])", "<скрыто>", text)
    # Long numeric identifiers cover IMEI/IMSI/ICCID in unlabelled output;
    # ordinary counters and timestamps are shorter and remain visible.
    text = re.sub(r"(?<!\d)\d{14,20}(?!\d)", "<скрыто>", text)
    # Phone-number forms that include separators and a leading plus.
    text = re.sub(r"(?<!\w)\+\d[\d ()-]{7,}\d(?!\w)", "<скрыто>", text)
    # Bearer credentials and JWT-like opaque tokens, even when not key=value.
    text = re.sub(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+", "Bearer <скрыто>", text)
    text = re.sub(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}\b", "<скрыто>", text)
    return text


def _safe_json(text: str) -> Any:
    try:
        return json.loads(text)
    except (TypeError, json.JSONDecodeError):
        return None


def collect_hardware(timeout: float = 8.0) -> Any:
    """Read the vendor-neutral inventory utility, without private mode."""
    result = run_command(("spacewar-hardware", "--json"), timeout=timeout)
    if result.returncode not in (0, None):
        return None
    return _safe_json(result.output)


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


def _read_typec() -> str:
    root = Path("/sys/class/typec")
    if not root.exists():
        return UNAVAILABLE
    rows: list[str] = []
    try:
        paths = sorted(path for path in root.rglob("*") if path.is_file())
    except OSError:
        return UNAVAILABLE
    for path in paths[:300]:
        value = read_text(path, 4096).strip()
        if value:
            rows.append(f"{path.relative_to(root)}: {value}")
    return "\n".join(rows) if rows else UNAVAILABLE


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
        for key in ("status", "capacity", "voltage_now", "current_now", "power_now", "temp", "technology", "cycle_count"):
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


def collect_snapshot() -> dict[str, Any]:
    hardware = collect_hardware()
    modem = collect_modem()
    return {
        "hardware": hardware,
        "modem": modem,
        "kernel": read_text("/proc/version", 4096).strip() or UNAVAILABLE,
        "battery": _read_battery(),
        "memory": _read_memory(),
    }


def _journal(topic: str) -> str:
    result = run_command(("journalctl", "-b", "--no-pager", "-n", "400"), timeout=10.0)
    if not result.output.strip():
        return result.text
    keywords = {
        "USB и звук": ("usb", "typec", "xhci", "alsa", "pipewire", "snd", "audio"),
        "Модем и звонки": ("modem", "mmcli", "qmi", "wwan", "sim", "voice", "ims"),
        "Загрузка": ("boot", "systemd", "spacewar", "kernel", "slot", "initramfs"),
        "Всё": (),
    }[topic]
    if not keywords:
        return result.output
    lines = [line for line in result.output.splitlines() if any(word in line.lower() for word in keywords)]
    return "\n".join(lines) if lines else UNAVAILABLE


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
        add("USB-C (/sys/class/typec)", _read_typec())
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


def display_value(value: Any) -> str:
    if value is None or value == "":
        return UNAVAILABLE
    if isinstance(value, (dict, list, tuple)):
        return "; ".join(f"{key}: {display_value(item)}" for key, item in flatten(value))
    return str(value)
