"""Read-only verification works while settled plugs are otherwise silent."""

import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest

from stagebox.config import SiteConfig
from stagebox.probe import power, tasmota


@pytest.mark.parametrize("grouped", [False, True])
@pytest.mark.parametrize("actual", [False, True])
def test_power_probe_requests_fresh_state_from_quiet_plugs(monkeypatch, grouped, actual):
    names = ["rack", "speakers"] if grouped else ["lights"]
    site = SiteConfig.model_validate(
        {
            "mqtt": {"host": "localhost", "port": 1883, "username": "diagnostics", "password": "unused"},
            "powerDevices": [
                {"name": name, "label": name, "topic": "power/" + name, "lighting": not grouped} for name in names
            ],
            "powerGroups": [{"name": "sound", "label": "Sound", "members": names, "delay_ms": 2000}] if grouped else [],
        }
    )
    messages = asyncio.Queue()
    events = []

    class QuietPlugs:
        def __init__(self, *args, **kwargs):
            assert kwargs["clean_session"] is True

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def subscribe(self, topic, *, qos):
            events.append(("subscribe", topic))
            assert qos == 0
            await messages.put(
                SimpleNamespace(topic=topic, payload=json.dumps({"actual": not actual}).encode(), retain=True)
            )

        async def publish(self, topic, payload, *, qos, retain):
            events.append(("publish", topic))
            assert json.loads(payload) == {} and qos == 0 and retain is False
            await messages.put(
                SimpleNamespace(
                    topic=topic.removesuffix("/get") + "/state",
                    payload=json.dumps({"actual": actual}).encode(),
                    retain=False,
                )
            )

        @property
        def messages(self):
            async def receive():
                while True:
                    yield await messages.get()

            return receive()

    monkeypatch.setattr("stagebox.probe.aiomqtt.Client", QuietPlugs)
    assert asyncio.run(asyncio.wait_for(power(site, "sound" if grouped else "lights"), 0.2)) is actual
    assert events == [("subscribe", "power/" + name + "/state") for name in names] + [
        ("publish", "power/" + name + "/get") for name in names
    ]


@pytest.mark.parametrize(
    "protected, password_accepted, reply, error",
    [
        (True, True, True, None),
        (False, True, True, "unauthenticated.*HTTP 200"),
        (True, False, True, "authenticated.*HTTP 401, expected 200"),
        (True, True, False, "MQTT: disconnected before receiving STATUS11"),
    ],
)
def test_bulb_probe_requires_protected_http_and_fresh_broker_reply(
    monkeypatch, protected, password_accepted, reply, error
):
    site = SiteConfig.model_validate(
        {"mqtt": {"host": "localhost", "port": 1883, "username": "diagnostics", "password": "unused"}}
    )
    name = "bulb-centre-se-f-t"
    password = "test-only+password&stuff"
    client = httpx.AsyncClient

    def handle(request):
        assert request.headers["Referer"] == "http://10.0.0.31/"
        command = request.url.params["cmnd"]
        if "password" not in request.url.params:
            return httpx.Response(401 if protected else 200)
        assert request.url.params["password"] == password
        if not password_accepted:
            return httpx.Response(401)
        return httpx.Response(200, json={command: "OFF" if command == "SetOption65" else f"bulb/{name}"})

    class Bulb:
        def __init__(self, *args, **kwargs):
            assert protected and password_accepted

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def subscribe(self, topic):
            assert topic == f"stat/bulb/{name}/STATUS11"

        async def publish(self, topic, payload, *, retain):
            assert (topic, payload, retain) == (f"cmnd/bulb/{name}/Status", "11", False)

        @property
        def messages(self):
            async def receive():
                yield SimpleNamespace(payload=b'{"StatusSTS": {}}', retain=True)
                if reply:
                    yield SimpleNamespace(payload=b'{"StatusSTS": {"POWER": "OFF"}}', retain=False)

            return receive()

    monkeypatch.setattr(
        "stagebox.probe.httpx.AsyncClient", lambda **kwargs: client(transport=httpx.MockTransport(handle), **kwargs)
    )
    monkeypatch.setattr("stagebox.probe.aiomqtt.Client", Bulb)
    operation = tasmota(site, name, "10.0.0.31", password)
    if error is None:
        asyncio.run(operation)
    else:
        with pytest.raises(ValueError, match=error) as failure:
            asyncio.run(operation)
        assert password not in str(failure.value)
