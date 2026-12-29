"""Light platform for Minka Aire RC400 ceiling fans."""

from __future__ import annotations

from typing import Any, override

from homeassistant.components.light import ColorMode, LightEntity
from homeassistant.const import STATE_OFF, STATE_ON
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import MinkaAireConfigEntry
from .const import LightMode
from .controller import MinkaAireFanController
from .entity import MinkaAireEntity
from .protocol import RC400CommandCode, RC400RxEvent, RxEventType

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: MinkaAireConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the Minka Aire RC400 light entities based on fan light mode."""
    controller = config_entry.runtime_data
    entities: list[MinkaAireLight] = []

    if controller.light_mode == LightMode.SINGLE:
        # On single-light fans, both Top Light (0x09) and Bottom Light (0x01)
        # toggle the same physical light.
        entities.append(
            MinkaAireLight(
                controller=controller,
                sync_key="light",
                translation_key="light",
                tx_command=RC400CommandCode.BOTTOM_LIGHT,
                rx_commands=frozenset(
                    {RC400CommandCode.BOTTOM_LIGHT, RC400CommandCode.TOP_LIGHT}
                ),
            )
        )
    elif controller.light_mode == LightMode.DUAL:
        entities.append(
            MinkaAireLight(
                controller=controller,
                sync_key="downlight",
                translation_key="downlight",
                tx_command=RC400CommandCode.BOTTOM_LIGHT,
                rx_commands=frozenset({RC400CommandCode.BOTTOM_LIGHT}),
            )
        )
        entities.append(
            MinkaAireLight(
                controller=controller,
                sync_key="uplight",
                translation_key="uplight",
                tx_command=RC400CommandCode.TOP_LIGHT,
                rx_commands=frozenset({RC400CommandCode.TOP_LIGHT}),
            )
        )

    # Remove stale light entities if the user changed light_mode via reconfigure.
    active_unique_ids = {entity.unique_id for entity in entities}
    registry = er.async_get(hass)
    for reg_entry in er.async_entries_for_config_entry(registry, config_entry.entry_id):
        if reg_entry.domain == "light" and reg_entry.unique_id not in active_unique_ids:
            registry.async_remove(reg_entry.entity_id)

    if entities:
        async_add_entities(entities)


class MinkaAireLight(MinkaAireEntity, LightEntity, RestoreEntity):
    """Minka Aire RC400 toggle-controlled ceiling fan light."""

    _attr_color_mode = ColorMode.ONOFF

    def __init__(
        self,
        *,
        controller: MinkaAireFanController,
        sync_key: str,
        translation_key: str,
        tx_command: RC400CommandCode,
        rx_commands: frozenset[RC400CommandCode],
    ) -> None:
        """Initialize the light entity."""
        super().__init__(controller)
        self._sync_key = sync_key
        self._tx_command = tx_command
        self._rx_commands = rx_commands
        self._attr_supported_color_modes = {ColorMode.ONOFF}
        self._attr_translation_key = translation_key
        self._attr_unique_id = f"{controller.entry.entry_id}_{sync_key}"
        self._attr_is_on: bool | None = None

    @override
    async def async_added_to_hass(self) -> None:
        """Restore last known on/off state and subscribe to RX/sync callbacks."""
        await super().async_added_to_hass()
        if (last_state := await self.async_get_last_state()) is not None:
            if last_state.state == STATE_ON:
                self._attr_is_on = True
            elif last_state.state == STATE_OFF:
                self._attr_is_on = False

        self.async_on_remove(
            self._controller.async_add_rx_listener(self._handle_rx_event)
        )
        self.async_on_remove(
            self._controller.register_light_sync(self._sync_key, self._handle_sync_state)
        )

    @override
    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the light on if not already tracked as on."""
        if self._attr_is_on is True:
            return
        await self._controller.async_send_button(
            self._tx_command,
            context=self._context,
        )
        self._attr_is_on = True
        self.async_write_ha_state()

    @override
    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the light off if not already tracked as off."""
        if self._attr_is_on is False:
            return
        await self._controller.async_send_button(
            self._tx_command,
            context=self._context,
        )
        self._attr_is_on = False
        self.async_write_ha_state()

    @override
    async def async_toggle(self, **kwargs: Any) -> None:
        """Unconditionally transmit the RF light toggle command and flip state."""
        await self._controller.async_send_button(
            self._tx_command,
            context=self._context,
        )
        self._attr_is_on = not bool(self._attr_is_on)
        self.async_write_ha_state()

    @callback
    def _handle_rx_event(self, event: RC400RxEvent) -> None:
        """Sync optimistic light state from physical RC400 remote presses."""
        if event.command not in self._rx_commands:
            return
        if event.event_type == RxEventType.DIM_HOLD:
            # Holding a light button in dimmer mode ramps brightness with light on.
            self._attr_is_on = True
        else:
            self._attr_is_on = not bool(self._attr_is_on)
        self.async_write_ha_state()

    @callback
    def _handle_sync_state(self, is_on: bool) -> None:
        """Update optimistic light state without transmitting an RF command."""
        self._attr_is_on = is_on
        self.async_write_ha_state()
