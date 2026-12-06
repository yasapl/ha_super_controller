# Super Controller

Map physical remote gestures to Home Assistant actions. The first controller
profile uses an **IKEA RODRET E2201** paired with **Zigbee2MQTT** to control
a **Matter light**.

## Requirements

- Home Assistant with MQTT connected to the same broker as Zigbee2MQTT.
- An IKEA RODRET paired with Zigbee2MQTT.
- [Matter Level Control](https://github.com/yasapl/ha-matter-level-control)
  installed and configured in Home Assistant.
- A Matter light in Home Assistant that supports Level Control Move and Stop.

## Install

In HACS, add `https://github.com/yasapl/ha_super_controller` as a custom
repository of type **Integration**, then download **Super Controller**. For a
manual installation, copy `custom_components/super_controller` from this
repository into Home Assistant's `custom_components` directory.

After restarting Home Assistant, go to **Settings → Devices & services → Add
integration → Super Controller**. Enter the remote's Zigbee2MQTT device topic
(for example, `zigbee2mqtt/Kitchen RODRET`) and select the Matter light.

## RODRET controls

| Gesture | Default action |
| --- | --- |
| Tap ON | Turn on the light |
| Tap OFF | Turn off the light |
| Hold ON | Start brightening |
| Hold OFF | Start dimming |
| Release either hold | Stop dimming |

Start with the light on when testing hold-to-dim. The light performs the
brightness change after receiving a native Move command. Super Controller
sends a native Stop on release or after the configured timeout if the release
is missed. The timeout defaults to 10 seconds. If the timeout Stop fails,
Super Controller retries it once after one second.

In **Configure**, you can change the target light, movement rate, or timeout.
Select a scene or script to run on an OFF tap, or clear that selection to
restore the light-off action.

## Credits and license

Controller profiles and per-gesture overrides are inspired by
[ControllerX](https://xaviml.github.io/controllerx/).

Super Controller is released under the [MIT License](LICENSE).
