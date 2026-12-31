"""BlueZ system-bus boundary with window-scoped Just Works pairing."""

import asyncio
import logging
from typing import Any

from dbus_fast import Message, MessageType, Variant
from dbus_fast.aio import MessageBus
from dbus_fast.constants import BusType

from stagebox.bluetooth import BluetoothService, Device

AGENT = "/org/whitkirk/Stagebox/agent"
# BlueZ authorizes its A2DP listener with Advanced Audio Distribution (110d),
# separately from the Audio Source/Sink endpoint UUIDs (110a/110b).
A2DP_SERVICES = {f"0000{profile}-0000-1000-8000-00805f9b34fb" for profile in ("110a", "110b", "110d")}
# A2DP and AVRCP only; no headset, file transfer or input profiles.
AUDIO_SERVICES = A2DP_SERVICES | {f"0000{profile}-0000-1000-8000-00805f9b34fb" for profile in ("110c", "110e", "110f")}
logger = logging.getLogger(__name__)


class BlueZ:
    def __init__(self, service: BluetoothService, adapter: str, name: str) -> None:
        self.service, self.adapter, self.name = service, "/org/bluez/" + adapter, name
        self.owner = ""
        self.bus: MessageBus | None = None
        self.tasks: set[asyncio.Task[None]] = set()

    async def call(
        self, path: str, interface: str, member: str, signature: str = "", body: list[Any] | None = None
    ) -> list[Any]:
        assert self.bus is not None
        reply = await asyncio.wait_for(
            self.bus.call(
                Message(
                    destination="org.bluez",
                    path=path,
                    interface=interface,
                    member=member,
                    signature=signature,
                    body=body or [],
                )
            ),
            5,
        )
        if self.owner and reply.sender != self.owner:
            raise OSError("BlueZ owner changed; re-register the pairing agent")
        if reply.message_type == MessageType.ERROR:
            raise OSError(reply.error_name or "BlueZ request failed")
        return reply.body

    async def connect(self) -> None:
        self.bus = await MessageBus(bus_type=BusType.SYSTEM).connect()
        owner = await self.bus.call(
            Message(
                destination="org.freedesktop.DBus",
                path="/org/freedesktop/DBus",
                interface="org.freedesktop.DBus",
                member="GetNameOwner",
                signature="s",
                body=["org.bluez"],
            )
        )
        if owner.message_type == MessageType.ERROR:
            raise OSError("BlueZ unavailable")
        self.owner = str(owner.body[0])
        self.bus.add_message_handler(self.handle)
        await self.call("/org/bluez", "org.bluez.AgentManager1", "RegisterAgent", "os", [AGENT, "NoInputNoOutput"])
        await self.call("/org/bluez", "org.bluez.AgentManager1", "RequestDefaultAgent", "o", [AGENT])
        await self.set("Powered", "b", True)
        await self.set("Alias", "s", self.name)
        await self.set("DiscoverableTimeout", "u", self.service.timeout)
        await self.set("PairableTimeout", "u", self.service.timeout)
        await self.pairing(False)

    async def set(self, name: str, signature: str, value: Any) -> None:
        await self.call(
            self.adapter,
            "org.freedesktop.DBus.Properties",
            "Set",
            "ssv",
            ["org.bluez.Adapter1", name, Variant(signature, value)],
        )

    async def pairing(self, enabled: bool) -> None:
        # Close visibility first; open it last, after Pairable is enabled.
        if not enabled:
            await self.set("Discoverable", "b", False)
        await self.set("Pairable", "b", enabled)
        if enabled:
            await self.set("Discoverable", "b", True)

    async def devices(self) -> list[Device]:
        objects = (await self.call("/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects"))[0]
        return [
            Device(
                path,
                props.get("Alias", props.get("Address")).value,
                props["Address"].value,
                props.get("Paired", Variant("b", False)).value,
                props.get("Connected", Variant("b", False)).value,
                props.get("Trusted", Variant("b", False)).value,
            )
            for path, interfaces in objects.items()
            if path.startswith(self.adapter + "/") and (props := interfaces.get("org.bluez.Device1"))
        ]

    async def remove(self, device: Device) -> None:
        # RemoveDevice terminates connections and deletes the bond, allowing a replacement.
        try:
            await self.call(self.adapter, "org.bluez.Adapter1", "RemoveDevice", "o", [device.path])
        except OSError as error:
            if "DoesNotExist" not in str(error):
                raise

    async def untrust(self, device: Device) -> None:
        await self.call(
            device.path,
            "org.freedesktop.DBus.Properties",
            "Set",
            "ssv",
            ["org.bluez.Device1", "Trusted", Variant("b", False)],
        )

    async def disconnect(self, device: Device) -> None:
        try:
            await self.call(device.path, "org.bluez.Device1", "Disconnect")
        except OSError as error:
            if "NotConnected" not in str(error) and "DoesNotExist" not in str(error):
                raise

    async def stop_playback(self, device: Device) -> None:
        objects = (await self.call("/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects"))[0]
        player = next(
            (
                path
                for path, interfaces in objects.items()
                if path.startswith(device.path + "/") and "org.bluez.MediaPlayer1" in interfaces
            ),
            None,
        )
        # Some phones offer AVRCP transport control without a browsable player object.
        path = player or device.path
        interface = "org.bluez.MediaPlayer1" if player else "org.bluez.MediaControl1"
        try:
            await self.call(path, interface, "Stop")
        except OSError:
            await self.call(path, interface, "Pause")

    def handle(self, message: Message) -> bool:
        if (
            message.sender != self.owner
            or message.path != AGENT
            or message.interface != "org.bluez.Agent1"
            or message.message_type != MessageType.METHOD_CALL
        ):
            return False
        task = asyncio.create_task(self.respond(message, self.service.pairing_id))
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return True

    async def respond(self, message: Message, pairing_id: str | None) -> None:
        assert self.bus is not None
        try:
            member = message.member
            signature = ""
            body: list[Any] = []
            if member in ("Cancel", "Release"):
                async with self.service.lock:
                    if pairing_id is not None and self.service.pairing_id == pairing_id:
                        await self.service.close_pairing()
                        self.service.message = "Pairing cancelled. Tap Connect device to try again."
                        self.service.changed()
            else:
                device = next((d for d in await self.devices() if d.path == message.body[0]), None)
                if device is None:
                    raise PermissionError("Unknown device")
                if member == "AuthorizeService":
                    profile = message.body[1]
                    if profile not in AUDIO_SERVICES:
                        raise PermissionError("Only audio and playback control are allowed")
                    if not device.paired:
                        raise PermissionError("Only bonded phones may use audio services")
                    current = self.service.stopping_device or self.service.device
                    # Stop/Pause holds the lock, including deferred cleanup after
                    # recovery has cleared the active phone. Only its target may
                    # authorize playback control without waiting on that lock.
                    if profile in A2DP_SERVICES or current is None or device.path != current.path:
                        # BlueZ can request a profile before Device1.Connected is
                        # true. Reserve the bonded phone synchronously instead of
                        # requiring a poll to have already observed its connection.
                        # Bonded profiles are independent of the completed pairing
                        # window; new bonding requests still use their arrival epoch.
                        self.service.authorize(device, self.service.pairing_id)
                elif member in ("RequestConfirmation", "RequestAuthorization"):
                    self.service.authorize_pairing(device, pairing_id)
                elif member in ("RequestPinCode", "RequestPasskey", "DisplayPasskey", "DisplayPinCode"):
                    self.service.authorize_pairing(device, pairing_id)
                    async with self.service.lock:
                        if self.service.pairing_id == pairing_id:
                            await self.service.close_pairing()
                            self.service.message = (
                                "This device requires a PIN. Use a phone that supports pairing without a PIN."
                            )
                            self.service.changed()
                    raise PermissionError("PIN-based pairing is not supported")
                else:
                    raise PermissionError("Unsupported pairing request")
            await self.bus.send(Message.new_method_return(message, signature, body))
        except (PermissionError, TimeoutError, OSError) as error:
            profile = message.body[1] if message.member == "AuthorizeService" else ""
            logger.warning("Bluetooth agent rejected %s %s: %s", message.member, profile, error)
            await self.bus.send(Message.new_error(message, "org.bluez.Error.Rejected", str(error)))

    async def stop(self) -> None:
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        if self.bus:
            self.bus.disconnect()
            self.bus = None


