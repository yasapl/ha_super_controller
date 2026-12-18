# Controllers

## ZHA

Choose **ZHA controller** and select a paired device. Super Controller uses
the device's `zha_event` messages, so a separate button event entity is
optional. Select a ControllerX profile if the model is unrecognized.

The [bundled ZHA catalog](../custom_components/super_controller/controllerx_zha_profiles.json)
lists all 37 profiles and their gesture IDs. With a default light target,
supported power and brightness gestures work immediately. Use **Button actions**
to map other gestures, including ControllerX gestures for covers and media
players, to Home Assistant actions.

For IKEA E1743 and E2201, the default mappings use `on` and `off` for taps,
`move_with_on_off_0_83` and `move_1_83_0_0` for brightness holds, and `stop`
or `stop_with_on_off` for release. The move rate from the remote can vary
with its firmware. Super Controller uses the rate set under **Light settings**.

## Matter

Select the Matter remote after pairing it in Home Assistant. Super Controller
groups its enabled button event entities in one entry. When there are several
buttons, **Button actions** shows the name of the button next to each gesture.
On devices that report counted presses, `multi_press_1` is **Single press**
and `multi_press_2` is **Double press**. Existing button-based entries still use
their selected entities.

For the IKEA BILRESA dual button, holding **Button (1)** brightens and
holding **Button (2)** dims with a default light target. To change either
direction, open **Configure → Button actions → Map a gesture**, select
that button's **Hold** gesture, and choose **Brighten continuously**,
**Dim continuously**, or **Alternate hold direction**. Existing hold choices
are available in the same editor. Custom actions under **Button actions**
take precedence.

On a Matter or Home Assistant light entity, double-press **Button (1)** for
the next light preset or **Button (2)** for the previous one. A tunable-white
target steps through the white entries. A target that reports colour support
cycles through both whites and colours in one list. Custom gesture mappings
can change either default.

| Gesture | Default action with a light target |
| --- | --- |
| Single press | Toggle. This uses `multi_press_1`, `short_release` when the button also reports a long press, or `initial_press` on other momentary switches. |
| `long_press` | Start brightness movement in the assigned direction. The generic default alternates between holds. |
| `long_release` | Stop dimming. |
| `switch_latched` | Toggle. |
| Other events | Assign an action in **Button actions**. |

## Home Assistant entities

Super Controller reads an event entity’s advertised event types, an enum
entity’s options, or a binary sensor’s `on` and `off` states. For a sensor or
attribute with other values, enter each exact value on its own line under
**Additional gesture values**. For example, an `action` attribute could report
`brightness_move_up`, `brightness_move_down`, and `brightness_stop`.

With a default target, `on`, `off`, and `toggle` control power, and the three
brightness gestures start or stop dimming. Use **Button actions** to map
other values. Two consecutive reports of the same state or attribute value
count as one change. Event entities can report consecutive presses of the
same type.

## Zigbee2MQTT

Super Controller includes 48 Zigbee2MQTT profiles from ControllerX. In
**Find Zigbee2MQTT devices**, choose your remote by its friendly name. If the
profile is not recognized automatically, use the model or profile ID below
to select a compatible configuration.

## Custom controller profiles

Open **Configure → Button actions → Map a gesture** to assign a light action
to a reported press, hold or release. The catalog includes power, brightness
steps and holds, and turning on at minimum, 50%, or maximum brightness.
For tunable-white lights, choose a warmer or cooler step, or set the warmest
or coolest temperature the light supports.
These actions use the remote's default light target. To run a script or control other targets, choose **Custom Home Assistant
actions** in the same editor. For Matter, **Controller profiles → Name a button** adds an optional label such as
“Big red middle button” for use in gesture pickers.

Under **Controller profiles → Light presets**, edit the ordered list. Set a
white temperature in Kelvin or use the colour picker for each entry. Save a
named copy and apply it to any other controller, regardless of model. A saved
controller profile also includes its preset list. **Next light preset** and
**Previous light preset** can be assigned to any gesture with a Matter or
Home Assistant light entity as the target.

Under **Gesture sequences**, add a sequence with two or more gesture blocks.
Choose an action and arrange the blocks in order. **Wait at least** sets the
minimum time after the preceding gesture. **Within** sets the time allowed
after that wait. With both set to 350 ms, the next gesture matches from 350 ms
up to, but excluding, 700 ms. You can use different actions for the same
gestures with disjoint timing windows. The first gesture starts the sequence
immediately.

For example, set **Turn off** as the action for these blocks:

| Block | Gesture | Wait at least | Within |
| --- | --- | --- | --- |
| 1 | Button 1 → Single press | | |
| 2 | Button 1 → Single press | 0 ms | 350 ms |
| 3 | Button 2 → Hold | 350 ms | 600 ms |

