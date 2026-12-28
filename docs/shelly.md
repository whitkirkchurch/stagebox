# Shelly power devices

One or more **Shelly Gen2** devices (Plus Plug family, with scripting and MQTT support) supply fixtures on the lighting LAN. The Pi stays on hard power. **QLC+** runs lighting; **Stagebox** owns desired state and orchestration; **Mosquitto** on the Pi transports messages; the **Shelly script** independently enforces the local fail-safe. Gen1 devices and cloud control are out of scope.

Standalone [IoTorero Tasmota bulbs](tasmota.md) belong only to the `tasmota`
inventory group, not `shelly`. They share the broker but not dashboard power
controls, power groups or the Shelly heartbeat/fail-safe protocol.

## Inventory and security

Each host in the gitignored `shelly` inventory group becomes one logical device. `ansible_host` is used for initial provisioning, firewall rules and independent diagnostics; Stagebox uses its inventory name, not its HTTP address.

```yaml
shelly:
  hosts:
    shelly-lighting:
      ansible_host: 10.0.0.20
      stagebox_power_label: Lights
      stagebox_power_lighting: true
      stagebox_shelly_mqtt_password: "<unique random password, at least 16 characters>"
    shelly-hall:
      ansible_host: 10.0.0.21
      stagebox_power_label: Hall
      stagebox_power_lighting: true
      stagebox_shelly_mqtt_password: "<another unique random password>"
```

In the site variables, with passwords stored in the encrypted Vault, set `stagebox_mqtt_lan_address` to the Pi's reserved **private LAN IPv4 address**, `stagebox_mqtt_password` to a random Stagebox broker password (at least 16 characters), and the existing WiFi credentials. MQTT usernames are `stagebox_mqtt_user` for Stagebox (default `stagebox`) and each Shelly's inventory name for the device. Names must use letters, numbers, underscores or hyphens and differ from Stagebox's MQTT username, including for standalone Shelly provisioning. Omit `stagebox_power_label` to use the inventory name; an explicit label must be nonempty text without control characters. Stagebox provisioning and verification reject invalid labels before deploying site configuration or running remote commands. Every account password must be distinct, including Stagebox and each device; provisioning rejects reused secrets and example placeholders (`change-this-*` or `<...>`). Passwords must not contain colons or control characters. MQTT ports must be integers from 1 to 65535; names and addresses must match their complete value, including rejecting trailing newlines. IPv4 octets must not have leading zeros (for example, `10.00.0.10` is rejected). Both Pi provisioning and standalone Shelly provisioning reject wildcard, public, loopback and malformed broker addresses; Shelly validates before making any provisioning RPC calls.

The outlet name in the Shelly UI / app defaults to `stagebox_power_label`, describing the plug’s purpose just like its dashboard button. If the label is omitted, it uses the inventory name. Set `stagebox_shelly_switch_name` per host for a different outlet name. Re-run `playbooks/shelly.yml` to apply name changes; normal provisioning also turns outputs off and updates device configuration.

Mosquitto listens on loopback and that explicit private LAN address, never a wildcard/public address. Anonymous clients are refused. Per-device ACLs permit reading only its command topic and publishing only its state and availability; Stagebox can publish commands and read reports for the configured devices. If UFW is enabled, the role validates each device's `ansible_host` as a private IPv4 address before building rules, allows those individual addresses through to the LAN listener and records its rules in `/etc/mosquitto/stagebox.ufw.json`. Wildcard/public sources, CIDRs and DNS names are rejected. Inventory changes revoke rules for removed devices, old addresses or ports; removing all devices or disabling managed UFW rules revokes the recorded allowances. Unrelated firewall rules are preserved. The rule inventory is written before changes so interrupted deployments can be reconciled on the next run. Reserve both Pi and Shelly addresses. Use a trusted/isolated lighting LAN: local port 1883 uses password authentication without TLS. Do not forward it at the router or expose it to the Internet.

When managed devices are configured, Ansible installs Mosquitto, hashed passwords, ACLs and firewall rules automatically. Broker accounts and firewall lifecycle cover the union of `shelly` and `tasmota` hosts; bulbs alone still require the broker credentials. Only when both groups are empty is no MQTT password required. The role then stops and disables any previously managed broker and removes its listener configuration, ACL, password file and credential fingerprint. A fresh install leaves an unrelated broker untouched; broker verification is skipped. Stagebox's client dependency and site configuration are provisioned automatically. Password files are `0640` root/mosquitto; Stagebox site JSON is `0640` root/stagebox. Credential changes update the password file and restart the broker; unchanged credentials do not cause a restart. Provisioning tasks redact WiFi and MQTT configuration.

