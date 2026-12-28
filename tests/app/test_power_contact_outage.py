import asyncio
from dataclasses import replace
from types import SimpleNamespace

import pytest
from test_bluetooth import PHONE
from test_bluetooth_readiness import power_state, receiver

from stagebox.runtime import Runtime


@pytest.mark.parametrize("grouped", [False, True])
@pytest.mark.parametrize("failure", ["device", "broker"])
def test_runtime_contact_loss_keeps_active_phone_until_power_is_confirmed_off(grouped, failure):
    async def exercise():
        controller, backend = receiver(grouped)
        power_state(controller, "on")
        runtime = Runtime(controller)

        async def restore():
            pass

        runtime.sound.output = SimpleNamespace(restore=restore)
        await runtime.sound.prepare_test()
        phone = replace(PHONE, paired=True, connected=True)
        controller.bluetooth.device = phone
        backend.items = [phone]
        assert controller.bluetooth.can_connect()

        if failure == "broker":
            controller.mqtt_link(False)
        else:
            controller.mqtt_report("power/" + ("speakers" if grouped else "sound") + "/online", "false", False)
        # Reproduce the production order: controller/power tick, sound tick, receiver refresh.
        await runtime._tick()
        await controller.bluetooth.refresh()
        assert controller.output_state.ready
        assert controller.bluetooth.device == phone
        assert backend.events == []
        assert not controller.bluetooth.can_connect()
        with pytest.raises(PermissionError):
            controller.bluetooth.authorize(replace(PHONE, path="/other", paired=False), None)

        # A confirmed power loss still invalidates playback and disconnects safely.
        if failure == "broker":
            controller.mqtt_link(True)
        for name in controller.power.states:
            controller.mqtt_report("power/" + name + "/state", '{"actual":true,"session":"boot","sequence":1}', False)
        await runtime._tick()
        await controller.bluetooth.refresh()
        assert controller.bluetooth.device == phone
        name = "speakers" if grouped else "sound"
        controller.mqtt_report("power/" + name + "/state", '{"actual":false,"session":"boot","sequence":2}', False)
        await runtime._tick()
        await controller.bluetooth.refresh()
        assert not controller.output_state.ready
        assert controller.bluetooth.device is None
        assert backend.events == [("stop", PHONE.path), ("disconnect", PHONE.path)]
        await runtime.sound.stop()
        await controller.bluetooth.stop()

    asyncio.run(exercise())
