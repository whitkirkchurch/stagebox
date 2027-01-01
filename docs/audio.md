# USB audio and calibration

Stagebox can play channel-specific white noise and an optional site-supplied MP3 through
a limited USB audio output. After PIN entry, the maintenance panel offers **Left**,
**Right**, **Centre**, **Both** and **Music** tests, plus **Stop**. It has no volume
controls. Playback runs on the Pi, not the browser or the computer opening the
dashboard. Repeated taps do not overlap tests; shutdown stops and reaps the player.
Playback errors appear on the maintenance panel.

## Signal and routing

The channel checks are checked-in, deterministic, 10-second, 48 kHz, 16-bit stereo
white-noise WAVs. The left and right clips isolate one channel, the centre clip sends
identical noise to both channels, and the both clip sends independent noise to each.
Samples are bounded by 0.15 of full-scale amplitude (at most about **-16.5 dBFS
peak**); uniform noise has about **-21.2 dBFS RMS** before playback gain. These clips
are white-noise routing checks, not calibrated audio-level references. ALSA's
spoken channel samples are not a steady calibration reference.

The application plays the selected WAV through the explicit limited sink on a
private PipeWire server with `pw-play --volume=0.4` (approximately **-8 dB** of
stream gain). The resulting signal is bounded at about **-24.5 dBFS peak** and has
about **-29.2 dBFS RMS** for uniform noise, before the configured limiter ceiling.
For example, a -6 dBFS limiter ceiling is roughly 18.5 dB above the test's peak
bound; a lower ceiling may attenuate it. Treat this only as a routing check: the
noise is not a calibrated level reference, and the limiter ceiling does not set a
safe acoustic or amplifier level. Playback never uses ALSA directly, the desktop
server or a default output. `node.dont-fallback` and `node.dont-reconnect` prevent
playback from moving to another output if its target is missing or lost.

The system services `stagebox-audio.service` and `stagebox-audio-policy.service`
run independently of the dashboard and the kiosk's login session. PipeWire opens
only the explicitly named USB card, with stereo FL/FR channels at 48 kHz. WirePlumber
loads the Steve Harris **Fast Lookahead Limiter** from `swh-plugins` and hides the raw
hardware node from ordinary clients. The limiter uses linked stereo peak detection,
zero input gain and a 0.5-second release, with no makeup gain. Its output targets
only that USB node. If the plugin cannot load, the test cannot play through its
named sink. A policy shutdown removes the filter and its output links.

Configuration is root-owned. The socket directory belongs to the Stagebox service
account and is mode `0700`. The desktop session does not share this server. The
policy disables desktop device discovery and volume-state restoration. When Bluetooth
is enabled, only the Pi’s incoming A2DP audio source is exposed; it feeds the same limited sink. The optional hardware mixer setting is
applied at server startup, including reboot. Without that setting, establish and
verify a repeatable hardware gain during commissioning.

Bluetooth receiving uses this same limited sink. The connected device's volume controls
adjust its Bluetooth stream, while the limiter and physical USB gain remain under
Stagebox/commissioning control; remote volume cannot change either one.
Bluetooth senders can still attenuate their own audio, so a fixed output ceiling
does not promise equal loudness from different tracks, apps or phones.

## Commissioning

Audio is disabled by default, so an installation without the USB adapter still
works. The role requires **WirePlumber 0.5.2 or newer**, as provided by Raspberry Pi
OS Trixie; it fails rather than installing an unprocessed fallback on older systems.

1. Connect the USB device. Use `aplay -l` to find its stable ALSA card ID, such as
   `Device`, and playback device number. Avoid discovery-order card numbers. If
   multiple adapters have the same ID, assign a stable device identity first.
2. Check `amixer -c Device scontrols`. If the adapter has a playback gain control,
   set `app_audio_mixer_control` to its exact name so the service applies `0dB unmute`
   on every startup. Check that the device supports that setting; startup fails if
   the selected control cannot be set. If it has no hardware mixer, leave it empty.
3. In private inventory, set `app_audio_alsa_card`, `app_audio_alsa_device` if it is
   not zero, an explicitly chosen `app_audio_ceiling_db`, and `app_audio_enabled: true`.
   The ceiling must be between -60 and -1 dBFS. Start conservatively with the rack
   and speaker controls down; there is no universal safe ceiling for unknown
   active speakers. Deploy using the `app` tag and hard-refresh the kiosk.
