"""Translate the existing acceptance vocabulary to production Python service boundaries.

Node identities and context keys exist only here to keep existing assertions intact.
The recorded QLC/MQTT outputs come from the production services, not a test model.
"""

import json
import sys
from dataclasses import asdict, fields

from dashboard_config import demo_dashboard

from stagebox.config import Configuration, DashboardConfig, SiteConfig
from stagebox.controller import Controller
from stagebox.lighting import Pending
from stagebox.maintenance import MaintenanceSession
from stagebox.state import DeviceState, GroupState, PendingReply, PowerCommand, PowerQuery, PowerRelease, QlcCommand


class FakeClock:
    def __init__(self, now, elapsed):
        self.now, self.elapsed = now, elapsed

    def wall_ms(self):
        return self.now

    def elapsed_ms(self):
        return self.elapsed


DEFAULT_CONFIG = demo_dashboard()
DEFAULT_CONFIG["automaticLightingPower"] = False


def dataclass_from(cls, values):
    values = dict(values)
    if cls is DeviceState and values.get("reply"):
        values["reply"] = PendingReply(**values["reply"])
    return cls(**{k: v for k, v in values.items() if k in {f.name for f in fields(cls)}})


class Adapter:
    def __init__(self, data, controller=None):
        self.data = data
        self.g = data.setdefault("globals", {})
        self.flow = data.setdefault("flow", {})
        self.records = []
        self.errors = []
        self.queue = data.get("queue", [])
        self.paused = data.get("paused", False)
        self.clock = FakeClock(data.get("now", 1000000), data.get("elapsed", 0))
        self.app = controller
        if controller is None:
            cfg = self.g.get("stageboxDashboardSceneConfig", DEFAULT_CONFIG)
            dashboard = {k: v for k, v in cfg.items() if k not in ("pin", "powerDevices", "powerGroups")}
            site = self.g.get("stageboxSite", {"pin": "1234", "powerDevices": []})
            site = {k: v for k, v in site.items() if k in ("pin", "powerDevices", "powerGroups")}
            self.app = Controller(
                Configuration(DashboardConfig.model_validate(dashboard), SiteConfig.model_validate(site)), self.clock
            )
        self.lighting, self.power = self.app.lighting, self.app.power
        if controller is None:
            # Connectivity is an external boundary; unit scenarios start with reachable internet.
            self.app.health.observe("internet", True, "Internet reachable")
            self.lighting.connected = self.g.get("stageboxQlcConnected", False)
            self.lighting.by_name = {k: int(v) for k, v in self.g.get("qlcFunctionByName", {}).items()}
            self.lighting.by_id = {identity: cue for cue, identity in self.lighting.by_name.items()}
            self.lighting.desired.update(self.g.get("stageboxDesiredCues", {}))
            self.lighting.observed.update(self.g.get("qlcObservedCues", {}))
            self.lighting.pending.update({cue: Pending(**p) for cue, p in self.g.get("qlcPendingCommands", {}).items()})
            self.lighting.revision = self.g.get("qlcCommandRevision", 0)
            self.lighting.mixer_choices.update(self.g.get("stageboxMixerChoices", {}))
            self.lighting.colour_preferences.update(self.g.get("stageboxColourPreferences", {}))
            self.lighting.poll_queue = self.g.get("qlcStatusPollQueue", [])
            self.lighting.poll_current = self.g.get("qlcStatusPollCurrent")
            evidence = self.g.get("qlcStatusPollEvidence")
            self.lighting.poll_evidence = tuple(evidence) if evidence else None
            self.lighting.discovering = self.g.get("qlcDiscovering", False)
            self.lighting.request_started = self.g.get("qlcRequestStarted")
            self.lighting.last_rx = self.g.get("stageboxQlcLastRx")
            self.power.connected = self.g.get("stageboxMqttConnected", True)
            for name in self.power.states:
                self.power.states[name] = dataclass_from(DeviceState, self.g.get("stageboxPower", {}).get(name, {}))
            self.power.groups.saved = {
                k: dataclass_from(GroupState, v) for k, v in self.g.get("stageboxPowerGroups", {}).items()
            }
        self.session = MaintenanceSession(self.clock)
        self.session.pin_draft = self.flow.get("pinDraft", "")
        self.session.pin_open = self.flow.get("pinEntryOpen", False)
        self.session.last_open = self.flow.get("adminPinAt", -1500)
        self.session.overlay_connected = self.flow.get("stageboxQlcOverlayConnected")

    def record(self, identity, payload=None, **extra):
        self.records.append({"id": identity, "msg": {"payload": payload, **extra}})

    def refresh(self):
        self.record(
            "stagebox_ui_lighting",
            {
                "sections": self.app.model.sections(),
                "unavailable": "" if self.lighting.connected else self.lighting.config.qlcUnavailableMessage,
            },
            topic="lighting-ui",
        )

    def nav(self, page=None, show=None, hide=None):
        payload = {"pages": {}}
        if page:
            payload["page"] = page
            self.session.page = page
        if show:
            payload["pages"]["show"] = show
        if hide:
            payload["pages"]["hide"] = hide
        self.record("stagebox_ui_control", payload)

    def commands(self, commands, bypass=False):
        for command in commands:
            if self.paused and not bypass and isinstance(command, (QlcCommand, PowerRelease)):
                self.queue.append({"kind": type(command).__name__, **asdict(command)})
            elif isinstance(command, QlcCommand):
                if self.lighting.sending(command, self.power.powered):
                    self.record("stagebox_qlc_ws_out", command.payload)
            elif isinstance(command, PowerRelease):
                self.commands(self.power.publish(command.device, command.barrier), bypass=True)
            elif isinstance(command, PowerQuery):
                if self.power.valid(command):
                    self.record(
                        "stagebox_power_mqtt", json.dumps({"request": self.power.request(command)}), topic=command.topic
                    )
            elif isinstance(command, PowerCommand):
                if self.power.valid(command):
                    extra = {"topic": command.topic}
                    if command.group:
                        extra.update(powerGroup=command.group, generation=command.generation)
                    self.record(
                        "stagebox_power_mqtt",
                        json.dumps(
                            {"session": command.session, "on": command.on, "request": self.power.request(command)}
                        ),
                        **extra,
                    )

    def status(self):
        report = self.app.health.report()
        self.record(
            "stagebox_ui_status_bar",
            report["summary"],
            topic="qlc-link-status",
            ui_update={"class": "connected" if report["ok"] else "disconnected"},
        )
        self.refresh()

    def send(self, identity, msg):
        payload = msg.get("payload")
        topic = msg.get("topic")
        if identity == "stagebox_lighting_action_fn":
            if isinstance(payload, str):
                try:
                    payload = json.loads(payload)
                except ValueError:
                    payload = {"action": "startScene", "scene": payload.strip()} if payload.strip() else {}
            payload = payload if isinstance(payload, dict) else {}
            if payload.get("action") in ("openMixer", "setMixerOption"):
                previous_emit = self.app.emit
                self.app.emit = self.commands
                try:
                    self.app.action(self.session, payload)
                finally:
                    self.app.emit = previous_emit
                self.refresh()
                return
            self.commands(
                self.lighting.action(
                    payload.get("action", ""), payload.get("scene", payload.get("layer", "")), self.power.powered
                )
            )
            if msg.get("powerCommand"):
                self.commands([PowerRelease(msg["powerCommand"]["device"], msg["powerCommand"]["release"])])
            self.refresh()
        elif identity == "stagebox_shelly_power_toggle_fn":
            name = (payload or {}).get("device", next(iter(self.power.states), ""))
            self.commands(self.power.toggle(name))
            self.refresh()
        elif identity == "stagebox_shelly_poll_fn":
            self.commands(self.power.tick())
            self.refresh()
        elif identity == "stagebox_power_publish_fn":
            self.commands(self.power.publish(msg.get("device", ""), msg.get("release") or None))
        elif identity == "stagebox_power_state_fn":
            if topic == "mqtt-link":
                self.power.link(bool(payload))
            else:
                self.power.report(topic, payload, msg.get("retain", False))
            self.refresh()
        elif identity == "stagebox_qlc_ws_status_fn":
            event = msg.get("status", {}).get("event")
            if event in ("connect", "disconnect", "error"):
                self.commands(self.lighting.link(event == "connect"), bypass=True)
                self.status()
        elif identity == "stagebox_qlc_reply_fn":
            self.commands(self.lighting.report(payload, self.power.powered, self.clock.wall_ms()), bypass=True)
            self.refresh()
        elif identity == "stagebox_qlc_status_rx_fn":
            self.lighting.last_rx = self.clock.wall_ms()
        elif identity == "stagebox_qlc_status_watch_fn":
            self.status()
        elif identity == "stagebox_scene_ui_sync_fn":
            self.refresh()
        elif identity == "stagebox_health_fn":
            report = self.app.model.health()
            self.record("stagebox_http_health_res", report, statusCode=200 if report["ok"] else 503)
        elif identity == "stagebox_dashboard_boot_fn":
            self.session.pin_open = False
            self.nav(
                hide=["Maintenance", "PIN entry", "Restart confirm", "Wake shield", "Help", "Lighting unavailable"]
            )
            self.refresh()
            self.status()
        elif identity in ("stagebox_help_show_fn", "stagebox_help_qr_fn"):
            if identity == "stagebox_help_show_fn":
                self.nav("Help", show=["Help"])
            self.record("stagebox_ui_help_content", self.app.model.help())
        elif identity in ("stagebox_help_back_fn", "stagebox_back_lighting_fn"):
            self.nav("Home", hide=["Help" if "help" in identity else "Maintenance"])
        elif identity == "stagebox_pin_verify_fn":
            if self.session.verify(str(payload or ""), self.app.config.site.pin):
                self.nav(
                    self.session.page, show=["Maintenance"] if self.session.authorized else None, hide=["PIN entry"]
                )
                self.record("stagebox_ui_status_bar", topic="pin-unlock")
        elif identity == "stagebox_status_bar_admin_fn":
            if topic == "admin-pin" and self.session.open_pin():
                self.nav("PIN entry", show=["PIN entry"])
                self.record("stagebox_ui_status_bar", topic="pin-lock")
        elif identity == "stagebox_maintenance_info_fn":
            self.session.format_host_info(str(payload or ""))
            self.record("stagebox_ui_maintenance_info", self.session.host_info)
        elif identity == "stagebox_ui_control":
            self.nav(payload.get("page"), **{k: payload.get("pages", {}).get(k) for k in ("show", "hide")})
        elif identity in ("stagebox_blank_show_fn", "stagebox_blank_hide_fn"):
            self.nav("Wake shield" if "show" in identity else "Home")
        elif identity == "stagebox_ui_status_bar":
            self.record(identity, payload, topic=topic)
        else:
            raise ValueError(f"Missing Python boundary binding: {identity}")

    def export(self):
        cfg = self.app.config.dashboard.model_dump(exclude_none=True)
        cfg.update(self.app.config.site.model_dump(include={"pin", "powerDevices", "powerGroups"}))
        self.g.update(
            {
                "stageboxDashboardSceneConfig": cfg,
                "stageboxQlcConnected": self.lighting.connected,
                "qlcFunctionByName": self.lighting.by_name,
                "qlcFunctionById": self.lighting.by_id,
                "qlcRunningScenes": self.lighting.active,
                "qlcObservedCues": self.lighting.observed,
                "stageboxDesiredCues": self.lighting.desired,
                "qlcPendingCommands": {cue: asdict(p) for cue, p in self.lighting.pending.items()},
                "qlcCommandRevision": self.lighting.revision,
                "stageboxLayerScene": self.lighting.remembered,
                "stageboxColourPreferences": self.lighting.colour_preferences,
                "stageboxMixerChoices": self.lighting.mixer_choices,
                "qlcStatusPollQueue": self.lighting.poll_queue,
                "qlcStatusPollCurrent": self.lighting.poll_current,
                "qlcStatusPollEvidence": self.lighting.poll_evidence,
                "qlcDiscovering": self.lighting.discovering,
                "qlcRequestStarted": self.lighting.request_started,
                "stageboxQlcLastRx": self.lighting.last_rx,
                "stageboxMqttConnected": self.power.connected,
                "stageboxPower": {
                    name: {**asdict(state), "preFail": self.power.status(name).preFail}
                    for name, state in self.power.states.items()
                },
                "stageboxPowerGroups": {name: asdict(state) for name, state in self.power.groups.saved.items()},
            }
        )
        self.flow.update(
            pinDraft=self.session.pin_draft,
            pinEntryOpen=self.session.pin_open,
            adminPinAt=self.session.last_open,
            stageboxQlcOverlayConnected=self.session.overlay_connected,
        )
        return {
            "globals": self.g,
            "flow": self.flow,
            "queue": self.queue,
            "records": self.records,
            "errors": self.errors + self.lighting.diagnostics + self.session.diagnostics,
        }


