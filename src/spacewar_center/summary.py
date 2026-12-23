"""Turn raw snapshots into short Russian text.  No GTK, no I/O."""
from __future__ import annotations

import re
from typing import Any

from .collector import UNAVAILABLE

OK, WARN, UNKNOWN = "в порядке", "внимание", "нет данных"
Row = tuple[str, str]

BATTERY = {"charging": "заряжается", "discharging": "разряжается", "full": "заряжена",
           "not charging": "не заряжается"}
MODEM = {"connected": "подключён", "registered": "в сети", "enabled": "ищет сеть",
         "searching": "ищет сеть", "connecting": "подключается", "disabled": "выключен",
         "failed": "ошибка", "locked": "заблокирован"}
REASON = {"sim-missing": "нет SIM-карты", "sim-error": "ошибка SIM-карты"}
ROLE = {"host": "к телефону подключают устройства", "device": "телефон подключён к компьютеру",
        "source": "отдаёт питание", "sink": "получает питание"}


def _number(value: Any) -> int | None:
    match = re.match(r"\s*(-?\d+)", str(value or ""))
    return int(match.group(1)) if match else None


def _gib(size: Any) -> str:
    return f"{size / 2**30:.1f} ГиБ".replace(".", ",") if isinstance(size, (int, float)) else UNAVAILABLE


def _text(value: Any) -> str:
    if value is None or value == "" or value == [] or value == {}:
        return UNAVAILABLE
    if isinstance(value, bool):
        return "да" if value else "нет"
    if isinstance(value, (list, tuple)):
        return ", ".join(_text(item) for item in value)
    return str(value)


def kernel(snapshot: dict[str, Any]) -> Row:
    release = re.search(r"Linux version (\S+)", str(snapshot.get("kernel") or ""))
    return (release.group(1), OK) if release else (UNAVAILABLE, UNKNOWN)


def battery(snapshot: dict[str, Any]) -> Row:
    values = {str(key).split(".")[-1]: value for key, value in (snapshot.get("battery") or {}).items()}
    level = _number(values.get("capacity"))
    if level is None:
        return UNAVAILABLE, UNKNOWN
    state = str(values.get("status") or "").lower()
    return f"{level}%, {BATTERY.get(state, state or UNAVAILABLE)}", OK if level > 15 or state == "charging" else WARN


def parse_modem(details: Any) -> dict[str, str]:
    """Read the ``mmcli -m`` table: ``Section | key: value``."""
    result: dict[str, str] = {}
    for line in re.sub(r"\x1b\[[0-9;]*m", "", str(details or "")).splitlines():
        match = re.match(r"[^|]*\|\s*([a-z0-9 ]+?):\s*(.+?)\s*$", line, re.I)
        if match:
            result.setdefault(match.group(1).lower(), match.group(2).strip("'"))
    return result


def modem(snapshot: dict[str, Any]) -> Row:
    raw = snapshot.get("modem")
    if not isinstance(raw, dict):
        return UNAVAILABLE, UNKNOWN
    if not raw.get("id"):
        return "модем не найден", WARN
    values = parse_modem(raw.get("details"))
    state = values.get("state", "").lower()
    if not state:
        return UNAVAILABLE, UNKNOWN
    if state not in {"connected", "registered"}:
        reason = values.get("failed reason", "")
        return MODEM.get(state, state) + (f": {REASON.get(reason, reason)}" if reason else ""), WARN
    signal = _number(values.get("signal quality"))
    parts = [values.get("operator name"), values.get("access tech", "").upper(),
             f"сигнал {signal}%" if signal is not None else None]
    return ", ".join(part for part in parts if part) or MODEM[state], OK


def _role(value: Any) -> str:
    """sysfs marks the active role with brackets: ``[host] device``."""
    active = re.search(r"\[(\w+)\]", str(value or ""))
    return active.group(1) if active else str(value or "").strip()


def usb_ports(snapshot: dict[str, Any]) -> dict[str, dict[str, Any]]:
    ports = (snapshot.get("usb") or {}).get("typec")
    return {name: values for name, values in ports.items() if "data_role" in values} if isinstance(ports, dict) else {}


def usb_devices(snapshot: dict[str, Any]) -> list[str]:
    """Connected devices without the root hubs that are always there."""
    lines = str((snapshot.get("usb") or {}).get("devices") or "").splitlines()
    return [line.split("ID ", 1)[-1] for line in lines if "ID " in line and "1d6b:" not in line]


