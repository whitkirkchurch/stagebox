"""Thin HTTP boundary and static dashboard, sharing the production controller."""

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict

from stagebox.config import Configuration
from stagebox.controller import Controller, SessionCapacityError
from stagebox.maintenance import PAGE_PATHS, MaintenanceSession
from stagebox.runtime import Runtime


class Intent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: str
    scene: str = ""
    layer: str = ""
    device: str = ""
    digit: str = ""
    field: str = ""
    value: str = ""


def create_app(controller: Controller, *, hardware: bool = True) -> FastAPI:
    runtime = Runtime(controller)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if hardware:
            await runtime.start()
        try:
            yield
        finally:
            if hardware:
                await runtime.stop()

    app = FastAPI(title="Stagebox", lifespan=lifespan, docs_url=None, redoc_url=None)
    app.state.controller = controller
    assets = Path(__file__).parent / "static"
    app.mount("/assets", StaticFiles(directory=assets), name="assets")

    def session(request: Request, response: Response) -> tuple[str, MaintenanceSession]:
        try:
            identity, client = controller.session(request.cookies.get("stagebox_session"))
        except SessionCapacityError as error:
            raise HTTPException(503, str(error)) from error
        client.kiosk = request.client is not None and request.client.host in ("127.0.0.1", "::1", "testclient")
        # A browser session cookie stays valid while the kiosk is open; server-side idle expiry is authoritative.
        response.set_cookie("stagebox_session", identity, httponly=True, samesite="strict")
        response.headers["Cache-Control"] = "no-store"
        return identity, client

    def same_origin(request: Request) -> None:
        origin = request.headers.get("origin")
        if origin and origin != f"{request.url.scheme}://{request.headers.get('host')}":
            raise HTTPException(403, "Cross-origin actions are not allowed")

    @app.get("/")
    @app.get("/dashboard")
    async def root() -> RedirectResponse:
        return RedirectResponse("/dashboard/home")

    @app.get("/dashboard/{page}")
    async def dashboard(page: str, request: Request) -> FileResponse:
        if page not in PAGE_PATHS.values():
            raise HTTPException(404)
        response = FileResponse(assets / "index.html")
        _, client = session(request, response)
        # Deep links do not bypass maintenance authorization.
        public_pages = {"home": "Home", "sound": "Sound", "lights": "Lighting", "help": "Help"}
        if page in public_pages and not (controller.blanked and client.kiosk):
            client.page = public_pages[page]
        if page == "mixer" and not (controller.blanked and client.kiosk):
            mixers = [scene for scene in controller.config.dashboard.scenes if scene.mixer]
            if mixers:
                if client.mixer_scene not in (scene.id for scene in mixers):
                    client.mixer_scene = mixers[0].id
                client.page = "Colour mixer"
        return response

    @app.get("/api/state")
    async def state(request: Request, response: Response) -> dict[str, object]:
        _, client = session(request, response)
        return controller.snapshot(client)

    @app.post("/api/actions")
    async def action(intent: Intent, request: Request, response: Response) -> dict[str, object]:
        same_origin(request)
        _, client = session(request, response)
        accepted = controller.action(client, intent.model_dump())
        return {"accepted": accepted, **controller.snapshot(client)}

    @app.get("/api/events")
    async def events(request: Request) -> StreamingResponse:
        response = StreamingResponse(iter(()), media_type="text/event-stream")
        identity, maintenance = session(request, response)
        client = controller.sessions[identity]

        async def stream() -> AsyncIterator[str]:
            # A response evicted before streaming starts must reconnect rather than emit detached state.
            if controller.sessions.get(identity) is not client:
                return
            client.active_streams += 1
            try:
                previous = -1
                while not await request.is_disconnected():
                    client.last_seen = controller.clock.elapsed_ms()
                    if previous != controller.revision:
                        previous = controller.revision
                        yield "data: " + json.dumps(controller.snapshot(maintenance)) + "\n\n"
                    else:
                        yield ": keepalive\n\n"
                    await asyncio.sleep(0.15)
            finally:
                client.active_streams -= 1
                client.last_seen = controller.clock.elapsed_ms()

        response.body_iterator = stream()
        response.headers["X-Accel-Buffering"] = "no"
        return response

    @app.get("/stagebox/health")
    async def health() -> JSONResponse:
        report = {**controller.model.health(), "bluetooth": controller.bluetooth.snapshot()}
        return JSONResponse(report, status_code=200 if report["ok"] else 503)

    @app.post("/stagebox/blank/{mode}")
    async def blank(mode: str, request: Request) -> dict[str, bool]:
        same_origin(request)
        if request.client is None or request.client.host not in ("127.0.0.1", "::1", "testclient"):
            raise HTTPException(403, "Display hooks are local only")
        if mode not in ("on", "off"):
            raise HTTPException(404)
        controller.blank(mode == "on")
        return {"ok": True}

    return app


def configured_app(dashboard_path: Path, site_path: Path) -> FastAPI:
    return create_app(Controller(Configuration.load(dashboard_path, site_path)))
