"""Tests for the Minka Aire RC400 RF protocol encoder, decoder, and burst tracker."""

from __future__ import annotations

import unittest

from tests.ha_stubs import install_stubs

install_stubs()

from custom_components.minka_aire_rc400.const import (  # noqa: E402
    DEFAULT_COMMAND_REPEATS,
    DEFAULT_RELEASE_REPEATS,
    FREQUENCY_HZ,
    INTER_FRAME_GAP_US,
)
from custom_components.minka_aire_rc400.protocol import (  # noqa: E402
    COMMAND_TO_SPEED,
    SPEED_TO_COMMAND,
    RC400CommandCode,
    RC400Frame,
    RC400RFCommand,
    RC400RxBurstTracker,
    RxEventType,
    decode_timings,
    format_dip_code,
    parse_dip_code,
)


class TestProtocolEncodingDecoding(unittest.TestCase):
    """Verify exact bit layout, pulse timings, and noise-resilient decoding."""

    def test_worked_example_from_protocol_doc(self) -> None:
        """Exact match against docs/PROTOCOL.md section 5 worked example."""
        # DIP = 11011 (0x1B), Dimmer = 1, Command = Top Light (001001 / 0x09)
        frame = RC400Frame(
            dip_code=0x1B, dimmer_mode=True, command=RC400CommandCode.TOP_LIGHT
        )
        self.assertEqual(frame.to_bits(), 0xDC9)
        self.assertEqual(frame.dip_str, "11011")

        expected_pulses = [
            333, -333, 667, -333, 667, -667, 333, -333, 667, -333, 667, -333, 667,
            -667, 333, -667, 333, -333, 667, -667, 333, -667, 333, -333, 667,
        ]
        self.assertEqual(frame.encode_pulses(), expected_pulses)
        self.assertEqual(decode_timings(expected_pulses), [frame])

        # Release payload: 11011 1 000000 (0xDC0)
        release = RC400Frame(
            dip_code=0x1B, dimmer_mode=True, command=RC400CommandCode.RELEASE
        )
        self.assertEqual(release.to_bits(), 0xDC0)
        expected_release = [
            333, -333, 667, -333, 667, -667, 333, -333, 667, -333, 667, -333, 667,
            -667, 333, -667, 333, -667, 333, -667, 333, -667, 333, -667, 333,
        ]
        self.assertEqual(release.encode_pulses(), expected_release)
        self.assertEqual(decode_timings(expected_release), [release])

    def test_all_commands_round_trip(self) -> None:
        """Every documented RC400 button code round-trips across DIP & dimmer modes."""
        self.assertEqual(len(SPEED_TO_COMMAND), 6)
        self.assertEqual(len(COMMAND_TO_SPEED), 6)
        for dip in (0b00000, 0b10101, 0b11011, 0b11111):
            for dimmer in (False, True):
                for cmd in RC400CommandCode:
                    frame = RC400Frame(dip_code=dip, dimmer_mode=dimmer, command=cmd)
                    pulses = frame.encode_pulses()
                    self.assertEqual(len(pulses), 25)
                    self.assertEqual(decode_timings(pulses), [frame])

    def test_rf_command_burst_structure(self) -> None:
        """Verify 16 command frames + 4 release frames with 11ms gaps."""
        rf_cmd = RC400RFCommand(
            dip_code=0b11011,
            dimmer_mode=True,
            command=RC400CommandCode.SPEED_3,
        )
        self.assertEqual(rf_cmd.frequency, FREQUENCY_HZ)
        self.assertEqual(rf_cmd.repeat_count, 0)

        timings = rf_cmd.get_raw_timings()
        total_frames = DEFAULT_COMMAND_REPEATS + DEFAULT_RELEASE_REPEATS
        self.assertEqual(len(timings), total_frames * 26)
        # Even indices must be positive marks; odd indices negative spaces
        for idx, val in enumerate(timings):
            if idx % 2 == 0:
                self.assertGreater(val, 0)
            else:
                self.assertLess(val, 0)

        # Decoding the full burst recovers all command + release frames
        decoded = decode_timings(timings)
        self.assertEqual(len(decoded), total_frames)
        self.assertTrue(
            all(f.command == RC400CommandCode.SPEED_3 for f in decoded[:DEFAULT_COMMAND_REPEATS])
        )
        self.assertTrue(
            all(f.command == RC400CommandCode.RELEASE for f in decoded[DEFAULT_COMMAND_REPEATS:])
        )
        self.assertAlmostEqual(rf_cmd.duration_seconds, 0.466, delta=0.01)

    def test_decode_tolerates_clock_drift_and_leading_trailing_gaps(self) -> None:
        """Handles +12% RC clock drift (up to 373us / 747us) and idle spaces."""
        frame = RC400Frame(
            dip_code=0b01010, dimmer_mode=False, command=RC400CommandCode.SPEED_5
        )
        drifted = [round(p * 1.12) for p in frame.encode_pulses()]
        capture = [-15_000, *drifted, -INTER_FRAME_GAP_US]
        self.assertEqual(decode_timings(capture), [frame])

    def test_decode_rejects_noise_and_50_50_pulses(self) -> None:
        """Random/ambiguous OOK noise should never decode as an RC400 frame."""
        # Too short
        self.assertEqual(decode_timings([333, -333, 667]), [])
        # 50/50 square wave (ratio = 1.0 < 1.25)
        square = [333] + [-500, 500] * 12
        self.assertEqual(decode_timings(square), [])
        # Bad start mark
        frame = RC400Frame(0b11011, True, RC400CommandCode.FAN_OFF)
        bad_start = frame.encode_pulses()
        bad_start[0] = 900
        self.assertEqual(decode_timings(bad_start), [])

    def test_parse_and_format_dip_code(self) -> None:
        """DIP code parser validates 5-bit binary strings and 0..31 integers."""
        self.assertEqual(parse_dip_code("00000"), 0)
        self.assertEqual(parse_dip_code("11011"), 27)
        self.assertEqual(parse_dip_code(" 01010 "), 10)
        self.assertEqual(parse_dip_code(31), 31)
        self.assertEqual(format_dip_code(5), "00101")

        for bad in ("1010", "101010", "10201", "abcde", "", -1, 32, True):
            with self.assertRaises(ValueError):
                parse_dip_code(bad)  # type: ignore[arg-type]


