"""Push coordinator managing the persistent Edge Box WebSocket session."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .actuator import AmpFluxActuator
from .client import AmpFluxAuthError, AmpFluxClient, AmpFluxConnectionError
from .const import (
    DOMAIN,
    HEARTBEAT_INTERVAL_S,
    HEARTBEAT_TIMEOUT_S,
    RECONNECT_INITIAL_S,
    RECONNECT_MAX_S,
    WS_CLOSE_AUTH_FAILED,
)
from .protocol import (
    CommandMessage,
    ControlUpdateMessage,
    ControlUpdatePayload,
    HeartbeatPayload,
    OperatingMode,
    PingMessage,
    PongMessage,
    ProtocolValidationError,
    TelemetryMessage,
    TelemetryPayload,
    parse_ws_message,
)

if TYPE_CHECKING:
    from .models import AmpFluxConfigEntry

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class AmpFluxCoordinatorData:
    """Latest push state received from the Edge Box."""

    connected: bool = False
    telemetry: TelemetryPayload | None = None
    last_rx_ts: float | None = None


class AmpFluxCoordinator(DataUpdateCoordinator[AmpFluxCoordinatorData]):
    """Coordinates WebSocket lifecycle, heartbeats, backoff reconnect, and failsafe release."""

    config_entry: AmpFluxConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: AmpFluxConfigEntry,
        *,
        client: AmpFluxClient,
        actuator: AmpFluxActuator,
        failsafe_timeout_s: float,
        heartbeat_interval_s: float = float(HEARTBEAT_INTERVAL_S),
        heartbeat_timeout_s: float = float(HEARTBEAT_TIMEOUT_S),
        reconnect_initial_s: float = RECONNECT_INITIAL_S,
        reconnect_max_s: float = RECONNECT_MAX_S,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{entry.entry_id}",
            config_entry=entry,
        )
        self._client = client
        self._actuator = actuator
        self._failsafe_timeout_s = max(0.1, float(failsafe_timeout_s))
        self._heartbeat_interval_s = max(0.05, float(heartbeat_interval_s))
        self._heartbeat_timeout_s = max(0.1, float(heartbeat_timeout_s))
        self._reconnect_initial_s = max(0.05, float(reconnect_initial_s))
        self._reconnect_max_s = max(self._reconnect_initial_s, float(reconnect_max_s))
        self._clock = clock

        self.data = AmpFluxCoordinatorData()
        self._stopped = False
        self._ws_task: asyncio.Task[None] | None = None
        self._failsafe_task: asyncio.Task[None] | None = None
        self._reauth_triggered = False
        self._last_rx_monotonic: float = 0.0

    async def async_start(self) -> None:
        """Start the persistent WebSocket client task."""
        if self._ws_task is not None and not self._ws_task.done():
            return
        self._stopped = False
        self._ws_task = self.hass.async_create_task(
            self._ws_loop(),
            name=f"ampflux_ws_{self.config_entry.entry_id}",
        )

    async def async_stop(self) -> None:
        """Stop WebSocket, heartbeat, and failsafe tasks cleanly."""
        self._stopped = True
        self._cancel_failsafe_timer()
        if self._ws_task is not None:
            self._ws_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._ws_task
            self._ws_task = None
        await self._client.async_close_ws()

    def _cancel_failsafe_timer(self) -> None:
        if self._failsafe_task is not None:
            self._failsafe_task.cancel()
            self._failsafe_task = None

    def _schedule_failsafe_timer(self) -> None:
        if self._failsafe_task is not None and not self._failsafe_task.done():
            return

        async def _run_failsafe() -> None:
            try:
                await asyncio.sleep(self._failsafe_timeout_s)
                if not self.data.connected and not self._stopped:
                    released = await self._actuator.async_release_failsafe_locks()
                    if released:
                        _LOGGER.warning(
                            "Failsafe timeout elapsed; released shed locks: %s", released
                        )
            except asyncio.CancelledError:
                return

        self._failsafe_task = self.hass.async_create_task(
            _run_failsafe(),
            name=f"ampflux_failsafe_{self.config_entry.entry_id}",
        )

    def _mark_disconnected(self) -> None:
        prev_telemetry = self.data.telemetry if self.data is not None else None
        prev_rx = self.data.last_rx_ts if self.data is not None else None
        self.async_set_updated_data(
            AmpFluxCoordinatorData(
                connected=False,
                telemetry=prev_telemetry,
                last_rx_ts=prev_rx,
            )
        )

    def _trigger_reauth_once(self) -> None:
        if not self._reauth_triggered:
            self._reauth_triggered = True
            self.config_entry.async_start_reauth(self.hass)

    async def _heartbeat_loop(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        seq = 0
        try:
            while not self._stopped and not ws.closed:
                await asyncio.sleep(self._heartbeat_interval_s)
                if self._clock() - self._last_rx_monotonic > self._heartbeat_timeout_s:
                    _LOGGER.warning(
                        "AmpFlux heartbeat timed out after %.1fs; closing socket",
                        self._heartbeat_timeout_s,
                    )
                    await ws.close()
                    return
                seq += 1
                await self._client.async_send(
                    PingMessage(
                        ts=datetime.now(UTC),
                        payload=HeartbeatPayload(seq=seq),
                    )
                )
        except (AmpFluxConnectionError, aiohttp.ClientError):
            return

    async def _ws_loop(self) -> None:
        backoff = self._reconnect_initial_s

        while not self._stopped:
            heartbeat_task: asyncio.Task[None] | None = None
            ws: aiohttp.ClientWebSocketResponse | None = None
            auth_failed = False

            try:
                ws = await self._client.async_connect_ws()
                backoff = self._reconnect_initial_s
                self._cancel_failsafe_timer()

                self._last_rx_monotonic = self._clock()
                self.async_set_updated_data(
                    AmpFluxCoordinatorData(
                        connected=True,
                        telemetry=self.data.telemetry if self.data else None,
                        last_rx_ts=self._last_rx_monotonic,
                    )
                )

                await self._actuator.async_send_capabilities_sync()

                heartbeat_task = self.hass.async_create_task(
                    self._heartbeat_loop(ws),
                    name=f"ampflux_heartbeat_{self.config_entry.entry_id}",
                )

                async for frame in ws:
                    if frame.type == aiohttp.WSMsgType.TEXT:
                        self._last_rx_monotonic = self._clock()
                        try:
                            msg = parse_ws_message(frame.data)
                        except (ProtocolValidationError, TypeError) as exc:
                            _LOGGER.warning("Ignoring invalid WS frame from Edge Box: %s", exc)
                            continue

                        if isinstance(msg, TelemetryMessage):
                            self.async_set_updated_data(
                                AmpFluxCoordinatorData(
                                    connected=True,
                                    telemetry=msg.payload,
                                    last_rx_ts=self._last_rx_monotonic,
                                )
                            )
                        elif isinstance(msg, CommandMessage):
                            ack = await self._actuator.async_handle_command(msg.payload)
                            await self._client.async_send(ack)
                        elif isinstance(msg, PongMessage):
                            self.async_set_updated_data(
                                AmpFluxCoordinatorData(
                                    connected=True,
                                    telemetry=self.data.telemetry if self.data else None,
                                    last_rx_ts=self._last_rx_monotonic,
                                )
                            )
                    elif frame.type in (
                        aiohttp.WSMsgType.CLOSE,
                        aiohttp.WSMsgType.CLOSED,
                        aiohttp.WSMsgType.ERROR,
                    ):
                        break

                if ws.close_code == WS_CLOSE_AUTH_FAILED:
                    auth_failed = True

            except AmpFluxAuthError as exc:
                _LOGGER.error("AmpFlux authentication rejected: %s", exc)
                auth_failed = True
            except (AmpFluxConnectionError, aiohttp.ClientError, TimeoutError) as exc:
                _LOGGER.debug("AmpFlux WebSocket connection lost: %s", exc)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # pragma: no cover - defensive loop guard
                _LOGGER.exception("Unexpected error in AmpFlux WebSocket loop: %s", exc)
            finally:
                if heartbeat_task is not None:
                    heartbeat_task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await heartbeat_task
                await self._client.async_close_ws()

            if self._stopped:
                break

            self._mark_disconnected()

            if auth_failed:
                self._trigger_reauth_once()
                return

            self._schedule_failsafe_timer()
            await asyncio.sleep(backoff)
            backoff = min(self._reconnect_max_s, backoff * 2.0)

    async def async_send_control_update(
        self,
        *,
        optimizer_enabled: bool | None = None,
        operating_mode: OperatingMode | None = None,
    ) -> None:
        """Send a `control_update` frame to the Edge Box."""
        await self._client.async_send(
            ControlUpdateMessage(
                ts=datetime.now(UTC),
                payload=ControlUpdatePayload(
                    optimizer_enabled=optimizer_enabled,
                    operating_mode=operating_mode,
                ),
            )
        )
