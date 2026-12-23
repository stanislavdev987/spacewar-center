"""GTK 4/libadwaita user interface for Spacewar Центр."""
from __future__ import annotations

import os
from pathlib import Path
import threading
from typing import Any

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, Gtk  # noqa: E402

from . import __version__
from .collector import (
    AB_COMMAND,
    UNAVAILABLE,
    collect_snapshot,
    diagnostic_sections,
    display_value,
    flatten,
    format_diagnostics,
    run_command,
    save_log,
    redact_text,
)


class OverviewCard(Gtk.Frame):
    """A compact status card with an explicit status label."""

    def __init__(self, title: str, icon_name: str) -> None:
        super().__init__()
        self.add_css_class("status-card")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.set_margin_top(14)
        box.set_margin_bottom(14)
        box.set_margin_start(14)
        box.set_margin_end(14)
        heading = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        image = Gtk.Image.new_from_icon_name(icon_name)
        image.set_pixel_size(24)
        heading.append(image)
        title_label = Gtk.Label(label=title)
        title_label.add_css_class("heading")
        title_label.set_xalign(0)
        title_label.set_hexpand(True)
        heading.append(title_label)
        box.append(heading)
        self.value_label = Gtk.Label(label=UNAVAILABLE)
        self.value_label.set_xalign(0)
        self.value_label.set_wrap(True)
        self.value_label.add_css_class("card-value")
        box.append(self.value_label)
        self.status_label = Gtk.Label(label="нет данных")
        self.status_label.set_xalign(0)
        self.status_label.add_css_class("status-pill")
        box.append(self.status_label)
        self.set_child(box)

    def update(self, value: str, status: str) -> None:
        self.value_label.set_text(redact_text(value or UNAVAILABLE))
        self.status_label.set_text(status)
        for css in ("status-ok", "status-warning", "status-unknown"):
            self.status_label.remove_css_class(css)
        self.status_label.add_css_class({"в порядке": "status-ok", "внимание": "status-warning"}.get(status, "status-unknown"))