4. Connect the 3.5 mm stereo output to a stereo RCA input on the Pulse RMX112. Keep
   the mixer EQ flat initially. Unlock maintenance and play the reference to check
   left/right wiring and set the rack's input level.
5. Use the noise only to check channel identity and routing; it is not a calibration
   signal and cannot establish a safe maximum. Check intended programme material
   and the commissioned maximum with the rack and speaker gain settings fixed, then
   record/mark those settings. Changing the USB device, mixer EQ/gain or speaker
   controls requires recommissioning.

The ceiling bounds the Pi's digital peaks; it does not measure amplifier power or
speaker temperature. Sustained high-level audio can still stress speakers, and
other mixer inputs are outside this path. Configure a conservative maximum for
both peaks and sustained playback. Check unplug/replug and reboot behavior during
commissioning: missing processing must give silence, and restored processing must
retain the chosen settings. Do not play full-scale test noise or music through the
speakers to discover their limits.

## Verification and troubleshooting

`scripts/verify-pi.sh` checks the enabled services, limited sink and hidden hardware
node without playing audio. For local inspection on the Pi:

```bash
sudo systemctl status stagebox-audio stagebox-audio-policy
sudo journalctl -u stagebox-audio -u stagebox-audio-policy -b
sudo journalctl -u stagebox -b --grep='Health probe audio'
sudo -u stagebox env PIPEWIRE_RUNTIME_DIR=/run/stagebox-audio pw-dump
```

The application journal records failed background probes with their exception type,
message and traceback, including up to 2,000 characters of subprocess stderr (for
example, a `pw-dump` connection error or timeout). It also records recovery after a
failed probe. These use the normal rolling system journal; no separate log file or
persistent journal configuration is required. Omit `--grep` to see full tracebacks.

Audio health uses its own persistent, read-only PipeWire monitor, including when
Bluetooth is disabled. A new monitor's initially invalid graph has up to one second
to settle while WirePlumber hides the raw USB node from that client. Later checks
reuse the same monitor and apply the full limiter/routing guard without a settling
delay. Missing processing, unsafe routing and monitor disconnects fail the check;
a disconnected monitor is reaped and the next check reconnects automatically.
Application shutdown closes the monitor. Deployment and playback checks still use
their existing single-shot probes.

The dump should expose `stagebox-limited` and `stagebox-limiter-output`, while hiding
`stagebox-usb` from this ordinary client. Customize these commands if the service
account, runtime directory or sink name was overridden. A missing USB device,
unsupported PCM format, busy device or invalid hardware mixer control produces an
audio-service failure. Fix the device/configuration rather than selecting another
output. The lighting controller continues independently.

Application tests measure every channel and the reference level, exercise PIN
gating and deduplication, and check process cleanup. Deployment tests render the
real graph and policy and exercise the commissioning guards. Physical analogue
level, USB recovery and speaker behavior still need verification on the Pi.

## Pi Bluetooth receiver

The Pi's built-in `hci0` radio is the A2DP sink. There is no external Bluetooth receiver.
Bluetooth is enabled with commissioned `app_audio_enabled` by default; `app_bluetooth_enabled: false`
disables it. `app_bluetooth_name` defaults to Stagebox and `app_bluetooth_pairing_timeout`
to 120 seconds. Set `app_bluetooth_name: Stagebox` explicitly if your existing
private inventory still overrides the old Stagebox name.
Private WirePlumber owns the Bluetooth endpoints, with the desktop monitor disabled to avoid two
sessions claiming them. Incoming A2DP audio becomes an input source; an explicit PipeWire loopback
sends it to `app_audio_sink` on the same private server used by the stereo test. No default sink,
headset/microphone profile or output fallback is allowed. Bluetooth device-volume synchronization is
enabled so the phone's own controls adjust its incoming stream before the limiter; they cannot change
physical USB gain or the limiter ceiling.

