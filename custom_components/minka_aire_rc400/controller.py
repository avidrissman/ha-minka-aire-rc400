"""Runtime controller for a single Minka Aire RC400 ceiling fan."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import logging
import time
from typing import TYPE_CHECKING

from homeassistant.components.radio_frequency import (
    RadioFrequencyReceivedSignal,
    async_send_command,
    async_subscribe_receiver,
)
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import (
    CALLBACK_TYPE,
    Context,
    Event,
    EventStateChangedData,
    HomeAssistant,
    callback,
)
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_state_change_event

from .const import (
    CONF_DIMMER_MODE,
    CONF_DIP_CODE,
    CONF_LIGHT_MODE,
    CONF_RECEIVER,
    CONF_TRANSMITTER,
    DEFAULT_COMMAND_REPEATS,
    DEFAULT_DIMMER_MODE,
    DEFAULT_LIGHT_MODE,
    DEFAULT_RELEASE_REPEATS,
    FRAME_PERIOD_S,
    RX_BURST_IDLE_TIMEOUT_S,
    TX_ECHO_SUPPRESS_MARGIN_S,
    TX_PACING_MARGIN_S,
    LightMode,
)
from .protocol import (
    RC400CommandCode,
    RC400RFCommand,
    RC400RxBurstTracker,
    RC400RxEvent,
    decode_timings,
    format_dip_code,
    parse_dip_code,
)

if TYPE_CHECKING:
    from . import MinkaAireConfigEntry

_LOGGER = logging.getLogger(__name__)


class MinkaAireFanController:
    """Coordinates RF TX serialization and passive RX sync for one fan."""

    def __init__(self, hass: HomeAssistant, entry: MinkaAireConfigEntry) -> None:
        """Initialize the fan controller from a config entry."""
        self.hass = hass
        self.entry = entry
        self.transmitter_entity_id: str = entry.data[CONF_TRANSMITTER]
        receiver = entry.data.get(CONF_RECEIVER)
        self.receiver_entity_id: str | None = receiver or None
        self.dip_code: int = parse_dip_code(entry.data[CONF_DIP_CODE])
        self.dimmer_mode: bool = bool(
            entry.data.get(CONF_DIMMER_MODE, DEFAULT_DIMMER_MODE)
        )
        self.light_mode: LightMode = LightMode(
            entry.data.get(CONF_LIGHT_MODE, DEFAULT_LIGHT_MODE)
        )

        self._tx_lock = asyncio.Lock()
        self._tx_suppress_until: float = 0.0
        self._burst_tracker = RC400RxBurstTracker()
        self._idle_timer: asyncio.TimerHandle | None = None

        self._rx_listeners: set[Callable[[RC400RxEvent], None]] = set()
        self._sync_fan_callback: Callable[[int | None, str | None], None] | None = None
        self._sync_light_callbacks: dict[str, Callable[[bool], None]] = {}

        self._unsub_receiver: CALLBACK_TYPE | None = None
        self._unsub_receiver_state: CALLBACK_TYPE | None = None

    @property
    def dip_str(self) -> str:
        """Return the 5-bit binary string representation of the DIP address."""
        return format_dip_code(self.dip_code)

    @property
    def receiver_subscribed(self) -> bool:
        """Return True if currently subscribed to the configured RF receiver."""
        return self._unsub_receiver is not None

    @callback
    def async_start(self) -> None:
        """Start listening for passive RF receiver signals if configured."""
        if not self.receiver_entity_id:
            return

        self._unsub_receiver_state = async_track_state_change_event(
            self.hass,
            [self.receiver_entity_id],
            self._async_receiver_state_changed,
        )
        self._async_try_subscribe_receiver()

    @callback
    def async_stop(self) -> None:
        """Stop all subscriptions and cancel pending timers."""
        self._cancel_idle_timer()
        self._async_unsubscribe_receiver()
        if self._unsub_receiver_state is not None:
            self._unsub_receiver_state()
            self._unsub_receiver_state = None
        self._burst_tracker.reset()

    @callback
    def async_add_rx_listener(
        self, listener: Callable[[RC400RxEvent], None]
    ) -> CALLBACK_TYPE:
        """Register an entity listener for deduplicated physical remote events."""
        self._rx_listeners.add(listener)

        @callback
        def remove() -> None:
            self._rx_listeners.discard(listener)

        return remove

    @callback
    def register_fan_sync(
        self, sync_cb: Callable[[int | None, str | None], None]
    ) -> CALLBACK_TYPE:
        """Register the fan entity's optimistic state sync handler."""
        self._sync_fan_callback = sync_cb

        @callback
        def remove() -> None:
            if self._sync_fan_callback is sync_cb:
                self._sync_fan_callback = None

        return remove

    @callback
    def register_light_sync(
        self, key: str, sync_cb: Callable[[bool], None]
    ) -> CALLBACK_TYPE:
        """Register a light entity's optimistic state sync handler."""
        self._sync_light_callbacks[key] = sync_cb

        @callback
        def remove() -> None:
            if self._sync_light_callbacks.get(key) is sync_cb:
                self._sync_light_callbacks.pop(key, None)

        return remove

    @callback
    def async_sync_state(
        self,
        *,
        fan_speed: int | None = None,
        direction: str | None = None,
        light_on: bool | None = None,
        downlight_on: bool | None = None,
        uplight_on: bool | None = None,
    ) -> None:
        """Update HA's tracked state without transmitting any RF signal."""
        if (fan_speed is not None or direction is not None) and self._sync_fan_callback:
            self._sync_fan_callback(fan_speed, direction)

        if self.light_mode == LightMode.SINGLE:
            target = light_on if light_on is not None else downlight_on
            if target is not None and (cb := self._sync_light_callbacks.get("light")):
                cb(target)
        elif self.light_mode == LightMode.DUAL:
            if downlight_on is not None and (
                cb := self._sync_light_callbacks.get("downlight")
            ):
                cb(downlight_on)
            elif light_on is not None and (
                cb := self._sync_light_callbacks.get("downlight")
            ):
                cb(light_on)
            if uplight_on is not None and (
                cb := self._sync_light_callbacks.get("uplight")
            ):
                cb(uplight_on)

    async def async_send_button(
        self,
        command: RC400CommandCode,
        *,
        context: Context | None = None,
        command_repeats: int = DEFAULT_COMMAND_REPEATS,
        release_repeats: int = DEFAULT_RELEASE_REPEATS,
        dimmer_mode: bool | None = None,
    ) -> None:
        """Transmit an RC400 command burst with serialization and echo suppression."""
        rf_command = RC400RFCommand(
            dip_code=self.dip_code,
            dimmer_mode=self.dimmer_mode if dimmer_mode is None else dimmer_mode,
            command=command,
            command_repeats=command_repeats,
            release_repeats=release_repeats,
        )
        tx_duration = rf_command.duration_seconds

        async with self._tx_lock:
            now = time.monotonic()
            self._tx_suppress_until = max(
                self._tx_suppress_until,
                now + tx_duration + TX_ECHO_SUPPRESS_MARGIN_S,
            )
            await async_send_command(
                self.hass,
                self.transmitter_entity_id,
                rf_command,
                context=context,
            )
            # ESPHome's transmit API returns as soon as the packet is queued;
            # pace subsequent commands and keep RX echo suppression active
            # while the burst is physically on the air.
            after_queue = time.monotonic()
            self._tx_suppress_until = max(
                self._tx_suppress_until,
                after_queue + tx_duration + TX_ECHO_SUPPRESS_MARGIN_S,
            )
            await asyncio.sleep(tx_duration + TX_PACING_MARGIN_S)

    async def async_hold_light(
        self,
        *,
        light: str = "downlight",
        duration_ms: int = 1000,
        context: Context | None = None,
    ) -> None:
        """Send a sustained light-button hold burst (for hold-to-dim ramping)."""
        command = (
            RC400CommandCode.TOP_LIGHT
            if light == "uplight" and self.light_mode == LightMode.DUAL
            else RC400CommandCode.BOTTOM_LIGHT
        )
        repeats = max(
            DEFAULT_COMMAND_REPEATS,
            round((duration_ms / 1000.0) / FRAME_PERIOD_S),
        )
        await self.async_send_button(
            command,
            context=context,
            command_repeats=repeats,
            release_repeats=DEFAULT_RELEASE_REPEATS,
            dimmer_mode=True,
        )
        # Holding the light button ramps brightness with the light on.
        if self.light_mode == LightMode.SINGLE:
            if cb := self._sync_light_callbacks.get("light"):
                cb(True)
        elif self.light_mode == LightMode.DUAL:
            key = "uplight" if light == "uplight" else "downlight"
            if cb := self._sync_light_callbacks.get(key):
                cb(True)

    @callback
    def _async_receiver_state_changed(
        self, event: Event[EventStateChangedData]
    ) -> None:
        """Maintain RF receiver subscription across availability transitions."""
        new_state = event.data["new_state"]
        available = new_state is not None and new_state.state != STATE_UNAVAILABLE
        if available:
            self._async_try_subscribe_receiver()
        else:
            self._async_unsubscribe_receiver()

    @callback
    def _async_try_subscribe_receiver(self) -> None:
        """Subscribe to the configured RF receiver if available."""
        if not self.receiver_entity_id or self._unsub_receiver is not None:
            return
        state = self.hass.states.get(self.receiver_entity_id)
        if state is None or state.state == STATE_UNAVAILABLE:
            return
        try:
            self._unsub_receiver = async_subscribe_receiver(
                self.hass,
                self.receiver_entity_id,
                self._handle_rf_signal,
            )
            _LOGGER.debug(
                "Subscribed to RF receiver %s for fan DIP %s",
                self.receiver_entity_id,
                self.dip_str,
            )
        except HomeAssistantError:
            _LOGGER.debug(
                "RF receiver %s not yet registered; will subscribe when available",
                self.receiver_entity_id,
            )

    @callback
    def _async_unsubscribe_receiver(self) -> None:
        """Unsubscribe from the RF receiver."""
        if self._unsub_receiver is not None:
            self._unsub_receiver()
            self._unsub_receiver = None

    @callback
    def _handle_rf_signal(self, signal: RadioFrequencyReceivedSignal) -> bool:
        """Handle a raw RF capture from the paired RF receiver.

        Returns True if the capture contained at least one valid RC400 frame
        matching this fan's 5-bit DIP address (required by HA 2027.1+ and
        harmlessly ignored by HA 2026.11/2026.12).
        """
        frames = decode_timings(signal.timings)
        matching = [frame for frame in frames if frame.dip_code == self.dip_code]
        if not matching:
            return False

        now = time.monotonic()
        if now < self._tx_suppress_until:
            _LOGGER.debug(
                "Ignoring self-transmitted RC400 frame(s) for DIP %s",
                self.dip_str,
            )
            return True

        events: list[RC400RxEvent] = []
        for frame in matching:
            events.extend(self._burst_tracker.process_frame(frame, now))

        if self._burst_tracker.has_pending_light:
            self._reschedule_idle_timer()
        else:
            self._cancel_idle_timer()

        self._dispatch_events(events)
        return True

    @callback
    def _reschedule_idle_timer(self) -> None:
        """Schedule (or push back) the burst idle flush timer."""
        self._cancel_idle_timer()
        self._idle_timer = self.hass.loop.call_later(
            RX_BURST_IDLE_TIMEOUT_S,
            self._on_idle_timeout,
        )

    @callback
    def _cancel_idle_timer(self) -> None:
        """Cancel any pending burst idle flush timer."""
        if self._idle_timer is not None:
            self._idle_timer.cancel()
            self._idle_timer = None

    @callback
    def _on_idle_timeout(self) -> None:
        """Flush a pending dimmer-mode light burst if no RELEASE frame arrived."""
        self._idle_timer = None
        events = self._burst_tracker.flush(time.monotonic())
        self._dispatch_events(events)

    @callback
    def _dispatch_events(self, events: list[RC400RxEvent]) -> None:
        """Deliver deduplicated RC400 RX events to registered entity listeners."""
        for event in events:
            _LOGGER.debug(
                "RC400 RX event for DIP %s: %s (%s, dimmer=%s)",
                self.dip_str,
                event.command.name,
                event.event_type,
                event.dimmer_mode,
            )
            for listener in tuple(self._rx_listeners):
                try:
                    listener(event)
                except Exception:
                    _LOGGER.exception(
                        "Error dispatching RC400 RX event %s for DIP %s",
                        event,
                        self.dip_str,
                    )