class SpacewarWindow(Adw.ApplicationWindow):
    def __init__(self, application: Adw.Application) -> None:
        super().__init__(application=application)
        self.set_title("Spacewar Центр")
        self.set_default_size(540, 1200)
        self.set_size_request(360, 480)
        self._refresh_source: int | None = None
        self._refresh_running = False
        self._snapshot: dict[str, Any] = {}
        self._last_log = ""
        self._build_ui()
        self.connect("notify::mapped", self._mapped_changed)
        self.stack.connect("notify::visible-child", self._visible_page_changed)
        self._detail_groups: dict[str, Adw.PreferencesGroup] = {}
        self._detail_rows: dict[str, Adw.ActionRow] = {}

    def _build_ui(self) -> None:
        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        header.set_title_widget(Adw.WindowTitle(title="Spacewar Центр", subtitle="Nothing Phone (1)"))
        toolbar.add_top_bar(header)

        self.stack = Adw.ViewStack()
        self.stack.set_vexpand(True)
        self.overview_page = self._build_overview()
        self.details_page = self._build_details()
        self.diagnostics_page = self._build_diagnostics()
        self.stack.add_titled(self.overview_page, "overview", "Обзор")
        self.stack.add_titled(self.details_page, "details", "Подробно")
        self.stack.add_titled(self.diagnostics_page, "diagnostics", "Диагностика")
        toolbar.set_content(self.stack)

        switcher = Adw.ViewSwitcherBar()
        switcher.set_stack(self.stack)
        switcher.set_reveal(True)
        toolbar.add_bottom_bar(switcher)
        self.set_content(toolbar)
        self._load_css()

    @staticmethod
    def _scroll_box() -> tuple[Gtk.ScrolledWindow, Gtk.Box]:
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        content.set_margin_top(16)
        content.set_margin_bottom(16)
        content.set_margin_start(16)
        content.set_margin_end(16)
        scroll.set_child(content)
        return scroll, content

    def _build_overview(self) -> Gtk.Widget:
        scroll, content = self._scroll_box()
        intro = Gtk.Label(label="Состояние системы и доступные аппаратные данные")
        intro.set_xalign(0)
        intro.set_wrap(True)
        intro.add_css_class("dim-label")
        content.append(intro)
        grid = Gtk.Grid(column_spacing=10, row_spacing=10)
        grid.set_column_homogeneous(True)
        self.cards: dict[str, OverviewCard] = {
            "kernel": OverviewCard("Ядро", "computer-symbolic"),
            "battery": OverviewCard("Аккумулятор", "battery-full-symbolic"),
            "modem": OverviewCard("Модем", "network-cellular-symbolic"),
            "usb": OverviewCard("USB-C", "usb-symbolic"),
            "memory": OverviewCard("Память", "memory-symbolic"),
        }
        for index, card in enumerate(self.cards.values()):
            grid.attach(card, index % 2, index // 2, 1, 1)
        content.append(grid)
        self.slot_button = Gtk.Button(label="Проверить слот и A/B")
        self.slot_button.set_tooltip_text("Запускается только после нажатия и требует подтверждения pkexec")
        self.slot_button.connect("clicked", self._check_ab)
        content.append(self.slot_button)
        self.slot_result = Gtk.Label(label="Статус слота не запрашивался")
        self.slot_result.set_xalign(0)
        self.slot_result.set_wrap(True)
        content.append(self.slot_result)
        return scroll

    def _build_details(self) -> Gtk.Widget:
        scroll, content = self._scroll_box()
        title = Gtk.Label(label="Подробная информация")
        title.set_xalign(0)
        title.add_css_class("title-2")
        content.append(title)
        self.details_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        content.append(self.details_box)
        return scroll

    def _build_diagnostics(self) -> Gtk.Widget:
        scroll, content = self._scroll_box()
        title = Gtk.Label(label="Диагностика")
        title.set_xalign(0)
        title.add_css_class("title-2")
        content.append(title)
        topic_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        topic_row.set_homogeneous(False)
        self.topic_dropdown = Gtk.DropDown.new_from_strings(["USB и звук", "Модем и звонки", "Загрузка", "Всё"])
        self.topic_dropdown.set_hexpand(True)
        topic_row.append(self.topic_dropdown)
        self.collect_button = Gtk.Button(label="Собрать лог")
        self.collect_button.add_css_class("suggested-action")
        self.collect_button.connect("clicked", self._collect_log)
        topic_row.append(self.collect_button)
        content.append(topic_row)
        self.log_view = Gtk.TextView()
        self.log_view.set_editable(False)
        self.log_view.set_cursor_visible(False)
        self.log_view.set_monospace(True)
        self.log_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.log_view.set_vexpand(True)
        self.log_view.set_size_request(-1, 420)
        log_scroll = Gtk.ScrolledWindow()
        log_scroll.set_min_content_height(420)
        log_scroll.set_child(self.log_view)
        content.append(log_scroll)
        buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.save_button = Gtk.Button(label="Сохранить")
        self.save_button.set_sensitive(False)
        self.save_button.connect("clicked", self._save_log)
        self.copy_button = Gtk.Button(label="Копировать")
        self.copy_button.set_sensitive(False)
        self.copy_button.connect("clicked", self._copy_log)
        buttons.append(self.save_button)
        buttons.append(self.copy_button)
        content.append(buttons)
        self.log_status = Gtk.Label(label="Лог ещё не собран")
        self.log_status.set_xalign(0)
        self.log_status.set_wrap(True)
        content.append(self.log_status)
        return scroll

    @staticmethod
    def _load_css() -> None:
        provider = Gtk.CssProvider()
        paths = [
            Path("/usr/share/spacewar-center/style.css"),
            Path(__file__).resolve().parent.parent.parent / "data" / "style.css",
        ]
        for path in paths:
            if path.exists():
                try:
                    provider.load_from_path(str(path))
                    display = Gdk.Display.get_default()
                    if display is not None:
                        Gtk.StyleContext.add_provider_for_display(display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
                except GLib.Error:
                    pass
                break

    def _mapped_changed(self, *_args: Any) -> None:
        if self.get_mapped():
            self._start_refresh()
        else:
            self._stop_refresh()

    def _visible_page_changed(self, *_args: Any) -> None:
        if self.get_mapped():
            self._refresh_snapshot()

    def _start_refresh(self) -> None:
        if self._refresh_source is None:
            self._refresh_snapshot()
            self._refresh_source = GLib.timeout_add_seconds(5, self._refresh_tick)
    def _stop_refresh(self) -> None:
        if self._refresh_source is not None:
            GLib.source_remove(self._refresh_source)
            self._refresh_source = None

    def _refresh_tick(self) -> bool:
        if not self.get_mapped():
            self._refresh_source = None
            return False
        self._refresh_snapshot()
        return True

    def _refresh_snapshot(self) -> None:
        if self._refresh_running:
            return
        self._refresh_running = True
        include_heavy = self.stack.get_visible_child_name() == "details"
        def worker() -> None:
            try:
                snapshot = collect_snapshot(include_heavy=include_heavy)
            except Exception:
                snapshot = {}
            GLib.idle_add(self._snapshot_ready, snapshot)
        threading.Thread(target=worker, daemon=True).start()
    def _snapshot_ready(self, snapshot: dict[str, Any]) -> bool:
        self._refresh_running = False
        self._snapshot = snapshot
        self._update_overview(snapshot)
        if snapshot.get("hardware") is not None:
            self._update_details(snapshot)
        return False

    @staticmethod
    def _first(value: Any, *keys: str) -> Any:
        if isinstance(value, dict):
            for key in keys:
                if key in value and value[key] not in (None, "", []):
                    return value[key]
            for child in value.values():
                found = SpacewarWindow._first(child, *keys)
                if found not in (None, "", []):
                    return found
        elif isinstance(value, list):
            for child in value:
                found = SpacewarWindow._first(child, *keys)
                if found not in (None, "", []):
                    return found
        return None

    @staticmethod
    def _memory_summary(memory: Any) -> str:
        if not isinstance(memory, dict):
            return UNAVAILABLE
        def kib(key: str) -> int | None:
            value = str(memory.get(key, "")).split()[0] if memory.get(key) else ""
            try:
                return int(value)
            except (TypeError, ValueError):
                return None
        total, available = kib("MemTotal"), kib("MemAvailable")
        if total is None or available is None:
            return UNAVAILABLE
        used = max(0, total - available)
        return f"занято {used // 1024} MiB / всего {total // 1024} MiB"

    @staticmethod
    def _modem_summary(modem: Any) -> str:
        if not isinstance(modem, dict):
            return UNAVAILABLE
        text = redact_text(str(modem.get("details") or modem.get("listing") or ""))
        lines = []
        wanted = ("operator", "network", "signal", "rsrp", "rssi", "access technology")
        for line in text.splitlines():
            if any(word in line.lower() for word in wanted):
                lines.append(line.strip())
        return "; ".join(lines[:4]) or UNAVAILABLE

    def _update_overview(self, snapshot: dict[str, Any]) -> None:
        kernel = redact_text(str(snapshot.get("kernel") or ""))
        self.cards["kernel"].update(kernel or UNAVAILABLE, "в порядке" if kernel else "нет данных")
        battery = snapshot.get("battery") or {}
        capacity = next((value for key, value in battery.items() if str(key).endswith(".capacity")), None) if isinstance(battery, dict) else None
        status = next((value for key, value in battery.items() if str(key).endswith(".status")), None) if isinstance(battery, dict) else None
        battery_value = f"{capacity or UNAVAILABLE}; {status or UNAVAILABLE}"
        self.cards["battery"].update(battery_value, "в порядке" if capacity else ("внимание" if status else "нет данных"))
        modem = snapshot.get("modem")
        modem_value = self._modem_summary(modem)
        modem_ok = isinstance(modem, dict) and bool(modem.get("details"))
        modem_present = isinstance(modem, dict) and bool(modem)
        self.cards["modem"].update(modem_value, "в порядке" if modem_ok else ("внимание" if modem_present else "нет данных"))
        usb = snapshot.get("usb") or {}
        typec = usb.get("typec") if isinstance(usb, dict) else None
        devices = usb.get("devices") if isinstance(usb, dict) else None
        roles = []
        if isinstance(typec, dict):
            for port, values in typec.items():
                if isinstance(values, dict):
                    role = "/".join(str(values.get(key)) for key in ("data_role", "power_role") if values.get(key))
                    if role:
                        roles.append(f"{port}: {role}")
        device_count = len([line for line in str(devices or "").splitlines() if line.strip() and line.strip() != UNAVAILABLE])
        usb_value = f"роль: {', '.join(roles) or UNAVAILABLE}; устройств: {device_count}"
        self.cards["usb"].update(usb_value, "в порядке" if roles or device_count else "нет данных")
        memory_value = self._memory_summary(snapshot.get("memory"))
        self.cards["memory"].update(memory_value, "в порядке" if memory_value != UNAVAILABLE else "нет данных")
    def _update_details(self, snapshot: dict[str, Any]) -> None:
        grouped: dict[str, list[tuple[str, str]]] = {}
        for section, value in snapshot.items():
            if section == "hardware" and value is None:
                continue
            grouped[section] = flatten(value, section)
        if not grouped:
            grouped = {"system": [("system", UNAVAILABLE)]}
        order = list(grouped)
        for section in order:
            group = self._detail_groups.get(section)
            if group is None:
                group = Adw.PreferencesGroup()
                group.set_title(self._human_name(section))
                self._detail_groups[section] = group
                self.details_box.append(group)
            active_keys: set[str] = set()
            for key, value in grouped[section]:
                row_key = f"{section}:{key}"
                active_keys.add(row_key)
                row = self._detail_rows.get(row_key)
                if row is None:
                    row = Adw.ActionRow()
                    row.set_title(self._human_name(key))
                    row.set_activatable(False)
                    row.set_subtitle_selectable(True)
                    self._detail_rows[row_key] = row
                    group.add(row)
                row.set_title(self._human_name(key))
                row.set_subtitle(redact_text(display_value(value)))
                row.set_visible(True)
            for row_key, row in self._detail_rows.items():
                if row_key.startswith(f"{section}:") and row_key not in active_keys:
                    row.set_visible(False)
        for section, group in self._detail_groups.items():
            if section not in grouped:
                group.set_visible(False)
            else:
                group.set_visible(True)
    @staticmethod
    def _human_name(key: str) -> str:
        names = {
            "kernel": "Ядро",
            "hardware": "Аппаратная информация",
            "modem": "Модем",
            "battery": "Аккумулятор",
            "memory": "Оперативная память",
        }
        parts = key.split(".")
        return " → ".join(names.get(part, part.replace("_", " ")) for part in parts)

    def _check_ab(self, _button: Gtk.Button) -> None:
        self.slot_button.set_sensitive(False)
        self.slot_result.set_text("Ожидание подтверждения pkexec…")
        def worker() -> None:
            result = run_command(AB_COMMAND, timeout=120)
            GLib.idle_add(self._ab_ready, result.text)
        threading.Thread(target=worker, daemon=True).start()

    def _ab_ready(self, text: str) -> bool:
        self.slot_button.set_sensitive(True)
        self.slot_result.set_text(text or UNAVAILABLE)
        return False

    def _selected_topic(self) -> str:
        selected = self.topic_dropdown.get_selected()
        return ("USB и звук", "Модем и звонки", "Загрузка", "Всё")[selected if selected < 4 else 3]

    def _collect_log(self, _button: Gtk.Button) -> None:
        self.collect_button.set_sensitive(False)
        topic = self._selected_topic()
        self.log_status.set_text("Собираю только чтение…")
        def worker() -> None:
            try:
                text = format_diagnostics(topic, diagnostic_sections(topic))
            except Exception:
                text = format_diagnostics(topic, [("Ошибка", UNAVAILABLE)])
            GLib.idle_add(self._log_ready, text)
        threading.Thread(target=worker, daemon=True).start()

    def _log_ready(self, text: str) -> bool:
        self.collect_button.set_sensitive(True)
        self._last_log = text
        self.log_view.get_buffer().set_text(text)
        self.save_button.set_sensitive(bool(text))
        self.copy_button.set_sensitive(bool(text))
        self.log_status.set_text("Лог собран локально; идентификаторы удалены")
        return False

    def _save_log(self, _button: Gtk.Button) -> None:
        if not self._last_log:
            return
        try:
            target = save_log(self._last_log)
            self.log_status.set_text(f"Сохранено локально: {target}")
        except OSError as exc:
            self.log_status.set_text(f"Не удалось сохранить: {exc}")

    def _copy_log(self, _button: Gtk.Button) -> None:
        if self._last_log:
            self.get_clipboard().set(self._last_log)
            self.log_status.set_text("Скопировано в буфер обмена; данные никуда не отправлены")


class SpacewarApplication(Adw.Application):
    def __init__(self) -> None:
        super().__init__(application_id="io.github.stanislavdev987.SpacewarCenter", flags=0)
        self.connect("activate", self._activate)

    def _activate(self, _app: Adw.Application) -> None:
        window = self.get_active_window()
        if window is None:
            window = SpacewarWindow(self)
        window.present()


def main() -> int:
    return SpacewarApplication().run(None)
