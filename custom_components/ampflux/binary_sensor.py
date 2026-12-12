"""Binary sensor entities for AmpFlux Edge connection, grid, and shedding status."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import AmpFluxCoordinator, AmpFluxCoordinatorData
from .entity import AmpFluxEntity
from .models import AmpFluxConfigEntry


@dataclass(frozen=True, kw_only=True)
class AmpFluxBinarySensorDescription(BinarySensorEntityDescription):
    """Describes an AmpFlux binary sensor."""

    is_on_fn: Callable[[AmpFluxCoordinatorData], bool | None]
    always_available: bool = False


BINARY_SENSOR_DESCRIPTIONS: tuple[AmpFluxBinarySensorDescription, ...] = (
    AmpFluxBinarySensorDescription(
        key="edge_connected",
        translation_key="edge_connected",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        is_on_fn=lambda d: d.connected,
        always_available=True,
    ),
    AmpFluxBinarySensorDescription(
        key="grid_available",
        translation_key="grid_available",
        device_class=BinarySensorDeviceClass.POWER,
        is_on_fn=lambda d: d.telemetry.grid_available if d.telemetry else None,
    ),
    AmpFluxBinarySensorDescription(
        key="load_shedding_active",
        translation_key="load_shedding_active",
        device_class=BinarySensorDeviceClass.PROBLEM,
        is_on_fn=lambda d: d.telemetry.load_shedding_active if d.telemetry else None,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AmpFluxConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up AmpFlux binary sensor entities."""
    del hass
    coordinator = entry.runtime_data.coordinator
    async_add_entities(
        [AmpFluxBinarySensor(coordinator, entry, desc) for desc in BINARY_SENSOR_DESCRIPTIONS]
    )


class AmpFluxBinarySensor(AmpFluxEntity, BinarySensorEntity):
    """Binary sensor representing Edge connectivity, grid status, or shedding state."""

    entity_description: AmpFluxBinarySensorDescription

    def __init__(
        self,
        coordinator: AmpFluxCoordinator,
        entry: AmpFluxConfigEntry,
        description: AmpFluxBinarySensorDescription,
    ) -> None:
        super().__init__(
            coordinator,
            entry,
            unique_suffix=description.key,
            translation_key=description.translation_key or description.key,
        )
        self.entity_description = description

    @property
    def available(self) -> bool:
        """Keep `edge_connected` available while disconnecting telemetry sensors."""
        if self.entity_description.always_available:
            return self.coordinator.data is not None
        return super().available

    @property
    def is_on(self) -> bool | None:
        """Return current binary state."""
        data = self.coordinator.data
        if data is None:
            return None
        if not self.entity_description.always_available and not data.connected:
            return None
        return self.entity_description.is_on_fn(data)
