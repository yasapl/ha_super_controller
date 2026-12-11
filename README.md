# Super Controller

Map Zigbee2MQTT and ZHA remotes, Matter buttons, and Home Assistant entity changes
to actions. Control a Home Assistant light, Matter light, or Zigbee2MQTT light or group directly,
or use custom actions and automation events.

## Requirements

- For Zigbee2MQTT remotes or lights, connect Home Assistant MQTT to the
  Zigbee2MQTT broker. See the [supported controllers](docs/controllers.md).
- For a Matter remote, pair it with Home Assistant's Matter integration.
  The remote must expose at least one button event entity.
- For a Matter light, install and configure
  [Matter Level Control](https://github.com/yasapl/ha-matter-level-control)
  and choose a light that supports Move and Stop. For a native Zigbee2MQTT
  target, check the device's Zigbee2MQTT documentation for movement support.

## Install or update

On Home Assistant 2026.11 or later, open **Settings → Marketplace → Add from
link** and add `yasapl/ha_super_controller`. Connect GitHub if prompted. Open the
repository in the Marketplace and select **Install**.

For an existing Marketplace installation, open **Settings → Updates**, apply
the Super Controller update, and restart Home Assistant. The update dialog
includes the changelog for the available release. Your existing controller
entries are available after restart.
[Changelog](CHANGELOG.md)
[Home Assistant Marketplace documentation](https://www.home-assistant.io/integrations/marketplace/#keeping-installations-up-to-date) · [Marketplace versioning](https://contributors.home-assistant.io/marketplace/guides/releases/)

For a manual installation, copy `custom_components/super_controller` into
Home Assistant's `custom_components` directory, restart Home Assistant, then
open **Settings → Devices & services → Add integration → Super Controller**.

## Set up a controller

| Input | Setup |
| --- | --- |
| Zigbee2MQTT | Choose **Find Zigbee2MQTT devices** or **Enter Zigbee2MQTT topics manually**. Choose a compatible profile if the controller is unrecognized. |
| ZHA | Choose **ZHA controller** and select a paired device. Choose its ControllerX profile if the model is unrecognized. |
| Matter | Choose **Matter controller** and select the remote. Its enabled Matter button entities are grouped in one entry. |
| Home Assistant | Choose **Home Assistant entity** and select an event entity, sensor, or another entity. Use **State attribute** for an input such as a sensor's `action` attribute. |

Select a Home Assistant light, a Matter light, or a Zigbee2MQTT light or group as the default target.
Under **Light settings**, select a discovered **Zigbee2MQTT light or group**
by name or enter its MQTT topic in the same field.
Leave the target fields empty to configure custom actions or use automation events.
Change the default target under **Configure → Light settings**, or use
**Find a Zigbee2MQTT light or group** to select a target by name.

See [Controllers](docs/controllers.md) for the default mappings and how to
enter gesture values for a Home Assistant sensor.

## Native light control

Hold-to-dim uses native Move and Stop commands on compatible targets. Super
Controller sends Stop on release or after the configured timeout, which
defaults to 10 seconds. If the timeout Stop call fails, it retries once
after one second. Adjust the movement rate and timeout under **Configure →
Light settings**.

## Configure button actions

Open **Settings → Devices & services → Super Controller → Configure → Button
actions**. Choose a gesture, then select how it should behave. If your entry
already uses shared hold targets, choose **Edit a gesture** to open the editor.

| Option | Behaviour |
| --- | --- |
| Use profile default | Restore the built-in mapping. |
| Custom actions | Build a sequence in Home Assistant's action editor, including scenes, scripts, conditions, and delays. |
| Disabled | Skip the gesture's built-in action. Controller events still fire, and releasing an active native hold still stops it. |

Open **Configure → Multi-click actions** to choose a gesture, a click count of
two or more, and an optional maximum interval between consecutive clicks.
Attach actions using the same editor as **Button actions**. A blank interval
uses the controller's **Multi-click timing** setting, which defaults to 350 ms.

You can define multiple counts for the same gesture. A shorter count waits
while a configured longer count is still possible. If the count matches no
action, the clicks run individually. Gestures reported by the remote, such
as its own triple-click, stay available in **Button actions**.

For sequences that combine different buttons, holds or timing windows, use
**Configure → Controller profile → Gesture sequences**. The same profile can
store light action mappings and be reused with another remote of the same
model. See the [controller profile guide](docs/controllers.md#custom-controller-profiles).

## Assign actions to a gesture

A controller with a default light target uses its profile mappings as soon as
setup is complete. Use **Button actions** when you want to change a gesture or
control different targets.

Choose a gesture, select **Custom actions**, then add actions to the sequence.

| Editor option | What you can configure |
| --- | --- |
| **Add native Zigbee2MQTT action** | Brighten, dim, or stop one or more Zigbee2MQTT lights or groups. Pick the names from discovery or enter topics manually. |
| **Add native Matter action** | Brighten, dim, or stop one or more Matter lights. Requires Matter Level Control. |
| **Add Home Assistant actions** or **Edit all actions** | Use the full Home Assistant editor for actions such as scenes, scripts, ZHA lights, and grouped or conditional actions. For actions that support multiple targets, select them in the action's target field. |

Native actions suggest Brighten, Dim, or Stop from the selected gesture when
the profile has a matching action. You can change that choice to remap the
button. You can mix native actions and Home Assistant actions in one sequence.
Select **Save actions** when the sequence is ready.

For native dimming, configure a Stop action with the same targets on the
release gesture. The built-in missed-release timeout applies to profile
defaults. Zigbee2MQTT brightness moves leave lights that are off in the off
state.

To keep tap control in an existing automation, leave the default light
target empty under **Light settings**. Entries with saved shared hold targets
can still edit or clear them under **Button actions → Existing hold targets**.

## Controller events

Supported gestures emit `super_controller_action`. Event data includes the
controller's `model`, MQTT `topic`, config `entry_id`, raw `action`,
`mappings` by target type, and source `payload`. Entity inputs also include
`entity_id` and `input_type` (`matter` or `entity`). ZHA inputs include
`device_id`, `input_type: zha`, and the original ZHA event data as `payload`. Use `payload.action` for the
raw event or state value when several Matter buttons are configured. This
automation triggers on the `toggle` gesture from a Zigbee2MQTT remote.

A matched gesture sequence also emits `super_controller_action` with
`action: sequence:<sequence name>` and the final gesture's payload.

```yaml
triggers:
  - trigger: event
    event_type: super_controller_action
    event_data:
      topic: zigbee2mqtt/Kitchen remote
      action: toggle
```

With a Home Assistant light selected, profile defaults use standard light actions. Holds repeat brightness steps on dimmable lights until release or timeout.

With a Matter light selected, supported profile defaults run on/off, toggle,
brightness steps and presets, or native Move/Stop. Zigbee2MQTT targets use the
profile's Zigbee2MQTT Light mapping when available. They also support
colour-temperature movement and steps where the remote maps those gestures and
the light supports the commands. Other mappings, including colour, covers and
media, are available through events for automations.
See the [controller guide](docs/controllers.md) for supported models, gesture mappings, and device-specific behaviour.

## Development

See the [developer handover](DEVELOPMENT.md) for architecture, testing, and releases.

## Credits and license

Controller profiles and per-gesture overrides are inspired by
[ControllerX](https://xaviml.github.io/controllerx/).

Super Controller is released under the [MIT License](LICENSE).
