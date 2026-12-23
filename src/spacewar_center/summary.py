"""Turn raw snapshots into short Russian text.  No GTK, no I/O."""
from __future__ import annotations

from datetime import datetime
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


HOT = 75

SERVICE_NAMES = {
    "ModemManager": "Модем (ModemManager)", "NetworkManager": "Сеть (NetworkManager)",
    "bluetooth": "Bluetooth", "rmtfs": "Память модема (rmtfs)", "tqftpserv": "Файлы модема (tqftpserv)",
    "spacewar-voice": "Звук звонков", "81voltd": "IMS для VoLTE", "spacewar-sim-hotswap": "Замена SIM",
}
SERVICE_STATE = {"active": "работает", "inactive": "не запущена", "failed": "сбой",
                 "activating": "запускается", "deactivating": "останавливается"}
CHIPS = {"adsp.mbn": "Звук (ADSP)", "cdsp.mbn": "Вычисления (CDSP)",
         "modem.mbn": "Модем (MPSS)", "wpss.mbn": "Wi-Fi (WPSS)"}
CHIP_STATE = {"running": "работает", "offline": "выключен", "crashed": "сбой", "suspended": "спит",
              "attached": "подключён", "detached": "отключён"}
HEALTH = {"Good": "хорошее", "Overheat": "перегрев", "Dead": "неисправна", "Cold": "переохлаждение",
          "Over voltage": "перенапряжение", "Unknown": "неизвестно"}


def _decimal(value: float, digits: int = 1) -> str:
    return f"{value:.{digits}f}".replace(".", ",")


def _heat_group(name: str) -> str:
    low = name.lower()
    for words, group in ((("cpu",), "Процессор"), (("gpu",), "Видеочип"),
                         (("mdm", "modem"), "Модем"), (("batt",), "Батарея")):
        if any(word in low for word in words):
            return group
    return "Остальное"


def thermal(snapshot: dict[str, Any]) -> Row:
    zones = snapshot.get("thermal") or []
    if not zones:
        return UNAVAILABLE, UNKNOWN
    hottest = max(value for _name, value in zones)
    return f"до {hottest:.0f} °C", WARN if hottest >= HOT else OK


def disk(snapshot: dict[str, Any]) -> Row:
    state = snapshot.get("disk") or {}
    read_only, errors = state.get("read_only"), state.get("errors")
    if read_only is None:
        return "Диск: нет данных", UNKNOWN
    found = f", ошибок ext4: {errors}" if errors else ""
    if read_only:
        return f"Диск только для чтения{found}. Соберите отчёт.", WARN
    return f"Диск: запись работает{found}", WARN if errors else OK


def _when(seconds: Any) -> str:
    return datetime.fromtimestamp(seconds).strftime("%d.%m.%Y %H:%M") if seconds else UNAVAILABLE


def _disk_rows(snapshot: dict[str, Any]) -> list[Row]:
    state = snapshot.get("disk") or {}
    read_only, errors, checked = state.get("read_only"), state.get("errors"), state.get("boot_check")
    return [
        ("Корневой раздел", UNAVAILABLE if read_only is None else "только чтение" if read_only else "запись работает"),
        ("Ошибки ext4", UNAVAILABLE if errors is None else str(errors)),
        ("Последняя ошибка", "не было" if errors == 0 else _when(state.get("last_error"))),
        ("Проверка при загрузке", UNAVAILABLE if checked is None else "включена (R3)" if checked else "не видна"),
    ]


CARDS = {"kernel": kernel, "battery": battery, "modem": modem, "usb": usb, "memory": memory,
         "thermal": thermal}


def _duration(seconds: Any) -> str:
    if not isinstance(seconds, (int, float)):
        return UNAVAILABLE
    days, rest = divmod(int(seconds), 86400)
    hours, rest = divmod(rest, 3600)
    parts = [f"{days} д" if days else "", f"{hours} ч" if days or hours else "", f"{rest // 60} мин"]
    return " ".join(part for part in parts if part)


def _cpu_rows(policies: list[dict[str, Any]]) -> list[Row]:
    rows = []
    for policy in policies:
        cpus = policy.get("cpus") or []
        if not cpus:
            continue
        title = f"Ядро {cpus[0]}" if len(cpus) == 1 else f"Ядра {cpus[0]}–{cpus[-1]}"
        current, top = policy.get("current_khz"), policy.get("max_khz")
        value = f"{current // 1000} МГц" if current else UNAVAILABLE
        if top:
            value += f" из {top // 1000}"
        if policy.get("governor"):
            value += f", {policy['governor']}"
        rows.append((title, value))
    return rows


