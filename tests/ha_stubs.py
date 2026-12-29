"""Lightweight Home Assistant and probatio stubs for standalone unit testing.

Installed into sys.modules only if real Home Assistant / probatio packages are
not present in the Python environment, allowing tests to run with zero external
dependencies as well as under pytest / full Home Assistant test environments.
"""

from __future__ import annotations

import abc
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import IntFlag, StrEnum
import math
import sys
import types
from typing import Any
from unittest.mock import AsyncMock


def install_stubs() -> None:
    """Install minimal stubs for probatio and homeassistant if unavailable."""
    if "probatio" not in sys.modules:
        try:
            import probatio  # noqa: F401
        except ImportError:
            _install_probatio_stub()

    if "homeassistant" not in sys.modules:
        try:
            import homeassistant  # noqa: F401
        except ImportError:
            _install_ha_stubs()


def _install_probatio_stub() -> None:
    mod = types.ModuleType("probatio")

    class Invalid(Exception):
        pass

    UNDEFINED = object()

    class _Marker:
        def __init__(self, schema: Any, default: Any = UNDEFINED, description: Any = None) -> None:
            self.schema = schema
            self.default = default
            self.description = description

        def __hash__(self) -> int:
            return hash(self.schema)

        def __eq__(self, other: object) -> bool:
            if isinstance(other, _Marker):
                return self.schema == other.schema
            return self.schema == other

    class Required(_Marker):
        pass

    class Optional(_Marker):
        pass

    class Schema:
        def __init__(self, schema: Any, **kwargs: Any) -> None:
            self.schema = schema

        def __call__(self, data: Any) -> Any:
            return data

    class All:
        def __init__(self, *validators: Any) -> None:
            self.validators = validators

        def __call__(self, val: Any) -> Any:
            for v in self.validators:
                val = v(val)
            return val

    class Coerce:
        def __init__(self, typ: type) -> None:
            self.typ = typ

        def __call__(self, val: Any) -> Any:
            return self.typ(val)

    class Range:
        def __init__(self, min: int | float | None = None, max: int | float | None = None) -> None:
            self.min = min
            self.max = max

        def __call__(self, val: Any) -> Any:
            if self.min is not None and val < self.min:
                raise Invalid(f"Value {val} < {self.min}")
            if self.max is not None and val > self.max:
                raise Invalid(f"Value {val} > {self.max}")
            return val

    class In:
        def __init__(self, container: Any) -> None:
            self.container = container

        def __call__(self, val: Any) -> Any:
            if val not in self.container:
                raise Invalid(f"{val} not in {self.container}")
            return val

    mod.Invalid = Invalid
    mod.UNDEFINED = UNDEFINED
    mod.Required = Required
    mod.Optional = Optional
    mod.Schema = Schema
    mod.All = All
    mod.Coerce = Coerce
    mod.Range = Range
    mod.In = In
    sys.modules["probatio"] = mod


def _make_pkg(name: str) -> types.ModuleType:
    mod = types.ModuleType(name)
    mod.__path__ = []
    sys.modules[name] = mod
    parts = name.split(".")
    if len(parts) > 1:
        parent = sys.modules.get(".".join(parts[:-1]))
        if parent is not None:
            setattr(parent, parts[-1], mod)
    return mod


