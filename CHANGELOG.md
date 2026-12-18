# Changelog

## v0.1.7 · 2026-12-18

### Fixes

- Fix an error when opening **Button actions** in Home Assistant.

## v0.1.6 · 2026-12-18

### Light presets

- Edit, reorder, and save white-temperature and colour presets for reuse across controllers.
- Double-press BILRESA Button 1 for the next preset or Button 2 for the previous one. Colour lights cycle through whites and colours.

### Configuration

- **Light settings** opens directly to the target picker. Browse a different Zigbee2MQTT base topic from the same form.

## v0.1.5 · 2026-12-17

### Configuration

- Find gesture mapping, sequences, and multi-click settings under **Button actions**.
- Find Zigbee2MQTT light and group discovery under **Light settings**. Save and apply reusable mappings under **Controller profiles**.

### Multi-click

- Each press restarts the timeout. After the last press, the highest matching click count runs once. If no count matches, the single-click action runs once.
- For configured multi-click gestures, Home Assistant automations receive one event for the resolved gesture.

## v0.1.4 · 2026-12-12

### Gesture mapping

- Edit presses, holds, and releases under **Controller profile → Map a gesture**. Existing hold directions carry over from Button mapper.

### Light actions

- Turn on at minimum, 50%, or maximum brightness.
- On tunable-white lights, step warmer or cooler, or select the light’s warmest or coolest supported setting.

## v0.1.3 · 2026-12-11

### Fixes

- Show Button mapper and Controller profile when Home Assistant has cached older translations.
- Keep profile, gesture-sequence and Zigbee2MQTT discovery menu labels visible.

## v0.1.2 · 2026-12-11

### Gesture sequences

- Combine presses and holds across buttons into a single sequence.
- Set a minimum wait and a time window for each step. The same gestures can trigger different actions at different timings.
- Run the assigned light action only when the full sequence matches.

### Controller profiles

- Map gestures to standard light actions and give Matter buttons optional display names.
- Save mappings and sequences as a profile for other remotes of the same model. Each remote keeps its own light target.

## v0.1.1 · 2026-12-11

### Matter remotes

- Select the whole remote during setup. Its enabled buttons are grouped in one controller entry.
- Button actions shows which button each gesture belongs to, with clear labels for Single press, Double press, Hold, and Release.

### Button mapper

- Set each button’s hold action to Brighten, Dim, or Alternate direction under Configure → Button mapper.
- IKEA BILRESA dual button (32769) is the first Matter remote with a built-in per-button hold mapping. Hold Button 1 to brighten or Button 2 to dim. Custom hold actions take precedence.

## v0.1.0 · 2026-12-11

First versioned release of Super Controller.

- Set up Zigbee2MQTT remotes, ZHA devices, Matter button entities, or Home Assistant entities as controllers. Zigbee2MQTT setup discovers remotes, lights, and groups by name.
- Choose a Home Assistant light, a native Zigbee2MQTT light or group, or a Matter light as the default target. Native Matter dimming uses the separate Matter Level Control integration.
- Assign built-in or custom actions to button gestures, including scenes, scripts, and native brightness actions on multiple lights.
- Configure software multi-click actions with two or more taps and a per-action timing window.
- Select a Zigbee2MQTT light or group from a labeled field that also accepts a manual MQTT topic.
