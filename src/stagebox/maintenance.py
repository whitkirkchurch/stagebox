"""Maintenance session state; PINs never enter the public dashboard model."""

import hmac
import json

from stagebox.clock import Clock

PAGE_PATHS = {
    "Home": "home",
    "Sound": "sound",
    "Lighting": "lights",
    "Colour mixer": "mixer",
    "Help": "help",
    "PIN entry": "pin",
    "Maintenance": "maintenance",
    "System checks": "checks",
    "Restart confirm": "restart-confirm",
    "QLC restart confirm": "qlc-restart-confirm",
    "Lighting unavailable": "unavailable",
    "Wake shield": "wake-shield",
}


class MaintenanceSession:
    def __init__(self, clock: Clock) -> None:
        self.clock = clock
        self.kiosk = True
        self.page = "Home"
        self.mixer_scene = ""
        self.pin_draft = ""
        self.pin_open = False
        self.last_open = -1500
        self.authorized = False
        self.diagnostics: list[str] = []
        self.host_info = {"uptime": "unknown", "ip": "unknown"}
        self.overlay_connected: bool | None = None

    def open_pin(self) -> bool:
        now = self.clock.elapsed_ms()
        if self.pin_open or now - self.last_open < 1500:
            return False
        self.last_open = now
        self.pin_draft = ""
        self.pin_open = True
        self.page = "PIN entry"
        return True

    def cancel_pin(self) -> None:
        self.pin_draft = ""
        self.pin_open = False
        self.page = "Home"

    def verify(self, entered: str, expected: str) -> bool:
        expected, entered = expected.strip(), entered.strip()
        if not expected:
            self.diagnostics.append("Maintenance PIN not set")
            return False
        if not entered:
            return False
        self.authorized = hmac.compare_digest(entered.encode(), expected.encode())
        self.cancel_pin()
        self.page = "Maintenance" if self.authorized else "Home"
        return True

    def controller(self, connected: bool) -> bool:
        self.overlay_connected = connected
        return False

    def format_host_info(self, raw: str) -> None:
        try:
            data = json.loads(raw)
        except ValueError:
            data = {}
        if not isinstance(data, dict):
            data = {}
        self.host_info = {key: str(data.get(key) or "unknown") for key in ("uptime", "ip")}
