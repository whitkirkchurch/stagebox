"""Lifespan-managed tasks and paced, ordered QLC shutdown execution."""

import asyncio
import logging
from contextlib import suppress

from stagebox.audio import AudioPlayer
from stagebox.audio_shutdown import SoundShutdown
from stagebox.bluetooth_runtime import BluetoothReceiver
from stagebox.controller import Controller
from stagebox.health_checks import HealthChecks
from stagebox.state import HardwareCommand, PowerCommand, PowerQuery, PowerRelease, QlcCommand
from stagebox.transports import HostCommands, MqttClient, QlcClient, periodic

logger = logging.getLogger(__name__)
QLC_POLL_SECONDS = 120
QLC_REPLY_TIMEOUT_MS = 30_000


class Runtime:
    def __init__(self, controller: Controller) -> None:
        self.controller = controller
        self.qlc = QlcClient(controller)
        self.mqtt = MqttClient(controller)
        self.host = HostCommands(controller.config.site)
        self.health_checks = HealthChecks(controller)
        self.queue: asyncio.Queue[QlcCommand | PowerRelease] = asyncio.Queue(maxsize=2048)
        self.mqtt_pending: dict[str, PowerCommand | PowerQuery] = {}
        self.mqtt_wakeup = asyncio.Event()
        self.tasks: list[asyncio.Task[None]] = []
        self.host_tasks: set[asyncio.Task[None]] = set()
        self.audio = AudioPlayer(controller)
        self.bluetooth = BluetoothReceiver(controller)
        self.sound = SoundShutdown(controller, self.audio, self.bluetooth)

    def enqueue(self, commands: list[HardwareCommand]) -> None:
        for command in commands:
            if isinstance(command, (PowerCommand, PowerQuery)):
                self.mqtt_pending[command.topic.rsplit("/", 1)[0]] = command
                self.mqtt_wakeup.set()
                continue
            try:
                self.queue.put_nowait(command)
            except asyncio.QueueFull:
                # Dropping a stop must never allow its release to cut mains.
                self.discard_queued()
                logger.error("Hardware queue exhausted; shutdown sequencing will be reconciled")
                return

    def host_action(self, action: str) -> None:
        if action == "qlcRestart":
            self.health_checks.dmx.prepare_manual_restart()
        task = asyncio.create_task(self._host(action))
        self.host_tasks.add(task)
        task.add_done_callback(self.host_tasks.discard)

    def discard_queued(self) -> None:
        self.controller.power.recover_shutdowns()
        self.controller.lighting.interrupted()
        self.mqtt_pending.clear()
        while not self.queue.empty():
            self.queue.get_nowait()

    async def _host(self, action: str) -> None:
        if action == "qlcRestart":
            await self.health_checks.dmx.manual_restart()
            return
        try:
            raw = await self.host.execute(action)
            if action == "info":
                for client in self.controller.sessions.values():
                    client.maintenance.format_host_info(raw)
                self.controller.changed()
        except (OSError, TimeoutError):
            logger.warning("Host helper %s unavailable", action)

    async def _drain(self) -> None:
        while True:
            command = await self.queue.get()
            if isinstance(command, QlcCommand):
                if not self.controller.lighting.sending(command, self.controller.power.powered):
                    continue
                if not await self.qlc.send(command.payload):
                    # A lost stop cannot be followed by an OFF release.
                    self.discard_queued()
                await asyncio.sleep(0.05)
            elif isinstance(command, PowerRelease):
                self.enqueue(self.controller.power.publish(command.device, command.barrier))

    async def _drain_mqtt(self) -> None:
        while True:
            await self.mqtt_wakeup.wait()
            self.mqtt_wakeup.clear()
            while self.mqtt_pending:
                name = next(iter(self.mqtt_pending))
                await self.mqtt.send(self.mqtt_pending.pop(name))

    async def _tick(self) -> None:
        self.controller.tick()
        self.sound.tick()
        started = self.controller.lighting.request_started
        if started is not None and self.controller.clock.elapsed_ms() - started >= QLC_REPLY_TIMEOUT_MS:
            # Replies carry no request ID. Reconnect before accepting more
            # evidence after a timeout, so late replies cannot cross queries.
            if self.qlc.connection is not None:
                await self.qlc.connection.close()

    async def _poll(self) -> None:
        if self.controller.lighting.connected:
            if self.controller.lighting.discovering or self.controller.lighting.poll_current is not None:
                return
            self.enqueue([QlcCommand("QLC+API|getFunctionsList")])

    async def start(self) -> None:
        site = self.controller.config.site
        if site.qlc_url is None or (site.powerDevices and site.mqtt is None):
            raise ValueError("A QLC URL and MQTT settings for configured supplies are required")
        self.controller.emit = self.enqueue
        self.controller.host_action = self.host_action
        self.controller.discard_queued = self.discard_queued
        self.controller.audio_action = self.audio.action
        self.controller.sound_shutdown = self.sound.action
        self.tasks = [
            asyncio.create_task(coro)
            for coro in (
                self.bluetooth.run(),
                self.qlc.run(),
                self.mqtt.run(),
                self._drain(),
                self._drain_mqtt(),
                periodic(1, self._tick),
                periodic(QLC_POLL_SECONDS, self._poll),
                self.health_checks.run(),
            )
        ]

    async def stop(self) -> None:
        await self.sound.stop()
        await self.audio.stop()
        for task in [*self.tasks, *self.host_tasks]:
            task.cancel()
        for task in [*self.tasks, *self.host_tasks]:
            with suppress(asyncio.CancelledError):
                await task
        self.controller.emit = lambda commands: None
        self.controller.host_action = lambda action: None
        self.controller.discard_queued = lambda: None
        self.controller.audio_action = lambda action: None
        self.controller.sound_shutdown = self.controller.finish_audio_shutdown
