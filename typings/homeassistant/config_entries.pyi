from collections.abc import Callable, Coroutine, Mapping
from typing import Any

from .core import CALLBACK_TYPE, HomeAssistant

SOURCE_USER: str
SOURCE_ZEROCONF: str
SOURCE_REAUTH: str
SOURCE_RECONFIGURE: str

ConfigFlowResult = dict[str, Any]

class ConfigEntry[DataT]:
    entry_id: str
    title: str
    unique_id: str | None
    data: Mapping[str, Any]
    options: Mapping[str, Any]
    runtime_data: DataT
    def async_on_unload(self, func: Callable[[], Coroutine[Any, Any, None] | None]) -> None: ...
    def add_update_listener(
        self, listener: Callable[[HomeAssistant, ConfigEntry[DataT]], Coroutine[Any, Any, None]]
    ) -> CALLBACK_TYPE: ...
    def async_start_reauth(self, hass: HomeAssistant) -> None: ...

class ConfigFlow:
    hass: HomeAssistant
    context: dict[str, Any]
    VERSION: int
    def __init__(self) -> None: ...
    def __init_subclass__(cls, *, domain: str = "", **kwargs: Any) -> None: ...
    async def async_set_unique_id(
        self, unique_id: str | None = None, *, raise_on_progress: bool = True
    ) -> Any: ...
    def _abort_if_unique_id_configured(
        self,
        updates: Mapping[str, Any] | None = None,
        reload_on_update: bool = True,
    ) -> None: ...
    def _get_reauth_entry(self) -> ConfigEntry[Any]: ...
    def _get_reconfigure_entry(self) -> ConfigEntry[Any]: ...
    def async_show_form(
        self,
        *,
        step_id: str,
        data_schema: Any = None,
        errors: dict[str, str] | None = None,
        description_placeholders: dict[str, str] | None = None,
    ) -> ConfigFlowResult: ...
    def async_create_entry(
        self,
        *,
        title: str,
        data: Mapping[str, Any],
        options: Mapping[str, Any] | None = None,
    ) -> ConfigFlowResult: ...
    def async_abort(self, *, reason: str) -> ConfigFlowResult: ...
    def async_update_reload_and_abort(
        self,
        entry: ConfigEntry[Any],
        *,
        data_updates: Mapping[str, Any] | None = None,
        options_updates: Mapping[str, Any] | None = None,
        reason: str | None = None,
        reload_even_if_entry_is_unchanged: bool = True,
    ) -> ConfigFlowResult: ...

class OptionsFlow:
    hass: HomeAssistant
    config_entry: ConfigEntry[Any]
    def async_show_form(
        self,
        *,
        step_id: str,
        data_schema: Any = None,
        errors: dict[str, str] | None = None,
        description_placeholders: dict[str, str] | None = None,
    ) -> ConfigFlowResult: ...
    def async_create_entry(
        self, *, title: str = "", data: Mapping[str, Any]
    ) -> ConfigFlowResult: ...
