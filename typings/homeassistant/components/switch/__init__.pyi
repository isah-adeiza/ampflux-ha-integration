from enum import StrEnum
from typing import Any

from ...helpers.entity import Entity

class SwitchDeviceClass(StrEnum):
    SWITCH = "switch"

class SwitchEntity(Entity):
    _attr_device_class: SwitchDeviceClass | None
    _attr_is_on: bool | None
    @property
    def is_on(self) -> bool | None: ...
    async def async_turn_on(self, **kwargs: Any) -> None: ...
    async def async_turn_off(self, **kwargs: Any) -> None: ...
