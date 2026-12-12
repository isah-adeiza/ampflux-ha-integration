"""End-to-end integration tests for Coordinator, Entities, Diagnostics, Reauth, and Unload."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import pytest
from aiohttp import web
from ha_harness import FakeConfigEntry, FakeHomeAssistant
from homeassistant.components.sensor import SensorStateClass
from homeassistant.const import CONF_HOST, CONF_PORT

from custom_components.ampflux import async_setup_entry, async_unload_entry
from custom_components.ampflux.binary_sensor import AmpFluxBinarySensor
from custom_components.ampflux.const import (
    CONF_BEARER_TOKEN,
    CONF_DEVICE_ID,
    CONF_DEVICE_NAME,
    CONF_FAILSAFE_TIMEOUT_S,
    CONF_FW_VERSION,
    CONF_HW_MODEL,
    CONF_MANAGED_ENTITIES,
    CONF_POWER_SENSORS,
    CONF_WS_PATH,
    WS_CLOSE_AUTH_FAILED,
)
from custom_components.ampflux.diagnostics import async_get_config_entry_diagnostics
from custom_components.ampflux.protocol import (
    CommandMessage,
    CommandPayload,
    TelemetryMessage,
    TelemetryPayload,
    dump_ws_message_json,
    parse_ws_message,
)
from custom_components.ampflux.select import AmpFluxOperatingModeSelect
from custom_components.ampflux.sensor import AmpFluxSensor
from custom_components.ampflux.switch import AmpFluxOptimizerSwitch


@dataclass
class MockEdgeServerState:
    received_messages: list[Any] = field(default_factory=list)
    active_ws: web.WebSocketResponse | None = None
    reject_ws_4001: bool = False
    device_id: str = "af-edge-001a2b3c"


@pytest.fixture
async def mock_edge_ws_server() -> AsyncIterator[tuple[str, int, MockEdgeServerState]]:
    state = MockEdgeServerState()

    async def handle_info(request: web.Request) -> web.Response:
        del request
        return web.json_response(
            {
                "device_id": state.device_id,
                "device_name": "AmpFlux Edge Box",
                "hw_model": "AF-SIM",
                "fw_version": "0.1.0",
                "protocol_version": 1,
                "paired": True,
            }
        )

    async def handle_ws(request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        if state.reject_ws_4001:
            await ws.close(code=WS_CLOSE_AUTH_FAILED, message=b"Unauthorized")
            return ws

        state.active_ws = ws
        async for msg in ws:
            if msg.type == web.WSMsgType.TEXT:
                state.received_messages.append(parse_ws_message(msg.data))
            elif msg.type in (web.WSMsgType.CLOSE, web.WSMsgType.ERROR):
                break
        if state.active_ws is ws:
            state.active_ws = None
        return ws

    app = web.Application()
    app.router.add_get("/api/v1/info", handle_info)
    app.router.add_get("/ws/ha", handle_ws)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]  # type: ignore[union-attr]
    try:
        yield "127.0.0.1", int(port), state
    finally:
        if state.active_ws is not None and not state.active_ws.closed:
            await state.active_ws.close()
        await runner.cleanup()


async def _wait_until(predicate: Any, timeout: float = 3.0) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        if predicate():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("Condition not met within timeout")


def _make_entry(host: str, port: int, *, failsafe_timeout_s: int = 1) -> FakeConfigEntry[Any]:
    return FakeConfigEntry(
        entry_id="entry_1",
        unique_id="af-edge-001a2b3c",
        data={
            CONF_HOST: host,
            CONF_PORT: port,
            CONF_DEVICE_ID: "af-edge-001a2b3c",
            CONF_DEVICE_NAME: "AmpFlux Edge Box",
            CONF_HW_MODEL: "AF-SIM",
            CONF_FW_VERSION: "0.1.0",
            CONF_BEARER_TOKEN: "af_tok_live_secret_xyz",
            CONF_WS_PATH: "/ws/ha",
        },
        options={
            CONF_MANAGED_ENTITIES: ["switch.ev_charger"],
            CONF_POWER_SENSORS: ["sensor.ev_charger_power"],
            CONF_FAILSAFE_TIMEOUT_S: failsafe_timeout_s,
        },
    )


async def test_setup_entities_commands_failsafe_diagnostics_and_unload(
    hass: FakeHomeAssistant,
    mock_edge_ws_server: tuple[str, int, MockEdgeServerState],
) -> None:
    host, port, srv = mock_edge_ws_server
    hass.states.async_set("switch.ev_charger", "on", {"friendly_name": "EV Charger"})
    hass.states.async_set("sensor.ev_charger_power", "6500")

    entry = _make_entry(host, port, failsafe_timeout_s=1)
    entry.options[CONF_FAILSAFE_TIMEOUT_S] = 0.15  # fast failsafe for unit test
    hass.config_entries.add_entry(entry)

    assert await async_setup_entry(hass, entry) is True  # type: ignore[arg-type]
    assert entry.runtime_data is not None

    # Wait for WS connect & initial capabilities_sync
    await _wait_until(lambda: srv.active_ws is not None and len(srv.received_messages) >= 1)
    assert srv.received_messages[0].type == "capabilities_sync"

    # Push telemetry frame from Edge -> verifies all 15 entities
    tel = TelemetryPayload(
        pv_power_w=4200.0,
        battery_soc_pct=64.5,
        battery_power_w=-1800.0,
        grid_power_w=0.0,
        home_load_w=6000.0,
        grid_available=False,
        pv_energy_total_kwh=1245.6,
        grid_import_total_kwh=412.3,
        battery_discharge_total_kwh=880.1,
        optimizer_enabled=True,
        operating_mode="auto",
        active_shed_level=4,
        load_shedding_active=True,
        license_status="valid_offline_grace",
    )
    assert srv.active_ws is not None
    await srv.active_ws.send_str(
        dump_ws_message_json(TelemetryMessage(ts=datetime.now(UTC), payload=tel))
    )
    await _wait_until(lambda: entry.runtime_data.coordinator.data.telemetry is not None)

    entities = hass.config_entries.entities_by_entry[entry.entry_id]
    sensors = {
        e.entity_description.key: e for e in entities if isinstance(e, AmpFluxSensor)
    }
    binaries = {
        e.entity_description.key: e for e in entities if isinstance(e, AmpFluxBinarySensor)
    }
    switches = [e for e in entities if isinstance(e, AmpFluxOptimizerSwitch)]
    selects = [e for e in entities if isinstance(e, AmpFluxOperatingModeSelect)]

    assert len(sensors) == 10
    assert len(binaries) == 3
    assert len(switches) == 1
    assert len(selects) == 1

    assert sensors["pv_power_w"].native_value == 4200.0
    assert sensors["battery_soc_pct"].native_value == 64.5
    assert sensors["optimizer_status"].native_value == "shedding"
    assert (
        sensors["pv_energy_total_kwh"].entity_description.state_class
        == SensorStateClass.TOTAL_INCREASING
    )
    assert sensors["pv_energy_total_kwh"].native_value == 1245.6
    assert binaries["edge_connected"].is_on is True
    assert binaries["grid_available"].is_on is False
    assert binaries["load_shedding_active"].is_on is True
    assert switches[0].is_on is True
    assert selects[0].current_option == "auto"

    # Toggle HA switch & select -> sends control_update frames
    await switches[0].async_turn_off()
    await selects[0].async_select_option("manual")
    await _wait_until(
        lambda: sum(1 for m in srv.received_messages if m.type == "control_update") == 2
    )

    # Edge sends shed command -> HA turns off EV charger & sends command_ack
    await srv.active_ws.send_str(
        dump_ws_message_json(
            CommandMessage(
                ts=datetime.now(UTC),
                payload=CommandPayload(
                    cmd_id="cmd_shed_1",
                    target_entity="switch.ev_charger",
                    domain="switch",
                    service="turn_off",
                    service_data={},
                    reason="grid_off",
                    release_on_disconnect=True,
                ),
            )
        )
    )
    await _wait_until(
        lambda: any(m.type == "command_ack" for m in srv.received_messages)
    )
    assert hass.states.get("switch.ev_charger").state == "off"  # type: ignore[union-attr]

    # Diagnostics redacts bearer_token
    diag = await async_get_config_entry_diagnostics(hass, entry)  # type: ignore[arg-type]
    assert diag["entry"]["data"][CONF_BEARER_TOKEN] == "**REDACTED**"
    assert diag["actuator"]["allowlist"] == ["switch.ev_charger"]

    # Drop WebSocket -> telemetry entities become unavailable, failsafe releases lock
    await srv.active_ws.close()
    await _wait_until(lambda: binaries["edge_connected"].is_on is False)
    assert sensors["pv_power_w"].available is False
    assert binaries["edge_connected"].available is True

    # Wait for failsafe_timeout_s (0.15s) -> EV charger restored to 'on'
    await _wait_until(
        lambda: hass.states.get("switch.ev_charger").state == "on"  # type: ignore[union-attr]
    )

    # Clean unload cancels all tasks & listeners
    assert await async_unload_entry(hass, entry) is True  # type: ignore[arg-type]
    assert entry.runtime_data.coordinator._ws_task is None
    assert entry.runtime_data.actuator._unsub_state_listener is None


async def test_ws_4001_triggers_reauth(
    hass: FakeHomeAssistant,
    mock_edge_ws_server: tuple[str, int, MockEdgeServerState],
) -> None:
    host, port, srv = mock_edge_ws_server
    srv.reject_ws_4001 = True

    entry = _make_entry(host, port)
    hass.config_entries.add_entry(entry)
    assert await async_setup_entry(hass, entry) is True  # type: ignore[arg-type]

    await _wait_until(lambda: entry.reauth_started_count == 1)
    assert await async_unload_entry(hass, entry) is True  # type: ignore[arg-type]
