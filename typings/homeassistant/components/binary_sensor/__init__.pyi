from dataclasses import dataclass
from enum import StrEnum

from ...helpers.entity import Entity, EntityDescription

class BinarySensorDeviceClass(StrEnum):
    CONNECTIVITY = "connectivity"
    POWER = "power"
    PROBLEM = "problem"

@dataclass(frozen=True, kw_only=True)
class BinarySensorEntityDescription(EntityDescription):
    device_class: BinarySensorDeviceClass | None = None

class BinarySensorEntity(Entity):
    entity_description: BinarySensorEntityDescription
    _attr_is_on: bool | None
    @property
    def is_on(self) -> bool | None: ...
