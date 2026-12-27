"""
Sensor entities fed by readings from the Go add-on.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import ATTR_FRIENDLY_NAME
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, State, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.helpers.restore_state import ExtraStoredData, RestoreEntity
from homeassistant.util import dt as dt_util

from . import RtlamrConfigEntry, RtlamrData
from .const import DOMAIN, signal_connection, signal_new_sensor, signal_update

_LOGGER = logging.getLogger(__name__)

ATTR_LAST_SEEN = "last_seen"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RtlamrConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up sensor entities for this entry."""
    known: set[str] = set()

    @callback
    def add_sensor(meter_id: str, name: str | None = None) -> None:
        if meter_id in known:
            return
        known.add(meter_id)
        _LOGGER.debug("Adding sensor for meter %s", meter_id)
        async_add_entities([RtlamrSensor(entry, meter_id, name)])

    # Meters transmit rarely, so bring back the known ones without waiting
    prefix = f"{DOMAIN}_"
    for registered in er.async_entries_for_config_entry(
        er.async_get(hass), entry.entry_id
    ):
        if registered.unique_id.startswith(prefix):
            add_sensor(
                registered.unique_id.removeprefix(prefix), registered.original_name
            )

    entry.async_on_unload(
        async_dispatcher_connect(hass, signal_new_sensor(entry.entry_id), add_sensor)
    )


def _sensor_name(meter_id: str, message: dict[str, Any]) -> str:
    """Return the name for a meter, from its name in the add-on's options."""
    meter_name = str(message["attributes"].get("meter_name") or "Unknown")
    return f"{meter_name.title()} Meter ({meter_id})"


def _message_from_state(meter_id: str, state: State) -> dict[str, Any] | None:
    """Rebuild a message from a state that a version before 1.1.0 stored."""
    try:
        reading = float(state.state)
    except ValueError:  # unknown or unavailable
        return None
    attributes = dict(state.attributes)
    attributes.pop(ATTR_FRIENDLY_NAME, None)
    return {
        "meter_id": meter_id,
        "reading": reading,
        "last_seen": attributes.pop(ATTR_LAST_SEEN, None),
        "attributes": attributes,
    }


class StoredMessage(ExtraStoredData):
    """The latest message of a meter, kept over a restart."""

    def __init__(self, message: dict[str, Any] | None) -> None:
        self.message = message

    def as_dict(self) -> dict[str, Any]:
        """Return the data to store."""
        return {"message": self.message}


class RtlamrSensor(RestoreEntity, SensorEntity):
    """Represents a meter reading as a sensor."""

    _attr_should_poll = False
    _attr_has_entity_name = False

    def __init__(
        self, entry: RtlamrConfigEntry, meter_id: str, name: str | None
    ) -> None:
        self._entry_id = entry.entry_id
        self._data: RtlamrData = entry.runtime_data
        self._meter_id = meter_id
        self._message: dict[str, Any] | None = None
        self._expired = False
        self._cancel_expiry: CALLBACK_TYPE | None = None

        if message := self._data.readings.get(meter_id):
            name = _sensor_name(meter_id, message)
        self._attr_name = name or f"Meter ({meter_id})"
        self._attr_unique_id = f"{DOMAIN}_{meter_id}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, meter_id)},
            name=self._attr_name,
            manufacturer="RTLAMR",
            model="Meter",
        )

    async def async_added_to_hass(self) -> None:
        """Restore the previous reading and subscribe to updates."""
        await super().async_added_to_hass()

        message = self._data.readings.get(self._meter_id)
        if message is None:
            message = await self._async_restore()
        if message is not None:
            self._apply(message)

        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, signal_update(self._entry_id), self._handle_update
            )
        )
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                signal_connection(self._entry_id),
                self.async_write_ha_state,
            )
        )
        self.async_on_remove(self._stop_expiry)

    async def _async_restore(self) -> dict[str, Any] | None:
        """Return the message from before the restart."""
        if (extra := await self.async_get_last_extra_data()) is not None:
            if message := extra.as_dict().get("message"):
                return message
        if (state := await self.async_get_last_state()) is not None:
            return _message_from_state(self._meter_id, state)
        return None

    @property
    def extra_restore_state_data(self) -> ExtraStoredData:
        """Return the message to restore after a restart."""
        return StoredMessage(self._message)

    @property
    def available(self) -> bool:
        """Return whether the add-on is connected and the reading is recent."""
        return self._data.connected and self._message is not None and not self._expired

    @callback
    def _handle_update(self, meter_id: str) -> None:
        if meter_id == self._meter_id:
            self._apply(self._data.readings[meter_id])
            self.async_write_ha_state()

    def _apply(self, message: dict[str, Any]) -> None:
        """Take over the reading and the meter's options from a message."""
        attributes = message["attributes"]
        self._message = message
        self._attr_name = _sensor_name(self._meter_id, message)
        self._attr_native_value = message["reading"]
        self._attr_native_unit_of_measurement = attributes.get("unit_of_measurement")
        self._attr_force_update = bool(attributes.get("force_update"))

        try:
            self._attr_device_class = SensorDeviceClass(attributes.get("device_class"))
        except ValueError:  # not set, or "none"
            self._attr_device_class = None
        try:
            self._attr_state_class = SensorStateClass(attributes.get("state_class"))
        except ValueError:
            self._attr_state_class = None

        self._attr_extra_state_attributes = dict(attributes)
        if last_seen := message.get("last_seen"):
            self._attr_extra_state_attributes[ATTR_LAST_SEEN] = last_seen

        self._schedule_expiry(message)

    def _schedule_expiry(self, message: dict[str, Any]) -> None:
        """Make the sensor unavailable expire_after seconds after the reading."""
        self._stop_expiry()
        self._expired = False
        expire_after = message["attributes"].get("expire_after")
        if not expire_after or expire_after < 0:
            return

        now = dt_util.utcnow()
        seen = dt_util.parse_datetime(message.get("last_seen") or "") or now
        expires = dt_util.as_utc(seen) + timedelta(seconds=expire_after)
        if expires <= now:
            self._expired = True
            return
        self._cancel_expiry = async_track_point_in_utc_time(
            self.hass, self._handle_expiry, expires
        )

    @callback
    def _handle_expiry(self, _now: datetime) -> None:
        self._cancel_expiry = None
        self._expired = True
        self.async_write_ha_state()

    @callback
    def _stop_expiry(self) -> None:
        if self._cancel_expiry:
            self._cancel_expiry()
            self._cancel_expiry = None
