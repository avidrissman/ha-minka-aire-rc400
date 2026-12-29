"""Diagnostics support for the Minka Aire RC400 integration."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import entity_entry_as_dict
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from . import MinkaAireConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant,
    config_entry: MinkaAireConfigEntry,
) -> dict[str, Any]:
    """Return diagnostics for a Minka Aire RC400 config entry."""
    registry = er.async_get(hass)
    entities = registry.entities.get_entries_for_config_entry_id(config_entry.entry_id)
    controller = config_entry.runtime_data

    tx_state = hass.states.get(controller.transmitter_entity_id)
    rx_state = (
        hass.states.get(controller.receiver_entity_id)
        if controller.receiver_entity_id
        else None
    )

    return {
        "config_entry": config_entry.as_dict(),
        "controller": {
            "dip_code": controller.dip_str,
            "dimmer_mode": controller.dimmer_mode,
            "light_mode": controller.light_mode,
            "receiver_subscribed": controller.receiver_subscribed,
        },
        "transmitter": {
            "entity_id": controller.transmitter_entity_id,
            "state": tx_state.as_dict() if tx_state else None,
        },
        "receiver": {
            "entity_id": controller.receiver_entity_id,
            "state": rx_state.as_dict() if rx_state else None,
        },
        "entities": [
            entity_entry_as_dict(entity)
            for entity in sorted(entities, key=lambda entity: entity.entity_id)
        ],
    }
