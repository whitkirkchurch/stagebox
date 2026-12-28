"""Exercise convergence against a separate QLC state, including paced queues."""

import pytest
from test_mixer import DEFAULT, mixer_controller, select

from stagebox.state import QlcCommand

RAINBOW = "stagebox hall mixer rainbow random mixed fade fast"
RGB = "stagebox hall mixer rgb random mixed fade fast"


class Qlc:
    def __init__(self):
        self.controller, self.session, self.queue = mixer_controller(dispatch=False)
        self.lighting = self.controller.lighting
        self.actual = {"stagebox stage brightness full", "stagebox hall brightness full"}
        self.lighting.observed["stagebox stage brightness full"] = True
        self.sent = []
        self.controller.discard_queued = self.queue.clear

    def choose(self, scene):
        assert self.controller.action(self.session, {"action": "startScene", "scene": scene})

    def notice(self, cue, state):
        self.controller.qlc_report(f"FUNCTION|{self.lighting.by_name[cue]}|{state}")

    def drain(self, count=1000, *, drop=None):
        while self.queue and count:
            count -= 1
            command = self.queue.pop(0)
            if not isinstance(command, QlcCommand) or not self.lighting.sending(command, self.controller.power.powered):
                continue
            parts = command.payload.split("|")
            if parts[1] == "setFunctionStatus":
                cue, on = self.lighting.by_id[int(parts[2])], parts[3] == "1"
                self.sent.append((cue, on))
                if (cue, on) == drop:
                    continue
                if on:
                    self.actual.add(cue)
                else:
                    self.actual.discard(cue)
            elif parts[1] == "getFunctionStatus":
                cue = self.lighting.by_id[int(parts[2])]
                self.controller.qlc_report(
                    "QLC+API|getFunctionStatus|" + ("Running" if cue in self.actual else "Stopped")
                )

    def discover(self, *, missing=None, offset=0):
        names = [name for name in self.lighting.by_name if name != missing]
        payload = "|".join(f"{i + offset}|{name}" for i, name in enumerate(names, 1))
        self.controller.qlc_report("QLC+API|getFunctionsList|" + payload)

    def scan(self):
        self.discover()
        self.drain()
        assert not self.queue


@pytest.mark.parametrize("delivered", [0, 1, 2, 1000])
@pytest.mark.parametrize("palette", ["rainbow", "rgb", "spooky"])
def test_white_and_mixer_round_trips_converge_despite_delayed_notifications(delivered, palette):
    qlc = Qlc()
    for scene in ("hall-white", "hall-mix", "hall-white"):
        qlc.choose(scene)
        qlc.drain(delivered)
    # The notifications for the first White start arrive before the last
    # queued White start. They cannot hide it from the next selection.
    qlc.notice("stagebox hall colour white", "Running")
    qlc.notice("stagebox hall colour white", "Stopped")
    assert select(qlc.controller, qlc.session, field="palette", value=palette)
    for cue in (RAINBOW, RGB, "stagebox hall colour white"):
        qlc.notice(cue, "Running")
        qlc.notice(cue, "Stopped")
    qlc.drain()
    target = f"stagebox hall mixer {palette} random mixed fade fast"
    assert qlc.actual == {"stagebox stage brightness full", "stagebox hall brightness full", target}
    qlc.scan()
    assert qlc.lighting.pending == {}
    before = qlc.sent.copy()
    assert select(qlc.controller, qlc.session)
    qlc.drain()
    assert qlc.sent == before
    assert not any(cue.startswith("stage ") for cue, _ in qlc.sent)


@pytest.mark.parametrize("on", [False, True])
def test_monitor_outage_drops_unsent_transition_and_reconciles_without_reconnect(on):
    qlc = Qlc()
    cue = "stagebox stage brightness full"
    lighting = qlc.lighting
    lighting.desired[cue] = lighting.observed[cue] = on
    # Forced transitions can have an observation already matching the target.
    command = lighting.reconcile(True, stop=[cue])[0]
    revision = command.revision
    lighting.dmx_status = "failed"
    assert not lighting.sending(command, True)
    assert cue not in lighting.pending
    assert cue not in lighting.observed
    assert lighting.desired[cue] == on
    assert lighting.reconcile(True) == []
    # The monitor recovers on the same launch, without rediscovery or a poll.
    lighting.dmx_status = "healthy"
    qlc.queue.extend(lighting.reconcile(True))
    assert lighting.pending[cue].revision > revision
    qlc.drain()
    assert (cue, on) in qlc.sent
    assert (cue in qlc.actual) == on