def _battery_rows(snapshot: dict[str, Any], system: dict[str, Any]) -> list[Row]:
    values = {str(k).split(".")[-1]: v for k, v in (snapshot.get("battery") or {}).items()}
    volts, temp = _number(values.get("voltage_now")), _number(values.get("temp"))
    amps = _number(values.get("current_now"))
    full = design = None
    unit = ""
    for prefix, name in (("charge", "мА·ч"), ("energy", "мВт·ч")):
        now, new = _number(values.get(f"{prefix}_full")), _number(values.get(f"{prefix}_full_design"))
        if now and new:
            full, design, unit = now, new, name
            break
    chargers = system.get("chargers") or []
    online = [item for item in chargers if item.get("online")]
    if online:
        plug = "подключено" + (f" ({online[0]['usb_type']})" if online[0].get("usb_type") else "")
    else:
        plug = "не подключено" if chargers else UNAVAILABLE
    health = values.get("health")
    return [
        ("Заряд", battery(snapshot)[0]),
        ("Зарядное устройство", plug),
        ("Напряжение", f"{_decimal(volts / 1e6, 2)} В" if volts else UNAVAILABLE),
        ("Ток", f"{_decimal(abs(amps) / 1e6, 2)} А" if amps is not None else UNAVAILABLE),
        ("Мощность (расчёт)", f"{_decimal(abs(volts * amps) / 1e12)} Вт" if volts and amps is not None else UNAVAILABLE),
        ("Температура", f"{_decimal(temp / 10)} °C" if temp is not None else UNAVAILABLE),
        ("Состояние", HEALTH.get(health, _text(health))),
        ("Ёмкость", f"{full // 1000} из {design // 1000} {unit} ({full * 100 // design}%)" if full else UNAVAILABLE),
        ("Циклов зарядки", _text(values.get("cycle_count"))),
    ]