## Bootstrap (factory to LAN)

1. Add named devices and their passwords to `inventory/hosts.yml`, and the Pi broker address/password and shared WiFi settings to `vars.yml`.
2. Provision the Pi with `.venv/bin/ansible-playbook playbooks/site.yml -e @inventory/secrets/stagebox.vault`. Partial broker/Stagebox updates use `--tags app` (includes Mosquitto) or `--tags mqtt` for the broker alone.
3. Join a factory device's AP or otherwise reach its local RPC API. Provision WiFi, MQTT, Bluetooth off, physical button **detached**, power-on default **off**, switch output **off**, and the on-device watchdog script with:

   ```bash
   .venv/bin/ansible-playbook playbooks/shelly.yml -e @inventory/secrets/stagebox.vault -l shelly-lighting -e stagebox_shelly_rpc_host=192.168.33.1
   ```

   Use a host limit when overriding a factory AP address. For grouped audio plugs, keep their loads disconnected and complete factory setup before adding the plugs to `stagebox_power_groups`; grouped members must subsequently be provisioned together over their LAN addresses. Once devices are on WiFi, run `playbooks/shelly.yml` without the override to provision all devices. The playbook installs MQTT and the script before changing WiFi, and reboots when required; when the reboot applies a new MQTT configuration, the script starts after it. Shared MQTT/heartbeat defaults are loaded without replacing inventory overrides.

4. Verify fresh script reports, Power buttons, scene gating and OFF sequencing. Run `scripts/verify-pi.sh` for read-only checks; use `--exercise` outside a show to switch power and test failures. `--device=<inventory-name>` selects a device (default: first); repeat for each device. For `stagebox_power_lighting: false`, the exercise checks that OFF and device outages leave scene controls and running QLC functions unaffected, then stops its test scene explicitly. Before any SSH command, verification checks every managed device name and private IPv4 address, the MQTT port, single-line labels without control characters, and boolean `stagebox_power_lighting` values (use unquoted `true` or `false`; omission defaults to `true`). The exercise snapshots every other device, temporarily powers only lighting peers for shared scene controls, and restores all peers afterwards, including independent loads affected by service outages. `--quick` skips the longer heartbeat and watchdog waits. Device-label matching follows browser whitespace normalization for both selected and peer buttons.

Provisioning HTTP RPC remains necessary for WiFi/MQTT setup, script installation and read-only diagnostics. It is not a second Stagebox power transport. The old script HTTP heartbeat endpoint is removed.

