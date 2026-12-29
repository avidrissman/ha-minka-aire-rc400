"""Config flow for the Minka Aire RC400 integration."""

from __future__ import annotations

import asyncio
from collections import Counter
from typing import Any, override

import probatio

from homeassistant.components.radio_frequency import (
    ModulationType,
    RadioFrequencyReceivedSignal,
    async_get_receivers,
    async_get_transmitters,
    async_subscribe_receiver,
)
from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    ConfigFlow,
    ConfigFlowResult,
)
from homeassistant.const import CONF_NAME, STATE_UNAVAILABLE
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er, selector

from .const import (
    CONF_DIMMER_MODE,
    CONF_DIP_CODE,
    CONF_LIGHT_MODE,
    CONF_RECEIVER,
    CONF_TRANSMITTER,
    DEFAULT_DIMMER_MODE,
    DEFAULT_LIGHT_MODE,
    DEFAULT_NAME,
    DOMAIN,
    FREQUENCY_HZ,
    REMOTE_DETECT_MIN_FRAMES,
    REMOTE_DETECT_TIMEOUT_S,
    LightMode,
)
from .protocol import (
    RC400CommandCode,
    decode_timings,
    format_dip_code,
    parse_dip_code,
)

_LIGHT_MODE_OPTIONS = [
    LightMode.SINGLE.value,
    LightMode.DUAL.value,
    LightMode.NONE.value,
]


