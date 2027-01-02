"""RF protocol encoder, decoder, and burst tracker for Minka Aire RC400 remotes.

Implements the reverse-engineered, hardware-verified 303.825 MHz ASK/OOK
12-bit pulse-width protocol documented in docs/PROTOCOL.md.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import IntEnum, StrEnum
from typing import Final, override

from homeassistant.components.radio_frequency import (
    ModulationType,
    RadioFrequencyCommand,
)

from .const import (
    BASE_UNIT_US,
    DEFAULT_COMMAND_REPEATS,
    DEFAULT_RELEASE_REPEATS,
    FRAME_BIT_COUNT,
    FRAME_PERIOD_S,
    FRAME_PULSE_COUNT,
    FREQUENCY_HZ,
    INTER_FRAME_GAP_US,
    LONG_UNIT_US,
    RX_DEDUPE_COOLDOWN_S,
    RX_DIM_HOLD_THRESHOLD_S,
    RX_MIN_TAP_FRAMES,
)

# Decoder tolerances (nominal 1T = 333 us, 2T = 667 us, 3T = 1000 us, gap ~11000 us).
# Remotes can drift up to ~367 us during a long hold and receivers tolerate +/-15%+.
_GAP_SPLIT_US: Final = 2_000
_START_MARK_MIN_US: Final = 150
_START_MARK_MAX_US: Final = 550
_PULSE_MIN_US: Final = 150
_PULSE_MAX_US: Final = 1_100
_BIT_TOTAL_MIN_US: Final = 600
_BIT_TOTAL_MAX_US: Final = 1_500
_BIT_RATIO_MIN: Final = 1.25


class RC400CommandCode(IntEnum):
    """6-bit button command codes (bits 7-12 of an RC400 frame)."""

    RELEASE = 0x00
    BOTTOM_LIGHT = 0x01
    FAN_OFF = 0x02
    REVERSE = 0x04
    SPEED_1 = 0x08
    TOP_LIGHT = 0x09
    SPEED_2 = 0x0A
    SPEED_3 = 0x10
    SPEED_4 = 0x18
    SPEED_6 = 0x20
    SPEED_5 = 0x22


SPEED_TO_COMMAND: Final[dict[int, RC400CommandCode]] = {
    1: RC400CommandCode.SPEED_1,
    2: RC400CommandCode.SPEED_2,
    3: RC400CommandCode.SPEED_3,
    4: RC400CommandCode.SPEED_4,
    5: RC400CommandCode.SPEED_5,
    6: RC400CommandCode.SPEED_6,
}

COMMAND_TO_SPEED: Final[dict[RC400CommandCode, int]] = {
    cmd: speed for speed, cmd in SPEED_TO_COMMAND.items()
}

LIGHT_COMMANDS: Final[frozenset[RC400CommandCode]] = frozenset(
    {RC400CommandCode.BOTTOM_LIGHT, RC400CommandCode.TOP_LIGHT}
)


def parse_dip_code(value: str | int) -> int:
    """Parse and validate a 5-bit RC400 DIP switch code.

    Accepts either a 5-character binary string of '0'/'1' (e.g. "11011") or an
    integer in the range 0..31. Raises ValueError for invalid input.
    """
    if isinstance(value, bool):
        raise ValueError("DIP code must be a 5-bit binary string or integer 0..31")
    if isinstance(value, int):
        if not 0 <= value <= 0x1F:
            raise ValueError(f"DIP code integer must be in 0..31, got {value}")
        return value
    cleaned = value.strip()
    if len(cleaned) != 5 or any(ch not in "01" for ch in cleaned):
        raise ValueError(
            f"DIP code must be exactly 5 binary digits ('0' or '1'), got {value!r}"
        )
    return int(cleaned, 2)


def format_dip_code(dip_code: int) -> str:
    """Format a 5-bit integer DIP code as a 5-character binary string."""
    validated = parse_dip_code(dip_code)
    return f"{validated:05b}"


@dataclass(frozen=True, slots=True)
class RC400Frame:
    """A decoded or constructible 12-bit Minka Aire RC400 frame."""

    dip_code: int
    dimmer_mode: bool
    command: int

    def __post_init__(self) -> None:
        """Validate field bit widths."""
        if not 0 <= self.dip_code <= 0x1F:
            raise ValueError(f"dip_code must be in 0..31, got {self.dip_code}")
        if not 0 <= self.command <= 0x3F:
            raise ValueError(f"command must be in 0..63, got {self.command}")

    @property
    def dip_str(self) -> str:
        """Return the 5-bit DIP switch string (e.g. '11011')."""
        return format_dip_code(self.dip_code)

    @property
    def command_code(self) -> RC400CommandCode | None:
        """Return the known RC400CommandCode, or None if unrecognized."""
        try:
            return RC400CommandCode(self.command)
        except ValueError:
            return None

    def to_bits(self) -> int:
        """Pack frame fields into a 12-bit integer (MSB first)."""
        return (
            ((self.dip_code & 0x1F) << 7)
            | ((1 if self.dimmer_mode else 0) << 6)
            | (self.command & 0x3F)
        )

    @classmethod
    def from_bits(cls, bits: int) -> RC400Frame:
        """Unpack a 12-bit integer into an RC400Frame."""
        if not 0 <= bits <= 0xFFF:
            raise ValueError(f"bits must be in 0..4095, got {bits}")
        return cls(
            dip_code=(bits >> 7) & 0x1F,
            dimmer_mode=bool((bits >> 6) & 1),
            command=bits & 0x3F,
        )

    def encode_pulses(self) -> list[int]:
        """Encode this 12-bit frame into 25 signed microsecond raw timings.

        Starts with a +1T mark, followed by 12 (LOW, HIGH) pairs MSB-first:
        - Bit 0: (-2T, +1T)
        - Bit 1: (-1T, +2T)
        """
        bits = self.to_bits()
        pulses: list[int] = [BASE_UNIT_US]
        for shift in range(FRAME_BIT_COUNT - 1, -1, -1):
            if (bits >> shift) & 1:
                pulses.extend((-BASE_UNIT_US, LONG_UNIT_US))
            else:
                pulses.extend((-LONG_UNIT_US, BASE_UNIT_US))
        return pulses


class RC400RFCommand(RadioFrequencyCommand):
    """Minka Aire RC400 RF command for Home Assistant's radio_frequency domain.

    Encodes a complete hardware-verified burst: N repetitions of the command
    frame (separated by 11 ms LOW gaps), followed by M repetitions of the 0x00
    release frame (also separated by 11 ms LOW gaps). All frames are baked into
    one continuous timing list (repeat_count=0) so the transmitter emits the
    exact sequence atomically.
    """

    dip_code: int
    dimmer_mode: bool
    command: int
    command_repeats: int
    release_repeats: int

    def __init__(
        self,
        *,
        dip_code: int,
        dimmer_mode: bool,
        command: RC400CommandCode | int,
        command_repeats: int = DEFAULT_COMMAND_REPEATS,
        release_repeats: int = DEFAULT_RELEASE_REPEATS,
        frequency: int = FREQUENCY_HZ,
    ) -> None:
        """Initialize an RC400 RF command."""
        validated_dip = parse_dip_code(dip_code)
        cmd_int = int(command)
        if not 0 <= cmd_int <= 0x3F:
            raise ValueError(f"command must be in 0..63, got {cmd_int}")
        if command_repeats < 1:
            raise ValueError("command_repeats must be >= 1")
        if release_repeats < 0:
            raise ValueError("release_repeats must be >= 0")

        super().__init__(
            frequency=frequency,
            modulation=ModulationType.OOK,
            repeat_count=0,
        )
        self.dip_code = validated_dip
        self.dimmer_mode = bool(dimmer_mode)
        self.command = cmd_int
        self.command_repeats = command_repeats
        self.release_repeats = release_repeats

    @property
    def duration_seconds(self) -> float:
        """Return the nominal on-air duration of this command burst in seconds."""
        return sum(abs(t) for t in self.get_raw_timings()) / 1_000_000

    @override
    def get_raw_timings(self) -> list[int]:
        """Compute signed alternating microsecond timings for the full burst."""
        cmd_frame = RC400Frame(
            dip_code=self.dip_code,
            dimmer_mode=self.dimmer_mode,
            command=self.command,
        ).encode_pulses()
        cmd_with_gap = [*cmd_frame, -INTER_FRAME_GAP_US]

        timings: list[int] = cmd_with_gap * self.command_repeats

        if self.release_repeats > 0 and self.command != RC400CommandCode.RELEASE:
            release_frame = RC400Frame(
                dip_code=self.dip_code,
                dimmer_mode=self.dimmer_mode,
                command=RC400CommandCode.RELEASE,
            ).encode_pulses()
            release_with_gap = [*release_frame, -INTER_FRAME_GAP_US]
            timings.extend(release_with_gap * self.release_repeats)

        return timings


def _decode_single_segment(segment: Sequence[int]) -> RC400Frame | None:
    """Attempt to decode a single 25-pulse candidate segment into an RC400Frame."""
    if len(segment) != FRAME_PULSE_COUNT:
        return None

    start_mark = segment[0]
    if not (_START_MARK_MIN_US <= start_mark <= _START_MARK_MAX_US):
        return None

    bits = 0
    for i in range(FRAME_BIT_COUNT):
        low = segment[2 * i + 1]
        high = segment[2 * i + 2]
        if low >= 0 or high <= 0:
            return None

        low_us = -low
        high_us = high
        if not (_PULSE_MIN_US <= low_us <= _PULSE_MAX_US):
            return None
        if not (_PULSE_MIN_US <= high_us <= _PULSE_MAX_US):
            return None

        total_us = low_us + high_us
        if not (_BIT_TOTAL_MIN_US <= total_us <= _BIT_TOTAL_MAX_US):
            return None

        short_us = min(low_us, high_us)
        long_us = max(low_us, high_us)
        if long_us / short_us < _BIT_RATIO_MIN:
            return None

        # Short LOW (~1T), long HIGH (~2T) -> bit 1
        # Long LOW (~2T), short HIGH (~1T) -> bit 0
        bit = 1 if low_us < high_us else 0
        bits = (bits << 1) | bit

    return RC400Frame.from_bits(bits)


def decode_timings(timings: Sequence[int]) -> list[RC400Frame]:
    """Decode zero or more RC400 frames from a raw signed microsecond timing list.

    Handles:
    - Single 25-pulse frames (e.g., ESPHome remote_receiver with idle=10ms)
    - Single frames with leading/trailing negative idle spaces
    - Multiple frames concatenated in one capture separated by >= 2 ms spaces
    - Noisy / non-RC400 captures (returns an empty list)
    """
    if len(timings) < FRAME_PULSE_COUNT:
        return []

    frames: list[RC400Frame] = []
    current: list[int] = []

    for pulse in timings:
        if pulse <= -_GAP_SPLIT_US:
            if current:
                if (frame := _decode_single_segment(current)) is not None:
                    frames.append(frame)
                current = []
            continue

        # Ignore any leading negative space before the start mark
        if not current and pulse < 0:
            continue

        current.append(pulse)

    if current and (frame := _decode_single_segment(current)) is not None:
        frames.append(frame)

    return frames


class RxEventType(StrEnum):
    """Logical user action decoded from a physical RC400 remote burst."""

    TAP = "tap"
    DIM_HOLD = "dim_hold"


@dataclass(frozen=True, slots=True)
class RC400RxEvent:
    """A deduplicated logical button press event from a physical RC400 remote."""

    command: RC400CommandCode
    event_type: RxEventType
    dimmer_mode: bool


class RC400RxBurstTracker:
    """Deduplicates repeated RX frames into clean logical button events.

    Design:
    - Requires at least ``min_tap_frames`` identical command frames before
      accepting a press, filtering out ultra-brief remote taps or glitches that
      physical fan receivers ignore.
    - Non-light commands (FAN_OFF, SPEED_1..6, REVERSE) and dimmer_mode=False
      light presses emit as soon as ``min_tap_frames`` frames are received and
      suppress subsequent duplicates until RELEASE or cooldown expires.
    - Light commands when dimmer_mode=True buffer until RELEASE or burst idle
      timeout so we accurately distinguish a short tap (toggle) from a
      hold-to-dim ramp (>= RX_DIM_HOLD_THRESHOLD_S -> DIM_HOLD).
    """

    def __init__(self, min_tap_frames: int = RX_MIN_TAP_FRAMES) -> None:
        """Initialize the burst tracker."""
        if min_tap_frames < 1:
            raise ValueError("min_tap_frames must be >= 1")
        self._min_tap_frames: int = min_tap_frames
        self._active_command: RC400CommandCode | None = None
        self._active_dimmer_mode: bool = False
        self._burst_start: float = 0.0
        self._last_frame_time: float = 0.0
        self._frame_count: int = 0
        self._pending_light: bool = False
        self._emitted_active: bool = False
        self._last_emitted_command: RC400CommandCode | None = None
        self._last_emitted_time: float = 0.0

    @property
    def has_pending_light(self) -> bool:
        """Return True if a dimmer-mode light press is awaiting release/timeout."""
        return self._pending_light

    def process_frame(self, frame: RC400Frame, now: float) -> list[RC400RxEvent]:
        """Process a single decoded RC400 frame and return any emitted events."""
        cmd = frame.command_code
        if cmd is None:
            return []

        events: list[RC400RxEvent] = []

        if cmd == RC400CommandCode.RELEASE:
            events.extend(self._finalize_burst(now))
            return events

        # If a different command arrives while a burst was active, finalize old first.
        if self._active_command is not None and self._active_command != cmd:
            events.extend(self._finalize_burst(now))

        # Check if this is a continuation of the currently active burst.
        if self._active_command == cmd and (
            now - self._last_frame_time <= RX_DEDUPE_COOLDOWN_S
        ):
            self._last_frame_time = now
            self._frame_count += 1
        else:
            # Starting a new burst.
            self._active_command = cmd
            self._active_dimmer_mode = frame.dimmer_mode
            self._burst_start = now
            self._last_frame_time = now
            self._frame_count = 1
            self._emitted_active = False
            self._pending_light = cmd in LIGHT_COMMANDS and frame.dimmer_mode

        if self._pending_light:
            # Defer until RELEASE or idle timeout to separate tap vs hold-to-dim.
            return events

        if self._emitted_active or self._frame_count < self._min_tap_frames:
            return events

        self._emitted_active = True
        # Guard against rare split bursts when RELEASE was dropped and gap > cooldown
        if (
            self._last_emitted_command == cmd
            and (now - self._last_emitted_time) < RX_DEDUPE_COOLDOWN_S
        ):
            return events

        self._last_emitted_command = cmd
        self._last_emitted_time = now
        events.append(
            RC400RxEvent(
                command=cmd,
                event_type=RxEventType.TAP,
                dimmer_mode=frame.dimmer_mode,
            )
        )
        return events

    def flush(self, now: float) -> list[RC400RxEvent]:
        """Flush any active burst after an idle timeout (e.g. dropped RELEASE)."""
        return self._finalize_burst(now)

    def reset(self) -> None:
        """Clear all burst tracking state."""
        self._active_command = None
        self._frame_count = 0
        self._pending_light = False
        self._emitted_active = False

    def _finalize_burst(self, now: float) -> list[RC400RxEvent]:
        """Finalize the currently active burst and emit deferred light events."""
        events: list[RC400RxEvent] = []
        if (
            self._pending_light
            and self._active_command is not None
            and self._frame_count >= self._min_tap_frames
        ):
            wall_duration = self._last_frame_time - self._burst_start
            frame_duration = max(0, self._frame_count - 1) * FRAME_PERIOD_S
            hold_duration = max(wall_duration, frame_duration)
            event_type = (
                RxEventType.DIM_HOLD
                if hold_duration >= RX_DIM_HOLD_THRESHOLD_S
                else RxEventType.TAP
            )
            self._last_emitted_command = self._active_command
            self._last_emitted_time = now
            events.append(
                RC400RxEvent(
                    command=self._active_command,
                    event_type=event_type,
                    dimmer_mode=self._active_dimmer_mode,
                )
            )

        self._active_command = None
        self._frame_count = 0
        self._pending_light = False
        self._emitted_active = False
        return events