def details(snapshot: dict[str, Any]) -> list[tuple[str, list[Row]]]:
    """Sections for the details page: what a person reads, not the whole JSON.

    The sections and their order never change, so the page can be updated in place.
    """
    hw = snapshot.get("hardware") if isinstance(snapshot.get("hardware"), dict) else {}
    system = snapshot.get("system") or {}
    missing = "читаю…" if snapshot.get("hardware_loading") else UNAVAILABLE

    def part(name: str) -> dict[str, Any]:
        return hw[name] if isinstance(hw.get(name), dict) else {}

    def inventory(value: Any) -> str:
        text = _text(value)
        return missing if text == UNAVAILABLE else text

    identity, cpu, gpu = part("identity"), part("cpu"), part("gpu")
    soc = identity.get("soc") if isinstance(identity.get("soc"), dict) else {}
    firmware = identity.get("firmware") if isinstance(identity.get("firmware"), dict) else {}
    topology = cpu.get("topology") if isinstance(cpu.get("topology"), dict) else {}
    sections: list[tuple[str, list[Row]]] = []

    sections.append(("Устройство", [
        ("Модель", inventory(system.get("model") or identity.get("model"))),
        ("Плата", inventory(identity.get("board"))),
        ("Код устройства", inventory(identity.get("device"))),
        ("Ревизия платы", inventory(identity.get("hardware_revision"))),
        ("Загрузчик", inventory(firmware.get("bootloader"))),
        ("Работает без перезагрузки", _duration(system.get("uptime_seconds"))),
    ]))

    software = [
        ("Система", _text(system.get("os"))),
        ("Версия Debian", _text(system.get("debian"))),
        ("Ядро", kernel(snapshot)[0]),
        ("Источник APT Spacewar",
         ("подключён" if system["apt_source"] else "не подключён") if "apt_source" in system else UNAVAILABLE),
        ("Выпуск APT", _text(system.get("apt_generation"))),
    ]
    software += [(str(name), str(version)) for name, version in system.get("packages") or []]
    sections.append(("Debian Spacewar", software))

    sections.append(("Процессор", [
        ("Чип", inventory(soc.get("commercial_name"))),
        ("Архитектура", _text(system.get("architecture") or cpu.get("architecture"))),
        ("Ядер", _text(system.get("cores") or cpu.get("cores"))),
        ("Раскладка ядер", inventory(topology.get("layout"))),
    ] + _cpu_rows(system.get("cpu") or [])))

    zones: dict[str, float] = {}
    for name, value in snapshot.get("thermal") or []:
        group = _heat_group(name)
        zones[group] = max(value, zones.get(group, value))
    sections.append(("Нагрев", [(group, f"{_decimal(zones[group])} °C" if group in zones else UNAVAILABLE)
                                for group in ("Процессор", "Видеочип", "Модем", "Батарея", "Остальное")]))

    live = system.get("gpu") or {}
    now, top = live.get("current_hz"), live.get("max_hz")
    sections.append(("Графика", [
        ("Видеочип", inventory(gpu.get("commercial_name"))),
        ("Драйвер", inventory(gpu.get("driver"))),
        ("Mesa", inventory(gpu.get("mesa_name"))),
        ("Частота", f"{now // 1_000_000} МГц" + (f" из {top // 1_000_000}" if top else "") if now else UNAVAILABLE),
        ("Режим частоты", _text(live.get("governor"))),
    ]))

    screens = [f"{x.get('connector')}: {_text((x.get('modes') or [None])[0])}"
               for x in part("display").get("connectors") or [] if x.get("status") == "connected"]
    brightness = system.get("brightness_percent")
    sections.append(("Экран", [
        ("Матрица", "\n".join(screens) or missing),
        ("Яркость", f"{brightness}%" if brightness is not None else UNAVAILABLE),
        ("Сенсор касаний", _text(system.get("touch"))),
    ]))

    sections.append(("Аккумулятор", _battery_rows(snapshot, system)))

    swap = snapshot.get("memory") or {}
    total, swap_total = _number(swap.get("MemTotal")), _number(swap.get("SwapTotal"))
    swap_free = _number(swap.get("SwapFree"))
    zram = ", ".join(f"{_gib(x.get('size'))}, {x.get('algorithm') or UNAVAILABLE}" for x in system.get("zram") or [])
    sections.append(("Память", [
        ("Занято", memory(snapshot)[0]),
        ("Всего", _gib(total * 1024) if total else UNAVAILABLE),
        ("ZRAM", zram or UNAVAILABLE),
        ("Подкачка занята", f"{_gib((swap_total - swap_free) * 1024)} из {_gib(swap_total * 1024)}"
         if swap_total and swap_free is not None else UNAVAILABLE),
    ]))

    disks = [f"{x.get('model') or x.get('block')}: {_gib(x.get('capacity_bytes'))}"
             for x in part("storage").get("devices") or []]
    space = system.get("root_space") or {}
    sections.append(("Накопитель", _disk_rows(snapshot) + [
        ("Диски", "\n".join(disks) or missing),
        ("Свободно в системе", f"{_gib(space.get('free'))} из {_gib(space.get('total'))}" if space else UNAVAILABLE),
    ]))

    raw_modem = snapshot.get("modem")
    info = parse_modem(raw_modem.get("details") if isinstance(raw_modem, dict) else "")
    signal = _number(info.get("signal quality"))
    sections.append(("Модем", [
        ("Состояние", modem(snapshot)[0]),
        ("Оператор", _text(info.get("operator name"))),
        ("Сеть", _text(info.get("access tech"))),
        ("Сигнал", f"{signal}%" if signal is not None else UNAVAILABLE),
        ("Регистрация", _text(info.get("registration"))),
        ("Пакетные данные", _text(info.get("packet service state"))),
        ("Прошивка", _text(info.get("firmware revision"))),
    ]))

    wifi = system.get("wifi") or {}
    chips = [x.get("model") for x in hw.get("wifi") or [] if isinstance(x, dict) and x.get("model")]
    frequency, strength, rate = wifi.get("frequency_mhz"), wifi.get("signal_dbm"), wifi.get("tx_mbit")
    sections.append(("Wi-Fi", [
        ("Чип", chips[0] if chips else missing),
        ("Интерфейс", _text(wifi.get("interface"))),
        ("Состояние", {"up": "подключён", "down": "не подключён"}.get(wifi.get("state"), _text(wifi.get("state")))),
        ("Диапазон", f"{'2,4' if frequency < 3000 else '5' if frequency < 5900 else '6'} ГГц"
         if frequency else UNAVAILABLE),
        ("Сигнал", f"{strength:.0f} дБм" if strength is not None else UNAVAILABLE),
        ("Скорость передачи", f"{rate:.0f} Мбит/с" if rate else UNAVAILABLE),
    ]))

    bluetooth = system.get("bluetooth") or {}
    sections.append(("Bluetooth", [
        ("Контроллер", ("есть" if bluetooth["present"] else "не найден") if "present" in bluetooth else UNAVAILABLE),
        ("Радио", UNAVAILABLE if bluetooth.get("blocked") is None
         else "заблокировано" if bluetooth["blocked"] else "не заблокировано"),
    ]))

    rows: list[Row] = []
    for name, port in usb_ports(snapshot).items():
        data, power = _role(port.get("data_role")), _role(port.get("power_role"))
        rows += [(f"{name}: режим", f"{data} ({ROLE.get(data, UNAVAILABLE)})"),
                 (f"{name}: питание", f"{power} ({ROLE.get(power, UNAVAILABLE)})"),
                 (f"{name}: сторона штекера", _text(port.get("orientation")))]
    rows.append(("Устройства", "\n".join(usb_devices(snapshot)) or "не подключены"))
    sections.append(("USB", rows))

    cards = part("audio").get("cards") or []
    sections.append(("Звук", [("Звуковые карты", "\n".join(map(str, cards)) or missing)]))

    sensors = system.get("cameras")
    sections.append(("Камеры", [
        ("Датчики, которые видит ядро",
         UNAVAILABLE if sensors is None else ", ".join(sensors) or "ни одного"),
    ]))

    remote = system.get("remoteproc") or {}
    states = system.get("services") or {}
    sections.append(("Сопроцессоры", [(label, CHIP_STATE.get(remote.get(key), _text(remote.get(key))))
                                      for key, label in CHIPS.items()]))
    sections.append(("Службы", [(label, SERVICE_STATE.get(states.get(key), _text(states.get(key))))
                                for key, label in SERVICE_NAMES.items()]))
    return sections
