# Standalone IoTorero bulbs

The `tasmota` role provisions IoTorero RGBCW bulbs already running **Tasmota 16
on ESP32C3**. It checks firmware/hardware before writes and applies the IoTorero
GPIO template with `Module 0`. It does **not** flash or upgrade firmware, add
dashboard controls, run a demo, or install a heartbeat/watchdog. These are not
Shelly power devices. Provisioning has been exercised on the four site bulbs.
The role verifies HTTP and MQTT access. Physical light output and outage
recovery need separate checks.

## Inventory and credentials

Copy and edit the [example inventory](../inventory/hosts.yml.example) privately.
It contains four dummy bulbs, `iotorero-1` through `iotorero-4`, at reserved example
LAN addresses `10.0.0.31` through `10.0.0.34`. Keep bulbs in `tasmota`, never
`shelly`; omit the optional group if unused. Reserve each bulb's steady LAN
address in DHCP and set `ansible_host` to that address.

Each bulb's MQTT username is its `inventory_hostname`; set its unique
`stagebox_tasmota_mqtt_password` in private host inventory or Vault. Names use
1–20 ASCII letters, digits, underscores or hyphens, exclude the firmware
shortcuts `0` and `1`, and must differ from the
Stagebox broker username and Shelly identities. Do not reuse account passwords.

Shared values belong in the private stagebox vars file; use the
[example site variables](../inventory/group_vars/stagebox/vars.yml.example):

| Variable                         | Meaning and accepted input                                                                                         |
| -------------------------------- | ------------------------------------------------------------------------------------------------------------------ |
| `tasmota_wifi_ssid`              | Saved AP1 SSID, ASCII letters/digits/underscore/period/hyphen, 1–32 characters; not `0` or `1` (command shortcuts) |
| `tasmota_wifi_password`          | Existing WiFi password, 8–63 printable ASCII characters; exclusions below                                          |
| `tasmota_web_password`           | Desired admin password, random ASCII alphanumeric, 16–32 characters                                                |
| `stagebox_tasmota_mqtt_password` | Per-host MQTT password, random ASCII alphanumeric, 16–32 characters                                                |
| `tasmota_http_password`          | Current admin password; defaults to `tasmota_web_password`                                                         |
| `tasmota_http_host`              | Optional initial private IPv4 HTTP address; empty means `ansible_host`                                             |
| `tasmota_rotate_passwords`       | Explicit masked WiFi/MQTT secret rotation, default `false`                                                         |

This is a deliberately conservative command-safe policy, not the full firmware
character set. Dashed SSIDs such as `lighting-devices` are supported. WiFi
passwords may contain punctuation such as `!`, `@`, `#`, `$`, `%`, `&`, apostrophes,
hyphens, underscores and periods; there is no need to change a LAN password just
because it is not alphanumeric. Whitespace, controls, non-ASCII characters,
semicolons, braces and double quotes are rejected before any HTTP request.
Semicolons separate `Backlog` commands, braces affect its command grouping, and
double quotes are excluded to avoid clear-shortcut ambiguity. Values are sent
literally with URL encoding, not wrapped in command quotes.
Replace all example placeholders; provisioning rejects them.
Keep web, WiFi and MQTT secrets separate. The **current** HTTP password may
contain special characters, which are URL-encoded; it must have no control
characters and be at most 32 characters. For a factory-reset bulb, explicitly
set `tasmota_http_password` to an empty string: its default is not empty once
the desired web password is configured. Web administration remains enabled.

## Provisioning order

1. Configure private inventory, shared WiFi/admin secrets and the Pi's reserved
   `stagebox_mqtt_lan_address` and `stagebox_mqtt_password`. Deploy the Pi broker
   with the site playbook's `mqtt` tag before provisioning bulbs. Mosquitto
   accounts, ACLs, source-address firewall rules and removal cover the **union**
   of `shelly` and `tasmota`; bulbs alone keep it managed. Only removing both
   groups removes a previously managed broker.
2. Before reusing topics or reprovisioning a previously controlled bulb, inspect
   and carefully clear old retained command/power messages manually on the
   broker. Do not broadly clear unrelated topics. The role does not clear broker
   retained messages; disabling future retention cannot remove old messages.
3. Join the factory bulb's AP and run the
   [dedicated playbook](../playbooks/tasmota.yml), limited to that one inventory
   host. Set `tasmota_http_host` to `192.168.4.1` and explicitly set
   `tasmota_http_password` empty for the factory-reset bulb. Keep `ansible_host`
   at its reserved LAN address, not the AP address. Never apply the common AP
   override to several bulbs at once.
4. The control computer must be able to reach the steady LAN after the bulb
   changes WiFi. Rejoin that LAN as needed; final HTTP checks use `ansible_host`
   and the desired web password. Incorrect WiFi credentials can require physical
   reset/recovery because `WifiConfig 4` retries saved APs, not WiFi Manager.
5. Remove the initial HTTP override and use current admin authentication for
   subsequent runs. Run the dedicated playbook against LAN addresses for normal
   reconciliation. It uses local HTTP, `serial: 1`, explicitly loads private
   stagebox vars and shared common MQTT defaults, preserving inventory overrides.
   Bulb provisioning is not part of the site playbook.

## Managed settings and MQTT boundaries

Provisioning establishes `PowerOnState 0` before hardware activation and leaves
`Power1 OFF`. It reads managed settings before writing drift, then verifies them
after restart. An already matching, OFF bulb does not need repeated configuration
writes or a reboot; an ON bulb is deliberately turned OFF by provisioning.