The competing Bluetooth widget is disabled in the kiosk user's `wf-panel-pi` configuration.
Its plugin displays its own “Connection successful” dialog when it observes a new pairing, even
if Stagebox handled it. The helper preserves the other desktop widgets, custom settings and
comments, using the packaged defaults for settings the user has not overridden. Desktop packages
remain installed. The panel watches its configuration and reloads its widgets; if an existing
dialog remains after upgrading, restart the desktop session or reboot once. Stagebox shows
pairing success inline. Disabling Stagebox Bluetooth leaves the desktop widget disabled; re-add
it in the desktop's panel preferences if returning the Pi to desktop Bluetooth control.

PipeWire's audio engine must run its processing thread in real-time; systemd grants priority up
to 88 and 64 MiB of locked memory to the server, WirePlumber policy daemon and application audio
clients. WirePlumber manages the graph but does not itself process audio, so its control threads
are not expected to be real-time scheduled. This works without a desktop session or RTKit.
Installed codecs negotiate normally, retaining SBC as a fallback rather
than forcing it on every phone; AAC availability depends on the distribution's PipeWire build.
One persistent read-only PipeWire monitor tracks source replacement, output loss and server
disconnects. Stable playback no longer starts four graph-dump processes per second or repeatedly
rewrites trust/pairability. The same limiter guard applies to every monitored snapshot.

On Sound, tap **Connect device** to open the pairing dialog. Select the name shown
in the dialog in your phone's Bluetooth settings before the countdown ends. Stagebox
accepts the first phone automatically using BlueZ's `NoInputNoOutput` / Just Works pairing.
The phone may show its own Pair prompt. **Cancel** is the only touchscreen control in
the dialog. Sound shows the phone's name and hides its hardware address.
Devices requiring legacy PIN entry are rejected with a clear message rather than opening a PIN UI.
Pairing closes on success, cancellation, timeout and application shutdown. BlueZ also enforces the
configured pairable/discoverable timeout if the application stops unexpectedly. Delayed agent
requests are scoped to their original window and cannot authorize a replacement attempt.
A Bluetooth daemon restart automatically reconnects and re-registers the touchscreen pairing agent.

Connect device and automatic reconnection require every managed sound supply to be
reachable, confirmed on and settled, with the shared audio output ready. The screen
explains whether it is waiting for sound power or the audio output. Disconnect,
Cancel pairing and authorized Maintenance cleanup remain available during sound
outages. An existing stream stays connected through the shutdown fade.

On application startup, Bluetooth remains blocked until the limited sink's gain has
been restored successfully. Retained zero gain in the independently running PipeWire
service cannot be mistaken for an audible output. Recovery retries after audio-service
outages. The existing persistent graph monitor checks the sink and limiter while idle
as well as while playing. Output loss immediately clears verified readiness when observed;
the application accepts new connections only after the graph is valid and gain has
been restored for that output generation. Replaced sink/limiter nodes and delayed replies
cannot reuse an earlier gain confirmation. This readiness is separate from intentional mute.
With no managed sound supplies, startup restores gain once and a later outage recovers
automatically if sound was enabled; a deliberate All off
remains muted until an explicit admin audio test restores it.

Several phones may be remembered, but only one may be connected and routed to the USB output.
Disconnect device disconnects without deleting the bond. A remembered phone can reconnect while
no phone is active and sound is ready, without reopening pairing or entering a PIN. A second phone cannot take over an
active connection; it is disconnected while its saved bond remains. New phones require an
operator-opened pairing window. Saved bonds retain their keys without BlueZ's blanket Trusted
flag, so A2DP/AVRCP connections still require Stagebox authorization and cannot bypass the active
phone check. No PIN or extra touchscreen action is required for a remembered phone. The
PIN-protected Maintenance page has a Bluetooth section showing
the saved-device count and **Forget all devices**. That action disconnects devices, closes pairing
and deletes every Pi-side bond. It is rejected outside an authorized Maintenance session. Bluetooth
cannot remove the corresponding entry from a phone's My Devices list; users must forget it there
if they want that saved entry removed too.

If someone forgets the receiver on their phone, open **Connect device** and pair again
from the phone. BlueZ asks Stagebox to authorize replacement of the old bond during
that window. Stagebox accepts the first eligible request without a kiosk prompt.
Because the old bond can still appear connected, Stagebox waits for a fresh audio
service authorization before closing the dialog. Cancellation or expiry disconnects
unclaimed links and unfinished replacements while keeping saved bonds. After each
radio change the receiver checks the current connections and authorizations again.
If cleanup fails, the receiver retries before accepting another connection.
A late link from a cancelled replacement cannot claim the receiver. That phone
can reconnect normally once it makes a fresh audio request. Other saved phones
remain eligible to reconnect while the receiver is free.
Use **Forget all devices** in Maintenance only if all saved pairings need clearing.
Changing the BlueZ re-pairing policy restarts the Bluetooth service and interrupts
any active Bluetooth audio.

