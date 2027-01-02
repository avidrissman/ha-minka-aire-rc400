"""Constants for the Minka Aire RC400 integration."""

from __future__ import annotations

from enum import StrEnum
from typing import Final

DOMAIN: Final = "minka_aire_rc400"

MANUFACTURER: Final = "Minka Aire"
MODEL: Final = "Ceiling fan (RC400 remote)"

# Configuration keys
CONF_TRANSMITTER: Final = "transmitter"
CONF_RECEIVER: Final = "receiver"
CONF_DIP_CODE: Final = "dip_code"
CONF_DIMMER_MODE: Final = "dimmer_mode"
CONF_LIGHT_MODE: Final = "light_mode"

# Defaults
DEFAULT_NAME: Final = "Minka Aire Fan"
DEFAULT_DIMMER_MODE: Final = True


class LightMode(StrEnum):
    """Supported light configurations for a Minka Aire RC400 fan."""

    SINGLE = "single"
    DUAL = "dual"
    NONE = "none"


DEFAULT_LIGHT_MODE: Final = LightMode.SINGLE

# Fan capabilities
SPEED_COUNT: Final = 6

# Service names & fields
SERVICE_SYNC_STATE: Final = "sync_state"
SERVICE_HOLD_LIGHT: Final = "hold_light"

ATTR_FAN_SPEED: Final = "fan_speed"
ATTR_DIRECTION: Final = "direction"
ATTR_LIGHT_ON: Final = "light_on"
ATTR_UPLIGHT_ON: Final = "uplight_on"
ATTR_DOWNLIGHT_ON: Final = "downlight_on"
ATTR_DURATION_MS: Final = "duration_ms"
ATTR_LIGHT: Final = "light"

# RF protocol physical parameters (verified against hardware; see docs/PROTOCOL.md)
FREQUENCY_HZ: Final = 303_825_000
BASE_UNIT_US: Final = 333
LONG_UNIT_US: Final = 667
INTER_FRAME_GAP_US: Final = 11_000
DEFAULT_COMMAND_REPEATS: Final = 16
DEFAULT_RELEASE_REPEATS: Final = 4
FRAME_BIT_COUNT: Final = 12
FRAME_PULSE_COUNT: Final = 1 + FRAME_BIT_COUNT * 2  # 25 pulses per frame

# RX burst handling & TX echo suppression
# One frame + gap is ~23.3 ms. Normal tap is 6-12 frames (~140-280 ms);
# hold-to-dim empirically begins around ~25-27 frames (~580-630 ms).
FRAME_PERIOD_S: Final = (37 * BASE_UNIT_US + INTER_FRAME_GAP_US) / 1_000_000  # ~0.0233s
TX_ECHO_SUPPRESS_MARGIN_S: Final = 0.50
TX_PACING_MARGIN_S: Final = 0.08
RX_BURST_IDLE_TIMEOUT_S: Final = 0.20
RX_DIM_HOLD_THRESHOLD_S: Final = 0.60
RX_DEDUPE_COOLDOWN_S: Final = 0.30
RX_MIN_TAP_FRAMES: Final = 3
REMOTE_DETECT_TIMEOUT_S: Final = 30.0
REMOTE_DETECT_MIN_FRAMES: Final = 2
HOLD_LIGHT_MIN_DURATION_MS: Final = 750
HOLD_LIGHT_MAX_DURATION_MS: Final = 5000