@pytest.mark.parametrize("protected", ["sent", "newer"])
def test_monitor_outage_does_not_clear_sent_or_newer_pending_transition(protected):
    qlc = Qlc()
    cue = "stagebox stage brightness full"
    lighting = qlc.lighting
    lighting.desired[cue] = False
    command = lighting.reconcile(True)[0]
    if protected == "sent":
        assert lighting.sending(command, True)
    else:
        lighting.desired[cue] = True
        lighting.reconcile(True, stop=[cue])
    pending = lighting.pending[cue]
    lighting.observed[cue] = True
    lighting.dmx_status = "recovering"
    assert not lighting.sending(command, True)
    assert lighting.pending[cue] is pending
    assert lighting.observed[cue]


def test_rapid_queued_options_only_start_the_latest_target():
    qlc = Qlc()
    for palette in ("rainbow", "rgb", "spooky", "rainbow"):
        assert select(qlc.controller, qlc.session, field="palette", value=palette)
    qlc.drain()
    assert [(cue, on) for cue, on in qlc.sent if on and cue.startswith("stagebox hall mixer ")] == [(RAINBOW, True)]
    assert qlc.actual == {"stagebox stage brightness full", "stagebox hall brightness full", RAINBOW}


def test_fresh_poll_retries_a_lost_start_without_requiring_a_notification():
    qlc = Qlc()
    assert select(qlc.controller, qlc.session, field="palette", value="rgb")
    qlc.drain(drop=(RGB, True))
    assert RGB not in qlc.actual
    for _ in range(5):
        assert qlc.lighting.reconcile(True) == []
    qlc.scan()
    assert qlc.actual == {"stagebox stage brightness full", "stagebox hall brightness full", RGB}
    qlc.scan()
    assert qlc.lighting.pending == {}
    before = qlc.sent.copy()
    qlc.scan()
    assert qlc.sent == before


@pytest.mark.parametrize("status", ["Running", "Stopped"])
def test_in_flight_poll_cannot_confirm_a_newer_round_trip_selection(status):
    qlc = Qlc()
    qlc.choose("hall-mix")
    qlc.drain()
    qlc.lighting.poll_queue = [qlc.lighting.by_name[RAINBOW]]
    assert qlc.lighting.sending(qlc.lighting._next_poll()[0], True)
    assert select(qlc.controller, qlc.session, field="palette", value="rgb")
    qlc.choose("hall-white")
    qlc.choose("hall-mix")
    qlc.controller.qlc_report("QLC+API|getFunctionStatus|" + status)
    assert qlc.lighting.pending[RGB].on
    qlc.drain()
    qlc.scan()
    assert qlc.actual == {"stagebox stage brightness full", "stagebox hall brightness full", RGB}
    qlc.notice(RGB, "Stopped")
    before = qlc.sent.copy()
    qlc.choose("hall-mix")
    qlc.drain()
    assert qlc.sent == before


def test_lost_replacement_and_missing_target_recover_against_remapped_ids():
    qlc = Qlc()
    qlc.choose("hall-mix")
    qlc.scan()
    assert select(qlc.controller, qlc.session, field="palette", value="rgb")
    functions = list(qlc.lighting.by_name)
    qlc.controller.replace_config(qlc.controller.config)
    qlc.controller.qlc_link(False)
    qlc.controller.qlc_link(True)
    # The replacement never reached QLC. Its target is absent on reconnect.
    payload = "|".join(f"{i}|{cue}" for i, cue in enumerate(functions, 100) if cue != RGB)
    qlc.controller.qlc_report("QLC+API|getFunctionsList|" + payload)
    qlc.drain()
    assert qlc.actual == {"stagebox stage brightness full", "stagebox hall brightness full", RAINBOW}
    payload = "|".join(f"{i}|{cue}" for i, cue in enumerate(functions, 200))
    qlc.controller.qlc_report("QLC+API|getFunctionsList|" + payload)
    qlc.drain()
    assert qlc.actual == {"stagebox stage brightness full", "stagebox hall brightness full", RGB}


