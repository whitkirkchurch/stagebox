"""Exercise the native transport's lifecycle, evidence and publish boundary."""

import asyncio
import json
from contextlib import suppress
from types import SimpleNamespace

from test_services import services

from stagebox.config import Configuration, SiteConfig
from stagebox.controller import Controller
from stagebox.state import PowerCommand
from stagebox.transports import MqttClient


def test_clean_sessions_scoped_subscriptions_and_no_offline_command_replay(monkeypatch):
    async def exercise():
        config, _, _ = services()
        site = SiteConfig.model_validate(
            {
                **config.site.model_dump(),
                "mqtt": {"host": "localhost", "port": 1883, "username": "test", "password": "secret"},
            }
        )
        controller = Controller(Configuration(config.dashboard, site))
        subscriptions, published, options = [], [], []
        reported = asyncio.Event()
        closed = asyncio.Event()

        class Connection:
            def __init__(self, *args, **kwargs):
                options.append((args, kwargs))

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                closed.set()

            async def subscribe(self, topics):
                subscriptions.extend(topics)

            async def publish(self, *args, **kwargs):
                published.append((args, kwargs))

            @property
            def messages(self):
                async def messages():
                    for retained, actual in [(True, True), (False, False)]:
                        yield SimpleNamespace(
                            topic="power/lights/state",
                            payload=('{"session":"boot","sequence":1,"actual":' + str(actual).lower() + "}").encode(),
                            retain=retained,
                        )
                        if retained:
                            assert controller.power.states["lights"].actual is None
                    reported.set()
                    await asyncio.Event().wait()

                return messages()

        monkeypatch.setattr("stagebox.transports.aiomqtt.Client", Connection)
        transport = MqttClient(controller)
        stale = PowerCommand("power/lights/set", "boot", True)
        await transport.send(stale)
        task = asyncio.create_task(transport.run())
        try:
            await asyncio.wait_for(reported.wait(), 1)
            assert options[0][1]["clean_session"] is True
            assert subscriptions == [("power/lights/state", 0), ("power/lights/online", 0)]
            assert published == []
            await transport.send(stale)
            assert published == []
            await transport.send(PowerCommand("power/lights/set", "boot", False))
            assert len(published) == 1
            payload = json.loads(published[0][0][1])
            assert payload.pop("request") == controller.power.states["lights"].reply.id
            assert payload == {"session": "boot", "on": False}
            assert published[0][0][0] == "power/lights/set"
            assert published[0][1] == {"qos": 0, "retain": False}
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
        assert closed.is_set() and transport.connection is None
        assert not controller.power.connected and not controller.power.states["lights"].reachable
        await transport.send(stale)
        assert len(published) == 1

    asyncio.run(exercise())
