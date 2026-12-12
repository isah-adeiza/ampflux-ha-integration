"""Diagnostics support for AmpFlux (redacts bearer tokens and pairing codes)."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from .const import CONF_BEARER_TOKEN, CONF_PAIRING_CODE
from .models import AmpFluxConfigEntry

TO_REDACT = {CONF_BEARER_TOKEN, CONF_PAIRING_CODE}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant,
    entry: AmpFluxConfigEntry,
) -> dict[str, Any]:
    """Return diagnostics for an AmpFlux config entry with secrets redacted."""
    del hass
    runtime = entry.runtime_data
    data = runtime.coordinator.data
    return {
        "entry": {
            "entry_id": entry.entry_id,
            "title": entry.title,
            "unique_id": entry.unique_id,
            "data": async_redact_data(entry.data, TO_REDACT),
            "options": dict(entry.options),
        },
        "coordinator": {
            "connected": data.connected if data is not None else False,
            "last_rx_ts": data.last_rx_ts if data is not None else None,
            "telemetry": asdict(data.telemetry) if (data and data.telemetry) else None,
        },
        "actuator": {
            "allowlist": sorted(runtime.actuator.allowlist),
            "active_shed_locks": {
                eid: asdict(lock)
                for eid, lock in runtime.actuator.active_shed_locks.items()
            },
        },
    }
