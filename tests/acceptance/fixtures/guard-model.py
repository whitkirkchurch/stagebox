"""Exercise the production Gtk guard against a recording Gtk adapter (no compositor)."""

import importlib.util
import json
import sys
import types
from pathlib import Path

calls = []
events = {}


class Widget:
    def __init__(self, *args, **kwargs):
        self.text = ""

    def __getattr__(self, name):
        def record(*args, **kwargs):
            calls.append([name, *[x for x in args if isinstance(x, (str, int, bool))]])
            if name == "set_text":
                self.text = args[0]
            if name == "connect":
                events[args[0]] = args[1]
            return None

        return record


gi = types.ModuleType("gi")
gi.require_version = lambda *args: None
repository = types.ModuleType("gi.repository")
repository.Gtk = types.SimpleNamespace(
    Window=Widget,
    Label=Widget,
    EventBox=Widget,
    Box=Widget,
    StateFlags=types.SimpleNamespace(NORMAL=0),
    Orientation=types.SimpleNamespace(VERTICAL=0),
    Align=types.SimpleNamespace(CENTER=0),
)
repository.Gdk = types.SimpleNamespace(RGBA=Widget)
repository.GLib = types.SimpleNamespace()
sys.modules["gi"] = gi
sys.modules["gi.repository"] = repository
spec = importlib.util.spec_from_file_location(
    "guard", Path(__file__).resolve().parents[3] / "roles/kiosk/files/stagebox-boot-guard.py"
)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
root = Path(sys.argv[1])
module.MESSAGES_FILE = root / "messages.conf"
module.STATE_FILE = root / "guard-state"
module.MESSAGES_FILE.write_text("starting=Test starting\nrecovering=Test recovering\nunavailable=Test unavailable\n")
module.STATE_FILE.write_text("mode=" + sys.argv[2] + "\n")
window = module.BootGuard()
window.refresh()
print(
    json.dumps(
        {
            "text": window._label.text,
            "calls": calls,
            "swallows": {name: callback(None, None) for name, callback in events.items()},
        }
    )
)