Audio-profile authorization reserves the first bonded phone even if BlueZ has not yet marked
it connected. The allowlist includes BlueZ's Advanced Audio Distribution authorization UUID
(`0000110d-…`), as well as Audio Source/Sink and AVRCP. The radio advertises Audio Sink (`0000110b-…`);
that endpoint UUID alone is insufficient to authorize BlueZ's incoming A2DP listener.
The receiver poll confirms the connection afterwards; a Bluetooth connection alone
does not prove the phone has established A2DP audio. If a phone connects but is missing from its
audio-output picker, check `bluetoothctl show` for **Audio Sink** (`0000110b-…`) and the Bluetooth,
`stagebox-audio-policy` and `stagebox` service journals after reconnecting. Agent rejections include
their reason in the application journal; this distinguishes authorization failures from native
codec/transport failures.

Sound power off and Home All off fade the shared limited sink to zero over approximately 500 ms.
Any pending pairing request is cancelled and pairing is closed during shutdown.
Audio power commands are held during the fade. Once muted, local playback stops, an AVRCP Stop
request (Pause fallback) is sent to the phone, and every paired/connected device is disconnected
while saved bonds are retained. Automatic reconnection is blocked while audio output is muted.
The speaker-before-rack shutdown runs independently after the fade; a slow phone
cannot delay mains shutdown. A phone that does not support playback control is still disconnected.
Cleanup failures are shown and retried. If Bluetooth is unavailable during shutdown, playback stop
and disconnection are deferred until the receiver recovers. Audio gain returns to unity when managed
sound is powered on.

**Admin audio tests do not require managed sound power to be on or reachable.** They support
manually powered equipment and restore the limited sink's unity gain before starting. The output
limiter remains active during the test and Bluetooth playback.

After deployment, hard-refresh the kiosk. `scripts/verify-pi.sh` checks the powered Pi radio advertises
an A2DP sink and has at most one connection, that PipeWire has a real-time audio thread, the policy
daemon is active, and the desktop Bluetooth widget is disabled, without opening pairing or issuing
audio commands. Commission
with a phone on the actual Pi: pair without a PIN, play stereo audio, power sound off, verify the
fade and phone stopping/disconnection, restore sound power and reconnect without pairing again.
Try two saved phones to check that one cannot take over the other, then use Maintenance to forget
them both. The local acceptance suite exercises
the production services and browser with hardware boundaries recorded; it cannot verify a phone's
AVRCP implementation, RF range or the audible hardware fade.
Provisioning CI also starts an isolated PipeWire server from the rendered module configuration and
checks its Bluetooth device-export factory and real monitored node creation/removal, without using
Bluetooth or USB hardware. Regression tests run 120 playback checks with one graph monitor and one
loopback, while retaining source replacement and output isolation checks.

For an audible quality check, compare the admin reference music with Bluetooth through the same
USB path. While streaming, run `sudo -u stagebox env XDG_RUNTIME_DIR=/run/stagebox-audio
PIPEWIRE_RUNTIME_DIR=/run/stagebox-audio pw-top -b -n 5` (adapt the account/runtime path if configured).
Check the `ERR` counter for increasing xruns and `B/Q` for time spent processing each buffer.
The private graph should contain one phone input, one loopback and the limiter/USB output, not
repeatedly appearing routing clients. `pw-dump` on that same private runtime shows the negotiated
codec in the Bluetooth nodes' properties. Check `journalctl -b -u stagebox-audio -u
stagebox-audio-policy -u stagebox` for real-time, ALSA or Bluetooth transport errors.

The routing configuration follows the official [WirePlumber Bluetooth documentation](https://pipewire.pages.freedesktop.org/wireplumber/daemon/configuration/bluetooth.html)
and [PipeWire loopback client](https://docs.pipewire.org/page_man_pw-loopback_1.html).
