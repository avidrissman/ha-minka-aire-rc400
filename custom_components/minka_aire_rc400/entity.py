"""Common base entity for the Minka Aire RC400 integration."""

from __future__ import annotations

from homeassistant.components.radio_frequency import (
    RadioFrequencyTransmitterConsumerEntity,
)
from homeassistant.helpers.device_registry import DeviceInfo

from .const import DOMAIN, MANUFACTURER, MODEL
from .controller import MinkaAireFanController


class MinkaAireEntity(RadioFrequencyTransmitterConsumerEntity):
    """Base entity for Minka Aire RC400 fan and light entities."""

    _attr_assumed_state = True
    _attr_has_entity_name = True

    def __init__(self, controller: MinkaAireFanController) -> None:
        """Initialize the base entity."""
        self._controller = controller
        self._rf_transmitter_entity_id = controller.transmitter_entity_id
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, controller.entry.entry_id)},
            name=controller.entry.title,
            manufacturer=MANUFACTURER,
            model=MODEL,
            serial_number=f"DIP-{controller.dip_str}",
        )
