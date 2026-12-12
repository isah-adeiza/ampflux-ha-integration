from dataclasses import dataclass

from .device_registry import DeviceInfo

@dataclass(frozen=True, kw_only=True)
class EntityDescription:
    key: str
    translation_key: str | None = None
    name: str | None = None
    icon: str | None = None

class Entity:
    _attr_has_entity_name: bool
    _attr_unique_id: str | None
    _attr_device_info: DeviceInfo | None
    _attr_translation_key: str | None
    _attr_available: bool
    @property
    def available(self) -> bool: ...