async def verify_receiver(site_path: str, health_url: str | None = None) -> None:
    """Read-only hardware probe: never registers an agent or opens pairing."""
    import json
    from pathlib import Path
    from urllib.error import HTTPError
    from urllib.request import urlopen

    from stagebox.config import SiteConfig

    config = SiteConfig.model_validate_json(Path(site_path).read_text()).bluetooth
    if config is None:
        raise ValueError("Bluetooth is not configured")
    if health_url:
        try:
            response = await asyncio.to_thread(urlopen, health_url, timeout=5)
        except HTTPError as error:
            if error.code != 503:
                raise
            response = error
        with response:
            health = json.loads(response.read())
        if not health.get("bluetooth", {}).get("available"):
            raise ValueError("The touchscreen Bluetooth agent is unavailable")
    backend = BlueZ(BluetoothService(lambda: None), config.adapter, config.name)
    backend.bus = await MessageBus(bus_type=BusType.SYSTEM).connect()
    try:
        properties = (
            await backend.call(
                backend.adapter, "org.freedesktop.DBus.Properties", "GetAll", "s", ["org.bluez.Adapter1"]
            )
        )[0]
        if not properties["Powered"].value or "0000110b-0000-1000-8000-00805f9b34fb" not in properties["UUIDs"].value:
            raise ValueError("The Pi must advertise an A2DP sink on its powered Bluetooth radio")
        if properties["Alias"].value != config.name:
            raise ValueError("The Pi must advertise the configured Bluetooth name")
        devices = await backend.devices()
        if sum(device.connected for device in devices) > 1:
            raise ValueError("More than one device is connected")
        if any(device.paired and device.trusted for device in devices):
            raise ValueError("Saved phones must require Stagebox authorization before connecting")
    finally:
        await backend.stop()


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Read-only Pi Bluetooth receiver verification")
    parser.add_argument("site_config")
    parser.add_argument("--health-url")
    args = parser.parse_args()
    asyncio.run(verify_receiver(args.site_config, args.health_url))