A sequence runs its action only after a complete match. Gestures that start
or advance a sequence are used by that sequence and do not also run their
individual mappings. Other gestures can still run their individual actions.
Releasing an active brightness hold still stops movement. If a sequence
expires, none of its consumed gestures are replayed. A hold is timed from
when the remote reports it.

On Matter, ZHA and Zigbee2MQTT controller entries with a model, use **Save as
profile** to store the map and all sequences for later use. Choose **Use by
default for new remotes of this model** to apply it automatically during
setup, then select the new remote's light as usual. **Apply saved profile**
copies the map to an existing controller. Saving an updated profile affects
future applications. To update another controller already using the map,
apply the saved profile again. Home Assistant entity inputs can edit their
own gesture maps and sequences.

## Supported profiles

The [bundled catalog](../custom_components/super_controller/controllerx_profiles.json)
lists the exact Zigbee2MQTT gesture IDs and their ControllerX mappings. The
mapping applied to a gesture depends on your target and any custom action
you configure. See [Configure button actions](../README.md#configure-button-actions)
for general setup.

| Controller | Profile ID |
| --- | --- |
| ADEO HRC99CZC045 | `AdeoHRC99CZC045` |
| Aqara MFKZQ01LM | `MFKZQ01LM` |
| Aqara WXCJKG11LM | `WXCJKG11LM` |
| Aqara WXCJKG12LM | `WXCJKG12LM` |
| Aqara WXCJKG13LM | `WXCJKG13LM` |
| Aqara WXKG01LM | `WXKG01LM` |
| Aqara WXKG02LM | `WXKG02LM` |
| Aqara WXKG06LM | `WXKG06LM` |
| Aqara WXKG07LM | `WXKG07LM` |
| Aqara WXKG11LMRemote | `WXKG11LMRemote` |
| Aqara WXKG12LM | `WXKG12LM` |
| Aqara WXKG15LM | `WXKG15LM` |
| Aqara ZNXNKG02LM | `ZNXNKG02LM` |
| IKEA E1743 | `E1743` |
| IKEA E1744 | `E1744` |
| IKEA E1766 | `E1766` |
| IKEA E1810 | `E1810` |
| IKEA E1812 | `E1812` |
| IKEA E2002 | `E2002` |
| IKEA E2123 | `E2123` |
| [IKEA E2201 RODRET](#ikea-rodret-e2201) | `E2201` |
| IKEA E2213 | `E2213` |
| IKEA ICTCG1 | `ICTCG1` |
| Legrand 600083 | `Legrand600083` |
| Legrand 600088 | `Legrand600088` |
| Linkind ZS23000278 | `ZS23000278` |
| Livarno HG06323 | `HG06323` |
| Lutron Z31BRL | `Z31BRL` |
| Müller Licht MLI404002 | `MLI404002` |
| Müller Licht MLI404011 | `MLI404011` |
| Namron 4512773 | `Namron4512773` |
| Philips 929002398602 | `Philips929002398602` |
| Philips 929003017102 | `Philips929003017102` |
| Philips HueDimmer | `HueDimmer` |
| Philips HueSmartButton | `HueSmartButton` |
| Philips PTM215X | `PTM215X` |
| Philips RDM002 | `PhilipsRDM002` |
| Prolight 5412748727388 | `Prolight5412748727388` |
| RGB Genie ZB3009 | `ZB3009` |
| ROBB ROB2000070 | `ROB2000070` |
| Sengled E1EG7F | `E1EG7F` |
| SmartThings Button | `SmartThingsButton` |
| SONOFF SNZB01 | `SNZB01` |
| Trust ZYCT202 | `ZYCT202` |
| Tuya ERS10TZBVKAA | `TuYaERS10TZBVKAA` |
| Tuya TS0043 | `TS0043` |
| Tuya TS0044 | `TS0044` |
| Tuya TS0044F | `TS0044F` |

## IKEA RODRET E2201

The default profile has the following behaviour with a compatible light target.

| Gesture | Default action |
| --- | --- |
| Tap ON | Turn on the light |
| Tap OFF | Turn off the light |
| Hold ON | Start brightening |
| Hold OFF | Start dimming |
| Release either hold | Stop dimming |
| Double tap ON | Emit `double_on` |
| Double tap OFF | Emit `double_off` |

Under **Configure → Button actions → Map a gesture**, choose `double_on`
or `double_off` to configure the corresponding double press. Set the default
interval under **Button actions → Multi-click actions → Default time between
clicks**. It defaults to 350 ms. When a button has a custom double action,
the controller waits for that interval after the last tap and emits only the
resolved gesture. Hold and release actions continue to run immediately.

Start with the light on and near the middle of its brightness range
when testing hold-to-dim. The light should start moving on hold and stop
when you release the button.

[IKEA E2201 actions in Zigbee2MQTT](https://www.zigbee2mqtt.io/devices/E2201.html)
