"""Unit tests for AmpFlux HA zero-dependency protocol models."""

from __future__ import annotations

import ast
import sys
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from custom_components.ampflux.protocol import (
    CapabilitiesSyncMessage,
    CommandAckMessage,
    CommandMessage,
    ControlUpdateMessage,
    DeviceInfoResponse,
    EntityStateMessage,
    ManualOverrideMessage,
    MdnsTxtRecord,
    PairConfirmRequest,
    PairConfirmResponse,
    PingMessage,
    PongMessage,
    ProtocolValidationError,
    TelemetryMessage,
    dump_ws_message,
    dump_ws_message_json,
    mdns_instance_name,
    parse_ws_message,
)


def test_ha_protocol_uses_only_stdlib_and_local_const() -> None:
    protocol_path = (
        Path(__file__).resolve().parents[1]
        / "custom_components"
        / "ampflux"
        / "protocol.py"
    )
    tree = ast.parse(protocol_path.read_text(encoding="utf-8"))
    allowed_stdlib = sys.stdlib_module_names

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                top_level = alias.name.split(".", 1)[0]
                assert top_level in allowed_stdlib, f"Non-stdlib import: {alias.name}"
        elif isinstance(node, ast.ImportFrom):
            if node.level > 0:
                assert node.level == 1 and node.module == "const"
            else:
                assert node.module is not None
                top_level = node.module.split(".", 1)[0]
                assert top_level in allowed_stdlib, f"Non-stdlib import: {node.module}"


def test_mdns_txt_and_instance_name() -> None:
    record = MdnsTxtRecord.from_dict(
        {
            "device_id": "af-edge-001a2b3c",
            "hw_model": "AF-SIM",
            "fw_version": "0.1.0",
        }
    )
    assert record.protocol_version == "1"
    assert mdns_instance_name(record.device_id) == "AmpFlux-2b3c._ampflux._tcp.local."

    with pytest.raises(ProtocolValidationError):
        mdns_instance_name("abc")


def test_rest_pairing_models() -> None:
    info = DeviceInfoResponse.from_dict(
        {
            "device_id": "af-edge-001a2b3c",
            "device_name": "AmpFlux Edge Box",
            "hw_model": "AF-SIM",
            "fw_version": "0.1.0",
            "protocol_version": 1,
            "paired": False,
        }
    )
    assert info.paired is False
    assert info.to_dict()["protocol_version"] == 1

    req = PairConfirmRequest.from_dict(
        {
            "pairing_code": "482910",
            "client_id": "ha-instance-uuid",
            "client_name": "Home Assistant",
        }
    )
    assert req.to_dict()["pairing_code"] == "482910"

    resp = PairConfirmResponse(
        bearer_token="af_tok_live_9c8f",
        device_id="af-edge-001a2b3c",
    )
    assert resp.ws_path == "/ws/ha"


def test_timestamp_normalization_to_utc_z() -> None:
    offset_tz = timezone(timedelta(hours=-5))
    dt = datetime(2026, 12, 11, 19, 0, 0, tzinfo=offset_tz)
    msg = parse_ws_message(
        {
            "type": "pong",
            "ts": dt.isoformat(),
            "payload": {"seq": 7},
        }
    )
    assert isinstance(msg, PongMessage)
    assert msg.ts == datetime(2026, 12, 12, 0, 0, 0, tzinfo=UTC)
    assert dump_ws_message(msg)["ts"] == "2026-12-12T00:00:00Z"


def test_all_ws_message_models_parse_and_dump_json() -> None:
    samples = [
        {
            "type": "capabilities_sync",
            "ts": "2026-12-12T00:00:00Z",
            "payload": {
                "entities": [
                    {
                        "entity_id": "switch.ev_charger_breaker",
                        "domain": "switch",
                        "friendly_name": "EV Charger Breaker",
                        "state": "on",
                        "available": True,
                        "power_sensor_entity_id": None,
                        "current_power_w": None,
                    }
                ]
            },
        },
        {
            "type": "entity_state",
            "ts": "2026-12-12T00:00:05Z",
            "payload": {
                "entity_id": "switch.ev_charger_breaker",
                "state": "off",
                "available": True,
                "current_power_w": 0.0,
                "source": "ampflux_command",
            },
        },
        {
            "type": "manual_override",
            "ts": "2026-12-12T00:01:12Z",
            "payload": {
                "entity_id": "switch.ev_charger_breaker",
                "old_state": "off",
                "new_state": "on",
                "ha_context_id": "01JEX123",
            },
        },
        {
            "type": "telemetry",
            "ts": "2026-12-12T00:00:02Z",
            "payload": {
                "pv_power_w": 4200.0,
                "battery_soc_pct": 64.5,
                "battery_power_w": -1800.0,
                "grid_power_w": 0.0,
                "home_load_w": 6000.0,
                "grid_available": False,
                "pv_energy_total_kwh": 1245.6,
                "grid_import_total_kwh": 412.3,
                "battery_discharge_total_kwh": 880.1,
                "optimizer_enabled": True,
                "operating_mode": "auto",
                "active_shed_level": 4,
                "load_shedding_active": True,
                "license_status": "valid_offline_grace",
            },
        },
        {
            "type": "command",
            "ts": "2026-12-12T00:00:03Z",
            "payload": {
                "cmd_id": "cmd_9f2c8a10",
                "target_entity": "switch.ev_charger_breaker",
                "domain": "switch",
                "service": "turn_off",
                "service_data": {},
                "reason": "grid_off_battery_soc_below_40",
                "release_on_disconnect": True,
            },
        },
        {
            "type": "command_ack",
            "ts": "2026-12-12T00:00:03Z",
            "payload": {
                "cmd_id": "cmd_9f2c8a10",
                "status": "rejected_not_allowlisted",
                "error": "Entity not in allowlist",
                "resulting_state": None,
                "latency_ms": 2,
            },
        },
        {
            "type": "control_update",
            "ts": "2026-12-12T00:05:00Z",
            "payload": {
                "optimizer_enabled": True,
                "operating_mode": None,
            },
        },
        {"type": "ping", "ts": "2026-12-12T00:05:10Z", "payload": {"seq": 0}},
        {"type": "pong", "ts": "2026-12-12T00:05:10Z", "payload": {"seq": 0}},
    ]
    expected_types = (
        CapabilitiesSyncMessage,
        EntityStateMessage,
        ManualOverrideMessage,
        TelemetryMessage,
        CommandMessage,
        CommandAckMessage,
        ControlUpdateMessage,
        PingMessage,
        PongMessage,
    )

    for sample, expected_cls in zip(samples, expected_types, strict=True):
        parsed = parse_ws_message(sample)
        assert isinstance(parsed, expected_cls)
        raw_json = dump_ws_message_json(parsed)
        reparsed = parse_ws_message(raw_json.encode("utf-8"))
        assert dump_ws_message(reparsed) == sample


def test_negative_validation_cases() -> None:
    with pytest.raises(ProtocolValidationError):
        parse_ws_message(b"\xff\xfe")

    with pytest.raises(ProtocolValidationError):
        parse_ws_message("[1, 2, 3]")

    with pytest.raises(ProtocolValidationError):
        PairConfirmRequest(pairing_code="abcdef", client_id="ha", client_name="HA")

    with pytest.raises(TypeError):
        parse_ws_message(123)  # type: ignore[arg-type]
