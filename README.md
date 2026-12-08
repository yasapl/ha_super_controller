# Super Controller

Map physical remote gestures to Home Assistant actions. Choose from 48
Zigbee2MQTT controller profiles based on the ControllerX catalog. Control a
Matter light or a Zigbee2MQTT light or group directly, or use controller
events in automations.

## Requirements

- Home Assistant with MQTT connected to the same broker as Zigbee2MQTT.
- A [supported Zigbee2MQTT controller](docs/controllers.md).
- For a Matter light, install and configure
  [Matter Level Control](https://github.com/yasapl/ha-matter-level-control)
  and choose a light that supports Move and Stop. For a native Zigbee2MQTT
  target, check the device's Zigbee2MQTT documentation for movement support.

## Install or update

On Home Assistant 2026.11 or later, open **Settings → Marketplace → Add from
link** and add `yasapl/ha_super_controller`. Connect GitHub if prompted. Open the
repository in the Marketplace and select **Install**.

For an existing Marketplace installation, open **Settings → Updates**, apply
the Super Controller update, and restart Home Assistant. During development,
Marketplace installs the current commit on `main` and displays its commit hash
as the version. Your existing controller entries are available after restart.
[Home Assistant Marketplace documentation](https://www.home-assistant.io/integrations/marketplace/#keeping-installations-up-to-date) · [Marketplace versioning](https://contributors.home-assistant.io/marketplace/guides/releases/)

For a manual installation, copy `custom_components/super_controller` into
Home Assistant's `custom_components` directory, restart Home Assistant, then
open **Settings → Devices & services → Add integration → Super Controller**.

## Set up a controller

In the setup flow, choose **Find Zigbee2MQTT devices** and select your controller
by name. Choose a compatible profile if the controller's model is not recognized.
Select a Zigbee2MQTT light or group from the list, or select a Matter light.
Leave both target fields empty for custom actions and automation events only.

Use **Enter topics manually** if there is no inventory or an expected device
is missing. You can enter a custom Zigbee2MQTT base topic for discovery.
To change an existing target, open **Configure → Find a Zigbee2MQTT light or
group** or edit it directly under **Light settings**.

## Native light control

Hold-to-dim uses native Move and Stop commands on compatible targets. Super
Controller sends Stop on release or after the configured timeout, which
defaults to 10 seconds. If the timeout Stop call fails, it retries once
after one second. Adjust the movement rate and timeout under **Configure →
Light settings**.

## Dim several lights with one remote

Open **Configure → Button actions → Hold targets** to select several Matter lights,
Zigbee2MQTT lights or groups, or a mix of both. Brightness holds go to the
selected targets and release stops the holds this remote started. The target
list applies to brightness holds only.

For a tap automation, clear the light target under **Light settings** and
select the dimming targets under **Hold targets**. Keep the existing automation
for power control. Zigbee2MQTT uses the native `brightness_move` command, so
lights that are off stay off. Configure the movement rate and missed-release
timeout under **Light settings**.

## Configure button actions

Open **Settings → Devices & services → Super Controller → Configure → Button
actions → Edit a gesture**. Choose a gesture, then select how it should behave.

| Option | Behaviour |
| --- | --- |
| Use profile default | Restore the built-in mapping and any existing OFF tap setting. |
| Custom actions | Build a sequence in Home Assistant's action editor, including scenes, scripts, conditions, and delays. |
| Disabled | Skip the gesture's built-in action. Controller events still fire, and releasing an active native hold still stops it. |

## Controller events

Supported gestures emit `super_controller_action`. Event data includes the
controller's `model`, MQTT `topic`, config `entry_id`, raw `action`,
ControllerX `mappings` by target type, and original MQTT `payload`. For example,
this Home Assistant automation triggers on the `toggle` gesture from a remote.

```yaml
triggers:
  - trigger: event
    event_type: super_controller_action
    event_data:
      topic: zigbee2mqtt/Kitchen remote
      action: toggle
```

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
