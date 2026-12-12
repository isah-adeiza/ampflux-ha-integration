from collections.abc import Callable, Coroutine, Mapping
from typing import Any

CALLBACK_TYPE = Callable[[], None]

def callback[F: Callable[..., Any]](func: F) -> F: ...

class Context:
    id: str
    user_id: str | None
    parent_id: str | None
    def __init__(
        self,
        user_id: str | None = None,
        parent_id: str | None = None,
        id: str | None = None,
    ) -> None: ...

class State:
    entity_id: str
    state: str
    attributes: Mapping[str, Any]
    context: Context
    def __init__(
        self,
        entity_id: str,
        state: str,
        attributes: Mapping[str, Any] | None = None,
        context: Context | None = None,
    ) -> None: ...
    @property
    def name(self) -> str: ...
    @property
    def domain(self) -> str: ...

class EventStateChangedData(dict[str, Any]):
    entity_id: str
    old_state: State | None
    new_state: State | None

class Event[T]:
    event_type: str
    data: T
    context: Context
    def __init__(
        self,
        event_type: str,
        data: T,
        context: Context | None = None,
    ) -> None: ...

class StateMachine:
    def get(self, entity_id: str) -> State | None: ...
    def async_set(
        self,
        entity_id: str,
        new_state: str,
        attributes: Mapping[str, Any] | None = None,
        *,
        context: Context | None = None,
    ) -> None: ...
    def async_entity_ids(self, domain_filter: str | None = None) -> list[str]: ...

class ServiceRegistry:
    async def async_call(
        self,
        domain: str,
        service: str,
        service_data: dict[str, Any] | None = None,
        blocking: bool = False,
        context: Context | None = None,
        target: dict[str, Any] | None = None,
    ) -> Any: ...

class ConfigEntriesManager:
    async def async_forward_entry_setups(
        self, entry: Any, platforms: list[Any] | tuple[Any, ...]
    ) -> None: ...
    async def async_unload_platforms(
        self, entry: Any, platforms: list[Any] | tuple[Any, ...]
    ) -> bool: ...
    async def async_reload(self, entry_id: str) -> bool: ...
    def async_update_entry(
        self,
        entry: Any,
        *,
        data: Mapping[str, Any] | None = None,
        options: Mapping[str, Any] | None = None,
        title: str | None = None,
        unique_id: str | None = None,
    ) -> bool: ...
    def async_entries(self, domain: str | None = None) -> list[Any]: ...

class HomeAssistant:
    states: StateMachine
    services: ServiceRegistry
    config_entries: ConfigEntriesManager
    data: dict[str, Any]
    def async_create_task[T](
        self, target: Coroutine[Any, Any, T], name: str | None = None
    ) -> Any: ...