def test_target_removed_before_dispatch_preserves_working_lighting_until_recovery():
    qlc = Qlc()
    qlc.choose("hall-white")
    qlc.scan()
    assert select(qlc.controller, qlc.session, field="palette", value="rgb")
    functions = list(qlc.lighting.by_name)
    qlc.discover(missing=RGB)
    qlc.drain()
    assert qlc.actual == {
        "stagebox stage brightness full",
        "stagebox hall brightness full",
        "stagebox hall colour white",
    }
    payload = "|".join(f"{i}|{cue}" for i, cue in enumerate(functions, 1))
    qlc.controller.qlc_report("QLC+API|getFunctionsList|" + payload)
    qlc.drain()
    assert qlc.actual == {"stagebox stage brightness full", "stagebox hall brightness full", RGB}


def test_repeated_shutdown_batches_keep_their_stop_requests_valid():
    qlc = Qlc()
    qlc.choose("hall-mix")
    qlc.drain()
    first = qlc.lighting.action("stopAll")
    second = qlc.lighting.action("stopAll")
    for batch in (first, second):
        assert len(batch) == len(qlc.lighting.by_name)
        assert all(qlc.lighting.sending(command, False) for command in batch)


def test_discovery_id_changes_do_not_leave_obsolete_commands_pending():
    qlc = Qlc()
    assert select(qlc.controller, qlc.session, field="palette", value="spooky")
    qlc.scan()
    functions = list(qlc.lighting.by_name)
    assert select(qlc.controller, qlc.session, field="palette", value="rgb")
    qlc.discover(missing=RGB, offset=100)
    qlc.drain()
    assert qlc.actual == {
        "stagebox stage brightness full",
        "stagebox hall brightness full",
        "stagebox hall mixer spooky random mixed fade fast",
    }
    payload = "|".join(f"{i}|{cue}" for i, cue in enumerate(functions, 200))
    qlc.controller.qlc_report("QLC+API|getFunctionsList|" + payload)
    qlc.drain()
    assert qlc.actual == {"stagebox stage brightness full", "stagebox hall brightness full", RGB}


def test_power_cycle_while_disconnected_cannot_adopt_or_restart_old_output():
    qlc = Qlc()
    functions = list(qlc.lighting.by_name)
    qlc.actual.add(RGB)
    qlc.notice(RGB, "Running")
    assert qlc.lighting.mixer_choices["hall-mix"]["palette"] == "rgb"
    qlc.controller.qlc_link(False)
    qlc.controller.power.report("power/lights/state", {"actual": False, "session": "boot", "sequence": 1})
    qlc.controller.power.report("power/lights/state", {"actual": True, "session": "boot", "sequence": 2})
    qlc.controller.qlc_link(True)
    payload = "|".join(f"{i}|{cue}" for i, cue in enumerate(functions, 1))
    qlc.controller.qlc_report("QLC+API|getFunctionsList|" + payload)
    qlc.drain()
    assert qlc.actual == set()
    assert qlc.lighting.mixer_choices["hall-mix"] == DEFAULT
    assert all(not on for _, on in qlc.sent)


@pytest.mark.parametrize("remembered", [False, True])
def test_missing_current_combination_does_not_block_panel_or_change_white(remembered):
    qlc = Qlc()
    if remembered:
        assert select(qlc.controller, qlc.session, field="palette", value="rgb")
    qlc.choose("hall-white")
    qlc.drain()
    missing = RGB if remembered else RAINBOW
    del qlc.lighting.by_name[missing]
    before = qlc.sent.copy()
    assert select(qlc.controller, qlc.session)
    assert qlc.session.page == "Colour mixer"
    qlc.drain()
    assert qlc.actual == {
        "stagebox stage brightness full",
        "stagebox hall brightness full",
        "stagebox hall colour white",
    }
    assert qlc.sent == before
    options = qlc.controller.model.mixer_sections("hall-mix")[0]["buttons"]
    assert not next(option for option in options if option["active"])["enabled"]
    assert select(qlc.controller, qlc.session, field="palette", value="spooky")
    qlc.drain()
    assert qlc.actual == {
        "stagebox stage brightness full",
        "stagebox hall brightness full",
        "stagebox hall mixer spooky random mixed fade fast",
    }
