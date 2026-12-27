"""Readings from the add-on and from ESPHome boards, combined for each meter."""

from __future__ import annotations

import json
import logging
import math
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.util import dt as dt_util

_LOGGER = logging.getLogger(__name__)

# What describes the meter in a board's event. The add-on's options win over it.
BOARD_OPTIONS = ("meter_name", "protocol", "device_class", "unit_of_measurement")

# The meter's flags in a board's event, by protocol
BOARD_FLAGS = {
    "r900": ("Leak", "LeakNow", "BackFlow"),
    "scm": ("TamperPhy", "TamperEnc"),
}


def _parse_number(value: Any) -> float | None:
    """Return a reading as a number, or None if it is not one."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _message(
    data: Mapping[str, Any], attributes: dict[str, Any], last_seen: str | None
) -> dict[str, Any] | None:
    """Return the message with a meter's reading, or None if it has none."""
    meter_id = data.get("meter_id") or data.get("id")
    if meter_id is None or data.get("reading") is None:
        _LOGGER.debug("Message missing meter_id or reading: %s", data)
        return None

    # Never replace a bad reading with a number: a meter that seems to drop to 0
    # counts as consumption when it is back.
    reading = _parse_number(data["reading"])
    if reading is None:
        _LOGGER.warning(
            "Ignoring reading of meter %s, which is not a number: %r",
            meter_id,
            data["reading"],
        )
        return None

    return {
        "meter_id": str(meter_id),
        "reading": reading,
        "attributes": attributes,
        "last_seen": last_seen,
        "received": dt_util.utcnow().isoformat(),
    }


def parse_message(payload: str) -> dict[str, Any] | None:
    """Parse a WebSocket message of the add-on."""
    try:
        data = json.loads(payload)
    except json.JSONDecodeError:
        _LOGGER.debug("Ignoring non-JSON payload: %s", payload[:100])
        return None

    if not isinstance(data, dict):
        return None
    return _message(
        data,
        data.get("attributes") or {},
        data.get("lastseen") or data.get("last_seen"),
    )


def parse_event(data: Mapping[str, Any]) -> dict[str, Any] | None:
    """Parse an event of an ESPHome board, in which all values are text."""
    attributes: dict[str, Any] = {
        name: data[name] for name in BOARD_OPTIONS if data.get(name)
    }
    attributes["state_class"] = "total_increasing"
    for name in BOARD_FLAGS.get(str(data.get("protocol")), ()):
        if (flag := _parse_number(data.get(name))) is not None:
            attributes[name] = int(flag)
    attributes["receiver"] = data.get("receiver") or "ESPHome"
    # The board sends a reading at once. Whole seconds, like the add-on.
    return _message(data, attributes, dt_util.now().isoformat(timespec="seconds"))


def seen(message: dict[str, Any]) -> datetime:
    """Return when the meter sent the message, in whole seconds like "last_seen"."""
    for key in ("last_seen", "received"):
        if parsed := dt_util.parse_datetime(message.get(key) or ""):
            return dt_util.as_utc(parsed).replace(microsecond=0)
    return dt_util.utcnow().replace(microsecond=0)


@dataclass
class Meter:
    """The latest message of a meter from the add-on and from a board."""

    addon: dict[str, Any] | None = None
    board: dict[str, Any] | None = None
    # Whether a message came since the start; otherwise they are restored ones
    live: bool = False
    # Whether the log already has a warning about the board's unit
    warned: bool = False

    @property
    def units_differ(self) -> bool:
        """Return whether the add-on and the board disagree on the unit."""
        if self.addon is None or self.board is None:
            return False
        key = "unit_of_measurement"
        return self.addon["attributes"].get(key) != self.board["attributes"].get(key)

    def latest(self, addon_wins: bool) -> dict[str, Any] | None:
        """Return the newest reading, with the options from the add-on if it has any.

        What arrives last is not always the newest: the add-on holds readings back,
        and sends its last ones again after each connect. If the units differ, only one
        side counts, because the sensor would jump between two values.
        """
        if self.addon is None or self.board is None:
            return self.addon or self.board
        if self.units_differ:
            return self.addon if addon_wins else self.board
        if seen(self.addon) > seen(self.board):
            return self.addon
        own = {
            name: value
            for name, value in self.board["attributes"].items()
            if name not in BOARD_OPTIONS and name != "state_class"
        }
        return self.board | {"attributes": self.addon["attributes"] | own}
