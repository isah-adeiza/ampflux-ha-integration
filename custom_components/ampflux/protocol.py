"""Zero-dependency wire-contract models and validators for AmpFlux HA integration.

Every REST payload, WebSocket frame, and mDNS record here strictly mirrors
``docs/PROTOCOL_CONTRACT.md`` using only the Python standard library.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal, Self, cast

from .const import (
    DEFAULT_WS_PATH,
    MDNS_SERVICE_TYPE,
    PROTOCOL_VERSION,
)

ENTITY_ID_RE = re.compile(r"^[a-z0-9_]+\.[a-z0-9_]+$")
PAIRING_CODE_RE = re.compile(r"^\d{6}$")
POSITIVE_INT_STR_RE = re.compile(r"^[1-9]\d*$")

OperatingMode = Literal["auto", "grid_backup", "solar_priority", "manual"]
CommandAckStatus = Literal[
    "ok",
    "rejected_not_allowlisted",
    "entity_unavailable",
    "service_error",
]
LicenseStatus = Literal[
    "valid",
    "valid_offline_grace",
    "expired_grace",
    "unlicensed",
]
MessageType = Literal[
    "capabilities_sync",
    "entity_state",
    "manual_override",
    "telemetry",
    "command",
    "command_ack",
    "control_update",
    "ping",
    "pong",
]

_OPERATING_MODES: frozenset[str] = frozenset({"auto", "grid_backup", "solar_priority", "manual"})
_COMMAND_ACK_STATUSES: frozenset[str] = frozenset(
    {"ok", "rejected_not_allowlisted", "entity_unavailable", "service_error"}
)
_LICENSE_STATUSES: frozenset[str] = frozenset(
    {"valid", "valid_offline_grace", "expired_grace", "unlicensed"}
)


class ProtocolValidationError(ValueError):
    """Raised when an incoming or constructed protocol payload violates the contract."""


def _check_keys(
    data: Any,
    *,
    required: tuple[str, ...],
    optional: tuple[str, ...] = (),
    context: str,
) -> Mapping[str, Any]:
    if not isinstance(data, Mapping):
        raise ProtocolValidationError(f"{context} must be a mapping")
    keys = set(data.keys())
    allowed = set(required) | set(optional)
    missing = [k for k in required if k not in keys]
    if missing:
        raise ProtocolValidationError(f"{context} missing required keys: {missing}")
    extra = sorted(str(k) for k in keys - allowed)
    if extra:
        raise ProtocolValidationError(f"{context} contains unknown keys: {extra}")
    return data


def _require_str(value: Any, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ProtocolValidationError(f"{field_name} must be a non-empty string")
    return value


def _require_optional_str(value: Any, field_name: str) -> str | None:
    if value is None:
        return None
    return _require_str(value, field_name)


def _require_entity_id(value: Any, field_name: str) -> str:
    text = _require_str(value, field_name)
    if not ENTITY_ID_RE.fullmatch(text):
        raise ProtocolValidationError(f"{field_name} invalid entity_id: {text!r}")
    return text


def _require_bool(value: Any, field_name: str) -> bool:
    if not isinstance(value, bool):
        raise ProtocolValidationError(f"{field_name} must be a boolean")
    return value


def _require_optional_bool(value: Any, field_name: str) -> bool | None:
    if value is None:
        return None
    return _require_bool(value, field_name)


def _require_int(
    value: Any,
    field_name: str,
    *,
    min_value: int | None = None,
    max_value: int | None = None,
) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ProtocolValidationError(f"{field_name} must be an integer")
    if min_value is not None and value < min_value:
        raise ProtocolValidationError(f"{field_name} must be >= {min_value}")
    if max_value is not None and value > max_value:
        raise ProtocolValidationError(f"{field_name} must be <= {max_value}")
    return value


def _require_float(
    value: Any,
    field_name: str,
    *,
    min_value: float | None = None,
    max_value: float | None = None,
) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ProtocolValidationError(f"{field_name} must be a finite number")
    num = float(value)
    if not math.isfinite(num):
        raise ProtocolValidationError(f"{field_name} must be a finite number")
    if min_value is not None and num < min_value:
        raise ProtocolValidationError(f"{field_name} must be >= {min_value}")
    if max_value is not None and num > max_value:
        raise ProtocolValidationError(f"{field_name} must be <= {max_value}")
    return num


def _require_optional_float(value: Any, field_name: str) -> float | None:
    if value is None:
        return None
    return _require_float(value, field_name)


def _require_literal(value: Any, allowed: frozenset[str], field_name: str) -> str:
    text = _require_str(value, field_name)
    if text not in allowed:
        raise ProtocolValidationError(
            f"{field_name} must be one of {sorted(allowed)}, got {text!r}"
        )
    return text


def parse_utc_ts(value: Any) -> datetime:
    """Parse an ISO-8601 timezone-aware timestamp and normalize it to UTC."""
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str) and value.strip():
        try:
            dt = datetime.fromisoformat(value)
        except ValueError as exc:
            raise ProtocolValidationError(f"invalid ISO-8601 timestamp: {value!r}") from exc
    else:
        raise ProtocolValidationError(
            "timestamp must be a timezone-aware ISO-8601 string or datetime"
        )

    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ProtocolValidationError(
            "timestamp must include timezone information (e.g. 'Z' or '+00:00')"
        )
    return dt.astimezone(UTC)


def format_utc_ts(dt: datetime) -> str:
    """Format a timezone-aware datetime as canonical ISO-8601 UTC with trailing 'Z'."""
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ProtocolValidationError("timestamp must include timezone information")
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z")


def mdns_instance_name(device_id: str) -> str:
    """Build the canonical mDNS instance name for a given device_id."""
    if not isinstance(device_id, str) or len(device_id.strip()) < 4:
        raise ProtocolValidationError("device_id must be at least 4 characters")
    return f"AmpFlux-{device_id[-4:]}.{MDNS_SERVICE_TYPE}"


@dataclass(frozen=True, slots=True)
class MdnsTxtRecord:
    """mDNS TXT record fields advertised for `_ampflux._tcp.local.`."""

    device_id: str
    hw_model: str
    fw_version: str
    protocol_version: str = str(PROTOCOL_VERSION)

    def __post_init__(self) -> None:
        _require_str(self.device_id, "device_id")
        _require_str(self.hw_model, "hw_model")
        _require_str(self.fw_version, "fw_version")
        pv = _require_str(self.protocol_version, "protocol_version")
        if not POSITIVE_INT_STR_RE.fullmatch(pv):
            raise ProtocolValidationError("protocol_version must be a positive integer string")

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        m = _check_keys(
            data,
            required=("device_id", "hw_model", "fw_version"),
            optional=("protocol_version",),
            context="MdnsTxtRecord",
        )
        return cls(
            device_id=m["device_id"],
            hw_model=m["hw_model"],
            fw_version=m["fw_version"],
            protocol_version=m.get("protocol_version", str(PROTOCOL_VERSION)),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "device_id": self.device_id,
            "hw_model": self.hw_model,
            "fw_version": self.fw_version,
            "protocol_version": self.protocol_version,
        }


@dataclass(frozen=True, slots=True)
class DeviceInfoResponse:
    """Response schema for `GET /api/v1/info`."""

    device_id: str
    device_name: str
    hw_model: str
    fw_version: str
    paired: bool
    protocol_version: int = PROTOCOL_VERSION

    def __post_init__(self) -> None:
        _require_str(self.device_id, "device_id")
        _require_str(self.device_name, "device_name")
        _require_str(self.hw_model, "hw_model")
        _require_str(self.fw_version, "fw_version")
        _require_int(self.protocol_version, "protocol_version", min_value=1)
        _require_bool(self.paired, "paired")

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        m = _check_keys(
            data,
            required=("device_id", "device_name", "hw_model", "fw_version", "paired"),
            optional=("protocol_version",),
            context="DeviceInfoResponse",
        )
        return cls(
            device_id=m["device_id"],
            device_name=m["device_name"],
            hw_model=m["hw_model"],
            fw_version=m["fw_version"],
            protocol_version=m.get("protocol_version", PROTOCOL_VERSION),
            paired=m["paired"],
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "device_id": self.device_id,
            "device_name": self.device_name,
            "hw_model": self.hw_model,
            "fw_version": self.fw_version,
            "protocol_version": self.protocol_version,
            "paired": self.paired,
        }


@dataclass(frozen=True, slots=True)
class PairConfirmRequest:
    """Request body for `POST /api/v1/pair/confirm`."""

    pairing_code: str
    client_id: str
    client_name: str

    def __post_init__(self) -> None:
        code = _require_str(self.pairing_code, "pairing_code")
        if not PAIRING_CODE_RE.fullmatch(code):
            raise ProtocolValidationError("pairing_code must be a 6-digit numeric string")
        _require_str(self.client_id, "client_id")
        _require_str(self.client_name, "client_name")

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        m = _check_keys(
            data,
            required=("pairing_code", "client_id", "client_name"),
            context="PairConfirmRequest",
        )
        return cls(
            pairing_code=m["pairing_code"],
            client_id=m["client_id"],
            client_name=m["client_name"],
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "pairing_code": self.pairing_code,
            "client_id": self.client_id,
            "client_name": self.client_name,
        }


@dataclass(frozen=True, slots=True)
class PairConfirmResponse:
    """Response body for `POST /api/v1/pair/confirm`."""

    bearer_token: str
    device_id: str
    ws_path: str = DEFAULT_WS_PATH

    def __post_init__(self) -> None:
        _require_str(self.bearer_token, "bearer_token")
        _require_str(self.device_id, "device_id")
        path = _require_str(self.ws_path, "ws_path")
        if not path.startswith("/"):
            raise ProtocolValidationError("ws_path must start with '/'")

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        m = _check_keys(
            data,
            required=("bearer_token", "device_id"),
            optional=("ws_path",),
            context="PairConfirmResponse",
        )
        return cls(
            bearer_token=m["bearer_token"],
            device_id=m["device_id"],
            ws_path=m.get("ws_path", DEFAULT_WS_PATH),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "bearer_token": self.bearer_token,
            "device_id": self.device_id,
            "ws_path": self.ws_path,
        }


@dataclass(frozen=True, slots=True)
class CapabilityEntity:
    """Allowlisted Home Assistant entity snapshot inside `capabilities_sync`."""

    entity_id: str
    domain: str
    friendly_name: str
    state: str
    available: bool
    power_sensor_entity_id: str | None = None
    current_power_w: float | None = None

    def __post_init__(self) -> None:
        eid = _require_entity_id(self.entity_id, "entity_id")
        dom = _require_str(self.domain, "domain")
        if dom != eid.split(".", 1)[0]:
            raise ProtocolValidationError(
                f"domain {dom!r} does not match entity_id {eid!r}"
            )
        _require_str(self.friendly_name, "friendly_name")
        _require_str(self.state, "state")
        _require_bool(self.available, "available")
        if self.power_sensor_entity_id is not None:
            _require_entity_id(self.power_sensor_entity_id, "power_sensor_entity_id")
        object.__setattr__(
            self,
            "current_power_w",
            _require_optional_float(self.current_power_w, "current_power_w"),
        )

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        m = _check_keys(
            data,
            required=("entity_id", "domain", "friendly_name", "state", "available"),
            optional=("power_sensor_entity_id", "current_power_w"),
            context="CapabilityEntity",
        )
        return cls(
            entity_id=m["entity_id"],
            domain=m["domain"],
            friendly_name=m["friendly_name"],
            state=m["state"],
            available=m["available"],
            power_sensor_entity_id=m.get("power_sensor_entity_id"),
            current_power_w=m.get("current_power_w"),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "entity_id": self.entity_id,
            "domain": self.domain,
            "friendly_name": self.friendly_name,
            "state": self.state,
            "available": self.available,
            "power_sensor_entity_id": self.power_sensor_entity_id,
            "current_power_w": self.current_power_w,
        }


@dataclass(frozen=True, slots=True)
class CapabilitiesSyncPayload:
    """Payload for `capabilities_sync`."""

    entities: list[CapabilityEntity]

    def __post_init__(self) -> None:
        if not isinstance(self.entities, list):
            raise ProtocolValidationError("entities must be a list")
        for item in self.entities:
            if not isinstance(item, CapabilityEntity):
                raise ProtocolValidationError("entities items must be CapabilityEntity")

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        m = _check_keys(data, required=("entities",), context="CapabilitiesSyncPayload")
        raw_entities = m["entities"]
        if not isinstance(raw_entities, list):
            raise ProtocolValidationError("entities must be a list")
        return cls(entities=[CapabilityEntity.from_dict(item) for item in raw_entities])

    def to_dict(self) -> dict[str, Any]:
        return {"entities": [entity.to_dict() for entity in self.entities]}


@dataclass(frozen=True, slots=True)
class EntityStatePayload:
    """Payload for `entity_state`."""

    entity_id: str
    state: str
    available: bool
    source: str
    current_power_w: float | None = None

    def __post_init__(self) -> None:
        _require_entity_id(self.entity_id, "entity_id")
        _require_str(self.state, "state")
        _require_bool(self.available, "available")
        object.__setattr__(
            self,
            "current_power_w",
            _require_optional_float(self.current_power_w, "current_power_w"),
        )
        _require_str(self.source, "source")

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        m = _check_keys(
            data,
            required=("entity_id", "state", "available", "source"),
            optional=("current_power_w",),
            context="EntityStatePayload",
        )
        return cls(
            entity_id=m["entity_id"],
            state=m["state"],
            available=m["available"],
            current_power_w=m.get("current_power_w"),
            source=m["source"],
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "entity_id": self.entity_id,
            "state": self.state,
            "available": self.available,
            "current_power_w": self.current_power_w,
            "source": self.source,
        }


@dataclass(frozen=True, slots=True)
class ManualOverridePayload:
    """Payload for `manual_override`."""

    entity_id: str
    old_state: str
    new_state: str
    ha_context_id: str

    def __post_init__(self) -> None:
        _require_entity_id(self.entity_id, "entity_id")
        _require_str(self.old_state, "old_state")
        _require_str(self.new_state, "new_state")
        _require_str(self.ha_context_id, "ha_context_id")

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        m = _check_keys(
            data,
            required=("entity_id", "old_state", "new_state", "ha_context_id"),
            context="ManualOverridePayload",
        )
        return cls(
            entity_id=m["entity_id"],
            old_state=m["old_state"],
            new_state=m["new_state"],
            ha_context_id=m["ha_context_id"],
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "entity_id": self.entity_id,
            "old_state": self.old_state,
            "new_state": self.new_state,
            "ha_context_id": self.ha_context_id,
        }


@dataclass(frozen=True, slots=True)
class TelemetryPayload:
    """Payload for `telemetry`."""

    pv_power_w: float
    battery_soc_pct: float
    battery_power_w: float
    grid_power_w: float
    home_load_w: float
    grid_available: bool
    pv_energy_total_kwh: float
    grid_import_total_kwh: float
    battery_discharge_total_kwh: float
    optimizer_enabled: bool
    operating_mode: OperatingMode
    active_shed_level: int
    load_shedding_active: bool
    license_status: LicenseStatus

    def __post_init__(self) -> None:
        object.__setattr__(self, "pv_power_w", _require_float(self.pv_power_w, "pv_power_w"))
        object.__setattr__(
            self,
            "battery_soc_pct",
            _require_float(self.battery_soc_pct, "battery_soc_pct", min_value=0.0, max_value=100.0),
        )
        object.__setattr__(
            self, "battery_power_w", _require_float(self.battery_power_w, "battery_power_w")
        )
        object.__setattr__(
            self, "grid_power_w", _require_float(self.grid_power_w, "grid_power_w")
        )
        object.__setattr__(
            self, "home_load_w", _require_float(self.home_load_w, "home_load_w", min_value=0.0)
        )
        _require_bool(self.grid_available, "grid_available")
        object.__setattr__(
            self,
            "pv_energy_total_kwh",
            _require_float(self.pv_energy_total_kwh, "pv_energy_total_kwh", min_value=0.0),
        )
        object.__setattr__(
            self,
            "grid_import_total_kwh",
            _require_float(self.grid_import_total_kwh, "grid_import_total_kwh", min_value=0.0),
        )
        object.__setattr__(
            self,
            "battery_discharge_total_kwh",
            _require_float(
                self.battery_discharge_total_kwh,
                "battery_discharge_total_kwh",
                min_value=0.0,
            ),
        )
        _require_bool(self.optimizer_enabled, "optimizer_enabled")
        _require_literal(self.operating_mode, _OPERATING_MODES, "operating_mode")
        _require_int(self.active_shed_level, "active_shed_level", min_value=0, max_value=4)
        _require_bool(self.load_shedding_active, "load_shedding_active")
        _require_literal(self.license_status, _LICENSE_STATUSES, "license_status")

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        m = _check_keys(
            data,
            required=(
                "pv_power_w",
                "battery_soc_pct",
                "battery_power_w",
                "grid_power_w",
                "home_load_w",
                "grid_available",
                "pv_energy_total_kwh",
                "grid_import_total_kwh",
                "battery_discharge_total_kwh",
                "optimizer_enabled",
                "operating_mode",
                "active_shed_level",
                "load_shedding_active",
                "license_status",
            ),
            context="TelemetryPayload",
        )
        return cls(
            pv_power_w=m["pv_power_w"],
            battery_soc_pct=m["battery_soc_pct"],
            battery_power_w=m["battery_power_w"],
            grid_power_w=m["grid_power_w"],
            home_load_w=m["home_load_w"],
            grid_available=m["grid_available"],
            pv_energy_total_kwh=m["pv_energy_total_kwh"],
            grid_import_total_kwh=m["grid_import_total_kwh"],
            battery_discharge_total_kwh=m["battery_discharge_total_kwh"],
            optimizer_enabled=m["optimizer_enabled"],
            operating_mode=cast(OperatingMode, m["operating_mode"]),
            active_shed_level=m["active_shed_level"],
            load_shedding_active=m["load_shedding_active"],
            license_status=cast(LicenseStatus, m["license_status"]),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "pv_power_w": self.pv_power_w,
            "battery_soc_pct": self.battery_soc_pct,
            "battery_power_w": self.battery_power_w,
            "grid_power_w": self.grid_power_w,
            "home_load_w": self.home_load_w,
            "grid_available": self.grid_available,
            "pv_energy_total_kwh": self.pv_energy_total_kwh,
            "grid_import_total_kwh": self.grid_import_total_kwh,
            "battery_discharge_total_kwh": self.battery_discharge_total_kwh,
            "optimizer_enabled": self.optimizer_enabled,
            "operating_mode": self.operating_mode,
            "active_shed_level": self.active_shed_level,
            "load_shedding_active": self.load_shedding_active,
            "license_status": self.license_status,
        }


@dataclass(frozen=True, slots=True)
class CommandPayload:
    """Payload for `command`."""

    cmd_id: str
    target_entity: str
    domain: str
    service: str
    reason: str
    release_on_disconnect: bool
    service_data: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require_str(self.cmd_id, "cmd_id")
        target = _require_entity_id(self.target_entity, "target_entity")
        dom = _require_str(self.domain, "domain")
        if dom != target.split(".", 1)[0]:
            raise ProtocolValidationError(
                f"domain {dom!r} does not match target_entity {target!r}"
            )
        _require_str(self.service, "service")
        if not isinstance(self.service_data, dict):
            raise ProtocolValidationError("service_data must be a JSON object")
        for key in self.service_data:
            if not isinstance(key, str):
                raise ProtocolValidationError("service_data keys must be strings")
        object.__setattr__(self, "service_data", dict(self.service_data))
        _require_str(self.reason, "reason")
        _require_bool(self.release_on_disconnect, "release_on_disconnect")

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        m = _check_keys(
            data,
            required=(
                "cmd_id",
                "target_entity",
                "domain",
                "service",
                "reason",
                "release_on_disconnect",
            ),
            optional=("service_data",),
            context="CommandPayload",
        )
        return cls(
            cmd_id=m["cmd_id"],
            target_entity=m["target_entity"],
            domain=m["domain"],
            service=m["service"],
            service_data=m.get("service_data", {}),
            reason=m["reason"],
            release_on_disconnect=m["release_on_disconnect"],
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "cmd_id": self.cmd_id,
            "target_entity": self.target_entity,
            "domain": self.domain,
            "service": self.service,
            "service_data": dict(self.service_data),
            "reason": self.reason,
            "release_on_disconnect": self.release_on_disconnect,
        }


@dataclass(frozen=True, slots=True)
class CommandAckPayload:
    """Payload for `command_ack`."""

    cmd_id: str
    status: CommandAckStatus
    latency_ms: int
    error: str | None = None
    resulting_state: str | None = None

    def __post_init__(self) -> None:
        _require_str(self.cmd_id, "cmd_id")
        _require_literal(self.status, _COMMAND_ACK_STATUSES, "status")
        _require_optional_str(self.error, "error")
        _require_optional_str(self.resulting_state, "resulting_state")
        _require_int(self.latency_ms, "latency_ms", min_value=0)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        m = _check_keys(
            data,
            required=("cmd_id", "status", "latency_ms"),
            optional=("error", "resulting_state"),
            context="CommandAckPayload",
        )
        return cls(
            cmd_id=m["cmd_id"],
            status=cast(CommandAckStatus, m["status"]),
            error=m.get("error"),
            resulting_state=m.get("resulting_state"),
            latency_ms=m["latency_ms"],
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "cmd_id": self.cmd_id,
            "status": self.status,
            "error": self.error,
            "resulting_state": self.resulting_state,
            "latency_ms": self.latency_ms,
        }


@dataclass(frozen=True, slots=True)
class ControlUpdatePayload:
    """Payload for `control_update`."""

    optimizer_enabled: bool | None = None
    operating_mode: OperatingMode | None = None

    def __post_init__(self) -> None:
        _require_optional_bool(self.optimizer_enabled, "optimizer_enabled")
        if self.operating_mode is not None:
            _require_literal(self.operating_mode, _OPERATING_MODES, "operating_mode")
        if self.optimizer_enabled is None and self.operating_mode is None:
            raise ProtocolValidationError(
                "control_update requires at least one of optimizer_enabled or operating_mode"
            )

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        m = _check_keys(
            data,
            required=(),
            optional=("optimizer_enabled", "operating_mode"),
            context="ControlUpdatePayload",
        )
        return cls(
            optimizer_enabled=m.get("optimizer_enabled"),
            operating_mode=cast(OperatingMode | None, m.get("operating_mode")),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "optimizer_enabled": self.optimizer_enabled,
            "operating_mode": self.operating_mode,
        }


@dataclass(frozen=True, slots=True)
class HeartbeatPayload:
    """Payload for `ping` and `pong`."""

    seq: int

    def __post_init__(self) -> None:
        _require_int(self.seq, "seq", min_value=0)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        m = _check_keys(data, required=("seq",), context="HeartbeatPayload")
        return cls(seq=m["seq"])

    def to_dict(self) -> dict[str, Any]:
        return {"seq": self.seq}


@dataclass(frozen=True, slots=True)
class CapabilitiesSyncMessage:
    """WebSocket frame for `capabilities_sync`."""

    ts: datetime
    payload: CapabilitiesSyncPayload
    type: Literal["capabilities_sync"] = "capabilities_sync"

    def __post_init__(self) -> None:
        if self.type != "capabilities_sync":
            raise ProtocolValidationError("type must be 'capabilities_sync'")
        object.__setattr__(self, "ts", parse_utc_ts(self.ts))
        if not isinstance(self.payload, CapabilitiesSyncPayload):
            raise ProtocolValidationError("payload must be CapabilitiesSyncPayload")

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        m = _check_keys(
            data,
            required=("type", "ts", "payload"),
            context="CapabilitiesSyncMessage",
        )
        if m["type"] != "capabilities_sync":
            raise ProtocolValidationError("type must be 'capabilities_sync'")
        return cls(
            type="capabilities_sync",
            ts=parse_utc_ts(m["ts"]),
            payload=CapabilitiesSyncPayload.from_dict(m["payload"]),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "ts": format_utc_ts(self.ts),
            "payload": self.payload.to_dict(),
        }


@dataclass(frozen=True, slots=True)
class EntityStateMessage:
    """WebSocket frame for `entity_state`."""

    ts: datetime
    payload: EntityStatePayload
    type: Literal["entity_state"] = "entity_state"

    def __post_init__(self) -> None:
        if self.type != "entity_state":
            raise ProtocolValidationError("type must be 'entity_state'")
        object.__setattr__(self, "ts", parse_utc_ts(self.ts))
        if not isinstance(self.payload, EntityStatePayload):
            raise ProtocolValidationError("payload must be EntityStatePayload")

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        m = _check_keys(data, required=("type", "ts", "payload"), context="EntityStateMessage")
        if m["type"] != "entity_state":
            raise ProtocolValidationError("type must be 'entity_state'")
        return cls(
            type="entity_state",
            ts=parse_utc_ts(m["ts"]),
            payload=EntityStatePayload.from_dict(m["payload"]),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "ts": format_utc_ts(self.ts),
            "payload": self.payload.to_dict(),
        }


@dataclass(frozen=True, slots=True)
class ManualOverrideMessage:
    """WebSocket frame for `manual_override`."""

    ts: datetime
    payload: ManualOverridePayload
    type: Literal["manual_override"] = "manual_override"

    def __post_init__(self) -> None:
        if self.type != "manual_override":
            raise ProtocolValidationError("type must be 'manual_override'")
        object.__setattr__(self, "ts", parse_utc_ts(self.ts))
        if not isinstance(self.payload, ManualOverridePayload):
            raise ProtocolValidationError("payload must be ManualOverridePayload")

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        m = _check_keys(data, required=("type", "ts", "payload"), context="ManualOverrideMessage")
        if m["type"] != "manual_override":
            raise ProtocolValidationError("type must be 'manual_override'")
        return cls(
            type="manual_override",
            ts=parse_utc_ts(m["ts"]),
            payload=ManualOverridePayload.from_dict(m["payload"]),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "ts": format_utc_ts(self.ts),
            "payload": self.payload.to_dict(),
        }


@dataclass(frozen=True, slots=True)
class TelemetryMessage:
    """WebSocket frame for `telemetry`."""

    ts: datetime
    payload: TelemetryPayload
    type: Literal["telemetry"] = "telemetry"

    def __post_init__(self) -> None:
        if self.type != "telemetry":
            raise ProtocolValidationError("type must be 'telemetry'")
        object.__setattr__(self, "ts", parse_utc_ts(self.ts))
        if not isinstance(self.payload, TelemetryPayload):
            raise ProtocolValidationError("payload must be TelemetryPayload")

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        m = _check_keys(data, required=("type", "ts", "payload"), context="TelemetryMessage")
        if m["type"] != "telemetry":
            raise ProtocolValidationError("type must be 'telemetry'")
        return cls(
            type="telemetry",
            ts=parse_utc_ts(m["ts"]),
            payload=TelemetryPayload.from_dict(m["payload"]),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "ts": format_utc_ts(self.ts),
            "payload": self.payload.to_dict(),
        }


@dataclass(frozen=True, slots=True)
class CommandMessage:
    """WebSocket frame for `command`."""

    ts: datetime
    payload: CommandPayload
    type: Literal["command"] = "command"

    def __post_init__(self) -> None:
        if self.type != "command":
            raise ProtocolValidationError("type must be 'command'")
        object.__setattr__(self, "ts", parse_utc_ts(self.ts))
        if not isinstance(self.payload, CommandPayload):
            raise ProtocolValidationError("payload must be CommandPayload")

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        m = _check_keys(data, required=("type", "ts", "payload"), context="CommandMessage")
        if m["type"] != "command":
            raise ProtocolValidationError("type must be 'command'")
        return cls(
            type="command",
            ts=parse_utc_ts(m["ts"]),
            payload=CommandPayload.from_dict(m["payload"]),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "ts": format_utc_ts(self.ts),
            "payload": self.payload.to_dict(),
        }


@dataclass(frozen=True, slots=True)
class CommandAckMessage:
    """WebSocket frame for `command_ack`."""

    ts: datetime
    payload: CommandAckPayload
    type: Literal["command_ack"] = "command_ack"

    def __post_init__(self) -> None:
        if self.type != "command_ack":
            raise ProtocolValidationError("type must be 'command_ack'")
        object.__setattr__(self, "ts", parse_utc_ts(self.ts))
        if not isinstance(self.payload, CommandAckPayload):
            raise ProtocolValidationError("payload must be CommandAckPayload")

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        m = _check_keys(data, required=("type", "ts", "payload"), context="CommandAckMessage")
        if m["type"] != "command_ack":
            raise ProtocolValidationError("type must be 'command_ack'")
        return cls(
            type="command_ack",
            ts=parse_utc_ts(m["ts"]),
            payload=CommandAckPayload.from_dict(m["payload"]),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "ts": format_utc_ts(self.ts),
            "payload": self.payload.to_dict(),
        }


@dataclass(frozen=True, slots=True)
class ControlUpdateMessage:
    """WebSocket frame for `control_update`."""

    ts: datetime
    payload: ControlUpdatePayload
    type: Literal["control_update"] = "control_update"

    def __post_init__(self) -> None:
        if self.type != "control_update":
            raise ProtocolValidationError("type must be 'control_update'")
        object.__setattr__(self, "ts", parse_utc_ts(self.ts))
        if not isinstance(self.payload, ControlUpdatePayload):
            raise ProtocolValidationError("payload must be ControlUpdatePayload")

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        m = _check_keys(data, required=("type", "ts", "payload"), context="ControlUpdateMessage")
        if m["type"] != "control_update":
            raise ProtocolValidationError("type must be 'control_update'")
        return cls(
            type="control_update",
            ts=parse_utc_ts(m["ts"]),
            payload=ControlUpdatePayload.from_dict(m["payload"]),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "ts": format_utc_ts(self.ts),
            "payload": self.payload.to_dict(),
        }


@dataclass(frozen=True, slots=True)
class PingMessage:
    """WebSocket frame for `ping`."""

    ts: datetime
    payload: HeartbeatPayload
    type: Literal["ping"] = "ping"

    def __post_init__(self) -> None:
        if self.type != "ping":
            raise ProtocolValidationError("type must be 'ping'")
        object.__setattr__(self, "ts", parse_utc_ts(self.ts))
        if not isinstance(self.payload, HeartbeatPayload):
            raise ProtocolValidationError("payload must be HeartbeatPayload")

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        m = _check_keys(data, required=("type", "ts", "payload"), context="PingMessage")
        if m["type"] != "ping":
            raise ProtocolValidationError("type must be 'ping'")
        return cls(
            type="ping",
            ts=parse_utc_ts(m["ts"]),
            payload=HeartbeatPayload.from_dict(m["payload"]),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "ts": format_utc_ts(self.ts),
            "payload": self.payload.to_dict(),
        }


@dataclass(frozen=True, slots=True)
class PongMessage:
    """WebSocket frame for `pong`."""

    ts: datetime
    payload: HeartbeatPayload
    type: Literal["pong"] = "pong"

    def __post_init__(self) -> None:
        if self.type != "pong":
            raise ProtocolValidationError("type must be 'pong'")
        object.__setattr__(self, "ts", parse_utc_ts(self.ts))
        if not isinstance(self.payload, HeartbeatPayload):
            raise ProtocolValidationError("payload must be HeartbeatPayload")

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        m = _check_keys(data, required=("type", "ts", "payload"), context="PongMessage")
        if m["type"] != "pong":
            raise ProtocolValidationError("type must be 'pong'")
        return cls(
            type="pong",
            ts=parse_utc_ts(m["ts"]),
            payload=HeartbeatPayload.from_dict(m["payload"]),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "ts": format_utc_ts(self.ts),
            "payload": self.payload.to_dict(),
        }


WSMessage = (
    CapabilitiesSyncMessage
    | EntityStateMessage
    | ManualOverrideMessage
    | TelemetryMessage
    | CommandMessage
    | CommandAckMessage
    | ControlUpdateMessage
    | PingMessage
    | PongMessage
)

_WS_MESSAGE_PARSERS: dict[str, type[WSMessage]] = {
    "capabilities_sync": CapabilitiesSyncMessage,
    "entity_state": EntityStateMessage,
    "manual_override": ManualOverrideMessage,
    "telemetry": TelemetryMessage,
    "command": CommandMessage,
    "command_ack": CommandAckMessage,
    "control_update": ControlUpdateMessage,
    "ping": PingMessage,
    "pong": PongMessage,
}


def parse_ws_message(raw: Mapping[str, Any] | str | bytes) -> WSMessage:
    """Validate and parse a WebSocket envelope from a JSON string/bytes or mapping."""
    if isinstance(raw, bytes):
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ProtocolValidationError("invalid UTF-8 JSON bytes") from exc
        try:
            parsed: Any = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ProtocolValidationError(f"invalid JSON payload: {exc}") from exc
    elif isinstance(raw, str):
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ProtocolValidationError(f"invalid JSON payload: {exc}") from exc
    elif isinstance(raw, Mapping):
        parsed = raw
    else:
        raise TypeError("raw message must be a mapping, str, or bytes")

    if not isinstance(parsed, Mapping):
        raise ProtocolValidationError("WebSocket message must be a JSON object")
    msg_type = parsed.get("type")
    if not isinstance(msg_type, str) or msg_type not in _WS_MESSAGE_PARSERS:
        raise ProtocolValidationError(f"unsupported or missing message type: {msg_type!r}")
    return _WS_MESSAGE_PARSERS[msg_type].from_dict(parsed)


def dump_ws_message(msg: WSMessage) -> dict[str, Any]:
    """Serialize a validated WebSocket message into a JSON-compatible dictionary."""
    return msg.to_dict()


def dump_ws_message_json(msg: WSMessage) -> str:
    """Serialize a validated WebSocket message into a JSON string."""
    return json.dumps(msg.to_dict())
