"""Shared base entity for AmpFlux Home Assistant entities."""

from __future__ import annotations

from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    CONF_DEVICE_ID,
    CONF_DEVICE_NAME,
    CONF_FW_VERSION,
    CONF_HW_MODEL,
    DEFAULT_EDGE_PORT,
    DOMAIN,
)
from .coordinator import AmpFluxCoordinator
from .models import AmpFluxConfigEntry


class AmpFluxEntity(CoordinatorEntity[AmpFluxCoordinator]):
    """Base CoordinatorEntity providing common DeviceInfo and availability logic."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: AmpFluxCoordinator,
        entry: AmpFluxConfigEntry,
        *,
        unique_suffix: str,
        translation_key: str,
    ) -> None:
        super().__init__(coordinator)
        device_id = str(entry.data[CONF_DEVICE_ID])
        host = str(entry.data[CONF_HOST])
        port = int(entry.data.get(CONF_PORT, DEFAULT_EDGE_PORT))

        self._attr_unique_id = f"{device_id}_{unique_suffix}"
        self._attr_translation_key = translation_key
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device_id)},
            name=str(entry.data.get(CONF_DEVICE_NAME, "AmpFlux Edge Box")),
            manufacturer="AmpFlux",
            model=str(entry.data.get(CONF_HW_MODEL, "AF-SIM")),
            sw_version=str(entry.data.get(CONF_FW_VERSION, "0.1.0")),
            configuration_url=f"http://{host}:{port}",
        )

    @property
    def available(self) -> bool:
        """Mark telemetry entities unavailable when the LAN WebSocket drops."""
        data = self.coordinator.data
        return bool(data is not None and data.connected and data.telemetry is not None)
