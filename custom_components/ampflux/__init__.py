"""AmpFlux Thin Home Assistant integration lifecycle."""

from __future__ import annotations

from homeassistant.const import CONF_HOST, CONF_PORT, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .actuator import AmpFluxActuator, infer_power_sensor_map
from .client import AmpFluxClient, AmpFluxConnectionError, AmpFluxProtocolError
from .const import (
    CONF_BEARER_TOKEN,
    CONF_FAILSAFE_TIMEOUT_S,
    CONF_MANAGED_ENTITIES,
    CONF_POWER_SENSOR_MAP,
    CONF_POWER_SENSORS,
    CONF_WS_PATH,
    DEFAULT_EDGE_PORT,
    DEFAULT_FAILSAFE_TIMEOUT_S,
    DEFAULT_WS_PATH,
    DOMAIN,
)
from .coordinator import AmpFluxCoordinator
from .models import AmpFluxConfigEntry, AmpFluxRuntimeData

PLATFORMS: list[Platform] = [
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.SWITCH,
    Platform.SELECT,
]


async def async_setup_entry(hass: HomeAssistant, entry: AmpFluxConfigEntry) -> bool:
    """Set up AmpFlux from a config entry."""
    host = str(entry.data[CONF_HOST])
    port = int(entry.data.get(CONF_PORT, DEFAULT_EDGE_PORT))
    bearer_token = str(entry.data[CONF_BEARER_TOKEN])
    ws_path = str(entry.data.get(CONF_WS_PATH, DEFAULT_WS_PATH))

    session = async_get_clientsession(hass)
    client = AmpFluxClient(
        session,
        host,
        port,
        bearer_token=bearer_token,
        ws_path=ws_path,
    )

    try:
        await client.async_get_info()
    except (AmpFluxConnectionError, AmpFluxProtocolError) as exc:
        raise ConfigEntryNotReady(
            f"AmpFlux Edge Box at {host}:{port} is not reachable: {exc}"
        ) from exc

    managed_entities = list(entry.options.get(CONF_MANAGED_ENTITIES, []))
    power_sensors = list(entry.options.get(CONF_POWER_SENSORS, []))
    explicit_map = entry.options.get(CONF_POWER_SENSOR_MAP)
    power_sensor_map = infer_power_sensor_map(
        managed_entities,
        power_sensors,
        explicit_map if isinstance(explicit_map, dict) else None,
    )
    failsafe_timeout_s = float(
        entry.options.get(CONF_FAILSAFE_TIMEOUT_S, DEFAULT_FAILSAFE_TIMEOUT_S)
    )

    actuator = AmpFluxActuator(
        hass,
        allowlist=managed_entities,
        power_sensor_map=power_sensor_map,
        send_callback=client.async_send,
    )
    coordinator = AmpFluxCoordinator(
        hass,
        entry,
        client=client,
        actuator=actuator,
        failsafe_timeout_s=failsafe_timeout_s,
    )

    entry.runtime_data = AmpFluxRuntimeData(
        client=client,
        coordinator=coordinator,
        actuator=actuator,
    )

    await actuator.async_start_listeners()
    await coordinator.async_start()
    entry.async_on_unload(entry.add_update_listener(_async_reload_entry))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: AmpFluxConfigEntry) -> bool:
    """Unload a config entry and shut down WebSocket/event tasks cleanly."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        runtime = entry.runtime_data
        await runtime.coordinator.async_stop()
        await runtime.actuator.async_stop_listeners()
    return unload_ok


async def _async_reload_entry(hass: HomeAssistant, entry: AmpFluxConfigEntry) -> None:
    """Reload entry when options or reauth/reconfigure data change."""
    await hass.config_entries.async_reload(entry.entry_id)


__all__ = [
    "DOMAIN",
    "PLATFORMS",
    "AmpFluxConfigEntry",
    "AmpFluxRuntimeData",
    "async_setup_entry",
    "async_unload_entry",
]
