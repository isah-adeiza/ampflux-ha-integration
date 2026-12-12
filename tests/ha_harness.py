"""Lightweight in-process Home Assistant test harness for unit and integration tests."""

from __future__ import annotations

import asyncio
import importlib
import importlib.util
import sys
import types
from collections.abc import Callable, Coroutine, Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, ClassVar, TypeVar
from uuid import uuid4

import aiohttp

_T = TypeVar("_T")


class AbortFlow(Exception):
    """Raised when a ConfigFlow aborts (e.g., duplicate unique_id)."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class HomeAssistantError(Exception):
    """Base HA exception."""


class ConfigEntryAuthFailed(HomeAssistantError):
    """Auth failure."""


class ConfigEntryNotReady(HomeAssistantError):
    """Entry not ready."""


class FakeContext:
    def __init__(
        self,
        user_id: str | None = None,
        parent_id: str | None = None,
        id: str | None = None,
    ) -> None:
        self.id = id or uuid4().hex
        self.user_id = user_id
        self.parent_id = parent_id


class FakeState:
    def __init__(
        self,
        entity_id: str,
        state: str,
        attributes: Mapping[str, Any] | None = None,
        context: FakeContext | None = None,
    ) -> None:
        self.entity_id = entity_id
        self.state = state
        self.attributes = dict(attributes or {})
        self.context = context or FakeContext()

    @property
    def name(self) -> str:
        raw = self.attributes.get("friendly_name")
        return str(raw) if isinstance(raw, str) else self.entity_id

    @property
    def domain(self) -> str:
        return self.entity_id.split(".", 1)[0]


class FakeEvent[T]:
    def __init__(
        self,
        event_type: str,
        data: _T,
        context: FakeContext | None = None,
    ) -> None:
        self.event_type = event_type
        self.data = data
        self.context = context or FakeContext()


class FakeStateMachine:
    def __init__(self) -> None:
        self._states: dict[str, FakeState] = {}
        self._listeners: list[
            tuple[set[str], Callable[[FakeEvent[dict[str, Any]]], Any]]
        ] = []

    def get(self, entity_id: str) -> FakeState | None:
        return self._states.get(entity_id)

    def add_state_listener(
        self,
        entity_ids: str | Iterable[str],
        action: Callable[[FakeEvent[dict[str, Any]]], Any],
    ) -> Callable[[], None]:
        ids = {entity_ids} if isinstance(entity_ids, str) else set(entity_ids)
        entry = (ids, action)
        self._listeners.append(entry)

        def _unsub() -> None:
            if entry in self._listeners:
                self._listeners.remove(entry)

        return _unsub

    def async_set(
        self,
        entity_id: str,
        new_state: str,
        attributes: Mapping[str, Any] | None = None,
        *,
        context: FakeContext | None = None,
    ) -> None:
        ctx = context or FakeContext()
        old = self._states.get(entity_id)
        merged_attrs = dict(old.attributes) if old is not None else {}
        if attributes is not None:
            merged_attrs.update(attributes)
        new_obj = FakeState(entity_id, new_state, merged_attrs, ctx)
        self._states[entity_id] = new_obj
        event: FakeEvent[dict[str, Any]] = FakeEvent(
            "state_changed",
            {"entity_id": entity_id, "old_state": old, "new_state": new_obj},
            context=ctx,
        )
        for tracked_ids, action in list(self._listeners):
            if entity_id in tracked_ids:
                action(event)

    def async_entity_ids(self, domain_filter: str | None = None) -> list[str]:
        if domain_filter is None:
            return list(self._states.keys())
        return [eid for eid in self._states if eid.startswith(f"{domain_filter}.")]


class FakeServiceRegistry:
    def __init__(self, states: FakeStateMachine) -> None:
        self._states = states
        self.calls: list[dict[str, Any]] = []
        self.raise_error: Exception | None = None

    async def async_call(
        self,
        domain: str,
        service: str,
        service_data: dict[str, Any] | None = None,
        blocking: bool = False,
        context: FakeContext | None = None,
        target: dict[str, Any] | None = None,
    ) -> None:
        del blocking, target
        data = dict(service_data or {})
        self.calls.append(
            {
                "domain": domain,
                "service": service,
                "service_data": data,
                "context": context,
            }
        )
        if self.raise_error is not None:
            raise self.raise_error

        eid = data.get("entity_id")
        if isinstance(eid, str):
            if service == "turn_off":
                self._states.async_set(eid, "off", context=context)
            elif service == "turn_on":
                self._states.async_set(eid, "on", context=context)


class FakeConfigEntry[DataT]:
    def __init__(
        self,
        *,
        entry_id: str | None = None,
        title: str = "AmpFlux Edge Box",
        unique_id: str | None = None,
        data: Mapping[str, Any] | None = None,
        options: Mapping[str, Any] | None = None,
    ) -> None:
        self.entry_id = entry_id or uuid4().hex[:8]
        self.title = title
        self.unique_id = unique_id
        self.data: dict[str, Any] = dict(data or {})
        self.options: dict[str, Any] = dict(options or {})
        self.runtime_data: Any = None
        self.on_unload_callbacks: list[Callable[[], Any]] = []
        self.update_listeners: list[Callable[..., Coroutine[Any, Any, None]]] = []
        self.reauth_started_count = 0

    def async_on_unload(self, func: Callable[[], Any]) -> None:
        self.on_unload_callbacks.append(func)

    def add_update_listener(
        self, listener: Callable[..., Coroutine[Any, Any, None]]
    ) -> Callable[[], None]:
        self.update_listeners.append(listener)

        def _unsub() -> None:
            if listener in self.update_listeners:
                self.update_listeners.remove(listener)

        return _unsub

    def async_start_reauth(self, hass: FakeHomeAssistant) -> None:
        del hass
        self.reauth_started_count += 1


class FakeConfigEntriesManager:
    def __init__(self, hass: FakeHomeAssistant) -> None:
        self._hass = hass
        self._entries: dict[str, FakeConfigEntry[Any]] = {}
        self.entities_by_entry: dict[str, list[Any]] = {}
        self.forwarded_platforms: list[str] = []
        self.unloaded_platforms: list[str] = []
        self.reload_count = 0

    def add_entry(self, entry: FakeConfigEntry[Any]) -> None:
        self._entries[entry.entry_id] = entry

    def async_entries(self, domain: str | None = None) -> list[FakeConfigEntry[Any]]:
        del domain
        return list(self._entries.values())

    async def async_forward_entry_setups(
        self, entry: FakeConfigEntry[Any], platforms: Iterable[Any]
    ) -> None:
        bucket = self.entities_by_entry.setdefault(entry.entry_id, [])

        def _add_entities(new_entities: Iterable[Any], update_before_add: bool = False) -> None:
            del update_before_add
            bucket.extend(new_entities)

        for plat in platforms:
            plat_name = str(plat)
            self.forwarded_platforms.append(plat_name)
            mod = importlib.import_module(f"custom_components.ampflux.{plat_name}")
            await mod.async_setup_entry(self._hass, entry, _add_entities)

    async def async_unload_platforms(
        self, entry: FakeConfigEntry[Any], platforms: Iterable[Any]
    ) -> bool:
        for plat in platforms:
            self.unloaded_platforms.append(str(plat))
        self.entities_by_entry.pop(entry.entry_id, None)
        for cb in list(entry.on_unload_callbacks):
            res = cb()
            if asyncio.iscoroutine(res):
                await res
        entry.on_unload_callbacks.clear()
        return True

    async def async_reload(self, entry_id: str) -> bool:
        self.reload_count += 1
        del entry_id
        return True

    def async_update_entry(
        self,
        entry: FakeConfigEntry[Any],
        *,
        data: Mapping[str, Any] | None = None,
        options: Mapping[str, Any] | None = None,
        title: str | None = None,
        unique_id: str | None = None,
    ) -> bool:
        if data is not None:
            entry.data = dict(data)
        if options is not None:
            entry.options = dict(options)
        if title is not None:
            entry.title = title
        if unique_id is not None:
            entry.unique_id = unique_id
        return True


class FakeHomeAssistant:
    def __init__(self, session: aiohttp.ClientSession | None = None) -> None:
        self.states = FakeStateMachine()
        self.services = FakeServiceRegistry(self.states)
        self.config_entries = FakeConfigEntriesManager(self)
        self.data: dict[str, Any] = {}
        self._session = session
        self.tasks: list[asyncio.Task[Any]] = []

    def async_create_task(
        self, target: Coroutine[Any, Any, _T], name: str | None = None
    ) -> asyncio.Task[_T]:
        task = asyncio.create_task(target, name=name)
        self.tasks.append(task)
        return task

    async def async_drain_tasks(self) -> None:
        pending = [t for t in self.tasks if not t.done()]
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)

    async def async_close(self) -> None:
        for t in list(self.tasks):
            if not t.done():
                t.cancel()
        await self.async_drain_tasks()
        if self._session is not None and not self._session.closed:
            await self._session.close()


class FakeConfigFlow:
    domain: ClassVar[str] = ""
    hass: FakeHomeAssistant
    context: dict[str, Any]
    VERSION = 1

    def __init_subclass__(cls, *, domain: str = "", **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        cls.domain = domain

    def __init__(self) -> None:
        self.context = {}
        self._unique_id: str | None = None
        self._reauth_entry: FakeConfigEntry[Any] | None = None
        self._reconfigure_entry: FakeConfigEntry[Any] | None = None

    async def async_set_unique_id(
        self, unique_id: str | None = None, *, raise_on_progress: bool = True
    ) -> None:
        del raise_on_progress
        self._unique_id = unique_id

    def _abort_if_unique_id_configured(
        self,
        updates: Mapping[str, Any] | None = None,
        reload_on_update: bool = True,
    ) -> None:
        del reload_on_update
        if self._unique_id is None:
            return
        for entry in self.hass.config_entries.async_entries():
            if entry.unique_id == self._unique_id:
                if updates:
                    entry.data = {**entry.data, **updates}
                raise AbortFlow("already_configured")

    def _get_reauth_entry(self) -> FakeConfigEntry[Any]:
        assert self._reauth_entry is not None
        return self._reauth_entry

    def _get_reconfigure_entry(self) -> FakeConfigEntry[Any]:
        assert self._reconfigure_entry is not None
        return self._reconfigure_entry

    def async_show_form(
        self,
        *,
        step_id: str,
        data_schema: Any = None,
        errors: dict[str, str] | None = None,
        description_placeholders: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        return {
            "type": "form",
            "step_id": step_id,
            "data_schema": data_schema,
            "errors": errors or {},
            "description_placeholders": description_placeholders or {},
        }

    def async_create_entry(
        self,
        *,
        title: str,
        data: Mapping[str, Any],
        options: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        return {
            "type": "create_entry",
            "title": title,
            "data": dict(data),
            "options": dict(options or {}),
        }

    def async_abort(self, *, reason: str) -> dict[str, Any]:
        return {"type": "abort", "reason": reason}

    def async_update_reload_and_abort(
        self,
        entry: FakeConfigEntry[Any],
        *,
        data_updates: Mapping[str, Any] | None = None,
        options_updates: Mapping[str, Any] | None = None,
        reason: str | None = None,
        reload_even_if_entry_is_unchanged: bool = True,
    ) -> dict[str, Any]:
        del reload_even_if_entry_is_unchanged
        if data_updates:
            entry.data = {**entry.data, **data_updates}
        if options_updates:
            entry.options = {**entry.options, **options_updates}
        return {"type": "abort", "reason": reason or "reauth_successful"}


class FakeOptionsFlow:
    hass: FakeHomeAssistant
    config_entry: FakeConfigEntry[Any]

    def async_show_form(
        self,
        *,
        step_id: str,
        data_schema: Any = None,
        errors: dict[str, str] | None = None,
        description_placeholders: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        return {
            "type": "form",
            "step_id": step_id,
            "data_schema": data_schema,
            "errors": errors or {},
            "description_placeholders": description_placeholders or {},
        }

    def async_create_entry(
        self, *, title: str = "", data: Mapping[str, Any]
    ) -> dict[str, Any]:
        return {"type": "create_entry", "title": title, "data": dict(data)}


class FakeDataUpdateCoordinator[DataT]:
    def __init__(
        self,
        hass: FakeHomeAssistant,
        logger: Any,
        *,
        name: str,
        update_interval: Any = None,
        update_method: Any = None,
        config_entry: FakeConfigEntry[Any] | None = None,
    ) -> None:
        del logger, update_interval, update_method
        self.hass = hass
        self.name = name
        self.config_entry = config_entry
        self.data: Any = None
        self._listeners: list[Callable[[], None]] = []

    def async_add_listener(self, update_callback: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(update_callback)
        return lambda: self._listeners.remove(update_callback)

    def async_set_updated_data(self, data: DataT) -> None:
        self.data = data
        for cb in list(self._listeners):
            cb()


class FakeCoordinatorEntity[DataT]:
    def __init__(self, coordinator: DataT) -> None:
        self.coordinator = coordinator


def _redact_value(data: Any, to_redact: set[str]) -> Any:
    if isinstance(data, Mapping):
        return {
            k: ("**REDACTED**" if k in to_redact else _redact_value(v, to_redact))
            for k, v in data.items()
        }
    if isinstance(data, list):
        return [_redact_value(v, to_redact) for v in data]
    return data


def async_redact_data(data: Mapping[str, Any], to_redact: Iterable[str]) -> dict[str, Any]:
    result = _redact_value(dict(data), set(to_redact))
    assert isinstance(result, dict)
    return result


def install_ha_harness() -> None:
    """Register minimal `homeassistant.*` modules in `sys.modules` when HA is not installed."""
    if "homeassistant" in sys.modules or importlib.util.find_spec("homeassistant") is not None:
        return

    def _mod(name: str) -> types.ModuleType:
        m = types.ModuleType(name)
        sys.modules[name] = m
        return m

    ha = _mod("homeassistant")
    const = _mod("homeassistant.const")
    core = _mod("homeassistant.core")
    exc = _mod("homeassistant.exceptions")
    ce = _mod("homeassistant.config_entries")
    helpers = _mod("homeassistant.helpers")
    aio_client = _mod("homeassistant.helpers.aiohttp_client")
    dev_reg = _mod("homeassistant.helpers.device_registry")
    entity_mod = _mod("homeassistant.helpers.entity")
    ep_mod = _mod("homeassistant.helpers.entity_platform")
    event_mod = _mod("homeassistant.helpers.event")
    sel_mod = _mod("homeassistant.helpers.selector")
    uc_mod = _mod("homeassistant.helpers.update_coordinator")
    si_mod = _mod("homeassistant.helpers.service_info")
    zc_mod = _mod("homeassistant.helpers.service_info.zeroconf")
    comps = _mod("homeassistant.components")
    sensor_mod = _mod("homeassistant.components.sensor")
    bs_mod = _mod("homeassistant.components.binary_sensor")
    sw_mod = _mod("homeassistant.components.switch")
    sl_mod = _mod("homeassistant.components.select")
    diag_mod = _mod("homeassistant.components.diagnostics")

    ha.const = const  # type: ignore[attr-defined]
    ha.core = core  # type: ignore[attr-defined]
    ha.exceptions = exc  # type: ignore[attr-defined]
    ha.config_entries = ce  # type: ignore[attr-defined]
    ha.helpers = helpers  # type: ignore[attr-defined]
    ha.components = comps  # type: ignore[attr-defined]

    class Platform(StrEnum):
        BINARY_SENSOR = "binary_sensor"
        NUMBER = "number"
        SELECT = "select"
        SENSOR = "sensor"
        SWITCH = "switch"

    class UnitOfPower(StrEnum):
        WATT = "W"

    class UnitOfEnergy(StrEnum):
        KILO_WATT_HOUR = "kWh"

    const.CONF_HOST = "host"  # type: ignore[attr-defined]
    const.CONF_PORT = "port"  # type: ignore[attr-defined]
    const.PERCENTAGE = "%"  # type: ignore[attr-defined]
    const.STATE_UNAVAILABLE = "unavailable"  # type: ignore[attr-defined]
    const.STATE_UNKNOWN = "unknown"  # type: ignore[attr-defined]
    const.Platform = Platform  # type: ignore[attr-defined]
    const.UnitOfPower = UnitOfPower  # type: ignore[attr-defined]
    const.UnitOfEnergy = UnitOfEnergy  # type: ignore[attr-defined]

    core.CALLBACK_TYPE = Callable[[], None]  # type: ignore[attr-defined]
    core.callback = lambda fn: fn  # type: ignore[attr-defined]
    core.Context = FakeContext  # type: ignore[attr-defined]
    core.State = FakeState  # type: ignore[attr-defined]
    core.Event = FakeEvent  # type: ignore[attr-defined]
    core.EventStateChangedData = dict  # type: ignore[attr-defined]
    core.HomeAssistant = FakeHomeAssistant  # type: ignore[attr-defined]

    exc.HomeAssistantError = HomeAssistantError  # type: ignore[attr-defined]
    exc.ConfigEntryAuthFailed = ConfigEntryAuthFailed  # type: ignore[attr-defined]
    exc.ConfigEntryNotReady = ConfigEntryNotReady  # type: ignore[attr-defined]

    ce.SOURCE_USER = "user"  # type: ignore[attr-defined]
    ce.SOURCE_ZEROCONF = "zeroconf"  # type: ignore[attr-defined]
    ce.SOURCE_REAUTH = "reauth"  # type: ignore[attr-defined]
    ce.SOURCE_RECONFIGURE = "reconfigure"  # type: ignore[attr-defined]
    ce.ConfigEntry = FakeConfigEntry  # type: ignore[attr-defined]
    ce.ConfigFlow = FakeConfigFlow  # type: ignore[attr-defined]
    ce.OptionsFlow = FakeOptionsFlow  # type: ignore[attr-defined]
    ce.ConfigFlowResult = dict  # type: ignore[attr-defined]

    def _async_get_clientsession(
        hass: FakeHomeAssistant, verify_ssl: bool = True
    ) -> aiohttp.ClientSession:
        del verify_ssl
        if hass._session is None or hass._session.closed:
            hass._session = aiohttp.ClientSession()
        return hass._session

    aio_client.async_get_clientsession = _async_get_clientsession  # type: ignore[attr-defined]
    dev_reg.DeviceInfo = dict  # type: ignore[attr-defined]

    @dataclass(frozen=True, kw_only=True)
    class EntityDescription:
        key: str
        translation_key: str | None = None
        name: str | None = None
        icon: str | None = None

    class Entity:
        _attr_has_entity_name: bool = False
        _attr_unique_id: str | None = None
        _attr_device_info: dict[str, Any] | None = None
        _attr_translation_key: str | None = None
        _attr_available: bool = True

        @property
        def available(self) -> bool:
            return self._attr_available

    entity_mod.EntityDescription = EntityDescription  # type: ignore[attr-defined]
    entity_mod.Entity = Entity  # type: ignore[attr-defined]
    ep_mod.AddEntitiesCallback = Any  # type: ignore[attr-defined]

    def _track_state(
        hass: FakeHomeAssistant,
        entity_ids: str | Iterable[str],
        action: Callable[[FakeEvent[dict[str, Any]]], Any],
    ) -> Callable[[], None]:
        return hass.states.add_state_listener(entity_ids, action)

    event_mod.async_track_state_change_event = _track_state  # type: ignore[attr-defined]

    class NumberSelectorMode(StrEnum):
        BOX = "box"
        SLIDER = "slider"

    class TextSelectorType(StrEnum):
        TEXT = "text"
        PASSWORD = "password"

    @dataclass
    class EntitySelectorConfig:
        domain: str | list[str] | None = None
        device_class: str | list[str] | None = None
        multiple: bool = False

    class EntitySelector:
        def __init__(self, config: EntitySelectorConfig | None = None) -> None:
            self.config = config

        def __call__(self, data: Any) -> Any:
            return data

    @dataclass
    class NumberSelectorConfig:
        min: float | None = None
        max: float | None = None
        step: float | str | None = None
        mode: NumberSelectorMode = NumberSelectorMode.BOX
        unit_of_measurement: str | None = None

    class NumberSelector:
        def __init__(self, config: NumberSelectorConfig | None = None) -> None:
            self.config = config

        def __call__(self, data: Any) -> Any:
            return data

    @dataclass
    class TextSelectorConfig:
        type: TextSelectorType = TextSelectorType.TEXT

    class TextSelector:
        def __init__(self, config: TextSelectorConfig | None = None) -> None:
            self.config = config

        def __call__(self, data: Any) -> Any:
            return data

    sel_mod.NumberSelectorMode = NumberSelectorMode  # type: ignore[attr-defined]
    sel_mod.TextSelectorType = TextSelectorType  # type: ignore[attr-defined]
    sel_mod.EntitySelectorConfig = EntitySelectorConfig  # type: ignore[attr-defined]
    sel_mod.EntitySelector = EntitySelector  # type: ignore[attr-defined]
    sel_mod.NumberSelectorConfig = NumberSelectorConfig  # type: ignore[attr-defined]
    sel_mod.NumberSelector = NumberSelector  # type: ignore[attr-defined]
    sel_mod.TextSelectorConfig = TextSelectorConfig  # type: ignore[attr-defined]
    sel_mod.TextSelector = TextSelector  # type: ignore[attr-defined]

    class UpdateFailed(Exception):
        pass

    uc_mod.UpdateFailed = UpdateFailed  # type: ignore[attr-defined]
    uc_mod.DataUpdateCoordinator = FakeDataUpdateCoordinator  # type: ignore[attr-defined]
    uc_mod.CoordinatorEntity = FakeCoordinatorEntity  # type: ignore[attr-defined]

    @dataclass
    class ZeroconfServiceInfo:
        host: str
        port: int | None
        hostname: str
        type: str
        name: str
        properties: dict[str, str]

    si_mod.zeroconf = zc_mod  # type: ignore[attr-defined]
    zc_mod.ZeroconfServiceInfo = ZeroconfServiceInfo  # type: ignore[attr-defined]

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
        _attr_native_value: str | int | float | None = None

    sensor_mod.SensorDeviceClass = SensorDeviceClass  # type: ignore[attr-defined]
    sensor_mod.SensorStateClass = SensorStateClass  # type: ignore[attr-defined]
    sensor_mod.SensorEntityDescription = SensorEntityDescription  # type: ignore[attr-defined]
    sensor_mod.SensorEntity = SensorEntity  # type: ignore[attr-defined]

    class BinarySensorDeviceClass(StrEnum):
        CONNECTIVITY = "connectivity"
        POWER = "power"
        PROBLEM = "problem"

    @dataclass(frozen=True, kw_only=True)
    class BinarySensorEntityDescription(EntityDescription):
        device_class: BinarySensorDeviceClass | None = None

    class BinarySensorEntity(Entity):
        entity_description: BinarySensorEntityDescription
        _attr_is_on: bool | None = None

    bs_mod.BinarySensorDeviceClass = BinarySensorDeviceClass  # type: ignore[attr-defined]
    bs_mod.BinarySensorEntityDescription = BinarySensorEntityDescription  # type: ignore[attr-defined]
    bs_mod.BinarySensorEntity = BinarySensorEntity  # type: ignore[attr-defined]

    class SwitchDeviceClass(StrEnum):
        SWITCH = "switch"

    class SwitchEntity(Entity):
        _attr_device_class: SwitchDeviceClass | None = None
        _attr_is_on: bool | None = None

    sw_mod.SwitchDeviceClass = SwitchDeviceClass  # type: ignore[attr-defined]
    sw_mod.SwitchEntity = SwitchEntity  # type: ignore[attr-defined]

    class SelectEntity(Entity):
        _attr_options: ClassVar[list[str]] = []
        _attr_current_option: str | None = None

    sl_mod.SelectEntity = SelectEntity  # type: ignore[attr-defined]
    diag_mod.async_redact_data = async_redact_data  # type: ignore[attr-defined]