def _install_ha_stubs() -> None:
    _make_pkg("homeassistant")
    _make_pkg("homeassistant.components")
    _make_pkg("homeassistant.helpers")
    _make_pkg("homeassistant.util")

    # homeassistant.const
    const = _make_pkg("homeassistant.const")
    const.CONF_DEVICE_ID = "device_id"
    const.CONF_NAME = "name"
    const.STATE_ON = "on"
    const.STATE_OFF = "off"
    const.STATE_UNAVAILABLE = "unavailable"
    const.STATE_UNKNOWN = "unknown"

    class Platform(StrEnum):
        FAN = "fan"
        LIGHT = "light"

    const.Platform = Platform

    # homeassistant.exceptions
    exc = _make_pkg("homeassistant.exceptions")

    class HomeAssistantError(Exception):
        def __init__(
            self,
            *args: Any,
            translation_domain: str | None = None,
            translation_key: str | None = None,
            translation_placeholders: dict[str, str] | None = None,
        ) -> None:
            super().__init__(*args or (translation_key or "",))
            self.translation_domain = translation_domain
            self.translation_key = translation_key
            self.translation_placeholders = translation_placeholders

    class ServiceValidationError(HomeAssistantError):
        pass

    class ConfigEntryError(HomeAssistantError):
        pass

    exc.HomeAssistantError = HomeAssistantError
    exc.ServiceValidationError = ServiceValidationError
    exc.ConfigEntryError = ConfigEntryError

    # homeassistant.core
    core = _make_pkg("homeassistant.core")

    class Context:
        def __init__(self, id: str = "ctx") -> None:
            self.id = id

    @dataclass
    class State:
        entity_id: str
        state: str
        attributes: dict[str, Any] = field(default_factory=dict)

        def as_dict(self) -> dict[str, Any]:
            return {
                "entity_id": self.entity_id,
                "state": self.state,
                "attributes": dict(self.attributes),
            }

    @dataclass
    class Event:
        event_type: str
        data: dict[str, Any]

    class ServiceCall:
        def __init__(
            self, domain: str, service: str, data: dict[str, Any], context: Context | None = None
        ) -> None:
            self.domain = domain
            self.service = service
            self.data = data
            self.context = context or Context()

    def callback(func: Callable[..., Any]) -> Callable[..., Any]:
        return func

    class HomeAssistant:
        pass

    core.CALLBACK_TYPE = Callable[[], None]
    core.Context = Context
    core.Event = Event
    core.EventStateChangedData = dict[str, Any]
    core.HomeAssistant = HomeAssistant
    core.ServiceCall = ServiceCall
    core.State = State
    core.callback = callback

    # homeassistant.helpers.config_validation
    cv = _make_pkg("homeassistant.helpers.config_validation")
    cv.config_entry_only_config_schema = lambda domain: (lambda config: config)

    # homeassistant.helpers.typing
    typing_mod = _make_pkg("homeassistant.helpers.typing")
    typing_mod.ConfigType = dict[str, Any]

    # homeassistant.config_entries
    ce = _make_pkg("homeassistant.config_entries")
    ce.SOURCE_RECONFIGURE = "reconfigure"
    ce.ConfigFlowResult = dict[str, Any]

    class ConfigEntryState(StrEnum):
        LOADED = "loaded"
        NOT_LOADED = "not_loaded"

    @dataclass
    class ConfigEntry:
        entry_id: str
        domain: str
        title: str
        data: dict[str, Any]
        unique_id: str | None = None
        state: ConfigEntryState = ConfigEntryState.LOADED
        runtime_data: Any = None

        def as_dict(self) -> dict[str, Any]:
            return {
                "entry_id": self.entry_id,
                "domain": self.domain,
                "title": self.title,
                "data": dict(self.data),
                "unique_id": self.unique_id,
            }

    class AbortFlow(Exception):
        def __init__(self, reason: str) -> None:
            super().__init__(reason)
            self.reason = reason

    class ConfigFlow:
        VERSION = 1
        source = "user"
        hass: Any = None
        _unique_id: str | None = None
        _reconfigure_entry: ConfigEntry | None = None

        def __init_subclass__(cls, domain: str | None = None, **kwargs: Any) -> None:
            super().__init_subclass__(**kwargs)
            cls.domain = domain

        async def async_set_unique_id(
            self, unique_id: str | None = None, *, raise_on_progress: bool = True
        ) -> None:
            self._unique_id = unique_id

        def _abort_if_unique_id_configured(self) -> None:
            if self._unique_id is None:
                return
            existing = self.hass.config_entries.async_entry_for_domain_unique_id(
                self.domain, self._unique_id
            )
            if existing is not None:
                raise AbortFlow("already_configured")

        def _get_reconfigure_entry(self) -> ConfigEntry:
            assert self._reconfigure_entry is not None
            return self._reconfigure_entry

        def async_show_form(
            self,
            *,
            step_id: str,
            data_schema: Any = None,
            errors: dict[str, str] | None = None,
            description_placeholders: dict[str, str] | None = None,
        ) -> dict[str, Any]:
            return {
                "type": "form",
                "step_id": step_id,
                "data_schema": data_schema,
                "errors": errors or {},
                "description_placeholders": description_placeholders,
            }

        def async_show_menu(
            self,
            *,
            step_id: str,
            menu_options: list[str],
            description_placeholders: dict[str, str] | None = None,
        ) -> dict[str, Any]:
            return {
                "type": "menu",
                "step_id": step_id,
                "menu_options": menu_options,
                "description_placeholders": description_placeholders,
            }

        def async_show_progress(
            self,
            *,
            step_id: str,
            progress_action: str,
            progress_task: Any = None,
        ) -> dict[str, Any]:
            return {
                "type": "progress",
                "step_id": step_id,
                "progress_action": progress_action,
                "progress_task": progress_task,
            }

        def async_show_progress_done(self, *, next_step_id: str) -> dict[str, Any]:
            return {"type": "progress_done", "next_step_id": next_step_id}

        def async_abort(
            self,
            *,
            reason: str,
            description_placeholders: dict[str, str] | None = None,
        ) -> dict[str, Any]:
            return {
                "type": "abort",
                "reason": reason,
                "description_placeholders": description_placeholders,
            }

        def async_create_entry(
            self, *, title: str, data: dict[str, Any]
        ) -> dict[str, Any]:
            return {
                "type": "create_entry",
                "title": title,
                "data": data,
                "unique_id": self._unique_id,
            }

        def async_update_reload_and_abort(
            self,
            entry: ConfigEntry,
            *,
            data: dict[str, Any] | None = None,
            data_updates: dict[str, Any] | None = None,
            unique_id: str | None = None,
        ) -> dict[str, Any]:
            if data is not None:
                entry.data = dict(data)
            elif data_updates is not None:
                entry.data = {**entry.data, **data_updates}
            if unique_id is not None:
                entry.unique_id = unique_id
            return {"type": "abort", "reason": "reconfigure_successful"}

    ce.AbortFlow = AbortFlow
    ce.ConfigEntry = ConfigEntry
    ce.ConfigEntryState = ConfigEntryState
    ce.ConfigFlow = ConfigFlow

    # homeassistant.helpers.device_registry
    dr = _make_pkg("homeassistant.helpers.device_registry")

    @dataclass
    class DeviceInfo:
        identifiers: set[tuple[str, str]]
        name: str | None = None
        manufacturer: str | None = None
        model: str | None = None
        serial_number: str | None = None

    @dataclass
    class DeviceEntry:
        id: str
        config_entries: set[str]

    class DeviceRegistry:
        def __init__(self) -> None:
            self._devices: dict[str, DeviceEntry] = {}

        def async_get(self, device_id: str) -> DeviceEntry | None:
            return self._devices.get(device_id)

        def register(self, device: DeviceEntry) -> None:
            self._devices[device.id] = device

    def dr_async_get(hass: Any) -> DeviceRegistry:
        return hass.device_registry

    dr.DeviceInfo = DeviceInfo
    dr.DeviceEntry = DeviceEntry
    dr.DeviceRegistry = DeviceRegistry
    dr.async_get = dr_async_get

    # homeassistant.helpers.entity_registry
    er = _make_pkg("homeassistant.helpers.entity_registry")

    @dataclass
    class RegistryEntry:
        entity_id: str
        unique_id: str
        id: str
        domain: str
        config_entry_id: str | None = None
        device_id: str | None = None

    class _EntitiesMap(dict):
        def get_entries_for_config_entry_id(self, config_entry_id: str) -> list[RegistryEntry]:
            return [e for e in self.values() if e.config_entry_id == config_entry_id]

    class EntityRegistry:
        def __init__(self) -> None:
            self.entities: _EntitiesMap = _EntitiesMap()

        def async_get(self, entity_id: str) -> RegistryEntry | None:
            return self.entities.get(entity_id)

        def async_remove(self, entity_id: str) -> None:
            self.entities.pop(entity_id, None)

        def register(self, entry: RegistryEntry) -> None:
            self.entities[entry.entity_id] = entry

    def er_async_get(hass: Any) -> EntityRegistry:
        return hass.entity_registry

    def er_async_entries_for_config_entry(
        registry: EntityRegistry, config_entry_id: str
    ) -> list[RegistryEntry]:
        return registry.entities.get_entries_for_config_entry_id(config_entry_id)

    er.RegistryEntry = RegistryEntry
    er.EntityRegistry = EntityRegistry
    er.async_get = er_async_get
    er.async_entries_for_config_entry = er_async_entries_for_config_entry

    # homeassistant.helpers.entity_platform
    ep = _make_pkg("homeassistant.helpers.entity_platform")
    ep.AddConfigEntryEntitiesCallback = Callable[[list[Any]], None]

    # homeassistant.helpers.event
    ev = _make_pkg("homeassistant.helpers.event")

    def async_track_state_change_event(
        hass: Any, entity_ids: list[str], action: Callable[[Any], None]
    ) -> Callable[[], None]:
        return hass.track_state_change(entity_ids, action)

    ev.async_track_state_change_event = async_track_state_change_event

    # homeassistant.helpers.restore_state
    rs = _make_pkg("homeassistant.helpers.restore_state")

    class RestoreEntity:
        _last_state: State | None = None

        async def async_get_last_state(self) -> State | None:
            return self._last_state

    rs.RestoreEntity = RestoreEntity

    # homeassistant.helpers.selector
    sel = _make_pkg("homeassistant.helpers.selector")

    class SelectSelectorMode(StrEnum):
        DROPDOWN = "dropdown"
        LIST = "list"

    class _BaseSel:
        def __init__(self, config: Any = None) -> None:
            self.config = config

    sel.SelectSelectorMode = SelectSelectorMode
    sel.EntitySelectorConfig = lambda **kw: kw
    sel.EntitySelector = _BaseSel
    sel.SelectSelectorConfig = lambda **kw: kw
    sel.SelectSelector = _BaseSel
    sel.TextSelector = _BaseSel
    sel.BooleanSelector = _BaseSel

    # homeassistant.util.percentage
    pct = _make_pkg("homeassistant.util.percentage")

    def ranged_value_to_percentage(
        low_high_range: tuple[float, float], value: float
    ) -> int:
        offset = low_high_range[0] - 1
        return int((value - offset) * 100 // (low_high_range[1] - offset))

    def percentage_to_ranged_value(
        low_high_range: tuple[float, float], percentage: int
    ) -> float:
        offset = low_high_range[0] - 1
        return (low_high_range[1] - offset) * percentage / 100 + offset

    pct.ranged_value_to_percentage = ranged_value_to_percentage
    pct.percentage_to_ranged_value = percentage_to_ranged_value

    # homeassistant.components.diagnostics
    diag = _make_pkg("homeassistant.components.diagnostics")
    diag.entity_entry_as_dict = lambda e: {
        "entity_id": e.entity_id,
        "unique_id": e.unique_id,
    }

    # homeassistant.components.fan
    fan = _make_pkg("homeassistant.components.fan")
    fan.ATTR_DIRECTION = "direction"
    fan.ATTR_PERCENTAGE = "percentage"
    fan.DIRECTION_FORWARD = "forward"
    fan.DIRECTION_REVERSE = "reverse"

    class FanEntityFeature(IntFlag):
        SET_SPEED = 1
        OSCILLATE = 2
        DIRECTION = 4
        PRESET_MODE = 8
        TURN_OFF = 16
        TURN_ON = 32

    class FanEntity:
        hass: Any = None
        entity_id: str = "fan.test"
        _context: Any = None
        _attr_available: bool = True
        _attr_unique_id: str | None = None
        _attr_name: str | None = None
        _attr_speed_count: int = 100
        _attr_supported_features: FanEntityFeature = FanEntityFeature(0)
        _on_remove_callbacks: list[Callable[[], None]]

        @property
        def available(self) -> bool:
            return self._attr_available

        @property
        def unique_id(self) -> str | None:
            return self._attr_unique_id

        @property
        def percentage_step(self) -> float:
            return 100 / self._attr_speed_count

        async def async_added_to_hass(self) -> None:
            self._on_remove_callbacks = []

        def async_on_remove(self, func: Callable[[], None]) -> None:
            if not hasattr(self, "_on_remove_callbacks"):
                self._on_remove_callbacks = []
            self._on_remove_callbacks.append(func)

        def async_write_ha_state(self) -> None:
            if hasattr(self, "_state_writes"):
                self._state_writes += 1
            else:
                self._state_writes = 1

    fan.FanEntityFeature = FanEntityFeature
    fan.FanEntity = FanEntity

    # homeassistant.components.light
    light = _make_pkg("homeassistant.components.light")

    class ColorMode(StrEnum):
        ONOFF = "onoff"

    class LightEntity:
        hass: Any = None
        entity_id: str = "light.test"
        _context: Any = None
        _attr_available: bool = True
        _attr_unique_id: str | None = None
        _attr_is_on: bool | None = None
        _on_remove_callbacks: list[Callable[[], None]]

        @property
        def available(self) -> bool:
            return self._attr_available

        @property
        def unique_id(self) -> str | None:
            return self._attr_unique_id

        @property
        def is_on(self) -> bool | None:
            return self._attr_is_on

        async def async_added_to_hass(self) -> None:
            self._on_remove_callbacks = []

        def async_on_remove(self, func: Callable[[], None]) -> None:
            if not hasattr(self, "_on_remove_callbacks"):
                self._on_remove_callbacks = []
            self._on_remove_callbacks.append(func)

        def async_write_ha_state(self) -> None:
            if hasattr(self, "_state_writes"):
                self._state_writes += 1
            else:
                self._state_writes = 1

    light.ColorMode = ColorMode
    light.LightEntity = LightEntity

    # homeassistant.components.radio_frequency
    rf = _make_pkg("homeassistant.components.radio_frequency")

    class ModulationType(StrEnum):
        OOK = "OOK"

    class RadioFrequencyCommand(abc.ABC):
        def __init__(
            self,
            *,
            frequency: int,
            modulation: ModulationType,
            repeat_count: int = 0,
            symbol_rate: int | None = None,
            output_power: float | None = None,
        ) -> None:
            self.frequency = frequency
            self.modulation = modulation
            self.repeat_count = repeat_count
            self.symbol_rate = symbol_rate
            self.output_power = output_power

        @abc.abstractmethod
        def get_raw_timings(self) -> list[int]:
            ...

    @dataclass(frozen=True, slots=True)
    class RadioFrequencyReceivedSignal:
        timings: list[int]
        frequency: int | None = None
        modulation: ModulationType = ModulationType.OOK

    class RadioFrequencyTransmitterConsumerEntity:
        hass: Any = None
        _rf_transmitter_entity_id: str = ""
        _attr_available: bool = True

        @property
        def available(self) -> bool:
            return self._attr_available

        async def async_added_to_hass(self) -> None:
            await super().async_added_to_hass()

        async def _send_command(self, command: RadioFrequencyCommand) -> None:
            await rf.async_send_command(
                self.hass, self._rf_transmitter_entity_id, command
            )

    def async_get_transmitters(
        hass: Any, frequency: int, modulation: ModulationType
    ) -> list[str]:
        return hass.rf_get_transmitters(frequency, modulation)

    def async_get_receivers(
        hass: Any, frequency: int, modulation: ModulationType
    ) -> list[str]:
        return hass.rf_get_receivers(frequency, modulation)

    async def async_send_command(
        hass: Any,
        entity_id_or_uuid: str,
        command: RadioFrequencyCommand,
        context: Any = None,
    ) -> None:
        await hass.rf_send_command(entity_id_or_uuid, command, context)

    def async_subscribe_receiver(
        hass: Any,
        entity_id_or_uuid: str,
        signal_callback: Callable[[RadioFrequencyReceivedSignal], Any],
    ) -> Callable[[], None]:
        return hass.rf_subscribe_receiver(entity_id_or_uuid, signal_callback)

    rf.ModulationType = ModulationType
    rf.RadioFrequencyCommand = RadioFrequencyCommand
    rf.RadioFrequencyReceivedSignal = RadioFrequencyReceivedSignal
    rf.RadioFrequencyTransmitterConsumerEntity = RadioFrequencyTransmitterConsumerEntity
    rf.async_get_transmitters = async_get_transmitters
    rf.async_get_receivers = async_get_receivers
    rf.async_send_command = async_send_command
    rf.async_subscribe_receiver = async_subscribe_receiver

    # Make sure math is referenced cleanly if needed
    _ = math


class FakeHass:
    """Minimal fake HomeAssistant runtime for controller, entity, and flow tests."""

    def __init__(self, loop: Any) -> None:
        import homeassistant.config_entries as ce
        import homeassistant.helpers.device_registry as dr
        import homeassistant.helpers.entity_registry as er

        self.loop = loop
        self.device_registry = dr.DeviceRegistry()
        self.entity_registry = er.EntityRegistry()
        self._states: dict[str, Any] = {}
        self._state_listeners: dict[str, list[Callable[[Any], None]]] = {}
        self._rx_callbacks: dict[str, list[Callable[[Any], Any]]] = {}
        self._transmitters: list[tuple[str, tuple[int, int]]] = []
        self._receivers: list[tuple[str, tuple[int, int]]] = []
        self.sent_commands: list[tuple[str, Any, Any]] = []
        self.send_error: Exception | None = None
        self.services = _FakeServices()
        self.config_entries = _FakeConfigEntries(ce)
        self.states = _FakeStateMachine(self)

    def set_state(self, entity_id: str, state: str, attributes: dict[str, Any] | None = None) -> None:
        import homeassistant.core as core

        old = self._states.get(entity_id)
        new = core.State(entity_id=entity_id, state=state, attributes=attributes or {})
        self._states[entity_id] = new
        event = core.Event("state_changed", {"entity_id": entity_id, "old_state": old, "new_state": new})
        for cb in list(self._state_listeners.get(entity_id, [])):
            cb(event)

    def track_state_change(
        self, entity_ids: list[str], action: Callable[[Any], None]
    ) -> Callable[[], None]:
        for eid in entity_ids:
            self._state_listeners.setdefault(eid, []).append(action)

        def unsub() -> None:
            for eid in entity_ids:
                listeners = self._state_listeners.get(eid, [])
                if action in listeners:
                    listeners.remove(action)

        return unsub

    def add_transmitter(self, entity_id: str, freq_range: tuple[int, int] = (303_875_000, 303_875_000), device_id: str = "dev_rf") -> None:
        import homeassistant.helpers.entity_registry as er

        self._transmitters.append((entity_id, freq_range))
        self.entity_registry.register(
            er.RegistryEntry(
                entity_id=entity_id,
                unique_id=f"uid_{entity_id}",
                id=f"uuid_{entity_id}",
                domain="radio_frequency",
                device_id=device_id,
            )
        )
        self.set_state(entity_id, "unknown", {"device_class": "transmitter"})

    def add_receiver(self, entity_id: str, freq_range: tuple[int, int] = (303_875_000, 303_875_000), device_id: str = "dev_rf", state: str = "unknown") -> None:
        import homeassistant.helpers.entity_registry as er

        self._receivers.append((entity_id, freq_range))
        self.entity_registry.register(
            er.RegistryEntry(
                entity_id=entity_id,
                unique_id=f"uid_{entity_id}",
                id=f"uuid_{entity_id}",
                domain="radio_frequency",
                device_id=device_id,
            )
        )
        self.set_state(entity_id, state, {"device_class": "receiver"})

    def rf_get_transmitters(self, frequency: int, modulation: Any) -> list[str]:
        from homeassistant.exceptions import HomeAssistantError

        if not self._transmitters:
            raise HomeAssistantError(translation_key="no_transmitters")
        return [eid for eid, (lo, hi) in self._transmitters if lo <= frequency <= hi]

    def rf_get_receivers(self, frequency: int, modulation: Any) -> list[str]:
        from homeassistant.exceptions import HomeAssistantError

        if not self._receivers:
            raise HomeAssistantError(translation_key="no_receivers")
        return [eid for eid, (lo, hi) in self._receivers if lo <= frequency <= hi]

    async def rf_send_command(self, entity_id: str, command: Any, context: Any) -> None:
        if self.send_error is not None:
            raise self.send_error
        self.sent_commands.append((entity_id, command, context))

    def rf_subscribe_receiver(
        self, entity_id: str, signal_callback: Callable[[Any], Any]
    ) -> Callable[[], None]:
        from homeassistant.exceptions import HomeAssistantError

        if not any(eid == entity_id for eid, _ in self._receivers):
            raise HomeAssistantError(translation_key="receiver_not_found")
        self._rx_callbacks.setdefault(entity_id, []).append(signal_callback)

        def unsub() -> None:
            cbs = self._rx_callbacks.get(entity_id, [])
            if signal_callback in cbs:
                cbs.remove(signal_callback)

        return unsub

    def emit_rf_signal(self, entity_id: str, timings: list[int]) -> list[Any]:
        from homeassistant.components.radio_frequency import (
            RadioFrequencyReceivedSignal,
        )

        signal = RadioFrequencyReceivedSignal(timings=timings)
        return [cb(signal) for cb in list(self._rx_callbacks.get(entity_id, []))]

    def async_create_task(self, coro: Any) -> Any:
        return self.loop.create_task(coro)


class _FakeStateMachine:
    def __init__(self, hass: FakeHass) -> None:
        self._hass = hass

    def get(self, entity_id: str) -> Any:
        return self._hass._states.get(entity_id)


class _FakeServices:
    def __init__(self) -> None:
        self.handlers: dict[tuple[str, str], tuple[Callable[..., Any], Any]] = {}

    def async_register(
        self, domain: str, service: str, handler: Callable[..., Any], schema: Any = None
    ) -> None:
        self.handlers[(domain, service)] = (handler, schema)

    async def async_call(self, domain: str, service: str, data: dict[str, Any]) -> None:
        import homeassistant.core as core

        handler, schema = self.handlers[(domain, service)]
        validated = schema(data) if schema else data
        await handler(core.ServiceCall(domain, service, validated))


class _FakeConfigEntries:
    def __init__(self, ce_mod: Any) -> None:
        self._entries: dict[str, Any] = {}
        self.async_forward_entry_setups = AsyncMock(return_value=True)
        self.async_unload_platforms = AsyncMock(return_value=True)

    def add(self, entry: Any) -> None:
        self._entries[entry.entry_id] = entry

    def async_get_entry(self, entry_id: str) -> Any:
        return self._entries.get(entry_id)

    def async_entry_for_domain_unique_id(self, domain: str, unique_id: str) -> Any:
        for entry in self._entries.values():
            if entry.domain == domain and entry.unique_id == unique_id:
                return entry
        return None
