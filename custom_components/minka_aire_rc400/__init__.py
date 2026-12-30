"""The Minka Aire RC400 integration."""

from __future__ import annotations

from homeassistant.components.fan import DIRECTION_FORWARD, DIRECTION_REVERSE
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import CONF_DEVICE_ID, Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv, device_registry as dr
from homeassistant.helpers.typing import ConfigType
import probatio

from .const import (
    ATTR_DIRECTION,
    ATTR_DOWNLIGHT_ON,
    ATTR_DURATION_MS,
    ATTR_FAN_SPEED,
    ATTR_LIGHT,
    ATTR_LIGHT_ON,
    ATTR_UPLIGHT_ON,
    DOMAIN,
    HOLD_LIGHT_MAX_DURATION_MS,
    HOLD_LIGHT_MIN_DURATION_MS,
    SERVICE_HOLD_LIGHT,
    SERVICE_SYNC_STATE,
    SPEED_COUNT,
    LightMode,
)
from .controller import MinkaAireFanController

type MinkaAireConfigEntry = ConfigEntry[MinkaAireFanController]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

PLATFORMS: list[Platform] = [Platform.FAN, Platform.LIGHT]

_SYNC_STATE_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_DEVICE_ID): str,
        probatio.Optional(ATTR_FAN_SPEED): probatio.All(
            probatio.Coerce(int), probatio.Range(min=0, max=SPEED_COUNT)
        ),
        probatio.Optional(ATTR_DIRECTION): probatio.In(
            [DIRECTION_FORWARD, DIRECTION_REVERSE]
        ),
        probatio.Optional(ATTR_LIGHT_ON): bool,
        probatio.Optional(ATTR_DOWNLIGHT_ON): bool,
        probatio.Optional(ATTR_UPLIGHT_ON): bool,
    }
)

_HOLD_LIGHT_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_DEVICE_ID): str,
        probatio.Optional(ATTR_LIGHT, default="downlight"): probatio.In(
            ["downlight", "uplight"]
        ),
        probatio.Optional(ATTR_DURATION_MS, default=1000): probatio.All(
            probatio.Coerce(int),
            probatio.Range(
                min=HOLD_LIGHT_MIN_DURATION_MS, max=HOLD_LIGHT_MAX_DURATION_MS
            ),
        ),
    }
)


def _resolve_controller(
    hass: HomeAssistant, device_id: str
) -> MinkaAireFanController:
    """Resolve a device registry ID to its loaded MinkaAireFanController."""
    dev_reg = dr.async_get(hass)
    device = dev_reg.async_get(device_id)
    if device is None:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="device_not_found",
            translation_placeholders={"device_id": device_id},
        )

    for entry_id in device.config_entries:
        entry = hass.config_entries.async_get_entry(entry_id)
        if (
            entry is not None
            and entry.domain == DOMAIN
            and entry.state is ConfigEntryState.LOADED
            and isinstance(entry.runtime_data, MinkaAireFanController)
        ):
            return entry.runtime_data

    raise ServiceValidationError(
        translation_domain=DOMAIN,
        translation_key="device_not_loaded",
        translation_placeholders={"device_id": device_id},
    )


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register domain-level actions for Minka Aire RC400."""

    async def handle_sync_state(call: ServiceCall) -> None:
        controller = _resolve_controller(hass, call.data[CONF_DEVICE_ID])
        controller.async_sync_state(
            fan_speed=call.data.get(ATTR_FAN_SPEED),
            direction=call.data.get(ATTR_DIRECTION),
            light_on=call.data.get(ATTR_LIGHT_ON),
            downlight_on=call.data.get(ATTR_DOWNLIGHT_ON),
            uplight_on=call.data.get(ATTR_UPLIGHT_ON),
        )

    async def handle_hold_light(call: ServiceCall) -> None:
        controller = _resolve_controller(hass, call.data[CONF_DEVICE_ID])
        if controller.light_mode == LightMode.NONE:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="no_light_configured",
            )
        await controller.async_hold_light(
            light=call.data[ATTR_LIGHT],
            duration_ms=call.data[ATTR_DURATION_MS],
            context=call.context,
        )

    hass.services.async_register(
        DOMAIN,
        SERVICE_SYNC_STATE,
        handle_sync_state,
        schema=_SYNC_STATE_SCHEMA,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_HOLD_LIGHT,
        handle_hold_light,
        schema=_HOLD_LIGHT_SCHEMA,
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: MinkaAireConfigEntry) -> bool:
    """Set up a Minka Aire RC400 fan from a config entry."""
    controller = MinkaAireFanController(hass, entry)
    entry.runtime_data = controller

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    controller.async_start()
    return True


async def async_unload_entry(hass: HomeAssistant, entry: MinkaAireConfigEntry) -> bool:
    """Unload a Minka Aire RC400 config entry."""
    entry.runtime_data.async_stop()
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
