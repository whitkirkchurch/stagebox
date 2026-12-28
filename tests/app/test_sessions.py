"""Exercise idle kiosks through the real event iterator and HTTP action routes."""

import asyncio
import json

from fastapi.testclient import TestClient
from starlette.requests import Request
from test_deadlines import FakeClock
from test_services import services

from stagebox.controller import SESSION_IDLE_MS, SESSION_LIMIT, Controller
from stagebox.web import create_app


def application():
    config, _, _ = services()
    clock = FakeClock()
    controller = Controller(config, clock)
    controller.lighting.connected = True
    app = create_app(controller, hardware=False)
    return controller, clock, app


async def event_stream(app, identity):
    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    request = Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/api/events",
            "scheme": "http",
            "headers": [(b"cookie", f"stagebox_session={identity}".encode())],
        },
        receive,
    )
    route = next(route for route in app.routes if getattr(route, "path", None) == "/api/events")
    response = await route.endpoint(request)
    return response.body_iterator


def test_idle_live_stream_and_later_pin_action_keep_the_same_session():
    async def exercise():
        controller, clock, app = application()
        client = TestClient(app)
        first = client.get("/api/state")
        cookie = first.headers["set-cookie"].lower()
        assert "max-age" not in cookie and "expires=" not in cookie
        assert "httponly" in cookie and "samesite=strict" in cookie
        identity = client.cookies["stagebox_session"]
        state = controller.sessions[identity]
        stream = await event_stream(app, identity)
        try:
            assert json.loads((await anext(stream)).removeprefix("data: "))["pinOpen"] is False
            clock.elapsed += SESSION_IDLE_MS + 1
            controller.session(None)  # Another request triggers idle-session pruning.
            assert controller.sessions[identity] is state
            opened = client.post("/api/actions", json={"action": "openPin"}).json()
            assert opened["pinOpen"] is True
            assert client.cookies["stagebox_session"] == identity
            client.post("/api/actions", json={"action": "pinDigit", "digit": "1"})
            update = json.loads((await anext(stream)).removeprefix("data: "))
            assert update["page"] == "PIN entry" and update["pinDisplay"] == "•"
            assert state.last_seen == clock.elapsed
        finally:
            await stream.aclose()
            client.close()
        assert state.active_streams == 0
        clock.elapsed += SESSION_IDLE_MS + 1
        with TestClient(app) as reconnect:
            reconnect.cookies.set("stagebox_session", identity, domain="testserver.local", path="/")
            assert reconnect.get("/api/state").status_code == 200
            assert reconnect.cookies["stagebox_session"] != identity
        assert identity not in controller.sessions

    asyncio.run(exercise())


def test_capacity_rejects_new_clients_without_evicting_active_streams():
    async def exercise():
        controller, _, app = application()
        identity, _ = controller.session(None)
        stream = await event_stream(app, identity)
        await anext(stream)
        try:
            for _ in range(SESSION_LIMIT - 1):
                other, _ = controller.session(None)
                controller.sessions[other].active_streams = 1
            with TestClient(app) as extra:
                assert extra.get("/api/state").status_code == 503
            assert len(controller.sessions) == SESSION_LIMIT
            assert identity in controller.sessions
            assert (await anext(stream)).startswith(": keepalive")
        finally:
            await stream.aclose()

    asyncio.run(exercise())


def test_response_evicted_before_streaming_does_not_emit_stale_state():
    async def exercise():
        controller, clock, app = application()
        identity, _ = controller.session(None)
        stream = await event_stream(app, identity)
        clock.elapsed += SESSION_IDLE_MS + 1
        controller.session(None)
        assert identity not in controller.sessions
        assert [part async for part in stream] == []

    asyncio.run(exercise())


def test_remote_controls_remain_available_while_the_kiosk_sleeps():
    controller, _, app = application()
    with TestClient(app) as kiosk, TestClient(app, client=("192.0.2.1", 1234)) as remote:
        remote.get("/dashboard/sound")
        controller.blank(True)
        assert kiosk.get("/api/state").json()["page"] == "Wake shield"
        assert remote.get("/api/state").json()["page"] == "Sound"
        assert remote.post("/api/actions", json={"action": "showHelp"}).json()["accepted"]
        controller.blank(False)
        assert remote.get("/api/state").json()["page"] == "Help"
