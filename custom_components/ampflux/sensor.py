"""Sensor entities for AmpFlux Edge Box telemetry and Energy Dashboard counters."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, UnitOfEnergy, UnitOfPower
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import AmpFluxCoordinator
from .entity import AmpFluxEntity
from .models import AmpFluxConfigEntry
from .protocol import TelemetryPayload


def _compute_optimizer_status(telemetry: TelemetryPayload) -> str:
    if telemetry.operating_mode == "manual":
        return "manual"
    if not telemetry.optimizer_enabled:
        return "paused"
    if telemetry.load_shedding_active:
        return "shedding"
    return "active"


@dataclass(frozen=True, kw_only=True)
class AmpFluxSensorDescription(SensorEntityDescription):
    """Describes an AmpFlux sensor backed by `TelemetryPayload`."""

    value_fn: Callable[[TelemetryPayload], str | int | float | None]


SENSOR_DESCRIPTIONS: tuple[AmpFluxSensorDescription, ...] = (
    AmpFluxSensorDescription(
        key="pv_power_w",
        translation_key="pv_power_w",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        suggested_display_precision=1,
        value_fn=lambda t: t.pv_power_w,
    ),
    AmpFluxSensorDescription(
        key="battery_soc_pct",
        translation_key="battery_soc_pct",
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=1,
        value_fn=lambda t: t.battery_soc_pct,
    ),
    AmpFluxSensorDescription(
        key="battery_power_w",
        translation_key="battery_power_w",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        suggested_display_precision=1,
        value_fn=lambda t: t.battery_power_w,
    ),
    AmpFluxSensorDescription(
        key="grid_power_w",
        translation_key="grid_power_w",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        suggested_display_precision=1,
        value_fn=lambda t: t.grid_power_w,
    ),
    AmpFluxSensorDescription(
        key="home_load_w",
        translation_key="home_load_w",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        suggested_display_precision=1,
        value_fn=lambda t: t.home_load_w,
    ),
    AmpFluxSensorDescription(
        key="active_shed_level",
        translation_key="active_shed_level",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda t: t.active_shed_level,
    ),
    AmpFluxSensorDescription(
        key="optimizer_status",
        translation_key="optimizer_status",
        value_fn=_compute_optimizer_status,
    ),
    AmpFluxSensorDescription(
        key="pv_energy_total_kwh",
        translation_key="pv_energy_total_kwh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=2,
        value_fn=lambda t: t.pv_energy_total_kwh,
    ),
    AmpFluxSensorDescription(
        key="grid_import_total_kwh",
        translation_key="grid_import_total_kwh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=2,
        value_fn=lambda t: t.grid_import_total_kwh,
    ),
    AmpFluxSensorDescription(
        key="battery_discharge_total_kwh",
        translation_key="battery_discharge_total_kwh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=2,
        value_fn=lambda t: t.battery_discharge_total_kwh,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AmpFluxConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up AmpFlux sensor entities."""
    del hass
    coordinator = entry.runtime_data.coordinator
    async_add_entities(
        [AmpFluxSensor(coordinator, entry, desc) for desc in SENSOR_DESCRIPTIONS]
    )


class AmpFluxSensor(AmpFluxEntity, SensorEntity):
    """Telemetry or Energy Dashboard sensor driven by Edge Box push frames."""

    entity_description: AmpFluxSensorDescription

    def __init__(
        self,
        coordinator: AmpFluxCoordinator,
        entry: AmpFluxConfigEntry,
        description: AmpFluxSensorDescription,
    ) -> None:
        super().__init__(
            coordinator,
            entry,
            unique_suffix=description.key,
            translation_key=description.translation_key or description.key,
        )
        self.entity_description = description

    @property
    def native_value(self) -> str | int | float | None:
        """Return latest sensor reading when connected."""
        data = self.coordinator.data
        if data is None or not data.connected or data.telemetry is None:
            return None
        return self.entity_description.value_fn(data.telemetry)
