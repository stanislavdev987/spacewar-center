"""Open the real window under Xvfb and fail if it is empty, broken or too wide."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
os.environ.setdefault("SPACEWAR_CENTER_FIXTURE", "1")
from gi.repository import GLib, Gtk  # noqa: E402
from spacewar_center.app import SpacewarApplication  # noqa: E402

errors = []
sys.excepthook = lambda kind, value, _trace: errors.append(f"{kind.__name__}: {value}")
GLib.log_set_writer_func(lambda level, fields, *_: (
    errors.append(GLib.log_writer_format_fields(level, fields, False))
    if "markup" in GLib.log_writer_format_fields(level, fields, False) else None, GLib.LogWriterOutput.HANDLED)[1])
app = SpacewarApplication()


def check():
    try:
        window = app.get_active_window()
        assert window is not None and window.get_mapped(), "window is not shown"
        # Before any tab change: the overview must have refreshed itself.
        assert window.cards["kernel"].value_label.get_text() == "7.2.9-synthetic", "overview did not refresh"
        assert window._refresh_source is not None, "the timer did not start"
        width = window.measure(Gtk.Orientation.HORIZONTAL, -1).minimum
        assert width <= 360, f"minimum width is {width}"
        tab = os.environ.get("SPACEWAR_CENTER_SCREENSHOT_TAB", "overview")
        window.stack.set_visible_child_name(tab)
        if tab == "diagnostics":
            window.report_button.emit("clicked")
    except AssertionError as error:
        errors.append(str(error))
    return False


def finish():
    window = app.get_active_window()
    if window and window.stack.get_visible_child_name() == "details" and not window._detail_rows:
        errors.append("details are empty")
    if window and window.stack.get_visible_child_name() == "diagnostics" and "отчёт о телефоне" not in window._last_log:
        errors.append("the report button made no report")
    if window:
        width = window.measure(Gtk.Orientation.HORIZONTAL, -1).minimum
        if width > 360:
            errors.append(f"minimum width with this tab filled is {width}")
    app.quit()
    return False


GLib.timeout_add(1500, check)
GLib.timeout_add(6000, finish)
app.run(None)
for error in errors:
    print("FAIL:", error, file=sys.stderr)
raise SystemExit(bool(errors))
