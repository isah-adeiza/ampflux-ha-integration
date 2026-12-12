from collections.abc import Awaitable, Callable
from datetime import timedelta
from logging import Logger
from typing import Any

from ..config_entries import ConfigEntry
from ..core import HomeAssistant
from .entity import Entity

class UpdateFailed(Exception): ...

class DataUpdateCoordinator[DataT]:
    hass: HomeAssistant
    data: DataT
    config_entry: ConfigEntry[Any] | None
    def __init__(
        self,
        hass: HomeAssistant,
        logger: Logger,
        *,
        name: str,
        update_interval: timedelta | None = None,
        update_method: Callable[[], Awaitable[DataT]] | None = None,
        config_entry: ConfigEntry[Any] | None = None,
    ) -> None: ...
    def async_set_updated_data(self, data: DataT) -> None: ...
    async def async_config_entry_first_refresh(self) -> None: ...

class CoordinatorEntity[CoordinatorT: "DataUpdateCoordinator[Any]"](Entity):
    coordinator: CoordinatorT
    def __init__(self, coordinator: CoordinatorT) -> None: ...