def execute(data):
    try:
        if data.get("config"):
            data["globals"]["stageboxDashboardSceneConfig"] = data["config"]
        adapter = Adapter(data)
        if data.get("operation") == "recover":
            adapter.power.recover()
        elif data.get("operation") == "groupStatus":
            group = next(g for g in adapter.power.site.powerGroups if g.name == data["group"]["name"])
            return adapter.power.groups.status(group)
        elif data.get("operation") == "validCommand":
            msg = data["msg"]
            payload = json.loads(msg["payload"])
            return adapter.power.groups.valid(
                PowerCommand(
                    msg["topic"], payload["session"], payload["on"], msg.get("powerGroup"), msg.get("generation")
                )
            )
        elif data.get("operation") == "drain":
            count = data.get("count", len(adapter.queue))
            while count and adapter.queue:
                raw = adapter.queue.pop(0)
                kind = raw.pop("kind")
                command = (QlcCommand if kind == "QlcCommand" else PowerRelease)(**raw)
                adapter.commands([command], bypass=True)
                count -= 1
        elif data.get("config"):
            adapter.power.groups.reset()
        else:
            adapter.send(data["id"], data.get("msg", {}))
        return adapter.export()
    except ValueError as error:
        return {"error": "dashboard config rejected: " + str(error)}


if __name__ == "__main__":
    for line in sys.stdin:
        try:
            print(json.dumps(execute(json.loads(line))), flush=True)
        except Exception as error:
            print(json.dumps({"error": str(error)}), flush=True)