class TestRxBurstTracker(unittest.TestCase):
    """Verify RX frame deduplication, min-frame threshold, and tap vs dim-hold."""

    def test_speed_press_emits_once_after_min_frames(self) -> None:
        tracker = RC400RxBurstTracker()
        speed_frame = RC400Frame(0b11011, True, RC400CommandCode.SPEED_4)
        release = RC400Frame(0b11011, True, RC400CommandCode.RELEASE)

        # Sub-threshold frames (1 and 2) do not emit yet
        self.assertEqual(tracker.process_frame(speed_frame, now=1.00), [])
        self.assertEqual(tracker.process_frame(speed_frame, now=1.023), [])

        # Reaching RX_MIN_TAP_FRAMES (3) emits once immediately
        events = tracker.process_frame(speed_frame, now=1.046)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].command, RC400CommandCode.SPEED_4)
        self.assertEqual(events[0].event_type, RxEventType.TAP)

        # Repeated frames in same press produce no extra events
        for i in range(3, 8):
            self.assertEqual(tracker.process_frame(speed_frame, now=1.00 + i * 0.023), [])
        # Release frames finalize silently
        self.assertEqual(tracker.process_frame(release, now=1.20), [])
        self.assertEqual(tracker.process_frame(release, now=1.22), [])

        # A second press after release requires 3 frames again
        self.assertEqual(tracker.process_frame(speed_frame, now=1.60), [])
        self.assertEqual(tracker.process_frame(speed_frame, now=1.623), [])
        events2 = tracker.process_frame(speed_frame, now=1.646)
        self.assertEqual(len(events2), 1)

    def test_sub_threshold_brief_taps_ignored(self) -> None:
        """1- and 2-frame bursts are ignored for both light and non-light commands."""
        tracker = RC400RxBurstTracker()
        light_dim = RC400Frame(0b11011, True, RC400CommandCode.BOTTOM_LIGHT)
        light_nodim = RC400Frame(0b11011, False, RC400CommandCode.BOTTOM_LIGHT)
        speed = RC400Frame(0b11011, True, RC400CommandCode.SPEED_2)
        release = RC400Frame(0b11011, True, RC400CommandCode.RELEASE)

        # 1-frame and 2-frame dimmer-mode light taps -> ignored on release/flush
        self.assertEqual(tracker.process_frame(light_dim, now=1.00), [])
        self.assertEqual(tracker.process_frame(release, now=1.03), [])

        self.assertEqual(tracker.process_frame(light_dim, now=2.00), [])
        self.assertEqual(tracker.process_frame(light_dim, now=2.023), [])
        self.assertEqual(tracker.process_frame(release, now=2.05), [])

        self.assertEqual(tracker.process_frame(light_dim, now=3.00), [])
        self.assertEqual(tracker.process_frame(light_dim, now=3.023), [])
        self.assertEqual(tracker.flush(now=3.30), [])

        # 2-frame non-dimmer light tap -> ignored
        self.assertEqual(tracker.process_frame(light_nodim, now=4.00), [])
        self.assertEqual(tracker.process_frame(light_nodim, now=4.023), [])
        self.assertEqual(tracker.process_frame(release, now=4.05), [])

        # 2-frame fan speed tap -> ignored
        self.assertEqual(tracker.process_frame(speed, now=5.00), [])
        self.assertEqual(tracker.process_frame(speed, now=5.023), [])
        self.assertEqual(tracker.process_frame(release, now=5.05), [])

    def test_dimmer_mode_light_short_tap_vs_hold(self) -> None:
        tracker = RC400RxBurstTracker()
        light = RC400Frame(0b11011, True, RC400CommandCode.BOTTOM_LIGHT)
        release = RC400Frame(0b11011, True, RC400CommandCode.RELEASE)

        # Short tap (8 frames over ~180 ms) -> buffered until release, emits TAP
        for i in range(8):
            self.assertEqual(tracker.process_frame(light, now=10.0 + i * 0.023), [])
        self.assertTrue(tracker.has_pending_light)
        tap_events = tracker.process_frame(release, now=10.20)
        self.assertEqual(len(tap_events), 1)
        self.assertEqual(tap_events[0].event_type, RxEventType.TAP)
        self.assertFalse(tracker.has_pending_light)

        # Long dim hold (40 frames over ~920 ms) -> emits DIM_HOLD on release
        for i in range(40):
            self.assertEqual(tracker.process_frame(light, now=20.0 + i * 0.023), [])
        hold_events = tracker.process_frame(release, now=20.95)
        self.assertEqual(len(hold_events), 1)
        self.assertEqual(hold_events[0].event_type, RxEventType.DIM_HOLD)

    def test_batched_multi_frame_dim_hold_detected_by_frame_count(self) -> None:
        """Even if all 30 frames arrive in one capture at the same timestamp, detect DIM_HOLD."""
        tracker = RC400RxBurstTracker()
        light = RC400Frame(0b11011, True, RC400CommandCode.BOTTOM_LIGHT)
        release = RC400Frame(0b11011, True, RC400CommandCode.RELEASE)

        for _ in range(30):
            self.assertEqual(tracker.process_frame(light, now=5.0), [])
        events = tracker.process_frame(release, now=5.0)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].event_type, RxEventType.DIM_HOLD)

    def test_dimmer_off_light_emits_tap_after_min_frames(self) -> None:
        """When Bit 6 = 0 (On/Off switch), holding does not dim -> emits TAP on 3rd frame."""
        tracker = RC400RxBurstTracker()
        light = RC400Frame(0b11011, False, RC400CommandCode.BOTTOM_LIGHT)

        self.assertEqual(tracker.process_frame(light, now=1.00), [])
        self.assertEqual(tracker.process_frame(light, now=1.023), [])
        events = tracker.process_frame(light, now=1.046)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].event_type, RxEventType.TAP)
        self.assertFalse(tracker.has_pending_light)
        # Continued hold frames are deduplicated
        for i in range(3, 30):
            self.assertEqual(tracker.process_frame(light, now=1.0 + i * 0.023), [])

    def test_flush_emits_pending_light_when_release_dropped(self) -> None:
        tracker = RC400RxBurstTracker()
        light = RC400Frame(0b11011, True, RC400CommandCode.TOP_LIGHT)

        for i in range(6):
            tracker.process_frame(light, now=3.0 + i * 0.023)
        events = tracker.flush(now=3.40)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].command, RC400CommandCode.TOP_LIGHT)
        self.assertEqual(events[0].event_type, RxEventType.TAP)


if __name__ == "__main__":
    unittest.main()
