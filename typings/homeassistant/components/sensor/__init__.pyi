from dataclasses import dataclass
from enum import StrEnum

from ...helpers.entity import Entity, EntityDescription

class SensorDeviceClass(StrEnum):
    POWER = "power"
    ENERGY = "energy"
    BATTERY = "battery"

class SensorStateClass(StrEnum):
    MEASUREMENT = "measurement"
    TOTAL_INCREASING = "total_increasing"

@dataclass(frozen=True, kw_only=True)
class SensorEntityDescription(EntityDescription):
    device_class: SensorDeviceClass | None = None
    state_class: SensorStateClass | None = None
    native_unit_of_measurement: str | None = None
    suggested_display_precision: int | None = None

class SensorEntity(Entity):
    entity_description: SensorEntityDescription
    _attr_native_value: str | int | float | None
    @property
    def native_value(self) -> str | int | float | None: ...
