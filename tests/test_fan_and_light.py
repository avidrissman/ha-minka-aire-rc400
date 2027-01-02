"""Tests for Minka Aire RC400 fan and light entity platforms."""

from __future__ import annotations

import asyncio
import unittest
from unittest.mock import patch

from tests.ha_stubs import FakeHass, install_stubs

install_stubs()

from homeassistant.components.fan import (  # noqa: E402
    ATTR_DIRECTION,
    ATTR_PERCENTAGE,
    DIRECTION_FORWARD,
    DIRECTION_REVERSE,
)
from homeassistant.config_entries import ConfigEntry  # noqa: E402
from homeassistant.const import STATE_OFF, STATE_ON  # noqa: E402
from homeassistant.core import State  # noqa: E402
from homeassistant.helpers import entity_registry as er  # noqa: E402

from custom_components.minka_aire_rc400.const import (  # noqa: E402
    CONF_DIMMER_MODE,
    CONF_DIP_CODE,
    CONF_LIGHT_MODE,
    CONF_RECEIVER,
    CONF_TRANSMITTER,
    DOMAIN,
    LightMode,
)
from custom_components.minka_aire_rc400.controller import (  # noqa: E402
    MinkaAireFanController,
)
from custom_components.minka_aire_rc400.fan import MinkaAireFan  # noqa: E402
from custom_components.minka_aire_rc400.light import (  # noqa: E402
    MinkaAireLight,
    async_setup_entry as async_setup_light_entry,
)
from custom_components.minka_aire_rc400.protocol import (  # noqa: E402
    RC400CommandCode,
    RC400Frame,
)


def _make_entry(
    *,
    entry_id: str = "entry_1",
    dip_code: str = "11011",
    dimmer_mode: bool = True,
    light_mode: str = LightMode.SINGLE.value,
) -> ConfigEntry:
    return ConfigEntry(
        entry_id=entry_id,
        domain=DOMAIN,
        title="Bedroom Fan",
        data={
            CONF_TRANSMITTER: "radio_frequency.rf_tx",
            CONF_RECEIVER: "radio_frequency.rf_rx",
            CONF_DIP_CODE: dip_code,
            CONF_DIMMER_MODE: dimmer_mode,
            CONF_LIGHT_MODE: light_mode,
        },
    )


class TestMinkaAireFan(unittest.IsolatedAsyncioTestCase):
    """Test fan speed control, direction toggle, restoration, and RX sync."""

    async def asyncSetUp(self) -> None:
        self.hass = FakeHass(asyncio.get_running_loop())
        self.hass.add_transmitter("radio_frequency.rf_tx")
        self.hass.add_receiver("radio_frequency.rf_rx")
        self.entry = _make_entry()
        self.controller = MinkaAireFanController(self.hass, self.entry)
        self.entry.runtime_data = self.controller
        self.controller.async_start()

        self.fan = MinkaAireFan(self.controller)
        self.fan.hass = self.hass
        await self.fan.async_added_to_hass()

        self._sleep_patch = patch(
            "custom_components.minka_aire_rc400.controller.asyncio.sleep",
            return_value=None,
        )
        self._sleep_patch.start()

    async def asyncTearDown(self) -> None:
        self._sleep_patch.stop()
        self.controller.async_stop()

    async def test_speed_control_and_resume_last_speed(self) -> None:
        """Setting percentage transmits discrete speed; turn_on resumes last speed."""
        await self.fan.async_set_percentage(50)
        self.assertTrue(self.fan.is_on)
        self.assertEqual(self.fan.percentage, 50)
        self.assertEqual(self.hass.sent_commands[-1][1].command, RC400CommandCode.SPEED_3)

        await self.fan.async_turn_off()
        self.assertFalse(self.fan.is_on)
        self.assertEqual(self.fan.percentage, 0)
        self.assertEqual(self.hass.sent_commands[-1][1].command, RC400CommandCode.FAN_OFF)

        # Turn on without percentage resumes speed 3
        await self.fan.async_turn_on()
        self.assertTrue(self.fan.is_on)
        self.assertEqual(self.fan.percentage, 50)
        self.assertEqual(self.hass.sent_commands[-1][1].command, RC400CommandCode.SPEED_3)

        # Speed 6 (100%)
        await self.fan.async_set_percentage(100)
        self.assertEqual(self.hass.sent_commands[-1][1].command, RC400CommandCode.SPEED_6)

    async def test_direction_toggle_and_noop_when_unchanged(self) -> None:
        """Direction only transmits REVERSE when actually changing direction."""
        self.assertEqual(self.fan.current_direction, DIRECTION_FORWARD)
        await self.fan.async_set_direction(DIRECTION_FORWARD)
        self.assertEqual(len(self.hass.sent_commands), 0)

        await self.fan.async_set_direction(DIRECTION_REVERSE)
        self.assertEqual(len(self.hass.sent_commands), 1)
        self.assertEqual(self.hass.sent_commands[0][1].command, RC400CommandCode.REVERSE)
        self.assertEqual(self.fan.current_direction, DIRECTION_REVERSE)

        # Calling reverse again is a no-op
        await self.fan.async_set_direction(DIRECTION_REVERSE)
        self.assertEqual(len(self.hass.sent_commands), 1)

    async def test_rx_sync_updates_fan_speed_and_direction(self) -> None:
        """Physical remote button presses update fan speed and direction."""
        frame = RC400Frame(0b11011, True, RC400CommandCode.SPEED_5)
        for _ in range(3):
            results = self.hass.emit_rf_signal(
                "radio_frequency.rf_rx", frame.encode_pulses()
            )
            self.assertEqual(results, [True])
        self.assertTrue(self.fan.is_on)
        self.assertEqual(self.fan.percentage, 83)

        rev = RC400Frame(0b11011, True, RC400CommandCode.REVERSE)
        for _ in range(3):
            self.hass.emit_rf_signal("radio_frequency.rf_rx", rev.encode_pulses())
        self.assertEqual(self.fan.current_direction, DIRECTION_REVERSE)

        off = RC400Frame(0b11011, True, RC400CommandCode.FAN_OFF)
        for _ in range(3):
            self.hass.emit_rf_signal("radio_frequency.rf_rx", off.encode_pulses())
        self.assertFalse(self.fan.is_on)

    async def test_restore_state_and_sync_state(self) -> None:
        """Restores speed/direction on startup and updates without TX on sync_state."""
        fan2 = MinkaAireFan(self.controller)
        fan2.hass = self.hass
        fan2._last_state = State(
            "fan.bedroom_fan",
            STATE_ON,
            {ATTR_PERCENTAGE: 66, ATTR_DIRECTION: DIRECTION_REVERSE},
        )
        await fan2.async_added_to_hass()
        self.assertTrue(fan2.is_on)
        self.assertEqual(fan2.percentage, 66)
        self.assertEqual(fan2.current_direction, DIRECTION_REVERSE)

        # sync_state updates without transmitting
        self.controller.async_sync_state(fan_speed=2, direction=DIRECTION_FORWARD)
        self.assertEqual(len(self.hass.sent_commands), 0)
        self.assertEqual(fan2.percentage, 33)
        self.assertEqual(fan2.current_direction, DIRECTION_FORWARD)


