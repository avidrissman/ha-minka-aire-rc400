"""Tests for MinkaAireFanController, TX echo suppression, RX lifecycle, and services."""

from __future__ import annotations

import asyncio
import unittest
from unittest.mock import patch

from tests.ha_stubs import FakeHass, install_stubs

install_stubs()

from homeassistant.config_entries import ConfigEntry  # noqa: E402
from homeassistant.const import CONF_DEVICE_ID, STATE_UNAVAILABLE  # noqa: E402
from homeassistant.exceptions import ServiceValidationError  # noqa: E402
from homeassistant.helpers import device_registry as dr  # noqa: E402

from custom_components.minka_aire_rc400 import async_setup  # noqa: E402
from custom_components.minka_aire_rc400.const import (  # noqa: E402
    ATTR_DIRECTION,
    ATTR_DURATION_MS,
    ATTR_FAN_SPEED,
    ATTR_LIGHT_ON,
    CONF_DIMMER_MODE,
    CONF_DIP_CODE,
    CONF_LIGHT_MODE,
    CONF_RECEIVER,
    CONF_TRANSMITTER,
    DOMAIN,
    SERVICE_HOLD_LIGHT,
    SERVICE_SYNC_STATE,
    LightMode,
)
from custom_components.minka_aire_rc400.controller import (  # noqa: E402
    MinkaAireFanController,
)
from custom_components.minka_aire_rc400.fan import MinkaAireFan  # noqa: E402
from custom_components.minka_aire_rc400.light import (  # noqa: E402
    async_setup_entry as async_setup_light_entry,
)
from custom_components.minka_aire_rc400.protocol import (  # noqa: E402
    RC400CommandCode,
    RC400Frame,
    RC400RxEvent,
)


class TestControllerAndServices(unittest.IsolatedAsyncioTestCase):
    """Test TX echo suppression, receiver reconnects, and domain services."""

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

    async def test_echo_suppression_and_dip_filtering(self) -> None:
        """Self-TX echoes are suppressed; other fans' DIP codes return False."""
        entry = ConfigEntry(
            entry_id="e1",
            domain=DOMAIN,
            title="Office Fan",
            data={
                CONF_TRANSMITTER: "radio_frequency.rf_tx",
                CONF_RECEIVER: "radio_frequency.rf_rx",
                CONF_DIP_CODE: "11011",
                CONF_DIMMER_MODE: True,
                CONF_LIGHT_MODE: LightMode.SINGLE.value,
            },
        )
        controller = MinkaAireFanController(self.hass, entry)
        received: list[RC400RxEvent] = []
        controller.async_add_rx_listener(received.append)
        controller.async_start()
        try:
            # Frame for a DIFFERENT fan's DIP code is not claimed (returns False)
            other_fan = RC400Frame(0b00100, True, RC400CommandCode.SPEED_2)
            res = self.hass.emit_rf_signal(
                "radio_frequency.rf_rx", other_fan.encode_pulses()
            )
            self.assertEqual(res, [False])
            self.assertEqual(received, [])

            # Send a command -> echo arriving right after is recognized (True)
            # but suppressed from dispatching to entities
            await controller.async_send_button(RC400CommandCode.BOTTOM_LIGHT)
            echo = RC400Frame(0b11011, True, RC400CommandCode.BOTTOM_LIGHT)
            res = self.hass.emit_rf_signal("radio_frequency.rf_rx", echo.encode_pulses())
            self.assertEqual(res, [True])
            self.assertEqual(received, [])
        finally:
            controller.async_stop()

    async def test_receiver_subscribes_when_becoming_available(self) -> None:
        """If RF receiver starts unavailable at boot, controller subscribes once online."""
        self.hass.set_state("radio_frequency.rf_rx", STATE_UNAVAILABLE)
        entry = ConfigEntry(
            entry_id="e2",
            domain=DOMAIN,
            title="Office Fan",
            data={
                CONF_TRANSMITTER: "radio_frequency.rf_tx",
                CONF_RECEIVER: "radio_frequency.rf_rx",
                CONF_DIP_CODE: "10101",
                CONF_DIMMER_MODE: False,
                CONF_LIGHT_MODE: LightMode.NONE.value,
            },
        )
        controller = MinkaAireFanController(self.hass, entry)
        controller.async_start()
        try:
            self.assertFalse(controller.receiver_subscribed)

            # Receiver comes online
            self.hass.set_state("radio_frequency.rf_rx", "2026-12-29T00:00:00+00:00")
            self.assertTrue(controller.receiver_subscribed)

            # Receiver goes offline again
            self.hass.set_state("radio_frequency.rf_rx", STATE_UNAVAILABLE)
            self.assertFalse(controller.receiver_subscribed)
        finally:
            controller.async_stop()

    async def test_domain_services_sync_state_and_hold_light(self) -> None:
        """Verify sync_state and hold_light service execution and validation."""
        await async_setup(self.hass, {})

        entry = ConfigEntry(
            entry_id="e3",
            domain=DOMAIN,
            title="Bedroom Fan",
            data={
                CONF_TRANSMITTER: "radio_frequency.rf_tx",
                CONF_DIP_CODE: "11011",
                CONF_DIMMER_MODE: True,
                CONF_LIGHT_MODE: LightMode.SINGLE.value,
            },
        )
        controller = MinkaAireFanController(self.hass, entry)
        entry.runtime_data = controller
        self.hass.config_entries.add(entry)
        self.hass.device_registry.register(
            dr.DeviceEntry(id="dev_bedroom", config_entries={"e3"})
        )

        fan = MinkaAireFan(controller)
        fan.hass = self.hass
        await fan.async_added_to_hass()

        lights = []
        await async_setup_light_entry(self.hass, entry, lights.extend)
        light = lights[0]
        light.hass = self.hass
        await light.async_added_to_hass()

        # Call sync_state service
        await self.hass.services.async_call(
            DOMAIN,
            SERVICE_SYNC_STATE,
            {
                CONF_DEVICE_ID: "dev_bedroom",
                ATTR_FAN_SPEED: 4,
                ATTR_DIRECTION: "reverse",
                ATTR_LIGHT_ON: True,
            },
        )
        self.assertEqual(len(self.hass.sent_commands), 0)
        self.assertEqual(fan.percentage, 66)
        self.assertEqual(fan.current_direction, "reverse")
        self.assertTrue(light.is_on)

        # Call hold_light service (1000 ms -> ~43 repeats, dimmer_mode=True)
        light._attr_is_on = False
        await self.hass.services.async_call(
            DOMAIN,
            SERVICE_HOLD_LIGHT,
            {
                CONF_DEVICE_ID: "dev_bedroom",
                ATTR_DURATION_MS: 1000,
                "light": "downlight",
            },
        )
        self.assertEqual(len(self.hass.sent_commands), 1)
        sent_cmd = self.hass.sent_commands[0][1]
        self.assertEqual(sent_cmd.command, RC400CommandCode.BOTTOM_LIGHT)
        self.assertTrue(sent_cmd.dimmer_mode)
        self.assertGreaterEqual(sent_cmd.command_repeats, 40)
        self.assertTrue(light.is_on)

        # Unknown device raises ServiceValidationError
        with self.assertRaises(ServiceValidationError):
            await self.hass.services.async_call(
                DOMAIN,
                SERVICE_SYNC_STATE,
                {CONF_DEVICE_ID: "nonexistent"},
            )


if __name__ == "__main__":
    unittest.main()