def usb(snapshot: dict[str, Any]) -> Row:
    ports, devices = usb_ports(snapshot), usb_devices(snapshot)
    if not ports and not devices:
        return UNAVAILABLE, UNKNOWN
    role = _role(next(iter(ports.values()), {}).get("data_role"))
    if devices:
        return f"устройств: {len(devices)}", OK
    return ("режим host, устройств нет" if role == "host" else "ничего не подключено"), OK


def memory(snapshot: dict[str, Any]) -> Row:
    values = snapshot.get("memory") or {}
    total, free = _number(values.get("MemTotal")), _number(values.get("MemAvailable"))
    if not total or free is None:
        return UNAVAILABLE, UNKNOWN
    return f"{_gib((total - free) * 1024)} из {_gib(total * 1024)}", OK if free / total > 0.1 else WARN


CARDS = {"kernel": kernel, "battery": battery, "modem": modem, "usb": usb, "memory": memory}


def details(snapshot: dict[str, Any]) -> list[tuple[str, list[Row]]]:
    """Sections for the details page: what a person reads, not the whole JSON."""
    hw = snapshot.get("hardware") if isinstance(snapshot.get("hardware"), dict) else {}

    def part(name: str) -> dict[str, Any]:
        return hw[name] if isinstance(hw.get(name), dict) else {}

    identity, cpu, gpu, os_info = part("identity"), part("cpu"), part("gpu"), part("os")
    release = re.search(r'PRETTY_NAME="?([^"\n]+)', str(os_info.get("os_release") or ""))
    sections: list[tuple[str, list[Row]]] = [
        ("Устройство", [("Модель", _text(identity.get("model"))), ("Плата", _text(identity.get("board"))),
                        ("Система", _text(release and release.group(1))), ("Ядро", kernel(snapshot)[0])]),
        ("Процессор", [("Архитектура", _text(cpu.get("architecture"))), ("Ядер", _text(cpu.get("cores")))]),
        ("Графика", [("Видеочип", _text(gpu.get("commercial_name"))), ("Драйвер", _text(gpu.get("driver"))),
                     ("Частота, МГц", _text(gpu.get("current_mhz")))]),
    ]
    screens = part("display").get("connectors") or []
    sections.append(("Экран", [(_text(x.get("connector")), _text((x.get("modes") or [None])[0])) for x in screens
                               if x.get("status") == "connected"] or [("Экран", UNAVAILABLE)]))

    values = {str(k).split(".")[-1]: v for k, v in (snapshot.get("battery") or {}).items()}
    volts, temp = _number(values.get("voltage_now")), _number(values.get("temp"))
    sections.append(("Аккумулятор", [
        ("Заряд", battery(snapshot)[0]),
        ("Напряжение", f"{volts / 1e6:.2f} В".replace(".", ",") if volts else UNAVAILABLE),
        ("Температура", f"{temp / 10:.1f} °C".replace(".", ",") if temp is not None else UNAVAILABLE),
        ("Циклов зарядки", _text(values.get("cycle_count")))]))
    sections.append(("Память", [("Занято", memory(snapshot)[0])]))
    disks = part("storage").get("devices") or []
    sections.append(("Накопитель", [(_text(x.get("block")), _gib(x.get("capacity_bytes"))) for x in disks]
                     or [("Накопитель", UNAVAILABLE)]))

    raw_modem = snapshot.get("modem")
    info = parse_modem(raw_modem.get("details") if isinstance(raw_modem, dict) else "")
    sections.append(("Модем", [("Состояние", modem(snapshot)[0]), ("Оператор", _text(info.get("operator name"))),
                               ("Сеть", _text(info.get("access tech"))), ("Прошивка", _text(info.get("firmware revision")))]))
    rows: list[Row] = []
    for name, port in usb_ports(snapshot).items():
        data, power = _role(port.get("data_role")), _role(port.get("power_role"))
        rows += [(f"{name}: режим", f"{data} ({ROLE.get(data, UNAVAILABLE)})"),
                 (f"{name}: питание", f"{power} ({ROLE.get(power, UNAVAILABLE)})"),
                 (f"{name}: сторона штекера", _text(port.get("orientation")))]
    rows.append(("Устройства", "\n".join(usb_devices(snapshot)) or "не подключены"))
    sections.append(("USB", rows))
    cards = part("audio").get("cards") or []
    sections.append(("Звук", [("Звуковые карты", "\n".join(map(str, cards)) or UNAVAILABLE)]))
    return sections
