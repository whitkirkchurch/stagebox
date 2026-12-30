"""Read-only deployed hardware probes; no power or lighting commands are published."""

import argparse
import asyncio
import json
import re
import sys
from ipaddress import IPv4Address
from pathlib import Path

import aiomqtt
import httpx
from websockets.asyncio.client import connect

from stagebox.config import SiteConfig


async def power(site: SiteConfig, name: str) -> bool:
    mqtt = site.mqtt
    if mqtt is None:
        raise ValueError("MQTT is not configured")
    group = next((g for g in site.powerGroups if g.name == name), None)
    devices = [d for d in site.powerDevices if d.name in (group.members if group else [name])]
    if not devices:
        raise ValueError("unknown power device")
    outputs: dict[str, bool] = {}
    async with aiomqtt.Client(
        mqtt.host, mqtt.port, username=mqtt.username, password=mqtt.password, clean_session=True
    ) as client:
        for device in devices:
            await client.subscribe(device.topic + "/state", qos=0)
        for device in devices:
            await client.publish(device.topic + "/get", "{}", qos=0, retain=False)
        async for message in client.messages:
            if message.retain or not isinstance(message.payload, bytes):
                continue
            try:
                report = json.loads(message.payload)
            except ValueError:
                continue
            if not isinstance(report, dict) or type(report.get("actual")) is not bool:
                continue
            outputs[str(message.topic)] = report["actual"]
            if len(outputs) == len(devices) and len(set(outputs.values())) == 1:
                return report["actual"] is True
    raise OSError("MQTT connection closed before output confirmation")


async def running(site: SiteConfig) -> list[str]:
    if site.qlc_url is None:
        raise ValueError("QLC URL is required")
    async with connect(site.qlc_url, open_timeout=5) as ws:
        await ws.send("QLC+API|getFunctionsList")
        while True:
            payload = await ws.recv()
            if isinstance(payload, str) and payload.startswith("QLC+API|getFunctionsList|"):
                break
        parts = payload.split("|")
        names = []
        for i in range(2, len(parts) - 1, 2):
            await ws.send("QLC+API|getFunctionStatus|" + parts[i])
            while True:
                answer = await ws.recv()
                if isinstance(answer, str) and answer.startswith("QLC+API|getFunctionStatus|"):
                    if answer.split("|")[2] == "Running":
                        names.append(parts[i + 1])
                    break
        return names


async def tasmota(site: SiteConfig, name: str, address: str, password: str) -> None:
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,20}", name) or site.mqtt is None:
        raise ValueError("Invalid Tasmota name or missing broker configuration")
    url = f"http://{IPv4Address(address)}"
    topic = f"bulb/{name}"
    async with httpx.AsyncClient(timeout=5, trust_env=False, headers={"Referer": f"{url}/"}) as http:

        async def query(command: str, *, authenticated: bool) -> httpx.Response:
            params = {"cmnd": command}
            if authenticated:
                params.update(user="admin", password=password)
            phase = f"{command} ({'authenticated' if authenticated else 'unauthenticated'})"
            try:
                response = await http.get(f"{url}/cm", params=params)
            except httpx.HTTPError as exc:
                raise ValueError(f"{phase}: HTTP request failed ({type(exc).__name__})") from None
            expected_status = 200 if authenticated else 401
            if response.status_code != expected_status:
                raise ValueError(f"{phase}: HTTP {response.status_code}, expected {expected_status}")
            return response

        await query("SetOption65", authenticated=False)
        for command, expected in (("SetOption65", "OFF"), ("Topic", topic)):
            response = await query(command, authenticated=True)
            try:
                report = response.json()
            except ValueError:
                raise ValueError(f"{command}: authenticated HTTP response was not JSON") from None
            if not isinstance(report, dict) or report.get(command) != expected:
                raise ValueError(f"{command}: expected {expected}")

    mqtt = site.mqtt
    try:
        async with asyncio.timeout(10):
            async with aiomqtt.Client(mqtt.host, mqtt.port, username=mqtt.username, password=mqtt.password) as client:
                await client.subscribe(f"stat/{topic}/STATUS11")
                await client.publish(f"cmnd/{topic}/Status", "11", retain=False)
                async for message in client.messages:
                    if not message.retain and isinstance(message.payload, bytes):
                        try:
                            report = json.loads(message.payload)
                        except ValueError:
                            continue
                        if isinstance(report, dict) and isinstance(report.get("StatusSTS"), dict):
                            return
    except TimeoutError:
        raise ValueError("MQTT: no fresh STATUS11 reply within 10 seconds") from None
    except (OSError, aiomqtt.MqttError) as exc:
        raise ValueError(f"MQTT: broker request failed ({type(exc).__name__})") from None
    raise ValueError("MQTT: disconnected before receiving STATUS11")


def main() -> None:
    parser = argparse.ArgumentParser(description="Read-only Stagebox hardware probe")
    parser.add_argument("site", type=Path)
    parser.add_argument("mode", choices=("power", "running", "tasmota"))
    parser.add_argument("device", nargs="?")
    args = parser.parse_args()
    site = SiteConfig.model_validate_json(args.site.read_text())

    async def execute() -> None:
        if args.mode == "power":
            print(str(await asyncio.wait_for(power(site, args.device or ""), 10)).lower())
        elif args.mode == "running":
            for name in await asyncio.wait_for(running(site), 15):
                print(name)
        else:
            try:
                target = json.load(sys.stdin)
                name, address, password = (target[key] for key in ("name", "address", "password"))
                if not all(isinstance(value, str) for value in (name, address, password)):
                    raise TypeError
                IPv4Address(address)
            except (ValueError, KeyError, TypeError):
                raise SystemExit("Invalid Tasmota verification input") from None
            try:
                await tasmota(site, name, address, password)
            except ValueError as exc:
                raise SystemExit(str(exc)) from None

    asyncio.run(execute())


if __name__ == "__main__":
    main()
