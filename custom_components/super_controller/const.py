"""Super Controller configuration keys and defaults."""

DOMAIN = "super_controller"
CONF_TOPIC = "topic"
CONF_LIGHT = "light"
CONF_HA_LIGHT = "ha_light"
CONF_Z2M_LIGHT_TOPIC = "z2m_light_topic"
CONF_RATE = "rate"
CONF_MAX_HOLD = "max_hold"
CONF_MULTI_CLICK_WINDOW = "multi_click_window"
CONF_MULTI_CLICK_ACTIONS = "multi_click_actions"
DEFAULT_RATE = 50
DEFAULT_MAX_HOLD = 10
DEFAULT_MULTI_CLICK_WINDOW = 350

MATTER_LEVEL = "matter_level"

CONF_PROFILE = "profile"
EVENT_ACTION = "super_controller_action"

CONF_GESTURE_ACTIONS = "gesture_actions"
RODRET_DOUBLE_ACTIONS = {"on": "double_on", "off": "double_off"}

CONF_Z2M_BASE_TOPIC = "z2m_base_topic"
CONF_Z2M_TARGET_BASE_TOPIC = "z2m_target_base_topic"

CONF_HOLD_MATTER_LIGHTS = "hold_matter_lights"
CONF_HOLD_Z2M_TOPICS = "hold_z2m_topics"

CONF_INPUT_TYPE = "input_type"
CONF_INPUT_ENTITIES = "input_entities"
CONF_INPUT_ATTRIBUTE = "input_attribute"
CONF_MATTER_HOLD_DIRECTIONS = "matter_hold_directions"
INPUT_MATTER = "matter"
INPUT_ENTITY = "entity"
INPUT_ZHA = "zha"

CONF_LIGHT_ACTION_MAP = "light_action_map"
CONF_LIGHT_PRESETS = "light_presets"
CONF_GESTURE_SEQUENCES = "gesture_sequences"
CONF_BUTTON_ALIASES = "button_aliases"

STANDARD_LIGHT_ACTIONS = {
    "on": "Turn on",
    "off": "Turn off",
    "toggle": "Toggle",
    "next_light_preset": "Next light preset",
    "previous_light_preset": "Previous light preset",
    "on_min_brightness": "Turn on at minimum brightness",
    "set_half_brightness": "Turn on at 50% brightness",
    "on_full_brightness": "Turn on at maximum brightness",
    "click_brightness_up": "Brightness step up",
    "click_brightness_down": "Brightness step down",
    "hold_brightness_up": "Brighten continuously",
    "hold_brightness_down": "Dim continuously",
    "hold_brightness_toggle": "Alternate hold direction",
    "release": "Stop brightness change",
    "click_colortemp_up": "Warmer colour temperature",
    "click_colortemp_down": "Cooler colour temperature",
    "on_full_color_temp": "Set warmest colour temperature",
    "on_min_color_temp": "Set coolest colour temperature",
}
