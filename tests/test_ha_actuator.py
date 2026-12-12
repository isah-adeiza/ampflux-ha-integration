"""Unit tests for AmpFluxActuator: allowlist guard, Context tracking, and failsafe release."""

from __future__ import annotations

from ha_harness import FakeContext, FakeHomeAssistant

from custom_components.ampflux.actuator import (
    AmpFluxActuator,
    ContextRingBuffer,
    infer_power_sensor_map,
)
from custom_components.ampflux.protocol import (
    CapabilitiesSyncMessage,
    CommandPayload,
    EntityStateMessage,
    ManualOverrideMessage,
    WSMessage,
)


class FakeClock:
    def __init__(self, initial: float = 100.0) -> None:
        self.now = initial

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def test_context_ring_buffer_ttl_and_capacity() -> None:
    clock = FakeClock()
    buf = ContextRingBuffer(ttl_s=15.0, max_size=2, clock=clock)
    buf.record("ctx_1")
    buf.record("ctx_2")
    assert buf.contains("ctx_1") is True

    buf.record("ctx_3")
    assert buf.contains("ctx_1") is False  # evicted by max_size=2
    assert buf.contains("ctx_2") is True
    assert buf.contains("ctx_3") is True

    clock.advance(16.0)
    assert buf.contains("ctx_2") is False
    assert buf.contains("ctx_3") is False


def test_power_sensor_map_inference() -> None:
    mapping = infer_power_sensor_map(
        ["switch.ev_charger", "switch.water_heater"],
        ["sensor.water_heater_power", "sensor.ev_charger_power"],
    )
    assert mapping == {
        "switch.ev_charger": "sensor.ev_charger_power",
        "switch.water_heater": "sensor.water_heater_power",
    }


async def test_allowlist_guard_and_unavailable_rejection(hass: FakeHomeAssistant) -> None:
    sent: list[WSMessage] = []

    async def _send(msg: WSMessage) -> None:
        sent.append(msg)

    hass.states.async_set("switch.allowed", "on", {"friendly_name": "Allowed"})
    hass.states.async_set("switch.secret_alarm", "on", {"friendly_name": "Alarm"})
    hass.states.async_set("switch.offline", "unavailable")

    actuator = AmpFluxActuator(
        hass,  # type: ignore[arg-type]
        allowlist=["switch.allowed", "switch.offline"],
        send_callback=_send,
    )

    # Non-allowlisted entity MUST be rejected with zero HA service calls
    ack_unauth = await actuator.async_handle_command(
        CommandPayload(
            cmd_id="cmd_1",
            target_entity="switch.secret_alarm",
            domain="switch",
            service="turn_off",
            service_data={},
            reason="shed",
            release_on_disconnect=True,
        )
    )
    assert ack_unauth.payload.status == "rejected_not_allowlisted"
    assert hass.services.calls == []

    # Unavailable entity returns entity_unavailable
    ack_unavail = await actuator.async_handle_command(
        CommandPayload(
            cmd_id="cmd_2",
            target_entity="switch.offline",
            domain="switch",
            service="turn_off",
            service_data={},
            reason="shed",
            release_on_disconnect=True,
        )
    )
    assert ack_unavail.payload.status == "entity_unavailable"
    assert hass.services.calls == []


async def test_context_tracking_manual_override_and_failsafe_release(
    hass: FakeHomeAssistant,
) -> None:
    sent: list[WSMessage] = []

    async def _send(msg: WSMessage) -> None:
        sent.append(msg)

    hass.states.async_set("switch.ev_charger", "on", {"friendly_name": "EV Charger"})
    hass.states.async_set("switch.pool_pump", "on", {"friendly_name": "Pool Pump"})
    hass.states.async_set("sensor.ev_charger_power", "6800")

    actuator = AmpFluxActuator(
        hass,  # type: ignore[arg-type]
        allowlist=["switch.ev_charger", "switch.pool_pump"],
        power_sensor_map={"switch.ev_charger": "sensor.ev_charger_power"},
        send_callback=_send,
    )
    await actuator.async_start_listeners()

    # 1. Capabilities sync includes power sensor reading
    await actuator.async_send_capabilities_sync()
    assert len(sent) == 1
    assert isinstance(sent[0], CapabilitiesSyncMessage)
    ev_cap = next(e for e in sent[0].payload.entities if e.entity_id == "switch.ev_charger")
    assert ev_cap.power_sensor_entity_id == "sensor.ev_charger_power"
    assert ev_cap.current_power_w == 6800.0
    sent.clear()

    # 2. AmpFlux command uses tracked Context -> emits entity_state, NOT manual_override
    ack1 = await actuator.async_handle_command(
        CommandPayload(
            cmd_id="cmd_ev_off",
            target_entity="switch.ev_charger",
            domain="switch",
            service="turn_off",
            service_data={},
            reason="grid_off",
            release_on_disconnect=True,
        )
    )
    assert ack1.payload.status == "ok"
    assert ack1.payload.resulting_state == "off"
    await hass.async_drain_tasks()
    assert len(sent) == 1
    assert isinstance(sent[0], EntityStateMessage)
    assert sent[0].payload.source == "ampflux_command"
    sent.clear()

    # 3. Shed pool_pump with release_on_disconnect=False
    ack2 = await actuator.async_handle_command(
        CommandPayload(
            cmd_id="cmd_pool_off",
            target_entity="switch.pool_pump",
            domain="switch",
            service="turn_off",
            service_data={},
            reason="grid_off",
            release_on_disconnect=False,
        )
    )
    assert ack2.payload.status == "ok"
    await hass.async_drain_tasks()
    sent.clear()

    # 4. Power sensor update emits entity_state with new watts
    hass.states.async_set("sensor.ev_charger_power", "0")
    await hass.async_drain_tasks()
    assert len(sent) == 1
    assert isinstance(sent[0], EntityStateMessage)
    assert sent[0].payload.entity_id == "switch.ev_charger"
    assert sent[0].payload.current_power_w == 0.0
    sent.clear()

    # 5. Human toggles pool_pump back ON with unrelated Context -> manual_override & lock cleared
    human_ctx = FakeContext(id="human_ctx_99")
    hass.states.async_set("switch.pool_pump", "on", context=human_ctx)
    await hass.async_drain_tasks()
    assert len(sent) == 1
    assert isinstance(sent[0], ManualOverrideMessage)
    assert sent[0].payload.entity_id == "switch.pool_pump"
    assert sent[0].payload.old_state == "off"
    assert sent[0].payload.new_state == "on"
    assert sent[0].payload.ha_context_id == "human_ctx_99"
    assert "switch.pool_pump" not in actuator.active_shed_locks
    sent.clear()

    # 6. Re-shed pool_pump (release_on_disconnect=False) -> failsafe only releases ev_charger
    await actuator.async_handle_command(
        CommandPayload(
            cmd_id="cmd_pool_off_2",
            target_entity="switch.pool_pump",
            domain="switch",
            service="turn_off",
            service_data={},
            reason="grid_off",
            release_on_disconnect=False,
        )
    )
    await hass.async_drain_tasks()
    sent.clear()

    released = await actuator.async_release_failsafe_locks()
    await hass.async_drain_tasks()
    assert released == ["switch.ev_charger"]
    ev_state = hass.states.get("switch.ev_charger")
    pool_state = hass.states.get("switch.pool_pump")
    assert ev_state is not None and ev_state.state == "on"
    assert pool_state is not None and pool_state.state == "off"

    await actuator.async_stop_listeners()
