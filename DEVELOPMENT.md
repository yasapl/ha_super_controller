# Super Controller developer handover

Super Controller is a Home Assistant custom integration for mapping Zigbee2MQTT, ZHA,
Matter, and Home Assistant entity gestures. It includes 48 Zigbee2MQTT
and 37 ZHA device profiles, an action editor, native Matter and Zigbee2MQTT light
targets, and discovery of remotes, lights, and groups. ControllerX inspired the
device-profile approach. The integration runs in Home Assistant Core without
AppDaemon.

Develop Super Controller in this repository (`yasapl/ha_super_controller`).
[Matter Level Control](https://github.com/yasapl/ha-matter-level-control)
is a separate integration that owns the native Matter commands. Super Controller
calls its Home Assistant actions. The `feature/super-controller` branch in that
repository is the original prototype and serves as historical reference.

## Entity inputs

`entity_input.py` models Home Assistant entity sources and builds their gesture
profiles. Matter setup selects a device and collects its enabled Matter `event`
entities. These represent Generic Switch endpoints. Generic entity inputs read `event_type` from event
entities or watch a selected state or attribute. Event entities use the entity
state timestamp to distinguish repeated event types. Entity subscriptions are
removed on unload, and state updates go through the same gesture dispatcher as
MQTT messages. Matter Level Control is used for native Matter output, while
Matter input uses the built-in Matter integration.

Check Matter inputs with both a press-and-release button and a multi-press
button. Check a generic entity input with an enum sensor or a changing
attribute, and verify an entity-only entry loads with MQTT disabled.
[Home Assistant event entity API](https://developers.home-assistant.io/docs/core/entity/event/)

## ControllerX profiles

The integration bundles all 48 model profiles with Zigbee2MQTT mappings
in the pinned ControllerX catalog, including E2201. The setup flow stores a
model ID in `profile`. Existing entries without it continue to use E2201.
Entries can use a Home Assistant light, a Matter light, a native Zigbee2MQTT light or group, or run with
no target. The per-target coordinator owns movement for all three target types. Home
Assistant targets schedule brightness steps and cancel the timer on release,
timeout, or unload.

`profiles.py` loads `controllerx_profiles.json` in a worker thread. The catalog
keeps ControllerX target-specific mapping names to make automations and
upstream comparisons easier. Profiles do not execute ControllerX or require
AppDaemon. A profile recognizes action keys even if they have no default
mapping. Unsupported built-in light actions are available as automation events.
Direct control covers power and brightness, plus supported Zigbee2MQTT
colour-temperature actions.
The ZHA catalog lives in `controllerx_zha_profiles.json`. Both catalogs come
from the same ControllerX revision and are refreshed by the same importer.

ZHA entries store `input_type: zha`, the Home Assistant device registry
`device_id`, and the selected `profile`. The runtime filters native
`zha_event` messages by device ID and passes the normalized gesture to the
shared dispatcher. `zha_input.py` handles ControllerX's standard
command-and-arguments format and the model-specific decoders. When refreshing
the catalog, check ControllerX's `get_zha_action` overrides for changes.

To refresh the snapshot, check out the desired ControllerX revision and run its
`docs/gen_device_pages.py` with `apps/controllerx` on `PYTHONPATH` and the
upstream documentation dependencies installed. From Super Controller, import
the resulting catalog and review any dropped or renamed model and action IDs.

```sh
python scripts/import_controllerx_profiles.py \
  /path/to/controllerx/docs/docs/controllers/devices.json \
  <controllerx-commit>
```

## Zigbee2MQTT discovery

The setup flow and target picker temporarily subscribe to
`<base>/bridge/devices` and `<base>/bridge/groups`. Each subscription has a
two-second deadline and is removed when its read finishes. Discovery uses a
snapshot of the bridge catalogs and stores the same explicit MQTT topics as
manual setup. It makes no writes to the bridge. A custom base topic can be
entered before discovery.

The device picker uses known profile names or the Zigbee2MQTT `action`
expose. Exact model or vendor/model matches can select the profile
automatically. Targets are devices with a `light` expose and groups with a
known light member. If only the group catalog is available, all its groups
are offered because their members' capabilities cannot be verified.
Manual entry remains available for omitted devices, absent catalogs, and
custom configurations.
[Zigbee2MQTT bridge catalogs](https://www.zigbee2mqtt.io/guide/usage/mqtt_topics_and_messages.html#zigbee2mqttbridgedevices)

## Gesture overrides

**Button actions** opens the per-gesture editor. Entries with existing shared
hold targets show a menu to edit gestures or review those targets. The
`gesture_actions` options object is keyed by raw gesture ID (or the derived
RODRET `double_on` and `double_off`). An absent key uses the profile default,
`null` disables the built-in action, and a non-empty list holds a Home Assistant
action sequence. Save the original JSON from the action editor. The validation
helper compiles a copy when the settings are saved and again when the config
entry is loaded.

The action composer accumulates a draft in the options flow and saves only
after the user selects **Save actions**. The Zigbee2MQTT and Matter forms
append ordinary Home Assistant actions to that draft. Zigbee2MQTT supplies
multiple topics in one call. The Matter form creates a parallel block for
multiple lights so each receives its own Move or Stop. It stores entity IDs
under `target` for the visual editor. Editing also normalizes older Matter
actions that stored the entity ID in `data`. The Home Assistant
action editor can edit or reorder the entire sequence. Built-in profile
defaults still run for gestures without overrides.

Each override runs as its own Home Assistant script in restart mode. Scripts
receive `controller` (the same fields as the action event), `target_entity_id`
(the Home Assistant or Matter light, or `None`), and `target_command_topic` (the Zigbee2MQTT
command topic or `None`) as template variables. The runner operates
outside the per-light lock. An overridden release still stops native movement
owned by the remote. Unload cancels deferred taps and unloads custom scripts.

The RODRET emits raw taps immediately. Only a button with a custom double
sequence holds its single-tap action for the configured multi-click window. Other recognized
gestures resolve a pending single without waiting out that window. Existing

## Code map

| Path | Responsibility |
| --- | --- |
| [`__init__.py`](custom_components/super_controller/__init__.py) | Check dependencies, share one command coordinator per light, subscribe each config entry, and clean up on unload or shutdown. |
| [`config_flow.py`](custom_components/super_controller/config_flow.py) | Set up controllers by discovery or manual topic, select targets, edit gestures, and reload after options change. |
| [`z2m_discovery.py`](custom_components/super_controller/z2m_discovery.py) | Read the bridge catalogs and build the remote and target pickers. |
| [`profiles.py`](custom_components/super_controller/profiles.py) | Load the pinned ControllerX catalog and resolve profile gestures. |
| [`saved_profiles.py`](custom_components/super_controller/saved_profiles.py) | Store model profiles in Home Assistant and bind Matter gesture keys to the current remote. |
| [`gesture_sequence.py`](custom_components/super_controller/gesture_sequence.py) | Match ordered gesture blocks against the controller's monotonic clock and reject ambiguous timing windows. |
| [`action_sequence.py`](custom_components/super_controller/action_sequence.py) | Validate Home Assistant action sequences while keeping stored options JSON-serializable. |
| [`controller.py`](custom_components/super_controller/controller.py) | Subscribe to inputs, route gestures, serialize commands per light, and track the active hold and timeout. |
| [`entity_input.py`](custom_components/super_controller/entity_input.py) | Resolve Matter and Home Assistant entity gestures and default mappings. |
| [`const.py`](custom_components/super_controller/const.py) and [`translations/en.json`](custom_components/super_controller/translations/en.json) | Persisted keys, defaults, and UI text. |
| [`manifest.json`](custom_components/super_controller/manifest.json) and [`hacs.json`](hacs.json) | Home Assistant integration metadata and Marketplace packaging metadata. |

## Runtime behaviour

Each remote gets its own sequence matcher. A timing window includes its
minimum wait and excludes its deadline. Matching consumes the participating
gestures before ordinary dispatch. It does not schedule an expiry action.
Release handling still stops any active hold owned by the controller.

Saved profiles use Home Assistant storage under
`super_controller.controller_profiles`. Matter profiles derive portable
button keys from the endpoint and entity description suffix of the Matter
registry unique ID. Config flows translate a profile to local gesture IDs
when applying it. If a required input is absent, skip that profile rather
than applying a partial map. This leaves the controller's light target and
its custom Home Assistant actions independent of the model defaults.

The MQTT client subscribes to the Zigbee2MQTT **device topic**, such as
`zigbee2mqtt/Kitchen RODRET`. Expect a JSON object with an `action` field.
Retained messages, malformed JSON, and actions absent from the model's profile
are ignored. The gesture table below describes the RODRET defaults for Matter. See the
[controller guide](docs/controllers.md#ikea-rodret-e2201) for user-facing details. Two
matching taps within the configured window generate a `double_on` or `double_off` event.
The optional `multi_click_window` entry option is stored in milliseconds and
defaults to 350 ms. The same interval determines when a pending legacy tap runs. Custom counts
are stored under `multi_click_actions`, keyed by base gesture and string count.
Each value is an interval in milliseconds or `null` to inherit the controller
window. Action sequences are stored in `gesture_actions` using `<gesture>$<count>`
keys or the original double-click IDs. The runtime keeps a separate burst per
configured base gesture and filters candidate counts against each inter-click
gap. The resolved synthetic event includes `payload.click_count`, and the raw
gesture events still fire as clicks arrive.
Tap actions are deferred only for a button with a custom double-press sequence.

| Incoming action | Outgoing action for a Matter target |
| --- | --- |
| `on` | `light.turn_on` |
| `off` | `light.turn_off`, or `scene.turn_on` / `script.turn_on` for the configured override |
| `brightness_move_up` | `matter_level.move` with `direction: up` |
| `brightness_move_down` | `matter_level.move` with `direction: down` |
| `brightness_stop` | `matter_level.stop` when this remote owns the active hold |

Move receives `entity_id`, `direction`, and `rate`. Stop receives
`entity_id`. The light performs the ramp. The integration sends a single
native Move per hold and has no periodic brightness updates.

All remotes targeting the same light share one coordinator and lock. A new
hold, or a tap, stops an existing hold before proceeding. Repeated Move
messages for the active gesture are ignored while its timer is armed.
A release from a different remote cannot stop the active hold. Timer callbacks
check the identity of the hold so an old callback cannot stop a newer hold.
On unload or shutdown the integration unsubscribes and attempts to stop a
hold owned by that entry. A failed Move triggers a best-effort Stop. The
hold timeout also attempts Stop, with one retry a second later if that call
fails. If both timeout attempts fail, the next applicable gesture can retry
Stop. A tap or new hold waits for Stop to succeed before issuing its command.

## Compatibility with shared hold targets

Earlier builds stored `hold_matter_lights` and `hold_z2m_topics` as
lists of Matter entity IDs and normalized Zigbee2MQTT command topics. When
these lists contain targets, brightness holds use them in place of the default
light. Taps still use the existing action override or default light. Custom
gesture overrides take precedence. Existing entries fall back to their
default light for brightness holds.

A Zigbee2MQTT remote keeps one MQTT subscription and emits one controller event per
gesture. It dispatches moves in parallel through the existing per-target
coordinators. Matching target addresses share a coordinator, and repeated
selections use it once per gesture. Releases and unload stop only movement
owned by the remote. No Home Assistant light state is consulted for a hold.

## Native Zigbee2MQTT actions

The integration registers `super_controller.zigbee_move` and
`super_controller.zigbee_stop` during integration setup. Both accept a
`topics` list of device, group or command topics. Move takes a
`direction` (`up` or `down`) and a `rate` from 1 to 254, defaulting to 50.
These actions publish directly and also work in Home Assistant automations.
Custom gesture sequences made up of native Move and Stop actions run in order
with other native-only sequences on the same controller. This covers both the
Zigbee2MQTT and Matter actions, including native-only parallel blocks. Assign Stop to the release gesture for explicit
Move sequences.

## Native Zigbee2MQTT output

The `z2m_light_topic` field stores the complete MQTT command topic with the
`/set` suffix. Both a device topic and a complete command topic are accepted
in the setup and options forms. Choose either this field or `light`. The output
uses Home Assistant's MQTT connection and requires no Matter actions.

The coordinator shares a lock across remotes with the same target transport
and address. For Zigbee2MQTT, a hold sends `brightness_move` or
`color_temp_move` with a signed rate. Stop sends `"stop"` using the active
hold's attribute. Power, preset, and step commands also publish to `/set`.
All commands are non-retained. The timeout publishes Stop if a release is
missed and retries a failed publish once. A successful publish does not
confirm the light executed the command.

To validate on hardware, configure a native MQTT target and listen on its
`/set` topic. Verify one Move per hold, the matching Stop on release or timeout,
and power, brightness, and supported colour-temperature gestures. Test with
the light on and short of either movement limit.
[Zigbee2MQTT brightness commands](https://www.zigbee2mqtt.io/devices/AC10786-DIM.html#movingstepping) · [Zigbee2MQTT colour-temperature examples](https://www.zigbee2mqtt.io/devices/10454468.html)

## Configuration compatibility

Zigbee2MQTT entries use the exact MQTT topic as their unique ID and store it as
`topic`. Entity entries instead store `input_type`, `input_entities` (entity IDs
and their gesture lists), and `input_attribute`. Their unique IDs include
the sorted entity IDs and optional attribute for entity-based inputs. New Matter
device entries use the registry device ID as the source identifier and store its
button entity IDs and gestures for dispatch. Matter button hold overrides are
stored per source entity in `matter_hold_directions`. The built-in BILRESA
dual-button profile resolves Button (1) and Button (2) from the Home Assistant
Matter event registry's endpoint IDs. All entries store initial target fields. Options override the target and can set
`rate` (1–254, default 50, in brightness levels per second
or mireds per second for Zigbee2MQTT colour-temperature movement), and
`max_hold` (1–60 seconds, default 10). Changing the topic currently requires setting up
a new entry.

Preserve saved keys when extending the integration. If their meaning or shape
must change, add a config-entry migration. The config flow selects the
schema library used by the running Home Assistant version. Test both supported
API paths when changing the forms.
[Home Assistant config-entry lifecycle and migration](https://developers.home-assistant.io/docs/config_entries_index/)

## Set up a development instance

1. Clone this repo and use a test Home Assistant instance with MQTT configured.
   For Matter tests, install and configure Matter Level Control, then pair a
   light that supports Move and Stop. For native Zigbee2MQTT tests, use a
   compatible light or group on the same MQTT broker.
2. Copy `custom_components/super_controller` into the instance's
   `custom_components` directory and restart Home Assistant. For repeatable
   development tests, record the Super Controller commit and the versions of
   Home Assistant and Matter Level Control.
3. Add **Super Controller** under **Settings → Devices & services**. Use
   **Find Zigbee2MQTT devices** for hardware testing or **Enter topics manually**
   with a dedicated topic such as `super_controller/dev` for synthetic tests.
   Select the target for the transport you are testing.

## Verify a change

Run `python -m unittest discover -s tests` in the Home Assistant development
environment to check gesture sequence timing and profile rebinding.

Run `git diff --check` and compile the component with the Python version used
by the target Home Assistant instance.

```sh
python -m compileall -q custom_components/super_controller
```

With a controller entry using `super_controller/dev`, send gestures from
**Developer tools → Actions** using `mqtt.publish`. Change the payload for
each row in the gesture table. Start dimming tests with the light on and
near the middle of its brightness range.

```yaml
action: mqtt.publish
data:
  topic: super_controller/dev
  payload: '{"action":"brightness_move_up"}'
  retain: false
```

- Send Move followed by Stop before the timeout. The light should ramp in
  the requested direction and stop on release. Repeat for the other direction.
- Send only Move and check that motion stops after the configured timeout,
  before the light reaches its brightness limit. Use a slow rate and a short
  timeout to make this observable.
- Check normal taps, then set and clear the OFF override. Send malformed
  JSON or an unknown action and confirm that it has no effect.
- Configure a second test topic for the same light. Start a hold from each
  remote in succession and verify that the first remote's release cannot
  stop the second remote's hold. Reload or disable an entry during its hold
  and check that the light stops.
- Repeat tap, hold, and release with a real RODRET. If synthetic events work
  but the remote does not, listen to the actual Zigbee2MQTT device topic and
  compare the topic and payload to the table above.

At `712adff`, 28 local smoke tests passed on Home Assistant 2026.9.1 and
2026.11.3. They used simulated MQTT catalogs and light calls to exercise setup,
manual fallback, action sequences, double taps, shared targets, native Move/Stop,
and the missed-release timeout. The test harness was local scratch work. This
repository has no committed automated suite or CI.

The project owner verified the original RODRET-to-Matter setup. Live testing of
the discovery picker, native Zigbee2MQTT targets, and per-gesture action editor
is pending.
[Home Assistant MQTT documentation](https://www.home-assistant.io/integrations/mqtt/) · [Zigbee2MQTT IKEA E2201 actions](https://www.zigbee2mqtt.io/devices/E2201.html)

## Extend and release

- A new remote profile should translate its input into gestures at the input
  boundary. Reuse the per-target coordinator for native light movement so
  the new profile respects existing holds, releases, and timeouts.
- Built-in cover and media-player target modes remain future work. Custom
  Home Assistant actions can already target covers and media players.
- On Home Assistant 2026.11 and later, use **Settings → Marketplace → Add
  from link** to add the repository for testing.
  When the repository has no GitHub release, the Marketplace uses the latest
  default-branch commit and displays its hash. Keep the existing `hacs.json`
  filename for Marketplace compatibility.
- For every release, update the integration manifest version and add a dated
  entry to [CHANGELOG.md](CHANGELOG.md). Put any required upgrade steps first.
  Group user-facing changes under short headings and use one concise bullet
  per change so the notes are easy to scan in the Home Assistant update dialog.
  Use headings only for sections with changes. After verification, publish a
  GitHub Release from that commit with the matching version tag. Paste the corresponding
  changelog entry into the GitHub Release description so it appears in the
  Home Assistant Marketplace update dialog. Verify the published release
  includes the notes.
  [Marketplace installation](https://www.home-assistant.io/integrations/marketplace/#custom-repositories) · [Marketplace release guidance](https://contributors.home-assistant.io/marketplace/guides/releases/)
