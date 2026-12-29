"""Tests for the Minka Aire RC400 config flow and reconfigure flow."""

from __future__ import annotations

import asyncio
import unittest
from unittest.mock import patch

from tests.ha_stubs import FakeHass, install_stubs

install_stubs()

from homeassistant.config_entries import AbortFlow, ConfigEntry  # noqa: E402
from homeassistant.const import CONF_NAME  # noqa: E402

from custom_components.minka_aire_rc400.config_flow import (  # noqa: E402
    MinkaAireRC400ConfigFlow,
)
from custom_components.minka_aire_rc400.const import (  # noqa: E402
    CONF_DIMMER_MODE,
    CONF_DIP_CODE,
    CONF_LIGHT_MODE,
    CONF_RECEIVER,
    CONF_TRANSMITTER,
    DOMAIN,
    LightMode,
)
from custom_components.minka_aire_rc400.protocol import (  # noqa: E402
    RC400CommandCode,
    RC400Frame,
)


class TestConfigFlow(unittest.IsolatedAsyncioTestCase):
    """Test user flow, remote auto-detection, validation, and reconfigure."""

    async def asyncSetUp(self) -> None:
        self.hass = FakeHass(asyncio.get_running_loop())

    def _new_flow(self) -> MinkaAireRC400ConfigFlow:
        flow = MinkaAireRC400ConfigFlow()
        flow.hass = self.hass
        return flow

    async def test_abort_when_no_transmitters(self) -> None:
        flow = self._new_flow()
        res = await flow.async_step_user()
        self.assertEqual(res["type"], "abort")
        self.assertEqual(res["reason"], "no_transmitters")

    async def test_abort_when_only_433mhz_transmitter_exists(self) -> None:
        self.hass.add_transmitter(
            "radio_frequency.rf_433_tx", freq_range=(433_050_000, 434_790_000)
        )
        flow = self._new_flow()
        res = await flow.async_step_user()
        self.assertEqual(res["type"], "abort")
        self.assertEqual(res["reason"], "no_compatible_transmitters")

    async def test_manual_setup_flow_and_validation(self) -> None:
        self.hass.add_transmitter("radio_frequency.rf_303_tx")
        flow = self._new_flow()

        step1 = await flow.async_step_user()
        self.assertEqual(step1["type"], "form")
        self.assertEqual(step1["step_id"], "user")

        # No receiver present -> jumps straight to manual_dip
        step2 = await flow.async_step_user(
            {
                CONF_NAME: "Living Room Fan",
                CONF_TRANSMITTER: "radio_frequency.rf_303_tx",
                CONF_LIGHT_MODE: LightMode.DUAL.value,
            }
        )
        self.assertEqual(step2["type"], "form")
        self.assertEqual(step2["step_id"], "manual_dip")

        # Invalid DIP code produces error
        bad = await flow.async_step_manual_dip(
            {CONF_DIP_CODE: "102", CONF_DIMMER_MODE: True}
        )
        self.assertEqual(bad["type"], "form")
        self.assertEqual(bad["errors"], {CONF_DIP_CODE: "invalid_dip_code"})

        # Valid DIP code creates entry
        created = await flow.async_step_manual_dip(
            {CONF_DIP_CODE: "11011", CONF_DIMMER_MODE: False}
        )
        self.assertEqual(created["type"], "create_entry")
        self.assertEqual(created["title"], "Living Room Fan")
        self.assertEqual(
            created["data"],
            {
                CONF_TRANSMITTER: "radio_frequency.rf_303_tx",
                CONF_DIP_CODE: "11011",
                CONF_DIMMER_MODE: False,
                CONF_LIGHT_MODE: LightMode.DUAL.value,
            },
        )

    async def test_auto_detect_from_remote_flow(self) -> None:
        self.hass.add_transmitter("radio_frequency.rf_303_tx")
        self.hass.add_receiver("radio_frequency.rf_303_rx")
        flow = self._new_flow()

        # Step 1 with receiver -> shows dip_method menu
        menu = await flow.async_step_user(
            {
                CONF_NAME: "Bedroom Fan",
                CONF_TRANSMITTER: "radio_frequency.rf_303_tx",
                CONF_RECEIVER: "radio_frequency.rf_303_rx",
                CONF_LIGHT_MODE: LightMode.SINGLE.value,
            }
        )
        self.assertEqual(menu["type"], "menu")
        self.assertEqual(menu["step_id"], "dip_method")

        # Start detect_remote progress step
        prog = await flow.async_step_detect_remote()
        self.assertEqual(prog["type"], "progress")
        self.assertEqual(prog["step_id"], "detect_remote")

        # Allow task to subscribe to receiver
        await asyncio.sleep(0)

        # Release frame alone should NOT trigger detection
        rel = RC400Frame(0b01101, False, RC400CommandCode.RELEASE)
        self.hass.emit_rf_signal("radio_frequency.rf_303_rx", rel.encode_pulses())
        await asyncio.sleep(0)
        self.assertFalse(prog["progress_task"].done())

        # Two matching non-release frames trigger detection!
        cmd = RC400Frame(0b01101, False, RC400CommandCode.SPEED_2)
        self.hass.emit_rf_signal("radio_frequency.rf_303_rx", cmd.encode_pulses())
        self.hass.emit_rf_signal("radio_frequency.rf_303_rx", cmd.encode_pulses())
        await prog["progress_task"]

        # Re-entering detect_remote completes progress -> confirm_detected
        done = await flow.async_step_detect_remote()
        self.assertEqual(done["type"], "progress_done")
        self.assertEqual(done["next_step_id"], "confirm_detected")

        # Confirm step has detected values pre-filled
        confirm_form = await flow.async_step_confirm_detected()
        self.assertEqual(confirm_form["type"], "form")
        self.assertEqual(
            confirm_form["description_placeholders"],
            {"dip_code": "01101", "dimmer_mode": "On/Off"},
        )

        # Submit creates entry with receiver included
        created = await flow.async_step_confirm_detected(
            {CONF_DIP_CODE: "01101", CONF_DIMMER_MODE: False}
        )
        self.assertEqual(created["type"], "create_entry")
        self.assertEqual(created["data"][CONF_DIP_CODE], "01101")
        self.assertEqual(created["data"][CONF_RECEIVER], "radio_frequency.rf_303_rx")
        self.assertFalse(created["data"][CONF_DIMMER_MODE])

    async def test_detect_remote_timeout(self) -> None:
        self.hass.add_transmitter("radio_frequency.rf_303_tx")
        self.hass.add_receiver("radio_frequency.rf_303_rx")
        flow = self._new_flow()
        await flow.async_step_user(
            {
                CONF_NAME: "Fan",
                CONF_TRANSMITTER: "radio_frequency.rf_303_tx",
                CONF_RECEIVER: "radio_frequency.rf_303_rx",
                CONF_LIGHT_MODE: LightMode.SINGLE.value,
            }
        )

        with patch(
            "custom_components.minka_aire_rc400.config_flow.REMOTE_DETECT_TIMEOUT_S",
            0.02,
        ):
            prog = await flow.async_step_detect_remote()
            self.assertEqual(prog["type"], "progress")
            await asyncio.sleep(0.05)
            done = await flow.async_step_detect_remote()
            self.assertEqual(done["type"], "progress_done")
            self.assertEqual(done["next_step_id"], "detect_timeout")

    async def test_duplicate_dip_aborts(self) -> None:
        self.hass.add_transmitter("radio_frequency.rf_303_tx")
        self.hass.config_entries.add(
            ConfigEntry(
                entry_id="existing",
                domain=DOMAIN,
                title="Existing Fan",
                unique_id="uuid_radio_frequency.rf_303_tx_11011",
                data={},
            )
        )
        flow = self._new_flow()
        await flow.async_step_user(
            {
                CONF_NAME: "Dup Fan",
                CONF_TRANSMITTER: "radio_frequency.rf_303_tx",
                CONF_LIGHT_MODE: LightMode.SINGLE.value,
            }
        )
        with self.assertRaises(AbortFlow) as ctx:
            await flow.async_step_manual_dip(
                {CONF_DIP_CODE: "11011", CONF_DIMMER_MODE: True}
            )
        self.assertEqual(ctx.exception.reason, "already_configured")

    async def test_reconfigure_updates_entry_and_clears_optional_receiver(self) -> None:
        self.hass.add_transmitter("radio_frequency.rf_303_tx")
        self.hass.add_receiver("radio_frequency.rf_303_rx")
        entry = ConfigEntry(
            entry_id="e1",
            domain=DOMAIN,
            title="Bedroom Fan",
            unique_id="uuid_radio_frequency.rf_303_tx_11011",
            data={
                CONF_TRANSMITTER: "radio_frequency.rf_303_tx",
                CONF_RECEIVER: "radio_frequency.rf_303_rx",
                CONF_DIP_CODE: "11011",
                CONF_DIMMER_MODE: True,
                CONF_LIGHT_MODE: LightMode.SINGLE.value,
            },
        )
        self.hass.config_entries.add(entry)

        flow = self._new_flow()
        flow.source = "reconfigure"
        flow._reconfigure_entry = entry

        form = await flow.async_step_reconfigure()
        self.assertEqual(form["type"], "form")
        self.assertEqual(form["step_id"], "reconfigure")

        # Update to dual lights, new DIP code, and omit optional receiver
        res = await flow.async_step_reconfigure(
            {
                CONF_TRANSMITTER: "radio_frequency.rf_303_tx",
                CONF_DIP_CODE: "00110",
                CONF_DIMMER_MODE: False,
                CONF_LIGHT_MODE: LightMode.DUAL.value,
            }
        )
        self.assertEqual(res["type"], "abort")
        self.assertEqual(res["reason"], "reconfigure_successful")
        self.assertEqual(entry.unique_id, "uuid_radio_frequency.rf_303_tx_00110")
        self.assertNotIn(CONF_RECEIVER, entry.data)
        self.assertEqual(entry.data[CONF_LIGHT_MODE], LightMode.DUAL.value)
        self.assertFalse(entry.data[CONF_DIMMER_MODE])


if __name__ == "__main__":
    unittest.main()
