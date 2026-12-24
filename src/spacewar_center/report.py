"""One plain-text report with everything needed to debug the phone.

No GTK here: ``spacewar-center --report`` prints it over SSH when the desktop
does not start.  Every line goes through redact_text().
"""
from __future__ import annotations

from datetime import datetime
import re
from typing import Any, Callable

from . import __version__
from . import collector, summary

DISK_LINES = re.compile(r"ext4|ufshcd|\bufs\b|blk_update|i/o error|remount|read-only", re.I)
TOPICS = (
    ("Журнал USB и звука", re.compile(r"usb|typec|xhci|alsa|pipewire|\bsnd|audio", re.I)),
    ("Журнал модема и звонков", re.compile(r"modem|mmcli|qmi|wwan|\bsim\b|voice|\bims", re.I)),
    ("Журнал камеры", re.compile(r"camss|camera|\bcci\b|imx\d|s5k|v4l", re.I)),
)
JOURNAL = ("journalctl", "--no-pager", "--no-hostname")

Run = Callable[..., Any]
NO_RESULT = "команда недоступна или не ответила"


def _journal_note(result: Any) -> str:
    if "not seeing messages" in result.error or "insufficient permissions" in result.error:
        return "Системный журнал виден не полностью: запустите sudo spacewar-center --report\n"
    return ""


def _tail(lines: list[str], limit: int) -> str:
    return "\n".join(lines[-limit:]) if lines else "ничего не найдено"


def build_report(snapshot: dict[str, Any], run: Run | None = None) -> str:
    run = run or collector.run_command
    lines = [f"Spacewar Центр {__version__}: отчёт о телефоне",
             f"Время: {datetime.now().astimezone().isoformat(timespec='seconds')}",
             "Номера, адреса и имена сетей скрываются автоматически. Просмотрите текст перед отправкой.", ""]

    def add(title: str, text: str) -> None:
        lines.extend((f"## {title}", text.strip() or collector.UNAVAILABLE, ""))

    def command(title: str, args: tuple[str, ...], limit: int = 150, match: re.Pattern | None = None) -> None:
        result = run(args, timeout=120.0)
        if not result.available:
            add(title, NO_RESULT)
            return
        found = [line for line in result.output.splitlines() if match is None or match.search(line)]
        if result.returncode not in (0, None) and not found:
            add(title, _journal_note(result) + "команда завершилась с ошибкой")
            return
        add(title, _journal_note(result) + _tail(found, limit))

    add("Диск: коротко", summary.disk(snapshot)[0])
    for section, rows in summary.details(snapshot):
        add(section, "\n".join(f"{title}: {value}" for title, value in rows))
    command("Диск: сообщения ядра", (*JOURNAL, "-b", "-k"), 80, DISK_LINES)
    command("Службы с ошибкой", ("systemctl", "--failed", "--no-legend", "--plain", "--no-pager"))
    command("Ошибки этой загрузки", (*JOURNAL, "-b", "-p", "err"))
    command("Ошибки прошлой загрузки", (*JOURNAL, "-b", "-1", "-p", "err"), 60)
    boot = run((*JOURNAL, "-b"), timeout=120.0)
    for title, pattern in TOPICS:
        found = [line for line in boot.output.splitlines() if pattern.search(line)]
        add(title, _journal_note(boot) + _tail(found, 100) if boot.available else NO_RESULT)
    command("USB (lsusb)", ("lsusb",))
    command("Звуковые карты", ("cat", "/proc/asound/cards"))
    modem = snapshot.get("modem")
    if isinstance(modem, dict):
        add("ModemManager", str(modem.get("details") or modem.get("listing") or ""))
    return collector.redact_text("\n".join(lines))


def full_report() -> str:
    """Collect a fresh snapshot, waiting for the slow hardware inventory."""
    snapshot = collector.collect_snapshot(include_heavy=True)
    if snapshot.get("hardware_loading"):
        collector.wait_for_hardware()
        snapshot = collector.collect_snapshot(include_heavy=True)
    return build_report(snapshot)


def main() -> int:
    print(full_report())
    return 0