| Setting                           | Managed behaviour                                                                 |
| --------------------------------- | --------------------------------------------------------------------------------- |
| Power/button/switch/sensor retain | OFF; `SetOption104 1` disables retained own messages                              |
| Discovery                         | Broker ACLs deny publishing discovery topics outside the bulb's own reports       |
| Emulation / mDNS / device groups  | `Emulation 0`, `SetOption55 0`, `SetOption85 0`                                   |
| WiFi recovery                     | `WifiConfig 4`: retry saved APs without reopening WiFi Manager                    |
| Admin HTTP                        | `Webserver 2`, protected by the desired web password                              |
| MQTT transport                    | Enabled (`SetOption3 1`), plain TCP (`SetOption103 0`)                            |
| Topic identity                    | `Topic bulb/<inventory_hostname>`, `GroupTopic1 bulb-group-<inventory_hostname>`  |
| Topic layout                      | `FullTopic %prefix%/%topic%/`, prefixes `cmnd`, `stat`, `tele`                    |
| Account identity                  | `MqttUser <inventory_hostname>`; the hardware-derived MQTT client ID is preserved |
| HTTP protection                   | `SetOption128 0` enables the Referer check. Requests supply the matching header.  |
| Fast power-cycle recovery         | `SetOption65 0` enables firmware factory reset by cycling mains power.            |

The [Tasmota 16.0.0 native discovery source](https://github.com/arendst/Tasmota/blob/v16.0.0/tasmota/tasmota_xdrv_driver/xdrv_12_discovery.ino#L23-L28)
confirms that `SetOption19 1` disables discovery, not enables legacy Home Assistant
discovery. However, `TasDiscoverInit()` resets the flag to `0` during MQTT
initialization except after deep-sleep wake. The role therefore does not manage
that flag: the broker ACL denies discovery publications regardless of its value.

For `iotorero-1`, commands are under `cmnd/bulb/iotorero-1/#`, with reports under
`stat/bulb/iotorero-1/#` and `tele/bulb/iotorero-1/#`. Its isolated group command
namespace is `cmnd/bulb-group-iotorero-1/#`. The bulb account can read its own
device/group commands and write only its own reports. ACLs deny command writes
to itself, peers and groups, and deny access to peers' reports. Stagebox's broker
account has per-bulb command/report permissions, but this does not add application
or dashboard bulb control. Never retain command or power messages on the broker.

## Rotation, interrupted runs and evidence

WiFi and MQTT password reads are masked, so the role cannot compare those
secrets. Initial setup/HTTP override or drift in SSID, broker host or MQTT user
seeds them. When only a secret changes with the same SSID/broker identity, set
`tasmota_rotate_passwords: true`, update broker credentials first where relevant,
and return the switch to `false` after success. Otherwise steady runs deliberately
do not rewrite masked secrets. The role sets the web password if an
unauthenticated request succeeds or the supplied password differs from the
desired one. It verifies that unauthenticated requests are rejected afterward.

A lost HTTP response does not mean a write failed. Writes are sent once and
**never blindly replayed** by recovery. On failure, inspect local power, address,
WiFi, credentials and broker ACLs before rerunning. Use the bulb's actual current
HTTP password after a partial run: the new web password may already have applied.
Do not assume it still has empty factory authentication or remains on its AP.

Recovery retries only read-only queries. Defaults are 24 retries, five seconds
between retries and a five-second timeout per HTTP request, plus explicit reboot
pauses. These waits are bounded per query, not a single whole-play deadline;
see [role defaults](../roles/tasmota/defaults/main.yml) for configurable limits.
Final `State` verification requires `MqttCount > 0`. That means a connection has
occurred **since boot**: it does not prove continuous broker availability, a
current MQTT round trip, or enforcement of the deployed ACLs.

HTTP provisioning is LAN-only **plaintext**, including credentials and commands
in URL query strings; MQTT authentication is also plaintext without TLS. Ansible
redacts sensitive requests/results, but that does not encrypt network traffic or
prevent URL logging elsewhere. Use a trusted isolated LAN, do not expose either
service to the Internet, and do not capture or retain credential-bearing URLs.

## Factory reset by power cycling

The role sets and verifies `SetOption65 0`. Tasmota 16 on ESP32 clears its
quick-cycle counter after eight seconds of uptime, so start with the bulb
powered for at least 15 seconds to clear any previous attempt.

1. Use a switch that cuts mains power to just the bulb. Leave it off for 30 seconds.
2. Switch on for about two seconds, then off for about two seconds. Repeat that
   on/off pair six times.
3. Switch on a seventh time and leave it powered. Look for the `tasmota-…`
   setup Wi-Fi network and join it to reach `http://192.168.4.1/`.

The reset restores the firmware defaults, including the Wi-Fi, MQTT, web
password and GPIO template settings. Use the appearance of the setup network
to confirm recovery. If a wall control sends a light command, use a switch or
socket that cuts power. Reprovision only the reset bulb using the factory-AP
procedure above.

[Tasmota recovery guide](https://tasmota.github.io/docs/Device-Recovery/#fast-power-cycle-device-recovery)
and [Tasmota 16 quick-cycle implementation](https://github.com/arendst/Tasmota/blob/v16.0.0/tasmota/tasmota_support/settings.ino#L240-L299).
