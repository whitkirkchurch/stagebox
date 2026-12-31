# Colour mixer and generated lighting scenes

Each lighting zone has a QLC fixture group and independent brightness and colour
layers. Stagebox uses pre-generated QLC functions with QLC+ 5.2.2.

## Main hall mixer

White and all mixer functions share the zone's exclusive colour layer. Mixed
opens five option rows, each showing its selected option:

| Group      | Options                        |
| ---------- | ------------------------------ |
| Palette    | Rainbow, RGB, Festive          |
| Order      | Sequence, Random               |
| Layout     | Together, Individual (`mixed`) |
| Transition | Fade, Snap                     |
| Speed      | Slow, Fast                     |

Festive contains red, green and warm white. Its QLC cue names use `spooky`.
Each palette button has an always-visible stripe containing its mix.
Defaults are Rainbow / Random / Individual / Fade / Fast.
A changed option selects the matching function immediately when brightness is on.
While Off, changes update the preference without starting functions. Back preserves
choices. Zone Off retains them; a lighting power cycle resets them and selects White.

Each zone can have its own mixer; Stage currently has only automatic warm White.

## Workspace generation

Configure fixture membership and arrangement in QLC fixture groups. Reference each
group's exact name in dashboard JSON. Groups must be nonempty and must not share
fixtures. The current generator supports single-head RGB fixtures with one master
dimmer; channel positions are read from the selected fixture mode, never inferred
from DMX addresses. Unsupported or missing definitions fail before writing output.

Keep the corresponding `.qxf` profiles under the deployment's
`files/qlcplus/fixtures/`. The public Stagebox demo uses a synthetic single-head
RGB fixture whose dimmer and R/G/B channels occupy positions 0/1/2/3.
Additional shutter/mode channels retain the workspace's fixture setup values.

```bash
uv run --locked --group dev python scripts/generate-colour-cycle-matrix-functions.py \
  --workspace files/qlcplus/wcc.qxw --config dashboard.json
```

Pass the JSON representation of your site's `app_dashboard_config` as
`dashboard.json`. Use `--fixtures` if your fixture profiles are stored elsewhere.
Run the same command with `--check` to verify the expected functions. With no
arguments the generator uses the public demo workspace and the app role defaults.
The script creates dimmer-only brightness scenes, RGB-only static colour scenes,
and 48 RGBMatrix functions per enabled mixer. Stage Half uses dimmer 127 and Full
uses 255; both share warm White RGB `(255, 214, 153)`.
It also updates the RGB script's generated colour table from `cycles.py`, the
same palette used for dashboard stripes. `--check` detects palette drift too;
use `--script` to select a different RGB script output path.

Function names are `Stagebox <zone-id> brightness <option-id>`,
`Stagebox <zone-id> colour <option-id>`, and
`Stagebox <zone-id> mixer <palette> <order> <layout> <transition> <speed>`.
Names and combinations come from the same Python enumeration as runtime and health.
Existing matching IDs and unrelated workspace content are preserved. New IDs are
allocated above existing ones. Generation is deterministic and validates inputs
before replacing the workspace. Remove obsolete generated functions and their
references in QLC before regenerating; they are never silently deleted.

The read-only `QLC expected functions` pre-commit hook checks every expected name
exists exactly once in the demo workspace. Missing or duplicate functions
fail the commit with names and a regeneration command. It runs in CI's existing
pre-commit job too. Runtime's Lighting controls health check compares the installed
configuration with discovered QLC functions; missing functions return unhealthy
status without hiding working controls.

## Timing and deployment

The default Slow Fade takes 5 seconds and holds each target for 1.5 seconds.
Fast Fade takes 400ms and holds each target for 100ms. Slow and Fast Snap
advance every 1500ms and 500ms respectively.

A deployment can set `app_dashboard_config.colourMixer.palettes` and
`app_dashboard_config.colourMixer.speeds`. Each supplied mapping replaces the
corresponding default mapping. Palette values are lists of colour keys from
`src/stagebox/cycles.py`. For each speed, supply positive millisecond values
for `fadeMs`, `holdMs` and `snapMs`. The RGB matrix step lasts
`fadeMs + holdMs` in Fade mode. Each zone's mixer defaults must reference
options in the resulting mappings.

Brightness scene changes fade in over 500ms and fade out
over 750ms to avoid a visible dip. The Selectable Colour Cycle RGB script owns
layout, order and palette behavior; Python controls function selection.

Generate and review workspace changes on the control machine. Deploy the matching
application/configuration and workspace together using the normal app and qlcplus
roles. Dashboard configuration is repository-owned and deployed by Ansible; make
dashboard changes in `app_dashboard_config` and commit the matching workspace.
Record QLC edits with [the workspace workflow](qlcplus.md#workspace) before deploying. Hardware
commissioning should verify both zones, brightness replacement, White/mixer
replacement and zone Off. Reload the kiosk after dashboard updates.
