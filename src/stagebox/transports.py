"""Single-owner hardware connections with clean sessions and no offline action queue."""

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable

import aiomqtt
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import WebSocketException

from stagebox.config import SiteConfig
from stagebox.controller import Controller
from stagebox.state import PowerCommand, PowerQuery

logger = logging.getLogger(__name__)


class QlcClient:
    def __init__(self, controller: Controller) -> None:
        self.controller = controller
        self.connection: ClientConnection | None = None

    async def run(self) -> None:
        url = self.controller.config.site.qlc_url
        if url is None:
            raise ValueError("QLC URL is required")
        while True:
            try:
                async with connect(url, open_timeout=5, max_size=1_048_576) as connection:
                    self.connection = connection
                    self.controller.qlc_link(True)
                    async for message in connection:
                        if isinstance(message, str):
                            self.controller.qlc_report(message)
            except (OSError, WebSocketException, TimeoutError):
                logger.warning("QLC connection unavailable")
            finally:
                self.connection = None
                self.controller.qlc_link(False)
            await asyncio.sleep(1)

    async def send(self, payload: str) -> bool:
        connection = self.connection
        if connection is None:
            return False
        try:
            await connection.send(payload)
            return connection is self.connection
        except (OSError, WebSocketException):
            self.controller.qlc_link(False)
            return False


class MqttClient:
    def __init__(self, controller: Controller) -> None:
        self.controller = controller
        self.connection: aiomqtt.Client | None = None

    async def run(self) -> None:
        config = self.controller.config.site
        if not config.powerDevices:
            return
        if config.mqtt is None:
            raise ValueError("MQTT configuration is required for power devices")
        mqtt = config.mqtt
        while True:
            try:
                async with aiomqtt.Client(
                    mqtt.host,
                    mqtt.port,
                    username=mqtt.username,
                    password=mqtt.password,
                    clean_session=True,
                    keepalive=15,
                    timeout=5,
                    max_queued_incoming_messages=256,
                ) as connection:
                    for device in config.powerDevices:
                        await connection.subscribe([(device.topic + "/state", 0), (device.topic + "/online", 0)])
                    self.connection = connection
                    self.controller.mqtt_link(True)
                    async for message in connection.messages:
                        if isinstance(message.payload, bytes):
                            try:
                                payload = message.payload.decode("utf-8")
                            except UnicodeDecodeError:
                                continue
                            self.controller.mqtt_report(str(message.topic), payload, message.retain)
            except (aiomqtt.MqttError, OSError):
                logger.warning("MQTT connection unavailable")
            finally:
                self.connection = None
                self.controller.mqtt_link(False)
            await asyncio.sleep(1)

    async def send(self, command: PowerCommand | PowerQuery) -> None:
        connection = self.connection
        if connection is None or not self.controller.power.valid(command):
            return
        try:
            payload = {} if isinstance(command, PowerQuery) else {"session": command.session, "on": command.on}
            payload["request"] = self.controller.power.request(command)
            await connection.publish(command.topic, json.dumps(payload), qos=0, retain=False)
        except aiomqtt.MqttError:
            self.controller.mqtt_link(False)


class HostCommands:
    def __init__(self, site: SiteConfig) -> None:
        self.site = site

    async def execute(self, action: str) -> str:
        scripts = {
            "reboot": self.site.reboot_script,
            "wake": self.site.blank_dismiss_script,
            "info": self.site.host_info_script,
        }
        script = scripts[action]
        if script is None:
            raise OSError(f"host helper {action} is not configured")
        args = [script]
        if action in ("reboot", "wake"):
            args = ["sudo", "-n", *args]
        process = await asyncio.create_subprocess_exec(
            *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL
        )
        try:
            stdout, _ = await asyncio.wait_for(process.communicate(), 5)
        except TimeoutError:
            process.kill()
            await process.wait()
            raise
        if process.returncode != 0:
            raise OSError(f"host helper {action} failed")
        return stdout.decode("utf-8", errors="replace")


async def periodic(interval: float, action: Callable[[], Awaitable[None]]) -> None:
    while True:
        await asyncio.sleep(interval)
        await action()
