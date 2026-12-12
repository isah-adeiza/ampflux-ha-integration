"""Thin LAN REST and WebSocket client for communicating with the AmpFlux Edge Box."""

from __future__ import annotations

import aiohttp

from .const import DEFAULT_WS_PATH, PROTOCOL_VERSION
from .protocol import (
    DeviceInfoResponse,
    PairConfirmRequest,
    PairConfirmResponse,
    ProtocolValidationError,
    WSMessage,
    dump_ws_message_json,
)


class AmpFluxError(Exception):
    """Base exception for AmpFlux LAN client errors."""


class AmpFluxConnectionError(AmpFluxError):
    """Raised when the Edge Box is unreachable or returns an unexpected HTTP error."""


class AmpFluxAuthError(AmpFluxError):
    """Raised when pairing or WebSocket authentication fails (401 / WS 4001)."""


class AmpFluxRateLimitError(AmpFluxError):
    """Raised when the Edge Box rate-limits pairing attempts (HTTP 429)."""


class AmpFluxProtocolError(AmpFluxError):
    """Raised when the Edge Box returns malformed or incompatible protocol payloads."""


def _format_host(host: str) -> str:
    if ":" in host and not host.startswith("["):
        return f"[{host}]"
    return host


class AmpFluxClient:
    """Async REST + WebSocket client using an injected Home Assistant ClientSession."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        host: str,
        port: int,
        *,
        bearer_token: str | None = None,
        ws_path: str = DEFAULT_WS_PATH,
    ) -> None:
        self._session = session
        self._host = host
        self._port = port
        self._bearer_token = bearer_token
        self._ws_path = ws_path
        self._ws: aiohttp.ClientWebSocketResponse | None = None

    @property
    def host(self) -> str:
        """Configured Edge Box host."""
        return self._host

    @property
    def port(self) -> int:
        """Configured Edge Box port."""
        return self._port

    @property
    def base_url(self) -> str:
        """Base HTTP URL for the Edge Box."""
        return f"http://{_format_host(self._host)}:{self._port}"

    @property
    def ws_url(self) -> str:
        """WebSocket URL for `/ws/ha`."""
        return f"ws://{_format_host(self._host)}:{self._port}{self._ws_path}"

    def set_bearer_token(self, token: str) -> None:
        """Update the bearer token used for subsequent WebSocket connections."""
        self._bearer_token = token

    async def async_get_info(self) -> DeviceInfoResponse:
        """Query `GET /api/v1/info` and validate protocol compatibility."""
        url = f"{self.base_url}/api/v1/info"
        try:
            async with self._session.get(
                url,
                timeout=aiohttp.ClientTimeout(total=10),
            ) as resp:
                if resp.status != 200:
                    raise AmpFluxConnectionError(
                        f"GET /api/v1/info failed with HTTP {resp.status}"
                    )
                payload = await resp.json()
        except (aiohttp.ClientError, TimeoutError, ValueError) as exc:
            if isinstance(exc, AmpFluxError):
                raise
            raise AmpFluxConnectionError(f"Failed to connect to {url}: {exc}") from exc

        try:
            info = DeviceInfoResponse.from_dict(payload)
        except ProtocolValidationError as exc:
            raise AmpFluxProtocolError(f"Invalid /api/v1/info payload: {exc}") from exc

        if info.protocol_version != PROTOCOL_VERSION:
            raise AmpFluxProtocolError(
                f"Unsupported Edge protocol version {info.protocol_version} "
                f"(expected {PROTOCOL_VERSION})"
            )
        return info

    async def async_pair_confirm(
        self,
        *,
        pairing_code: str,
        client_id: str,
        client_name: str = "Home Assistant",
    ) -> PairConfirmResponse:
        """Exchange a 6-digit pairing code for a scoped LAN bearer token."""
        url = f"{self.base_url}/api/v1/pair/confirm"
        try:
            req = PairConfirmRequest(
                pairing_code=pairing_code,
                client_id=client_id,
                client_name=client_name,
            )
        except ProtocolValidationError as exc:
            raise AmpFluxProtocolError(str(exc)) from exc

        try:
            async with self._session.post(
                url,
                json=req.to_dict(),
                timeout=aiohttp.ClientTimeout(total=10),
            ) as resp:
                if resp.status == 401:
                    raise AmpFluxAuthError("Invalid or expired pairing code")
                if resp.status == 429:
                    raise AmpFluxRateLimitError("Pairing rate-limited by Edge Box")
                if resp.status != 200:
                    raise AmpFluxConnectionError(
                        f"POST /api/v1/pair/confirm failed with HTTP {resp.status}"
                    )
                payload = await resp.json()
        except (aiohttp.ClientError, TimeoutError, ValueError) as exc:
            if isinstance(exc, AmpFluxError):
                raise
            raise AmpFluxConnectionError(f"Failed pairing request to {url}: {exc}") from exc

        try:
            return PairConfirmResponse.from_dict(payload)
        except ProtocolValidationError as exc:
            raise AmpFluxProtocolError(f"Invalid /api/v1/pair/confirm response: {exc}") from exc

    async def async_connect_ws(self) -> aiohttp.ClientWebSocketResponse:
        """Open an authenticated WebSocket connection to `/ws/ha`."""
        if not self._bearer_token:
            raise AmpFluxAuthError("Missing bearer token for WebSocket authentication")

        try:
            ws = await self._session.ws_connect(
                self.ws_url,
                headers={"Authorization": f"Bearer {self._bearer_token}"},
                autoping=False,
                heartbeat=None,
                timeout=aiohttp.ClientWSTimeout(ws_close=10.0),
            )
        except aiohttp.WSServerHandshakeError as exc:
            if exc.status in (401, 403):
                raise AmpFluxAuthError(f"WebSocket handshake rejected ({exc.status})") from exc
            raise AmpFluxConnectionError(f"WebSocket handshake failed: {exc}") from exc
        except (aiohttp.ClientError, TimeoutError) as exc:
            raise AmpFluxConnectionError(f"WebSocket connection error: {exc}") from exc

        self._ws = ws
        return ws

    async def async_send(self, message: WSMessage) -> None:
        """Send a validated protocol frame over the active WebSocket."""
        if self._ws is None or self._ws.closed:
            raise AmpFluxConnectionError("WebSocket is not connected")
        await self._ws.send_str(dump_ws_message_json(message))

    async def async_close_ws(self) -> None:
        """Close the active WebSocket connection if open."""
        if self._ws is not None:
            if not self._ws.closed:
                await self._ws.close()
            self._ws = None