class MinkaAireRC400ConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Minka Aire RC400."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize the config flow."""
        self._name: str = DEFAULT_NAME
        self._transmitter_entity_id: str | None = None
        self._transmitter_reg_id: str | None = None
        self._receiver_entity_id: str | None = None
        self._light_mode: str = DEFAULT_LIGHT_MODE.value
        self._dip_code: str = ""
        self._dimmer_mode: bool = DEFAULT_DIMMER_MODE
        self._detect_task: asyncio.Task[tuple[int, bool]] | None = None

    def _get_compatible_rf_entities(
        self,
    ) -> tuple[list[str], list[str]] | ConfigFlowResult:
        """Return (transmitters, receivers) supporting 303.875 MHz OOK, or abort."""
        try:
            transmitters = async_get_transmitters(
                self.hass, FREQUENCY_HZ, ModulationType.OOK
            )
        except HomeAssistantError:
            return self.async_abort(reason="no_transmitters")

        if not transmitters:
            return self.async_abort(
                reason="no_compatible_transmitters",
                description_placeholders={
                    "frequency": f"{FREQUENCY_HZ / 1_000_000:g} MHz",
                    "modulation": ModulationType.OOK.value,
                },
            )

        try:
            receivers = async_get_receivers(
                self.hass, FREQUENCY_HZ, ModulationType.OOK
            )
        except HomeAssistantError:
            receivers = []

        return transmitters, receivers

    def _find_default_receiver(
        self, transmitter_entity_id: str | None, receivers: list[str]
    ) -> str | None:
        """Prefer a compatible receiver on the same device as the transmitter."""
        if not receivers:
            return None
        if transmitter_entity_id is not None:
            registry = er.async_get(self.hass)
            tx_entry = registry.async_get(transmitter_entity_id)
            if tx_entry is not None and tx_entry.device_id is not None:
                for rx_id in receivers:
                    rx_entry = registry.async_get(rx_id)
                    if rx_entry is not None and rx_entry.device_id == tx_entry.device_id:
                        return rx_id
        return receivers[0] if len(receivers) == 1 else None

    def _resolve_transmitter_reg_id(self, entity_id: str) -> str:
        """Return the entity registry UUID for a transmitter, or entity_id fallback."""
        registry = er.async_get(self.hass)
        entry = registry.async_get(entity_id)
        return entry.id if entry is not None else entity_id

    @override
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Step 1: Name, RF transmitter, optional RF receiver, and light mode."""
        rf_result = self._get_compatible_rf_entities()
        if not isinstance(rf_result, tuple):
            return rf_result
        transmitters, receivers = rf_result

        if user_input is not None:
            self._name = user_input[CONF_NAME].strip() or DEFAULT_NAME
            self._transmitter_entity_id = user_input[CONF_TRANSMITTER]
            self._transmitter_reg_id = self._resolve_transmitter_reg_id(
                self._transmitter_entity_id
            )
            self._receiver_entity_id = user_input.get(CONF_RECEIVER) or None
            self._light_mode = user_input[CONF_LIGHT_MODE]

            if self._receiver_entity_id is not None:
                rx_state = self.hass.states.get(self._receiver_entity_id)
                if rx_state is not None and rx_state.state != STATE_UNAVAILABLE:
                    return await self.async_step_dip_method()

            return await self.async_step_manual_dip()

        default_tx = self._transmitter_entity_id or (
            transmitters[0] if len(transmitters) == 1 else None
        )
        default_rx = self._receiver_entity_id or self._find_default_receiver(
            default_tx, receivers
        )

        schema_dict: dict[Any, Any] = {
            probatio.Required(CONF_NAME, default=self._name): selector.TextSelector(),
            probatio.Required(
                CONF_TRANSMITTER,
                default=default_tx if default_tx is not None else probatio.UNDEFINED,
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(include_entities=transmitters),
            ),
        }
        if receivers:
            schema_dict[
                probatio.Optional(
                    CONF_RECEIVER,
                    description=(
                        {"suggested_value": default_rx} if default_rx else None
                    ),
                )
            ] = selector.EntitySelector(
                selector.EntitySelectorConfig(include_entities=receivers),
            )

        schema_dict[
            probatio.Required(CONF_LIGHT_MODE, default=self._light_mode)
        ] = selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=_LIGHT_MODE_OPTIONS,
                mode=selector.SelectSelectorMode.DROPDOWN,
                translation_key="light_mode",
            )
        )

        return self.async_show_form(
            step_id="user",
            data_schema=probatio.Schema(schema_dict),
        )

    async def async_step_dip_method(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose between auto-detecting DIP code from remote or manual entry."""
        return self.async_show_menu(
            step_id="dip_method",
            menu_options=["detect_remote", "manual_dip"],
        )

    async def async_step_detect_remote(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Listen on the paired RF receiver for a physical RC400 button press."""
        if self._detect_task is None:
            self._detect_task = self.hass.async_create_task(
                self._async_detect_from_remote()
            )

        if not self._detect_task.done():
            return self.async_show_progress(
                step_id="detect_remote",
                progress_action="detect_remote",
                progress_task=self._detect_task,
            )

        try:
            dip_int, dimmer_mode = await self._detect_task
        except (TimeoutError, HomeAssistantError):
            return self.async_show_progress_done(next_step_id="detect_timeout")
        finally:
            self._detect_task = None

        self._dip_code = format_dip_code(dip_int)
        self._dimmer_mode = dimmer_mode
        return self.async_show_progress_done(next_step_id="confirm_detected")

    async def _async_detect_from_remote(self) -> tuple[int, bool]:
        """Wait for matching RC400 frames on the selected RF receiver."""
        assert self._receiver_entity_id is not None
        loop = asyncio.get_running_loop()
        detected: asyncio.Future[tuple[int, bool]] = loop.create_future()
        seen_counts: Counter[tuple[int, bool]] = Counter()

        @callback
        def _on_signal(signal: RadioFrequencyReceivedSignal) -> bool:
            frames = decode_timings(signal.timings)
            if not frames:
                return False
            if detected.done():
                return True
            for frame in frames:
                if frame.command == RC400CommandCode.RELEASE:
                    continue
                if frame.command_code is None:
                    continue
                key = (frame.dip_code, frame.dimmer_mode)
                seen_counts[key] += 1
                if seen_counts[key] >= REMOTE_DETECT_MIN_FRAMES and not detected.done():
                    detected.set_result(key)
                    break
            return True

        unsub = async_subscribe_receiver(
            self.hass, self._receiver_entity_id, _on_signal
        )
        try:
            return await asyncio.wait_for(detected, timeout=REMOTE_DETECT_TIMEOUT_S)
        finally:
            unsub()

    async def async_step_detect_timeout(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Inform the user that no RC400 remote signal was detected in time."""
        return self.async_show_menu(
            step_id="detect_timeout",
            menu_options=["detect_remote", "manual_dip"],
        )

    async def async_step_confirm_detected(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm the auto-detected DIP code and dimmer switch setting."""
        return await self._async_step_dip_form("confirm_detected", user_input)

    async def async_step_manual_dip(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Enter the 5-bit DIP switch address and dimmer mode manually."""
        return await self._async_step_dip_form("manual_dip", user_input)

    async def _async_step_dip_form(
        self, step_id: str, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        """Shared form handler for manual DIP entry and detected confirmation."""
        errors: dict[str, str] = {}

        if user_input is not None:
            raw_dip = user_input[CONF_DIP_CODE]
            dimmer_mode = bool(user_input[CONF_DIMMER_MODE])
            try:
                dip_str = format_dip_code(parse_dip_code(raw_dip))
            except ValueError:
                errors[CONF_DIP_CODE] = "invalid_dip_code"
                self._dip_code = str(raw_dip)
                self._dimmer_mode = dimmer_mode
            else:
                assert self._transmitter_entity_id is not None
                assert self._transmitter_reg_id is not None
                unique_id = f"{self._transmitter_reg_id}_{dip_str}"
                await self.async_set_unique_id(unique_id)
                self._abort_if_unique_id_configured()

                data: dict[str, Any] = {
                    CONF_TRANSMITTER: self._transmitter_entity_id,
                    CONF_DIP_CODE: dip_str,
                    CONF_DIMMER_MODE: dimmer_mode,
                    CONF_LIGHT_MODE: self._light_mode,
                }
                if self._receiver_entity_id is not None:
                    data[CONF_RECEIVER] = self._receiver_entity_id

                return self.async_create_entry(title=self._name, data=data)

        schema = probatio.Schema(
            {
                probatio.Required(
                    CONF_DIP_CODE, default=self._dip_code
                ): selector.TextSelector(),
                probatio.Required(
                    CONF_DIMMER_MODE, default=self._dimmer_mode
                ): selector.BooleanSelector(),
            }
        )
        placeholders = (
            {
                "dip_code": self._dip_code,
                "dimmer_mode": "Dimmer" if self._dimmer_mode else "On/Off",
            }
            if step_id == "confirm_detected"
            else None
        )
        return self.async_show_form(
            step_id=step_id,
            data_schema=schema,
            errors=errors,
            description_placeholders=placeholders,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Reconfigure an existing Minka Aire RC400 fan entry."""
        rf_result = self._get_compatible_rf_entities()
        if not isinstance(rf_result, tuple):
            return rf_result
        transmitters, receivers = rf_result

        reconfigure_entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}

        if user_input is not None:
            raw_dip = user_input[CONF_DIP_CODE]
            try:
                dip_str = format_dip_code(parse_dip_code(raw_dip))
            except ValueError:
                errors[CONF_DIP_CODE] = "invalid_dip_code"
            else:
                tx_entity_id: str = user_input[CONF_TRANSMITTER]
                tx_reg_id = self._resolve_transmitter_reg_id(tx_entity_id)
                unique_id = f"{tx_reg_id}_{dip_str}"
                await self.async_set_unique_id(unique_id)
                existing = self.hass.config_entries.async_entry_for_domain_unique_id(
                    DOMAIN, unique_id
                )
                if existing and existing.entry_id != reconfigure_entry.entry_id:
                    return self.async_abort(reason="already_configured")

                new_data: dict[str, Any] = {
                    CONF_TRANSMITTER: tx_entity_id,
                    CONF_DIP_CODE: dip_str,
                    CONF_DIMMER_MODE: bool(user_input[CONF_DIMMER_MODE]),
                    CONF_LIGHT_MODE: user_input[CONF_LIGHT_MODE],
                }
                rx_entity_id = user_input.get(CONF_RECEIVER) or None
                if rx_entity_id is not None:
                    new_data[CONF_RECEIVER] = rx_entity_id

                return self.async_update_reload_and_abort(
                    reconfigure_entry,
                    data=new_data,
                    unique_id=unique_id,
                )

        current = user_input if user_input is not None else reconfigure_entry.data
        current_tx = current.get(CONF_TRANSMITTER)
        current_rx = current.get(CONF_RECEIVER)

        schema_dict: dict[Any, Any] = {
            probatio.Required(
                CONF_TRANSMITTER,
                default=(
                    current_tx if current_tx in transmitters else probatio.UNDEFINED
                ),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(include_entities=transmitters),
            ),
        }
        if receivers:
            schema_dict[
                probatio.Optional(
                    CONF_RECEIVER,
                    description=(
                        {"suggested_value": current_rx}
                        if current_rx in receivers
                        else None
                    ),
                )
            ] = selector.EntitySelector(
                selector.EntitySelectorConfig(include_entities=receivers),
            )
        schema_dict.update(
            {
                probatio.Required(
                    CONF_DIP_CODE,
                    default=current.get(CONF_DIP_CODE, ""),
                ): selector.TextSelector(),
                probatio.Required(
                    CONF_DIMMER_MODE,
                    default=current.get(CONF_DIMMER_MODE, DEFAULT_DIMMER_MODE),
                ): selector.BooleanSelector(),
                probatio.Required(
                    CONF_LIGHT_MODE,
                    default=current.get(CONF_LIGHT_MODE, DEFAULT_LIGHT_MODE.value),
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=_LIGHT_MODE_OPTIONS,
                        mode=selector.SelectSelectorMode.DROPDOWN,
                        translation_key="light_mode",
                    )
                ),
            }
        )

        return self.async_show_form(
            step_id=SOURCE_RECONFIGURE,
            data_schema=probatio.Schema(schema_dict),
            errors=errors,
        )