For an existing Pi, follow the [application migration](application.md#upgrade-and-rollback). Back up and convert old dashboard configuration before upgrading; deployment validates the installed configuration before stopping the old runtime.

## What provisioning configures

| Setting               | Mechanism                        | Behaviour                                                                                                                  |
| --------------------- | -------------------------------- | -------------------------------------------------------------------------------------------------------------------------- |
| WiFi and Bluetooth    | Local provisioning RPC           | Join the site LAN; disable AP and Bluetooth by default                                                                     |
| Switch default/output | `Switch.SetConfig`, `Switch.Set` | Cold boots and provisioning leave fixtures OFF                                                                             |
| Physical button       | `PLUG*_UI.SetConfig`             | `in_mode: detached` so the button cannot toggle fixture power                                                              |
| MQTT                  | `MQTT.SetConfig`                 | Pi LAN broker, per-device authentication and topic prefix; native RPC, component control and status notifications disabled |
| Local watchdog        | `Script.*`                       | Match `stagebox-heartbeat` by name, replace source, enable at boot, start                                                  |
| Pi broker/client      | Ansible roles                    | Mosquitto and one MQTT flow adapter for all devices                                                                        |

The [Shelly MQTT configuration](https://shelly-api-docs.shelly.cloud/gen2/ComponentsAndServices/Mqtt/) has separate `enable_rpc` and `enable_control` options. Provisioning sets both to `false`, disables native notifications, and explicitly selects plain TCP (`ssl_ca: null`, `use_client_cert: false`) for the authenticated LAN broker. Commands go through the watchdog script rather than native MQTT control.

The physical button mode defaults to `detached` (`stagebox_shelly_button_mode`). Set it to `momentary` in `vars.yml` or on an individual inventory host to restore button toggling. The role discovers the model's UI method with `Shelly.ListMethods` (for example, [`PLUGUK_UI.SetConfig`](https://shelly-api-docs.shelly.cloud/gen2/Devices/Gen2/ShellyPlusPlugUK/#pluguk_uisetconfig)); the button setting lives under `config.controls["switch:0"].in_mode`. Dashboard Power commands continue through MQTT to the watchdog script, which controls the relay with `Switch.Set`.

Re-run `playbooks/shelly.yml` against the LAN addresses to apply this default to existing devices. This provisioning run switches the outputs off by default. Confirm a device's button mode without toggling the lights with `scripts/verify-pi.sh --device=<inventory-name>`, which reads `Shelly.GetConfig` and compares it with the selected host's inventory override or role default.

## Topics and state

For inventory name `shelly-lighting`, the configured prefix is `stagebox/power/shelly-lighting`:

| Topic suffix | Publisher              | Payload                                                                   | Retained/QoS                 |
| ------------ | ---------------------- | ------------------------------------------------------------------------- | ---------------------------- |
| `/set`       | Stagebox               | `{"session":"<connection>","on":true,"request":"<id>"}`                   | No / 0                       |
| `/get`       | Stagebox               | `{"request":"<id>"}` (read-only state request)                            | No / 0                       |
| `/state`     | Script                 | `{"session":"<connection>","sequence":17,"actual":true,"request":"<id>"}` | No / 0                       |
| `/online`    | Shelly native MQTT/LWT | `true` or `false`                                                         | Native retained availability |

The script creates a new random session using the [Shelly MQTT connection callbacks](https://shelly-api-docs.shelly.cloud/gen2/Scripts/APIs/MQTT/), reports confirmed output, and accepts only boolean commands carrying that session. Connect/disconnect callbacks catch reconnects shorter than the watchdog timer interval; an already connected script initializes its session at startup. A reconnect never renews the heartbeat deadline. This prevents a retained command from a previous connection renewing the watchdog or turning power ON. Reports have increasing sequence numbers within the session. Stagebox ignores retained state, duplicates, older sequence numbers and reports from the last 64 retired sessions. This bounded history covers delayed reports across reconnects; the ordered MQTT connection, clean sessions and non-retained QoS 0 reports prevent an arbitrarily old backlog. Clean sessions and QoS 0 deliberately favour fresh heartbeats over buffered/replayed commands. Missed commands are retried by the next desired-state heartbeat.

The plug LED ring shows the normal OFF/ON intent in red/green at `stagebox_shelly_led_brightness` (default **10%**). A watchdog-triggered shutdown flashes purple at full brightness, preserving a clear fault indication.

The UI uses logical devices and `{desired, actual, reachable, pending, lastSeen, preFail}`; see [Stagebox power behaviour](application.md#power). Actual is unknown at startup and remains the last confirmed state during outages. Reachable desired/actual divergence shows `Powering on` or `Powering off` and keeps toggles disabled, independently of the stored pending flag. Settled states retain `Turn power on`/`Turn power off` action captions; missed replies show disabled **Retrying** controls before an outage becomes **Unreachable**. Offline does not mean OFF. Retained online=true cannot confirm script health; fresh state is required. The script replies with actual state to each controller assertion, reports on connection and relay output changes, and answers read-only `/get` requests. There is no periodic device report timer. Power/voltage telemetry does not trigger reports. System checks call this device **status**.

After controller startup or MQTT reconnection, Stagebox requests state on its next tick. It retries unreachable devices once per configured heartbeat interval, so a lost report cannot leave recovery stuck. A state request never switches the relay or renews the plug's watchdog deadline. Healthy devices need no separate state polling.

Each published request carries a new ID, echoed only in its reply. The reply deadline starts at publication, with `replyTimeoutMs` defaulting to **5000 ms** in the device configuration. It must fit within `heartbeatMs`; configurations with a longer reply deadline are rejected. A reply confirms that the script received the request and reports current output; it does not claim a pending relay operation has completed. Relay completion reports follow separately. Connection and unsolicited relay reports omit the request ID.

Provisioning emits both timings for every device. The default reply timeout is
the smaller of the canonical five-second deadline and that host's heartbeat
interval, so existing one-second heartbeat overrides remain valid. Set
`stagebox_power_reply_timeout_ms` on a Shelly inventory host to choose an explicit
deadline; it must be at least 1000 ms and no longer than that host's heartbeat.

Read-only verification subscribes to each requested device's state and sends a
`/get` request immediately. Settled plugs can otherwise remain silent until their
next heartbeat. These queries neither switch the relay nor renew its watchdog.

After five seconds without a reply, a known supply enters **pre-fail**: its control shows **Retrying**, system checks say **Reply overdue; retrying**, and new power toggles and scene starts are disabled. Stagebox reasserts current intent every five seconds through the existing lighting interlock or audio sequencing rules. It preserves desired and last confirmed output, and a transient pre-fail does not itself cancel an audio power-on sequence or advance its next stage. Audio's existing 30-second switch-confirmation timeout still applies. Matching current replies received within five seconds restore normal health and the 30-second assertion cadence. Late, superseded, retained and unrelated reports cannot acknowledge a request or extend the failure window.

After two heartbeat periods without confirmed contact (**60 seconds** by default), the supply becomes unreachable. Subsequent recovery uses read-only probes at the normal heartbeat interval. Initial discovery retries every five seconds during that same bounded window. MQTT disconnection or explicit native offline evidence marks a supply unreachable immediately. All timing uses monotonic elapsed time. Status is calculated when read; the controller's one-second tick schedules retries. The dashboard, health report, sequencing and command validation share that calculation.

## Heartbeat and local fail-safe

Stagebox sends each device its expected ON/OFF state every `stagebox_shelly_heartbeat_expect_ms` (default **30000 ms**), including when actual differs or a command is awaiting confirmation. This controller-to-plug assertion is the heartbeat; the plug replies with confirmed actual state. Each valid session command updates a local monotonic uptime timestamp. The script calls `Switch.Set` only when output needs changing, allows at most one relay call in flight, and reads output status after the call rather than echoing intent. With the default five missed assertions, the local fail-safe expires after **150 seconds** (plus any grouped shutdown grace).

To upgrade existing installations, deploy Pi application, broker, QLC launcher and mode-script changes with `playbooks/site.yml --tags qlcplus,app,kiosk`, then provision the Shellys with `playbooks/shelly.yml`. The QLC role installs the launch-record writer and requests a guarded show-mode restart; the kiosk role upgrades `stagebox-mode` so run/program transitions share the recovery helper's lock. Both ends must use the same interval; inventory overrides still apply. Shelly provisioning turns outputs off and grouped audio plugs must be provisioned together with Sound OFF. Verify outside a show using the full hardware exercise.

Deploy both ends in the same maintenance window with loads OFF: older plug scripts do not echo request IDs, so the new controller will diagnose them as failing to reply until their scripts are updated.

The on-device timer checks independently every second. After `stagebox_shelly_heartbeat_miss_limit` (default **5**) expected periods without a valid command, it forces OFF, retrying failed calls until output is confirmed OFF. It continues checking output and corrects a later external ON even while disconnected; confirmed OFF does not cause repeated switch calls. Its timing uses Shelly uptime, so NTP loss or wall-clock changes cannot disable the watchdog. It works with Stagebox stopped, the broker stopped, the Pi unpowered, or the network disconnected while the Shelly remains powered.

A lighting OFF intent must first stop QLC functions. Stagebox's shutdown barrier holds supply assertions ON until those stop commands have drained through the paced QLC queue, then sends OFF. The same sequence applies when Stagebox restarts with desired OFF but the device still reports ON, or a fresh report diverges to ON. While QLC is connected without its function IDs, ON assertions hold the supply until the shutdown can be sequenced; desired remains OFF. If a deploy interrupts the queue, Stagebox invalidates the old barrier and sequences fresh stops on the next scheduler tick; old releases cannot clear the replacement barrier. MQTT's asynchronous delivery does not remove that safety interlock. Stagebox restart resets desired OFF, as before.

Shutdown stops remain allowed when DMX health fails or expires, including stops
already queued when the fault appears. Scene commands remain blocked. A failed
QLC stop invalidates the release and requires a fresh shutdown sequence.

## Sequenced audio power

Audio uses two non-lighting Shellys and one dashboard button. Set both hosts to
`stagebox_power_lighting: false`, reuse shared WiFi and broker configuration, and give each
its own MQTT password. In the private site vars, configure:

```yaml
stagebox_power_groups:
  - name: audio
    label: Sound
    members: [shelly-audio-rack, shelly-speakers]
    delay_ms: 2000
```

Members list the ON order; OFF uses the reverse order. Stagebox waits for a fresh output
report after each step's command, then waits at least the configured delay before the next
step. The Sound button appears above Lights, uses the same power captions and stays disabled during
transitions or outages. Audio does not stop QLC functions or gate lighting scene controls.

A switch confirmation timeout (30 seconds), lost communication, changed device session or
lost prerequisite cancels power-on. Recovery shuts speakers down before the rack and requires
a fresh button press to power on again. Restarts and redeploys also reconcile to OFF.
Group diagnostics appear under `powerGroups` in `/stagebox/health`; individual output reports
remain under `power`.

The existing local watchdog gains a grace period for earlier members: the rack waits an extra
two seconds, while speakers keep the standard deadline. This favours speakers shutting off
first during shared outages. Independent heartbeat timing, network partitions and abrupt
power loss can still violate ordering; software on independent plugs cannot guarantee it.
During communication loss, grouped ON assertions stop so the local watchdogs remain effective.

Switch Sound OFF before running Shelly provisioning. Include every member of each selected group
in the same batch (for example, `-l shelly-audio-rack,shelly-speakers`); partial group limits and
batches that split a group are rejected before any RPC. The play checks all grouped outputs in the batch before
changing any plug and aborts the whole run if any check fails or any grouped output is energised.
Deploy broker/Stagebox configuration and provision both audio hosts using the existing
playbooks. No application source changes are required for this feature; restart Stagebox
and hard-refresh the kiosk. Run `npm ci` at the repository root, then verify without commands
using `scripts/verify-pi.sh`. Outside a show, run
`scripts/verify-pi.sh --exercise --device=audio` to drive the actual Sound button, check both
output orders and separation, and restore its initial settled state. The hardware check samples
health every 50 ms and allows 100 ms observation tolerance; exact minimum timing is covered by
the controlled-clock acceptance scenarios. This group exercise does not stop services or test
hardware watchdog expiry; perform Pi/broker/network-loss acceptance separately. Existing lighting
exercises snapshot and restore Sound as one independent peer.

## Adding another device

Add a host with a unique inventory name, reserved LAN address, label and MQTT password to `shelly`; set `stagebox_power_lighting: false` only for independent non-lighting loads. Run Pi broker/Stagebox provisioning and Shelly provisioning. Site JSON, broker ACLs and buttons are generated from the group; no flow duplication or editor setup is needed. Every lighting device gates the shared lighting controls, and switching any lighting supply OFF stops all QLC functions first. Optional per-host heartbeat interval overrides feed both the script and Stagebox.

## Troubleshooting

- **Broker unavailable:** inspect `systemctl status mosquitto`, `journalctl -u mosquitto`, and listener addresses with `ss -ltn`. The configured private address must exist on the Pi. Check UFW and DHCP reservations.
- **Device cannot authenticate:** compare inventory identity/password, deployed broker ACLs and Shelly MQTT settings. Re-run both provisioning playbooks after credential or name changes. Do not print passwords in diagnostic logs.
- **MQTT configuration rejected or unexpected native control:** check the target firmware against the linked MQTT schema. `MQTT.GetConfig` should show both `enable_rpc: false` and `enable_control: false`, with plain TCP settings matching the broker.
- **Online but unreachable:** inspect script running/enabled status. The client needs fresh `/state` reports; native online alone is insufficient. Stagebox marks a silent script unreachable after two heartbeat periods.
- **Desired/actual differ:** inspect `/stagebox/health`, output status and Shelly script errors. Pending remains until confirmed convergence; the next heartbeat retries intent. Power-on does not start a scene.
- **OFF stalls just after QLC reconnect:** wait for its function list. This intentionally preserves the shutdown interlock.
- **No heartbeat/fail-safe:** confirm both ends use the same interval and the watchdog script starts at boot. Run the full hardware exercise (including Stagebox and broker failure); `--quick` does not test the watchdog. Its external switch perturbation still uses independent provisioning RPC deliberately, while state/control and the failure path are verified through MQTT.

Hardware acceptance should include a Pi power-loss test, broker restart, device reboot/reconnect (including a reconnect shorter than one second), credential rejection, MQTT configuration acceptance and output confirmation on the target firmware and the full exercise on each supply. Confirm that the installed firmware supports the MQTT connection callbacks and that the exercise restores independent peers after service outages.
