"""Read the five LED PWM duty cycles from provisioned Tasmota ESP32 bulbs."""

import argparse
import ipaddress
import json
import sys
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        return None


def read_pwm(address: str, password: str) -> list[int]:
    base = f"http://{ipaddress.IPv4Address(address)}"
    # GPIO 13 is Tasmota's PWM function ID. Read its five configured channels.
    channels = ",".join(f"gpio.read_pwm(gpio.pin(13,{index}))" for index in range(5))
    query = urlencode({"user": "admin", "password": password, "cmnd": f"Br import gpio; return [{channels}]"})
    request = Request(f"{base}/cm?{query}", headers={"Referer": base + "/"})
    with build_opener(ProxyHandler({}), NoRedirect()).open(request, timeout=5) as response:
        result = json.load(response)
    values = json.loads(result["Br"])
    if not isinstance(values, list) or len(values) != 5 or any(type(value) is not int or value < 0 for value in values):
        raise ValueError("Expected five PWM duty readings")
    return list(values)


def matches(values: list[int], expected: str) -> bool:
    if expected == "dark":
        return not any(values)
    red, green, blue, cold, warm = values
    peak = max(red, green, blue)
    return peak > 0 and min(red, green, blue) >= peak * 0.9 and cold == warm == 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("targets", help="JSON object mapping inventory aliases to IPv4 addresses")
    parser.add_argument("expected", choices=("dark", "white"))
    args = parser.parse_args()
    targets: dict[str, str] = json.loads(args.targets)
    passwords: Mapping[str, str] = json.load(sys.stdin)
    if not targets or any(not passwords.get(name) for name in targets):
        parser.exit(1, "Missing Tasmota targets or credentials\n")

    def check(name: str) -> bool:
        try:
            values = read_pwm(targets[name], passwords[name])
        except (OSError, ValueError, KeyError, TypeError) as error:
            print(f"{name}: PWM readback failed ({type(error).__name__})")
            return False
        if not matches(values, args.expected):
            print(f"{name}: expected {args.expected}, got PWM duties {values}")
            return False
        print(f"{name}: {args.expected}, PWM duties {values}")
        return True

    with ThreadPoolExecutor(max_workers=min(8, len(targets))) as pool:
        passed = list(pool.map(check, targets))
    raise SystemExit(0 if all(passed) else 1)


if __name__ == "__main__":
    main()
