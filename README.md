# Super Controller

Map physical remote gestures to Home Assistant actions. Choose from 48
Zigbee2MQTT controller profiles based on the ControllerX catalog. Control a
Matter light or a Zigbee2MQTT light or group directly, or use controller
events in automations.

## Requirements

- Home Assistant with MQTT connected to the same broker as Zigbee2MQTT.
- A supported Zigbee2MQTT remote.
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

## RODRET controls

| Gesture | Default action |
| --- | --- |
| Tap ON | Turn on the light |
| Tap OFF | Turn off the light |
| Hold ON | Start brightening |
| Hold OFF | Start dimming |
| Release either hold | Stop dimming |
| Double tap ON | Emit `double_on` |
| Double tap OFF | Emit `double_off` |

Start with the light on when testing hold-to-dim. The light performs the
brightness change after receiving a native Move command. Super Controller
sends a native Stop on release or after the configured timeout if the release
is missed. The timeout defaults to 10 seconds. If the timeout Stop fails,
Super Controller retries it once after one second.

Under **Configure → Light settings**, you can change the target, movement rate,
or timeout.
Select a scene or script to run on an OFF tap, or clear that selection to
restore the light-off action.

## Configure button actions

Open **Settings → Devices & services → Super Controller → Configure → Button
actions**. Choose a gesture, then select how it should behave.

| Option | Behaviour |
| --- | --- |
| Use profile default | Restore the built-in mapping and any existing OFF tap setting. |
| Custom actions | Build a sequence in Home Assistant's action editor, including scenes, scripts, conditions, and delays. |
| Disabled | Skip the gesture's built-in action. Controller events still fire, and releasing an active native hold still stops it. |

For a RODRET, choose `double_on` or `double_off` to configure the corresponding
double press. When a button has a custom double action, a single tap waits up
to 350 ms. A matching second tap runs the double action once and skips both
single-tap actions. Other buttons keep their normal latency. Native hold and
release do not wait for the double-press window.

## Controller events

Supported gestures emit `super_controller_action`. Event data includes the
controller's `model`, MQTT `topic`, config `entry_id`, raw `action`,
ControllerX `mappings` by target type, and original MQTT `payload`. For example,
use this Home Assistant automation trigger for a RODRET double press:

```yaml
triggers:
  - trigger: event
    event_type: super_controller_action
    event_data:
      topic: zigbee2mqtt/Kitchen RODRET
      action: double_on
```

A RODRET double press is two identical tap messages within 350 ms. The event
stream still includes both raw taps and the double event even when a custom
double action consumes the two single-tap actions.

With a Matter light selected, supported profile defaults run on/off, toggle,
brightness steps and presets, or native Move/Stop. Zigbee2MQTT targets use the
profile's Zigbee2MQTT Light mapping when available. They also support
colour-temperature movement and steps where the remote maps those gestures and
the light supports the commands. Other mappings, including colour, covers and
media, are available through events for automations.
See the [bundled profiles](custom_components/super_controller/controllerx_profiles.json)
for the exact models and actions available over Zigbee2MQTT.

## Development

See the [developer handover](DEVELOPMENT.md) for architecture, testing, and releases.

## Credits and license

Controller profiles and per-gesture overrides are inspired by
[ControllerX](https://xaviml.github.io/controllerx/).

Super Controller is released under the [MIT License](LICENSE).
