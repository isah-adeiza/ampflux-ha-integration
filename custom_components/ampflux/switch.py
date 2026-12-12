"""Switch entity controlling the AmpFlux Edge optimizer master enable."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchDeviceClass, SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import AmpFluxCoordinator
from .entity import AmpFluxEntity
from .models import AmpFluxConfigEntry


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AmpFluxConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the AmpFlux Optimizer Master Enable switch."""
    del hass
    async_add_entities([AmpFluxOptimizerSwitch(entry.runtime_data.coordinator, entry)])


class AmpFluxOptimizerSwitch(AmpFluxEntity, SwitchEntity):
    """Master switch allowing homeowners to pause/resume Edge automated shedding."""

    _attr_device_class = SwitchDeviceClass.SWITCH

    def __init__(self, coordinator: AmpFluxCoordinator, entry: AmpFluxConfigEntry) -> None:
        super().__init__(
            coordinator,
            entry,
            unique_suffix="optimizer_enabled",
            translation_key="optimizer_enabled",
        )

    @property
    def is_on(self) -> bool | None:
        """Return True if Edge optimizer is enabled."""
        data = self.coordinator.data
        if data is None or not data.connected or data.telemetry is None:
            return None
        return data.telemetry.optimizer_enabled

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Enable automated optimization on the Edge Box."""
        del kwargs
        await self.coordinator.async_send_control_update(optimizer_enabled=True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Pause automated optimization on the Edge Box."""
        del kwargs
        await self.coordinator.async_send_control_update(optimizer_enabled=False)
