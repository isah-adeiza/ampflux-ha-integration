"""Select entity for choosing the AmpFlux Edge Box operating mode."""

from __future__ import annotations

from typing import cast

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import OPERATING_MODES
from .coordinator import AmpFluxCoordinator
from .entity import AmpFluxEntity
from .models import AmpFluxConfigEntry
from .protocol import OperatingMode


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AmpFluxConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the AmpFlux Operating Mode select entity."""
    del hass
    async_add_entities([AmpFluxOperatingModeSelect(entry.runtime_data.coordinator, entry)])


class AmpFluxOperatingModeSelect(AmpFluxEntity, SelectEntity):
    """Select entity mirroring and updating the Edge Box operating mode."""

    def __init__(self, coordinator: AmpFluxCoordinator, entry: AmpFluxConfigEntry) -> None:
        super().__init__(
            coordinator,
            entry,
            unique_suffix="operating_mode",
            translation_key="operating_mode",
        )
        self._attr_options = list(OPERATING_MODES)

    @property
    def current_option(self) -> str | None:
        """Return current operating mode reported by the Edge Box."""
        data = self.coordinator.data
        if data is None or not data.connected or data.telemetry is None:
            return None
        return data.telemetry.operating_mode

    async def async_select_option(self, option: str) -> None:
        """Send an operating mode change to the Edge Box."""
        if option not in OPERATING_MODES:
            raise ValueError(f"Unsupported operating mode: {option!r}")
        await self.coordinator.async_send_control_update(
            operating_mode=cast(OperatingMode, option)
        )