class TestMinkaAireLights(unittest.IsolatedAsyncioTestCase):
    """Test single, dual, and none light modes including RX button semantics."""

    async def asyncSetUp(self) -> None:
        self.hass = FakeHass(asyncio.get_running_loop())
        self.hass.add_transmitter("radio_frequency.rf_tx")
        self.hass.add_receiver("radio_frequency.rf_rx")
        self._sleep_patch = patch(
            "custom_components.minka_aire_rc400.controller.asyncio.sleep",
            return_value=None,
        )
        self._sleep_patch.start()

    async def asyncTearDown(self) -> None:
        self._sleep_patch.stop()

    async def _setup_lights(self, light_mode: LightMode) -> tuple[MinkaAireFanController, list[MinkaAireLight]]:
        entry = _make_entry(light_mode=light_mode.value)
        controller = MinkaAireFanController(self.hass, entry)
        entry.runtime_data = controller
        controller.async_start()

        added: list[MinkaAireLight] = []
        await async_setup_light_entry(self.hass, entry, added.extend)
        for light in added:
            light.hass = self.hass
            await light.async_added_to_hass()
        return controller, added

    async def test_single_light_treats_both_remote_buttons_the_same(self) -> None:
        """In single-light mode, BOTH Top Light and Bottom Light toggle the one light."""
        controller, lights = await self._setup_lights(LightMode.SINGLE)
        try:
            self.assertEqual(len(lights), 1)
            light = lights[0]
            # Brand-new light defaults to False (off), not None (unknown)
            self.assertFalse(light.is_on)

            # Sub-threshold 2-frame tap is ignored so brief taps don't desync HA
            bottom = RC400Frame(0b11011, True, RC400CommandCode.BOTTOM_LIGHT)
            release = RC400Frame(0b11011, True, RC400CommandCode.RELEASE)
            for _ in range(2):
                self.hass.emit_rf_signal("radio_frequency.rf_rx", bottom.encode_pulses())
            self.hass.emit_rf_signal("radio_frequency.rf_rx", release.encode_pulses())
            self.assertFalse(light.is_on)

            # Bottom Light tap (>= 3 frames) toggles light ON
            for _ in range(3):
                self.hass.emit_rf_signal("radio_frequency.rf_rx", bottom.encode_pulses())
            self.hass.emit_rf_signal("radio_frequency.rf_rx", release.encode_pulses())
            self.assertTrue(light.is_on)

            # Top Light tap (>= 3 frames) toggles the SAME light OFF
            top = RC400Frame(0b11011, True, RC400CommandCode.TOP_LIGHT)
            for _ in range(3):
                self.hass.emit_rf_signal("radio_frequency.rf_rx", top.encode_pulses())
            self.hass.emit_rf_signal("radio_frequency.rf_rx", release.encode_pulses())
            self.assertFalse(light.is_on)
        finally:
            controller.async_stop()

    async def test_dual_lights_track_downlight_and_uplight_independently(self) -> None:
        """In dual-light mode, Downlight (0x01) and Uplight (0x09) are independent."""
        controller, lights = await self._setup_lights(LightMode.DUAL)
        try:
            self.assertEqual(len(lights), 2)
            downlight, uplight = lights
            downlight._attr_is_on = False
            uplight._attr_is_on = False

            # TX downlight sends 0x01; TX uplight sends 0x09
            await downlight.async_turn_on()
            self.assertEqual(
                self.hass.sent_commands[-1][1].command, RC400CommandCode.BOTTOM_LIGHT
            )
            self.assertTrue(downlight.is_on)
            self.assertFalse(uplight.is_on)

            await uplight.async_turn_on()
            self.assertEqual(
                self.hass.sent_commands[-1][1].command, RC400CommandCode.TOP_LIGHT
            )
            self.assertTrue(uplight.is_on)

            # Clear TX echo suppression window to test RX immediately
            controller._tx_suppress_until = 0.0

            # Physical Top Light tap toggles ONLY uplight
            top = RC400Frame(0b11011, True, RC400CommandCode.TOP_LIGHT)
            release = RC400Frame(0b11011, True, RC400CommandCode.RELEASE)
            for _ in range(3):
                self.hass.emit_rf_signal("radio_frequency.rf_rx", top.encode_pulses())
            self.hass.emit_rf_signal("radio_frequency.rf_rx", release.encode_pulses())
            self.assertTrue(downlight.is_on)
            self.assertFalse(uplight.is_on)
        finally:
            controller.async_stop()

    async def test_turn_on_off_redundancy_guard_and_unconditional_toggle(self) -> None:
        """turn_off when already off does not transmit; toggle always transmits."""
        controller, lights = await self._setup_lights(LightMode.SINGLE)
        try:
            light = lights[0]
            light._last_state = State("light.bedroom_fan_light", STATE_OFF)
            await light.async_added_to_hass()
            self.assertFalse(light.is_on)

            # Calling turn_off when already off must NOT transmit (avoids turning on!)
            await light.async_turn_off()
            self.assertEqual(len(self.hass.sent_commands), 0)

            # Calling turn_on transmits once
            await light.async_turn_on()
            self.assertEqual(len(self.hass.sent_commands), 1)
            self.assertTrue(light.is_on)

            # Calling turn_on again is a no-op
            await light.async_turn_on()
            self.assertEqual(len(self.hass.sent_commands), 1)

            # Explicit toggle always transmits and flips state
            await light.async_toggle()
            self.assertEqual(len(self.hass.sent_commands), 2)
            self.assertFalse(light.is_on)
        finally:
            controller.async_stop()

    async def test_dim_hold_rx_keeps_light_on(self) -> None:
        """Long hold on physical remote in dimmer mode marks light ON, not toggled off."""
        controller, lights = await self._setup_lights(LightMode.SINGLE)
        try:
            light = lights[0]
            light._attr_is_on = True

            # Send 30 frames (dim hold) + release
            bottom = RC400Frame(0b11011, True, RC400CommandCode.BOTTOM_LIGHT)
            release = RC400Frame(0b11011, True, RC400CommandCode.RELEASE)
            burst = [*bottom.encode_pulses(), -11_000] * 30 + release.encode_pulses()
            self.hass.emit_rf_signal("radio_frequency.rf_rx", burst)
            self.assertTrue(light.is_on)
        finally:
            controller.async_stop()

    async def test_none_mode_creates_no_lights_and_cleans_stale_entities(self) -> None:
        """Reconfiguring to LightMode.NONE creates 0 entities and removes stale ones."""
        self.hass.entity_registry.register(
            er.RegistryEntry(
                entity_id="light.bedroom_fan_light",
                unique_id="entry_1_light",
                id="uuid_old_light",
                domain="light",
                config_entry_id="entry_1",
            )
        )
        controller, lights = await self._setup_lights(LightMode.NONE)
        try:
            self.assertEqual(lights, [])
            self.assertIsNone(
                self.hass.entity_registry.async_get("light.bedroom_fan_light")
            )
        finally:
            controller.async_stop()


if __name__ == "__main__":
    unittest.main()
