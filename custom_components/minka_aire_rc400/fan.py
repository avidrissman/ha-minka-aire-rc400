"""Fan platform for Minka Aire RC400 ceiling fans."""

from __future__ import annotations

import math
from typing import Any, override

from homeassistant.components.fan import (
    ATTR_DIRECTION,
    ATTR_PERCENTAGE,
    DIRECTION_FORWARD,
    DIRECTION_REVERSE,
    FanEntity,
    FanEntityFeature,
)
from homeassistant.const import STATE_ON
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.util.percentage import (
    percentage_to_ranged_value,
    ranged_value_to_percentage,
)

from . import MinkaAireConfigEntry
from .const import SPEED_COUNT
from .controller import MinkaAireFanController
from .entity import MinkaAireEntity
from .protocol import (
    COMMAND_TO_SPEED,
    SPEED_TO_COMMAND,
    RC400CommandCode,
    RC400RxEvent,
)

PARALLEL_UPDATES = 1

_SPEED_RANGE = (1, SPEED_COUNT)


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: MinkaAireConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the Minka Aire RC400 fan entity."""
    async_add_entities([MinkaAireFan(config_entry.runtime_data)])


class MinkaAireFan(MinkaAireEntity, FanEntity, RestoreEntity):
    """Minka Aire RC400 6-speed reversible ceiling fan."""

    _attr_name = None
    _attr_speed_count = SPEED_COUNT
    _attr_supported_features = (
        FanEntityFeature.TURN_ON
        | FanEntityFeature.TURN_OFF
        | FanEntityFeature.SET_SPEED
        | FanEntityFeature.DIRECTION
    )

    def __init__(self, controller: MinkaAireFanController) -> None:
        """Initialize the fan entity."""
        super().__init__(controller)
        self._attr_unique_id = f"{controller.entry.entry_id}_fan"
        self._speed: int = 0
        self._last_on_speed: int = 1
        self._direction: str = DIRECTION_FORWARD

    @property
    @override
    def is_on(self) -> bool:
        """Return True if the fan is running."""
        return self._speed > 0

    @property
    @override
    def percentage(self) -> int:
        """Return the current speed as a percentage (0-100)."""
        if self._speed <= 0:
            return 0
        return ranged_value_to_percentage(_SPEED_RANGE, self._speed)

    @property
    @override
    def current_direction(self) -> str:
        """Return the current optimistic fan rotation direction."""
        return self._direction

    @override
    async def async_added_to_hass(self) -> None:
        """Restore previous state and register RX/sync callbacks."""
        await super().async_added_to_hass()
        if (last_state := await self.async_get_last_state()) is not None:
            last_pct = last_state.attributes.get(ATTR_PERCENTAGE)
            if (
                last_state.state == STATE_ON
                and isinstance(last_pct, (int, float))
                and last_pct > 0
            ):
                restored_speed = min(
                    SPEED_COUNT,
                    max(1, math.ceil(percentage_to_ranged_value(_SPEED_RANGE, last_pct))),
                )
                self._speed = restored_speed
                self._last_on_speed = restored_speed
            elif isinstance(last_pct, (int, float)) and last_pct > 0:
                self._last_on_speed = min(
                    SPEED_COUNT,
                    max(1, math.ceil(percentage_to_ranged_value(_SPEED_RANGE, last_pct))),
                )

            last_dir = last_state.attributes.get(ATTR_DIRECTION)
            if last_dir in (DIRECTION_FORWARD, DIRECTION_REVERSE):
                self._direction = last_dir

        self.async_on_remove(
            self._controller.async_add_rx_listener(self._handle_rx_event)
        )
        self.async_on_remove(
            self._controller.register_fan_sync(self._handle_sync_state)
        )

    @override
    async def async_turn_on(
        self,
        percentage: int | None = None,
        preset_mode: str | None = None,
        **kwargs: Any,
    ) -> None:
        """Turn the fan on at the requested percentage or previous speed."""
        if percentage is not None:
            if percentage <= 0:
                await self.async_turn_off()
                return
            speed = self._percentage_to_speed(percentage)
        else:
            speed = self._last_on_speed
        await self._async_set_speed(speed)

    @override
    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the fan off."""
        await self._controller.async_send_button(
            RC400CommandCode.FAN_OFF,
            context=self._context,
        )
        self._speed = 0
        self.async_write_ha_state()

    @override
    async def async_set_percentage(self, percentage: int) -> None:
        """Set the fan speed by percentage."""
        if percentage <= 0:
            await self.async_turn_off()
            return
        await self._async_set_speed(self._percentage_to_speed(percentage))

    @override
    async def async_set_direction(self, direction: str) -> None:
        """Set the fan rotation direction (toggles RF Reverse when changing)."""
        if direction not in (DIRECTION_FORWARD, DIRECTION_REVERSE):
            raise ValueError(f"Invalid fan direction: {direction}")
        if direction == self._direction:
            return
        await self._controller.async_send_button(
            RC400CommandCode.REVERSE,
            context=self._context,
        )
        self._direction = direction
        self.async_write_ha_state()

    async def _async_set_speed(self, speed: int) -> None:
        """Transmit a discrete RC400 speed command (1-6)."""
        command = SPEED_TO_COMMAND[speed]
        await self._controller.async_send_button(command, context=self._context)
        self._speed = speed
        self._last_on_speed = speed
        self.async_write_ha_state()

    @staticmethod
    def _percentage_to_speed(percentage: int) -> int:
        """Map a percentage (1-100) to a discrete RC400 speed (1-6)."""
        return min(
            SPEED_COUNT,
            max(1, math.ceil(percentage_to_ranged_value(_SPEED_RANGE, percentage))),
        )

    @callback
    def _handle_rx_event(self, event: RC400RxEvent) -> None:
        """Keep optimistic fan state in sync with physical RC400 remote presses."""
        if event.command == RC400CommandCode.FAN_OFF:
            self._speed = 0
            self.async_write_ha_state()
        elif (speed := COMMAND_TO_SPEED.get(event.command)) is not None:
            self._speed = speed
            self._last_on_speed = speed
            self.async_write_ha_state()
        elif event.command == RC400CommandCode.REVERSE:
            self._direction = (
                DIRECTION_REVERSE
                if self._direction == DIRECTION_FORWARD
                else DIRECTION_FORWARD
            )
            self.async_write_ha_state()

    @callback
    def _handle_sync_state(
        self, fan_speed: int | None, direction: str | None
    ) -> None:
        """Update optimistic fan state without transmitting an RF command."""
        changed = False
        if fan_speed is not None:
            self._speed = fan_speed
            if fan_speed > 0:
                self._last_on_speed = fan_speed
            changed = True
        if direction in (DIRECTION_FORWARD, DIRECTION_REVERSE):
            self._direction = direction
            changed = True
        if changed:
            self.async_write_ha_state()
