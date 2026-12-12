"""Tests for Zeroconf, manual user, pairing, reauth, reconfigure, and options flows."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

import pytest
from aiohttp import web
from ha_harness import AbortFlow, FakeConfigEntry, FakeHomeAssistant
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

from custom_components.ampflux.config_flow import AmpFluxConfigFlow
from custom_components.ampflux.const import (
    CONF_BEARER_TOKEN,
    CONF_DEVICE_ID,
    CONF_FAILSAFE_TIMEOUT_S,
    CONF_MANAGED_ENTITIES,
    CONF_PAIRING_CODE,
    CONF_POWER_SENSORS,
)


@dataclass
class MockEdgeState:
    device_id: str = "af-edge-001a2b3c"
    device_name: str = "AmpFlux Edge Box"
    valid_code: str = "482910"
    issued_token: str = "af_tok_live_abc123"
    rate_limited: bool = False
    unreachable: bool = False
    pair_calls: list[dict[str, Any]] = field(default_factory=list)


@pytest.fixture
async def mock_edge_http() -> AsyncIterator[tuple[str, int, MockEdgeState]]:
    state = MockEdgeState()

    async def handle_info(request: web.Request) -> web.Response:
        del request
        if state.unreachable:
            return web.Response(status=503)
        return web.json_response(
            {
                "device_id": state.device_id,
                "device_name": state.device_name,
                "hw_model": "AF-SIM",
                "fw_version": "0.1.0",
                "protocol_version": 1,
                "paired": False,
            }
        )

    async def handle_pair(request: web.Request) -> web.Response:
        body = await request.json()
        state.pair_calls.append(body)
        if state.rate_limited:
            return web.Response(status=429)
        if body.get("pairing_code") != state.valid_code:
            return web.Response(status=401)
        return web.json_response(
            {
                "bearer_token": state.issued_token,
                "device_id": state.device_id,
                "ws_path": "/ws/ha",
            }
        )

    app = web.Application()
    app.router.add_get("/api/v1/info", handle_info)
    app.router.add_post("/api/v1/pair/confirm", handle_pair)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]  # type: ignore[union-attr]
    try:
        yield "127.0.0.1", int(port), state
    finally:
        await runner.cleanup()


async def test_manual_user_pairing_and_entity_selection(
    hass: FakeHomeAssistant,
    mock_edge_http: tuple[str, int, MockEdgeState],
) -> None:
    host, port, state = mock_edge_http
    flow = AmpFluxConfigFlow()
    flow.hass = hass  # type: ignore[assignment]

    res1 = await flow.async_step_user()
    assert res1["type"] == "form"
    assert res1["step_id"] == "user"

    # Unreachable host shows cannot_connect
    res_bad = await flow.async_step_user({CONF_HOST: "127.0.0.1", CONF_PORT: 1})
    assert res_bad["type"] == "form"
    assert res_bad["errors"]["base"] == "cannot_connect"

    res2 = await flow.async_step_user({CONF_HOST: host, CONF_PORT: port})
    assert res2["type"] == "form"
    assert res2["step_id"] == "pair"

    # Non-6-digit code fails format check
    res_fmt = await flow.async_step_pair({CONF_PAIRING_CODE: "12ab"})
    assert res_fmt["errors"][CONF_PAIRING_CODE] == "invalid_pairing_code"

    # Wrong code returns invalid_auth
    res_auth = await flow.async_step_pair({CONF_PAIRING_CODE: "999999"})
    assert res_auth["errors"]["base"] == "invalid_auth"

    # Rate limit returns rate_limited
    state.rate_limited = True
    res_rl = await flow.async_step_pair({CONF_PAIRING_CODE: state.valid_code})
    assert res_rl["errors"]["base"] == "rate_limited"
    state.rate_limited = False

    # Valid code advances to entity allowlist selection
    res3 = await flow.async_step_pair({CONF_PAIRING_CODE: state.valid_code})
    assert res3["type"] == "form"
    assert res3["step_id"] == "configure_entities"

    res4 = await flow.async_step_configure_entities(
        {
            CONF_MANAGED_ENTITIES: ["switch.ev_charger"],
            CONF_POWER_SENSORS: ["sensor.ev_charger_power"],
            CONF_FAILSAFE_TIMEOUT_S: 45,
        }
    )
    assert res4["type"] == "create_entry"
    assert res4["data"][CONF_BEARER_TOKEN] == state.issued_token
    assert res4["data"][CONF_DEVICE_ID] == state.device_id
    assert res4["options"][CONF_MANAGED_ENTITIES] == ["switch.ev_charger"]
    assert res4["options"][CONF_POWER_SENSORS] == ["sensor.ev_charger_power"]
    assert res4["options"][CONF_FAILSAFE_TIMEOUT_S] == 45


async def test_zeroconf_discovery_and_duplicate_abort(
    hass: FakeHomeAssistant,
    mock_edge_http: tuple[str, int, MockEdgeState],
) -> None:
    host, port, state = mock_edge_http
    discovery = ZeroconfServiceInfo(
        host=host,
        port=port,
        hostname="af-edge.local.",
        type="_ampflux._tcp.local.",
        name="AmpFlux-2b3c._ampflux._tcp.local.",
        properties={"device_id": state.device_id, "protocol_version": "1"},
    )

    flow = AmpFluxConfigFlow()
    flow.hass = hass  # type: ignore[assignment]
    res1 = await flow.async_step_zeroconf(discovery)
    assert res1["type"] == "form"
    assert res1["step_id"] == "zeroconf_confirm"

    res2 = await flow.async_step_zeroconf_confirm({CONF_PAIRING_CODE: state.valid_code})
    assert res2["step_id"] == "configure_entities"

    # Existing entry with same unique_id aborts as already_configured
    existing: FakeConfigEntry[Any] = FakeConfigEntry(
        unique_id=state.device_id,
        data={CONF_HOST: "127.0.0.9", CONF_PORT: port, CONF_DEVICE_ID: state.device_id},
    )
    hass.config_entries.add_entry(existing)

    dup_flow = AmpFluxConfigFlow()
    dup_flow.hass = hass  # type: ignore[assignment]
    with pytest.raises(AbortFlow) as exc_info:
        await dup_flow.async_step_zeroconf(discovery)
    assert exc_info.value.reason == "already_configured"
    assert existing.data[CONF_HOST] == host


async def test_reauth_reconfigure_and_options_flows(
    hass: FakeHomeAssistant,
    mock_edge_http: tuple[str, int, MockEdgeState],
) -> None:
    host, port, state = mock_edge_http
    entry: FakeConfigEntry[Any] = FakeConfigEntry(
        unique_id=state.device_id,
        data={
            CONF_HOST: host,
            CONF_PORT: port,
            CONF_DEVICE_ID: state.device_id,
            CONF_BEARER_TOKEN: "old_token",
        },
        options={
            CONF_MANAGED_ENTITIES: ["switch.ev_charger"],
            CONF_POWER_SENSORS: [],
            CONF_FAILSAFE_TIMEOUT_S: 60,
        },
    )

    # Reauth flow replaces bearer token
    state.issued_token = "af_tok_live_rotated"
    reauth_flow = AmpFluxConfigFlow()
    reauth_flow.hass = hass  # type: ignore[assignment]
    reauth_flow._reauth_entry = entry  # type: ignore[attr-defined]
    res_form = await reauth_flow.async_step_reauth(entry.data)
    assert res_form["step_id"] == "reauth_confirm"
    res_done = await reauth_flow.async_step_reauth_confirm({CONF_PAIRING_CODE: state.valid_code})
    assert res_done["type"] == "abort"
    assert res_done["reason"] == "reauth_successful"
    assert entry.data[CONF_BEARER_TOKEN] == "af_tok_live_rotated"

    # Reconfigure flow verifies device_id match and updates host/port
    reconf_flow = AmpFluxConfigFlow()
    reconf_flow.hass = hass  # type: ignore[assignment]
    reconf_flow._reconfigure_entry = entry  # type: ignore[attr-defined]
    res_rec = await reconf_flow.async_step_reconfigure({CONF_HOST: host, CONF_PORT: port})
    assert res_rec["type"] == "abort"
    assert res_rec["reason"] == "reconfigure_successful"

    state.device_id = "af-edge-different"
    res_mismatch = await reconf_flow.async_step_reconfigure({CONF_HOST: host, CONF_PORT: port})
    assert res_mismatch["type"] == "abort"
    assert res_mismatch["reason"] == "device_mismatch"

    # Options flow updates allowlist and failsafe timeout
    opt_flow = AmpFluxConfigFlow.async_get_options_flow(entry)  # type: ignore[arg-type]
    opt_flow.hass = hass  # type: ignore[assignment]
    opt_flow.config_entry = entry  # type: ignore[assignment]
    res_opt = await opt_flow.async_step_init(
        {
            CONF_MANAGED_ENTITIES: ["switch.ev_charger", "switch.water_heater"],
            CONF_POWER_SENSORS: ["sensor.ev_charger_power"],
            CONF_FAILSAFE_TIMEOUT_S: 90,
        }
    )
    assert res_opt["type"] == "create_entry"
    assert res_opt["data"][CONF_MANAGED_ENTITIES] == [
        "switch.ev_charger",
        "switch.water_heater",
    ]
    assert res_opt["data"][CONF_FAILSAFE_TIMEOUT_S] == 90
