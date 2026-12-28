#!/usr/bin/env python3
"""Full-screen shield with staged boot and failure messages."""

from __future__ import annotations

import os
import signal
import sys
from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402 - gi.require_version must run first

WINDOW_TITLE = "Stagebox boot guard"
MESSAGES_FILE = Path("/usr/local/etc/stagebox/boot-guard-messages.conf")
STATE_DIR = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")) / "stagebox-kiosk"
STATE_FILE = STATE_DIR / "guard-state"

_FALLBACK_MESSAGES = {
    "starting": "Starting...",
    "recovering": "Something went wrong. Trying to fix it automatically...",
    "unavailable": "Controls unavailable. Please contact a member of our team for help.",
}


def load_messages() -> dict[str, str]:
    messages = dict(_FALLBACK_MESSAGES)
    if not MESSAGES_FILE.is_file():
        return messages
    try:
        for line in MESSAGES_FILE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip()
            if key in messages and value:
                messages[key] = value
    except OSError:
        pass
    return messages


def read_mode() -> str:
    if not STATE_FILE.is_file():
        return "starting"
    try:
        data = STATE_FILE.read_text(encoding="utf-8")
    except OSError:
        return "starting"
    mode = "starting"
    for line in data.splitlines():
        if line.startswith("mode="):
            mode = line.split("=", 1)[1].strip()
    messages = load_messages()
    return mode if mode in messages else "starting"


class BootGuard(Gtk.Window):
    def __init__(self) -> None:
        super().__init__(title=WINDOW_TITLE)
        self.set_decorated(False)
        self.set_keep_above(True)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.fullscreen()

        self._messages = load_messages()
        self._label = Gtk.Label()
        self._label.set_name("stagebox-boot-guard-label")

        surface = Gtk.EventBox()
        rgba = Gdk.RGBA()
        rgba.parse("#000000")
        surface.override_background_color(Gtk.StateFlags.NORMAL, rgba)
        surface.connect("button-press-event", self._swallow)
        surface.connect("button-release-event", self._swallow)
        surface.connect("scroll-event", self._swallow)
        surface.connect("touch-event", self._swallow)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        box.set_valign(Gtk.Align.CENTER)
        box.set_halign(Gtk.Align.CENTER)
        box.set_margin_start(48)
        box.set_margin_end(48)
        box.pack_start(self._label, True, True, 0)
        surface.add(box)
        self.add(surface)
        self.show_all()
        self._hide_pointer()

    def _hide_pointer(self) -> None:
        try:
            window = self.get_window()
            if window is None:
                return
            display = self.get_display()
            cursor = Gdk.Cursor.new_from_name(display, "none")
            if cursor is None:
                cursor = Gdk.Cursor(display, Gdk.BLANK_CURSOR)
            window.set_cursor(cursor)
        except (TypeError, ValueError):
            pass

    def finish_setup(self) -> None:
        self._label.set_line_wrap(True)
        self._label.set_max_width_chars(42)
        self._label.set_justify(Gtk.Justification.CENTER)
        css = Gtk.CssProvider()
        css.load_from_data(
            b"""
            #stagebox-boot-guard-label {
              color: #e8e8ec;
              font-family: Lato, sans-serif;
              font-size: 28px;
              font-weight: 500;
            }
            """
        )
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(),
            css,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )
        self._apply_mode(read_mode())

    def _apply_mode(self, mode: str) -> None:
        self._label.set_text(self._messages.get(mode, self._messages["starting"]))

    def refresh(self) -> bool:
        self._apply_mode(read_mode())
        return True

    @staticmethod
    def _swallow(_widget, _event) -> bool:
        return True


def main() -> int:
    Gtk.init(sys.argv)
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    window = BootGuard()
    while Gtk.events_pending():
        Gtk.main_iteration()
    window.finish_setup()
    window.connect("destroy", Gtk.main_quit)
    GLib.timeout_add(400, window.refresh)

    def on_signal(_signum, _frame) -> None:
        Gtk.main_quit()

    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)

    Gtk.main()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
